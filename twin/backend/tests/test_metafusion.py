"""Metafusion CCTV: Excel ↔ Metafusion camera link, webhook auth, idempotent store, twin feed and correlation."""
import importlib
import os

import pytest

from inbox_fixture import build


@pytest.fixture(scope="module")
def mf(tmp_path_factory, engine):
    root = str(tmp_path_factory.mktemp("pushkaralu_data_mf"))
    os.environ["PDT_INBOX"] = root
    from app.services import inbox
    importlib.reload(inbox)
    inbox.CACHE = str(tmp_path_factory.mktemp("cache_mf"))
    inbox.ensure_folders()
    build(root)
    inbox.scan()
    from app import db
    from app.services import metafusion
    metafusion.inbox = inbox
    # one Metafusion camera a few metres from the Excel "Pushkar Ghat East" row, same name → automatic link
    db.save_doc("mf_api_cam", {"id": "mf-cam-1", "label": "Pushkar Ghat East", "lat": 17.00647, "lon": 81.76719,
                               "cam_uri": "rtsp://10.0.0.9/live", "cam_ip": "10.0.0.9", "via": "Camera API"})
    metafusion.startup(engine.world)
    return metafusion


def _crowd(aid, n, status="NORMAL"):
    attrs = {"Region Name": "region1", "crowdEstimate": n, "Threshold": 150, "Average Crowd Count": n}
    return {"alertId": aid, "cameraId": "mf-cam-1", "timeStamp": "2027-07-20T05:30:00Z", "taskId": "659baefa98110e3a0071bda6",
            "taskLabel": "Crowd Estimation", "eventType": "Crowd Estimation", "priority": "P1" if status == "OVERCROWD" else "P4",
            "eventScore": 0, "objectLabel": f"{status} : region1", "objectAttributes": attrs, "camUri": "10.0.0.9"}


def test_link_and_feed(mf, engine):
    w = engine.world
    rows, only = mf.match()
    r = next(x for x in rows if x["name"] == "Pushkar Ghat East")
    assert r["mf_id"] == "mf-cam-1" and r["state"] == "linked"
    cid = w.mf_links["mf-cam-1"]
    cam = w.d["cameras"][cid]
    assert cam["live_source"] == "metafusion"

    out = mf.receive(w, _crowd("A-1", 180, "OVERCROWD"))
    assert out["ok"] and out["placed"] and out["twin_alert"]
    assert mf.receive(w, _crowd("A-1", 180, "OVERCROWD")).get("duplicate")
    bad = mf.receive(w, {"alertId": "A-2"})
    assert not bad["ok"] and "cameraId" in bad["error"]
    assert mf.source_of(w, cid) == "Pro model" and cid.startswith("CCTV-")
    a = mf.alerts()[0]
    assert a["alert_id"] == "A-1" and a["crowd_estimate"] == 180 and a["crowd_status"] == "OVERCROWD"
    c = mf.correlations()[0]
    assert c["alert_id"] == "A-1" and c["band"] in ("High", "Critical") and c["obs_count"] == 180


def test_webhook_auth(mf, client, H):
    from app.api.core import INGEST_KEY
    url = "/api/metafusion/alerts"
    assert client.post(url, json=_crowd("B-1", 50)).status_code == 401
    assert client.post(url, json=_crowd("B-1", 50), headers={"Authorization": "Bearer nope"}).status_code == 401
    r = client.post(url, json=[_crowd("B-1", 50), _crowd("B-2", 60)], headers={"x-api-key": INGEST_KEY})
    assert r.status_code == 200, r.text
    # portal users see alerts; the raw payload never shows the camera stream address
    ad = H("admin")
    raw = client.get("/api/metafusion/alerts/A-1/raw", headers=ad).json()
    assert "10.0.0.9" not in str(raw)
    st = client.get("/api/metafusion/status", headers=ad).json()
    assert "'api_key'" not in str(st) and "svc_password" not in str(st) and "base_url" not in st
    m = client.get("/api/metafusion/map", headers=ad).json()
    assert m["alerts"]["features"]


def test_webhook_url(mf, client, H, monkeypatch):
    # Metafusion on the same server: default is this server's internal IP + port; the host stays hidden in the UI
    monkeypatch.setenv("MF_INTERNAL_IP", "10.1.2.3")
    p = client.get("/api/metafusion/register/preview", headers=H("admin")).json()
    assert p["webhook_from"] == "internal IP" and p["request"]["pushURL"] == "http://***/api/metafusion/alerts"
    assert p["request"]["authInfo"]["authUrl"] == "http://***/api/auth/token"
    monkeypatch.setenv("MF_PORT", "8000")
    assert mf.webhook_urls()[:2] == ("http://10.1.2.3:8000/api/metafusion/alerts", "http://10.1.2.3:8000/api/auth/token")
    monkeypatch.delenv("MF_INTERNAL_IP")
    assert mf.internal_ip()                                # detected
    monkeypatch.setenv("MF_PUBLIC_URL", "https://dt.example.in/")
    assert mf.webhook_urls()[0] == "https://dt.example.in/api/metafusion/alerts"
    monkeypatch.setenv("MF_PUSH_URL", "https://gw.example.in/api/metafusion/alerts")
    assert mf.webhook_urls()[0] == "https://gw.example.in/api/metafusion/alerts"


def test_va_overview_systems(mf, client, H):
    d = client.get("/api/va/overview?minutes=720", headers=H("admin")).json()
    sysd = {s["id"]: s for s in d["systems"]}
    assert set(sysd) == {"sim", "local", "pro"} and sysd["pro"]["name"] == "Pro model"
    crowd = next(t for t in d["tiles"] if t["id"] == "crowd")
    assert crowd["by_system"].get("pro", 0) > 0                    # the Pro model camera fed above
    assert "Metafusion" not in str(d)
    one = client.get("/api/va/overview?minutes=720&system=pro&analytic=crowd", headers=H("admin")).json()
    assert one["cameras"] and all(c["system"] == "pro" for c in one["cameras"])


def test_people_flow_past_now_future(client, H):
    h = H("admin")
    base = client.get("/api/agents/projection?aoi=AOI-1", headers=h).json()
    assert base["past"][-1] == [0.0, base["people_now"]] and base["plan"][0][1] == base["people_now"]
    assert base["plan"] == base["as_now"]                           # default settings = carry on as now
    more = client.get("/api/agents/projection?aoi=AOI-1&arrivals_pct=200", headers=h).json()
    less = client.get("/api/agents/projection?aoi=AOI-1&gates_open=0", headers=h).json()
    assert more["plan_end"] > base["plan_end"] > less["plan_end"]


def test_ghat_watch_past_and_next(client, H):
    H = H("admin")
    zl = client.get("/api/ghat-watch", headers=H).json()
    assert any(z["id"] == "Z-PG" for z in zl)
    d = client.get("/api/ghat-watch/Z-PG?past=60&ahead=30", headers=H).json()
    assert d["capacity"] > 0 and d["current"]["pct"] is not None
    assert all(-61 <= h["min"] < 0 for h in d["past"])
    assert [r["min"] for r in d["ahead"]] == [0, 5, 10, 15, 20, 25, 30]
    assert all(r["p10"] <= r["p50"] <= r["p90"] for r in d["ahead"])
    assert d["ahead"][0]["p50"] == d["current"]["density"]
    assert client.get("/api/ghat-watch/NOPE", headers=H).status_code == 404


def test_auto_register_default_tasks(mf, monkeypatch):
    calls = []
    monkeypatch.setenv("MF_ENABLED", "live")
    monkeypatch.setattr(mf, "_call", lambda method, path, body=None, timeout=15: calls.append(body) or (200, {"message": "ok", "data": {"id": "x"}}))
    mf.state["sync_ok"] = True
    mf.state["registration"] = None
    real = mf._docs
    monkeypatch.setattr(mf, "_docs", lambda kind: {} if kind in ("mf_reg", "mf_tasks") else real(kind))
    want = {"659baefa98110e3a0071bda6", "65d7465dfa080ceb48b6440a", "659baefa98110e3a0071bda9", "664304ad5a47efb23244ab6e",
            "66d188490fe484f60a379c47", "6729cb3918398cbb5b349b7c", "6729cb3918398cbb5b349b7d", "6826d01735a2dfa1ba2bfeb7",
            "6a01b88bc3fbb5692b26c573", "6ad1cee5415bd7aa2bf1073a"}
    rec = mf.auto_register()
    assert rec and rec["status"] == 200 and set(rec["task_ids"]) == want
    assert calls and set(calls[0]["cameras"][0]["tasks"]) == want
    assert mf.auto_register() is None and len(calls) == 1          # nothing changed → not registered again


def test_connection_settings_admin_only_and_secret_write_only(client, H):
    """The administrator enters the Pro model API link and token on screen; the token is never sent back."""
    adm = H("admin")
    r = client.put("/api/metafusion/settings", json={"base_url": "http://127.0.0.1:9", "api_key": "SECRET-TOKEN-1"}, headers=adm)
    assert r.status_code == 200, r.text
    assert "SECRET-TOKEN-1" not in r.text and r.json()["settings"]["api_key"]["set"]
    assert r.json()["settings"]["base_url"]["value"] == "http://127.0.0.1:9"
    assert "SECRET-TOKEN-1" not in client.get("/api/metafusion/settings", headers=adm).text
    assert client.put("/api/metafusion/settings", json={"base_url": "ftp://x"}, headers=adm).status_code == 400
    assert client.get("/api/metafusion/settings", headers=H("operator")).status_code == 403
    t = client.post("/api/metafusion/settings/test", headers=adm).json()
    assert t["ok"] is False and t["error"] and "SECRET-TOKEN-1" not in str(t)
    up = client.post("/api/metafusion/docs", files={"file": ("API guide.pdf", b"%PDF-1.4 test", "application/pdf")}, headers=adm).json()
    assert any(d["name"] == "API guide.pdf" for d in up["docs"])
    assert client.get("/api/metafusion/docs/API guide.pdf", headers=adm).content.startswith(b"%PDF")
    assert client.post("/api/metafusion/docs", files={"file": ("x.exe", b"MZ", "application/octet-stream")}, headers=adm).status_code == 400
    client.delete("/api/metafusion/docs/API guide.pdf", headers=adm)
    client.put("/api/metafusion/settings", json={"base_url": "", "api_key": "__clear__"}, headers=adm)


def test_alert_card_evidence(mf, engine, client, H, monkeypatch):
    """The alert card gets plain facts, the detection outline, and a local frame of the same camera when it has one."""
    import time
    from app.services import videova
    w = engine.world
    h = H("operator")
    assert mf._coords([{"x": 0.1, "y": 0.2}, {"x": 0.3, "y": 0.4}]) == [[[0.1, 0.2], [0.3, 0.4]]]
    assert mf._coords([[[10, 20], [30, 40], [30, 60]]]) == [[[10.0, 20.0], [30.0, 40.0], [30.0, 60.0]]]
    assert mf._coords([{"points": [{"x": 1, "y": 2}]}, "junk"]) == [[[1.0, 2.0]]] and mf._coords(None) == []
    # local feeds: same masked host + camera number, or the same port, find the feed; another host never does
    feeds = {"cam1": ({"id": "cam1", "camera_id": "CAM-A", "name": "Ghat – live RTSP camera 1", "source": "rtsp://u:p@203.0.113.10:560"}, None),
             "cam2": ({"id": "cam2", "camera_id": "CAM-B", "name": "Ghat – live RTSP camera 2", "source": "rtsp://u:p@203.0.113.10:562"}, None)}
    monkeypatch.setattr(videova, "scan", lambda: feeds)
    assert videova.match_feed(cam_name="pushkaralu-Cam2", cam_uri="203.0.*.*")[0] == "CAM-B"
    assert videova.match_feed(cam_name="x", cam_uri="rtsp://203.0.*.*:560/stream")[0] == "CAM-A"
    assert videova.match_feed(cam_name="pushkaralu-Cam2", cam_uri="10.1.*.*") is None
    # an alert from the linked camera, with a kept local frame of that moment
    cid = w.mf_links["mf-cam-1"]
    feeds["mine"] = ({"id": "mine", "camera_id": cid, "name": "Pushkar Ghat test feed", "source": "/x.mp4"}, None)
    t = time.time()
    videova._history[cid] = __import__("collections").deque([(t - 30, b"\xff\xd8old"), (t - 1, b"\xff\xd8now")], maxlen=10)
    ts = __import__("datetime").datetime.fromtimestamp(t, __import__("datetime").timezone.utc).isoformat().replace("+00:00", "Z")
    m = {"alertId": "PA-1", "cameraId": "mf-cam-1", "timeStamp": ts, "eventType": "Person Attribute", "priority": "P4",
         "eventScore": 0.97, "objectLabel": "Person Attribute Detection", "objectType": "person", "camName": "pushkaralu-Cam2",
         "objectCoords": [{"x": 0.3, "y": 0.5}, {"x": 0.4, "y": 0.8}],
         "objectAttributes": {"Upper Clothing Colour": "Red", "Carrying": "Backpack", "nested": {"a": 1}}}
    assert mf.receive(w, m)["ok"]
    ev = client.get("/api/metafusion/alerts/PA-1/evidence", headers=h).json()
    assert ev["event"] == "Person Attribute" and ev["camera"]["twin_id"] == cid and ev["camera"]["name"] == "pushkaralu-Cam2"
    assert ev["coords"] == [[[0.3, 0.5], [0.4, 0.8]]] and ev["attributes"] == {"Upper Clothing Colour": "Red", "Carrying": "Backpack"}
    assert ev["pictures"] == [] and ev["local"]["at_alert_time"] and ev["local"]["matched_by"] == "linked camera"
    tok = h["Authorization"].split()[1]
    r = client.get(f"/api/metafusion/evidence/PA-1/local?token={tok}")
    assert r.status_code == 200 and r.content == b"\xff\xd8now" and r.headers["content-type"] == "image/jpeg"
    assert client.get("/api/metafusion/evidence/PA-1/local").status_code == 401
    assert client.get("/api/metafusion/alerts/NOPE/evidence", headers=h).status_code == 404
