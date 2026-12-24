"""UC-01 Site suitability of temporary infrastructure: weighted overlay (AHP-style weights) of factor
maps on a 20 m grid; distances to ghats / hospitals measured on the walking network; exclusions;
best-location search with minimum area and spacing."""
import math
import random

import networkx as nx
import numpy as np
import shapely
from shapely.geometry import Point, box
from shapely.ops import unary_union

from ..geo import gj, from_gj, to_ll

CELL = 20.0

# Components the planner can choose from. Each raw measure is turned into a 0–100 value by a class table
# (upper bound of the class → value); the planner can edit both the classes' values and the component weights.
COMPONENTS = {
    "slope":    {"label": "Flat ground (slope from DTM)", "unit": "% slope", "classes": [[2, 100], [5, 75], [8, 35], [None, 0]],
                 "what": "Ground slope from the terrain model; tents, camps and toilets need flat land."},
    "flood":    {"label": "Away from flood / river edge", "unit": "m from the river edge", "classes": [[60, 0], [120, 30], [250, 70], [None, 100]],
                 "what": "Straight-line distance to the Godavari water edge."},
    "road":     {"label": "Road access", "unit": "m to a vehicle road", "classes": [[50, 100], [150, 75], [300, 40], [None, 0]],
                 "what": "Distance to the nearest road open to vehicles (ambulance, supply, suction trucks)."},
    "ghat":     {"label": "Walk distance to ghats", "unit": "m walk on the network", "classes": [[400, 100], [800, 75], [1500, 40], [None, 10]],
                 "what": "Walking distance along the path network to the nearest ghat."},
    "hospital": {"label": "Walk time to hospital", "unit": "min walk", "classes": [[5, 100], [10, 75], [20, 40], [None, 10]],
                 "what": "Walking time (1.2 m/s) along the network to the nearest hospital."},
    "parking":  {"label": "Near parking / drop-off", "unit": "m walk on the network", "classes": [[300, 100], [700, 70], [1500, 35], [None, 10]],
                 "what": "Walking distance to the nearest parking lot (pilgrims arriving, staff, supplies)."},
    "crowd":    {"label": "Near the crowd (live)", "unit": "people within 600 m", "classes": [[500, 20], [2000, 50], [5000, 80], [None, 100]],
                 "what": "People counted now in the zones within 600 m – where the demand is today."},
    "cctv":     {"label": "Under CCTV cover", "unit": "m to a camera", "classes": [[40, 100], [75, 80], [150, 40], [None, 10]],
                 "what": "Distance to the nearest camera; sites in view can be watched from the ICCC."},
    "gap":      {"label": "Fills a coverage gap", "unit": "m to the same facility", "classes": [[100, 0], [250, 40], [500, 80], [None, 100]],
                 "what": "Distance to an existing facility of the same kind – farther away fills a gap instead of duplicating."},
    "water":    {"label": "Water supply nearby", "unit": "m to a water point", "classes": [[150, 100], [400, 70], [800, 35], [None, 10]],
                 "what": "Distance to the nearest drinking-water point (camps, toilets and medical posts need water)."},
}
SAME_KIND = {"medical_camp": ("medical_post", "hospital"), "holding_area": ("holding_area",), "toilet_block": ("toilet",),
             "tent_city": ("camp",), "help_desk": ("help_desk",)}
# Planning rules behind the recommendation: how important each component is for a facility (Saaty 1–9; 0 = not relevant)
IMPORTANCE = {
    "medical_camp": {"road": (9, "an ambulance must reach the camp"), "hospital": (8, "referral of serious cases"),
                     "crowd": (7, "most cases arise where people are"), "flood": (6, "the camp must stay usable if the river rises"),
                     "slope": (4, "beds and tents need flat ground"), "ghat": (5, "falls and drowning cases come from the ghats"),
                     "water": (4, "drinking water and cleaning"), "gap": (5, "do not duplicate an existing medical post"), "cctv": (2, "security of medicines"), "parking": (0, "")},
    "holding_area": {"ghat": (9, "pilgrims are released from here to the ghats in batches"), "slope": (6, "large crowds on level ground"),
                     "flood": (7, "people wait here for long; must stay dry"), "cctv": (7, "density is watched by the cameras"),
                     "parking": (6, "arrivals walk in from parking"), "road": (4, "emergency access"), "hospital": (3, "medical cover"),
                     "crowd": (0, ""), "gap": (0, ""), "water": (5, "people wait for long periods")},
    "toilet_block": {"crowd": (8, "toilets are needed where people are"), "ghat": (7, "bathers need toilets near the ghats"),
                     "flood": (8, "sewage must not reach the river when it rises"), "road": (6, "suction trucks must reach the block"),
                     "water": (7, "flushing and hand-washing"), "gap": (6, "spread blocks instead of stacking them"),
                     "slope": (3, "drainage"), "hospital": (0, ""), "cctv": (2, "women's safety at night"), "parking": (0, "")},
    "tent_city": {"slope": (8, "hundreds of tents need flat ground"), "flood": (9, "people sleep here; must be far from the river"),
                  "road": (7, "supplies and evacuation"), "water": (7, "drinking water for residents"), "hospital": (5, "medical cover"),
                  "ghat": (3, "residents walk to the ghats on snan days"), "parking": (4, "arrivals by bus and car"),
                  "cctv": (3, "security"), "gap": (2, "spread camps"), "crowd": (0, "")},
}
PRESETS = {f: {k: imp for k, (imp, _) in m.items() if imp} for f, m in IMPORTANCE.items()}   # kept for older clients
FACTOR_LABELS = {k: c["label"] for k, c in COMPONENTS.items()}
RI = {1: 0, 2: 0, 3: 0.58, 4: 0.90, 5: 1.12, 6: 1.24, 7: 1.32, 8: 1.41, 9: 1.45, 10: 1.49}


def recommend(world, facility="medical_camp"):
    """Recommended components and weights for a facility: planning rules (importance 1–9) adjusted to the live
    situation, turned into weights by the AHP principal eigenvector of the pairwise comparison matrix."""
    rules = IMPORTANCE.get(facility, IMPORTANCE["medical_camp"])
    imp = {k: float(v) for k, (v, _) in rules.items()}
    why = {k: r for k, (_, r) in rules.items()}
    context = []
    lvl = float(getattr(world, "river_level", 3.1) or 3.1)
    if lvl >= 3.6 and imp.get("flood"):
        if imp["flood"] < 9:
            imp["flood"] = min(9, imp["flood"] + 2)
            context.append(f"Godavari at {lvl:.2f} m (rising) – flood distance given more weight")
        else:
            context.append(f"Godavari at {lvl:.2f} m (rising) – flood distance is already the top component")
    busy = [z for z, st in world.zone_state.items() if st.get("cls") in ("High", "Critical")]
    if busy and imp.get("crowd") and imp["crowd"] < 9:
        imp["crowd"] += 1
        context.append(f"{len(busy)} zone(s) High / Critical now – nearness to the crowd given more weight")
    if not context:
        context.append(f"River normal ({lvl:.2f} m) and no zone above Moderate – planning rules used as they are")
    keys = [k for k in COMPONENTS if imp.get(k, 0) > 0]
    n = len(keys)
    A = np.ones((n, n))
    for i, a in enumerate(keys):
        for j, b in enumerate(keys):
            d = imp[a] - imp[b]
            A[i, j] = d + 1 if d >= 0 else 1 / (1 - d)
    vals, vecs = np.linalg.eig(A)
    m = int(np.argmax(vals.real))
    v = np.abs(vecs[:, m].real)
    v = v / v.sum()
    lam = float(vals.real[m])
    ci = (lam - n) / (n - 1) if n > 2 else 0.0
    cr = ci / RI.get(n, 1.49) if n > 2 else 0.0
    raw = {k: float(v[i]) * 100 for i, k in enumerate(keys)}
    chosen = [k for k in keys if raw[k] >= 4]
    tot = sum(raw[k] for k in chosen)
    w = {k: round(raw[k] / tot * 100) for k in chosen}
    if w:
        top = max(w, key=w.get)
        w[top] += 100 - sum(w.values())
    comps = [{"key": k, "label": COMPONENTS[k]["label"], "importance": imp.get(k, 0), "weight": w.get(k, 0), "chosen": k in w,
              "reason": why.get(k) or "not relevant for this facility" if k not in w else why.get(k)} for k in COMPONENTS]
    comps.sort(key=lambda c: (-c["weight"], -c["importance"]))
    return {"facility": facility, "weights": w, "components": comps, "context": context, "consistency_ratio": round(cr, 3),
            "lambda_max": round(lam, 3), "pairwise": {"keys": keys, "matrix": [[round(x, 3) for x in row] for row in A]},
            "method": "Planning rules rate each component 1–9 for this facility and are adjusted to the live river level and crowd; "
                      "the AHP principal eigenvector of the pairwise matrix gives the weights (consistency ratio < 0.10 is acceptable). "
                      "Components under 4 % are left out."}


def classify(raw, classes):
    """Class table [[upper bound, value 0–100], …, [None, value]] → 0..1 per cell."""
    out = np.zeros(len(raw))
    done = np.zeros(len(raw), bool)
    for up, val in classes:
        m = ~done & (np.ones(len(raw), bool) if up is None else (raw <= float(up)))
        out[m] = float(val) / 100
        done |= m
    return out


def _clean_classes(c, default):
    try:
        rows = [[None if (r[0] is None or r[0] == "") else float(r[0]), max(0.0, min(100.0, float(r[1])))] for r in c]
    except (TypeError, ValueError, IndexError):
        return default
    if not rows:
        return default
    fixed = sorted([r for r in rows if r[0] is not None], key=lambda r: r[0])
    last = next((r for r in rows if r[0] is None), None) or [None, fixed[-1][1] if fixed else 0]
    return fixed + [last]


def dtm(x, y):
    """Synthetic terrain (m above MSL) standing in for the drone DTM."""
    return 565 + 0.012 * np.abs(y) + 6 * np.sin(x / 180) * np.cos(y / 220) + 3 * np.sin(x / 70 + y / 90)


def private_parcels(world):
    rng = random.Random(99)
    out = []
    for _ in range(9):
        x, y = rng.uniform(-900, 900), rng.choice([1, -1]) * rng.uniform(250, 650)
        out.append(box(x - 80, y - 55, x + 80, y + 55))
    return out


def _grid(world, aoi):
    geoms = [g for zid, g in world.zone_geom.items() if world.d["zones"][zid]["aoi"] == aoi]
    minx, miny, maxx, maxy = unary_union(geoms).buffer(500).bounds
    xs = np.arange(minx, maxx, CELL) + CELL / 2
    ys = np.arange(miny, maxy, CELL) + CELL / 2
    return np.meshgrid(xs, ys)


def run(world, facility="medical_camp", weights=None, exclusions=None, n_sites=5, min_area=2000, min_spacing=150, aoi="AOI-1",
        components=None, classes=None):
    """Score every 20 m cell with the chosen components (class tables → 0–100) and weights, then search for the best
    sites. With no components / weights given, the recommendation for the facility is used."""
    rec = None
    if not components and not weights:
        rec = recommend(world, facility)
        weights = rec["weights"]
    w = {k: float(v) for k, v in (weights or {}).items() if k in COMPONENTS and float(v) > 0}
    if components:
        w = {k: w.get(k, 10.0) for k in components if k in COMPONENTS}
    if not w:
        raise ValueError("Choose at least one component with a weight above 0")
    tot = sum(w.values())
    w = {k: v / tot for k, v in w.items()}
    ctab = {k: _clean_classes((classes or {}).get(k), COMPONENTS[k]["classes"]) if (classes or {}).get(k) else COMPONENTS[k]["classes"] for k in w}
    exclusions = exclusions if exclusions is not None else ["river_buffer", "heritage", "private"]
    X, Y = _grid(world, aoi)
    xs, ys = X.ravel(), Y.ravel()
    pts = shapely.points(xs, ys)
    from . import opendata
    terrain_src = "Synthetic DTM (SIM)"
    river = unary_union(world.water)

    def net_dist(sources):
        sources = {s_ for s_ in sources if s_ is not None}
        if not sources:
            return np.full(len(xs), 1e5)
        dist = nx.multi_source_dijkstra_path_length(world.G, sources, weight="length")
        ids = [n for n in world.node_ids if n in dist]
        arr = np.array([world.node_point(n) for n in ids])
        dv = np.array([dist[n] for n in ids])
        # cell -> network: straight line to one of the 16 nearest network nodes, then along the network
        from scipy.spatial import cKDTree
        d, j = cKDTree(arr).query(np.column_stack([xs, ys]), k=min(16, len(ids)))
        return (d + dv[j]).min(axis=1) if d.ndim == 2 else d + dv[j]

    def near(geoms):
        geoms = [g for g in geoms if g is not None and not g.is_empty]
        return shapely.distance(unary_union(geoms), pts) if geoms else np.full(len(xs), 1e5)

    raw = {}
    if "slope" in w:
        z = dtm(X, Y)
        if opendata.terrain_ready(world, aoi):
            zr = opendata.elevation_xy(X, Y)
            if np.isfinite(zr).all():
                z, terrain_src = zr, opendata.TERRAIN["name"]
        gy, gx = np.gradient(z, CELL)
        raw["slope"] = np.hypot(gx, gy).ravel() * 100
    if "flood" in w:
        raw["flood"] = shapely.distance(river, pts)
    if "road" in w:
        raw["road"] = near([world.edge_line[e] for e, d in world.edges.items() if d.get("vehicle") and d["kind"] != "highway"])
    if "ghat" in w:
        raw["ghat"] = net_dist({world.nearest_node(world.zone_geom[zid].centroid.x, world.zone_geom[zid].centroid.y)
                                for zid, zz in world.d["zones"].items() if zz["type"] == "ghat" and zz["aoi"] == aoi})
    if "hospital" in w:
        hs = [from_gj(f["geometry"]) for f in world.d["facilities"].values() if f["type"] == "hospital"]
        raw["hospital"] = net_dist({world.nearest_node(p.x, p.y) for p in hs}) / 1.2 / 60
    if "parking" in w:
        ps = [from_gj(p["geometry"]).centroid for p in world.d["parking"].values() if p.get("aoi", aoi) == aoi]
        raw["parking"] = net_dist({world.nearest_node(p.x, p.y) for p in ps})
    if "crowd" in w:
        zc = [(world.zone_geom[zid].centroid, st.get("count", 0)) for zid, st in world.zone_state.items() if zid in world.zone_geom]
        if zc:
            cx_ = np.array([c.x for c, _ in zc]); cy_ = np.array([c.y for c, _ in zc]); cn = np.array([n for _, n in zc], float)
            from scipy.spatial import cKDTree
            tree_ = cKDTree(np.column_stack([cx_, cy_]))
            raw["crowd"] = np.array([cn[ix].sum() for ix in tree_.query_ball_point(np.column_stack([xs, ys]), 600)])
        else:
            raw["crowd"] = np.zeros(len(xs))
    if "cctv" in w:
        raw["cctv"] = near(list(world.cam_xy.values()))
    if "gap" in w:
        kinds = SAME_KIND.get(facility, ())
        geoms = [from_gj(f["geometry"]) for f in world.d["facilities"].values() if f["type"] in kinds]
        geoms += [from_gj(t["geometry"]) for t in world.d["temp_assets"].values() if t["type"] in kinds + (facility,)]
        raw["gap"] = near(geoms)
    if "water" in w:
        raw["water"] = near([from_gj(f["geometry"]) for f in world.d["facilities"].values() if f["type"] == "water_point"])
    factors = {k: classify(raw[k], ctab[k]) for k in w}
    score = sum(w[k] * factors[k] for k in w)
    # eligibility: open land only, exclusions
    blocked = [river] + world.buildings
    blocked += [g for zid, g in world.zone_geom.items() if world.d["zones"][zid]["type"] in ("ghat", "plaza", "queue", "temple")]
    blocked += [from_gj(p["geometry"]) for p in world.d["parking"].values()]
    blocked += [from_gj(t["geometry"]) for t in world.d["temp_assets"].values() if t["type"] in ("camp",) or t.get("status") == "Planned"]
    blocked += [world.edge_line[e].buffer(max(d["width"] / 2, 2)) for e, d in world.edges.items() if d["kind"] != "highway"]
    excl_geoms = {}
    if "river_buffer" in exclusions:
        excl_geoms["river_buffer"] = river.buffer(60)
    if "heritage" in exclusions:
        excl_geoms["heritage"] = unary_union([from_gj(l["geometry"]).buffer(50) for l in world.d["layers"].values()
                                              if l["layer"] == "buildings" and l.get("use") == "temple"])
    if "private" in exclusions:
        excl_geoms["private"] = unary_union(private_parcels(world))
    tree = shapely.STRtree([g for g in blocked + list(excl_geoms.values()) if g is not None and not g.is_empty])
    hit = tree.query(shapely.box(xs - CELL / 2, ys - CELL / 2, xs + CELL / 2, ys + CELL / 2), predicate="intersects")[0]
    eligible = np.ones(len(xs), bool)
    eligible[hit] = False
    score = np.where(eligible, score, np.nan)
    S = score.reshape(X.shape)
    E = eligible.reshape(X.shape).astype(float)
    # window search (k × k cells covering min_area)
    k = max(1, int(math.ceil(math.sqrt(min_area) / CELL)))
    Sz = np.nan_to_num(S)
    cs = np.pad(Sz.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    ce = np.pad(E.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    H, W = S.shape
    cand = []
    for i in range(H - k + 1):
        for j in range(W - k + 1):
            ne = ce[i + k, j + k] - ce[i, j + k] - ce[i + k, j] + ce[i, j]
            if ne < k * k:
                continue
            m = (cs[i + k, j + k] - cs[i, j + k] - cs[i + k, j] + cs[i, j]) / (k * k)
            cand.append((m, i, j))
    cand.sort(reverse=True)
    sites = []
    for m, i, j in cand:
        cx = X[i, j] - CELL / 2 + k * CELL / 2
        cy = Y[i, j] - CELL / 2 + k * CELL / 2
        if any(math.hypot(cx - s["x"], cy - s["y"]) < min_spacing for s in sites):
            continue
        idx = (np.arange(i, i + k)[:, None] * W + np.arange(j, j + k)[None, :]).ravel()
        g = box(cx - k * CELL / 2, cy - k * CELL / 2, cx + k * CELL / 2, cy + k * CELL / 2)
        lon, lat = to_ll(cx, cy)
        sites.append({"rank": len(sites) + 1, "x": cx, "y": cy, "lon": lon, "lat": lat, "score": round(float(m) * 100, 1),
                      "area_m2": int(k * k * CELL * CELL), "geometry": gj(g),
                      "breakdown": {f: round(float(np.mean(factors[f][idx])) * 100, 0) for f in factors},
                      "raw": {f: round(float(np.mean(raw[f][idx])), 1) for f in factors}})
        if len(sites) >= n_sites:
            break
    # classes for the suitability map (quantiles of eligible scores)
    valid = score[~np.isnan(score)]
    feats = []
    if len(valid):
        q1, q2 = np.quantile(valid, [0.4, 0.75])
        for cls, mask in (("High", score >= q2), ("Medium", (score >= q1) & (score < q2)), ("Low", score < q1)):
            mask = np.nan_to_num(mask, nan=0).astype(bool)
            if mask.any():
                g = unary_union(shapely.box(xs[mask] - CELL / 2, ys[mask] - CELL / 2, xs[mask] + CELL / 2, ys[mask] + CELL / 2)).simplify(2)
                feats.append({"type": "Feature", "geometry": gj(g), "properties": {"class": cls}})
    excl = [{"type": "Feature", "geometry": gj(g), "properties": {"exclusion": k}} for k, g in excl_geoms.items() if not g.is_empty]
    return {"terrain_source": terrain_src, "facility": facility, "weights_pct": {k: round(v * 100, 1) for k, v in w.items()}, "factor_labels": FACTOR_LABELS,
            "classes": ctab, "units": {k: COMPONENTS[k]["unit"] for k in w}, "recommendation": rec, "mode": "recommended" if rec else "custom",
            "sites": sites, "map": {"type": "FeatureCollection", "features": feats},
            "exclusions": {"type": "FeatureCollection", "features": excl}, "cells": int(len(xs)), "eligible_cells": int(eligible.sum()),
            "network_distances": True}


def publish(world, facility, sites, valid_from, valid_to, user):
    out = []
    for s in sites:
        aid = world.next_id("TA-PLAN", 3)
        t = {"id": aid, "name": f"Planned {facility.replace('_', ' ')} #{s['rank']}", "type": facility, "geometry": s["geometry"],
             "valid_from": valid_from, "valid_to": valid_to, "status": "Planned", "decision": None, "restoration": None,
             "layer": "temporary", "score": s["score"], "history": [{"time": world.iso(), "text": f"Published as Planned by {user['id']}"}]}
        world.save("temp_assets", t)
        out.append(aid)
    return out
