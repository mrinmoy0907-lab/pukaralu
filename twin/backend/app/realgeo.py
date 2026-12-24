"""Real base geometry for the twin from bundled open data (Overture Maps release of OpenStreetMap, Google Open Buildings and
Microsoft building footprints – see app/data/real and tools/fetch_real_data.py).

Real: river and kund water, Godavari centreline, buildings (footprints), roads / lanes / footpaths and their topology,
named temples, ghats, hospitals and parking. Indicative (SIM) until GPMA shares its layouts: zone boundaries (drawn on
the real banks), gates, camera positions, steps / water-edge strips, holding areas, queue complex lanes.
All geometry is in the local analysis plane (EPSG:32644 with the Pushkar Ghat false origin)."""
import gzip
import json
import math
import os
from functools import lru_cache

import networkx as nx
import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, box, shape
from shapely.ops import linemerge, substring, unary_union

from .geo import geom_to_xy, to_xy
from .config import sim_date

DATA = os.path.join(os.path.dirname(__file__), "data", "real")
ATTRIBUTION = "© OpenStreetMap contributors · Overture Maps Foundation · Google Open Buildings (CC BY 4.0) · Microsoft ML Building Footprints (ODbL)"


def available():
    return all(os.path.exists(os.path.join(DATA, f"{a}.json.gz")) for a in ("aoi1", "aoi2"))


@lru_cache(maxsize=2)
def load(aoi):
    with gzip.open(os.path.join(DATA, f"{aoi}.json.gz"), "rt", encoding="utf-8") as f:
        raw = json.load(f)
    out = {"release": raw.get("release"), "attribution": raw.get("attribution")}
    for k, feats in raw.items():
        if isinstance(feats, list) and k != "bbox":
            out[k] = [(geom_to_xy(shape(f["geometry"])), f["properties"]) for f in feats]
    return out


def place(aoi, pattern, near=None):
    """Named real place (regex on the name) – nearest to `near` (xy) when several match."""
    import re
    c = [(g, p) for g, p in load(aoi)["place"] if re.search(pattern, p.get("name", ""), re.I)]
    if not c:
        return None
    if near is not None:
        c.sort(key=lambda gp: gp[0].distance(Point(near)))
    return c[0][0]


# ------------------------------------------------------------------------------------------------ river frame (AOI-1)
class RiverFrame:
    """Chainage s (m, 0 = Pushkar Ghat, + downstream) and offset d (m, + = landward on the city bank, - = into the river) along
    the real Godavari bank at Rajamahendravaram. The river is ~3-4 km wide here, so the frame follows the mapped city-bank
    edge of the river polygon instead of the centreline."""

    def __init__(self):
        d = load("aoi1")
        anchor = place("aoi1", r"^Pushkarala Revu$") or Point(to_xy(81.76716, 17.00682))
        river = unary_union([g for g, p in d["water"] if p.get("subtype") == "river" and g.geom_type in ("Polygon", "MultiPolygon")])
        clip = anchor.buffer(3200)
        rings = [r for poly in getattr(river, "geoms", [river]) for r in [poly.exterior, *poly.interiors]]
        edge = unary_union([r.intersection(clip) for r in rings])
        parts = [p for p in getattr(linemerge(edge) if edge.geom_type != "LineString" else edge, "geoms", [edge]) if p.geom_type == "LineString"]
        bank = min(parts, key=lambda ln: ln.distance(anchor) - 1e-4 * ln.length)          # mainland city bank (not a lanka)
        cs = list(bank.coords)
        if cs[0][1] < cs[-1][1]:                                                         # orient north -> south (= downstream)
            cs = cs[::-1]
        full = LineString(cs)
        s0 = full.project(anchor)
        self.line = substring(full, max(0, s0 - 2300), min(full.length, s0 + 2600))
        sm = self.line.simplify(20)
        self.smooth = LineString(_chaikin(list(sm.coords), 3))
        self.kund = anchor.buffer(25)            # reference point of the frame (name kept for compatibility)
        self.river = river

    def s_of(self, pt):
        return self.smooth.project(Point(pt)) - self.smooth.project(self.kund.centroid)

    def P(self, s, d):
        L = self.smooth
        base = L.project(self.kund.centroid)
        a, b = L.interpolate(base + s - 3), L.interpolate(base + s + 3)
        dx, dy = b.x - a.x, b.y - a.y
        n = math.hypot(dx, dy) or 1
        c = L.interpolate(base + s)
        return (c.x - dy / n * d, c.y + dx / n * d)

    def tangent_deg(self, s):
        a, b = self.P(s - 3, 0), self.P(s + 3, 0)
        return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))

    def side_of(self, pt):
        s = self.s_of(pt)
        a, b = self.P(s - 3, 0), self.P(s + 3, 0)
        return 1 if (b[0] - a[0]) * (pt[1] - a[1]) - (b[1] - a[1]) * (pt[0] - a[0]) > 0 else -1

    def section(self, s0, s1, side, depth=600):
        """Region on one bank between chainages s0..s1 (perpendicular cuts), up to `depth` m from the centreline."""
        n = max(3, int(abs(s1 - s0) / 8) + 1)
        ss = np.linspace(s0, s1, n)
        near = [self.P(s, side * 0.5) for s in ss]
        far = [self.P(s, side * depth) for s in ss[::-1]]
        return Polygon(near + far).buffer(0)


def _chaikin(pts, it):
    for _ in range(it):
        out = [pts[0]]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            out += [(0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1), (0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1)]
        out.append(pts[-1])
        pts = out
    return pts


@lru_cache(maxsize=1)
def frame():
    return RiverFrame()


# ------------------------------------------------------------------------------------------------ helpers
WATER_TYPES = ("river", "water", "lake", "pond", "reservoir", "canal")
ROAD = {  # class: (width m, vehicle, free km/h)
    "motorway": (16, True, 50), "trunk": (14, True, 40), "primary": (12, True, 35), "secondary": (10, True, 30),
    "tertiary": (8, True, 25), "residential": (6, True, 20), "unclassified": (5, True, 18), "living_street": (5, True, 15),
    "service": (4, True, 15), "unknown": (4, False, 0), "pedestrian": (6, False, 0), "footway": (3, False, 0),
    "path": (2.5, False, 0), "steps": (3, False, 0), "track": (3, False, 0), "cycleway": (2.5, False, 0)}


def _water(aoi, clip):
    d = load(aoi)
    polys = [g for g, p in d["water"] if g.geom_type in ("Polygon", "MultiPolygon") and p.get("subtype") in WATER_TYPES
             and g.intersects(clip)]
    return polys


def _band(water, d0, d1):
    return water.buffer(d1, quad_segs=6).difference(water.buffer(d0, quad_segs=6) if d0 > 0 else water)


def _rect_on(pt, w, h, ang):
    from shapely.affinity import rotate
    r = box(pt[0] - w / 2, pt[1] - h / 2, pt[0] + w / 2, pt[1] + h / 2)
    return rotate(r, ang, origin=pt)


def _height(p, area, key):
    if p.get("height"):
        return round(float(p["height"]), 1), int(p.get("num_floors") or max(1, round(float(p["height"]) / 3.3))), "source"
    if p.get("num_floors"):
        return round(int(p["num_floors"]) * 3.3, 1), int(p["num_floors"]), "levels"
    h = (hash(key) & 0xFFFF) / 0xFFFF                     # deterministic per footprint
    floors = (1 + round(h)) if area < 60 else (2 + round(h)) if area < 150 else (3 + round(h)) if area < 450 else (4 + round(2 * h))
    return round(floors * 3.3, 1), floors, "estimated"


def _graph(aoi, clip, prefix, nodes, edges, rng):
    """Walking + vehicle network from Overture segments split at their connectors (largest connected component kept)."""
    d = load(aoi)
    loc, raw = {}, []
    for g, p in d["segment"]:
        if p.get("subtype") != "road" or g.geom_type != "LineString" or not g.intersects(clip):
            continue
        cls = p.get("class", "unknown")
        width, veh, kmh = ROAD.get(cls, ROAD["unknown"])
        cons = sorted(p.get("connectors") or [], key=lambda c: c[1])
        if len(cons) < 2:
            continue
        for (ca, ta), (cb, tb) in zip(cons, cons[1:]):
            if tb - ta <= 1e-6:
                continue
            seg = substring(g, ta, tb, normalized=True)
            if seg.length < 0.5:
                continue
            loc.setdefault(ca, seg.coords[0])
            loc.setdefault(cb, seg.coords[-1])
            bridge = "is_bridge" in (p.get("flags") or [])
            raw.append((ca, cb, seg, cls, width, veh, kmh, p.get("name") or f"{cls.replace('_', ' ').title()} lane" if not veh else p.get("name") or f"{cls.title()} road", bridge))
    G = nx.Graph()
    for ca, cb, seg, *_ in raw:
        G.add_edge(ca, cb)
    keep = max(nx.connected_components(G), key=len)
    ids = {}
    for c in keep:
        if not clip.buffer(150).contains(Point(loc[c])):
            continue
        ids[c] = f"{prefix}{len(ids) + 1}"
        nodes[ids[c]] = {"id": ids[c], "x": round(loc[c][0], 2), "y": round(loc[c][1], 2), "aoi": "AOI-1" if prefix == "N" else "AOI-2"}
    for ca, cb, seg, cls, width, veh, kmh, name, bridge in raw:
        if ca in ids and cb in ids and ids[ca] != ids[cb]:
            edges.append({"id": f"E{len(edges) + 1}", "a": ids[ca], "b": ids[cb], "length": round(seg.length, 1), "width": width,
                          "vehicle": veh, "pedestrian": cls not in ("motorway",), "name": name, "kind": "bridge" if bridge else ("road" if veh else "lane"),
                          "free_speed_kmh": kmh, "class": cls, "geometry_xy": [[round(x, 2), round(y, 2)] for x, y in seg.coords]})
    _largest_component(nodes, edges, prefix)


def _largest_component(nodes, edges, prefix):
    G = nx.Graph()
    G.add_edges_from((e["a"], e["b"]) for e in edges if e["a"].startswith(prefix))
    if not G.number_of_nodes():
        return
    keep = max(nx.connected_components(G), key=len)
    for nid in [n for n in nodes if n.startswith(prefix) and n not in keep]:
        nodes.pop(nid)
    edges[:] = [e for e in edges if not e["a"].startswith(prefix) or (e["a"] in keep and e["b"] in keep)]


def _add_edge(nodes, edges, a, b, width, vehicle, name, kind="lane", kmh=0):
    na, nb = nodes[a], nodes[b]
    edges.append({"id": f"E{len(edges) + 1}", "a": a, "b": b, "length": round(math.hypot(na["x"] - nb["x"], na["y"] - nb["y"]), 1),
                  "width": width, "vehicle": vehicle, "pedestrian": True, "name": name, "kind": kind, "free_speed_kmh": kmh})


def _nearest(nodes, pt, prefix=None, vehicle_ids=None):
    best, bd = None, 1e18
    for nid, n in nodes.items():
        if prefix and not nid.startswith(prefix):
            continue
        if vehicle_ids is not None and nid not in vehicle_ids:
            continue
        dd = (n["x"] - pt[0]) ** 2 + (n["y"] - pt[1]) ** 2
        if dd < bd:
            best, bd = nid, dd
    return best


def _path_line(nodes, edges, a, b):
    G = nx.Graph()
    for e in edges:
        G.add_edge(e["a"], e["b"], w=e["length"])
    p = nx.shortest_path(G, a, b, weight="w")
    return LineString([(nodes[n]["x"], nodes[n]["y"]) for n in p])


# ------------------------------------------------------------------------------------------------ layout (indicative)
# Bank zones on the city bank: (id, sides (+1 = landward), s0, s1, band from the water edge d0..d1 m)
BANK = [
    ("Z-PD", (1,), -460, -150, 0, 45), ("Z-PG", (1,), -150, 260, 0, 45), ("Z-LR", (1,), 260, 440, 0, 45),
    ("Z-MK", (1,), 440, 640, 0, 45), ("Z-VG", (1,), 680, 900, 0, 45), ("Z-KB", (1,), -1250, -980, 0, 45),
    ("Z-KT", (1,), -1960, -1620, 0, 45), ("H-1", (1,), -760, -480, 0, 70), ("H-2", (1,), -1600, -1300, 10, 100),
    ("Z-PE", (1,), -150, 260, 45, 100), ("Z-KO", (1,), -460, 440, 100, 260), ("Z-MR", (1,), 440, 1140, 45, 230),
    ("Z-NB", (1,), -1960, -480, 45, 230),
    # PoC corridor: Saraswathi - Ayyappa - Gowthami ghats with their holding areas and the sector behind them (indicative)
    ("Z-SR", (1,), 1480, 1720, 0, 45), ("Z-AY", (1,), 1760, 1960, 0, 45), ("Z-GW", (1,), 2000, 2300, 0, 50),
    ("HA-S1", (1,), 1480, 1960, 62, 190), ("HA-S2", (1,), 2000, 2300, 66, 200), ("HA-S3", (1,), 1150, 1440, 25, 170),
    ("Z-GS", (1,), 1480, 2300, 205, 420),
]


def geometry(meta, rng):
    """Real-geometry twin. `meta`: {zone_id: (name, type, owner, parent, aoi, base_peak)}. Returns the geometry bundle seed.py assembles."""
    F = frame()
    nodes, edges = {}, []
    out = {"source": "REAL", "attribution": ATTRIBUTION, "release": load("aoi1").get("release")}

    # ---------------- AOI-1 water and zones
    clip1 = F.line.buffer(1300)
    wpolys = _water("aoi1", clip1)
    water1 = unary_union(wpolys).buffer(0)                                # mapped river polygon (bank edge = frame line)
    water1 = water1.intersection(clip1)
    ram_kund = F.kund
    zones, done = [], Polygon()
    kalaram = place("aoi1", r"^Sri Markandeya|^Markandeya")
    for zid, sides, s0, s1, d0, d1 in BANK:
        reg = unary_union([F.section(s0, s1, sd) for sd in sides])
        g = _band(water1, d0, d1).intersection(reg)
        if zid in ("Z-KO", "Z-MR") and kalaram is not None:
            g = g.difference(kalaram.buffer(75))
        g = _clean(g.difference(done))
        if d0 == 0 and g.geom_type == "MultiPolygon":         # ghat: only the pieces on the water edge
            g = unary_union([q for q in g.geoms if q.distance(water1) < 1]) or g
        zones.append(_zone(meta, zid, g, sides=sides, s=(s0, s1), band=(d0, d1)))
        done = done.union(g)
    if kalaram is not None:
        g = _clean(kalaram.buffer(75).difference(done).difference(water1)).difference(done.buffer(0.5))
        zones.append(_zone(meta, "Z-MT", g))
        done = done.union(g)

    # ---------------- AOI-2 (Kovvur: Goshpada Kshetram / Gopadhala Pushkar Ghat on the west bank)
    d2 = load("aoi2")
    temple_pt = place("aoi2", r"^Goshpada Kshetram") or Point(to_xy(81.73758, 17.01661))
    ghat_pt = place("aoi2", r"^Gopadhala Revu") or Point(to_xy(81.73511, 17.01712))
    ghat_c = Point((temple_pt.x + ghat_pt.x) / 2, (temple_pt.y + ghat_pt.y) / 2)
    clip2 = temple_pt.buffer(650)
    river2 = unary_union([g for g, p in d2["water"] if p.get("subtype") == "river" and g.geom_type in ("Polygon", "MultiPolygon")]).intersection(clip2.buffer(400))
    kund = river2 if not river2.is_empty else temple_pt.buffer(15)          # the river at the Kovvur ghats
    precinct = _clean(temple_pt.buffer(55).difference(kund.buffer(6)))
    water2 = unary_union(_water("aoi2", clip2) + [kund])
    z_kk = _clean(kund.buffer(30, join_style=2).difference(kund).intersection(ghat_c.buffer(230)).difference(precinct.buffer(2)))
    z_tt = _clean(precinct.difference(water2))
    land = _toward(kund.intersection(ghat_c.buffer(400)), Point(temple_pt.x, temple_pt.y - 1000), 0)      # landward of the ghats
    away = (land[0] - ghat_c.x, land[1] - ghat_c.y)
    n_ = math.hypot(*away) or 1
    from shapely.strtree import STRtree
    _bt = STRtree([g for g, _ in d2["building"] if g.geom_type == "Polygon"])
    _best = None
    for r_ in range(140, 460, 40):                      # most open 90 x 90 m ground landward of the temple (holding + parking)
        for t_ in range(-70, 71, 14):
            ang_ = math.atan2(away[1], away[0]) + math.radians(t_)
            c_ = (temple_pt.x + r_ * math.cos(ang_), temple_pt.y + r_ * math.sin(ang_))
            sq = box(c_[0] - 45, c_[1] - 45, c_[0] + 45, c_[1] + 45)
            cost = sum(sq.intersection(g).area for g in _bt.geometries.take(_bt.query(sq))) + sq.intersection(water2).area * 5 + r_ * 2
            if _best is None or cost < _best[0]:
                _best = (cost, c_)
    park = Point(*_best[1])                              # pilgrim parking / holding ground (indicative)
    # darshan queue complex (schematic): 160 x 80 m block between the precinct and the parking
    ang = math.degrees(math.atan2(park.y - temple_pt.y, park.x - temple_pt.x))
    qc = _rect_on(_toward(precinct, park, 48), 160, 80, ang + 90)
    z_tq = _clean(qc.difference(precinct).difference(water2).difference(z_kk.buffer(1)))
    h_t1 = _clean(_rect_on((park.x, park.y), 80, 80, ang).difference(z_tq).difference(precinct).difference(z_kk.buffer(1)))
    main_roads = [g for g, p in d2["segment"] if p.get("class") in ("trunk", "primary", "secondary", "tertiary") and g.distance(temple_pt) < 320]
    z_tm = _clean(unary_union([g.buffer(18, cap_style=2) for g in main_roads]).intersection(temple_pt.buffer(320))
                  .difference(unary_union([z_kk, z_tt, z_tq, h_t1, kund.buffer(22), water2])))
    for zid, g in (("Z-GK", z_tt), ("Z-GQ", z_tq), ("Z-GD", z_kk), ("Z-KV", z_tm), ("H-K1", h_t1)):
        zones.append(_zone(meta, zid, g))
    zmap = {z["id"]: z for z in zones}
    out.update(zones=zones, temple_xy=(temple_pt.x, temple_pt.y), queue_frame=(qc, ang + 90))

    # ---------------- water features
    water = [{"id": "W-GODAVARI", "name": "Godavari river at Rajamahendravaram (OSM)", "aoi": "AOI-1", "geom": water1},
             {"id": "W-GOPADHALA", "name": "Godavari river at Kovvur (OSM)", "aoi": "AOI-2", "geom": kund}]
    if not water2.is_empty:
        water.append({"id": "W-KOVVUR", "name": "Kovvur ponds and tanks (OSM)", "aoi": "AOI-2", "geom": water2.difference(kund)})
    out["water"] = water

    # ---------------- steps, danger strip, 1 m step tiers (indicative until LoD3 / DTM of the ghats)
    steps, danger, tiers = [], [], []
    for z in zones:
        if z["type"] != "ghat":
            continue
        if z["aoi"] == "AOI-1":
            wz = water1
            st, dg = _band(wz, 0, 12).intersection(z["geom"]), _band(wz, 0, 4).intersection(z["geom"])
            ring = lambda k: _band(wz, k, k + 1).intersection(z["geom"])
            n_t = 12
        else:
            st, dg = _band(kund, 0, 12).intersection(z["geom"]), _band(kund, 0, 4).intersection(z["geom"])
            ring = lambda k: _band(kund, k, k + 1).intersection(z["geom"])
            n_t = 10
        steps.append({"id": "ST-" + z["id"][2:], "zone_id": z["id"], "geom": _clean(st), "tread_m": 0.45, "riser_m": 0.18,
                      "step_count": 26, "usable_factor": 0.8})
        danger.append({"id": "DG-" + z["id"][2:], "zone_id": z["id"], "geom": _clean(dg)})
        for k in range(n_t):
            if ring(k).area < 1:
                continue
            tiers.append({"id": f"TR-{z['id'][2:]}-{k:02d}", "zone_id": z["id"], "tier": k, "geom": _clean(ring(k)),
                          "elevation_m": round(3.25 + 0.30 * k, 2)})
    out.update(steps=steps, danger=danger, tiers=tiers)

    # ---------------- network (real roads, lanes, footpaths + ghat promenades)
    _graph("aoi1", F.line.buffer(1150), "N", nodes, edges, rng)
    _graph("aoi2", clip2, "T", nodes, edges, rng)
    wb1 = water1.buffer(-1)
    for e in edges:                                   # mapped paths over the channel = footbridges / causeways
        if e.get("geometry_xy") and e["kind"] != "bridge" and LineString(e["geometry_xy"]).intersection(wb1).length > 3:
            e["kind"], e["name"] = "bridge", e["name"] + " (river crossing)"
    for z in zones:
        if z["type"] == "ghat":
            _promenade(z, water1 if z["aoi"] == "AOI-1" else kund, nodes, edges)
    for z in zones:                                     # every zone reachable: link its centre to the nearest node
        _link_zone(z, nodes, edges, water1 if z["aoi"] == "AOI-1" else kund)
    _connect_all(nodes, edges, "N", water1)
    _connect_all(nodes, edges, "T", kund)
    veh = {n for e in edges if e["vehicle"] for n in (e["a"], e["b"])}
    a1 = _nearest(nodes, F.P(-1500, 150), "N", veh)
    a2 = max((n for n in veh if n.startswith("T")), key=lambda n: nodes[n]["x"] - temple_pt.x)
    _add_edge(nodes, edges, a2, a1, 14, True, "Rajamahendravaram–Kovvur road-cum-rail bridge", "highway", 50)
    edges[-1]["length"], edges[-1]["pedestrian"] = 4800.0, False
    for e in edges:
        e.setdefault("zone_id", None)
        ln = LineString(e["geometry_xy"]) if e.get("geometry_xy") else LineString([(nodes[e["a"]]["x"], nodes[e["a"]]["y"]), (nodes[e["b"]]["x"], nodes[e["b"]]["y"])])
        mid = ln.interpolate(0.5, normalized=True)
        e["zone_id"] = next((z["id"] for z in zones if z["geom"].buffer(1).contains(mid)), None)
    out.update(nodes=nodes, edges=edges, vehicle_nodes=veh)
    net_union = unary_union([(LineString(e["geometry_xy"]) if e.get("geometry_xy") else
                              LineString([(nodes[e["a"]]["x"], nodes[e["a"]]["y"]), (nodes[e["b"]]["x"], nodes[e["b"]]["y"])])).buffer(e["width"] / 2 + 2)
                             for e in edges if e["kind"] != "highway"])
    out["net_union"] = net_union

    # ---------------- buildings (real footprints; heights estimated where the source has none)
    zone_block = unary_union([z["geom"] for z in zones if z["type"] in ("ghat", "plaza", "holding", "queue")])
    buildings = []
    named = {"B-MARKANDEYA": ("Markandeya Temple", kalaram, 26), "B-ISKCON": ("ISKCON Sri Sri Radha Gopinath Temple", place("aoi1", r"^Iskcon Sri Sri Radha"), 18),
             "B-VENUGOPALA": ("Venugopala Swamy Temple", place("aoi1", r"Venugopala Swamy Temple"), 15), "B-GOSHPADA": ("Goshpada Kshetram Temple", temple_pt, 30)}
    z1 = unary_union([z["geom"] for z in zones if z["aoi"] == "AOI-1"])
    for aoi, clip in (("aoi1", z1.buffer(300).intersection(F.line.buffer(700))), ("aoi2", temple_pt.buffer(420))):
        for g, p in load(aoi)["building"]:
            if g.geom_type != "Polygon" or not clip.contains(g.centroid) or g.area < 12:
                continue
            if g.intersects(water1 if aoi == "aoi1" else kund.buffer(12)) or zone_block.contains(g.centroid):
                continue
            h, fl, how = _height(p, g.area, p.get("id", ""))
            buildings.append({"id": f"B-{len(buildings) + 1:05d}", "name": None, "geom": g.buffer(0), "height_m": h, "floors": fl,
                              "use": "building", "lod": 1, "height_src": how, "src": p.get("src", "OSM")})
    for bid, (name, pt, ht) in named.items():
        if pt is None:
            continue
        hit = next((b for b in buildings if b["geom"].buffer(3).contains(pt)), None)
        if hit:
            hit.update(id=bid, name=name, height_m=ht, use="temple", lod=2, height_src="sample")
        else:
            buildings.append({"id": bid, "name": name, "geom": pt.buffer(12, join_style=2), "height_m": ht, "floors": 1, "use": "temple",
                              "lod": 2, "height_src": "sample", "src": "SIM (footprint not mapped)"})
    out["buildings"] = buildings

    # ---------------- parking (real parking features where mapped)
    infra = [(g, p) for g, p in load("aoi1")["infrastructure"] if p.get("class") == "parking" and F.line.distance(g) < 1100]
    lots, used = [], []
    for g, p in sorted(infra, key=lambda gp: gp[0].distance(ram_kund)):
        c = g.centroid
        if any(c.distance(u) < 180 for u in used) or zone_block.buffer(15).contains(c):
            continue
        geom = g if g.geom_type in ("Polygon", "MultiPolygon") and g.area > 3000 else _rect_on((c.x, c.y), 120, 80, F.tangent_deg(F.s_of((c.x, c.y))))
        lots.append((geom.difference(zone_block).buffer(0), p.get("name")))
        used.append(c)
    names = ["Pushkar Ghat Parking", "Kotagummam Parking", "Gokavaram Road Parking", "Kotipalli Road Parking", "Kakinada Road Parking"]
    while len(lots) < 5:                                      # top up with indicative lots on vehicle roads
        k = len(lots)
        s, side = [(-700, 1), (700, 1), (1500, 1), (-1300, 1), (2100, 1)][k]
        nid = _nearest(nodes, F.P(s, side * 450), "N", veh)
        lots.append((_rect_on((nodes[nid]["x"] + 60, nodes[nid]["y"]), 130, 80, 0).difference(zone_block).buffer(0), None))
    parking = []
    for k, (g, nm) in enumerate(lots[:5]):
        c = g.centroid
        parking.append({"id": f"P{k + 1}", "name": nm or names[k], "aoi": "AOI-1", "geom": g, "capacity": max(60, int(g.area / 22)),
                        "node": _nearest(nodes, (c.x, c.y), "N", veh)})
    away = (park.x + 85 * math.cos(math.radians(ang)), park.y + 85 * math.sin(math.radians(ang)))   # beside H-K1, away from the temple
    g = _rect_on(away, 100, 60, ang).difference(h_t1).difference(z_tm).buffer(0)
    parking.append({"id": "P-T1", "name": "Goshpada Kshetram Parking", "aoi": "AOI-2", "geom": g if not g.is_empty else park.buffer(25),
                    "capacity": max(60, int(g.area / 22)), "node": _nearest(nodes, (park.x, park.y), "T", veh)})
    out["parking"] = parking

    # ---------------- gates (landward edge of each ghat / zone, indicative)
    gate_defs = [("G-01", "Padmavathi Ghat Gate", "Z-PD", 8), ("G-02", "Pushkar Ghat Gate 2", "Z-PG", 10), ("G-03", "Markandeya Ghat Gate", "Z-MK", 8),
                 ("G-04", "Kotilingala Ghat Gate", "Z-KT", 12), ("G-05", "Venugopala Swamy Gate", "Z-VG", 8), ("G-06", "Kalabhairava Gate", "Z-KB", 8),
                 ("G-07", "Pushkar Ghat Plaza North Gate", "Z-PE", 12), ("G-T1", "Kovvur East Gate", "Z-GK", 6),
                 ("G-T2", "Darshan Queue Entry", "Z-GQ", 4), ("G-T3", "Gopadhala Ghat Gate", "Z-GD", 6),
                 ("G-08", "Saraswathi Ghat Gate", "Z-SR", 10), ("G-09", "Ayyappa Ghat Gate", "Z-AY", 10),
                 ("G-10", "Gowthami Ghat Gate", "Z-GW", 12), ("G-H1", "Holding S1 release gate", "HA-S1", 12),
                 ("G-H2", "Holding S2 release gate", "HA-S2", 12), ("G-H3", "Holding S3 release gate", "HA-S3", 10)]
    gates = []
    for gid, name, zid, w in gate_defs:
        z = zmap[zid]
        pt = _landward(F, z, water1) if z["aoi"] == "AOI-1" else _nearest_edge_point(z["geom"], park if zid != "Z-GD" else temple_pt)
        gates.append({"id": gid, "name": name, "geom": pt, "zone_id": zid, "clear_width_m": w, "max_flow_pps": round(w * 1.3, 1),
                      "status": "Open", "node": None})
    out["gates"] = gates

    # ---------------- road (ANPR) cameras on the main roads around the ghats
    majors = sorted([e for e in edges if e.get("class") in ("trunk", "primary", "secondary") and e["a"].startswith("N")],
                    key=lambda e: -e["length"])
    picks = []
    for e in majors:
        a, b = nodes[e["a"]], nodes[e["b"]]
        m = ((a["x"] + b["x"]) / 2, (a["y"] + b["y"]) / 2)
        if all(math.dist(m, q) > 300 for q in picks) and math.dist(m, (0, 0)) < 1100:
            picks.append(m)
        if len(picks) == 6:
            break
    out["road_cams"] = [{"x": x, "y": y, "azimuth": round(math.degrees(math.atan2(-x, -y)) % 360, 1)} for x, y in picks]

    # ---------------- PA, VMS, facilities, teams, vehicles (indicative positions near the real zones)
    pa = []
    for z in [z for z in zones if z["aoi"] == "AOI-1" and z["type"] in ("ghat", "plaza", "sector")]:
        pts = [z["geom"].representative_point()] + ([z["geom"].centroid] if z["geom"].area > 9000 else [])
        for p_ in pts:
            pa.append({"id": f"PA-{len(pa) + 1:02d}", "name": f"Speaker {len(pa) + 1} ({z['name']})", "geom": Point(p_.x, p_.y),
                       "db_1m": rng.choice([112, 115, 118, 120]), "height_m": 6, "aoi": "AOI-1", "status": "existing"})
    for k, zid in enumerate(["Z-GK", "Z-GD", "Z-GQ", "Z-KV"]):
        p_ = zmap[zid]["geom"].representative_point()
        pa.append({"id": f"PA-T{k + 1}", "name": f"Kovvur speaker {k + 1}", "geom": p_, "db_1m": 115, "height_m": 6, "aoi": "AOI-2", "status": "existing"})
    out["pa"] = pa
    vnames = ["Kotagummam entry VMS", "Main Road entry VMS", "Pushkar Ghat approach VMS", "Kotilingala Road VMS", "Saraswathi Ghat approach VMS", "Gowthami Ghat approach VMS"]
    targets = [F.P(-700, 500), F.P(1000, 400), F.P(0, 320), F.P(-1300, 400), F.P(1600, 350), F.P(2200, 400)]
    vms = []
    for k, (nm, t) in enumerate(zip(vnames, targets)):
        nid = _nearest(nodes, t, "N", veh)
        vms.append({"id": f"VMS-{k + 1:02d}", "name": nm, "geom": Point(nodes[nid]["x"], nodes[nid]["y"]), "aoi": "AOI-1", "message": "", "zones_served": []})
    tn = _nearest(nodes, (park.x, park.y), "T", veh)
    vms.append({"id": "VMS-T1", "name": "Kovvur main road VMS", "geom": Point(nodes[tn]["x"], nodes[tn]["y"]), "aoi": "AOI-2", "message": "", "zones_served": []})
    out["vms"] = vms

    near = lambda zid, d=25: _outside(zmap[zid]["geom"], d, water1 if zmap[zid]["aoi"] == "AOI-1" else kund, nodes)
    civil = place("aoi1", r"^District Hospital, Rajamahendravaram$") or place("aoi1", r"^Government Hospital$")
    hosp2 = place("aoi2", r"hospital", near=(temple_pt.x, temple_pt.y)) or Point(temple_pt.x + 300, temple_pt.y - 200)
    fdefs = [("MP-1", "Medical Post 1 (Pushkar Ghat)", "medical_post", near("Z-PE", 12)), ("MP-2", "Medical Post 2 (Venugopala Swamy)", "medical_post", near("Z-VG")),
             ("MP-3", "Medical Post 3 (Kotilingala)", "medical_post", near("Z-KT")), ("MP-4", "Medical Post 4 (Kotagummam)", "medical_post", zmap["Z-KO"]["geom"].representative_point()),
             ("MP-T1", "Medical Post Kovvur", "medical_post", near("Z-GK", 15)),
             ("HD-1", "Help Desk 1 (Pushkar Ghat)", "help_desk", near("Z-PE", 20)), ("HD-2", "Help Desk 2 (South bank)", "help_desk", zmap["Z-NB"]["geom"].representative_point()),
             ("HD-T1", "Help Desk Kovvur", "help_desk", near("Z-GD", 15)),
             ("PP-1", "Police Post Kotagummam", "police_post", zmap["Z-MT"]["geom"].representative_point()), ("PP-2", "Police Post Kotilingala", "police_post", near("H-2")),
             ("PP-T1", "Police Post Kovvur", "police_post", near("Z-KV", 10)),
             ("HOSP-1", "District Hospital, Rajamahendravaram", "hospital", civil.centroid if civil is not None else Point(F.P(-1280, 1500))),
             ("HOSP-2", "Area Hospital Kovvur", "hospital", hosp2)]
    facilities = []
    for fid, name, ftype, pt in fdefs:
        facilities.append({"id": fid, "name": name, "type": ftype, "geom": Point(pt.x, pt.y), "aoi": "AOI-2" if "Kovvur" in name else "AOI-1",
                           "staffing": rng.randint(4, 12), "contact": f"+91-98{rng.randint(10000000, 99999999)}", "load_pct": 0})
    ghat1 = [z for z in zones if z["aoi"] == "AOI-1" and z["type"] in ("ghat", "plaza")]
    for k in range(8):
        z = ghat1[k % len(ghat1)]
        for kind, nm, d in (("toilet", "Toilet block", 35), ("water_point", "Water point", 15)):
            pt = _outside(z["geom"], d + rng.uniform(0, 10), water1, nodes)
            facilities.append({"id": f"{'TL' if kind == 'toilet' else 'WP'}-{k + 1}", "name": f"{nm} {k + 1}", "type": kind, "geom": pt,
                               "aoi": "AOI-1", "staffing": 2 if kind == "toilet" else 1, "contact": "", "load_pct": 0})
    out["facilities"] = facilities

    tpos = {"QRT-1": near("Z-KO", 5), "QRT-2": near("Z-MK", 30), "QRT-3": near("Z-VG", 30), "QRT-4": near("Z-KV", 5),
            "POL-1": near("Z-PE", 5), "POL-2": near("Z-LR", 10), "POL-3": near("Z-PD", 10), "POL-4": near("Z-KT", 10),
            "POL-5": near("Z-KB", 10), "POL-6": near("Z-GQ", 10), "VOL-1": zmap["Z-PG"]["geom"].representative_point(),
            "VOL-2": zmap["Z-MK"]["geom"].representative_point(), "VOL-3": zmap["Z-KB"]["geom"].representative_point(),
            "VOL-4": zmap["Z-GD"]["geom"].representative_point(), "MED-1": near("Z-PE", 15), "MED-2": near("Z-VG", 15),
            "MED-3": near("Z-KT", 15), "MED-4": near("Z-GK", 20), "TRF-1": Point(F.P(0, 320)), "TRF-2": Point(F.P(700, 450)),
            "MUN-1": near("Z-PD", 30)}
    out["team_xy"] = {k: (v.x, v.y) for k, v in tpos.items()}
    vpos = {"AMB-1": F.P(0, 300), "AMB-2": F.P(1600, 280), "AMB-3": F.P(800, 350), "AMB-T1": (park.x, park.y),
            "PCR-1": F.P(-400, 350), "PCR-2": F.P(-1300, 320)}
    out["vehicle_xy"] = {k: (nodes[n]["x"], nodes[n]["y"]) for k, v in vpos.items()
                         for n in [_nearest(nodes, v, "T" if k == "AMB-T1" else "N", veh)]}

    # ---------------- corridors, queue lanes, procession routes (on the real network)
    def corridor(cid, name, aoi, zid):
        z = zmap[zid]
        pfx = "N" if aoi == "AOI-1" else "T"
        g = next((x for x in gates if x["zone_id"] == zid), None)
        tgt = _nearest(nodes, (z["geom"].centroid.x, z["geom"].centroid.y), pfx)
        src = _nearest(nodes, ((g["geom"].x, g["geom"].y) if g else (z["geom"].centroid.x, z["geom"].centroid.y)), pfx, veh)
        line = _path_line(nodes, edges, src, tgt)
        return {"id": cid, "name": name, "aoi": aoi, "geom": line, "width_m": 3, "status": "Clear"}
    out["corridors"] = [corridor("EC-1", "Pushkar Ghat emergency corridor", "AOI-1", "Z-PG"),
                        corridor("EC-2", "Venugopala Swamy emergency corridor", "AOI-1", "Z-VG"),
                        corridor("TC-1", "Temple east corridor", "AOI-2", "Z-GK"),
                        corridor("TC-2", "Gopadhala Ghat corridor", "AOI-2", "Z-GD"),
                        corridor("TC-3", "Queue complex exit corridor", "AOI-2", "Z-GQ")]
    out["queue_path"] = _serpentine(qc, ang + 90, precinct)
    east = _nearest(nodes, F.P(1100, 300), "N", veh)
    rk_gate = next(x for x in gates if x["zone_id"] == "Z-PG")
    pr1 = _path_line(nodes, edges, east, _nearest(nodes, (rk_gate["geom"].x, rk_gate["geom"].y), "N"))
    kk_gate = next(x for x in gates if x["zone_id"] == "Z-GD")
    pr2 = _path_line(nodes, edges, a2, _nearest(nodes, (kk_gate["geom"].x, kk_gate["geom"].y), "T"))
    out["procession_lines"] = (pr1, pr2)

    # ---------------- time-bound assets on open ground
    camps = []
    for name, s, side, vto in (("Pilgrim camp A (Godavari Bridge riverfront)", 1250, 1, sim_date("2027-08-28")), ("Pilgrim camp B (Kotagummam)", -800, 1, sim_date("2027-08-20")),
                               ("Pilgrim camp C (Alcot Gardens)", 1900, 1, sim_date("2027-09-15")), ("Volunteer camp D (Kotilingala)", -1400, 1, sim_date("2027-08-26"))):
        c = _open_spot(F, s, side, buildings, zones, water1)
        camps.append((name, _rect_on(c, 140, 90, F.tangent_deg(s)).difference(water1).buffer(0), vto))
    out["camps"] = camps
    re_gate = next(x for x in gates if x["zone_id"] == "Z-PE")["geom"]
    tg = math.radians(F.tangent_deg(0))
    out["barricades"] = [LineString([(re_gate.x + dx - 15 * math.cos(tg), re_gate.y + dy - 15 * math.sin(tg)),
                                     (re_gate.x + dx + 15 * math.cos(tg), re_gate.y + dy + 15 * math.sin(tg))])
                         for dx, dy in ((-30 * math.cos(tg), -30 * math.sin(tg)), (30 * math.cos(tg), 30 * math.sin(tg)), (0, 0))]
    return out


def _clean(g):
    g = g.buffer(0.01).buffer(-0.01) if not g.is_empty else g
    if g.geom_type == "MultiPolygon":                     # keep the meaningful parts only
        parts = [p for p in g.geoms if p.area > 40]
        g = unary_union(parts) if parts else g
    return shapely.simplify(g, 0.3)


def _zone(meta, zid, g, **kw):
    name, ztype, owner, parent, aoi, peak = meta[zid]
    return dict(id=zid, name=name, type=ztype, owner_dept=owner, parent=parent, aoi=aoi, geom=g, base_peak=peak, **kw)


def _toward(poly, pt, gap):
    """Point just outside `poly` on the side facing `pt`."""
    c = poly.centroid
    v = (pt.x - c.x, pt.y - c.y)
    n = math.hypot(*v) or 1
    ray = LineString([(c.x, c.y), (c.x + v[0] / n * 2000, c.y + v[1] / n * 2000)])
    hit = ray.intersection(poly.exterior)
    e = hit if hit.geom_type == "Point" else (min(hit.geoms, key=lambda q: q.distance(Point(pt))) if not hit.is_empty else c)
    return (e.x + v[0] / n * gap, e.y + v[1] / n * gap)


def _landward(F, z, water):
    s0, s1 = z.get("s", (0, 0))
    sm = (s0 + s1) / 2
    side = z.get("sides", (1,))[0]
    ray = LineString([F.P(sm, side * 1), F.P(sm, side * 600)])
    hit = ray.intersection(z["geom"])
    pts = [Point(c) for g_ in getattr(hit, "geoms", [hit]) for c in getattr(g_, "coords", [])]
    if not pts:
        return z["geom"].representative_point()
    p = max(pts, key=lambda q: q.distance(water))
    return Point(p.x, p.y)


def _nearest_edge_point(poly, pt):
    from shapely.ops import nearest_points
    return nearest_points(poly.exterior if poly.geom_type == "Polygon" else poly.boundary, pt)[0]


def _outside(poly, d, water, nodes):
    """Point `d` m outside the zone on its landward side (farthest from water)."""
    ring = poly.buffer(d).exterior if poly.buffer(d).geom_type == "Polygon" else max(poly.buffer(d).geoms, key=lambda g: g.area).exterior
    pts = [ring.interpolate(t, normalized=True) for t in np.linspace(0, 1, 48, endpoint=False)]
    pts = [p for p in pts if not water.buffer(3).contains(p)] or pts
    return max(pts, key=lambda p: (p.distance(water), -p.x))


def _promenade(z, water, nodes, edges):
    """Walkway along the water side of a ghat (inside the zone) linked to the street network at its ends and middle."""
    line = water.buffer(14 if z["aoi"] == "AOI-1" else 6).exterior if water.buffer(14).geom_type == "Polygon" else None
    rings = [r.exterior for r in getattr(water.buffer(14 if z["aoi"] == "AOI-1" else 6), "geoms", [water.buffer(14 if z["aoi"] == "AOI-1" else 6)])]
    path = unary_union(rings).intersection(z["geom"])
    parts = [p for p in getattr(path, "geoms", [path]) if p.geom_type == "LineString" and p.length > 15]
    pfx = "N" if z["aoi"] == "AOI-1" else "T"
    for k, ln in enumerate(parts[:3]):
        n_pts = max(2, int(ln.length / 30) + 1)
        ids = []
        for i in range(n_pts):
            p = ln.interpolate(i / (n_pts - 1), normalized=True)
            nid = f"{pfx}G{z['id'][2:]}{k}_{i}"
            nodes[nid] = {"id": nid, "x": round(p.x, 2), "y": round(p.y, 2), "aoi": z["aoi"]}
            ids.append(nid)
        for a, b in zip(ids, ids[1:]):
            _add_edge(nodes, edges, a, b, 8, False, f"{z['name']} promenade", "lane")
        for nid in (ids[0], ids[len(ids) // 2], ids[-1]):
            other = _nearest_dry(nodes, nid, pfx, water, exclude_ghat=True)
            if other:
                _add_edge(nodes, edges, nid, other, 4, False, f"{z['name']} access", "lane")


def _nearest_dry(nodes, nid, pfx, water, exclude_ghat=False, max_d=120):
    """Nearest node that can be reached by a straight link that does not cross water."""
    p = (nodes[nid]["x"], nodes[nid]["y"])
    cands = sorted(((math.dist(p, (v["x"], v["y"])), k) for k, v in nodes.items()
                    if k.startswith(pfx) and k != nid and not (exclude_ghat and "G" in k[1:3])), key=lambda t: t[0])
    wb = water.buffer(-1) if water is not None else None
    for d, k in cands[:25]:
        if d > max_d:
            break
        if wb is None or not LineString([p, (nodes[k]["x"], nodes[k]["y"])]).intersects(wb):
            return k
    return None


def _connect_all(nodes, edges, pfx, water):
    """Join every island (promenades, zone access points) to the main network by the shortest link not crossing water."""
    from scipy.spatial import cKDTree
    wb = water.buffer(-1)
    while True:
        G = nx.Graph()
        G.add_nodes_from(n for n in nodes if n.startswith(pfx))
        G.add_edges_from((e["a"], e["b"]) for e in edges if e["a"].startswith(pfx))
        comps = sorted(nx.connected_components(G), key=len, reverse=True)
        if len(comps) <= 1:
            return
        main = list(comps[0])
        tree = cKDTree([(nodes[n]["x"], nodes[n]["y"]) for n in main])
        for comp in comps[1:]:
            best = None
            for n in comp:
                p = (nodes[n]["x"], nodes[n]["y"])
                dists, idx = tree.query(p, k=min(12, len(main)))
                for d, i in zip(np.atleast_1d(dists), np.atleast_1d(idx)):
                    m = main[i]
                    if (best is None or d < best[0]) and not LineString([p, (nodes[m]["x"], nodes[m]["y"])]).intersects(wb):
                        best = (d, n, m)
                        break
            if best is None:                                  # no dry link: accept the shortest one
                n = next(iter(comp))
                d, i = tree.query((nodes[n]["x"], nodes[n]["y"]))
                best = (d, n, main[i])
            _add_edge(nodes, edges, best[1], best[2], 4, False, "Access lane (indicative)", "lane")
        # loop again in case joining created new structure (cheap: few islands)


def _link_zone(z, nodes, edges, water=None):
    pfx = "N" if z["aoi"] == "AOI-1" else "T"
    c = z["geom"].representative_point()
    inside = [n for n, v in nodes.items() if n.startswith(pfx) and z["geom"].buffer(2).contains(Point(v["x"], v["y"]))]
    if inside:
        return
    nid = f"{pfx}Z{z['id'][2:]}"
    nodes[nid] = {"id": nid, "x": round(c.x, 2), "y": round(c.y, 2), "aoi": z["aoi"]}
    other = _nearest_dry(nodes, nid, pfx, water, max_d=400) or _nearest({k: v for k, v in nodes.items() if k.startswith(pfx) and k != nid}, (c.x, c.y))
    _add_edge(nodes, edges, nid, other, 5, False, f"{z['name']} access", "lane")


def _serpentine(rect_poly, ang, precinct, lanes=4):
    """Schematic darshan queue: back-and-forth lanes inside the queue block, ending at the precinct."""
    from shapely.affinity import rotate
    c = rect_poly.centroid
    r = rotate(rect_poly, -ang, origin=c)
    x0, y0, x1, y1 = r.bounds
    pts = []
    for k in range(lanes):
        y = y0 + (k + 0.5) * (y1 - y0) / lanes
        xs = (x0 + 5, x1 - 5) if k % 2 == 0 else (x1 - 5, x0 + 5)
        pts += [(xs[0], y), (xs[1], y)]
    ln = rotate(LineString(pts), ang, origin=c)
    end = _nearest_edge_point(precinct, Point(ln.coords[-1]))
    return LineString(list(ln.coords) + [(end.x, end.y)])


def _open_spot(F, s, side, buildings, zones, water):
    from shapely.strtree import STRtree
    tree = STRtree([b["geom"] for b in buildings] + [z["geom"] for z in zones])
    best, bc = F.P(s, side * 300), 1e9
    for d in range(200, 700, 50):
        for ds_ in (-100, 0, 100):
            p = F.P(s + ds_, side * d)
            r = _rect_on(p, 140, 90, F.tangent_deg(s + ds_))
            cost = sum(r.intersection(g).area for g in tree.geometries.take(tree.query(r))) + r.intersection(water).area * 5
            if cost < bc:
                best, bc = p, cost
    return best


# ------------------------------------------------------------------------------------------------ place labels (offline)
import re as _re

_KEY = _re.compile(r"\b(ghat|revu|pushkar|pushkarala|pushkaralu|kshetram|markandeya|kotilingala|kund|tirth|cheruvu|tank|lake|iskcon|goshpada|"
                   r"godavari|pushkarghat|sita)\b", _re.I)
_MID = _re.compile(r"\b(mandir|temple|math|mutt|ashram|chowk|circle|karanja|hospital|bus stand|bus station|bus depot|police|bridge|stadium|"
                   r"garden|udyan|park|college|collector|municipal corporation|market|bazaar)\b", _re.I)
_SKIP = _re.compile(r"clinic|dental|hotel|lodge|restaurant|shop|store|enterprise|travel|tours|bank|atm|pharma|optical|academy|classes|"
                    r"computer|guruji|pandit|pooja|puja|business|finance|sarees|electricals|monument|homoeopath|physio|skin|eye|sonography|"
                    r"maternity|laborator|tea house|dining|palace|sankul|services|solutions|my phone|fabhotel|pushkaralu mela|rajahmundry \||house of|"
                    r"glass|naturals|sevekari|stall|paan|sungai|nehri|pride|jyotish|camp tapovan|asthi|pratishthan|vidya|shikshan|"
                    r"samaj|trust|kendra|pradarshini|rajahmundry godavari river|juice|food|misal|super market|trampoline|mobile market|organic", _re.I)


@lru_cache(maxsize=1)
def labels():
    """Named places for an offline location reference: river and kunds, ghats, temples, chowks, roads, hospitals, bus stands."""
    from .geo import to_ll
    out = []

    def add(name, g, kind, rank, aoi):
        p = g if g.geom_type == "Point" else (g.interpolate(0.5, normalized=True) if g.geom_type in ("LineString", "MultiLineString")
                                              else g.representative_point())
        lon, lat = to_ll(p.x, p.y)
        out.append({"name": name.strip(), "kind": kind, "rank": rank, "aoi": aoi, "lon": round(float(lon), 6), "lat": round(float(lat), 6), "_p": p})

    F = frame()
    for aoi, centre, rad in (("aoi1", F.kund.centroid, 2600), ("aoi2", None, 700)):
        d = load(aoi)
        if centre is None:
            centre = place("aoi2", r"^Goshpada Kshetram") or Point(to_xy(81.73758, 17.01661))
        A = "AOI-1" if aoi == "aoi1" else "AOI-2"
        near = lambda g: g.distance(centre) < rad
        for g, p in d["water"]:                                         # water bodies and the river
            n = p.get("name")
            if n and near(g) and (g.geom_type != "Point"):
                if g.geom_type == "LineString" and g.length > 400:
                    for t in (0.3, 0.7):
                        q = g.interpolate(t, normalized=True)
                        if q.distance(centre) < rad:
                            add(n, q, "water", 1, A)
                else:
                    add(n, g, "water", 1, A)
        roads = {}
        for g, p in d["segment"]:                                       # one label per named road (on its longest piece)
            n = p.get("name")
            if n and near(g) and p.get("class") not in ("footway", "path", "steps", "unknown"):
                if n not in roads or g.length > roads[n][0].length:
                    roads[n] = (g, 2 if p.get("class") in ("trunk", "primary", "secondary", "tertiary", "motorway") else 3)
        for n, (g, r) in roads.items():
            add(n, g, "road", r, A)
        for g, p in d["land_use"]:
            n = p.get("name")
            if n and near(g) and not _SKIP.search(n) and p.get("class") not in ("residential",):
                add(n, g, "area", 2, A)
        for g, p in d["infrastructure"]:
            n = p.get("name")
            if n and near(g) and p.get("class") in ("bus_station", "bridge", "parking") and n.isascii():
                add(n, g, "transport", 2, A)
        for g, p in d["place"]:
            n = p.get("name") or ""
            if not near(g) or _SKIP.search(n) or len(n) > 48:
                continue
            if aoi == "aoi1" and _re.search(r"kovvur|tryamb", n, _re.I):       # mis-placed POIs of the other AOI
                continue
            if _KEY.search(n):
                add(n, g, "landmark", 1, A)
            elif _MID.search(n):
                add(n, g, "place", 3 if _re.search(r"mandir|temple|math|mutt|ashram", n, _re.I) else 2, A)
    # de-duplicate: same name, or crowding a better label within 25 m
    out.sort(key=lambda l: (l["rank"], -len(l["name"]) if l["kind"] == "water" else 0))
    kept, seen = [], set()
    for l in out:
        key = _re.sub(r"[^a-z]", "", l["name"].lower())[:18]
        if key in seen and l["kind"] != "water":
            continue
        if any(l["_p"].distance(k["_p"]) < (25 if l["kind"] != "road" else 60) for k in kept if k["rank"] <= l["rank"]):
            continue
        seen.add(key)
        kept.append(l)
    return [{k: v for k, v in l.items() if k != "_p"} for l in kept]
