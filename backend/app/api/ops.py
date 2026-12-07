"""Operations API: the live twin (I1), cameras (C1/C2), alerts & SOP workflow (A1),
lost & found (I2), integration (I3), forecast (S3), traffic (S2), emergency (S4),
dashboard & reports (A2), pilgrim app (A3), search / info cards (V1), facilities &
layouts (V2). All simulated inputs are flagged ``sim``.
"""
from __future__ import annotations

import csv
import io
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import networkx as nx
from fastapi import APIRouter, Body, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from shapely.geometry import Point, mapping, shape
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import Observation
from ..ops import coverage as cov
from ..ops import reports as rep
from ..ops import traffic as trf
from ..ops.feeds import BUILTIN_SOURCES, COMMON_FIELDS, PROTOCOLS, map_payload
from ..ops.frames import frame_svg, snapshot_svg
from ..ops.rules import AGENCIES, AGENCY_ROLE, default_rules, default_thresholds
from ..ops.world import LEVELS, hhmm, parse_clock, registry
from ..services import sites as svc
from .deps import get_site

router = APIRouter(prefix="/api", tags=["operations"])

USER_TYPES = [
    {"key": "U1", "label": "ICCC Operator", "home": "density", "where": "ICCC desk"},
    {"key": "U2", "label": "ICCC Supervisor / Shift in-charge", "home": "alerts", "where": "ICCC"},
    {"key": "U3", "label": "Police Sector In-charge", "home": "field", "where": "Field, mobile / tablet"},
    {"key": "U4", "label": "Senior Official (Collector, SP, Authority head)", "home": "command", "where": "Command room, video wall"},
    {"key": "U5", "label": "Pushkaralu Authority Planner", "home": "areas", "where": "Office, desktop"},
    {"key": "U6", "label": "Health / Fire / SDRF Officer", "home": "field", "where": "Department control room, mobile"},
    {"key": "U7", "label": "Traffic Police / Transport Officer", "home": "traffic", "where": "Traffic control, mobile"},
    {"key": "U8", "label": "Lost & Found Help Desk", "home": "lostfound", "where": "Help desk counters"},
    {"key": "U9", "label": "Pilgrim", "home": "app", "where": "Mobile app"},
    {"key": "U10", "label": "System Admin / Integration Engineer", "home": "integration", "where": "AMNEX / ICCC tech team"},
    {"key": "U11", "label": "Camera SI / Maintenance", "home": "cameras", "where": "Field"},
]


def W(site_id: int, db: Session):
    get_site(db, site_id)
    try:
        return registry().get(site_id)
    except KeyError as exc:
        raise HTTPException(404, "site not found") from exc


@router.get("/ops/user-types")
def user_types():
    return {"user_types": USER_TYPES, "agencies": AGENCIES, "agency_role": AGENCY_ROLE}


# ---------------------------------------------------------------- state / clock / scenarios
@router.get("/ops/{site_id}/state")
def state(site_id: int, role: str = "U1", db: Session = Depends(get_db)):
    return W(site_id, db).state(role)


class ClockIn(BaseModel):
    action: str = Field(..., pattern="^(play|pause|speed|jump|step|sim_field)$")
    speed: float | None = Field(None, gt=0, le=600)
    to: str | None = None
    seconds: float | None = Field(None, gt=0, le=6 * 3600)
    sim_field: bool | None = None


@router.post("/ops/{site_id}/clock")
def clock(site_id: int, body: ClockIn, db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        if body.action == "play":
            w.running = True
        elif body.action == "pause":
            w.running = False
        elif body.action == "speed" and body.speed:
            w.speed = body.speed
        elif body.action == "step":
            w.advance(body.seconds or 60)
        elif body.action == "jump" and body.to:
            target = parse_clock(body.to)
            if target <= w.t:
                raise HTTPException(422, "can only jump forward on the Mela clock")
            w.advance(target - w.t)
        elif body.action == "sim_field":
            w.sim_field = bool(body.sim_field)
        w.save_state()
    return {"clock": hhmm(w.t, True), "running": w.running, "speed": w.speed, "sim_field": w.sim_field}


@router.post("/ops/{site_id}/scenario/{kind}")
def scenario(site_id: int, kind: str, body: dict = Body(default={}), role: str = "U1", db: Session = Depends(get_db)):
    try:
        return W(site_id, db).inject(kind, body or {}, role)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/ops/{site_id}/reload")
def reload(site_id: int, db: Session = Depends(get_db)):
    get_site(db, site_id)
    registry().reload(site_id)
    w = registry().get(site_id)
    return {"ok": True, "clock": hhmm(w.t, True)}


# ---------------------------------------------------------------- I1 zones
@router.get("/ops/{site_id}/zones/{zid}")
def zone_detail(site_id: int, zid: str, minutes: float = 60, db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        z = w.live_zones.get(zid)
        if z is None:
            raise HTTPException(404, "zone not found")
        series = [{"t": s["t"], "clock": hhmm(s["t"]), "density": s["zones"].get(zid, {}).get("d"), "count": s["zones"].get(zid, {}).get("c"),
                   "band": s["zones"].get(zid, {}).get("b")} for s in w.series if s["t"] >= w.t - minutes * 60]
        cams = [c for c in w.live_cams.values() if c["zone_id"] == zid or (z["level"] == "sector" and c["zone_id"] in z.get("members", []))]
        return {"zone": z, "series": series, "cameras": cams, "forecast": w.forecasts.get(zid), "nowcast": w.nowcast.get(zid),
                "alternates": w.alternate_ghats(zid) if z["level"] == "area" else [], "geometry": mapping(w.model.proj.to_wgs84(w.zones[zid]["polygon"]))}


@router.get("/ops/{site_id}/zones-geo")
def zones_geo(site_id: int, db: Session = Depends(get_db)):
    w = W(site_id, db)
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": zid, "geometry": mapping(w.model.proj.to_wgs84(z["polygon"])), "properties": {"name": z["name"], "kind": z["kind"], "level": z["level"]}}
        for zid, z in w.zones.items() if not z["polygon"].is_empty]}


# ---------------------------------------------------------------- C1 / C2 cameras
def _model(db, site_id):
    s = get_site(db, site_id)
    from ..geo.site_model import build_site_model

    feats = svc.site_features(db, site_id)
    return feats, build_site_model(feats, (s.origin_lon, s.origin_lat))


@router.get("/ops/{site_id}/coverage")
def coverage(site_id: int, include: str = "all", db: Session = Depends(get_db)):
    feats, m = _model(db, site_id)
    r = cov.coverage_report(m, feats, include=include)
    w = registry().worlds.get(site_id)
    if w:
        for c in r["cameras"]:
            live = w.live_cams.get(c["camera_id"], {})
            c["live_status"] = live.get("status", c["status"])
            c["person_count"] = live.get("person_count")
    return r


@router.get("/ops/{site_id}/cameras/nearest")
def nearest(site_id: int, lon: float, lat: float, limit: int = 4, db: Session = Depends(get_db)):
    feats, m = _model(db, site_id)
    rows = cov.nearest_cameras(m, feats, lon, lat, limit)
    w = registry().worlds.get(site_id)
    if w:
        for r in rows:
            r["status"] = w.live_cams.get(r["camera_id"], {}).get("status", r["status"])
    return {"cameras": rows}


@router.get("/ops/{site_id}/cameras/{camera_id}/frame.svg")
def frame(site_id: int, camera_id: str, db: Session = Depends(get_db)):
    w = W(site_id, db)
    live = w.live_cams.get(camera_id) or {}
    cam = next((c for c in w.cams if c.camera_id == camera_id), None)
    if cam is None:
        raise HTTPException(404, "camera not found")
    vid = cam.props.get("va_video")
    if vid and live.get("status") == "online" and live.get("video_status") == "done":
        # camera fed by an uploaded video: the annotated frame at the clip position the VA count came from
        from ..ops import video_va

        series = video_va.read_series(site_id, vid)
        i = next((k for k, s in enumerate(series) if s["t"] == live.get("video_t")), None)
        if i is not None:
            return FileResponse(video_va.frame_path(site_id, vid, series[i]["i"]), media_type="image/jpeg", headers={"Cache-Control": "no-store"})
    zone = w.zones.get(cam.zone_id, {}).get("name", cam.zone_id or "")
    svg = frame_svg(camera_id, hhmm(w.t, True), live.get("person_count"), live.get("status", cam.status), zone)
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@router.get("/ops/{site_id}/snapshot/{ref}.svg")
def snapshot(site_id: int, ref: str, db: Session = Depends(get_db)):
    w = W(site_id, db)
    cam, clock, label = "CAM", "", "match"
    for c in w.cases.values():
        for m in c["matches"]:
            if m["id"] == ref:
                cam, clock, label = m["camera_id"], m["clock"], f"face match {m['confidence']:.0%}"
    for e in w.va_events:
        if e["id"] == ref:
            cam, clock, label = e["camera_id"], e["clock"], "unattended object"
    return Response(snapshot_svg(ref, cam, clock, label), media_type="image/svg+xml")


@router.get("/ops/{site_id}/cameras/export.{fmt}")
def export_cameras(site_id: int, fmt: str, db: Session = Depends(get_db)):
    feats, m = _model(db, site_id)
    r = cov.coverage_report(m, feats)
    if fmt == "geojson":
        fc = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "id": c["camera_id"], "geometry": {"type": "Point", "coordinates": [c["lon"], c["lat"]]},
             "properties": {k: v for k, v in c.items() if k not in ("visible", "frustum", "counted", "lon", "lat")}} for c in r["cameras"]]}
        return Response(json.dumps(fc), media_type="application/geo+json", headers={"Content-Disposition": "attachment; filename=cameras.geojson"})
    if fmt != "csv":
        raise HTTPException(404, "csv or geojson")
    buf = io.StringIO()
    cols = ["camera_id", "name", "lat", "lon", "height_m", "bearing_deg", "fov_deg", "tilt_deg", "range_m", "zone_id", "counted_area_m2", "stream_url",
            "status", "stage", "visible_m2", "occluded_pct"]
    wr = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    wr.writeheader()
    for c in r["cameras"]:
        wr.writerow(c)
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=cameras.csv"})


@router.post("/ops/{site_id}/cameras/auto-place")
def auto_place(site_id: int, db: Session = Depends(get_db)):
    """Place SIM cameras (stage 'proposed') on the edge of every area that has none, looking at its centre."""
    site = get_site(db, site_id)
    feats, m = _model(db, site_id)
    have = {(f.get("properties") or {}).get("zone_id") for f in feats if (f.get("properties") or {}).get("pk_type") == "camera"}
    new = []
    n = sum(1 for f in feats if (f.get("properties") or {}).get("pk_type") == "camera")
    for a in m.areas.values():
        if a.id in have or a.node is None or a.usable_area < 50:
            continue
        c = a.polygon.centroid
        edge = a.polygon.exterior.interpolate(a.polygon.exterior.project(Point(c.x, c.y + 1e6)))
        bearing = math.degrees(math.atan2(c.x - edge.x, c.y - edge.y)) % 360
        rng = min(80.0, max(30.0, math.sqrt(a.usable_area) * 1.1))
        lon, lat = m.proj.xy_to_lonlat(edge.x, edge.y)
        n += 1
        new.append({"type": "Feature", "id": f"cam_auto_{n:02d}", "geometry": {"type": "Point", "coordinates": [float(lon), float(lat)]},
                    "properties": {"pk_type": "camera", "name": f"CAM-A{n:02d} (proposed)", "camera_id": f"CAM-A{n:02d}", "height_m": 9, "bearing_deg": round(bearing),
                                   "fov_deg": 80, "tilt_deg": 30, "range_m": round(rng), "zone_id": a.id, "status": "online", "stage": "proposed",
                                   "synthetic": True}})
    fids = svc.add_features(db, site, new, source="drawn") if new else []
    db.commit()
    features_changed(site_id)
    return {"added": fids}


def features_changed(site_id: int) -> None:
    w = registry().worlds.get(site_id)
    if w is not None:
        w.features_dirty = True


@router.get("/ops/{site_id}/wall")
def get_wall(site_id: int, db: Session = Depends(get_db)):
    w = W(site_id, db)
    return {"tiles": w.wall["tiles"], "clock": hhmm(w.t, True), "cameras": {c.camera_id: {"stream_url": c.stream_url, "name": c.name} for c in w.cams}}


@router.put("/ops/{site_id}/wall")
def put_wall(site_id: int, body: dict = Body(...), db: Session = Depends(get_db)):
    w = W(site_id, db)
    tiles = (body.get("tiles") or [None] * 4)[:9]
    with w.lock:
        w.wall["tiles"] = tiles
        w.save_doc("config", "wall", w.wall)
    return w.wall


# ---------------------------------------------------------------- A1 alerts & tasks
@router.get("/ops/{site_id}/alerts")
def alerts(site_id: int, status: str = "open", role: str = "U1", db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        rows = list(w.alerts.values())
        if status == "open":
            rows = [a for a in rows if a["status"] not in ("closed", "dismissed")]
        ag = rep.ROLE_AGENCIES.get(role)
        if ag:
            mine = {tk["alert_id"] for tk in w.tasks.values() if tk["agency"] in ag}
            rows = [a for a in rows if a["id"] in mine]
        rows.sort(key=lambda a: ({"pending_approval": 0, "new": 1, "active": 2, "resolved": 3}.get(a["status"], 4),
                                 {"high": 0, "medium": 1, "low": 2}.get(a["severity"], 3), -a["created_t"]))
        return {"alerts": [{**a, "tasks_detail": [w.tasks[t] for t in a["tasks"] if t in w.tasks]} for a in rows[:200]]}


class IncidentIn(BaseModel):
    title: str = Field(..., min_length=3, max_length=200)
    type: str = "incident"
    severity: str = Field("medium", pattern="^(low|medium|high)$")
    zone_id: str | None = None
    lon: float | None = None
    lat: float | None = None
    camera_id: str | None = None
    note: str = ""


@router.post("/ops/{site_id}/alerts", status_code=201)
def raise_incident(site_id: int, body: IncidentIn, role: str = "U1", db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        loc = {"lon": body.lon, "lat": body.lat} if body.lon is not None else None
        if loc is None and body.camera_id:
            c = next((c for c in w.cams if c.camera_id == body.camera_id), None)
            if c:
                loc = {"lon": c.lon, "lat": c.lat}
        a = w.raise_alert(body.type, zone_id=body.zone_id, source="manual", location=loc, severity=body.severity, title=body.title,
                          details={"note": body.note, "camera_id": body.camera_id, "raised_by": role})
        return a


@router.post("/ops/{site_id}/alerts/{aid}/{action}")
def alert_action(site_id: int, aid: str, action: str, role: str = "U1", body: dict = Body(default={}), db: Session = Depends(get_db)):
    w = W(site_id, db)
    if aid not in w.alerts:
        raise HTTPException(404, "alert not found")
    try:
        return w.alert_action(aid, action, role, body or {})
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/ops/{site_id}/tasks")
def tasks(site_id: int, role: str = "U3", agency: str | None = None, db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        rows = list(w.tasks.values())
        if agency:
            rows = [t for t in rows if t["agency"] == agency]
        elif role in rep.ROLE_AGENCIES:
            rows = [t for t in rows if t["agency"] in rep.ROLE_AGENCIES[role]]
        rows.sort(key=lambda t: ({"escalated": 0, "sent": 1, "acknowledged": 2}.get(t["status"], 3), -t["created_t"]))
        out = []
        for t in rows[:200]:
            a = w.alerts.get(t["alert_id"], {})
            v = w.fleet.vehicles.get(t.get("vehicle") or "")
            out.append({**{k: v_ for k, v_ in t.items() if not k.startswith("_")}, "alert_title": a.get("title"), "severity": a.get("severity"),
                        "vehicle_moving": bool(v and len(v.path) >= 2)})
        return {"tasks": out}


@router.post("/ops/{site_id}/tasks/{tid}/{action}")
def task_action(site_id: int, tid: str, action: str, role: str = "U3", body: dict = Body(default={}), db: Session = Depends(get_db)):
    w = W(site_id, db)
    if tid not in w.tasks:
        raise HTTPException(404, "task not found")
    try:
        t = w.task_action(tid, action, role, (body or {}).get("note", ""))
        return {k: v for k, v in t.items() if not k.startswith("_")}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


# ---------------------------------------------------------------- D12 configuration
@router.get("/ops/{site_id}/config/{name}")
def get_config(site_id: int, name: str, db: Session = Depends(get_db)):
    w = W(site_id, db)
    m = {"thresholds": w.thresholds, "rules": {"rules": w.rules, "agencies": AGENCIES}, "calendar": w.calendar, "history": w.history,
         "traffic": w.traffic_inputs()}
    if name not in m:
        raise HTTPException(404, "unknown config")
    return m[name]


@router.put("/ops/{site_id}/config/{name}")
def put_config(site_id: int, name: str, body: dict = Body(...), role: str = "U10", db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        if name == "thresholds":
            for k, v in (body.get("per_kind") or {}).items():
                if not (0 < float(v["crowded"]) <= float(v["critical"]) <= 10):
                    raise HTTPException(422, f"{k}: need 0 < crowded <= critical <= 10 p/m2")
            w.thresholds = {**w.thresholds, **body}
            w.save_doc("config", "thresholds", w.thresholds)
        elif name == "rules":
            rules = body.get("rules")
            if not isinstance(rules, list) or not all("type" in r and "actions" in r for r in rules):
                raise HTTPException(422, "rules must be a list of {type, severity, actions, ...}")
            w.rules = rules
            w.save_doc("config", "rules", w.rules)
        elif name == "calendar":
            for e in body.get("events", []):
                parse_clock(e["start"])
                parse_clock(e["end"])
            w.calendar = {**body, "sim": bool(body.get("sim", False))}
            w.save_doc("config", "calendar", w.calendar)
        elif name == "history":
            p = body.get("profile_24h")
            if not isinstance(p, list) or len(p) != 24 or min(p) < 0 or max(p) <= 0:
                raise HTTPException(422, "profile_24h: 24 non-negative values")
            w.history = {**body, "sim": bool(body.get("sim", False))}
            w.save_doc("config", "history", w.history)
        elif name == "traffic":
            w.traffic_cfg = body
            w._traffic_key = None
            w.save_doc("config", "traffic", body)
        else:
            raise HTTPException(404, "unknown config")
        w.save_doc("audit", f"{name}-{int(w.t)}", {"t": w.t, "role": role, "config": name})
    return {"ok": True}


@router.post("/ops/{site_id}/config/reset/{name}")
def reset_config(site_id: int, name: str, db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        if name == "thresholds":
            w.thresholds = default_thresholds(w.profile)
        elif name == "rules":
            w.rules = default_rules()
        elif name == "calendar":
            w.calendar = w._default_calendar()
        else:
            raise HTTPException(404, "unknown config")
        w.delete_doc("config", name)
    return {"ok": True}


@router.post("/ops/{site_id}/config/calendar/csv")
async def calendar_csv(site_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """CSV columns: name,start,end,zones,crowd_factor,kind (zones separated by ';')."""
    w = W(site_id, db)
    rows = list(csv.DictReader(io.StringIO((await file.read()).decode("utf-8-sig"))))
    ev = []
    for i, r in enumerate(rows):
        try:
            parse_clock(r["start"])
            parse_clock(r["end"])
        except (KeyError, ValueError) as exc:
            raise HTTPException(422, f"row {i + 2}: start/end must be HH:MM") from exc
        ev.append({"id": f"EV-{i + 1}", "name": r.get("name") or f"Event {i + 1}", "start": r["start"], "end": r["end"],
                   "zones": [z for z in (r.get("zones") or "").split(";") if z], "crowd_factor": float(r.get("crowd_factor") or 1.0), "kind": r.get("kind") or "event"})
    with w.lock:
        w.calendar = {"events": ev, "sim": False, "note": f"Imported from {file.filename}"}
        w.save_doc("config", "calendar", w.calendar)
    return w.calendar


# ---------------------------------------------------------------- I2 lost & found
@router.get("/ops/{site_id}/cases")
def cases(site_id: int, db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        out = []
        for c in sorted(w.cases.values(), key=lambda c: -c["created_t"]):
            out.append({**c, "photo": bool(c.get("photo")), "matches": [{k: v for k, v in m.items() if not k.startswith("_")} for m in c["matches"]]})
        return {"cases": out}


@router.post("/ops/{site_id}/cases", status_code=201)
def new_case(site_id: int, body: dict = Body(...), role: str = "U8", db: Session = Depends(get_db)):
    w = W(site_id, db)
    if not (body.get("name") or body.get("description")):
        raise HTTPException(422, "name or description required")
    return w.new_case(body, role)


@router.post("/ops/{site_id}/cases/{cid}/photo")
async def case_photo(site_id: int, cid: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    w = W(site_id, db)
    if cid not in w.cases:
        raise HTTPException(404, "case not found")
    data = await file.read()
    if len(data) > 5_000_000:
        raise HTTPException(413, "photo too large (max 5 MB)")
    ext = Path(file.filename or "p.jpg").suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        raise HTTPException(422, "jpg, png or webp")
    d = get_settings().derived_dir / "lostfound"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"site{site_id}_{cid}{ext}"
    p.write_bytes(data)
    with w.lock:
        w.cases[cid]["photo"] = str(p)
        w.save_doc("case", cid, w.cases[cid])
    return {"ok": True}


@router.get("/ops/{site_id}/cases/{cid}/photo")
def get_case_photo(site_id: int, cid: str, db: Session = Depends(get_db)):
    w = W(site_id, db)
    c = w.cases.get(cid)
    if not c or not c.get("photo") or not Path(c["photo"]).exists():
        raise HTTPException(404, "no photo")
    return Response(Path(c["photo"]).read_bytes(), media_type="image/" + Path(c["photo"]).suffix.lstrip(".").replace("jpg", "jpeg"))


@router.post("/ops/{site_id}/cases/{cid}/{action}")
def case_action(site_id: int, cid: str, action: str, role: str = "U8", body: dict = Body(default={}), db: Session = Depends(get_db)):
    w = W(site_id, db)
    if cid not in w.cases:
        raise HTTPException(404, "case not found")
    try:
        c = w.case_action(cid, action, role, body or {})
    except (ValueError, StopIteration) as exc:
        raise HTTPException(422, str(exc) or "match not found") from exc
    return {**c, "photo": bool(c.get("photo")), "matches": [{k: v for k, v in m.items() if not k.startswith("_")} for m in c["matches"]]}


@router.get("/ops/{site_id}/va-events")
def va_events(site_id: int, db: Session = Depends(get_db)):
    return {"events": list(W(site_id, db).va_events)[::-1]}


# ---------------------------------------------------------------- I3 integration
@router.get("/ops/{site_id}/sources")
def sources(site_id: int, db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        return {"sources": w.integration.health(w.t), "common_fields": COMMON_FIELDS, "protocols": PROTOCOLS, "clock": hhmm(w.t, True)}


class SourceIn(BaseModel):
    key: str = Field(..., pattern=r"^[a-z0-9_\-]{2,40}$")
    name: str = Field(..., min_length=2, max_length=120)
    protocol: str = Field(..., pattern="^(http_push|rest_pull|mqtt|websocket)$")
    endpoint: str | None = None
    topic: str | None = None
    interval_s: float = Field(60, ge=0, le=86400)
    type: str = "value"
    unit: str | None = None
    root_path: str | None = None
    mapping: dict[str, str] = Field(default_factory=dict)
    as_layer: bool = False
    widget: bool = True
    limit_above: float | None = None
    limit_below: float | None = None
    owner: str = ""
    enabled: bool = True


@router.post("/ops/{site_id}/sources/test")
def test_source(site_id: int, body: dict = Body(...), db: Session = Depends(get_db)):
    """Map a sample payload (``sample``) or fetch one from a REST endpoint and show the mapped records."""
    w = W(site_id, db)
    cfg = body.get("source") or {}
    sample = body.get("sample")
    if sample is None and cfg.get("protocol") == "rest_pull" and cfg.get("endpoint"):
        try:
            import httpx

            r = httpx.get(cfg["endpoint"], timeout=6)
            r.raise_for_status()
            sample = r.json()
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(422, f"could not fetch the endpoint: {exc}") from exc
    if isinstance(sample, str):
        try:
            sample = json.loads(sample)
        except json.JSONDecodeError as exc:
            raise HTTPException(422, f"sample is not JSON: {exc}") from exc
    if sample is None:
        raise HTTPException(422, "paste a sample payload (or give a REST endpoint)")
    recs = map_payload(sample, {"key": cfg.get("key") or "test", "mapping": cfg.get("mapping") or {}, "root_path": cfg.get("root_path"),
                                "type": cfg.get("type"), "unit": cfg.get("unit")}, w.t)
    issues = []
    for i, r in enumerate(recs[:50]):
        if r.get("value") is None and r.get("lat") is None:
            issues.append(f"record {i}: neither value nor position mapped")
    return {"records": recs[:50], "issues": issues, "n": len(recs)}


@router.post("/ops/{site_id}/sources", status_code=201)
def add_source(site_id: int, body: SourceIn, db: Session = Depends(get_db)):
    w = W(site_id, db)
    if body.key in {s["key"] for s in BUILTIN_SOURCES}:
        raise HTTPException(409, "that key belongs to a built-in source")
    with w.lock:
        cfg = {**body.model_dump(), "custom": True}
        old = w.integration.sources.get(body.key)
        if old and old.cfg.get("token"):
            cfg["token"] = old.cfg["token"]
        st = w.integration.add(cfg, start=True)
        w.save_doc("source", body.key, st.cfg)
        return {k: st.cfg.get(k) for k in ("key", "name", "protocol", "token")} | {"webhook": f"/api/ingest/{site_id}/{body.key}"}


@router.delete("/ops/{site_id}/sources/{key}", status_code=204)
def delete_source(site_id: int, key: str, db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        st = w.integration.sources.get(key)
        if not st or not st.cfg.get("custom"):
            raise HTTPException(404, "custom source not found")
        w.integration.remove(key)
        w.delete_doc("source", key)


@router.post("/ingest/{site_id}/{key}")
async def ingest(site_id: int, key: str, request: Request, db: Session = Depends(get_db)):
    """Webhook for HTTP-push sources and for real VA counts (``va``: [{camera_id, person_count, timestamp}])."""
    w = W(site_id, db)
    st = w.integration.sources.get(key)
    if st is None:
        raise HTTPException(404, "unknown source")
    tok = st.cfg.get("token")
    if tok and request.headers.get("x-source-token") != tok:
        raise HTTPException(401, "missing or wrong X-Source-Token")
    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, "body must be JSON") from exc
    with w.lock:
        if key == "va" and not st.cfg.get("mapping"):
            st.cfg["mapping"] = {"entity_id": "camera_id", "value": "person_count", "timestamp": "timestamp", "type": "const:person_count"}
        recs = w.integration.ingest(key, payload, w.t)
        w.pushed_records += recs
        if key == "va":
            for r in recs:
                if r.get("type") in ("unattended_object", "face_match"):
                    w.va_events.append({**r, "id": f"VA-{int(w.t)}-{len(w.va_events)}", "event_type": r["type"], "camera_id": r["entity_id"],
                                        "clock": hhmm(w.t, True)})
    return {"accepted": len(recs)}


# ---------------------------------------------------------------- S3 forecast
@router.get("/ops/{site_id}/forecast")
def forecast(site_id: int, db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        rows = []
        for zid, f in w.forecasts.items():
            if not f.get("ok"):
                continue
            z = w.live_zones.get(zid, {})
            lim = z.get("limits", {})
            f30 = f["horizons"]["30"]["value"]
            rows.append({"zone_id": zid, "name": f["name"], "kind": f["kind"], "now": f["now"], "f15": f["horizons"]["15"], "f30": f["horizons"]["30"],
                         "limits": lim, "band_now": z.get("band"), "band_30": ("critical" if f30 >= lim.get("critical", 9) else "crowded" if f30 >= lim.get("crowded", 9) else "normal"),
                         "ratio_30": round(f30 / lim["critical"], 3) if lim.get("critical") else None,
                         "minutes_to_crowded": f.get("minutes_to_crowded"), "minutes_to_critical": f.get("minutes_to_critical"),
                         "minutes_to_critical_upper": f.get("minutes_to_critical_upper"), "nowcast": (w.nowcast.get(zid) or {})})
        rows.sort(key=lambda r: -(r["ratio_30"] or 0))
        return {"clock": hhmm(w.t, True), "zones": rows, "accuracy": w.accuracy_report(),
                "events": [e for e in w.events_s() if e["end_s"] >= w.t - 600][:10], "calendar_sim": w.calendar.get("sim", True),
                "history_sim": w.history.get("sim", True),
                "method": ("Damped-trend exponential smoothing (Holt) blended 50/50 with the D7 historical profile x D6 event calendar; "
                           "80 % band. Cross-check: 30-min simulation nowcast from the live counts. LightGBM once enough real history exists.")}


@router.get("/ops/{site_id}/forecast/{zid}")
def forecast_zone(site_id: int, zid: str, db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        f = w.forecasts.get(zid)
        if not f:
            raise HTTPException(404, "no forecast for this zone (not measured?)")
        ts, vs = w.zone_series(zid, 90)
        return {"forecast": f, "actual": [{"t": t, "clock": hhmm(t), "density": v} for t, v in zip(ts, vs)], "t": w.t,
                "alternates": w.alternate_ghats(zid), "zone": w.live_zones.get(zid)}


@router.post("/ops/{site_id}/forecast/detailed", status_code=202)
def detailed_forecast(site_id: int, body: dict = Body(default={}), db: Session = Depends(get_db)):
    """Run the detailed CTM / agent-based forecast (low / expected / high) from the live VA counts."""
    from ..services import forecast as fsvc
    from .forecasts import create_forecast

    w = W(site_id, db)
    with w.lock:
        now = datetime.now(timezone.utc)
        counts = {zid: z["count"] for zid, z in w.live_zones.items() if z["level"] == "area" and z.get("count")}
        for zid, c in counts.items():
            db.add(Observation(site_id=site_id, zone_fid=zid, kind="observed", observed_at=now, count=float(c), source="VA (SIM)",
                               notes=f"live twin {hhmm(w.t)}"))
        db.commit()
        prof = w.history.get("profile_24h")
        start = w.t
        base = LEVELS.get(w.level, 0.7) * w.dyn.bathing_capacity_pps()
        rates = {}
        hours = int(body.get("horizon_h", 1))
        for hh in range(hours):
            h = (start / 3600.0 + hh + 0.5) % 24
            i = int(h)
            p = prof[i % 24] * (1 - (h - i)) + prof[(i + 1) % 24] * (h - i)
            arr = {g: base * p / max(prof) * r for g, r in {g: wdt / sum(w.model.gates[x].width for x in w.dyn.gates)
                                                              for g, wdt in ((g, w.model.gates[g].width) for g in w.dyn.gates)}.items()}
            for g, v in arr.items():
                rates[(g, hh)] = v * 3600
        fin = fsvc.ForecastIn(name=body.get("name") or f"Live nowcast {hhmm(start)}", start_clock=hhmm(start), horizon_h=hours,
                              engine=body.get("engine", "macro_ctm"),
                              arrivals=[fsvc.ArrivalRow(gate_id=g, hour=h, persons_per_hour=v) for (g, h), v in rates.items()],
                              remaining_dwell_s=600, lead_time_min=15)
    return create_forecast(site_id, fin, db)


# ---------------------------------------------------------------- S2 traffic
@router.post("/ops/{site_id}/traffic/run")
def traffic_run(site_id: int, body: dict = Body(default={}), db: Session = Depends(get_db)):
    w = W(site_id, db)
    cfg = w.traffic_inputs()
    inflow = body.get("inflow") or cfg["inflow"]
    a = trf.simulate(w.model, w.features, inflow=inflow, start_h=float(body.get("start_h", cfg.get("start_h", 4.0))),
                     hours=float(body.get("hours", cfg.get("hours", 9.0))), plan=body.get("plan_a") or {})
    out = {"a": a}
    if body.get("plan_b") is not None:
        b = trf.simulate(w.model, w.features, inflow=inflow, start_h=float(body.get("start_h", cfg.get("start_h", 4.0))),
                         hours=float(body.get("hours", cfg.get("hours", 9.0))), plan=body["plan_b"])
        out["b"] = b
        if a.get("ok") and b.get("ok"):
            out["compare"] = trf.compare(a, b)
    return out


@router.get("/ops/{site_id}/traffic/live")
def traffic_live(site_id: int, db: Session = Depends(get_db)):
    w = W(site_id, db)
    return {**w.traffic_live, "plan": (w.traffic_cfg or {}).get("plan", {}), "clock": hhmm(w.t, True)}


@router.post("/ops/{site_id}/traffic/plan")
def traffic_plan(site_id: int, body: dict = Body(...), role: str = "U7", db: Session = Depends(get_db)):
    """Adopt a traffic plan (closures, satellite lots) for the live picture (U4 approves plan B)."""
    w = W(site_id, db)
    with w.lock:
        w._set_traffic_plan(body.get("plan") or {})
        w.notify("traffic", f"Traffic plan adopted by {role}", "info")
    return {"ok": True}


# ---------------------------------------------------------------- S4 emergency
class EmergencyIn(BaseModel):
    zone_id: str
    incident_type: str = Field("flooding", pattern="^(flooding|fire|stampede|structural|other)$")
    crowd_source: str = Field("live", pattern="^(live|scenario)$")
    hazard_radius_m: float = Field(40, ge=0, le=500)
    duration_s: float = Field(1200, ge=300, le=7200)
    engine: str = Field("macro_ctm", pattern="^(macro_ctm|jupedsim)$")


@router.post("/ops/{site_id}/emergency", status_code=202)
def emergency(site_id: int, body: EmergencyIn, db: Session = Depends(get_db)):
    """S4: evacuation from the live crowd (or the preset crowd) with the incident area closed; emergency access route."""
    from ..sim.config import ScenarioConfig
    from ..sim.presets import build_presets
    from .runs import launch_run

    site = get_site(db, site_id)
    w = W(site_id, db)
    feats = svc.site_features(db, site_id)
    presets = build_presets(feats, (site.origin_lon, site.origin_lat))
    if "evacuation" not in presets:
        raise HTTPException(422, "no evacuation preset could be derived for this site")
    cfg = json.loads(json.dumps(presets["evacuation"]))
    m = w.model
    if body.zone_id not in w.zones:
        raise HTTPException(404, "zone not found")
    zpoly = w.zones[body.zone_id]["polygon"]
    hazard = zpoly.buffer(body.hazard_radius_m) if body.incident_type != "flooding" else zpoly.buffer(body.hazard_radius_m * 0.3)
    closed = sorted({c.id for c in m.corridors.values() if c.line.intersects(hazard) and body.incident_type in ("fire", "structural")})
    with w.lock:
        if body.crowd_source == "live":
            init = [{"zone_id": zid, "count": int(z["count"]), "dwell_s": 600} for zid, z in w.live_zones.items()
                    if z["level"] == "area" and z.get("count") and zid in m.areas and m.areas[zid].node is not None]
            if init:
                cfg["initial_population"] = init
                cfg["demand"] = []
    affected = [zid for zid, z in w.zones.items() if z["level"] == "area" and z["polygon"].intersects(hazard)] or [body.zone_id]
    cfg.update(name=f"Emergency: {body.incident_type} at {w.zones[body.zone_id]['name']}", engine=body.engine, duration_s=body.duration_s,
               time_step_s=1.0 if body.engine == "macro_ctm" else 0.05, output_interval_s=5.0 if body.engine == "macro_ctm" else 2.0)
    cfg["evacuation"] = {**cfg["evacuation"], "trigger_s": 30, "affected_zone_ids": affected, "close_corridors": closed,
                         "strategy": "capacity_aware", "stop_arrivals": True}
    sc = ScenarioConfig.model_validate(cfg)
    run = launch_run(db, site, sc, sc.name, None)
    # emergency vehicle access route: hospital (or first-aid) -> incident, emergency corridors allowed
    route = None
    g = m.graph(allow_emergency=True)
    src = next((f for f in feats if (f.get("properties") or {}).get("pk_type") == "hospital"), None) or \
        next((f for f in feats if (f.get("properties") or {}).get("pk_type") == "first_aid"), None)
    if src is not None and g.number_of_nodes():
        sx, sy = m.proj.lonlat_to_xy(*src["geometry"]["coordinates"][:2])
        tgt = zpoly.representative_point()
        n0 = min(g.nodes, key=lambda n: (g.nodes[n]["x"] - sx) ** 2 + (g.nodes[n]["y"] - sy) ** 2)
        n1 = min(g.nodes, key=lambda n: (g.nodes[n]["x"] - tgt.x) ** 2 + (g.nodes[n]["y"] - tgt.y) ** 2)
        try:
            p = nx.dijkstra_path(g, n0, n1, weight="length")
            coords = [list(m.proj.xy_to_lonlat(g.nodes[n]["x"], g.nodes[n]["y"])) for n in p]
            L = sum(g[a][b]["length"] for a, b in zip(p[:-1], p[1:]))
            route = {"from": (src.get("properties") or {}).get("name"), "length_m": round(L), "eta_min_ambulance": round(L / 3.0 / 60, 1),
                     "geometry": {"type": "LineString", "coordinates": coords}}
        except nx.NetworkXNoPath:
            route = None
    return {"run_id": run.id, "affected_zones": affected, "closed_corridors": closed, "access_route": route,
            "hazard": mapping(m.proj.to_wgs84(hazard))}


@router.get("/ops/{site_id}/sops")
def sops(site_id: int, db: Session = Depends(get_db)):
    return {"sops": sorted(W(site_id, db).sops.values(), key=lambda s: s["saved_t"], reverse=True)}


@router.post("/ops/{site_id}/sops", status_code=201)
def save_sop(site_id: int, body: dict = Body(...), role: str = "U5", db: Session = Depends(get_db)):
    w = W(site_id, db)
    if not body.get("zone_id") or not body.get("incident_type") or not body.get("run_id"):
        raise HTTPException(422, "zone_id, incident_type and run_id are required")
    with w.lock:
        key = f"{body['zone_id']}:{body['incident_type']}"
        old = w.sops.get(key)
        sop = {**body, "key": key, "version": (old["version"] + 1) if old else 1, "saved_t": w.t, "saved_by": role, "clock": hhmm(w.t),
               "status": "draft - needs approval by the Authority"}
        w.sops[key] = sop
        w.save_doc("sop", key, sop)
    return sop


# ---------------------------------------------------------------- A2 dashboard, replay, reports
@router.get("/ops/{site_id}/dashboard")
def dashboard(site_id: int, role: str = "U4", db: Session = Depends(get_db)):
    return rep.kpis(W(site_id, db), role)


@router.get("/ops/{site_id}/replay")
def replay(site_id: int, frm: str | None = None, to: str | None = None, step_s: float = 60, db: Session = Depends(get_db)):
    w = W(site_id, db)
    t1 = parse_clock(to) if to else w.t
    t0 = parse_clock(frm) if frm else max(0.0, t1 - 2 * 3600)
    with w.lock:
        return rep.replay(w, t0, t1, step_s)


@router.get("/ops/{site_id}/reports/daily.{fmt}")
def daily_report(site_id: int, fmt: str, frm: str | None = None, to: str | None = None, db: Session = Depends(get_db)):
    w = W(site_id, db)
    d = rep.report_data(w, parse_clock(frm) if frm else None, parse_clock(to) if to else None)
    name = f"pushkaralu_day{d['day']}_report"
    if fmt == "pdf":
        return Response(rep.to_pdf(d), media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename={name}.pdf"})
    if fmt == "xlsx":
        return Response(rep.to_xlsx(d), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename={name}.xlsx"})
    if fmt == "csv":
        return Response(rep.to_csv(d), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename={name}_density.csv"})
    if fmt == "geojson":
        return Response(rep.to_geojson(w, d), media_type="application/geo+json", headers={"Content-Disposition": f"attachment; filename={name}.geojson"})
    raise HTTPException(404, "pdf, xlsx, csv or geojson")


# ---------------------------------------------------------------- V1 search & info cards
@router.get("/ops/{site_id}/search")
def search(site_id: int, q: str, db: Session = Depends(get_db)):
    feats, m = _model(db, site_id)
    ql = q.lower().strip()
    out = []
    for f in feats:
        p = f.get("properties") or {}
        name = str(p.get("name") or f.get("id"))
        if ql in name.lower() or ql in str(f.get("id")).lower() or ql in str(p.get("camera_id", "")).lower():
            g = shape(f["geometry"])
            c = g.representative_point() if g.geom_type != "Point" else g
            out.append({"fid": f["id"], "name": name, "pk_type": p.get("pk_type"), "lon": c.x, "lat": c.y,
                        "bbox": list(g.bounds)})
    out.sort(key=lambda r: (not r["name"].lower().startswith(ql), r["name"]))
    return {"results": out[:20]}


FAC_TYPES = ("first_aid", "control_point", "toilet", "water_point", "hospital")


def _net_dist(m, g, x, y):
    n0 = min(g.nodes, key=lambda n: (g.nodes[n]["x"] - x) ** 2 + (g.nodes[n]["y"] - y) ** 2)
    return nx.single_source_dijkstra_path_length(g.to_undirected(as_view=True), n0, weight="length"), n0


def _nearest_node(g, x, y):
    return min(g.nodes, key=lambda n: (g.nodes[n]["x"] - x) ** 2 + (g.nodes[n]["y"] - y) ** 2)


@router.get("/ops/{site_id}/card/{fid}")
def card(site_id: int, fid: str, db: Session = Depends(get_db)):
    feats, m = _model(db, site_id)
    f = next((f for f in feats if str(f.get("id")) == fid), None)
    if f is None:
        raise HTTPException(404, "feature not found")
    p = f.get("properties") or {}
    g = m.proj.to_local(f["geometry"])
    out = {"fid": fid, "name": p.get("name"), "pk_type": p.get("pk_type"), "properties": p}
    if g.geom_type in ("Polygon", "MultiPolygon"):
        out["area_m2"] = round(g.area, 1)
        mrr = g.minimum_rotated_rectangle
        xs = list(mrr.exterior.coords)
        sides = sorted({round(Point(xs[i]).distance(Point(xs[i + 1])), 1) for i in range(4)})
        out["length_m"] = sides[-1] if sides else None
        steps = [ff for ff in feats if (ff.get("properties") or {}).get("pk_type") in ("ghat", "steps")
                 and m.proj.to_local(ff["geometry"]).intersects(g.buffer(2))]
        out["steps_area_m2"] = round(sum(m.proj.to_local(s["geometry"]).intersection(g.buffer(2)).area for s in steps), 1) if steps else None
    elif g.geom_type in ("LineString", "MultiLineString"):
        out["length_m"] = round(g.length, 1)
    w = registry().worlds.get(site_id)
    th = w.thresholds if w else default_thresholds(None)
    kind = p.get("pk_type")
    if fid in m.areas:
        lim = th["per_kind"].get(kind) or th["per_kind"].get("default")
        out["usable_area_m2"] = round(m.areas[fid].usable_area, 1)
        out["safe_capacity"] = int(m.areas[fid].usable_area * lim["critical"])
        out["safe_density_ppm2"] = lim["critical"]
    gr = m.graph(allow_emergency=True)
    c = g.representative_point() if g.geom_type != "Point" else g
    if gr.number_of_nodes():
        dist, _ = _net_dist(m, gr, c.x, c.y)
        near = []
        for ff in feats:
            pp = ff.get("properties") or {}
            if pp.get("pk_type") in FAC_TYPES:
                fx, fy = m.proj.lonlat_to_xy(*ff["geometry"]["coordinates"][:2])
                d = dist.get(_nearest_node(gr, fx, fy))
                if d is not None:
                    near.append({"fid": ff["id"], "name": pp.get("name"), "type": pp.get("pk_type"), "walk_m": round(d)})
        near.sort(key=lambda r: r["walk_m"])
        best = {}
        for r in near:
            best.setdefault(r["type"], r)
        out["facilities_nearby"] = list(best.values())
    out["cameras"] = [{"camera_id": (ff.get("properties") or {}).get("camera_id"), "name": (ff.get("properties") or {}).get("name"),
                       "status": (w.live_cams.get((ff.get("properties") or {}).get("camera_id"), {}).get("status") if w else None) or (ff.get("properties") or {}).get("status")}
                      for ff in feats if (ff.get("properties") or {}).get("pk_type") == "camera" and (ff.get("properties") or {}).get("zone_id") == fid]
    if w and fid in w.live_zones:
        out["live"] = w.live_zones[fid]
    return out


# ---------------------------------------------------------------- V2 facilities & layouts
@router.get("/ops/{site_id}/facilities/gaps")
def facility_gaps(site_id: int, db: Session = Depends(get_db)):
    feats, m = _model(db, site_id)
    w = registry().worlds.get(site_id)
    th = w.thresholds if w else default_thresholds(None)
    maxd = th.get("facility_max_distance_m", {})
    gr = m.graph(allow_emergency=True)
    zones = cov.zone_polygons(m, feats)
    facs = {t: [] for t in maxd}
    for f in feats:
        p = f.get("properties") or {}
        if p.get("pk_type") in facs:
            fx, fy = m.proj.lonlat_to_xy(*f["geometry"]["coordinates"][:2])
            facs[p["pk_type"]].append((f["id"], p.get("name"), _nearest_node(gr, fx, fy)))
    rows, gaps = [], []
    sectors = [z for z in zones.values() if z["level"] == "sector"] or [z for z in zones.values() if z["level"] == "area"]
    ug = gr.to_undirected(as_view=True)
    dist_by_type = {t: nx.multi_source_dijkstra(ug, {x[2] for x in lst}, weight="length") if lst else ({}, {}) for t, lst in facs.items()}
    node_fac = {t: {x[2]: x[1] for x in lst} for t, lst in facs.items()}
    for z in sectors:
        # walking distance from the furthest walkway node inside the zone (worst case) to the nearest facility of each type
        inside = [n for n in gr.nodes if z["polygon"].contains(Point(gr.nodes[n]["x"], gr.nodes[n]["y"]))]
        if not inside:
            c = z["polygon"].representative_point()
            inside = [_nearest_node(gr, c.x, c.y)]
        row = {"zone_id": z["id"], "name": z["name"], "owner": z.get("owner"), "facilities": {}}
        for t, lst in facs.items():
            dist, paths = dist_by_type[t]
            if not lst:
                row["facilities"][t] = {"nearest": None, "walk_m": None, "gap": True}
                gaps.append({"zone_id": z["id"], "zone": z["name"], "type": t, "walk_m": None, "limit_m": maxd[t]})
                continue
            worst_n = max(inside, key=lambda n: dist.get(n, math.inf))
            worst = dist.get(worst_n, math.inf)
            nearest_name = node_fac[t].get(paths[worst_n][0]) if worst_n in paths else None
            gap = worst > maxd[t]
            row["facilities"][t] = {"nearest": nearest_name, "walk_m": round(worst) if math.isfinite(worst) else None, "gap": gap}
            if gap:
                gaps.append({"zone_id": z["id"], "zone": z["name"], "type": t, "walk_m": round(worst) if math.isfinite(worst) else None, "limit_m": maxd[t]})
        rows.append(row)
    return {"zones": rows, "gaps": gaps, "limits_m": maxd,
            "method": "Network walking distance from the furthest walkway node inside each sector to the nearest facility of each type (D12 limits)."}


PLAN_TYPES = {"zone", "holding_area", "parking", "first_aid", "control_point", "toilet", "water_point", "gate", "barricade", "queue_lane",
              "assembly_point", "camera", "corridor"}


def _layout_summary(feats: list[dict], m, th) -> dict:
    caps = {"holding_capacity": 0, "parking_vehicles": 0, "zones": 0, "zone_area_m2": 0.0, "zone_safe_capacity": 0}
    count: dict[str, int] = {}
    for f in feats:
        p = f.get("properties") or {}
        t = p.get("pk_type")
        count[t] = count.get(t, 0) + 1
        if t == "holding_area":
            caps["holding_capacity"] += int(p.get("capacity_persons") or 0)
        if t == "parking":
            caps["parking_vehicles"] += int(p.get("capacity_vehicles") or m.proj.to_local(f["geometry"]).area / 25)
        if t == "zone":
            a = m.proj.to_local(f["geometry"]).area
            caps["zones"] += 1
            caps["zone_area_m2"] += a
            lim = (th["per_kind"].get(p.get("kind") or "sector") or th["per_kind"]["default"])["critical"]
            caps["zone_safe_capacity"] += int(a * lim)
    caps["zone_area_m2"] = round(caps["zone_area_m2"])
    return {**caps, "counts": count}


@router.get("/ops/{site_id}/layouts")
def layouts(site_id: int, db: Session = Depends(get_db)):
    w = W(site_id, db)
    return {"layouts": [{k: v for k, v in l.items() if k != "features"} for l in sorted(w.layouts.values(), key=lambda l: l["saved_t"])]}


@router.post("/ops/{site_id}/layouts", status_code=201)
def save_layout(site_id: int, body: dict = Body(...), role: str = "U5", db: Session = Depends(get_db)):
    w = W(site_id, db)
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(422, "name required")
    feats, m = _model(db, site_id)
    plan = [f for f in feats if (f.get("properties") or {}).get("pk_type") in PLAN_TYPES]
    key = name.lower().replace(" ", "_")[:60]
    with w.lock:
        lay = {"key": key, "name": name, "saved_t": w.t, "clock": hhmm(w.t), "saved_by": role, "status": "draft", "features": plan,
               "summary": _layout_summary(plan, m, w.thresholds)}
        w.layouts[key] = lay
        w.save_doc("layout", key, lay)
    return {k: v for k, v in lay.items() if k != "features"}


@router.get("/ops/{site_id}/layouts/compare")
def compare_layouts(site_id: int, a: str, b: str, db: Session = Depends(get_db)):
    w = W(site_id, db)
    la, lb = w.layouts.get(a), w.layouts.get(b)
    if not la or not lb:
        raise HTTPException(404, "layout not found")
    ida = {f["id"]: f for f in la["features"]}
    idb = {f["id"]: f for f in lb["features"]}
    added = [idb[k] for k in idb.keys() - ida.keys()]
    removed = [ida[k] for k in ida.keys() - idb.keys()]
    changed = [idb[k] for k in idb.keys() & ida.keys() if json.dumps(idb[k], sort_keys=True) != json.dumps(ida[k], sort_keys=True)]
    return {"a": {k: v for k, v in la.items() if k != "features"}, "b": {k: v for k, v in lb.items() if k != "features"},
            "added": added, "removed": removed, "changed": changed,
            "features_a": la["features"], "features_b": lb["features"]}


@router.post("/ops/{site_id}/layouts/{key}/publish")
def publish_layout(site_id: int, key: str, role: str = "U5", db: Session = Depends(get_db)):
    w = W(site_id, db)
    lay = w.layouts.get(key)
    if not lay:
        raise HTTPException(404, "layout not found")
    with w.lock:
        for l in w.layouts.values():
            if l["status"] == "published":
                l["status"] = "superseded"
                w.save_doc("layout", l["key"], l)
        lay["status"] = "published"
        lay["published_t"] = w.t
        lay["published_by"] = role
        w.save_doc("layout", key, lay)
        w.notify("layout", f"Layout '{lay['name']}' published by {role} - visible to all roles", "info")
    return {k: v for k, v in lay.items() if k != "features"}


# ---------------------------------------------------------------- A3 pilgrim app
LEVEL_TEXT = {"normal": "Comfortable", "crowded": "Busy", "critical": "Very crowded - avoid", "unknown": "No data"}


@router.get("/app/{site_id}/home")
def app_home(site_id: int, lon: float | None = None, lat: float | None = None, db: Session = Depends(get_db)):
    w = W(site_id, db)
    with w.lock:
        ghats = []
        for zid, z in w.live_zones.items():
            if z["kind"] not in ("bathing_area", "ghat") or z["level"] != "area":
                continue
            loc = w.zone_location(zid)
            dist = None
            if lon is not None and loc:
                x0, y0 = w.model.proj.lonlat_to_xy(lon, lat)
                x1, y1 = w.model.proj.lonlat_to_xy(loc["lon"], loc["lat"])
                dist = round(math.hypot(x1 - x0, y1 - y0))
            ghats.append({"zone_id": zid, "name": z["name"], "band": z["band"], "level_text": LEVEL_TEXT.get(z["band"]), "pct": z.get("pct_capacity"),
                          "location": loc, "distance_m": dist})
        ghats.sort(key=lambda g: (g["distance_m"] if g["distance_m"] is not None else 0))
        advs = []
        for a in w.advisories.values():
            if not a["active"]:
                continue
            near = True
            if lon is not None and a.get("location"):
                x0, y0 = w.model.proj.lonlat_to_xy(lon, lat)
                x1, y1 = w.model.proj.lonlat_to_xy(a["location"]["lon"], a["location"]["lat"])
                near = math.hypot(x1 - x0, y1 - y0) <= a.get("radius_m", 800)
            if near:
                advs.append({**a, "clock": hhmm(a["created_t"])})
        facs = [{"name": (f.get("properties") or {}).get("name"), "type": (f.get("properties") or {}).get("pk_type"),
                 "lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1]}
                for f in w.features if (f.get("properties") or {}).get("pk_type") in FAC_TYPES]
        if lon is not None:
            x0, y0 = w.model.proj.lonlat_to_xy(lon, lat)
            for f in facs:
                x1, y1 = w.model.proj.lonlat_to_xy(f["lon"], f["lat"])
                f["distance_m"] = round(math.hypot(x1 - x0, y1 - y0))
            facs.sort(key=lambda f: f["distance_m"])
        return {"clock": hhmm(w.t), "ghats": ghats, "advisories": advs[::-1], "facilities": facs, "env": w.env.values, "sim": True}


@router.post("/app/{site_id}/sos", status_code=201)
def app_sos(site_id: int, body: dict = Body(...), db: Session = Depends(get_db)):
    w = W(site_id, db)
    if body.get("lon") is None or body.get("lat") is None:
        raise HTTPException(422, "location required")
    with w.lock:
        x, y = w.model.proj.lonlat_to_xy(body["lon"], body["lat"])
        zid = next((z["id"] for z in w.zones.values() if z["level"] == "area" and z["polygon"].buffer(5).contains(Point(x, y))), None)
        a = w.raise_alert("sos", zone_id=zid, source="app", location={"lon": body["lon"], "lat": body["lat"]},
                          details={"note": body.get("note", ""), "kind": body.get("kind", "help")})
        w.integration.touch("app", w.t, [{"source": "app", "type": "sos", "entity_id": a["id"], "lat": body["lat"], "lon": body["lon"], "t": w.t}])
        return {"ok": True, "alert": a["id"], "message": "Help is on the way. Stay where you are if it is safe."}


@router.post("/app/{site_id}/missing", status_code=201)
def app_missing(site_id: int, body: dict = Body(...), db: Session = Depends(get_db)):
    w = W(site_id, db)
    if not (body.get("name") or body.get("description")):
        raise HTTPException(422, "name or description required")
    case = w.new_case({**body, "source": "pilgrim app", "last_seen": {"lon": body.get("lon"), "lat": body.get("lat")}}, "U9")
    w.integration.touch("app", w.t, [{"source": "app", "type": "missing_person", "entity_id": case["id"], "t": w.t}])
    return {"ok": True, "case": case["id"]}
