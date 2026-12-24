"""P-07 Crowd forecasting service.

PoC model: LightGBM quantile regression (p10 / p50 / p90) per horizon (+30 / +60 / +90 / +120 min) on
recent zone density, the day's arrival profile and the ritual calendar (scheduled events) at each horizon. As there is no past Pushkaralu data, it is trained
on simulation runs of the twin's crowd dynamics (UC-05 engine) and can be recalibrated with the live
history. Fallback: projection that follows the day's arrival curve and the calendar from the current density.
Alongside, the zone dynamics are run forward from the live state for 2 h ("simulated from now"), with the
current gates, diversions, holding areas and calendar – the same engine as the what-if options.
"""
import math
import random
import time

import numpy as np

from ..engine import dynamics

try:
    import lightgbm as lgb
except Exception:  # pragma: no cover
    lgb = None

HORIZONS = [30, 60, 90, 120]
QUANTILES = [0.1, 0.5, 0.9]
LAGS = [5, 10, 15, 30]


def _zone_specs(world):
    return {zid: {"base_peak": z.get("base_peak", 1.0), "type": z["type"], "area": z.get("net_area_m2", 1000)}
            for zid, z in world.d["zones"].items()}


def _features(rho_now, lags, hour, profile, base_peak, high_band, ev=None):
    """ev: calendar multiplier for the zone now and at each horizon (1.0 = no scheduled event)."""
    ev = ev or [1.0] * (len(HORIZONS) + 1)
    f = [rho_now] + lags + [rho_now - lags[1], hour, base_peak, high_band]
    f += [dynamics.day_profile(hour + h / 60, profile) for h in [0] + HORIZONS]
    f += list(ev)
    return f


FEATURE_NAMES = (["rho_now", "lag5", "lag10", "lag15", "lag30", "slope10", "hour", "base_peak", "high_band"]
                 + [f"prof_{h}" for h in [0] + HORIZONS] + [f"event_{h}" for h in [0] + HORIZONS])


def _event_vector(events, zid, tsec):
    return [round(dynamics.event_mult(events, zid, tsec + h * 60), 3) for h in [0] + HORIZONS]


def generate_training(world, runs=36, seed=11):
    rnd = random.Random(seed)
    zones = _zone_specs(world)
    gate_zone = {g["id"]: g["zone_id"] for g in world.d["gates"].values()}
    target_zones = [z for z, s in zones.items() if s["type"] != "holding"]
    X, Y = [], {h: [] for h in HORIZONS}
    dt = 30
    for r in range(runs):
        profile = rnd.choice(["shahi_snan", "shahi_snan", "parvani", "normal"])
        mode_mult = rnd.choice([1.0, 1.0, 0.7])
        scn = {"surges": {}, "diverted": {}, "regulated": set(), "holding_open": set()}
        h0 = 4.0
        n = int(10 * 3600 / dt)
        events = []
        for _ in range(rnd.randint(1, 3)):
            z = rnd.choice(target_zones)
            st = rnd.randint(20, n - 200) * dt
            events.append(("surge", st, z, rnd.uniform(1.4, 2.8), rnd.uniform(8, 25)))
            if rnd.random() < 0.5:
                events.append(("divert", st + rnd.randint(20, 50) * 60, z, None, None))
        # scheduled events (ritual calendar) so the model learns their effect at each horizon
        groups = list(dynamics.EVENT_ZONES.values()) + [[z] for z in target_zones]
        scn["events"] = [{"t": rnd.randint(60, int(n * dt / 60) - 60) * 60, "zones": rnd.choice(groups),
                          "amp": rnd.choice([0.15, 0.3, 0.6, 0.8]), "width_min": rnd.uniform(35, 70)} for _ in range(rnd.randint(0, 2))]
        cur = {z: zones[z]["base_peak"] * dynamics.day_profile(h0, profile) * mode_mult for z in target_zones}
        series = {z: [] for z in target_zones}
        for i in range(n):
            ts = i * dt
            for ev in events:
                if ev[1] == ts:
                    if ev[0] == "surge":
                        scn["surges"][ev[2]] = {"start": ts, "intensity": ev[3], "ramp_min": ev[4]}
                    elif ev[0] == "divert":
                        scn["diverted"][ev[2]] = "Z-KT" if ev[2] != "Z-KT" else "Z-MK"
            tg = dynamics.targets(zones, h0 + ts / 3600, ts, profile, mode_mult, scn, gate_zone)
            cur = dynamics.step(cur, tg)
            for z in target_zones:
                cur[z] = max(0.0, cur[z] * (1 + rnd.gauss(0, 0.02)))
                series[z].append(cur[z])
        step5 = int(300 / dt)
        for z in target_zones:
            s = series[z]
            hb = world.settings["density_bands"].get(zones[z]["type"], {"high": 3.0})["high"]
            for i in range(int(30 * 60 / dt), n - int(max(HORIZONS) * 60 / dt), step5):
                lags = [s[i - int(l * 60 / dt)] for l in LAGS]
                X.append(_features(s[i], lags, h0 + i * dt / 3600, profile, zones[z]["base_peak"], hb,
                                   _event_vector(scn["events"], z, i * dt)))
                for h in HORIZONS:
                    Y[h].append(s[i + int(h * 60 / dt)])
    return np.array(X), {h: np.array(v) for h, v in Y.items()}


class Forecaster:
    def __init__(self):
        self.models = {}
        self.engine = "trend"
        self.trained_at = None
        self.train_rows = 0
        self.train_seconds = 0

    def train(self, world, extra=None, runs=36):
        t0 = time.time()
        X, Y = generate_training(world, runs=runs)
        if extra is not None and len(extra[0]):
            X = np.vstack([X, extra[0]])
            for h in HORIZONS:
                Y[h] = np.concatenate([Y[h], extra[1][h]])
        self.train_rows = len(X)
        if lgb is None:
            self.engine = "trend"
            return
        for h in HORIZONS:
            for q in QUANTILES:
                m = lgb.LGBMRegressor(objective="quantile", alpha=q, n_estimators=160, learning_rate=0.06,
                                      num_leaves=31, min_child_samples=20, verbose=-1)
                m.fit(X, Y[h])
                self.models[(h, q)] = m
        self.engine = "LightGBM quantile (trained on simulation runs)"
        self.trained_at = world.iso()
        self.train_seconds = round(time.time() - t0, 1)

    def _lag(self, hist, tsec, minutes):
        target = tsec - minutes * 60
        best = None
        for ts, v in reversed(hist):
            if ts <= target:
                best = v
                break
        return best

    def gate_passed(self, world):
        return bool(world.settings.get("forecast_gate", {}).get("passed"))

    def _horizons(self, world, zid, which):
        st = world.zone_state[zid]
        hist = st["hist"]
        z = world.d["zones"][zid]
        rho = st["smoothed"]
        tsec = world.tsec
        lags = [self._lag(hist, tsec, l) for l in LAGS]
        if which == "model":
            if not (self.models and all(l is not None for l in lags)):
                return None
            b = world.bands(zid)
            f = np.array([_features(rho, lags, world.hour(), world.settings.get("day_profile", "shahi_snan"), z.get("base_peak", 1.0), b["high"],
                                    _event_vector(world.scn.get("events"), zid, tsec))])
            res = {}
            for h in HORIZONS:
                vals = sorted(max(0.0, float(self.models[(h, q)].predict(f)[0])) for q in QUANTILES)
                res[h] = {"p10": round(vals[0], 2), "p50": round(vals[1], 2), "p90": round(vals[2], 2)}
            return res
        # fallback: the recent change persists for ~20 min, then the zone follows the day's arrival curve and the
        # calendar relative to now (a straight line drifts badly at 1-2 h)
        l10 = self._lag(hist, tsec, 10)
        slope = (rho - l10) / 10 if l10 is not None else 0.0
        profile = world.settings.get("day_profile", "shahi_snan")
        hour = world.hour()
        ev = _event_vector(world.scn.get("events"), zid, tsec)
        ref = max(dynamics.day_profile(hour, profile) * ev[0], 0.05)
        res = {}
        for i, h in enumerate(HORIZONS):
            ratio = min(4.0, max(0.25, dynamics.day_profile(hour + h / 60, profile) * ev[i + 1] / ref))
            p = max(0.0, (rho + slope * min(h, 20) * 0.6) * ratio)
            spread = 0.15 + 0.05 * h / 30                     # wider range further ahead
            res[h] = {"p10": round(p * (1 - spread), 2), "p50": round(p, 2), "p90": round(p * (1 + spread), 2)}
        return res

    def predict_zone(self, world, zid, which="auto"):
        """P-07: the model forecast is shown only after it passes the validation gate; until then the trend
        projection is shown and labelled (the model keeps running in shadow mode for accuracy tracking)."""
        st = world.zone_state[zid]
        z = world.d["zones"][zid]
        rho = st["smoothed"]
        b = world.bands(zid)
        use_model = which == "model" or (which == "auto" and self.gate_passed(world))
        res = self._horizons(world, zid, "model") if use_model else None
        if res is not None:
            engine, fallback = self.engine, False
        else:
            res = self._horizons(world, zid, "trend")
            fallback = which != "trend"
            engine = ("Projection along the day profile and calendar – model in validation gate (P-07)" if self.models and not self.gate_passed(world)
                      else "Projection along the day profile and calendar (fallback)")
        xs = [0] + HORIZONS
        ys = [rho] + [res[h]["p50"] for h in HORIZONS]
        curve = np.interp(np.arange(0, max(HORIZONS) + 1), xs, ys)

        def first(th):
            if rho >= th:
                return 0
            idx = np.where(curve >= th)[0]
            return int(idx[0]) if len(idx) else None
        width = (res[30]["p90"] - res[30]["p10"]) / max(2 * max(res[30]["p50"], 0.5), 1e-6)
        conf = round(float(min(0.95, max(0.5, 1 - width))), 2)
        out = st.get("outlook") or {}
        events = [{"name": e.get("name"), "in_min": round((e["t"] - world.tsec) / 60)} for e in (world.scn.get("events") or [])
                  if zid in e["zones"] and -60 <= (e["t"] - world.tsec) / 60 <= max(HORIZONS) + 30]
        return {"zone_id": zid, "now": round(rho, 2), "horizons": res, "time_to_high_min": first(b["high"]),
                "simulated": out.get("points"), "sim_time_to_high_min": out.get("time_to_high_min"),
                "sim_time_to_critical_min": out.get("time_to_critical_min"), "events": events,
                "time_to_critical_min": first(b["critical"]), "confidence": conf, "engine": engine, "fallback": fallback,
                "gate_passed": self.gate_passed(world), "made_at": world.iso(), "low_confidence": st.get("low_conf", False),
                "pct_of_safe": round(100 * ys[1] / max(world.settings["safe_density"].get(z["type"], 2.5), 0.1), 0)}

    def run_all(self, world):
        outlook(world)
        out = {}
        for zid, z in world.d["zones"].items():
            if z["type"] == "holding":
                continue
            fc = self.predict_zone(world, zid)
            world.zone_state[zid]["forecast"] = fc
            out[zid] = fc
            for which in ("model", "trend"):          # both evaluated: model in shadow mode until the gate passes
                hz = self._horizons(world, zid, which)
                if hz:
                    for h in HORIZONS:
                        world.forecast_pending.append((world.tsec + h * 60, zid, h, hz[h]["p50"], world.tsec, which))
        return out

    def evaluate(self, world):
        """Compare matured forecasts with actuals (P-07 accuracy tracking, per engine)."""
        keep = []
        now = world.tsec
        for item in world.forecast_pending:
            due, zid, h, p50, made, which = item if len(item) == 6 else (*item, "model")
            if due <= now:
                actual = world.zone_state[zid]["smoothed"]
                key = f"{which}:{h}"
                world.forecast_errors[key].append({"zone_id": zid, "made": made, "due": due, "forecast": p50,
                                                   "actual": round(actual, 2), "abs_err": round(abs(actual - p50), 3)})
                if len(world.forecast_errors[key]) > 3000:
                    world.forecast_errors[key] = world.forecast_errors[key][-3000:]
            else:
                keep.append(item)
        world.forecast_pending.clear()
        world.forecast_pending.extend(keep)

    def live_training_rows(self, world):
        """Build supervised rows from the live history (recalibration)."""
        X, Y = [], {h: [] for h in HORIZONS}
        profile = world.settings.get("day_profile", "shahi_snan")
        for zid, st in world.zone_state.items():
            z = world.d["zones"][zid]
            if z["type"] == "holding":
                continue
            hist = list(st["hist"])
            if len(hist) < 260:
                continue
            ts = {t: v for t, v in hist}
            keys = sorted(ts)
            for t in keys[::10]:
                need = [t - l * 60 for l in LAGS] + [t + h * 60 for h in HORIZONS]
                if all(k in ts for k in need):
                    hb = world.bands(zid)["high"]
                    from datetime import timedelta
                    hour = world.hour(world.t - timedelta(seconds=world.tsec - t))
                    X.append(_features(ts[t], [ts[t - l * 60] for l in LAGS], hour, profile, z.get("base_peak", 1), hb,
                                       _event_vector(world.scn.get("events"), zid, t)))
                    for h in HORIZONS:
                        Y[h].append(ts[t + h * 60])
        return np.array(X) if X else np.zeros((0, len(FEATURE_NAMES))), {h: np.array(v) for h, v in Y.items()}


def outlook(world, minutes=120, scn=None, dt_s=60):
    """'Simulated from now': run the zone dynamics forward from the live densities with the current gates,
    diversions, holding areas, surges and calendar. Stored per zone (5-min points, time to High / Critical)."""
    import copy
    from ..engine import ops
    base = world.scn
    scn = scn or {"surges": copy.deepcopy(base["surges"]), "diverted": dict(base["diverted"]), "regulated": set(base["regulated"]),
                  "holding_open": set(base["holding_open"]), "events": list(base.get("events") or [])}
    current = {z: st["smoothed"] for z, st in world.zone_state.items()}
    mode_mult = 1.0 if world.settings.get("mode") == "peak" else 0.6
    proj = dynamics.project(ops.zone_specs(world), current, world.hour(), world.tsec, world.settings.get("day_profile", "shahi_snan"),
                            mode_mult, scn, ops.gate_zone(world), minutes=minutes, dt_s=dt_s)
    per = 300 // dt_s
    res = {}
    for zid, st in world.zone_state.items():
        if world.d["zones"][zid]["type"] == "holding":
            continue
        series = [p.get(zid, 0.0) for p in proj]
        b = world.bands(zid)

        def first(th):
            if st["smoothed"] >= th:
                return 0
            return next(((i + 1) * dt_s // 60 for i, v in enumerate(series) if v >= th), None)
        pts = [[world.tsec + (i + 1) * dt_s, round(v, 2)] for i, v in enumerate(series) if (i + 1) % per == 0]
        peak_i = max(range(len(series)), key=lambda i: series[i]) if series else 0
        o = {"points": pts, "peak": round(max(series), 2) if series else None, "peak_in_min": (peak_i + 1) * dt_s // 60,
             "peak_cls": world.classify(zid, max(series)) if series else None, "time_to_high_min": first(b["high"]),
             "time_to_critical_min": first(b["critical"]), "minutes_above_high": sum(dt_s / 60 for v in series if v >= b["high"]),
             "at": {h: round(series[int(h * 60 / dt_s) - 1], 2) for h in (30, 60, 90, 120) if int(h * 60 / dt_s) <= len(series)}}
        st["outlook"] = o
        res[zid] = o
    world.outlook_made = world.tsec
    return res


def accuracy(world):
    out = {}
    for which in ("model", "trend"):
        out[which] = {}
        for h in HORIZONS:
            errs = world.forecast_errors.get(f"{which}:{h}", [])
            if errs:
                a = np.array([e["abs_err"] for e in errs])
                act = np.array([max(e["actual"], 0.2) for e in errs])
                out[which][h] = {"n": len(errs), "mae": round(float(a.mean()), 3), "mape_pct": round(float((a / act).mean() * 100), 1),
                                 "recent": errs[-60:]}
            else:
                out[which][h] = {"n": 0, "mae": None, "mape_pct": None, "recent": []}
    return out


def gate_status(world):
    g = world.settings.get("forecast_gate", {})
    acc = accuracy(world)
    m = acc["model"][30]
    eligible = bool(m["n"] >= g.get("min_samples", 60) and m["mae"] is not None and m["mae"] <= g.get("max_mae", 0.35))
    return {"passed": bool(g.get("passed")), "passed_at": g.get("passed_at"), "approved_by": g.get("approved_by"),
            "max_mae": g.get("max_mae"), "min_samples": g.get("min_samples"), "model_mae_30": m["mae"], "model_n_30": m["n"],
            "trend_mae_30": acc["trend"][30]["mae"], "eligible": eligible,
            "rule": "Model shown to operators only after forecast-vs-actual error on trial days is below the agreed limit (set with GPMA)."}
