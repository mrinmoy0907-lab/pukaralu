"""connected-zone chain model of the POC corridor (one live picture from parking to ghat).

Every 30 s: vehicles arrive on the NH-16 (Vijayawada) by the peak-day profile → queue at the OP entry → park (ECS) → their
pilgrims board APSRTC shuttles (each bus simulated) → IP → walk the pedestrian cells to Gowthami riverfront (Weidmann speed,
cell capacity = width × 1.3 p/m/s) → holding areas (batch release) → ghats (dip time) → egress → return shuttles →
vehicles leave. The ghat, holding and Gowthami riverfront densities drive the twin's zones, so cameras, heatmap and alerts see
the same crowd. Ghat flood (flood evacuation) and Shuttle incident (junction breakdown) act on this model through `controls`."""
import copy
import math

import numpy as np

from . import layout as LY
from .registers import v

TYPES = ["car", "2w", "auto", "bus"]
PCU = np.array([1.0, 0.5, 0.8, 2.2])
ECS = np.array([1.0, 0.25, 0.5, 3.5])
DAILY = np.array([v("D02"), v("D03"), v("D04"), v("D05")], float)
OCC = np.array([v("D06"), v("D07"), v("D08"), v("D09")], float)
# share of the day's corridor arrivals in each clock hour (Maha Pushkara Snanam: overnight travel for the early-morning Snanam)
PROFILE = np.array([5.2, 5.4, 5.6, 5.6, 5.4, 5.0, 4.6, 4.2, 3.8, 3.5, 3.2, 3.0, 2.8, 2.7, 2.7, 2.8, 3.0, 3.3, 3.6, 4.0, 4.4, 4.7, 4.9, 5.1])
PROFILE = PROFILE / PROFILE.sum()

GHATS = ["Z-SR", "Z-AY", "Z-GW"]
HOLDING = ["HA-S1", "HA-S2", "HA-S3"]
RELEASE_TO = {"HA-S1": ["Z-SR", "Z-AY"], "HA-S2": ["Z-GW"], "HA-S3": ["Z-AY", "Z-GW"]}
SECTOR = "Z-GS"
DEPT = {"nh": "Traffic Police", "op": "Traffic Police – Parking", "shuttle": "APSRTC", "ip": "Traffic Police – Parking",
        "walk": "Police – crowd control", "holding": "Police", "ghat": "Zone in-charge (Police)", "flood": "Disaster Management Cell"}
SPEED_FREE = v("P01")
JAM = 5.4
NH_CAP_PCU_H = (v("R01") + v("R08")) * v("R02")
OP_ENTRY_VEH_MIN = 44 * 60 / 15.0
BUS_CAP = v("S02")
BOARD_MIN, ALIGHT_MIN = 4.0, 2.5
OP_BAYS, IP_BAYS = 120, 100
# bus states
B_OPQ, B_TOIP, B_IPUN, B_IPLOAD, B_TOOP, B_OPUN, B_JUNC = 0, 1, 2, 3, 4, 5, 6


def weidmann(rho):
    rho = max(rho, 1e-3)
    if rho < 0.5:
        return 1.0
    return max(0.08, 1 - math.exp(-1.913 * (1 / rho - 1 / JAM)))


def hour_share(tsec_clock_h):
    h = tsec_clock_h % 24
    i = int(h)
    f = h - i
    return PROFILE[i] * (1 - f) + PROFILE[(i + 1) % 24] * f        # share per hour, smooth between hours


class Chain:
    def __init__(self, world):
        self.world = world
        L = LY.layout(world)
        self.route_len = [LY.length_m(L["shuttle_main"]["geom"]), LY.length_m(L["shuttle_alt"]["geom"])]
        self.alt_geom = None                   # Shuttle incident: the chosen detour replaces the alternate route for re-routed buses
        from shapely.geometry import Point
        from ..geo import to_xy
        main = L["shuttle_main"]["geom"]
        self.s_j1 = LY.chainage(main, L["j1"]["geom"].x, L["j1"]["geom"].y)[0]
        self.s_j0 = LY.chainage(main, L["j0"]["geom"].x, L["j0"]["geom"].y)[0]
        self.walk = [{"id": c[0], "name": c[1], "L": c[2], "W": c[3], "N": 0.0} for c in LY.WALK_CELLS]
        self.egress = [{"id": c[0], "name": c[1], "L": c[2], "W": c[3], "N": 0.0} for c in LY.EGRESS_CELLS]
        z = world.d["zones"]
        self.area = {k: max(z[k].get("net_area_m2", 0) + z[k].get("step_area_m2", 0), 100) for k in GHATS + HOLDING + [SECTOR] if k in z}
        from ..services import capacity as capsvc
        self.ghat_cap = {g: max(500, capsvc.zone_capacity(world, g)["capacity"]) for g in GHATS if g in z}
        self.hold_cap = {h: self.area[h] * v("H01") for h in HOLDING if h in z}
        self.gate_w = {g["zone_id"]: g["clear_width_m"] for g in world.d["gates"].values() if g["zone_id"] in GHATS + HOLDING}
        n = int(v("S01"))
        rng = np.random.default_rng(2027)
        self.bus = {"state": np.full(n, B_OPQ), "pos": np.zeros(n), "load": np.zeros(n), "timer": rng.uniform(0, 6, n),
                    "route": np.zeros(n, int), "dir": np.ones(n, int), "hold_until": np.zeros(n)}
        # spread the fleet along the cycle so the run starts in a steady state
        k = rng.integers(0, 5, n)
        self.bus["state"] = np.where(k == 0, B_OPQ, np.where(k == 1, B_TOIP, np.where(k == 2, B_IPLOAD, np.where(k == 3, B_TOOP, B_OPQ))))
        self.bus["pos"] = np.where(np.isin(self.bus["state"], [B_TOIP, B_TOOP]), rng.uniform(0, self.route_len[0], n),
                                   np.where(self.bus["state"] == B_IPLOAD, self.route_len[0], 0.0))
        self.s = {"nh": np.zeros(4), "nh_q": np.zeros(4), "op": np.zeros(4), "op_wait": 0.0, "op_back": 0.0, "away": np.zeros(4),
                  "ip_out": 0.0, "ip_back": 0.0, "hold": {h: 0.0 for h in self.hold_cap}, "ghat": {g: 0.0 for g in self.ghat_cap},
                  "safe": 0.0, "acc": np.zeros(4), "bg_acc": 0.0, "upstream_hold": np.zeros(4), "last_release": -1e9,
                  "released": {h: 0.0 for h in self.hold_cap}}
        self.op_cap = None
        self.controls = {"pause_holding": False, "pause_ip": False, "halt_shuttles": False, "nh_hold": False, "evacuate": {},
                         "alt_share": 0.0, "j1_delay_min": 0.0, "op_exit_blocked": False, "release_rate": None,
                         "ghat_closed": set(), "exit_extra_w": {}}
        self.flow = {}           # flows of the last step (per minute)
        self.hist = []           # (tsec, key figures) for trends
        self.t = None

    # ------------------------------------------------------------------ one step
    def step(self, tsec, clock_h, dt=0.5, noise=True, rng=None):
        s, c = self.s, self.controls
        rng = rng or np.random.default_rng(int(tsec) % 100000)
        f = {}
        # 1 arrivals on the NH
        share_min = hour_share(clock_h) / 60.0
        arr = DAILY * share_min * dt * (1 + (rng.normal(0, 0.04) if noise else 0))
        if c["nh_hold"]:                                   # VMS / police hold upstream of OP
            s["upstream_hold"] += arr
            arr = np.zeros(4)
        elif s["upstream_hold"].sum() > 0:                 # phased release
            rel = s["upstream_hold"] * min(1.0, (c["release_rate"] or 0.15) * dt)
            s["upstream_hold"] -= rel
            arr = arr + rel
        s["nh"] += arr
        f["nh_in_vpm"] = arr.sum() / dt
        # NH link: BPR travel time; vehicles reach the OP entry queue
        flow_pcu_h = (arr * PCU).sum() / dt * 60
        tt = v("R04") * (1 + 0.15 * (flow_pcu_h / NH_CAP_PCU_H) ** 4)    # BPR: minutes for the approach at 60 km/h
        s["nh_tt"], s["nh_vc"] = tt, flow_pcu_h / NH_CAP_PCU_H
        out = s["nh"] * min(1.0, dt / tt)
        s["nh"] -= out
        s["nh_q"] += out
        # 2 OP entry (capacity) and parking
        cap = OP_ENTRY_VEH_MIN * dt
        q = s["nh_q"].sum()
        enter = s["nh_q"] * (min(1.0, cap / q) if q > 0 else 0)
        if self.op_cap and (s["op"] * ECS).sum() >= self.op_cap:       # OP full: no entry
            enter = enter * 0.0
        s["nh_q"] -= enter
        s["op"] += enter
        pax_in = (enter * OCC).sum()
        s["away"] += enter * OCC
        drop = pax_in * (1 - v("D10")) / v("D10")                       # 5% drop-off / direct walk bypasses parking
        s["op_wait"] += pax_in
        f["op_in_vpm"] = enter.sum() / dt
        # who is in the crowd: pilgrims who came by vehicle vs drop-off walkers and Gowthami riverfront residents (4-h memory);
        # only the vehicle share of the returning crowd takes a vehicle out of OP
        decay = math.exp(-dt / 240.0)
        s["mix_v"] = s.get("mix_v", 0.0) * decay + pax_in
        s["mix_o"] = s.get("mix_o", 0.0) * decay + drop
        # 3 shuttles
        self._shuttles(dt, f)
        # 4 IP → pedestrian cells
        cells = self.walk
        if not c["pause_ip"]:
            first_cap = cells[0]["W"] * v("P02") * 60 * dt
            mv = min(s["ip_out"], first_cap, max(0.0, JAM * 0.9 * cells[0]["L"] * cells[0]["W"] - cells[0]["N"]))
            s["ip_out"] -= mv
            cells[0]["N"] += mv
            f["ip_exit_ppm"] = mv / dt
        else:
            f["ip_exit_ppm"] = 0.0
        cells[-1]["N"] += drop
        self._ctm(cells, dt)
        # last cell → holding areas (fill the emptiest first)
        last = cells[-1]
        sp = self._send(last, dt)
        free = {h: max(0.0, self.hold_cap[h] * 0.98 - s["hold"][h]) for h in ("HA-S1", "HA-S2") if h in self.hold_cap}
        tot_free = sum(free.values())
        mv = min(sp, tot_free)
        for h in free:
            if tot_free > 0:
                s["hold"][h] += mv * free[h] / tot_free
        last["N"] -= mv
        f["to_holding_ppm"] = mv / dt
        # background: Gowthami riverfront residents / devotees into HA-S3
        bg = v("D11") * v("D12") * hour_share(clock_h) / 60.0 * dt
        if "HA-S3" in s["hold"]:
            before = s["hold"]["HA-S3"]
            s["hold"]["HA-S3"] = min(self.hold_cap["HA-S3"], s["hold"]["HA-S3"] + bg)
            s["mix_o"] = s.get("mix_o", 0.0) + s["hold"]["HA-S3"] - before
        # 5 holding → ghats, batch release every H02 minutes
        f["release_ppm"] = 0.0
        if not c["pause_holding"] and tsec - s["last_release"] >= v("H02") * 60:
            s["last_release"] = tsec
            for h, gs in RELEASE_TO.items():
                if h not in s["hold"]:
                    continue
                room = sum(max(0.0, self.ghat_cap[g] * 0.92 - s["ghat"][g]) for g in gs if g in s["ghat"] and g not in c["ghat_closed"])
                gate = self.gate_w.get(h, 10) * v("P02") * 60 * v("H02")
                batch = min(s["hold"][h], room, gate)
                s["hold"][h] -= batch
                s["released"][h] = batch
                rooms = {g: max(0.0, self.ghat_cap[g] * 0.92 - s["ghat"][g]) for g in gs if g in s["ghat"] and g not in c["ghat_closed"]}
                rt = sum(rooms.values())
                for g in rooms:
                    if rt > 0:
                        s["ghat"][g] += batch * rooms[g] / rt
                f["release_ppm"] += batch / v("H02")
            s["release_rate"] = f["release_ppm"]
        if f["release_ppm"] == 0.0:
            f["release_ppm"] = 0.0 if c["pause_holding"] else s.get("release_rate", 0.0)     # average over the batch interval
        # 6 ghats: dip, then leave by the egress (or evacuate)
        dip = v("G02")
        to_egress = 0.0
        for g in s["ghat"]:
            occ = s["ghat"][g]
            ev = c["evacuate"].get(g)
            if ev:                                             # evacuation: exit capacity, straight to safe areas
                w = self.gate_w.get(g, 10) + c["exit_extra_w"].get(g, 0)
                rho = occ / self.area[g]
                out = min(occ, w * v("P02") * 60 * weidmann(rho) * dt)
                s["ghat"][g] -= out
                s["safe"] += out
                continue
            out = min(occ * dt / dip, self.gate_w.get(g, 10) * v("P02") * 60 * dt)
            s["ghat"][g] -= out
            to_egress += out
        self.egress[0]["N"] += to_egress
        f["ghat_out_ppm"] = to_egress / dt
        self._ctm(self.egress, dt)
        e_last = self.egress[-1]
        back = self._send(e_last, dt)
        e_last["N"] -= back
        s["ip_back"] += back
        # 7 safe areas disperse slowly back to IP after the alarm
        if s["safe"] > 0 and not c["evacuate"]:
            mv = s["safe"] * 0.02 * dt
            s["safe"] -= mv
            s["ip_back"] += mv
        self.flow = f
        self.t = tsec

    def _send(self, cell, dt):
        """Cell transmission sending flow: free-flow demand capped at capacity (a queue discharges at capacity;
        the congested Weidmann speed applies to walking times, not to the discharge of a queue)."""
        vel = SPEED_FREE * 60                                 # m/min
        return min(cell["N"] * min(1.0, vel * dt / cell["L"]), cell["W"] * v("P02") * 60 * dt)

    def _ctm(self, cells, dt):
        """Cell transmission for pedestrians: send = min(walking out, capacity), receive = space up to 90% of jam."""
        moves = []
        for a, b in zip(cells, cells[1:]):
            sd = self._send(a, dt)
            rc = max(0.0, JAM * 0.9 * b["L"] * b["W"] - b["N"])
            moves.append(min(sd, rc, b["W"] * v("P02") * 60 * dt))
        for (a, b), mv in zip(zip(cells, cells[1:]), moves):
            a["N"] -= mv
            b["N"] += mv
            a["flow_ppm"] = mv / dt

    def _shuttles(self, dt, f):
        b, s, c = self.bus, self.s, self.controls
        st = b["state"]
        L = np.array(self.route_len)[b["route"]]
        speed = v("S03") * 1000 / 60                               # m/min
        b["timer"] += dt
        # OP: boarding at the bays (first come first served), dispatch when full or after 4 min
        at_op = np.nonzero(st == B_OPQ)[0]
        loading = at_op[:OP_BAYS]
        boarded = 0.0
        if len(loading) and not c["op_exit_blocked"]:
            per_bus = BUS_CAP / BOARD_MIN * dt
            if not c["halt_shuttles"]:
                for i in loading:
                    take = min(BUS_CAP - b["load"][i], per_bus, s["op_wait"])
                    b["load"][i] += take
                    s["op_wait"] -= take
                    boarded += take
            ld, tm = b["load"][loading], b["timer"][loading]
            if c["halt_shuttles"]:                      # inbound halted: buses run empty to IP to bring pilgrims back
                go = loading[tm >= 2.0]
            else:                                       # dispatch when full, or ≥ 90% after 6 min, or anything after 12 min
                go = loading[(ld >= BUS_CAP - 0.5) | ((tm >= 6) & (ld >= 0.9 * BUS_CAP)) | ((tm >= 12) & (ld > 0))]
                # return demand: pilgrims waiting at IP that the buses already heading there cannot carry back →
                # send idle buses from OP (empty or part-loaded) so the return flow never stalls once arrivals drop
                inbound = int(((st == B_TOIP) | (st == B_JUNC) | (st == B_IPUN) | (st == B_IPLOAD)).sum())
                need = int(math.ceil(max(0.0, s["ip_back"] - inbound * BUS_CAP) / BUS_CAP))
                if need > 0:
                    idle = loading[(tm >= BOARD_MIN) & ~np.isin(loading, go)]
                    go = np.concatenate([go, idle[:need]])
            if len(go):
                alt = np.random.default_rng(int(self.t or 0) % 9973).random(len(go)) < c["alt_share"]
                b["route"][go] = alt.astype(int)
                st[go] = B_TOIP
                b["pos"][go] = 0.0
                b["timer"][go] = 0.0
        f["boarding_ppm"] = boarded / dt
        # moving towards IP (J1 delay on the main route)
        m = st == B_TOIP
        newpos = b["pos"] + speed * dt
        passing = m & (b["route"] == 0) & (b["pos"] < self.s_j1) & (newpos >= self.s_j1)
        back_pass = (st == B_TOOP) & (b["route"] == 0) & (b["pos"] > self.s_j1) & (b["pos"] - speed * dt <= self.s_j1)
        a = min(1.0, dt / 15)                                      # 15-min moving average of buses through J1 (per hour)
        s["j1_bph_in"] = (1 - a) * s.get("j1_bph_in", 0.0) + a * passing.sum() * 60 / dt
        s["j1_bph_out"] = (1 - a) * s.get("j1_bph_out", 0.0) + a * back_pass.sum() * 60 / dt
        s_x = c.get("inc_s") or self.s_j1                        # where the incident delays the buses (Shuttle incident site)
        cross = m & (b["route"] == 0) & (b["pos"] < s_x) & (newpos >= s_x) & (c["j1_delay_min"] > 0)
        b["pos"] = np.where(m, np.minimum(newpos, L), b["pos"])
        if cross.any():
            b["pos"][cross] = s_x
            st[cross] = B_JUNC
            b["hold_until"][cross] = (self.t or 0) + c["j1_delay_min"] * 60
        jm = st == B_JUNC
        rel = jm & (b["hold_until"] <= (self.t or 0))
        st[rel] = B_TOIP
        f["j1_held_buses"] = int(jm.sum())
        arr = (st == B_TOIP) & (b["pos"] >= L - 1)
        st[arr] = B_IPUN
        b["timer"][arr] = 0.0
        # IP: alight, then load returning pilgrims
        un = (st == B_IPUN) & (b["timer"] >= ALIGHT_MIN)
        s["ip_out"] += b["load"][un].sum()
        f["ip_arrive_ppm"] = b["load"][un].sum() / dt
        b["load"][un] = 0
        st[un] = B_IPLOAD
        b["timer"][un] = 0
        ipl = np.nonzero(st == B_IPLOAD)[0][:IP_BAYS]
        per_bus = BUS_CAP / BOARD_MIN * dt
        for i in ipl:
            take = min(BUS_CAP - b["load"][i], per_bus, s["ip_back"])
            b["load"][i] += take
            s["ip_back"] -= take
        ld, tm = b["load"][ipl], b["timer"][ipl]
        go = ipl[(ld >= BUS_CAP - 0.5) | ((tm >= BOARD_MIN) & (ld >= 0.7 * BUS_CAP)) | (tm >= 8)]
        st[go] = B_TOOP
        b["timer"][go] = 0
        m = st == B_TOOP
        b["pos"] = np.where(m, np.maximum(b["pos"] - speed * dt, 0), b["pos"])
        arr = m & (b["pos"] <= 1)
        st[arr] = B_OPUN
        b["timer"][arr] = 0
        un = (st == B_OPUN) & (b["timer"] >= ALIGHT_MIN)
        back = b["load"][un].sum()
        b["load"][un] = 0
        st[un] = B_OPQ
        b["timer"][un] = 0
        # pilgrims back at OP → their vehicles leave
        if back > 0 and s["away"].sum() > 0:
            share = s["away"] / s["away"].sum()
            mv, mo = s.get("mix_v", 0.0), s.get("mix_o", 0.0)
            ret = np.minimum(back * (mv / (mv + mo) if mv + mo > 0 else 1.0) * share, s["away"])
            s["away"] -= ret
            leave = np.minimum(ret / OCC, s["op"])
            s["op"] -= leave
            f["op_out_vpm"] = leave.sum() / dt
        else:
            f["op_out_vpm"] = 0.0

    # ------------------------------------------------------------------ read-outs
    def snapshot(self):
        s, b = self.s, self.bus
        st = b["state"]
        op_ecs = float((s["op"] * ECS).sum())
        out = {
            "nh": {"vehicles": int(s["nh"].sum() + s["nh_q"].sum()), "queue_veh": int(s["nh_q"].sum()),
                   "queue_km": round(float((s["nh_q"] * PCU).sum() * 7 / 1000 / v("R01")), 2), "upstream_hold": int(s["upstream_hold"].sum())},
            "op": {"vehicles": {k: int(x) for k, x in zip(TYPES, s["op"])}, "total": int(s["op"].sum()), "ecs": int(op_ecs),
                   "capacity_ecs": int(self.op_cap or 0), "pct": round(op_ecs / self.op_cap * 100, 1) if self.op_cap else None,
                   "pilgrims_waiting": int(s["op_wait"]), "pilgrims_back": int(s["op_back"])},
            "shuttle": {"fleet": int(len(st)), "loading_op": int((st == B_OPQ).sum()), "to_ip": int(((st == B_TOIP) | (st == B_JUNC)).sum()),
                        "at_ip": int(((st == B_IPUN) | (st == B_IPLOAD)).sum()), "to_op": int(((st == B_TOOP) | (st == B_OPUN)).sum()),
                        "held_j1": int((st == B_JUNC).sum()), "pilgrims_on_board": int(b["load"].sum())},
            "ip": {"pilgrims": int(s["ip_out"] + s["ip_back"]), "exiting": int(s["ip_out"]), "waiting_return": int(s["ip_back"]),
                   "buses": int(((st == B_IPUN) | (st == B_IPLOAD)).sum())},
            "walk": [{"id": c_["id"], "name": c_["name"], "people": int(c_["N"]), "density": round(c_["N"] / (c_["L"] * c_["W"]), 2),
                      "capacity_ppm": int(c_["W"] * v("P02") * 60), "speed_ms": round(SPEED_FREE * weidmann(c_["N"] / (c_["L"] * c_["W"])), 2),
                      "flow_ppm": int(c_.get("flow_ppm", 0)), "length_m": c_["L"], "width_m": c_["W"]} for c_ in self.walk],
            "egress": [{"id": c_["id"], "name": c_["name"], "people": int(c_["N"]), "density": round(c_["N"] / (c_["L"] * c_["W"]), 2),
                        "capacity_ppm": int(c_["W"] * v("P02") * 60)} for c_ in self.egress],
            "holding": {h: {"people": int(x), "capacity": int(self.hold_cap[h]), "pct": round(x / self.hold_cap[h] * 100, 1),
                            "last_batch": int(s["released"][h])} for h, x in s["hold"].items()},
            "ghats": {g: {"people": int(x), "capacity": int(self.ghat_cap[g]), "pct": round(x / self.ghat_cap[g] * 100, 1),
                          "density": round(x / self.area[g], 2)} for g, x in s["ghat"].items()},
            "safe": int(s["safe"]),
            "flows": {k: (round(x, 1) if isinstance(x, float) else x) for k, x in self.flow.items()},
            "controls": {k: (sorted(x) if isinstance(x, set) else x) for k, x in self.controls.items()},
        }
        out["in_system"] = int(s["op_wait"] + b["load"].sum() + s["ip_out"] + s["ip_back"] + sum(c_["N"] for c_ in self.walk + self.egress)
                               + sum(s["hold"].values()) + sum(s["ghat"].values()) + s["safe"])
        return out

    def bus_positions(self, world):
        """Lon/lat of every bus on the road (AVL feed)."""
        from shapely.geometry import LineString
        from ..geo import to_xy, to_ll
        L = LY.layout(world)
        lines = []
        for key in ("shuttle_main", "shuttle_alt"):
            g = self.alt_geom if key == "shuttle_alt" and getattr(self, "alt_geom", None) is not None else L[key]["geom"]
            lines.append(LineString([to_xy(x, y) for x, y in g.coords]))
        b = self.bus
        out = []
        for i in range(len(b["state"])):
            st = int(b["state"][i])
            ln = lines[int(b["route"][i])]
            p = ln.interpolate(min(b["pos"][i], ln.length))
            lon, lat = to_ll(p.x, p.y)
            out.append([round(lon, 6), round(lat, 6), st, int(b["load"][i]), int(b["route"][i]), f"MH15-BT-{4001 + i}"])
        return out

    def clone(self):
        c = copy.copy(self)
        c.s = copy.deepcopy(self.s)
        c.bus = {k: x.copy() for k, x in self.bus.items()}
        c.walk = copy.deepcopy(self.walk)
        c.egress = copy.deepcopy(self.egress)
        c.controls = copy.deepcopy(self.controls)
        c.flow = dict(self.flow)
        c.hist = []
        return c
