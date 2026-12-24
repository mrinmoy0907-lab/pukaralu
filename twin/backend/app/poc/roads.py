"""Snap the POC corridor lines to the real road network.

Road network: OpenStreetMap road segments (via Overture Maps) for the NH → OP → IP → Gowthami riverfront corridor, bundled as
app/data/real/poc_roads.json.gz. The indicative layout gives way-points (OP gate, junctions, IP, FOB, bridges); this
module routes between consecutive way-points on the roads, preferring highways for vehicles and any street or footway
for pedestrians, so every line drawn on the map follows a real carriageway."""
import gzip
import heapq
import json
import math
import os
from functools import lru_cache

from shapely.geometry import LineString

_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "real", "poc_roads.json.gz")

# cost multiplier per road class (lower = preferred); None = not usable
VEHICLE = {"motorway": 1.0, "trunk": 1.0, "primary": 1.15, "secondary": 1.5, "tertiary": 2.2, "unclassified": 3.0,
           "residential": 4.0, "living_street": 6.0, "service": 6.0, "unknown": 5.0}
BUS = {**VEHICLE, "residential": 3.0}
WALK = {"motorway": 2.5, "trunk": 1.6, "primary": 1.3, "secondary": 1.1, "tertiary": 1.0, "unclassified": 1.0, "residential": 1.0,
        "living_street": 0.9, "service": 1.1, "unknown": 1.2, "footway": 0.8, "pedestrian": 0.8, "path": 0.9, "steps": 1.2, "track": 1.5}
PROFILES = {"vehicle": VEHICLE, "bus": BUS, "walk": WALK}


def _m(a, b):
    k = math.pi / 180
    return 6371000 * math.hypot((b[0] - a[0]) * k * math.cos((a[1] + b[1]) / 2 * k), (b[1] - a[1]) * k)


@lru_cache(maxsize=1)
def _roads():
    try:
        with gzip.open(_FILE, "rt", encoding="utf-8") as f:
            return json.load(f)["roads"]
    except Exception:
        return []


@lru_cache(maxsize=4)
def _graph(profile):
    cost = PROFILES[profile]
    adj, cls = {}, {}
    for r in _roads():
        f = cost.get(r["c"] or "unknown")
        if f is None:
            continue
        pts = [tuple(p) for p in r["g"]]
        for a, b in zip(pts, pts[1:]):
            d = _m(a, b)
            if d <= 0:
                continue
            adj.setdefault(a, []).append((b, d * f, d))
            adj.setdefault(b, []).append((a, d * f, d))
            cls[a] = cls.get(a) or r["c"]
            cls[b] = cls.get(b) or r["c"]
    return adj, cls


def _nearest(adj, cls, p, prefer=None, within=700.0):
    """Nearest graph node to p; with `prefer`, the nearest node on one of those classes within `within` m if there is one."""
    best, best_p = None, None
    for n in adj:
        if abs(n[0] - p[0]) > 0.02 or abs(n[1] - p[1]) > 0.02:
            continue
        d = _m(n, p)
        if best is None or d < best[0]:
            best = (d, n)
        if prefer and cls.get(n) in prefer and (best_p is None or d < best_p[0]):
            best_p = (d, n)
    if best_p and best_p[0] <= within:
        return best_p[1]
    return best[1] if best else None


def _dijkstra(adj, s, t):
    dist, prev = {s: 0.0}, {}
    h = [(0.0, s)]
    tx, ty = t
    while h:
        d, u = heapq.heappop(h)
        if u == t:
            break
        if d > dist.get(u, 1e18):
            continue
        for v, w, _ in adj.get(u, ()):
            nd = d + w
            if nd < dist.get(v, 1e18):
                dist[v], prev[v] = nd, u
                heapq.heappush(h, (nd, v))
    if t not in dist:
        return None
    out = [t]
    while out[-1] != s:
        out.append(prev[out[-1]])
    return out[::-1]


def route(waypoints, profile="vehicle", prefer=None, straight_max=450.0):
    """Road-following LineString (lon/lat) through the way-points in order, or None when the network is not available.
    A leg with no sensible road path (more than 3× its straight length and under `straight_max` m – e.g. a temporary
    pontoon or a footbridge not yet mapped) is drawn straight between the two way-points."""
    adj, cls = _graph(profile)
    if not adj:
        return None
    nodes = [_nearest(adj, cls, tuple(p), prefer) for p in waypoints]
    if any(n is None for n in nodes):
        return None
    coords = []
    for (a, b), (pa, pb) in zip(zip(nodes, nodes[1:]), zip(waypoints, waypoints[1:])):
        if a == b:
            continue
        path = _dijkstra(adj, a, b)
        direct = _m(tuple(pa), tuple(pb))
        plen = sum(_m(u, v) for u, v in zip(path, path[1:])) if path else 1e18
        if plen > 3 * direct and direct < straight_max:
            path = [tuple(pa), tuple(pb)]
        elif not path:
            return None
        coords.extend(path if not coords else path[1:])
    return LineString(coords) if len(coords) > 1 else None


def snap_point(p, profile="vehicle", prefer=None):
    adj, cls = _graph(profile)
    return _nearest(adj, cls, tuple(p), prefer) if adj else None
