"""M1 – 60-minute evacuation on top of the flood forecast.

For each ghat: people now (chain / CCTV), the deadline (earliest plausible flooding of its highest occupied level
minus the safety margin), exit capacity (clear width × 1.3 p/m/s × Weidmann factor) and the latest start. When the
latest start has passed, measures are added in order – emergency openings in the barricades, then the Gowthami riverfront road
switched from entry to exit (contraflow) – until every ghat clears in time. Upstream pauses (holding releases, IP
exit, shuttles to IP, NH VMS hold) are scheduled, and the whole plan is run forward on a copy of the corridor model
so the knock-on load on holding areas, IP, OP and the NH is visible (CONNECT). A stampede-like risk index flags
pinch points where the queue at an exit, or the crowd on the shrinking dry steps, gets too dense."""
import math

import numpy as np

from . import chain as CH
from .registers import v

EMERGENCY_OPENING_M = 6.0         # extra barricade opening per ghat (police-opened)
CONTRAFLOW_M = 12.0               # Gowthami riverfront road switched to exit: added width shared by Z-AY / Z-GW
QUEUE_DEPTH_M = 20.0              # depth of the waiting area in front of an exit


def _deadline(fc_ghat, now_rel):
    """Deadline (min, relative to scenario start) = earliest plausible flooding of the highest level people stand on."""
    occupied = [l for l in fc_ghat["levels"] if not l["wet_at_start"] and l.get("tiers")]
    floods = [l for l in occupied if l["t_flood_early"] is not None]
    if not floods:
        return None, None
    top = max(floods, key=lambda l: l["rl"])
    return top["t_flood_early"] - v("E03"), top


def plan(world, fc, now_rel, scn_start_tsec):
    ch = world.poc_chain
    snap = ch.snapshot()
    out = {"ghats": [], "measures": [], "pause": [], "switch": [], "gates": []}
    extra = {}
    for g in CH.GHATS:
        people = snap["ghats"][g]["people"]
        dl, top = _deadline(fc["ghats"][g], now_rel)
        base_w = ch.gate_w.get(g, 10)
        out["ghats"].append({"zone_id": g, "name": world.d["zones"][g]["name"], "people": people, "deadline_rel": dl,
                             "deadline_level": top["label"] if top else None, "exit_w": base_w})
    # add measures until every ghat can clear before its deadline (starting 5 min from now)
    start = now_rel + 5

    def need(gi, w):
        rho = gi["people"] / ch.area[gi["zone_id"]]
        cap = w * v("P02") * 60 * max(CH.weidmann(rho), 0.35)
        return v("E01") + gi["people"] / max(cap, 1) + 3
    for gi in out["ghats"]:
        gi["clear_min"] = round(need(gi, gi["exit_w"]), 1)
        if gi["deadline_rel"] is None:
            gi["latest_start_rel"] = None
            continue
        gi["latest_start_rel"] = round(gi["deadline_rel"] - gi["clear_min"], 1)
        if gi["latest_start_rel"] < start:
            w = gi["exit_w"] + EMERGENCY_OPENING_M
            extra[gi["zone_id"]] = EMERGENCY_OPENING_M
            out["measures"].append({"what": f"Open emergency barricade openings at {gi['name']} (+{EMERGENCY_OPENING_M:.0f} m)", "dept": "Police", "zone_id": gi["zone_id"]})
            if gi["deadline_rel"] - need(gi, w) < start and gi["zone_id"] in ("Z-AY", "Z-GW"):
                w += CONTRAFLOW_M / 2
                extra[gi["zone_id"]] += CONTRAFLOW_M / 2
                if not any("contraflow" in m["what"] for m in out["measures"]):
                    out["measures"].append({"what": "Switch the Gowthami riverfront road from entry to exit (contraflow) for Ayyappa Ghat and Gowthami Ghat", "dept": "Police – crowd control", "zone_id": None})
            gi["exit_w"] = w
            gi["clear_min"] = round(need(gi, w), 1)
            gi["latest_start_rel"] = round(gi["deadline_rel"] - gi["clear_min"], 1)
    starts = [gi["latest_start_rel"] for gi in out["ghats"] if gi["latest_start_rel"] is not None]
    evac_start = max(now_rel, min(starts) - 5) if starts else None           # 5 min buffer before the tightest ghat
    out["evac_start_rel"] = evac_start
    if evac_start is None:
        out["verdict"] = "No occupied ghat level floods within the forecast horizon – keep monitoring."
        out["all_clear"] = True                                                    # nothing to clear: everyone is safe
        return out
    # upstream pauses and corridor switching (relative minutes)
    out["pause"] = [
        {"at_rel": max(now_rel, evac_start - 15), "control": "pause_holding", "what": "Stop holding-area releases to the ghats", "dept": "Police"},
        {"at_rel": evac_start, "control": "pause_ip", "what": "Hold pilgrims at IP – no new walkers into the Gowthami riverfront corridor", "dept": "Traffic Police – Parking"},
        {"at_rel": evac_start + 10, "control": "halt_shuttles", "what": "Hold APSRTC shuttles at OP (IP filling)", "dept": "APSRTC"},
        {"at_rel": evac_start + 20, "control": "nh_hold", "what": "VMS on the NH-16 (Vijayawada): hold inbound vehicles upstream of OP", "dept": "Traffic Police"},
    ]
    out["switch"] = [
        {"at_rel": evac_start, "what": "Ghat gates G-08 / G-09 / G-10 → exit only", "dept": "Zone in-charge (Police)"},
        {"at_rel": evac_start, "what": "Holding release gates G-H1 / G-H2 → closed towards the ghats, open landward to receive evacuees", "dept": "Police"},
    ] + ([{"at_rel": evac_start, "what": "Gowthami riverfront road: entry → exit (contraflow)", "dept": "Police – crowd control"}]
         if any("contraflow" in m["what"] for m in out["measures"]) else [])
    out["extra_w"] = extra
    out.update(simulate(world, fc, now_rel, out))
    return out


def simulate(world, fc, now_rel, p, horizon=180):
    """Run the plan forward on a copy of the chain; ghats evacuate from evac_start, upstream pauses on schedule."""
    ch = world.poc_chain.clone()
    t0, h0 = world.tsec, world.hour()
    sched = sorted(p["pause"], key=lambda x: x["at_rel"])
    series = []
    risk = []
    cleared = {g: None for g in CH.GHATS}
    remaining_at_deadline = {}
    t_axis = np.array(fc["t_min"])
    for k in range(int(horizon / 0.5)):
        rel = now_rel + (k + 1) * 0.5
        for s_ in sched:
            if rel >= s_["at_rel"]:
                ch.controls[s_["control"]] = True
        if rel >= p["evac_start_rel"]:
            ch.controls["evacuate"] = {g: True for g in CH.GHATS}
            ch.controls["exit_extra_w"] = p.get("extra_w", {})
        before = {g: ch.s["ghat"][g] for g in CH.GHATS}
        ch.step(t0 + (k + 1) * 30, (h0 + (k + 1) * 0.5 / 60) % 24, noise=False)
        for g in CH.GHATS:
            if cleared[g] is None and ch.s["ghat"][g] < 25 and rel >= p["evac_start_rel"]:
                cleared[g] = rel
            gi = next(x for x in p["ghats"] if x["zone_id"] == g)
            if gi["deadline_rel"] is not None and g not in remaining_at_deadline and rel >= gi["deadline_rel"]:
                remaining_at_deadline[g] = int(ch.s["ghat"][g])
        if k % 4 == 3:
            sn = ch.snapshot()
            row = {"rel": rel, "IP": sn["ip"]["pilgrims"], "OP_pct": sn["op"]["pct"], "op_wait": sn["op"]["pilgrims_waiting"],
                   "nh_hold": sn["nh"]["upstream_hold"], "safe": sn["safe"], "holding": sum(h["people"] for h in sn["holding"].values())}
            for g in CH.GHATS:
                row[g] = sn["ghats"][g]["people"]
                # dry area left: flooded levels removed (P50 timing) → crowd compaction on the steps still dry
                levels = fc["ghats"][g]["levels"]
                dry = [l for l in levels if l.get("tiers") and (l["t_flood_min"] is None or l["t_flood_min"] > rel)]
                frac = len(dry) / max(1, len([l for l in levels if l.get("tiers")]))
                area = ch.area[g] * max(frac, 0.05)
                dens = sn["ghats"][g]["people"] / area
                gi = next(x for x in p["ghats"] if x["zone_id"] == g)
                exit_w = gi["exit_w"]
                cap = exit_w * v("P02") * 60
                evac_now = rel >= p["evac_start_rel"]
                q_dens = min(5.4, (sn["ghats"][g]["people"] if evac_now else 0) / (exit_w * QUEUE_DEPTH_M)) if evac_now else 0
                demand_ratio = (sn["ghats"][g]["people"] / 10) / max(cap, 1) if evac_now else 0      # everyone wants out within 10 min
                row[g + "_dens"] = round(dens, 2)
                idx = max(0.0, (max(dens, q_dens) - 2.0) / (CH.JAM - 2.0))
                flag = (max(dens, q_dens) >= 4.0 and (demand_ratio >= 1.2 or dens >= 4.0))
                if flag:
                    risk.append({"rel": rel, "zone_id": g, "density": round(max(dens, q_dens), 2), "ratio": round(demand_ratio, 2),
                                 "where": "exit queue" if q_dens >= dens else "dry steps (compaction)"})
                row[g + "_risk"] = round(idx, 2)
            series.append(row)
    for gi in p["ghats"]:
        gi["cleared_rel"] = cleared[gi["zone_id"]]
        gi["left_at_deadline"] = remaining_at_deadline.get(gi["zone_id"], 0)
        gi["ok"] = gi["deadline_rel"] is None or (gi["cleared_rel"] is not None and gi["cleared_rel"] <= gi["deadline_rel"])
        gi["margin_min"] = round(gi["deadline_rel"] - gi["cleared_rel"], 1) if gi["deadline_rel"] is not None and gi["cleared_rel"] is not None else None
    all_ok = all(gi["ok"] for gi in p["ghats"])
    peaks = {k: max((r[k] for r in series), default=0) for k in ("IP", "OP_pct", "op_wait", "nh_hold", "holding")}
    verdict = ("Yes – every ghat is clear before the predicted water arrives" if all_ok else
               "No – " + ", ".join(f"{gi['name']} ({gi['left_at_deadline']:,} people left)" for gi in p["ghats"] if not gi["ok"]))
    return {"series": series, "risk": risk[:40], "all_clear": all_ok, "verdict": verdict, "cascade_peaks": peaks}
