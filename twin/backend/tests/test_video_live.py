"""Live view of a video feed: MJPEG stream through the portal, sign-in needed, camera address never sent."""
import time

from app.services import videova


def test_live_view_needs_sign_in_and_streams_frames(client, H):
    assert client.get("/api/video/live/CAM-X.mjpg").status_code == 401
    tok = H("operator")["Authorization"].split()[1]
    assert client.get(f"/api/video/live/CAM-NONE.mjpg?token={tok}").status_code == 404
    videova._frames["CAM-X"] = b"\xff\xd8analysed\xff\xd9"
    t, jpg = videova.live("CAM-X")                   # nothing live yet → the analysed frame is shown
    assert jpg.startswith(b"\xff\xd8") and time.time() - videova._live_watch["CAM-X"] < 2
    videova._live["CAM-X"] = (time.time(), b"\xff\xd8live\xff\xd9")
    assert videova.live("CAM-X")[1] == b"\xff\xd8live\xff\xd9"
    videova._frames.pop("CAM-X"); videova._live.pop("CAM-X"); videova._live_watch.pop("CAM-X")
