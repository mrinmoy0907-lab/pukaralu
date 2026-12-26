"""Data inbox: fixed folders on the server where real data is dropped; the portal reads, converts and uses it.

    pushkaralu_data/
      map_layers/<purpose>/   KML, KMZ, Shapefile (.shp + .dbf + .shx + .prj), GeoJSON, GeoPackage – any coordinate system
      cameras/                Excel / CSV camera list: a name column + latitude / longitude (or one "lat, long" column)
      videos/                 CCTV clips. Camera = file name before the first "_<date>" (or the sub-folder name)
      va_counts/              CSV from the video-analytics vendor: camera, time, count (optional area_m2 / density)
      tables/                 any other Excel / CSV (rows with latitude / longitude also appear on the map)
      documents/              PDF, Word, images … listed for download

The folders are created on start-up with a README in each. Nothing is changed in the files themselves; converted copies
go to <data dir>/inbox_cache. A file that cannot be read is listed with a plain reason – it never stops the portal.
"""
import csv
import difflib
import gzip
import hashlib
import io
import json
import logging
import math
import os
import re
import sqlite3
import struct
import threading
import time
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime

from ..config import BASE_DIR, DATA_DIR, IST
from . import dem as _dem
from . import mesh as _mesh
from . import tiles3d as _tiles3d

log = logging.getLogger("pdt.inbox")

ROOT = os.environ.get("PDT_INBOX", os.path.join(os.path.dirname(BASE_DIR), "pushkaralu_data"))
# department data that ships with the portal (git-ignored, packed in the release zip): read on every start in addition
# to the data folder above; a file with the same name in the data folder replaces the built-in copy
BUILTIN = os.environ.get("PDT_INBOX_BUILTIN", os.path.join(BASE_DIR, "app", "data", "department"))
if BUILTIN.lower() in ("", "off", "none", "0"):
    BUILTIN = ""
BUILTIN_PREFIX = "built-in/"
CACHE = os.path.join(DATA_DIR, "inbox_cache")
CONVERTER = "3"            # bump to re-convert everything after a reader change
AUTO_VIDEO_FEEDS = int(os.environ.get("PDT_AUTO_VIDEO_FEEDS", "200"))  # recordings looped and analysed automatically (0 = off)
BIG = 40000                # features: above this the browser gets only what is in view

# ---------------------------------------------------------------------------------------------- folder layout
PURPOSES = {   # map_layers/<folder>: label, colour, what the twin uses it for
    "boundaries": ("Boundaries", "#e74c3c", "D-08", "Mela, city and sector boundaries (outline)"),
    "ghats_river": ("Ghats & river", "#00bcd4", "D-06", "Ghat outlines, steps and river edge"),
    "holding_areas": ("Holding areas", "#f39c12", "D-07", "Holding areas where pilgrims wait before the ghats"),
    "parking": ("Parking", "#8e44ad", "D-18", "Outer / inner parking lots"),
    "roads_routes": ("Roads & routes", "#e67e22", "D-04", "Roads, shuttle and pilgrim routes"),
    "utilities": ("Utilities", "#16a085", "D-12", "Water, sewer, drains, electric, toilets"),
    "flood": ("Flood lines", "#2e86de", "D-10", "Flood lines and flood-prone areas"),
    "buildings": ("Buildings", "#95a5a6", "D-03", "Building footprints"),
    "other": ("Other layers", "#7f8c8d", None, "Any other map layer"),
}
FOLDERS = {
    "map_layers": "Map layers. Put each file in the sub-folder for what it shows (boundaries, ghats_river, holding_areas, parking, "
                  "roads_routes, utilities, flood, buildings, other).\nAccepted: KML, KMZ, Shapefile (.shp with its .dbf, .shx and .prj), "
                  "GeoJSON, GeoPackage. Any coordinate system – the portal converts it.",
    "cameras": "Camera lists (Excel .xlsx / .xls or CSV). One row per camera with a name column and latitude / longitude columns "
               "(or one column like '17.0055, 81.7662'). Extra columns are kept and shown.",
    "videos": "CCTV video clips (MP4, AVI, MKV, MOV …). The camera is the part of the file name before '_<date>', e.g. "
              "'Towards Kovvur Naka_20240724-105947_20240724-110947.mp4', or the name of a sub-folder holding the clips. "
              "The portal finds the camera's location in the camera list and counts people in the video.",
    "va_counts": "People counts from the video-analytics system (CSV). Columns: camera, time, count. Optional: area_m2 (ground the "
                 "camera sees) or density. Camera = a name from the camera list or a twin camera id. The counts drive the crowd density.",
    "tables": "Any other Excel / CSV table. Shown as a table; rows with latitude / longitude also appear on the map.",
    "documents": "PDF, Word, images and other documents. Listed in the portal for download.",
    "terrain": "Elevation models and orthophotos: GeoTIFF (.tif) or any raster GDAL reads (.img, .asc, .vrt, .jp2). One band of "
               "heights = DEM / DTM / DSM – used as the 3D terrain under every map and chosen in the map's Layers panel (the global "
               "SRTM 30 m stays as the fallback). Three or four 8-bit bands = orthophoto, shown as an image layer. Any coordinate system.",
    "models_3d": "3D mesh models: glTF (.glb / .gltf) or OBJ (.obj with .mtl and textures). Position from '<model>.json' "
                 "(lon, lat, height_m, rotation_deg), a ContextCapture metadata.xml, or an OBJ exported in UTM coordinates.",
}
LAYER_EXT = (".kml", ".kmz", ".shp", ".geojson", ".json", ".gpkg")
TABLE_EXT = (".xlsx", ".xlsm", ".xls", ".csv")
VIDEO_EXT = (".mp4", ".avi", ".mkv", ".mov", ".m4v", ".mpg", ".mpeg", ".ts", ".wmv", ".flv", ".dav", ".webm", ".3gp")
SIDECARS = (".dbf", ".shx", ".prj", ".cpg", ".sbn", ".sbx", ".qix", ".xml", ".qmd", ".fix", ".aih", ".ain", ".atx", ".lock")
PALETTE = ["#e74c3c", "#2e86de", "#27ae60", "#f39c12", "#8e44ad", "#16a085", "#d35400", "#c0392b", "#2980b9", "#7f8c8d"]

_lock = threading.RLock()
state = {"status": "idle", "progress": "", "scanned_at": None, "items": [], "error": None, "version": 0}
WATCH_SECONDS = float(os.environ.get("PDT_INBOX_WATCH", "15"))   # how often the folders are checked for new / changed files
_pending = {"apply": False}
_layers = {}       # id -> meta
_tables = {}       # id -> meta
_videos = {}       # id -> meta
_cameras = []      # dept cameras (from camera lists)
_va = {}           # camera key -> [rows]
_mem = {}          # layer id -> (fc dict, bounds np array) small LRU


def ensure_folders():
    os.makedirs(CACHE, exist_ok=True)
    if not own_layout():
        return                    # a department folder used as it is: nothing is written into it
    for f, text in FOLDERS.items():
        p = os.path.join(ROOT, f)
        os.makedirs(p, exist_ok=True)
        rd = os.path.join(p, "README.txt")
        if not os.path.exists(rd):
            with open(rd, "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
    for k, (label, _c, _d, desc) in PURPOSES.items():
        p = os.path.join(ROOT, "map_layers", k)
        os.makedirs(p, exist_ok=True)
        rd = os.path.join(p, "README.txt")
        if not os.path.exists(rd):
            with open(rd, "w", encoding="utf-8") as fh:
                fh.write(f"{label}: {desc}.\n")


def _id(rel):
    return hashlib.sha1(rel.replace("\\", "/").lower().encode()).hexdigest()[:12]


def _sig(path, extra=()):
    parts = [CONVERTER]
    for p in (path, *extra):
        try:
            st = os.stat(p)
            parts.append(f"{st.st_mtime_ns}:{st.st_size}")
        except OSError:
            parts.append("-")
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:10]


def _nice(name):
    n = os.path.splitext(name)[0]
    n = re.sub(r"[_]+", " ", n).strip()
    return n[:1].upper() + n[1:] if n else name


# ---------------------------------------------------------------------------------------------- geometry helpers
def _r(c):
    if isinstance(c, (list, tuple)):
        return [_r(x) for x in c]
    return round(float(c), 6)


def _clean_props(d):
    out = {}
    for k, v in (d or {}).items():
        if k is None:
            continue
        k = str(k).strip()[:60]
        if not k:
            continue
        if isinstance(v, (bytes, bytearray)):
            continue
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            v = None
        elif isinstance(v, (datetime,)):
            v = v.isoformat(sep=" ")
        elif not isinstance(v, (int, float, bool, type(None))):
            v = str(v).strip()[:500]
        out[k] = v
    return out


def _transformer(crs_text=None, epsg=None, sample=None):
    """pyproj transformer to WGS84 lon/lat, or None when already lon/lat."""
    from pyproj import CRS, Transformer
    src = None
    try:
        if epsg:
            src = CRS.from_epsg(int(epsg))
        elif crs_text:
            src = CRS.from_user_input(crs_text)
    except Exception:
        src = None
    if src is None:
        if sample is not None and (abs(sample[0]) > 180 or abs(sample[1]) > 90):
            src = CRS.from_epsg(32644)          # no projection file: Rajamahendravaram is in UTM zone 44 N
        else:
            return None
    if src.is_geographic and src.to_epsg() in (4326, None) and "WGS" in (src.name or "").upper():
        return None
    return Transformer.from_crs(src, CRS.from_epsg(4326), always_xy=True)


def _reproject_geom(g, tr):
    def walk(c):
        if c and isinstance(c[0], (int, float)):
            x, y = tr.transform(c[0], c[1])
            return [x, y]
        return [walk(x) for x in c]
    if g["type"] == "GeometryCollection":
        return {"type": g["type"], "geometries": [_reproject_geom(x, tr) for x in g["geometries"]]}
    return {"type": g["type"], "coordinates": walk(g["coordinates"])}


def _first_xy(g):
    c = g.get("coordinates") if g else None
    while isinstance(c, (list, tuple)) and c and isinstance(c[0], (list, tuple)):
        c = c[0]
    if g and g.get("type") == "GeometryCollection" and g.get("geometries"):
        return _first_xy(g["geometries"][0])
    return c if c and len(c) >= 2 else None


def _gtype(features):
    kinds = set()
    for f in features[:5000]:
        t = (f.get("geometry") or {}).get("type", "")
        kinds.add("point" if "Point" in t else "line" if "Line" in t else "polygon" if "Polygon" in t else "mixed")
    return kinds.pop() if len(kinds) == 1 else "mixed"


# ---------------------------------------------------------------------------------------------- readers: map layers
def _strip(tag):
    return tag.rsplit("}", 1)[-1]


def _kml_color(c):
    c = (c or "").strip()
    if len(c) == 8:   # aabbggrr
        return f"#{c[6:8]}{c[4:6]}{c[2:4]}"
    return None


def _coords(text):
    pts = []
    for tok in (text or "").replace("\n", " ").split():
        p = tok.split(",")
        if len(p) >= 2:
            try:
                pts.append([float(p[0]), float(p[1])])
            except ValueError:
                pass
    return pts


def _kml_geom(el):
    t = _strip(el.tag)
    if t == "Point":
        c = _coords(_findtext(el, "coordinates"))
        return {"type": "Point", "coordinates": c[0]} if c else None
    if t == "LineString":
        c = _coords(_findtext(el, "coordinates"))
        return {"type": "LineString", "coordinates": c} if len(c) >= 2 else None
    if t == "LinearRing":
        c = _coords(_findtext(el, "coordinates"))
        return {"type": "Polygon", "coordinates": [c]} if len(c) >= 4 else None
    if t == "Polygon":
        rings = []
        for b in el:
            bt = _strip(b.tag)
            if bt in ("outerBoundaryIs", "innerBoundaryIs"):
                for lr in b.iter():
                    if _strip(lr.tag) == "coordinates":
                        c = _coords(lr.text)
                        if len(c) >= 4:
                            rings.append(c) if bt == "innerBoundaryIs" or not rings else rings.insert(0, c)
        return {"type": "Polygon", "coordinates": rings} if rings else None
    if t == "MultiGeometry":
        parts = [g for g in (_kml_geom(x) for x in el) if g]
        if not parts:
            return None
        ts = {p["type"] for p in parts}
        if ts == {"Point"}:
            return {"type": "MultiPoint", "coordinates": [p["coordinates"] for p in parts]}
        if ts == {"LineString"}:
            return {"type": "MultiLineString", "coordinates": [p["coordinates"] for p in parts]}
        if ts == {"Polygon"}:
            return {"type": "MultiPolygon", "coordinates": [p["coordinates"] for p in parts]}
        return {"type": "GeometryCollection", "geometries": parts}
    return None


def _findtext(el, name):
    for x in el.iter():
        if _strip(x.tag) == name:
            return x.text or ""
    return ""


def _html_text(s):
    s = re.sub(r"<br\s*/?>", "\n", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"[ \t]+", " ", s).strip()


def read_kml(data: bytes):
    root = ET.fromstring(data)
    styles, maps = {}, {}
    for el in root.iter():
        t = _strip(el.tag)
        if t == "Style" and el.get("id"):
            col = None
            for s in el:
                st = _strip(s.tag)
                if st in ("PolyStyle", "LineStyle", "IconStyle"):
                    col = col if (col and st != "PolyStyle") else _kml_color(_findtext(s, "color")) or col
            styles["#" + el.get("id")] = col
        elif t == "StyleMap" and el.get("id"):
            for pair in el:
                if _findtext(pair, "key") == "normal":
                    maps["#" + el.get("id")] = _findtext(pair, "styleUrl").strip()
    feats = []

    def walk(el, folder):
        for ch in el:
            t = _strip(ch.tag)
            if t in ("Folder", "Document"):
                nm = next((x.text for x in ch if _strip(x.tag) == "name"), None)
                walk(ch, (folder + " / " + nm.strip()) if (folder and nm) else (nm.strip() if nm else folder))
            elif t == "Placemark":
                geom, props = None, {}
                for x in ch:
                    xt = _strip(x.tag)
                    if xt == "name":
                        props["name"] = (x.text or "").strip()
                    elif xt == "description":
                        d = _html_text(x.text)
                        if d:
                            props["description"] = d[:500]
                    elif xt == "ExtendedData":
                        for dd in x.iter():
                            dt = _strip(dd.tag)
                            if dt == "Data" and dd.get("name"):
                                props[dd.get("name")] = _findtext(dd, "value").strip()
                            elif dt == "SimpleData" and dd.get("name"):
                                props[dd.get("name")] = (dd.text or "").strip()
                    elif xt == "styleUrl":
                        su = (x.text or "").strip()
                        col = styles.get(maps.get(su, su))
                        if col:
                            props["_c"] = col
                    elif geom is None:
                        geom = _kml_geom(x)
                if geom:
                    if folder:
                        props["folder"] = folder
                    feats.append({"type": "Feature", "geometry": geom, "properties": _clean_props(props) | ({"_c": props["_c"]} if "_c" in props else {})})
    walk(root, "")
    return feats, None


def read_kmz(path):
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".kml")]
        if not names:
            raise ValueError("The KMZ file has no map inside (no .kml)")
        names.sort(key=lambda n: (n.lower() != "doc.kml", n.count("/"), n))
        feats = []
        for n in names:
            f, _ = read_kml(z.read(n))
            feats += f
        return feats, None


def read_shp(path):
    import shapefile
    base = os.path.splitext(path)[0]
    sidecar = lambda e: next((base + x for x in (e, e.upper()) if os.path.exists(base + x)), None)
    if not sidecar(".dbf"):
        raise ValueError("The shapefile is incomplete: the .dbf file (attributes) with the same name is missing")
    if not sidecar(".shx"):
        raise ValueError("The shapefile is incomplete: the .shx file with the same name is missing")
    enc = "utf-8"
    if sidecar(".cpg"):
        enc = (open(sidecar(".cpg"), encoding="ascii", errors="ignore").read().strip() or "utf-8").lower()
        enc = {"ansi 1252": "cp1252", "1252": "cp1252"}.get(enc, enc)
    prj = open(sidecar(".prj"), encoding="utf-8", errors="ignore").read() if sidecar(".prj") else None
    try:
        r = shapefile.Reader(path, encoding=enc, encodingErrors="replace")
    except LookupError:
        r = shapefile.Reader(path, encoding="latin-1")
    fields = [f[0] for f in r.fields[1:]]
    feats, tr, checked = [], None, False
    for sr in r.iterShapeRecords():
        try:
            g = sr.shape.__geo_interface__
        except Exception:
            continue
        if not g or not g.get("coordinates") and g.get("type") != "GeometryCollection":
            continue
        if not checked:
            tr = _transformer(prj, sample=_first_xy(g))
            checked = True
        if tr:
            g = _reproject_geom(g, tr)
        feats.append({"type": "Feature", "geometry": g, "properties": _clean_props(dict(zip(fields, sr.record)))})
    note = None if prj else "No .prj file – assumed UTM zone 44 N" if tr else None
    return feats, note


def read_geojson(path):
    d = json.load(open(path, encoding="utf-8"))
    if d.get("type") == "Feature":
        d = {"type": "FeatureCollection", "features": [d]}
    if d.get("type") != "FeatureCollection":
        raise ValueError("The file is JSON but not a map layer (GeoJSON FeatureCollection)")
    feats = [f for f in d["features"] if f.get("geometry")]
    tr = None
    crs = (d.get("crs") or {}).get("properties", {}).get("name")
    if feats:
        tr = _transformer(crs, sample=_first_xy(feats[0]["geometry"])) if crs and "4326" not in crs and "CRS84" not in crs else \
            _transformer(None, sample=_first_xy(feats[0]["geometry"]))
    out = [{"type": "Feature", "geometry": _reproject_geom(f["geometry"], tr) if tr else f["geometry"],
            "properties": _clean_props(f.get("properties"))} for f in feats]
    return out, None


def _gpkg_wkb(blob):
    if blob[:2] != b"GP":
        return blob
    flags = blob[3]
    env = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}.get((flags >> 1) & 7, 0)
    return blob[8 + env:]


def read_gpkg(path):
    import shapely.wkb
    from shapely.geometry import mapping
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tabs = con.execute("select c.table_name, g.column_name, g.srs_id from gpkg_contents c join gpkg_geometry_columns g "
                           "on g.table_name = c.table_name where c.data_type = 'features'").fetchall()
        feats = []
        for tname, gcol, srs in tabs:
            defn = con.execute("select organization, organization_coordsys_id, definition from gpkg_spatial_ref_sys where srs_id=?", (srs,)).fetchone()
            cur = con.execute(f'select * from "{tname}"')
            cols = [c[0] for c in cur.description]
            gi = cols.index(gcol)
            tr, checked = None, False
            for row in cur:
                if row[gi] is None:
                    continue
                try:
                    g = mapping(shapely.wkb.loads(_gpkg_wkb(row[gi])))
                except Exception:
                    continue
                g = json.loads(json.dumps(g))
                if not checked:
                    epsg = defn[1] if defn and (defn[0] or "").upper() == "EPSG" else None
                    tr = _transformer(defn[2] if defn and not epsg else None, epsg=epsg, sample=_first_xy(g))
                    checked = True
                if tr:
                    g = _reproject_geom(g, tr)
                props = {c: v for c, v in zip(cols, row) if c != gcol}
                if len(tabs) > 1:
                    props["layer"] = tname
                feats.append({"type": "Feature", "geometry": g, "properties": _clean_props(props)})
        return feats, None
    finally:
        con.close()


# ---------------------------------------------------------------------------------------------- readers: tables
LAT_H = re.compile(r"^(lat|latitude|y|y[_ ]?coord|northing|lat\.?|अक्षांश)$", re.I)
LON_H = re.compile(r"^(lon|long|lng|longitude|x|x[_ ]?coord|easting|long\.?|रेखांश)$", re.I)
BOTH_H = re.compile(r"(lat.*long|long.*lat|co-?ordinate|gps|location|lat\s*/\s*lon|latlong|geo)", re.I)
NAME_H = re.compile(r"(camera|name|location|site|place|junction|chowk|spot|landmark|area|description|title)", re.I)
DMS = re.compile(r"(\d+(?:\.\d+)?)\s*[°º:\s]\s*(\d+(?:\.\d+)?)?\s*['′:\s]?\s*(\d+(?:\.\d+)?)?\s*[\"″]?\s*([NSEW])?", re.I)


def _num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        m = DMS.match(s)
        if m and m.group(2):
            d = float(m.group(1)) + float(m.group(2) or 0) / 60 + float(m.group(3) or 0) / 3600
            return -d if (m.group(4) or "").upper() in ("S", "W") else d
    return None


def _pair(v):
    s = str(v or "")
    nums = re.findall(r"-?\d+(?:\.\d+)?", s)
    if len(nums) == 2:
        a, b = float(nums[0]), float(nums[1])
    elif len(nums) >= 6 and "°" in s:      # DMS pair
        parts = re.split(r"[,;]|\s{2,}|(?<=[NSns])\s", s)
        vals = [_num(p) for p in parts if p.strip()]
        vals = [x for x in vals if x is not None]
        if len(vals) < 2:
            return None
        a, b = vals[0], vals[1]
    else:
        return None
    return _ll(a, b)


def _ll(a, b):
    """(lat, lon) or (lon, lat) → (lon, lat) when it looks like India; else as given if valid."""
    if a is None or b is None:
        return None
    if 6 <= a <= 38 and 66 <= b <= 98:
        return b, a
    if 6 <= b <= 38 and 66 <= a <= 98:
        return a, b
    if -90 <= a <= 90 and -180 <= b <= 180 and (a or b):
        return b, a
    return None


def _rows_xlsx(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            yield ws.title, [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()


def _rows_xls(path):
    try:
        import xlrd
    except ImportError:
        raise ValueError("Old Excel format (.xls): please save it as .xlsx and put it back")
    wb = xlrd.open_workbook(path)
    for sh in wb.sheets():
        yield sh.name, [sh.row_values(i) for i in range(sh.nrows)]


def _rows_csv(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    yield "Sheet1", [r for r in csv.reader(io.StringIO(text), dialect)]


def _sheet(rows):
    """Header row + records; picks the header as the row (in the first 15) with the most text cells."""
    rows = [r for r in rows if any(c not in (None, "") for c in r)]
    if not rows:
        return [], []
    best, bi = -1, 0
    for i, r in enumerate(rows[:15]):
        n = sum(1 for c in r if isinstance(c, str) and c.strip() and _num(c) is None)
        if n > best:
            best, bi = n, i
    head = []
    for j, c in enumerate(rows[bi]):
        h = str(c).strip() if c not in (None, "") else f"Column {j + 1}"
        while h in head:
            h += " (2)"
        head.append(h)
    recs = []
    for r in rows[bi + 1:]:
        d = {head[j]: (r[j] if j < len(r) else None) for j in range(len(head))}
        if any(v not in (None, "") for v in d.values()):
            recs.append(_clean_props(d))
    return head, recs


def _locate(head, recs):
    """Find coordinate and name columns. Returns (getter(rec) -> (lon, lat) | None, name column, how)."""
    norm = {h: re.sub(r"[^a-z/]", "", h.lower()) for h in head}
    lat = next((h for h in head if LAT_H.match(h.strip()) or norm[h] in ("lat", "latitude", "latitudes")), None) or \
        next((h for h in head if "latitude" in norm[h] or norm[h].startswith("lat")), None)
    lon = next((h for h in head if LON_H.match(h.strip()) or norm[h] in ("lon", "long", "lng", "longitude", "longitudes")), None) or \
        next((h for h in head if "longitude" in norm[h] or norm[h].startswith(("long", "lon", "lng"))), None)
    get = None
    how = None
    if lat and lon and lat != lon:
        get = lambda r: _ll(_num(r.get(lat)), _num(r.get(lon)))
        how = f"{lat} / {lon}"
    else:
        both = next((h for h in head if BOTH_H.search(h) and sum(1 for r in recs[:50] if _pair(r.get(h))) >= max(1, len(recs[:50]) // 3)), None)
        if both is None:   # any column whose values look like "20.0, 73.7"
            both = next((h for h in head if recs and sum(1 for r in recs[:50] if _pair(r.get(h))) >= max(1, len(recs[:50]) // 2)), None)
        if both:
            get = lambda r: _pair(r.get(both))
            how = both
    name = next((h for h in head if NAME_H.search(h) and h not in (lat, lon) and not re.search(r"(id|no|number|sr|s\.n)$", h.lower().strip(". "))), None) or \
        next((h for h in head if h not in (lat, lon) and recs and isinstance(recs[0].get(h), str) and _num(recs[0].get(h)) is None), None)
    return get, name, how


def read_table(path):
    ext = os.path.splitext(path)[1].lower()
    reader = _rows_csv if ext == ".csv" else _rows_xls if ext == ".xls" else _rows_xlsx
    sheets = []
    for title, rows in reader(path):
        head, recs = _sheet(rows)
        if not head:
            continue
        get, name, how = _locate(head, recs)
        pts = []
        if get:
            for i, r in enumerate(recs):
                ll = get(r)
                if ll:
                    props = dict(r)
                    props["name"] = str(r.get(name) or f"Row {i + 1}") if name else f"Row {i + 1}"
                    props["_row"] = i
                    pts.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": _r(ll)}, "properties": props})
        sheets.append({"sheet": title, "columns": head, "rows": recs, "points": pts, "name_col": name, "coord_cols": how})
    return sheets


# ---------------------------------------------------------------------------------------------- cache
def _cache_path(kind, iid, sig):
    return os.path.join(CACHE, kind, f"{iid}-{sig}.json.gz")


def _write(kind, iid, sig, obj):
    d = os.path.join(CACHE, kind)
    os.makedirs(d, exist_ok=True)
    for old in os.listdir(d):
        if old.startswith(iid + "-"):
            try:
                os.remove(os.path.join(d, old))
            except OSError:
                pass
    p = _cache_path(kind, iid, sig)
    with gzip.open(p + ".tmp", "wt", encoding="utf-8") as f:
        json.dump(obj, f, separators=(",", ":"), default=str)
    os.replace(p + ".tmp", p)
    return p


def _read(kind, iid, sig):
    p = _cache_path(kind, iid, sig)
    if not os.path.exists(p):
        return None
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return json.load(f)


def _bbox(features):
    xs, ys = [], []

    def walk(c):
        if c and isinstance(c[0], (int, float)):
            xs.append(c[0])
            ys.append(c[1])
        else:
            for x in c:
                walk(x)
    for f in features:
        g = f.get("geometry") or {}
        if g.get("type") == "GeometryCollection":
            for x in g.get("geometries", []):
                walk(x.get("coordinates") or [])
        else:
            walk(g.get("coordinates") or [])
    if not xs:
        return None
    return [round(min(xs), 6), round(min(ys), 6), round(max(xs), 6), round(max(ys), 6)]


def _finish_layer(feats):
    for i, f in enumerate(feats):
        f["geometry"] = {"type": f["geometry"]["type"], "geometries": f["geometry"]["geometries"]} if f["geometry"]["type"] == "GeometryCollection" \
            else {"type": f["geometry"]["type"], "coordinates": _r(f["geometry"]["coordinates"])}
        f["properties"]["_i"] = i
    return {"type": "FeatureCollection", "features": feats}


# ---------------------------------------------------------------------------------------------- videos ↔ cameras
VID_NAME = re.compile(r"^(?P<cam>.+?)_(?P<s>\d{8}[-_]?\d{4,6})(?:_(?P<e>\d{8}[-_]?\d{4,6}))?", re.I)
STOP = {"cam", "camera", "ptz", "rlvd", "vm", "towards", "toward", "towars", "the", "copy", "to", "of", "no", "and", "signal", "fixed", "bullet", "dome"}


def _toks(s):
    s = re.sub(r"\(.*?\)", " ", (s or "").lower())
    t = [w for w in re.findall(r"[a-z0-9]+", s) if w not in STOP and not w.isdigit()]
    return t


def _when(s):
    if not s:
        return None
    s = re.sub(r"[-_]", "", s)
    for fmt in ("%Y%m%d%H%M%S", "%Y%m%d%H%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=IST).isoformat(timespec="minutes")
        except ValueError:
            pass
    return None


def _match(label, cams):
    """Best camera for a video label: exact name, then word overlap + spelling similarity."""
    if not cams or not label:
        return None, 0.0
    key = re.sub(r"[^a-z0-9]", "", label.lower())
    for c in cams:
        if re.sub(r"[^a-z0-9]", "", c["name"].lower()) == key:
            return c, 1.0
    lt = set(_toks(label))
    best, score = None, 0.0
    for c in cams:
        ct = set(_toks(c["name"]))
        if not lt or not ct:
            continue
        inter = len(lt & ct)
        fuzzy = sum(max((difflib.SequenceMatcher(None, a, b).ratio() for b in ct), default=0) >= 0.84 for a in lt)
        s = max(inter, fuzzy) / max(len(lt), 1) * 0.75 + difflib.SequenceMatcher(None, " ".join(sorted(lt)), " ".join(sorted(ct))).ratio() * 0.25
        if s > score:
            best, score = c, s
    return (best, round(score, 2)) if score >= 0.6 else (None, round(score, 2))


def _overrides():
    p = os.path.join(CACHE, "video_places.json")
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}


def set_override(vid, place):
    o = _overrides()
    o[vid] = place
    os.makedirs(CACHE, exist_ok=True)
    with open(os.path.join(CACHE, "video_places.json"), "w", encoding="utf-8") as f:
        json.dump(o, f, indent=1)


def _probe(path):
    try:
        import cv2
        cap = cv2.VideoCapture(path)
        w, h, fps, n = int(cap.get(3)), int(cap.get(4)), cap.get(5), int(cap.get(7) or 0)
        fourcc = int(cap.get(cv2.CAP_PROP_FOURCC) or 0)
        cap.release()
        codec = "".join(chr((fourcc >> 8 * i) & 0xFF) for i in range(4)).strip("\x00 ").lower() if fourcc else ""
        fps = fps if fps and 0 < fps < 240 else 25.0
        return {"width": w, "height": h, "fps": round(fps, 2), "seconds": round(n / fps, 1) if n > 0 else None, "codec": codec, "ok": w > 0}
    except Exception:
        return {"ok": False}


# ---------------------------------------------------------------------------------------------- scan
# ---------------------------------------------------------------------------------------------- any folder layout
# The data can also be a department folder as it is (e.g. D:\pushkaralu with GIS_Data, CCTV videos, camera lists …):
# every file is sorted by what it is – videos, camera lists, VA counts, map layers (the purpose guessed from the folder
# and file names), other tables and documents. Files in the portal's own sub-folders keep the meaning of that folder.
PURPOSE_WORDS = [
    ("holding_areas", r"holding"),
    ("parking", r"park"),
    ("ghats_river", r"ghat|river|godavari|nadi|kund|bank|water\s*body|riverfront"),
    ("flood", r"flood|hfl|blue\s*line|red\s*line|inundat"),
    ("roads_routes", r"road|route|street|mobility|traffic|shuttle|\bbus|junction|\bnh\b|highway|path|lane|transport|ring"),
    ("boundaries", r"boundar|ward|zone|sector|admin|limit|village|taluka|aoi|area\s*of|mela\s*area|prabhag"),
    ("buildings", r"building|footprint|structure|bldg|house"),
    ("utilities", r"water\s*supply|sewer|sewage|drain|storm|electric|pole|toilet|utilit|pipe|light|hydrant|dustbin|garbage|solid\s*waste|tank"),
]
CAMERA_WORDS = re.compile(r"cctv|camera|\bcam\b|\bcams\b|surveillance", re.I)
GENERIC_VIDEO_DIR = re.compile(r"video|cctv|clip|footage|record|distributed|folderwise|^\d+$", re.I)
SKIP_FILES = {"thumbs.db", "desktop.ini", ".ds_store"}
DOC_EXT = (".pdf", ".doc", ".docx", ".ppt", ".pptx", ".jpg", ".jpeg", ".png", ".txt", ".rtf", ".odt", ".zip", ".rar", ".7z", ".dwf")
RASTER_CAD = (".dwg", ".dxf", ".tif", ".tiff", ".ecw", ".jp2", ".img", ".sid", ".mxd", ".qgz", ".qgs", ".aprx", ".lyr")
_PLAN = None


def guess_purpose(rel):
    low = rel.lower().replace("_", " ")
    for k, pat in PURPOSE_WORDS:
        if re.search(pat, low):
            return k
    return "other"


def own_layout():
    """True when the data folder uses the portal's own sub-folders (map_layers, cameras, videos …)."""
    try:
        names = {n.lower() for n in os.listdir(ROOT)}
    except OSError:
        return True
    return not names or bool(names & set(FOLDERS))


def _looks_va(path):
    """A CSV whose header has a camera column and a count / density column (the VA vendor's export)."""
    if not path.lower().endswith(".csv"):
        return False
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            head = [f.readline() for _ in range(3)]
    except OSError:
        return False
    for line in head:
        cols = [c.strip().lower() for c in re.split(r"[,;\t]", line)]
        if any(re.search(r"camera|cam|device|channel|source", c) for c in cols) and \
                any(re.match(r"(count|people|persons?|head ?count|crowd|total|dens)", c) for c in cols):
            return True
    return False


def _roots():
    """(folder, path prefix) pairs: the data folder first, then the built-in department data."""
    out = [(ROOT, "")]
    if BUILTIN and os.path.isdir(BUILTIN) and os.path.realpath(BUILTIN) != os.path.realpath(ROOT):
        out.append((BUILTIN, BUILTIN_PREFIX))
    return out


def abs_path(rel):
    """File on disk for a path as the portal lists it (data folder, or built-in/... for the bundled data)."""
    if rel.startswith(BUILTIN_PREFIX) and BUILTIN:
        base, rel = BUILTIN, rel[len(BUILTIN_PREFIX):]
    else:
        base = ROOT
    p = os.path.realpath(os.path.join(base, rel))
    if not p.startswith(os.path.realpath(base) + os.sep):
        raise KeyError(rel)
    return p


def _plan():
    """Every file under the data folder → (folder it counts as, purpose of a map layer)."""
    plan = {f: [] for f in FOLDERS}
    user_names = set()
    for root, prefix in _roots():
      for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if not d.startswith((".", "~", "$")) and d.lower() not in ("system volume information", "__macosx"))
        for fn in fns:
            if fn.startswith((".", "~$")) or fn == "README.txt" or fn.lower() in SKIP_FILES:
                continue
            if prefix:
                if fn.lower() in user_names:
                    continue                                   # the data folder has its own copy of this file
            else:
                user_names.add(fn.lower())
            p = os.path.join(dp, fn)
            rel = os.path.relpath(p, root).replace("\\", "/")
            top = rel.split("/")[0].lower()
            plan_rel = prefix + rel
            ext = os.path.splitext(fn)[1].lower()
            if ext in _dem.RASTER_EXT and not (top == "documents"):
                plan["terrain"].append((p, plan_rel, None))     # rasters anywhere: elevation model or orthophoto
                continue
            if fn.lower() in ("tileset.json", "layer.json") and top in ("models_3d", "terrain"):
                plan["models_3d"].append((p, plan_rel, None))   # a 3D Tiles / quantized-mesh folder: served as one tile service
                continue
            if ext in _mesh.MESH_EXT:
                plan["models_3d"].append((p, plan_rel, None))
                continue
            if top == "models_3d" or (top == "terrain" and "/" in rel):
                continue                                       # textures, .mtl, .bin, metadata.xml, world files of the above
            if top in FOLDERS and "/" in rel:                 # the portal's own folders
                purpose = None
                if top == "map_layers":
                    parts = rel.split("/")
                    purpose = parts[1] if len(parts) > 2 and parts[1] in PURPOSES else guess_purpose(rel)
                plan[top].append((p, plan_rel, purpose))
                continue
            if ext in VIDEO_EXT:
                plan["videos"].append((p, plan_rel, None))
            elif ext in LAYER_EXT or ext in SIDECARS or ext in RASTER_CAD:
                if ext in SIDECARS and ext != ".dbf" or (ext == ".dbf" and os.path.exists(os.path.splitext(p)[0] + ".shp")):
                    continue                                   # parts of a shapefile
                if ext == ".xml" or (ext == ".json" and not re.search(r"geo|layer|boundary|zone|road|ghat|park", rel, re.I) and os.path.getsize(p) < 200):
                    continue
                plan["map_layers"].append((p, plan_rel, guess_purpose(rel)))
            elif ext in TABLE_EXT:
                name = rel.lower()
                if _looks_va(p):
                    plan["va_counts"].append((p, plan_rel, None))
                elif CAMERA_WORDS.search(name):
                    plan["cameras"].append((p, plan_rel, None))
                else:
                    plan["tables"].append((p, plan_rel, "auto"))
            elif ext in DOC_EXT:
                plan["documents"].append((p, plan_rel, None))
    for k in plan:
        plan[k].sort(key=lambda x: x[1].lower())
    return plan


def _walk(sub):
    if _PLAN is not None:
        return [(p, rel) for p, rel, _ in _PLAN.get(sub, [])]
    base = os.path.join(ROOT, sub)
    out = []
    for dp, dns, fns in os.walk(base):
        dns[:] = [d for d in dns if not d.startswith((".", "~"))]
        for fn in fns:
            if fn.startswith((".", "~$")) or fn == "README.txt":
                continue
            p = os.path.join(dp, fn)
            out.append((p, os.path.relpath(p, ROOT).replace("\\", "/")))
    return sorted(out, key=lambda x: x[1].lower())


def _item(rel, path, folder, kind, status, reason=None, **kw):
    try:
        size = os.path.getsize(path)
        mtime = datetime.fromtimestamp(os.path.getmtime(path), IST).isoformat(timespec="minutes")
    except OSError:
        size, mtime = 0, None
    d = {"id": _id(rel), "file": os.path.basename(rel), "path": rel, "folder": folder, "kind": kind, "status": status,
         "reason": reason, "size": size, "modified": mtime}
    d.update(kw)
    return d


def scan():
    """Read every folder. Unchanged files come from the cache, so a rescan is quick."""
    with _lock:
        if state["status"] == "scanning":
            return state
        state.update(status="scanning", progress="Starting", error=None)
    global _PLAN
    try:
        ensure_folders()
        state["progress"] = "Looking through the folders"
        _PLAN = _plan()
        purpose_of = {rel: pu for f in _PLAN.values() for _, rel, pu in f}
        items, layers, tables, videos, cameras = [], {}, {}, {}, []

        def layer_from(iid, rel, path, purpose, feats_fn, extra=(), sheet=None, label=None, group=None):
            sig = _sig(path, extra)
            fc = _read("layers", iid, sig)
            note = None
            if fc is None:
                feats, note = feats_fn()
                if not feats:
                    raise ValueError("The file has no map features in it")
                fc = _finish_layer(feats)
                fc["note"] = note
                _write("layers", iid, sig, fc)
            note = fc.get("note")
            p = PURPOSES.get(purpose, PURPOSES["other"])
            feats = fc["features"]
            cols = []
            for f in feats[:200]:
                for k in f["properties"]:
                    if not k.startswith("_") and k not in cols:
                        cols.append(k)
            meta = {"id": iid, "name": label or _nice(os.path.basename(rel)), "path": rel, "purpose": purpose, "purpose_label": p[0],
                    "color": p[1] if purpose != "other" else PALETTE[int(iid[:4], 16) % len(PALETTE)], "dataset": p[2],
                    "geom": _gtype(feats), "n": len(feats), "bbox": _bbox(feats), "big": len(feats) > BIG, "sig": sig, "note": note,
                    "columns": cols[:40], "kml_colours": any("_c" in f["properties"] for f in feats[:200]), "group": group or p[0]}
            layers[iid] = meta
            _mem.pop(iid, None)
            return meta

        # -- map layers
        state["progress"] = "Map layers"
        for path, rel in _walk("map_layers"):
            purpose = purpose_of.get(rel) or "other"
            ext = os.path.splitext(path)[1].lower()
            iid = _id(rel)
            if ext in SIDECARS:
                continue
            if ext not in LAYER_EXT:
                why = "Not a map layer. Map layers are KML, KMZ, Shapefile (.shp), GeoJSON or GeoPackage." if ext not in TABLE_EXT \
                    else "Tables go in the 'tables' or 'cameras' folder."
                if ext in (".dwg", ".dxf"):
                    why = "CAD drawing: please export it to Shapefile or KML (with the coordinate system) and put that here."
                elif ext in (".tif", ".tiff", ".ecw", ".jp2", ".img"):
                    why = "Raster image – not shown yet. Map layers here should be vector files (KML / Shapefile / GeoJSON)."
                items.append(_item(rel, path, "map_layers", "other", "not used", why))
                continue
            try:
                state["progress"] = f"Map layer: {os.path.basename(rel)}"
                fn = {".kml": lambda: read_kml(open(path, "rb").read()), ".kmz": lambda: read_kmz(path), ".shp": lambda: read_shp(path),
                      ".geojson": lambda: read_geojson(path), ".json": lambda: read_geojson(path), ".gpkg": lambda: read_gpkg(path)}[ext]
                base = os.path.splitext(path)[0]
                extra = [base + e for e in (".dbf", ".prj", ".shx", ".cpg")] if ext == ".shp" else []
                m = layer_from(iid, rel, path, purpose, fn, extra=extra)
                items.append(_item(rel, path, "map_layers", "layer", "ready", m["note"], layer=iid, n=m["n"], purpose=purpose,
                                   purpose_label=m["purpose_label"]))
            except Exception as e:
                log.warning("map layer %s: %s", rel, e)
                items.append(_item(rel, path, "map_layers", "layer", "error", _why(e), purpose=purpose))

        # -- tables and camera lists
        for folder0 in ("cameras", "tables"):
            for path, rel in _walk(folder0):
                folder = folder0
                ext = os.path.splitext(path)[1].lower()
                iid = _id(rel)
                if ext not in TABLE_EXT:
                    items.append(_item(rel, path, folder, "other", "not used", "Not a table. Use Excel (.xlsx) or CSV here."))
                    continue
                state["progress"] = f"Table: {os.path.basename(rel)}"
                try:
                    sig = _sig(path)
                    sheets = _read("tables", iid, sig)
                    if sheets is None:
                        sheets = read_table(path)
                        _write("tables", iid, sig, sheets)
                    if not sheets:
                        raise ValueError("The file has no rows")
                    if folder == "tables" and purpose_of.get(rel) == "auto" and any(
                            s_["points"] and (CAMERA_WORDS.search(s_["sheet"]) or any(CAMERA_WORDS.search(str(c)) for c in s_["columns"])) for s_ in sheets):
                        folder = "cameras"                 # a camera list found among the other tables
                    meta = {"id": iid, "name": _nice(os.path.basename(rel)), "path": rel, "folder": folder, "sig": sig,
                            "sheets": [{"sheet": s["sheet"], "columns": s["columns"], "n": len(s["rows"]), "points": len(s["points"]),
                                        "name_col": s["name_col"], "coord_cols": s["coord_cols"]} for s in sheets]}
                    tables[iid] = meta
                    npts = sum(len(s["points"]) for s in sheets)
                    note = None
                    if folder == "cameras" and not npts:
                        note = "No latitude / longitude found. Add columns named Latitude and Longitude (or one 'lat, long' column)."
                    for s in sheets:
                        if not s["points"]:
                            continue
                        lid = _id(rel + "#" + s["sheet"])
                        lbl = meta["name"] + (f" – {s['sheet']}" if len(sheets) > 1 else "")
                        layer_from(lid, rel, path, "cameras" if folder == "cameras" else "other", lambda s=s: (s["points"], None), sheet=s["sheet"],
                                   label=lbl, group="Cameras" if folder == "cameras" else "Tables")
                        if folder == "cameras":
                            layers[lid].update(color="#e91e63", purpose_label="Cameras", dataset="D-11")
                            for f in s["points"]:
                                cameras.append({"id": f"DC-{lid[:5]}-{f['properties']['_row'] + 1}", "name": f["properties"]["name"],
                                                "lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1], "list": meta["name"],
                                                "props": {k: v for k, v in f["properties"].items() if not k.startswith("_") and k != "name"}})
                    items.append(_item(rel, path, folder, "table", "ready" if not note else "check", note, table=iid,
                                       n=sum(len(s["rows"]) for s in sheets), points=npts, sheets=len(sheets)))
                except Exception as e:
                    log.warning("table %s: %s", rel, e)
                    items.append(_item(rel, path, folder, "table", "error", _why(e)))

        # -- videos
        over = _overrides()
        state["progress"] = "Videos"
        for path, rel in _walk("videos"):
            ext = os.path.splitext(path)[1].lower()
            if ext in TABLE_EXT and not os.path.basename(path).lower().startswith("readme"):
                items.append(_item(rel, path, "videos", "other", "not used", "Camera lists go in the 'cameras' folder."))
                continue
            if ext not in VIDEO_EXT:
                items.append(_item(rel, path, "videos", "other", "not used", "Not a video file."))
                continue
            iid = _id(rel)
            parts = rel.split("/")
            m = VID_NAME.match(os.path.splitext(parts[-1])[0])
            parent = parts[-2] if len(parts) > 2 or (len(parts) == 2 and parts[0].lower() != "videos") else None
            if parent and GENERIC_VIDEO_DIR.search(parent) and not (len(parts) > 2 and parts[0].lower() == "videos"):
                parent = None                              # "CCTV videos", "videos_distributed" … are not camera names
            label = (m.group("cam") if m else None) or parent or _nice(parts[-1])
            if len(parts) > 2 and parts[0].lower() == "videos" and m is None:
                label = parts[-2]
            sig = _sig(path)
            pr = _read("probe", iid, sig)
            if pr is None:
                state["progress"] = f"Video: {parts[-1]}"
                pr = _probe(path)
                _write("probe", iid, sig, pr)
            cam, score = _match(label.strip(), cameras)
            place = over.get(iid)
            if place and place.get("camera"):
                cam = next((c for c in cameras if c["id"] == place["camera"]), cam)
                score = 1.0
            v = {"id": iid, "file": parts[-1], "path": rel, "camera_label": label.strip(), "start": _when(m.group("s")) if m else None,
                 "end": _when(m.group("e")) if m and m.group("e") else None, "size": os.path.getsize(path), "probe": pr,
                 "web": ext in (".mp4", ".webm", ".m4v") and pr.get("codec", "") in ("avc1", "h264", "x264", "vp80", "vp90", "vp09", ""),
                 "camera": cam["id"] if cam else None, "camera_name": cam["name"] if cam else None, "match": score,
                 "lon": (place or {}).get("lon") or (cam or {}).get("lon"), "lat": (place or {}).get("lat") or (cam or {}).get("lat")}
            v["located"] = v["lon"] is not None
            videos[iid] = v
            items.append(_item(rel, path, "videos", "video", "ready" if pr.get("ok") else "error",
                               None if pr.get("ok") else "The video could not be opened. Try MP4 (H.264).",
                               video=iid, camera=v["camera_name"], located=v["located"]))

        # -- VA counts
        va = {}
        for path, rel in _walk("va_counts"):
            ext = os.path.splitext(path)[1].lower()
            if ext not in (".csv", ".xlsx"):
                items.append(_item(rel, path, "va_counts", "other", "not used", "VA counts must be CSV (or .xlsx)."))
                continue
            try:
                sheets = read_table(path)
                n = 0
                for s in sheets:
                    cols = s["columns"]
                    cc = next((c for c in cols if re.search(r"camera|cam|device|channel|source", c, re.I)), None)
                    nc = next((c for c in cols if re.search(r"^(count|people|persons?|head ?count|crowd|total)", c.strip(), re.I)), None)
                    tc = next((c for c in cols if re.search(r"time|date|stamp", c, re.I)), None)
                    ac = next((c for c in cols if re.search(r"area", c, re.I)), None)
                    dc = next((c for c in cols if re.search(r"dens", c, re.I)), None)
                    if not cc or not (nc or dc):
                        raise ValueError("Columns needed: camera and count (or density)")
                    for r in s["rows"]:
                        cam = str(r.get(cc) or "").strip()
                        if not cam:
                            continue
                        va.setdefault(cam, []).append({"t": str(r.get(tc) or ""), "count": _num(r.get(nc)) if nc else None,
                                                       "area": _num(r.get(ac)) if ac else None, "density": _num(r.get(dc)) if dc else None})
                        n += 1
                for k in va:
                    va[k].sort(key=lambda x: x["t"])
                items.append(_item(rel, path, "va_counts", "table", "ready", None, n=n, cameras=len(va)))
            except Exception as e:
                items.append(_item(rel, path, "va_counts", "table", "error", _why(e)))

        # -- documents
        for path, rel in _walk("documents"):
            items.append(_item(rel, path, "documents", "document", "ready"))

        # -- elevation models and orthophotos
        state["progress"] = "Elevation models"
        keep = set()
        for path, rel in _walk("terrain"):
            try:
                state["progress"] = f"Elevation model: {os.path.basename(rel)}"
                m = _dem.register(path, rel)
                keep.add(m["id"])
                what = (f"Elevation model, {m['resolution_m']} m, {m['min_m']}–{m['max_m']} m – choose it under Layers ▸ Terrain"
                        if m["kind"] == "dem" else f"Orthophoto / image, {m['resolution_m']} m – in every map's Layers menu")
                items.append(_item(rel, path, "terrain", m["kind"], "ready", what, raster=m["id"]))
            except Exception as e:
                log.warning("raster %s: %s", rel, e)
                items.append(_item(rel, path, "terrain", "raster", "error" if _dem.available() else "not used", _why(e)))
        _dem.keep_only(keep)

        # -- 3D models
        keep, keep_t = set(), set()
        for path, rel in _walk("models_3d"):
            if os.path.basename(path).lower() in ("tileset.json", "layer.json"):
                try:
                    t = _tiles3d.register_local(path, rel)
                    keep_t.add(t["id"])
                    where = f"centre {t['lat']:.5f}, {t['lon']:.5f}" if t.get("lat") is not None else "local coordinates (not on the globe)"
                    items.append(_item(rel, path, "models_3d", "tiles3d", "ready",
                                       f"{'3D Tiles' if t['kind'] == '3dtiles' else 'Quantized-mesh terrain'} {t.get('version') or ''} · {where} – in every map's Layers menu"))
                except Exception as e:
                    items.append(_item(rel, path, "models_3d", "tiles3d", "check", _why(e)))
                continue
            try:
                m = _mesh.register(path, rel)
                keep.add(m["id"])
                items.append(_item(rel, path, "models_3d", "model", "ready", f"3D model ({m['format'].upper()}, {m['size_mb']} MB), placed by {m['placed_by']}", model=m["id"]))
            except Exception as e:
                items.append(_item(rel, path, "models_3d", "model", "check", _why(e)))
        _mesh.keep_only(keep)
        _tiles3d.keep_local(keep_t)

        with _lock:
            _layers.clear(); _layers.update(layers)
            _tables.clear(); _tables.update(tables)
            _videos.clear(); _videos.update(videos)
            _cameras.clear(); _cameras.extend(cameras)
            _va.clear(); _va.update(va)
            _files.clear(); _files.update({i["id"]: i["path"] for i in items})
            state.update(status="ready", progress="", scanned_at=datetime.now(IST).isoformat(timespec="seconds"), items=items,
                         version=state.get("version", 0) + 1)
            _pending["apply"] = True          # the engine applies the map layers to the twin on its next tick
        log.info("data inbox %s: %d layers, %d tables, %d cameras, %d videos, %d VA cameras", ROOT, len(layers), len(tables), len(cameras), len(videos), len(va))
    except Exception as e:  # pragma: no cover
        log.exception("data inbox scan failed")
        state.update(status="error", error="The data folders could not be read: " + _why(e))
    return state


_files = {}


def _why(e):
    if isinstance(e, ValueError):
        return str(e)
    if isinstance(e, ET.ParseError):
        return "The KML file is damaged or not valid XML – open it in Google Earth and save it again"
    if isinstance(e, zipfile.BadZipFile):
        return "The file is damaged (it does not open as a KMZ / XLSX archive)"
    if isinstance(e, PermissionError):
        return "The file is open in another program or locked – close it and rescan"
    return "The file could not be read (" + type(e).__name__ + ")"


def scan_async():
    threading.Thread(target=scan, daemon=True, name="inbox-scan").start()


# ---------------------------------------------------------------------------------------------- queries
def summary():
    items = state.get("items", [])
    count = lambda **kw: sum(1 for i in items if all(i.get(k) == v for k, v in kw.items()))
    used = used_for()
    return {"status": state["status"], "progress": state["progress"], "scanned_at": state["scanned_at"], "error": state["error"],
            "root": ROOT, "auto_arranged": not own_layout(), "folders": [{"id": f, "help": h, "files": count(folder=f), "problems": sum(1 for i in items if i["folder"] == f and i["status"] in ("error", "not used", "check"))}
                                      for f, h in FOLDERS.items()],
            "purposes": [{"id": k, "label": v[0], "color": v[1], "help": v[3]} for k, v in PURPOSES.items()],
            "totals": {"layers": len(_layers), "tables": len(_tables), "cameras": len(_cameras), "videos": len(_videos),
                       "videos_located": sum(1 for v in _videos.values() if v["located"]), "va_cameras": len(_va),
                       "problems": sum(1 for i in items if i["status"] in ("error", "not used", "check")), "files": len(items)},
            "items": items, "used_for": used}


def layers():
    return sorted(_layers.values(), key=lambda m: (m["group"], m["name"].lower()))


def layer(lid, bbox=None, limit=30000):
    m = _layers.get(lid)
    if not m:
        raise KeyError(lid)
    if lid not in _mem:
        fc = _read("layers", lid, m["sig"])
        if fc is None:
            raise KeyError(lid)
        if len(_mem) > 6:
            _mem.pop(next(iter(_mem)))
        _mem[lid] = (fc, None)
    fc, bounds = _mem[lid]
    if bbox and m["big"]:
        import numpy as np
        if bounds is None:
            bounds = np.array([_bbox([f]) or [0, 0, 0, 0] for f in fc["features"]])
            _mem[lid] = (fc, bounds)
        x0, y0, x1, y1 = bbox
        sel = np.where((bounds[:, 0] <= x1) & (bounds[:, 2] >= x0) & (bounds[:, 1] <= y1) & (bounds[:, 3] >= y0))[0][:limit]
        return {"type": "FeatureCollection", "features": [fc["features"][i] for i in sel], "partial": True}
    if m["big"]:
        return {"type": "FeatureCollection", "features": fc["features"][:limit], "partial": True}
    return fc


def table(tid, sheet=None, q="", offset=0, limit=200):
    m = _tables.get(tid)
    if not m:
        raise KeyError(tid)
    sheets = _read("tables", tid, m["sig"]) or []
    s = next((x for x in sheets if x["sheet"] == sheet), sheets[0] if sheets else None)
    if not s:
        return {"meta": m, "columns": [], "rows": [], "total": 0}
    rows = s["rows"]
    if q:
        ql = q.lower()
        rows = [r for r in rows if any(ql in str(v).lower() for v in r.values())]
    pts = {f["properties"]["_row"]: f["geometry"]["coordinates"] for f in s["points"]}
    idx = {id(r): i for i, r in enumerate(s["rows"])}
    out = [dict(r, _ll=pts.get(idx[id(r)])) for r in rows[offset:offset + limit]]
    return {"meta": m, "sheet": s["sheet"], "columns": s["columns"], "rows": out, "total": len(rows)}


def cameras():
    vids = {}
    for v in _videos.values():
        if v["camera"]:
            vids.setdefault(v["camera"], []).append(v["id"])
    return [dict(c, videos=vids.get(c["id"], []), va=c["name"] in _va) for c in _cameras]


def videos():
    return sorted(_videos.values(), key=lambda v: (v["camera_label"].lower(), v["start"] or "", v["file"]))


def video(vid):
    v = _videos.get(vid)
    if not v:
        raise KeyError(vid)
    return v


def file_path(fid):
    rel = _files.get(fid) or (_videos.get(fid) or {}).get("path")
    if not rel:
        raise KeyError(fid)
    return abs_path(rel)


def thumb(vid):
    v = video(vid)
    d = os.path.join(CACHE, "thumbs")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"{vid}-{_sig(file_path(vid))}.jpg")
    if not os.path.exists(p):
        import cv2
        cap = cv2.VideoCapture(file_path(vid))
        n = int(cap.get(7) or 0)
        if n > 10:
            cap.set(cv2.CAP_PROP_POS_FRAMES, min(n - 1, int(n * 0.1)))
        ok, img = cap.read()
        cap.release()
        if not ok:
            return None
        h, w = img.shape[:2]
        if w > 480:
            img = cv2.resize(img, (480, int(h * 480 / w)))
        cv2.imwrite(p, img, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
    return open(p, "rb").read()


def mjpeg(vid, start=0.0, stop_flag=None):
    """Any codec OpenCV can read, as a stream of JPEG frames (for clips the browser cannot play)."""
    import cv2
    cap = cv2.VideoCapture(file_path(vid))
    fps = cap.get(5) or 25
    fps = fps if 0 < fps < 240 else 25
    if start:
        cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
    step = max(1, int(round(fps / 12)))      # ~12 frames a second is enough to watch
    i = 0
    try:
        while True:
            ok, img = cap.read()
            if not ok:
                break
            i += 1
            if i % step:
                continue
            h, w = img.shape[:2]
            if w > 960:
                img = cv2.resize(img, (960, int(h * 960 / w)))
            ok, jpg = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
            if ok:
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg.tobytes() + b"\r\n"
            time.sleep(step / fps)
    finally:
        cap.release()


def used_for():
    """Which twin datasets (Data Sources catalogue) now come from department data."""
    out = {}
    for m in _layers.values():
        if m.get("dataset"):
            out.setdefault(m["dataset"], []).append(m["name"])
    if _videos:
        out.setdefault("D-13", []).append(f"{len(_videos)} CCTV clips")
    if _va:
        out.setdefault("D-14", []).append(f"VA counts for {len(_va)} cameras")
    return out


# ---------------------------------------------------------------------------------------------- use in the twin
def feed_id(vid):
    return f"inbox-{vid}"


def count_video(world, vid, start=True):
    """Hand a clip to video analytics: people counted → density at the camera's place (same path as live VA)."""
    from . import videova
    v = video(vid)
    if not v["located"]:
        raise ValueError("Place this camera on the map first (its location was not found in the camera list)")
    spec = {"name": v["camera_name"] or v["camera_label"], "video": file_path(vid), "lon": v["lon"], "lat": v["lat"],
            "height_m": 8, "azimuth_deg": 0, "tilt_deg": 30, "hfov_deg": 70, "counting_range_m": 35}
    videova.save_feed(feed_id(vid), spec)
    if start:
        videova.start(world)
    return feed_id(vid)


def counting(vid):
    from . import videova
    return os.path.exists(os.path.join(videova.VIDEO_DIR, f"{feed_id(vid)}.json"))


def auto_count(world):
    """'Keep the data and it runs': the first located clip per camera is counted automatically (up to AUTO_VIDEO_FEEDS)."""
    from . import videova
    if AUTO_VIDEO_FEEDS <= 0 or not videova.available():
        return 0
    have = sum(1 for v in _videos.values() if counting(v["id"]))
    seen, n = set(), 0
    for v in videos():
        if have + n >= AUTO_VIDEO_FEEDS:
            break
        key = v["camera"] or v["camera_label"]
        if not v["located"] or key in seen or not v["probe"].get("ok"):
            continue
        seen.add(key)
        if any(counting(x["id"]) for x in _videos.values() if (x["camera"] or x["camera_label"]) == key):
            continue
        count_video(world, v["id"], start=False)
        n += 1
    if n:
        videova.start(world)
    return n


# VA counts from files: replayed one row per camera every engine tick (30 s of Mela time), looping
_va_pos = {}


def va_camera(world, key):
    """Twin camera for a VA-count key: a twin camera id, a counted video camera, or a listed camera (placed as a 15 m circle)."""
    from shapely.geometry import Point
    from ..geo import gj, to_xy
    if key in world.d["cameras"]:
        return key
    c = next((c for c in _cameras if c["name"].strip().lower() == key.lower() or c["id"] == key), None)
    if not c:
        c, _ = _match(key, _cameras)
    if not c:
        return None
    cid = f"CAM-{c['id']}"
    if cid not in world.d["cameras"]:
        x, y = to_xy(c["lon"], c["lat"])
        rows = _va.get(key) or []
        area = next((r["area"] for r in rows if r.get("area")), None) or 700.0
        radius = math.sqrt(area / math.pi)
        mon = Point(x, y).buffer(radius, 24)
        zid = world.zone_at(x, y)
        z = world.d["zones"].get(zid or "")
        world.d["cameras"][cid] = {"id": cid, "name": c["name"], "geometry": gj(Point(x, y)), "coverage": gj(mon), "monitored": gj(mon),
                                   "monitored_area_m2": round(mon.area, 1), "zone_id": zid, "aoi": z["aoi"] if z else "AOI-1",
                                   "zones_seen": [zz for zz, g in world.zone_walk.items() if mon.intersects(g)], "type": "fixed",
                                   "status": "online", "planned": False, "calib_status": "Calibrated", "on_preset": True,
                                   "live_source": "va_file", "source": "VA file", "fov_deg": 360, "range_m": radius, "azimuth": 0,
                                   "height_m": 8, "video_system_id": c["name"]}
        world.cam_xy[cid] = Point(x, y)
        world.cam_cov[cid] = mon
        world.cam_state.setdefault(cid, {"count": 0, "density": 0.0, "dir": 0.0, "spread": 0.2, "last": None, "msgs": 0})
        world.refresh_camera(cid)
    return cid


def drain_va(world):
    if not _va:
        return
    from ..engine import pipeline
    for key, rows in list(_va.items()):
        if not rows:
            continue
        try:
            cid = va_camera(world, key)
        except Exception as e:  # pragma: no cover
            log.warning("VA camera %s: %s", key, e)
            cid = None
        if not cid:
            continue
        i = _va_pos.get(key, 0) % len(rows)
        _va_pos[key] = i + 1
        r = rows[i]
        msg = {"camera_id": cid, "time": world.iso(), "event_type": "crowd"}
        if r.get("count") is not None:
            msg["count"] = int(r["count"])
        elif r.get("density") is not None:
            msg["density"] = float(r["density"])
        else:
            continue
        try:
            pipeline.ingest_crowd(world, msg)
        except Exception as e:  # pragma: no cover
            log.debug("VA row %s: %s", key, e)


def tree_sig():
    """Cheap fingerprint of everything in the folders (names, sizes, times) – changes when a file is added, edited or removed."""
    h = hashlib.sha1()
    for root, prefix in _roots():
        for dp, dns, fns in os.walk(root):
            dns.sort()
            for fn in sorted(fns):
                try:
                    st = os.stat(os.path.join(dp, fn))
                except OSError:
                    continue
                h.update(f"{prefix}{os.path.relpath(os.path.join(dp, fn), root)}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8", "replace"))
    return h.hexdigest()


def request_apply():
    _pending["apply"] = True


def apply_pending(world):
    """Engine tick: after a scan, bring the twin (corridor, zones, parking) in line with the map layers."""
    if not _pending["apply"] or state["status"] != "ready":     # only on a complete read (never on empty start-up state)
        return None
    _pending["apply"] = False
    from . import folder_twin
    try:
        rep = folder_twin.apply(world)
    except Exception:
        log.exception("map layers could not be applied to the twin")
        return None
    n = len(rep["corridor"]) + len(rep["zones"]) + len(rep["parking"]) + len(rep["drafts"])
    world.emit("data_folders", {"version": state["version"], "changed": bool(rep.get("changed")),
                                "text": f"Data folders read: {len(_layers)} map layers · {n} used in the twin" + (" – maps updated" if rep.get("changed") else "")})
    return rep


def startup(get_world):
    """Server start: read the folders in the background, start counting located videos, then keep watching the
    folders – a file added, changed or removed is picked up within PDT_INBOX_WATCH seconds, no restart needed."""
    def run():
        scan()
        try:
            auto_count(get_world())
        except Exception:  # pragma: no cover
            log.exception("automatic video counting could not start")
        last = tree_sig()
        while WATCH_SECONDS > 0:
            time.sleep(WATCH_SECONDS)
            try:
                sig = tree_sig()
                if sig == last or state["status"] == "scanning":
                    continue
                time.sleep(2)                      # let a copy finish before reading
                if tree_sig() != sig:
                    continue
                last = sig
                log.info("data folders changed – reading them again")
                scan()
                auto_count(get_world())
            except Exception:  # pragma: no cover
                log.exception("data folder watch")
    ensure_folders()
    threading.Thread(target=run, daemon=True, name="inbox-start").start()
