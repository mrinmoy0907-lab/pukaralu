"""Open map data (D-01 / D-02 / D-03 public route): basemaps, real 3D buildings and open terrain.

* Basemaps are tile URLs the browser loads directly (OSM, OpenTopoMap, CARTO, EOX Sentinel-2 cloudless).
* Terrain: AWS Terrain Tiles (Mapzen "terrarium" PNG, SRTM 30 m over India; open data) – shown live in 3D by the
  browser and sampled here for UC-01 slope once fetched. A Copernicus GLO-30 GeoTIFF can be imported instead.
* Buildings: OpenStreetMap via Overpass (ODbL; height from height / building:levels tags), or an imported file from
  Google Open Buildings (CSV with WKT, CC BY 4.0), Microsoft Global ML Building Footprints (GeoJSONL, ODbL) or
  Overture Maps (GeoJSON export, ODbL / CDLA). Heights missing in the source are estimated and flagged.

Everything fetched is cached under DATA_DIR/opendata, so the portal works offline after the first fetch.
Uses the machine's HTTPS_PROXY settings (company networks)."""
import csv
import io
import json
import math
import os
import time

import httpx
import numpy as np
import shapely
from shapely import wkt
from shapely.geometry import box, shape, mapping

from ..config import DATA_DIR
from ..geo import to_ll, to_xy

DIR = os.path.join(DATA_DIR, "opendata")
os.makedirs(DIR, exist_ok=True)
OVERPASS = os.environ.get("PDT_OVERPASS_URL", "https://overpass-api.de/api/interpreter")
TERRARIUM = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
TZ = 15            # terrain zoom for sampling (~4.5 m/px at 20°N; source data 30 m)
LEVEL_M = 3.2
DEFAULT_H = 6.0
UA = {"User-Agent": "PushkaraluDigitalTwin-PoC/1.0 (GPMA EoI; open data)"}

BASEMAPS = [
    {"id": "none", "name": "Twin only (no basemap)", "licence": "—"},
    {"id": "carto-dark", "name": "CARTO Dark Matter (OSM) – default", "tiles": ["https://basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png"], "max": 20, "ext": "png",
     "attribution": "© OpenStreetMap contributors © CARTO", "licence": "ODbL data; CARTO free basemap terms (attribution)"},
    {"id": "osm", "name": "OpenStreetMap (standard)", "tiles": ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"], "max": 19, "ext": "png",
     "attribution": "© OpenStreetMap contributors", "licence": "ODbL – tile usage policy (light use; host own tiles for production)"},
    {"id": "carto-voyager", "name": "CARTO Voyager (OSM, colour)", "tiles": ["https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png"], "max": 20, "ext": "png",
     "attribution": "© OpenStreetMap contributors © CARTO", "licence": "ODbL data; CARTO free basemap terms (attribution)"},
    {"id": "carto", "name": "CARTO Positron (OSM, light)", "tiles": ["https://basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png"], "max": 20, "ext": "png",
     "attribution": "© OpenStreetMap contributors © CARTO", "licence": "ODbL data; CARTO free basemap terms (attribution)"},
    {"id": "osm-hot", "name": "OSM Humanitarian (HOT)", "tiles": ["https://a.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png"], "max": 19, "ext": "png",
     "attribution": "© OpenStreetMap contributors, tiles HOT / OSM France", "licence": "ODbL; OSM France tile policy"},
    {"id": "topo", "name": "OpenTopoMap (contours)", "tiles": ["https://tile.opentopomap.org/{z}/{x}/{y}.png"], "max": 17, "ext": "png",
     "attribution": "© OpenStreetMap contributors, SRTM | © OpenTopoMap (CC-BY-SA)", "licence": "CC BY-SA"},
    {"id": "esri-imagery", "name": "Esri World Imagery (satellite, free display)", "max": 19, "ext": "jpg",
     "tiles": ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"],
     "attribution": "Imagery © Esri, Maxar, Earthstar Geographics", "licence": "Free display with attribution under Esri terms; not open data (no analysis / export)"},
    {"id": "s2", "name": "Sentinel-2 cloudless 2020 (EOX, 10 m)", "max": 15, "ext": "jpg",
     "tiles": ["https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/g/{z}/{y}/{x}.jpg"],
     "attribution": "Sentinel-2 cloudless – s2maps.eu by EOX (Copernicus Sentinel data 2020)", "licence": "CC BY-NC-SA 4.0 (non-commercial; fine for PoC)"},
]
OVERLAYS = [   # transparent label tiles drawn ABOVE the twin layers
    {"id": "labels-dark", "name": "Street & place names (CARTO, for dark maps)", "tiles": ["https://basemaps.cartocdn.com/dark_only_labels/{z}/{x}/{y}.png"],
     "max": 20, "ext": "png", "attribution": "© OpenStreetMap contributors © CARTO", "licence": "ODbL data; CARTO terms"},
    {"id": "labels-light", "name": "Street & place names (CARTO, for light / satellite maps)", "tiles": ["https://basemaps.cartocdn.com/light_only_labels/{z}/{x}/{y}.png"],
     "max": 20, "ext": "png", "attribution": "© OpenStreetMap contributors © CARTO", "licence": "ODbL data; CARTO terms"},
]
TERRAIN = {"id": "aws-terrarium", "name": "AWS Terrain Tiles (SRTM 30 m over India)", "tiles": [TERRARIUM], "encoding": "terrarium",
           "max": 15, "attribution": "Terrain: Mapzen / AWS Open Data (SRTM, NASA)", "licence": "Open data, attribution"}
BUILDING_SOURCES = [
    {"id": "osm", "name": "OpenStreetMap buildings (Overpass)", "licence": "ODbL", "how": "Fetch button (internet)"},
    {"id": "google", "name": "Google Open Buildings v3 (CSV, WKT geometry)", "licence": "CC BY 4.0 / ODbL",
     "how": "Download the S2 cell CSV(s) for Rajamahendravaram from sites.research.google/open-buildings and import"},
    {"id": "microsoft", "name": "Microsoft Global ML Building Footprints (GeoJSONL)", "licence": "ODbL",
     "how": "Download the India quadkey file(s) from github.com/microsoft/GlobalMLBuildingFootprints and import"},
    {"id": "overture", "name": "Overture Maps buildings (GeoJSON export, has heights)", "licence": "ODbL / CDLA",
     "how": "Export the AOI with the overturemaps CLI (overturemaps download --bbox=… -f geojson --type=building) and import"},
]
NOT_OPEN = ["Google Photorealistic 3D Tiles and Google basemaps are not open data: they need a Google Maps Platform key, "
            "may only be displayed (no caching, no analysis, no export) and need CesiumJS / deck.gl. They can be added as a "
            "display-only layer if GPMA holds a licence; analysis stays on open / department data.",
            "Bing / Esri imagery: licensed services, display only."]


TILE_TIMEOUT = float(os.environ.get("PDT_TILE_TIMEOUT", "8"))


def tile(source, z, x, y):
    """Server-side tile cache: the browser only talks to the portal. Uses HTTPS_PROXY, works offline once cached.
    Returns (bytes, media_type) or None. Only the listed open sources are served (not an open proxy)."""
    if source == "terrain":
        url, ext, mt = TERRARIUM, "png", "image/png"
    else:
        bm = next((b for b in BASEMAPS + OVERLAYS if b["id"] == source and b.get("tiles")), None)
        if not bm or z > bm.get("max", 19):
            return None
        url, ext = bm["tiles"][0], bm.get("ext", "png")
        mt = "image/jpeg" if ext in ("jpg", "jpeg") else "image/png"
    p = os.path.join(DIR, "tiles", source, str(z), str(x), f"{y}.{ext}")
    if os.path.exists(p):
        with open(p, "rb") as f:
            return f.read(), mt
    if _down.get(source, 0) > time.time():               # recently unreachable – fail fast, don't stall the map
        return None
    try:
        with httpx.Client(timeout=TILE_TIMEOUT, headers=UA, follow_redirects=True) as c:
            r = c.get(url.format(z=z, x=x, y=y))
        if r.status_code != 200:
            return None
    except httpx.HTTPError:
        _down[source] = time.time() + 60
        return None
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(r.content)
    return r.content, mt


_down = {}


def _client():
    return httpx.Client(timeout=40, headers=UA, follow_redirects=True)   # trust_env → HTTPS_PROXY honoured


def _aoi_bbox_ll(world, aoi, pad=350):
    geoms = [g for zid, g in world.zone_geom.items() if world.d["zones"][zid]["aoi"] == aoi]
    minx, miny, maxx, maxy = shapely.union_all(geoms).buffer(pad).bounds
    lo0, la0 = to_ll(minx, miny)
    lo1, la1 = to_ll(maxx, maxy)
    return min(lo0, lo1), min(la0, la1), max(lo0, lo1), max(la0, la1)


# ----------------------------------------------------------------------------------------------- terrain
def _tile_xy(lon, lat, z):
    n = 2 ** z
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def _tile_path(z, x, y):
    return os.path.join(DIR, "terrain", f"{z}_{x}_{y}.png")


def fetch_terrain(world, aoi):
    lo0, la0, lo1, la1 = _aoi_bbox_ll(world, aoi, pad=700)
    x0, y1 = _tile_xy(lo0, la0, TZ)
    x1, y0 = _tile_xy(lo1, la1, TZ)
    tiles = [(int(x), int(y)) for x in range(int(x0), int(x1) + 1) for y in range(int(y0), int(y1) + 1)]
    os.makedirs(os.path.join(DIR, "terrain"), exist_ok=True)
    got = 0
    with _client() as c:
        for x, y in tiles:
            p = _tile_path(TZ, x, y)
            if os.path.exists(p):
                continue
            r = c.get(TERRARIUM.format(z=TZ, x=x, y=y))
            r.raise_for_status()
            with open(p, "wb") as f:
                f.write(r.content)
            got += 1
    _cache.clear()
    meta = _meta()
    meta.setdefault("terrain", {})[aoi] = {"source": TERRAIN["name"], "tiles": len(tiles), "zoom": TZ, "fetched": time.strftime("%Y-%m-%d %H:%M")}
    _save_meta(meta)
    z = elevation_xy(*np.meshgrid(np.linspace(*_xy_range(world, aoi)[0], 30), np.linspace(*_xy_range(world, aoi)[1], 30)))
    return {"aoi": aoi, "tiles": len(tiles), "downloaded": got, "min_m": round(float(np.nanmin(z)), 1), "max_m": round(float(np.nanmax(z)), 1)}


def _xy_range(world, aoi):
    geoms = [g for zid, g in world.zone_geom.items() if world.d["zones"][zid]["aoi"] == aoi]
    minx, miny, maxx, maxy = shapely.union_all(geoms).buffer(500).bounds
    return (minx, maxx), (miny, maxy)


_cache = {}


def _tile_array(x, y):
    k = (x, y)
    if k not in _cache:
        p = _tile_path(TZ, x, y)
        if not os.path.exists(p):
            _cache[k] = None
        else:
            from PIL import Image                      # Pillow ships with ReportLab
            a = np.asarray(Image.open(p).convert("RGB"), dtype=np.float64)
            _cache[k] = a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
    return _cache[k]


def elevation_ll(lon, lat):
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    n = 2 ** TZ
    fx = (lon + 180) / 360 * n
    fy = (1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * n
    out = np.full(lon.shape, np.nan)
    tx, ty = np.floor(fx).astype(int), np.floor(fy).astype(int)
    for x, y in set(zip(tx.ravel().tolist(), ty.ravel().tolist())):
        arr = _tile_array(x, y)
        if arr is None:
            continue
        m = (tx == x) & (ty == y)
        px = np.clip((fx[m] - x) * 256 - 0.5, 0, 254.999)
        py = np.clip((fy[m] - y) * 256 - 0.5, 0, 254.999)
        i, j = py.astype(int), px.astype(int)
        di, dj = py - i, px - j
        out[m] = (arr[i, j] * (1 - di) * (1 - dj) + arr[i, j + 1] * (1 - di) * dj + arr[i + 1, j] * di * (1 - dj) + arr[i + 1, j + 1] * di * dj)
    return out


def elevation_xy(x, y):
    lon, lat = to_ll(np.asarray(x, float).ravel(), np.asarray(y, float).ravel())
    return elevation_ll(lon, lat).reshape(np.shape(x))


def terrain_ready(world, aoi):
    return aoi in _meta().get("terrain", {})


# ----------------------------------------------------------------------------------------------- buildings
def _height(props):
    for k in ("height", "height_m", "building_height", "Height", "HEIGHT"):
        v = props.get(k)
        try:
            v = float(str(v).replace("m", "").strip())
            if v > 0:
                return round(v, 1), "source"
        except (TypeError, ValueError):
            pass
    for k in ("building:levels", "levels", "num_floors", "floors"):
        try:
            v = float(props.get(k))
            if v > 0:
                return round(v * LEVEL_M, 1), "levels"
        except (TypeError, ValueError):
            pass
    return None, None


def _finish(feats, source, aoi, world):
    """Clip to the AOI box, estimate missing heights, store."""
    lo0, la0, lo1, la1 = _aoi_bbox_ll(world, aoi)
    clip = box(lo0, la0, lo1, la1)
    out = []
    for geom, props in feats:
        if geom is None or geom.is_empty or not geom.intersects(clip):
            continue
        if geom.geom_type not in ("Polygon", "MultiPolygon"):
            continue
        h, how = _height(props)
        if h is None:
            x, y = to_xy(*geom.centroid.coords[0])
            area = abs(shapely.transform(geom, lambda c: np.column_stack(to_xy(c[:, 0], c[:, 1]))).area)
            h, how = (DEFAULT_H if area < 150 else 9.0 if area < 600 else 12.0), "estimated"
        out.append({"type": "Feature", "geometry": mapping(geom),
                    "properties": {"height_m": h, "height_src": how, "source": source,
                                   "name": props.get("name") or "", "use": props.get("building") or props.get("class") or ""}})
    fc = {"type": "FeatureCollection", "features": out}
    with open(os.path.join(DIR, f"buildings_{aoi}.geojson"), "w", encoding="utf-8") as f:
        json.dump(fc, f)
    meta = _meta()
    meta.setdefault("buildings", {})[aoi] = {"source": source, "count": len(out), "with_height": sum(1 for f in out if f["properties"]["height_src"] != "estimated"),
                                             "loaded": time.strftime("%Y-%m-%d %H:%M")}
    _save_meta(meta)
    return meta["buildings"][aoi]


def fetch_osm_buildings(world, aoi):
    lo0, la0, lo1, la1 = _aoi_bbox_ll(world, aoi)
    q = f'[out:json][timeout:60];(way["building"]({la0},{lo0},{la1},{lo1});relation["building"]({la0},{lo0},{la1},{lo1}););out geom;'
    with _client() as c:
        r = c.post(OVERPASS, data={"data": q})
        r.raise_for_status()
        data = r.json()
    return _finish(list(parse_overpass(data)), "OpenStreetMap (Overpass)", aoi, world)


def parse_overpass(data):
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        if el["type"] == "way" and el.get("geometry"):
            ring = [(p["lon"], p["lat"]) for p in el["geometry"]]
            if len(ring) >= 4:
                yield shapely.Polygon(ring).buffer(0), tags
        elif el["type"] == "relation":
            outers = [[(p["lon"], p["lat"]) for p in m.get("geometry", [])] for m in el.get("members", []) if m.get("role") == "outer"]
            polys = [shapely.Polygon(r).buffer(0) for r in outers if len(r) >= 4]
            if polys:
                yield shapely.union_all(polys), tags


def import_buildings(world, aoi, filename, raw: bytes):
    """GeoJSON / GeoJSONL (Microsoft, Overture) or CSV with a WKT 'geometry' column (Google Open Buildings)."""
    name = filename.lower()
    text = raw.decode("utf-8-sig", errors="replace")
    feats = []
    if name.endswith(".csv"):
        for row in csv.DictReader(io.StringIO(text)):
            g = row.get("geometry") or row.get("WKT") or row.get("wkt")
            if g:
                try:
                    if float(row.get("confidence", 1)) < 0.7:          # Google: keep the confident footprints
                        continue
                except ValueError:
                    pass
                feats.append((wkt.loads(g), row))
        src = "Google Open Buildings (import)"
    else:
        s = text.strip()
        if s.startswith("{") and '"FeatureCollection"' in s[:400]:
            items = json.loads(s)["features"]
        else:
            items = [json.loads(line) for line in s.splitlines() if line.strip()]
        for it in items:
            props = it.get("properties") or {}
            if isinstance(props.get("height"), (int, float)) and props["height"] < 0:   # Microsoft: -1 = unknown
                props.pop("height")
            feats.append((shape(it["geometry"]) if it.get("geometry") else None, props))
        src = "Microsoft ML footprints (import)" if name.endswith((".geojsonl", ".jsonl")) else "Overture / GeoJSON (import)"
    return _finish(feats, src, aoi, world)


def buildings(aoi):
    p = os.path.join(DIR, f"buildings_{aoi}.geojson")
    if not os.path.exists(p):
        return {"type": "FeatureCollection", "features": []}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def clear(kind, aoi):
    meta = _meta()
    if kind == "buildings":
        p = os.path.join(DIR, f"buildings_{aoi}.geojson")
        if os.path.exists(p):
            os.remove(p)
    meta.get(kind, {}).pop(aoi, None)
    _save_meta(meta)


# ----------------------------------------------------------------------------------------------- catalogue
def _meta():
    p = os.path.join(DIR, "meta.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_meta(m):
    with open(os.path.join(DIR, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(m, f, indent=1)


def catalogue():
    m = _meta()
    local = lambda sid: [f"/api/tiles/{sid}/{{z}}/{{x}}/{{y}}"]
    bms = [dict(b, tiles=local(b["id"]), upstream=b["tiles"][0]) if b.get("tiles") else b for b in BASEMAPS]
    ovs = [dict(b, tiles=local(b["id"]), upstream=b["tiles"][0]) for b in OVERLAYS]
    return {"basemaps": bms, "overlays": ovs, "terrain": dict(TERRAIN, tiles=local("terrain"), upstream=TERRARIUM), "building_sources": BUILDING_SOURCES, "not_open": NOT_OPEN,
            "loaded": {"buildings": m.get("buildings", {}), "terrain": m.get("terrain", {})},
            "alignment_note": "The twin's base is real open data (OSM river, roads, footpaths and building footprints via Overture). "
                              "Zones, gates, cameras and steps are drawn indicatively on the real banks until GPMA shares the Mela "
                              "sector plan and camera register; all live feeds remain simulated (SIM)."}
