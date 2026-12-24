"""UC-03 CCTV and drone coverage planning (FRS v2.3).

3D viewshed per camera limited by horizontal and vertical FoV, tilt and range; LoD buildings and temporary
structures from the time-bound layer (tents, stalls, barricade screens) act as 3D blockers (a blocker of
height hb at distance d hides ground at distance D when hb ≥ h·(1 − d/D)). Pixel density at distance D is
res / (2·D·tan(HFoV/2)) and is classed by DORI (IEC 62676-4: Detect 25, Observe 62, Recognise 125,
Identify 250 px/m). Coverage % is reported per zone and per DORI class; a location counts as covered for
crowd counting only at Observe or better and for person search only at Recognise or better.
Blind = walkable area − union of coverage (Detect or better). The viewshed is a planning output only and is
never used as the density denominator (that is the P-09 monitored area).
"""
import heapq
import math

import numpy as np
import shapely
from shapely.geometry import Point, Polygon, LineString
from shapely.ops import unary_union

from ..geo import gj, from_gj, to_ll, to_xy
from . import calibration as calib

DORI = [("Identify", 250), ("Recognise", 125), ("Observe", 62), ("Detect", 25)]
_cache = {}


def viewshed(world, x, y, az, fov, rngm, step=3):
    """2D outline (map cone) against buildings – display only."""
    pts = [(x, y)]
    cands = world.btree.geometries.take(world.btree.query(Point(x, y).buffer(rngm))) if world.btree else []
    for k in range(int(fov / step) + 1):
        a = math.radians(az - fov / 2 + k * step)
        ex, ey = x + rngm * math.sin(a), y + rngm * math.cos(a)
        ray = LineString([(x, y), (ex, ey)])
        dist = rngm
        for b in cands:
            if b.contains(Point(x, y)):
                continue
            inter = ray.intersection(b)
            if not inter.is_empty:
                dist = min(dist, Point(x, y).distance(inter))
        pts.append((x + dist * math.sin(a), y + dist * math.cos(a)))
    return Polygon(pts).buffer(0)


def blockers(world):
    """(geometry, height) of LoD buildings + temporary structures active in the time-bound layer."""
    key = ("blk", len(world.d["temp_assets"]), sum(1 for t in world.d["temp_assets"].values() if t.get("status") in ("Built", "Active", "Planned")))
    if key in _cache:
        return _cache[key]
    out = [(b, float(l.get("height_m") or 6)) for b, l in zip(world.buildings, [l for l in world.d["layers"].values() if l["layer"] == "buildings"])]
    heights = {"camp": 3.5, "stall": 2.8, "barricade": 2.2, "holding_area": 0, "medical_post": 3.0, "help_desk": 2.8, "toilet": 2.6}
    for t in world.d["temp_assets"].values():
        h = heights.get(t["type"], 2.5)
        if h <= 0 or t.get("status") not in ("Built", "Active", "Planned") or t.get("layer") == "permanent" and t["type"] == "holding_area":
            continue
        g = from_gj(t["geometry"])
        if g.geom_type in ("LineString", "MultiLineString"):
            g = g.buffer(0.3)                          # barricade screens
        elif g.geom_type == "Point":
            g = g.buffer(2.5)
        out.append((g, h))
    for l in world.d["layers"].values():
        if l["layer"] == "obstructions":
            out.append((from_gj(l["geometry"]), 2.8))
    tree = shapely.STRtree([g for g, _ in out])
    _cache.clear()
    _cache[key] = (out, tree)
    return out, tree


def viewshed3d(world, cam, step_deg=2.0, step_m=1.5):
    """Cells (polygon array) visible from the camera with their pixel density (px/m)."""
    key = (cam["id"], cam["azimuth"], cam["fov_deg"], cam.get("tilt_deg"), cam.get("vfov_deg"), cam["height_m"], cam.get("range_m"),
           cam.get("resolution_px"), len(world.d["temp_assets"]))
    if key in _cache:
        return _cache[key]
    p = world.cam_xy[cam["id"]]
    h = float(cam["height_m"])
    hfov = float(cam["fov_deg"])
    c2 = dict(cam, _x=p.x, _y=p.y)
    d_near, d_far = calib.near_far(c2)
    rmax = min(float(cam.get("range_m", 60)), d_far)
    res = float(cam.get("resolution_px", 1920))
    blk, tree = blockers(world)
    nrays = max(2, int(hfov / step_deg))
    angs = [cam["azimuth"] - hfov / 2 + hfov * k / nrays for k in range(nrays + 1)]
    ds = np.arange(max(d_near, 1.0), rmax + step_m, step_m)
    vis = np.zeros((len(angs), len(ds)), bool)
    for i, a in enumerate(angs):
        ra = math.radians(a)
        ray = LineString([(p.x, p.y), (p.x + rmax * math.sin(ra), p.y + rmax * math.cos(ra))])
        hits = []
        for j in tree.query(ray):
            g, hb = blk[j]
            if g.contains(p):
                continue
            inter = ray.intersection(g)
            if not inter.is_empty:
                hits.append((p.distance(inter), hb))
        v = np.ones(len(ds), bool)
        for d, hb in hits:
            if hb >= h:
                v &= ds < d
            else:
                v &= ~((ds > d) & (ds < d * h / (h - hb)))
        vis[i] = v
    cells, ppm = [], []
    for i in range(len(angs) - 1):
        a0, a1 = math.radians(angs[i]), math.radians(angs[i + 1])
        for j in range(len(ds) - 1):
            if vis[i, j] and vis[i + 1, j]:
                d0, d1 = ds[j], ds[j + 1]
                cells.append([(p.x + d0 * math.sin(a0), p.y + d0 * math.cos(a0)), (p.x + d1 * math.sin(a0), p.y + d1 * math.cos(a0)),
                              (p.x + d1 * math.sin(a1), p.y + d1 * math.cos(a1)), (p.x + d0 * math.sin(a1), p.y + d0 * math.cos(a1))])
                dm = (d0 + d1) / 2
                ppm.append(res / (2 * dm * math.tan(math.radians(hfov) / 2)))
    polys = shapely.polygons(np.array(cells)) if cells else np.array([])
    out = (polys, np.array(ppm))
    _cache[key] = out
    return out


_acache = {}


def _cam_classes(world, cam):
    """Per-camera DORI footprints. Viewshed cells form an edge-matched polar grid, so coverage union is exact and fast."""
    polys, ppm = viewshed3d(world, cam)
    key = ("cls", cam["id"], id(polys))
    if key not in _cache:
        out = {}
        for name, thr in DORI:
            m = ppm >= thr if len(polys) else np.array([], bool)
            if m.any():
                out[name] = shapely.coverage_union_all(polys[m])
        _cache[key] = out
    return _cache[key]


def analyse(world, aoi="AOI-1", include_planned=True):
    cams = [c for c in world.d["cameras"].values() if c.get("aoi") == aoi and c.get("type") != "ANPR"
            and (include_planned or not c.get("planned")) and c.get("status") != "offline"]
    sig = (aoi, include_planned, len(world.d["temp_assets"]),
           tuple((c["id"], c["azimuth"], c["fov_deg"], c.get("tilt_deg"), c["height_m"], c.get("range_m"), c.get("resolution_px")) for c in cams))
    if sig in _acache:
        return _acache[sig]
    by_class = {name: [] for name, _ in DORI}
    for c in cams:
        for name, g in _cam_classes(world, c).items():
            by_class[name].append(g)
    order = ["Identify", "Recognise", "Observe", "Detect"]
    cum, acc = {}, []
    for name in order:                                  # cumulative: class or better
        acc += by_class[name]
        cum[name] = shapely.union_all(acc).buffer(0.05) if acc else Polygon()
    cov_union = cum["Detect"]
    zones, blind_feats = [], []
    for zid, z in world.d["zones"].items():
        if z["aoi"] != aoi:
            continue
        walk = world.zone_walk[zid]
        if walk.area <= 0:
            continue
        pct = {name: round(walk.intersection(cum[name]).area / walk.area * 100, 1) for name in order}
        blind = walk.difference(cov_union)
        zones.append({"zone_id": zid, "name": z["name"], "coverage_pct": pct["Detect"], "dori_pct": pct,
                      "counting_pct": pct["Observe"], "search_pct": pct["Recognise"],
                      "blind_m2": round(blind.area, 0), "walkable_m2": round(walk.area, 0)})
        for pg in ([blind] if blind.geom_type == "Polygon" else list(getattr(blind, "geoms", []))):
            if pg.area > 25:
                blind_feats.append({"type": "Feature", "geometry": gj(pg), "properties": {"zone_id": zid, "area_m2": round(pg.area, 0)}})
    tw = sum(r["walkable_m2"] for r in zones) or 1
    overall = {name: round(sum(r["dori_pct"][name] * r["walkable_m2"] for r in zones) / tw, 1) for name in order}
    dori_feats = []
    prev = Polygon()
    for name in order:
        g = cum[name].difference(prev) if not prev.is_empty else cum[name]
        prev = cum[name]
        if not g.is_empty:
            dori_feats.append({"type": "Feature", "geometry": gj(g.simplify(0.5)), "properties": {"class": name}})
    cones = [{"type": "Feature", "geometry": gj(world.cam_cov[c["id"]]), "properties": {"id": c["id"], "planned": bool(c.get("planned"))}}
             for c in cams if c["id"] in world.cam_cov]
    res = {"aoi": aoi, "overall_pct": overall["Detect"], "overall_dori_pct": overall, "dori_thresholds_ppm": dict(DORI),
            "zones": sorted(zones, key=lambda r: r["coverage_pct"]),
            "blind_spots": {"type": "FeatureCollection", "features": blind_feats},
            "dori": {"type": "FeatureCollection", "features": dori_feats},
            "cones": {"type": "FeatureCollection", "features": cones},
            "rules": ["Crowd counting: Observe or better", "Person search: Recognise or better",
                      "Temporary structures act as 3D blockers; re-run after the second survey pass",
                      "Viewshed is planning only – density uses the P-09 monitored area"]}
    if len(_acache) > 16:
        _acache.clear()
    _acache[sig] = res
    return res


def add_planned_camera(world, lon, lat, height=8, azimuth=0, fov=70, rng=55, user=None, tilt=25, vfov=None, resolution=1920):
    x, y = to_xy(lon, lat)
    vs = viewshed(world, x, y, azimuth, fov, rng)
    zid = world.zone_at(x, y)
    n = sum(1 for c in world.d["cameras"].values() if c.get("planned")) + 1
    cid = f"CAM-PLAN-{n:02d}"
    cam = {"id": cid, "name": f"Planned camera {n}", "zone_id": zid, "aoi": world.d["zones"][zid]["aoi"] if zid else "AOI-1",
           "height_m": height, "azimuth": azimuth, "tilt_deg": tilt, "fov_deg": fov, "vfov_deg": vfov or round(fov * 9 / 16, 1),
           "resolution_px": resolution, "range_m": rng, "type": "fixed", "status": "planned", "planned": True, "priority": False,
           "geometry": gj(Point(x, y)), "coverage": gj(vs), "monitored": None, "monitored_area_m2": 0, "calib_status": "Planned",
           "zones_seen": [], "source": "planner"}
    world.save("cameras", cam)
    world.cam_cov[cid] = vs
    world.cam_mon[cid] = Polygon()          # planned cameras never feed density (no calibration yet)
    world.cam_xy[cid] = Point(x, y)
    return cam


def remove_planned(world, cid):
    c = world.d["cameras"].get(cid)
    if c and c.get("planned"):
        world.remove("cameras", cid)
        for d in (world.cam_cov, world.cam_mon, world.cam_xy):
            d.pop(cid, None)


def suggest_cameras(world, aoi="AOI-1", n=5):
    res = analyse(world, aoi, include_planned=True)
    feats = sorted(res["blind_spots"]["features"], key=lambda f: -f["properties"]["area_m2"])[:n]
    out = []
    for f in feats:
        g = from_gj(f["geometry"])
        c = g.representative_point()
        # place on nearest walkable edge looking at the blind spot
        b = g.exterior.coords[0] if g.geom_type == "Polygon" else (c.x, c.y)
        az = (math.degrees(math.atan2(c.x - b[0], c.y - b[1])) + 360) % 360
        lon, lat = to_ll(b[0], b[1])
        out.append({"lon": lon, "lat": lat, "azimuth": round(az, 0), "blind_area_m2": f["properties"]["area_m2"],
                    "zone_id": f["properties"]["zone_id"]})
    return out


def drone_route(world, aoi="AOI-1", launch=None, nofly_buffer=40):
    res = analyse(world, aoi)
    pts = [from_gj(f["geometry"]).representative_point() for f in res["blind_spots"]["features"] if f["properties"]["area_m2"] > 60]
    nofly = unary_union([from_gj(l["geometry"]).buffer(nofly_buffer) for l in world.d["layers"].values()
                         if l["layer"] == "buildings" and (l.get("use") == "temple")])
    pts = [p for p in pts if not nofly.contains(p)]
    if not pts:
        return {"route": None, "waypoints": 0, "nofly": gj(nofly) if not nofly.is_empty else None}
    if launch is None:
        launch = Point(*world.zone_center("Z-PE")) if aoi == "AOI-1" else Point(*world.zone_center("Z-KV"))
    # nearest-neighbour ordering
    order, cur, rest = [launch], launch, pts[:]
    while rest:
        nxt = min(rest, key=lambda p: p.distance(cur))
        rest.remove(nxt)
        order.append(nxt)
        cur = nxt
    # least-cost path between waypoints on a 10 m grid avoiding no-fly polygons (A*)
    path = [ (launch.x, launch.y) ]
    for a, b in zip(order[:-1], order[1:]):
        seg = LineString([(a.x, a.y), (b.x, b.y)])
        if not seg.intersects(nofly):
            path.append((b.x, b.y))
        else:
            path.extend(_astar(a, b, nofly)[1:])
    line = LineString(path)
    return {"route": gj(line), "length_m": round(line.length, 0), "waypoints": len(order) - 1,
            "flight_min": round(line.length / 8 / 60, 1), "nofly": gj(nofly) if not nofly.is_empty else None}


def _astar(a, b, nofly, cell=10.0):
    minx, miny = min(a.x, b.x) - 150, min(a.y, b.y) - 150
    maxx, maxy = max(a.x, b.x) + 150, max(a.y, b.y) + 150
    nx_, ny_ = int((maxx - minx) / cell) + 1, int((maxy - miny) / cell) + 1
    xs = minx + np.arange(nx_) * cell
    ys = miny + np.arange(ny_) * cell
    X, Y = np.meshgrid(xs, ys)
    blocked = shapely.contains_xy(nofly, X.ravel(), Y.ravel()).reshape(ny_, nx_)
    start = (int((a.y - miny) / cell), int((a.x - minx) / cell))
    goal = (int((b.y - miny) / cell), int((b.x - minx) / cell))
    openq = [(0, start)]
    came, g = {}, {start: 0}
    while openq:
        _, cur = heapq.heappop(openq)
        if cur == goal:
            break
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                if di == dj == 0:
                    continue
                nb = (cur[0] + di, cur[1] + dj)
                if not (0 <= nb[0] < ny_ and 0 <= nb[1] < nx_) or blocked[nb]:
                    continue
                ng = g[cur] + math.hypot(di, dj)
                if ng < g.get(nb, 1e18):
                    g[nb] = ng
                    came[nb] = cur
                    heapq.heappush(openq, (ng + math.hypot(goal[0] - nb[0], goal[1] - nb[1]), nb))
    if goal not in came:
        return [(a.x, a.y), (b.x, b.y)]
    cells = [goal]
    while cells[-1] != start:
        cells.append(came[cells[-1]])
    cells.reverse()
    return [(xs[j], ys[i]) for i, j in cells[::3]] + [(b.x, b.y)]
