"""M1 flood forecast: rainfall + dam release -> discharge at the ghat gauge -> stage at each ghat -> which ghat level
floods, how deep, and when (with P10 / P50 / P90 from an ensemble).

Explainable, lumped components (no black box):

1. Rainfall -> runoff per sub-catchment: SCS curve number (Ia = 0.2 S), excess routed with the SCS triangular unit
   hydrograph (tp = 0.6 tc + dt/2, qp = 0.208 A / tp m3/s per mm, base 2.67 tp), shifted by the lag to the gauge.
2. Dam release -> gauge: lag-and-route (translation by the travel time, linear-reservoir attenuation K_att).
3. Discharge -> stage: monotone interpolation of the stage-discharge table of each ghat section (+ section offset).
4. Inundation: each ghat element (bathing ledge, steps, platform, plaza / road) has a crest RL; it floods when the
   stage passes it. Ensemble: rainfall x lognormal, release timing +-, travel time +-, rating offset +- -> P10/50/90.

All parameters come from the corridor configuration (SIM until the issued flood study / sections are loaded).
"""
from __future__ import annotations

import math

import numpy as np

from .config import v

DT_MIN = 5.0


def rain_series(total_mm: float, duration_h: float, start_min: float, horizon_min: float, shape: str = "type2") -> np.ndarray:
    """Rain depth per 5-min step (mm) over [0, horizon]; storm starts at ``start_min``."""
    n = int(horizon_min / DT_MIN) + 1
    out = np.zeros(n)
    k = max(int(duration_h * 60 / DT_MIN), 1)
    if shape == "block":
        w = np.ones(k)
    else:  # peaked (SCS type II-like: 40 % of the depth in the middle sixth)
        x = np.linspace(-1, 1, k)
        w = np.exp(-(x / 0.28) ** 2) + 0.15
    w = w / w.sum() * total_mm
    i0 = int(start_min / DT_MIN)
    for j in range(k):
        if 0 <= i0 + j < n:
            out[i0 + j] = w[j]
    return out


def scs_runoff(rain: np.ndarray, area_km2: float, cn: float, tc_h: float, lag_h: float) -> np.ndarray:
    """Direct runoff hydrograph (m3/s) at the gauge for a 5-min rain series."""
    s = 25400.0 / cn - 254.0
    ia = 0.2 * s
    p = np.cumsum(rain)
    q = np.where(p > ia, (p - ia) ** 2 / (p - ia + s), 0.0)
    excess = np.diff(np.concatenate([[0.0], q]))
    dt_h = DT_MIN / 60.0
    tp = 0.6 * tc_h + dt_h / 2
    qp = 0.208 * area_km2 / tp  # m3/s per mm of excess
    tb = 2.67 * tp
    t = np.arange(0, tb + dt_h, dt_h)
    uh = np.where(t <= tp, qp * t / tp, np.maximum(qp * (tb - t) / (tb - tp), 0.0))
    out = np.convolve(excess, uh)[: len(rain)]
    shift = int(lag_h * 60 / DT_MIN)
    return np.concatenate([np.zeros(shift), out])[: len(rain)]


def release_series(schedule: list[dict], horizon_min: float, shift_min: float = 0.0) -> np.ndarray:
    """Dam outflow (m3/s) per step from [{"at_min": t, "cumec": q}, ...] (step changes)."""
    n = int(horizon_min / DT_MIN) + 1
    out = np.zeros(n)
    for st in sorted(schedule, key=lambda x: x["at_min"]):
        i = int(max(st["at_min"] + shift_min, 0) / DT_MIN)
        if i < n:
            out[i:] = st["cumec"]
    return out


def lag_and_route(inflow: np.ndarray, travel_h: float, k_att_h: float) -> np.ndarray:
    """Translate the release by (travel - K_att) and attenuate it with a linear reservoir of constant K_att
    (Muskingum with X = 0, solved exactly per step, so it is stable for any step length). The routed peak then
    arrives about ``travel_h`` after the release."""
    lag = max(travel_h - k_att_h, 0.0) * 60.0
    shift = int(round(lag / DT_MIN))
    lagged = np.concatenate([np.zeros(shift), inflow])[: len(inflow)]
    k = max(k_att_h * 60.0, 1e-6)
    a = math.exp(-DT_MIN / k)
    out = np.zeros_like(lagged)
    o = lagged[0]
    for n in range(len(lagged)):
        o = a * o + (1 - a) * lagged[n]
        out[n] = o
    return out


def stage(q: np.ndarray, rating: list[list[float]], offset: float = 0.0) -> np.ndarray:
    tab = np.array(sorted(rating), float)
    qs, hs = tab[:, 0], tab[:, 1]
    # extrapolate linearly beyond the table on the last segment
    slope = (hs[-1] - hs[-2]) / max(qs[-1] - qs[-2], 1e-6)
    h = np.interp(q, qs, hs)
    h = np.where(q > qs[-1], hs[-1] + (q - qs[-1]) * slope, h)
    return h + offset


def hydrograph(cfg: dict, inp: dict, *, rain_mult: float = 1.0, release_shift: float = 0.0, k_mult: float = 1.0) -> dict:
    """One deterministic run. ``inp``: rain_mm, rain_h, rain_start_min, releases[], horizon_min."""
    hz = float(inp.get("horizon_min", 300))
    n = int(hz / DT_MIN) + 1
    fl = cfg["flood"]
    base = float(v(cfg, "flood.base_flow_cumec"))
    rain = rain_series(float(inp.get("rain_mm", 0)) * rain_mult, float(inp.get("rain_h", 3)), float(inp.get("rain_start_min", 0)), hz,
                       inp.get("rain_shape", "type2"))
    parts = {}
    for c in fl["catchments"]:
        parts[c["id"]] = scs_runoff(rain * float(c.get("rain_factor", 1.0)), c["area_km2"], c["cn"], c["tc_h"], c["lag_to_gauge_h"])
    rels = inp.get("releases", [])
    dams = {d["id"]: d for d in fl.get("dams", [])}
    main = next(iter(dams), None)
    rel = np.zeros(n)
    routed = np.zeros(n)
    per_dam = {}
    groups: dict[str | None, list] = {}
    for r_ in rels:
        groups.setdefault(r_.get("dam", main), []).append(r_)
    for did, sched in groups.items():
        rs = release_series(sched, hz, release_shift)
        travel = float(dams[did]["travel_h"]) if did in dams and did != main else float(v(cfg, "flood.dam.travel_h"))
        ro = lag_and_route(rs, travel * k_mult, float(v(cfg, "flood.attenuation_k_h")))
        rel = rel + rs
        routed = routed + ro
        per_dam[did or "dam"] = ro
    q = base + routed + sum(parts.values()) if parts else base + routed
    t = np.arange(n) * DT_MIN
    return {"t_min": t, "rain_mm": rain, "release": rel, "dam_at_gauge": routed, "runoff": parts, "q": q, "per_dam": per_dam}


CUSEC = 35.3147  # cusecs per cumec


def rating_table(cfg: dict) -> list[list[float]]:
    """Stage-discharge table in m3/s whatever units were issued."""
    tab = v(cfg, "flood.rating_ghat_a")
    if str(v(cfg, "flood.rating_units", "cumec")).lower().startswith("cusec"):
        return [[q / CUSEC, h] for q, h in tab]
    return tab


def ghat_rating(cfg: dict, g: dict) -> list[list[float]]:
    """A ghat's own stage-discharge table (issued cross-section, ``g["rating"]`` in ``g["rating_units"]``) or the shared one."""
    tab = g.get("rating")
    if not tab:
        return rating_table(cfg)
    if str(g.get("rating_units") or v(cfg, "flood.rating_units", "cumec")).lower().startswith("cusec"):
        return [[q / CUSEC, h] for q, h in tab]
    return tab


def ghat_rl(g: dict, e: dict) -> float:
    """Level of element ``e`` at ghat ``g`` (issued section levels in ``g["element_rl"]`` override the shared ones)."""
    return float((g.get("element_rl") or {}).get(e["key"], e["rl"]))


def q_at_level(rating: list[list[float]], rl: float, offset: float = 0.0) -> float:
    """Inverse rating: discharge (m3/s) at which the stage reaches ``rl``."""
    tab = np.array(sorted(rating), float)
    qs, hs = tab[:, 0], tab[:, 1] + offset
    if rl <= hs[0]:
        return float(qs[0])
    if rl > hs[-1]:
        slope = (hs[-1] - hs[-2]) / max(qs[-1] - qs[-2], 1e-6)
        return float(qs[-1] + (rl - hs[-1]) / max(slope, 1e-9))
    return float(np.interp(rl, hs, qs))


def inundation_sequence(cfg: dict) -> list[dict]:
    """Per ghat: which step / platform / road floods at which discharge (cumec and cusec) - the stage-wise sequence."""
    out = []
    for g in cfg["ghats"]["items"]:
        rating = ghat_rating(cfg, g)
        off = float(g.get("rating_offset_m", 0.0))
        seq = [{"element": e["name"], "key": e["key"], "rl": ghat_rl(g, e), "q_cumec": round(q_at_level(rating, ghat_rl(g, e), off)),
                "q_cusec": round(q_at_level(rating, ghat_rl(g, e), off) * CUSEC)} for e in cfg["ghats"]["elements"]]
        out.append({"ghat": g["id"], "name": g["name"], "sequence": sorted(seq, key=lambda x: x["rl"])})
    return out


def flood_lines(cfg: dict, t, q) -> dict:
    """Times the discharge passes the blue (25-yr) and red (100-yr) lines -> prohibitive / restrictive zone status."""
    out = {}
    for key, label in (("blue_line_cumec", "prohibitive zone (blue line)"), ("red_line_cumec", "restrictive zone (red line)"),
                       ("red_line_breach_cumec", "red line with breaching section")):
        lim = v(cfg, f"flood.{key}")
        if lim is None:
            continue
        out[key] = {"cumec": lim, "label": label, "crossed_at_min": _cross(t, q, float(lim))}
    return out


def elements(cfg: dict) -> list[dict]:
    out = []
    for g in cfg["ghats"]["items"]:
        for e in cfg["ghats"]["elements"]:
            out.append({"ghat": g["id"], "ghat_name": g["name"], "key": e["key"], "name": e["name"], "rl": ghat_rl(g, e),
                        "rating_offset": float(g.get("rating_offset_m", 0.0)), "id": f"{g['id']}:{e['key']}"})
    return out


def _cross(t: np.ndarray, h: np.ndarray, level: float) -> float | None:
    above = np.nonzero(h >= level)[0]
    if not len(above):
        return None
    i = above[0]
    if i == 0:
        return 0.0
    # linear interpolation between steps
    return float(t[i - 1] + (level - h[i - 1]) / max(h[i] - h[i - 1], 1e-9) * (t[i] - t[i - 1]))


def forecast(cfg: dict, inp: dict, *, seed: int = 7, members: int | None = None) -> dict:
    """Deterministic run + ensemble: per element P10/P50/P90 time to inundation and peak depth."""
    rating = rating_table(cfg)
    ratings = {g["id"]: ghat_rating(cfg, g) for g in cfg["ghats"]["items"]}
    unc = float(v(cfg, "flood.rating_unc_m"))
    det = hydrograph(cfg, inp)
    t = det["t_min"]
    els = elements(cfg)
    stages = {}
    for g in cfg["ghats"]["items"]:
        stages[g["id"]] = stage(det["q"], ratings[g["id"]], float(g.get("rating_offset_m", 0.0)))
    # ensemble
    rng = np.random.default_rng(seed)
    nm = members or int(v(cfg, "flood.ensemble"))
    times = {e["id"]: [] for e in els}
    peaks = {e["id"]: [] for e in els}
    qpeaks = []
    rel_unc = float(inp.get("release_timing_unc_min", 20))
    for _ in range(nm):
        rm = float(np.clip(rng.lognormal(0.0, 0.3), 0.4, 2.5))
        sh = float(rng.uniform(-rel_unc, rel_unc))
        km = float(np.clip(rng.normal(1.0, 0.15), 0.6, 1.5))
        off = float(rng.normal(0.0, unc))
        r = hydrograph(cfg, inp, rain_mult=rm, release_shift=sh, k_mult=km)
        qpeaks.append(float(r["q"].max()))
        for g in cfg["ghats"]["items"]:
            h = stage(r["q"], ratings[g["id"]], float(g.get("rating_offset_m", 0.0)) + off)
            for e in els:
                if e["ghat"] != g["id"]:
                    continue
                times[e["id"]].append(_cross(t, h, e["rl"]))
                peaks[e["id"]].append(float(h.max() - e["rl"]))
    out_el = []
    for e in els:
        h = stages[e["ghat"]]
        tt = times[e["id"]]
        hit = [x for x in tt if x is not None]
        p_flood = len(hit) / max(len(tt), 1)

        def pct(q):
            # percentile of arrival time over ALL members, "never" counted as beyond the horizon
            big = 1e9
            arr = np.sort(np.array([x if x is not None else big for x in tt]))
            val = float(arr[min(int(np.floor(q / 100.0 * len(arr))), len(arr) - 1)])
            return None if val >= big else round(val, 1)

        out_el.append({**e, "t_det_min": None if (x := _cross(t, h, e["rl"])) is None else round(x, 1),
                       "depth_peak_m": round(max(float(h.max() - e["rl"]), 0.0), 2),
                       "p_flood": round(p_flood, 2), "t_p10_min": pct(10), "t_p50_min": pct(50), "t_p90_min": pct(90),
                       "depth_p90_m": round(max(float(np.percentile(peaks[e["id"]], 90)), 0.0), 2)})
    return {
        "series": [{"min": float(t[i]), "q": round(float(det["q"][i]), 1), "rain_mm_h": round(float(det["rain_mm"][i]) * 60 / DT_MIN, 1),
                    "release": round(float(det["release"][i]), 1), "dam_at_gauge": round(float(det["dam_at_gauge"][i]), 1),
                    **{f"stage_{g}": round(float(stages[g][i]), 2) for g in stages}} for i in range(len(t))],
        "elements": out_el,
        "q_peak": round(float(det["q"].max()), 1), "q_peak_min": float(t[int(det["q"].argmax())]),
        "q_peak_p90": round(float(np.percentile(qpeaks, 90)), 1),
        "rating": rating, "members": nm, "q_peak_cusec": round(float(det["q"].max()) * CUSEC),
        "flood_lines": flood_lines(cfg, t, det["q"]), "sequence": inundation_sequence(cfg),
        "per_dam_peak": {k: round(float(x.max()), 1) for k, x in det["per_dam"].items()},
        "method": ("SCS-CN runoff + triangular unit hydrograph per sub-catchment; dam release lag-and-routed (travel time, linear-reservoir attenuation); "
                   "stage from each ghat's stage-discharge table (issued sections, cumec / cusec); blue / red flood lines; ensemble of rainfall x lognormal(0, 0.3), release timing, travel time "
                   "+-15 % and rating +- uncertainty -> P10/P50/P90 time to inundation per ghat element."),
    }


def calibration(cfg: dict, seed: int = 3) -> dict:
    """Replay a SIM 'observed' hydrograph event and report how well the model reproduces it (peak and timing)."""
    rng = np.random.default_rng(seed)
    inp = {"rain_mm": 95, "rain_h": 4, "rain_start_min": 0, "releases": [{"at_min": 60, "cumec": 900}, {"at_min": 150, "cumec": 1600}],
           "horizon_min": 720}
    truth = hydrograph(cfg, inp, rain_mult=1.12, k_mult=1.08)
    obs = truth["q"] * (1 + rng.normal(0, 0.04, len(truth["q"])))
    model = hydrograph(cfg, inp)
    t = model["t_min"]
    return {"event": "SIM observed event (synthetic, declared)", "obs_peak": round(float(obs.max()), 1), "model_peak": round(float(model["q"].max()), 1),
            "peak_error_pct": round(float((model["q"].max() - obs.max()) / obs.max() * 100), 1),
            "timing_error_min": float(t[int(model["q"].argmax())] - t[int(obs.argmax())]),
            "nse": round(float(1 - np.sum((model["q"] - obs) ** 2) / np.sum((obs - obs.mean()) ** 2)), 3),
            "series": [{"min": float(t[i]), "obs": round(float(obs[i]), 1), "model": round(float(model["q"][i]), 1)} for i in range(0, len(t), 3)]}
