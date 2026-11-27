"""'Next hours' forecasts.

A forecast starts from the current state (the latest *observed* count in each area,
from Feeds & Sensors) and simulates the next 1-4 hours with an hourly arrival
forecast per entry gate. Each demand band (e.g. low x0.8 / expected x1.0 /
high x1.3) is a separate simulation. The result lists, on clock time, when each
zone first exceeds its configured density limit in each band, so operators can
see how much lead time they have to divert or meter arrivals.

It is a scenario projection, not a statistical prediction: its quality depends on
the arrival forecast and on the calibration of the simulation.
"""
from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Observation
from ..sim.config import ScenarioConfig


class ArrivalRow(BaseModel):
    gate_id: str
    hour: int = Field(..., ge=0, le=23, description="Hour offset from the forecast start (0 = first hour)")
    persons_per_hour: float = Field(..., ge=0, le=500000)


class ForecastIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    start_clock: str = Field("06:00", description="Clock time at the start of the forecast, HH:MM")
    horizon_h: int = Field(2, ge=1, le=4)
    engine: str = Field("macro_ctm", pattern="^(macro_ctm|jupedsim)$")
    base_scenario_id: int | None = None
    arrivals: list[ArrivalRow] = Field(default_factory=list)
    bands: dict[str, float] = Field(default_factory=lambda: {"low": 0.8, "expected": 1.0, "high": 1.3})
    use_observations: bool = True
    remaining_dwell_s: float = Field(1200, ge=0, le=6 * 3600)
    lead_time_min: float = Field(15, ge=0, le=240)

    @field_validator("start_clock")
    @classmethod
    def _clock(cls, v):
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
            raise ValueError("start_clock must be HH:MM")
        return v

    @field_validator("bands")
    @classmethod
    def _bands(cls, v):
        if not v or len(v) > 5 or any(not 0 < f <= 5 for f in v.values()):
            raise ValueError("bands: 1-5 entries with factors in (0, 5]")
        return v


def clock(start_clock: str, t: float | None) -> str | None:
    if t is None:
        return None
    h, m = (int(x) for x in start_clock.split(":"))
    total = h * 60 + m + int(round(t / 60.0))
    return f"{(total // 60) % 24:02d}:{total % 60:02d}"


def current_state(db: Session, site_id: int, model) -> dict:
    """Latest observed count per area (observations of kind 'observed')."""
    obs = list(db.scalars(select(Observation).where(Observation.site_id == site_id, Observation.kind == "observed")))
    latest: dict[str, Observation] = {}
    for o in obs:
        key = (o.observed_at.timestamp() if o.observed_at else 0.0, o.t_offset_s or 0.0)
        cur = latest.get(o.zone_fid)
        if cur is None or key >= (cur.observed_at.timestamp() if cur.observed_at else 0.0, cur.t_offset_s or 0.0):
            latest[o.zone_fid] = o
    used, skipped = [], []
    for fid, o in sorted(latest.items()):
        row = {"zone_id": fid, "count": o.count, "source": o.source,
               "observed_at": o.observed_at.isoformat() if o.observed_at else None, "t_offset_s": o.t_offset_s}
        if fid in model.areas and model.areas[fid].node is not None:
            used.append(row)
        else:
            skipped.append({**row, "reason": "only areas (holding, ghat, bathing, plaza ...) can be initial states"})
    return {"used": used, "skipped": skipped}


def band_configs(base: dict, p: ForecastIn, state: dict) -> dict[str, dict]:
    out = {}
    for band, f in p.bands.items():
        cfg = dict(base)
        cfg.update(
            name=f"{p.name} - {band}",
            description=f"Forecast from {p.start_clock} for {p.horizon_h} h, demand band '{band}' (x{f}).",
            engine=p.engine,
            time_step_s=1.0 if p.engine == "macro_ctm" else 0.05,
            output_interval_s=5.0 if p.engine == "macro_ctm" else 2.0,
            duration_s=p.horizon_h * 3600.0,
            demand=[{"gate_id": a.gate_id, "rate_per_min": a.persons_per_hour * f / 60.0, "start_s": a.hour * 3600.0,
                     "end_s": (a.hour + 1) * 3600.0} for a in p.arrivals if a.hour < p.horizon_h and a.persons_per_hour > 0],
            initial_population=[{"zone_id": s["zone_id"], "count": int(round(s["count"])), "dwell_s": p.remaining_dwell_s}
                                for s in state["used"] if s["count"] >= 1] if p.use_observations else [],
            evacuation=None,
            entry_restrictions=[r for r in base.get("entry_restrictions", []) if r.get("start_s", 0) < p.horizon_h * 3600],
        )
        out[band] = ScenarioConfig.model_validate(cfg).model_dump(mode="json")
    return out


def compare(p: dict, analyses: dict[str, dict], series: dict[str, dict]) -> dict:
    """Clock-time comparison of the band runs."""
    sc = p["start_clock"]
    lead = p.get("lead_time_min", 15) * 60.0
    bands = list(analyses)
    zones: dict[str, dict] = {}
    for band, a in analyses.items():
        s = series[band]
        times = s["times"]
        for z in a["zones"]:
            zs = s["zones"].get(z["zone_id"])
            if not zs:
                continue
            dens = zs["density"]
            first = next((t for t, d in zip(times, dens) if d > z["limit_ppm2"]), None)
            peak = max(dens) if dens else 0.0
            row = zones.setdefault(z["zone_id"], {"zone_id": z["zone_id"], "name": z["name"], "kind": z["kind"],
                                                  "limit_ppm2": z["limit_ppm2"], "bands": {}})
            row["bands"][band] = {"first_exceed_s": first, "first_exceed_clock": clock(sc, first),
                                  "peak_ppm2": round(peak, 2), "peak_clock": clock(sc, times[dens.index(peak)]) if dens else None}
    rows = list(zones.values())
    key = "expected" if "expected" in bands else bands[0]

    def sort_key(r):
        b = r["bands"].get(key) or {}
        fe = b.get("first_exceed_s")
        return (fe if fe is not None else 1e12, -(b.get("peak_ppm2") or 0))

    rows.sort(key=sort_key)
    actions = []
    for r in rows:
        firsts = [(b, v["first_exceed_s"]) for b, v in r["bands"].items() if v["first_exceed_s"] is not None]
        if not firsts:
            continue
        b_e, t_e = min(firsts, key=lambda x: x[1])
        act = max(0.0, t_e - lead)
        actions.append(f"{r['name']}: limit {r['limit_ppm2']} p/m2 first exceeded at {clock(sc, t_e)} ({b_e} demand). "
                       f"Act by {clock(sc, act)}: meter or divert arrivals, open holding capacity, or release earlier.")
    gates = {}
    holding = {}
    for band, a in analyses.items():
        for g, v in (a["queues"].get("entry_queue_peak") or {}).items():
            gates.setdefault(g, {})[band] = v
        for h in a.get("holding") or []:
            holding.setdefault(h["holding_id"], {"name": h["name"], "bands": {}})["bands"][band] = {
                "peak_occupancy_pct": h["peak_occupancy_pct"], "limit_reached_clock": clock(sc, h["time_limit_reached_s"])}
    summary = {band: {"peak_population": a["summary"]["peak_population_in_site"], "max_density_ppm2": a["summary"]["max_density_ppm2"],
                      "zones_over_limit": sum(1 for r in rows if (r["bands"].get(band) or {}).get("first_exceed_s") is not None)}
               for band, a in analyses.items()}
    return {"zones": rows, "actions": actions or ["No zone is projected to exceed its limit in any band."],
            "gate_queue_peaks": gates, "holding": holding, "band_summary": summary,
            "note": ("Scenario projection from the latest observed counts and the arrival forecast entered; "
                     "not a statistical prediction. Validate against observations as they come in.")}
