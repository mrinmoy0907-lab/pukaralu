"""Open map data: base-map catalogue, cached tiles, place names, open buildings and terrain."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from shapely.geometry import shape
from sqlalchemy.orm import Session

from .. import security
from ..db import get_db
from ..services import opendata
from ..services.sites import bounds_of, site_features
from .deps import get_site

router = APIRouter(tags=["open map data"])
log = logging.getLogger("pk.opendata")
SKIP_BBOX = {"river", "terrain_extent", "road"}


def _bbox(db: Session, site_id: int, pad: float = 0.004):
    get_site(db, site_id)
    fs = [f for f in site_features(db, site_id) if f["properties"].get("pk_type") not in SKIP_BBOX] or site_features(db, site_id)
    b = bounds_of(fs, pad)
    if b is None:
        raise HTTPException(409, "the site has no features yet")
    return b


@router.get("/api/opendata")
def catalogue():
    return opendata.catalogue()


@router.get("/api/opendata/buildings")
def buildings(site_id: int):
    return opendata.buildings(site_id)


def _net(fn, what):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        log.warning("%s failed: %s: %s", what, type(e).__name__, e)
        raise HTTPException(502, f"{what} is not reachable right now (internet or company network). The twin keeps its current data.") from e


@router.post("/api/opendata/buildings/osm")
def osm_buildings(site_id: int, db: Session = Depends(get_db), _=Depends(security.require_admin)):
    b = _bbox(db, site_id)
    return _net(lambda: opendata.fetch_osm_buildings(site_id, b), "OpenStreetMap (Overpass) download")


@router.post("/api/opendata/buildings/import")
async def import_buildings(file: UploadFile = File(...), site_id: int = Form(...), db: Session = Depends(get_db), _=Depends(security.require_admin)):
    b = _bbox(db, site_id)
    raw = await file.read()
    try:
        return opendata.import_buildings(site_id, b, file.filename or "upload.geojson", raw)
    except Exception as e:  # noqa: BLE001
        log.warning("building import %s failed: %s", file.filename, e)
        raise HTTPException(400, "This file could not be read - use GeoJSON, GeoJSONL or a CSV with a WKT geometry column") from e


@router.post("/api/opendata/names/osm")
def osm_names(site_id: int, db: Session = Depends(get_db), _=Depends(security.require_admin)):
    b = _bbox(db, site_id, 0.02)
    return _net(lambda: opendata.fetch_osm_names(site_id, b), "OpenStreetMap (Overpass) download")


@router.post("/api/opendata/terrain")
def terrain(site_id: int, db: Session = Depends(get_db), _=Depends(security.require_admin)):
    b = _bbox(db, site_id, 0.01)
    return _net(lambda: opendata.fetch_terrain(site_id, b), "Terrain tile download")


@router.delete("/api/opendata/{kind}")
def clear(kind: str, site_id: int, _=Depends(security.require_admin)):
    if kind not in ("buildings", "terrain", "labels"):
        raise HTTPException(404, "kind")
    opendata.clear(kind, site_id)
    return {"cleared": kind, "site_id": site_id}


@router.get("/api/tiles/{source}/{z}/{x}/{y}")
def tiles(source: str, z: int, x: int, y: int):
    t = opendata.tile(source, z, x, y)
    if t is None:
        return Response(status_code=404)
    return Response(t[0], media_type=t[1], headers={"Cache-Control": "public, max-age=604800"})


RANK = {"river": 1, "ghat": 1, "temple": 1, "holding_area": 2, "parking": 2, "bus_stand": 2, "railway_station": 2,
        "hospital": 2, "zone": 2, "road": 2, "facility": 3}
KIND = {"river": "water", "ghat": "landmark", "temple": "landmark", "road": "road", "holding_area": "zone", "zone": "zone",
        "bus_stand": "transport", "railway_station": "transport", "parking": "transport"}


@router.get("/api/labels")
def labels(site_id: int, db: Session = Depends(get_db)):
    """Offline place names: the twin's named features (ghats, river, holding areas, roads, facilities) and data-folder names."""
    out, seen = [], set()
    for f in site_features(db, site_id):
        p = f["properties"]
        name = str(p.get("name") or "").strip()
        t = p.get("pk_type") or ""
        if not name or t in ("camera", "gate", "terrain_extent", "wall", "barricade", "obstacle") or (name, t) in seen:
            continue
        seen.add((name, t))
        try:
            g = shape(f["geometry"])
            pt = g.representative_point() if g.geom_type != "LineString" else g.interpolate(0.5, normalized=True)
        except Exception:  # noqa: BLE001
            continue
        out.append({"name": name, "kind": KIND.get(t, "place"), "rank": RANK.get(t, 3), "lon": round(pt.x, 6), "lat": round(pt.y, 6), "id": f.get("id")})
    return opendata.osm_names(site_id) + out
