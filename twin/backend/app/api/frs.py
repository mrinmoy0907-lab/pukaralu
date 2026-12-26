"""Pro model face recognition (FRS): person records, watchlists, person-alert search, webhook and evidence.
Biometric data – role-restricted (frs.VIEW / frs.MANAGE) and every access audited."""
import json
import random
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from ..auth import require
from ..engine.loop import engine
from ..services import frs
from ..services import metafusion as mf
from .metafusion import check_webhook

router = APIRouter()
VIEW = require(*frs.VIEW)
MANAGE = require(*frs.MANAGE)


def W():
    return engine.world


def _err(e):
    if isinstance(e, KeyError):
        return HTTPException(404, str(e).strip("'\""))
    if isinstance(e, (ValueError, PermissionError)):
        return HTTPException(400, str(e))
    return HTTPException(502, str(e))


# ------------------------------------------------------------------------------------------------ webhook (Pro model → portal)
@router.post(frs.FRS_WEBHOOK)
async def frs_webhook(request: Request, person: str = None):
    """Watchlist hits pushed by the Pro model (pushUrl given when the watchlist was created). Always 200 on good sign-in."""
    ip = check_webhook(request)
    body = await request.body()
    if len(body) > 512 * 1024:
        raise HTTPException(413, "Payload too large")
    try:
        js = json.loads(body or b"null")
    except ValueError:
        return {"accepted": 0, "rejected": 1, "results": [{"ok": False, "error": "not JSON"}]}
    out = []
    for m in (js if isinstance(js, list) else [js])[:500]:
        if not isinstance(m, dict):
            out.append({"ok": False, "error": "not an object"})
            continue
        pr = None if mf.validate(m) else frs.on_alert(W(), m, person_hint=person)   # person first: it knows whose watchlist
        r = mf.receive(W(), m, ip)                     # same raw store, de-duplication and twin feed as every Pro model alert
        out.append(dict(r, person=pr) if pr else r)
    return {"accepted": sum(1 for r in out if r.get("ok")), "rejected": sum(1 for r in out if not r.get("ok")), "results": out}


# ------------------------------------------------------------------------------------------------ dashboard
@router.get("/api/frs/status")
async def frs_status(user=Depends(VIEW)):
    return frs.monitoring()


@router.get("/api/frs/persons")
async def frs_persons(user=Depends(VIEW)):
    frs._audit(user, "person_list", "*")
    return frs.persons()


@router.post("/api/frs/persons")
async def frs_create(name: str = Form(...), category: str = Form("Missing person"), reference: str = Form(""), notes: str = Form(""),
                     file: UploadFile = File(...), user=Depends(MANAGE)):
    try:
        return frs.create_person(name, category, reference, notes, await file.read(), user)
    except Exception as e:
        raise _err(e)


@router.get("/api/frs/persons/{pid}")
async def frs_person(pid: str, user=Depends(VIEW)):
    p = frs.person(pid)
    if not p:
        raise HTTPException(404, "No such person")
    frs._audit(user, "person_view", pid)
    return dict(p, events=frs.events(pid=pid, limit=300))


@router.post("/api/frs/persons/{pid}")
async def frs_update(pid: str, name: str = Form(None), category: str = Form(None), reference: str = Form(None), notes: str = Form(None),
                     status: str = Form(None), file: UploadFile = File(None), user=Depends(MANAGE)):
    try:
        return frs.update_person(pid, user, person_name=name, category=category, reference=reference, notes=notes,
                                 registration_status=status, face_bytes=(await file.read()) if file else None)
    except Exception as e:
        raise _err(e)


@router.delete("/api/frs/persons/{pid}")
async def frs_delete(pid: str, user=Depends(require("R8"))):
    try:
        return frs.delete_person(pid, user)
    except Exception as e:
        raise _err(e)


@router.get("/api/frs/persons/{pid}/face.jpg")
async def frs_face(pid: str, user=Depends(VIEW)):
    data = frs.face(pid)
    if not data:
        raise HTTPException(404, "No photo")
    frs._audit(user, "face_view", pid)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


class WatchIn(BaseModel):
    cameras: list = []
    start: str = None
    end: str = None
    confidence: float = None


@router.post("/api/frs/persons/{pid}/watch/preview")
async def frs_watch_preview(pid: str, body: WatchIn, user=Depends(MANAGE)):
    if not frs.person(pid):
        raise HTTPException(404, "No such person")
    return {"mode": frs.mode(), "request": frs.watch_body(pid, body.cameras, body.start, body.end, body.confidence, mask=True)}


@router.post("/api/frs/persons/{pid}/watch")
async def frs_watch(pid: str, body: WatchIn, user=Depends(MANAGE)):
    try:
        return frs.start_watch(pid, user, body.cameras, body.start, body.end, body.confidence)
    except Exception as e:
        raise _err(e)


@router.delete("/api/frs/watchlists/{wid}")
async def frs_unwatch(wid: str, user=Depends(MANAGE)):
    try:
        return frs.stop_watch(wid, user)
    except Exception as e:
        raise _err(e)


@router.post("/api/frs/persons/{pid}/search")
async def frs_search(pid: str, body: WatchIn, user=Depends(MANAGE)):
    try:
        return frs.search(W(), pid, user, body.start, body.end, body.cameras, body.confidence)
    except Exception as e:
        raise _err(e)


@router.get("/api/frs/events")
async def frs_events(person: str = None, unmatched: bool = False, status: str = None, limit: int = 300, user=Depends(VIEW)):
    return frs.events(pid=person, limit=min(limit, 1000), status=status, unmatched=unmatched)


@router.get("/api/frs/events/{aid}")
async def frs_event(aid: str, user=Depends(VIEW)):
    r = frs.event(aid)
    if not r:
        raise HTTPException(404, "No such detection")
    frs._audit(user, "detection_view", r["person_id"] or aid, {"alert_id": aid})
    return r


class ActIn(BaseModel):
    action: str
    note: str = None
    person_id: str = None


@router.post("/api/frs/events/{aid}/action")
async def frs_act(aid: str, body: ActIn, user=Depends(VIEW)):
    try:
        return frs.act(aid, body.action, user, body.note, body.person_id)
    except Exception as e:
        raise _err(e)


@router.get("/api/frs/events/{aid}/evidence/{kind}")
async def frs_evidence(aid: str, kind: str, user=Depends(VIEW)):
    try:
        data, ct = frs.evidence(aid, kind)
    except KeyError:
        raise HTTPException(404, "No such evidence")
    except PermissionError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(502, "The Pro model did not return the evidence")
    frs._audit(user, "evidence_view", aid, {"kind": kind})
    return Response(data, media_type=ct, headers={"Cache-Control": "private, no-store"})


class SimIn(BaseModel):
    person_id: str = None
    camera_id: str = None


@router.post("/api/frs/simulate")
async def frs_simulate(body: SimIn, user=Depends(require("R8", "R2"))):
    """Training / demo: a sample watchlist hit through the same webhook processor (not available in live mode)."""
    if frs.mode() == "live":
        raise HTTPException(409, "Not available while the Pro model connection is live")
    w = W()
    p = frs.person(body.person_id) if body.person_id else None
    cams = list((getattr(w, "mf_links", None) or {}).items()) or [(k, None) for k in mf.mf_cameras()]
    if body.camera_id:
        cams = [c for c in cams if c[0] == body.camera_id] or cams
    if not cams:
        raise HTTPException(400, "No Pro model camera is known yet – sync the cameras first")
    mid, _ = random.choice(cams)
    c = dict(mf.mf_cameras().get(mid) or {})
    if c.get("lat") is None and not mf.twin_camera_for(w, mid):            # training only: put it at a twin camera
        tc = [k for k, v in w.d["cameras"].items() if v.get("zone_id")]
        if tc:
            lon, lat = w.camera_ll(random.choice(tc))
            c.update(lat=lat, lon=lon, location=(c.get("location") or "simulated position (twin camera)"))
    x, y = round(random.uniform(0.3, 0.6), 3), round(random.uniform(0.15, 0.4), 3)
    m = {"alertId": "SIM-FR-" + uuid.uuid4().hex[:12], "eventType": "Facial Recognition", "priority": "P2",
         "eventScore": round(random.uniform(0.72, 0.93), 3), "timeStamp": mf._now_utc(), "cameraId": mid, "camName": c.get("label"),
         "objectType": "person", "objectLabel": p["person_name"] if p else "UnEnrolled",
         "objectCoords": [{"x": x, "y": y}, {"x": x + 0.08, "y": y}, {"x": x + 0.08, "y": y + 0.14}, {"x": x, "y": y + 0.14}],
         "objectAttributes": {"cosineSimilarity": round(random.uniform(0.6, 0.85), 3), "detectionConfidence": round(random.uniform(0.9, 0.99), 3)},
         "taskId": frs.FR_TASK, "taskLabel": "Facial Recognition", "lat": c.get("lat"), "lng": c.get("lon"), "location": c.get("location")}
    se = frs.sim_evidence(m["alertId"])                 # a real frame from a running local camera feed, when there is one
    if se:
        cid, coords, ev = se
        m.update(objectCoords=coords, imageUrl=ev["image"], frameUrl=ev["frame"])
        if cid in w.d["cameras"] and not mf.twin_camera_for(w, mid):
            lon, lat = w.camera_ll(cid)
            m.update(lat=lat, lng=lon, location=w.d["cameras"][cid].get("name") or cid)
    pr = frs.on_alert(w, m, person_hint=body.person_id, source="simulated")
    r = dict(mf.receive(w, m, "simulated"), person=pr)
    frs._audit(user, "detection_simulated", body.person_id or m["alertId"], {"alert_id": m["alertId"]})
    return r
