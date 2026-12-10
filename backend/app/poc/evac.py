"""M1: evacuation driven by the flood forecast; upstream cascade on the chain; crowd-pressure risk at the exits.

* Deadline: each ghat element must be empty ``safety_margin`` minutes before its P10 water arrival; the precinct
  is clear when the last person has passed an exit.
* Clearance (per minute): the ghat crowd climbs to the plaza (wide stairs: not limiting), then leaves through the exits
  that serve the ghat; each exit passes ``specific_flow x width x meter`` persons/min (0 when closed), shared between
  the ghats it serves in proportion to their remaining crowd; walk time to the exit added. P90 clearance uses flow
  -15 % and walking speed -20 %.
* Recommended trigger: the latest start time at which every element still clears with the margin (P90 vs P10).
* Corridor phases (10 min): holding-release lanes switch from entry to exit-only at the trigger; a corridor whose
  ghat-end plaza floods (P10) is closed.
* Crowd pressure P = rho x Var(v) at each exit mouth: rho = persons queued / semicircle of 15 m radius (cap 6 p/m2),
  sigma_v rises with density (stop-and-go above ~4 p/m2); flagged above the configured threshold (Helbing et al.).
* Cascade: the chain model (M0) is re-run with the upstream controls the plan needs - stop holding releases, hold IP
  alighting when holding fills, stop shuttle dispatch, hold the NH inflow at OP - each timed from the predicted fill.
"""
from __future__ import annotations

import math

import numpy as np

from . import chain
from .config import v

SEMI_AREA = math.pi * 15.0 ** 2 / 2.0
REACTION_MIN = 3.0


def sigma_v(rho: float) -> float:
    return 0.02 + 0.06 * min(max((rho - 2.0) / 3.0, 0.0), 1.0)


def pressure(rho: float) -> float:
    return rho * sigma_v(rho) ** 2


def _crowd_by_element(cfg: dict, persons: dict[str, float]) -> dict[str, dict[str, float]]:
    share = v(cfg, "ghats.occupancy_share")
    return {g: {k: persons.get(g, 0.0) * share.get(k, 0.0) for k in share} for g in persons}


def clearance(cfg: dict, persons: dict[str, float], start_min: float, gates: dict | None = None, *, flow_mult: float = 1.0,
              speed_mult: float = 1.0, horizon: int = 240) -> dict:
    """Minute-by-minute clearance from ``start_min``. ``gates``: {exit_id: 0..1 metering, 0 = closed}."""
    gates = gates or {}
    exits = cfg["evacuation"]["exits"]
    sf = float(v(cfg, "evacuation.specific_flow")) * flow_mult
    walk = float(v(cfg, "evacuation.walk_speed")) * speed_mult
    cap = {e["id"]: sf * e["width_m"] * 60.0 * float(gates.get(e["id"], 1.0)) for e in exits}
    rem = {g: float(x) for g, x in persons.items()}
    done_at = {g: None for g in rem}
    queue_series = []
    peak_q = {e["id"]: 0.0 for e in exits}
    walk_extra = {g: max([e["dist_m"] for e in exits if g in e["serves"] and cap[e["id"]] > 0] or [0]) / walk / 60.0 for g in rem}
    for m in range(horizon):
        t = start_min + REACTION_MIN + m
        # queue at each exit = share of each ghat's remaining crowd routed to it (by capacity)
        q = {e["id"]: 0.0 for e in exits}
        for g, r in rem.items():
            srv = [e for e in exits if g in e["serves"] and cap[e["id"]] > 0]
            tot = sum(cap[e["id"]] for e in srv)
            for e in srv:
                q[e["id"]] += r * cap[e["id"]] / tot if tot else 0.0
        for e in exits:
            peak_q[e["id"]] = max(peak_q[e["id"]], q[e["id"]])
        # discharge
        for e in exits:
            c = cap[e["id"]]
            if c <= 0 or q[e["id"]] <= 0:
                continue
            take = min(c, q[e["id"]])
            for g in e["serves"]:
                if g in rem and q[e["id"]] > 0:
                    srv = [x for x in exits if g in x["serves"] and cap[x["id"]] > 0]
                    tot = sum(cap[x["id"]] for x in srv)
                    part = rem[g] * (c / tot if tot else 0) / q[e["id"]] * take
                    rem[g] = max(rem[g] - part, 0.0)
        for g in rem:
            if rem[g] < 1 and done_at[g] is None:
                done_at[g] = round(t + walk_extra[g], 1)
        if m % 2 == 0:
            queue_series.append({"min": round(t, 1), **{f"q_{k}": round(x) for k, x in q.items()}, **{f"rem_{g}": round(r) for g, r in rem.items()}})
        if all(x is not None for x in done_at.values()):
            break
    return {"done_at": done_at, "peak_queue": peak_q, "series": queue_series, "capacity_ppm": cap,
            "unfinished": {g: round(r) for g, r in rem.items() if r >= 1}}


def plan(cfg: dict, fc: dict, persons: dict[str, float], *, start_min: float | None = None, gates: dict | None = None,
         now_min: float = 0.0) -> dict:
    """Evacuation plan on the flood forecast ``fc`` (flood.forecast) for the ghat crowd ``persons``."""
    margin = float(v(cfg, "flood.safety_margin_min"))
    els = fc["elements"]
    by_ghat: dict[str, list[dict]] = {}
    for e in els:
        by_ghat.setdefault(e["ghat"], []).append(e)
    order = [x["key"] for x in cfg["ghats"]["elements"]]
    crowd = _crowd_by_element(cfg, persons)
    ghat_w = {g: float(b - a) for g, (a, b) in cfg["ghats"]["ghat_x"].items()}

    def evaluate(t0: float) -> dict:
        p50 = clearance(cfg, persons, t0, gates)
        p90 = clearance(cfg, persons, t0, gates, flow_mult=0.85, speed_mult=0.8)
        rows, ok_all = [], True
        for g, lst in by_ghat.items():
            lst = sorted(lst, key=lambda e: order.index(e["key"]))
            below = 0.0
            stair = ghat_w.get(g, 100.0) * float(v(cfg, "evacuation.specific_flow")) * 60.0
            for e in lst:
                below += crowd.get(g, {}).get(e["key"], 0.0)
                if e["key"] == order[-1]:  # top level: clear when the ghat crowd has left through the exits
                    c50, c90 = p50["done_at"].get(g), p90["done_at"].get(g)
                else:  # lower levels: climb (wide stairs) - clear quickly after the reaction time
                    c50 = round(t0 + REACTION_MIN + below / max(stair, 1) + 12 / 1.0 / 60.0, 1)
                    c90 = round(t0 + REACTION_MIN * 1.5 + below / max(stair * 0.85, 1) + 12 / 0.8 / 60.0, 1)
                water = e["t_p10_min"]
                deadline = None if water is None else water - margin
                mg = None if (deadline is None or c90 is None) else round(deadline - c90, 1)
                ok = water is None or (c90 is not None and mg >= 0)
                ok_all &= ok
                rows.append({"element": e["id"], "ghat": g, "level": e["name"], "rl": e["rl"], "persons": round(crowd.get(g, {}).get(e["key"], 0.0)),
                             "water_p10_min": water, "water_p50_min": e["t_p50_min"], "deadline_min": deadline,
                             "clear_p50_min": c50, "clear_p90_min": c90, "margin_min": mg, "ok": ok, "depth_peak_m": e["depth_peak_m"]})
        return {"rows": rows, "ok": ok_all, "p50": p50, "p90": p90}

    # latest safe trigger: scan from now
    rec = None
    first_water = min([e["t_p10_min"] for e in els if e["t_p10_min"] is not None] or [None]) if any(e["t_p10_min"] is not None for e in els) else None
    for t0 in np.arange(now_min, (first_water or now_min + 240) + 1, 1.0):
        if evaluate(float(t0))["ok"]:
            rec = float(t0)
        else:
            break
    t_start = start_min if start_min is not None else (rec if rec is not None else now_min)
    ev = evaluate(t_start)
    # corridor phases
    phases = []
    plaza_flood = {g: next((e["t_p10_min"] for e in lst if e["key"] == order[-1]), None) for g, lst in by_ghat.items()}
    hz = int(max([x for x in plaza_flood.values() if x is not None] + [t_start + 90]))
    release_lanes = {"c_hw_south", "c_he_south"}
    for p0 in range(int(now_min), hz + 10, 10):
        row = {"from_min": p0, "to_min": p0 + 10, "corridors": {}}
        for e in cfg["evacuation"]["exits"]:
            floods = [plaza_flood.get(g) for g in e["serves"] if plaza_flood.get(g) is not None]
            if floods and p0 >= min(floods):
                st = "closed (flooded)"
            elif p0 >= t_start:
                st = "exit only"
            elif e["id"] in release_lanes:
                st = "entry (holding release)"
            else:
                st = "exit"
            if gates and gates.get(e["id"], 1.0) == 0:
                st = "closed (operator)"
            row["corridors"][e["id"]] = st
        phases.append(row)
    # pressure at exits
    pr = []
    for e in cfg["evacuation"]["exits"]:
        q = ev["p50"]["peak_queue"][e["id"]]
        rho = min(q / SEMI_AREA, 6.0)
        P = pressure(rho)
        pr.append({"exit": e["id"], "name": e["name"], "width_m": e["width_m"], "peak_queue": round(q), "density": round(rho, 2),
                   "pressure": round(P, 4), "risk": P >= float(v(cfg, "evacuation.pressure_threshold")),
                   "metered": float((gates or {}).get(e["id"], 1.0))})
    pr.sort(key=lambda x: -x["pressure"])
    clear90 = [x for x in ev["p90"]["done_at"].values() if x is not None]
    all_clear = max(clear90) if clear90 and len(clear90) == len(ev["p90"]["done_at"]) else None
    first_ok = min([r["margin_min"] for r in ev["rows"] if r["margin_min"] is not None] or [None]) if ev["rows"] else None
    return {"trigger_min": t_start, "recommended_trigger_min": rec, "latest_safe": rec, "rows": ev["rows"], "all_out_before_water": ev["ok"],
            "precinct_clear_p90_min": all_clear, "min_margin_min": first_ok, "phases": phases, "pressure": pr,
            "clearance_series": ev["p50"]["series"], "capacity_ppm": ev["p50"]["capacity_ppm"], "unfinished": ev["p90"]["unfinished"],
            "persons": {g: round(x) for g, x in persons.items()}, "margin_min": margin}


def cascade(cfg: dict, *, day_start_min: float, trigger_min: float, affected: list[str], alt: str | None = None,
            baseline_minutes: float = 900.0, t0_clock_min: float, flood_lines: dict | None = None) -> dict:
    """Upstream actions on the chain timed from the flood trigger. ``t0_clock_min``: minute of day of forecast minute 0."""
    offset = t0_clock_min - day_start_min  # chain minute of forecast minute 0
    trig = offset + trigger_min
    items = [{"kind": "release_stop", "target": g, "start_min": trig - 30, "end_min": 1e9} for g in affected]
    items += [{"kind": "ghat_closed", "target": g, "start_min": trig, "end_min": 1e9} for g in affected]
    if alt:
        items += [{"kind": "divert", "target": g, "value": alt, "start_min": trig - 30, "end_min": trig} for g in affected if g != alt]
    actions = [
        {"at_min": trig - 30, "action": "Stop holding releases to " + ", ".join(affected), "agency": "Police", "why": "ghats will be cleared"},
        {"at_min": trig, "action": "Stop bathing; PA + app evacuation message; all exits open, release lanes exit-only", "agency": "ICCC",
         "why": "latest safe trigger from the flood forecast"},
    ]
    base = chain.simulate(cfg, start_min=day_start_min, minutes=baseline_minutes)
    run = chain.simulate(cfg, start_min=day_start_min, minutes=baseline_minutes, controls=chain.Controls(items))
    # successive holds: holding full -> hold IP alighting; IP backlog -> stop shuttles; OP full -> hold NH inflow
    caps = run["params"]["holding_capacity"]

    def first(r, cond, after):
        return next((s for s in r["series"] if s["min"] >= after and cond(s)), None)

    s_hold = first(run, lambda s: any(s["holding_fill"][h] >= 0.9 for h in caps), trig - 30)
    if s_hold:
        items.append({"kind": "ip_alight", "value": 0, "start_min": s_hold["min"], "end_min": 1e9})
        actions.append({"at_min": s_hold["min"], "action": "Hold buses at Inner Parking (no alighting); hold walkers on the route",
                        "agency": "Traffic", "why": f"holding areas {max(s_hold['holding_fill'].values()):.0%} full"})
        run = chain.simulate(cfg, start_min=day_start_min, minutes=baseline_minutes, controls=chain.Controls(items))
        s_bus = first(run, lambda s: s["buses"]["to_ip"] > 0 and s["board_queue"] > 0 and s["buses"]["ip"] >= int(v(cfg, "ip.bays")), s_hold["min"])
        at = s_bus["min"] if s_bus else s_hold["min"] + 10
        items.append({"kind": "shuttle_dispatch", "value": 0, "start_min": at, "end_min": 1e9})
        actions.append({"at_min": at, "action": "Stop OP -> IP shuttle dispatch; buses wait at OP", "agency": "Traffic",
                        "why": "IP bays and route blocked by held buses"})
        run = chain.simulate(cfg, start_min=day_start_min, minutes=baseline_minutes, controls=chain.Controls(items))
    s_op = first(run, lambda s: s["op_fill"] >= 0.9, trig - 30)
    if s_op:
        items.append({"kind": "op_entry_factor", "value": 0.0, "start_min": s_op["min"], "end_min": 1e9})
        actions.append({"at_min": s_op["min"], "action": "Close OP entry; divert NH traffic at upstream checkpoints (VMS)", "agency": "Traffic",
                        "why": f"Outer Parking {s_op['op_fill']:.0%} full"})
        run = chain.simulate(cfg, start_min=day_start_min, minutes=baseline_minutes, controls=chain.Controls(items))
    for key, x in (flood_lines or {}).items():
        if x.get("crossed_at_min") is not None and key != "red_line_breach_cumec":
            actions.append({"at_min": offset + x["crossed_at_min"] - 30, "action": f"Declare the {x['label']} (forecast to pass {x['cumec']:,} m3/s); "
                            "no entry to the river-front", "agency": "Disaster Management / Collector", "why": "flood line forecast in 30 min"})
    # regional spillover: NH queue longer than the storage before the district boundary
    lanes = 3.0
    per_km = lanes * 140.0
    nh_km = float(v(cfg, "op.nh_storage_km", 6.0))
    s_sp = first(run, lambda s: s["nh_queue_veh"] / per_km >= nh_km, trig - 30)
    if s_sp:
        actions.append({"at_min": s_sp["min"] - 20, "action": "Divert inbound traffic at the district boundary / adjacent corridors; inform neighbouring districts",
                        "agency": "Traffic / Collectorate", "why": f"NH queue forecast to pass {nh_km:.0f} km (regional spillover)"})
    for a in actions:
        a["forecast_min"] = round(a["at_min"] - offset, 1)
        a["clock"] = chain.hhmm(day_start_min + a["at_min"])
    actions.sort(key=lambda a: a["at_min"])

    def pick(r):
        return [{"min": s["min"] - offset, "clock": s["clock"], "op_fill": s["op_fill"], "nh_queue_veh": s["nh_queue_veh"],
                 "board_queue": s["board_queue"], "holding": sum(s["holding"].values()), "nh_queue_km": round(s["nh_queue_veh"] / per_km, 2), "approach_queue": s["approach_queue"],
                 "ghats": sum(s["ghats"].values()), "buses_ip": s["buses"]["ip"], "buses_op": s["buses"]["op_wait"]}
                for s in r["series"] if offset - 30 <= s["min"] <= offset + 300]

    return {"actions": actions, "controls": items, "with_plan": pick(run), "baseline": pick(base)}
