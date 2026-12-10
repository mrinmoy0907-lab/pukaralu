"""Corridor Digital Twin POC: M0 baseline day, M1 flood + evacuation, M2 junction incident; six-stage walkthrough,
what-if inputs, sensitivity, synthetic feeds, registers / model card / walkthrough note, ACT (alerts into the twin).

All inputs are the site's ``poc/corridor_sim.json`` (declared SIM values) merged with git-ignored ``poc/private/*.json``."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..poc import chain, config as pcfg, crowd, docs, feeds, flood, junction, regional, scenarios as S
from .deps import get_site

router = APIRouter(prefix="/api/poc", tags=["poc"])


def _cfg(db: Session, site_id: int) -> tuple[object, dict]:
    site = get_site(db, site_id)
    try:
        return site, pcfg.load(site)
    except pcfg.PocError as e:
        raise HTTPException(404, str(e)) from e


def _layers(site) -> dict:
    vec = pcfg.folder_for(site) / "vector"
    out = {}
    for k in ("corridor_sim", "precinct_sim"):
        f = vec / f"{k}.geojson"
        out[k] = json.loads(f.read_text()) if f.exists() else {"type": "FeatureCollection", "features": []}
    return out


def _route(layers: dict, chain_key: str = "shuttle") -> list:
    f = next((f for f in layers["corridor_sim"]["features"] if f["properties"].get("chain") == chain_key), None)
    return f["geometry"]["coordinates"] if f else []


def _live_persons(site_id: int) -> dict | None:
    try:
        from ..ops.world import registry

        w = registry().get(site_id)
        z = {k: (x.get("count") or 0) for k, x in w.live_zones.items()}
    except Exception:  # noqa: BLE001 - the live twin is optional here
        return None
    out = {"ghat_main": z.get("ghat_main", 0) + z.get("bath_main", 0), "ghat_alt": z.get("ghat_alt", 0) + z.get("bath_alt", 0)}
    return out if sum(out.values()) > 0 else None


def _run(cfg, scenario, body, site_id):
    try:
        kw = {}
        if scenario == "m1" and body.get("use_live"):
            kw["live_persons"] = _live_persons(site_id)
        return S.run(cfg, scenario, body.get("input"), body.get("whatif"), **kw)
    except (pcfg.PocError, KeyError, ValueError) as e:
        raise HTTPException(422, str(e)) from e


@router.get("/{site_id}")
def overview(site_id: int, db: Session = Depends(get_db)):
    site, cfg = _cfg(db, site_id)
    return {"site_id": site.id, "name": site.name, "overrides": cfg.get("_overrides", []), "stages": S.STAGES,
            "assumptions": pcfg.assumptions(cfg), "feeds": feeds.meta(), "playbook": junction.PLAYBOOK,
            "junction": {"arms": cfg["junction"]["arms"], "phases": cfg["junction"]["phases"]},
            "exits": cfg["evacuation"]["exits"], "ghats": cfg["ghats"]["items"], "ghat_elements": cfg["ghats"]["elements"],
            "holding": cfg["holding"]["areas"], "alternates": pcfg.v(cfg, "junction.alternates"),
            "defaults": {sc: S.defaults(cfg, sc) for sc in ("m0", "m1", "m2")}, "kpi_default": S.KPI_DEFAULT,
            "regional": regional.flow(cfg), "sim": not cfg.get("_overrides")}


@router.get("/{site_id}/layers")
def layers(site_id: int, db: Session = Depends(get_db)):
    site, _ = _cfg(db, site_id)
    return _layers(site)


@router.post("/{site_id}/run/{scenario}")
def run(site_id: int, scenario: str, body: dict = Body(default={}), db: Session = Depends(get_db)):
    site, cfg = _cfg(db, site_id)
    res = _run(cfg, scenario, body, site_id)
    if scenario == "m0":
        res["regional"] = regional.flow(cfg)
    if body.get("crowd", True):
        res["crowd"] = _crowd(site, cfg, scenario, res, body.get("crowd_engine", "macro_ctm"))
    res["stages"] = S.walkthrough(cfg, scenario, res, feeds.meta())
    if scenario == "m0":
        lay = _layers(site)
        res["circulation"] = docs.circulation_geojson(cfg, res, lay["corridor_sim"], lay["precinct_sim"])
    res["generated_at"] = datetime.now(timezone.utc).isoformat()
    res["tag"] = "SIM" if not cfg.get("_overrides") else "SIM + issued"
    return res


def _crowd(site, cfg, scenario, res, engine):
    if engine not in ("macro_ctm", "jupedsim"):
        raise HTTPException(422, "crowd_engine is macro_ctm or jupedsim")
    folder = pcfg.folder_for(site)
    try:
        if scenario == "m0":
            return crowd.m0_peak(folder, cfg, res, engine)
        if scenario == "m1":
            return crowd.m1_evacuation(folder, cfg, res, engine) if res.get("affected") else None
        return crowd.m2_ip_surge(folder, cfg, res, engine)
    except Exception as e:  # noqa: BLE001 - the corridor result stays usable if the precinct run fails
        return {"error": f"crowd simulation failed: {e}"}


@router.post("/{site_id}/sensitivity")
def sensitivity(site_id: int, body: dict = Body(default={}), db: Session = Depends(get_db)):
    _, cfg = _cfg(db, site_id)
    sc = body.get("scenario", "m0")
    try:
        c = pcfg.apply_whatif(cfg, body.get("whatif"))
        return S.sensitivity(c, sc, body.get("input"), delta=float(body.get("delta", 0.2)), kpi=body.get("kpi"), paths=body.get("paths"),
                             limit=int(body.get("limit", 14)))
    except (pcfg.PocError, KeyError, ValueError) as e:
        raise HTTPException(422, str(e)) from e


@router.get("/{site_id}/buses")
def buses(site_id: int, clock: str = "09:00", db: Session = Depends(get_db)):
    """Shuttle positions (lon/lat) on the route at a clock time of the baseline day."""
    site, cfg = _cfg(db, site_id)
    hh, mm = (int(x) for x in clock.split(":"))
    m = hh * 60 + mm - S.M0_DEFAULT["start_min"]
    if m < 0:
        raise HTTPException(422, "clock before the simulated day start")
    r = chain.simulate(cfg, start_min=S.M0_DEFAULT["start_min"], minutes=m + 1, bus_snapshots=[m])
    route = _route(_layers(site))
    snap = r["bus_snapshots"].get(m) or next(iter(r["bus_snapshots"].values()), [])
    pos = chain.bus_positions(route, snap, r["params"]["route_km"]) if route else []
    return {"clock": clock, "buses": [{**{k: x for k, x in b.items() if k not in ("x", "y")}, "lon": b["x"], "lat": b["y"]} for b in pos], "tag": "SIM"}


@router.get("/{site_id}/feeds")
def feeds_meta(site_id: int, db: Session = Depends(get_db)):
    _cfg(db, site_id)
    return feeds.meta()


@router.get("/{site_id}/feeds/{key}")
def feed(site_id: int, key: str, format: str = "json", limit: int | None = None, db: Session = Depends(get_db)):
    site, cfg = _cfg(db, site_id)
    try:
        rows = feeds.generate(cfg, key, route_lonlat=_route(_layers(site)), limit=limit)
    except KeyError as e:
        raise HTTPException(404, f"unknown feed {key}") from e
    if format == "csv":
        buf = io.StringIO()
        keys = list(dict.fromkeys(k for r in rows for k in r))
        w = csv.DictWriter(buf, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="SIM_{key}.csv"'})
    return {"feed": next(f for f in feeds.meta() if f["key"] == key), "rows": rows}


@router.get("/{site_id}/circulation.geojson")
def circulation_geojson(site_id: int, db: Session = Depends(get_db)):
    site, cfg = _cfg(db, site_id)
    lay = _layers(site)
    return docs.circulation_geojson(cfg, S.run(cfg, "m0"), lay["corridor_sim"], lay["precinct_sim"])


def _file(data: bytes, name: str, media: str) -> Response:
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/{site_id}/circulation.pdf")
def circulation_pdf(site_id: int, db: Session = Depends(get_db)):
    site, cfg = _cfg(db, site_id)
    lay = _layers(site)
    m0 = S.run(cfg, "m0")
    return _file(docs.circulation_pdf(docs.circulation_geojson(cfg, m0, lay["corridor_sim"], lay["precinct_sim"]), m0),
                 "circulation_map_SIM.pdf", "application/pdf")


def _accuracy(site_id: int, db: Session) -> dict | None:
    try:
        from ..ops import accuracy

        return accuracy.report(db, site_id)
    except Exception:  # noqa: BLE001 - accuracy needs annotations; optional in the registers
        return None


@router.get("/{site_id}/registers.xlsx")
def registers(site_id: int, sensitivity: bool = True, db: Session = Depends(get_db)):
    _, cfg = _cfg(db, site_id)
    sens = {sc: S.sensitivity(cfg, sc, limit=10) for sc in ("m0", "m1", "m2")} if sensitivity else None
    return _file(docs.registers_xlsx(cfg, feeds.meta(), sens, _accuracy(site_id, db)), "POC_registers_SIM.xlsx",
                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.get("/{site_id}/model-card.pdf")
def model_card(site_id: int, db: Session = Depends(get_db)):
    _, cfg = _cfg(db, site_id)
    return _file(docs.model_card_pdf(cfg, flood.calibration(cfg)), "model_card_SIM.pdf", "application/pdf")


@router.get("/{site_id}/walkthrough.pdf")
def walkthrough_pdf(site_id: int, db: Session = Depends(get_db)):
    _, cfg = _cfg(db, site_id)
    res = {sc: S.run(cfg, sc) for sc in ("m0", "m1", "m2")}
    stages = {sc: S.walkthrough(cfg, sc, r, feeds.meta()) for sc, r in res.items()}
    sens = {sc: S.sensitivity(cfg, sc, limit=8) for sc in res}
    return _file(docs.walkthrough_pdf(cfg, res, stages, sens, _accuracy(site_id, db)), "walkthrough_note_SIM.pdf", "application/pdf")


@router.post("/{site_id}/act")
def act(site_id: int, body: dict = Body(default={}), db: Session = Depends(get_db)):
    """ACT: raise the scenario's alert in the live twin with the planned, timed actions (operator approves as usual)."""
    _, cfg = _cfg(db, site_id)
    sc = body.get("scenario", "m1")
    res = _run(cfg, sc, body, site_id)
    from ..ops.world import registry

    w = registry().get(site_id)
    raised = []
    with w.lock:
        if sc == "m1":
            plan = res["plan"]
            if not res["affected"]:
                return {"raised": [], "note": "no ghat element floods in this forecast"}
            acts = [{"label": a["action"], "agency": a["agency"], "at": f"T{a['forecast_min']:+.0f} min ({a['clock']})"}
                    for a in (res["cascade"] or {}).get("actions", [])]
            first = min(r["water_p10_min"] for r in plan["rows"] if r["water_p10_min"] is not None)
            a = w.raise_alert("ghat_flood_forecast", key=f"poc-m1-{site_id}", zone_id="ghat_main", source="poc:m1",
                              fmt={"ghat": ", ".join(res["affected"]), "minutes": round(first)},
                              details={"trigger_min": plan["trigger_min"], "all_out_before_water": plan["all_out_before_water"],
                                       "min_margin_min": plan["min_margin_min"], "tag": res.get("tag", "SIM")}, actions=acts)
            raised.append(a["id"])
        elif sc == "m2":
            inp = res["input"]
            steps = res["playbook"]["steps"]
            acts = [{"label": s["label"], "agency": s["agency"], "at": f"T+{s['start_min']:.0f} min"} for s in sorted(steps, key=lambda s: s["start_min"])]
            a = w.raise_alert("junction_blocked", key=f"poc-m2-{site_id}", source="poc:m2",
                              fmt={"junction": "J1", "kind": inp["kind"], "lanes": inp["lanes_blocked"], "arm": inp["arm"]},
                              details={"spillback": res["playbook"]["no_action"]["spillback"], "tag": "SIM"}, actions=acts)
            raised.append(a["id"])
        else:
            ttc = next((x for x in res["answers"]["q3_time_to_capacity"] if x["id"] == "op"), None)
            peak = res["kpis"]["op_fill_peak"]
            if peak >= 0.9:
                at = next((b["peak_at"] for b in res["bottlenecks"] if b["id"] == "op"), "-")
                a = w.raise_alert("op_capacity", key=f"poc-m0-{site_id}", source="poc:m0", fmt={"value": round(peak * 100), "at": at},
                                  details={"time_to_capacity": ttc, "tag": "SIM"})
                raised.append(a["id"])
    return {"raised": raised, "scenario": sc}
