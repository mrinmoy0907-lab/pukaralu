"""C2 / I1 with an uploaded video: upload -> person-detection VA -> camera on the map -> live counts -> road density."""
from __future__ import annotations

import os
import time
from pathlib import Path

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")


@pytest.fixture
def ops(client, monkeypatch):
    monkeypatch.setenv("PK_OPS_AUTORUN", "0")
    sites = client.get("/api/sites").json()
    sid = next(s["id"] for s in sites if "Rajahmundry" in s["name"])
    return client, sid


def _make_video(path: Path, seconds: int = 6, fps: int = 10) -> Path:
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (320, 240))
    for k in range(seconds * fps):
        img = np.full((240, 320, 3), 90, np.uint8)
        cv2.putText(img, str(k), (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
        w.write(img)
    w.release()
    return path


def _wait(c, sid, vid, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        m = c.get(f"/api/ops/{sid}/videos/{vid}").json()
        if m["status"] in ("done", "failed"):
            return m
        time.sleep(0.2)
    raise AssertionError("video analysis did not finish")


def _ll(x, y):
    from app.geo.crs import LocalProjection

    return LocalProjection(81.768378, 17.004).xy_to_lonlat(x, y)


def test_uploaded_video_becomes_a_camera_and_drives_road_density(ops, tmp_path, monkeypatch):
    c, sid = ops
    from app.ops import video_va

    # stub detector: the count rises through the clip (10 -> 70 people), no model needed
    calls = {"n": 0}

    def fake_detect(sess, frame, tiles=None):
        calls["n"] += 1
        n = 10 + 5 * calls["n"]
        return np.array([[i, 100, i + 8, 140, 0.9] for i in range(n)], float)

    monkeypatch.setattr(video_va, "_session", lambda name: None)
    monkeypatch.setattr(video_va, "detect_people", fake_detect)

    vpath = _make_video(tmp_path / "clip.avi")
    with vpath.open("rb") as fh:
        r = c.post(f"/api/ops/{sid}/videos", files={"file": ("clip.avi", fh, "video/x-msvideo")}, data={"name": "My clip", "sample_fps": "2"})
    assert r.status_code == 201, r.text
    vid = r.json()["id"]
    m = _wait(c, sid, vid)
    assert m["status"] == "done", m
    assert len(m["series"]) == 12 and m["stats"]["max"] == 70 and m["stats"]["min"] == 15
    assert c.get(f"/api/ops/{sid}/videos/{vid}/frames/0.jpg").headers["content-type"] == "image/jpeg"
    assert any(v["id"] == vid for v in c.get(f"/api/ops/{sid}/videos").json()["videos"])

    # place it on the far north approach road, 1.5 km out
    lon, lat = _ll(470, 1500)
    r = c.post(f"/api/ops/{sid}/videos/{vid}/camera", json={"lon": lon, "lat": lat})
    assert r.status_code == 201, r.text
    cam = r.json()
    assert cam["camera_id"].startswith("VID-") and cam["road"] and cam["counted_area_m2"] > 20
    # bearing points down the road towards the ghats (south)
    assert 120 < cam["bearing_deg"] < 240

    # live state: the camera reports the video's count, not SIM
    from app.ops.world import registry

    w = registry().get(sid)
    w.advance(5)
    st = c.get(f"/api/ops/{sid}/state").json()
    row = next(x for x in st["cameras"] if x["camera_id"] == cam["camera_id"])
    assert row["real"] and row.get("video") == vid and 15 <= row["person_count"] <= 70
    assert c.get(f"/api/ops/{sid}/cameras/{cam['camera_id']}/frame.svg").headers["content-type"] == "image/jpeg"

    # road density over a 6 km buffer
    rd = c.get(f"/api/ops/{sid}/road-density", params={"camera_id": cam["camera_id"], "buffer_m": 6000}).json()
    s = rd["summary"]
    assert rd["camera"]["source"] == "video" and rd["sim"]  # SIM roads -> marked SIM
    assert s["road_km"] > 8 and s["reach_m"]["upstream"] > 4000 and s["reach_m"]["downstream"] > 1000
    segs = rd["segments"]
    assert {"upstream", "downstream"} <= {x["side"] for x in segs}
    for x in segs:
        assert x["low"] <= x["density"] <= x["high"] and x["band"] in ("normal", "crowded", "critical")
    # uncertainty widens with distance
    near = min(segs, key=lambda x: x["dist_m"])
    far = max(segs, key=lambda x: x["dist_m"])
    assert (far["high"] - far["low"]) / max(far["density"], 1e-6) > (near["high"] - near["low"]) / max(near["density"], 1e-6)
    assert rd["profile"]

    # deleting the video detaches the camera
    assert c.delete(f"/api/ops/{sid}/videos/{vid}").status_code == 204
    assert c.get(f"/api/ops/{sid}/videos/{vid}").status_code == 404


def test_road_flow_conservation_and_bottleneck():
    """Unit check of the extrapolation: flow splits at a junction, narrow road -> denser, too narrow -> bottleneck."""
    from shapely.geometry import LineString

    from app.geo.crs import LocalProjection
    from app.ops import roadflow as rf
    from tests.conftest import to_features

    feats = to_features([
        ("main", "road", LineString([(0, 0), (0, 2000)]), {"width_m": 10}),
        ("wide", "road", LineString([(0, 2000), (0, 4000)]), {"width_m": 8}),
        ("narrow", "road", LineString([(0, 2000), (1500, 2000)]), {"width_m": 2}),
    ])
    proj = LocalProjection(85.0, 15.0)
    cam = proj.xy_to_lonlat(0, 1000)
    res = rf.road_density(feats, proj, cam, [(0.0, 1.0)], t=0, period=1, buffer_m=5000, walk_share=1.0,
                          towards=(0.0, 0.0), direction="from_ghat", unc_base=0.0, unc_per_km=0.0)
    q0 = res["camera"]["flow_pps"]
    assert abs(q0 - 1.0 * rf.weidmann_speed(1.0) * 10) < 0.5
    by = {}
    for s in res["segments"]:
        by.setdefault(s["name"], []).append(s)
    qw = max(x["flow_pps"] for x in by["wide"])
    qn = max(x["flow_pps"] for x in by["narrow"])
    assert abs(qw + qn - q0) < 0.05 * q0  # flow conserved at the junction (8:2 split)
    assert qw > qn
    # split by width -> same flow per metre on both branches -> same density
    assert abs(by["wide"][0]["density"] - by["narrow"][0]["density"]) < 0.01

    # a 10 m road narrowing to 3 m: the narrow part is a bottleneck and a queue forms behind it
    feats = to_features([
        ("main", "road", LineString([(0, 0), (0, 2000)]), {"width_m": 10}),
        ("neck", "road", LineString([(0, 2000), (0, 2600)]), {"width_m": 3}),
    ])
    res = rf.road_density(feats, proj, proj.xy_to_lonlat(0, 1000), [(0.0, 1.2)], t=0, period=1, buffer_m=3000, walk_share=1.0,
                          towards=(0.0, 3000.0), direction="to_ghat", horizon_s=900)
    neck = [s for s in res["segments"] if s["name"] == "neck"]
    assert neck and all(s["bottleneck"] for s in neck)
    assert all(abs(s["flow_pps"] - rf.Q_CAP * 3) < 0.01 for s in neck)  # runs at capacity
    assert any(s["queue"] for s in res["segments"] if s["name"] == "main" and s["side"] == "downstream")
    assert res["summary"]["bottlenecks"] == len(neck)


@pytest.mark.skipif(not os.environ.get("PK_TEST_VIDEO"), reason="set PK_TEST_VIDEO=<path to a pedestrian clip> to run the real detector")
def test_real_detector_on_a_clip():
    from app.ops import video_va

    sess = video_va._session("yolox_s")
    cap = cv2.VideoCapture(os.environ["PK_TEST_VIDEO"])
    ok, frame = cap.read()
    assert ok
    dets = video_va.detect_people(sess, frame)
    assert dets.shape[1] == 5 and len(dets) >= 1
