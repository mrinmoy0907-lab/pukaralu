"""Synthetic (SIM) feeds for the POC: reproducible from a seed, every record tagged ``SIM``.

They are generated from the corridor models (M0 chain for the SIM day, M1 storm for the hydrology) plus seeded
measurement noise, so a feed and the model that consumes it are consistent and the run can be repeated exactly.
"""
from __future__ import annotations

import numpy as np

from . import chain, flood
from .config import v

FEEDS = [
    {"key": "rainfall", "name": "Rain gauge RG-1 (5-min rainfall)", "unit": "mm / 5 min", "cadence_min": 5, "seed": 101, "used_by": "M1",
     "generator": "Design storm (peaked) over the catchment + lognormal gauge noise (cv 10 %)"},
    {"key": "dam_release", "name": "Upstream dam release", "unit": "m3/s", "cadence_min": 15, "seed": 102, "used_by": "M1",
     "generator": "Step release schedule from the dam operator (SIM)"},
    {"key": "river_stage", "name": "River gauge near the ghats", "unit": "m RL", "cadence_min": 5, "seed": 103, "used_by": "M1",
     "generator": "Stage from the M1 hydrograph through the rating curve + gauge noise (sd 2 cm)"},
    {"key": "op_occupancy", "name": "Outer Parking occupancy (entry/exit loops)", "unit": "vehicles", "cadence_min": 5, "seed": 104,
     "used_by": "M0, M2", "generator": "M0 chain OP stock + loop-count drift (sd 1 %)"},
    {"key": "ip_occupancy", "name": "Inner Parking bays occupied", "unit": "buses", "cadence_min": 5, "seed": 105, "used_by": "M0",
     "generator": "M0 chain buses at IP"},
    {"key": "nh_counts", "name": "ANPR-NH classified counts", "unit": "vehicles / 5 min", "cadence_min": 5, "seed": 106, "used_by": "M0, M2",
     "generator": "M0 vehicle arrivals x vehicle mix, Poisson counts"},
    {"key": "shuttle_avl", "name": "MSRTC shuttle AVL (GPS)", "unit": "position", "cadence_min": 5, "seed": 107, "used_by": "M0, M2",
     "generator": "M0 bus fleet states mapped onto the route + GPS jitter (sd 8 m)"},
    {"key": "wifi_ble", "name": "Wi-Fi / BLE probe counts per area", "unit": "unique devices / 5 min", "cadence_min": 5, "seed": 108,
     "used_by": "M0, M1", "generator": "Persons per area x device penetration (SIM 0.35) x MAC-randomisation factor, binomial"},
]
TAG = "SIM"


def meta() -> list[dict]:
    return [{**f, "tag": TAG} for f in FEEDS]


def _clock(m: float) -> str:
    return chain.hhmm(m)


def generate(cfg: dict, key: str, *, start_min: float = 180, minutes: float = 900, storm: dict | None = None, storm_t0_clock: float = 420,
             route_lonlat: list | None = None, limit: int | None = None) -> list[dict]:
    f = next((x for x in FEEDS if x["key"] == key), None)
    if f is None:
        raise KeyError(key)
    rng = np.random.default_rng(f["seed"])
    rows: list[dict] = []
    if key in ("rainfall", "dam_release", "river_stage"):
        from .scenarios import defaults

        inp = {**defaults(cfg, "m1"), **(storm or {})}
        hy = flood.hydrograph(cfg, inp)
        t = hy["t_min"]
        if key == "rainfall":
            for i, m in enumerate(t):
                val = float(hy["rain_mm"][i]) * (float(rng.lognormal(0, 0.1)) if hy["rain_mm"][i] > 0 else 0)
                rows.append({"clock": _clock(storm_t0_clock + m), "value": round(val, 2)})
        elif key == "dam_release":
            for i, m in enumerate(t):
                if int(m) % 15 == 0:
                    rows.append({"clock": _clock(storm_t0_clock + m), "value": round(float(hy["release"][i]))})
        else:
            st = flood.stage(hy["q"], v(cfg, "flood.rating_ghat_a"))
            for i, m in enumerate(t):
                rows.append({"clock": _clock(storm_t0_clock + m), "value": round(float(st[i] + rng.normal(0, 0.02)), 2), "q_cumec": round(float(hy["q"][i]))})
    else:
        snaps = list(np.arange(0, minutes, 5.0)) if key == "shuttle_avl" else None
        run = chain.simulate(cfg, start_min=start_min, minutes=minutes, bus_snapshots=snaps)
        ser = run["series"]
        if key == "op_occupancy":
            for s in ser:
                rows.append({"clock": s["clock"], "value": round(s["op_vehicles"] * float(rng.normal(1, 0.01))), "capacity": run["params"]["op_capacity"]})
        elif key == "ip_occupancy":
            for s in ser:
                rows.append({"clock": s["clock"], "value": s["buses"]["ip"], "bays": int(v(cfg, "ip.bays"))})
        elif key == "nh_counts":
            mix = v(cfg, "demand.vehicle_mix")
            for s in ser:
                lam = s["veh_arr_ph"] / 12.0
                rows.append({"clock": s["clock"], **{k: int(rng.poisson(lam * share)) for k, share in mix.items()}})
        elif key == "shuttle_avl":
            from shapely.geometry import LineString

            ln = LineString(route_lonlat) if route_lonlat and len(route_lonlat) > 1 else None
            rk = run["params"]["route_km"]
            for m, snap in sorted(run["bus_snapshots"].items()):
                for b in snap:
                    frac = 0.0 if b["state"] in ("op_wait", "board") else 1.0 if b["state"] == "ip" else min(max(b["km"] / rk, 0), 1)
                    r = {"clock": _clock(start_min + m), "bus": f"MH-SIM-{b['id']:03d}", "state": b["state"], "km": b["km"], "load": b["load"]}
                    if ln is not None:
                        p = ln.interpolate(frac, normalized=True)
                        r["lon"] = round(p.x + float(rng.normal(0, 8e-5)), 6)
                        r["lat"] = round(p.y + float(rng.normal(0, 8e-5)), 6)
                    rows.append(r)
        elif key == "wifi_ble":
            pen = 0.35
            for s in ser:
                areas = {**{f"holding:{k}": x for k, x in s["holding"].items()}, **{f"ghat:{k}": x for k, x in s["ghats"].items()},
                         "walk_route": s["walk_persons"], "op_boarding": s["board_queue"]}
                for a, n in areas.items():
                    rows.append({"clock": s["clock"], "area": a, "value": int(rng.binomial(max(int(n), 0), pen) * float(rng.uniform(1.05, 1.25)))})
    for r in rows:
        r["tag"] = TAG
        r["seed"] = f["seed"]
    return rows[:limit] if limit else rows
