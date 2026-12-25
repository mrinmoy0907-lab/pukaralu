"""Map layers from the data folders → the live twin.

When a file in pushkaralu_data/map_layers is added, changed or removed, the twin picks it up on the next engine tick:

* Corridor (M0 / M1 / M2): a feature named like a corridor element replaces the indicative geometry – Outer / Inner
  Parking (polygon), APSRTC shuttle route and its alternate, NH approach, walking route in / out (lines), junctions
  J0–J4, FOB and river crossings (points). The corridor model is rebuilt on the new layout.
* Zones: a polygon in holding_areas, ghats_river or parking whose name matches a twin zone (or parking lot) replaces its
  outline; areas, safe capacity, cameras over it and the M0 chain are recalculated. A polygon with no match becomes
  a Draft zone, which the zone in-charge confirms in Zone Management before it counts.
* Removing the file puts the original outline back (and drops drafts nobody confirmed).

Matching is by name only, so a file never moves something it does not name. What was applied is kept in
world.folder_twin and shown on the Data Folders page."""
import difflib
import hashlib
import json
import logging
import re

from shapely.geometry import LineString, Point, mapping, shape

log = logging.getLogger("pdt.inbox")

ZONE_PURPOSES = {"holding_areas": "holding", "ghats_river": "ghat", "parking": "parking"}
CORRIDOR_PURPOSES = ("parking", "roads_routes", "holding_areas", "ghats_river", "other", "boundaries")
# role, geometry kind, name pattern (first match wins; the more specific patterns come first)
ROLES = [
    ("op", "poly", r"outer\s*park|\bop\b"),
    ("ip", "poly", r"inner\s*park|\bip\b"),
    ("shuttle_alt", "line", r"(shuttle|msrtc|bus).*(alt|alternate|diversion)|(alt|alternate).*(shuttle|msrtc|bus)"),
    ("shuttle_main", "line", r"shuttle|msrtc|bus\s*route"),
    ("nh_approach", "line", r"\bnh\b|national\s*highway|mumbai.*(road|highway|approach)"),
    ("walk_out", "line", r"egress|walk(ing)?\s*out|exit\s*(route|corridor)|pedestrian.*out"),
    ("walk_in", "line", r"pedestrian|walk(ing)?\s*(in|route|corridor)|footpath|ingress"),
    ("fob", "pt", r"\bfob\b|foot\s*over\s*bridge"),
    ("bridge_out", "pt", r"pontoon|crossing.*out"),
    ("bridge_in", "pt", r"river\s*crossing|bridge\s*footway|crossing.*in"),
]
JUNCTION = re.compile(r"\bj\s*-?\s*([0-4])\b|junction\s*([0-4])\b", re.I)
GENERIC = re.compile(r"\b(ghat|ghats|holding|area|parking|lot|zone|the|of|and|sector|maidan|kund)\b", re.I)


def _kind(g):
    t = g.geom_type
    return "poly" if "Polygon" in t else "line" if "LineString" in t else "pt"


def _name(p):
    for k in ("name", "Name", "NAME"):
        if p.get(k):
            return str(p[k]).strip()
    # survey shapefiles carry the city / district in a *_Name column too: that is where the feature is, not what it is
    for k, v in p.items():
        if (not k.startswith("_") and re.search(r"name|title|label|desc", k, re.I) and v
                and not re.search(r"city|district|mandal|village|state|ward", k, re.I)):
            return str(v).strip()
    return ""


RIVER = re.compile(r"\b(river|nadi|godavari|water\s*body|river\s*edge)\b", re.I)


def corridor_role(name, kind):
    m = JUNCTION.search(name)
    if m and kind == "pt":
        return f"j{m.group(1) or m.group(2)}"
    for role, k, pat in ROLES:
        if k == kind and re.search(pat, name, re.I):
            return role
    return None


def _norm(s):
    s = re.sub(r"\(.*?\)", " ", s.lower())
    s = GENERIC.sub(" ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def match_zone(name, cands):
    """Twin zone / parking lot this name refers to: its id in the name ('HA-S1', 'P2'), the same name, or a close one."""
    low = name.lower()
    for c in cands:
        cid = c["id"].lower()
        if re.search(r"(?<![a-z0-9])" + re.escape(cid) + r"(?![a-z0-9])", low) or re.search(r"(?<![a-z0-9])" + re.escape(cid.replace("-", " ")) + r"(?![a-z0-9])", low):
            return c, 1.0
    n = _norm(name)
    if not n:
        return None, 0.0
    best, score = None, 0.0
    for c in cands:
        full = c["name"].lower()
        if full == low:
            return c, 1.0
        cn = _norm(c["name"])
        if not cn:
            continue
        r = difflib.SequenceMatcher(None, n, cn).ratio()
        if r > score:
            best, score = c, r
    return (best, score) if score >= 0.8 else (None, score)


def _features():
    """(layer meta, feature, shapely lon/lat geometry, name) for every named feature in the map-layer folders."""
    from . import inbox
    out = []
    for m in inbox.layers():
        if m.get("purpose") not in CORRIDOR_PURPOSES + tuple(ZONE_PURPOSES):
            continue
        if m.get("big"):
            continue                      # building / utility networks: shown on the map, not matched one by one
        try:
            fc = inbox.layer(m["id"])
        except KeyError:
            continue
        for i, f in enumerate(fc.get("features", [])):
            nm = _name(f.get("properties") or {})
            if not nm or not f.get("geometry"):
                continue
            try:
                g = shape(f["geometry"])
            except Exception:
                continue
            if g.is_empty:
                continue
            import shapely
            g = shapely.force_2d(g)
            out.append((m, i, g, nm))
    return out


def _merge_same_name(feats):
    """Polygons of one file with the same name (a ghat surveyed as two parts) form one outline."""
    import shapely
    out, groups = [], {}
    for m, i, g, nm in feats:
        if m.get("purpose") in ZONE_PURPOSES and "Polygon" in g.geom_type:
            key = (m["id"], nm.strip().lower())
            if key in groups:
                k = groups[key]
                out[k] = (out[k][0], out[k][1], shapely.union_all([out[k][2], g.buffer(0)]), out[k][3])
                continue
            groups[key] = len(out)
        out.append((m, i, g, nm))
    return out


def _poly(g):
    g = g.buffer(0)
    if g.geom_type == "MultiPolygon":
        g = max(g.geoms, key=lambda p: p.area)
    return g


def _line(g):
    if g.geom_type == "MultiLineString":
        from shapely.ops import linemerge
        g = linemerge(g)
        if g.geom_type == "MultiLineString":
            g = max(g.geoms, key=lambda p: p.length)
    return LineString([c[:2] for c in g.coords])


def _h(geom):
    return hashlib.sha1(json.dumps(geom, sort_keys=True).encode()).hexdigest()[:12]


def apply(world):
    """Bring the twin in line with the map-layer folders. Returns the report (also kept as world.folder_twin)."""
    from ..geo import from_gj, gj
    from ..api.planning import recalc, _rebuild_runtime, _validate_zone
    from ..poc import chain as CH
    w = world
    rep = {"corridor": [], "zones": [], "parking": [], "drafts": [], "restored": [], "skipped": []}
    feats = _merge_same_name(_features())
    seen_roles, seen_zones, seen_parking, seen_drafts = set(), set(), set(), set()
    corridor_changed, zones_changed, poc_zone_changed = False, False, False
    zcands = [z for z in w.d["zones"].values() if z.get("status") != "Retired" and z.get("source") != "data folder"]
    pcands = list(w.d.get("parking", {}).values())

    for m, i, g, nm in feats:
        kind = _kind(g)
        src = {"file": m["path"], "layer": m["id"], "feature": nm}
        # 1 corridor elements
        role = corridor_role(nm, kind) if m["purpose"] in CORRIDOR_PURPOSES else None
        if role and role not in seen_roles:
            geom = _poly(g) if kind == "poly" else _line(g) if kind == "line" else Point(g.coords[0][:2]) if g.geom_type == "Point" else g.centroid
            doc = {"id": role, "role": role, "name": nm, "geometry": mapping(geom), "source": "Data folder", "from_folder": src}
            old = w.d.get("poc_layout", {}).get(role)
            if not old or _h(old.get("geometry")) != _h(doc["geometry"]) or old.get("name") != nm:
                w.d.setdefault("poc_layout", {})[role] = doc
                w.save("poc_layout", doc)
                corridor_changed = True
            seen_roles.add(role)
            rep["corridor"].append({"role": role, "name": nm, **src})
            continue
        if kind != "poly" or m["purpose"] not in ZONE_PURPOSES:
            continue
        # 2 parking lots
        if m["purpose"] == "parking":
            p, sc = match_zone(nm, pcands)
            if p and p["id"] not in seen_parking:
                geom = gj(from_gj(mapping(_poly(g))))
                if _h(p.get("geometry")) != _h(geom):
                    p.setdefault("geometry_orig", p["geometry"])
                    p["geometry"] = geom
                    p["from_folder"] = src
                    w.save("parking", p)
                seen_parking.add(p["id"])
                rep["parking"].append({"id": p["id"], "name": p["name"], **src})
            elif not p:
                rep["skipped"].append({**src, "why": "No parking lot of the twin has this name"})
            continue
        # 3 twin zones (holding areas, ghats)
        z, sc = match_zone(nm, zcands)
        if z and z["id"] not in seen_zones:
            seen_zones.add(z["id"])
            try:
                newg = _validate_zone(w, {"name": z["name"], "type": z["type"], "owner_dept": z.get("owner_dept") or "Police",
                                          "geometry": mapping(_poly(g)), "options": {"snap_roads": False}}, z["id"], issues=[])
            except Exception as e:
                rep["skipped"].append({**src, "why": f"{z['name']}: {getattr(e, 'detail', e)}"})
                continue
            if newg.is_empty or newg.area < 50:
                rep["skipped"].append({**src, "why": f"{z['name']}: nothing left after removing water and neighbouring zones"})
                continue
            geom = gj(newg)
            if _h(z.get("geometry")) != _h(geom):
                z.setdefault("geometry_orig", z["geometry"])
                z["geometry"] = geom
                z["from_folder"] = src
                z.setdefault("history", []).append({"time": w.iso(), "by": "data folder", "action": f"Outline from {m['path']}"})
                recalc(w, z)
                w.save("zones", z)
                zones_changed = True
                poc_zone_changed |= z["id"] in CH.GHATS + CH.HOLDING + [CH.SECTOR]
            rep["zones"].append({"id": z["id"], "name": z["name"], "net_area_m2": z.get("net_area_m2"), **src})
            continue
        if m["purpose"] == "parking":
            continue
        if RIVER.search(nm):
            rep["skipped"].append({**src, "why": "River / water outline – shown on the map, not a crowd zone"})
            continue
        # 4 new outline → Draft zone for the zone in-charge to confirm
        did = "Z-DF-" + hashlib.sha1(f"{m['path']}#{i}".encode()).hexdigest()[:5].upper()
        seen_drafts.add(did)
        ex = w.d["zones"].get(did)
        if ex is None:
            try:
                ztype = ZONE_PURPOSES[m["purpose"]]
                newg = _validate_zone(w, {"name": nm, "type": ztype, "owner_dept": "Police", "geometry": mapping(_poly(g)),
                                          "options": {"snap_roads": False}}, did, issues=[])
            except Exception as e:
                rep["skipped"].append({**src, "why": str(getattr(e, "detail", e))})
                continue
            if newg.is_empty or newg.area < 50:
                rep["skipped"].append({**src, "why": "Nothing left after removing water and the zones it overlaps"})
                continue
            zid_at = w.zone_at(*newg.centroid.coords[0])
            ex = {"id": did, "name": nm, "type": ztype, "owner_dept": "Police", "parent": None,
                  "aoi": w.d["zones"][zid_at]["aoi"] if zid_at else "AOI-1", "geometry": gj(newg), "base_peak": 0.8, "status": "Draft",
                  "valid_from": None, "valid_to": None, "capacity": None, "source": "data folder", "from_folder": src, "created_by": "data folder",
                  "description": f"From the data folder file {m['path']}", "history": [{"time": w.iso(), "by": "data folder", "action": f"Drawn from {m['path']} (Draft)"}]}
            recalc(w, ex)
            w.save("zones", ex)
            zones_changed = True
        rep["drafts"].append({"id": did, "name": nm, "status": ex.get("status"), **src})

    # 5 files removed → original outlines back, unconfirmed drafts dropped, corridor back to the default
    for role, doc in list(w.d.get("poc_layout", {}).items()):
        if doc.get("source") == "Data folder" and role not in seen_roles:
            w.d["poc_layout"].pop(role)
            w.remove("poc_layout", role)
            corridor_changed = True
            rep["restored"].append({"what": f"Corridor: {doc['name']}"})
    for z in list(w.d["zones"].values()):
        if z.get("from_folder") and z.get("source") != "data folder" and z["id"] not in seen_zones and z.get("geometry_orig"):
            z["geometry"] = z.pop("geometry_orig")
            z.pop("from_folder", None)
            z.setdefault("history", []).append({"time": w.iso(), "by": "data folder", "action": "Original outline restored (file removed)"})
            recalc(w, z)
            w.save("zones", z)
            zones_changed = True
            poc_zone_changed |= z["id"] in CH.GHATS + CH.HOLDING + [CH.SECTOR]
            rep["restored"].append({"what": z["name"]})
        elif z.get("source") == "data folder" and z["id"] not in seen_drafts and z.get("status") in ("Draft", "Review"):
            w.remove("zones", z["id"])
            for d in (w.zone_state, w.truth, getattr(w, "holding_occ", {})):
                d.pop(z["id"], None)
            rep["restored"].append({"what": f"Draft {z['name']} removed"})
    for p in w.d.get("parking", {}).values():
        if p.get("from_folder") and p["id"] not in seen_parking and p.get("geometry_orig"):
            p["geometry"] = p.pop("geometry_orig")
            p.pop("from_folder", None)
            w.save("parking", p)
            rep["restored"].append({"what": p["name"]})

    if zones_changed or any(r["what"].startswith("Draft") for r in rep["restored"]):
        _rebuild_runtime(w)
    rebuilt = False
    if corridor_changed or poc_zone_changed:
        try:
            from ..poc import m0
            ctl = dict(getattr(getattr(w, "poc_chain", None), "controls", {}) or {})
            m0.init(w)
            for k in ("alt_share", "nh_hold", "pause_ip", "pause_holding", "halt_shuttles"):
                if k in ctl:
                    w.poc_chain.controls[k] = ctl[k]
            rebuilt = True
        except Exception:
            log.exception("corridor model could not be rebuilt from the data folders")
            rep["skipped"].append({"file": "-", "feature": "corridor", "why": "The corridor model could not be rebuilt on this layout; the previous one keeps running"})
    rep.update(at=w.iso(), corridor_rebuilt=rebuilt, changed=bool(corridor_changed or zones_changed or rep["restored"]))
    w.folder_twin = rep
    if rep["changed"]:
        parts = [f"{len(rep['corridor'])} corridor element(s)" if rep["corridor"] else "", f"{len(rep['zones'])} zone outline(s)" if rep["zones"] else "",
                 f"{len(rep['drafts'])} new draft zone(s)" if rep["drafts"] else "", f"{len(rep['restored'])} restored" if rep["restored"] else ""]
        log.info("data folders → twin: %s", ", ".join(p for p in parts if p))
    return rep


def used_by_layer(rep):
    """layer id → plain list of what the twin uses from it (for the Data Folders page)."""
    out = {}
    nice = {"op": "Corridor Outer Parking", "ip": "Corridor Inner Parking", "shuttle_main": "Corridor shuttle route", "shuttle_alt": "Corridor alternate shuttle route",
            "nh_approach": "Corridor NH approach", "walk_in": "Corridor walking route in", "walk_out": "Corridor walking route out", "fob": "Corridor FOB",
            "bridge_in": "Corridor river crossing (in)", "bridge_out": "Corridor river crossing (out)"}
    for r in (rep or {}).get("corridor", []):
        out.setdefault(r["layer"], []).append(nice.get(r["role"], f"Corridor junction {r['role'].upper()}"))
    for r in (rep or {}).get("zones", []):
        out.setdefault(r["layer"], []).append(f"Zone {r['name']}")
    for r in (rep or {}).get("parking", []):
        out.setdefault(r["layer"], []).append(f"Parking {r['name']}")
    for r in (rep or {}).get("drafts", []):
        out.setdefault(r["layer"], []).append(f"Draft zone {r['name']}")
    return out
