"""Open map data: base-map catalogue, cached tiles, open 3D buildings and open terrain (same services as the Nashik twin).

* Base maps are open tile services (OSM, CARTO, OpenTopoMap, Esri imagery for display, Sentinel-2 cloudless). The portal
  serves them through its own cache (``/api/tiles/<id>/z/x/y``), so they work behind company proxies and offline once
  viewed; when the server cannot reach a provider the browser loads the tiles directly.
* Terrain: AWS Terrain Tiles (terrarium PNG, SRTM 30 m over India) for the 3D view and hillshade.
* Buildings: OpenStreetMap via Overpass (heights from height / building:levels), or an imported Google Open Buildings
  CSV, Microsoft ML footprints (GeoJSONL) or Overture export (GeoJSON). Heights missing in the source are estimated.

Everything fetched is cached under ``<derived>/opendata``. HTTPS_PROXY / HTTP_PROXY of the machine is used.
"""
from __future__ import annotations

import csv
import io
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

import shapely
from shapely import wkt
from shapely.geometry import box, mapping, shape

from ..config import get_settings

OVERPASS = os.environ.get("PK_OVERPASS_URL", "https://overpass-api.de/api/interpreter")
TERRARIUM = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
LEVEL_M = 3.2
DEFAULT_H = 6.0
UA = {"User-Agent": "PushkaraluDigitalTwin/1.0 (open data)"}
TILE_TIMEOUT = float(os.environ.get("PK_TILE_TIMEOUT", "8"))

BASEMAPS = [
    {"id": "none", "name": "Twin only (no base map)", "licence": "-"},
    {"id": "esri-imagery", "name": "Esri World Imagery (satellite, display only)", "max": 19, "ext": "jpg",
     "tiles": ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"],
     "attribution": "Imagery © Esri, Maxar, Earthstar Geographics", "licence": "Free display with attribution under Esri terms; not open data"},
    {"id": "osm", "name": "OpenStreetMap (standard)", "tiles": ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"], "max": 19, "ext": "png",
     "attribution": "© OpenStreetMap contributors", "licence": "ODbL - tile usage policy (light use; host own tiles for production)"},
    {"id": "carto", "name": "CARTO Positron (OSM, light)", "tiles": ["https://basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png"], "max": 20, "ext": "png",
     "attribution": "© OpenStreetMap contributors © CARTO", "licence": "ODbL data; CARTO basemap terms"},
    {"id": "carto-dark", "name": "CARTO Dark Matter (OSM, dark)", "tiles": ["https://basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png"], "max": 20, "ext": "png",
     "attribution": "© OpenStreetMap contributors © CARTO", "licence": "ODbL data; CARTO basemap terms"},
    {"id": "carto-voyager", "name": "CARTO Voyager (OSM, colour)", "tiles": ["https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png"], "max": 20, "ext": "png",
     "attribution": "© OpenStreetMap contributors © CARTO", "licence": "ODbL data; CARTO basemap terms"},
    {"id": "osm-hot", "name": "OSM Humanitarian (HOT)", "tiles": ["https://a.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png"], "max": 19, "ext": "png",
     "attribution": "© OpenStreetMap contributors, tiles HOT / OSM France", "licence": "ODbL; OSM France tile policy"},
    {"id": "topo", "name": "OpenTopoMap (contours)", "tiles": ["https://tile.opentopomap.org/{z}/{x}/{y}.png"], "max": 17, "ext": "png",
     "attribution": "© OpenStreetMap contributors, SRTM | © OpenTopoMap (CC-BY-SA)", "licence": "CC BY-SA"},
    {"id": "s2", "name": "Sentinel-2 cloudless 2020 (EOX, 10 m)", "max": 15, "ext": "jpg",
     "tiles": ["https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/g/{z}/{y}/{x}.jpg"],
     "attribution": "Sentinel-2 cloudless - s2maps.eu by EOX (Copernicus Sentinel data 2020)", "licence": "CC BY-NC-SA 4.0"},
]
OVERLAYS = [
    {"id": "labels-dark", "name": "Street & place names (for dark maps)", "tiles": ["https://basemaps.cartocdn.com/dark_only_labels/{z}/{x}/{y}.png"],
     "max": 20, "ext": "png", "attribution": "© OpenStreetMap contributors © CARTO", "licence": "ODbL data; CARTO terms"},
    {"id": "labels-light", "name": "Street & place names (for light / satellite maps)", "tiles": ["https://basemaps.cartocdn.com/light_only_labels/{z}/{x}/{y}.png"],
     "max": 20, "ext": "png", "attribution": "© OpenStreetMap contributors © CARTO", "licence": "ODbL data; CARTO terms"},
]
TERRAIN = {"id": "aws-terrarium", "name": "AWS Terrain Tiles (SRTM 30 m over India)", "encoding": "terrarium", "max": 15,
           "attribution": "Terrain: Mapzen / AWS Open Data (SRTM, NASA)", "licence": "Open data, attribution"}
BUILDING_SOURCES = [
    {"id": "osm", "name": "OpenStreetMap buildings (Overpass)", "licence": "ODbL", "how": "Fetch button (internet)"},
    {"id": "google", "name": "Google Open Buildings v3 (CSV, WKT geometry)", "licence": "CC BY 4.0 / ODbL",
     "how": "Download the S2 cell CSV for Rajamahendravaram from sites.research.google/open-buildings and import"},
    {"id": "microsoft", "name": "Microsoft Global ML Building Footprints (GeoJSONL)", "licence": "ODbL",
     "how": "Download the India quadkey file from github.com/microsoft/GlobalMLBuildingFootprints and import"},
    {"id": "overture", "name": "Overture Maps buildings (GeoJSON export, has heights)", "licence": "ODbL / CDLA",
     "how": "overturemaps download --bbox=<west,south,east,north> -f geojson --type=building, then import"},
]
NOT_OPEN = ["Google Photorealistic 3D Tiles and Google base maps are not open data: they need a Google Maps Platform key "
            "and may only be displayed (no caching, analysis or export). They can be added as a display-only layer under a licence.",
            "Bing / Esri imagery: licensed services, display only."]


def _dir() -> Path:
    d = Path(get_settings().derived_dir) / "opendata"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _get(url: str, timeout: float, data: bytes | None = None) -> bytes:
    req = urllib.request.Request(url, data=data, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - fixed list of open providers
        if r.status != 200:
            raise OSError(f"HTTP {r.status}")
        return r.read()


_down: dict[str, float] = {}


def tile(source: str, z: int, x: int, y: int):
    """(bytes, media type) of a cached open tile, or None. Only the listed sources are served (not an open proxy)."""
    if source == "terrain":
        url, ext, mt, mx = TERRARIUM, "png", "image/png", 15
    else:
        bm = next((b for b in BASEMAPS + OVERLAYS if b["id"] == source and b.get("tiles")), None)
        if not bm:
            return None
        url, ext, mx = bm["tiles"][0], bm.get("ext", "png"), bm.get("max", 19)
        mt = "image/jpeg" if ext in ("jpg", "jpeg") else "image/png"
    if not (0 <= z <= mx and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        return None
    p = _dir() / "tiles" / source / str(z) / str(x) / f"{y}.{ext}"
    if p.exists():
        return p.read_bytes(), mt
    if _down.get(source, 0) > time.time():
        return None
    try:
        body = _get(url.format(z=z, x=x, y=y), TILE_TIMEOUT)
    except Exception:  # noqa: BLE001 - offline / proxy: the browser falls back to the provider
        _down[source] = time.time() + 60
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)
    return body, mt


# ------------------------------------------------------------------------------------------------ buildings
def _height(props: dict):
    for k in ("height", "height_m", "building_height", "Height", "HEIGHT"):
        try:
            v = float(str(props.get(k)).replace("m", "").strip())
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


def _area_m2(g) -> float:
    lat = g.centroid.y
    import math
    k = 111320.0 * 111320.0 * math.cos(math.radians(lat))
    return abs(g.area) * k


def _finish(feats, source: str, site_id: int, bbox) -> dict:
    clip = box(*bbox)
    out = []
    for geom, props in feats:
        if geom is None or geom.is_empty or geom.geom_type not in ("Polygon", "MultiPolygon") or not geom.intersects(clip):
            continue
        h, how = _height(props)
        if h is None:
            a = _area_m2(geom)
            h, how = (DEFAULT_H if a < 150 else 9.0 if a < 600 else 12.0), "estimated"
        out.append({"type": "Feature", "geometry": mapping(geom),
                    "properties": {"height_m": h, "height_src": how, "source": source, "name": props.get("name") or "",
                                   "use": props.get("building") or props.get("class") or ""}})
    (_dir() / f"buildings_{site_id}.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": out}), encoding="utf-8")
    meta = _meta()
    meta.setdefault("buildings", {})[str(site_id)] = {"source": source, "count": len(out),
                                                      "with_height": sum(1 for f in out if f["properties"]["height_src"] != "estimated"),
                                                      "loaded": time.strftime("%Y-%m-%d %H:%M")}
    _save_meta(meta)
    return meta["buildings"][str(site_id)]


def parse_overpass(data: dict):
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


def fetch_osm_buildings(site_id: int, bbox) -> dict:
    w, s, e, n = bbox
    q = f'[out:json][timeout:90];(way["building"]({s},{w},{n},{e});relation["building"]({s},{w},{n},{e}););out geom;'
    raw = _get(OVERPASS, 120, urllib.parse.urlencode({"data": q}).encode())
    return _finish(list(parse_overpass(json.loads(raw))), "OpenStreetMap (Overpass)", site_id, bbox)


def import_buildings(site_id: int, bbox, filename: str, raw: bytes) -> dict:
    """GeoJSON / GeoJSONL (Microsoft, Overture) or CSV with a WKT geometry column (Google Open Buildings)."""
    name = filename.lower()
    text = raw.decode("utf-8-sig", errors="replace")
    feats = []
    if name.endswith(".csv"):
        for row in csv.DictReader(io.StringIO(text)):
            g = row.get("geometry") or row.get("WKT") or row.get("wkt")
            if not g:
                continue
            try:
                if float(row.get("confidence", 1)) < 0.7:
                    continue
            except ValueError:
                pass
            feats.append((wkt.loads(g), row))
        src = "Google Open Buildings (import)"
    else:
        s = text.strip()
        items = json.loads(s)["features"] if s.startswith("{") and '"FeatureCollection"' in s[:400] else [json.loads(x) for x in s.splitlines() if x.strip()]
        for it in items:
            props = it.get("properties") or {}
            if isinstance(props.get("height"), (int, float)) and props["height"] < 0:
                props.pop("height")
            feats.append((shape(it["geometry"]) if it.get("geometry") else None, props))
        src = "Microsoft ML footprints (import)" if name.endswith((".geojsonl", ".jsonl")) else "Overture / GeoJSON (import)"
    return _finish(feats, src, site_id, bbox)


def buildings(site_id: int) -> dict:
    p = _dir() / f"buildings_{site_id}.geojson"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"type": "FeatureCollection", "features": []}


def fetch_terrain(site_id: int, bbox, z: int = 14) -> dict:
    """Download (cache) the terrain tiles over the site, so the 3D view also works offline."""
    import math

    def txy(lon, lat):
        n = 2 ** z
        return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)

    x0, y1 = txy(bbox[0], bbox[1])
    x1, y0 = txy(bbox[2], bbox[3])
    tiles = [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)][:400]
    got = 0
    for x, y in tiles:
        if tile("terrain", z, x, y) is None:
            raise OSError("terrain tiles not reachable")
        got += 1
    meta = _meta()
    meta.setdefault("terrain", {})[str(site_id)] = {"source": TERRAIN["name"], "tiles": got, "zoom": z, "fetched": time.strftime("%Y-%m-%d %H:%M")}
    _save_meta(meta)
    return meta["terrain"][str(site_id)]


def clear(kind: str, site_id: int) -> None:
    meta = _meta()
    if kind == "buildings":
        (_dir() / f"buildings_{site_id}.geojson").unlink(missing_ok=True)
    if kind == "labels":
        (_dir() / f"labels_{site_id}.json").unlink(missing_ok=True)
    meta.get(kind, {}).pop(str(site_id), None)
    _save_meta(meta)


def _meta() -> dict:
    p = _dir() / "meta.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_meta(m: dict) -> None:
    (_dir() / "meta.json").write_text(json.dumps(m, indent=1), encoding="utf-8")


def catalogue() -> dict:
    m = _meta()
    local = lambda sid: [f"/api/tiles/{sid}/{{z}}/{{x}}/{{y}}"]  # noqa: E731
    bms = [dict(b, tiles=local(b["id"]), upstream=b["tiles"][0]) if b.get("tiles") else b for b in BASEMAPS]
    ovs = [dict(b, tiles=local(b["id"]), upstream=b["tiles"][0]) for b in OVERLAYS]
    return {"basemaps": bms, "overlays": ovs, "terrain": dict(TERRAIN, tiles=local("terrain"), upstream=TERRARIUM),
            "building_sources": BUILDING_SOURCES, "not_open": NOT_OPEN,
            "loaded": {"buildings": m.get("buildings", {}), "terrain": m.get("terrain", {}), "labels": m.get("labels", {})},
            "alignment_note": "The base is real open data (OSM river and roads, open building footprints) and the department's "
                              "APSAC boundary. Ghats, holding areas, gates and cameras are drawn indicatively on the real banks until "
                              "the department's layers are placed in the data folder; live feeds stay simulated (SIM) unless connected."}


# ------------------------------------------------------------------------------------------------ place names
NAME_KIND = {"place": "place", "highway": "road", "waterway": "water", "natural": "water", "amenity": "place",
             "tourism": "landmark", "historic": "landmark", "railway": "transport", "public_transport": "transport"}


def fetch_osm_names(site_id: int, bbox) -> dict:
    """Real place, road, water and landmark names from OpenStreetMap, kept for offline use."""
    w, s, e, n = bbox
    bb = f"({s},{w},{n},{e})"
    q = (f'[out:json][timeout:90];(node["place"]["name"]{bb};way["highway"~"primary|secondary|tertiary|trunk|residential"]["name"]{bb};'
         f'way["waterway"]["name"]{bb};nwr["amenity"~"place_of_worship|hospital|bus_station|police|fire_station"]["name"]{bb};'
         f'nwr["tourism"]["name"]{bb};nwr["historic"]["name"]{bb};nwr["railway"="station"]["name"]{bb};nwr["man_made"="ghat"]["name"]{bb};'
         f'nwr["leisure"="park"]["name"]{bb};);out center tags;')
    data = json.loads(_get(OVERPASS, 120, urllib.parse.urlencode({"data": q}).encode()))
    out, seen = [], set()
    for el in data.get("elements", []):
        t = el.get("tags", {})
        name = t.get("name:en") or t.get("name")
        c = el.get("center") or ({"lon": el.get("lon"), "lat": el.get("lat")} if "lon" in el else None)
        if not name or not c or name in seen:
            continue
        seen.add(name)
        kind = next((NAME_KIND[k] for k in NAME_KIND if k in t), "place")
        if t.get("amenity") == "place_of_worship" or t.get("man_made") == "ghat":
            kind = "landmark"
        rank = 1 if kind in ("water", "landmark") or t.get("place") in ("city", "town", "suburb") else 2 if kind in ("road", "transport") else 3
        out.append({"name": name, "kind": kind, "rank": rank, "lon": round(c["lon"], 6), "lat": round(c["lat"], 6), "source": "OSM"})
    (_dir() / f"labels_{site_id}.json").write_text(json.dumps(out), encoding="utf-8")
    meta = _meta()
    meta.setdefault("labels", {})[str(site_id)] = {"source": "OpenStreetMap (Overpass)", "count": len(out), "fetched": time.strftime("%Y-%m-%d %H:%M")}
    _save_meta(meta)
    return meta["labels"][str(site_id)]


def osm_names(site_id: int) -> list[dict]:
    p = _dir() / f"labels_{site_id}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
