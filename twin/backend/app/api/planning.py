"""Pre-Mela planning APIs: P-01 zones, UC-01 suitability, UC-02 capacity, UC-03 coverage, UC-04 PA, UC-05 simulation."""
import json
from collections import deque

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from shapely.geometry import shape, Polygon
from shapely.ops import unary_union, snap

from ..config import sim_date
from ..auth import current_user, require
from ..engine import ops
from ..engine.loop import engine
from ..geo import gj, from_gj
from ..services import audibility, capacity, coverage, crowdsim, suitability
from ..services import org


def _may(user, key, zone_id=None, lonlat=None, near=False):
    """Data & map control (per level) and the allotted area (per user)."""
    w = engine.world
    if not org.allowed(w, user, key, "edit"):
        raise HTTPException(403, "Your level can view this but not change it (Data & map control)")
    if (zone_id is not None or lonlat is not None) and not org.in_area(w, user, lonlat=lonlat, zone_id=zone_id, near=near):
        raise HTTPException(403, "This is outside the area allotted to you")

router = APIRouter()
PLAN = ("R7", "R3", "R1")
DEPTS = ["Police", "Health", "Municipal", "Traffic", "Mela Admin", "Temple Trust"]
ZONE_TYPES = ["ghat", "plaza", "sector", "holding", "temple", "queue"]


def W():
    return engine.world


# ------------------------------------------------------------------------------------ P-01 zones
def _zone_out(w, z):
    st = w.zone_state.get(z["id"], {})
    return {k: v for k, v in z.items() if k not in ("walkable",)} | {"live": {"density": round(st.get("smoothed", 0), 2), "cls": st.get("cls"),
                                                                            "coverage": st.get("coverage")}}


@router.get("/api/zones")
async def zones(user=Depends(current_user)):
    w = W()
    return [_zone_out(w, z) for z in sorted(w.d["zones"].values(), key=lambda z: (z["aoi"], z["id"]))]


def area_breakdown(w, g):
    """P-01 net walkable area with every deduction listed: gross − water − obstructions − barricades − buildings − step tread."""
    f = w.settings.get("usable_step_factor", 0.8)
    rest = g
    out = {"gross": round(g.area, 1)}

    def take(name, geoms):
        nonlocal rest
        geoms = [x for x in geoms if not x.is_empty and x.intersects(rest)]
        u = unary_union(geoms).intersection(rest) if geoms else Polygon()
        out[name] = round(u.area, 1)
        rest = rest.difference(u) if not u.is_empty else rest
        return u
    take("water", list(w.water))
    take("obstructions", [from_gj(l["geometry"]) for l in w.d["layers"].values() if l["layer"] == "obstructions"])
    take("barricades", [from_gj(t["geometry"]).buffer(0.6) for t in w.d["temp_assets"].values()
                        if t.get("type") == "barricade" and t.get("status") in ("Active", "Built")])
    take("buildings", [b for b in w.buildings if b.intersects(g)])
    steps = take("steps_tread", [from_gj(l["geometry"]) for l in w.d["layers"].values() if l["layer"] == "steps"])
    out["usable_step"] = round(steps.area * f, 1) if not steps.is_empty else 0.0
    out["usable_factor"] = f
    out["net_walkable"] = round(rest.area, 1)
    out["net_total"] = round(rest.area + out["usable_step"], 1)
    return rest, out


def recalc(w, z):
    g = from_gj(z["geometry"])
    flat, br = area_breakdown(w, g)
    z["walkable"] = gj(flat)
    z["net_area_m2"] = br["net_walkable"]
    z["step_area_m2"] = br["usable_step"]
    z["gross_area_m2"] = br["gross"]
    z["calc"] = dict(br, water_obstructions_buildings=round(br["water"] + br["obstructions"] + br["barricades"] + br["buildings"], 1),
                     formula="net = zone − water − obstructions (stalls) − barricades − buildings − steps; usable step area = tread × usable factor")
    z["recalculated"] = w.iso()
    return z


def _snap_vertices(g, target, tol):
    """Move each corner onto the nearest road / river edge within `tol` m. Edges are never pulled onto lines (that can
    twist the outline), so the result is stable when applied twice; a snap that would change the area by > 15 % is skipped."""
    from shapely.geometry import Point
    from shapely.ops import nearest_points
    if g.geom_type != "Polygon":
        return g

    def snap_ring(coords):
        out = []
        for x, y in coords:
            p = Point(x, y)
            q = nearest_points(target, p)[0]
            out.append((q.x, q.y) if q.distance(p) <= tol else (x, y))
        return out
    s = Polygon(snap_ring(g.exterior.coords), [snap_ring(r.coords) for r in g.interiors]).buffer(0)
    if s.geom_type == "MultiPolygon":
        s = max(s.geoms, key=lambda p: p.area)
    return s if not s.is_empty and abs(s.area - g.area) <= 0.15 * g.area else g


def _validate_zone(w, body, zid=None, issues=None):
    """Snapping (river edge, roads ≤ 5 m), water removal and topology. With `issues` given, overlaps are reported instead of refused."""
    opt = {"snap_roads": True, "snap_river": True, "prevent_overlap": True} | (body.get("options") or {})
    for f in ("name", "type", "owner_dept"):
        if not body.get(f):
            raise HTTPException(400, f"Required field missing: {f}")
    if body["owner_dept"] not in DEPTS:
        raise HTTPException(400, f"Owner department must be one of {DEPTS}")
    if body["type"] not in ZONE_TYPES:
        raise HTTPException(400, f"Type must be one of {ZONE_TYPES}")
    g = from_gj(body["geometry"]).buffer(0)
    if g.is_empty or g.area < 50:
        raise HTTPException(400, "Polygon too small or invalid")
    # snapping to river edge and road lines (≤ 5 m)
    tg = ([x.boundary for x in w.water] if opt["snap_river"] else []) + \
         ([ln for ln in w.edge_line.values() if ln.distance(g) < 10] if opt["snap_roads"] else [])
    if tg:
        g = _snap_vertices(g, unary_union(tg), 5.0)
    g = g.difference(unary_union(w.water)).buffer(0) if any(g.intersects(x) for x in w.water) else g
    for oid, o in w.d["zones"].items():
        if oid == zid or o.get("status") == "Retired":
            continue
        inter = w.zone_geom[oid].intersection(g).area if oid in w.zone_geom else 0
        if inter > 2:
            msg = f"Overlaps {o['name']} ({inter:.0f} m²) – zones may not overlap at the same level"
            if issues is not None:
                issues.append({"kind": "overlap", "zone_id": oid, "area_m2": round(inter), "text": msg})
                if opt["prevent_overlap"]:
                    g = g.difference(w.zone_geom[oid]).buffer(0)       # clip to the neighbour instead of refusing
            elif opt["prevent_overlap"]:
                raise HTTPException(400, f"Topology check failed: {msg}.")
    if g.geom_type == "MultiPolygon":
        g = max(g.geoms, key=lambda p: p.area)
    return g


@router.post("/api/zones/validate")
async def validate_zone(body: dict, user=Depends(require("R7", "R3", "R8"))):
    """Dry run while drawing: snapped outline, topology issues and the area calculation – nothing is saved."""
    w = W()
    body = {"name": "check", "type": "sector", "owner_dept": "Police"} | body
    issues = []
    try:
        g = _validate_zone(w, body, body.get("id"), issues=issues)
    except HTTPException as e:
        return {"valid": False, "issues": [{"kind": "geometry", "text": e.detail}], "geometry": None, "area": None}
    _, br = area_breakdown(w, g)
    raw = from_gj(body["geometry"]).buffer(0)
    return {"valid": not issues, "issues": issues, "geometry": gj(g), "area": br,
            "snapped_m2": round(abs(g.area - raw.area), 1), "water_removed": raw.intersects(unary_union(w.water))}


@router.get("/api/zones/{zid}/area")
async def zone_area(zid: str, user=Depends(current_user)):
    """Area calculation for a stored zone (every deduction listed) + its topology status."""
    w = W()
    z = w.d["zones"][zid]
    g = from_gj(z["geometry"]).buffer(0)
    _, br = area_breakdown(w, g)
    overlaps = [{"zone_id": oid, "name": o["name"], "area_m2": round(w.zone_geom[oid].intersection(g).area)}
                for oid, o in w.d["zones"].items() if oid != zid and oid in w.zone_geom and w.zone_geom[oid].intersection(g).area > 2]
    return {"zone_id": zid, "area": br, "topology_valid": not overlaps and g.is_valid, "overlaps": overlaps}


@router.post("/api/zones/{zid}/submit")
async def zone_submit(zid: str, body: dict = None, user=Depends(require("R7"))):
    """Planner sends a draft to the zone in-charge for review."""
    w = W()
    z = w.d["zones"][zid]
    if z.get("status") not in ("Draft",):
        raise HTTPException(400, f"{zid} is {z.get('status')} – only drafts can be submitted")
    z["status"] = "Review"
    z.setdefault("history", []).append({"time": w.iso(), "by": user["id"], "action": "Submitted for review", "note": (body or {}).get("note", "")})
    w.save("zones", z)
    ops.audit(w, user, "zone.submit", "zone", zid)
    return z


@router.post("/api/zones")
async def create_zone(body: dict, user=Depends(require("R7"))):
    w = W()
    g = _validate_zone(w, body)
    from ..geo import to_ll
    _may(user, "zones", lonlat=to_ll(*g.representative_point().coords[0]), near=True)
    zid = body.get("id") or w.next_id("Z-NEW", 2)
    z = {"id": zid, "name": body["name"], "type": body["type"], "owner_dept": body["owner_dept"], "parent": body.get("parent"),
         "aoi": w.d["zones"][w.zone_at(*g.centroid.coords[0])]["aoi"] if w.zone_at(*g.centroid.coords[0]) else "AOI-1",
         "geometry": gj(g), "base_peak": float(body.get("base_peak", 0.8)), "status": "Draft", "valid_from": body.get("valid_from"),
         "valid_to": body.get("valid_to"), "capacity": None, "source": "planner", "created_by": user["id"],
         "description": body.get("description", ""), "history": [{"time": w.iso(), "by": user["id"], "action": "Drawn (Draft)"}]}
    recalc(w, z)
    w.save("zones", z)
    ops.audit(w, user, "zone.create", "zone", zid, None, {k: z[k] for k in ("name", "type", "owner_dept")})
    return z


@router.put("/api/zones/{zid}")
async def update_zone(zid: str, body: dict, user=Depends(require("R7", "R3"))):
    w = W()
    z = w.d["zones"][zid]
    _may(user, "zones", zone_id=zid)
    before = {k: z.get(k) for k in ("name", "type", "owner_dept", "parent", "valid_from", "valid_to")}
    merged = {**z, **{k: v for k, v in body.items() if k in ("name", "type", "owner_dept", "parent", "valid_from", "valid_to", "geometry", "base_peak", "description")}}
    if "geometry" in body:
        g = _validate_zone(w, merged, zid)
        merged["geometry"] = gj(g)
        merged["status"] = "Draft"
        recalc(w, merged)
    w.save("zones", merged)
    ops.audit(w, user, "zone.update", "zone", zid, before, {k: merged.get(k) for k in before})
    if "geometry" not in body:
        return merged
    return merged


@router.post("/api/zones/{zid}/recalculate")
async def zone_recalc(zid: str, user=Depends(require("R7"))):
    w = W()
    z = recalc(w, w.d["zones"][zid])
    w.save("zones", z)
    return z


@router.post("/api/zones/confirm")
async def zone_confirm(body: dict, user=Depends(require("R3"))):
    w = W()
    ids = body.get("ids") or [z["id"] for z in w.d["zones"].values() if z.get("status") in ("Draft", "Review")]
    for zid in ids:
        z = w.d["zones"][zid]
        if not z.get("owner_dept"):
            raise HTTPException(400, f"{zid} has no owner department")
        z["status"] = "Active"
        z["confirmed_by"] = user["id"]
        z["confirmed"] = w.iso()
        if body.get("effective_from"):
            z["valid_from"] = body["effective_from"]
        if body.get("effective_to"):
            z["valid_to"] = body["effective_to"]
        z["approval"] = {"by": user["id"], "at": w.iso(), "remarks": body.get("remarks", "")}
        z.setdefault("history", []).append({"time": w.iso(), "by": user["id"], "action": "Confirmed & activated", "note": body.get("remarks", "")})
        w.save("zones", z)
        ops.audit(w, user, "zone.confirm", "zone", zid)
    _rebuild_runtime(w)
    return {"confirmed": ids}


@router.delete("/api/zones/{zid}")
async def zone_delete(zid: str, user=Depends(require("R7"))):
    w = W()
    z = w.d["zones"][zid]
    _may(user, "zones", zone_id=zid)
    if z.get("status") != "Draft":
        raise HTTPException(400, "Only draft zones can be deleted; retire active zones by setting valid_to")
    w.remove("zones", zid)
    return {"deleted": zid}


def _rebuild_runtime(w):
    from collections import deque as dq
    w._build_geometry()
    from ..services import waterlevel
    waterlevel.apply(w, force=True)      # _build_geometry clears the ghat step parts – rebuild them or capacity drops to 0
    for zid in w.d["zones"]:
        if zid not in w.zone_state:
            w.zone_state[zid] = {"density": 0.0, "smoothed": 0.0, "count": 0, "coverage": 0.0, "cls": "Normal", "trend10": 0.0, "stale": False,
                                 "flow_conflict": 0.0, "last_update": None, "hist": dq(maxlen=400), "risk": 0.0, "risk_factors": {}, "forecast": None}
            w.truth[zid] = 0.0
    for c in w.d["cameras"].values():
        c["zones_seen"] = [zid for zid, g in w.grid.items() if any(cid == c["id"] for cid, _ in g["cover"])]


@router.post("/api/obstructions")
async def add_obstruction(body: dict, user=Depends(require("R7"))):
    """Stall / structure inside a zone (time-bound); the zone's net area is recalculated."""
    w = W()
    g = from_gj(body["geometry"]).buffer(0)
    if g.is_empty or g.area < 1:
        raise HTTPException(400, "Obstruction polygon too small")
    zid = w.zone_at(*g.centroid.coords[0])
    oid = w.next_id("OB-P", 3)                    # planner-drawn (seeded ones are OB-nnn)
    w.save("layers", {"id": oid, "layer": "obstructions", "zone_id": zid, "kind": body.get("kind", "stall"), "geometry": gj(g),
                      "valid_from": body.get("valid_from", sim_date("2027-07-15")), "valid_to": body.get("valid_to", sim_date("2027-09-30")), "source": "planner"})
    out = {"id": oid, "zone_id": zid, "area_m2": round(g.area, 1)}
    if zid:
        z = recalc(w, w.d["zones"][zid])
        w.save("zones", z)
        out["zone_net_area_m2"] = z["net_area_m2"]
    ops.audit(w, user, "obstruction.add", "zone", zid, None, out)
    return out


@router.post("/api/gates")
async def add_gate(body: dict, user=Depends(require("R7"))):
    """Entry point on a zone edge (clear width sets its max flow at 1.3 p/m/s)."""
    from ..geo import to_xy
    from shapely.geometry import Point
    w = W()
    x, y = to_xy(body["lon"], body["lat"])
    zid = body.get("zone_id")
    if zid:   # gate on the selected zone (also Draft / Review ones)
        if zid not in w.d["zones"]:
            raise HTTPException(404, "zone not found")
        if from_gj(w.d["zones"][zid]["geometry"]).distance(Point(x, y)) > 25:
            raise HTTPException(400, "Place the gate on or next to the selected zone's edge")
    zid = zid or w.zone_at(x, y)
    if not zid:
        near = min(w.zone_geom.items(), key=lambda kv: kv[1].distance(Point(x, y)))
        if near[1].distance(Point(x, y)) > 25:
            raise HTTPException(400, "Place the gate on or next to a zone edge")
        zid = near[0]
    gid = body.get("id") or w.next_id("G-P", 2)   # planner-added (seeded ones are G-nn)
    width = float(body.get("clear_width_m", 6))
    g = {"id": gid, "name": body.get("name") or f"Gate {gid}", "geometry": gj(Point(x, y)), "zone_id": zid, "clear_width_m": width,
         "max_flow_pps": round(width * 1.3, 1), "status": "Open", "node": w.nearest_node(x, y), "source": "planner"}
    w.save("gates", g)
    w.gate_flow[gid] = {"in_pm": 0.0, "out_pm": 0.0, "net_pm": 0.0, "in_total": 0, "out_total": 0}
    ops.audit(w, user, "gate.add", "gate", gid, None, {"zone_id": zid, "clear_width_m": width})
    return g


@router.get("/api/zones/meta")
async def zone_meta(user=Depends(current_user)):
    return {"departments": DEPTS, "types": ZONE_TYPES}


# ------------------------------------------------------------------------------------ UC-02 capacity
@router.post("/api/capacity/calc")
async def cap_calc(body: dict, user=Depends(require(*PLAN))):
    return capacity.calculate(W(), body.get("zone_ids"), body.get("day", "shahi_snan"), body.get("safe_density"), body.get("dip_time"),
                              body.get("include_steps", True), body.get("footfall"))


@router.post("/api/capacity/compare")
async def cap_compare(body: dict, user=Depends(require(*PLAN))):
    return capacity.compare_days(W(), body.get("zone_ids"), safe_density=body.get("safe_density"), include_steps=body.get("include_steps", True))


@router.post("/api/capacity/confirm")
async def cap_confirm(body: dict, user=Depends(require("R3"))):
    _may(user, "planning")
    return capacity.confirm_limits(W(), body["rows"], user)


# ------------------------------------------------------------------------------------ UC-03 coverage
@router.get("/api/coverage")
def cov(aoi: str = "AOI-1", user=Depends(require(*PLAN, "R2", "R8"))):
    return coverage.analyse(W(), aoi)


@router.post("/api/coverage/camera")
async def cov_add(body: dict, user=Depends(require("R7"))):
    _may(user, "planning", lonlat=(body["lon"], body["lat"]), near=True)
    c = coverage.add_planned_camera(W(), body["lon"], body["lat"], body.get("height", 8), float(body.get("azimuth", 0)),
                                    float(body.get("fov", 70)), float(body.get("range", 55)), user,
                                    tilt=float(body.get("tilt", 25)), vfov=body.get("vfov") and float(body["vfov"]),
                                    resolution=int(body.get("resolution", 1920)))
    return {"camera": {k: v for k, v in c.items() if k not in ("monitored",)}, "analysis": coverage.analyse(W(), c["aoi"])}


@router.delete("/api/coverage/camera/{cid}")
async def cov_del(cid: str, user=Depends(require("R7"))):
    coverage.remove_planned(W(), cid)
    return {"deleted": cid}


@router.get("/api/coverage/suggest")
async def cov_suggest(aoi: str = "AOI-1", user=Depends(require(*PLAN))):
    return coverage.suggest_cameras(W(), aoi)


@router.get("/api/coverage/drone")
async def cov_drone(aoi: str = "AOI-1", user=Depends(require(*PLAN))):
    return coverage.drone_route(W(), aoi)


# ------------------------------------------------------------------------------------ UC-04 PA
@router.get("/api/pa")
async def pa(aoi: str = "AOI-1", noise: float = 75, user=Depends(require(*PLAN, "R2"))):
    r = audibility.analyse(W(), aoi, noise)
    r.pop("_mask", None)
    r["speakers"] = [p for p in W().d["pa"].values() if p.get("aoi", "AOI-1") == aoi]
    return r


@router.get("/api/pa/suggest")
async def pa_suggest(aoi: str = "AOI-1", noise: float = 75, k: int = 3, user=Depends(require(*PLAN))):
    return audibility.suggest(W(), aoi, noise, k)


@router.post("/api/pa/speaker")
async def pa_add(body: dict, user=Depends(require("R7"))):
    _may(user, "planning", lonlat=(body["lon"], body["lat"]), near=True)
    return audibility.add_speaker(W(), body["lon"], body["lat"], body.get("db_1m", 115), user)


@router.delete("/api/pa/speaker/{pid}")
async def pa_del(pid: str, user=Depends(require("R7"))):
    w = W()
    if w.d["pa"].get(pid, {}).get("status") != "proposed":
        raise HTTPException(400, "Only proposed speakers can be removed")
    w.remove("pa", pid)
    return {"deleted": pid}


# ------------------------------------------------------------------------------------ UC-01 suitability
@router.get("/api/suitability/presets")
async def suit_presets(user=Depends(current_user)):
    return {"presets": suitability.PRESETS, "labels": suitability.FACTOR_LABELS, "components": suitability.COMPONENTS,
            "facilities": {k: k.replace("_", " ").capitalize() for k in suitability.IMPORTANCE},
            "exclusions": {"river_buffer": "River buffer 60 m", "heritage": "Heritage (temples) 50 m", "private": "Private land parcels"}}


@router.get("/api/suitability/recommend")
async def suit_recommend(facility: str = "medical_camp", user=Depends(current_user)):
    return suitability.recommend(W(), facility)


@router.post("/api/suitability/run")
async def suit_run(body: dict, user=Depends(require(*PLAN))):
    import time
    t = time.time()
    w = W()
    try:
        r = suitability.run(w, body.get("facility", "medical_camp"), body.get("weights"), body.get("exclusions"), int(body.get("n_sites", 5)),
                            float(body.get("min_area", 2000)), float(body.get("min_spacing", 150)), body.get("aoi", "AOI-1"),
                            body.get("components"), body.get("classes"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    r["seconds"] = round(time.time() - t, 2)
    rid = w.next_id("SR", 3)
    w.save("suitability_runs", {"id": rid, "facility": r["facility"], "sites": r["sites"], "weights": r["weights_pct"], "time": w.iso()})
    r["run_id"] = rid
    return r


@router.post("/api/suitability/publish")
async def suit_publish(body: dict, user=Depends(require("R7"))):
    _may(user, "planning")
    w = W()
    run = w.d["suitability_runs"][body["run_id"]]
    sel = [s for s in run["sites"] if s["rank"] in body.get("ranks", [s["rank"] for s in run["sites"]])]
    ids = suitability.publish(w, run["facility"], sel, body.get("valid_from", sim_date("2027-07-15")), body.get("valid_to", sim_date("2027-09-30")), user)
    ops.audit(w, user, "suitability.publish", "suitability", body["run_id"], None, ids)
    return {"published": ids}


# ------------------------------------------------------------------------------------ UC-05 crowd simulation
@router.get("/api/crowdsim/scenarios")
async def scenarios(user=Depends(current_user)):
    return sorted(W().d["scenarios"].values(), key=lambda s: s["id"])


@router.post("/api/crowdsim/scenarios")
async def scenario_save(body: dict, user=Depends(require("R7"))):
    w = W()
    sid = body.get("id") or w.next_id("SCN", 3)
    s = {"id": sid, "name": body.get("name", sid), "event": body.get("event", "Pushkaralu 2027"), "aoi": body.get("aoi", "AOI-1"),
         "params": body.get("params", {}), "updated_by": user["id"], "updated": w.iso()}
    w.save("scenarios", s)
    ops.audit(w, user, "scenario.save", "scenario", sid, None, s)
    return s


@router.post("/api/crowdsim/scenarios/{sid}/copy")
async def scenario_copy(sid: str, body: dict, user=Depends(require("R7"))):
    w = W()
    src = w.d["scenarios"][sid]
    nid = w.next_id("SCN", 3)
    s = {**src, "id": nid, "name": body.get("name") or f"{src['name']} (copy)", "event": body.get("event", "Next event"),
         "copied_from": sid, "updated_by": user["id"], "updated": w.iso()}
    w.save("scenarios", s)
    return s


@router.post("/api/crowdsim/run")
async def crowdsim_run(body: dict, user=Depends(require(*PLAN, "R2"))):
    w = W()
    sc = w.d["scenarios"][body["scenario_id"]] if body.get("scenario_id") else {"id": None, "name": "ad-hoc", "params": body.get("params", {})}
    r = crowdsim.run(w, sc["params"], sc.get("aoi", "AOI-1"), sc["name"])
    rid = w.next_id("RUN", 3)
    doc = {"id": rid, "scenario_id": sc["id"], "name": sc["name"], "time": w.iso(), **r}
    w.save("sim_runs", doc)
    return doc


@router.get("/api/crowdsim/runs")
async def runs(user=Depends(current_user)):
    return [{k: v for k, v in r.items() if k not in ("frames", "queues")} for r in sorted(W().d["sim_runs"].values(), key=lambda r: r["id"], reverse=True)]


@router.get("/api/crowdsim/runs/{rid}")
async def run_get(rid: str, user=Depends(current_user)):
    return W().d["sim_runs"][rid]


@router.post("/api/crowdsim/compare")
async def compare(body: dict, user=Depends(current_user)):
    w = W()
    return crowdsim.compare(w.d["sim_runs"][body["a"]], w.d["sim_runs"][body["b"]])


@router.post("/api/crowdsim/drill")
async def drill(body: dict, user=Depends(require("R7", "R2"))):
    w = W()
    r = w.d["sim_runs"][body["run_id"]]
    start = int(body.get("start_min", 60))
    frames = r["frames"][start:]
    w.scn["drill"] = {"run_id": r["id"], "frames": frames, "start_tsec": w.tsec}
    w.log("drill", r["id"], f"Drill mode: playing {r['name']} from minute {start} on Live Monitor")
    ops.audit(w, user, "crowdsim.drill", "sim_run", r["id"])
    return {"ok": True, "frames": len(frames)}


@router.post("/api/crowdsim/drill/stop")
async def drill_stop(user=Depends(require("R7", "R2"))):
    W().scn["drill"] = None
    return {"ok": True}


@router.get("/api/crowdsim/scenarios/{sid}/package")
async def package(sid: str, user=Depends(require(*PLAN))):
    w = W()
    data = crowdsim.export_package(w, w.d["scenarios"][sid])
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{sid}_sim_package.zip"'})


@router.post("/api/crowdsim/import")
async def import_results(file: UploadFile = File(...), user=Depends(require("R7"))):
    w = W()
    text = (await file.read()).decode("utf-8", "ignore")
    r = crowdsim.import_results(text, file.filename or "imported")
    rid = w.next_id("RUN", 3)
    doc = {"id": rid, "scenario_id": None, "name": f"Imported: {file.filename}", "time": w.iso(), **r}
    w.save("sim_runs", doc)
    return {k: v for k, v in doc.items() if k != "frames"}
