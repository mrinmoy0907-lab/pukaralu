"""FRS v2.3 additions: P-09 calibration, water-level layer, P-07 validation gate, UC-18 voice avatar,
data-sourcing catalogue, reported medical emergencies / Pushkaralu app SOS, missing-person time-window extension."""
import json
import os
import random

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response

from .. import auth
from ..auth import current_user, require
from ..engine import ops
from ..engine.loop import engine
from ..geo import from_gj, gj, to_ll, ANALYSIS_EPSG, EXCHANGE_EPSG
from ..services import calibration as calib, datasets, missing, voice, waterlevel, capacity
from ..services import forecast as fc_svc

router = APIRouter()
APP_KEY = os.environ.get("PDT_APP_KEY", "pushkaralu-app-key")


def W():
    return engine.world


# ------------------------------------------------------------------------------------ P-09 calibration
def _cam(w, cid):
    c = w.d["cameras"].get(cid)
    if not c:
        raise HTTPException(404, "camera")
    p = w.cam_xy[cid]
    return c, dict(c, _x=p.x, _y=p.y)


def _active(cal):
    return next((v for v in cal["versions"] if v["version"] == cal.get("active_version")), None)


@router.get("/api/calibration")
async def calib_list(user=Depends(current_user)):
    w = W()
    out = []
    for c in w.d["cameras"].values():
        if c.get("planned"):
            continue
        cal = w.d["calibrations"].get(c["id"], {"versions": []})
        act = _active(cal) if cal.get("versions") else None
        last = cal["versions"][-1] if cal.get("versions") else None
        out.append({"camera_id": c["id"], "video_system_id": c.get("video_system_id"), "zone_id": c.get("zone_id"), "aoi": c.get("aoi"),
                    "type": c.get("type"), "status": c.get("calib_status"), "on_preset": c.get("on_preset", True),
                    "active_version": cal.get("active_version"), "latest_version": last["version"] if last else None,
                    "latest_status": last["status"] if last else None, "rmse_m": (act or {}).get("rmse_m"),
                    "max_err_at_30_m": (act or {}).get("max_err_at_30_m"), "monitored_area_m2": (act or {}).get("monitored_area_m2"),
                    "n_points": len((last or {}).get("gcps", [])), "location": w.camera_ll(c["id"])})
    s = w.settings.get("calibration", {})
    return {"cameras": sorted(out, key=lambda r: r["camera_id"]), "rules": {"min_points": s.get("min_points", 6),
            "max_err_m_at_30": s.get("max_err_m_at_30", 0.5), "counting_range_m": s.get("counting_range_m", 35)},
            "summary": {"calibrated": sum(1 for r in out if r["status"] == "Calibrated"), "total": len(out)}}


@router.get("/api/calibration/{cid}")
async def calib_get(cid: str, user=Depends(current_user)):
    w = W()
    c, c2 = _cam(w, cid)
    cal = w.d["calibrations"].get(cid, {"id": cid, "versions": [], "active_version": None})
    W_, H_ = calib.image_size(c)
    trip = [{"gate_id": g["id"], **g["tripwire"]} for g in w.d["gates"].values() if (g.get("tripwire") or {}).get("camera_id") == cid]
    dz = []
    for k, g in w.danger.items():
        mon = w.cam_mon.get(cid)
        if mon is not None and not mon.is_empty and g.intersects(mon) and g.geom_type == "Polygon":
            dz.append({"id": k, "geometry": gj(g.intersection(mon)), "px": calib.to_pixels(c2, g.intersection(mon).convex_hull)})
    return {"camera": {k: v for k, v in c.items() if k not in ("coverage", "monitored")}, "image": {"width": W_, "height": H_},
            "calibration": cal, "tripwires": trip, "danger_zones": dz,
            "frame_url": f"/api/cameras/{cid}/snapshot.svg?t={w.tsec}&hl=0", "location": w.camera_ll(cid)}


@router.put("/api/calibration/{cid}/registry")
async def calib_registry(cid: str, body: dict, user=Depends(require("R7"))):
    w = W()
    c, _ = _cam(w, cid)
    before = {k: c.get(k) for k in ("video_system_id", "height_m", "azimuth", "tilt_deg", "fov_deg", "vfov_deg", "resolution_px", "type")}
    for k in before:
        if k in body:
            c[k] = body[k] if k in ("video_system_id", "type") else float(body[k])
    c["survey"] = dict(c.get("survey", {}), updated_by=user["id"], updated=w.iso())
    c["calib_status"] = "Needs recalibration"
    w.save("cameras", c)
    w.refresh_camera(cid)
    ops.audit(w, user, "camera.registry", "camera", cid, before, {k: c.get(k) for k in before})
    return c


@router.post("/api/calibration/{cid}/autopick")
async def calib_autopick(cid: str, body: dict = None, user=Depends(require("R7"))):
    """SIM helper standing in for clicking control points on the frame and the ortho."""
    w = W()
    c, c2 = _cam(w, cid)
    n = int((body or {}).get("n", 8))
    gcps = calib.synthetic_gcps(c2, n=n, rnd=random.Random(w.tsec))
    return {"gcps": gcps, "note": "SIM: pixel ↔ ground pairs generated from the surveyed camera model with noise"}


@router.post("/api/calibration/{cid}/compute")
async def calib_compute(cid: str, body: dict, user=Depends(require("R7"))):
    w = W()
    c, c2 = _cam(w, cid)
    gcps = body.get("gcps") or []
    for g in gcps:
        if "xy" not in g and g.get("ground"):
            from ..geo import to_xy
            g["xy"] = list(to_xy(*g["ground"]))
    cal = w.d["calibrations"].get(cid) or {"id": cid, "versions": [], "active_version": None}
    walk = w.zone_walk.get(c.get("zone_id")) if c.get("zone_id") else None
    import shapely
    walk_all = shapely.union_all(list(w.zone_walk.values()))
    v = calib.build_version(c2, gcps, walk_all if walk is not None else walk_all, len(cal["versions"]) + 1, user["id"],
                            counting_range=body.get("counting_range_m"))
    v["status"] = "Draft" if v["accepted"] else "Rejected"
    cal["versions"].append(v)
    w.save("calibrations", cal)
    ops.audit(w, user, "calibration.compute", "camera", cid, None, {"version": v["version"], "accepted": v["accepted"], "rmse_m": v["rmse_m"]})
    return v


@router.post("/api/calibration/{cid}/approve")
async def calib_approve(cid: str, body: dict = None, user=Depends(require("R8"))):
    w = W()
    c, _ = _cam(w, cid)
    cal = w.d["calibrations"][cid]
    ver = int((body or {}).get("version") or cal["versions"][-1]["version"])
    v = next(x for x in cal["versions"] if x["version"] == ver)
    if not v["accepted"]:
        raise HTTPException(400, f"Version {ver} does not meet the error limit: {v['reason']}")
    for x in cal["versions"]:
        if x["status"] == "Approved":
            x["status"] = "Superseded"           # earlier versions kept for replay
    v["status"] = "Approved"
    v["approved_by"] = user["id"]
    v["approved"] = w.iso()
    cal["active_version"] = ver
    w.save("calibrations", cal)
    c["monitored"] = v["monitored"]
    c["monitored_area_m2"] = v["monitored_area_m2"]
    c["calib_status"] = "Calibrated"
    c["homography_ref"] = f"calibration/{cid}/v{ver}"
    w.save("cameras", c)
    w.refresh_camera(cid)
    c["zones_seen"] = [z for z, g in w.grid.items() if any(cc == cid for cc, _ in g["cover"])]
    w.save("cameras", c)
    ops.audit(w, user, "calibration.approve", "camera", cid, None, {"version": ver})
    w.outbox("email", "CV partner", f"Calibration {cid} v{ver} approved – ROI, monitored area and tripwires shared (IF-02/03/05)", ref=cid)
    return {"camera_id": cid, "active_version": ver, "monitored_area_m2": v["monitored_area_m2"]}


@router.post("/api/calibration/{cid}/preset")
async def calib_preset(cid: str, body: dict, user=Depends(require("R2", "R7", "R8"))):
    """PTZ: counts are not used for density while the camera is off its calibrated preset."""
    w = W()
    c, _ = _cam(w, cid)
    c["on_preset"] = bool(body.get("on_preset", True))
    w.save("cameras", c)
    w.refresh_camera(cid)
    ops.audit(w, user, "camera.preset", "camera", cid, None, c["on_preset"])
    return {"camera_id": cid, "on_preset": c["on_preset"]}


@router.get("/api/calibration_export")
async def calib_export(user=Depends(require("R7", "R8"))):
    """Files shared with the CV partner: IF-01 registry, IF-02 homography, IF-03 ROI, IF-05 tripwires, IF-06 danger zones."""
    w = W()
    cams = []
    for c in w.d["cameras"].values():
        if c.get("planned"):
            continue
        cal = w.d["calibrations"].get(c["id"], {})
        v = _active(cal) if cal.get("versions") else None
        cams.append({"camera_id": c["id"], "video_system_id": c.get("video_system_id"), "location": w.camera_ll(c["id"]),
                     "height_m": c["height_m"], "azimuth_deg": c["azimuth"], "tilt_deg": c.get("tilt_deg"), "hfov_deg": c["fov_deg"],
                     "vfov_deg": c.get("vfov_deg"), "resolution_px": c.get("resolution_px"), "type": c["type"], "zone_id": c.get("zone_id"),
                     "calibration_version": cal.get("active_version"),
                     "homography_img2ground_epsg32644_local": v and v["H_img2ground"], "reprojection_rmse_m": v and v["rmse_m"],
                     "roi_px": v and v["roi_px"], "monitored_area": v and v["monitored"], "monitored_area_m2": v and v["monitored_area_m2"],
                     "counting_range_m": v and v["counting_range_m"]})
    body = {"crs": {"analysis": f"EPSG:{ANALYSIS_EPSG} (local false origin)", "exchange": f"EPSG:{EXCHANGE_EPSG}"}, "cameras": cams,
            "tripwires": [{"gate_id": g["id"], **g["tripwire"]} for g in w.d["gates"].values() if g.get("tripwire")],
            "danger_zones": [{"id": k, "geometry": gj(g)} for k, g in w.danger.items() if not g.is_empty], "generated": w.iso()}
    return Response(json.dumps(body, default=str, indent=1), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="pushkaralu_calibration_IF01-IF06.json"'})


# ------------------------------------------------------------------------------------ water level
@router.get("/api/water")
async def water(user=Depends(current_user)):
    w = W()
    ghats = []
    for zid in w.zone_tiers:
        a = waterlevel.zone_areas(w, zid)
        cap = capacity.zone_capacity(w, zid)
        ghats.append({"zone_id": zid, "name": w.d["zones"][zid]["name"], **a, "capacity": cap["capacity"],
                      "throughput_per_h": cap["throughput_per_h"], "river_factor": round(waterlevel.river_factor(w, zid), 1),
                      "first_step_m": w.zone_tiers[zid][0]["elev"]})
    return {**w.water_info, "danger_mark_m": w.settings.get("river_danger_m", 4.5), "ghats": ghats}


@router.post("/api/water/gauge")
async def water_gauge(body: dict, user=Depends(require("R8", "R2"))):
    """SIM: set the gauge scenario (adds to the simulated hydrograph)."""
    w = W()
    target = float(body["level_m"])
    w.scn["river_boost"] = max(0.0, target - w.settings.get("water_level", {}).get("normal_m", 3.1))
    w.river_level = target
    changed = waterlevel.apply(w)
    ops.audit(w, user, "water.gauge", "gauge", "D-10", None, target)
    return {"level_m": target, "zones_changed": changed}


# ------------------------------------------------------------------------------------ P-07 validation gate
@router.get("/api/forecast_admin/gate")
async def gate(user=Depends(current_user)):
    return fc_svc.gate_status(W())


@router.post("/api/forecast_admin/gate")
async def gate_set(body: dict, user=Depends(require("R8"))):
    w = W()
    st = fc_svc.gate_status(w)
    s = dict(w.settings)
    g = dict(s.get("forecast_gate", {}))
    if body.get("action") == "approve":
        if not st["eligible"] and not body.get("force"):
            raise HTTPException(400, f"Not eligible: model MAE {st['model_mae_30']} on {st['model_n_30']} samples "
                                     f"(limit ≤ {st['max_mae']} on ≥ {st['min_samples']})")
        g.update(passed=True, passed_at=w.iso(), approved_by=user["id"])
    elif body.get("action") == "reset":
        g.update(passed=False, passed_at=None, approved_by=None)
    else:
        for k in ("max_mae", "min_samples"):
            if k in body:
                g[k] = float(body[k]) if k == "max_mae" else int(body[k])
    s["forecast_gate"] = g
    w.save("settings", s)
    engine.forecaster.run_all(w)
    ops.audit(w, user, "forecast.gate", "forecast", "gate", st, g)
    return fc_svc.gate_status(w)


# ------------------------------------------------------------------------------------ UC-18 voice avatar
@router.get("/api/voice/meta")
async def voice_meta(user=Depends(current_user)):
    return {"server_stt": voice.stt_available(), "languages": [{"code": "te", "stt": "te-IN", "name": "తెలుగు"}, {"code": "hi", "stt": "hi-IN", "name": "हिंदी"},
            {"code": "en", "stt": "en-IN", "name": "English"}],
            "examples": ["रामकुंड घाटाचा हीट मॅप दाखवा", "रामकुंड घाट का हीट मैप दिखाओ", "Show me the heat map of Pushkar Ghat ghat",
                         "सध्या कोणते झोन रेड बँडमध्ये आहेत?", "Nearest ambulance to Gopadhala Ghat?", "आज और कल की भीड़ की तुलना करो"]}


@router.post("/api/voice/command")
async def voice_command(body: dict, user=Depends(require("R1", "R2", "R3"))):
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "empty command")
    return voice.command(W(), text, user, body.get("lang"))


@router.post("/api/voice/stt")
async def voice_stt(file: UploadFile = File(...), lang: str = Form(None), user=Depends(require("R1", "R2", "R3"))):
    if not voice.stt_available():
        raise HTTPException(501, "Server speech recognition is not set up – speak using the browser or type the command")
    return voice.transcribe(await file.read(), lang)


# ------------------------------------------------------------------------------------ data sourcing plan
@router.get("/api/datasets")
async def ds(user=Depends(current_user)):
    return datasets.catalogue(W())


# ------------------------------------------------------------------------------------ reported medical emergency
@router.post("/api/medical/report")
async def med_report(body: dict, user=Depends(require("R2", "R4", "R6", "R5"))):
    return ops.report_medical(W(), float(body["lon"]), float(body["lat"]), body.get("source", "Helpline"), body.get("description", ""),
                              user, body.get("severity", "High"), body.get("reporter"))


@router.post("/api/app/sos")
async def app_sos(request: Request):
    """Pushkaralu app SOS – API integration only (no new app). Header x-app-key."""
    if request.headers.get("x-app-key") != APP_KEY:
        raise HTTPException(401, "invalid app key")
    b = await request.json()
    a = ops.report_medical(W(), float(b["lon"]), float(b["lat"]), "Pushkaralu app SOS (API)", b.get("description", ""),
                           {"id": "pushkaralu-app", "role": "API"}, b.get("severity", "High"), b.get("reporter"))
    return {"alert_id": a["id"], "status": a["status"]}


@router.post("/api/alerts/{aid}/prealert_hospital")
async def prealert(aid: str, user=Depends(require("R2", "R4"))):
    return ops.prealert_hospital(W(), aid, user)


# ------------------------------------------------------------------------------------ UC-07 extension
@router.post("/api/missing/{cid}/extend")
async def mp_extend(cid: str, user=Depends(require("R6", "R2"))):
    return missing.public(missing.extend(W(), cid, user), user["role"])
