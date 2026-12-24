"""People-flow simulation with individual walkers (used when there is no real video).

Pilgrims arrive at the entry gates, walk the pedestrian network to their ghat / temple, take the dip (dwell)
and leave through another gate (one-way circulation: the way out avoids the streets used on the way in).
Walking speed falls with local density (Weidmann: 1.2 m/s free → 0 at 5.4 p/m²). Each dot stands for
`scale` people.

Gate control: an open gate admits up to its clear width × 1.3 persons/m/s; a regulated gate half of that;
people arriving at a closed gate are sent to the nearest open gate (counted as redirected). Arrivals above a
gate's capacity wait outside it.

The cameras "see" the walkers inside their calibrated counting areas: every cycle each camera gets a message
in the VA schema (ground positions, people per dot, mean walking direction and how mixed it is). From there
it is the same pipeline as a real VA feed or video: density, heatmap, alerts (crowd thresholds, counter-flow,
flow reversal), forecast and routing.

Scenarios: arrival surge at the gates, and a turn-back (people near a ghat suddenly walk away from it).
"""
import logging
import math
import random

import networkx as nx
import numpy as np
import shapely

from ..geo import from_gj, to_ll
from ..engine import dynamics

log = logging.getLogger("pdt.agents")

DESTS = {"AOI-1": {"Z-PG": 0.45, "Z-MK": 0.15, "Z-PD": 0.15, "Z-VG": 0.15, "Z-KT": 0.10},
         "AOI-2": {"Z-GK": 0.6, "Z-GD": 0.4}}
GATES = {"AOI-1": ["G-01", "G-02", "G-03", "G-04", "G-05", "G-06", "G-07"], "AOI-2": ["G-T1", "G-T3"]}
V0 = 1.25            # free walking speed m/s
PANIC_V = 1.9
CELL = 7.0           # density grid for walking speed (m)
MAX_DOTS = 8000

# phases
IN, TO_SPOT, DWELL, TO_NODE, OUT, BACK = 0, 1, 2, 3, 4, 5

sim = {"active": False}


def _weidmann(rho):
    rho = np.maximum(rho, 0.01)
    v = 1 - np.exp(-1.913 * (1 / rho - 1 / 5.4))
    return np.clip(np.where(rho < 0.5, 1.0, v), 0.08, 1.0)


def _bldg(world):
    """Building footprints for clearance (cached): STRtree, union and its boundary."""
    c = getattr(world, "_agent_bldg", None)
    if c is None:
        geoms = [g for g in world.buildings if g is not None and not g.is_empty]
        bridges = [world.edge_line[d["id"]].buffer(max(float(d.get("width") or 6) / 2, 2) + 1.5)
                   for _, _, d in world.G.edges(data=True) if d.get("kind") == "bridge" and d.get("id") in world.edge_line]
        water = shapely.union_all([g for g in world.water if g is not None and not g.is_empty]) if world.water else shapely.Polygon()
        if bridges and not water.is_empty:
            water = water.difference(shapely.union_all(bridges))      # bridges stay walkable
        shapely.prepare(water)
        union = shapely.union_all(geoms + ([water] if not water.is_empty else [])) if geoms or not water.is_empty else shapely.Polygon()
        shapely.prepare(union)
        c = {"tree": shapely.STRtree(geoms) if geoms else None, "geoms": geoms, "union": union, "water": water, "edge_frac": {}}
        for eid, ln in world.edge_line.items():      # share of each street edge through a mapped building or over water (not bridges)
            if ln.length <= 0:
                continue
            f = 0.0
            if c["tree"] is not None:
                hits = c["tree"].query(ln, predicate="intersects")
                f += sum(ln.intersection(geoms[i]).length for i in hits) / ln.length if len(hits) else 0.0
            if not water.is_empty and water.intersects(ln):
                f += ln.intersection(water).length / ln.length
            if f > 0:
                c["edge_frac"][eid] = min(1.0, f)
        world._agent_bldg = c
    return c


def _finish_route(world, pts, width):
    """Route arrays + usable half-width at each vertex (street width, limited by the gap to the nearest building)."""
    pts = np.asarray(pts, float)
    keep = np.r_[True, np.hypot(*np.diff(pts, axis=0).T) > 0.05]
    pts = pts[keep]
    if len(pts) == 1:
        pts = np.vstack([pts, pts + 0.1])
    cum = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))])
    b = _bldg(world)
    half = np.minimum(np.asarray(width, float) / 2, 4.0) if np.ndim(width) else np.full(len(pts), min(width / 2, 4.0))
    if np.ndim(width):
        half = half[keep]
    if b["tree"] is not None:
        idx, dist = b["tree"].query_nearest(shapely.points(pts), return_distance=True, all_matches=False)
        clear = np.full(len(pts), 99.0)
        clear[idx[0]] = dist
        half = np.clip(np.minimum(half, clear - 0.5), 0.0, 4.0)
    return {"x": pts[:, 0], "y": pts[:, 1], "cum": cum, "len": float(cum[-1]), "half": half}


def _route(world, a, b, weight=None):
    """Shortest walk on the street network along the real street shapes, avoiding edges drawn through buildings."""
    frac = _bldg(world)["edge_frac"]

    def w_default(u, v, d):
        return d["length"] * (1 + 25 * frac.get(d.get("id"), 0.0))
    nodes = nx.shortest_path(world.G, a, b, weight=weight or w_default)
    pts, widths = [world.node_point(nodes[0])], [6.0]
    for u, v in zip(nodes, nodes[1:]):
        d = world.G[u][v]
        ln = world.edge_line.get(d.get("id"))
        cs = list(ln.coords) if ln is not None else [world.node_point(u), world.node_point(v)]
        ux, uy = world.node_point(u)
        if (cs[0][0] - ux) ** 2 + (cs[0][1] - uy) ** 2 > (cs[-1][0] - ux) ** 2 + (cs[-1][1] - uy) ** 2:
            cs = cs[::-1]
        pts.extend(cs[1:])
        widths.extend([float(d.get("width") or 6)] * (len(cs) - 1))
    r = _finish_route(world, pts, np.array(widths))
    r["nodes"] = nodes
    return r


def _path_route(world, nodes):
    """Node path → route along the real street shapes."""
    pts, widths = [world.node_point(nodes[0])], [6.0]
    for u, v in zip(nodes, nodes[1:]):
        d = world.G[u][v]
        ln = world.edge_line.get(d.get("id"))
        cs = list(ln.coords) if ln is not None else [world.node_point(u), world.node_point(v)]
        ux, uy = world.node_point(u)
        if (cs[0][0] - ux) ** 2 + (cs[0][1] - uy) ** 2 > (cs[-1][0] - ux) ** 2 + (cs[-1][1] - uy) ** 2:
            cs = cs[::-1]
        pts.extend(cs[1:])
        widths.extend([float(d.get("width") or 6)] * (len(cs) - 1))
    r = _finish_route(world, pts, np.array(widths))
    r["nodes"] = nodes
    return r


def _clean_from(spot, origin, water):
    """Spot probabilities keeping only spots reachable from `origin` in a straight line without crossing water."""
    pts, p = spot[0], spot[1]
    if water.is_empty:
        return p
    segs = shapely.linestrings(np.stack([np.broadcast_to(origin, pts.shape), pts], axis=1))
    ok = ~shapely.intersects(segs, water)
    q = np.where(ok, p, 0.0)
    return q / q.sum() if q.sum() > 0 else p


def _access_points(world, z, water, k=4):
    """Dip spots of a ghat (near the water edge, on land) and up to k access points on the street network around it.
    Each spot belongs to the access point it can be reached from in a short straight line that does not cross the
    water, so nobody walks across the kund to reach the far bank."""
    c = world.zone_geom[z].centroid
    gr = world.grid.get(z)
    if gr is None or not len(gr["x"]):
        n = world.nearest_node(c.x, c.y)
        nx_, ny_ = world.node_point(n)
        return (np.array([[c.x, c.y]]), np.array([1.0]), np.zeros(1, int)), [(n, nx_, ny_)]
    pts = np.c_[gr["x"], gr["y"]]
    near = (gr["edge_w"] - 1) / 0.45                    # pilgrims gather at the steps near the water
    p = 0.35 + near
    if not water.is_empty:
        p = np.where(shapely.contains_xy(water, pts[:, 0], pts[:, 1]), 0.0, p)
    zone = world.zone_geom[z].buffer(60)
    cand = [i for i, (x, y) in enumerate(world.node_xy) if zone.contains(shapely.Point(x, y))
            and (water.is_empty or not water.contains(shapely.Point(x, y)))]
    if not cand:
        cand = [world.node_ids.index(world.nearest_node(c.x, c.y))]
    cand = cand[:: max(1, len(cand) // 40)]
    cxy = world.node_xy[cand]
    d = np.hypot(pts[:, None, 0] - cxy[None, :, 0], pts[:, None, 1] - cxy[None, :, 1])
    if not water.is_empty:
        segs = shapely.linestrings(np.stack([np.repeat(pts, len(cand), 0), np.tile(cxy, (len(pts), 1))], axis=1))
        d = np.where(shapely.intersects(segs, water).reshape(len(pts), len(cand)), np.inf, d)
    best = np.argmin(d, axis=1)
    reach = np.isfinite(d[np.arange(len(pts)), best])
    mass = np.bincount(best[reach], weights=p[reach], minlength=len(cand))
    keep = [int(j) for j in np.argsort(-mass)[:k] if mass[j] > 0] or [int(np.argmin(np.hypot(cxy[:, 0] - c.x, cxy[:, 1] - c.y)))]
    dk = d[:, keep]
    grp = np.argmin(dk, axis=1)
    grp = np.where(np.isfinite(dk[np.arange(len(pts)), grp]), grp, -1)
    p = np.where(grp >= 0, p, 0.0)
    if p.sum() <= 0:
        p, grp = np.ones(len(pts)), np.zeros(len(pts), int)
    access = [(world.node_ids[cand[j]], float(cxy[j, 0]), float(cxy[j, 1])) for j in keep]
    return (pts, p / p.sum(), grp), access


def _lane_route(world, lane, reverse=False):
    """Planned approach / queue lane (drawn in Planning ▸ Approach lanes): walkers keep to it."""
    from shapely.geometry import shape
    from ..geo import to_xy
    cs = list(shape(lane["geometry"]).coords)
    pts = [to_xy(x, y) for x, y in cs]
    if reverse:
        pts = pts[::-1]
    r = _finish_route(world, pts, float(lane.get("width_m", 4)))
    r["nodes"], r["lane"] = [], lane["id"]
    return r


def start(world, cfg=None):
    """Build routes and start (or restart) the walker simulation for one area."""
    cfg = dict(cfg or {})
    aoi = cfg.get("aoi", "AOI-1")
    gates = [g for g in cfg.get("gates") or GATES.get(aoi, []) if g in world.d["gates"]]
    dests = {z: float(v) for z, v in (cfg.get("destinations") or DESTS.get(aoi, {})).items() if z in world.d["zones"] and float(v) > 0}
    if not gates or not dests:
        raise ValueError("Choose at least one entry gate and one destination")
    tot = sum(dests.values())
    dests = {z: v / tot for z, v in dests.items()}
    gnode = {g: world.nearest_node(*_xy(world.d["gates"][g]["geometry"])) for g in gates}
    spots, access = {}, {}
    water = _bldg(world)["water"]
    for z in dests:
        spots[z], access[z] = _access_points(world, z, water)
    lanes = [l for l in world.d.get("lanes", {}).values() if l.get("status", "Active") == "Active"]
    frac = _bldg(world)["edge_frac"]

    def w_in(u, v, d):
        return d["length"] * (1 + 25 * frac.get(d.get("id"), 0.0))
    routes, r_in, lane_spots = [], {}, {}
    # walking in: gate → each access point of the ghat (one Dijkstra per access point; the graph is undirected)
    for z in dests:
        for a, (node, ax, ay) in enumerate(access[z]):
            _, paths = nx.single_source_dijkstra(world.G, node, weight=w_in)
            for g in gates:
                if gnode[g] in paths:
                    routes.append(_path_route(world, paths[gnode[g]][::-1]))
                    r_in[(g, z, a)] = len(routes) - 1
        for g in gates:                              # a planned lane replaces the network route for that gate and ghat
            lane = next((l for l in lanes if l.get("gate_id") == g and l.get("zone_id") == z and l.get("direction", "in") in ("in", "both")), None)
            if lane:
                routes.append(_lane_route(world, lane))
                r_in[(g, z, "lane")] = len(routes) - 1
                end = (routes[-1]["x"][-1], routes[-1]["y"][-1])
                lane_spots[(g, z)] = _clean_from(spots[z], end, water)
    # one-way circulation: the way out avoids streets used on the way in (×4 cost) and leaves by another gate
    used = set()
    for r in routes:
        ns = r.get("nodes") or []
        used.update(frozenset(e) for e in zip(ns, ns[1:]))

    def w_out(u, v, d):
        return d["length"] * (4.0 if frozenset((u, v)) in used else 1.0) * (1 + 25 * frac.get(d.get("id"), 0.0))
    r_out = {}
    for z in dests:
        for a, (node, ax, ay) in enumerate(access[z]):
            _, paths = nx.single_source_dijkstra(world.G, node, weight=w_out)
            for g in gates:
                if gnode[g] in paths:
                    routes.append(_path_route(world, paths[gnode[g]]))
                    r_out[(z, a, g)] = len(routes) - 1
        for g in gates:
            lane = next((l for l in lanes if l.get("gate_id") == g and l.get("zone_id") == z and l.get("direction") in ("out", "both")), None)
            if lane:
                routes.append(_lane_route(world, lane, reverse=True))
                r_out[(z, "lane", g)] = len(routes) - 1
    sim.clear()
    sim.update({"active": True, "aoi": aoi, "lanes_used": sorted({r["lane"] for r in routes if r.get("lane")}), "gates": gates, "dests": dests, "routes": routes, "r_in": r_in, "r_out": r_out,
                "spots": spots, "access": access, "lane_spots": lane_spots, "gnode": gnode,
                "inflow_pm": float(cfg.get("inflow_pm", 200)), "follow_profile": bool(cfg.get("follow_profile", False)),
                "dwell_min": float(cfg.get("dwell_min", 20)), "scale": max(1, int(cfg.get("scale", 20))),
                "surge": 1.0, "turnback": None, "acc": {g: 0.0 for g in gates}, "outside": {g: 0.0 for g in gates},
                "redirected": {g: 0 for g in gates}, "admitted": {g: [] for g in gates}, "exited": 0,
                "rng": np.random.default_rng(int(cfg.get("seed", 7))), "cfg": {**cfg, "aoi": aoi}, "t": float(world.tsec)})
    _empty()
    _claim_cameras(world, True)
    for _ in range(int(cfg.get("warm_min", 25)) * 2):          # warm start: the area is already busy
        step(world, ingest=False)
    log.info("walker simulation started in %s: %d gates, %d destinations, %d routes", aoi, len(gates), len(dests), len(routes))
    return status(world)


def stop(world):
    if sim.get("active"):
        _claim_cameras(world, False)
    sim.clear()
    sim["active"] = False


def _xy(geom):
    p = from_gj(geom)
    return p.x, p.y


def _empty():
    for k, dt in (("x", float), ("y", float), ("phase", np.int8), ("route", np.int32), ("rout", np.int32), ("s", float),
                  ("sx", float), ("sy", float), ("until", float), ("hd", float), ("vf", float), ("lat", float), ("gate", np.int16), ("dest", np.int16), ("ap", np.int16),
                  ("panic", bool)):
        sim[k] = np.zeros(0, dt)


def _claim_cameras(world, on):
    """While walkers run, the area's cameras count walkers instead of the simulated VA feed (real video keeps priority)."""
    aoi = sim.get("aoi")
    for c in world.d["cameras"].values():
        if c.get("aoi") != aoi or c.get("live_source") == "video":
            continue
        if on and world.cam_mon.get(c["id"]) is not None and not world.cam_mon[c["id"]].is_empty:
            c["live_source"] = "agents"
        elif not on and c.get("live_source") == "agents":
            c.pop("live_source", None)


def _gate_cap_pm(world, g):
    gd = world.d["gates"][g]
    cap = gd.get("clear_width_m", 6) * 1.3 * 60
    return 0.0 if gd["status"] == "Closed" else cap * (0.5 if gd["status"] == "Regulated" else 1.0)


def _nearest_open(world, g):
    best, bd = None, 1e18
    x0, y0 = _xy(world.d["gates"][g]["geometry"])
    for o in sim["gates"]:
        if o != g and world.d["gates"][o]["status"] != "Closed":
            x, y = _xy(world.d["gates"][o]["geometry"])
            d = math.hypot(x - x0, y - y0)
            if d < bd:
                best, bd = o, d
    return best


def _spawn(world, g, n):
    if n <= 0 or len(sim["x"]) >= MAX_DOTS:
        return
    rng = sim["rng"]
    n = min(n, MAX_DOTS - len(sim["x"]))
    dz = list(sim["dests"])
    pr = np.array([sim["dests"][z] * (4.0 if z == sim.get("focus") else 1.0) for z in dz])
    pick = rng.choice(len(dz), size=n, p=pr / pr.sum())
    gi = sim["gates"].index(g)
    for k in set(pick.tolist()):
        z = dz[k]
        m = int((pick == k).sum())
        pts, pw, grp = sim["spots"][z]
        if (g, z, "lane") in sim["r_in"]:          # planned lane: spots reachable from the lane end
            si = rng.choice(len(pts), size=m, p=sim["lane_spots"][(g, z)])
            ri_arr = np.full(m, sim["r_in"][(g, z, "lane")])
            acc = np.maximum(grp[si], 0)
        else:
            si = rng.choice(len(pts), size=m, p=pw)
            acc = grp[si]
            ri_arr = np.array([sim["r_in"].get((g, z, int(a)), -1) for a in acc])
        ok = ri_arr >= 0
        if not ok.any():
            continue
        si, acc, ri_arr, m = si[ok], acc[ok], ri_arr[ok], int(ok.sum())
        sp = pts[si] + rng.uniform(-1.5, 1.5, (m, 2))
        w_ = _bldg(world)["water"]
        if not w_.is_empty:                          # small spread around the spot, never into the water
            wet = shapely.contains_xy(w_, sp[:, 0], sp[:, 1])
            sp[wet] = pts[si][wet]
        gx, gy = _xy(world.d["gates"][g]["geometry"])
        add = {"x": np.full(m, gx) + rng.normal(0, 1.5, m), "y": np.full(m, gy) + rng.normal(0, 1.5, m), "phase": np.full(m, IN, np.int8),
               "route": ri_arr.astype(np.int32), "ap": acc.astype(np.int16), "rout": np.full(m, -1, np.int32), "s": rng.uniform(0, 3, m), "sx": sp[:, 0], "sy": sp[:, 1],
               "until": np.zeros(m), "hd": np.full(m, np.nan), "vf": rng.uniform(0.8, 1.2, m), "lat": rng.uniform(-0.95, 0.95, m), "gate": np.full(m, gi, np.int16),
               "dest": np.full(m, k, np.int16), "panic": np.zeros(m, bool)}
        for key, v in add.items():
            sim[key] = np.concatenate([sim[key], v.astype(sim[key].dtype)])


def _arrivals(world, dt_min):
    prof = dynamics.day_profile(world.hour(), world.settings.get("day_profile", "shahi_snan")) if sim["follow_profile"] else 1.0
    want_pm = sim["inflow_pm"] * prof * sim["surge"]
    for g in sim["gates"]:
        arriving = want_pm * dt_min + sim["outside"][g]
        sim["outside"][g] = 0.0
        tgt = g
        if world.d["gates"][g]["status"] == "Closed":
            tgt = _nearest_open(world, g)
            if tgt is None:                       # every gate closed: people wait outside
                sim["outside"][g] = arriving
                continue
            sim["redirected"][g] += int(arriving)
        cap = _gate_cap_pm(world, tgt) * dt_min
        through = min(arriving, cap)
        sim["outside"][tgt if tgt == g else g] += arriving - through
        sim["acc"][tgt] += through / sim["scale"]
        n = int(sim["acc"][tgt])
        sim["acc"][tgt] -= n
        _spawn(world, tgt, n)
        sim["admitted"][tgt].append((world.tsec, through))


def _local_density(x, y):
    if len(x) == 0:
        return np.zeros(0)
    ix, iy = np.floor(x / CELL).astype(np.int64), np.floor(y / CELL).astype(np.int64)
    key = ix * 1_000_003 + iy
    uniq, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    return cnt[inv] * sim["scale"] / (CELL * CELL)


def _on_route(idx, rid_arr, s_arr):
    """Positions along routes for the agents in idx, each at its own place across the street (lateral offset)."""
    x = np.empty(len(idx))
    y = np.empty(len(idx))
    lat = sim["lat"][idx]
    for rid in np.unique(rid_arr):
        m = rid_arr == rid
        r = sim["routes"][rid]
        s = s_arr[m]
        x[m] = np.interp(s, r["cum"], r["x"])
        y[m] = np.interp(s, r["cum"], r["y"])
        k = np.clip(np.searchsorted(r["cum"], s, side="right") - 1, 0, len(r["x"]) - 2)
        dx, dy = r["x"][k + 1] - r["x"][k], r["y"][k + 1] - r["y"][k]
        ln = np.maximum(np.hypot(dx, dy), 1e-6)
        off = lat[m] * np.interp(s, r["cum"], r["half"])          # stay inside the street / lane, clear of buildings
        x[m] += -dy / ln * off
        y[m] += dx / ln * off
    return x, y


def step(world, ingest=True, dt=10.0, substeps=3):
    """One 30 s cycle: arrivals, movement (3 × 10 s), cameras count what they see."""
    if not sim.get("active"):
        return
    _arrivals(world, dt * substeps / 60)
    for _ in range(substeps):
        _move(world, dt)
    if ingest:
        _cameras(world)


def _move(world, dt):
    n = len(sim["x"])
    if n == 0:
        return
    if sim.get("turnback"):
        _turn(*sim["turnback"])
    x0, y0 = sim["x"].copy(), sim["y"].copy()
    rho = _local_density(sim["x"], sim["y"])
    v = np.where(sim["panic"], PANIC_V, V0 * sim["vf"]) * _weidmann(rho) * dt
    ph = sim["phase"]
    sim["t"] += dt                                     # walkers keep their own clock (warm start runs ahead of the twin)
    now = sim["t"]
    # walking in along the route
    m = ph == IN
    if m.any():
        sim["s"][m] += v[m]
        idx = np.nonzero(m)[0]
        L = np.array([sim["routes"][r]["len"] for r in sim["route"][idx]])
        done = sim["s"][idx] >= L
        sim["s"][idx] = np.minimum(sim["s"][idx], L)
        sim["x"][idx], sim["y"][idx] = _on_route(idx, sim["route"][idx], sim["s"][idx])
        ph[idx[done]] = TO_SPOT
    # walking straight to / from the dip spot
    for phase, tx, ty in ((TO_SPOT, "sx", "sy"), (TO_NODE, None, None)):
        m = ph == phase
        if not m.any():
            continue
        idx = np.nonzero(m)[0]
        if phase == TO_SPOT:
            gx, gy = sim["sx"][idx], sim["sy"][idx]
        else:
            r0 = [sim["routes"][r] for r in sim["rout"][idx]]
            gx, gy = np.array([r["x"][0] for r in r0]), np.array([r["y"][0] for r in r0])
        dx, dy = gx - sim["x"][idx], gy - sim["y"][idx]
        d = np.hypot(dx, dy)
        k = np.minimum(1.0, v[idx] / np.maximum(d, 1e-6))
        sim["x"][idx] += dx * k
        sim["y"][idx] += dy * k
        arrived = d <= v[idx]
        if phase == TO_SPOT:
            a = idx[arrived]
            ph[a] = DWELL
            sim["until"][a] = now + sim["dwell_min"] * 60 * sim["rng"].uniform(0.6, 1.4, len(a))
        else:
            a = idx[arrived]
            ph[a] = OUT
            sim["s"][a] = 0.0
    # dwell → leave by another gate
    m = (ph == DWELL) & ((sim["until"] <= now) | sim["panic"])
    if m.any():
        idx = np.nonzero(m)[0]
        dz = list(sim["dests"])
        for i in idx:
            sim["rout"][i] = _exit_route(world, dz[sim["dest"][i]], int(sim["ap"][i]), sim["gates"][sim["gate"][i]])
        ok = sim["rout"][idx] >= 0
        ph[idx[ok]] = TO_NODE
    # walking out along the exit route
    m = ph == OUT
    if m.any():
        idx = np.nonzero(m)[0]
        sim["s"][idx] += v[idx]
        L = np.array([sim["routes"][r]["len"] for r in sim["rout"][idx]])
        sim["x"][idx], sim["y"][idx] = _on_route(idx, sim["rout"][idx], np.minimum(sim["s"][idx], L))
        gone = idx[sim["s"][idx] >= L]
    else:
        gone = np.zeros(0, int)
    # turned back on the way in: walk back to the entry gate
    m = ph == BACK
    tb = sim.get("turnback")
    if tb:                                             # close to the scare people first get straight away from it, then disperse
        cx, cy, rad = tb
        dd = np.hypot(sim["x"] - cx, sim["y"] - cy)
        flee = m & sim["panic"] & (dd <= rad * 1.6)
        if flee.any():
            f = np.nonzero(flee)[0]
            ux, uy = (sim["x"][f] - cx) / np.maximum(dd[f], 1), (sim["y"][f] - cy) / np.maximum(dd[f], 1)
            sim["x"][f] += ux * v[f]
            sim["y"][f] += uy * v[f]
            gone = np.concatenate([gone, f[dd[f] + v[f] > rad * 1.6]])
            m = m & ~flee
    if m.any():
        idx = np.nonzero(m)[0]
        sim["s"][idx] -= v[idx]
        sim["x"][idx], sim["y"][idx] = _on_route(idx, sim["route"][idx], np.maximum(sim["s"][idx], 0))
        gone = np.concatenate([gone, idx[sim["s"][idx] <= 0]])
    _out_of_buildings(world)
    # heading from the movement of this step (bearing, degrees from north); people standing still keep none
    dx, dy = sim["x"] - x0, sim["y"] - y0
    moving = np.hypot(dx, dy) > 0.3
    sim["hd"] = np.where(moving, np.degrees(np.arctan2(dx, dy)) % 360, np.nan)
    sim["exited"] += len(gone) * sim["scale"]
    _remove(gone)


def _out_of_buildings(world):
    """Nobody stands inside a building footprint or in the water (outside bridges): move them just outside it."""
    b = _bldg(world)
    if b["tree"] is None or not len(sim["x"]):
        return
    inside = shapely.contains_xy(b["union"], sim["x"], sim["y"])
    if not inside.any():
        return
    idx = np.nonzero(inside)[0]
    pts = shapely.points(sim["x"][idx], sim["y"][idx])
    near = shapely.get_coordinates(shapely.shortest_line(pts, shapely.boundary(b["union"])))[1::2]
    vx, vy = near[:, 0] - sim["x"][idx], near[:, 1] - sim["y"][idx]
    d = np.maximum(np.hypot(vx, vy), 1e-6)
    sim["x"][idx] = near[:, 0] + vx / d * 0.6
    sim["y"][idx] = near[:, 1] + vy / d * 0.6


def _exit_route(world, z, acc, entry_gate):
    """Leave from the same side of the ghat by the nearest open gate other than the entry gate (one-way circulation)."""
    best, bl = -1, 1e18
    for g in sim["gates"]:
        if world.d["gates"][g]["status"] == "Closed":
            continue
        r = sim["r_out"].get((z, "lane", g))        # a planned way-out lane first
        if r is None:
            r = sim["r_out"].get((z, acc, g))
        if r is None:
            continue
        ln = sim["routes"][r]["len"] * (1.0 if g != entry_gate or len(sim["gates"]) == 1 else 3.0)
        if ln < bl:
            best, bl = r, ln
    return best


def _remove(idx):
    if len(idx) == 0:
        return
    keep = np.ones(len(sim["x"]), bool)
    keep[idx] = False
    for k in ("x", "y", "phase", "route", "rout", "s", "sx", "sy", "until", "hd", "vf", "lat", "gate", "dest", "ap", "panic"):
        sim[k] = sim[k][keep]


def _cameras(world):
    """Each camera in the area reports the walkers inside its counting area (VA schema, people per dot)."""
    from ..engine import pipeline
    x, y = sim["x"], sim["y"]
    for c in world.d["cameras"].values():
        if c.get("live_source") != "agents":
            continue
        mon = world.cam_mon.get(c["id"])
        inside = shapely.contains_xy(mon, x, y) if len(x) else np.zeros(0, bool)
        px, py = x[inside], y[inside]
        lon, lat = to_ll(px, py) if len(px) else (np.zeros(0), np.zeros(0))
        hd = sim["hd"][inside]
        hd = hd[~np.isnan(hd)]
        if len(hd):
            a = np.radians(hd)
            sx, sy = np.sin(a).mean(), np.cos(a).mean()
            direction, spread = math.degrees(math.atan2(sx, sy)) % 360, 1 - math.hypot(sx, sy)
        else:
            direction, spread = world.zone_flow.get(c.get("zone_id"), 0.0), 0.0
        msg = {"camera_id": c["id"], "time": world.iso(), "event_type": "crowd", "source": "SIM-AGENTS", "count": int(len(px) * sim["scale"]),
               "ground_points": [[round(float(a), 7), round(float(b), 7)] for a, b in zip(np.atleast_1d(lon), np.atleast_1d(lat))],
               "point_weight": sim["scale"], "direction_deg": round(direction, 1), "direction_spread": round(spread, 2),
               "spread_measured": len(hd) >= 3, "confidence": 0.9}
        pipeline.ingest_crowd(world, msg)
    from ..engine import simulator
    simulator.feed_msg(world, "VA-CROWD", f"walker simulation: {len(x)} dots × {sim['scale']}")


# ---------------------------------------------------------------------------------------------- scenarios
def surge(mult=2.0, zid=None):
    """More arrivals at every gate; with a ghat given, most of them head there."""
    sim["surge"] = float(mult)
    sim["focus"] = zid if zid in sim.get("dests", {}) else None


def turn_back(world, zid, radius=180.0):
    """People within `radius` m of the zone suddenly walk away from it (panic / rumour). Until calm() anyone who
    reaches the area turns round too – the rumour travels with the crowd."""
    c = world.zone_geom[zid].centroid
    sim["turnback"] = (c.x, c.y, radius)
    return _turn(c.x, c.y, radius)


def _turn(cx, cy, radius):
    near = np.hypot(sim["x"] - cx, sim["y"] - cy) <= radius
    ph = sim["phase"]
    sim["panic"] |= near
    # in a panic people retreat the way they came: walkers on the way in, going to the water and at the water all turn
    # round and walk back along their entry route (not the one-way exit route, which leaves sideways)
    back = near & np.isin(ph, [IN, TO_SPOT, DWELL])
    if back.any():
        idx = np.nonzero(back)[0]
        L = np.array([sim["routes"][int(r)]["len"] for r in sim["route"][idx]])
        sim["s"][idx] = np.minimum(sim["s"][idx], L)
    ph[back] = BACK
    return int(near.sum() * sim["scale"])


def calm():
    sim["panic"][:] = False
    sim["turnback"] = None
    sim["surge"] = 1.0
    sim["focus"] = None


# ---------------------------------------------------------------------------------------------- read-out
def status(world, with_dots=True):
    if not sim.get("active"):
        return {"active": False, "defaults": {"aoi": "AOI-1", "inflow_pm": 200, "dwell_min": 20, "scale": 20, "follow_profile": False,
                                              "gates": GATES, "destinations": DESTS}}
    ph = sim["phase"]
    n = len(ph)
    sc = sim["scale"]
    gates = []
    for g in sim["gates"]:
        gd = world.d["gates"][g]
        recent = [v for t, v in sim["admitted"][g] if t > world.tsec - 300]
        sim["admitted"][g] = [(t, v) for t, v in sim["admitted"][g] if t >= world.tsec - 600]
        x, y = _xy(gd["geometry"])
        lon, lat = to_ll(x, y)
        gates.append({"id": g, "name": gd["name"], "zone_id": gd["zone_id"], "status": gd["status"], "lon": lon, "lat": lat,
                      "inflow_pm": round(sum(recent) / 5, 0), "capacity_pm": round(_gate_cap_pm(world, g), 0),
                      "waiting_outside": int(sim["outside"][g]), "redirected": sim["redirected"][g]})
    out = {"active": True, "aoi": sim["aoi"], "scale": sc, "config": sim["cfg"], "surge": sim["surge"],
           "people": int(n * sc), "inbound": int(((ph == IN) | (ph == TO_SPOT)).sum() * sc), "at_ghat": int((ph == DWELL).sum() * sc),
           "outbound": int(((ph == OUT) | (ph == TO_NODE) | (ph == BACK)).sum() * sc), "panic": int(sim["panic"].sum() * sc),
           "exited": sim["exited"], "gates": gates, "destinations": sim["dests"]}
    if with_dots and n:
        lon, lat = to_ll(sim["x"], sim["y"])
        code = np.where(sim["panic"], 3, np.where((ph == IN) | (ph == TO_SPOT), 0, np.where(ph == DWELL, 1, 2)))
        hd = np.nan_to_num(sim["hd"], nan=-1)
        out["dots"] = np.round(np.c_[lon, lat], 6).tolist()
        out["kind"] = code.tolist()          # 0 walking in, 1 at the ghat, 2 walking out, 3 turned back / fleeing
        out["heading"] = np.round(hd).astype(int).tolist()
        # density of the walkers on a 5 m grid (people per m²), for the density view
        cs = 5.0
        ix, iy = np.floor(sim["x"] / cs).astype(np.int64), np.floor(sim["y"] / cs).astype(np.int64)
        cells, cnt = np.unique(np.c_[ix, iy], axis=0, return_counts=True)
        dens = cnt * sc / (cs * cs)
        keep = dens >= 0.2
        clon, clat = to_ll((cells[keep, 0] + 0.5) * cs, (cells[keep, 1] + 0.5) * cs)
        out["density"] = np.round(np.c_[clon, clat, dens[keep]], 6).tolist()
        out["density_cell_m"] = cs
    out["lanes_used"] = sim.get("lanes_used", [])
    return out


# ------------------------------------------------------------------------------------------------ past → now → future
BASE_DWELL = 20.0


def projection(world, aoi="AOI-1", arrivals_pct=100.0, gates_open=None, dwell_min=None, follow_profile=True, surge=None,
               past_min=120, horizon_min=120):
    """People in the area: what the cameras counted (past), what is there now, and what the settings give next.

    Arrivals per minute are read from the past: arrivals = change in people + people leaving (people / time at the ghat).
    Future = a minute-by-minute stock-and-flow run from the people there now:
        people(t+1) = people(t) + arrivals(t) − people(t) / time at the ghat
    "As now": the arrivals the past implies, following the day's arrival curve. "With settings": the same scaled by the
    arrival %, the share of gates open, a surge, and the chosen time at the ghat."""
    from .. import db
    run = sim if sim.get("active") and sim.get("aoi") == aoi else {}
    surge = float(surge if surge is not None else run.get("surge", 1.0))
    dwell = max(2.0, float(dwell_min if dwell_min is not None else BASE_DWELL))
    zones = [z for z, d in world.d["zones"].items() if d.get("aoi") == aoi]
    area = sum((world.d["zones"][z].get("net_area_m2") or 0) + (world.d["zones"][z].get("step_area_m2") or 0) for z in zones)
    gates = [g for g in GATES.get(aoi, []) if g in world.d["gates"]]
    n_open = len(gates) if gates_open is None else max(0, min(int(gates_open), len(gates)))
    now_t = world.tsec
    rows = db.query_density(now_t - past_min * 60, now_t)
    by_t = {}
    for r in rows:
        if r["zone_id"] in zones:
            by_t[r["tsec"]] = by_t.get(r["tsec"], 0) + (r["count"] or 0)
    past = sorted((t, n) for t, n in by_t.items() if t < now_t)
    if len(past) > 90:
        k = len(past) / 90
        past = [past[int(i * k)] for i in range(90)] + [past[-1]]
    people_now = sum(int((world.zone_state.get(z) or {}).get("count") or 0) for z in zones)
    past = [(round((t - now_t) / 60, 1), int(n)) for t, n in past] + [(0.0, people_now)]
    h0 = world.hour()
    prof = lambda m: dynamics.day_profile((h0 + m / 60) % 24, world.settings.get("day_profile", "shahi_snan"))
    p_now = max(prof(0), 0.05)
    rec = [(m, n) for m, n in past if m >= -30]
    if len(rec) >= 3 and rec[-1][0] - rec[0][0] >= 5:
        dm = rec[-1][0] - rec[0][0]
        avg = sum(n for _, n in rec) / len(rec)
        implied = max(0.0, (rec[-1][1] - rec[0][1]) / dm + avg / BASE_DWELL)
    else:
        implied = people_now / BASE_DWELL

    def run_model(rate, dw):
        p, out, peak = float(people_now), [(0.0, people_now)], (0, people_now)
        for m in range(1, horizon_min + 1):
            p = max(0.0, p + rate(m) - p / dw)
            if p > peak[1]:
                peak = (m, int(p))
            if m % 2 == 0 or m == horizon_min:
                out.append((float(m), int(p)))
        return out, peak
    curve = lambda m: prof(m) / p_now if follow_profile else 1.0
    gate_share = (n_open / len(gates)) if gates else 1.0
    asnow_rate = lambda m: implied * prof(m) / p_now
    plan_rate = lambda m: implied * arrivals_pct / 100 * gate_share * surge * curve(m)
    asnow, asnow_peak = run_model(asnow_rate, BASE_DWELL)
    plan, plan_peak = run_model(plan_rate, dwell)
    safe, crit = int(area * 3.0), int(area * 4.0)
    over = lambda ser: next((m for m, n in ser if n >= safe), None)
    return {"aoi": aoi, "now": world.iso(), "hour": round(h0, 2), "people_now": people_now, "zones": len(zones), "area_m2": round(area),
            "past": past, "plan": plan, "as_now": asnow, "safe": safe, "critical": crit,
            "past_start": past[0][1] if past else people_now, "past_min": -past[0][0] if past else 0,
            "change_30": (rec[-1][1] - rec[0][1]) if len(rec) >= 2 else 0,
            "arrivals_pm": round(implied), "leaving_pm": round(people_now / BASE_DWELL), "plan_arrivals_pm": round(plan_rate(0)),
            "gates": len(gates), "gates_open": n_open, "base_dwell": BASE_DWELL,
            "params": {"arrivals_pct": arrivals_pct, "gates_open": n_open, "dwell_min": dwell, "follow_profile": follow_profile, "surge": surge},
            "plan_peak": {"min": plan_peak[0], "people": plan_peak[1]}, "as_now_peak": {"min": asnow_peak[0], "people": asnow_peak[1]},
            "plan_end": plan[-1][1], "as_now_end": asnow[-1][1], "plan_over_safe_min": over(plan), "as_now_over_safe_min": over(asnow)}
