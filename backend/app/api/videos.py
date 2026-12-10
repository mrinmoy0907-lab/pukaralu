"""Your own video as a camera feed: upload a clip, run person-detection VA on it, place it on the map as a
camera (its counts replace the SIM VA of that camera), and carry the density it sees along the roads
within 5-6 km (road density from one camera).
"""
from __future__ import annotations

import math

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from shapely.geometry import Point
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Feature
from ..ops import accuracy as acc
from ..ops import coverage as cov
from ..ops import roadflow as rf
from ..ops import rules as R
from ..ops import video_va as va
from ..ops.world import hhmm, registry
from ..services import sites as svc
from .deps import get_site

router = APIRouter(prefix="/api", tags=["video analytics"])

ROAD_KIND = "corridor"  # density limits used for roads (threshold profile)


def _meta(site_id: int, vid: str) -> dict:
    try:
        return va.read_meta(site_id, vid)
    except (KeyError, va.VideoError) as exc:
        raise HTTPException(404, "video not found") from exc


def _model(db, site_id):
    s = get_site(db, site_id)
    from ..geo.site_model import build_site_model

    feats = svc.site_features(db, site_id)
    return s, feats, build_site_model(feats, (s.origin_lon, s.origin_lat))


def _changed(site_id: int) -> None:
    w = registry().worlds.get(site_id)
    if w is not None:
        w.features_dirty = True


@router.post("/ops/{site_id}/videos", status_code=201)
def upload_video(site_id: int, file: UploadFile = File(...), name: str = Form(""), sample_fps: float = Form(2.0),
                 model: str = Form("yolox_s"), db: Session = Depends(get_db)):
    """Upload a clip (MP4, MOV, AVI, MKV, WEBM; up to 1 GB). Analysis starts in the background."""
    get_site(db, site_id)
    try:
        return va.create(site_id, file.filename or "video.mp4", file.file, name=name or None, sample_fps=sample_fps, model=model)
    except va.VideoError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/ops/{site_id}/videos")
def list_videos(site_id: int, db: Session = Depends(get_db)):
    get_site(db, site_id)
    cams = {}
    for f in svc.site_features(db, site_id):
        p = f.get("properties") or {}
        if p.get("pk_type") == "camera" and p.get("va_video"):
            cams.setdefault(p["va_video"], []).append(p.get("camera_id") or f.get("id"))
    out = []
    for m in va.list_videos(site_id):
        out.append({**m, "cameras": cams.get(m["id"], [])})
    return {"videos": out, "model_licence": va.MODEL_LICENCE,
            "limits": ("Person detection counts the people it can see: in dense crowds (above about 2 persons/m2) people hide each other and "
                       "the count is low. Density = count / ground area seen by the camera.")}


@router.get("/ops/{site_id}/videos/{vid}")
def get_video(site_id: int, vid: str, feet: bool = False, db: Session = Depends(get_db)):
    get_site(db, site_id)
    m = _meta(site_id, vid)
    series = va.read_series(site_id, vid)
    if not feet:
        series = [{k: v for k, v in s.items() if k != "feet"} for s in series]
    return {**m, "series": series}


@router.get("/ops/{site_id}/videos/{vid}/frames/{idx}.jpg")
def video_frame(site_id: int, vid: str, idx: int):
    p = va.frame_path(site_id, vid, idx)
    if not p.exists():
        raise HTTPException(404, "frame not analysed (yet)")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@router.get("/ops/{site_id}/videos/{vid}/frame-at.jpg")
def video_frame_at(site_id: int, vid: str, t: float | None = None, db: Session = Depends(get_db)):
    """Annotated frame shown at live-clock time ``t`` (default: now). The clip is looped."""
    get_site(db, site_id)
    m = _meta(site_id, vid)
    series = va.read_series(site_id, vid)
    if not series:
        raise HTTPException(404, "video not analysed yet")
    if t is None:
        w = registry().worlds.get(site_id)
        t = w.t if w else 0.0
    i, _ = va.series_at(series, t, m.get("analysed_s") or series[-1]["t"] + 1)
    return FileResponse(va.frame_path(site_id, vid, series[i]["i"]), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/ops/{site_id}/videos/{vid}/source")
def video_source(site_id: int, vid: str):
    m = _meta(site_id, vid)
    p = va.videos_root(site_id) / vid / m["source"]
    return FileResponse(p, filename=m["filename"])


@router.delete("/ops/{site_id}/videos/{vid}", status_code=204)
def delete_video(site_id: int, vid: str, db: Session = Depends(get_db)):
    """Delete the clip, its frames and counts; cameras that used it go back to SIM VA."""
    get_site(db, site_id)
    _meta(site_id, vid)
    va.delete(site_id, vid)
    changed = False
    for f in db.scalars(select(Feature).where(Feature.site_id == site_id, Feature.pk_type == "camera")):
        if (f.properties or {}).get("va_video") == vid:
            f.properties = {**f.properties, "va_video": None, "stream_url": "", "counted_area_m2": None}
            changed = True
    if changed:
        db.commit()
        _changed(site_id)


class PlaceIn(BaseModel):
    lon: float
    lat: float
    name: str | None = None
    bearing_deg: float | None = Field(None, description="viewing direction; default: along the road, towards the ghats")
    height_m: float = 8.0
    tilt_deg: float = 30.0
    fov_deg: float = 70.0
    range_m: float = 40.0
    counted_area_m2: float | None = Field(None, gt=0, description="ground area the counts refer to; default: camera view on the road / walkable area")
    walk_share: float = Field(0.6, gt=0, le=1, description="share of a road's width that pilgrims walk on")


def _towards(m) -> tuple[float, float]:
    pts = [a.polygon.centroid for a in m.areas.values() if a.pk_type in ("bathing_area", "ghat")]
    if not pts:
        return (0.0, 0.0)
    return (sum(p.x for p in pts) / len(pts), sum(p.y for p in pts) / len(pts))


@router.post("/ops/{site_id}/videos/{vid}/camera", status_code=201)
def place_camera(site_id: int, vid: str, body: PlaceIn, db: Session = Depends(get_db)):
    """Create a camera at the clicked point whose VA counts come from this video."""
    site, feats, m = _model(db, site_id)
    meta = _meta(site_id, vid)
    x, y = m.proj.lonlat_to_xy(body.lon, body.lat)
    here = Point(x, y)
    # nearest road / corridor: bearing along it (towards the ghats) and the walkable strip the camera sees
    net = rf.build_network(feats, m.proj, (x, y), 400.0, body.walk_share)[1]
    road = min(net.values(), key=lambda e: e.geom.distance(here)) if net else None
    bearing = body.bearing_deg
    if bearing is None:
        if road is not None and road.geom.distance(here) < rf.MAX_SNAP_M:
            s = road.geom.project(here)
            a, b = road.geom.interpolate(max(0.0, s - 5)), road.geom.interpolate(min(road.geom.length, s + 5))
            tx, ty = _towards(m)
            dx, dy = b.x - a.x, b.y - a.y
            if (tx - x) * dx + (ty - y) * dy < 0:
                dx, dy = -dx, -dy
            bearing = math.degrees(math.atan2(dx, dy)) % 360
        else:
            bearing = 0.0
    n = sum(1 for f in feats if (f.get("properties") or {}).get("pk_type") == "camera") + 1
    cid = f"VID-{n:02d}"
    while any((f.get("properties") or {}).get("camera_id") == cid for f in feats):
        n += 1
        cid = f"VID-{n:02d}"
    # which area is it in (so its counts feed the zone density too)
    zone = next((a.id for a in m.areas.values() if a.polygon.buffer(2).contains(here)), None)
    props = {"pk_type": "camera", "name": body.name or f"{cid} · {meta['name']}", "camera_id": cid, "height_m": body.height_m,
             "bearing_deg": round(bearing, 1), "fov_deg": body.fov_deg, "tilt_deg": body.tilt_deg, "range_m": body.range_m,
             "zone_id": zone, "status": "online", "stage": "existing", "stream_url": f"video:{vid}", "va_video": vid,
             "walk_share": body.walk_share, "owner_department": "Police Department", "feed": "uploaded video"}
    cam = cov.Cam(fid="new", camera_id=cid, name=props["name"], x=x, y=y, lon=body.lon, lat=body.lat, height_m=body.height_m, bearing_deg=bearing,
                  fov_deg=body.fov_deg, tilt_deg=body.tilt_deg, range_m=body.range_m, zone_id=zone, status="online", stage="existing",
                  stream_url="", counted_area_m2=None, props=props)
    vis = cov.viewshed(cam, cov.occluders(feats, m))
    if body.counted_area_m2:
        area, how = body.counted_area_m2, "entered"
    else:
        ground = m.walkable
        if road is not None:
            strip = road.geom.buffer(road.width / 2.0, cap_style=2)
            ground = ground.union(strip)
        area = vis.intersection(ground).area
        how = "camera view on the road / walkable area"
        if area < 5:
            area, how = vis.area, "whole camera view (no road or walkable area in view)"
    props["counted_area_m2"] = round(float(area), 1)
    props["counted_area_source"] = how
    fid = svc.add_features(db, site, [{"type": "Feature", "id": f"cam_{cid.lower().replace('-', '_')}",
                                       "geometry": {"type": "Point", "coordinates": [body.lon, body.lat]}, "properties": props}], source="drawn")[0]
    db.commit()
    _changed(site_id)
    meta["camera_id"] = cid
    va._write_meta(site_id, vid, meta)
    return {"fid": fid, "camera_id": cid, "counted_area_m2": props["counted_area_m2"], "counted_area_source": how, "bearing_deg": props["bearing_deg"],
            "zone_id": zone, "road": road.name if road is not None and road.geom.distance(here) < rf.MAX_SNAP_M else None}


@router.get("/ops/{site_id}/road-density")
def road_density(site_id: int, camera_id: str, buffer_m: float = 6000.0, walk_share: float | None = None, attrition_pct_km: float = 0.0,
                 direction: str = "to_ghat", horizon_s: float = 900.0, db: Session = Depends(get_db)):
    """Density on the roads within ``buffer_m`` of a video camera, carried from what the camera sees."""
    if not 200 <= buffer_m <= 10000:
        raise HTTPException(422, "buffer_m must be between 200 and 10 000 m")
    if direction not in ("to_ghat", "from_ghat"):
        raise HTTPException(422, "direction is 'to_ghat' or 'from_ghat'")
    _site, feats, m = _model(db, site_id)
    f = next((x for x in feats if (x.get("properties") or {}).get("pk_type") == "camera" and
              ((x.get("properties") or {}).get("camera_id") == camera_id or str(x.get("id")) == camera_id)), None)
    if f is None:
        raise HTTPException(404, "camera not found")
    p = f["properties"]
    w = registry().get(site_id)
    vid = p.get("va_video")
    if vid:
        meta = _meta(site_id, vid)
        series = va.read_series(site_id, vid)
        if not series:
            raise HTTPException(409, f"the video is still being analysed ({int(100 * (meta.get('progress') or 0))} %)")
        ca = float(p.get("counted_area_m2") or 0)
        if ca <= 1:
            raise HTTPException(409, "the camera has no counted ground area; set counted_area_m2")
        rho = [(s["t"], min(s["count"] / ca, rf.JAM)) for s in series]
        period = meta.get("analysed_s") or series[-1]["t"] + 1
        source = "video"
    else:
        row = (w.live_cams or {}).get(p.get("camera_id"))
        if not row or row.get("density") is None:
            raise HTTPException(409, "this camera has no count now (offline, planned, or not on a measured area)")
        rho, period, source = [(0.0, float(row["density"]))], 1.0, "sim" if not row.get("real") else "va"
    th = w.thresholds
    try:
        res = rf.road_density(feats, m.proj, tuple(f["geometry"]["coordinates"][:2]), rho, t=w.t, period=period, buffer_m=buffer_m,
                              walk_share=walk_share if walk_share is not None else float(p.get("walk_share") or 0.6),
                              attrition_pct_km=attrition_pct_km, horizon_s=horizon_s, towards=_towards(m), direction=direction,
                              band=lambda d: R.band_for(th, ROAD_KIND, d))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    res["camera"].update(camera_id=p.get("camera_id"), source=source, counted_area_m2=p.get("counted_area_m2"), video=vid)
    res["limits"] = R.limits_for(th, ROAD_KIND)
    res["clock"] = hhmm(w.t, True)
    res["sim"] = source == "sim" or res["summary"]["synthetic_roads"]
    return res


# ------------------------------------------------------------------ accuracy, health, vehicles, calibration
class HandCountIn(BaseModel):
    frame: int = Field(..., ge=0)
    count: int = Field(..., ge=0)
    condition: str | None = Field(None, pattern="^(day|night)$")
    by: str = "annotator"
    points: list[list[float]] | None = None


def _va_call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (va.VideoError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/ops/{site_id}/videos/{vid}/handcounts")
def hand_counts(site_id: int, vid: str, db: Session = Depends(get_db)):
    get_site(db, site_id)
    _meta(site_id, vid)
    return {"annotations": sorted(acc.annotations(site_id, vid).values(), key=lambda a: a["i"])}


@router.post("/ops/{site_id}/videos/{vid}/handcounts", status_code=201)
def add_hand_count(site_id: int, vid: str, body: HandCountIn, db: Session = Depends(get_db)):
    get_site(db, site_id)
    _meta(site_id, vid)
    return _va_call(acc.annotate, site_id, vid, body.frame, body.count, by=body.by, condition=body.condition, points=body.points)


@router.post("/ops/{site_id}/videos/{vid}/accuracy")
def evaluate_accuracy(site_id: int, vid: str, db: Session = Depends(get_db)):
    """Hand count vs model, before / after the fix, by day / night."""
    get_site(db, site_id)
    _meta(site_id, vid)
    return _va_call(acc.evaluate, site_id, vid)


@router.get("/ops/{site_id}/accuracy")
def accuracy_report(site_id: int, db: Session = Depends(get_db)):
    get_site(db, site_id)
    return acc.report(db, site_id)


@router.post("/ops/{site_id}/videos/{vid}/health")
def camera_health(site_id: int, vid: str, db: Session = Depends(get_db)):
    get_site(db, site_id)
    _meta(site_id, vid)
    return _va_call(acc.health, site_id, vid)


@router.post("/ops/{site_id}/videos/{vid}/vehicles")
def vehicle_counts(site_id: int, vid: str, every_s: float = 2.0, stall_s: float = 60.0, db: Session = Depends(get_db)):
    """Vehicle classes per sample and stalled buses (a bus box that does not move for ``stall_s``)."""
    get_site(db, site_id)
    _meta(site_id, vid)
    return _va_call(acc.vehicles, site_id, vid, every_s=every_s, stall_s=stall_s)


class CalPoint(BaseModel):
    img: list[float] = Field(..., min_length=2, max_length=2, description="normalised image point [u, v], 0..1")
    lonlat: list[float] = Field(..., min_length=2, max_length=2)


class CalibrationIn(BaseModel):
    points: list[CalPoint] = Field(..., min_length=4)


@router.post("/ops/{site_id}/videos/{vid}/calibration")
def calibrate(site_id: int, vid: str, body: CalibrationIn, db: Session = Depends(get_db)):
    _, _, m = _model(db, site_id)
    _meta(site_id, vid)
    return _va_call(acc.calibrate, site_id, vid, [p.model_dump() for p in body.points], m.proj)


@router.get("/ops/{site_id}/videos/{vid}/ground")
def ground(site_id: int, vid: str, frame: int = 0, db: Session = Depends(get_db)):
    """Persons of a frame on the map through the homography; persons and p/m2 per zone in view."""
    _, _, m = _model(db, site_id)
    _meta(site_id, vid)
    return _va_call(acc.ground_density, site_id, vid, frame, m.areas, m.proj)
