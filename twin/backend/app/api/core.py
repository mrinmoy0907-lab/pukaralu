"""Auth, static layers, live state, WebSocket, VA ingest, snapshots and simulator control."""
import asyncio
import json
import os

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from .. import auth, db, seed
from ..auth import current_user, require
from ..engine import dynamics, pipeline, rules, simulator, ops
from ..engine.loop import engine
from ..geo import fc, LON0, LAT0, KOVVUR_LON, KOVVUR_LAT
from ..services import snapshots, assistant

router = APIRouter()
INGEST_KEY = os.environ.get("PDT_INGEST_KEY", "sim-ingest-key")


def W():
    return engine.world


def _pub_user(u):
    from ..services.org import LEVEL_NAMES
    return {"id": u["id"], "name": u["name"], "role": u["role"], "dept": u.get("dept"), "role_name": auth.ROLE_NAMES.get(u["role"]),
            "level": u.get("level"), "level_name": LEVEL_NAMES.get(u.get("level"))}


# ---------------------------------------------------------------------------------------- auth
@router.post("/api/auth/login")
async def login(body: dict):
    u = W().d["users"].get(body.get("username", ""))
    if not u or u.get("password") != body.get("password"):
        raise HTTPException(401, "Invalid username or password")
    if u.get("active") is False:
        raise HTTPException(403, "This account is switched off. Ask your supervisor or the administrator.")
    if u.get("two_factor"):
        code = auth.new_otp(u["id"])
        W().outbox("SMS", u["id"], f"Pushkaralu DT login OTP: {code}")
        return {"otp_required": True, "user": _pub_user(u), "sim_otp": code,
                "note": "PoC: OTP sent to the message outbox (SIM SMS) and shown here for the demo."}
    tok = auth.sign(_pub_user(u))
    db.write_audit(W().tsec, u["id"], u["role"], "auth.login", "user", u["id"])
    return {"token": tok, "user": _pub_user(u)}


@router.post("/api/auth/otp")
async def login_otp(body: dict):
    u = W().d["users"].get(body.get("username", ""))
    if not u or not auth.check_otp(u["id"], body.get("otp", "")):
        raise HTTPException(401, "Invalid or expired OTP")
    db.write_audit(W().tsec, u["id"], u["role"], "auth.login_2fa", "user", u["id"])
    return {"token": auth.sign(_pub_user(u)), "user": _pub_user(u)}


@router.get("/api/auth/me")
async def me(user=Depends(current_user)):
    return user


@router.get("/api/meta")
async def meta():
    w = W()
    return {"app": "Pushkaralu Digital Twin – PoC", "roles": auth.ROLE_NAMES,
            "users": [{"id": u["id"], "name": u["name"], "role": u["role"], "two_factor": u.get("two_factor", False)} for u in w.d["users"].values()],
            "aoi": {"AOI-1": {"name": "Pushkar Ghat / Godavari ghats", "center": [LON0, LAT0], "zoom": 16},
                    "AOI-2": {"name": "Kovvur – Gopadhala Ghat", "center": [KOVVUR_LON, KOVVUR_LAT], "zoom": 17}},
            "llm": {"available": assistant.llm_available(), "model": assistant.OLLAMA_MODEL}, "sim_time": w.iso(),
            "crs": {"analysis": "EPSG:32644 (UTM 44N)", "exchange": "EPSG:4326"},
            "base": (w.d.get("base_meta") or {}).get("base") or {"geometry": "synthetic", "attribution": "SIM"},
            "settings_sample_flags": {"bands": w.settings.get("bands_are_sample"), "safe_density": w.settings.get("safe_density_is_sample")}}


# ---------------------------------------------------------------------------------------- layers
def _f(geom, props):
    return {"type": "Feature", "geometry": geom, "properties": props}


@router.get("/api/layers")
async def layers(user=Depends(current_user)):
    w = W()
    zones = [_f(z["geometry"], {k: v for k, v in z.items() if k not in ("geometry", "walkable")}) for z in w.d["zones"].values()]
    walk = [_f(z["walkable"], {"zone_id": z["id"]}) for z in w.d["zones"].values()]
    by = {}
    for l in w.d["layers"].values():
        by.setdefault(l["layer"], []).append(_f(l["geometry"], {k: v for k, v in l.items() if k not in ("geometry",)}))
    cams = [_f(c["geometry"], {k: c.get(k) for k in ("id", "name", "zone_id", "aoi", "height_m", "azimuth", "fov_deg", "range_m", "type",
                                                    "status", "planned", "priority", "monitored_area_m2", "calib_status", "video_system_id", "tilt_deg", "live_source")})
            for c in w.d["cameras"].values()]
    mons = [_f(c["monitored"], {"id": c["id"]}) for c in w.d["cameras"].values() if c.get("monitored") and c.get("calib_status") == "Calibrated"]
    cones = [_f(c["coverage"], {"id": c["id"], "planned": c.get("planned", False)}) for c in w.d["cameras"].values()]

    def simple(kind, keys=None):
        return fc(_f(o["geometry"], {k: v for k, v in o.items() if k != "geometry" and (keys is None or k in keys)}) for o in w.d[kind].values())
    edges = []
    for eid, e in w.edges.items():
        if e["kind"] == "highway":
            continue
        from ..geo import gj
        edges.append(_f(gj(w.edge_line[eid]),
                        {"id": eid, "vehicle": e["vehicle"], "name": e["name"], "width": e["width"], "kind": e["kind"], "zone_id": e.get("zone_id")}))
    return {"zones": fc(zones), "walkable": fc(walk), "water": fc(by.get("water", [])), "steps": fc(by.get("steps", [])),
            "danger": fc(by.get("danger", [])), "step_tiers": fc(by.get("step_tiers", [])),
            "tripwires": fc(_f(g["tripwire"]["geometry"], {"gate_id": g["id"], "camera_id": g["tripwire"].get("camera_id"), "kind": g["tripwire"].get("kind")})
                            for g in w.d["gates"].values() if g.get("tripwire")),
            "obstructions": fc(by.get("obstructions", [])), "buildings": fc(by.get("buildings", [])),
            "cameras": fc(cams), "cones": fc(cones), "monitored": fc(mons), "gates": simple("gates"), "pa": simple("pa"), "vms": simple("vms"),
            "facilities": simple("facilities"), "parking": simple("parking"), "corridors": simple("corridors"),
            "queue_segments": simple("queue_segments"), "procession_routes": simple("procession_routes"),
            "temp_assets": simple("temp_assets"), "network": fc(edges)}


@router.get("/api/layers/grid")
async def grid(user=Depends(current_user)):
    w = W()
    return {zid: [[float(a), float(b)] for a, b in zip(g["lon"], g["lat"])] for zid, g in w.grid.items()}


# ---------------------------------------------------------------------------------------- live
@router.get("/api/state")
async def state(user=Depends(current_user)):
    s = engine.state()
    s["events"] = []
    return s


@router.websocket("/ws")
async def ws(websocket: WebSocket):
    tok = websocket.query_params.get("token")
    if not tok or not auth.verify(tok):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    engine.clients.add(websocket)
    try:
        s = engine.state()
        s["events"] = []
        await websocket.send_text(json.dumps(s, default=str))
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        engine.clients.discard(websocket)


@router.post("/api/ingest/va")
async def ingest_va(request: Request):
    """VA partner webhook: agreed schema IF-08 (camera_id, time, event_type, count, density, bbox, confidence, snapshot_url) or the
    VA vendor's own alert format (eventType, cameraId, objectLabel, lat/lng …). Every message lands in the VA event log."""
    key = request.headers.get("x-api-key")
    if key != INGEST_KEY:
        tok = request.headers.get("authorization", "")[7:]
        u = auth.verify(tok) if tok else None
        if not u or u["role"] not in ("R8", "R2"):
            raise HTTPException(401, "Invalid ingest key")
    body = await request.json()
    msgs = body if isinstance(body, list) else [body]
    w = W()
    res = []
    from ..services import va_analytics as vaa
    for m in msgs:
        try:
            if "event_type" in m:
                pipeline.validate(m)
            r = vaa.ingest(w, m)
            feed = "VA-CROWD" if r["type"] == "crowd" else "VA-EVENTS"
            simulator.feed_msg(w, feed, f"external {r['type']} {m.get('camera_id') or m.get('cameraId') or ''}".strip())
            a = r.get("alert")
            res.append({"camera_id": m.get("camera_id") or m.get("cameraId"), "event_type": r["type"], "ok": True,
                        "alert": a["id"] if a else None, "note": r.get("note")})
        except Exception as e:
            simulator.feed_error(w, "VA-EVENTS" if m.get("event_type") != "crowd" else "VA-CROWD", str(e))
            res.append({"ok": False, "error": str(e)})
    return {"accepted": sum(1 for r in res if r["ok"]), "results": res}


@router.get("/api/cameras/{cid}/snapshot.svg")
async def snapshot(cid: str, t: int = None, event: str = None, case: str = None, hl: str = "1"):
    w = W()
    if cid not in w.d["cameras"]:
        raise HTTPException(404, "camera")
    return Response(snapshots.frame(w, cid, t, event, case, hl == "1"), media_type="image/svg+xml")


@router.get("/api/sim/photo.svg")
async def sim_photo(task: str = ""):
    return Response(snapshots.photo(f"photo {task}"), media_type="image/svg+xml")


@router.get("/api/cameras")
async def cameras(user=Depends(current_user)):
    w = W()
    out = []
    for c in w.d["cameras"].values():
        st = w.cam_state.get(c["id"], {})
        out.append({k: c.get(k) for k in ("id", "name", "zone_id", "aoi", "type", "status", "planned", "priority", "height_m", "azimuth",
                                          "fov_deg", "range_m", "monitored_area_m2")} | {"count": st.get("count"), "density": round(st.get("density", 0), 2),
                                                                                        "last": st.get("last"), "location": w.camera_ll(c["id"])})
    return out


# ---------------------------------------------------------------------------------------- simulator
@router.get("/api/sim")
async def sim_status(user=Depends(current_user)):
    w = W()
    return {"time": w.iso(), "tick": w.tick_n, "running": w.running, "tick_seconds": w.tick_seconds, "mode": w.settings.get("mode"),
            "day_profile": w.settings.get("day_profile"), "auto_field": w.settings.get("auto_field"),
            "random_events": w.settings.get("random_events", True), "surges": w.scn["surges"], "drill": bool(w.scn.get("drill")),
            "forecast_engine": engine.forecaster.engine, "tick_ms": engine.last_tick_ms, "hour": round(w.hour(), 2),
            "day_schedule": [{"hour": h, "label": l, "what": x} for h, l, x in dynamics.DAY_SCHEDULE]}


@router.post("/api/sim/control")
async def sim_control(body: dict, user=Depends(require("R2", "R3", "R7", "R8"))):
    w = W()
    a = body.get("action")
    if a == "pause":
        w.running = False
    elif a == "resume":
        w.running = True
    elif a == "speed":
        w.tick_seconds = max(0.2, min(10.0, float(body.get("value", 2))))
    elif a == "ff":
        w.ff_ticks += int(float(body.get("minutes", 10)) * 2)
    elif a == "jump":
        try:
            hour = float(body.get("hour"))
        except (TypeError, ValueError):
            raise HTTPException(400, "hour must be a number 0–24")
        if not 0 <= hour < 24:
            raise HTTPException(400, "hour must be a number 0–24")
        if getattr(w, "jumping", False):
            raise HTTPException(409, "The clock is already being moved – wait a moment")
        # the jump runs ~20 model ticks; do it off the event loop so the portal stays responsive, with the live loop held
        was_running, w.running, w.jumping = w.running, False, True
        try:
            await asyncio.to_thread(engine.jump, hour)
        except ValueError as e:
            raise HTTPException(409, str(e))
        finally:
            w.running, w.jumping = was_running, False
        await engine.broadcast()
    elif a == "settings":
        s = dict(w.settings)
        for k in ("mode", "day_profile", "auto_field", "random_events"):
            if k in body:
                s[k] = body[k]
        w.save("settings", s)
    else:
        raise HTTPException(400, "unknown action")
    db.write_audit(w.tsec, user["id"], user["role"], f"sim.{a}", "sim", None, None, body)
    return await sim_status(user)


@router.post("/api/sim/inject")
async def sim_inject(body: dict, user=Depends(require("R2", "R3", "R7", "R8"))):
    w = W()
    msg = simulator.inject(w, body.get("kind"), body.get("params") or {})
    w.log("sim", body.get("kind"), f"Scenario injected: {msg}")
    db.write_audit(w.tsec, user["id"], user["role"], "sim.inject", "sim", body.get("kind"), None, body)
    return {"ok": True, "message": msg}


@router.post("/api/sim/reset")
async def sim_reset(user=Depends(require("R8"))):
    seed.seed_database(force=True)
    engine.reload()
    return {"ok": True, "time": W().iso()}


@router.get("/api/messages")
async def messages(channel: str = None, ref: str = None, limit: int = 200, user=Depends(current_user)):
    ms = sorted(W().d["messages"].values(), key=lambda m: -m["tsec"] if "tsec" in m else 0)
    if channel:
        ms = [m for m in ms if m["channel"] == channel]
    if ref:
        ms = [m for m in ms if m.get("ref") == ref]
    if user["role"] not in ("R8", "R2", "R1"):
        ms = [m for m in ms if m["channel"] not in ("SMS",) or m.get("target") == user["id"]]
    return sorted(ms, key=lambda m: m["id"], reverse=True)[:limit]


@router.get("/api/va/overview")
async def va_overview(minutes: int = 60, system: str = "all", analytic: str = "all", u=Depends(current_user)):
    """All camera analytics from all systems (Simulated, Local models, Pro model) in one view."""
    from ..services import va_analytics as vaa
    restricted = u.get("role") not in ("R1", "R2", "R3", "R8") and not (u.get("role") == "R4" and u.get("dept") == "Police")
    return vaa.overview(W(), max(5, min(minutes, 720)), system, analytic, restricted)


@router.get("/api/va/analytics")
async def va_analytics_view(minutes: int = 60, u=Depends(current_user)):
    """VA model catalogue (what each camera analytic detects, model, training data) with what was seen in the last minutes,
    the latest VA events and vehicle counts. Watch-list matches only for roles that may see them; never names."""
    from ..services import va_analytics as vaa
    w = W()
    rows = vaa.recent(w, minutes=max(1, min(minutes, 720)))
    if u.get("role") not in ("R1", "R2", "R3", "R8") and not (u.get("role") == "R4" and u.get("dept") == "Police"):
        rows = [r for r in rows if r["type"] != "watchlist_match"]
    from ..services import videova
    return {**vaa.summary(w, minutes), "events": rows[:200], "vehicles": vaa.vehicles(w), "religious_exempt": vaa.RELIGIOUS[:12],
            "models": videova.models_status()}
