"""Live video analytics feeds (real video → people on the ground → density)."""
import asyncio
import os
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response, StreamingResponse

from .. import auth
from ..auth import current_user, require
from ..engine.loop import engine
from ..services import videova

router = APIRouter()


def W():
    return engine.world


@router.get("/api/video/feeds")
async def video_feeds(user=Depends(current_user)):
    w = W()
    out = []
    for f in videova.feeds.values():
        d = {k: v for k, v in f.items() if k != "spec"}
        d["spec"] = f.get("spec", {})
        cid = f.get("camera_id")
        if cid and cid in w.d["cameras"]:
            st = w.cam_state.get(cid, {})
            c = w.d["cameras"][cid]
            d["twin"] = {"count": st.get("count"), "density": round(st.get("density", 0), 3), "zone_id": c.get("zone_id"),
                         "zones_seen": c.get("zones_seen"), "location": w.camera_ll(cid), "monitored": c.get("monitored"),
                         "azimuth": c.get("azimuth"), "fov_deg": c.get("fov_deg")}
        out.append(d)
    import time as _t
    for d in out:                                     # recordings: where each one is now on its own loop since system start
        if d.get("duration_s"):
            pos, loops = videova.playhead(d["duration_s"])
            d["position_s"], d["loops"] = round(pos, 1), loops
    return {"available": videova.available(), "detector": videova.detector_label(), "feeds": out,
            "t0": videova.T0, "since_t0_s": round(_t.time() - videova.T0, 1)}


@router.get("/api/video/frame/{cid}.jpg")
async def video_frame(cid: str, token: str = ""):
    """Latest annotated frame. Real CCTV frames need a signed-in user (token in the address: <img> sends no header)."""
    if not auth.verify(token):
        raise HTTPException(401, "Sign in")
    jpg = videova.frame(cid)
    if not jpg:
        raise HTTPException(404, "No frame yet")
    return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/api/video/live/{cid}.mjpg")
async def video_live(cid: str, request: Request, token: str = ""):
    """Continuous live view of a feed (MJPEG – plays in an <img>, any browser). Sign-in needed (token in the address)."""
    if not auth.verify(token):
        raise HTTPException(401, "Sign in")
    if not videova.live(cid)[1]:
        raise HTTPException(404, "No frame yet")

    async def gen():
        last = None
        idle = 0
        while not await request.is_disconnected():
            t, jpg = videova.live(cid)
            if jpg and t != last:
                last, idle = t, 0
                yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n"
            else:
                idle += 1
                if idle > 600:                       # nothing new for a minute: let the browser reconnect
                    break
            await asyncio.sleep(1 / max(videova.LIVE_FPS, 1))
    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame", headers={"Cache-Control": "no-store"})


@router.post("/api/video/reload")
async def video_reload(user=Depends(require("R8", "R7", "R2"))):
    videova.start(W())
    return await video_feeds(user)


def _num(v):
    return None if v in (None, "") else float(v)


@router.post("/api/video/feeds")
async def video_add(name: str = Form(...), lon: str = Form(None), lat: str = Form(None), height_m: str = Form("8"),
                    azimuth_deg: str = Form("0"), tilt_deg: str = Form("25"), hfov_deg: str = Form("70"),
                    counting_range_m: str = Form("40"), camera_id: str = Form(None), url: str = Form(None),
                    feed_id: str = Form(None), file: UploadFile = File(None), user=Depends(require("R8", "R7"))):
    """Add or update a feed: upload a video (or give a stream address) and the camera pose."""
    fid = feed_id or re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-")[:40] or "video"
    spec = {"name": name, "lon": _num(lon), "lat": _num(lat), "height_m": _num(height_m), "azimuth_deg": _num(azimuth_deg),
            "tilt_deg": _num(tilt_deg), "hfov_deg": _num(hfov_deg), "counting_range_m": _num(counting_range_m),
            "camera_id": camera_id or None}
    os.makedirs(videova.VIDEO_DIR, exist_ok=True)
    if file is not None and file.filename:
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in videova.VIDEO_EXT:
            raise HTTPException(400, "Please choose a video file (MP4, AVI, MOV, MKV)")
        dest = os.path.join(videova.VIDEO_DIR, fid + ext)
        with open(dest, "wb") as out:
            while chunk := await file.read(1 << 20):
                out.write(chunk)
        spec["video"] = os.path.basename(dest)
    elif url:
        spec["video"] = url
    else:
        old = videova.scan().get(fid, ({}, None))[0]
        if not old.get("source"):
            raise HTTPException(400, "Choose a video file or give a stream address")
        if "://" in old["source"]:
            spec["video"] = old["source"]
        else:
            spec["video"] = os.path.basename(old["source"])
    if spec["lon"] is None and not spec["camera_id"]:
        raise HTTPException(400, "Click the camera position on the map (or link an existing camera)")
    videova.save_feed(fid, spec)
    videova.start(W())
    f = videova.feeds.get(fid, {})
    if f.get("status") == "error":
        raise HTTPException(400, f.get("error") or "Feed could not start")
    return f


@router.delete("/api/video/feeds/{fid}")
async def video_remove(fid: str, user=Depends(require("R8", "R7"))):
    """Stop using a feed (its camera file is renamed .off; the video stays in the folder)."""
    p = os.path.join(videova.VIDEO_DIR, f"{fid}.json")
    if os.path.exists(p):
        os.replace(p, p + ".off")
    videova.start(W())
    return {"removed": fid}
