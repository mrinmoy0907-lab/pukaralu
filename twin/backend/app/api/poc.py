"""POC scenarios (Baseline day baseline day · Ghat flood ghat flood & 60-min evacuation · Shuttle incident shuttle incident at J1), registers, count check."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from ..auth import current_user, require
from ..engine import ops
from ..engine.loop import engine
from ..poc import footage, counts, demand as DM, flood, layout as LY, m0, registers as RG, scenarios as SC

router = APIRouter()
OPS = ("R2", "R3", "R7")


def _w():
    w = engine.world
    if getattr(w, "poc_chain", None) is None:
        raise HTTPException(503, "The corridor model is still starting. Please try again in a moment.")
    return w


def _uname(user):
    return {"id": user.get("sub") or user.get("id"), "name": user.get("name"), "role": user.get("role")}


@router.get("/api/poc/m0")
async def poc_m0(user=Depends(current_user)):
    w = _w()
    a = m0.answers(w)
    hist = [{"t": w.tsec_to_iso(t), **h} for t, h in w.poc_chain.hist[-240:]]
    return m0.plain({"answers": a, "projection": w.poc_cache.get("proj"), "trend": hist, "layout": LY.geojson(w),
                     "op_cap": w.poc_chain.op_cap, "controls": w.poc_chain.controls})


@router.post("/api/poc/m0/act")
async def poc_m0_act(body: dict, user=Depends(require(*OPS))):
    w = _w()
    try:
        a = m0.send_task(w, str(body.get("id", "")), user=ops.uname(user))
    except ValueError as e:
        raise HTTPException(400, str(e))
    ops.audit(w, user, "poc.m0.task", "alert", a["id"], None, {"bottleneck": body.get("id")})
    return {"id": a["id"], "status": a["status"], "dept": a.get("owner_dept")}


@router.get("/api/poc/layout")
async def poc_layout(user=Depends(current_user)):
    return LY.geojson(engine.world)


@router.post("/api/poc/layout/kml")
async def poc_layout_kml(request: Request, user=Depends(require("R8", "R7"))):
    text = (await request.body()).decode("utf-8", "replace")
    try:
        feats = LY.import_kml(text)
    except Exception:
        raise HTTPException(400, "That file could not be read as KML.")
    from shapely.geometry import mapping
    w = engine.world
    n = 0
    for role, name, geom in feats:
        if not role:
            continue
        doc = {"id": role, "role": role, "name": name, "geometry": mapping(geom)}
        w.d.setdefault("poc_layout", {})[role] = doc
        w.save("poc_layout", doc)
        n += 1
    ops.audit(w, user, "poc.layout.kml", "layout", "-", None, {"features": n})
    return {"imported": n, "found": len(feats), "message": f"{n} corridor features updated from the KML; restart the twin to rebuild the corridor model."}


@router.get("/api/poc/buses")
async def poc_buses(user=Depends(current_user)):
    w = _w()
    return m0.plain({"buses": w.poc_chain.bus_positions(w), "summary": w.poc_chain.snapshot()["shuttle"]})


# ----------------------------------------------------------------------------------------------- Ghat flood
@router.get("/api/poc/m1")
async def poc_m1(user=Depends(current_user)):
    return SC.m1_view(_w())


@router.post("/api/poc/m1/start")
async def poc_m1_start(body: dict | None = None, user=Depends(require(*OPS))):
    w = _w()
    SC.m1_start(w, (body or {}).get("inputs"), user=_uname(user))
    ops.audit(w, user, "poc.m1.start", "scenario", "Ghat flood", None, body or {})
    return SC.m1_view(w)


@router.post("/api/poc/m1/inputs")
async def poc_m1_inputs(body: dict, user=Depends(require(*OPS))):
    w = _w()
    if not SC.S(w)["m1"]:
        raise HTTPException(400, "Start the flood scenario first")
    allowed = {k: body[k] for k in ("rain_mm_h", "rain_hours", "dam_pct", "releases", "cn_shift", "rain_start_min", "upstream_cusecs") if k in body}
    SC.m1_set_inputs(w, allowed)
    ops.audit(w, user, "poc.m1.inputs", "scenario", "Ghat flood", None, allowed)
    return SC.m1_view(w)


@router.post("/api/poc/m1/approve")
async def poc_m1_approve(user=Depends(require(*OPS))):
    w = _w()
    if not SC.S(w)["m1"]:
        raise HTTPException(400, "Start the flood scenario first")
    try:
        SC.m1_approve(w, _uname(user))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return SC.m1_view(w)


@router.post("/api/poc/m1/route")
async def poc_m1_route(body: dict, user=Depends(require(*OPS))):
    """Pick the holding area a ghat evacuates to (from the options the twin offers)."""
    w = _w()
    try:
        SC.m1_choose(w, body.get("ghat"), body.get("to"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    ops.audit(w, user, "poc.m1.route", "zone", body.get("ghat"), None, {"to": body.get("to")})
    return SC.m1_view(w)


@router.post("/api/poc/m1/stop")
async def poc_m1_stop(user=Depends(require(*OPS))):
    w = _w()
    SC.m1_stop(w)
    ops.audit(w, user, "poc.m1.stop", "scenario", "Ghat flood", None, None)
    return SC.m1_view(w)


@router.get("/api/poc/flood/validation")
async def poc_flood_validation(user=Depends(current_user)):
    return m0.plain(flood.validate_2026())


# ----------------------------------------------------------------------------------------------- Shuttle incident
@router.get("/api/poc/m2")
async def poc_m2(user=Depends(current_user)):
    return SC.m2_view(_w())


@router.get("/api/poc/m2/site")
async def poc_m2_site(lon: float, lat: float, user=Depends(require(*OPS))):
    """Where an incident at this point sits on the shuttle route (junction or mid-block)."""
    s = SC.site_of(_w(), lon, lat)
    if s["off_route_m"] > 400:
        raise HTTPException(400, "Pick a point on the shuttle route")
    return s


@router.post("/api/poc/m2/start")
async def poc_m2_start(body: dict | None = None, user=Depends(require(*OPS))):
    w = _w()
    b = body or {}
    typ = b.get("type", "breakdown")
    if typ not in ("breakdown", "accident"):
        raise HTTPException(400, "Unknown incident type")
    lon, lat = b.get("lon"), b.get("lat")
    try:
        lon, lat = (float(lon), float(lat)) if lon is not None and lat is not None else (None, None)
    except (TypeError, ValueError):
        raise HTTPException(400, "Pick the incident location on the map")
    if lon is not None and SC.site_of(w, lon, lat)["off_route_m"] > 400:
        raise HTTPException(400, "Pick a point on the shuttle route")
    SC.m2_start(w, typ, b.get("arm", "S"), user=_uname(user), lon=lon, lat=lat, source=b.get("source"), bus=b.get("bus"))
    SC.m2_apply(w)
    ops.audit(w, user, "poc.m2.start", "scenario", "Shuttle incident", None, b)
    return SC.m2_view(w)


@router.post("/api/poc/m2/intervention")
async def poc_m2_intervention(body: dict, user=Depends(require(*OPS))):
    w = _w()
    if not SC.S(w)["m2"]:
        raise HTTPException(400, "Start the junction incident first")
    pid = body.get("id")
    if pid not in {p[0] for p in SC.JN.PLAYBOOK}:
        raise HTTPException(400, "Unknown playbook step")
    SC.m2_intervene(w, pid, bool(body.get("on", True)), _uname(user))
    SC.m2_apply(w)
    return SC.m2_view(w)


@router.post("/api/poc/m2/detour")
async def poc_m2_detour(body: dict, user=Depends(require(*OPS))):
    """Divert traffic on one of the detour options found round the incident."""
    w = _w()
    if not SC.S(w)["m2"]:
        raise HTTPException(400, "Start the incident first")
    try:
        SC.m2_detour(w, body.get("id"), _uname(user))
    except ValueError as e:
        raise HTTPException(400, str(e))
    SC.m2_apply(w)
    return SC.m2_view(w)


@router.post("/api/poc/m2/recommended")
async def poc_m2_recommended(user=Depends(require(*OPS))):
    """Order every step of the recommended playbook in one go."""
    w = _w()
    m = SC.S(w)["m2"]
    if not m:
        raise HTTPException(400, "Start the incident first")
    rec = SC.m2_recommend(w, m)
    for st in rec["steps"]:
        SC.m2_intervene(w, st["id"], True, _uname(user))
    SC.m2_apply(w)
    ops.audit(w, user, "poc.m2.recommended", "scenario", "Shuttle incident", None, {"steps": [x["id"] for x in rec["steps"]]})
    return SC.m2_view(w)


@router.post("/api/poc/m2/stop")
async def poc_m2_stop(user=Depends(require(*OPS))):
    w = _w()
    SC.m2_stop(w)
    ops.audit(w, user, "poc.m2.stop", "scenario", "Shuttle incident", None, None)
    return SC.m2_view(w)


# ----------------------------------------------------------------------------------------------- peak-day demand
def _demand(inp=None):
    w = _w()
    snap = w.poc_cache.get("snap") or w.poc_chain.snapshot()
    return m0.plain({**DM.compute(inp), "live": DM.live_chain(snap)})


@router.get("/api/poc/demand")
async def poc_demand(user=Depends(current_user)):
    return _demand()


@router.post("/api/poc/demand")
async def poc_demand_calc(body: dict, user=Depends(current_user)):
    return _demand(body.get("inputs") or {})


# ----------------------------------------------------------------------------------------------- registers, sensitivity, counts
@router.get("/api/poc/registers")
async def poc_registers(user=Depends(current_user)):
    return {"assumptions": RG.assumptions(), "synthetic": RG.SYNTH, "models": RG.MODELS}


@router.get("/api/poc/sensitivity")
async def poc_sensitivity(scenario: str = "m1", user=Depends(current_user)):
    w = _w()
    if scenario not in ("m1", "m2"):
        raise HTTPException(400, "Unknown scenario")
    return m0.plain(SC.sensitivity(w, scenario))


@router.get("/api/poc/counts")
async def poc_counts(user=Depends(current_user)):
    return m0.plain(counts.summary(_w()))


@router.post("/api/poc/counts")
async def poc_counts_save(body: dict, user=Depends(require(*OPS))):
    w = _w()
    cid = body.get("camera_id")
    if cid not in w.d["cameras"]:
        raise HTTPException(400, "Unknown camera")
    try:
        hand = int(body.get("hand"))
    except (TypeError, ValueError):
        raise HTTPException(400, "Enter the hand count as a whole number")
    counts.save_hand(w, cid, hand, user)
    ops.audit(w, user, "poc.count", "camera", cid, None, {"hand": hand})
    return m0.plain(counts.summary(w))


# ----------------------------------------------------------------------------------------------- issued footage, alignment, data check
@router.get("/api/poc/footage")
async def poc_footage(user=Depends(current_user)):
    return m0.plain(footage.summary(_w()))


@router.post("/api/poc/footage/run")
async def poc_footage_run(body: dict, user=Depends(require(*OPS))):
    stage = (body or {}).get("stage", "before")
    if stage not in ("before", "after"):
        raise HTTPException(400, "stage is before or after")
    if stage == "after" and not footage.frames:
        raise HTTPException(400, "Run the model on the sample frames first")
    if not footage.clips(_w()) and stage == "before":
        raise HTTPException(400, "No CCTV footage in the data folders yet – the simulated count check below is used")
    footage.run(_w(), stage)
    ops.audit(_w(), user, "poc.footage_run", "camera", stage)
    return m0.plain(footage.summary(_w()))


@router.post("/api/poc/footage/hand")
async def poc_footage_hand(body: dict, user=Depends(require(*OPS))):
    try:
        hand = int(body.get("hand"))
        footage.save_hand(_w(), body.get("frame_id"), hand, user)
    except (TypeError, ValueError):
        raise HTTPException(400, "Enter the hand count as a whole number")
    except KeyError:
        raise HTTPException(404, "Run the count check again – this frame is not loaded")
    return m0.plain(footage.summary(_w()))


@router.get("/api/poc/footage/frame/{fid}.jpg")
async def poc_footage_frame(fid: str, v: str = "before", token: str = None):
    from fastapi.responses import Response
    from .. import auth as A
    if not (token and A.verify(token)):
        raise HTTPException(401, "Sign in")
    try:
        return Response(footage.jpeg(fid, "after" if v == "after" else "before"), media_type="image/jpeg", headers={"Cache-Control": "no-store"})
    except KeyError:
        raise HTTPException(404, "Frame not loaded")


@router.get("/api/poc/alignment")
async def poc_alignment(user=Depends(current_user)):
    return m0.plain(footage.alignment(_w()))


@router.get("/api/poc/datacheck")
async def poc_datacheck(user=Depends(current_user)):
    return m0.plain(footage.datacheck(_w()))


# ----------------------------------------------------------------------------------------------- explainer
@router.get("/api/poc/doc/{name}.html", response_class=HTMLResponse)
async def poc_doc(name: str, user=Depends(current_user)):
    """In-portal documents: click-by-click user journeys and the FRS / department journeys."""
    import os
    files = {"journey": "journey.html", "frs": "frs.html"}
    if name not in files:
        raise HTTPException(404, "Not found")
    with open(os.path.join(os.path.dirname(__file__), "..", "poc", "static", files[name]), encoding="utf-8") as f:
        return HTMLResponse(f.read())


@router.get("/api/poc/explainer.html", response_class=HTMLResponse)
async def poc_explainer(user=Depends(current_user)):
    from ..poc import explainer
    return HTMLResponse(explainer.build())
