"""During-Mela operations APIs."""
import base64
import os
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response

from .. import auth, db
from ..auth import current_user, require
from ..config import UPLOAD_DIR
from ..engine import ops, rules, scheduler
from ..engine.loop import engine
from ..geo import gj, from_gj, to_ll, to_xy
from ..services import missing, risk, routing, traffic, assistant
from ..services import forecast as fc_svc

router = APIRouter()
OPS_ROLES = ("R1", "R2", "R3", "R4", "R6")


def W():
    return engine.world


def _visible(a, user):
    if a.get("restricted") and user["role"] not in ("R2", "R3", "R8", "R1") and not (user["role"] == "R4" and user.get("dept") == "Police"):
        return False
    if user["role"] == "R4" and user.get("dept") and a.get("owner_dept") not in (user["dept"],):
        return False
    return True


# ------------------------------------------------------------------------------------- alerts
def cam_system(w, a):
    """Which camera system raised an alert: 'pro' (Pro model), 'local' (local video analytics), 'sim' (simulated
    cameras) – or None for system-wide alerts that come from no camera (river, traffic, schedule, reports, rules)."""
    if not a:
        return None
    from ..services.va_analytics import system_of
    ev = a.get("event") or {}
    if ev.get("source"):
        return system_of(ev["source"])
    cid = a.get("camera_id")
    if cid and cid in w.d["cameras"]:
        from ..services import metafusion as mf
        return system_of(mf.source_of(w, cid))
    return None


def _system_ok(sysname, want, include_system):
    if sysname is None:
        return include_system
    return want in (None, "", "all") or sysname == want


@router.get("/api/alerts")
async def list_alerts(status: str = "open", type: str = None, severity: str = None, dept: str = None, zone_id: str = None,
                      since_min: int = None, limit: int = 300, mine: bool = False, system: str = None, include_system: bool = True,
                      user=Depends(current_user)):
    w = W()
    out = []
    from ..services import org
    from ..geo import to_ll
    for a in w.d["alerts"].values():
        if mine and not (org.in_area(w, user, zone_id=a["zone_id"]) if a.get("zone_id") else
                         org.in_area(w, user, lonlat=to_ll(a["x"], a["y"])) if a.get("x") is not None else True):
            continue
        if status == "open" and a["status"] not in ops.OPEN_STATES:
            continue
        if status not in ("open", "all") and a["status"] != status:
            continue
        if type and a["type"] != type:
            continue
        if severity and a["severity"] != severity:
            continue
        if dept and a.get("owner_dept") != dept:
            continue
        if zone_id and a.get("zone_id") != zone_id:
            continue
        if since_min and a["created_tsec"] < w.tsec - since_min * 60:
            continue
        if not _visible(a, user):
            continue
        csys = cam_system(w, a)
        if not _system_ok(csys, system, include_system):
            continue
        s = ops.summary(a)
        s["age_min"] = round((w.tsec - a["created_tsec"]) / 60, 1)
        s["system"] = csys or "system"
        out.append(s)
    out.sort(key=lambda a: (-["Low", "Medium", "High", "Critical"].index(a["severity"]), -a["created_tsec"]))
    return out[:limit]


def feed_cameras(w, a, radius=200, extra=2):
    """Cameras to watch for an alert: its own camera first, then the nearest others within `radius` m of where it is."""
    from shapely.geometry import Point
    def row(cid, dist=None):
        c = w.d["cameras"][cid]
        st = w.cam_state.get(cid, {})
        z = w.d["zones"].get(c.get("zone_id") or "", {})
        video = c.get("live_source") == "video"
        return {"id": cid, "name": c.get("name") or cid, "zone": z.get("name"), "own": dist is None, "distance_m": dist,
                "video": video, "frame": f"/api/video/frame/{cid}.jpg" if video else f"/api/cameras/{cid}/snapshot.svg",
                "count": int(st.get("count") or 0), "density": round(float(st.get("density") or 0), 2),
                "online": c.get("status") != "offline", "location": [round(v, 6) for v in w.camera_ll(cid)]}
    out = []
    own = a.get("camera_id")
    if own in w.d["cameras"]:
        out.append(row(own))
    if a.get("x") is not None and a.get("y") is not None:
        p = Point(a["x"], a["y"])
        near = sorted((c for c in w.d["cameras"].values() if not c.get("planned") and c["id"] != own and c["id"] in w.cam_xy),
                      key=lambda c: w.cam_xy[c["id"]].distance(p))
        for c in near[:extra if out else extra + 1]:
            dd = w.cam_xy[c["id"]].distance(p)
            if dd <= radius:
                out.append(row(c["id"], round(dd)))
    return out


@router.get("/api/alerts/{aid}")
async def get_alert(aid: str, user=Depends(current_user)):
    w = W()
    a = ops.get_alert(w, aid)
    if not _visible(a, user):
        raise HTTPException(403, "Restricted alert")
    d = dict(a)
    d["tasks_detail"] = [w.d["tasks"][t] for t in a.get("tasks", []) if t in w.d["tasks"]]
    d["diversion"] = w.d["diversions"].get(a.get("diversion_id") or "")
    if a.get("zone_id"):
        st = w.zone_state[a["zone_id"]]
        d["zone_live"] = {"density": round(st["smoothed"], 2), "cls": st["cls"], "trend10": round(st["trend10"], 0), "coverage": st["coverage"],
                          "low_confidence": st.get("low_conf", False), "use_pct": st.get("use_pct"),
                          "forecast": st.get("forecast"), "bands": w.bands(a["zone_id"]),
                          "hist": [[t, v] for t, v in list(st["hist"])[-120:]]}
        d["playbook_detail"] = w.d["playbooks"].get(a.get("playbook") or "")
        d["zone_name"] = w.d["zones"][a["zone_id"]]["name"]
    d["feed_cameras"] = feed_cameras(w, a)
    d["audit"] = db.query_audit(100, "alert", aid)
    d["sim_time"] = w.iso()
    d["r3_wait_min"] = round((w.tsec - d["diversion"]["proposed_tsec"]) / 60, 1) if d.get("diversion") and d["diversion"]["status"] == "Proposed" else None
    return d


@router.post("/api/alerts")
async def manual_alert(body: dict, user=Depends(require(*OPS_ROLES, "R5"))):
    """User-reported incident (P-04 trigger) or confirmed AI draft."""
    w = W()
    if body.get("lon") is not None:
        x, y = to_xy(body["lon"], body["lat"])
    elif body.get("zone_id"):
        x, y = w.zone_center(body["zone_id"])
    else:
        raise HTTPException(400, "location or zone_id needed")
    zid = body.get("zone_id") or w.zone_at(x, y)
    atype = body.get("type", "field_report")
    pb = {"crowd": "PB-CROWD", "fall": "PB-MED"}.get(atype, "PB-GENERIC")
    a = ops.create_alert(w, atype, body.get("title") or f"Reported incident at {w.d['zones'][zid]['name'] if zid else 'location'}",
                         body.get("severity", "Medium"), zid, x, y, rule_id="manual", owner_dept=body.get("owner_dept") or "zone",
                         playbook=pb, extra={"family": f"manual-{w.tsec}", "target": user["id"], "reported_by": user["id"],
                                             "note": body.get("note"), "photo": body.get("photo")}, user=user["id"])
    ops.audit(w, user, "alert.create", "alert", a["id"], None, body)
    return a


@router.post("/api/alerts/{aid}/ack")
async def ack(aid: str, user=Depends(require(*OPS_ROLES))):
    return ops.acknowledge(W(), aid, user)


@router.post("/api/alerts/{aid}/owner")
async def owner(aid: str, body: dict, user=Depends(require("R2", "R3"))):
    return ops.set_owner(W(), aid, body["dept"], user)


@router.post("/api/alerts/{aid}/simulate")
async def simulate(aid: str, body: dict = None, user=Depends(require(*OPS_ROLES))):
    return ops.simulate_options(W(), aid, user, minutes=(body or {}).get("minutes", 30))


@router.get("/api/outlook")
async def outlook_view(aoi: str = None, user=Depends(current_user)):
    """Next 2 hours for every zone: model / fallback forecast and the simulation run from the live state."""
    w = W()
    rows = []
    for zid, st in w.zone_state.items():
        z = w.d["zones"][zid]
        if z["type"] == "holding" or (aoi and z["aoi"] != aoi):
            continue
        fc, o = st.get("forecast") or {}, st.get("outlook") or {}
        rows.append({"zone_id": zid, "name": z["name"], "aoi": z["aoi"], "now": round(st["smoothed"], 2), "cls": st["cls"],
                     "forecast": {h: v["p50"] for h, v in (fc.get("horizons") or {}).items()},
                     "forecast_range_120": [(fc.get("horizons") or {}).get(120, {}).get("p10"), (fc.get("horizons") or {}).get(120, {}).get("p90")],
                     "simulated": o.get("at"), "sim_peak": o.get("peak"), "sim_peak_in_min": o.get("peak_in_min"), "sim_peak_cls": o.get("peak_cls"),
                     "time_to_high_min": fc.get("time_to_high_min"), "time_to_critical_min": fc.get("time_to_critical_min"),
                     "sim_time_to_high_min": o.get("time_to_high_min"), "sim_time_to_critical_min": o.get("time_to_critical_min"),
                     "events": fc.get("events") or [], "engine": fc.get("engine"), "bands": w.bands(zid)})
    rank = {"Critical": 3, "High": 2, "Moderate": 1, "Normal": 0}
    rows.sort(key=lambda r: (-rank.get(r["sim_peak_cls"] or "Normal", 0), -(r["sim_peak"] or 0)))
    q = getattr(w, "queue_metrics", {}) or {}
    return {"made": w.tsec_to_iso(getattr(w, "outlook_made", w.tsec)), "zones": rows, "queue": q.get("outlook"),
            "calendar": [{"name": e["name"], "in_min": round((e["t"] - w.tsec) / 60), "zones": e["zones"]}
                         for e in (w.scn.get("events") or []) if -60 <= (e["t"] - w.tsec) / 60 <= 180]}


@router.post("/api/alerts/{aid}/approve")
async def approve(aid: str, body: dict, user=Depends(require(*OPS_ROLES))):
    return ops.approve_option(W(), aid, body.get("option"), user)


@router.post("/api/alerts/{aid}/assign_all")
async def assign_all(aid: str, user=Depends(require(*OPS_ROLES))):
    w = W()
    a = ops.get_alert(w, aid)
    if a["status"] == "Detected":
        ops.acknowledge(w, aid, user)
    if not a.get("tasks"):
        ops.approve_option(w, aid, None, user)
    out = []
    for tid in a.get("tasks", []):
        t = w.d["tasks"][tid]
        if t["status"] == "Pending":
            try:
                out.append(ops.assign_task(w, tid, None, user))
            except ValueError as e:
                out.append({"id": tid, "error": str(e) if isinstance(e, (ValueError, KeyError)) and len(str(e)) < 120 else "could not be assigned"})
    return out


@router.post("/api/alerts/{aid}/dismiss")
async def dismiss(aid: str, body: dict, user=Depends(require(*OPS_ROLES))):
    return ops.dismiss(W(), aid, body.get("reason"), user)


@router.post("/api/alerts/{aid}/close")
async def close(aid: str, body: dict = None, user=Depends(require(*OPS_ROLES))):
    return ops.close(W(), aid, user, (body or {}).get("reason"))


@router.post("/api/alerts/{aid}/confirm")
async def confirm(aid: str, body: dict, user=Depends(require(*OPS_ROLES))):
    return ops.confirm_incident(W(), aid, user, body.get("confirm", True), body.get("reason"))


@router.post("/api/alerts/{aid}/assign_nearest_medical")
async def assign_med(aid: str, user=Depends(require(*OPS_ROLES))):
    return ops.assign_nearest_medical(W(), aid, user)


@router.post("/api/alerts/{aid}/corridor")
async def corridor(aid: str, user=Depends(require(*OPS_ROLES))):
    return ops.activate_corridor(W(), aid, user)


@router.post("/api/alerts/{aid}/explain")
async def explain(aid: str, user=Depends(current_user)):
    w = W()
    a = ops.get_alert(w, aid)
    q = f"How crowded is {w.d['zones'][a['zone_id']]['name']} now?" if a.get("zone_id") else a["title"]
    return assistant.ask(w, q, user, {"zone_id": a.get("zone_id"), "camera_id": a.get("camera_id")})


@router.get("/api/false_alarms")
async def false_alarms(user=Depends(current_user)):
    c = W().d["counters"].get("false_alarms", {"by_camera": {}})
    return sorted(({"camera_id": k, "count": v} for k, v in c["by_camera"].items()), key=lambda r: -r["count"])


# ------------------------------------------------------------------------------------- diversions / gates / holding
@router.get("/api/diversions")
async def diversions(user=Depends(current_user)):
    return sorted(W().d["diversions"].values(), key=lambda d: d["id"], reverse=True)


@router.post("/api/diversions/{did}/approve")
async def div_approve(did: str, user=Depends(require("R3", "R1"))):
    return ops.approve_diversion(W(), did, user)


@router.post("/api/diversions/{did}/override")
async def div_override(did: str, user=Depends(require("R2"))):
    return ops.approve_diversion(W(), did, user, override=True)


@router.post("/api/diversions/{did}/end")
async def div_end(did: str, user=Depends(require("R3", "R1"))):
    return ops.end_diversion(W(), did, user)


@router.post("/api/gates/{gid}")
async def gate(gid: str, body: dict, user=Depends(require("R2", "R3"))):
    return ops.set_gate(W(), gid, body["status"], user)


@router.post("/api/holding/{hid}")
async def holding(hid: str, body: dict, user=Depends(require("R2", "R3"))):
    return ops.open_holding(W(), hid, user, open_=body.get("open", True))


# ------------------------------------------------------------------------------------- tasks & field view
@router.get("/api/tasks")
async def tasks(status: str = None, dept: str = None, team_id: str = None, system: str = None, include_system: bool = True,
                user=Depends(current_user)):
    w = W()
    out = []
    for t in w.d["tasks"].values():                       # a task belongs to the camera system of the alert it came from
        csys = cam_system(w, w.d["alerts"].get(t.get("alert_id") or ""))
        if _system_ok(csys, system, include_system):
            out.append(dict(t, system=csys or "system"))
    if user["role"] == "R5":
        team_id = user.get("team_id")
    if user["role"] == "R4" and user.get("dept"):
        dept = user["dept"]
    if status == "open":
        out = [t for t in out if t["status"] != "Done"]
    elif status:
        out = [t for t in out if t["status"] == status]
    if dept:
        out = [t for t in out if t["dept"] == dept]
    if team_id:
        out = [t for t in out if t.get("team_id") == team_id]
    return sorted(out, key=lambda t: t["id"], reverse=True)[:300]


@router.post("/api/tasks")
async def create_task(body: dict, user=Depends(require(*OPS_ROLES))):
    """Department task without an alert (e.g. from risk dashboard)."""
    w = W()
    if body.get("zone_id"):
        x, y = w.zone_center(body["zone_id"])
    else:
        x, y = to_xy(body["lon"], body["lat"])
    t = ops.create_task(w, None, body["title"], body.get("dept", "Police"), body.get("team_type", "Police"), (x, y),
                        extra={"zone_id": body.get("zone_id"), "source": body.get("source", "manual"), "severity": body.get("severity", "Medium"),
                               "photo_required": body.get("severity") in ("High", "Critical")})
    if body.get("assign", True):
        try:
            t = ops.assign_task(w, t["id"], body.get("team_id"), user)
        except ValueError:
            pass
    ops.audit(w, user, "task.create", "task", t["id"], None, body)
    return t


@router.get("/api/tasks/{tid}/suggest")
async def suggest(tid: str, user=Depends(current_user)):
    w = W()
    return ops.suggest_team(w, w.d["tasks"][tid])


@router.post("/api/tasks/{tid}/assign")
async def assign(tid: str, body: dict, user=Depends(require(*OPS_ROLES))):
    return ops.assign_task(W(), tid, body.get("team_id"), user)


@router.post("/api/tasks/{tid}/{action}")
async def task_action(tid: str, action: str, body: dict = None, user=Depends(current_user)):
    w = W()
    t = w.d["tasks"][tid]
    if user["role"] == "R5" and t.get("team_id") != user.get("team_id"):
        raise HTTPException(403, "Not your task")
    if action not in ("accept", "arrive", "done", "reject"):
        raise HTTPException(400, action)
    body = body or {}
    if body.get("lon") is not None and user["role"] == "R5":
        tm = w.d["teams"].get(user["team_id"])
        if tm:
            tm["x"], tm["y"] = to_xy(body["lon"], body["lat"])
            w.save("teams", tm)
    return ops.task_action(w, tid, action, user, photo=body.get("photo"), note=body.get("note"),
                           pos=[body.get("lon"), body.get("lat")] if body.get("lon") is not None else None)


@router.post("/api/upload")
async def upload(file: UploadFile = File(...), user=Depends(current_user)):
    ext = os.path.splitext(file.filename or "")[1].lower()[:6] or ".jpg"
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg"):
        raise HTTPException(400, "image only")
    name = f"{uuid.uuid4().hex}{ext}"
    data = await file.read()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "max 8 MB")
    with open(os.path.join(UPLOAD_DIR, name), "wb") as f:
        f.write(data)
    return {"url": f"/api/uploads/{name}"}


@router.get("/api/uploads/{name}")
async def get_upload(name: str):
    p = os.path.join(UPLOAD_DIR, os.path.basename(name))
    if not os.path.exists(p):
        raise HTTPException(404, "not found")
    return FileResponse(p)


@router.get("/api/field/teams")
async def field_teams():
    return [{"id": t["id"], "name": t["name"], "type": t["type"], "dept": t["dept"], "aoi": t.get("aoi")} for t in W().d["teams"].values()]


@router.post("/api/field/login")
async def field_login(body: dict):
    w = W()
    t = w.d["teams"].get(body.get("team_id", ""))
    if not t:
        raise HTTPException(404, "Unknown team")
    code = auth.new_otp("team:" + t["id"])
    w.outbox("SMS", t["phone"], f"Pushkaralu DT field OTP: {code}")
    return {"otp_sent_to": t["phone"][:6] + "****" + t["phone"][-2:], "sim_otp": code}


@router.post("/api/field/verify")
async def field_verify(body: dict):
    w = W()
    t = w.d["teams"].get(body.get("team_id", ""))
    if not t or not auth.check_otp("team:" + t["id"], body.get("otp", "")):
        raise HTTPException(401, "Invalid OTP")
    if not body.get("consent"):
        raise HTTPException(400, "Location consent for duty hours is required")
    t["manual"] = True
    t["consent"] = w.iso()
    w.save("teams", t)
    db.write_audit(w.tsec, t["id"], "R5", "field.login", "team", t["id"], None, {"consent": True})
    return {"token": auth.sign({"id": t["id"], "name": t["name"], "role": "R5", "dept": t["dept"], "team_id": t["id"]}),
            "team": {k: t[k] for k in ("id", "name", "type", "dept")}}


@router.post("/api/field/position")
async def field_position(body: dict, user=Depends(require("R5"))):
    w = W()
    t = w.d["teams"][user["team_id"]]
    t["x"], t["y"] = to_xy(body["lon"], body["lat"])
    w.save("teams", t)
    return {"ok": True}


@router.post("/api/field/logout")
async def field_logout(user=Depends(require("R5"))):
    w = W()
    t = w.d["teams"][user["team_id"]]
    t["manual"] = False
    w.save("teams", t)
    return {"ok": True}


@router.get("/api/teams")
async def teams(user=Depends(current_user)):
    w = W()
    out = []
    for t in list(w.d["teams"].values()) + list(w.d["vehicles"].values()):
        lon, lat = to_ll(t["x"], t["y"])
        out.append({k: t.get(k) for k in ("id", "name", "type", "dept", "status", "manual", "task_id")} | {"lon": lon, "lat": lat})
    return out


# ------------------------------------------------------------------------------------- missing persons (UC-07)
@router.get("/api/missing")
async def mp_list(user=Depends(require("R1", "R2", "R3", "R6", "R5"))):
    return [missing.public(c, user["role"]) for c in sorted(W().d["cases"].values(), key=lambda c: c["id"], reverse=True)]


@router.post("/api/missing")
async def mp_create(body: dict, user=Depends(require("R6", "R2"))):
    return missing.public(missing.create(W(), body, user), user["role"])


@router.get("/api/missing/{cid}")
async def mp_get(cid: str, user=Depends(require("R1", "R2", "R3", "R6", "R5"))):
    return missing.public(W().d["cases"][cid], user["role"])


@router.post("/api/missing/{cid}/search")
async def mp_search(cid: str, user=Depends(require("R6", "R2"))):
    return missing.public(missing.search(W(), cid, user), user["role"])


@router.post("/api/missing/{cid}/review")
async def mp_review(cid: str, body: dict, user=Depends(require("R6", "R2"))):
    return missing.public(missing.review(W(), cid, body["match_id"], body["decision"], user), user["role"])


@router.post("/api/missing/{cid}/widen")
async def mp_widen(cid: str, user=Depends(require("R6", "R2"))):
    return missing.public(missing.widen(W(), cid, user), user["role"])


@router.post("/api/missing/{cid}/alert_team")
async def mp_alert(cid: str, body: dict = None, user=Depends(require("R6", "R2"))):
    return missing.alert_team(W(), cid, user, (body or {}).get("team_id"))


@router.post("/api/missing/{cid}/status")
async def mp_status(cid: str, body: dict, user=Depends(require("R6", "R2", "R5"))):
    return missing.public(missing.set_status(W(), cid, body["status"], user, body.get("desk")), user["role"])


@router.get("/api/missing/{cid}/photo")
async def mp_photo(cid: str, user=Depends(require("R2", "R6"))):
    c = W().d["cases"][cid]
    if not c.get("photo"):
        raise HTTPException(404, "No photo (deleted or not provided)")
    return {"url": c["photo"]}


# ------------------------------------------------------------------------------------- Kovvur (UC-09)
@router.get("/api/kovvur")
async def kovvur(user=Depends(current_user)):
    w = W()
    segs = []
    for q in sorted(w.d["queue_segments"].values(), key=lambda q: q["order"]):
        s = w.queue_state.get(q["id"], {})
        segs.append({**{k: q[k] for k in ("id", "name", "order", "capacity", "geometry")}, **s})
    total = int(w.queue_total)
    mu = next(iter(w.queue_state.values()), {}).get("exit_rate", 42)
    slots = sorted(w.d["darshan_slots"].values(), key=lambda s: s["hour"])
    open_q = [a for a in w.d["alerts"].values() if a.get("rule_id") in ("Q-01", "Q-02") and a["status"] in ops.OPEN_STATES]
    zones = {z: {"density": round(w.zone_state[z]["smoothed"], 2), "cls": w.zone_state[z]["cls"], "count": w.zone_state[z]["count"]}
             for z in w.d["zones"] if w.d["zones"][z]["aoi"] == "AOI-2"}
    return {"segments": segs, "queue_total": total, "exit_rate_pm": mu, "avg_wait_min": round(total / max(mu, 1), 1),
            "corridors": [c for c in w.d["corridors"].values() if c["aoi"] == "AOI-2"], "slots": slots, "overflow_alerts": [ops.summary(a) for a in open_q],
            "holding_open": "H-K1" in w.scn["holding_open"], "zones": zones, "stale": w.feeds["QUEUE"]["status"] == "Stale",
            "metrics": getattr(w, "queue_metrics", {}), "entry_gate": w.d["gates"].get("G-T2", {}).get("status"),
            "holding_geometry": w.d["zones"]["H-K1"]["geometry"] if "H-K1" in w.d["zones"] else None,
            "entry_geometry": w.d["gates"]["G-T2"]["geometry"] if "G-T2" in w.d["gates"] else None,
            "note": "Interior / sanctum capture excluded unless the Temple Trust permits it; queue lanes inside the premises are schematic."}


@router.post("/api/corridors/{cid}")
async def corridor_status(cid: str, body: dict, user=Depends(require("R2", "R3"))):
    w = W()
    c = w.d["corridors"][cid]
    before = c["status"]
    c["status"] = body["status"]
    line = from_gj(c["geometry"]).buffer(6)
    for eid, ln in w.edge_line.items():
        if ln.within(line.buffer(2)):
            if c["status"] == "Blocked":
                w.closures[eid] = f"corridor {cid} blocked"
            elif w.closures.get(eid, "").startswith(f"corridor {cid}"):
                w.closures.pop(eid)
    w.save("corridors", c)
    ops.audit(w, user, "corridor.status", "corridor", cid, before, c["status"])
    w.log("corridor", cid, f"{c['name']} {before} → {c['status']}")
    return c


# ------------------------------------------------------------------------------------- calendar & processions (UC-10)
@router.get("/api/calendar")
async def calendar(user=Depends(current_user)):
    w = W()
    evs = sorted(w.d["calendar"].values(), key=lambda e: e["start"])
    out = []
    for e in evs:
        d = dict(e)
        d["planned_actions"] = scheduler.planned_actions(w, e)
        from datetime import datetime, timedelta
        d["trigger_at"] = (datetime.fromisoformat(e["start"]) - timedelta(hours=e.get("t_minus_hours", 3))).isoformat()
        out.append(d)
    return {"events": out, "processions": list(w.processions.values()), "closures": len(w.closures), "sim_time": w.iso()}


@router.post("/api/calendar")
async def cal_create(body: dict, user=Depends(require("R3", "R1"))):
    w = W()
    cid = w.next_id("CAL", 2)
    ev = {"id": cid, "name": body["name"], "aoi": body.get("aoi", "AOI-1"), "start": body["start"], "impact": body.get("impact", "Medium"),
          "route_id": body.get("route_id"), "t_minus_hours": float(body.get("t_minus_hours", 3)), "status": "Scheduled",
          "actions": {"close_route": bool(body.get("route_id")), "notify": body.get("notify", ["Zone in-charge AOI-1"]), "vms_template": "MT-CLOSURE" if body.get("route_id") else None},
          "procession_start_offsets_min": body.get("procession_start_offsets_min", [-60, -45, -30] if body.get("route_id") else []), "confirmations": []}
    w.save("calendar", ev)
    ops.audit(w, user, "calendar.create", "calendar", cid, None, ev)
    return ev


@router.post("/api/calendar/{cid}/test")
async def cal_test(cid: str, user=Depends(require("R3", "R1", "R2"))):
    w = W()
    return scheduler.trigger(w, w.d["calendar"][cid], user, test=True)


@router.post("/api/calendar/{cid}/trigger")
async def cal_trigger(cid: str, user=Depends(require("R3", "R1"))):
    w = W()
    ev = w.d["calendar"][cid]
    if ev["status"] != "Scheduled":
        raise HTTPException(400, f"Event is {ev['status']}")
    return scheduler.trigger(w, ev, user)


@router.post("/api/calendar/{cid}/confirm")
async def cal_confirm(cid: str, user=Depends(require("R3", "R1", "R2", "R4"))):
    w = W()
    ev = w.d["calendar"][cid]
    ev.setdefault("confirmations", []).append({"user": user["id"], "time": w.iso()})
    w.save("calendar", ev)
    ops.audit(w, user, "calendar.confirm", "calendar", cid)
    return ev


@router.post("/api/calendar/{cid}/release")
async def cal_release(cid: str, user=Depends(require("R3", "R1"))):
    w = W()
    return scheduler.release(w, w.d["calendar"][cid], user)


# ------------------------------------------------------------------------------------- risk (UC-11)
@router.get("/api/risk")
async def risk_all(user=Depends(current_user)):
    w = W()
    zones = []
    for zid, z in w.d["zones"].items():
        st = w.zone_state[zid]
        acts = [a for a in w.d["alerts"].values() if a.get("zone_id") == zid and a["status"] in ops.OPEN_STATES]
        tsk = [t for t in w.d["tasks"].values() if t.get("zone_id") == zid and t["status"] != "Done"]
        zones.append({"zone_id": zid, "name": z["name"], "aoi": z["aoi"], "score": st.get("risk", 0), "color": st.get("risk_color", "Green"),
                      "low_confidence": st.get("low_conf", False), "coverage": st.get("coverage"),
                      "density": round(st["smoothed"], 2), "cls": st["cls"], "trend10": round(st["trend10"], 0), "open_alerts": len(acts),
                      "open_tasks": len(tsk), "owner_dept": z["owner_dept"]})
    zones.sort(key=lambda r: -r["score"])
    open_alerts = [a for a in w.d["alerts"].values() if a["status"] in ops.OPEN_STATES]
    tot_people = sum(w.zone_state[z]["count"] for z in w.d["zones"])
    return {"zones": zones, "kpi": {"people_in_aoi": tot_people, "red_zones": sum(1 for z in zones if z["color"] == "Red"),
                                    "amber_zones": sum(1 for z in zones if z["color"] == "Amber"),
                                    "orange_zones": sum(1 for z in zones if z["color"] == "Orange"), "open_alerts": len(open_alerts),
                                    "critical_alerts": sum(1 for a in open_alerts if a["severity"] == "Critical"),
                                    "teams_busy": sum(1 for t in w.d["teams"].values() if t["status"] == "busy"),
                                    "teams_total": len(w.d["teams"]), "river_level": w.river_level, "weather": w.weather,
                                    "integration_health": round(100 * sum(w.integration_samples) / max(len(w.integration_samples), 1), 1)},
            "weights": w.settings["risk_weights"], "bands": w.settings["risk_bands"]}


@router.get("/api/risk/{zid}")
async def risk_zone(zid: str, user=Depends(current_user)):
    w = W()
    ex = risk.explain(w, zid)
    from .. import db as _db
    rows = _db.query_density(w.tsec - 3600, w.tsec, zid)
    ex["trend"] = [[r["tsec"], r["risk"], r["density"]] for r in rows[::4]]
    ex["actions"] = [ops.summary(a) for a in w.d["alerts"].values() if a.get("zone_id") == zid and a["status"] in ops.OPEN_STATES]
    ex["tasks"] = [t for t in w.d["tasks"].values() if t.get("zone_id") == zid and t["status"] != "Done"]
    ex["name"] = w.d["zones"][zid]["name"]
    return ex


@router.get("/api/ghat-watch")
async def ghat_watch_list(user=Depends(current_user)):
    w = W()
    return [{"id": z, "name": d["name"], "aoi": d.get("aoi"), "type": d["type"]} for z, d in w.d["zones"].items() if d["type"] != "holding"]


@router.get("/api/ghat-watch/{zid}")
async def ghat_watch(zid: str, past: int = 60, ahead: int = 30, user=Depends(current_user)):
    """One ghat / zone: density, people and capacity used over the last `past` minutes (cameras) and the next `ahead`
    minutes (forecast p10 / p50 / p90 and the 'simulated from now' run)."""
    import numpy as np
    from ..services import capacity as cap_svc
    w = W()
    if zid not in w.d["zones"]:
        raise HTTPException(404, "Unknown zone")
    past, ahead = max(10, min(past, 360)), max(10, min(ahead, 120))
    z, st = w.d["zones"][zid], w.zone_state[zid]
    b = w.bands(zid)
    area = max((z.get("net_area_m2") or 0) + (z.get("step_area_m2") or 0), 1.0)
    try:
        cap = cap_svc.zone_capacity(w, zid)["capacity"]
    except Exception:
        cap = None
    cap = cap or int(area * b["high"])
    pct = lambda n: round(100 * n / cap, 1) if cap else None
    rows = sorted({r["tsec"]: r for r in db.query_density(w.tsec - past * 60, w.tsec, zid)}.values(), key=lambda r: r["tsec"])
    hist = [{"min": round((r["tsec"] - w.tsec) / 60, 1), "time": w.tsec_to_iso(r["tsec"]), "density": round(r["density"], 2),
             "people": int(r["count"] or 0), "pct": pct(r["count"] or 0), "cls": r["cls"]} for r in rows if r["tsec"] < w.tsec]
    if len(hist) > 120:
        k = len(hist) / 120
        hist = [hist[int(i * k)] for i in range(120)]
    rho = float(st["smoothed"])
    people_now = int(st["count"])
    fc = st.get("forecast") or {}
    hz = fc.get("horizons") or {}
    xs = [0] + sorted(hz)
    q = {k: [rho] + [hz[h][k] for h in sorted(hz)] for k in ("p10", "p50", "p90")} if hz else None
    sp = [((t - w.tsec) / 60, v) for t, v in ((st.get("outlook") or {}).get("points") or [])]
    sp = [(0.0, rho)] + [x for x in sp if x[0] > 0]
    ahead_rows = []
    for m in range(0, ahead + 1, 5):
        r = {"min": m, "time": w.tsec_to_iso(w.tsec + m * 60)}
        if q:
            for k in ("p10", "p50", "p90"):
                r[k] = round(float(np.interp(m, xs, q[k])), 2)
        else:
            r.update(p10=rho, p50=rho, p90=rho)
        if len(sp) > 1 and m <= sp[-1][0]:
            r["sim"] = round(float(np.interp(m, [x[0] for x in sp], [x[1] for x in sp])), 2)
        r["people"] = int(r["p50"] * area)
        r["pct"] = pct(r["people"])
        r["cls"] = w.classify(zid, r["p50"])
        ahead_rows.append(r)
    end = ahead_rows[-1]
    peak = max(ahead_rows, key=lambda r: r["p90"])
    first = lambda th: next((r["min"] for r in ahead_rows if r["p50"] >= th), None) if rho < th else 0
    prev = [h for h in hist if h["min"] <= -past + 5] or hist[:1]
    from ..services.va_analytics import system_of
    cams = []
    for cid, cam in w.d["cameras"].items():
        if cam.get("zone_id") != zid or cam.get("planned"):
            continue
        cs = w.cam_state.get(cid) or {}
        fresh = cs.get("last") is not None and w.tsec - cs["last"] <= 60
        lon, lat = w.camera_ll(cid)
        cams.append({"id": cid, "name": cam.get("name") or cid, "lon": lon, "lat": lat, "live": fresh,
                     "count": int(cs.get("count") or 0) if fresh else None,
                     "density": round(float(cs.get("density") or 0), 2) if fresh else None,
                     "system": system_of(cs.get("source")) if fresh else None})
    return {"zone_id": zid, "name": z["name"], "type": z["type"], "aoi": z.get("aoi"), "now": w.iso(),
            "bands": b, "area_m2": round(area), "capacity": cap,
            "current": {"density": round(rho, 2), "people": people_now, "pct": pct(people_now), "cls": w.classify(zid, rho),
                        "coverage": st.get("coverage"), "low_confidence": st.get("low_conf", False)},
            "past": hist, "ahead": ahead_rows, "past_min": past, "ahead_min": ahead,
            "change_past": {"density": round(rho - prev[0]["density"], 2), "people": people_now - prev[0]["people"]} if prev else None,
            "end": end, "peak": {"min": peak["min"], "density": peak["p90"], "pct": pct(int(peak["p90"] * area))},
            "time_to_high_min": first(b["high"]), "time_to_critical_min": first(b["critical"]),
            "engine": fc.get("engine"), "confidence": fc.get("confidence"), "safe_pct": 100, "cameras": cams}


@router.post("/api/risk/{zid}/assign")
async def risk_assign(zid: str, user=Depends(require("R1", "R3", "R2"))):
    w = W()
    ex = risk.explain(w, zid)
    z = w.d["zones"][zid]
    x, y = w.zone_center(zid)
    team_type = {"Police": "Police", "Health": "Medical", "Traffic": "Traffic", "Municipal": "Municipal"}.get(z["owner_dept"], "Volunteer")
    if ex["top_factor"] == "traffic":
        team_type, dept = "Traffic", "Traffic"
    else:
        dept = z["owner_dept"]
    t = ops.create_task(w, None, f"Risk action ({ex['top_factor']}): {ex['suggested_action']} – {z['name']}", dept, team_type, (x, y),
                        extra={"zone_id": zid, "source": "risk dashboard", "severity": "High" if ex["color"] == "Red" else "Medium",
                               "photo_required": False})
    try:
        t = ops.assign_task(w, t["id"], None, user)
    except ValueError:
        pass
    ops.audit(w, user, "risk.assign", "zone", zid, None, t["id"])
    return t


# ------------------------------------------------------------------------------------- traffic (UC-13)
@router.get("/api/traffic")
async def traffic_state(user=Depends(current_user)):
    return traffic.state(W())


@router.get("/api/traffic/suggest")
async def traffic_suggest(origin: str = "VMS-02", dest: str = "Z-PE", user=Depends(current_user)):
    return traffic.suggest(W(), origin, dest)


@router.post("/api/traffic/send")
async def traffic_send(body: dict, user=Depends(require("R2", "R4", "R3"))):
    return traffic.send_diversion(W(), body.get("origin", "VMS-02"), body.get("dest", "Z-PE"), user)


# ------------------------------------------------------------------------------------- routing (P-08)
@router.post("/api/route")
async def route(body: dict, user=Depends(current_user)):
    w = W()
    a = to_xy(*body["from"])
    b = to_xy(*body["to"])
    r = routing.route(w, a, b, body.get("mode", "walk"), avoid_zones=body.get("avoid_zones", []), responder=body.get("responder", False))
    if not r:
        raise HTTPException(404, "No route")
    r.pop("geom")
    return r


@router.post("/api/route/nearest")
async def nearest(body: dict, user=Depends(current_user)):
    w = W()
    x, y = to_xy(*body["at"])
    out = routing.nearest_resources(w, (x, y), body.get("kind", "Medical"), limit=int(body.get("limit", 5)), only_available=body.get("only_available", True))
    for r in out:
        r["lon"], r["lat"] = to_ll(r.pop("x"), r.pop("y"))
    return out


@router.post("/api/route/isochrone")
async def isochrone(body: dict, user=Depends(current_user)):
    w = W()
    x, y = to_xy(*body["at"])
    res = []
    for m in body.get("minutes", [3, 5, 10]):
        poly, _ = routing.isochrone(w, (x, y), float(m), body.get("mode", "walk"))
        res.append({"minutes": m, "geometry": gj(poly), "area_m2": round(poly.area, 0)})
    return res


# ------------------------------------------------------------------------------------- forecast (P-07)
@router.get("/api/forecast")
async def forecast_all(user=Depends(current_user)):
    w = W()
    return {zid: st.get("forecast") for zid, st in w.zone_state.items() if st.get("forecast")}


@router.get("/api/forecast/{zid}")
async def forecast_zone(zid: str, user=Depends(current_user)):
    w = W()
    fc = engine.forecaster.predict_zone(w, zid)
    fc["history"] = [[t, v] for t, v in list(w.zone_state[zid]["hist"])[-240:]]
    fc["bands"] = w.bands(zid)
    return fc


# ------------------------------------------------------------------------------------- assistant
@router.post("/api/assistant/ask")
async def ask(body: dict, user=Depends(require("R1", "R2", "R3", "R6"))):
    return assistant.ask(W(), body.get("question", ""), user, body.get("context") or {})


@router.get("/api/assistant/scenes")
async def scenes(limit: int = 40, user=Depends(require("R1", "R2", "R3", "R6"))):
    return list(W().scene_index)[-limit:][::-1]
