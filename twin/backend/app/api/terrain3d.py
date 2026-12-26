"""Elevation models, orthophotos and 3D mesh models from the data folders (department data: sign-in needed)."""
import asyncio
import mimetypes

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from fastapi.responses import FileResponse, Response

from ..auth import current_user, require
from ..services import dem, mesh, tiles3d

router = APIRouter()
PNG = {"Cache-Control": "private, max-age=3600"}
QM_ACCEPT = "application/vnd.quantized-mesh,application/octet-stream;q=0.9,*/*;q=0.01"


@router.get("/api/terrain/sources")
async def sources(user=Depends(current_user)):
    """Elevation models to choose from (global SRTM + department DEMs), orthophotos and 3D models."""
    d = dem.listing()
    return {"srtm": {"id": "srtm", "name": "SRTM 30 m (global)", "tiles": ["/api/tiles/terrain/{z}/{x}/{y}"], "maxzoom": 15},
            "dems": d["dems"], "images": d["images"], "models": mesh.listing(), "tiles3d": tiles3d.listing(), "reader": d["reader"],
            "default": d["dems"][0]["id"] if d["dems"] else "srtm"}


@router.get("/api/dem/{rid}/{z}/{x}/{y}.png")
async def dem_tile(rid: str, z: int, x: int, y: int, user=Depends(current_user)):
    if not (0 <= z <= 22 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(404)
    try:
        png = await asyncio.to_thread(dem.dem_tile, rid, z, x, y)
    except KeyError:
        raise HTTPException(404, "No such elevation model")
    return Response(png, media_type="image/png", headers=PNG)


@router.get("/api/raster/{rid}/{z}/{x}/{y}.png")
async def image_tile(rid: str, z: int, x: int, y: int, user=Depends(current_user)):
    if not (0 <= z <= 22 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(404)
    try:
        png = await asyncio.to_thread(dem.image_tile, rid, z, x, y)
    except KeyError:
        raise HTTPException(404, "No such image")
    return Response(png, media_type="image/png", headers=PNG)


@router.get("/api/terrain/height")
async def height(lon: float, lat: float, user=Depends(current_user)):
    return {"height_m": dem.height_at(lon, lat), "source": "department elevation model"}


@router.get("/api/models3d")
async def models(user=Depends(current_user)):
    return mesh.listing()


@router.get("/api/models3d/{mid}/file/{name:path}")
async def model_file(mid: str, name: str, user=Depends(current_user)):
    try:
        p = mesh.file_for(mid, name)
    except KeyError:
        raise HTTPException(404, "No such model file")
    mt = {".glb": "model/gltf-binary", ".gltf": "model/gltf+json", ".obj": "text/plain", ".mtl": "text/plain", ".bin": "application/octet-stream"}
    ext = "." + p.rsplit(".", 1)[-1].lower()
    return FileResponse(p, media_type=mt.get(ext) or mimetypes.guess_type(p)[0] or "application/octet-stream", headers={"Cache-Control": "private, max-age=3600"})


# ------------------------------------------------------------------------------------------------ 3D tile services
@router.get("/api/tiles3d")
async def tiles_list(user=Depends(current_user)):
    return tiles3d.listing()


class TilesIn(BaseModel):
    name: str
    url: str
    kind: str = None
    height_offset_m: float = 0


@router.post("/api/tiles3d")
async def tiles_add(body: TilesIn, user=Depends(require("R8", "R7"))):
    try:
        return await asyncio.to_thread(tiles3d.add_service, body.name, body.url, body.kind, body.height_offset_m, user)
    except (ValueError, KeyError, PermissionError) as e:
        raise HTTPException(400, f"Could not read the tile service: {e}")
    except Exception as e:
        raise HTTPException(502, f"Could not reach the tile service: {e}")


@router.delete("/api/tiles3d/{sid}")
async def tiles_remove(sid: str, user=Depends(require("R8", "R7"))):
    try:
        tiles3d.remove_service(sid)
    except KeyError:
        raise HTTPException(404, "No such tile service")
    return {"removed": sid}


@router.get("/api/tiles3d/{sid}/{path:path}")
async def tiles_file(sid: str, path: str, request: Request, user=Depends(current_user)):
    """Any file of a tile service (tileset.json, b3dm / glb / pnts tiles, layer.json, .terrain), cached by the portal."""
    q = "&".join(f"{k}={v}" for k, v in request.query_params.multi_items() if k != "token")
    try:
        data, ct = await asyncio.to_thread(tiles3d.fetch, sid, path, q, QM_ACCEPT if path.endswith(".terrain") else None)
    except KeyError:
        raise HTTPException(404, "No such tile")
    except PermissionError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"Tile host: {e}")
    return Response(data, media_type=ct, headers={"Cache-Control": "private, max-age=86400"})
