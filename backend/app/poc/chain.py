"""M0: the arrival -> ghat chain as one stock-flow model with a discrete MSRTC shuttle fleet.

    NH approach -> Outer Parking (vehicles) -> boarding queue -> shuttles -> Inner Parking drop-off
                -> pedestrian route (3-6 km) -> holding areas -> batch release -> ghats -> egress
    local walk-in / train / drop-off -> holding areas

* demand: corridor pilgrims/day x hourly profile, split by mode; road pilgrims arrive in vehicles
  (mix x occupancy) at OP (entry capacity, bays; full OP -> queue on the NH);
* shuttles: each bus boards at OP (bays), runs the route (speed + delay at junction J1 supplied by M2),
  alights at IP (bays), takes return pilgrims back; headways and bunching emerge from the timetable-free
  dispatch (a bus leaves when full or after the boarding dwell);
* pedestrian route: Weidmann speed at the route density -> walk time;
* holding areas: release ``release_batch`` every ``release_interval`` to the ghats they serve, limited by the
  room left in the ghat (safe capacity = area x LoS limit);
* ghats: bathing dwell, then egress (road pilgrims walk back to IP for the return shuttle).

Controls (time windows in minutes from the start): ``op_entry_factor`` (hold NH inflow), ``shuttle_dispatch``
(0 = stop at OP), ``ip_alight`` (0 = hold buses at IP), ``release_stop`` / ``ghat_closed`` (target ghat),
``divert`` (target ghat -> value ghat); ``j1_delay`` = [(minute, extra minutes per bus at J1)] from M2.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from ..ops.dynamics import weidmann_speed
from ..ops.roadflow import density_for_flow
from .config import v

DT = 60.0  # s


def hhmm(minute_of_day: float) -> str:
    m = int(round(minute_of_day)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


@dataclass
class Bus:
    id: int
    state: str  # op_wait | board | to_ip | ip | to_op
    timer: float = 0.0  # minutes left in board / alight / layover
    km: float = 0.0  # position along the route from OP
    load: int = 0
    j1_wait: float = 0.0
    passed_j1: bool = False


@dataclass
class Controls:
    items: list[dict] = field(default_factory=list)
    j1_delay: list[tuple[float, float]] = field(default_factory=list)

    def factor(self, kind: str, minute: float, default: float = 1.0, target: str | None = None) -> float:
        val = default
        for c in self.items:
            if c["kind"] == kind and c.get("start_min", 0) <= minute < c.get("end_min", 1e9) and (target is None or c.get("target") == target):
                val = c.get("value", 0.0)
        return val

    def active(self, kind: str, minute: float, target: str | None = None) -> dict | None:
        for c in self.items:
            if c["kind"] == kind and c.get("start_min", 0) <= minute < c.get("end_min", 1e9) and (target is None or c.get("target") == target):
                return c
        return None

    def delay_at(self, minute: float) -> float:
        if not self.j1_delay:
            return 0.0
        xs = [a for a, _ in self.j1_delay]
        ys = [b for _, b in self.j1_delay]
        return float(np.interp(minute, xs, ys, left=0.0, right=0.0))


def _profile(cfg) -> np.ndarray:
    p = np.array(v(cfg, "demand.hourly_profile"), float)
    return p / p.sum()


def demand_per_min(cfg, minute_of_day: float) -> dict:
    """Arrivals per minute by channel at this time of day."""
    day = float(v(cfg, "demand.corridor_pilgrims_day"))
    prof = _profile(cfg)
    h = (minute_of_day / 60.0) % 24
    i = int(h)
    frac = h - i
    share_h = prof[i] * (1 - frac) + prof[(i + 1) % 24] * frac  # smooth between hours
    per_min = float(day * share_h / 60.0)
    ms = v(cfg, "demand.mode_share")
    mix = v(cfg, "demand.vehicle_mix")
    occ = v(cfg, "demand.occupancy")
    mean_occ = sum(mix[k] * occ[k] for k in mix)
    tot = max(sum(ms.values()), 1e-9)
    road_p = per_min * ms["road_parking"] / tot
    ch = {k: per_min * ms.get(k, 0.0) / tot for k in ("train", "local_walk", "sadhugram", "dropoff")}
    return {"road_persons": road_p, "vehicles": road_p / mean_occ, "arrivals": per_min, "mean_occupancy": mean_occ,
            "direct": ch["local_walk"] + ch["train"] + ch["dropoff"] + ch["sadhugram"], **ch}


def simulate(cfg: dict, *, start_min: float = 240.0, minutes: float = 600.0, controls: Controls | None = None, seed: int = 11,
             init_fill: dict | None = None, sample_every: int = 5, bus_snapshots: list[float] | None = None) -> dict:
    """Run the chain from ``start_min`` (minute of day) for ``minutes``. Returns time series and summaries."""
    ctl = controls or Controls()
    rng = np.random.default_rng(seed)
    # parameters
    op_cap = float(v(cfg, "op.capacity_vehicles"))
    op_entry = float(v(cfg, "op.entry_capacity_vph")) / 60.0
    op_dwell = float(v(cfg, "op.dwell_h")) * 60.0
    fleet = int(v(cfg, "shuttle.fleet"))
    bus_cap = int(v(cfg, "shuttle.capacity"))
    board_min = float(v(cfg, "shuttle.board_min"))
    alight_min = float(v(cfg, "shuttle.alight_min"))
    layover = float(v(cfg, "shuttle.layover_min"))
    route_km = float(v(cfg, "shuttle.route_km"))
    speed = float(v(cfg, "shuttle.speed_kmh")) / 60.0  # km/min
    j1_km = float(v(cfg, "shuttle.j1_km", route_km * 0.43))
    op_bays = int(v(cfg, "shuttle.op_bays", 16))
    ip_bays = int(v(cfg, "ip.bays"))
    walk_m = float(v(cfg, "ip.walk_km")) * 1000.0
    walk_w = float(v(cfg, "ip.walk_width_m"))
    holds = cfg["holding"]["areas"]
    batch = float(v(cfg, "holding.release_batch"))
    interval = float(v(cfg, "holding.release_interval_min"))
    ghats = cfg["ghats"]["items"]
    los = float(v(cfg, "ghats.los_limit_p_m2"))
    gcap = {g["id"]: g.get("capacity") or g["area_m2"] * los for g in ghats}
    garea = {g["id"]: g["area_m2"] for g in ghats}
    gdwell = {g["id"]: float(g.get("dwell_min", 15)) for g in ghats}
    ms = v(cfg, "demand.mode_share")
    road_share = ms["road_parking"] / max(sum(ms.values()), 1e-9)
    sadhu_ghat = v(cfg, "demand.sadhugram_ghat", ghats[-1]["id"])
    train_hold = v(cfg, "demand.train_holding", holds[0]["id"])
    er = v(cfg, "ip.e_rickshaw", {"share": 0.0, "fleet": 0, "seats": 1, "speed_kmh": 12})
    er_trip = 2 * walk_m / 1000.0 / max(er["speed_kmh"], 1) * 60.0 + 4.0  # round trip incl. loading, min
    er_cap = er["fleet"] * er["seats"] / er_trip  # persons/min
    er_ride = walk_m / 1000.0 / max(er["speed_kmh"], 1) * 60.0

    # --- initial state: warm start at a plausible fill for the start time
    init_fill = init_fill or {}
    op_veh = float(init_fill.get("op_vehicles", 0.0))
    parked: deque = deque()  # (minute parked, vehicles)
    if op_veh:
        parked.append((start_min - op_dwell * 0.5, op_veh))
    nh_queue = 0.0
    board_q = float(init_fill.get("board_queue", 0.0))
    ip_return_q = 0.0
    walk_pipe: dict[int, float] = {}
    train_pipe: dict[int, float] = {}
    er_q = 0.0
    sadhu_q = 0.0
    back_pipe: dict[int, float] = {}
    holding = {h["id"]: float(init_fill.get(h["id"], 0.0)) for h in holds}
    ghat = {g["id"]: float(init_fill.get(g["id"], 0.0)) for g in ghats}
    overflow = 0.0
    cycle = board_min + route_km / speed * 2 + alight_min + 2 * layover
    buses: list[Bus] = []
    for i in range(fleet):
        ph = (i / max(fleet, 1)) * cycle
        if ph < board_min:
            b = Bus(i, "op_wait")
        elif ph < board_min + route_km / speed:
            b = Bus(i, "to_ip", km=(ph - board_min) * speed, load=int(bus_cap * 0.8))
            b.passed_j1 = b.km > j1_km
        elif ph < board_min + route_km / speed + alight_min + layover:
            b = Bus(i, "ip", timer=alight_min + layover - (ph - board_min - route_km / speed), load=0)
        else:
            b = Bus(i, "to_op", km=route_km - (ph - board_min - route_km / speed - alight_min - layover) * speed)
            b.km = max(0.0, b.km)
            b.passed_j1 = b.km < route_km - j1_km
        buses.append(b)

    # --- bookkeeping
    hist: dict[str, deque] = {k: deque() for k in ("seats", "board_dem", "alight", "release", "hold_in", "ghat_in", "veh_in", "veh_arr", "er", "ch_road", "ch_train", "ch_local_walk", "ch_sadhugram", "ch_dropoff")}
    series = []
    snaps = {}
    snap_at = sorted(bus_snapshots or [])
    next_release = {h["id"]: 0.0 for h in holds}
    tot = {"vehicles_in": 0.0, "pilgrims_ghat": 0.0, "op_full_min": None, "nh_queue_max": 0.0}
    steps = int(minutes)
    walk_speed = 1.2

    def push(k, m, x):
        hist[k].append((m, x))
        while hist[k] and hist[k][0][0] <= m - 60:
            hist[k].popleft()

    def rate_h(k):
        return sum(x for _, x in hist[k])

    for step in range(steps + 1):
        m = step  # minutes from start
        tod = start_min + m
        dem = demand_per_min(cfg, tod)
        noise = float(rng.normal(1.0, 0.05))
        # -------- vehicles: NH -> OP
        nh_queue += dem["vehicles"] * noise
        push("veh_arr", m, dem["vehicles"] * noise)
        # vehicles leave OP after their dwell
        while parked and parked[0][0] <= tod - op_dwell:
            op_veh -= parked.popleft()[1]
        op_veh = max(op_veh, 0.0)
        entry = min(nh_queue, op_entry * ctl.factor("op_entry_factor", m), max(op_cap - op_veh, 0.0))
        nh_queue -= entry
        op_veh += entry
        if entry > 0:
            parked.append((tod, entry))
        persons_in = entry * dem["mean_occupancy"]
        board_q += persons_in
        push("veh_in", m, entry)
        push("board_dem", m, persons_in)
        tot["vehicles_in"] += entry
        tot["nh_queue_max"] = max(tot["nh_queue_max"], nh_queue)
        if op_veh >= 0.97 * op_cap and tot["op_full_min"] is None:
            tot["op_full_min"] = m
        # -------- shuttles
        dispatch_ok = ctl.factor("shuttle_dispatch", m) > 0.5
        alight_ok = ctl.factor("ip_alight", m) > 0.5
        boarding = [b for b in buses if b.state == "board"]
        free_bays = max(0, op_bays - len(boarding))
        seats = 0
        for b in buses:
            if b.state == "op_wait" and free_bays > 0 and dispatch_ok and board_q >= 1:
                b.state, b.timer, b.load = "board", board_min, 0
                free_bays -= 1
        for b in buses:
            if b.state == "board":
                take = min(bus_cap - b.load, board_q, bus_cap / max(board_min, 1))
                b.load += int(take)
                board_q -= int(take)
                b.timer -= 1
                if b.timer <= 0 and (b.load >= bus_cap or b.timer <= -board_min or board_q < 1) and dispatch_ok:
                    b.state, b.km, b.passed_j1, b.j1_wait = "to_ip", 0.0, False, 0.0
                    seats += bus_cap
            elif b.state in ("to_ip", "to_op"):
                if b.j1_wait > 0:
                    b.j1_wait -= 1
                    continue
                b.km += speed if b.state == "to_ip" else -speed
                at_j1 = (b.state == "to_ip" and b.km >= j1_km) or (b.state == "to_op" and b.km <= j1_km)
                if at_j1 and not b.passed_j1:
                    b.passed_j1 = True
                    b.j1_wait = ctl.delay_at(m)
                if b.state == "to_ip" and b.km >= route_km:
                    in_ip = sum(1 for x in buses if x.state == "ip")
                    if in_ip < ip_bays and alight_ok:
                        b.state, b.km, b.timer = "ip", route_km, alight_min + layover
                        push("alight", m, b.load)
                        w = b.load
                        b.load = 0
                        push("ch_road", m, w)
                        # e-rickshaw for the elderly / differently-abled / VIP share; the rest walk to the holding areas
                        er_q += w * er["share"]
                        arr = int(m + walk_m / max(walk_speed, 0.3) / 60.0)
                        walk_pipe[arr] = walk_pipe.get(arr, 0.0) + w * (1 - er["share"])
                    else:
                        b.km = route_km  # waits outside IP (bay full / held)
                elif b.state == "to_op" and b.km <= 0:
                    b.state, b.km, b.load = "op_wait", 0.0, 0
            elif b.state == "ip":
                b.timer -= 1
                if b.timer <= 0:
                    take = min(bus_cap, ip_return_q)
                    ip_return_q -= take
                    b.load = int(take)
                    b.state, b.passed_j1, b.j1_wait = "to_op", False, 0.0
        push("seats", m, seats)
        # -------- pedestrian route IP -> holding: speed from the route density
        in_walk = sum(walk_pipe.values())
        q_ps = rate_h("alight") / 3600.0
        rho = density_for_flow(q_ps / max(walk_w, 0.5))
        walk_speed = max(weidmann_speed(rho), 0.3)
        # drop-off / direct walk (bypasses parking) and train arrivals start walking at IP
        t_walk = walk_m / max(walk_speed, 0.3) / 60.0
        dro = dem["dropoff"] * noise
        er_q += dro * er["share"]
        walk_pipe[int(m + t_walk)] = walk_pipe.get(int(m + t_walk), 0.0) + dro * (1 - er["share"])
        tr = dem["train"] * noise
        train_pipe[int(m + t_walk)] = train_pipe.get(int(m + t_walk), 0.0) + tr
        er_go = min(er_q, er_cap)
        er_q -= er_go
        if er_go > 0:
            walk_pipe[int(m + er_ride)] = walk_pipe.get(int(m + er_ride), 0.0) + er_go
        push("er", m, er_go)
        for k, x in (("ch_train", tr), ("ch_local_walk", dem["local_walk"] * noise), ("ch_sadhugram", dem["sadhugram"] * noise), ("ch_dropoff", dro)):
            push(k, m, x)
        # Sadhugram load goes directly to its designated ghat (queues at the ghat when it is full / closed)
        sadhu_q += dem["sadhugram"] * noise
        arriving = walk_pipe.pop(m, 0.0) + dem["local_walk"] * noise
        tr_arr = train_pipe.pop(m, 0.0)
        # -------- holding areas
        caps = {h["id"]: float(h["capacity"]) for h in holds}
        room = {k: max(caps[k] - holding[k], 0.0) for k in holding}
        tot_room = sum(room.values())
        if arriving > 0:
            if tot_room <= 0:
                overflow += arriving
            else:
                for k in holding:
                    share = room[k] / tot_room
                    put = min(arriving * share, room[k])
                    holding[k] += put
                    overflow += arriving * share - put
        if tr_arr > 0:
            put = min(tr_arr, max(caps[train_hold] - holding[train_hold], 0.0))
            holding[train_hold] += put
            overflow += tr_arr - put
        arriving += tr_arr
        # overflow waits on the approach and enters as room appears
        if overflow > 0:
            for k in holding:
                put = min(overflow, max(caps[k] - holding[k], 0.0))
                holding[k] += put
                overflow -= put
        push("hold_in", m, arriving)
        # releases
        released = 0.0
        for h in holds:
            hid = h["id"]
            if m < next_release[hid]:
                continue
            next_release[hid] = m + interval
            left = min(batch, holding[hid])
            for gid in h["serves"]:
                if left <= 0:
                    break
                tgt = gid
                dv = ctl.active("divert", m, target=gid)
                if dv:
                    tgt = dv["value"]
                if ctl.active("release_stop", m, target=tgt) or ctl.active("ghat_closed", m, target=tgt):
                    continue
                room_g = max(gcap[tgt] - ghat[tgt], 0.0)
                go = min(left, room_g)
                ghat[tgt] += go
                holding[hid] -= go
                left -= go
                released += go
        if sadhu_q > 0 and not ctl.active("ghat_closed", m, target=sadhu_ghat) and not ctl.active("release_stop", m, target=sadhu_ghat):
            go = min(sadhu_q, max(gcap[sadhu_ghat] - ghat[sadhu_ghat], 0.0))
            ghat[sadhu_ghat] += go
            sadhu_q -= go
            tot["pilgrims_ghat"] += go
        push("release", m, released)
        push("ghat_in", m, released)
        tot["pilgrims_ghat"] += released
        # ghats: dwell then egress
        for g in ghats:
            gid = g["id"]
            closed = ctl.active("ghat_closed", m, target=gid)
            out = ghat[gid] / (gdwell[gid] if not closed else 5.0)
            ghat[gid] -= out
            arr = int(m + 45)
            back_pipe[arr] = back_pipe.get(arr, 0.0) + out * road_share
        ip_return_q += back_pipe.pop(m, 0.0)

        if snap_at and m >= snap_at[0]:
            snaps[snap_at.pop(0)] = [{"id": b.id, "state": b.state, "km": round(b.km, 2), "load": b.load} for b in buses]
        if m % sample_every == 0:
            st = {s: 0 for s in ("op_wait", "board", "to_ip", "ip", "to_op")}
            for b in buses:
                st[b.state] += 1
            delayed = sum(1 for b in buses if b.j1_wait > 0)
            stuck = delayed + sum(1 for b in buses if b.state == "to_ip" and b.km >= route_km)
            potential = (fleet - stuck) * bus_cap * 60.0 / cycle if dispatch_ok else 0.0
            series.append({
                "min": m, "clock": hhmm(tod), "nh_queue_veh": round(nh_queue), "op_vehicles": round(op_veh), "op_fill": round(op_veh / op_cap, 3),
                "board_queue": round(board_q), "buses": st, "buses_held_j1": delayed,
                "seats_ph": round(rate_h("seats")), "board_demand_ph": round(rate_h("board_dem")), "alight_ph": round(rate_h("alight")),
                "walk_persons": round(in_walk), "walk_speed": round(walk_speed, 2), "walk_density": round(rho, 2),
                "walk_min": round(walk_m / walk_speed / 60.0, 1),
                "holding": {k: round(x) for k, x in holding.items()}, "holding_fill": {k: round(holding[k] / caps[k], 3) for k in holding},
                "approach_queue": round(overflow),
                "ghats": {k: round(x) for k, x in ghat.items()}, "ghat_density": {k: round(ghat[k] / garea[k], 2) for k in ghat},
                "ghat_fill": {k: round(ghat[k] / gcap[k], 3) for k in ghat},
                "release_ph": round(rate_h("release")), "hold_in_ph": round(rate_h("hold_in")), "ip_return_queue": round(ip_return_q),
                "veh_in_ph": round(rate_h("veh_in")), "erickshaw_ph": round(rate_h("er")), "erickshaw_queue": round(er_q),
                "sadhugram_queue": round(sadhu_q),
                "channels_ph": {k: round(rate_h("ch_" + k)) for k in ("road", "dropoff", "train", "local_walk", "sadhugram")}, "veh_arr_ph": round(rate_h("veh_arr")), "seat_capacity_ph": round(potential),
            })
    return {"series": series, "totals": {k: (round(x) if isinstance(x, float) else x) for k, x in tot.items()}, "bus_snapshots": snaps,
            "params": {"start_min": start_min, "minutes": minutes, "cycle_min": round(cycle, 1), "fleet": fleet, "bus_capacity": bus_cap,
                       "op_capacity": op_cap, "ghat_capacity": gcap, "holding_capacity": {h["id"]: h["capacity"] for h in holds},
                       "route_km": route_km, "j1_km": j1_km}}


# ------------------------------------------------------------------------------------------------ M0 answers
def _first(series, start, cond):
    for s in series:
        if s["min"] >= start and cond(s):
            return s
    return None


def answers(cfg: dict, run: dict, now_min: float) -> dict:
    """The five M0 questions at ``now_min`` (minutes from the run start)."""
    ser = run["series"]
    now = min(ser, key=lambda s: abs(s["min"] - now_min))
    P = run["params"]
    occ = demand_per_min(cfg, P["start_min"] + now["min"])["mean_occupancy"]
    bus_tot = sum(now["buses"].values())
    on_buses = None
    # Q1 counts
    nodes = [
        {"id": "nh", "name": "Mumbai NH approach (queue)", "vehicles": now["nh_queue_veh"], "persons": round(now["nh_queue_veh"] * occ), "fill": None},
        {"id": "op", "name": "Outer Parking", "vehicles": now["op_vehicles"], "persons": now["board_queue"], "fill": now["op_fill"],
         "capacity": P["op_capacity"], "unit": "vehicles"},
        {"id": "shuttle", "name": "MSRTC shuttles", "vehicles": bus_tot, "persons": on_buses, "fill": None,
         "detail": now["buses"]},
        {"id": "ip", "name": "Inner Parking & route", "vehicles": now["buses"]["ip"], "persons": now["walk_persons"], "fill": None},
    ]
    for hid, x in now["holding"].items():
        nodes.append({"id": hid, "name": f"Holding {hid}", "persons": x, "fill": now["holding_fill"][hid], "capacity": P["holding_capacity"][hid],
                      "unit": "persons"})
    for gid, x in now["ghats"].items():
        nodes.append({"id": gid, "name": next(g["name"] for g in cfg["ghats"]["items"] if g["id"] == gid), "persons": x,
                      "fill": now["ghat_fill"][gid], "density": now["ghat_density"][gid], "capacity": round(P["ghat_capacity"][gid]), "unit": "persons"})
    # Q2 speeds and queues along the chain
    board_rate = max(now["seats_ph"], 1) / 60.0
    ride = P["route_km"] / float(v(cfg, "shuttle.speed_kmh")) * 60
    hold_wait = {k: round(x / max(now["release_ph"] / 60.0 / max(len(now["holding"]), 1), 1)) for k, x in now["holding"].items()}
    legs = [
        {"leg": "NH queue -> OP entry", "min": round(now["nh_queue_veh"] / max(float(v(cfg, "op.entry_capacity_vph")) / 60, 1), 1),
         "queue": f"{now['nh_queue_veh']:,} vehicles"},
        {"leg": "OP boarding wait", "min": round(now["board_queue"] / board_rate, 1), "queue": f"{now['board_queue']:,} persons"},
        {"leg": "Shuttle ride OP -> IP", "min": round(ride + (now["buses_held_j1"] and 5 or 0), 1), "queue": f"{now['buses_held_j1']} buses held at J1"},
        {"leg": "Walk IP -> holding", "min": now["walk_min"], "queue": f"{now['walk_persons']:,} walking at {now['walk_density']} p/m2"},
        {"leg": "Holding wait", "min": max(hold_wait.values()) if hold_wait else 0, "queue": ", ".join(f"{k} {x:,}" for k, x in now["holding"].items())},
        {"leg": "Approach queue (holding full)", "min": None, "queue": f"{now['approach_queue']:,} persons"},
    ]
    # Q3 time to capacity
    ttc = []
    for key, name, getter in [("op", "Outer Parking", lambda s: s["op_fill"])] + \
            [(h, f"Holding {h}", (lambda hh: lambda s: s["holding_fill"][hh])(h)) for h in now["holding"]] + \
            [(g, next(x["name"] for x in cfg["ghats"]["items"] if x["id"] == g), (lambda gg: lambda s: s["ghat_fill"][gg])(g)) for g in now["ghats"]]:
        hit = _first(ser, now["min"], lambda s: getter(s) >= 0.95)
        ttc.append({"id": key, "name": name, "fill_now": round(getter(now), 3), "minutes": None if hit is None else hit["min"] - now["min"],
                    "at": None if hit is None else hit["clock"]})
    ttc.sort(key=lambda x: (x["minutes"] is None, x["minutes"] if x["minutes"] is not None else 0, -x["fill_now"]))
    # Q4 keeping pace
    ghat_thru = sum(P["ghat_capacity"][g] / float(next(x.get("dwell_min", 15) for x in cfg["ghats"]["items"] if x["id"] == g)) * 60
                    for g in now["ghats"])
    pace = [
        {"interface": "Shuttle seat capacity vs boarding demand (OP)", "supply_ph": now["seat_capacity_ph"], "demand_ph": now["board_demand_ph"]},
        {"interface": "Holding release vs arrivals", "supply_ph": now["release_ph"], "demand_ph": now["hold_in_ph"]},
        {"interface": "Ghat throughput vs releases", "supply_ph": round(ghat_thru), "demand_ph": now["release_ph"]},
        {"interface": "OP entry vs NH arrivals", "supply_ph": round(float(v(cfg, "op.entry_capacity_vph"))), "demand_ph": now["veh_arr_ph"]},
    ]
    for p in pace:
        p["ratio"] = round(p["supply_ph"] / p["demand_ph"], 2) if p["demand_ph"] else None
        p["ok"] = p["ratio"] is None or p["ratio"] >= 1.0
    return {"now": {"min": now["min"], "clock": now["clock"]}, "q1_counts": nodes, "q2_legs": legs, "q3_time_to_capacity": ttc,
            "q4_keeping_pace": pace}


def bottlenecks(cfg: dict, run: dict) -> list[dict]:
    """Rank chain interfaces by worst demand / capacity over the run and by time to capacity."""
    ser = run["series"]
    P = run["params"]
    out = []

    def add(key, name, ratios, cap_txt):
        worst = max(ratios, key=lambda x: x[1])
        first = next((m for m, r in ratios if r >= 0.95), None)
        out.append({"id": key, "name": name, "peak_ratio": round(float(worst[1]), 2), "peak_at": hhmm(P["start_min"] + worst[0]),
                    "time_to_capacity_min": first, "capacity": cap_txt})

    add("op", "Outer Parking (bays)", [(s["min"], s["op_fill"]) for s in ser], f"{P['op_capacity']:,.0f} vehicles")
    add("shuttle", "Shuttle seats vs boarding demand", [(s["min"], s["board_demand_ph"] / max(s["seat_capacity_ph"], 1)) for s in ser if s["min"] > 60],
        f"{P['fleet']} buses x {P['bus_capacity']}")
    add("op_entry", "OP entry gates", [(s["min"], s["veh_arr_ph"] / max(float(v(cfg, 'op.entry_capacity_vph')), 1)) for s in ser],
        f"{v(cfg, 'op.entry_capacity_vph'):,} veh/h")
    w = float(v(cfg, "ip.walk_width_m"))
    add("walk", "Pedestrian route IP -> holding", [(s["min"], s["walk_density"] / 1.9) for s in ser], f"{w:.0f} m wide, {1.3 * w * 3600:,.0f} p/h")
    for h in run["params"]["holding_capacity"]:
        add(h, f"Holding {h}", [(s["min"], s["holding_fill"][h]) for s in ser], f"{run['params']['holding_capacity'][h]:,} persons")
    for g in run["params"]["ghat_capacity"]:
        add(g, next(x["name"] for x in cfg["ghats"]["items"] if x["id"] == g), [(s["min"], s["ghat_fill"][g]) for s in ser],
            f"{run['params']['ghat_capacity'][g]:,.0f} persons")
    out.sort(key=lambda x: (-x["peak_ratio"]))
    for i, x in enumerate(out):
        x["rank"] = i + 1
    return out


def bus_positions(line_xy: list[tuple[float, float]], snapshot: list[dict], route_km: float) -> list[dict]:
    """Map bus km positions onto the route polyline (local metres)."""
    from shapely.geometry import LineString

    ln = LineString(line_xy)
    # 6 m side offset; the line is either local metres or lon/lat degrees
    x0, y0 = line_xy[0]
    off = 6.0 if abs(x0) > 180 or abs(y0) > 90 else 6.0 / (111320.0 * max(math.cos(math.radians(y0)), 0.1))
    out = []
    for b in snapshot:
        if b["state"] in ("to_ip", "to_op"):
            p = ln.interpolate(min(max(b["km"] / route_km, 0.0), 1.0), normalized=True)
            # offset the return direction slightly so both streams are visible
            out.append({**b, "x": p.x + (off if b["state"] == "to_op" else -off), "y": p.y})
        elif b["state"] in ("op_wait", "board"):
            p = ln.interpolate(0.0)
            out.append({**b, "x": p.x, "y": p.y})
        else:
            p = ln.interpolate(1.0, normalized=True)
            out.append({**b, "x": p.x, "y": p.y})
    return out


def lane_safe_capacity(width_m: float) -> float:
    return 1.3 * width_m * 3600.0


__all__ = ["Controls", "simulate", "answers", "bottlenecks", "bus_positions", "demand_per_min", "hhmm", "math"]
