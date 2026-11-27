"""'Next hours' forecasts: one run per demand band, compared on clock time."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..geo.site_model import build_site_model
from ..models import Forecast, Run, Scenario
from ..services import forecast as fsvc
from ..services import sites as svc
from ..sim.presets import build_presets
from ..sim.runner import load
from .deps import get_site, run_dict
from .runs import _dir, launch_run
from .scenarios import parse_config

router = APIRouter(prefix="/api", tags=["forecasts"])


def _dict(db: Session, f: Forecast, with_results: bool = False) -> dict:
    runs = {b: db.get(Run, rid) for b, rid in (f.run_ids or {}).items()}
    status = "completed" if runs and all(r and r.status == "completed" for r in runs.values()) else \
        "failed" if any(r is None or r.status in ("failed", "cancelled") for r in runs.values()) else "running"
    d = {"id": f.id, "site_id": f.site_id, "name": f.name, "params": f.params, "initial_state": f.initial_state,
         "created_at": f.created_at.isoformat() if f.created_at else None, "status": status,
         "runs": {b: (run_dict(r) if r else None) for b, r in runs.items()},
         "progress": round(sum((r.progress if r else 0) for r in runs.values()) / max(len(runs), 1), 3)}
    if with_results and status == "completed":
        analyses = {b: load(_dir(r.id) / "analysis.json.gz") for b, r in runs.items()}
        series = {b: load(_dir(r.id) / "series.json.gz") for b, r in runs.items()}
        d["result"] = fsvc.compare(f.params, analyses, series)
        d["series"] = {b: {"times": s["times"], "zones": {z: v["density"] for z, v in s["zones"].items()},
                           "total_in_site": s["total_in_site"]} for b, s in series.items()}
    return d


@router.get("/sites/{site_id}/forecast-state")
def forecast_state(site_id: int, db: Session = Depends(get_db)):
    """The current state a forecast would start from (latest observed counts)."""
    s = get_site(db, site_id)
    m = build_site_model(svc.site_features(db, site_id), (s.origin_lon, s.origin_lat))
    return fsvc.current_state(db, site_id, m)


@router.post("/sites/{site_id}/forecasts", status_code=202)
def create_forecast(site_id: int, body: fsvc.ForecastIn, db: Session = Depends(get_db)):
    site = get_site(db, site_id)
    feats = svc.site_features(db, site_id)
    model = build_site_model(feats, (site.origin_lon, site.origin_lat))
    if body.base_scenario_id:
        sc = db.get(Scenario, body.base_scenario_id)
        if sc is None or sc.site_id != site_id:
            raise HTTPException(404, "base scenario not found for this site")
        base = dict(sc.config)
    else:
        presets = build_presets(feats, (site.origin_lon, site.origin_lat))
        if "normal" not in presets:
            raise HTTPException(422, "choose a base scenario (no default destinations could be derived for this site)")
        base = presets["normal"]
    if not body.arrivals:
        raise HTTPException(422, "enter an arrival forecast (persons per hour) for at least one gate")
    for a in body.arrivals:
        if a.gate_id not in model.gates:
            raise HTTPException(422, f"unknown gate '{a.gate_id}'")
    state = fsvc.current_state(db, site_id, model) if body.use_observations else {"used": [], "skipped": []}
    try:
        cfgs = fsvc.band_configs(base, body, state)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    f = Forecast(site_id=site_id, name=body.name, params=body.model_dump(mode="json"), run_ids={}, initial_state=state)
    db.add(f)
    db.commit()
    ids = {}
    for band, cfg in cfgs.items():
        run = launch_run(db, site, parse_config(cfg), cfg["name"], None)
        ids[band] = run.id
    f.run_ids = ids
    db.commit()
    return _dict(db, f)


@router.get("/sites/{site_id}/forecasts")
def list_forecasts(site_id: int, db: Session = Depends(get_db)):
    get_site(db, site_id)
    return [_dict(db, f) for f in db.scalars(select(Forecast).where(Forecast.site_id == site_id).order_by(Forecast.id.desc()))]


@router.get("/forecasts/{fid}")
def get_forecast(fid: int, db: Session = Depends(get_db)):
    f = db.get(Forecast, fid)
    if f is None:
        raise HTTPException(404, "forecast not found")
    return _dict(db, f, with_results=True)


@router.delete("/forecasts/{fid}", status_code=204)
def delete_forecast(fid: int, db: Session = Depends(get_db)):
    f = db.get(Forecast, fid)
    if f is None:
        raise HTTPException(404, "forecast not found")
    db.delete(f)
    db.commit()
