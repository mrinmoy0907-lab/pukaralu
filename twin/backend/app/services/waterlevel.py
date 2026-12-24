"""Water-level layer (FRS v2.3 · P-01 / UC-02 / UC-08 / UC-11).

Each ghat step / tier is mapped to its elevation (LoD3 / DTM; SIM values in the PoC). At the live gauge
reading, submerged tiers drop out of the net / walkable area, the river-edge danger strip moves to the new
water line, the bathing front (first dry tiers at the water line) moves with it, and capacity (UC-02) is
recalculated automatically. The river factor of the risk score (UC-11) is computed per ghat from this layer.
"""
import shapely
from shapely.geometry import Polygon

DANGER_TIERS = 4   # 1 m tiers → 4 m river-edge danger strip above the water line


def _union(geoms):
    geoms = [g for g in geoms if g is not None and not g.is_empty]
    return shapely.union_all(geoms) if geoms else Polygon()


def apply(world, force=False):
    level = world.river_level
    bw = max(1, int(round(world.settings.get("bathing_front_width_m", 3))))
    changed = []
    for zid in world.zone_geom:
        tiers = world.zone_tiers.get(zid, [])
        flat = world.zone_flat[zid]
        if not tiers:
            if force:
                world.zone_parts[zid] = {"flat": flat, "steps": Polygon(), "bathing": Polygon(), "submerged": Polygon()}
                world.zone_walk[zid] = flat
            continue
        n_sub = sum(1 for t in tiers if t["elev"] < level)
        if not force and world.water_sub.get(zid) == n_sub:
            continue
        world.water_sub[zid] = n_sub
        dry = tiers[n_sub:]
        bathing = _union([t["geom"] for t in dry[:bw]])
        steps = _union([t["geom"] for t in dry[bw:]])
        submerged = _union([t["geom"] for t in tiers[:n_sub]])
        world.zone_parts[zid] = {"flat": flat, "steps": steps, "bathing": bathing, "submerged": submerged}
        world.zone_walk[zid] = _union([flat, bathing, steps]).buffer(0)
        world.danger["DG-" + zid[2:]] = _union([t["geom"] for t in dry[:DANGER_TIERS]])
        changed.append(zid)
    world.water_info = {
        "level_m": round(level, 2), "source": world.settings.get("water_level", {}).get("source", "SIM"),
        "submerged": {z: n for z, n in world.water_sub.items()},
        "submerged_tiers": [t["id"] for z, ts in world.zone_tiers.items() for t in ts[:world.water_sub.get(z, 0)]],
        "danger_tiers": [t["id"] for z, ts in world.zone_tiers.items() for t in ts[world.water_sub.get(z, 0):world.water_sub.get(z, 0) + DANGER_TIERS]],
    }
    if force:
        world._build_grid()
    elif changed:
        world._build_grid(changed)
        world.log("water", "gauge", f"Water level {level:.2f} m: submerged steps changed in {', '.join(changed)}; "
                                    f"net area, danger strip and capacity recalculated")
        world.emit("water_level", {"level": round(level, 2), "zones": changed})
    return changed


def river_factor(world, zid):
    """0–100 river score for one zone at the current gauge reading (spatial, not city-wide)."""
    tiers = world.zone_tiers.get(zid)
    if not tiers:
        return 0.0
    n_sub = world.water_sub.get(zid, 0)
    if n_sub > 0:
        return min(100.0, 45.0 + 11.0 * n_sub)
    gap = tiers[0]["elev"] - world.river_level          # metres of freeboard below the first step
    return max(0.0, min(45.0, (1.0 - gap) * 45.0))


def zone_areas(world, zid):
    p = world.zone_parts.get(zid) or {}
    f = world.settings.get("usable_step_factor", 0.8)
    return {"waiting_m2": round(p.get("flat", Polygon()).area, 1),
            "steps_m2": round(p.get("steps", Polygon()).area * f, 1),
            "bathing_front_m2": round(p.get("bathing", Polygon()).area, 1),
            "submerged_m2": round(p.get("submerged", Polygon()).area, 1),
            "submerged_tiers": world.water_sub.get(zid, 0)}
