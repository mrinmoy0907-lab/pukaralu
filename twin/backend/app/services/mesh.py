"""3D mesh models from the data folders (drone / photogrammetry meshes, building or ghat models).

Accepted: glTF (.glb / .gltf with its .bin and textures) and Wavefront OBJ (.obj with its .mtl and textures).
Where the model sits on the map is taken from, in this order:

1. a sidecar file next to it, `<model>.json` (or `<model>.position.json`):
   {"lon": 81.767, "lat": 17.0068, "height_m": 12, "rotation_deg": 0, "scale": 1, "up": "z"}
   or {"crs": "EPSG:32644", "origin": [x, y, z]} when the model's coordinates are offsets from a projected origin;
2. a Bentley ContextCapture / iTwin Capture `metadata.xml` in the same or the parent folder (<SRS> and <SRSOrigin>);
3. an OBJ whose vertices are already projected coordinates (UTM): the portal finds the centre, re-centres a cached copy
   and uses the `.prj` next to it (else UTM 44 N).

Models without any of these are listed with the reason and not drawn. Model axes: metres, X east, Y north, Z up
(set "up": "y" in the sidecar for glTF files exported Y-up, the glTF default).
"""
import hashlib
import json
import logging
import os
import re

from ..config import DATA_DIR

log = logging.getLogger("pdt.mesh")

MESH_EXT = (".glb", ".gltf", ".obj")
MESH_SIDECARS = (".mtl", ".bin", ".jpg", ".jpeg", ".png", ".ktx2", ".webp")
CACHE = os.path.join(DATA_DIR, "mesh_cache")
_models = {}        # id -> meta (public part) + private "_file", "_dir"


def _id(rel):
    return hashlib.sha1(("mesh:" + rel.lower()).encode()).hexdigest()[:12]


def _crs_from_prj(path):
    prj = os.path.splitext(path)[0] + ".prj"
    if os.path.exists(prj):
        from pyproj import CRS
        with open(prj, encoding="utf-8", errors="replace") as f:
            return CRS.from_wkt(f.read())
    return None


def _to_ll(crs, x, y):
    from pyproj import CRS, Transformer
    t = Transformer.from_crs(CRS.from_user_input(crs), CRS.from_epsg(4326), always_xy=True)
    return t.transform(x, y)


def _sidecar(path):
    base = os.path.splitext(path)[0]
    for p in (base + ".position.json", base + ".json"):
        if os.path.exists(p) and not p.lower().endswith(".gltf"):
            try:
                with open(p, encoding="utf-8") as f:
                    return json.load(f)
            except ValueError as e:
                raise ValueError(f"{os.path.basename(p)} is not valid JSON: {e}")
    return None


def _metadata_xml(path):
    d = os.path.dirname(path)
    for p in (os.path.join(d, "metadata.xml"), os.path.join(os.path.dirname(d), "metadata.xml")):
        if os.path.exists(p):
            with open(p, encoding="utf-8", errors="replace") as f:
                s = f.read()
            srs = re.search(r"<SRS>\s*([^<]+?)\s*</SRS>", s)
            org = re.search(r"<SRSOrigin>\s*([^<]+?)\s*</SRSOrigin>", s)
            if srs:
                o = [float(v) for v in re.split(r"[,\s]+", org.group(1).strip())] if org else [0, 0, 0]
                return srs.group(1).replace("ENU:", "").strip(), (o + [0, 0, 0])[:3]
    return None


def _obj_bbox(path, limit=3_000_000):
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    n = 0
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                if len(p) < 4:
                    continue
                v = (float(p[1]), float(p[2]), float(p[3]))
                for i in range(3):
                    lo[i] = min(lo[i], v[i])
                    hi[i] = max(hi[i], v[i])
                n += 1
                if n >= limit:
                    break
    if not n:
        raise ValueError("The OBJ file has no vertices")
    return lo, hi, n


def _recentre_obj(path, cx, cy, cz, out):
    with open(path, "r", encoding="utf-8", errors="replace") as f, open(out, "w", encoding="utf-8") as o:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                o.write(f"v {float(p[1]) - cx:.4f} {float(p[2]) - cy:.4f} {float(p[3]) - cz:.4f}" + (" " + " ".join(p[4:]) if len(p) > 4 else "") + "\n")
            else:
                o.write(line)


def register(path, rel):
    """Place one model. Returns public meta; raises ValueError with a plain reason when it cannot be placed."""
    mid = _id(rel)
    ext = os.path.splitext(path)[1].lower()
    meta = {"id": mid, "name": os.path.splitext(os.path.basename(rel))[0].replace("_", " "), "path": rel, "format": ext[1:],
            "size_mb": round(os.path.getsize(path) / 1e6, 1), "rotation_deg": 0.0, "scale": 1.0, "up": "z" if ext == ".obj" else "y",
            "url": f"/api/models3d/{mid}/file/{os.path.basename(path)}"}
    file_path = path
    side = _sidecar(path)
    placed = None
    if side:
        meta["rotation_deg"] = float(side.get("rotation_deg", 0) or 0)
        meta["scale"] = float(side.get("scale", 1) or 1)
        meta["up"] = str(side.get("up", meta["up"])).lower()
        if "lon" in side and "lat" in side:
            placed = (float(side["lon"]), float(side["lat"]), float(side.get("height_m", 0) or 0), "position file")
        elif side.get("origin"):
            o = [float(v) for v in side["origin"]] + [0, 0, 0]
            lon, lat = _to_ll(side.get("crs", "EPSG:32644"), o[0], o[1])
            placed = (lon, lat, o[2], "position file")
    if not placed:
        mx = _metadata_xml(path)
        if mx:
            crs, o = mx
            if crs.upper().startswith("EPSG:") or crs.upper().startswith("PROJCS") or crs.upper().startswith("+PROJ"):
                lon, lat = _to_ll(crs, o[0], o[1])
                placed = (lon, lat, o[2], "metadata.xml")
                meta["up"] = "z"
    if not placed and ext == ".obj":
        lo, hi, n = _obj_bbox(path)
        cx, cy, cz = [(a + b) / 2 for a, b in zip(lo, hi)]
        if abs(cx) > 1e5 or abs(cy) > 1e5:
            crs = _crs_from_prj(path) or "EPSG:32644"
            lon, lat = _to_ll(crs, cx, cy)
            os.makedirs(CACHE, exist_ok=True)
            st = os.stat(path)
            out = os.path.join(CACHE, f"{mid}-{st.st_size}-{st.st_mtime_ns}.obj")
            if not os.path.exists(out):
                _recentre_obj(path, cx, cy, lo[2], out)
            file_path = out
            placed = (lon, lat, lo[2], "projected coordinates in the OBJ")
            meta["up"] = "z"
            meta["vertices"] = n
    if not placed:
        raise ValueError("Position unknown: add '<model>.json' with lon / lat (and height_m, rotation_deg), or the "
                         "ContextCapture metadata.xml, or export the OBJ in UTM coordinates")
    meta.update(lon=round(placed[0], 7), lat=round(placed[1], 7), height_m=round(placed[2], 2), placed_by=placed[3])
    mtl = None
    if ext == ".obj":
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f):
                if line.startswith("mtllib "):
                    mtl = line.split(None, 1)[1].strip()
                    break
                if i > 200:
                    break
    meta["mtl"] = f"/api/models3d/{mid}/file/{mtl}" if mtl and os.path.exists(os.path.join(os.path.dirname(path), mtl)) else None
    _models[mid] = dict(meta, _file=file_path, _dir=os.path.dirname(path), _main=os.path.basename(path))
    return meta


def keep_only(ids):
    for k in [k for k in _models if k not in ids]:
        _models.pop(k, None)


def listing():
    return [{k: v for k, v in m.items() if not k.startswith("_")} for m in _models.values()]


def file_for(mid, name):
    """A model file or one of its parts (textures, .mtl, .bin) – only from the model's own folder."""
    m = _models.get(mid)
    if not m:
        raise KeyError(mid)
    name = name.replace("\\", "/")
    if name == m["_main"]:
        return m["_file"]
    p = os.path.realpath(os.path.join(m["_dir"], name))
    if not p.startswith(os.path.realpath(m["_dir"]) + os.sep) or not os.path.isfile(p):
        raise KeyError(name)
    return p
