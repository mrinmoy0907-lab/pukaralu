"""Department rasters from the data folders: elevation models (DEM / DTM / DSM) and orthophotos.

A GeoTIFF (or any raster GDAL reads: .tif .img .asc .vrt .jp2 …) found in the data folders is classified:

* one numeric band with heights in a plausible range → **elevation model**. It is warped once to Web Mercator and served as
  terrarium-encoded terrain tiles (/api/dem/<id>/{z}/{x}/{y}.png), the same encoding as the global SRTM 30 m tiles, so the
  map can drape every layer on it and draw hill shading. Outside the model the SRTM tile is used, so the edge is seamless.
* three or four 8-bit bands → **orthophoto / image**, served as ordinary map tiles (/api/raster/<id>/{z}/{x}/{y}.png).

Reading needs `rasterio` (GDAL). Without it the files are listed with the reason and the global SRTM stays in use.
Nothing is written into the data folders; the warped copy is cached under DATA_DIR/raster_cache.
"""
import hashlib
import io
import json
import logging
import math
import os
import threading
from collections import OrderedDict

import numpy as np

from ..config import DATA_DIR

log = logging.getLogger("pdt.dem")

RASTER_EXT = (".tif", ".tiff", ".img", ".asc", ".vrt", ".jp2", ".dem", ".bil", ".hgt", ".ecw")
CACHE = os.path.join(DATA_DIR, "raster_cache")
MAX_PX = int(os.environ.get("PDT_RASTER_MAX_PX", "6000"))     # longest side after warping (keeps memory bounded)
R = 6378137.0
HALF = math.pi * R
_lock = threading.Lock()
_rasters = {}            # id -> meta (public)
_arrays = {}             # id -> (array, transform, nodata)
_tiles = OrderedDict()   # (id, z, x, y) -> png bytes
TILE_CACHE = 600


def available():
    try:
        import rasterio  # noqa: F401
        return True
    except Exception:
        return False


def _id(rel):
    return hashlib.sha1(("raster:" + rel.lower()).encode()).hexdigest()[:12]


def _sig(path):
    st = os.stat(path)
    return hashlib.sha1(f"2|{path}|{st.st_size}|{st.st_mtime_ns}|{MAX_PX}".encode()).hexdigest()[:16]


def _maxzoom(res_m, lat):
    z = math.log2(2 * HALF * math.cos(math.radians(lat)) / 256 / max(res_m, 0.05))
    return int(max(10, min(19, math.ceil(z))))


def register(path, rel, name=None):
    """Read (or reuse the cached warp of) one raster. Returns its public meta; raises ValueError with a plain reason."""
    if not available():
        raise ValueError("Elevation / image rasters need the 'rasterio' package (pip install rasterio); the global SRTM is used meanwhile")
    import rasterio
    from rasterio.warp import Resampling, calculate_default_transform, reproject, transform_bounds
    rid = _id(rel)
    sig = _sig(path)
    os.makedirs(CACHE, exist_ok=True)
    cp = os.path.join(CACHE, f"{rid}-{sig}.npz")
    mp = os.path.join(CACHE, f"{rid}-{sig}.json")
    if os.path.exists(cp) and os.path.exists(mp):
        with open(mp, encoding="utf-8") as f:
            meta = json.load(f)
        with _lock:
            _rasters[rid] = meta
            _arrays.pop(rid, None)
        return meta
    with rasterio.open(path) as src:
        if src.crs is None:
            raise ValueError("The raster has no coordinate system (add the .prj / .tfw or save it as a GeoTIFF with its CRS)")
        bands, dt = src.count, src.dtypes[0]
        kind = "dem" if bands == 1 and np.dtype(dt).kind in "fiu" and dt != "uint8" else \
               "image" if bands in (3, 4) and dt == "uint8" else \
               "dem" if bands == 1 else None
        if kind is None:
            raise ValueError(f"{bands} band(s) of {dt}: not an elevation model (1 band of heights) or an RGB image")
        dst_crs = "EPSG:3857"
        tr, w, h = calculate_default_transform(src.crs, dst_crs, src.width, src.height, *src.bounds)
        scale = max(w, h) / MAX_PX
        if scale > 1:
            tr = tr * tr.scale(scale, scale)
            w, h = int(math.ceil(w / scale)), int(math.ceil(h / scale))
        nb = 1 if kind == "dem" else 3
        out = np.full((nb, h, w), np.nan if kind == "dem" else 0, dtype=np.float32 if kind == "dem" else np.uint8)
        for b in range(nb):
            reproject(rasterio.band(src, b + 1), out[b], src_transform=src.transform, src_crs=src.crs, dst_transform=tr, dst_crs=dst_crs,
                      src_nodata=src.nodata, dst_nodata=np.nan if kind == "dem" else 0,
                      resampling=Resampling.bilinear if kind == "dem" else Resampling.average if scale > 1 else Resampling.bilinear)
        lon0, lat0, lon1, lat1 = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
        res_native = abs(src.res[0]) * (111320.0 if src.crs.is_geographic else 1.0)
        crs_name = src.crs.to_string()
    alpha = None
    if kind == "dem":
        a = out[0]
        a[(a < -500) | (a > 9000)] = np.nan
        ok = np.isfinite(a)
        if not ok.any():
            raise ValueError("No valid heights in the raster")
        stats = {"min_m": round(float(np.nanmin(a)), 1), "max_m": round(float(np.nanmax(a)), 1), "median_m": round(float(np.nanmedian(a)), 1)}
        np.savez_compressed(cp, a=a)
    else:
        alpha = (out.sum(axis=0) > 0)
        stats = {}
        np.savez_compressed(cp, a=out, m=alpha)
    res_m = abs(tr.a) * math.cos(math.radians((lat0 + lat1) / 2))
    meta = {"id": rid, "kind": kind, "name": name or os.path.splitext(os.path.basename(rel))[0].replace("_", " "), "path": rel,
            "bounds": [round(lon0, 6), round(lat0, 6), round(lon1, 6), round(lat1, 6)], "crs": crs_name,
            "resolution_m": round(max(res_native, res_m if scale > 1 else res_native), 2), "size": [w, h],
            "maxzoom": _maxzoom(max(res_native, res_m), (lat0 + lat1) / 2),
            "transform": [tr.a, tr.b, tr.c, tr.d, tr.e, tr.f], "sig": sig, **stats,
            "tiles": [f"/api/dem/{rid}/{{z}}/{{x}}/{{y}}.png" if kind == "dem" else f"/api/raster/{rid}/{{z}}/{{x}}/{{y}}.png"]}
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(meta, f)
    for fn in os.listdir(CACHE):                          # older warps of the same file
        if fn.startswith(rid + "-") and sig not in fn:
            try:
                os.remove(os.path.join(CACHE, fn))
            except OSError:
                pass
    with _lock:
        _rasters[rid] = meta
        _arrays.pop(rid, None)
        for k in [k for k in _tiles if k[0] == rid]:
            _tiles.pop(k, None)
    log.info("raster %s: %s, %s m, %s", rel, kind, meta["resolution_m"], stats or "")
    return meta


def keep_only(ids):
    """Forget rasters whose files were removed from the folders."""
    with _lock:
        for rid in [r for r in _rasters if r not in ids]:
            _rasters.pop(rid, None)
            _arrays.pop(rid, None)
        for k in [k for k in _tiles if k[0] not in ids]:
            _tiles.pop(k, None)


def listing():
    with _lock:
        ms = [dict(m) for m in _rasters.values()]
    for m in ms:
        m.pop("transform", None)
    ms.sort(key=lambda m: (m["kind"], m["resolution_m"]))
    return {"dems": [m for m in ms if m["kind"] == "dem"], "images": [m for m in ms if m["kind"] == "image"], "reader": available()}


def _load(rid):
    with _lock:
        if rid in _arrays:
            return _arrays[rid]
        meta = _rasters.get(rid)
    if not meta:
        raise KeyError(rid)
    d = np.load(os.path.join(CACHE, f"{rid}-{meta['sig']}.npz"))
    arr = (d["a"], d["m"] if "m" in d else None)
    with _lock:
        _arrays[rid] = (arr, meta)
    return arr, meta


def _tile_bounds(z, x, y):
    n = 2 ** z
    size = 2 * HALF / n
    x0 = -HALF + x * size
    y1 = HALF - y * size
    return x0, y1 - size, x0 + size, y1


def _sample(arr, tr, z, x, y, order=1):
    """Values of a warped array at the 256 x 256 pixel centres of a tile (NaN outside)."""
    from scipy.ndimage import map_coordinates
    x0, y0, x1, y1 = _tile_bounds(z, x, y)
    px = (np.arange(256) + 0.5) / 256
    mx = x0 + px * (x1 - x0)
    my = y1 - px * (y1 - y0)
    a, b, c, d, e, f = tr
    cols = (mx - c) / a - 0.5
    rows = (my - f) / e - 0.5
    rr, cc = np.meshgrid(rows, cols, indexing="ij")
    return map_coordinates(arr, [rr, cc], order=order, cval=np.nan if arr.dtype.kind == "f" else 0, mode="constant", prefilter=False)


def _intersects(meta, z, x, y):
    lon0, lat0, lon1, lat1 = meta["bounds"]
    n = 2 ** z
    tx0 = (lon0 + 180) / 360 * n
    tx1 = (lon1 + 180) / 360 * n
    ty = lambda lat: (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return tx0 - 1 <= x <= tx1 and ty(lat1) - 1 <= y <= ty(lat0)


def _srtm(z, x, y):
    """Global SRTM terrarium heights for a tile (from the portal's terrain cache / proxy); None when offline."""
    from PIL import Image
    from . import opendata
    zz, xx, yy, k = z, x, y, 0
    while zz > 15:                                   # SRTM tiles stop at 15: cut the parent tile
        zz, xx, yy, k = zz - 1, xx // 2, yy // 2, k + 1
    t = opendata.tile("terrain", zz, xx, yy)
    if not t:
        return None
    im = np.asarray(Image.open(io.BytesIO(t[0])).convert("RGB"), dtype=np.float32)
    h = im[..., 0] * 256 + im[..., 1] + im[..., 2] / 256 - 32768
    if k:
        n = 2 ** k
        s = 256 // n
        ox, oy = (x - xx * n) * s, (y - yy * n) * s
        h = np.kron(h[oy:oy + s, ox:ox + s], np.ones((n, n), dtype=np.float32))
    return h


def _png(rgb, alpha=None):
    from PIL import Image
    im = Image.fromarray(rgb, "RGB") if alpha is None else Image.fromarray(np.dstack([rgb, alpha]), "RGBA")
    b = io.BytesIO()
    im.save(b, "PNG", optimize=False, compress_level=3)
    return b.getvalue()


def dem_tile(rid, z, x, y):
    key = (rid, z, x, y)
    with _lock:
        if key in _tiles:
            _tiles.move_to_end(key)
            return _tiles[key]
    (arr, _m), meta = _load(rid)
    if meta["kind"] != "dem":
        raise KeyError(rid)
    h = _sample(arr, meta["transform"], z, x, y) if _intersects(meta, z, x, y) else np.full((256, 256), np.nan, np.float32)
    miss = ~np.isfinite(h)
    if miss.any():
        base = _srtm(z, x, y)
        h = np.where(miss, base if base is not None else meta.get("median_m", 0.0), h)
    v = np.clip(h + 32768.0, 0, 65535.99)
    r = np.floor(v / 256)
    g = np.floor(v - r * 256)
    b = np.floor((v - np.floor(v)) * 256)
    png = _png(np.dstack([r, g, b]).astype(np.uint8))
    with _lock:
        _tiles[key] = png
        while len(_tiles) > TILE_CACHE:
            _tiles.popitem(last=False)
    return png


def image_tile(rid, z, x, y):
    key = (rid, z, x, y)
    with _lock:
        if key in _tiles:
            _tiles.move_to_end(key)
            return _tiles[key]
    (arr, mask), meta = _load(rid)
    if meta["kind"] != "image":
        raise KeyError(rid)
    if not _intersects(meta, z, x, y):
        rgb, al = np.zeros((256, 256, 3), np.uint8), np.zeros((256, 256), np.uint8)
    else:
        rgb = np.dstack([_sample(arr[i], meta["transform"], z, x, y, order=1) for i in range(3)]).astype(np.uint8)
        al = (_sample(mask.astype(np.uint8), meta["transform"], z, x, y, order=0) * 255).astype(np.uint8)
    png = _png(rgb, al)
    with _lock:
        _tiles[key] = png
        while len(_tiles) > TILE_CACHE:
            _tiles.popitem(last=False)
    return png


def height_at(lon, lat, rid=None):
    """Height (m) at a point from the finest elevation model covering it, else None."""
    ms = [m for m in listing()["dems"] if (rid is None or m["id"] == rid)
          and m["bounds"][0] <= lon <= m["bounds"][2] and m["bounds"][1] <= lat <= m["bounds"][3]]
    for m in ms:
        (arr, _), meta = _load(m["id"])
        mx = lon / 180 * HALF
        my = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * R
        a, b, c, d, e, f = meta["transform"]
        col, row = int((mx - c) / a), int((my - f) / e)
        if 0 <= row < arr.shape[0] and 0 <= col < arr.shape[1] and np.isfinite(arr[row, col]):
            return round(float(arr[row, col]), 2)
    return None
