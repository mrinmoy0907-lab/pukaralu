"""M2 – detour options around an incident on the shuttle route, found on the real road network.

The carriageway around the incident is closed (every road node within BLOCK_M of it). Traffic leaves the normal
route at a diversion point upstream and comes back to it at a rejoin point downstream, so vehicles and the pilgrims
in the buses end up on their normal route again. For several diversion / rejoin pairs the shortest path for buses
is found on the OpenStreetMap road network (Dijkstra, cost = length × road-class factor); a penalty on roads already
used gives genuinely different alternatives. Each option is scored by the extra distance and time against the
normal route between the same two points, the narrowest road it uses and how much traffic it can take."""
import heapq
import math

from shapely.geometry import LineString

from . import layout as LY
from . import roads as R
from ..geo import to_ll, to_xy

BLOCK_M = 120.0                      # road closed this far around the incident (both carriageways)
UP_M = (500.0, 1500.0, 3000.0)       # candidate diversion points before the incident (m along the route)
DOWN_M = (500.0, 1500.0, 3000.0)     # candidate rejoin points after it
BOX_M = 7000.0                       # search only roads within this distance of the incident
# speed (km/h) of a loaded shuttle / car in Mela traffic, and capacity (pcu/h, one direction) by road class
SPEED = {"motorway": 45, "trunk": 40, "primary": 32, "secondary": 26, "tertiary": 22, "unclassified": 18, "residential": 15,
         "living_street": 10, "service": 12, "unknown": 15}
CAP = {"motorway": 3600, "trunk": 3000, "primary": 2200, "secondary": 1600, "tertiary": 1100, "unclassified": 700,
       "residential": 450, "living_street": 250, "service": 300, "unknown": 450}
RANK = ["living_street", "service", "residential", "unknown", "unclassified", "tertiary", "secondary", "primary", "trunk", "motorway"]
CLASS_NAME = {"motorway": "expressway", "trunk": "national highway", "primary": "main road", "secondary": "district road",
              "tertiary": "local road", "unclassified": "minor road", "residential": "residential street",
              "living_street": "narrow lane", "service": "service road", "unknown": "minor road"}
COLORS = ["#00e5ff", "#c084fc", "#ffd166"]


def _edge_cls():
    """Road class of every edge (a, b) of the bus graph."""
    if not hasattr(_edge_cls, "c"):
        cost = R.PROFILES["bus"]
        out = {}
        for r in R._roads():
            c = r["c"] or "unknown"
            if cost.get(c) is None:
                continue
            pts = [tuple(p) for p in r["g"]]
            for a, b in zip(pts, pts[1:]):
                out[(a, b)] = out[(b, a)] = c
        _edge_cls.c = out
    return _edge_cls.c


def _seg_m(p, a, b):
    """Distance in metres from p to the segment a–b (local flat projection)."""
    k = math.cos(math.radians(p[1])) * 111320
    ax, ay, bx, by = (a[0] - p[0]) * k, (a[1] - p[1]) * 110540, (b[0] - p[0]) * k, (b[1] - p[1]) * 110540
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
    return math.hypot(ax + t * dx, ay + t * dy)


def _blocked_edges(adj, inc):
    """Every road segment that passes within BLOCK_M of the incident (also long segments with no node close by)."""
    out = set()
    for u, nbrs in adj.items():
        if abs(u[0] - inc[0]) > 0.02 or abs(u[1] - inc[1]) > 0.02:
            continue
        for v, _, _ in nbrs:
            if _seg_m(inc, u, v) <= BLOCK_M:
                out.add((u, v))
                out.add((v, u))
    return out


def _dijkstra(adj, s, targets, blocked, box, pen, bedges=frozenset()):
    """Single-source shortest paths from s to every node in `targets` (cost-weighted), skipping blocked nodes and
    nodes outside the box; `pen` multiplies the cost of edges already used by an earlier option."""
    dist, prev = {s: 0.0}, {}
    left = set(targets)
    h = [(0.0, s)]
    x0, y0, x1, y1 = box
    while h and left:
        d, u = heapq.heappop(h)
        if d > dist.get(u, 1e18):
            continue
        left.discard(u)
        for v, w, _ in adj.get(u, ()):
            if v in blocked or (u, v) in bedges or not (x0 <= v[0] <= x1 and y0 <= v[1] <= y1):
                continue
            nd = d + w * pen.get((u, v), 1.0)
            if nd < dist.get(v, 1e18):
                dist[v], prev[v] = nd, u
                heapq.heappush(h, (nd, v))
    return dist, prev


def _path(prev, s, t):
    if t != s and t not in prev:
        return None
    out = [t]
    while out[-1] != s:
        out.append(prev[out[-1]])
    return out[::-1]


def _point_at(line_xy, s):
    p = line_xy.interpolate(max(0.0, min(s, line_xy.length)))
    return to_ll(p.x, p.y)


def _snap(adj, cls, p, blocked, near_m=250.0):
    """Nearest usable node to p on a main road (within near_m), else any road."""
    best, best_main = None, None
    for n in adj:
        if n in blocked or abs(n[0] - p[0]) > 0.01 or abs(n[1] - p[1]) > 0.01:
            continue
        d = R._m(n, p)
        if best is None or d < best[0]:
            best = (d, n)
        if cls.get(n) in ("motorway", "trunk", "primary", "secondary") and (best_main is None or d < best_main[0]):
            best_main = (d, n)
    if best_main and best_main[0] <= near_m:
        return best_main[1]
    return best[1] if best else None


def options(world, site, n=3):
    """Up to n detour options around the incident at `site` (lon, lat, s_m on the main shuttle route)."""
    adj, cls = R._graph("bus")
    if not adj:
        return []
    L = LY.layout(world)
    main = L["shuttle_main"]["geom"]
    line = LineString([to_xy(x, y) for x, y in main.coords])
    s_inc = site["s_m"]
    inc = (site["lon"], site["lat"])
    blocked = {nd for nd in adj if abs(nd[0] - inc[0]) < 0.002 and abs(nd[1] - inc[1]) < 0.002 and R._m(nd, inc) <= BLOCK_M}
    bedges = _blocked_edges(adj, inc)
    dlat = BOX_M / 111000
    dlon = BOX_M / (111000 * math.cos(math.radians(inc[1])))
    box = (inc[0] - dlon, inc[1] - dlat, inc[0] + dlon, inc[1] + dlat)

    ups, downs = [], []
    for d in UP_M:
        s = max(0.0, s_inc - d)
        if s_inc - s < 250:
            continue
        nd = _snap(adj, cls, _point_at(line, s), blocked)
        if nd and nd not in [u[1] for u in ups]:
            ups.append((s, nd))
    for d in DOWN_M:
        s = min(line.length, s_inc + d)
        if s - s_inc < 250:
            continue
        nd = _snap(adj, cls, _point_at(line, s), blocked)
        if nd and nd not in [u[1] for u in downs]:
            downs.append((s, nd))
    if not ups or not downs:
        return []

    ecls = _edge_cls()
    found, pen = [], {}
    for rnd in range(n + 1):                       # each round: best path over all pairs, then penalise its roads
        best = None
        for s_up, a in ups:
            dist, prev = _dijkstra(adj, a, [b for _, b in downs], blocked, box, pen, bedges)
            for s_dn, b in downs:
                if b not in dist:
                    continue
                path = _path(prev, a, b)
                if not path or len(path) < 2:
                    continue
                length = sum(R._m(u, v) for u, v in zip(path, path[1:]))
                minutes = sum(R._m(u, v) / 1000 / SPEED.get(ecls.get((u, v), "unknown"), 15) * 60 for u, v in zip(path, path[1:]))
                normal_m = s_dn - s_up
                normal_min = normal_m / 1000 / SPEED["trunk"] * 60
                score = minutes - normal_min + 0.002 * (s_inc - s_up)      # small preference for diverting close to the site
                if best is None or score < best[0]:
                    best = (score, path, length, minutes, s_up, s_dn, normal_m, normal_min)
        if not best:
            break
        _, path, length, minutes, s_up, s_dn, normal_m, normal_min = best
        edges = list(zip(path, path[1:]))
        es = set(edges)
        if not any(len(es & f["_edges"]) > 0.7 * min(len(es), len(f["_edges"])) for f in found):
            mix = {}
            for u, v in edges:
                c = ecls.get((u, v), "unknown")
                mix[c] = mix.get(c, 0.0) + R._m(u, v)
            narrow = min(mix, key=lambda c: RANK.index(c) if c in RANK else 0)
            small = sum(m for c, m in mix.items() if c in ("residential", "living_street", "service", "unknown")) / max(length, 1)
            cap = min(CAP.get(c, 450) for c, m in mix.items() if m > 150) if any(m > 150 for m in mix.values()) else CAP.get(narrow, 450)
            found.append({"_edges": es, "path": path, "length_m": round(length), "minutes": round(minutes, 1), "s_up": s_up, "s_dn": s_dn,
                          "normal_m": round(normal_m), "normal_min": round(normal_min, 1), "mix": mix, "narrow": narrow, "small_share": small, "cap": cap})
        for e in edges:                             # make the next round look for other roads
            pen[e] = pen.get(e, 1.0) * 2.5
            pen[(e[1], e[0])] = pen.get((e[1], e[0]), 1.0) * 2.5
        if len(found) >= n:
            break

    found.sort(key=lambda f: f["minutes"] - f["normal_min"])
    out = []
    for i, f in enumerate(found[:n]):
        main_mix = sorted(f["mix"].items(), key=lambda x: -x[1])
        roads = ", ".join(f"{CLASS_NAME.get(c, c)} {m / 1000:.1f} km" for c, m in main_mix[:3])
        suits = "Buses and all vehicles" if f["small_share"] < 0.2 and f["cap"] >= 1100 else \
                "Cars and two-wheelers; buses only if escorted" if f["small_share"] < 0.5 else "Cars and two-wheelers only – narrow streets"
        share = round(min(0.6, f["cap"] / 2 / 3000) if f["small_share"] < 0.5 else 0.1, 2)
        a, b = f["path"][0], f["path"][-1]
        line_ll = LineString(f["path"]).simplify(0.00003)
        out.append({"id": f"D{i + 1}", "label": "ABC"[i], "color": COLORS[i % len(COLORS)],
                    "geometry": {"type": "LineString", "coordinates": [[round(x, 6), round(y, 6)] for x, y in line_ll.coords]},
                    "length_m": f["length_m"], "minutes": f["minutes"], "normal_m": f["normal_m"], "normal_min": f["normal_min"],
                    "extra_m": f["length_m"] - f["normal_m"], "extra_min": round(f["minutes"] - f["normal_min"], 1),
                    "divert": {"lon": a[0], "lat": a[1], "name": f"{f['s_up'] / 1000:.1f} km from OP", "before_m": round(s_inc - f["s_up"])},
                    "rejoin": {"lon": b[0], "lat": b[1], "name": f"{f['s_dn'] / 1000:.1f} km from OP", "after_m": round(f["s_dn"] - s_inc)},
                    "roads": roads, "narrowest": CLASS_NAME.get(f["narrow"], f["narrow"]), "suits": suits,
                    "capacity_pcu_h": f["cap"], "share": share, "best": i == 0})
    return out


def bus_line(world, opt):
    """Whole OP → IP line for buses that take the detour: main route to the diversion point, the detour, main route on."""
    L = LY.layout(world)
    main = L["shuttle_main"]["geom"]
    line = LineString([to_xy(x, y) for x, y in main.coords])
    s_up = LY.chainage(main, opt["divert"]["lon"], opt["divert"]["lat"])[0]
    s_dn = LY.chainage(main, opt["rejoin"]["lon"], opt["rejoin"]["lat"])[0]
    from shapely.ops import substring
    head = substring(line, 0, s_up)
    tail = substring(line, s_dn, line.length)
    mid = [to_xy(x, y) for x, y in opt["geometry"]["coordinates"]]
    pts = list(head.coords) + mid + list(tail.coords)
    return LineString([to_ll(x, y) for x, y in pts])
