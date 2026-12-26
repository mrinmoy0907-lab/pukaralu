"""Metafusion ICCC endpoints: webhook + token for Metafusion, camera mapping / alerts / replay / registration for the portal.
Nothing here returns the Metafusion address, API key, webhook URL or service-account password."""
import json
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from ..auth import current_user, require, sign, verify
from ..engine.loop import engine
from ..services import metafusion as mf
from .core import INGEST_KEY

router = APIRouter()
ADMIN = ("R8", "R2")
TOKEN_TTL = 12 * 3600


def W():
    return engine.world


def _ip(request: Request):
    return (request.client.host if request.client else "") or ""


# ------------------------------------------------------------------------------------------------ for Metafusion
@router.post("/api/auth/token")
async def svc_token(request: Request):
    """Token endpoint for the Pro model webhook (option a). JSON {username, password} or an OAuth2 password-grant form."""
    ct = request.headers.get("content-type", "")
    if "json" in ct:
        b = await request.json()
    else:
        b = dict(await request.form())
    if not mf.ip_allowed(_ip(request)):
        raise HTTPException(403, "Not allowed from this address")
    u = mf.check_service_login(b.get("username"), b.get("password"))
    if not u:
        time.sleep(0.5)
        raise HTTPException(401, "Invalid username or password")
    tok = sign(u, ttl=TOKEN_TTL)
    return {"token": tok, "access_token": tok, "token_type": "bearer", "expires_in": TOKEN_TTL}


def check_webhook(request: Request):
    """Same sign-in for every Pro model push: integration on, address allowed, service token (or IP allow-list)."""
    c = mf.cfg()
    if c["enabled"] == "off":
        raise HTTPException(503, "Pro model integration is switched off")
    ip = _ip(request)
    if not mf.ip_allowed(ip):
        raise HTTPException(403, "Not allowed from this address")
    if c["auth_mode"] != "ip_allowlist" or not str(c["allowed_ips"]).strip():
        h = request.headers.get("authorization", "")
        tok = h[7:] if h.lower().startswith("bearer ") else ""
        data = verify(tok) if tok else None
        if not (data and data.get("role") in ("SVC-MF", "R8")) and request.headers.get("x-api-key") != INGEST_KEY:
            raise HTTPException(401, "Invalid or expired token")
    return ip


@router.post("/api/metafusion/alerts")
async def webhook(request: Request):
    """Metafusion alert webhook: one alert or a list. 401 on bad auth (Metafusion then refreshes its token),
    200 with per-alert results otherwise – bad alerts are stored as rejected, not bounced, so they do not loop."""
    ip = check_webhook(request)
    body = await request.body()
    if len(body) > 512 * 1024:
        raise HTTPException(413, "Payload too large")
    try:
        js = json.loads(body or b"null")
    except ValueError:
        mf.store_raw({"_unparsed": body[:2000].decode("utf-8", "replace")}, ip, "rejected", "not JSON", W().tsec)
        return {"accepted": 0, "rejected": 1, "results": [{"ok": False, "error": "not JSON"}]}
    msgs = js if isinstance(js, list) else [js]
    res = [mf.receive(W(), m, ip) for m in msgs[:500]]
    return {"accepted": sum(1 for r in res if r.get("ok")), "rejected": sum(1 for r in res if not r.get("ok")), "results": res}


# ------------------------------------------------------------------------------------------------ portal
@router.get("/api/metafusion/status")
async def mf_status(user=Depends(current_user)):
    return mf.status(W())


@router.get("/api/metafusion/cameras")
async def mf_cams(user=Depends(current_user)):
    rows, extra = mf.match()
    w = W()
    for r in rows:
        st = w.cam_state.get(r["twin_camera_id"]) or {}
        r.update(source=mf.source_of(w, r["twin_camera_id"]), count=int(st.get("count") or 0), density=round(float(st.get("density") or 0), 2),
                 sim_shadow=(st.get("sim_shadow") or {}).get("count"), zone=(w.d["zones"].get((w.d["cameras"].get(r["twin_camera_id"]) or {}).get("zone_id") or "") or {}).get("name"))
        r.pop("ip_col", None)
    return {"cameras": rows, "metafusion_only": extra}


@router.post("/api/metafusion/cameras/sync")
async def mf_sync(user=Depends(require(*ADMIN))):
    import asyncio
    await asyncio.to_thread(mf.sync_api, W())
    return mf.status(W())


@router.put("/api/metafusion/cameras/{excel_id}")
async def mf_link(excel_id: str, body: dict, user=Depends(require(*ADMIN))):
    """{mf_id} links (confirm / assign), {reject: true} rejects, {} clears the manual decision."""
    if body.get("mf_id") and body["mf_id"] not in mf.mf_cameras():
        raise HTTPException(400, "Unknown Pro model camera")
    mf.set_link(excel_id, body.get("mf_id"), reject=bool(body.get("reject")), user=user)
    mf.apply(W())
    from ..engine import ops
    ops.audit(W(), user, "metafusion.link", "camera", excel_id, None, {"mf_id": body.get("mf_id"), "reject": bool(body.get("reject"))})
    return await mf_cams(user)


@router.get("/api/metafusion/alerts")
async def mf_alerts(limit: int = 200, type: str = None, camera: str = None, user=Depends(current_user)):
    return mf.alerts(min(limit, 1000), type, camera)


@router.get("/api/metafusion/alerts/{alert_id}/raw")
async def mf_raw(alert_id: str, user=Depends(require(*ADMIN, "R1", "R3"))):
    r = mf.raw(alert_id)
    if not r:
        raise HTTPException(404, "Alert not found")
    p = r["payload"]
    if isinstance(p, dict) and p.get("taskId") == "659baefa98110e3a0071bda7":   # face recognition: never names
        p["objectLabel"] = "(hidden)"
    if isinstance(p, dict) and p.get("camUri"):
        p["camUri"] = mf._mask_uri(p["camUri"])
    r.pop("source_ip", None)
    return r


@router.get("/api/metafusion/correlations")
async def mf_corr(limit: int = 300, user=Depends(current_user)):
    return mf.correlations(min(limit, 2000))


@router.get("/api/metafusion/map")
async def mf_map(user=Depends(current_user)):
    return mf.map_data(W())


@router.get("/api/metafusion/procams")
async def mf_procams(user=Depends(current_user)):
    """Pro model cameras for the Video Feeds page: latest Pro count, recent alerts, matching local feed."""
    return mf.pro_cameras(W())


@router.get("/api/metafusion/procams/{mf_id}")
async def mf_procam(mf_id: str, user=Depends(current_user)):
    from ..services import videova
    r = mf.pro_camera(W(), mf_id)
    if not r:
        raise HTTPException(404, "No such Pro model camera")
    url = mf.pro_stream_url(mf_id)
    r["stream"] = videova.ext_status(mf_id, url) if r["local_camera_id"] is None else {"status": "live", "shared_with": r["local_camera_id"], "error": None}
    return r


@router.get("/api/metafusion/procams/{mf_id}/live.mjpg")
async def mf_procam_live(mf_id: str, request: Request, user=Depends(current_user)):
    """Live view of a Pro model camera through the portal (the camera address and password never reach the browser)."""
    import asyncio
    from fastapi.responses import StreamingResponse
    from ..services import videova
    r = mf.pro_camera(W(), mf_id)
    if not r:
        raise HTTPException(404, "No such Pro model camera")
    local, url = r["local_camera_id"], mf.pro_stream_url(mf_id)
    if not local and "://" not in url:
        raise HTTPException(404, "The Pro model gave no stream address for this camera")
    get = (lambda: videova.live(local)) if local else (lambda: videova.ext_live(mf_id, url))
    get()

    async def gen():
        last, idle = None, 0
        while not await request.is_disconnected():
            t, jpg = get()
            if jpg and t != last:
                last, idle = t, 0
                yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n"
            else:
                idle += 1
                if idle > 900:
                    break
            await asyncio.sleep(1 / max(videova.LIVE_FPS, 1))
    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame", headers={"Cache-Control": "no-store"})


@router.get("/api/metafusion/alerts/{alert_id}/evidence")
async def mf_evidence_info(alert_id: str, user=Depends(current_user)):
    """Plain-language alert card: facts, detection outline and which picture can be shown."""
    d = mf.evidence_info(W(), alert_id)
    if not d:
        raise HTTPException(404, "Alert not found")
    return d


@router.get("/api/metafusion/evidence/{alert_id}/{kind}")
async def mf_evidence(alert_id: str, kind: str, user=Depends(current_user)):
    """Evidence picture (the sign-in token may come in the address: <img> sends no header)."""
    if kind == "local":                                          # frame from the matching local camera
        from ..services import videova
        info = mf.evidence_info(W(), alert_id)
        loc = (info or {}).get("local")
        if not loc:
            raise HTTPException(404, "No local camera frame for this alert")
        t = mf._parse_ts(info["ts_utc"]).timestamp()
        fr = videova.frame_near(loc["camera_id"], t) or videova.latest_plain(loc["camera_id"])
        if not fr:
            raise HTTPException(404, "No local camera frame yet")
        return Response(fr[1], media_type="image/jpeg", headers={"Cache-Control": "private, max-age=60"})
    key = {"image": "imageUrl", "frame": "frameUrl", "video": "videoUrl"}.get(kind)
    r = mf.raw(alert_id)
    if not key or not r or not (r["payload"] or {}).get(key):
        raise HTTPException(404, "No such evidence")
    import asyncio
    try:
        data, ct = await asyncio.to_thread(mf.evidence, r["payload"][key])
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except Exception:
        raise HTTPException(502, "Evidence could not be fetched from the Pro model server")
    return Response(data, media_type=ct, headers={"Cache-Control": "private, max-age=3600"})


@router.get("/api/metafusion/tasks")
async def mf_tasks(user=Depends(current_user)):
    sel = set(mf.tasks_selected())
    return [{"id": k, "name": v[0], "twin_type": v[1], "selected": k in sel, "recommended": k in mf.RECOMMENDED} for k, v in mf.TASKS.items()]


@router.put("/api/metafusion/tasks")
async def mf_tasks_set(body: dict, user=Depends(require(*ADMIN))):
    mf.set_tasks(body.get("tasks") or [], user)
    return await mf_tasks(user)


def _port(request: Request):
    """The port this portal is served on (the internal one, not a proxy's)."""
    return request.scope.get("server", (None, None))[1] or request.url.port


@router.get("/api/metafusion/register/preview")
async def mf_preview(request: Request, user=Depends(require(*ADMIN))):
    port = _port(request)
    body, missing = mf.registration_payload(mask=True, port=port)
    c = mf.cfg()
    how = mf.webhook_urls(port)[2]
    return {"request": body, "cameras_without_uri": missing, "can_register": c["enabled"] == "live",
            "webhook_path": mf.WEBHOOK_PATH, "webhook_from": how,
            "mode": c["enabled"], "registration": mf.status(W()).get("registration")}


@router.post("/api/metafusion/register")
async def mf_register(request: Request, body: dict, user=Depends(require("R8"))):
    if (body or {}).get("confirm") != "REGISTER":
        raise HTTPException(400, "Type REGISTER to confirm")
    import asyncio
    try:
        rec = await asyncio.to_thread(mf.register, user, _port(request))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(502, "The Pro model server could not be reached")
    from ..engine import ops
    ops.audit(W(), user, "metafusion.register", "integration", "metafusion", None, {"status": rec["status"], "cameras": rec["cameras"]})
    return rec


@router.post("/api/metafusion/replay")
async def mf_replay(body: dict, user=Depends(require(*ADMIN))):
    """Replay stored Pro model alerts (a JSON list, e.g. the sandbox export) through the webhook path."""
    items = body.get("alerts")
    if not isinstance(items, list) or not items:
        raise HTTPException(400, "Send {alerts: [...]} – a list of Pro model alert objects")
    if (mf.state.get("replay") or {}).get("status") == "running":
        raise HTTPException(409, "A replay is already running")
    from ..engine import ops
    ops.audit(W(), user, "metafusion.replay", "integration", "metafusion", None, {"alerts": len(items), "test_link": bool(body.get("test_link"))})
    return mf.replay(W(), items[:5000], gap_s=float(body.get("gap_s") or 1.0), test_link=bool(body.get("test_link")), user=user)


# ------------------------------------------------------------------------------------------------ connection settings (admin)
# The administrator types the Pro model link and token on the admin page. Secrets are write-only: the browser gets only
# "set / not set", never the value. A field set through the environment (MF_*) wins and is shown as locked.
EDITABLE = ("enabled", "base_url", "api_key", "tls_verify", "public_url", "push_url", "auth_mode", "svc_user", "svc_password",
            "allowed_ips", "sync_min", "priority", "auto_register")
DOC_DIR = __import__("os").path.join(mf.DATA_DIR, "metafusion_docs")
DOC_EXT = (".pdf", ".doc", ".docx", ".json", ".yaml", ".yml", ".txt", ".md", ".xlsx", ".csv", ".zip", ".html", ".htm")


def _settings_view():
    import os
    c = mf.cfg()
    out = {}
    for k in EDITABLE:
        locked = os.environ.get("MF_" + k.upper()) is not None
        if k in mf.SECRET_KEYS:
            out[k] = {"set": bool(c[k]), "locked": locked}
        else:
            out[k] = {"value": c[k], "locked": locked}
    return {"settings": out, "webhook": mf.status(W()).get("webhook_auth"), "docs": _docs_list()}


def _docs_list():
    import os
    if not os.path.isdir(DOC_DIR):
        return []
    return [{"name": n, "size": os.path.getsize(os.path.join(DOC_DIR, n)), "time": int(os.path.getmtime(os.path.join(DOC_DIR, n)))}
            for n in sorted(os.listdir(DOC_DIR)) if os.path.isfile(os.path.join(DOC_DIR, n))]


@router.get("/api/metafusion/settings")
async def mf_settings(user=Depends(require("R8"))):
    return _settings_view()


@router.put("/api/metafusion/settings")
async def mf_settings_save(body: dict, user=Depends(require("R8"))):
    import os
    from ..engine import ops
    upd = {}
    for k, v in (body or {}).items():
        if k not in EDITABLE or os.environ.get("MF_" + k.upper()) is not None:
            continue
        if k in mf.SECRET_KEYS:
            if v in (None, ""):
                continue                                  # blank = keep the stored secret
            if v == "__clear__":
                v = ""
        v = str(v).strip() if not isinstance(v, (int, float)) else v
        if k == "enabled" and v not in ("off", "dry-run", "live"):
            raise HTTPException(400, "Mode must be off, dry-run or live")
        if k == "auth_mode" and v not in ("token", "ip_allowlist"):
            raise HTTPException(400, "Webhook check must be token or ip_allowlist")
        if k in ("base_url", "public_url", "push_url") and v and not v.lower().startswith(("http://", "https://")):
            raise HTTPException(400, f"{k}: start the address with http:// or https://")
        if k == "sync_min":
            try:
                v = max(1, min(1440, int(v)))
            except ValueError:
                raise HTTPException(400, "Camera sync interval must be a whole number of minutes")
        upd[k] = v
    if upd:
        mf.set_cfg(**upd)
        try:
            ops.audit(W(), user, "metafusion.settings", "metafusion", "connection", None,
                      {k: ("(changed)" if k in mf.SECRET_KEYS else v) for k, v in upd.items()})
        except Exception:
            pass
    return _settings_view()


@router.post("/api/metafusion/settings/test")
async def mf_settings_test(user=Depends(require("R8"))):
    """Calls the Pro model camera API once with the saved link and token; answers only reachable / not and the error text."""
    import asyncio
    c = mf.cfg()
    if not c["base_url"]:
        raise HTTPException(400, "Enter the Pro model API link first")
    await asyncio.to_thread(mf.sync_api, W())
    st = mf.status(W())
    err = st.get("camera_api_error")
    if err and c["api_key"]:
        err = str(err).replace(c["api_key"], "***")
    return {"ok": bool(st.get("camera_api_ok")), "error": err, "last_sync": st.get("last_sync"),
            "cameras": st.get("excel_cameras"), "linked": st.get("linked"), "metafusion_only": st.get("metafusion_only")}


@router.post("/api/metafusion/docs")
async def mf_doc_upload(request: Request, user=Depends(require("R8"))):
    import os
    import re
    form = await request.form()
    f = form.get("file")
    if f is None or not getattr(f, "filename", ""):
        raise HTTPException(400, "Choose a file")
    name = re.sub(r"[^A-Za-z0-9._ -]+", "_", os.path.basename(f.filename)).strip() or "document"
    if not name.lower().endswith(DOC_EXT):
        raise HTTPException(400, "Accepted: " + ", ".join(DOC_EXT))
    data = await f.read()
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(400, "File larger than 50 MB")
    os.makedirs(DOC_DIR, exist_ok=True)
    with open(os.path.join(DOC_DIR, name), "wb") as o:
        o.write(data)
    return {"docs": _docs_list()}


@router.get("/api/metafusion/docs/{name}")
async def mf_doc_get(name: str, user=Depends(require(*ADMIN))):
    import os
    from fastapi.responses import FileResponse
    p = os.path.join(DOC_DIR, os.path.basename(name))
    if not os.path.isfile(p):
        raise HTTPException(404, "No such document")
    return FileResponse(p, filename=os.path.basename(p))


@router.delete("/api/metafusion/docs/{name}")
async def mf_doc_del(name: str, user=Depends(require("R8"))):
    import os
    p = os.path.join(DOC_DIR, os.path.basename(name))
    if os.path.isfile(p):
        os.remove(p)
    return {"docs": _docs_list()}
