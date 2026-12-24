"""Department data folder (D:\\pushkaralu): what is in it, its map layers, camera lists, tables, videos, documents."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import datafolder as df
from .deps import get_site

router = APIRouter(prefix="/api/data-folder", tags=["data folder"])


@router.get("")
def summary():
    return df.summary()


@router.post("/scan")
def scan():
    """Read the folder again (it is also checked every PK_DATA_WATCH_S seconds)."""
    return df.refresh()


@router.get("/layers")
def layers():
    return df.layers()


@router.get("/layers/{lid}.geojson")
def layer(lid: str):
    try:
        return df.layer(lid)
    except KeyError as exc:
        raise HTTPException(404, "layer not found - read the folder again") from exc


@router.get("/boundary")
def boundary():
    return df.boundary()


@router.get("/tables/{tid}")
def table(tid: str, sheet: str | None = None, offset: int = 0, limit: int = 200):
    try:
        return df.table(tid, sheet, offset, min(limit, 2000))
    except KeyError as exc:
        raise HTTPException(404, "table not found") from exc


@router.get("/videos")
def videos():
    return df.videos()


@router.get("/files/{fid}")
def file(fid: str):
    try:
        p = df.file_path(fid)
    except KeyError as exc:
        raise HTTPException(404, "file not found") from exc
    return FileResponse(p, filename=p.name)


class CountIn(BaseModel):
    site_id: int
    lon: float | None = None
    lat: float | None = None
    sample_fps: float = 2.0


@router.post("/videos/{vid}/count", status_code=201)
def count_video(vid: str, body: CountIn, db: Session = Depends(get_db)):
    """Analyse a clip of the folder with person detection and put its camera on the twin (camera-list location, or
    the point given)."""
    from ..ops import video_va as va
    from . import videos as vapi

    get_site(db, body.site_id)
    try:
        v = df.video(vid)
        p = df.file_path(vid)
    except KeyError as exc:
        raise HTTPException(404, "video not found - read the folder again") from exc
    try:
        with open(p, "rb") as fh:
            meta = va.create(body.site_id, p.name, fh, name=v["matched"] or v["camera"], sample_fps=body.sample_fps)
    except va.VideoError as exc:
        raise HTTPException(422, str(exc)) from exc
    loc = [body.lon, body.lat] if body.lon is not None and body.lat is not None else v.get("location")
    placed = None
    if loc:
        try:
            placed = vapi.place_camera(body.site_id, meta["id"], vapi.PlaceIn(lon=loc[0], lat=loc[1], name=v["matched"] or v["camera"]), db)
        except HTTPException as exc:
            placed = {"error": exc.detail}
    return {"video": meta, "camera": placed, "location": loc}
