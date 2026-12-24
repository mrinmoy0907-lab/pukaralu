"""People-flow simulation with walkers (no-video mode): start / stop, read-out, scenarios."""
from fastapi import APIRouter, Depends, HTTPException

from ..auth import current_user, require
from ..engine import ops, simulator
from ..engine.loop import engine
from ..services import agents

router = APIRouter()
OPS = ("R2", "R3", "R7")


@router.get("/api/agents")
async def agents_state(dots: bool = True, user=Depends(current_user)):
    return agents.status(engine.world, with_dots=dots)


@router.get("/api/agents/projection")
async def agents_projection(aoi: str = "AOI-1", arrivals_pct: float = 100, gates_open: int = None, dwell_min: float = None,
                            follow_profile: bool = True, surge: float = None, horizon_min: int = 120, user=Depends(current_user)):
    """People in the area: past (camera counts) → now → future (settings)."""
    return agents.projection(engine.world, aoi, max(0.0, min(arrivals_pct, 500.0)), gates_open, dwell_min, follow_profile, surge,
                             horizon_min=max(30, min(horizon_min, 360)))


@router.post("/api/agents/start")
async def agents_start(body: dict, user=Depends(require(*OPS))):
    try:
        r = agents.start(engine.world, body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    ops.audit(engine.world, user, "agents.start", "aoi", r["aoi"], None, {k: v for k, v in body.items() if k != "destinations"})
    return agents.status(engine.world, with_dots=False)


@router.post("/api/agents/stop")
async def agents_stop(user=Depends(require(*OPS))):
    agents.stop(engine.world)
    ops.audit(engine.world, user, "agents.stop", "aoi", "-", None, None)
    return {"active": False}


@router.post("/api/agents/scenario")
async def agents_scenario(body: dict, user=Depends(require(*OPS))):
    if not agents.sim.get("active"):
        raise HTTPException(400, "Start the people-flow simulation first")
    k = body.get("kind")
    w = engine.world
    if k == "surge":
        agents.surge(body.get("mult", 2.0), body.get("zone_id"))
        z = w.d["zones"].get(body.get("zone_id") or "", {}).get("name")
        msg = f"Arrivals at the gates ×{float(body.get('mult', 2.0)):g}" + (f", most heading to {z}" if z else "")
    elif k == "turn_back":
        msg = simulator.inject(w, "reversal", {"zone_id": body.get("zone_id", "Z-PG")})
    elif k == "calm":
        simulator.inject(w, "end_reversal")
        msg = "Arrivals and movement back to normal"
    else:
        raise HTTPException(400, "Unknown scenario")
    ops.audit(w, user, "agents.scenario", "aoi", agents.sim.get("aoi"), None, body)
    return {"message": msg}


# ------------------------------------------------------------------------------ planned approach / queue lanes
def _lane_check(w, geom):
    """Warnings for a drawn lane: through buildings or water."""
    from shapely.geometry import shape
    from ..geo import geom_to_xy
    import shapely
    ln = geom_to_xy(shape(geom))
    warn = []
    b = agents._bldg(w)
    if not b["union"].is_empty:
        inb = ln.intersection(b["union"]).length
        if inb > 1:
            warn.append(f"{inb:.0f} m of the lane runs through buildings")
    water = shapely.union_all(w.water) if w.water else None
    if water is not None and ln.intersection(water).length > 1:
        warn.append(f"{ln.intersection(water).length:.0f} m of the lane is over water")
    return round(ln.length, 1), warn


@router.get("/api/lanes")
async def lanes(user=Depends(current_user)):
    return sorted(engine.world.d["lanes"].values(), key=lambda l: l["id"])


@router.post("/api/lanes")
async def lane_save(body: dict, user=Depends(require("R7", "R3"))):
    w = engine.world
    g = body.get("geometry") or {}
    if g.get("type") != "LineString" or len(g.get("coordinates", [])) < 2:
        raise HTTPException(400, "Draw the lane with at least two points")
    if body.get("gate_id") not in w.d["gates"] or body.get("zone_id") not in w.d["zones"]:
        raise HTTPException(400, "Choose the entry gate and the destination")
    length, warn = _lane_check(w, g)
    lid = body.get("id") or w.next_id("LN", 2)
    lane = {"id": lid, "name": body.get("name") or f"Lane {lid}", "gate_id": body["gate_id"], "zone_id": body["zone_id"],
            "direction": body.get("direction", "in") if body.get("direction") in ("in", "out", "both") else "in",
            "width_m": max(1.0, min(20.0, float(body.get("width_m", 4)))), "kind": body.get("kind", "approach"),
            "geometry": g, "length_m": length, "warnings": warn, "status": "Active", "by": user["id"], "time": w.iso()}
    before = w.d["lanes"].get(lid)
    w.d["lanes"][lid] = lane
    w.save("lanes", lane)
    ops.audit(w, user, "lane.save", "lane", lid, before, {k: v for k, v in lane.items() if k != "geometry"})
    return lane


@router.delete("/api/lanes/{lid}")
async def lane_delete(lid: str, user=Depends(require("R7", "R3"))):
    w = engine.world
    if lid not in w.d["lanes"]:
        raise HTTPException(404, "Lane not found")
    w.remove("lanes", lid)
    ops.audit(w, user, "lane.delete", "lane", lid, None, None)
    return {"deleted": lid}
