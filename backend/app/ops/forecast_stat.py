"""S3 congestion forecast for the next 15-30 minutes.

Per zone, every VA cycle:

1. **Damped-trend exponential smoothing (Holt)** on the measured density
   (1-minute resampled; alpha 0.5, beta 0.2, damping 0.9 per minute).
2. **History x events**: the current level scaled by the historical footfall
   profile for that ghat and hour (D7) and by the event calendar (D6: bathing
   timings / VIP movement starting inside the window).
3. The two are averaged; the band is +/-1.28 x the one-step residual standard
   deviation x sqrt(steps) (approx. 80 % interval), never narrower than 10 %.

A **short-horizon simulation nowcast** (the zone dynamics run 30 min forward
from the live counts with the current gates, holds and diversions) is shown
next to it as a physically consistent cross-check (spec S3, technique 3).

Every forecast is stored and compared with the measured value when its time
comes (MAE / MAPE in the accuracy panel). Gradient-boosted trees (LightGBM)
are the next model once enough real history exists; they are not used here.
"""
from __future__ import annotations

import math

import numpy as np

ALPHA, BETA, PHI = 0.5, 0.2, 0.9


def resample_1min(ts: list[float], vs: list[float], t_now: float, minutes: int = 60) -> np.ndarray:
    if not ts:
        return np.array([])
    grid = np.arange(t_now - minutes * 60, t_now + 1, 60.0)
    t = np.asarray(ts, float)
    v = np.asarray(vs, float)
    ok = ~np.isnan(v)
    if ok.sum() < 2:
        return np.array([])
    out = np.interp(grid, t[ok], v[ok], left=np.nan)
    return out[~np.isnan(out)]


def holt(y: np.ndarray) -> tuple[float, float, float]:
    """Returns level, trend (per step), residual std of one-step-ahead errors."""
    if len(y) == 0:
        return 0.0, 0.0, 0.0
    level, trend = y[0], 0.0
    errs = []
    for v in y[1:]:
        pred = level + PHI * trend
        errs.append(v - pred)
        new_level = ALPHA * v + (1 - ALPHA) * pred
        trend = BETA * (new_level - level) + (1 - BETA) * PHI * trend
        level = new_level
    sd = float(np.std(errs)) if len(errs) >= 3 else 0.05 * max(level, 0.1)
    return float(level), float(trend), sd


def damped(trend: float, h: int) -> float:
    return trend * sum(PHI ** i for i in range(1, h + 1))


def history_ratio(profile: list[float], t_now: float, h_min: int) -> float:
    """Ratio of the historical hourly footfall at t+h to that at t (linear between hours)."""
    if not profile:
        return 1.0

    def at(t):
        hh = (t / 3600.0) % 24
        i = int(hh)
        f = hh - i
        return profile[i % 24] * (1 - f) + profile[(i + 1) % 24] * f

    a = at(t_now)
    b = at(t_now + h_min * 60)
    return float(b / a) if a > 1e-6 else 1.0


def event_factor(events: list[dict], zone_id: str, ghat_of_zone: str | None, t_now: float, h_min: int) -> tuple[float, list[dict]]:
    """Multiplicative factor of calendar events affecting the zone at t+h vs now."""
    f_now, f_then, hits = 1.0, 1.0, []
    for e in events:
        zones = set(e.get("zones") or [])
        if zones and zone_id not in zones and (ghat_of_zone is None or ghat_of_zone not in zones):
            continue
        s, en = e["start_s"], e["end_s"]
        fac = float(e.get("crowd_factor", 1.0))
        ramp = 1800.0
        def g(t):
            if t < s - ramp or t > en + ramp:
                return 1.0
            if t < s:
                return 1.0 + (fac - 1.0) * (t - (s - ramp)) / ramp
            if t <= en:
                return fac
            return 1.0 + (fac - 1.0) * (1 - (t - en) / ramp)
        a, b = g(t_now), g(t_now + h_min * 60)
        if abs(b - 1.0) > 1e-3 or abs(a - 1.0) > 1e-3:
            hits.append({"name": e.get("name"), "start_s": s, "end_s": en, "crowd_factor": fac})
        f_now *= a
        f_then *= b
    return (f_then / f_now if f_now > 0 else 1.0), hits


def forecast_zone(ts, vs, t_now, *, profile, events, zone_id, ghat_of_zone, horizon_min=(15, 30), limits=None, nowcast=None,
                  inflow_now=None, inflow_prev=None) -> dict:
    y = resample_1min(ts, vs, t_now)
    if len(y) < 3:
        return {"zone_id": zone_id, "ok": False, "reason": "not enough measured history (needs 3 min of VA counts)"}
    level, trend, sd = holt(y)
    out = {"zone_id": zone_id, "ok": True, "now": round(float(y[-1]), 3), "level": round(level, 3), "trend_per_10min": round(trend * 10, 3),
           "horizons": {}}
    why_events = []
    path = []
    for h in range(1, max(horizon_min) + 1):
        f_holt = max(0.0, level + damped(trend, h))
        hr = history_ratio(profile, t_now, h)
        ef, hits = event_factor(events, zone_id, ghat_of_zone, t_now, h)
        if hits:
            why_events = hits
        f_hist = max(0.0, level * hr * ef)
        f = 0.5 * f_holt + 0.5 * f_hist
        half = max(1.28 * sd * math.sqrt(h), 0.1 * f)
        path.append((h, f, max(0.0, f - half), f + half, f_holt, f_hist, hr, ef))
    for h in horizon_min:
        _, f, lo, hi, fh, fs, hr, ef = path[h - 1]
        out["horizons"][str(h)] = {"value": round(f, 3), "low": round(lo, 3), "high": round(hi, 3), "holt": round(fh, 3),
                                   "history_events": round(fs, 3), "history_ratio": round(hr, 3), "event_factor": round(ef, 3)}
    out["path"] = [{"min": h, "value": round(f, 3), "low": round(lo, 3), "high": round(hi, 3)} for h, f, lo, hi, *_ in path]
    if limits:
        for name in ("crowded", "critical"):
            lim = limits[name]
            first = next((h for h, f, lo, hi, *_ in path if f >= lim), None)
            first_hi = next((h for h, f, lo, hi, *_ in path if hi >= lim), None)
            out[f"minutes_to_{name}"] = 0 if y[-1] >= lim else first
            out[f"minutes_to_{name}_upper"] = 0 if y[-1] >= lim else first_hi
    out["why"] = {
        "recent_trend": f"{trend * 10:+.2f} p/m2 per 10 min (damped Holt)",
        "inflow": (f"entry inflow {inflow_now:.0f} p/min (15 min ago {inflow_prev:.0f})" if inflow_now is not None and inflow_prev is not None
                   else "entry inflow not measured for this zone"),
        "events": why_events,
        "history": f"historical footfall x{path[-1][6]:.2f} from now to +{max(horizon_min)} min (D7 profile)",
        "weights": "50 % damped trend, 50 % history x events",
        "residual_sd": round(sd, 3),
    }
    if nowcast is not None:
        out["nowcast"] = {str(k): round(v, 3) for k, v in nowcast.items()}
    return out


def score(forecasts: list[dict], actual: dict[str, float]) -> dict:
    """MAE / MAPE of stored forecasts whose target time has passed."""
    errs, pct = [], []
    for f in forecasts:
        a = actual.get(f["zone_id"])
        if a is None:
            continue
        errs.append(abs(f["value"] - a))
        if a > 0.2:
            pct.append(abs(f["value"] - a) / a)
    return {"n": len(errs), "mae_ppm2": round(float(np.mean(errs)), 3) if errs else None,
            "mape_pct": round(100 * float(np.mean(pct)), 1) if pct else None}
