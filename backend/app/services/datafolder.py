"""Department data folder: a fixed folder on the server (``D:\\pushkaralu`` on the project VM) where real data is
dropped. The portal reads it as it is, converts what it needs and uses it - the files are never changed or moved.

    pushkaralu/
      map_layers/<purpose>/   KML, KMZ, Shapefile (.shp + .dbf + .shx + .prj, or a .zip), GeoJSON, GeoPackage, FlatGeobuf
                              purposes: boundaries, ghats_river, holding_areas, parking, roads_routes, utilities,
                              emergency, flood, buildings, other
      cameras/                Excel (.xlsx) / CSV camera lists: a name column + latitude / longitude (or one "lat, long" column)
      videos/                 CCTV clips. Camera = the file name before the first "_<date>" (or the sub-folder name)
      va_counts/              CSV / .xlsx from the video-analytics vendor: camera, time, count (optional area_m2 / density)
      tables/                 any other Excel / CSV (rows with latitude / longitude also appear on the map)
      documents/              PDF, Word, images ... listed for download

Location: ``PK_DATA_FOLDER`` (``run.bat`` sets it to ``D:\\pushkaralu`` when that folder exists); without it the
portal's own ``pushkaralu_data`` folder is used. The folder is checked every ``PK_DATA_WATCH_S`` seconds; a file that
is added, changed or removed is picked up without a restart. A file that cannot be read is listed with a plain
reason - it never stops the portal. Converted copies go to ``<derived dir>/datafolder``.

Map layers change the twin, not only the maps: a polygon in ``ghats_river``, ``holding_areas`` or ``parking`` whose
name matches a twin area (name or id, e.g. ``Holding Area West``) replaces that area's outline (area, safe capacity
and crowd model follow). Removing the file puts the original outline back.
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import html
import io
import json
import logging
import math
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pyogrio
import shapely
from pyproj import CRS, Transformer
from shapely.geometry import mapping, shape

from ..config import REPO_ROOT, get_settings

log = logging.getLogger("pushkaralu.datafolder")

CONVERTER = "1"  # bump to re-convert everything after a reader change
MAX_FEATURES = 50000

PURPOSES = {  # map_layers/<folder>: label, colour, what it is for
    "boundaries": ("Boundaries", "#e74c3c", "Study area (APSAC boundary), ULB, mela and sector boundaries"),
    "ghats_river": ("Ghats & river", "#00acc1", "Ghat outlines, steps, bathing areas, river edge"),
    "holding_areas": ("Holding areas", "#f39c12", "Holding areas where pilgrims wait before the ghats"),
    "parking": ("Parking", "#8e44ad", "Satellite, peripheral and city parking"),
    "roads_routes": ("Roads & routes", "#e67e22", "Roads, approach corridors, shuttle and pilgrim routes, diversions"),
    "utilities": ("Utilities", "#16a085", "Water, toilets, drains, power, lighting"),
    "emergency": ("Emergency", "#c0392b", "Police posts, medical camps, hospitals, fire points, SDRF posts, safe zones"),
    "flood": ("Flood", "#2e86de", "Flood lines, flood-prone areas, gauge stations"),
    "buildings": ("Buildings", "#95a5a6", "Building footprints (LoD1 / LoD2 heights if present)"),
    "other": ("Other layers", "#7f8c8d", "Any other map layer"),
}
FOLDERS = {
    "map_layers": "Map layers. Put each file in the sub-folder for what it shows:\n  " + "\n  ".join(f"{k:<14} {v[2]}" for k, v in PURPOSES.items())
                  + "\nAccepted: KML, KMZ, Shapefile (.shp with its .dbf, .shx and .prj, or zipped), GeoJSON, GeoPackage, FlatGeobuf.\n"
                    "Any coordinate system - the portal converts it to WGS 84. A shapefile without .prj is read as UTM 44 N (EPSG:32644).\n"
                    "A polygon in ghats_river / holding_areas / parking named like a twin area (e.g. 'Holding Area West') replaces its outline.",
    "cameras": "Camera lists (Excel .xlsx or CSV). One row per camera with a name column and latitude / longitude columns\n"
               "(or one column like '17.0005, 81.7780'). Degrees-minutes-seconds also work. Extra columns are kept and shown.",
    "videos": "CCTV video clips (MP4, AVI, MKV, MOV ...). The camera is the part of the file name before '_<date>', e.g.\n"
              "'Pushkar Ghat Entry_20270626-0600.mp4', or the name of a sub-folder holding the clips. The portal finds the camera's\n"
              "location in the camera list; 'Count people' analyses the clip and puts the camera on the twin.",
    "va_counts": "People counts from the video-analytics system (CSV / .xlsx). Columns: camera, time, count. Optional: area_m2 (ground the\n"
                 "camera sees) or density. Camera = a twin camera id or a name from the camera list. Counts are replayed one row per\n"
                 "camera every 30 s of twin time and drive the crowd density.",
    "tables": "Any other Excel / CSV table. Shown as a table; rows with latitude / longitude also appear on the map.",
    "documents": "PDF, Word, images and other documents. Listed in the portal for download.",
}
LAYER_EXT = {".kml", ".kmz", ".shp", ".geojson", ".json", ".gpkg", ".fgb", ".zip", ".gml"}
TABLE_EXT = {".xlsx", ".xlsm", ".csv"}
VIDEO_EXT = {".mp4", ".avi", ".mkv", ".mov", ".m4v", ".mpg", ".mpeg", ".ts", ".wmv", ".webm", ".dav", ".3gp"}
SIDECARS = {".dbf", ".shx", ".prj", ".cpg", ".sbn", ".sbx", ".qix", ".xml", ".qmd", ".fix", ".lock", ".txt"}
APPLY_TO_TWIN = {"ghats_river", "holding_areas", "parking"}
AREA_TYPES = {"ghat", "bathing_area", "holding_area", "parking", "plaza", "zone", "assembly_point", "bus_terminal"}
VA_STEP_S = 30.0

_lock = threading.RLock()
_state = {"status": "idle", "scanned_at": None, "items": [], "error": None, "version": 0, "tree": None, "applied": []}
_layers: dict[str, dict] = {}
_tables: dict[str, dict] = {}
_videos: dict[str, dict] = {}
_va: dict[str, list[tuple[float, float, float | None]]] = {}  # camera key -> [(t_s, count, area_m2)]
_files: dict[str, Path] = {}


# ---------------------------------------------------------------------------------------------- folder layout
def root() -> Path:
    return Path(get_settings().data_folder)


def cache_dir() -> Path:
    p = get_settings().derived_dir / "datafolder"
    p.mkdir(parents=True, exist_ok=True)
    return p


def ensure_folders() -> None:
    """Create the sub-folders with a README in each (never touches existing files)."""
    r = root()
    try:
        for sub, text in FOLDERS.items():
            d = r / sub
            d.mkdir(parents=True, exist_ok=True)
            if not (d / "README.txt").exists():
                (d / "README.txt").write_text(text + "\n", encoding="utf-8")
        for p in PURPOSES:
            (r / "map_layers" / p).mkdir(parents=True, exist_ok=True)
    except OSError as exc:  # read-only share: read what is there
        log.warning("data folder %s: cannot create sub-folders (%s)", r, exc)


def _id(rel: str) -> str:
    return hashlib.sha1(rel.encode("utf-8")).hexdigest()[:12]


def _sig(path: Path, extra: tuple = ()) -> str:
    parts = [CONVERTER]
    for p in (path, *extra):
        try:
            st = p.stat()
            parts.append(f"{p.name}:{st.st_size}:{int(st.st_mtime)}")
        except OSError:
            parts.append(f"{p.name}:-")
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def _nice(name: str) -> str:
    return re.sub(r"[_\-]+", " ", Path(name).stem).strip()


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


# ---------------------------------------------------------------------------------------------- vectors
def _html_props(s: str) -> dict:
    """KML descriptions exported from ArcGIS hold the attributes as an HTML table: rows of <td>KEY</td><td>VALUE</td>."""
    out = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", s, flags=re.S | re.I):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S | re.I)]
        if len(cells) == 2 and cells[0] and len(cells[0]) <= 40 and "<" not in cells[0]:
            out.setdefault(cells[0], cells[1])
    return out


def _clean(v):
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if isinstance(v, (bytes, bytearray)):
        return None
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    s = str(v)
    return None if s in ("NaT", "nan") else s


def _src(path: Path) -> str:
    if path.suffix.lower() == ".zip":
        from .importer import _ogr_path

        return _ogr_path(path)
    return str(path)


def read_layer(path: Path) -> tuple[list[dict], dict]:
    """Every layer of a vector file -> GeoJSON features in WGS 84 (+ info)."""
    src = _src(path)
    try:
        names = [str(r[0]) for r in pyogrio.list_layers(src)]
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"cannot open the file: {exc}") from exc
    feats, notes, crs_seen = [], [], set()
    for lname in names or [None]:
        try:
            meta, _f, geoms, data = pyogrio.raw.read(src, layer=lname)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"layer {lname}: {exc}")
            continue
        crs_txt = meta.get("crs")
        if not crs_txt:
            crs = CRS.from_epsg(32644 if path.suffix.lower() in (".shp", ".zip") else 4326)
            notes.append("no coordinate system declared: " + ("UTM 44 N (EPSG:32644) assumed" if crs.to_epsg() == 32644 else "WGS 84 assumed"))
        else:
            crs = CRS.from_user_input(crs_txt)
        crs_seen.add(crs.to_string())
        tr = None if crs.equals(CRS.from_epsg(4326)) else Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        fields = list(meta.get("fields", []))
        for i, wkb in enumerate(geoms):
            if wkb is None:
                continue
            g = shapely.from_wkb(wkb)
            if g.is_empty:
                continue
            if g.has_z:
                g = shapely.force_2d(g)
            if tr is not None:
                g = shapely.transform(g, lambda xy: np.column_stack(tr.transform(xy[:, 0], xy[:, 1])))
            if not g.is_valid:
                g = shapely.make_valid(g)
            props = {}
            for j, f in enumerate(fields):
                v = _clean(data[j][i])
                if v in (None, "") or f in ("tessellate", "extrude", "visibility", "drawOrder", "icon", "altitudeMode", "begin", "end", "timestamp"):
                    continue
                if f == "description" and isinstance(v, str) and "<td" in v.lower():
                    props.update({k: v2 for k, v2 in _html_props(v).items() if k not in props})
                    continue
                props[f] = v
            name = props.get("Name") or props.get("name") or props.get("NAME") or props.get("Label") or props.get("label")
            if name is not None:
                props["name"] = str(name)
            if lname and len(names) > 1:
                props["_layer"] = lname
            feats.append({"type": "Feature", "geometry": mapping(g), "properties": props})
            if len(feats) >= MAX_FEATURES:
                notes.append(f"only the first {MAX_FEATURES} features are shown")
                break
    if not feats:
        raise ValueError("no shapes found in the file" + (f" ({'; '.join(notes)})" if notes else ""))
    return feats, {"layers": names, "crs": sorted(crs_seen), "notes": notes}


def _bbox(feats: list[dict]) -> list[float] | None:
    try:
        b = shapely.bounds(shapely.union_all([shape(f["geometry"]) for f in feats[:5000]]))
        return [round(float(x), 6) for x in b]
    except Exception:  # noqa: BLE001
        return None


def _gtype(feats: list[dict]) -> str:
    kinds = {f["geometry"]["type"].replace("Multi", "") for f in feats}
    return kinds.pop() if len(kinds) == 1 else "Mixed"


def _area_km2(feats: list[dict]) -> float | None:
    from pyproj import Geod

    geod = Geod(ellps="WGS84")
    tot = 0.0
    for f in feats:
        if f["geometry"]["type"] in ("Polygon", "MultiPolygon"):
            tot += abs(geod.geometry_area_perimeter(shape(f["geometry"]))[0])
    return round(tot / 1e6, 2) if tot else None


# ---------------------------------------------------------------------------------------------- tables
def _rows(path: Path) -> dict[str, list[list]]:
    ext = path.suffix.lower()
    if ext == ".csv":
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                txt = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        try:
            dialect = csv.Sniffer().sniff(txt[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        return {"Sheet1": [r for r in csv.reader(io.StringIO(txt), dialect)]}
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out = {}
    for ws in wb.worksheets:
        out[ws.title] = [[c for c in r] for r in ws.iter_rows(values_only=True)]
    wb.close()
    return out


_LAT = re.compile(r"^(lat|latitude|y|lat_dd|lat\.|northing_dd)$|latitude|^lat", re.I)
_LON = re.compile(r"^(lon|long|lng|longitude|x|lon_dd|long\.)$|longitude|^lon|^lng", re.I)
_PAIR = re.compile(r"lat.*lon|lat.*long|location|coordinates|lat\s*/\s*long|latlong|lat_long|gps", re.I)


def _num(v) -> float | None:
    """A number from a cell: 17.0005, '17.0005 N', or degrees-minutes-seconds like 17°00'02"N."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    if re.search(r"[°º'’′\"”″]|\d\s+\d", s):
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", s)]
        if nums:
            d = nums[0] + (nums[1] if len(nums) > 1 else 0) / 60 + (nums[2] if len(nums) > 2 else 0) / 3600
            return -d if re.search(r"[SW]\s*$", s, re.I) or s.startswith("-") else d
    try:
        return float(re.sub(r"[^\d.\-]", "", s))
    except ValueError:
        return None


def _pair(v) -> tuple[float, float] | None:
    """'17.0005, 81.7780' or degrees-minutes-seconds like 17°00'10"N 81°46'07"E in one cell."""
    if v is None:
        return None
    txt = str(v).strip()
    if re.search(r"[°º'’′\"”″]", txt):
        parts = [p for p in re.split(r"(?<=[NSns])\s*,?\s*|\s*[,;]\s*", txt) if p.strip()]
        if len(parts) >= 2:
            a, b = _num(parts[0]), _num(parts[1])
            if a is not None and b is not None:
                return _ll(a, b)
    nums = re.findall(r"-?\d+(?:\.\d+)?", txt)
    if len(nums) >= 2:
        return _ll(float(nums[0]), float(nums[1]))
    return None


def _ll(a: float, b: float) -> tuple[float, float] | None:
    """(lat, lon) from two numbers in any order (India: lat 6-37, lon 68-98)."""
    if 6 <= a <= 37 and 68 <= b <= 98:
        return a, b
    if 6 <= b <= 37 and 68 <= a <= 98:
        return b, a
    if -90 <= a <= 90 and -180 <= b <= 180:
        return a, b
    return None


def _sheet(rows: list[list]) -> dict:
    """Find the header row and the coordinate columns."""
    best = None
    for i, r in enumerate(rows[:20]):
        cells = [str(c).strip() if c is not None else "" for c in r]
        filled = [c for c in cells if c]
        if len(filled) < 2:
            continue
        txt = sum(1 for c in filled if not re.fullmatch(r"-?[\d.,\s]+", c))
        if txt >= max(2, len(filled) // 2):
            best = i
            break
    hi = best if best is not None else 0
    head = [str(c).strip() if c is not None else f"col{j + 1}" for j, c in enumerate(rows[hi] if rows else [])]
    recs = [r for r in rows[hi + 1:] if any(c not in (None, "") for c in r)]
    lat = next((j for j, h in enumerate(head) if _LAT.search(h) and not _PAIR.search(h)), None)
    lon = next((j for j, h in enumerate(head) if _LON.search(h) and not _PAIR.search(h) and j != lat), None)
    pair = next((j for j, h in enumerate(head) if _PAIR.search(h)), None) if lat is None or lon is None else None
    name = next((j for j, h in enumerate(head) if re.search(r"camera.?name|^name$|location.?name|camera|site|place|description|label", h, re.I)
                 and j not in (lat, lon, pair)), None)
    return {"head": head, "recs": recs, "lat": lat, "lon": lon, "pair": pair, "name": name}


def _point(sh: dict, r: list) -> tuple[float, float] | None:
    def cell(j):
        return r[j] if j is not None and j < len(r) else None

    if sh["lat"] is not None and sh["lon"] is not None:
        a, b = _num(cell(sh["lat"])), _num(cell(sh["lon"]))
        if a is not None and b is not None:
            return _ll(a, b)
    if sh["pair"] is not None:
        return _pair(cell(sh["pair"]))
    return None


def read_table(path: Path) -> dict:
    sheets = {}
    for title, rows in _rows(path).items():
        if not rows:
            continue
        sh = _sheet(rows)
        pts = []
        for r in sh["recs"]:
            ll = _point(sh, r)
            if ll is None:
                continue
            props = {sh["head"][j] if j < len(sh["head"]) else f"col{j + 1}": _clean(v) for j, v in enumerate(r) if v not in (None, "")}
            nm = r[sh["name"]] if sh["name"] is not None and sh["name"] < len(r) else None
            props["name"] = str(nm) if nm not in (None, "") else f"row {len(pts) + 1}"
            pts.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(ll[1], 7), round(ll[0], 7)]}, "properties": props})
        sheets[title] = {"head": sh["head"], "rows": [[_clean(c) for c in r] for r in sh["recs"]], "points": pts,
                         "located": bool(pts), "name_col": sh["head"][sh["name"]] if sh["name"] is not None else None}
    return sheets


# ---------------------------------------------------------------------------------------------- VA counts
def _when(v) -> float | None:
    """Seconds since midnight from a time / datetime cell."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.hour * 3600 + v.minute * 60 + v.second
    if hasattr(v, "hour") and hasattr(v, "minute"):
        return v.hour * 3600 + v.minute * 60 + getattr(v, "second", 0)
    if isinstance(v, (int, float)):
        return float(v) * 86400 if 0 <= v < 1 else float(v)
    m = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", str(v))
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3) or 0)
    return None


def read_va(path: Path) -> dict[str, list[tuple[float, float, float | None]]]:
    out: dict[str, list] = {}
    for rows in _rows(path).values():
        if not rows:
            continue
        head = [_norm(c) for c in rows[0]]

        def col(*pat):
            return next((j for j, h in enumerate(head) if any(re.search(p, h) for p in pat)), None)

        cc, tc = col(r"camera", r"^cam", r"device", r"channel", r"^name$"), col(r"time", r"timestamp", r"date")
        nc, ac, dc = col(r"count", r"people", r"persons", r"^pax$", r"headcount"), col(r"area"), col(r"density")
        if cc is None or (nc is None and dc is None):
            continue
        for k, r in enumerate(rows[1:]):
            if cc >= len(r) or r[cc] in (None, ""):
                continue
            t = _when(r[tc]) if tc is not None and tc < len(r) else None
            area = _num(r[ac]) if ac is not None and ac < len(r) else None
            cnt = _num(r[nc]) if nc is not None and nc < len(r) else None
            if cnt is None and dc is not None and area:
                d = _num(r[dc])
                cnt = d * area if d is not None else None
            if cnt is None:
                continue
            out.setdefault(str(r[cc]).strip(), []).append((t if t is not None else k * VA_STEP_S, float(cnt), area))
    for k in out:
        out[k].sort(key=lambda x: x[0])
    return out


# ---------------------------------------------------------------------------------------------- videos
def camera_of_video(rel: str) -> str:
    p = Path(rel)
    parts = p.parts
    if len(parts) > 2:  # videos/<camera>/<clip>
        return parts[1]
    stem = p.stem
    m = re.split(r"_(?=\d{6,8}|\d{4}-\d{2}-\d{2})", stem, maxsplit=1)
    return _nice(m[0]) if m else _nice(stem)


def _match(label: str, names: list[str]) -> str | None:
    n = _norm(label)
    exact = next((x for x in names if _norm(x) == n), None)
    if exact:
        return exact
    got = difflib.get_close_matches(n, [_norm(x) for x in names], n=1, cutoff=0.82)
    if got:
        return next(x for x in names if _norm(x) == got[0])
    return None


# ---------------------------------------------------------------------------------------------- scan
def _walk(sub: str) -> list[Path]:
    d = root() / sub
    if not d.is_dir():
        return []
    return sorted(p for p in d.rglob("*") if p.is_file() and not p.name.startswith((".", "~$")) and p.name != "README.txt")


def tree_sig() -> str:
    h = hashlib.sha1()
    r = root()
    if r.is_dir():
        for p in sorted(r.rglob("*")):
            if p.is_file():
                try:
                    st = p.stat()
                    h.update(f"{p.relative_to(r).as_posix()}:{st.st_size}:{int(st.st_mtime)}".encode())
                except OSError:
                    continue
    return h.hexdigest()


def _cache(kind: str, iid: str, sig: str) -> Path:
    return cache_dir() / f"{kind}_{iid}_{sig}.json"


def _cached(kind: str, iid: str, sig: str, build):
    p = _cache(kind, iid, sig)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    obj = build()
    for old in cache_dir().glob(f"{kind}_{iid}_*.json"):
        old.unlink(missing_ok=True)
    p.write_text(json.dumps(obj), encoding="utf-8")
    return obj


def scan() -> dict:
    """Read every file of the folder (converted copies are cached by size + date)."""
    with _lock:
        _state["status"] = "scanning"
    r = root()
    items, layers, tables, videos, va, files = [], {}, {}, {}, {}, {}
    try:
        if not r.is_dir():
            raise FileNotFoundError(f"folder {r} not found")
        # map layers
        for p in _walk("map_layers"):
            rel = p.relative_to(r).as_posix()
            ext = p.suffix.lower()
            if ext in SIDECARS or ext not in LAYER_EXT:
                if ext not in SIDECARS:
                    items.append(_item(rel, "unknown", "skipped", f"{ext or 'this file type'} is not a map format (KML, KMZ, SHP, GeoJSON, GPKG)"))
                continue
            parts = p.relative_to(r / "map_layers").parts
            purpose = parts[0] if len(parts) > 1 and parts[0] in PURPOSES else "other"
            iid = _id(rel)
            side = tuple(p.with_suffix(s) for s in (".dbf", ".shx", ".prj")) if ext == ".shp" else ()
            sig = _sig(p, side)
            try:
                if ext == ".shp" and not p.with_suffix(".dbf").exists():
                    raise ValueError("the .dbf file next to the .shp is missing")

                def build(p=p):
                    feats, info = read_layer(p)
                    return {"features": feats, "info": info}

                obj = _cached("layer", iid, sig, build)
                feats = obj["features"]
                lab, col, _ = PURPOSES[purpose]
                meta = {"id": iid, "rel": rel, "name": _nice(p.name), "purpose": purpose, "purpose_label": lab, "colour": col,
                        "features": len(feats), "geometry": _gtype(feats), "bbox": _bbox(feats), "area_km2": _area_km2(feats),
                        "crs": obj["info"].get("crs"), "notes": obj["info"].get("notes", []), "sig": sig}
                layers[iid] = {**meta, "_features": feats}
                files[iid] = p
                items.append(_item(rel, "layer", "ok", None, **{k: meta[k] for k in ("id", "purpose", "features", "geometry", "area_km2", "notes")}))
            except Exception as exc:  # noqa: BLE001 - one bad file must not stop the scan
                items.append(_item(rel, "layer", "error", _why(exc)))
        # cameras + tables (both are tables; camera lists become camera points)
        for sub in ("cameras", "tables"):
            for p in _walk(sub):
                rel = p.relative_to(r).as_posix()
                ext = p.suffix.lower()
                if ext == ".xls":
                    items.append(_item(rel, sub, "error", "old Excel .xls: open it in Excel and save as .xlsx"))
                    continue
                if ext not in TABLE_EXT:
                    items.append(_item(rel, sub, "skipped", "not an Excel (.xlsx) or CSV file"))
                    continue
                iid = _id(rel)
                try:
                    obj = _cached("table", iid, _sig(p), lambda p=p: read_table(p))
                    pts = sum(len(s["points"]) for s in obj.values())
                    rows = sum(len(s["rows"]) for s in obj.values())
                    tables[iid] = {"id": iid, "rel": rel, "name": _nice(p.name), "kind": sub, "sheets": obj, "rows": rows, "points": pts}
                    files[iid] = p
                    note = None if pts or sub == "tables" else "no latitude / longitude columns found"
                    items.append(_item(rel, sub, "ok" if note is None else "warning", note, id=iid, rows=rows, located=pts))
                except Exception as exc:  # noqa: BLE001
                    items.append(_item(rel, sub, "error", _why(exc)))
        # VA counts
        for p in _walk("va_counts"):
            rel = p.relative_to(r).as_posix()
            if p.suffix.lower() not in TABLE_EXT:
                items.append(_item(rel, "va_counts", "skipped", "not an Excel (.xlsx) or CSV file"))
                continue
            try:
                got = read_va(p)
                if not got:
                    raise ValueError("no 'camera' and 'count' (or 'density') columns found")
                for k, v in got.items():
                    va.setdefault(k, []).extend(v)
                items.append(_item(rel, "va_counts", "ok", None, cameras=len(got), rows=sum(len(v) for v in got.values())))
            except Exception as exc:  # noqa: BLE001
                items.append(_item(rel, "va_counts", "error", _why(exc)))
        # videos
        cam_names = [f["properties"]["name"] for t in tables.values() if t["kind"] == "cameras" for s in t["sheets"].values() for f in s["points"]]
        cam_pts = {f["properties"]["name"]: f["geometry"]["coordinates"] for t in tables.values() if t["kind"] == "cameras"
                   for s in t["sheets"].values() for f in s["points"]}
        for p in _walk("videos"):
            rel = p.relative_to(r).as_posix()
            if p.suffix.lower() not in VIDEO_EXT:
                items.append(_item(rel, "video", "skipped", "not a video file"))
                continue
            iid = _id(rel)
            cam = camera_of_video(rel)
            hit = _match(cam, cam_names)
            v = {"id": iid, "rel": rel, "name": p.name, "camera": cam, "matched": hit, "location": cam_pts.get(hit) if hit else None,
                 "size_mb": round(p.stat().st_size / 1e6, 1)}
            videos[iid] = v
            files[iid] = p
            items.append(_item(rel, "video", "ok" if hit else "warning", None if hit else "camera not found in the camera lists - place it on the map",
                               id=iid, camera=cam, matched=hit))
        # documents
        for p in _walk("documents"):
            rel = p.relative_to(r).as_posix()
            iid = _id(rel)
            files[iid] = p
            items.append(_item(rel, "document", "ok", None, id=iid, size_kb=round(p.stat().st_size / 1e3, 1)))
        err = None
    except Exception as exc:  # noqa: BLE001
        err = _why(exc)
    with _lock:
        _layers.clear()
        _layers.update(layers)
        _tables.clear()
        _tables.update(tables)
        _videos.clear()
        _videos.update(videos)
        _va.clear()
        _va.update(va)
        _files.clear()
        _files.update(files)
        _state.update(status="ready" if err is None else "error", error=err, items=items,
                      scanned_at=datetime.now(timezone.utc).isoformat(), version=_state["version"] + 1)
    return summary()


def _item(rel, kind, status, reason=None, **kw) -> dict:
    return {"file": rel, "kind": kind, "status": status, "reason": reason, **kw}


def _why(exc: Exception) -> str:
    s = str(exc) or exc.__class__.__name__
    if "Permission" in s:
        return "the file is open in another program or not readable"
    return s[:300]


# ---------------------------------------------------------------------------------------------- read API
def summary() -> dict:
    with _lock:
        items = list(_state["items"])
        counts: dict[str, int] = {}
        for it in items:
            counts[it["kind"]] = counts.get(it["kind"], 0) + 1
        return {"root": str(root()), "exists": root().is_dir(), "status": _state["status"], "error": _state["error"],
                "scanned_at": _state["scanned_at"], "version": _state["version"], "counts": counts, "items": items,
                "folders": {k: v.split("\n")[0] for k, v in FOLDERS.items()},
                "purposes": {k: {"label": v[0], "colour": v[1], "what": v[2]} for k, v in PURPOSES.items()},
                "applied": list(_state["applied"]), "watch_s": get_settings().data_watch_s}


def layers() -> list[dict]:
    with _lock:
        out = [{k: v for k, v in m.items() if not k.startswith("_")} for m in _layers.values()]
        for t in _tables.values():
            if t["points"]:
                out.append({"id": t["id"], "rel": t["rel"], "name": t["name"], "purpose": "cameras" if t["kind"] == "cameras" else "tables",
                            "purpose_label": "Cameras" if t["kind"] == "cameras" else "Tables", "colour": "#1d5fd6" if t["kind"] == "cameras" else "#6d4c41",
                            "features": t["points"], "geometry": "Point", "bbox": _bbox(_points(t)), "area_km2": None})
        return out


def _points(t: dict) -> list[dict]:
    return [f for s in t["sheets"].values() for f in s["points"]]


def layer(lid: str) -> dict:
    with _lock:
        if lid in _layers:
            m = _layers[lid]
            return {"type": "FeatureCollection", "name": m["name"], "purpose": m["purpose"], "colour": m["colour"], "features": m["_features"]}
        if lid in _tables:
            t = _tables[lid]
            return {"type": "FeatureCollection", "name": t["name"], "purpose": t["kind"], "features": _points(t)}
    raise KeyError(lid)


def table(tid: str, sheet: str | None = None, offset: int = 0, limit: int = 200) -> dict:
    with _lock:
        t = _tables.get(tid)
    if t is None:
        raise KeyError(tid)
    name = sheet if sheet in t["sheets"] else next(iter(t["sheets"]), None)
    s = t["sheets"].get(name, {"head": [], "rows": []})
    return {"id": tid, "name": t["name"], "sheets": list(t["sheets"]), "sheet": name, "head": s["head"], "total": len(s["rows"]),
            "rows": s["rows"][offset:offset + limit]}


def videos() -> list[dict]:
    with _lock:
        return list(_videos.values())


def video(vid: str) -> dict:
    with _lock:
        if vid not in _videos:
            raise KeyError(vid)
        return dict(_videos[vid])


def file_path(fid: str) -> Path:
    with _lock:
        p = _files.get(fid)
    if p is None or not p.exists():
        raise KeyError(fid)
    return p


def boundary() -> dict | None:
    """The study-area boundary: the largest polygon layer in map_layers/boundaries."""
    with _lock:
        cands = [m for m in _layers.values() if m["purpose"] == "boundaries" and m["geometry"] in ("Polygon", "Mixed")]
    if not cands:
        return None
    m = max(cands, key=lambda x: x.get("area_km2") or 0)
    return {"id": m["id"], "name": m["name"], "area_km2": m["area_km2"], "bbox": m["bbox"],
            "geojson": {"type": "FeatureCollection", "features": m["_features"]}}


# ---------------------------------------------------------------------------------------------- the twin
def _twin_folder() -> str:
    return get_settings().data_folder_site


def apply_to_twin(db) -> list[dict]:
    """Named polygons in ghats_river / holding_areas / parking replace the outline of the twin area of that name;
    outlines whose file was removed are put back. Returns what is applied."""
    from sqlalchemy import select

    from ..models import Feature, Site

    site = next((s for s in db.scalars(select(Site)) if (s.assets or {}).get("source_folder") == _twin_folder()), None)
    if site is None:
        return []
    with _lock:
        shapes = [(m["rel"], f) for m in _layers.values() if m["purpose"] in APPLY_TO_TWIN for f in m["_features"]
                  if f["geometry"]["type"] in ("Polygon", "MultiPolygon") and f["properties"].get("name")]
    feats = [f for f in db.scalars(select(Feature).where(Feature.site_id == site.id)) if f.pk_type in AREA_TYPES]
    by_key = {}
    for f in feats:
        for k in (_norm(f.name), _norm(f.fid)):
            if k:
                by_key.setdefault(k, f)
    applied, used = [], set()
    for rel, sf in shapes:
        f = by_key.get(_norm(sf["properties"]["name"]))
        if f is None or f.id in used:
            continue
        g = shape(sf["geometry"])
        if g.geom_type == "MultiPolygon":
            g = max(g.geoms, key=lambda x: x.area)
        new = mapping(shapely.set_precision(g, 1e-7))
        props = dict(f.properties or {})
        if "_orig_geometry" not in props:
            props["_orig_geometry"] = f.geometry
        props["_from_data_folder"] = rel
        if f.geometry != new or (f.properties or {}).get("_from_data_folder") != rel:
            f.geometry, f.properties = json.loads(json.dumps(new)), props
        used.add(f.id)
        applied.append({"feature": f.fid, "name": f.name, "pk_type": f.pk_type, "file": rel})
    for f in feats:  # restore outlines no longer supplied
        if f.id not in used and (f.properties or {}).get("_from_data_folder"):
            props = dict(f.properties)
            f.geometry = props.pop("_orig_geometry", f.geometry)
            props.pop("_from_data_folder", None)
            f.properties = props
    db.commit()
    with _lock:
        _state["applied"] = applied
    return applied


def feed_va(world) -> None:
    """Replay ingested VA counts into the live twin (one row per camera every 30 s of twin time)."""
    with _lock:
        va = dict(_va)
        names = {}
        for t in _tables.values():
            if t["kind"] == "cameras":
                for f in _points(t):
                    names[_norm(f["properties"]["name"])] = f["properties"]["name"]
    if not va:
        return
    src = world.integration.sources.get("va")
    if src is None:
        return
    ids = {_norm(c.camera_id): c.camera_id for c in world.cams}
    ids.update({_norm(c.props.get("name")): c.camera_id for c in world.cams if c.props.get("name")})
    for key, rows in va.items():
        cid = ids.get(_norm(key)) or ids.get(_norm(names.get(_norm(key), "")))
        if cid is None or not rows:
            continue
        i = int(world.t // VA_STEP_S) % len(rows)
        _t, cnt, _area = rows[i]
        src.latest[cid] = {"entity_id": cid, "value": cnt, "t": world.t, "source": "data folder"}


# ---------------------------------------------------------------------------------------------- watcher
_watch = {"thread": None, "stop": False}


def refresh(apply: bool = True) -> dict:
    """Scan, then apply the map layers to the twin and reload it if anything changed."""
    rep = scan()
    if apply:
        try:
            from ..db import SessionLocal

            db = SessionLocal()
            try:
                before = json.dumps(_state["applied"], sort_keys=True)
                applied = apply_to_twin(db)
                if json.dumps(applied, sort_keys=True) != before:
                    _reload_twin(db)
            finally:
                db.close()
        except Exception:  # noqa: BLE001
            log.exception("data folder: applying map layers to the twin failed")
    with _lock:
        _state["tree"] = tree_sig()
    return {**rep, "applied": list(_state["applied"])}


def _reload_twin(db) -> None:
    from sqlalchemy import select

    from ..models import Site
    from ..ops.world import registry

    site = next((s for s in db.scalars(select(Site)) if (s.assets or {}).get("source_folder") == _twin_folder()), None)
    if site is not None:
        try:
            registry().reload(site.id)
        except Exception:  # noqa: BLE001
            log.warning("data folder: twin reload failed", exc_info=True)


def start_watch() -> None:
    s = get_settings()
    if s.data_watch_s <= 0 or _watch["thread"] is not None:
        return

    def run():
        while not _watch["stop"]:
            time.sleep(s.data_watch_s)
            try:
                if tree_sig() != _state.get("tree"):
                    log.info("data folder changed: re-reading %s", root())
                    refresh()
            except Exception:  # noqa: BLE001
                log.exception("data folder watch failed")

    _watch["stop"] = False
    th = threading.Thread(target=run, name="datafolder-watch", daemon=True)
    _watch["thread"] = th
    th.start()


def stop_watch() -> None:
    _watch["stop"] = True
    _watch["thread"] = None


def default_root() -> Path:
    return REPO_ROOT / "pushkaralu_data"
