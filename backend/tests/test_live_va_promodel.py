"""Department data folder, live RTSP analytics (local model) and the Pro model link."""
import json
import time

import numpy as np


def _site(client):
    return next(s["id"] for s in client.get("/api/sites").json() if "Rajamahendravaram" in s["name"])


def test_data_folder_layers_cameras_and_twin(client, tmp_path):
    from app.services import datafolder as df

    root = df.root()
    (root / "map_layers" / "holding_areas").mkdir(parents=True, exist_ok=True)
    (root / "cameras").mkdir(parents=True, exist_ok=True)
    poly = {"type": "Polygon", "coordinates": [[[81.7690, 17.0013], [81.7700, 17.0013], [81.7700, 17.0022], [81.7690, 17.0022], [81.7690, 17.0013]]]}
    (root / "map_layers" / "holding_areas" / "ha.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": poly, "properties": {"Name": "Holding Area West"}}]}))
    (root / "cameras" / "cams.csv").write_text("Sr No,Camera Name,Lat Long\n1,Ghat Cam,\"17.0040, 81.7686\"\n2,DMS Cam,\"17°00'10\"\"N 81°46'07\"\"E\"\n")
    (root / "map_layers" / "other").mkdir(parents=True, exist_ok=True)
    (root / "map_layers" / "other" / "broken.kml").write_text("not xml")
    r = client.post("/api/data-folder/scan").json()
    by = {i["file"]: i for i in r["items"]}
    assert by["map_layers/holding_areas/ha.geojson"]["status"] == "ok"
    assert by["cameras/cams.csv"]["located"] == 2
    assert by["map_layers/other/broken.kml"]["status"] == "error" and by["map_layers/other/broken.kml"]["reason"]
    assert r["applied"] and r["applied"][0]["feature"] == "hold_w"
    cams = client.get(f"/api/data-folder/layers/{by['cameras/cams.csv']['id']}.geojson").json()["features"]
    lon, lat = cams[1]["geometry"]["coordinates"]
    assert abs(lat - 17.00278) < 1e-4 and abs(lon - 81.76861) < 1e-4
    # removing the file puts the original outline back
    (root / "map_layers" / "holding_areas" / "ha.geojson").unlink()
    assert client.post("/api/data-folder/scan").json()["applied"] == []


def test_live_stream_counts_and_events_reach_the_twin(client, tmp_path, monkeypatch):
    import cv2

    from app.ops import live_va as L
    from app.ops.world import registry

    clip = tmp_path / "clip.avi"
    vw = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 240))
    for _ in range(20):
        vw.write(np.random.default_rng(0).integers(0, 255, (240, 320, 3), dtype=np.uint8))
    vw.release()
    boxes = np.array([[10 + i * 12, 50, 20 + i * 12, 90, 0.9] for i in range(9)], np.float32)
    monkeypatch.setattr(L, "detect", lambda sess, img: {0: boxes, 43: np.array([[100, 100, 110, 120, 0.8]], np.float32)})
    sid = _site(client)
    r = client.post("/api/va/live", json={"name": "Test stream", "url": str(clip), "camera_id": "CAM-05"})
    assert r.status_code == 201 and r.json()["url"] == str(clip)
    try:
        for _ in range(60):
            st = client.get("/api/va/live").json()["cameras"][0]
            if st["analysed_frames"] >= 3:
                break
            time.sleep(0.5)
        assert st["last"]["persons"] == 9
        assert client.get("/api/va/live/cam-05/frame.jpg").status_code == 200
        w = registry().get(sid)
        w.advance(60)
        assert w.live_cams["CAM-05"]["person_count"] == 9 and w.live_cams["CAM-05"]["real"]
        assert any(a["type"] == "va_weapon" for a in w.alerts.values())
    finally:
        client.delete("/api/va/live/cam-05")
        L.stop()


def test_live_camera_edit_reveal_and_revert(client):
    from app.ops import live_va as L
    from app.services import datafolder as df

    d = df.root() / "live_cameras"
    d.mkdir(parents=True, exist_ok=True)
    (d / "c.csv").write_text("name,url,camera_id\nGhat cam,rtsp://admin:pw@127.0.0.1:9/a,CAM-05\n")
    try:
        row = client.get("/api/va/live").json()["cameras"][0]
        assert row["url"] == "rtsp://•••@127.0.0.1:9/a" and row["key"] == "cam-05"
        assert client.get("/api/va/live/cam-05/config").json()["url"] == "rtsp://admin:pw@127.0.0.1:9/a"
        r = client.put("/api/va/live/cam-05", json={"url": "rtsp://admin:new@127.0.0.1:9/b", "camera_id": "CAM-06", "enabled": False}).json()
        assert r["camera_id"] == "CAM-06" and r["edited"] and not r["enabled"]
        assert client.get("/api/va/live/cam-05/config").json()["url"].endswith("new@127.0.0.1:9/b")
        assert len(client.get("/api/va/live").json()["cameras"]) == 1
        assert client.delete("/api/va/live/cam-05").json()["result"] == "reverted"
        assert client.get("/api/va/live/cam-05/config").json()["camera_id"] == "CAM-05"
    finally:
        L.stop()


def test_rtsp_password_is_masked():
    from app.ops.live_va import mask

    assert mask("rtsp://admin:secret@10.0.0.1:554/s1") == "rtsp://•••@10.0.0.1:554/s1"


def test_promodel_config_webhook_and_documents(client):
    from app.ops.world import registry

    sid = _site(client)
    cfg = client.put("/api/promodel/config", json={"base_url": "http://127.0.0.1:9", "api_key": "SECRET-KEY", "svc_password": "pw1"}).json()
    assert cfg["api_key_set"] and "SECRET-KEY" not in json.dumps(cfg) and cfg["webhook_url"].endswith("/api/promodel/alerts")
    assert client.put("/api/promodel/config", json={"base_url": "ftp://x"}).status_code == 422
    assert client.post("/api/promodel/test").json()["ok"] is False
    m = {"alertId": "x1", "cameraId": "MF-1", "taskId": "659baefa98110e3a0071bda6", "priority": "P2", "timeStamp": "2027-06-26T06:00:00Z",
         "objectLabel": "NORMAL : region1", "objectAttributes": {"crowdEstimate": 77, "Threshold": 150}}
    assert client.post("/api/promodel/alerts", json=m).status_code == 401
    tok = client.post("/api/promodel/token", json={"username": "pushkaralu-dt", "password": "pw1"}).json()["token"]
    client.put("/api/promodel/cameras/MF-1", json={"twin_camera": "CAM-02"})
    r = client.post("/api/promodel/alerts", json=m, headers={"Authorization": f"Bearer {tok}"}).json()
    assert r["ok"] and r["placed"] and r["analytic"] == "people_count"
    assert client.post("/api/promodel/alerts", json=m, headers={"Authorization": f"Bearer {tok}"}).json().get("duplicate")
    w = registry().get(sid)
    w.advance(60)
    assert w.live_cams["CAM-02"]["person_count"] == 77
    d = client.post("/api/promodel/docs", files={"file": ("Pro model API.pdf", b"%PDF-1.4")}).json()
    assert d["name"] == "Pro model API.pdf" and client.get("/api/promodel/docs/Pro model API.pdf").content == b"%PDF-1.4"
    from app.ops import live_va

    live_va.pro_counts.clear()
    ov = client.get("/api/va/overview").json()
    assert {c["id"] for c in ov["catalogue"]} >= {"people_count", "loitering", "weapon", "fire_smoke"}
