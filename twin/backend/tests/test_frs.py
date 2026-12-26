"""Pro model face recognition (FRS): person records, watchlist create/delete, person-alert search, webhook hits,
evidence, operator actions, role restriction and audit – against the mock Pro model server (tools/mf_mock.py)."""
import importlib.util
import os
import socket
import threading
from http.server import ThreadingHTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _jpg():
    import cv2
    import numpy as np
    img = np.full((160, 120, 3), 200, np.uint8)
    cv2.circle(img, (60, 70), 40, (90, 120, 180), -1)
    return cv2.imencode(".jpg", img)[1].tobytes()


@pytest.fixture(scope="module")
def mock(engine):
    spec = importlib.util.spec_from_file_location("mf_mock", os.path.join(ROOT, "tools", "mf_mock.py"))
    mm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mm)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    m = mm.Mock("test-key", mm.DEMO, 60, f"http://127.0.0.1:{port}")
    m.frs_every = 3600                                   # no background pushes during the test
    srv = ThreadingHTTPServer(("127.0.0.1", port), mm.handler(m))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = {"MF_BASE_URL": f"http://127.0.0.1:{port}", "MF_API_KEY": "test-key", "MF_ENABLED": "live",
           "MF_PUBLIC_URL": "http://portal.example:8000", "MF_AUTH_MODE": "token", "MF_SVC_USER": "metafusion"}
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    from app import db
    for c in m.cams:
        db.save_doc("mf_api_cam", {"id": c["cameraId"], "label": c["cameraLabel"], "lat": c["latitude"], "lon": c["longitude"],
                                   "location": c["cameraGroup"], "cam_uri": c["camUri"], "via": "Camera API"})
    yield m
    srv.shutdown()
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def test_person_watch_search_webhook(mock, client, H, engine):
    adm, op, field = H("admin"), H("operator"), H("field")
    # roles: field teams may not see biometric records
    assert client.get("/api/frs/persons", headers=field).status_code == 403
    bad = client.post("/api/frs/persons", headers=op, data={"name": "X"}, files={"file": ("a.txt", b"not an image", "text/plain")})
    assert bad.status_code == 400
    r = client.post("/api/frs/persons", headers=op, data={"name": "Ravi Kumar", "category": "Missing person", "reference": "MP-0042"},
                    files={"file": ("face.jpg", _jpg(), "image/jpeg")})
    assert r.status_code == 200, r.text
    p = r.json()
    pid = p["person_id"]
    assert p["registration_status"] == "registered" and p["has_face"]
    tok = op["Authorization"][7:]
    f = client.get(f"/api/frs/persons/{pid}/face.jpg?token={tok}")
    assert f.status_code == 200 and f.headers["content-type"] == "image/jpeg"

    # watchlist: the request carries the face, our pushUrl with the person id, and the service-account sign-in
    pv = client.post(f"/api/frs/persons/{pid}/watch/preview", headers=op, json={"cameras": [], "confidence": 0.6}).json()
    assert pv["request"]["fileUrl"].startswith("(") and "***" in pv["request"]["pushUrl"] and pv["request"]["confidence"] == 0.6
    w = client.post(f"/api/frs/persons/{pid}/watch", headers=op, json={"cameras": [mock.cams[0]["cameraId"]], "confidence": 0.6})
    assert w.status_code == 200, w.text
    wid = w.json()["watchlist_id"]
    mw = mock.watchlists[wid]
    assert mw["push"] == f"http://portal.example:8000/api/metafusion/frs/alerts?person={pid}" and mw["cams"] == [mock.cams[0]["cameraId"]]
    assert mw["auth"]["username"] == "metafusion"
    assert client.get(f"/api/frs/persons/{pid}", headers=op).json()["registration_status"] == "watching"

    # real-time hit on the webhook (service sign-in) → normalised detection with place, score, confidence, evidence
    from app.api.core import INGEST_KEY
    hit = mock._fr_alert(mock.cams[0], "Ravi Kumar", wid)
    assert client.post(f"/api/metafusion/frs/alerts?person={pid}", json=hit).status_code == 401
    r = client.post(f"/api/metafusion/frs/alerts?person={pid}", json=hit, headers={"x-api-key": INGEST_KEY})
    assert r.status_code == 200 and r.json()["accepted"] == 1, r.text
    assert client.post(f"/api/metafusion/frs/alerts?person={pid}", json=hit, headers={"x-api-key": INGEST_KEY}).json()["results"][0].get("duplicate")
    ev = client.get(f"/api/frs/events/{hit['alertId']}", headers=op).json()
    assert ev["person_id"] == pid and ev["watchlist_id"] == wid and ev["source"] == "webhook"
    assert ev["event_score"] == hit["eventScore"] and ev["detection_confidence"] == hit["objectAttributes"]["detectionConfidence"]
    assert ev["lon"] and ev["lat"] and ev["place_method"] and ev["camera_name"] == mock.cams[0]["cameraLabel"]
    assert set(ev["evidence"]) >= {"image", "frame"} and "image_url" not in ev and ev["object_coords"]
    img = client.get(f"/api/frs/events/{hit['alertId']}/evidence/image?token={tok}")
    assert img.status_code == 200 and img.content.startswith(b"<svg")          # fetched server-side with the API key

    # operator actions are kept as history
    a = client.post(f"/api/frs/events/{hit['alertId']}/action", headers=op, json={"action": "confirm", "note": "seen by field team"}).json()
    assert a["processing_status"] == "confirmed" and a["history"][-1]["action"] == "confirm"

    # past alerts for the photo (person-alert search)
    s = client.post(f"/api/frs/persons/{pid}/search", headers=op, json={"confidence": 0.5}).json()
    assert s["sent"] and s["count"] == 2 and s["new"] == 2
    assert {e["source"] for e in s["results"]} == {"webhook", "search"}

    st = client.get("/api/frs/status", headers=op).json()
    assert st["watchlists_active"] == 1 and st["persons"] >= 1 and "Age estimation" in st["unconfirmed_attributes"]

    # stop monitoring → DELETE on the Pro model, record back to registered
    d = client.delete(f"/api/frs/watchlists/{wid}", headers=op)
    assert d.status_code == 200 and not mock.watchlists[wid]["active"]
    assert client.get(f"/api/frs/persons/{pid}", headers=op).json()["registration_status"] == "registered"

    # every access is audited
    from app import db
    acts = {r["action"] for r in db.query_audit(limit=200, entity="person")}
    assert {"person_create", "face_view", "watchlist_create", "detection_view", "evidence_view", "person_search", "watchlist_delete"} <= acts

    # only the administrator may delete the record; that removes the photo and the detections
    assert client.delete(f"/api/frs/persons/{pid}", headers=op).status_code == 403
    r = client.delete(f"/api/frs/persons/{pid}", headers=adm).json()
    assert r["detections_removed"] == 3
    assert client.get(f"/api/frs/persons/{pid}/face.jpg?token={tok}").status_code == 404


def test_general_webhook_face_alert_goes_to_person_records(mock, client, H, engine):
    from app.api.core import INGEST_KEY
    hit = mock._fr_alert(mock.cams[1], "UnEnrolled")
    r = client.post("/api/metafusion/alerts", json=hit, headers={"x-api-key": INGEST_KEY})
    assert r.status_code == 200 and r.json()["accepted"] == 1
    rows = client.get("/api/frs/events?unmatched=true", headers=H("operator")).json()
    assert any(e["alert_id"] == hit["alertId"] and e["person_id"] is None for e in rows)


def test_dry_run_prepares_but_does_not_send(mock, client, H, monkeypatch):
    monkeypatch.setenv("MF_ENABLED", "dry-run")
    op = H("helpdesk")
    p = client.post("/api/frs/persons", headers=op, data={"name": "Lakshmi", "category": "Lost & found (reunite)"},
                    files={"file": ("f.jpg", _jpg(), "image/jpeg")}).json()
    n = len(mock.watchlists)
    w = client.post(f"/api/frs/persons/{p['person_id']}/watch", headers=op, json={}).json()
    assert w["status"] == "dry-run" and len(mock.watchlists) == n
    s = client.post(f"/api/frs/persons/{p['person_id']}/search", headers=op, json={}).json()
    assert not s["sent"] and s["request"]["fileUrl"].startswith("(")
    sim = client.post("/api/frs/simulate", headers=H("admin"), json={"person_id": p["person_id"]}).json()
    assert sim["person"]["person_id"] == p["person_id"]
    assert client.get(f"/api/frs/persons/{p['person_id']}", headers=op).json()["detections"] == 1
