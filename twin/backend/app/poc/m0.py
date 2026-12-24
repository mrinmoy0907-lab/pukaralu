"""M0 – baseline Snanam day on the POC corridor: runs the chain inside the live twin and answers the PoC questions.

Q1 how many vehicles and pilgrims are in OP, IP, holding areas and ghats now · Q2 how fast people move along the
chain and where queues form · Q3 which zone reaches capacity next and when · Q4 are shuttles, holding releases and
ghat slots keeping pace · Q5 which department must act. Plus the key deliverable: circulation map with flow
direction, safe capacity per zone / route, time to fill, and bottlenecks ranked."""
import logging

import numpy as np

from . import chain as CH
from . import layout as LY
from .registers import v

log = logging.getLogger("pdt.poc")
STEP_MIN = 0.5
WARM_H = 10.5                       # the twin starts 04:30; the corridor has been filling since 18:00


def init(world):
    """Create the chain, size OP from a baseline day, and warm it up to the twin's clock."""
    ch = CH.Chain(world)
    cap_doc = world.d.get("poc_meta", {}).get("op_cap")
    if cap_doc:
        ch.op_cap = cap_doc["value"]
    else:
        probe = ch.clone()
        peak = 0.0
        for k in range(int(24 * 60 / STEP_MIN)):                   # 18:00 → 18:00, no OP limit
            probe.step(k * 30, (18 + k * STEP_MIN / 60) % 24, noise=False)
            peak = max(peak, float((probe.s["op"] * CH.ECS).sum()))
        ch.op_cap = round(peak * 1.15, -2)
        world.d.setdefault("poc_meta", {})["op_cap"] = {"id": "op_cap", "value": ch.op_cap}
        world.save("poc_meta", world.d["poc_meta"]["op_cap"])
    t0 = world.tsec - int(WARM_H * 3600)
    h0 = world.hour() - WARM_H
    for k in range(int(WARM_H * 60 / STEP_MIN)):
        ch.step(t0 + k * 30, (h0 + k * STEP_MIN / 60) % 24)
    world.poc_chain = ch
    world.poc_zones = set(CH.GHATS + CH.HOLDING + [CH.SECTOR])
    world.poc_cache = {}
    couple(world)
    log.info("POC corridor chain ready: OP capacity %d ECS, %d buses", ch.op_cap, len(ch.bus["state"]))
    return ch


def couple(world):
    """Chain occupancy → twin ground truth for the POC zones (the cameras observe it like any other crowd)."""
    ch = world.poc_chain
    s = ch.s
    for g, occ in s["ghat"].items():
        world.truth[g] = occ / ch.area[g]
    for h, occ in s["hold"].items():
        world.holding_occ[h] = occ
        world.truth[h] = occ / ch.area[h]
    if CH.SECTOR in ch.area:
        walkers = ch.walk[-1]["N"] + ch.egress[0]["N"] + s["safe"] * 0.6
        world.truth[CH.SECTOR] = 0.08 + walkers / ch.area[CH.SECTOR]


def tick(world):
    ch = getattr(world, "poc_chain", None)
    if ch is None:
        return
    st = world.__dict__.get("poc_scn") or {}
    if not st.get("m1") and not st.get("m2"):        # no scenario running → no scenario control may stay on
        c = ch.controls
        if c["halt_shuttles"] or c["op_exit_blocked"] or c["pause_holding"] or c["pause_ip"] or c["nh_hold"] or c["evacuate"] or c["j1_delay_min"] \
                or c.get("ghat_closed") or c.get("exit_extra_w"):
            c.update(pause_holding=False, pause_ip=False, halt_shuttles=False, nh_hold=False, evacuate={}, exit_extra_w={}, ghat_closed=set(),
                     j1_delay_min=0.0, op_exit_blocked=False, alt_share=0.0, inc_s=None)
            log.info("corridor controls reset – no scenario is running")
    ch.step(world.tsec, world.hour())
    couple(world)
    snap = ch.snapshot()
    ch.hist.append((world.tsec, {"op_pct": snap["op"]["pct"], "op_wait": snap["op"]["pilgrims_waiting"],
                                 "ip": snap["ip"]["pilgrims"], "hold": sum(h["people"] for h in snap["holding"].values()),
                                 "ghats": sum(g["people"] for g in snap["ghats"].values()), "nh_q_km": snap["nh"]["queue_km"],
                                 "board_wait": _board_wait(ch, snap)}))
    del ch.hist[:-480]
    world.poc_cache["snap"] = snap
    if world.tick_n % 10 == 0 or "proj" not in world.poc_cache:
        world.poc_cache["proj"] = project(world)
        alerts(world, snap)


def _fleet_ppm(ch):
    """People per minute the shuttle fleet can carry OP → IP (round trip incl. boarding and alighting)."""
    ride = ch.route_len[0] / (v("S03") * 1000 / 60) + ch.controls.get("j1_delay_min", 0)
    return len(ch.bus["state"]) * CH.BUS_CAP / (2 * ride + 2 * (CH.BOARD_MIN + CH.ALIGHT_MIN))


def _board_wait(ch, snap):
    """Minutes a pilgrim joining the boarding queue now waits: the queue over the boarding rate. The rate is the measured
    one, but never below half the fleet's capacity – a minute with no bus at the bays is not a service rate."""
    rate = max(snap["flows"].get("boarding_ppm", 0), 0.5 * _fleet_ppm(ch), 1.0)
    return round(snap["op"]["pilgrims_waiting"] / rate, 1)


def project(world, minutes=180):
    """Q3: run a copy of the chain ahead on the planned arrivals – when does each node fill?"""
    ch = world.poc_chain.clone()
    nodes = {}
    keys = []
    t, h = world.tsec, world.hour()
    series = []
    for k in range(int(minutes / STEP_MIN)):
        ch.step(t + (k + 1) * 30, (h + (k + 1) * STEP_MIN / 60) % 24, noise=False)
        if k % 10 == 9:
            sn = ch.snapshot()
            row = {"min": int((k + 1) * STEP_MIN), "OP": sn["op"]["pct"]}
            for hid, x in sn["holding"].items():
                row[hid] = x["pct"]
            for gid, x in sn["ghats"].items():
                row[gid] = x["pct"]
            for c in sn["walk"]:
                row[c["id"]] = round(c["density"] / v("T03") * 100, 1)
            row["board_wait"] = _board_wait(ch, sn)
            row["nh_q_km"] = sn["nh"]["queue_km"]
            series.append(row)
    names = {"OP": "Outer Parking"} | {hid: world.d["zones"][hid]["name"] for hid in CH.HOLDING if hid in world.d["zones"]} | \
            {g: world.d["zones"][g]["name"] for g in CH.GHATS if g in world.d["zones"]} | {c[0]: c[1] for c in LY.WALK_CELLS}
    fill = []
    for key, nm in names.items():
        vals = [(r["min"], r.get(key)) for r in series if r.get(key) is not None]
        if not vals:
            continue
        now = vals[0][1]
        t90 = next((m for m, x in vals if x >= 90), None)
        t100 = next((m for m, x in vals if x >= 100), None)
        fill.append({"id": key, "name": nm, "now_pct": now, "peak_pct": max(x for _, x in vals), "min_to_90": t90, "min_to_100": t100,
                     "measure": "density vs alert limit" if key.startswith("W") else "occupancy"})
    fill.sort(key=lambda r: (r["min_to_90"] if r["min_to_90"] is not None else 1e9, -r["peak_pct"]))
    return {"minutes": minutes, "series": series, "fill": fill}


def answers(world):
    ch = world.poc_chain
    snap = world.poc_cache.get("snap") or ch.snapshot()
    proj = world.poc_cache.get("proj") or {"fill": [], "series": []}
    f = snap["flows"]
    z = world.d["zones"]
    # Q2 – speed along the chain
    walk_min = sum(c["length_m"] / max(c["speed_ms"], 0.05) / 60 for c in snap["walk"])
    ride = ch.route_len[0] / (v("S03") * 1000 / 60) + ch.controls["j1_delay_min"]
    held = sum(h["people"] for h in snap["holding"].values())
    stopped = None
    if held > 0 and f.get("release_ppm", 0) < 1:      # nothing is being let on to the ghats – say why instead of a huge wait
        c = ch.controls
        stopped = ("releases paused" if c.get("pause_holding") else "ghats closed" if c.get("ghat_closed")
                   else "ghats full" if all(g["pct"] >= 90 for g in snap["ghats"].values()) else None)
    if stopped:
        hold_wait = None
    elif held > 0 and f.get("release_ppm", 0) < 1:    # first batch not yet released: about one batch interval
        hold_wait = float(v("H02"))
    else:
        hold_wait = held / max(f.get("release_ppm", 0.1), 1)
    legs = [
        {"leg": "NH approach → OP entry", "minutes": round(ch.s.get("nh_tt", 6), 1), "note": f"v/c {ch.s.get('nh_vc', 0):.2f} on 3 lanes"},
        {"leg": "Queue at the OP entry", "minutes": round(snap["nh"]["queue_veh"] / max(f.get("op_in_vpm", 0), f.get("op_out_vpm", 0), 1), 1), "note": f"{snap['nh']['queue_veh']:,} vehicles · {snap['nh']['queue_km']} km"},
        {"leg": "Wait to board the shuttle at OP", "minutes": _board_wait(ch, snap), "note": f"{snap['op']['pilgrims_waiting']:,} pilgrims in the boarding queue"},
        {"leg": "Shuttle ride OP → IP", "minutes": round(ride, 1), "note": f"{ch.route_len[0] / 1000:.1f} km via J1" + (f" · J1 delay {ch.controls['j1_delay_min']:.0f} min" if ch.controls["j1_delay_min"] else "")},
        {"leg": "IP exit", "minutes": round(snap["ip"]["exiting"] / max(f.get("ip_exit_ppm", 1), 1), 1), "note": f"{snap['ip']['exiting']:,} waiting to leave IP"},
        {"leg": "Walk IP → Gowthami riverfront", "minutes": round(walk_min, 1), "note": "slowest cell " + min(snap["walk"], key=lambda c: c["speed_ms"])["name"]},
        {"leg": "Wait in holding areas", "minutes": None if hold_wait is None else round(hold_wait, 1),
         "note": f"releases to the ghats stopped ({stopped}) – {held:,} people held" if stopped else f"batch release every {v('H02')} min"},
        {"leg": "At the ghat (dip)", "minutes": v("G02"), "note": "Maha Pushkara Snanam dip time"},
    ]
    total = round(sum(l["minutes"] for l in legs if l["minutes"] is not None), 0)
    queues = [{"where": "OP entry (NH)", "size": f"{snap['nh']['queue_veh']:,} veh", "wait_min": legs[1]["minutes"]},
              {"where": "Shuttle boarding at OP", "size": f"{snap['op']['pilgrims_waiting']:,} pilgrims", "wait_min": legs[2]["minutes"]},
              {"where": "IP exit", "size": f"{snap['ip']['exiting']:,} pilgrims", "wait_min": legs[4]["minutes"]},
              {"where": "Return shuttles at IP", "size": f"{snap['ip']['waiting_return']:,} pilgrims", "wait_min": round(snap["ip"]["waiting_return"] / max(f.get("ip_arrive_ppm", 1), 1), 1)}]
    for c in snap["walk"]:
        if c["density"] >= 1.5:
            queues.append({"where": c["name"], "size": f"{c['people']:,} people · {c['density']} p/m²", "wait_min": None})
    # Q4 – keeping pace (per hour)
    demand_board = (f.get("op_in_vpm", 0)) * 60 * float(np.average(CH.OCC, weights=CH.DAILY))
    shuttle_cap = len(ch.bus["state"]) * CH.BUS_CAP / (2 * ride + 2 * (CH.BOARD_MIN + CH.ALIGHT_MIN)) * 60
    ghat_slots = sum(g["capacity"] for g in snap["ghats"].values()) / v("G02") * 60
    pace = [
        {"service": "APSRTC shuttles OP → IP", "supply_ph": int(shuttle_cap), "demand_ph": int(demand_board),
         "ok": shuttle_cap >= demand_board, "dept": CH.DEPT["shuttle"]},
        {"service": "Holding releases → ghats", "supply_ph": int(f.get("release_ppm", 0) * 60), "demand_ph": int(f.get("to_holding_ppm", 0) * 60),
         "ok": f.get("release_ppm", 0) >= f.get("to_holding_ppm", 0) * 0.9 or sum(h["pct"] for h in snap["holding"].values()) < 150, "dept": CH.DEPT["holding"]},
        {"service": "Ghat slots (dip capacity)", "supply_ph": int(ghat_slots), "demand_ph": int(f.get("release_ppm", 0) * 60),
         "ok": ghat_slots >= f.get("release_ppm", 0) * 60, "dept": CH.DEPT["ghat"]},
        {"service": "OP entry processing", "supply_ph": int(CH.OP_ENTRY_VEH_MIN * 60), "demand_ph": int(f.get("nh_in_vpm", 0) * 60),
         "ok": CH.OP_ENTRY_VEH_MIN >= f.get("nh_in_vpm", 0), "dept": CH.DEPT["op"]},
    ]
    # Q5 – who must act (open corridor alerts)
    acts = [{"alert": a["title"], "dept": a.get("owner_dept"), "status": a["status"], "id": a["id"]}
            for a in world.d["alerts"].values() if a.get("rule_id", "").startswith("POC-") and a["status"] in ("Detected", "Acknowledged", "Assigned", "Responding")]
    return {"q1": snap, "q2": {"legs": legs, "total_min": total, "queues": queues, "stopped": stopped}, "q3": proj["fill"][:8], "q4": pace, "q5": acts,
            "bottlenecks": bottlenecks(world, snap, proj)}


def bottlenecks(world, snap, proj):
    """Ranked by how close each element runs to its limit now and over the next 3 hours."""
    out = []
    for c in snap["walk"]:
        peak = max((r.get(c["id"], 0) for r in proj["series"]), default=0)
        out.append({"id": c["id"], "name": c["name"], "kind": "walking route", "now": f"{c['density']} p/m²",
                    "util": round(c["flow_ppm"] / max(c["capacity_ppm"], 1), 2), "peak_pct_of_limit": peak,
                    "capacity": f"{c['capacity_ppm']:,} people/min ({c['width_m']} m wide)", "dept": CH.DEPT["walk"]})
    op = snap["op"]
    out.append({"id": "OP", "name": "Outer Parking", "kind": "parking", "now": f"{op['pct']}%", "util": round((op["pct"] or 0) / 100, 2),
                "peak_pct_of_limit": max((r.get("OP", 0) for r in proj["series"]), default=0), "capacity": f"{op['capacity_ecs']:,} ECS", "dept": CH.DEPT["op"]})
    bw = _board_wait(world.poc_chain, snap)
    out.append({"id": "SHUTTLE", "name": "Shuttle boarding at OP", "kind": "shuttle", "now": f"{bw} min wait", "util": round(bw / v("T02"), 2),
                "peak_pct_of_limit": max((r.get("board_wait", 0) / v("T02") * 100 for r in proj["series"]), default=0),
                "capacity": f"{len(world.poc_chain.bus['state'])} buses × {CH.BUS_CAP}", "dept": CH.DEPT["shuttle"]})
    for hid, x in snap["holding"].items():
        out.append({"id": hid, "name": world.d["zones"][hid]["name"], "kind": "holding area", "now": f"{x['pct']}%", "util": round(x["pct"] / 100, 2),
                    "peak_pct_of_limit": max((r.get(hid, 0) for r in proj["series"]), default=0), "capacity": f"{x['capacity']:,} people", "dept": CH.DEPT["holding"]})
    for gid, x in snap["ghats"].items():
        out.append({"id": gid, "name": world.d["zones"][gid]["name"], "kind": "ghat", "now": f"{x['pct']}% · {x['density']} p/m²", "util": round(x["pct"] / 100, 2),
                    "peak_pct_of_limit": max((r.get(gid, 0) for r in proj["series"]), default=0), "capacity": f"{x['capacity']:,} people", "dept": CH.DEPT["ghat"]})
    fill = {f["id"]: f for f in proj.get("fill", [])}
    from ..engine import ops
    tasks = {a["rule_id"]: a for a in world.d["alerts"].values() if (a.get("rule_id") or "").startswith("POC-BN-") and a["status"] in ops.OPEN_STATES}
    for r in out:
        r["score"] = round(max(r["util"], r["peak_pct_of_limit"] / 100), 2)
        r["level"] = "Act" if r["score"] >= 0.85 else "Watch" if r["score"] >= 0.70 else "Normal"
        f = fill.get(r["id"]) or {}
        r["full_in_min"], r["to90_min"] = f.get("min_to_100"), f.get("min_to_90")
        r["action"] = ACTIONS[r["kind"]][0 if r["level"] == "Act" else 1]
        t = tasks.get(f"POC-BN-{r['id']}")
        r["task"] = {"id": t["id"], "status": t["status"], "dept": t.get("owner_dept")} if t else None
    out.sort(key=lambda r: -r["score"])
    for k, r in enumerate(out):
        r["rank"] = k + 1
    return out[:10]


# recommended action per bottleneck type: (when at / near the limit, while watching)
ACTIONS = {
    "walking route": ("Meter the IP exit and holding releases into this cell; marshals at the cell; open the parallel lane",
                      "Marshals on standby at the cell; keep one-way flow"),
    "parking": ("Divert NH arrivals to the next parking lot (VMS); open overflow bays", "Pre-alert overflow parking; VMS ready on the NH"),
    "shuttle": ("Add buses from the reserve; dispatch at 80% load", "Keep reserve buses at the OP depot"),
    "holding area": ("Release the next batch to the ghats or open the next holding area; stop inflow from IP", "Plan the next release slot"),
    "ghat": ("Hold releases to this ghat; announce 'dip and move'; route the next batch to a lighter ghat", "Watch dwell time; balance releases across ghats"),
}


def send_task(world, bid, user="operator"):
    """Turn a bottleneck row into a task for its department (one open task per bottleneck)."""
    from ..engine import ops
    from ..geo import to_xy
    snap = world.poc_cache.get("snap") or world.poc_chain.snapshot()
    proj = world.poc_cache.get("proj") or {"fill": [], "series": []}
    row = next((r for r in bottlenecks(world, snap, proj) if r["id"] == bid), None)
    if row is None:
        raise ValueError("Unknown bottleneck")
    if row["task"]:
        return world.d["alerts"][row["task"]["id"]]
    L = LY.layout(world)
    zone = bid if bid in world.d["zones"] else None
    if zone:
        xy = world.zone_center(zone)
    else:
        feats = {f["properties"].get("id"): f for f in LY.geojson(world)["features"] if f["properties"].get("role") == "cell"}
        from shapely.geometry import shape
        g = shape(feats[bid]["geometry"]) if bid in feats else L["op"]["geom"]
        c = g.centroid if g.geom_type != "Point" else g
        xy = to_xy(c.x, c.y)
    when = f" – full in {row['full_in_min']:.0f} min" if row.get("full_in_min") is not None else ""
    a = ops.create_alert(world, "corridor", f"{row['name']}: {row['action']}{when}", "High" if row["level"] == "Act" else "Medium",
                         zone_id=zone, x=xy[0], y=xy[1], rule_id=f"POC-BN-{bid}", owner_dept=row["dept"], playbook="PB-GENERIC",
                         extra={"bottleneck": bid, "load": row["score"], "now": row["now"]}, user=user)
    return a


def alerts(world, snap):
    """Early warning on the corridor – the same signals that would trigger M1 / M2 – routed to the owning department."""
    from ..engine import ops
    from ..geo import to_xy
    L = LY.layout(world)
    ch = world.poc_chain

    def at(role):
        g = L[role]["geom"]
        c = g.centroid if g.geom_type != "Point" else g
        return to_xy(c.x, c.y)
    checks = [("POC-OP", (snap["op"]["pct"] or 0) >= v("T01"), f"Outer Parking at {snap['op']['pct']}% – divert NH arrivals to the next OP", "High", CH.DEPT["op"], at("op")),
              ("POC-BOARD", _board_wait(ch, snap) >= v("T02"), f"Shuttle boarding wait {_board_wait(ch, snap):.0f} min at OP – add buses / meter OP entry", "Medium", CH.DEPT["shuttle"], at("op")),
              ("POC-NHQ", snap["nh"]["queue_km"] >= v("T06"), f"NH queue {snap['nh']['queue_km']} km at the OP entry", "Medium", CH.DEPT["nh"], at("nh_approach"))]
    for c in snap["walk"]:
        checks.append((f"POC-{c['id']}", c["density"] >= v("T03"), f"{c['name']}: {c['density']} p/m² – meter IP exit / open second lane", "High", CH.DEPT["walk"],
                       at("fob") if c["id"] == "W3" else at("bridge_in") if c["id"] == "W5" else at("walk_in")))
    for hid, x in snap["holding"].items():
        checks.append((f"POC-{hid}", x["pct"] >= v("T04"), f"{world.d['zones'][hid]['name']} at {x['pct']}% – release a batch or open the next area", "Medium", CH.DEPT["holding"],
                       world.zone_center(hid)))
    for gid, x in snap["ghats"].items():
        checks.append((f"POC-{gid}", x["pct"] >= v("T05"), f"{world.d['zones'][gid]['name']} at {x['pct']}% of capacity – hold releases to this ghat", "High", CH.DEPT["ghat"],
                       world.zone_center(gid)))
    for rid, cond, title, sev, dept, xy in checks:
        raise_or_clear(world, rid, cond, title, sev, dept, xy)


def raise_or_clear(world, rid, cond, title, sev, dept, xy, zone_id=None, extra=None):
    from ..engine import ops
    open_ = next((a for a in world.d["alerts"].values() if a.get("rule_id") == rid and a["status"] in ops.OPEN_STATES), None)
    if cond and open_ is None:
        return ops.create_alert(world, "corridor", title, sev, zone_id=zone_id, x=xy[0], y=xy[1], rule_id=rid, owner_dept=dept,
                                playbook="PB-GENERIC", extra=extra)
    if cond and open_ is not None and open_["status"] == "Resolved":       # came back during the hold period
        open_["status"], open_["normal_since"] = "Responding", None
        ops._hist(world, open_, "system", "Reopened", title)
        world.save("alerts", open_)
        return open_
    if not cond and open_ is not None and open_["status"] != "Resolved":
        open_["status"] = "Resolved"
        open_["resolved_tsec"] = world.tsec
        ops._hist(world, open_, "system", "Resolved", "Condition cleared on the corridor model")
        world.save("alerts", open_)
    return open_


def plain(o):
    """numpy → plain Python for JSON."""
    if isinstance(o, dict):
        return {k: plain(x) for k, x in o.items()}
    if isinstance(o, (list, tuple)):
        return [plain(x) for x in o]
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return plain(o.tolist())
    if isinstance(o, set):
        return sorted(o)
    return o
