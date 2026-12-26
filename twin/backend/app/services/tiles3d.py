"""3D tile services: OGC / Cesium 3D Tiles (tileset.json – buildings, photogrammetry, city models) and quantized-mesh
terrain (layer.json).

Two kinds of source:
  * registered services – a tileset.json / layer.json URL added by the administrator (or the bundled sample);
  * local tilesets – a folder in the data folder (models_3d/ or terrain/) that holds tileset.json or layer.json.

The browser never talks to the tile host: the portal serves every file under /api/tiles3d/<id>/<path> – only paths
below the service's own folder – and keeps a disk cache, so the tiles also work offline once seen and there is no
cross-origin set-up on the tile host.
"""
import gzip
import hashlib
import json
import logging
import math
import os
import posixpath
import re
import threading
import urllib.parse
import urllib.request

from .. import db
from ..config import DATA_DIR

log = logging.getLogger("pdt.tiles3d")
CACHE = os.path.join(DATA_DIR, "tiles3d_cache")
MAX_BYTES = 128 * 1024 * 1024
ROOT_NAMES = ("tileset.json", "layer.json")
SAMPLE = {"id": "agi-hq", "name": "AGI HQ – sample 3D Tiles (Exton, USA)", "kind": "3dtiles",
          "url": "https://pelican-public.s3.amazonaws.com/3dtiles/agi-hq/tileset.json", "height_offset_m": 0, "sample": True}
_local = {}          # id -> {"id","name","kind","_dir","_root", …}
_info = {}           # id -> centre / version read from the root file


def _sid(s):
    return re.sub(r"[^a-z0-9-]+", "-", str(s).lower()).strip("-")[:40] or "tiles"


# ------------------------------------------------------------------------------------------------ registry
def services():
    d = {}
    try:
        d = db.load_kind("tiles3d")
    except Exception:
        pass
    if "agi-hq" not in d and not os.environ.get("PDT_TILES3D_NO_SAMPLE"):
        d["agi-hq"] = dict(SAMPLE)
    return d


def add_service(name, url, kind=None, height_offset_m=0, user=None):
    u = urllib.parse.urlparse(str(url or "").strip())
    if u.scheme not in ("http", "https") or not u.netloc:
        raise ValueError("Give the full http(s) address of tileset.json or layer.json")
    base = posixpath.basename(u.path).lower()
    kind = kind or ("quantized-mesh" if base == "layer.json" else "3dtiles")
    if kind not in ("3dtiles", "quantized-mesh"):
        raise ValueError("Kind must be 3dtiles or quantized-mesh")
    sid = _sid(name or posixpath.basename(posixpath.dirname(u.path)))
    s = {"id": sid, "name": (name or sid)[:120], "url": url.strip(), "kind": kind, "height_offset_m": float(height_offset_m or 0),
         "added_by": (user or {}).get("id") if isinstance(user, dict) else user}
    info = probe(s)                                       # fails here when the address is not a tileset
    db.save_doc("tiles3d", s)
    return dict(s, **info)


def remove_service(sid):
    if sid not in services():
        raise KeyError(sid)
    if sid == "agi-hq":
        db.save_doc("tiles3d", dict(SAMPLE, hidden=True))
    else:
        db.delete_doc("tiles3d", sid)
    _info.pop(sid, None)


def register_local(path, rel):
    """A tileset.json / layer.json inside the data folder: the whole folder is the service."""
    folder = os.path.dirname(path)
    sid = "local-" + hashlib.sha1(rel.lower().encode()).hexdigest()[:10]
    kind = "quantized-mesh" if os.path.basename(path).lower() == "layer.json" else "3dtiles"
    name = os.path.basename(folder) or rel
    _local[sid] = {"id": sid, "name": name, "kind": kind, "local": True, "rel": rel, "_dir": folder, "_root": os.path.basename(path),
                   "height_offset_m": 0}
    _info.pop(sid, None)
    try:
        info = probe(_local[sid])
    except Exception as e:
        _local.pop(sid, None)
        raise ValueError(f"Not a readable {kind} root: {e}")
    return dict(_local[sid], **info)


def keep_local(ids):
    for k in [k for k in _local if k not in ids]:
        _local.pop(k, None)


def get(sid):
    s = _local.get(sid) or services().get(sid)
    if not s or s.get("hidden"):
        raise KeyError(sid)
    return s


def listing():
    out = []
    for s in list(services().values()) + list(_local.values()):
        if s.get("hidden"):
            continue
        root = s["_root"] if s.get("local") else posixpath.basename(urllib.parse.urlparse(s["url"]).path)
        r = {k: v for k, v in s.items() if not k.startswith("_") and k != "url"}
        r["root"] = f"/api/tiles3d/{s['id']}/{root}"
        r["host"] = "data folder" if s.get("local") else urllib.parse.urlparse(s["url"]).netloc
        if s["id"] not in _info:                          # read the root once, in the background
            threading.Thread(target=safe_probe, args=(s,), daemon=True).start()
        r.update(_info.get(s["id"]) or {})
        out.append(r)
    return out


# ------------------------------------------------------------------------------------------------ fetching (+ disk cache)
def _safe(rel):
    rel = (rel or "").replace("\\", "/").lstrip("/")
    norm = posixpath.normpath(rel)
    if norm in (".", "") or norm.startswith("..") or "/../" in "/" + norm + "/" or ":" in norm.split("/")[0]:
        raise PermissionError("Path outside the tileset")
    return norm


def _decode(data, enc):
    if (enc or "").lower() == "gzip" or data[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(data)
        except OSError:
            return data
    return data


CTYPES = {".json": "application/json", ".b3dm": "application/octet-stream", ".i3dm": "application/octet-stream",
          ".pnts": "application/octet-stream", ".cmpt": "application/octet-stream", ".glb": "model/gltf-binary",
          ".gltf": "model/gltf+json", ".terrain": "application/vnd.quantized-mesh", ".subtree": "application/octet-stream",
          ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".ktx2": "image/ktx2", ".webp": "image/webp"}


def _ctype(rel, fallback="application/octet-stream"):
    return CTYPES.get(posixpath.splitext(rel.split("?")[0])[1].lower(), fallback)


def fetch(sid, rel, query="", accept=None, svc=None):
    """(bytes, content type) of one file of the service. Raises KeyError (unknown / missing) or PermissionError."""
    s = svc or get(sid)
    rel = _safe(rel)
    if s.get("local"):
        p = os.path.realpath(os.path.join(s["_dir"], rel))
        if not p.startswith(os.path.realpath(s["_dir"]) + os.sep) or not os.path.isfile(p):
            raise KeyError(rel)
        with open(p, "rb") as f:
            return _decode(f.read(), None), _ctype(rel)
    u = urllib.parse.urlparse(s["url"])
    base = urllib.parse.urlunparse((u.scheme, u.netloc, posixpath.dirname(u.path) + "/", "", "", ""))
    q = "&".join(x for x in (u.query if rel == posixpath.basename(u.path) else "", query) if x)   # keep e.g. an access token
    target = urllib.parse.urljoin(base, urllib.parse.quote(rel, safe="/-_.~")) + (("?" + q) if q else "")
    if not target.startswith(base):
        raise PermissionError("Path outside the tileset")
    key = hashlib.sha1(f"{target}|{accept or ''}".encode()).hexdigest()
    cp = os.path.join(CACHE, _sid(sid), key[:2], key)
    if os.path.exists(cp):
        with open(cp, "rb") as f:
            raw = f.read()
        ct, _, data = raw.partition(b"\n")
        return data, ct.decode() or _ctype(rel)
    hdr = {"User-Agent": "pushkaralu-twin/1.0", "Accept-Encoding": "gzip"}
    if accept:
        hdr["Accept"] = accept
    try:
        with urllib.request.urlopen(urllib.request.Request(target, headers=hdr), timeout=30) as r:
            data = r.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise PermissionError("Tile larger than the portal accepts")
            data = _decode(data, r.headers.get("Content-Encoding"))
            ct = (r.headers.get("Content-Type") or "").split(";")[0].strip()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise KeyError(rel)
        raise RuntimeError(f"Tile host answered HTTP {e.code}")
    if not ct or ct in ("binary/octet-stream", "application/octet-stream", "text/plain"):
        ct = _ctype(rel, ct or "application/octet-stream")
    try:
        os.makedirs(os.path.dirname(cp), exist_ok=True)
        with open(cp + ".tmp", "wb") as f:
            f.write(ct.encode() + b"\n" + data)
        os.replace(cp + ".tmp", cp)
    except OSError as e:  # pragma: no cover
        log.warning("tiles3d cache: %s", e)
    return data, ct


# ------------------------------------------------------------------------------------------------ where is it
def ecef_to_ll(x, y, z):
    a, f = 6378137.0, 1 / 298.257223563
    b, e2 = a * (1 - f), f * (2 - f)
    ep2 = (a * a - b * b) / (b * b)
    p = math.hypot(x, y)
    th = math.atan2(z * a, p * b)
    lat = math.atan2(z + ep2 * b * math.sin(th) ** 3, p - e2 * a * math.cos(th) ** 3)
    lon = math.atan2(y, x)
    n = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
    h = p / math.cos(lat) - n if abs(math.cos(lat)) > 1e-9 else abs(z) - b
    return math.degrees(lon), math.degrees(lat), h


def _centre(root):
    bv = root.get("boundingVolume") or {}
    t = root.get("transform")
    if bv.get("region"):
        w, s, e, n, lo, hi = bv["region"]
        return math.degrees((w + e) / 2), math.degrees((s + n) / 2), (lo + hi) / 2, round(math.degrees(n - s) * 111320)
    c, r = None, None
    if bv.get("box"):
        b = bv["box"]
        c = b[:3]
        r = math.sqrt(sum(v * v for v in (b[3] + b[6] + b[9], b[4] + b[7] + b[10], b[5] + b[8] + b[11])))
    elif bv.get("sphere"):
        c, r = bv["sphere"][:3], bv["sphere"][3]
    if c is None:
        return None
    if t and len(t) == 16:                                # column-major 4x4
        c = [t[0] * c[0] + t[4] * c[1] + t[8] * c[2] + t[12], t[1] * c[0] + t[5] * c[1] + t[9] * c[2] + t[13],
             t[2] * c[0] + t[6] * c[1] + t[10] * c[2] + t[14]]
    if math.sqrt(sum(v * v for v in c)) < 6.0e6:          # not earth-centred: no position on the globe
        return None
    lon, lat, h = ecef_to_ll(*c)
    return lon, lat, h, round(r or 0)


def probe(s):
    """Read the root file: version, centre and size (for 'go there'). Cached."""
    if s["id"] in _info:
        return _info[s["id"]]
    root = s["_root"] if s.get("local") else posixpath.basename(urllib.parse.urlparse(s["url"]).path)
    data, _ = fetch(s["id"], root, svc=s)
    js = json.loads(data)
    if s["kind"] == "quantized-mesh":
        if js.get("format") != "quantized-mesh-1.0" or not js.get("tiles"):
            raise ValueError("layer.json is not quantized-mesh-1.0")
        b = js.get("bounds") or [-180, -90, 180, 90]
        info = {"version": js.get("version"), "lon": (b[0] + b[2]) / 2, "lat": (b[1] + b[3]) / 2, "bounds": b,
                "maxzoom": js.get("maxzoom"), "attribution": js.get("attribution")}
    else:
        if not isinstance(js.get("root"), dict) or "asset" not in js:
            raise ValueError("tileset.json has no asset / root")
        c = _centre(js["root"])
        info = {"version": (js.get("asset") or {}).get("version"), "geometric_error": js.get("geometricError"),
                "georeferenced": bool(c)}
        if c:
            info.update(lon=round(c[0], 7), lat=round(c[1], 7), height_m=round(c[2], 1), radius_m=c[3])
    _info[s["id"]] = info
    return info


def safe_probe(s):
    try:
        return probe(s)
    except Exception as e:
        return {"error": str(e)[:200]}
