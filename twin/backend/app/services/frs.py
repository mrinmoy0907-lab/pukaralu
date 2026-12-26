"""Pro model (Metafusion) face recognition – person alerts and watchlists.

Components (integration note, section 2):
  FRS API connector     search a person's past alerts (POST /api/third-party/v2/person/alerts),
                        create / delete a person watchlist (POST /api/third-party/v2/watchlist, DELETE …/{watchlist-id})
  webhook receiver      /api/metafusion/frs/alerts (same sign-in as the camera webhook) – real-time watchlist hits
  person management     person_master + person_watchlist (watchlistId kept against the ICCC person)
  attribute processor   one normalised record per alertId (person, match score, detection confidence, camera, place, task)
  evidence handler      face crop / frame / clip URLs are stored server-side and fetched with the API key on demand
  GIS                   place from the linked twin camera (surveyed), else the alert's lat/lng, else the Pro model camera
  dashboard             Pro Model → Persons

Biometric data: only the roles in VIEW may read it, only MANAGE may change it, and every read of a person record,
face image or evidence and every change is written to the audit log. Face images are stored in DATA_DIR/persons
(re-encoded, metadata stripped). Detections older than PDT_FRS_RETENTION_DAYS (default 90) are purged.
Attributes the API does not define (age, gender, clothing, height …) are not assumed – see UNCONFIRMED.
"""
import base64
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, desc, func, insert, select, update

from .. import db
from ..config import DATA_DIR
from . import metafusion as mf

VIEW = ("R8", "R1", "R2", "R6")          # administrator, leadership, control room, help desk (missing persons)
MANAGE = ("R8", "R2", "R6")
FACE_DIR = os.path.join(DATA_DIR, "persons")
FR_TASK = "659baefa98110e3a0071bda7"
PATH_SEARCH = "/api/third-party/v2/person/alerts"
PATH_WATCH = "/api/third-party/v2/watchlist"
FRS_WEBHOOK = "/api/metafusion/frs/alerts"
RETENTION_DAYS = float(os.environ.get("PDT_FRS_RETENTION_DAYS", 90))
CATEGORIES = ("Missing person", "Lost & found (reunite)", "Watch-list (police)", "Vulnerable person", "Other")
UNCONFIRMED = ["Age estimation", "Gender classification", "Clothing colour", "Upper / lower garment", "Height or other physical characteristics",
               "Person-specific demographic profile", "A stable person master ID across all API operations"]
ACTIONS = {"acknowledge": "acknowledged", "confirm": "confirmed", "false_match": "false match", "close": "closed", "note": None}
_last = {"purge": 0.0}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso(v):
    """ISO 8601 UTC from an ISO string, a Unix time in ms or s, or a datetime."""
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
        x = float(v)
        return datetime.fromtimestamp(x / 1000 if x > 1e11 else x, timezone.utc).isoformat(timespec="seconds")
    try:
        return mf._parse_ts(str(v)).astimezone(timezone.utc).isoformat(timespec="seconds")
    except Exception:
        return None


def _user(u):
    return u.get("id") if isinstance(u, dict) else str(u or "system")


def _audit(user, action, ref, after=None):
    db.write_audit(None, _user(user), user.get("role") if isinstance(user, dict) else "SYS", action, "person", ref, None, after)


def mode():
    return mf.cfg()["enabled"]


# ------------------------------------------------------------------------------------------------ face image
def _clean_face(data):
    """Decode, keep the image only (EXIF / GPS metadata dropped), at most 1024 px. Raises ValueError if not an image."""
    if not data or len(data) > 8 * 1024 * 1024:
        raise ValueError("Give a face photo (JPEG or PNG, at most 8 MB)")
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("The file is not a JPEG or PNG photo")
    h, w = img.shape[:2]
    if min(h, w) < 40:
        raise ValueError("The photo is too small – the face should be at least 40 pixels across")
    if max(h, w) > 1024:
        k = 1024 / max(h, w)
        img = cv2.resize(img, (int(w * k), int(h * k)))
    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return jpg.tobytes()


def _face_path(pid):
    return os.path.join(FACE_DIR, f"{pid}.jpg")


def face(pid):
    p = _face_path(pid)
    if not os.path.exists(p):
        return None
    with open(p, "rb") as f:
        return f.read()


def _face_b64(pid):
    data = face(pid)
    if not data:
        raise ValueError("This person has no face photo")
    b = base64.b64encode(data).decode()
    return b if str(mf.cfg().get("frs_image_format", "data-uri")) == "raw" else "data:image/jpeg;base64," + b


# ------------------------------------------------------------------------------------------------ person master
def _row(t, **where):
    q = select(t)
    for k, v in where.items():
        q = q.where(t.c[k] == v)
    with db.engine.connect() as c:
        r = c.execute(q).first()
    return dict(r._mapping) if r else None


def create_person(name, category, reference, notes, face_bytes, user):
    name = (name or "").strip()
    if not name:
        raise ValueError("Give the person's name (or a case label such as 'Unknown child, Pushkar Ghat')")
    jpg = _clean_face(face_bytes)
    pid = "PRS-" + uuid.uuid4().hex[:8].upper()
    os.makedirs(FACE_DIR, exist_ok=True)
    with open(_face_path(pid), "wb") as f:
        f.write(jpg)
    try:
        os.chmod(_face_path(pid), 0o600)
    except OSError:
        pass
    row = {"person_id": pid, "person_name": name[:160], "category": category if category in CATEGORIES else "Other",
           "reference": (reference or "")[:120], "notes": (notes or "")[:2000], "registration_status": "registered",
           "face_file": os.path.basename(_face_path(pid)), "created": _now(), "created_by": _user(user), "updated": _now()}
    with db.engine.begin() as c:
        c.execute(insert(db.person_master).values(**row))
    _audit(user, "person_create", pid, {"name": row["person_name"], "category": row["category"], "reference": row["reference"]})
    return person(pid)


def update_person(pid, user, **kw):
    p = _row(db.person_master, person_id=pid)
    if not p:
        raise KeyError("No such person")
    vals = {k: (v or "")[:2000] for k, v in kw.items() if k in ("person_name", "category", "reference", "notes") and v is not None}
    if "category" in vals and vals["category"] not in CATEGORIES:
        vals["category"] = "Other"
    if kw.get("registration_status") in ("registered", "found", "closed"):
        vals["registration_status"] = kw["registration_status"]
    if kw.get("face_bytes"):
        with open(_face_path(pid), "wb") as f:
            f.write(_clean_face(kw["face_bytes"]))
        vals["face_file"] = os.path.basename(_face_path(pid))
    vals["updated"] = _now()
    with db.engine.begin() as c:
        c.execute(update(db.person_master).where(db.person_master.c.person_id == pid).values(**vals))
    if vals.get("registration_status") in ("found", "closed"):              # found / closed: stop monitoring
        for w in watchlists(pid):
            if w["status"] in ("active", "dry-run"):
                stop_watch(w["watchlist_id"], user)
    _audit(user, "person_update", pid, {k: v for k, v in vals.items() if k != "notes"})
    return person(pid)


def delete_person(pid, user):
    """Remove the person, the face photo, their detections and evidence links (watchlists are stopped first).
    The audit trail is kept."""
    if not _row(db.person_master, person_id=pid):
        raise KeyError("No such person")
    for w in watchlists(pid):
        if w["status"] in ("active", "dry-run"):
            stop_watch(w["watchlist_id"], user)
    with db.engine.begin() as c:
        ids = [r[0] for r in c.execute(select(db.person_detection_events.c.alert_id).where(db.person_detection_events.c.person_id == pid))]
        if ids:
            c.execute(delete(db.person_evidence).where(db.person_evidence.c.alert_id.in_(ids)))
            c.execute(delete(db.person_detection_events).where(db.person_detection_events.c.alert_id.in_(ids)))
        c.execute(delete(db.person_master).where(db.person_master.c.person_id == pid))
    try:
        os.remove(_face_path(pid))
    except OSError:
        pass
    _rm_sim(ids)
    _audit(user, "person_delete", pid, {"detections_removed": len(ids)})
    return {"deleted": pid, "detections_removed": len(ids)}


def watchlists(pid=None):
    q = select(db.person_watchlist).order_by(desc(db.person_watchlist.c.created))
    if pid:
        q = q.where(db.person_watchlist.c.person_id == pid)
    with db.engine.connect() as c:
        out = [dict(r._mapping) for r in c.execute(q)]
    for w in out:
        w["cameras"] = json.loads(w["cameras"] or "[]")
        if w["status"] in ("active", "dry-run") and w["end_date"] and w["end_date"] < _now():
            w["status_note"] = "end date passed"
    return out


def _stats():
    t = db.person_detection_events
    with db.engine.connect() as c:
        rows = c.execute(select(t.c.person_id, func.count(), func.max(t.c.event_timestamp)).group_by(t.c.person_id)).all()
    return {r[0]: (r[1], r[2]) for r in rows}


def persons():
    with db.engine.connect() as c:
        rows = [dict(r._mapping) for r in c.execute(select(db.person_master).order_by(desc(db.person_master.c.created)))]
    st, wl = _stats(), {}
    for w in watchlists():
        if w["status"] in ("active", "dry-run") and w["person_id"] not in wl:
            wl[w["person_id"]] = w
    for r in rows:
        n, last = st.get(r["person_id"], (0, None))
        w = wl.get(r["person_id"])
        r.update(detections=n, last_seen=last, has_face=os.path.exists(_face_path(r["person_id"])),
                 watch=({"watchlist_id": w["watchlist_id"], "status": w["status"], "end_date": w["end_date"],
                         "cameras": len(w["cameras"]) or "all"} if w else None))
        r.pop("face_file", None)
    return rows


def person(pid):
    p = _row(db.person_master, person_id=pid)
    if not p:
        return None
    p.pop("face_file", None)
    n, last = _stats().get(pid, (0, None))
    p.update(detections=n, last_seen=last, has_face=os.path.exists(_face_path(pid)), watchlists=watchlists(pid))
    return p


# ------------------------------------------------------------------------------------------------ FRS API connector
def push_url(pid):
    push, auth_url, how = mf.webhook_urls()
    root = push.split("/api/")[0] if "/api/" in push else push.rstrip("/")
    return f"{root}{FRS_WEBHOOK}?person={pid}", auth_url


def _auth_info(auth_url, mask):
    c = mf.cfg()
    if c["auth_mode"] != "token":
        return None
    return {"authUrl": auth_url, "username": c["svc_user"] or "(set MF_SVC_USER)", "password": "***" if mask else c["svc_password"]}


def _cam_ids(cameras):
    ids = [str(x).strip() for x in (cameras or []) if str(x).strip()]
    return ",".join(ids) if ids else ",".join(sorted(mf.mf_cameras()))      # none chosen → every Pro model camera


def watch_body(pid, cameras=None, start=None, end=None, confidence=None, mask=True):
    push, auth_url = push_url(pid)
    start = _iso(start) or _now()
    end = _iso(end) or (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(timespec="seconds")
    body = {"requestId": "wl-" + uuid.uuid4().hex[:12], "query": {"startDate": start, "cameraId": _cam_ids(cameras)},
            "fileUrl": "(face photo, base64)" if mask else _face_b64(pid), "endDate": end, "pushUrl": push}
    ai = _auth_info(auth_url, mask)
    if ai:
        body["authInfo"] = ai
    if confidence not in (None, ""):
        body["confidence"] = max(0.0, min(1.0, float(confidence)))
    if mask:
        import re
        body["pushUrl"] = re.sub(r"//[^/]+", "//***", body["pushUrl"])
        if ai:
            body["authInfo"]["authUrl"] = re.sub(r"//[^/]+", "//***", ai["authUrl"])
    return body


def start_watch(pid, user, cameras=None, start=None, end=None, confidence=None):
    """Create the Pro model watchlist for a person and keep its watchlistId against the ICCC person."""
    p = _row(db.person_master, person_id=pid)
    if not p:
        raise KeyError("No such person")
    if p["registration_status"] in ("found", "closed"):
        raise ValueError("This person is marked found / closed – reopen the record first")
    m = mode()
    if m == "off":
        raise RuntimeError("The Pro model integration is switched off")
    body = watch_body(pid, cameras, start, end, confidence, mask=False)
    rec = {"person_id": pid, "request_id": body["requestId"], "start_date": body["query"]["startDate"], "end_date": body["endDate"],
           "cameras": json.dumps([x for x in (cameras or []) if x]), "confidence": body.get("confidence", 0.5),
           "created": _now(), "created_by": _user(user)}
    if m != "live":
        rec.update(watchlist_id="DRY-" + uuid.uuid4().hex[:10], status="dry-run",
                   message="Dry run: the request was prepared but not sent. Switch the Pro model connection to Live to start monitoring.")
    else:
        code, js = mf._call("POST", PATH_WATCH, body, timeout=30)
        d = js.get("data") if isinstance(js.get("data"), dict) else js
        wid = (d or {}).get("watchlistId") or js.get("watchlistId") or (d or {}).get("id")
        if code >= 300 or not wid:
            msg = js.get("message") or (js.get("error") or [None])[0] or f"HTTP {code}"
            _audit(user, "watchlist_failed", pid, {"status": code, "message": str(msg)[:300]})
            raise RuntimeError(f"The Pro model did not create the watchlist: {msg}")
        rec.update(watchlist_id=str(wid), status="active", message=str(js.get("message") or "Watchlist created")[:500])
    with db.engine.begin() as c:
        c.execute(insert(db.person_watchlist).values(**rec))
        c.execute(update(db.person_master).where(db.person_master.c.person_id == pid).values(registration_status="watching", updated=_now()))
    _audit(user, "watchlist_create", pid, {"watchlist_id": rec["watchlist_id"], "status": rec["status"], "end": rec["end_date"],
                                           "cameras": rec["cameras"], "confidence": rec["confidence"]})
    return dict(rec, cameras=json.loads(rec["cameras"]))


def stop_watch(wid, user):
    w = _row(db.person_watchlist, watchlist_id=wid)
    if not w:
        raise KeyError("No such watchlist")
    msg = "Watchlist deleted"
    if w["status"] == "active" and mode() == "live":
        code, js = mf._call("DELETE", f"{PATH_WATCH}/{wid}", None, timeout=20)
        if code == 404:
            msg = "The Pro model no longer had this watchlist – marked stopped"
        elif code >= 300:
            raise RuntimeError(f"The Pro model did not delete the watchlist: {js.get('message') or 'HTTP %s' % code}")
    elif w["status"] == "dry-run":
        msg = "Dry-run watchlist stopped (nothing was sent to the Pro model)"
    with db.engine.begin() as c:
        c.execute(update(db.person_watchlist).where(db.person_watchlist.c.watchlist_id == wid)
                  .values(status="deleted", deleted=_now(), deleted_by=_user(user), message=msg))
        left = c.execute(select(func.count()).select_from(db.person_watchlist).where(db.person_watchlist.c.person_id == w["person_id"])
                         .where(db.person_watchlist.c.status.in_(("active", "dry-run")))).scalar()
        if not left:
            c.execute(update(db.person_master).where(db.person_master.c.person_id == w["person_id"])
                      .where(db.person_master.c.registration_status == "watching").values(registration_status="registered", updated=_now()))
    _audit(user, "watchlist_delete", w["person_id"], {"watchlist_id": wid, "message": msg})
    return {"watchlist_id": wid, "status": "deleted", "message": msg}


def search(world, pid, user, start=None, end=None, cameras=None, confidence=None):
    """Past face-recognition alerts for the person's photo. Results are stored like webhook hits (source 'search')."""
    if not _row(db.person_master, person_id=pid):
        raise KeyError("No such person")
    end_iso = _iso(end) or _now()
    start_iso = _iso(start) or (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    body = {"requestId": "ps-" + uuid.uuid4().hex[:12], "fileUrl": None, "startDate": start_iso, "endDate": end_iso,
            "cameraId": _cam_ids(cameras), "confidence": max(0.0, min(1.0, float(confidence))) if confidence not in (None, "") else 0.5}
    m = mode()
    if m != "live":
        prev = dict(body, fileUrl="(face photo, base64)")
        _audit(user, "person_search_preview", pid, {"start": start_iso, "end": end_iso})
        return {"sent": False, "mode": m, "request": prev, "results": [],
                "message": "Dry run: this is the request the portal would send. Switch the Pro model connection to Live to search."}
    body["fileUrl"] = _face_b64(pid)
    code, js = mf._call("POST", PATH_SEARCH, body, timeout=60)
    if code >= 300:
        raise RuntimeError(f"The Pro model search failed: {js.get('message') or 'HTTP %s' % code}")
    res = js.get("results")
    if res is None and isinstance(js.get("data"), (list, dict)):
        res = js["data"] if isinstance(js["data"], list) else js["data"].get("results")
    res = res or []
    new = 0
    for r in res:
        m2 = {"alertId": r.get("id"), "timeStamp": r.get("timestamp"), "objectLabel": r.get("label"), "cameraId": r.get("camId"),
              "frameUrl": r.get("frameUrl"), "blobUrl": r.get("blobUrl"), "eventScore": r.get("score"), "eventType": "Facial Recognition",
              "objectType": "person", "taskId": FR_TASK}
        if m2["alertId"] and on_alert(world, m2, person_hint=pid, source="search", raw=r).get("new"):
            new += 1
    _audit(user, "person_search", pid, {"start": start_iso, "end": end_iso, "results": len(res), "new": new})
    return {"sent": True, "mode": m, "status": js.get("status", code), "message": js.get("message"), "count": len(res), "new": new,
            "results": events(pid=pid, limit=200)}


# ------------------------------------------------------------------------------------------------ webhook / attribute processor
def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _det_conf(a):
    for k, v in (a or {}).items():
        kk = k.lower().replace(" ", "").replace("_", "")
        if kk in ("detectionconfidence", "detectionscore", "facedetectionconfidence", "confidence"):
            return _num(v)
    return None


def _resolve(m, hint):
    if hint and _row(db.person_master, person_id=hint):
        return hint, None
    wid = m.get("watchlistId") or m.get("watchListId")
    if wid:
        w = _row(db.person_watchlist, watchlist_id=str(wid))
        if w:
            return w["person_id"], w["watchlist_id"]
    lab = str(m.get("objectLabel") or "").strip().lower()
    if lab and lab not in ("unenrolled", "not enrolled", "unknown"):
        with db.engine.connect() as c:
            hits = [r[0] for r in c.execute(select(db.person_master.c.person_id).where(func.lower(db.person_master.c.person_name) == lab))]
        if len(hits) == 1:
            return hits[0], None
    return None, None


def _place(world, cam_id, m):
    cid = mf.twin_camera_for(world, cam_id) if cam_id else None
    if cid and cid in world.d["cameras"]:
        lon, lat = world.camera_ll(cid)
        return cid, lon, lat, "twin camera (surveyed)"
    if m.get("lat") not in (None, "") and (m.get("lng") or m.get("lon")) not in (None, ""):
        return None, _num(m.get("lng") or m.get("lon")), _num(m.get("lat")), "Pro model alert"
    c = mf.mf_cameras().get(cam_id or "") or {}
    if c.get("lat") is not None and c.get("lon") is not None:
        return None, c["lon"], c["lat"], "Pro model camera"
    return None, None, None, "not placed"


def on_alert(world, m, person_hint=None, source="webhook", raw=None):
    """Normalise one face-recognition alert into person_detection_events (+ evidence). Idempotent on alertId."""
    aid = str(m.get("alertId") or "")
    if not aid:
        return {"ok": False, "error": "alertId missing"}
    pid, wid = _resolve(m, person_hint)
    old = _row(db.person_detection_events, alert_id=aid)
    if old:
        if pid and not old["person_id"]:
            with db.engine.begin() as c:
                c.execute(update(db.person_detection_events).where(db.person_detection_events.c.alert_id == aid).values(person_id=pid))
        return {"ok": True, "duplicate": True, "alert_id": aid}
    if pid and not wid:
        act = [w for w in watchlists(pid) if w["status"] in ("active", "dry-run")]
        wid = act[0]["watchlist_id"] if act else None
    a = mf._attrs(m) if m.get("objectAttributes") or m.get("description") else {}
    cam_id = str(m.get("cameraId") or m.get("camId") or "")
    mc = mf.mf_cameras().get(cam_id) or {}
    twin, lon, lat, how = _place(world, cam_id, m)
    coords = mf._coords(m.get("objectCoords"))
    row = {"alert_id": aid, "person_id": pid, "watchlist_id": wid, "source": source, "event_type": m.get("eventType") or "Facial Recognition",
           "priority": m.get("priority"), "event_timestamp": _iso(m.get("timeStamp") or m.get("timestamp")) or _now(),
           "event_score": _num(m.get("eventScore") if m.get("eventScore") is not None else m.get("score")),
           "detection_confidence": _det_conf(a), "label": str(m.get("objectLabel") or "")[:160] or None, "camera_id": cam_id or None,
           "camera_name": (m.get("camName") or mc.get("label") or None), "twin_camera_id": twin,
           "location": m.get("location") or mc.get("location"), "lon": lon, "lat": lat, "place_method": how,
           "object_type": m.get("objectType") or "person", "object_coords": json.dumps(coords) if coords else None,
           "attributes": json.dumps({k: v for k, v in a.items() if not isinstance(v, (dict, list))}) if a else None,
           "task_id": m.get("taskId"), "task_label": m.get("taskLabel"), "received": _now(), "processing_status": "new"}
    ev = {"alert_id": aid, "image_url": m.get("imageUrl"), "frame_url": m.get("frameUrl"), "video_url": m.get("videoUrl"),
          "blob_url": m.get("blobUrl"), "raw": json.dumps(raw if raw is not None else m, ensure_ascii=False)[:20000]}
    with db.engine.begin() as c:
        c.execute(insert(db.person_detection_events).values(**row))
        c.execute(insert(db.person_evidence).values(**ev))
    if pid:
        p = _row(db.person_master, person_id=pid) or {}
        world.emit("person_match", {"alert_id": aid, "person_id": pid, "category": p.get("category"), "camera": row["camera_name"] or cam_id,
                                    "score": row["event_score"], "lon": lon, "lat": lat, "ts": row["event_timestamp"], "source": source})
    _purge()
    return {"ok": True, "new": True, "alert_id": aid, "person_id": pid, "placed": lon is not None}


def is_face(m):
    t = str(m.get("eventType") or m.get("taskLabel") or "").lower()
    return m.get("taskId") == FR_TASK or "facial" in t or "face recog" in t


# ------------------------------------------------------------------------------------------------ queries / operator actions
def _ev_out(r, names):
    ev = r.pop("_ev", None) or {}
    r["person_name"] = names.get(r["person_id"])
    r["evidence"] = [k for k, col in (("image", "image_url"), ("frame", "frame_url"), ("blob", "blob_url"), ("video", "video_url")) if ev.get(col)]
    for k in ("object_coords", "attributes"):
        r[k] = json.loads(r[k]) if r.get(k) else None
    r["ts_ist"] = mf._parse_ts(r["event_timestamp"]).astimezone(mf.IST).isoformat(timespec="seconds") if r.get("event_timestamp") else None
    return r


def events(pid=None, limit=300, status=None, unmatched=None):
    t, e = db.person_detection_events, db.person_evidence
    q = (select(t, e.c.image_url, e.c.frame_url, e.c.blob_url, e.c.video_url).join(e, e.c.alert_id == t.c.alert_id, isouter=True)
         .order_by(desc(t.c.event_timestamp)).limit(limit))
    if pid:
        q = q.where(t.c.person_id == pid)
    if unmatched:
        q = q.where(t.c.person_id.is_(None))
    if status:
        q = q.where(t.c.processing_status == status)
    with db.engine.connect() as c:
        rows = [dict(r._mapping) for r in c.execute(q)]
        names = {r[0]: r[1] for r in c.execute(select(db.person_master.c.person_id, db.person_master.c.person_name))}
    out = []
    for r in rows:
        r["_ev"] = {k: r.pop(k) for k in ("image_url", "frame_url", "blob_url", "video_url")}
        out.append(_ev_out(r, names))
    return out


def event(alert_id):
    r = _row(db.person_detection_events, alert_id=alert_id)
    if not r:
        return None
    r["_ev"] = _row(db.person_evidence, alert_id=alert_id) or {}
    names = {}
    if r["person_id"]:
        p = _row(db.person_master, person_id=r["person_id"]) or {}
        names[r["person_id"]] = p.get("person_name")
        r["person_category"] = p.get("category")
    out = _ev_out(r, names)
    with db.engine.connect() as c:
        out["history"] = [dict(x._mapping) for x in c.execute(select(db.person_alert_history).where(db.person_alert_history.c.alert_id == alert_id)
                                                               .order_by(db.person_alert_history.c.id))]
        tw = c.execute(select(db.mf_alert.c.twin_alert_id).where(db.mf_alert.c.alert_id == alert_id)).first()
    out["twin_alert_id"] = tw[0] if tw else None
    return out


def act(alert_id, action, user, note=None, person_id=None):
    r = _row(db.person_detection_events, alert_id=alert_id)
    if not r:
        raise KeyError("No such detection")
    if action not in ACTIONS and action != "assign":
        raise ValueError("Unknown action")
    vals = {}
    if ACTIONS.get(action):
        vals["processing_status"] = ACTIONS[action]
    if action == "assign":
        if not _row(db.person_master, person_id=person_id or ""):
            raise ValueError("Choose a registered person")
        vals["person_id"] = person_id
    with db.engine.begin() as c:
        if vals:
            c.execute(update(db.person_detection_events).where(db.person_detection_events.c.alert_id == alert_id).values(**vals))
        c.execute(insert(db.person_alert_history).values(alert_id=alert_id, ts=_now(), user=_user(user), action=action,
                                                         note=(note or "")[:1000] or None))
    _audit(user, "detection_" + action, r["person_id"] or alert_id, {"alert_id": alert_id, **vals})
    return event(alert_id)


SIM_DIR = os.path.join(FACE_DIR, "sim")


def evidence(alert_id, kind):
    col = {"image": "image_url", "frame": "frame_url", "video": "video_url", "blob": "blob_url"}.get(kind)
    ev = _row(db.person_evidence, alert_id=alert_id)
    if not col or not ev or not ev.get(col):
        raise KeyError("No such evidence")
    u = ev[col]
    if u.startswith("local:sim/"):                       # training sightings: a frame of a local camera feed
        f = os.path.join(SIM_DIR, os.path.basename(u[10:]))
        if not os.path.isfile(f):
            raise KeyError("No such evidence")
        return open(f, "rb").read(), "image/jpeg"
    return mf.evidence(u)


def _rm_sim(ids):
    for a in ids:
        for k in ("frame", "image"):
            try:
                os.remove(os.path.join(SIM_DIR, f"{a}_{k}.jpg"))
            except OSError:
                pass


def sim_evidence(alert_id):
    """Training only: take the latest frame of a running local camera feed, find the largest person and cut out the
    head. Returns (twin camera id, objectCoords, {image, frame}) or None when no local feed shows a person."""
    try:
        import cv2
        import numpy as np
        from . import videova
    except Exception:
        return None
    det = None
    for cid in list(getattr(videova, "_history", {}) or {}):
        last = videova.latest_plain(cid)
        if not last:
            continue
        img = cv2.imdecode(np.frombuffer(last[1], np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        det = det or videova.Detector()
        boxes, scores = det.detect(img, 0.4)
        cand = [(float(sc), b) for b, sc in zip(boxes, scores) if b[3] > 40 and 1.6 <= b[3] / max(1.0, b[2]) <= 4.0]
        if not cand:
            continue
        x, y, w, h = max(cand, key=lambda c: c[0])[1]
        H, Wd = img.shape[:2]
        hs = max(12.0, h * 0.2)                          # head: upper part of the (padded) person box
        hx, hy = x + w / 2 - hs / 2, y + h * 0.07
        x0, y0, x1, y1 = int(max(0, hx - hs * .25)), int(max(0, hy - hs * .15)), int(min(Wd, hx + hs * 1.25)), int(min(H, hy + hs * 1.25))
        crop = cv2.resize(img[y0:y1, x0:x1], (160, int(160 * (y1 - y0) / max(1, x1 - x0))), interpolation=cv2.INTER_CUBIC)
        os.makedirs(SIM_DIR, exist_ok=True)
        cv2.imwrite(os.path.join(SIM_DIR, alert_id + "_frame.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        cv2.imwrite(os.path.join(SIM_DIR, alert_id + "_image.jpg"), crop, [cv2.IMWRITE_JPEG_QUALITY, 90])
        q = lambda a, b: {"x": round(a / Wd, 4), "y": round(b / H, 4)}
        coords = [q(x0, y0), q(x1, y0), q(x1, y1), q(x0, y1)]
        return cid, coords, {"image": f"local:sim/{alert_id}_image.jpg", "frame": f"local:sim/{alert_id}_frame.jpg"}
    return None


def monitoring():
    t = db.person_detection_events
    day = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    with db.engine.connect() as c:
        n_p = c.execute(select(func.count()).select_from(db.person_master)).scalar()
        n_w = c.execute(select(func.count()).select_from(db.person_watchlist).where(db.person_watchlist.c.status.in_(("active", "dry-run")))).scalar()
        n_d = c.execute(select(func.count()).select_from(t).where(t.c.event_timestamp >= day)).scalar()
        n_u = c.execute(select(func.count()).select_from(t).where(t.c.processing_status == "new").where(t.c.person_id.isnot(None))).scalar()
        last = c.execute(select(func.max(t.c.received)).where(t.c.source == "webhook")).scalar()
    push, _ = push_url("{person}")
    import re
    return {"mode": mode(), "persons": n_p, "watchlists_active": n_w, "detections_24h": n_d, "to_review": n_u, "last_webhook": last,
            "push_url": re.sub(r"//[^/]+", "//***", push), "retention_days": RETENTION_DAYS, "categories": list(CATEGORIES),
            "unconfirmed_attributes": UNCONFIRMED, "configured": bool(mf.cfg()["base_url"])}


def _purge(force=False):
    if not force and time.time() - _last["purge"] < 3600:
        return 0
    _last["purge"] = time.time()
    cut = (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat(timespec="seconds")
    t = db.person_detection_events
    with db.engine.begin() as c:
        ids = [r[0] for r in c.execute(select(t.c.alert_id).where(t.c.event_timestamp < cut))]
        if ids:
            c.execute(delete(db.person_evidence).where(db.person_evidence.c.alert_id.in_(ids)))
            c.execute(delete(t).where(t.c.alert_id.in_(ids)))
    _rm_sim(ids)
    if ids:
        db.write_audit(None, "system", "SYS", "detections_purged", "person", "retention", None, {"removed": len(ids), "before": cut})
    return len(ids)
