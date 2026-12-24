"""P-08 Routing and nearest-resource service (Dijkstra on the walking / vehicle network).

Edge cost = length / speed. Walking speed falls with zone density following a Weidmann-style
speed–density curve (configurable in settings). Closed edges are blocked; diverted zones and
restricted emergency corridors are heavily penalised; responders may use corridors.
"""
import math

import networkx as nx
import numpy as np
from shapely.geometry import LineString, Point, MultiLineString
from shapely.ops import unary_union

from ..geo import gj

ACCESS_SPEED = 1.0  # m/s for the straight leg between a point and the network


def walk_speed(world, rho, steps=False):
    """Weidmann (1993): v = v0·(1 − exp(−γ·(1/ρ − 1/ρmax))) → ≈1.34 m/s free, ≈0.33 at 3 p/m², ≈0.16 at 4 p/m².
    Steps / stairs use a separate, lower speed (steps_factor)."""
    w = world.settings.get("weidmann", {"v0": 1.34, "rho_max": 5.4, "gamma": 1.913, "steps_factor": 0.6})
    if rho <= 0.05:
        v = w["v0"]
    elif rho >= w["rho_max"]:
        v = 0.03
    else:
        v = w["v0"] * (1 - math.exp(-w["gamma"] * (1 / rho - 1 / w["rho_max"])))
    v = min(w["v0"], max(0.03, v))
    return v * (w.get("steps_factor", 0.6) if steps else 1.0)


def red_band_zones(world):
    return [z for z, st in world.zone_state.items() if st["cls"] in ("High", "Critical")]


def _weight_fn(world, mode, avoid_zones=(), responder=False, avoid_edges=()):
    avoid_red_zones = set(avoid_zones)
    avoid_zones = set(avoid_zones) | (set(world.avoid_zones) if not responder else set())
    avoid_edges = set(avoid_edges)

    def w(u, v, d):
        eid = d["id"]
        if eid in world.closures and not (responder and mode == "walk"):
            return None
        if eid in avoid_edges:
            return None
        if mode == "vehicle":
            if not d.get("vehicle"):
                return None
            ratio = world.road_ratio.get(eid, 1.0)
            sp = max(d.get("free_speed_kmh") or 25, 5) * max(ratio, 0.05) / 3.6
            if responder:
                sp = max(sp, 15 / 3.6)  # ambulance with siren keeps moving
            return d["length"] / sp * _vehicle_zone_penalty(world, d, avoid_zones if not responder else avoid_red_zones)
        if not d.get("pedestrian", True):
            return None
        zid = d.get("zone_id")
        ed = world.edge_density.get(eid)
        rho = ed[0] if ed else (world.zone_state[zid]["smoothed"] if zid in world.zone_state else 0.3)
        if responder:
            rho = rho * 0.6  # corridor / priority movement
        t = d["length"] / max(walk_speed(world, rho, d.get("steps", False)), 0.03)
        if zid in avoid_zones:
            t *= 25
        if eid in world.restricted_edges and not responder:
            t *= 10
        return t
    return w


def _vehicle_zone_penalty(world, d, avoid_zones):
    return 25 if d.get("zone_id") in avoid_zones else 1


def _xy(pt):
    return (pt[0], pt[1])


def route(world, a_xy, b_xy, mode="walk", avoid_zones=(), responder=False, avoid_edges=(), avoid_red=False):
    """Returns dict(geometry, distance_m, time_s, nodes) or None."""
    na = world.nearest_node(*a_xy, vehicle=(mode == "vehicle"))
    nb = world.nearest_node(*b_xy, vehicle=(mode == "vehicle"))
    if na is None or nb is None:
        return None
    if avoid_red:
        avoid_zones = list(avoid_zones) + red_band_zones(world)
    w = _weight_fn(world, mode, avoid_zones, responder, avoid_edges)
    try:
        t, path = nx.single_source_dijkstra(world.G, na, nb, weight=w)
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return None
    pts = [_xy(a_xy)] + [world.node_point(n) for n in path] + [_xy(b_xy)]
    line = LineString(pts)
    dist = 0.0
    low_conf = False
    for u, v in zip(path[:-1], path[1:]):
        dist += world.G.edges[u, v]["length"]
        ed = world.edge_density.get(world.G.edges[u, v]["id"])
        low_conf = low_conf or bool(ed and ed[1])
    acc = Point(a_xy).distance(Point(world.node_point(na))) + Point(b_xy).distance(Point(world.node_point(nb)))
    total_t = t + acc / ACCESS_SPEED
    return {"geom": line, "geometry": gj(line), "distance_m": round(dist + acc, 1), "time_s": round(total_t, 1),
            "eta_min": round(total_t / 60, 1), "nodes": path, "mode": mode, "low_confidence": low_conf,
            "avoided_zones": list(avoid_zones) if avoid_red else None}


def responder_route(world, kind, from_xy, to_xy, avoid_red=False):
    """Ambulance: drive to nearest vehicle node of incident then walk. Others: walk with priority.
    avoid_red: vehicle leg avoids roads through High / Critical (Red-band) zones (reported-emergency SOP)."""
    if kind == "vehicle":
        r1 = route(world, from_xy, to_xy, "vehicle", responder=True, avoid_red=avoid_red)
        if r1 is None:
            return route(world, from_xy, to_xy, "walk", responder=True)
        end = world.node_point(r1["nodes"][-1])
        r2 = route(world, end, to_xy, "walk", responder=True)
        if r2 is None:
            return r1
        line = LineString(list(r1["geom"].coords)[:-1] + list(r2["geom"].coords))
        return {"geom": line, "geometry": gj(line), "distance_m": round(r1["distance_m"] + r2["distance_m"], 1),
                "time_s": round(r1["time_s"] + r2["time_s"], 1), "eta_min": round((r1["time_s"] + r2["time_s"]) / 60, 1),
                "nodes": r1["nodes"] + r2["nodes"], "mode": "vehicle+walk", "drive_s": r1["time_s"], "walk_s": r2["time_s"]}
    return route(world, from_xy, to_xy, "walk", responder=True)


def times_from(world, xy, mode="walk", responder=True, cutoff=None):
    n = world.nearest_node(*xy, vehicle=(mode == "vehicle"))
    w = _weight_fn(world, mode, responder=responder)
    return n, nx.single_source_dijkstra_path_length(world.G, n, cutoff=cutoff, weight=w)


def nearest_resources(world, target_xy, kind, limit=5, only_available=True, aoi=None, avoid_red=False):
    """kind: team type (QRT, Police, Volunteer, Medical, Traffic, Municipal), 'ambulance', or facility type."""
    out = []
    if kind in ("ambulance", "police_vehicle"):
        cands = [v for v in world.d["vehicles"].values() if v["type"] == kind and (not only_available or v["status"] == "available")]
        for v in cands:
            r = responder_route(world, "vehicle", (v["x"], v["y"]), target_xy, avoid_red=avoid_red)
            if r:
                out.append({"id": v["id"], "name": v["name"], "kind": kind, "eta_min": r["eta_min"], "distance_m": r["distance_m"],
                            "route": r["geometry"], "x": v["x"], "y": v["y"]})
    else:
        tn, times = times_from(world, target_xy, "walk", responder=True)
        teams = [t for t in world.d["teams"].values() if t["type"] == kind and (not only_available or t["status"] == "available")]
        facs = [f for f in world.d["facilities"].values() if f["type"] == kind]
        for t in teams:
            n = world.nearest_node(t["x"], t["y"])
            if n in times:
                acc = math.hypot(t["x"] - world.G.nodes[n]["x"], t["y"] - world.G.nodes[n]["y"])
                sec = times[n] + acc / ACCESS_SPEED
                out.append({"id": t["id"], "name": t["name"], "kind": kind, "eta_min": round(sec / 60, 1), "x": t["x"], "y": t["y"],
                            "status": t["status"]})
        from ..geo import from_gj
        for f in facs:
            p = from_gj(f["geometry"])
            n = world.nearest_node(p.x, p.y)
            if n in times:
                sec = times[n] + p.distance(Point(world.node_point(n))) / ACCESS_SPEED
                out.append({"id": f["id"], "name": f["name"], "kind": kind, "eta_min": round(sec / 60, 1), "x": p.x, "y": p.y})
    out.sort(key=lambda r: r["eta_min"])
    return out[:limit]


def isochrone(world, xy, minutes, mode="walk", speed_factor=1.0):
    """Walk-time area: union of buffered reachable edge portions within `minutes`."""
    budget = minutes * 60 / max(speed_factor, 0.05)
    n0 = world.nearest_node(*xy, vehicle=(mode == "vehicle"))
    w = _weight_fn(world, mode, responder=False)
    times = nx.single_source_dijkstra_path_length(world.G, n0, cutoff=budget, weight=w)
    parts = [Point(xy).buffer(15)]
    for u in times:
        for v in world.G.neighbors(u):
            d = world.G.edges[u, v]
            cost = w(u, v, d)
            if cost is None:
                continue
            rem = budget - times[u]
            if rem <= 0:
                continue
            ux, uy = world.node_point(u)
            vx, vy = world.node_point(v)
            frac = 1.0 if (v in times and times[v] <= budget) else min(1.0, rem / max(cost, 1e-6))
            ex, ey = ux + (vx - ux) * frac, uy + (vy - uy) * frac
            if frac > 0.02:
                parts.append(LineString([(ux, uy), (ex, ey)]).buffer(18, cap_style=1))
    poly = unary_union(parts).simplify(2)
    return poly, sorted(times, key=times.get)


def path_point_at(line: LineString, dist):
    return line.interpolate(min(dist, line.length))
