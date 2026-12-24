"""POC corridor layout: NH-16 (Vijayawada) → Outer Parking (OP) → APSRTC shuttle → Inner Parking (IP) → pedestrian corridor →
Gowthami riverfront holding areas → ghats. 

Indicative geometry (lon, lat) until the issued KML is loaded: the ghats, holding areas and Gowthami riverfront sector are
twin zones on the real river banks (seed); the NH, parking lots, shuttle routes, junctions and walking corridor
are placed here. Every feature can be replaced by a KML placemark of the same role (see import_kml)."""
import math
import re

from shapely.geometry import LineString, Point, Polygon, mapping
from shapely.ops import substring

from ..geo import to_xy, to_ll


def _rect(lon, lat, w_m, h_m, ang=0.0):
    x, y = to_xy(lon, lat)
    a = math.radians(ang)
    pts = []
    for dx, dy in ((-w_m / 2, -h_m / 2), (w_m / 2, -h_m / 2), (w_m / 2, h_m / 2), (-w_m / 2, h_m / 2)):
        rx, ry = dx * math.cos(a) - dy * math.sin(a), dx * math.sin(a) + dy * math.cos(a)
        pts.append(to_ll(x + rx, y + ry))
    return Polygon(pts)


DEFAULT = {
    # role: (name, geometry (lon/lat), extra)   – indicative positions on the real Rajamahendravaram street grid
    "nh_approach": ("NH-16 (Vijayawada) approach via Vemagiri – Bommuru (3 lanes)", LineString([(81.8160, 16.9480), (81.8070, 16.9650), (81.8010, 16.9765)]), {}),
    "op": ("Outer Parking (OP) – NH-16, Morampudi", _rect(81.8035, 16.9745, 720, 460, 60), {}),
    "j0": ("J0 – OP exit junction", Point(81.8000, 16.9790), {}),
    "j1": ("J1 – Morampudi junction (busy junction, NH-16 flyover)", Point(81.7975, 16.9860), {}),
    "j2": ("J2 – Kotipalli bus stand junction", Point(81.7800, 16.9940), {}),
    "j3": ("J3 – Bommuru link junction (alternate)", Point(81.7905, 16.9800), {}),
    "j4": ("J4 – Alcot Gardens junction (alternate)", Point(81.7835, 16.9890), {}),
    "ip": ("Inner Parking (IP) – Municipal Stadium / Kotipalli bus stand, pedestrian zone begins", _rect(81.7800, 16.9965, 420, 300, 20), {}),
    "shuttle_main": ("APSRTC shuttle route OP → IP (main, via J1)", LineString([(81.8010, 16.9780), (81.8000, 16.9790), (81.7975, 16.9860),
                                                                            (81.7900, 16.9905), (81.7800, 16.9940), (81.7795, 16.9955)]), {}),
    "shuttle_alt": ("APSRTC alternate route OP → IP (via J3, J4)", LineString([(81.8010, 16.9780), (81.8000, 16.9790), (81.7905, 16.9800),
                                                                             (81.7860, 16.9850), (81.7835, 16.9890), (81.7800, 16.9930), (81.7795, 16.9955)]), {}),
    "walk_in": ("Pedestrian corridor IP → Gowthami riverfront (one-way in)", LineString([(81.7785, 16.9958), (81.7770, 16.9952), (81.7758, 16.9947),
                                                                              (81.7746, 16.9941), (81.7736, 16.9937)]), {}),
    "walk_out": ("Egress corridor Gowthami riverfront → IP (one-way out)", LineString([(81.7762, 16.9906), (81.7772, 16.9914), (81.7782, 16.9925),
                                                                            (81.7790, 16.9938), (81.7796, 16.9950)]), {}),
    "fob": ("FOB over the Howrah–Chennai railway line", Point(81.7758, 16.9947), {}),
    "bridge_in": ("Railway under-bridge (in) – riverfront footway", Point(81.7746, 16.9941), {}),
    "bridge_out": ("Temporary pedestrian ramp (out)", Point(81.7782, 16.9925), {}),
    "gauge": ("Godavari Bridge gauge (rail bridge, Rajamahendravaram)", Point(81.7695, 16.9969), {}),
    "gangapur": ("Polavaram dam (≈ 40 km upstream)", Point(81.6560, 17.2470), {}),
}

# Way-points for road-following lines (routed on the OSM road network, see roads.py). Junction and crossing points are
# snapped onto the routed lines so markers sit on the carriageway.
HW, PRI = {"trunk", "motorway"}, {"primary", "secondary", "trunk"}
OP_EXIT, IP_GATE = (81.8000, 16.9790), (81.7795, 16.9955)
ROUTED = {
    "nh_approach": ([(81.8160, 16.9480), (81.8070, 16.9650), (81.8010, 16.9765)], "vehicle", HW),
    "shuttle_main": ([OP_EXIT, (81.7975, 16.9860), (81.7900, 16.9905), (81.7800, 16.9940), IP_GATE], "bus", PRI),
    "shuttle_alt": ([OP_EXIT, (81.7905, 16.9800), (81.7835, 16.9890), IP_GATE], "bus", PRI),
    "walk_in": ([(81.7785, 16.9958), (81.7758, 16.9947), (81.7736, 16.9937)], "walk", None),
    "walk_out": ([(81.7762, 16.9906), (81.7782, 16.9925), (81.7796, 16.9950)], "walk", None),
}
SNAP = {"j0": "shuttle_main", "j1": "shuttle_main", "j2": "shuttle_main", "j3": "shuttle_alt", "j4": "shuttle_alt",
        "fob": "walk_in", "bridge_in": "walk_in", "bridge_out": "walk_out"}
_ROUTED_CACHE = {}


def _routed():
    """Road-following geometry for the default lines and snapped junction points (cached; {} if no road data)."""
    if "v" in _ROUTED_CACHE:
        return _ROUTED_CACHE["v"]
    out = {}
    try:
        from . import roads
        for role, (wp, prof, pref) in ROUTED.items():
            g = roads.route(wp, prof, pref)
            if g is not None:
                out[role] = g
        for role, line in SNAP.items():
            if line in out:
                p = DEFAULT[role][1]
                q = out[line].interpolate(out[line].project(p))
                out[role] = Point(q.x, q.y)
    except Exception:
        out = {}
    _ROUTED_CACHE["v"] = out
    return out


# pedestrian cells along the inbound corridor: (id, name, length m, width m, anchor role for the map label)
WALK_CELLS = [("W1", "IP exit plaza (Stadium Road)", 300, 40), ("W2", "Stadium Road → railway line", 500, 30), ("W3", "FOB over the railway line", 120, 24),
              ("W4", "Railway line → riverfront", 250, 26), ("W5", "Railway under-bridge footway", 160, 22), ("W6", "Saraswathi riverfront road", 380, 26)]
EGRESS_CELLS = [("E1", "Ghat egress road (Gowthami)", 400, 26), ("E2", "Temporary pedestrian ramp", 150, 22), ("E3", "Kotipalli road → IP", 900, 26)]


def layout(world):
    """Current layout: defaults overridden by imported KML features (world.d['poc_layout'])."""
    R = _routed()
    out = {k: {"role": k, "name": n, "geom": R.get(k, g), **ex, **({"source": "road network"} if k in R else {})} for k, (n, g, ex) in DEFAULT.items()}
    for doc in world.d.get("poc_layout", {}).values():
        from shapely.geometry import shape
        out[doc["role"]] = {"role": doc["role"], "name": doc["name"], "geom": shape(doc["geometry"]), "source": doc.get("source", "KML"),
                            **({"file": doc["from_folder"]["file"]} if doc.get("from_folder") else {})}
    for v in out.values():
        v.setdefault("source", "indicative")
    return out


def length_m(geom):
    """Length in metres of a lon/lat line."""
    pts = [to_xy(x, y) for x, y in geom.coords]
    return LineString(pts).length


def geojson(world):
    L = layout(world)
    feats = []
    for k, v in L.items():
        feats.append({"type": "Feature", "geometry": mapping(v["geom"]), "properties": {"role": k, "name": v["name"], "source": v["source"], **({"file": v["file"]} if v.get("file") else {})}})
    # walking cells as segments of the corridor lines (so each cell can be drawn, coloured and located on the map)
    for role, cells in (("walk_in", WALK_CELLS), ("walk_out", EGRESS_CELLS)):
        line = LineString([to_xy(x, y) for x, y in L[role]["geom"].coords])
        tot = sum(c[2] for c in cells)
        a = 0.0
        for cid, name, ln, wd in cells:
            seg = substring(line, a / tot * line.length, (a + ln) / tot * line.length)
            a += ln
            feats.append({"type": "Feature", "geometry": mapping(LineString([to_ll(x, y) for x, y in seg.coords])),
                          "properties": {"role": "cell", "id": cid, "name": name, "width_m": wd}})
    r = river_ll()
    if r is not None:
        feats.append({"type": "Feature", "geometry": mapping(r), "properties": {"role": "river", "name": "Godavari (flow direction)"}})
    return {"type": "FeatureCollection", "features": feats}


def river_ll():
    """River bank line (lon/lat) from Kotilingala (upstream, north) down past the Saraswathi – Gowthami ghats, or None."""
    try:
        from ..realgeo import frame
        F = frame()
        return LineString([to_ll(x, y) for x, y in F.smooth.simplify(5).coords])
    except Exception:
        return None


def chainage(line_ll, lon, lat):
    """Metres along a lon/lat line to the point nearest (lon, lat); also the snapped point."""
    line = LineString([to_xy(x, y) for x, y in line_ll.coords])
    p = Point(to_xy(lon, lat))
    s = line.project(p)
    q = line.interpolate(s)
    return s, to_ll(q.x, q.y), p.distance(q)


ROLE_PATTERNS = [("op", r"outer\s*park|\bop\b"), ("ip", r"inner\s*park|\bip\b"), ("shuttle_main", r"shuttle|msrtc"), ("nh_approach", r"\bnh\b|mumbai.*(road|highway)"),
                 ("walk_in", r"pedestrian|walk"), ("j1", r"junction")]


def import_kml(text):
    """Placemarks from the issued KML: role by name (Outer Parking, Inner Parking, shuttle route, NH, pedestrian, junction).
    Holding areas / ghats are imported as zone outlines for comparison. Returns [(role, name, geometry)]."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(text)
    ns = {"k": root.tag.split("}")[0].strip("{")} if root.tag.startswith("{") else {}
    q = (lambda t: f"k:{t}") if ns else (lambda t: t)
    out = []
    for pm in root.iter(("{%s}Placemark" % ns["k"]) if ns else "Placemark"):
        name_el = pm.find(q("name"), ns)
        name = (name_el.text or "").strip() if name_el is not None else ""
        geom = None
        for tag, kind in (("Polygon", "poly"), ("LineString", "line"), ("Point", "pt")):
            el = next(pm.iter(("{%s}%s" % (ns["k"], tag)) if ns else tag), None)
            if el is None:
                continue
            c = next(el.iter(("{%s}coordinates" % ns["k"]) if ns else "coordinates"), None)
            if c is None or not c.text:
                continue
            pts = [tuple(map(float, p.split(",")[:2])) for p in c.text.split()]
            geom = Polygon(pts) if kind == "poly" and len(pts) >= 3 else LineString(pts) if kind == "line" and len(pts) >= 2 else Point(pts[0])
            break
        if geom is None:
            continue
        role = next((r for r, pat in ROLE_PATTERNS if re.search(pat, name, re.I)), None)
        if re.search(r"holding", name, re.I):
            role = "holding"
        elif re.search(r"ghat", name, re.I):
            role = "ghat"
        elif re.search(r"sadhugram", name, re.I):
            role = "sadhugram"
        out.append((role, name, geom))
    return out
