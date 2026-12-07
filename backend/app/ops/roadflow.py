"""Road density from one camera: carry the flow seen by a camera along the road network (5-6 km buffer).

A camera on a road sees a density rho0 (persons / m2 of the ground it sees). Pilgrims on an approach road
move as a stream, so the camera fixes the stream's flow there:

    q0 = rho0 * v(rho0) * w0          [persons / s]       v = Weidmann speed-density relation, w0 = walkable width

That flow is carried along every road and pedestrian corridor within ``buffer_m`` network distance of the
camera (both directions), on a shortest-path tree from the camera:

* at junctions the flow splits in proportion to the walkable width of the onward branches (a proxy for
  their capacity); an optional attrition (% per km) models people leaving or joining the stream;
* the density on each 50 m segment follows from its own width: rho = q / (w * v(rho)) on the free-flow
  branch of the fundamental diagram, so the same stream is denser on narrow roads;
* where the flow exceeds a segment's capacity (about 1.22 persons / (m s) of width at rho ~ 1.9) the segment is
  a bottleneck: it runs at capacity at congested density, and a queue builds behind it, whose length after
  ``horizon_s`` is excess * horizon / (rho_queue * w);
* time: the counts the camera sees move with the stream. Downstream of the camera (towards the ghats) the
  segment at distance x shows the camera count of x / v seconds ago; upstream, the count the camera will see
  in x / v seconds. The uploaded clip is looped, so this gives a spatial pattern that follows the clip;
* uncertainty widens with distance: +-(15 % + 10 % per km) by default.

This is an EXTRAPOLATION from one camera, not a measurement of the far road: side streets, stops, vehicles
and shuttles are not seen. Use it to see where a stream like the one in the clip would get dense, and add
cameras (or counts) on the long roads to correct it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import networkx as nx
from shapely.geometry import LineString, MultiLineString, Point
from shapely.ops import substring, unary_union
from shapely.strtree import STRtree

from .dynamics import JAM, V0, weidmann_speed

LINE_TYPES = ("road", "corridor", "emergency_corridor")
DEFAULT_WIDTH = {"road": 7.0, "corridor": 4.0, "emergency_corridor": 4.0}
MAX_SNAP_M = 150.0


def specific_flow(rho: float) -> float:
    return rho * weidmann_speed(rho)


def _capacity_point() -> tuple[float, float]:
    best = (0.0, 0.0)
    r = 0.05
    while r < JAM:
        q = specific_flow(r)
        if q > best[1]:
            best = (r, q)
        r += 0.01
    return best


RHO_CAP, Q_CAP = _capacity_point()  # ~1.9 p/m2, ~1.22 p/(m s)


def density_for_flow(q_spec: float, congested: bool = False) -> float:
    """Inverse of the fundamental diagram: density carrying ``q_spec`` persons / (m s)."""
    if q_spec <= 0:
        return 0.0
    if q_spec >= Q_CAP:
        return RHO_CAP
    lo, hi = (RHO_CAP, JAM) if congested else (0.0, RHO_CAP)
    for _ in range(60):
        mid = (lo + hi) / 2
        f = specific_flow(mid)
        if congested:
            lo, hi = (mid, hi) if f > q_spec else (lo, mid)
        else:
            lo, hi = (mid, hi) if f < q_spec else (lo, mid)
    return (lo + hi) / 2


def road_width(p: dict, pk_type: str) -> float:
    """Carriageway / corridor width in metres from the feature's attributes."""
    for k in ("width_m", "width"):
        try:
            v = float(p.get(k))
            if v > 0:
                return v
        except (TypeError, ValueError):
            pass
    try:
        lanes = float(p.get("lanes"))
        if lanes > 0:
            return lanes * 3.5 + 2.0  # lanes plus footpaths
    except (TypeError, ValueError):
        pass
    return DEFAULT_WIDTH.get(pk_type, 6.0)


@dataclass
class Edge:
    u: tuple
    v: tuple
    geom: LineString
    name: str
    fid: str
    width: float  # walkable width
    synthetic: bool


def build_network(features: list[dict], proj, centre: tuple[float, float], buffer_m: float, walk_share: float):
    """Noded road / corridor graph (local metres) within ``buffer_m`` of ``centre``."""
    src = []
    cx, cy = centre
    reach = Point(cx, cy).buffer(buffer_m * 1.05)
    for f in features:
        p = f.get("properties") or {}
        t = p.get("pk_type")
        g = f.get("geometry") or {}
        if t not in LINE_TYPES or g.get("type") not in ("LineString", "MultiLineString"):
            continue
        if p.get("enabled") in (False, 0, "false"):
            continue
        geo = proj.to_local(g)
        parts = list(geo.geoms) if isinstance(geo, MultiLineString) else [geo]
        for ln in parts:
            if ln.length < 0.5 or not ln.intersects(reach):
                continue
            w = road_width(p, t) * (walk_share if t == "road" else 1.0)
            src.append((ln, {"name": p.get("name") or str(f.get("id")), "fid": str(f.get("id")), "width": max(w, 0.5),
                             "synthetic": bool(p.get("synthetic"))}))
    if not src:
        return None, []
    noded = unary_union([s[0] for s in src])
    pieces = list(noded.geoms) if hasattr(noded, "geoms") else [noded]
    tree = STRtree([s[0] for s in src])
    g = nx.Graph()
    edges: dict[tuple, Edge] = {}

    def key(pt):
        return (round(pt[0], 1), round(pt[1], 1))

    for pc in pieces:
        if not isinstance(pc, LineString) or pc.length < 0.5:
            continue
        mid = pc.interpolate(0.5, normalized=True)
        j = int(tree.nearest(mid))
        meta = src[j][1]
        u, v = key(pc.coords[0]), key(pc.coords[-1])
        if u == v:
            continue
        e = Edge(u, v, pc, meta["name"], meta["fid"], meta["width"], meta["synthetic"])
        k = (u, v) if (u, v) not in edges else (u, v, len(edges))
        edges[k] = e
        g.add_edge(u, v, key=k, length=pc.length)
    return g, edges


def _series_at(series: list[tuple[float, float]], t: float, period: float) -> float:
    """Linear interpolation in a looped series [(t, value)]."""
    if not series:
        return 0.0
    if len(series) == 1 or period <= 0:
        return series[0][1]
    tt = t % period
    for i in range(len(series) - 1):
        t0, v0 = series[i]
        t1, v1 = series[i + 1]
        if t0 <= tt <= t1:
            return v0 + (v1 - v0) * (tt - t0) / max(t1 - t0, 1e-6)
    return series[-1][1]


def road_density(features: list[dict], proj, cam_lonlat: tuple[float, float], rho_series: list[tuple[float, float]], *,
                 t: float = 0.0, period: float | None = None, buffer_m: float = 6000.0, seg_m: float = 50.0,
                 walk_share: float = 0.6, attrition_pct_km: float = 0.0, horizon_s: float = 900.0,
                 towards: tuple[float, float] | None = None, direction: str = "to_ghat",
                 unc_base: float = 0.15, unc_per_km: float = 0.10, band=None) -> dict:
    """Density on every road segment within ``buffer_m`` (network distance) of the camera.

    ``rho_series``: [(t_s, persons / m2)] measured at the camera (looped with ``period``).
    ``towards``: local x, y of the ghats; the side of the camera that leads there is 'downstream' when
    ``direction`` is 'to_ghat' (pilgrims walking to the river), 'upstream' when it is 'from_ghat'.
    """
    cx, cy = proj.lonlat_to_xy(*cam_lonlat)
    g, edges = build_network(features, proj, (cx, cy), buffer_m, walk_share)
    if not edges:
        raise ValueError("there are no roads or pedestrian corridors near the camera: add road lines (Data folder, or fetch OpenStreetMap roads)")
    cam = Point(cx, cy)
    k_near, e_near = min(edges.items(), key=lambda kv: kv[1].geom.distance(cam))
    snap = e_near.geom.distance(cam)
    if snap > MAX_SNAP_M:
        raise ValueError(f"the camera is {snap:.0f} m from the nearest road; place it on a road (within {MAX_SNAP_M:.0f} m)")
    s = e_near.geom.project(cam)
    L = e_near.geom.length
    period = period or (rho_series[-1][0] + 1.0 if rho_series else 1.0)
    rho0_now = _series_at(rho_series, t, period)
    w0 = e_near.width

    # camera node splits its edge in two
    g.remove_edge(e_near.u, e_near.v)
    CAM = ("CAM",)
    halves = []
    for end, part in ((e_near.u, substring(e_near.geom, s, 0) if s > 0.01 else None), (e_near.v, substring(e_near.geom, s, L) if L - s > 0.01 else None)):
        if part is None or part.length < 0.01:
            continue
        kk = ("cam", end)
        edges[kk] = Edge(CAM, end, part if isinstance(part, LineString) else LineString(part), e_near.name, e_near.fid, e_near.width, e_near.synthetic)
        g.add_edge(CAM, end, key=kk, length=part.length)
        halves.append((end, kk))
    del edges[k_near]

    dist, paths = nx.single_source_dijkstra(g, CAM, cutoff=buffer_m, weight="length")
    # which side leads to the ghats?
    side_of = {}
    for end, _ in halves:
        side_of[end] = end
    for n, pth in paths.items():
        if len(pth) >= 2:
            side_of[n] = pth[1]
    side_names = {}
    if towards is not None and len(halves) == 2:
        tx, ty = towards
        d = {end: math.hypot(end[0] - tx, end[1] - ty) for end, _ in halves}
        near_end = min(d, key=d.get)
        for end, _ in halves:
            to_ghat = end == near_end
            side_names[end] = ("downstream" if to_ghat else "upstream") if direction == "to_ghat" else ("upstream" if to_ghat else "downstream")
    else:
        for i, (end, _) in enumerate(halves):
            side_names[end] = "downstream" if i == 0 else "upstream"

    # flow share of every node: splits at junctions by onward walkable width
    children: dict[tuple, list[tuple]] = {}
    for n, pth in paths.items():
        if len(pth) >= 2:
            children.setdefault(pth[-2], []).append(n)

    def ekey(a, b):
        return g.edges[a, b]["key"]

    share = {CAM: 1.0}
    order = sorted(paths, key=lambda n: dist[n])
    for n in order:
        kids = children.get(n, [])
        if not kids:
            continue
        if n == CAM:
            for kd in kids:
                share[kd] = 1.0  # the same stream passes on both sides
            continue
        ws = [edges[ekey(n, kd)].width for kd in kids]
        tot = sum(ws) or 1.0
        for kd, w in zip(kids, ws):
            share[kd] = share[n] * w / tot

    segs = []
    q_cam_now = specific_flow(rho0_now) * w0
    for n in order:
        if n == CAM:
            continue
        parent = paths[n][-2]
        e = edges[ekey(parent, n)]
        geom = e.geom
        # orient from parent to n
        if Point(geom.coords[0]).distance(Point(parent if parent != CAM else (cx, cy))) > Point(geom.coords[-1]).distance(Point(parent if parent != CAM else (cx, cy))):
            geom = LineString(list(geom.coords)[::-1])
        d0 = dist[parent]
        side = side_names.get(side_of.get(n), "downstream")
        nseg = max(1, int(math.ceil(geom.length / seg_m)))
        for i in range(nseg):
            a, b = i * geom.length / nseg, (i + 1) * geom.length / nseg
            x = d0 + (a + b) / 2
            if x > buffer_m:
                break
            v_cam = max(weidmann_speed(rho0_now), 0.3)
            lag = x / v_cam
            tt = t - lag if side == "downstream" else t + lag
            rho_c = _series_at(rho_series, tt, period)
            q = specific_flow(rho_c) * w0 * share[n] * (1 - attrition_pct_km / 100.0) ** (x / 1000.0)
            q_spec = q / e.width
            bottleneck = q_spec > Q_CAP
            rho = density_for_flow(min(q_spec, Q_CAP), congested=bottleneck)
            if bottleneck:
                rho = density_for_flow(Q_CAP * 0.999, congested=True)
            unc = unc_base + unc_per_km * x / 1000.0
            piece = substring(geom, a, b)
            lonlat = [list(proj.xy_to_lonlat(px, py)) for px, py in piece.coords]
            segs.append({"coords": [[round(float(lo), 7), round(float(la), 7)] for lo, la in lonlat], "dist_m": round(x, 1), "side": side,
                         "name": e.name, "fid": e.fid, "width_m": round(e.width, 1), "length_m": round(b - a, 1),
                         "flow_pps": round(min(q, Q_CAP * e.width), 3), "density": round(rho, 3), "low": round(rho * (1 - unc), 3),
                         "high": round(min(rho * (1 + unc), JAM), 3), "speed_ms": round(weidmann_speed(rho), 2),
                         "bottleneck": bool(bottleneck), "excess_pps": round(max(0.0, q - Q_CAP * e.width), 3), "queue": False,
                         "synthetic": e.synthetic, "_node": n, "_parent": parent})

    # queues behind bottlenecks: persons stored over the horizon fill the segments upstream of it
    by_node: dict[tuple, list[dict]] = {}
    for sg in segs:
        by_node.setdefault(sg["_node"], []).append(sg)
    for sg in [s for s in segs if s["bottleneck"]]:
        stored = sg["excess_pps"] * horizon_s
        # upstream of a downstream-side bottleneck = towards the camera; of an upstream-side one = away from it
        cand = [s for s in segs if s["side"] == sg["side"] and not s["bottleneck"] and
                ((sg["side"] == "downstream" and s["dist_m"] < sg["dist_m"]) or (sg["side"] == "upstream" and s["dist_m"] > sg["dist_m"]))]
        cand.sort(key=lambda s: abs(s["dist_m"] - sg["dist_m"]))
        for s in cand:
            if stored <= 0:
                break
            rq = density_for_flow(Q_CAP * 0.9, congested=True)
            hold = rq * s["width_m"] * s["length_m"]
            s.update(queue=True, density=round(rq, 3), low=round(rq * 0.85, 3), high=round(min(rq * 1.15, JAM), 3), speed_ms=round(weidmann_speed(rq), 2))
            stored -= hold
        sg["queue_unplaced_persons"] = round(max(stored, 0.0))

    for sg in segs:
        sg.pop("_node", None)
        sg.pop("_parent", None)
        if band:
            sg["band"] = band(sg["density"])
    persons = sum(s["density"] * s["width_m"] * s["length_m"] for s in segs)
    km = sum(s["length_m"] for s in segs) / 1000.0
    worst = max(segs, key=lambda s: s["density"]) if segs else None
    # profile for charts: max density per 100 m bin, per side
    prof: dict[str, dict[int, dict]] = {"downstream": {}, "upstream": {}}
    for s in segs:
        b = int(s["dist_m"] // 100)
        cur = prof[s["side"]].get(b)
        if cur is None or s["density"] > cur["density"]:
            prof[s["side"]][b] = {"dist_m": b * 100 + 50, "density": s["density"], "low": s["low"], "high": s["high"]}
    return {
        "camera": {"lon": cam_lonlat[0], "lat": cam_lonlat[1], "snapped_m": round(snap, 1), "road": e_near.name, "width_m": round(w0, 1),
                   "density": round(rho0_now, 3), "flow_pps": round(q_cam_now, 3), "flow_pph": int(q_cam_now * 3600)},
        "segments": segs,
        "profile": {k: [v[b] for b in sorted(v)] for k, v in prof.items()},
        "summary": {"road_km": round(km, 2), "persons_on_roads": int(persons), "segments": len(segs),
                    "bottlenecks": sum(1 for s in segs if s["bottleneck"]), "queue_segments": sum(1 for s in segs if s["queue"]),
                    "max_density": worst["density"] if worst else None, "max_at": worst["name"] if worst else None,
                    "max_dist_m": worst["dist_m"] if worst else None,
                    "reach_m": {k: max((s["dist_m"] for s in segs if s["side"] == k), default=0.0) for k in ("downstream", "upstream")},
                    "synthetic_roads": any(s["synthetic"] for s in segs)},
        "params": {"buffer_m": buffer_m, "seg_m": seg_m, "walk_share": walk_share, "attrition_pct_km": attrition_pct_km, "horizon_s": horizon_s,
                   "direction": direction, "uncertainty": f"+-({int(unc_base * 100)} % + {int(unc_per_km * 100)} % per km)",
                   "capacity_p_ms": round(Q_CAP, 3), "capacity_density": round(RHO_CAP, 2), "v0": V0},
        "method": ("Flow at the camera = density x Weidmann speed x walkable width, carried along a shortest-path tree of the roads within "
                   "the buffer; split at junctions by width; density per 50 m segment from the fundamental diagram for its width; "
                   "bottlenecks run at capacity with a queue upstream; counts move with the stream (time lag x / v). "
                   "Extrapolation from one camera, not a measurement."),
    }
