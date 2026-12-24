"""UC-04 PA / audibility coverage: SPL = L(1 m) − 20·log10(d) (−6 dB per doubling), −15 dB when a
building blocks line of sight; energy sum across speakers; Good ≥ noise+10, Weak ≥ noise, else None."""
import math

import numpy as np
import shapely
from shapely.geometry import Point
from shapely.ops import unary_union

from ..geo import gj, from_gj, to_ll, to_xy
from ..engine.world import GRID_M

LOS_LOSS = 15.0


def _points(world, aoi):
    xs, ys = [], []
    for zid, g in world.grid.items():
        if world.d["zones"][zid]["aoi"] == aoi:
            xs.append(g["x"]); ys.append(g["y"])
    return (np.concatenate(xs), np.concatenate(ys)) if xs else (np.zeros(0), np.zeros(0))


def speakers(world, aoi):
    return [p for p in world.d["pa"].values() if p.get("aoi", "AOI-1") == aoi]


def analyse(world, aoi="AOI-1", noise_db=75.0, extra=None):
    xs, ys = _points(world, aoi)
    bunion = unary_union(world.buildings) if world.buildings else None
    if bunion is not None:
        shapely.prepare(bunion)
    energy = np.zeros(len(xs))
    for sp in speakers(world, aoi) + (extra or []):
        p = from_gj(sp["geometry"]) if "geometry" in sp else Point(sp["x"], sp["y"])
        d = np.hypot(xs - p.x, ys - p.y)
        near = d < 300
        if not near.any():
            continue
        spl = sp["db_1m"] - 20 * np.log10(np.maximum(d[near], 1.0))
        if bunion is not None:
            coords = np.stack([np.stack([np.full(near.sum(), p.x), np.full(near.sum(), p.y)], axis=1),
                               np.stack([xs[near], ys[near]], axis=1)], axis=1)
            lines = shapely.linestrings(coords)
            blocked = shapely.intersects(lines, bunion)
            spl = spl - LOS_LOSS * blocked
        e = np.zeros(len(xs))
        e[near] = 10 ** (spl / 10)
        energy += e
    level = np.where(energy > 0, 10 * np.log10(np.maximum(energy, 1e-12)), 0)
    good = level >= noise_db + 10
    weak = (level >= noise_db) & ~good
    none = ~good & ~weak
    half = GRID_M / 2

    def poly(mask):
        if not mask.any():
            return None
        boxes = shapely.box(xs[mask] - half, ys[mask] - half, xs[mask] + half, ys[mask] + half)
        return unary_union(boxes).simplify(1.0)
    res = {"aoi": aoi, "noise_db": noise_db, "n_points": int(len(xs)), "label": "Indicative — not speech-intelligibility (STI) certified",
           "pct": {"good": round(good.mean() * 100, 1), "weak": round(weak.mean() * 100, 1), "none": round(none.mean() * 100, 1)}}
    feats = []
    for cls, m in (("Good", good), ("Weak", weak), ("None", none)):
        g = poly(m)
        if g is not None and not g.is_empty:
            feats.append({"type": "Feature", "geometry": gj(g), "properties": {"class": cls}})
    res["areas"] = {"type": "FeatureCollection", "features": feats}
    gaps = []
    gap = poly(none)
    if gap is not None:
        for gg in (gap.geoms if hasattr(gap, "geoms") else [gap]):
            if gg.area > 150:
                c = gg.representative_point()
                zid = world.zone_at(c.x, c.y)
                gaps.append({"zone_id": zid, "zone": world.d["zones"][zid]["name"] if zid else "—", "area_m2": round(gg.area, 0),
                             "lon": to_ll(c.x, c.y)[0], "lat": to_ll(c.x, c.y)[1]})
    res["gaps"] = sorted(gaps, key=lambda g: -g["area_m2"])
    res["_mask"] = (xs, ys, none | weak)
    return res


def suggest(world, aoi="AOI-1", noise_db=75.0, k=3, db_1m=115):
    res = analyse(world, aoi, noise_db)
    xs, ys, need = res.pop("_mask")
    reach = 10 ** ((db_1m - noise_db - 10) / 20)
    cands = [n for n in world.node_ids if world.G.nodes[n]["aoi"] == aoi]
    cxy = np.array([world.node_point(n) for n in cands])
    remaining = need.copy()
    picks = []
    for _ in range(k):
        best, bc = None, 0
        for i, (cx, cy) in enumerate(cxy):
            cov = remaining & (np.hypot(xs - cx, ys - cy) <= reach)
            c = int(cov.sum())
            if c > bc:
                best, bc = i, c
        if best is None:
            break
        cx, cy = cxy[best]
        remaining &= ~(np.hypot(xs - cx, ys - cy) <= reach)
        lon, lat = to_ll(cx, cy)
        picks.append({"lon": lon, "lat": lat, "db_1m": db_1m, "covers_points": bc, "covers_m2": round(bc * GRID_M ** 2, 0)})
    return {"suggestions": picks, "reach_m": round(reach, 0)}


def add_speaker(world, lon, lat, db_1m=115, user=None):
    x, y = to_xy(lon, lat)
    n = sum(1 for p in world.d["pa"].values() if p.get("status") == "proposed") + 1
    sp = {"id": f"PA-NEW-{n:02d}", "name": f"Proposed speaker {n}", "geometry": gj(Point(x, y)), "db_1m": db_1m, "height_m": 6,
          "aoi": world.d["zones"][world.zone_at(x, y)]["aoi"], "status": "proposed"}
    world.save("pa", sp)
    return sp
