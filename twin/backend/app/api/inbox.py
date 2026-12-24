"""Data inbox API: what is in the data folders, map layers, tables, cameras and CCTV videos."""
import asyncio
import os
import re

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse

from .. import auth
from ..auth import current_user, require
from ..engine.loop import engine
from ..services import inbox

router = APIRouter()


def _tok(token):
    if not auth.verify(token):
        raise HTTPException(401, "Sign in")


@router.get("/api/inbox")
async def summary(user=Depends(current_user)):
    s = inbox.summary()
    from ..services import folder_twin
    rep = getattr(engine.world, "folder_twin", None) if engine.world else None
    used = folder_twin.used_by_layer(rep)
    s["items"] = [dict(i, used_in=used.get(i.get("layer"), [])) if i.get("layer") else i for i in s["items"]]
    s["twin"] = rep
    if user.get("role") not in ("R8", "R7"):
        s["root"] = os.path.basename(s["root"].rstrip("/\\"))      # only administrators see where the folder is
    return s


@router.post("/api/inbox/scan")
async def rescan(user=Depends(require("R8", "R7", "R2", "R1"))):
    from ..services import org
    if not org.allowed(engine.world, user, "data_scan", "edit"):
        raise HTTPException(403, "Your level cannot re-read the data folders (Data & map control)")
    await asyncio.to_thread(inbox.scan)
    inbox.apply_pending(engine.world)            # map layers → corridor, zones, parking (on the engine's thread)
    n = await asyncio.to_thread(inbox.auto_count, engine.world)
    s = await summary(user)
    s["started_counting"] = n
    return s


@router.get("/api/inbox/layers")
async def layers(user=Depends(current_user)):
    from ..services import org
    return {"layers": [m for m in inbox.layers() if org.allowed(engine.world, user, "folder:" + m["group"])], "status": inbox.state["status"]}


@router.get("/api/inbox/layers/{lid}")
async def layer(lid: str, bbox: str = "", user=Depends(current_user)):
    from ..services import org
    m = next((x for x in inbox.layers() if x["id"] == lid), None)
    if m and not org.allowed(engine.world, user, "folder:" + m["group"]):
        raise HTTPException(403, "This layer is not shared with your level")
    bb = [float(x) for x in bbox.split(",")] if bbox else None
    if bb is not None and len(bb) != 4:
        raise HTTPException(400, "bbox = west,south,east,north")
    return await asyncio.to_thread(inbox.layer, lid, bb)


@router.get("/api/inbox/tables/{tid}")
async def table(tid: str, sheet: str = None, q: str = "", offset: int = 0, limit: int = 200, user=Depends(current_user)):
    return inbox.table(tid, sheet, q, max(0, offset), min(max(1, limit), 1000))


@router.get("/api/inbox/cameras")
async def cameras(user=Depends(current_user)):
    return {"cameras": inbox.cameras()}


@router.get("/api/inbox/videos")
async def videos(user=Depends(current_user)):
    from ..services import videova
    out = []
    feeds = videova.feeds
    for v in inbox.videos():
        d = dict(v)
        f = feeds.get(inbox.feed_id(v["id"]))
        d["counting"] = inbox.counting(v["id"])
        if f:
            d["feed"] = {k: f.get(k) for k in ("status", "error", "warning", "count", "camera_id", "frames")}
            cid = f.get("camera_id")
            st = engine.world.cam_state.get(cid) if cid else None
            if st:
                d["feed"]["density"] = round(st.get("density") or 0, 3)
                d["feed"]["count"] = st.get("count")
        out.append(d)
    return {"videos": out, "auto": inbox.AUTO_VIDEO_FEEDS}


@router.post("/api/inbox/videos/{vid}/count")
async def count(vid: str, on: bool = Body(True, embed=True), user=Depends(require("R8", "R7", "R2", "R1"))):
    from ..services import videova
    if on:
        await asyncio.to_thread(inbox.count_video, engine.world, vid)
    else:
        p = os.path.join(videova.VIDEO_DIR, f"{inbox.feed_id(vid)}.json")
        if os.path.exists(p):
            os.remove(p)
        await asyncio.to_thread(videova.start, engine.world)
    f = videova.feeds.get(inbox.feed_id(vid)) or {}
    if on and f.get("status") == "error":
        raise HTTPException(400, f.get("error") or "Counting could not start for this video")
    return {"counting": on, "feed": {k: f.get(k) for k in ("status", "error", "warning", "camera_id")}}


@router.post("/api/inbox/videos/{vid}/place")
async def place(vid: str, body: dict = Body(...), user=Depends(require("R8", "R7", "R2", "R1"))):
    inbox.video(vid)
    if body.get("camera"):
        inbox.set_override(vid, {"camera": body["camera"]})
    elif body.get("lon") is not None and body.get("lat") is not None:
        inbox.set_override(vid, {"lon": float(body["lon"]), "lat": float(body["lat"])})
    else:
        raise HTTPException(400, "Pick a camera or click a place on the map")
    await asyncio.to_thread(inbox.scan)
    if inbox.counting(vid):
        await asyncio.to_thread(inbox.count_video, engine.world, vid)
    return inbox.video(vid)


@router.get("/api/inbox/videos/{vid}/thumb.jpg")
async def thumb(vid: str, token: str = ""):
    _tok(token)
    jpg = await asyncio.to_thread(inbox.thumb, vid)
    if not jpg:
        raise HTTPException(404, "No picture")
    return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


CHUNK = 1 << 20


@router.get("/api/inbox/videos/{vid}/file")
async def video_file(vid: str, request: Request, token: str = ""):
    """The clip itself, with byte ranges so the player can seek."""
    _tok(token)
    path = inbox.file_path(vid)
    size = os.path.getsize(path)
    ext = os.path.splitext(path)[1].lower()
    ctype = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime"}.get(ext, "application/octet-stream")
    rng = request.headers.get("range")
    start, end = 0, size - 1
    if rng:
        m = re.match(r"bytes=(\d*)-(\d*)", rng)
        if m:
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else min(size - 1, start + 8 * CHUNK)
            elif m.group(2):
                start = max(0, size - int(m.group(2)))
        if start >= size:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
    end = min(end, size - 1)

    def body():
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                b = f.read(min(CHUNK, left))
                if not b:
                    break
                left -= len(b)
                yield b
    headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start + 1), "Content-Encoding": "identity", "Cache-Control": "private"}
    if rng:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(body(), status_code=206 if rng else 200, media_type=ctype, headers=headers)


@router.get("/api/inbox/videos/{vid}/live")
async def video_mjpeg(vid: str, token: str = "", start: float = 0):
    """Any clip as moving JPEG frames – for codecs the browser cannot play (H.265, AVI, DAV …)."""
    _tok(token)
    inbox.video(vid)
    return StreamingResponse(inbox.mjpeg(vid, start), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store", "Content-Encoding": "identity"})


@router.get("/api/inbox/files/{fid}")
async def download(fid: str, token: str = ""):
    _tok(token)
    p = inbox.file_path(fid)
    return FileResponse(p, filename=os.path.basename(p))
