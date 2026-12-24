"""Video analytics: live RTSP cameras on the local model, the Pro model (Metafusion) link, and the overview of
every analytic by source (local model / Pro model / SIM)."""
from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import security
from ..db import get_db
from ..ops import live_va
from ..services import promodel as pm
from .ops import W

router = APIRouter(tags=["video analytics"])


def _base(request: Request) -> str:
    return str(request.base_url).rstrip("/")


# ------------------------------------------------------------------ overview
@router.get("/api/va/overview")
def overview():
    return {"catalogue": live_va.catalogue(pm.seen_by_analytic()), "live": live_va.status(), "pro": pm.status()}


@router.get("/api/va/{site_id}/events")
def events(site_id: int, db: Session = Depends(get_db)):
    return {"events": list(W(site_id, db).va_events)[::-1]}


# ------------------------------------------------------------------ live RTSP cameras (local model)
@router.get("/api/va/live")
def live():
    return live_va.status()


class LiveIn(BaseModel):
    name: str
    url: str
    camera_id: str | None = None
    lon: float | None = None
    lat: float | None = None
    area_m2: float | None = None
    pedestrian_only: bool = False
    interval_s: float = 2.0


@router.post("/api/va/live", status_code=201)
def add_live(body: LiveIn, _=Depends(security.require_admin)):
    try:
        return live_va.add_camera(body.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/api/va/live/{key}/config")
def live_config(key: str, _=Depends(security.require_admin)):
    """The camera's full settings, stream address with its password included (administrators only)."""
    try:
        return live_va.camera(key)
    except KeyError as exc:
        raise HTTPException(404, "camera not found") from exc


class LiveEdit(BaseModel):
    name: str | None = None
    url: str | None = None
    camera_id: str | None = None
    lon: float | None = None
    lat: float | None = None
    area_m2: float | None = None
    pedestrian_only: bool | None = None
    interval_s: float | None = None
    loiter_s: float | None = None
    enabled: bool | None = None


@router.put("/api/va/live/{key}")
def edit_live(key: str, body: LiveEdit, _=Depends(security.require_admin)):
    try:
        return live_va.update_camera(key, body.model_dump(exclude_unset=True))
    except KeyError as exc:
        raise HTTPException(404, "camera not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/api/va/live/{key}")
def del_live(key: str, _=Depends(security.require_admin)):
    try:
        return {"result": live_va.remove_camera(key)}
    except KeyError as exc:
        raise HTTPException(404, "nothing to remove: this camera comes from the data-folder file and has no portal changes") from exc


@router.post("/api/va/live/restart")
def restart_live(_=Depends(security.require_admin)):
    live_va.restart()
    return live_va.status()


@router.get("/api/va/live/{key}/frame.jpg")
def frame(key: str):
    j = live_va.jpeg(key)
    if j is None:
        raise HTTPException(404, "no picture yet")
    return Response(j, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/api/va/live/{key}/mjpeg")
async def mjpeg(key: str):
    async def gen():
        last = None
        t_end = time.time() + 600
        while time.time() < t_end:
            j = live_va.jpeg(key)
            if j is not None and j is not last:
                last = j
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + j + b"\r\n"
            await asyncio.sleep(0.5)

    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame")


# ------------------------------------------------------------------ Pro model (Metafusion)
@router.get("/api/promodel/config")
def pm_config(request: Request, _=Depends(security.require_admin)):
    return pm.public_cfg(_base(request))


@router.put("/api/promodel/config")
def pm_set(body: dict, request: Request, _=Depends(security.require_admin)):
    try:
        pm.set_cfg(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return pm.public_cfg(_base(request))


@router.get("/api/promodel/webhook-key")
def pm_key(_=Depends(security.require_admin)):
    return {"webhook_key": pm.webhook_key()}


@router.get("/api/promodel/status")
def pm_status():
    return pm.status()


@router.post("/api/promodel/test")
def pm_test(_=Depends(security.require_admin)):
    return pm.test()


@router.post("/api/promodel/cameras/sync")
def pm_sync(site_id: int, db: Session = Depends(get_db), _=Depends(security.require_admin)):
    try:
        return pm.sync_cameras(W(site_id, db))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Camera API: {str(exc)[:200]}") from exc


class LinkIn(BaseModel):
    twin_camera: str | None = None


@router.put("/api/promodel/cameras/{mf_id}")
def pm_link(mf_id: str, body: LinkIn, _=Depends(security.require_admin)):
    return pm.set_link(mf_id, body.twin_camera)


@router.get("/api/promodel/register/preview")
def pm_preview(request: Request, _=Depends(security.require_admin)):
    return pm.registration(mask=True, request_base=_base(request))


@router.post("/api/promodel/register")
def pm_register(request: Request, _=Depends(security.require_admin)):
    try:
        return pm.register(_base(request))
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/api/promodel/alerts")
def pm_alerts(limit: int = 200):
    return {"alerts": pm.alerts(min(limit, 1000))}


@router.post("/api/promodel/alerts")
async def pm_webhook(request: Request):
    ip = security.client_ip(request)
    ok, why = pm.allowed(ip, request.headers.get("authorization"))
    if not ok:
        raise HTTPException(401, why)
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(400, "body is not JSON") from exc
    items = body if isinstance(body, list) else [body]
    res = [pm.receive(m, ip) for m in items]
    return res[0] if len(res) == 1 else {"results": res}


class TokenIn(BaseModel):
    username: str
    password: str


@router.post("/api/promodel/token")
def pm_token(body: TokenIn):
    tok = pm.issue_token(body.username, body.password)
    if tok is None:
        raise HTTPException(401, "wrong service account")
    return {"token": tok, "expires_in": 86400}


@router.post("/api/promodel/test-alert")
def pm_test_alert(site_id: int, task: str = "659baefa98110e3a0071bda6", db: Session = Depends(get_db), _=Depends(security.require_admin)):
    return pm.sample_alert(W(site_id, db), task)


@router.get("/api/promodel/docs")
def pm_docs():
    return pm.docs()


@router.post("/api/promodel/docs", status_code=201)
def pm_add_doc(file: UploadFile = File(...), _=Depends(security.require_admin)):
    return pm.add_doc(file.filename or "document", file.file)


@router.get("/api/promodel/docs/{name}")
def pm_doc(name: str):
    try:
        p = pm.doc_path(name)
    except KeyError as exc:
        raise HTTPException(404, "document not found") from exc
    return FileResponse(p, filename=p.name)


@router.delete("/api/promodel/docs/{name}", status_code=204)
def pm_del_doc(name: str, _=Depends(security.require_admin)):
    try:
        pm.doc_path(name).unlink()
    except KeyError as exc:
        raise HTTPException(404, "document not found") from exc
