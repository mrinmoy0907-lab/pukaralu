"""Precinct crowd simulation coupled to the corridor models.

The chain (M0) gives the flows that reach the pedestrian zone; the platform's crowd engine then simulates the last
link IP / drop-off / station -> pedestrian corridor -> holding areas -> ghat -> egress on the precinct geometry:

* engine: macroscopic multi-commodity Cell Transmission Model on the walkable network (Weidmann fundamental diagram,
  specific flow at gates / corridors, holding batch release); the agent-based JuPedSim engine (Collision-Free Speed
  Model) can be selected for a slower, individual-level run of the same set-up;
* M0 ``peak``: the chain's peak-hour arrivals by channel (road / drop-off / e-rickshaw walkers at the parking walkway,
  train + local walk-in at the bus-terminal entry, Sadhugram direct to its ghat), holding batch release from the
  register, initial occupancy from the chain at that minute -> densities and LoS per zone, pinch points, counter-flow;
* M1 ``evacuation``: the live / chain crowd on each ghat element and holding area at the trigger, exits closed by the
  operator or by water closed in the network -> simulated clearance per zone vs the analytic plan, pinch points;
* M2 ``ip_surge``: after the junction clears, the held shuttles unload together -> surge at the IP transition point;
  compared with the plan's phased release.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import tempfile
from pathlib import Path

from .config import v

_CACHE: dict[str, dict] = {}
ENTRY_WALK = "g_parking"   # IP / drop-off pedestrian corridor enters the precinct here
ENTRY_DIRECT = "g_bus"     # station pickup, local walk-in and Sadhugram enter here
BATH = {"ghat_main": "bath_main", "ghat_alt": "bath_alt"}


def _precinct(folder: Path) -> tuple[list[dict], tuple[float, float]]:
    site = json.loads((folder / "site.json").read_text())
    feats = json.loads((folder / "vector" / "precinct_sim.geojson").read_text())["features"]
    return feats, tuple(site["origin"])


def _base(feats, origin, preset: str, engine: str, duration_s: float) -> dict:
    from ..sim.presets import build_presets

    c = dict(build_presets(feats, origin)[preset])
    if engine == "macro_ctm":
        c.update(engine="macro_ctm", time_step_s=1.0, output_interval_s=10.0)
    else:
        c.update(engine="jupedsim", time_step_s=0.05, output_interval_s=2.0)
    c["duration_s"] = duration_s
    c["name"] = f"POC {preset} (SIM)"
    return c


def _run(feats, origin, cfg_dict: dict) -> dict:
    from ..sim.runner import run_scenario
    from ..sim.thresholds import merged

    key = hashlib.sha1(json.dumps(cfg_dict, sort_keys=True, default=str).encode()).hexdigest()
    if key in _CACHE:
        return _CACHE[key]
    out = Path(tempfile.mkdtemp(prefix="poc_crowd_"))
    a = run_scenario(feats, origin, cfg_dict, merged(None), out)
    with gzip.open(out / "grid.json.gz", "rt") as fh:
        grid = json.load(fh)
    res = _compact(a, grid, cfg_dict)
    if len(_CACHE) > 24:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = res
    return res


def _f(x):
    try:
        return round(float(x), 3)
    except (TypeError, ValueError):
        return x


def _r(x):
    if isinstance(x, dict):
        return {k: _r(y) for k, y in x.items()}
    if isinstance(x, (list, tuple)):
        return [_r(y) for y in x]
    if isinstance(x, (str, bool)) or x is None:
        return x
    return _f(x)


def _compact(a: dict, grid: dict, cfg_dict: dict) -> dict:
    s = a["summary"]
    g = grid["grid"]
    idx, vals = grid["max"]
    cells = []
    for i, d in sorted(zip(idx, vals), key=lambda p: -p[1])[:700]:
        if d < 0.5:
            break
        r, c = divmod(int(i), g["nx"])
        dx = (g["east"] - g["west"]) / g["nx"]
        dy = (g["north"] - g["south"]) / g["ny"]
        cells.append([round(g["west"] + (c + 0.5) * dx, 6), round(g["south"] + (r + 0.5) * dy, 6), round(float(d), 2)])
    zones = [{k: _f(z.get(k)) if k not in ("zone_id", "name", "kind", "exceeds_limit") else z.get(k)
              for k in ("zone_id", "name", "kind", "max_count", "max_density_ppm2", "mean_density_ppm2", "limit_ppm2", "time_above_limit_s", "exceeds_limit")}
             for z in a["zones"]]
    zones.sort(key=lambda z: -(z["max_density_ppm2"] or 0))
    bns = [{"near": b.get("near"), "max_density_ppm2": _f(b.get("max_density_ppm2")), "duration_s": _f(b.get("duration_s")),
            "lon": b.get("lon"), "lat": b.get("lat"), "unresolved": b.get("unresolved")} for b in a["bottlenecks"][:6]]
    ev = a.get("evacuation") or {}
    flows = sorted(({"corridor": k, "name": x.get("name", k), "peak_ppm": _f(x.get("peak_ppm")), "counterflow": x.get("counterflow_share") or x.get("counterflow")}
                    for k, x in (a.get("corridor_flow") or {}).items()), key=lambda r: -(r["peak_ppm"] or 0))[:8]
    return {"engine": s["method"], "method_type": s["method_type"], "label": s["estimate_label"], "tag": "SIM",
            "summary": {k: _f(s.get(k)) for k in ("total_arrivals", "initial_population", "total_exited", "peak_population_in_site", "max_density_ppm2",
                                                    "max_zone_density_ppm2", "time_above_threshold_s", "density_limit_ppm2", "avg_wait_s", "max_wait_s",
                                                    "clearance_time_s", "congestion_duration_s", "wall_time_s")} | {"max_zone": s.get("max_zone_density_zone")},
            "exits": {k: {kk: _f(vv) for kk, vv in x.items()} for k, x in (s.get("exit_utilisation") or {}).items()},
            "zones": zones, "bottlenecks": bns, "corridor_flows": flows,
            "evacuation": _r(ev) if ev else None,
            "hotspots": cells, "interventions": a.get("interventions", [])[:6],
            "inputs": {k: cfg_dict.get(k) for k in ("engine", "duration_s", "demand", "destinations", "initial_population", "holding_releases",
                                                    "evacuation", "gate_metering")}}


def _init_pop(cfg: dict, holding: dict, ghats: dict) -> list[dict]:
    pop = []
    share = v(cfg, "ghats.occupancy_share")
    bath_sh = share.get("bath", 0.4)
    for g, n in ghats.items():
        if n >= 1:
            pop.append({"zone_id": BATH.get(g, g), "count": int(n * bath_sh), "dwell_s": 600})
            pop.append({"zone_id": g, "count": int(n * (1 - bath_sh)), "dwell_s": 600})
    for h, n in holding.items():
        if n >= 1:
            pop.append({"zone_id": h, "count": int(min(n, 9000)), "dwell_s": 900})
    return pop


def m0_peak(folder: Path, cfg: dict, m0: dict, engine: str = "macro_ctm", duration_s: float = 1800) -> dict:
    s = max(m0["series"], key=lambda x: x["hold_in_ph"] + sum(x["ghats"].values()))
    ch = s.get("channels_ph", {})
    walk_pm = (s["hold_in_ph"] - ch.get("local_walk", 0) - ch.get("train", 0)) / 60.0
    direct_pm = (ch.get("local_walk", 0) + ch.get("train", 0) + ch.get("sadhugram", 0)) / 60.0
    feats, origin = _precinct(folder)
    c = _base(feats, origin, "queue_management", engine, duration_s)
    c["demand"] = [{"gate_id": ENTRY_WALK, "rate_per_min": round(max(walk_pm, 0), 1)}, {"gate_id": ENTRY_DIRECT, "rate_per_min": round(direct_pm, 1)}]
    gin = {g: max(x, 1) for g, x in s["ghats"].items()}
    tot = sum(gin.values())
    c["destinations"] = [{"target_id": BATH.get(g, g), "share": round(x / tot, 3), "dwell_s": 60 * float(next(i.get("dwell_min", 15) for i in cfg["ghats"]["items"] if i["id"] == g))}
                         for g, x in gin.items()]
    batch = float(v(cfg, "holding.release_batch"))
    iv = float(v(cfg, "holding.release_interval_min")) * 60
    c["holding_releases"] = [{"holding_id": h["id"], "interval_s": iv, "batch_size": int(batch), "first_release_s": 120} for h in cfg["holding"]["areas"]]
    c["initial_population"] = _init_pop(cfg, s["holding"], s["ghats"])
    c.pop("gate_metering", None)
    r = _run(feats, origin, c)
    r["at"] = s["clock"]
    r["purpose"] = "Peak-hour pedestrian zone from the chain: densities / LoS per zone, pinch points and counter-flow"
    return r


def m1_evacuation(folder: Path, cfg: dict, m1: dict, engine: str = "macro_ctm", duration_s: float = 1800) -> dict:
    plan = m1["plan"]
    feats, origin = _precinct(folder)
    c = _base(feats, origin, "evacuation", engine, duration_s)
    hold = {h["id"]: 0.0 for h in cfg["holding"]["areas"]}
    if m1.get("cascade"):
        trig = next((s for s in m1["cascade"]["with_plan"] if s["min"] >= plan["trigger_min"]), None)
        if trig:
            per = trig["holding"] / max(len(hold), 1)
            hold = {h: per for h in hold}
    c["initial_population"] = _init_pop(cfg, hold, m1["persons"])
    c["demand"] = []
    c["destinations"] = c.get("destinations") or [{"target_id": "bath_main", "share": 1.0, "dwell_s": 120.0}]
    gates = (m1.get("input") or {}).get("gates") or {}
    closed = [k for k, x in gates.items() if x == 0]
    c["evacuation"] = {**c["evacuation"], "trigger_s": 60, "close_corridors": closed, "strategy": "capacity_aware"}
    r = _run(feats, origin, c)
    clear = (r.get("evacuation") or {}).get("clearance_time_s")
    analytic = plan.get("precinct_clear_p90_min")
    r["compare"] = {"simulated_clearance_min": None if clear is None else round(clear / 60, 1),
                    "analytic_p90_min_from_trigger": None if analytic is None else round(analytic - plan["trigger_min"], 1),
                    "closed_corridors": closed}
    if r["compare"]["simulated_clearance_min"] is not None and r["compare"]["analytic_p90_min_from_trigger"] is not None and plan.get("min_margin_min") is not None:
        extra = max(r["compare"]["simulated_clearance_min"] - r["compare"]["analytic_p90_min_from_trigger"], 0.0)
        r["compare"]["margin_after_crowd_sim_min"] = round(plan["min_margin_min"] - extra, 1)
        r["compare"]["advice"] = ("trigger earlier by %.0f min to keep the margin" % extra) if plan["min_margin_min"] - extra < 0 else "margin holds"
    r["purpose"] = "Evacuation of the ghat elements and holding areas at the trigger; clearance per zone and pinch points"
    return r


def m2_ip_surge(folder: Path, cfg: dict, m2: dict, engine: str = "macro_ctm", duration_s: float = 1800) -> dict:
    eff = m2["chain_effect"]
    cap = int(v(cfg, "shuttle.capacity"))
    feats, origin = _precinct(folder)
    out = {}
    for name in ("no_action", "with_plan"):
        held = eff[name]["max_buses_held"]
        release_min = 10.0 if name == "no_action" else 30.0  # all at once vs phased release
        surge = held * cap / release_min
        c = _base(feats, origin, "transit_surge", engine, duration_s)
        normal = float(v(cfg, "demand.corridor_pilgrims_day")) * 0.11 / 60 * 0.7  # peak-hour walkers / min
        c["demand"] = [{"gate_id": ENTRY_WALK, "rate_per_min": round(normal, 1)},
                       {"gate_id": ENTRY_WALK, "rate_per_min": round(min(surge, 4000), 1), "start_s": 120, "end_s": 120 + release_min * 60}]
        c.pop("gate_metering", None)
        r = _run(feats, origin, c)
        r["surge"] = {"buses_released": held, "release_over_min": release_min, "persons_per_min": round(surge)}
        out[name] = r
    out["purpose"] = "After the junction clears, held shuttles unload at IP: surge at the pedestrian transition, all-at-once vs phased release"
    return out
