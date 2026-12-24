"""Pro model (Metafusion ICCC video analytics) integration.

Set up in the portal (Admin > Pro Model): the platform's API address and key, the webhook security, the analytics
(tasks) to subscribe, and the vendor's API document (PDF / Word, kept for reference). The address, key and passwords
are kept on the server (``<var>/promodel.json``) and are never sent back to the browser (only "set / not set").

* Camera API ``GET {base}/api/third-party/v1/cameras`` -> the Pro model's cameras, matched to twin cameras by name
  or by distance (<= 50 m); a match can be set by hand.
* Registration ``POST {base}/api/third-party/v1/iccc`` with the linked cameras, the tasks and our webhook URL
  (preview first; "live" mode only).
* Webhook ``POST /api/promodel/alerts``: each alert is checked, kept unchanged (``promodel_alerts.jsonl``), mapped to
  a twin camera and fed into the twin through the same paths as the local model: crowd counts replace the camera's
  SIM count, other tasks become VA events and alerts. Webhook security: a bearer token (from
  ``POST /api/promodel/token`` with the service account, or the fixed webhook key) and / or an IP allow-list.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import ssl
import threading
import time
import urllib.request
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from ..config import get_settings

log = logging.getLogger("pushkaralu.promodel")

TASKS = {
    "659baefa98110e3a0071bda5": ("License Plate Recognition", "anpr"),
    "659baefa98110e3a0071bda6": ("Crowd Estimation", "people_count"),
    "65d7465dfa080ceb48b6440a": ("Crowd Count", "people_count"),
    "659baefa98110e3a0071bda7": ("Facial Recognition", "face"),
    "659baefa98110e3a0071bda8": ("Abandoned Bag Alert", "abandoned_object"),
    "659baefa98110e3a0071bda9": ("Intruder Alert", "intrusion"),
    "659baefa98110e3a0071bdaa": ("Camera Tampering", "camera_health"),
    "659baefa98110e3a0071bdab": ("Person Slip Detection", "fall"),
    "660e73969bf586ea03b5c762": ("Wrong Way", "vehicle_intrusion"),
    "664304ad5a47efb23244ab6d": ("Violence Detection", "violence"),
    "664304ad5a47efb23244ab6e": ("Loitering", "loitering"),
    "669e6eca5ab7d13ad8717c23": ("Woman In Isolation", "women_safety"),
    "669e6eca5ab7d13ad8717c24": ("Woman Hailing Help", "women_safety"),
    "66d188490fe484f60a379c47": ("Queue Management", "people_count"),
    "6826d01735a2dfa1ba2bfeb7": ("Water Level Detection", "water_level"),
    "6826d01735a2dfa1ba2bfeb8": ("Debris Detection", "other"),
    "68a9cf707e2413d6a9f17462": ("ATCC", "vehicle_count"),
    "674f1e4e4f3f0d4b8c8b4567": ("Fire and Smoke Detection", "fire_smoke"),
    "6a01b88bc3fbb5692b26c573": ("Traffic Congestion", "traffic_jam"),
    "6ad1cee5415bd7aa2bf1073a": ("Edge Crossing", "intrusion"),
    "6adf0370c1ce8414651ef4c4": ("Weapon Detection", "weapon"),
    "6a545d6a6780e83d2e90dd0c": ("Intrusion", "intrusion"),
}
RECOMMENDED = ["659baefa98110e3a0071bda6", "65d7465dfa080ceb48b6440a", "659baefa98110e3a0071bda8", "659baefa98110e3a0071bdab",
               "664304ad5a47efb23244ab6e", "669e6eca5ab7d13ad8717c23", "6826d01735a2dfa1ba2bfeb7", "674f1e4e4f3f0d4b8c8b4567",
               "6a01b88bc3fbb5692b26c573", "6ad1cee5415bd7aa2bf1073a", "6adf0370c1ce8414651ef4c4"]
SEVERITY = {"P1": "Critical", "P2": "High", "P3": "Medium", "P4": "Low"}
DEFAULTS = {"enabled": "dry-run", "base_url": "", "api_key": "", "tls_verify": True, "public_url": "", "auth_mode": "token",
            "svc_user": "pushkaralu-dt", "svc_password": "", "webhook_key": "", "allowed_ips": "", "consumer_name": "pushkaralu-dt",
            "tasks": RECOMMENDED, "links": {}, "match_m": 50}
SECRETS = ("api_key", "svc_password", "webhook_key")
REG_PATH, CAM_PATH = "/api/third-party/v1/iccc", "/api/third-party/v1/cameras"
WEBHOOK, TOKEN = "/api/promodel/alerts", "/api/promodel/token"

_lock = threading.RLock()
state = {"cameras": [], "last_sync": None, "sync_error": None, "last_alert": None, "registration": None, "test": None}
_alerts: deque = deque(maxlen=1000)
_tokens: dict[str, float] = {}
_seen_ids: set[str] = set()


def _var() -> Path:
    p = Path(get_settings().results_dir).parent
    p.mkdir(parents=True, exist_ok=True)
    return p


def cfg_path() -> Path:
    return _var() / "promodel.json"


def docs_dir() -> Path:
    p = _var() / "promodel_docs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def cfg() -> dict:
    c = json.loads(json.dumps(DEFAULTS))
    try:
        c.update(json.loads(cfg_path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    if not c.get("webhook_key"):
        c["webhook_key"] = secrets.token_urlsafe(24)
        _save(c)
    return c


def _save(c: dict) -> None:
    p = cfg_path()
    p.write_text(json.dumps(c, indent=1), encoding="utf-8")
    try:
        p.chmod(0o600)
    except OSError:
        pass


def set_cfg(body: dict) -> dict:
    """Update from the admin form; empty secret fields keep the stored value."""
    with _lock:
        c = cfg()
        for k, v in body.items():
            if k not in DEFAULTS or k == "links":
                continue
            if k in SECRETS and (v is None or v == ""):
                continue
            if k == "enabled" and v not in ("off", "dry-run", "live"):
                raise ValueError("mode must be off, dry-run or live")
            if k == "base_url" and v and not re.match(r"^https?://", str(v)):
                raise ValueError("the API address must start with http:// or https://")
            if k == "tasks":
                v = [t for t in v if t in TASKS]
            c[k] = v.rstrip("/") if k in ("base_url", "public_url") and isinstance(v, str) else v
        _save(c)
    return public_cfg()


def public_cfg(request_base: str | None = None) -> dict:
    c = cfg()
    out = {k: v for k, v in c.items() if k not in SECRETS}
    out.update({f"{k}_set": bool(c.get(k)) for k in SECRETS})
    root = (c.get("public_url") or request_base or "").rstrip("/")
    out.update(webhook_url=root + WEBHOOK, token_url=root + TOKEN, base_url_set=bool(c.get("base_url")),
               task_list=[{"id": k, "name": v[0], "analytic": v[1], "recommended": k in RECOMMENDED} for k, v in TASKS.items()])
    return out


def webhook_key() -> str:
    """Shown once on request to an admin (to give to the vendor)."""
    return cfg()["webhook_key"]


# ---------------------------------------------------------------------------------------------- documents
def docs() -> list[dict]:
    return [{"name": p.name, "size_kb": round(p.stat().st_size / 1e3, 1),
             "added": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")}
            for p in sorted(docs_dir().iterdir()) if p.is_file()]


def add_doc(name: str, fileobj) -> dict:
    safe = re.sub(r"[^A-Za-z0-9._ ()-]+", "_", Path(name or "document").name)[:120] or "document"
    p = docs_dir() / safe
    with open(p, "wb") as fh:
        while chunk := fileobj.read(1 << 20):
            fh.write(chunk)
    return {"name": safe, "size_kb": round(p.stat().st_size / 1e3, 1)}


def doc_path(name: str) -> Path:
    p = docs_dir() / Path(name).name
    if not p.is_file():
        raise KeyError(name)
    return p


# ---------------------------------------------------------------------------------------------- platform calls
def _call(method: str, path: str, body: dict | None = None, timeout: float = 15):
    c = cfg()
    if not c["base_url"]:
        raise ValueError("the Pro model API address is not set")
    req = urllib.request.Request(c["base_url"] + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "Accept": "application/json",
                                          **({"Authorization": c["api_key"]} if c["api_key"] else {})})
    ctx = None
    if c["base_url"].startswith("https"):
        ctx = ssl.create_default_context()
        if not c.get("tls_verify", True):
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read() or b"null")
        except ValueError:
            return exc.code, None


def test() -> dict:
    t0 = time.time()
    try:
        st, body = _call("GET", CAM_PATH, timeout=8)
        n = len(_camera_rows(body))
        res = {"ok": st == 200, "status": st, "cameras": n, "ms": int(1000 * (time.time() - t0)),
               "text": f"Connected: {n} cameras" if st == 200 else f"The platform answered {st}"}
    except Exception as exc:  # noqa: BLE001
        res = {"ok": False, "status": None, "text": f"Not reachable: {str(exc)[:200]}"}
    state["test"] = {**res, "at": _now()}
    return res


def _camera_rows(body) -> list[dict]:
    rows = body.get("data", body) if isinstance(body, dict) else body
    if isinstance(rows, dict):
        rows = rows.get("cameras") or rows.get("items") or []
    return rows if isinstance(rows, list) else []


def sync_cameras(world=None) -> dict:
    st, body = _call("GET", CAM_PATH)
    if st != 200:
        state["sync_error"] = f"Camera API answered {st}"
        raise ValueError(state["sync_error"])
    cams = []
    for r in _camera_rows(body):
        cams.append({"id": str(r.get("cameraId") or r.get("id") or ""), "label": r.get("cameraLabel") or r.get("name"),
                     "group": r.get("cameraGroup"), "location": r.get("cameraLocation"), "lat": r.get("latitude"), "lon": r.get("longitude"),
                     "has_uri": bool(r.get("camUri")), "_uri": r.get("camUri")})
    with _lock:
        state.update(cameras=cams, last_sync=_now(), sync_error=None)
    if world is not None:
        auto_link(world)
    return {"cameras": len(cams), "linked": len(cfg()["links"])}


def auto_link(world) -> dict:
    """Pro model camera -> twin camera: same name, else nearest within match_m metres. Hand-set links are kept."""
    import math

    with _lock:
        c = cfg()
        links = dict(c["links"])
        names = {re.sub(r"[^a-z0-9]+", "", (x.props.get("name") or x.camera_id).lower()): x.camera_id for x in world.cams}
        for m in state["cameras"]:
            if not m["id"] or m["id"] in links:
                continue
            hit = names.get(re.sub(r"[^a-z0-9]+", "", str(m.get("label") or "").lower()))
            if hit is None and m.get("lat") is not None and m.get("lon") is not None:
                lat, lon = float(m["lat"]), float(m["lon"])
                best = min(((math.hypot((x.lon - lon) * 111320 * math.cos(math.radians(lat)), (x.lat - lat) * 110540), x.camera_id)
                            for x in world.cams), default=(1e9, None))
                hit = best[1] if best[0] <= c["match_m"] else None
            if hit:
                links[m["id"]] = hit
        c["links"] = links
        _save(c)
        return links


def set_link(mf_id: str, twin_id: str | None) -> dict:
    with _lock:
        c = cfg()
        if twin_id:
            c["links"][mf_id] = twin_id
        else:
            c["links"].pop(mf_id, None)
        _save(c)
        return c["links"]


def registration(mask: bool = True, request_base: str | None = None) -> dict:
    c = cfg()
    pc = public_cfg(request_base)
    uris = {m["id"]: m.get("_uri") for m in state["cameras"]}
    cams = [{"camUri": ("rtsp://•••" if mask else uris.get(k)), "tasks": c["tasks"]} for k in c["links"] if uris.get(k)]
    body = {"name": c["consumer_name"], "cameras": cams, "pushURL": pc["webhook_url"]}
    if c["auth_mode"] == "token":
        body["authInfo"] = {"authUrl": pc["token_url"], "username": c["svc_user"], "password": "•••" if mask else c["svc_password"]}
    return body


def register(request_base: str | None = None) -> dict:
    c = cfg()
    if c["enabled"] != "live":
        raise PermissionError("switch the mode to 'live' to register with the Pro model")
    body = registration(mask=False, request_base=request_base)
    if not body["cameras"]:
        raise ValueError("no linked camera with a stream address: read the cameras and link them first")
    st, resp = _call("POST", REG_PATH, body)
    state["registration"] = {"status": st, "message": (resp or {}).get("message") if isinstance(resp, dict) else None, "at": _now(),
                             "cameras": len(body["cameras"]), "tasks": len(c["tasks"])}
    return state["registration"]


# ---------------------------------------------------------------------------------------------- webhook
def issue_token(user: str, password: str) -> str | None:
    c = cfg()
    if not c["svc_password"] or not (hmac.compare_digest(user or "", c["svc_user"]) and hmac.compare_digest(password or "", c["svc_password"])):
        return None
    tok = secrets.token_urlsafe(32)
    _tokens[tok] = time.time() + 24 * 3600
    return tok


def allowed(ip: str, auth_header: str | None) -> tuple[bool, str]:
    c = cfg()
    if c["enabled"] == "off":
        return False, "the Pro model link is switched off"
    lst = [x.strip() for x in str(c.get("allowed_ips") or "").split(",") if x.strip()]
    if lst:
        try:
            if not any(ipaddress.ip_address(ip) in ipaddress.ip_network(x, strict=False) for x in lst):
                return False, "sender address not allowed"
        except ValueError:
            return False, "sender address not allowed"
        if c["auth_mode"] == "ip_allowlist":
            return True, "ip"
    tok = (auth_header or "").removeprefix("Bearer ").strip()
    if tok and (hmac.compare_digest(tok, c["webhook_key"]) or _tokens.get(tok, 0) > time.time()):
        return True, "token"
    return False, "missing or wrong token"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def receive(m: dict, ip: str = "", test_alert: bool = False) -> dict:
    """One alert from the platform: check, keep, map, feed the twin. Never raises on bad data."""
    from ..ops import live_va

    if not isinstance(m, dict):
        return {"ok": False, "error": "alert is not a JSON object"}
    miss = [k for k in ("alertId", "cameraId", "timeStamp") if not m.get(k)]
    err = f"missing {', '.join(miss)}" if miss else None
    rec = {"received": _now(), "ip": ip, "status": "rejected" if err else "accepted", "reason": err, "test": test_alert, "payload": m}
    with open(_var() / "promodel_alerts.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if err:
        return {"ok": False, "error": err}
    if m["alertId"] in _seen_ids:
        return {"ok": True, "duplicate": True}
    _seen_ids.add(m["alertId"])
    name, kind = TASKS.get(m.get("taskId"), (m.get("taskLabel") or m.get("eventType") or "Unknown", None))
    if kind is None:
        n = (m.get("eventType") or name or "").lower()
        kind = next((k for pat, k in [(r"crowd|people|head", "people_count"), (r"loiter", "loitering"), (r"wom[ae]n", "women_safety"),
                                      (r"weapon|gun|knife", "weapon"), (r"fire|smoke", "fire_smoke"), (r"fall|slip", "fall"),
                                      (r"abandon|unattended|bag", "abandoned_object"), (r"intru|edge|tailgat", "intrusion"),
                                      (r"violence|fight", "violence"), (r"water", "water_level"), (r"congest|jam", "traffic_jam"),
                                      (r"tamper", "camera_health"), (r"face", "face")] if re.search(pat, n)), "other")
    twin = cfg()["links"].get(m["cameraId"])
    attrs = m.get("objectAttributes") or {}
    if not attrs and isinstance(m.get("description"), str):
        try:
            attrs = json.loads(m["description"])
        except ValueError:
            attrs = {}
    pr = m.get("priority") or m.get("eventPriority") or "P4"
    label = str(m.get("objectLabel") or name)
    row = {"alert_id": m["alertId"], "task": name, "analytic": kind, "priority": pr, "severity": SEVERITY.get(pr, "Low"),
           "camera": m["cameraId"], "twin_camera": twin, "time": m["timeStamp"], "label": label[:120], "test": test_alert, "received": rec["received"]}
    if kind == "people_count":
        est = _int(attrs.get("crowdEstimate", attrs.get("count", attrs.get("Count"))))
        row.update(count=est, threshold=_int(attrs.get("Threshold") or attrs.get("threshold")),
                   crowd_status=(label.split(":")[0].strip().upper() or None))
        if twin and est is not None:
            live_va.pro_counts[twin] = (float(est), time.time())
        if row.get("crowd_status") == "OVERCROWD":
            live_va._pending.append({"kind": "crowd_surge", "label": f"Overcrowding: {est} people (limit {row['threshold']})", "camera_id": twin,
                                     "confidence": float(m.get("eventScore") or 0.8), "source": "Pro model"})
    elif kind not in ("anpr", "other", "vehicle_count"):
        label = "Watch-list match" if kind == "face" and label.lower() not in ("unenrolled", "notenrolled", "unknown") else label
        if kind != "face" or label == "Watch-list match":
            live_va._pending.append({"kind": "face_match" if kind == "face" else kind, "label": f"{name}: {label}"[:140], "camera_id": twin,
                                     "confidence": float(m.get("eventScore") or 0.8), "source": "Pro model", "health": "tamper"})
    _alerts.append(row)
    state["last_alert"] = rec["received"]
    return {"ok": True, "alertId": m["alertId"], "placed": bool(twin), "analytic": kind}


def alerts(limit: int = 200) -> list[dict]:
    return list(_alerts)[-limit:][::-1]


def seen_by_analytic(window_s: float = 3600) -> dict[str, int]:
    out: dict[str, int] = {}
    for a in _alerts:
        out[a["analytic"]] = out.get(a["analytic"], 0) + 1
    return out


def sample_alert(world, task: str = "659baefa98110e3a0071bda6") -> dict:
    """A test alert in the platform's format on a linked (or the first) twin camera - checks the whole path."""
    links = cfg()["links"]
    mf = next(iter(links), None)
    if mf is None:
        cam = next((c for c in world.cams if c.stage == "existing"), None)
        mf = f"TEST-{cam.camera_id}" if cam else "TEST"
        if cam:
            set_link(mf, cam.camera_id)
    name, kind = TASKS.get(task, ("Crowd Estimation", "people_count"))
    m = {"alertId": str(uuid.uuid4()), "cameraId": mf, "taskId": task, "eventType": name, "priority": "P2", "eventScore": 0.91,
         "timeStamp": _now(), "objectType": "person", "objectLabel": "OVERCROWD : region1" if kind == "people_count" else name,
         "objectAttributes": {"crowdEstimate": 240, "Threshold": 150} if kind == "people_count" else {}}
    return receive(m, "test", test_alert=True)


def status() -> dict:
    c = cfg()
    return {"mode": c["enabled"], "configured": bool(c["base_url"]), "key_set": bool(c["api_key"]), "last_sync": state["last_sync"],
            "sync_error": state["sync_error"], "last_alert": state["last_alert"], "alerts": len(_alerts), "linked": len(c["links"]),
            "cameras": [{k: v for k, v in m.items() if not k.startswith("_")} | {"twin_camera": c["links"].get(m["id"])} for m in state["cameras"]],
            "links": c["links"], "registration": state["registration"], "test": state["test"], "docs": docs()}


def digest() -> str:
    return hashlib.sha1(json.dumps(cfg(), sort_keys=True).encode()).hexdigest()[:8]
