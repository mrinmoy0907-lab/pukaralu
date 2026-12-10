"""Scenario runners (M0 baseline day, M1 flood + evacuation, M2 junction incident), the six-stage walkthrough
(DETECT -> CONNECT -> FORESEE -> AI ENGINE -> ENABLE -> ACT), and one-at-a-time sensitivity with action flips.

Every runner takes the corridor config plus an input dict and returns ``kpis`` (numbers the sensitivity analysis
tracks) and ``decision`` (the recommendation whose change counts as an action flip)."""
from __future__ import annotations

import copy

from . import chain, evac, flood, junction
from .config import PocError, apply_whatif, assumptions, v

STAGES = ["DETECT", "CONNECT", "FORESEE", "AI ENGINE", "ENABLE", "ACT"]

M0_DEFAULT = {"start_min": 180, "minutes": 900, "now_min": 540}
M1_DEFAULT = {"rain_mm": 110, "rain_h": 3, "rain_start_min": 0, "releases": [{"at_min": 15, "cumec": 1500}, {"at_min": 45, "cumec": 2400}],
              "horizon_min": 300, "t0_clock_min": 420, "persons": None, "gates": None, "trigger_min": None, "day_start_min": 180}
M2_DEFAULT = {"arm": "S", "lanes_blocked": 2, "kind": "breakdown", "location": "approach", "start_clock_min": 600, "alt": None,
              "actions": None, "day_start_min": 180}


def defaults(cfg: dict, sc: str) -> dict:
    """Scenario defaults; a site config (or an issued override) may adjust them under ``scenario_defaults``."""
    base = {"m0": M0_DEFAULT, "m1": M1_DEFAULT, "m2": M2_DEFAULT}[sc]
    return {**copy.deepcopy(base), **copy.deepcopy((cfg.get("scenario_defaults") or {}).get(sc) or {})}


def _inp(default: dict, inp: dict | None) -> dict:
    out = copy.deepcopy(default)
    out.update({k: x for k, x in (inp or {}).items() if x is not None or k in ("persons", "gates", "trigger_min", "actions", "alt")})
    return out


# ---------------------------------------------------------------- M0
def run_m0(cfg: dict, inp: dict | None = None, *, light: bool = False) -> dict:
    p = _inp(defaults(cfg, "m0"), inp)
    controls = chain.Controls(items=list(p.get("controls") or []))
    run = chain.simulate(cfg, start_min=float(p["start_min"]), minutes=float(p["minutes"]), controls=controls)
    now = float(p["now_min"]) - float(p["start_min"])
    ans = chain.answers(cfg, run, now)
    bn = chain.bottlenecks(cfg, run)
    s = run["series"]
    kpis = {"op_fill_peak": max(x["op_fill"] for x in s), "holding_fill_peak": max(max(x["holding_fill"].values()) for x in s),
            "ghat_fill_peak": max(max(x["ghat_fill"].values()) for x in s), "board_queue_peak": max(x["board_queue"] for x in s),
            "nh_queue_peak": max(x["nh_queue_veh"] for x in s), "walk_min_peak": max(x["walk_min"] for x in s),
            "top_bottleneck_ratio": bn[0]["peak_ratio"] if bn else 0.0}
    decision = bn[0]["id"] if bn else None
    out = {"input": p, "kpis": {k: round(float(x), 3) for k, x in kpis.items()}, "decision": decision, "bottlenecks": bn}
    if light:
        return out
    out.update({"series": s, "answers": ans, "params": run["params"], "totals": run["totals"]})
    return out


# ---------------------------------------------------------------- M1
def run_m1(cfg: dict, inp: dict | None = None, *, light: bool = False, live_persons: dict | None = None) -> dict:
    p = _inp(defaults(cfg, "m1"), inp)
    fc = flood.forecast(cfg, p, members=20 if light else None)
    persons = p.get("persons") or live_persons or _ghat_crowd_from_chain(cfg, float(p["t0_clock_min"]))
    plan = evac.plan(cfg, fc, persons, start_min=p.get("trigger_min"), gates=p.get("gates"))
    affected = sorted({r["ghat"] for r in plan["rows"] if r["water_p10_min"] is not None})
    kpis = {"q_peak": fc["q_peak"], "latest_safe_trigger_min": plan["recommended_trigger_min"] if plan["recommended_trigger_min"] is not None else -1,
            "min_margin_min": plan["min_margin_min"] if plan["min_margin_min"] is not None else 0, "clear_p90_min": plan["precinct_clear_p90_min"] or 0,
            "max_exit_pressure": plan["pressure"][0]["pressure"] if plan["pressure"] else 0}
    first = min([e["t_p10_min"] for e in fc["elements"] if e["t_p10_min"] is not None] or [None]) if any(e["t_p10_min"] for e in fc["elements"]) else None
    decision = {"evacuate": bool(affected), "all_out": plan["all_out_before_water"],
                "trigger_band": None if plan["recommended_trigger_min"] is None else int(plan["recommended_trigger_min"] // 15)}
    out = {"input": p, "kpis": kpis, "decision": decision, "affected": affected, "first_water_p10_min": first}
    if light:
        return out
    alt = None
    cas = None
    if affected:
        cas = evac.cascade(cfg, day_start_min=float(p["day_start_min"]), trigger_min=plan["trigger_min"], affected=affected, alt=alt,
                           t0_clock_min=float(p["t0_clock_min"]), flood_lines=fc.get("flood_lines"))
    out.update({"forecast": fc, "plan": plan, "cascade": cas, "calibration": flood.calibration(cfg), "persons": persons})
    return out


def _ghat_crowd_from_chain(cfg: dict, clock_min: float) -> dict:
    run = chain.simulate(cfg, start_min=180, minutes=max(clock_min - 180, 10))
    last = run["series"][-1]
    return {g: float(x) for g, x in last["ghats"].items()}


# ---------------------------------------------------------------- M2
def run_m2(cfg: dict, inp: dict | None = None, *, light: bool = False) -> dict:
    p = _inp(defaults(cfg, "m2"), inp)
    inc = {"arm": p["arm"], "lanes_blocked": int(p["lanes_blocked"]), "kind": p["kind"], "location": p["location"], "start_min": 0.0}
    if light:
        no = junction.simulate(cfg, inc, [])
        acts = p.get("actions")
        plan = junction.simulate(cfg, inc, acts if acts is not None else junction.default_actions(cfg, 0.0, alt=p.get("alt")))
        kpis = {"max_queue_m": no["max_queue_m"][p["arm"]], "delay_pcu_h": no["delay_pcu_h"], "normal_at_min": no["normal_at_min"] or 999,
                "plan_max_queue_m": plan["max_queue_m"][p["arm"]], "plan_delay_pcu_h": plan["delay_pcu_h"]}
        decision = {"spill_upstream": no["spillback"]["upstream_min"] is not None, "spill_op": no["spillback"]["op_exit_min"] is not None,
                    "plan_spill_upstream": plan["spillback"]["upstream_min"] is not None}
        return {"input": p, "kpis": kpis, "decision": decision}
    pb = junction.playbook(cfg, inc, alt=p.get("alt"))
    if p.get("actions") is not None:
        pb["with_plan"] = junction.simulate(cfg, inc, p["actions"])
    no, plan = pb["no_action"], pb["with_plan"]
    # upstream effect on the chain: buses delayed at J1, OP exit stalled while the queue reaches it
    start = float(p["start_clock_min"]) - float(p["day_start_min"])
    horizon = max(360.0, start + 300.0)
    base = chain.simulate(cfg, start_min=float(p["day_start_min"]), minutes=horizon)
    effects = {}
    for name, r in (("no_action", no), ("with_plan", plan)):
        cc = junction.chain_controls(cfg, r, chain_start_min=start)
        items = list(cc["items"])
        if name == "with_plan" and any(a["id"] == "hold_op" for a in r["actions"]):
            st = start + next(a["start_min"] for a in r["actions"] if a["id"] == "hold_op")
            clear = start + r["incident"]["clear_at_min"]
            steps = list(v(cfg, "release.steps"))
            items.append({"kind": "shuttle_dispatch", "value": 0.5, "start_min": st, "end_min": clear})
            for k, f in enumerate(steps):
                items.append({"kind": "op_entry_factor", "value": f, "start_min": clear + 10 * k, "end_min": clear + 10 * (k + 1)})
        cr = chain.simulate(cfg, start_min=float(p["day_start_min"]), minutes=horizon, controls=chain.Controls(items=items, j1_delay=cc["j1_delay"]))
        effects[name] = _chain_effect(base, cr, start)
    kpis = {"max_queue_m": no["max_queue_m"][p["arm"]], "delay_pcu_h": no["delay_pcu_h"], "plan_max_queue_m": plan["max_queue_m"][p["arm"]],
            "plan_delay_pcu_h": plan["delay_pcu_h"]}
    decision = {"spill_upstream": no["spillback"]["upstream_min"] is not None, "spill_op": no["spillback"]["op_exit_min"] is not None}
    return {"input": p, "kpis": kpis, "decision": decision, "playbook": pb, "chain_effect": effects,
            "junction": {"arms": cfg["junction"]["arms"], "phases": cfg["junction"]["phases"], "cycle_s": no["base_cycle_s"]}}


def _chain_effect(base: dict, run: dict, start: float) -> dict:
    rows = []
    for b, r in zip(base["series"], run["series"]):
        if start - 10 <= r["min"] <= start + 240:
            rows.append({"min": round(r["min"] - start, 1), "clock": r["clock"], "board_queue": r["board_queue"], "board_queue_base": b["board_queue"],
                         "buses_held_j1": r["buses_held_j1"], "op_fill": r["op_fill"], "op_fill_base": b["op_fill"],
                         "holding": round(sum(r["holding"].values())), "holding_base": round(sum(b["holding"].values())),
                         "nh_queue_veh": r["nh_queue_veh"], "nh_queue_base": b["nh_queue_veh"]})
    peak = max(rows, key=lambda x: x["board_queue"] - x["board_queue_base"]) if rows else None
    return {"series": rows, "max_extra_board_queue": (peak["board_queue"] - peak["board_queue_base"]) if peak else 0,
            "max_buses_held": max([x["buses_held_j1"] for x in rows] or [0]),
            "max_extra_nh_queue": max([x["nh_queue_veh"] - x["nh_queue_base"] for x in rows] or [0])}


KPI_DEFAULT = {"m0": "op_fill_peak", "m1": "latest_safe_trigger_min", "m2": "max_queue_m"}
RUNNERS = {"m0": run_m0, "m1": run_m1, "m2": run_m2}
PREFIXES = {"m0": ("demand.", "op.", "shuttle.", "ip.", "holding.", "ghats."), "m1": ("flood.", "evacuation.", "ghats."),
            "m2": ("junction.", "release.")}


def run(cfg: dict, scenario: str, inp: dict | None = None, whatif: dict | None = None, **kw) -> dict:
    if scenario not in RUNNERS:
        raise PocError(f"unknown scenario {scenario}")
    c = apply_whatif(cfg, whatif)
    out = RUNNERS[scenario](c, inp, **kw)
    out["whatif"] = whatif or {}
    return out


# ---------------------------------------------------------------- sensitivity
def _scalar_paths(cfg: dict, scenario: str) -> list[dict]:
    out = []
    for a in assumptions(cfg):
        if not a["path"].startswith(PREFIXES[scenario]):
            continue
        if isinstance(a["value"], (int, float)) and not isinstance(a["value"], bool) and a["value"] != 0:
            out.append(a)
        elif isinstance(a["value"], dict):
            for k, x in a["value"].items():
                if isinstance(x, (int, float)) and not isinstance(x, bool) and x != 0:
                    out.append({**a, "path": f"{a['path']}.{k}", "value": x})
    out.sort(key=lambda a: -(a.get("sens") or 0))
    return out


def sensitivity(cfg: dict, scenario: str, inp: dict | None = None, *, delta: float = 0.2, kpi: str | None = None, paths: list[str] | None = None,
                limit: int = 14) -> dict:
    base = run(cfg, scenario, inp, light=True)
    kpi = kpi or KPI_DEFAULT.get(scenario) or next(iter(base["kpis"]))
    cands = _scalar_paths(cfg, scenario)
    if paths:
        cands = [a for a in cands if a["path"] in paths]
    cands = cands[:limit]
    rows = []
    for a in cands:
        r = {"path": a["path"], "value": a["value"], "unit": a["unit"], "source": a["source"], "flips": []}
        for sgn, tag in ((-1, "low"), (1, "high")):
            val = a["value"] * (1 + sgn * delta)
            if isinstance(a["value"], int):
                val = round(val)
            try:
                o = run(cfg, scenario, inp, {a["path"]: val}, light=True)
            except PocError:
                continue
            r[tag] = o["kpis"].get(kpi)
            r[f"{tag}_input"] = val
            if o["decision"] != base["decision"]:
                r["flips"].append({"side": tag, "decision": o["decision"]})
        lo, hi = r.get("low"), r.get("high")
        r["swing"] = abs((hi or 0) - (lo or 0))
        rows.append(r)
    rows.sort(key=lambda r: -r["swing"])
    return {"scenario": scenario, "kpi": kpi, "base": base["kpis"].get(kpi), "base_kpis": base["kpis"], "base_decision": base["decision"],
            "delta": delta, "rows": rows, "kpis_available": list(base["kpis"]),
            "method": f"One-at-a-time: each register value x (1 -/+ {delta:.0%}); the KPI and the recommended decision are re-computed. "
                      "An action flip is a change of the recommended decision."}


# ---------------------------------------------------------------- walkthrough (six stages)
def walkthrough(cfg: dict, scenario: str, res: dict, feeds_meta: list[dict] | None = None) -> list[dict]:
    st = _walk(cfg, scenario, res, feeds_meta)
    cr = res.get("crowd")
    if cr and not cr.get("error"):
        runs = [cr] if "summary" in cr else [x for x in cr.values() if isinstance(x, dict) and "summary" in x]
        ai = next(x for x in st if x["stage"] == "AI ENGINE")
        ai["what"] += "; precinct crowd simulation (CTM / JuPedSim) on the pedestrian zone"
        ai["result"] = {**(ai["result"] if isinstance(ai["result"], dict) else {"steps": ai["result"]}),
                        "crowd_sim": [{"max_density_ppm2": r["summary"]["max_density_ppm2"], "max_zone": r["summary"]["max_zone"],
                                       "clearance_s": r["summary"]["clearance_time_s"], "pinch_points": [b["near"] for b in r["bottlenecks"][:3]]}
                                      for r in runs]}
    if scenario == "m0" and res.get("regional"):
        st[1]["result"] = {**st[1]["result"], "regional_nodes": {n["node"]: n["total"] for n in res["regional"]["nodes"]},
                           "poc_corridor_vehicles": res["regional"]["poc_corridor"]["vehicles"] if res["regional"]["poc_corridor"] else None}
    return st


def _walk(cfg: dict, scenario: str, res: dict, feeds_meta: list[dict] | None = None) -> list[dict]:
    fm = feeds_meta or []

    def feeds(*keys):
        return [f"{f['name']} ({f['tag']}, seed {f['seed']})" for f in fm if f["key"] in keys]

    if scenario == "m0":
        a = res["answers"]
        bn = res["bottlenecks"][:3]
        return [
            {"stage": "DETECT", "what": "Counts per node of the chain", "inputs": feeds("nh_counts", "op_occupancy", "ip_occupancy", "shuttle_avl", "wifi_ble"),
             "result": {n["id"]: n.get("persons") if n.get("persons") is not None else n.get("vehicles") for n in a["q1_counts"]}},
            {"stage": "CONNECT", "what": "Feeds fused on one clock; OP -> shuttle -> IP -> walk -> holding -> ghat as one stock-flow chain",
             "result": {"legs": len(a["q2_legs"])}},
            {"stage": "FORESEE", "what": "Time to capacity per node (Q3)", "result": a["q3_time_to_capacity"]},
            {"stage": "AI ENGINE", "what": "Throughput vs demand per link (Q4); ranked bottlenecks (Q5)",
             "result": {"keeping_pace": a["q4_keeping_pace"], "bottlenecks": bn}},
            {"stage": "ENABLE", "what": "Circulation map with capacities, time-to-fill and bottleneck ranks",
             "result": {"map": "circulation.geojson / circulation.pdf"}},
            {"stage": "ACT", "what": "Pre-emptive actions on the top bottlenecks",
             "result": [{"node": b["name"], "action": _m0_action(b["id"])} for b in bn]},
        ]
    if scenario == "m1":
        fc, plan, cas = res["forecast"], res["plan"], res["cascade"]
        return [
            {"stage": "DETECT", "what": "Rain, dam release and river stage", "inputs": feeds("rainfall", "dam_release", "river_stage"),
             "result": {"q_peak_cumec": fc["q_peak"], "q_peak_min": fc["q_peak_min"]}},
            {"stage": "CONNECT", "what": "Live crowd per ghat element from the twin / chain", "inputs": feeds("wifi_ble", "op_occupancy"),
             "result": res["persons"]},
            {"stage": "FORESEE", "what": "Water arrival per ghat element (P10/P50/P90)",
             "result": [{k: e[k] for k in ("id", "t_p10_min", "t_p50_min", "t_p90_min", "p_flood")} for e in fc["elements"]]},
            {"stage": "AI ENGINE", "what": "Latest safe trigger; clearance vs water arrival; exit pressure",
             "result": {"trigger_min": plan["trigger_min"], "all_out_before_water": plan["all_out_before_water"],
                        "min_margin_min": plan["min_margin_min"], "pressure_top": plan["pressure"][:2]}},
            {"stage": "ENABLE", "what": "Corridor phasing every 10 minutes; upstream cascade", "result": {"phases": len(plan["phases"])}},
            {"stage": "ACT", "what": "Timed actions by agency", "result": (cas or {}).get("actions", [])},
        ]
    pb = res["playbook"]
    return [
        {"stage": "DETECT", "what": "Stalled bus / blocked lanes at J1", "inputs": feeds("shuttle_avl", "nh_counts"),
         "result": res["input"] | {"capacity_left": pb["no_action"]["incident"]["factor"]}},
        {"stage": "CONNECT", "what": "Junction arms, lane groups, signal plan, upstream links to J2 and OP", "result": {"arms": len(res["junction"]["arms"])}},
        {"stage": "FORESEE", "what": "Queues and spillback without action (clearance ensemble)", "result": pb["ensemble_no_action"]},
        {"stage": "AI ENGINE", "what": "Playbook steps re-simulated, alternate routes", "result": {"steps": pb["steps"], "alternates": pb["alternates"]}},
        {"stage": "ENABLE", "what": "Effect upstream on shuttles and OP", "result": {k: {x: y for x, y in e.items() if x != "series"} for k, e in res["chain_effect"].items()}},
        {"stage": "ACT", "what": "Traffic-police playbook with timings", "result": [{"min": s["start_min"], "action": s["label"], "agency": s["agency"]} for s in pb["steps"]]},
    ]


def _m0_action(node: str) -> str:
    acts = {"op": "Open overflow parking; meter the NH inflow with VMS", "shuttle": "Add buses or shorten the cycle (bus priority at J1)",
            "op_entry": "Open more OP entry lanes / ANPR-free entry", "walk": "Make the pedestrian route one-way; widen at pinch points"}
    if node.startswith("hold"):
        return "Raise the release rate to the ghat with room; divert arrivals to the other holding area"
    if node.startswith("ghat"):
        return "Divert releases to the other ghat; shorten dwell (PA, volunteers)"
    return acts.get(node, "Watch and pre-position staff")
