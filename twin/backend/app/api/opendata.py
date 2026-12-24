"""Open map data APIs: basemap / terrain catalogue, OSM building fetch, building file import, terrain fetch."""
import logging
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from ..auth import require
from ..engine import ops
from ..engine.loop import engine
from ..services import opendata

router = APIRouter()
log = logging.getLogger("pdt.opendata")


def W():
    return engine.world


@router.get("/api/opendata")
async def catalogue():
    """Public: open-data catalogue (also used by the field phone view, which has its own token)."""
    return opendata.catalogue()


@router.get("/api/opendata/buildings")
async def buildings(aoi: str = "AOI-1"):
    """Public: open building footprints (OSM / Google / Microsoft / Overture)."""
    return opendata.buildings(aoi)


def _net(fn, what):
    try:
        return fn()
    except Exception as e:                       # network / proxy / parse problems → readable message
        log.warning("%s failed: %s: %s", what, type(e).__name__, e)
        raise HTTPException(502, f"{what} is not reachable right now (internet or company network). The twin keeps using its current data.")


@router.post("/api/opendata/buildings/osm")
def osm_buildings(body: dict, user=Depends(require("R7", "R8"))):
    aoi = body.get("aoi", "AOI-1")
    r = _net(lambda: opendata.fetch_osm_buildings(W(), aoi), "OpenStreetMap (Overpass) download")
    ops.audit(W(), user, "opendata.buildings", "aoi", aoi, None, r)
    return r


@router.post("/api/opendata/buildings/import")
async def import_buildings(file: UploadFile = File(...), aoi: str = Form("AOI-1"), user=Depends(require("R7", "R8"))):
    raw = await file.read()
    try:
        r = opendata.import_buildings(W(), aoi, file.filename or "upload.geojson", raw)
    except Exception as e:
        log.warning("import of %s failed: %s: %s", file.filename, type(e).__name__, e)
        raise HTTPException(400, "This file could not be read – use GeoJSON, a shapefile ZIP or CSV with coordinates")
    ops.audit(W(), user, "opendata.buildings.import", "aoi", aoi, None, r)
    return r


@router.post("/api/opendata/terrain")
def terrain(body: dict, user=Depends(require("R7", "R8"))):
    aoi = body.get("aoi", "AOI-1")
    r = _net(lambda: opendata.fetch_terrain(W(), aoi), "Terrain tile download")
    ops.audit(W(), user, "opendata.terrain", "aoi", aoi, None, r)
    return r


@router.delete("/api/opendata/{kind}/{aoi}")
async def clear(kind: str, aoi: str, user=Depends(require("R7", "R8"))):
    if kind not in ("buildings", "terrain"):
        raise HTTPException(404, "kind")
    opendata.clear(kind, aoi)
    return {"cleared": kind, "aoi": aoi}


@router.get("/api/tiles/{source}/{z}/{x}/{y}")
def tiles(source: str, z: int, x: int, y: int):
    """Cached open tiles (no login: map libraries fetch tiles without the token; only the listed open sources)."""
    t = opendata.tile(source, z, x, y)
    if t is None:
        return Response(status_code=404)
    return Response(t[0], media_type=t[1], headers={"Cache-Control": "public, max-age=604800"})


@router.get("/api/labels")
async def labels():
    """Public: offline place / road / water labels from the bundled real data, plus the twin's zone names."""
    from .. import realgeo
    from ..geo import to_ll
    out = list(realgeo.labels()) if realgeo.available() else []
    w = W()
    if w:
        for zid, g in w.zone_geom.items():
            z = w.d["zones"][zid]
            p = g.representative_point()
            lon, lat = to_ll(p.x, p.y)
            out.append({"name": z["name"], "kind": "zone", "rank": 2, "aoi": z["aoi"], "lon": round(float(lon), 6), "lat": round(float(lat), 6), "id": zid})
    return out
