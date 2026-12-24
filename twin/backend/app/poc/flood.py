"""Flood forecast for the Rajamahendravaram ghats – Saraswathi, Ayyappa and Gowthami (PoC corridor).

No hydrograph or surveyed cross-section has been issued yet, so every number below is a declared assumption (see the
Assumption Register, group "Flood") and is replaced one-for-one when the Water Resources Department / CWC data arrive.

Chain: rainfall (mm/h) per sub-catchment → SCS curve-number runoff → SCS triangular unit hydrograph →
Polavaram dam (level-pool storage, operator release schedule, automatic spill when full, spillway ≤ 50 lakh cusecs)
→ Muskingum routing over 10 sub-reaches (total K = 5 h travel time to the Godavari Bridge gauge at Rajamahendravaram)
+ Torrigadda and urban runoff → discharge at the gauge → + Kambala / Gowthami drains → discharge at the PoC ghats →
stage RL per ghat from assumed stage–discharge ratings → which step / platform / road goes under, how deep and when.
Warning lines follow the Dowleswaram barrage practice: 1st warning (blue line) and 3rd warning (red line).
A 20-member ensemble (rainfall, travel time, curve numbers) gives P10 / P50 / P90."""
import math

import numpy as np

from .registers import v

CUSEC = 0.0283168                 # m³/s per cusec
DT_H = 0.25                       # 15-min steps
LAKH = 100000

# assumed stage–discharge ratings at the ghats (cusecs → RL m above MSL); Dowleswaram pond level ≈ RL 13.7 m
SARASWATHI = [(1.0 * LAKH, 14.20), (3 * LAKH, 15.00), (6 * LAKH, 16.10), (10 * LAKH, 17.30), (15 * LAKH, 18.60), (20 * LAKH, 19.70), (30 * LAKH, 21.40)]
GOWTHAMI = [(q, round(rl - 0.25, 2)) for q, rl in SARASWATHI]            # ~400 m downstream: 0.25 m lower water surface
# Ayyappa: between the two (geometric mean discharge per level, datum − 0.12 m)
AYYAPPA = [(round(math.sqrt(qs * qg)), round(rs - 0.12, 2)) for (qs, rs), (qg, _) in zip(SARASWATHI, GOWTHAMI)]

# levels on each ghat: (label, RL, twin step tiers covered from the water outwards)
LEVELS = {
    "Z-SR": {"rating": SARASWATHI, "section": "Saraswathi Ghat – assumed rating (no surveyed section yet)", "levels": [
        ("Step 1 (bathing front)", 14.60, (0, 1)), ("Step 2", 15.20, (2, 3)), ("Step 3", 15.80, (4, 5)), ("Step 4", 16.40, (6, 7)),
        ("Platform", 17.00, (8, 9)), ("Ghat-parallel road", 17.80, (10, 11)), ("Top of flood bund", 19.00, ())]},
    "Z-AY": {"rating": AYYAPPA, "section": "Ayyappa Ghat – interpolated between Saraswathi and Gowthami (assumed)", "levels": [
        ("Step 1 (bathing front)", 14.50, (0, 1)), ("Step 2", 15.10, (2, 3)), ("Step 3", 15.70, (4, 5)), ("Step 4", 16.30, (6, 7)),
        ("Platform", 16.90, (8, 9)), ("Approach road", 17.70, (10, 11))]},
    "Z-GW": {"rating": GOWTHAMI, "section": "Gowthami Ghat – assumed rating (no surveyed section yet)", "levels": [
        ("Step 1 (bathing front)", 14.30, ()), ("Step 2", 14.90, (0, 1)), ("Step 3", 15.50, (2, 3)), ("Step 4", 16.10, (4, 5)),
        ("Platform", 16.70, (6, 7)), ("Ghat deck & approach road", 17.50, (8, 9, 10, 11)), ("Retaining wall top", 18.80, ())]},
}
SUBCATCH = {  # name: (area km², CN, tc h, rain factor, joins)
    "Polavaram dam catchment": (6200, 80, 10.0, 1.0, "dam"),
    "Torrigadda": (180, 84, 3.0, 1.0, "gauge"),
    "Rajamahendravaram urban": (45, 92, 1.0, 1.15, "gauge"),
    "Kambala / Gowthami drains": (30, 90, 1.5, 1.1, "ghats"),
}
POLAVARAM_STORE = 2130.0          # Mm³ live storage (assumed, ≈ 75 TMC)
SPILL_MAX = 50 * LAKH * CUSEC     # m³/s
BASE_FLOW = 20000 * CUSEC         # lateral / local base flow at the gauge (m³/s)
RED_CUSECS = 17.5 * LAKH          # 3rd warning at Dowleswaram (assumed)
OBSERVED_2026 = [  # reference flood for the calibration check: assumed hourly discharge at the Godavari Bridge gauge,
    # shaped like a large monsoon flood (order of the July 2022 event); hours from the start, cusecs
    (0, 420000), (6, 520000), (12, 690000), (18, 880000), (24, 1100000), (30, 1350000), (36, 1620000), (42, 1880000), (48, 2120000),
    (54, 2330000), (60, 2480000), (66, 2560000), (72, 2580000), (78, 2520000), (84, 2390000), (90, 2200000), (96, 1980000), (102, 1760000),
    (108, 1540000), (114, 1350000), (120, 1180000), (132, 920000), (144, 740000)]


def stage(rating, q_cusecs):
    """RL (m) from discharge by monotone interpolation in log(Q); extrapolated beyond the table along the last segment."""
    qs = np.log([r[0] for r in rating])
    rl = np.array([r[1] for r in rating])
    lq = np.log(np.maximum(q_cusecs, 1.0))
    out = np.interp(lq, qs, rl)
    hi = lq > qs[-1]
    if np.any(hi):
        slope = (rl[-1] - rl[-2]) / (qs[-1] - qs[-2])
        out = np.where(hi, rl[-1] + slope * (lq - qs[-1]), out)
    lo = lq < qs[0]
    if np.any(lo):
        out = np.where(lo, rl[0] - 0.4 * (qs[0] - lq), out)
    return out


def hyetograph(n, start_step, dur_steps, peak_mm_h):
    """SCS Type-II-like storm: rising to the peak at 40% of the duration, then receding."""
    r = np.zeros(n)
    for k in range(max(0, start_step), min(n, start_step + dur_steps)):
        x = (k - start_step + 0.5) / max(dur_steps, 1)
        shape = (x / 0.4) if x <= 0.4 else max(0.0, (1 - x) / 0.6)
        r[k] = peak_mm_h * (0.25 + 0.75 * shape)
    return r


def scs_excess(rain_mm_h, cn):
    """Incremental runoff depth (mm) per step from cumulative rainfall (SCS-CN, Ia = 0.2 S)."""
    s_ = 25400 / cn - 254
    p = np.cumsum(rain_mm_h * DT_H)
    q = np.where(p > 0.2 * s_, (p - 0.2 * s_) ** 2 / (p + 0.8 * s_), 0.0)
    return np.diff(np.r_[0.0, q])


def unit_hydrograph(area_km2, tc_h):
    """SCS triangular UH: m³/s per mm of excess, at 15-min steps."""
    tp = 0.6 * tc_h + DT_H / 2
    tb = 2.67 * tp
    qp = 0.208 * area_km2 / tp
    t = np.arange(DT_H, tb + DT_H, DT_H)
    uh = np.where(t <= tp, qp * t / tp, qp * np.maximum(0, (tb - t) / (tb - tp)))
    return uh


def muskingum(inflow, k_total_h, x=0.2, reaches=4):
    out = inflow.copy()
    k = k_total_h / reaches
    d = 2 * k * (1 - x) + DT_H
    c0, c1, c2 = (DT_H - 2 * k * x) / d, (DT_H + 2 * k * x) / d, (2 * k * (1 - x) - DT_H) / d
    for _ in range(reaches):
        o = np.zeros_like(out)
        o[0] = out[0]
        for i in range(1, len(out)):
            o[i] = max(0.0, c0 * out[i] + c1 * out[i - 1] + c2 * o[i - 1])
        out = o
    return out


def run(inp, horizon_h=8.0, member=None):
    """One deterministic run. inp: rain_mm_h, rain_start_min, rain_hours, dam_pct, releases [{t_min, cusecs}], k_h, cn_shift, rain_factor.
    Times are minutes relative to the scenario start (t = 0). Returns series at 15-min steps."""
    n = int(horizon_h / DT_H) + 1
    pre = int(6 / DT_H)                         # 6 h of history so routing starts from a steady state
    N = n + pre
    t_min = (np.arange(N) - pre) * DT_H * 60
    rf = inp.get("rain_factor", 1.0)
    rain = hyetograph(N, pre + int(inp.get("rain_start_min", 0) / 60 / DT_H), int(inp.get("rain_hours", 3) / DT_H), inp.get("rain_mm_h", 35) * rf)
    flows = {}
    for name, (area, cn, tc, fac, joins) in SUBCATCH.items():
        ex = scs_excess(rain * fac, min(98, max(40, cn + inp.get("cn_shift", 0))))
        flows[name] = np.convolve(ex, unit_hydrograph(area, tc))[:N]
    # Polavaram: level-pool storage with the operator's releases and automatic spill when full
    store = inp.get("dam_pct", 92) / 100 * POLAVARAM_STORE * 1e6
    smax = POLAVARAM_STORE * 1e6
    rel_sched = sorted(inp.get("releases", []), key=lambda r: r["t_min"])
    out_dam = np.zeros(N)
    store_s = np.zeros(N)
    for i in range(N):
        sched = 0.0
        for r in rel_sched:
            if t_min[i] >= r["t_min"]:
                sched = r["cusecs"] * CUSEC
        inflow = flows["Polavaram dam catchment"][i] + inp.get("upstream_cusecs", 6 * LAKH) * CUSEC    # + routed flood from Bhadrachalam
        store += (inflow - sched) * DT_H * 3600
        spill = 0.0
        if store > smax:
            spill = min((store - smax) / (DT_H * 3600), SPILL_MAX)
            store -= spill * DT_H * 3600
        store = max(store, 0.0)
        out_dam[i] = min(sched + spill, SPILL_MAX)
        store_s[i] = store
    k = v("F01") * inp.get("k_factor", 1.0)
    gauge = muskingum(out_dam, k, reaches=10) + muskingum(flows["Torrigadda"], 0.5) + flows["Rajamahendravaram urban"] + BASE_FLOW
    ghats = gauge + muskingum(flows["Kambala / Gowthami drains"], 0.5)
    sl = slice(pre, None)
    return {"t_min": t_min[sl], "rain_mm_h": rain[sl], "dam_out_cusecs": out_dam[sl] / CUSEC, "dam_store_pct": store_s[sl] / smax * 100,
            "gauge_cusecs": gauge[sl] / CUSEC, "ghats_cusecs": ghats[sl] / CUSEC}


def ensemble(inp, n=20, horizon_h=8.0, seed=11):
    rng = np.random.default_rng(seed)
    runs = []
    for k in range(n):
        m = dict(inp)
        m["rain_factor"] = inp.get("rain_factor", 1.0) * rng.uniform(0.8, 1.25)
        m["k_factor"] = inp.get("k_factor", 1.0) * rng.uniform(0.85, 1.15)
        m["cn_shift"] = inp.get("cn_shift", 0) + rng.uniform(-4, 4)
        runs.append(run(m, horizon_h))
    return runs


def inundation(t_min, q_cusecs):
    """Per ghat: stage series and, per level, the first time it goes under and the depth over time."""
    out = {}
    for g, spec in LEVELS.items():
        rl = stage(spec["rating"], q_cusecs)
        levels = []
        for label, lrl, tiers in spec["levels"]:
            wet = np.nonzero(rl >= lrl)[0]
            i0 = int(np.argmin(np.abs(t_min)))
            tf = None
            if len(wet):                                  # linear interpolation of the crossing between 15-min steps
                j = wet[0]
                tf = float(t_min[j]) if j == 0 else float(t_min[j - 1] + (lrl - rl[j - 1]) / max(rl[j] - rl[j - 1], 1e-6) * (t_min[j] - t_min[j - 1]))
                tf = round(tf, 1)
            levels.append({"label": label, "rl": lrl, "tiers": list(tiers), "t_flood_min": tf,
                           "wet_at_start": bool(rl[i0] >= lrl),
                           "max_depth_m": round(float(max(0.0, rl.max() - lrl)), 2),
                           "q_threshold_cusecs": int(np.exp(np.interp(lrl, [r[1] for r in spec["rating"]], np.log([r[0] for r in spec["rating"]]))))})
        out[g] = {"stage_rl": rl, "levels": levels, "section": spec["section"]}
    return out


def forecast(inp, now_min, observed_q=None, horizon_h=8.0):
    """Full M1 forecast: P10/P50/P90 discharge, stage and inundation timing per ghat level, blue / red line crossings.
    If an observed discharge at the ghats is available, the forecast is bias-corrected to it (decaying over 2 h)."""
    runs = ensemble(inp, horizon_h=horizon_h)
    t = runs[0]["t_min"]
    Q = np.array([r["ghats_cusecs"] for r in runs])
    H = np.array([r["gauge_cusecs"] for r in runs])
    if observed_q is not None:
        i0 = int(np.argmin(np.abs(t - now_min)))
        p50_now = float(np.median(Q[:, i0]))
        ratio = np.clip(observed_q / max(p50_now, 1.0), 0.5, 2.0)
        w = np.exp(-np.maximum(t - now_min, 0) / 120.0)
        corr = 1 + (ratio - 1) * w
        Q, H = Q * corr, H * corr
    p10, p50, p90 = np.percentile(Q, [10, 50, 90], axis=0)
    h50 = np.percentile(H, 50, axis=0)
    inund = {q: inundation(t, s) for q, s in (("p10", p10), ("p50", p50), ("p90", p90))}
    ghats = {}
    for g in LEVELS:
        lv = []
        for k, base in enumerate(inund["p50"][g]["levels"]):
            # earliest plausible flooding = P90 discharge; latest = P10
            lv.append({**base, "t_flood_early": inund["p90"][g]["levels"][k]["t_flood_min"], "t_flood_late": inund["p10"][g]["levels"][k]["t_flood_min"]})
        ghats[g] = {"section": inund["p50"][g]["section"], "stage_p50": [round(float(x), 2) for x in inund["p50"][g]["stage_rl"]],
                    "stage_p90": [round(float(x), 2) for x in inund["p90"][g]["stage_rl"]], "levels": lv}
    blue = v("F03") / CUSEC
    red = RED_CUSECS

    def first(series, thr):
        idx = np.nonzero(series >= thr)[0]
        return float(t[idx[0]]) if len(idx) else None
    return {"t_min": [float(x) for x in t], "gauge_p50": [round(float(x)) for x in h50],
            "ghats_p10": [round(float(x)) for x in p10], "ghats_p50": [round(float(x)) for x in p50], "ghats_p90": [round(float(x)) for x in p90],
            "rain_mm_h": [round(float(x), 1) for x in runs[0]["rain_mm_h"]], "dam_out_cusecs": [round(float(x)) for x in run(inp, horizon_h)["dam_out_cusecs"]],
            "dam_store_pct": [round(float(x), 1) for x in run(inp, horizon_h)["dam_store_pct"]],
            "peak_cusecs": round(float(p50.max())), "peak_t_min": float(t[int(p50.argmax())]), "peak_p90": round(float(p90.max())),
            "blue_line_cusecs": round(blue), "red_line_cusecs": round(red), "t_blue_p50": first(p50, blue), "t_red_p50": first(p50, red),
            "ghats": ghats, "members": len(runs)}


def validate_2026():
    """Calibration check on the reference flood (assumed hydrograph until the CWC / WRD record is issued): the reference
    discharge through the assumed ratings, and the levels under water at its peak."""
    hrs = np.array([h for h, _ in OBSERVED_2026], float)
    q = np.array([x for _, x in OBSERVED_2026], float)
    peak = float(q.max())
    return {"hours": hrs.tolist(), "cusecs": q.tolist(), "peak_cusecs": peak, "peak_hour": float(hrs[int(q.argmax())]),
            "kapila_rl_at_peak": round(float(stage(GOWTHAMI, peak)), 2), "kapila_drawing_mark": {"rl": 18.80, "cusecs": int(np.exp(np.interp(18.80, [r[1] for r in GOWTHAMI], np.log([r[0] for r in GOWTHAMI]))))},
            "nandini_rl_at_peak": round(float(stage(SARASWATHI, peak)), 2),
            "levels_under_at_peak": {g: [l[0] for l in LEVELS[g]["levels"] if stage(LEVELS[g]["rating"], peak) >= l[1]] for g in LEVELS},
            "note": f"The reference flood (peak {peak / LAKH:.1f} lakh cusecs) takes Gowthami Ghat to RL ≈ {float(stage(GOWTHAMI, peak)):.2f} m – above the "
                    "retaining wall top (RL 18.80 m) – so on such a day all ghats are closed. All ratings are assumed until surveyed "
                    "cross-sections and the gauge record are issued; model runs are tuned so a comparable release reproduces the reference rise."}


# default flood storm: heavy local rain on a high-release day (P50 peak ≈ 10–11 lakh cusecs at the ghats, near the 1st warning)
DEFAULT_INPUTS = {"rain_mm_h": 14.0, "rain_start_min": -60, "rain_hours": 3.0, "dam_pct": 97.0, "upstream_cusecs": 600000,
                  "releases": [{"t_min": -600, "cusecs": 600000}, {"t_min": -60, "cusecs": 750000}, {"t_min": 0, "cusecs": 950000}], "cn_shift": 0.0}
