"""Metafusion ICCC integration.

* Camera list: our Excel (data folder `cameras/`, same layout as `CCTV_Location_coordinates_58.xlsx`, any number of
  rows) is matched to the Metafusion Camera API by camera ID → camera IP → name → distance. Every Excel camera becomes
  a twin camera at its Excel position; a camera linked to Metafusion is fed by Metafusion (`live_source = "metafusion"`).
* Webhook: alerts are authenticated, validated, stored unchanged (`mf_alert_raw`), normalised (`mf_alert`) and fed
  into the twin through the SAME paths as the synthetic data (`va_analytics.ingest` → `pipeline.ingest_crowd` /
  `rules.on_event`), so the output and the analytics are the same as for SIM cameras. Values carry `source: Metafusion`.
* Where no Metafusion value is fresh, the simulator keeps the camera on SIM (labelled), and for fresh cameras it keeps
  what SIM would have said only as `cam_state["sim_shadow"]` – used for the observed-vs-SIM correlation.
* The Metafusion address (IP / host), API key and service account live in server configuration only
  (environment `MF_*` or `DATA_DIR/metafusion.json`) and are never sent to the browser.
"""
import hashlib
import hmac
import ipaddress
import json
import logging
import math
import os
import re
import ssl
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from sqlalchemy import select, insert, update, func, desc

from ..config import DATA_DIR, IST
from .. import db

log = logging.getLogger("pdt.metafusion")

# ------------------------------------------------------------------------------------------------ configuration
CFG_FILE = os.path.join(DATA_DIR, "metafusion.json")
DEFAULTS = {
    "enabled": "dry-run",          # off | dry-run (receive + camera sync, registration only previewed) | live
    "base_url": "",                # Metafusion platform address – IP or host, with scheme and port
    "api_key": "",
    "tls_verify": "true",          # true | false | path to a CA bundle
    "push_url": "",                # full webhook URL as Metafusion must call it; blank → built from public_url, else internal IP + port
    "public_url": "",              # our portal address as Metafusion reaches it, e.g. http://10.0.0.5:8000 (webhook = <this>/api/metafusion/alerts)
    "internal_ip": "",             # Metafusion on the same server / LAN: this server's internal IP (blank → detected)
    "port": "",                    # port the portal listens on (blank → PDT_PORT / PORT, else 8000)
    "auth_mode": "token",          # token (service account) | ip_allowlist
    "svc_user": "",
    "svc_password": "",
    "allowed_ips": "",             # comma separated IPs / CIDRs; checked in both modes when set
    "sync_min": 60,
    "consumer_name": "rajahmundry-pushkaralu-dt",
    "hold_min": 5,                 # a Metafusion count is held this long (real minutes); after that the camera falls back to SIM
    "priority": "",                # "" = all priorities (needed for NORMAL crowd readings); else e.g. "P1,P2"
    "evidence_hosts": "",          # extra hosts allowed for evidence images (e.g. the sandbox host)
    "match_m": 50,
    "frs_image_format": "data-uri",  # face photo in FRS requests: data-uri (data:image/jpeg;base64,…) | raw (base64 only)
    "auto_register": "true",       # register linked cameras + tasks by itself as soon as the Pro model server answers                 # Excel vs Metafusion position must agree within this for an automatic link
}
SECRET_KEYS = ("api_key", "svc_password")


def cfg():
    c = dict(DEFAULTS)
    try:
        with open(CFG_FILE) as f:
            c.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    for k in DEFAULTS:                                   # environment wins (MF_BASE_URL, MF_API_KEY …)
        v = os.environ.get("MF_" + k.upper())
        if v is not None:
            c[k] = v
    c["enabled"] = str(c["enabled"]).lower()
    return c


def set_cfg(**kw):
    """Server-side only (command line). Never exposed through the web API."""
    cur = {}
    try:
        with open(CFG_FILE) as f:
            cur = json.load(f)
    except (OSError, ValueError):
        pass
    cur.update({k: v for k, v in kw.items() if k in DEFAULTS})
    with open(CFG_FILE, "w") as f:
        json.dump(cur, f, indent=1)
    try:
        os.chmod(CFG_FILE, 0o600)
    except OSError:
        pass
    return {k: ("***" if k in SECRET_KEYS and v else v) for k, v in cur.items()}


# ------------------------------------------------------------------------------------------------ tasks (Table 1.4)
TASKS = {
    "659baefa98110e3a0071bda5": ("License Plate Recognition", "anpr"),
    "659baefa98110e3a0071bda6": ("Crowd Estimation", "crowd"),
    "65d7465dfa080ceb48b6440a": ("Crowd Count", "crowd"),
    "659baefa98110e3a0071bda7": ("Facial Recognition", "face"),
    "659baefa98110e3a0071bda8": ("Abandoned Bag Alert", "abandoned_object"),
    "659baefa98110e3a0071bda9": ("Intruder Alert", "intrusion"),
    "659baefa98110e3a0071bdaa": ("Camera Tampering", "camera_health"),
    "659baefa98110e3a0071bdab": ("Person Slip Detection", "fall"),
    "659baefa98110e3a0071bdac": ("PPE Violation", "ppe"),
    "660e73969bf586ea03b5c762": ("Wrong Way", "vehicle_intrusion"),
    "660e73969bf586ea03b5c763": ("Helmet Violation", "traffic_violation"),
    "660e73969bf586ea03b5c764": ("Triple Riding", "traffic_violation"),
    "660e73969bf586ea03b5c765": ("Speed Violation", "traffic_violation"),
    "660e73969bf586ea03b5c766": ("Red Light Violation", "traffic_violation"),
    "664304ad5a47efb23244ab6d": ("Violence Detection", "violence"),
    "664304ad5a47efb23244ab6e": ("Loitering", "loitering"),
    "669e6eca5ab7d13ad8717c23": ("Woman In Isolation", "women_safety"),
    "669e6eca5ab7d13ad8717c24": ("Woman Hailing Help", "women_safety"),
    "66d188490fe484f60a379c47": ("Queue Management", "queue"),
    "66d188d20fe484f60a379c49": ("Tailgating", "intrusion"),
    "66fb9a9af2e5a18c12778c49": ("Lane violation", "traffic_violation"),
    "66fb9ba4f2e5a18c12778c4a": ("Seat belt", "traffic_violation"),
    "66fb9d4df2e5a18c12778c4b": ("VIDES", "traffic_violation"),
    "6729cb3918398cbb5b349b7c": ("Person Attribute", "person_attribute"),
    "6729cb3918398cbb5b349b7d": ("Vehicle Attribute", "vehicle_attribute"),
    "6826d01735a2dfa1ba2bfeb7": ("Water Level Detection", "water_level"),
    "6826d01735a2dfa1ba2bfeb8": ("Debris Detection", "debris"),
    "68a9cf707e2413d6a9f17462": ("ATCC", "vehicle_count"),
    "674f1e4e4f3f0d4b8c8b4567": ("Fire and Smoke Detection", "fire_smoke"),
    "69020c3ce3543c3b321e0079": ("Multi Lane Free Flow", "vehicle_count"),
    "69259c40c730c4948a0572e9": ("Dash Cam", "other"),
    "69424487b93b37704e4c798a": ("Bag Inspection Violation", "intrusion"),
    "694291f0727e8f1479656b83": ("Scene Description", "other"),
    "68b7ec74e2f2b643bd571e71": ("Animal Monitoring", "animal"),
    "695b6fac185a0a6c56748260": ("Track Jump", "intrusion"),
    "6a01b88bc3fbb5692b26c573": ("Traffic Congestion", "traffic_jam"),
    "6a16c7dd4ef9ae0017a83a94": ("Mobile Phone Violation", "other"),
    "6a545d6a6780e83d2e90dd0c": ("Intrusion", "intrusion"),
    "6a8aa6ba6d4c705a86e5a16d": ("Laboratory PPE", "ppe"),
    "6a8aa70e6d4c705a86e5a16e": ("Detention Health and Safety", "other"),
    "6ad1cee5415bd7aa2bf1073a": ("Edge Crossing", "intrusion"),
    "6adf0370c1ce8414651ef4c4": ("Weapon Detection", "weapon"),
    "6adf03afc1ce8414651ef4c5": ("Helmet and Face Mask Detection", "ppe"),
}
# tasks registered for every linked camera (Crowd Estimation, Crowd Count, Intruder Alert, Loitering, Queue Management,
# Person Attribute, Vehicle Attribute, Water Level Detection, Traffic Congestion, Edge Crossing)
RECOMMENDED = ["659baefa98110e3a0071bda6", "65d7465dfa080ceb48b6440a", "659baefa98110e3a0071bda9", "664304ad5a47efb23244ab6e",
               "66d188490fe484f60a379c47", "6729cb3918398cbb5b349b7c", "6729cb3918398cbb5b349b7d", "6826d01735a2dfa1ba2bfeb7",
               "6a01b88bc3fbb5692b26c573", "6ad1cee5415bd7aa2bf1073a"]
SEVERITY = {"P1": "Critical", "P2": "High", "P3": "Medium", "P4": "Low"}

# twin rules for Metafusion event types the seed rules do not cover (added once, editable on the Alert Rules page)
EXTRA_RULES = [
    dict(id="PM-01", name="Overcrowding in a camera region", type="event", event_type="overcrowd", scope={}, mode="all",
         min_duration_min=0, severity="High", owner="zone", playbook="PB-CROWD", active=True, danger_zone_upgrade=True),
    dict(id="PM-02", name="Intrusion into a restricted area", type="event", event_type="intrusion", scope={}, mode="all",
         min_duration_min=0, severity="High", owner="Police", playbook="PB-POLICE", active=True, danger_zone_upgrade=True),
    dict(id="PM-03", name="Violence detected", type="event", event_type="violence", scope={}, mode="all",
         min_duration_min=0, severity="Critical", owner="Police", playbook="PB-POLICE", active=True),
    dict(id="PM-04", name="Fire or smoke detected", type="event", event_type="fire_smoke", scope={}, mode="all",
         min_duration_min=0, severity="Critical", owner="Fire", playbook="PB-GENERIC", active=True),
    dict(id="PM-05", name="Camera tampering", type="event", event_type="camera_health", scope={}, mode="all",
         min_duration_min=0, severity="Medium", owner="ICCC", playbook="PB-GENERIC", active=True),
    dict(id="PM-06", name="Queue over its limit", type="event", event_type="queue", scope={}, mode="all",
         min_duration_min=0, severity="Medium", owner="zone", playbook="PB-CROWD", active=True),
    dict(id="PM-07", name="Water level alarm at a ghat camera", type="event", event_type="water_level", scope={}, mode="all",
         min_duration_min=0, severity="High", owner="Disaster Mgmt", playbook="PB-GENERIC", active=True),
]

state = {"last_sync": None, "sync_ok": None, "sync_error": None, "last_alert": None, "replay": None, "registration": None}
_lock = threading.RLock()


def _now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _mask_uri(u):
    """rtsp://user:pw@10.20.30.41:554/stream1 → rtsp://10.20.*.*  (enough to tell cameras apart, nothing to connect to)."""
    s = str(u or "")
    m = re.search(r"(\d+)\.(\d+)\.(\d+)\.(\d+)", s)
    if m:
        return (s.split("://")[0] + "://" if "://" in s else "") + f"{m.group(1)}.{m.group(2)}.*.*"
    return (s[:6] + "…") if s else ""


def _ip_of(u):
    m = re.search(r"\d+\.\d+\.\d+\.\d+", str(u or ""))
    return m.group(0) if m else None


# ------------------------------------------------------------------------------------------------ HTTP client
def _ctx(c):
    v = str(c.get("tls_verify", "true")).lower()
    if v in ("false", "0", "no"):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    if v not in ("true", "1", "yes") and os.path.exists(str(c["tls_verify"])):
        return ssl.create_default_context(cafile=c["tls_verify"])
    return ssl.create_default_context()


def _call(method, path, body=None, timeout=15):
    c = cfg()
    if not c["base_url"]:
        raise RuntimeError("The Pro model address is not configured on the server")
    url = c["base_url"].rstrip("/") + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Authorization": c["api_key"], "Content-Type": "application/json",
                                                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ctx(c) if url.startswith("https") else None) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {"message": str(e)}


# ------------------------------------------------------------------------------------------------ cameras
def _docs(kind):
    try:
        return db.load_kind(kind)
    except Exception:
        return {}


def mf_cameras():
    """Cameras known on the Pro model side: from the Camera API, or seen in alerts (marked so)."""
    return _docs("mf_api_cam")


def links():
    return _docs("mf_link")


def sync_api(world=None):
    """Pull the Pro model Camera API and store the cameras (camUri kept server-side only)."""
    try:
        st, body = _call("GET", "/api/third-party/v1/cameras")
        if st != 200:
            raise RuntimeError(f"Camera API answered {st}: {(body or {}).get('message')}")
        rows = body.get("data") or []
        old = mf_cameras()
        for r in rows:
            cid = r.get("cameraId")
            if not cid:
                continue
            prev = old.get(cid, {})
            lat, lon = r.get("latitude"), r.get("longitude")
            moved = None
            if prev.get("lat") is not None and lat is not None:
                moved = round(_dist_m(prev["lon"], prev["lat"], lon, lat))
            db.save_doc("mf_api_cam", {"id": cid, "label": r.get("cameraLabel") or cid, "group": r.get("cameraGroup"),
                                       "location": r.get("cameraLocation"), "lat": lat, "lon": lon, "cam_uri": r.get("camUri"),
                                       "cam_ip": _ip_of(r.get("camUri")), "via": "Camera API", "synced": _now_utc(),
                                       "moved_m": moved if moved and moved > 10 else prev.get("moved_m"), "new": cid not in old})
        state.update(last_sync=_now_utc(), sync_ok=True, sync_error=None, api_cameras=len(rows))
    except Exception as e:
        state.update(last_sync=_now_utc(), sync_ok=False, sync_error=str(e)[:200])
        log.warning("Pro model camera sync: %s", e)
    if world is not None:
        apply(world)
    auto_register(world)
    return state


def _note_seen(m):
    """An alert from a camera the Camera API has not listed: remember it (position from the alert)."""
    cid = m.get("cameraId")
    if not cid:
        return
    cur = mf_cameras().get(cid)
    if cur and cur.get("via") == "Camera API":
        return
    db.save_doc("mf_api_cam", {"id": cid, "label": m.get("camName") or (cur or {}).get("label") or cid[:8], "group": m.get("location"),
                               "location": None, "lat": m.get("lat"), "lon": m.get("lng"), "cam_uri": m.get("camUri"),
                               "cam_ip": _ip_of(m.get("camUri")), "via": "seen in alerts", "synced": _now_utc()})


def _dist_m(lon1, lat1, lon2, lat2):
    if None in (lon1, lat1, lon2, lat2):
        return None
    k = math.pi / 180
    x = (lon2 - lon1) * k * math.cos((lat1 + lat2) / 2 * k)
    y = (lat2 - lat1) * k
    return 6371000 * math.hypot(x, y)


def _norm_name(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def _fuzzy(a, b):
    from difflib import SequenceMatcher
    return SequenceMatcher(None, _norm_name(a), _norm_name(b)).ratio()


ID_COL = re.compile(r"(metafusion|pro\s*model|^camera\s*id$|^cameraid$|^cam\s*id$|^camid$|mf\s*id|uuid)", re.I)
IP_COL = re.compile(r"(^ip$|camera\s*ip|cam\s*ip|^ip\s*address|camuri|cam\s*uri|rtsp)", re.I)


def excel_cameras():
    """Camera rows from the department camera lists (data folder `cameras/`), with the optional ID / IP columns."""
    from . import inbox
    out = []
    for c in inbox._cameras:
        props = c.get("props") or {}
        mf_id = next((str(v).strip() for k, v in props.items() if v and ID_COL.search(str(k))), None)
        ip = next((_ip_of(v) for k, v in props.items() if v and IP_COL.search(str(k)) and _ip_of(v)), None)
        typ = next((str(v) for k, v in props.items() if str(k).strip().lower() == "type" and v), None)
        out.append({"id": c["id"], "name": c["name"], "lon": c["lon"], "lat": c["lat"], "list": c.get("list"), "type": typ,
                    "sr": next((v for k, v in props.items() if re.match(r"^(sr|s\.?\s*no|sr\.?\s*no)", str(k).strip(), re.I)), None),
                    "mf_id_col": mf_id, "ip_col": ip})
    return out


def match():
    """Excel camera → Metafusion camera: ID → IP → exact name → fuzzy name + distance → only camera nearby.
    Manual decisions (mf_link docs) override the automatic result."""
    c = cfg()
    lim = float(c.get("match_m") or 50)
    mf = mf_cameras()
    man = links()
    used = {}
    rows = []
    for e in excel_cameras():
        r = dict(e, mf_id=None, method=None, distance_m=None, state="unmatched", note=None)
        m = man.get(e["id"])
        if m:
            if m.get("mf_id") and m["mf_id"] in mf:
                r.update(mf_id=m["mf_id"], method="manual" + (" (TEST)" if m.get("test") else ""), state="linked", test=bool(m.get("test")))
            elif m.get("rejected"):
                r.update(state="unmatched", note="link rejected by admin")
        if r["state"] != "linked" and not (m or {}).get("rejected"):
            hit, how = None, None
            if e["mf_id_col"]:
                if e["mf_id_col"] in mf:
                    hit, how = e["mf_id_col"], "camera ID"
                else:
                    r["note"] = "the camera ID in the Excel is not on the Pro model server"
            if not hit and e["ip_col"]:
                hit = next((k for k, v in mf.items() if v.get("cam_ip") == e["ip_col"]), None)
                how = "camera IP" if hit else None
            if not hit:
                hit = next((k for k, v in mf.items() if _norm_name(v.get("label")) == _norm_name(e["name"])), None)
                how = "name" if hit else None
            fuzzy = False
            if not hit:
                cands = [(k, _fuzzy(v.get("label"), e["name"]), _dist_m(e["lon"], e["lat"], v.get("lon"), v.get("lat"))) for k, v in mf.items()]
                good = [x for x in cands if x[1] >= 0.85 and x[2] is not None and x[2] <= lim]
                if good:
                    hit, how, fuzzy = max(good, key=lambda x: x[1])[0], "name + distance", True
                else:
                    near = [x for x in cands if x[2] is not None and x[2] <= 25]
                    if len(near) == 1:
                        hit, how, fuzzy = near[0][0], "distance only", True
            if hit:
                v = mf[hit]
                d = _dist_m(e["lon"], e["lat"], v.get("lon"), v.get("lat"))
                r.update(mf_id=hit, method=how, distance_m=round(d) if d is not None else None)
                if fuzzy or (d is not None and d > lim):
                    r["state"] = "proposed"
                    if d is not None and d > lim:
                        r["note"] = f"Excel and Pro model positions differ by {round(d)} m"
                else:
                    r["state"] = "linked"
        if r["mf_id"]:
            v = mf.get(r["mf_id"], {})
            r.update(mf_label=v.get("label"), mf_group=v.get("group"), mf_via=v.get("via"), mf_lat=v.get("lat"), mf_lon=v.get("lon"),
                     mf_uri=_mask_uri(v.get("cam_uri")))
            if r["distance_m"] is None:
                d = _dist_m(e["lon"], e["lat"], v.get("lon"), v.get("lat"))
                r["distance_m"] = round(d) if d is not None else None
            if r["mf_id"] in used and r["state"] == "linked":
                r["state"], r["note"] = "proposed", f"same Pro model camera also matched to {used[r['mf_id']]}"
            used.setdefault(r["mf_id"], e["name"])
        r["twin_camera_id"] = twin_id(e["id"])
        rows.append(r)
    linked = {r["mf_id"] for r in rows if r["mf_id"]}
    extra = [{"mf_id": k, "label": v.get("label"), "group": v.get("group"), "via": v.get("via"), "lat": v.get("lat"), "lon": v.get("lon"),
              "uri": _mask_uri(v.get("cam_uri"))} for k, v in mf.items() if k not in linked]
    return rows, extra


def twin_id(excel_id):
    return "CCTV-" + re.sub(r"[^A-Za-z0-9-]", "", excel_id)


def set_link(excel_id, mf_id=None, reject=False, user=None, test=False):
    if mf_id is None and not reject:
        db.delete_doc("mf_link", excel_id)
        return
    db.save_doc("mf_link", {"id": excel_id, "mf_id": mf_id, "rejected": bool(reject), "test": bool(test),
                            "by": (user or {}).get("id"), "at": _now_utc()})


AREA_BY_TYPE = {"ptz": 2000.0, "fixed": 700.0, "dome": 500.0, "anpr": 300.0}


def apply(world):
    """Make every Excel camera a twin camera at its Excel position; linked ones are fed by Pro model."""
    from shapely.geometry import Point
    from ..geo import gj, to_xy
    rows, _ = match()
    by_twin = {}
    with _lock:
        for r in rows:
            cid = r["twin_camera_id"]
            by_twin[r["mf_id"]] = cid if r["state"] == "linked" else by_twin.get(r["mf_id"])
            x, y = to_xy(r["lon"], r["lat"])
            cam = world.d["cameras"].get(cid)
            area = AREA_BY_TYPE.get(str(r.get("type") or "").strip().lower(), 700.0)
            moved = cam is not None and Point(x, y).distance(world.cam_xy.get(cid, Point(x, y))) > 1
            if cam is None or moved:
                radius = math.sqrt(area / math.pi)
                mon = Point(x, y).buffer(radius, 24)
                note = None
                if not any(mon.intersects(g) for g in world.zone_walk.values()):
                    # no zone inside a circle round the camera: until the view is surveyed, point it at the nearest zone (≤ 100 m)
                    from shapely.ops import nearest_points
                    d, zn = min(((g.distance(Point(x, y)), z) for z, g in world.zone_walk.items()), default=(1e9, None))
                    if zn and d <= 100:
                        q = nearest_points(world.zone_walk[zn], Point(x, y))[0]
                        mon = q.buffer(radius, 24)
                        note = f"view pointed at the nearest zone ({round(d)} m away) until the camera view is surveyed"
                zid = world.zone_at(x, y)
                z = world.d["zones"].get(zid or "")
                cam = {"id": cid, "name": r["name"], "geometry": gj(Point(x, y)), "coverage": gj(mon), "monitored": gj(mon),
                       "monitored_area_m2": round(mon.area, 1), "zone_id": zid, "aoi": z["aoi"] if z else "AOI-1",
                       "zones_seen": [zz for zz, g in world.zone_walk.items() if mon.intersects(g)], "type": "fixed",
                       "status": "online", "planned": False, "calib_status": "Calibrated", "on_preset": True,
                       "fov_deg": 360, "range_m": round(radius, 1), "azimuth": 0, "height_m": 8, "source": "Camera list (Excel)",
                       "excel_id": r["id"], "camera_type": r.get("type"), "view_note": note}
                world.d["cameras"][cid] = cam
                world.cam_xy[cid] = Point(x, y)
                world.cam_cov[cid] = mon
                world.cam_state.setdefault(cid, {"count": 0, "density": 0.0, "dir": 0.0, "spread": 0.2, "last": None, "msgs": 0})
                world.refresh_camera(cid)
            if r["state"] == "linked":
                cam.update(live_source="metafusion", vendor_id=r["mf_id"], vendor_name=r.get("mf_label"), mf_test=bool(r.get("test")))
            else:
                if cam.get("live_source") == "metafusion":
                    cam.pop("live_source", None)
                cam.pop("vendor_id", None)
        world.mf_links = {k: v for k, v in by_twin.items() if k and v}
    return rows


def twin_camera_for(world, mf_id):
    return (getattr(world, "mf_links", None) or {}).get(mf_id)


# ------------------------------------------------------------------------------------------------ freshness (hold → SIM fallback)
def fresh(world, cid):
    st = world.cam_state.get(cid) or {}
    t = st.get("mf_real")
    return bool(t) and time.time() - t <= float(cfg().get("hold_min") or 5) * 60


def source_of(world, cid):
    cam = world.d["cameras"].get(cid) or {}
    if cam.get("live_source") != "metafusion":
        return cam.get("live_source") or "SIM"
    return "Pro model" if fresh(world, cid) else "SIM (Pro model stale)"


# ------------------------------------------------------------------------------------------------ webhook
REQUIRED = ("alertId", "cameraId", "timeStamp")


def _parse_ts(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return t
    except (TypeError, ValueError):
        return None


def validate(m):
    if not isinstance(m, dict):
        return "alert is not a JSON object"
    miss = [k for k in REQUIRED if not m.get(k)]
    if miss:
        return "missing " + ", ".join(miss)
    if not (m.get("taskId") or m.get("eventType") or m.get("taskLabel")):
        return "missing taskId / eventType"
    if _parse_ts(m.get("timeStamp")) is None:
        return "timeStamp is not ISO-8601"
    p = m.get("priority") or m.get("eventPriority")
    if p and p not in SEVERITY:
        return f"unknown priority {p}"
    try:
        sc = m.get("eventScore")
        if sc is not None and not (0 <= float(sc) <= 1.0001):
            return "eventScore outside 0–1"
        if m.get("lat") is not None and not (-90 <= float(m["lat"]) <= 90 and -180 <= float(m["lng"]) <= 180):
            return "lat/lng out of range"
    except (TypeError, ValueError, KeyError):
        return "eventScore / lat / lng not numeric"
    return None


def ip_allowed(ip):
    lst = [x.strip() for x in str(cfg().get("allowed_ips") or "").split(",") if x.strip()]
    if not lst:
        return True
    try:
        a = ipaddress.ip_address(ip)
        return any(a in ipaddress.ip_network(x, strict=False) for x in lst)
    except ValueError:
        return False


def check_service_login(username, password):
    c = cfg()
    if not c["svc_user"] or not c["svc_password"]:
        return None
    if hmac.compare_digest(str(username or ""), c["svc_user"]) and hmac.compare_digest(str(password or ""), c["svc_password"]):
        return {"id": "svc-metafusion", "role": "SVC-MF", "name": "Pro model webhook"}
    return None


def store_raw(m, ip, status, reason=None, tsec=None):
    """Original payload, unchanged. Returns True when new, False when the alertId was already stored (re-delivery)."""
    aid = str((m or {}).get("alertId") or "") if isinstance(m, dict) else ""
    raw = json.dumps(m, ensure_ascii=False)
    sha = hashlib.sha256(raw.encode()).hexdigest()
    if not aid:
        aid = "rejected-" + sha[:24]
    with db.engine.begin() as c:
        hit = c.execute(select(db.mf_alert_raw.c.delivery_count).where(db.mf_alert_raw.c.alert_id == aid)).first()
        if hit:
            c.execute(update(db.mf_alert_raw).where(db.mf_alert_raw.c.alert_id == aid).values(delivery_count=(hit[0] or 1) + 1))
            return False
        c.execute(insert(db.mf_alert_raw).values(alert_id=aid, received_at=_now_utc(), twin_tsec=tsec, source_ip=ip, status=status,
                                                 reason=reason, sha256=sha, delivery_count=1, payload=raw))
    return True


def _attrs(m):
    a = dict(m.get("objectAttributes") or {})
    if not a and m.get("description"):
        try:
            d = json.loads(m["description"])
            if isinstance(d, dict):
                a = d
        except (TypeError, ValueError):
            pass
    return a


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def normalise(world, m):
    tid = m.get("taskId")
    name, et = TASKS.get(tid, (m.get("taskLabel") or m.get("eventType") or "Unknown", None))
    if et is None:
        from .va_analytics import vendor_type
        et = vendor_type(m.get("eventType") or m.get("taskLabel"))
        et = {"intruder": "intrusion", "violence_detection": "violence"}.get(et, et)
    pr = m.get("priority") or m.get("eventPriority") or "P4"
    a = _attrs(m)
    t = _parse_ts(m["timeStamp"])
    cid = twin_camera_for(world, m["cameraId"])
    cam = world.d["cameras"].get(cid or "")
    label = m.get("objectLabel")
    if et == "face":                                     # never names: only enrolled-or-not
        lab = str(label or "").lower().replace(" ", "")
        et = "face" if lab in ("unenrolled", "notenrolled", "unknown", "") else "watchlist_match"
        label = "Not enrolled" if et == "face" else "Watch-list match"
    n = {"alert_id": m["alertId"], "event_type": et, "mf_event_type": m.get("eventType") or name, "task_id": tid, "priority": pr,
         "severity": SEVERITY.get(pr, "Low"), "score": float(m.get("eventScore") or 0), "ts_utc": t.isoformat(timespec="seconds"),
         "ts_ist": t.astimezone(IST).isoformat(timespec="seconds"), "twin_tsec": world.tsec, "mf_camera_id": m["cameraId"],
         "twin_camera_id": cid, "zone_id": (cam or {}).get("zone_id"), "object_type": m.get("objectType"),
         "object_label": (str(label)[:120] if label is not None else None),
         "evidence": "".join(x for x, k in (("i", "imageUrl"), ("f", "frameUrl"), ("v", "videoUrl")) if m.get(k)),
         "test": 1 if (cam or {}).get("mf_test") else 0}
    if cid:
        lon, lat = world.camera_ll(cid)                  # the Excel (surveyed) position
        n.update(lon=lon, lat=lat, place_method="camera list (Excel)")
    else:
        n.update(lon=m.get("lng"), lat=m.get("lat"), place_method="unplaced – camera not linked")
    if et in ("crowd", "queue"):
        est = _int(a.get("crowdEstimate") if a.get("crowdEstimate") is not None else a.get("count", a.get("Count", a.get("queueLength"))))
        status = (str(m.get("objectLabel") or "").split(":")[0].strip().upper() or None)
        thr = _int(a.get("Threshold") or a.get("threshold"))
        if not status and est is not None and thr:
            status = "OVERCROWD" if est > thr else "NORMAL"
        n.update(crowd_estimate=est, threshold=thr, avg_count=a.get("Average Crowd Count"), region=a.get("Region Name") or a.get("region"),
                 crowd_status=status)
    return n


def _into_twin(world, n):
    """Feed the twin through the same paths the synthetic data uses. Returns the twin alert id (if one was raised)."""
    from . import va_analytics as vaa
    cid = n["twin_camera_id"]
    if not cid:
        return None
    base = {"camera_id": cid, "time": world.iso(), "confidence": n["score"], "source": "Pro model", "vendor_event": n["mf_event_type"],
            "vendor_camera": n["mf_camera_id"], "label": n.get("object_label"), "attributes": {"priority": n["priority"], "alert": n["alert_id"]}}
    if n["event_type"] == "crowd" and n.get("crowd_estimate") is not None:
        cam = world.d["cameras"][cid]
        area = max(cam.get("monitored_area_m2") or 700.0, 1.0)
        st = world.cam_state.setdefault(cid, {"count": 0, "density": 0.0, "dir": 0.0, "spread": 0.2, "last": None, "msgs": 0})
        st["mf_real"] = time.time()
        st["mf_count"] = n["crowd_estimate"]
        msg = dict(base, event_type="crowd", count=n["crowd_estimate"], density=round(n["crowd_estimate"] / area, 3),
                   direction_deg=world.zone_flow.get(cam.get("zone_id"), 0.0), direction_spread=0.3)
        vaa.ingest(world, msg)                         # → pipeline.ingest_crowd, va_log (source Metafusion)
        if n.get("crowd_status") == "OVERCROWD":
            r = vaa.ingest(world, dict(base, event_type="overcrowd", count=n["crowd_estimate"],
                                       label=f"{n['crowd_estimate']} / {n.get('threshold')} people · {n.get('region') or 'region'}"))
            return (r.get("alert") or {}).get("id")
        return None
    if n["event_type"] in ("anpr", "person_attribute", "vehicle_attribute", "other", "ppe", "traffic_violation", "animal", "debris"):
        vaa.record(world, dict(base, event_type=n["event_type"]))
        return None
    if n["event_type"] == "camera_health":
        world.d["cameras"][cid]["mf_tampered"] = n["ts_ist"]
    r = vaa.ingest(world, dict(base, event_type=n["event_type"]))
    return (r.get("alert") or {}).get("id")


def correlate(world, n):
    """Observed (Pro model) vs synthetic at this camera and zone → indicators; SIM state is only read."""
    cid, zid = n["twin_camera_id"], n["zone_id"]
    if not cid or n.get("crowd_estimate") is None:
        return None
    cam = world.d["cameras"][cid]
    st = world.cam_state.get(cid) or {}
    zs = world.zone_state.get(zid or "") or {}
    area = max(cam.get("monitored_area_m2") or 700.0, 1.0)
    obs_c = n["crowd_estimate"]
    obs_d = obs_c / area
    sh = st.get("sim_shadow") or {}
    sim_d = sh.get("density")
    dev = round(100 * (obs_d - sim_d) / sim_d, 1) if sim_d else None
    fc = ((zs.get("forecast") or {}).get("horizons") or {}).get(30, {}).get("p50")
    gates = [g for g in world.d.get("gates", {}).values() if g.get("zone_id") == zid]
    inflow = sum(world.gate_flow.get(g["id"], {}).get("net_pm", 0.0) for g in gates)
    tp = round(obs_c / n["threshold"], 2) if n.get("threshold") else None
    norm = lambda v, hi: max(0.0, min(1.0, (v or 0) / hi))
    cpi = round(100 * (0.4 * norm(obs_d, 4.0) + 0.25 * norm(fc, 4.0) + 0.2 * norm(max(inflow, 0), 300) + 0.15 * norm(tp, 1.5)), 1)
    if tp and tp >= 1:                                   # over the region limit Metafusion was given: at least High
        cpi = max(cpi, round(55 + 20 * min(tp - 1, 1), 1))
    band = "Critical" if cpi >= 75 else "High" if cpi >= 55 else "Moderate" if cpi >= 35 else "Normal"
    why = (f"{obs_c} people seen on {round(area)} m² = {obs_d:.2f}/m² (Pro model)"
           + (f"; SIM expected {sim_d:.2f}/m² ({'+' if dev >= 0 else ''}{dev}%)" if sim_d else "; no SIM reference yet")
           + (f"; zone forecast in 30 min {fc:.2f}/m²" if fc else "") + (f"; {obs_c}/{n['threshold']} of the region limit" if tp else ""))
    row = {"alert_id": n["alert_id"], "twin_tsec": world.tsec, "zone_id": zid, "twin_camera_id": cid, "obs_count": obs_c, "obs_density": round(obs_d, 3),
           "sim_count": sh.get("count"), "sim_density": sim_d, "zone_density": round(float(zs.get("smoothed") or 0), 3), "zone_cls": zs.get("cls"),
           "forecast30": fc, "net_inflow_pm": round(inflow, 1), "deviation_pct": dev, "threshold_pressure": tp, "cpi": cpi, "band": band,
           "explain": why}
    with db.engine.begin() as c:
        c.execute(insert(db.mf_correlation).values(**row))
    return row


def receive(world, m, ip="", replay=False):
    """One webhook alert. Never raises on bad data: rejects are stored with the reason."""
    err = validate(m)
    if err:
        store_raw(m, ip, "rejected", err, world.tsec)
        return {"ok": False, "error": err}
    if not store_raw(m, ip, "accepted", None, world.tsec):
        return {"ok": True, "duplicate": True, "alertId": m["alertId"]}
    _note_seen(m)
    if m["cameraId"] not in (getattr(world, "mf_links", None) or {}) and time.time() - _sig.get("relink", 0) > 10:
        _sig["relink"] = time.time()                     # a camera we have not linked yet: re-run the matching (at most every 10 s)
        apply(world)
    with _lock:
        n = normalise(world, m)
        try:
            n["twin_alert_id"] = _into_twin(world, n)
        except Exception as e:  # pragma: no cover
            log.warning("Pro model alert %s into twin: %s", m["alertId"], e)
            n["twin_alert_id"] = None
        corr = correlate(world, n)
    with db.engine.begin() as c:
        c.execute(insert(db.mf_alert).values(**{k: n.get(k) for k in db.mf_alert.c.keys()}))
    state["last_alert"] = _now_utc()
    if n["event_type"] in ("face", "watchlist_match") or m.get("taskId") == "659baefa98110e3a0071bda7":
        try:                                             # face recognition: also into the person records (FRS)
            from . import frs
            frs.on_alert(world, m)
        except Exception as e:  # pragma: no cover
            log.warning("Pro model face alert %s into person records: %s", m["alertId"], e)
    ev = {k: n.get(k) for k in ("alert_id", "event_type", "mf_event_type", "priority", "severity", "twin_camera_id", "zone_id", "lon", "lat",
                                "crowd_estimate", "threshold", "crowd_status", "region", "ts_ist", "twin_alert_id", "test")}
    if corr:
        ev.update(cpi=corr["cpi"], band=corr["band"])
    world.emit("mf_alert", ev)
    return {"ok": True, "alertId": m["alertId"], "placed": bool(n["twin_camera_id"]), "event_type": n["event_type"],
            "twin_alert": n.get("twin_alert_id")}


# ------------------------------------------------------------------------------------------------ queries
def alerts(limit=200, event_type=None, mf_camera_id=None):
    q = select(db.mf_alert).order_by(desc(db.mf_alert.c.ts_utc)).limit(limit)
    if event_type:
        q = q.where(db.mf_alert.c.event_type == event_type)
    if mf_camera_id:
        q = q.where(db.mf_alert.c.mf_camera_id == mf_camera_id)
    with db.engine.connect() as c:
        rows = [dict(r._mapping) for r in c.execute(q)]
        cor = {}
        ids = [r["alert_id"] for r in rows]
        if ids:
            for r in c.execute(select(db.mf_correlation).where(db.mf_correlation.c.alert_id.in_(ids))):
                cor[r.alert_id] = dict(r._mapping)
    for r in rows:
        r["correlation"] = cor.get(r["alert_id"])
    return rows


def raw(alert_id):
    with db.engine.connect() as c:
        r = c.execute(select(db.mf_alert_raw).where(db.mf_alert_raw.c.alert_id == alert_id)).first()
    if not r:
        return None
    d = dict(r._mapping)
    d["payload"] = json.loads(d["payload"])
    return d


def correlations(limit=300):
    with db.engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(select(db.mf_correlation).order_by(desc(db.mf_correlation.c.id)).limit(limit))]


def counts():
    with db.engine.connect() as c:
        tot = dict(c.execute(select(db.mf_alert_raw.c.status, func.count()).group_by(db.mf_alert_raw.c.status)).all())
        dup = c.execute(select(func.sum(db.mf_alert_raw.c.delivery_count - 1))).scalar() or 0
        by = dict(c.execute(select(db.mf_alert.c.event_type, func.count()).group_by(db.mf_alert.c.event_type)).all())
        unplaced = c.execute(select(func.count()).where(db.mf_alert.c.twin_camera_id.is_(None))).scalar() or 0
    return {"accepted": tot.get("accepted", 0), "rejected": tot.get("rejected", 0), "re_deliveries": int(dup), "by_type": by, "unplaced": unplaced}


def status(world):
    c = cfg()
    rows, extra = match()
    fed = [r for r in rows if r["state"] == "linked"]
    return {"mode": c["enabled"], "configured": bool(c["base_url"]), "api_key_set": bool(c["api_key"]),
            "webhook_auth": "service-account token" if c["auth_mode"] == "token" else "IP allow-list",
            "service_account_set": bool(c["svc_user"] and c["svc_password"]), "ip_check": bool(c["allowed_ips"].strip()) if isinstance(c["allowed_ips"], str) else False,
            "camera_api_ok": state.get("sync_ok"), "camera_api_error": state.get("sync_error"), "last_sync": state.get("last_sync"),
            "last_alert": state.get("last_alert"), "excel_cameras": len(rows), "linked": len(fed),
            "proposed": sum(r["state"] == "proposed" for r in rows), "unmatched": sum(r["state"] == "unmatched" for r in rows),
            "metafusion_only": len(extra), "fed_now": sum(1 for r in fed if fresh(world, r["twin_camera_id"])),
            "hold_min": c["hold_min"], "priority": c["priority"] or "all", "alerts": counts(), "replay": state.get("replay"),
            "registration": state.get("registration") or (_docs("mf_reg") or {}).get("current")}


def map_data(world):
    """Cameras (Excel position, link state, source now), recent alerts and correlation rings for the map."""
    rows, extra = match()
    feats = []
    for r in rows:
        cid = r["twin_camera_id"]
        st = world.cam_state.get(cid) or {}
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
                      "properties": {"id": cid, "name": r["name"], "state": r["state"], "method": r.get("method") or "", "mf": r.get("mf_label") or "",
                                     "source": source_of(world, cid), "count": int(st.get("count") or 0), "density": round(float(st.get("density") or 0), 2),
                                     "tampered": bool((world.d["cameras"].get(cid) or {}).get("mf_tampered")), "test": bool(r.get("test"))}})
    for e in extra:
        if e.get("lat") is not None:
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [e["lon"], e["lat"]]},
                          "properties": {"id": e["mf_id"], "name": e["label"], "state": "metafusion-only", "method": "", "mf": e["label"], "source": "",
                                         "count": 0, "density": 0, "tampered": False, "test": False}})
    al = []
    for a in alerts(150):
        if a.get("lon") is None or not a.get("twin_camera_id"):
            continue
        c = a.get("correlation") or {}
        al.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [a["lon"], a["lat"]]},
                   "properties": {"id": a["alert_id"], "type": a["event_type"], "what": a["mf_event_type"], "priority": a["priority"],
                                  "time": a["ts_ist"], "crowd": f"{a['crowd_estimate']} / {a['threshold']}" if a.get("threshold") else (a.get("crowd_estimate") or ""),
                                  "status": a.get("crowd_status") or "", "cpi": c.get("cpi"), "band": c.get("band") or "", "test": bool(a.get("test"))}})
    return {"cameras": {"type": "FeatureCollection", "features": feats}, "alerts": {"type": "FeatureCollection", "features": al}}


# ------------------------------------------------------------------------------------------------ registration
def tasks_selected():
    d = _docs("mf_tasks").get("current")
    return (d or {}).get("tasks") or list(RECOMMENDED)


def set_tasks(ids, user=None):
    ids = [i for i in ids if i in TASKS]
    db.save_doc("mf_tasks", {"id": "current", "tasks": ids, "by": (user or {}).get("id"), "at": _now_utc()})
    return ids


WEBHOOK_PATH = "/api/metafusion/alerts"
TOKEN_PATH = "/api/auth/token"


def internal_ip():
    """This server's internal (LAN) IP – the address Pro model on the same server or network uses to reach us."""
    ip = cfg()["internal_ip"]
    if ip:
        return ip
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as so:
            so.connect(("10.255.255.255", 1))            # no packet is sent; picks the interface of the default route
            return so.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def webhook_urls(port=None):
    """Our webhook and token URLs as given to Pro model: MF_PUSH_URL, else MF_PUBLIC_URL + path, else http://<internal IP>:<port>."""
    c = cfg()
    if c["push_url"]:
        return c["push_url"], c["push_url"].split("/api/")[0] + TOKEN_PATH, "MF_PUSH_URL"
    root, how = (c["public_url"] or "").rstrip("/"), "MF_PUBLIC_URL"
    if not root:
        port = c["port"] or os.environ.get("PDT_PORT") or os.environ.get("PORT") or port or 8000
        root, how = f"http://{internal_ip()}:{port}", "internal IP"
    return root + WEBHOOK_PATH, root + TOKEN_PATH, how


def registration_payload(mask=True, port=None):
    c = cfg()
    push, auth_url, _ = webhook_urls(port)
    rows, _ = match()
    mf = mf_cameras()
    tasks = tasks_selected()
    cams, missing = [], []
    for r in rows:
        if r["state"] != "linked":
            continue
        uri = (mf.get(r["mf_id"]) or {}).get("cam_uri")
        if not uri:
            missing.append(r["name"])
            continue
        cams.append({"camUri": _mask_uri(uri) if mask else uri, "tasks": tasks})
    body = {"name": c["consumer_name"], "cameras": cams, "pushURL": push}
    pr = [p.strip() for p in str(c["priority"] or "").split(",") if p.strip()]
    if pr:
        body["priority"] = pr
    if c["auth_mode"] == "token":
        body["authInfo"] = {"authUrl": auth_url, "username": c["svc_user"] or "(set MF_SVC_USER)", "password": "***" if mask else c["svc_password"]}
    if mask and push:
        body["pushURL"] = re.sub(r"//[^/]+", "//***", push)
        if "authInfo" in body:
            body["authInfo"]["authUrl"] = re.sub(r"//[^/]+", "//***", body["authInfo"]["authUrl"])
    return body, missing


def _reg_sig(body):
    return json.dumps([sorted(c["camUri"] for c in body["cameras"]), sorted(tasks_selected()), body.get("pushURL")])


def auto_register(world=None):
    """Called after each Camera API sync / re-link: when the Pro model server answers and the linked cameras, tasks or
    webhook changed since the last successful registration, register again (no button press needed)."""
    c = cfg()
    if c["enabled"] != "live" or str(c["auto_register"]).lower() not in ("1", "true", "yes", "on") or not state.get("sync_ok"):
        return None
    try:
        body, _ = registration_payload(mask=False)
    except Exception as e:  # pragma: no cover
        log.warning("Pro model auto-register: %s", e)
        return None
    if not body["cameras"]:
        return None
    sig = _reg_sig(body)
    last = (state.get("registration") or _docs("mf_reg").get("current") or {})
    if last.get("status") == 200 and last.get("sig") == sig:
        return None
    try:
        rec = register({"id": "auto"})
        log.info("Pro model auto-register: %s cameras, %s tasks → %s", rec["cameras"], rec["tasks"], rec["status"])
        return rec
    except Exception as e:
        log.warning("Pro model auto-register: %s", e)
        return None


def register(user=None, port=None):
    c = cfg()
    if c["enabled"] != "live":
        raise PermissionError("Registration is switched off on this server (MF_ENABLED is not 'live').")
    body, missing = registration_payload(mask=False, port=port)
    if not body["cameras"]:
        raise ValueError("No linked camera with a Pro model camera URI – sync the Camera API and link cameras first.")
    st, resp = _call("POST", "/api/third-party/v1/iccc", body)
    masked, _ = registration_payload(mask=True, port=port)
    rec = {"id": "current" if st == 200 else f"failed-{int(time.time())}", "status": st, "message": (resp or {}).get("message"),
           "consumer_id": ((resp or {}).get("data") or {}).get("id"), "cameras": len(body["cameras"]), "tasks": len(tasks_selected()),
           "request": masked, "by": (user or {}).get("id"), "at": _now_utc(), "sig": _reg_sig(body),
           "task_ids": tasks_selected()}
    db.save_doc("mf_reg", rec)
    state["registration"] = rec
    return rec


# ------------------------------------------------------------------------------------------------ Pro model cameras: live view + count
def _latest_crowd(mf_id):
    q = (select(db.mf_alert).where(db.mf_alert.c.mf_camera_id == mf_id).where(db.mf_alert.c.crowd_estimate.isnot(None))
         .order_by(desc(db.mf_alert.c.ts_utc)).limit(1))
    with db.engine.connect() as c:
        r = c.execute(q).first()
    return dict(r._mapping) if r else None


def _recent(mf_id, minutes=15):
    from datetime import timedelta
    since = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    q = (select(db.mf_alert.c.mf_event_type, db.mf_alert.c.priority, db.mf_alert.c.ts_ist, db.mf_alert.c.alert_id)
         .where(db.mf_alert.c.mf_camera_id == mf_id).where(db.mf_alert.c.ts_utc >= since).order_by(desc(db.mf_alert.c.ts_utc)).limit(50))
    with db.engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(q)]


def pro_cameras(world):
    """Every camera registered on the Pro model, with its latest Pro count and the local feed that sees the same camera."""
    from . import videova
    links_ = getattr(world, "mf_links", None) or {}
    out = []
    for mid, c in mf_cameras().items():
        twin = links_.get(mid)
        uri = c.get("cam_uri") or ""
        local = None
        try:
            local = videova.local_for_url(uri) if "://" in uri else None
            if not local:
                hit = videova.match_feed(mid, c.get("label"), uri, twin)
                local = hit[0] if hit else None
        except Exception:  # pragma: no cover
            local = None
        lc = _latest_crowd(mid)
        age = None
        if lc:
            age = round((datetime.now(timezone.utc) - _parse_ts(lc["ts_utc"])).total_seconds())
        st = world.cam_state.get(local or "") or {}
        out.append({"mf_id": mid, "name": c.get("label") or mid, "location": c.get("location"), "lat": c.get("lat"), "lon": c.get("lon"),
                    "uri": _mask_uri(uri), "has_stream": "://" in uri or bool(local), "twin_camera_id": twin, "local_camera_id": local,
                    "local_count": int(st["count"]) if local and st.get("count") is not None else None,
                    "pro": ({"count": lc["crowd_estimate"], "threshold": lc.get("threshold"), "status": lc.get("crowd_status"),
                             "region": lc.get("region"), "ts_ist": lc["ts_ist"], "age_s": age} if lc else None),
                    "alerts_15m": len(_recent(mid)), "via": c.get("via")})
    out.sort(key=lambda r: (r["pro"] is None, r["name"]))
    return out


def pro_camera(world, mf_id):
    r = next((x for x in pro_cameras(world) if x["mf_id"] == mf_id), None)
    if r:
        r["recent"] = _recent(mf_id, 60)[:15]
    return r


def pro_stream_url(mf_id):
    return (mf_cameras().get(mf_id) or {}).get("cam_uri") or ""


# ------------------------------------------------------------------------------------------------ evidence card
_SKIP_ATTR = {"alertid", "cameraid", "taskid", "timestamp", "camuri", "imageurl", "frameurl", "videourl", "description"}


def _coords(v):
    """objectCoords as a list of shapes, each a list of [x, y] (normalised 0–1 or pixels, as sent)."""
    def pt(p):
        if isinstance(p, dict) and "x" in p and "y" in p:
            try:
                return [float(p["x"]), float(p["y"])]
            except (TypeError, ValueError):
                return None
        if isinstance(p, (list, tuple)) and len(p) >= 2 and all(isinstance(q, (int, float)) for q in p[:2]):
            return [float(p[0]), float(p[1])]
        return None
    if not isinstance(v, list) or not v:
        return []
    if all(pt(p) for p in v):                                  # one shape: [{x, y}, …]
        return [[pt(p) for p in v]]
    out = []
    for sh in v:                                               # several shapes: [[{x, y}, …], …] or [{points: […]}, …]
        if isinstance(sh, dict):
            sh = sh.get("points") or sh.get("coords") or []
        pts = [pt(p) for p in sh] if isinstance(sh, list) else []
        if pts and all(pts):
            out.append(pts)
    return out


def evidence_info(world, alert_id):
    """What the alert card shows: the facts in plain words, the detection outline and the best picture available."""
    from . import videova
    with db.engine.connect() as c:
        row = c.execute(select(db.mf_alert).where(db.mf_alert.c.alert_id == alert_id)).first()
    r = raw(alert_id)
    if not row or not r:
        return None
    n = dict(row._mapping)
    m = r["payload"] if isinstance(r["payload"], dict) else {}
    face = m.get("taskId") == "659baefa98110e3a0071bda7" or n.get("event_type") in ("face", "watchlist_match")
    attrs = {}
    for k, v in _attrs(m).items():
        if str(k).replace("_", "").lower() in _SKIP_ATTR or isinstance(v, (dict, list)) or v in (None, ""):
            continue
        if face and str(k).lower() in ("name", "person", "personname", "label", "identity"):
            continue
        attrs[str(k)] = v
    pics = [{"kind": k, "label": lab} for k, key, lab in (("frame", "frameUrl", "Pro model frame"), ("image", "imageUrl", "Pro model snapshot"))
            if m.get(key)]
    local = None
    try:
        hit = videova.match_feed(n.get("mf_camera_id"), m.get("camName"), m.get("camUri"), n.get("twin_camera_id"))
    except Exception:  # pragma: no cover
        hit = None
    if hit:
        cid, fname, how = hit
        t = _parse_ts(m.get("timeStamp") or n["ts_utc"]).timestamp()
        near = videova.frame_near(cid, t)
        last = near or videova.latest_plain(cid)
        if last:
            local = {"camera_id": cid, "feed": fname, "matched_by": how, "at_alert_time": bool(near),
                     "frame_time_utc": datetime.fromtimestamp(last[0], timezone.utc).isoformat(timespec="seconds"),
                     "offset_s": round(last[0] - t, 1)}
        else:
            local = {"camera_id": cid, "feed": fname, "matched_by": how, "at_alert_time": False, "frame_time_utc": None}
    cam = world.d["cameras"].get(n.get("twin_camera_id") or "") or {}
    zone = world.d["zones"].get(n.get("zone_id") or "") if isinstance(world.d.get("zones"), dict) else None
    return {"alert_id": alert_id, "event": n.get("mf_event_type"), "event_type": n.get("event_type"), "priority": n.get("priority"),
            "severity": n.get("severity"), "score": n.get("score"), "ts_ist": n.get("ts_ist"), "ts_utc": n.get("ts_utc"),
            "camera": {"name": m.get("camName"), "location": m.get("location") or m.get("cameraGroup"), "mf_id": n.get("mf_camera_id"),
                       "twin_id": n.get("twin_camera_id"), "twin_name": cam.get("name"), "zone_id": n.get("zone_id"),
                       "zone_name": (zone or {}).get("name") if isinstance(zone, dict) else None},
            "object": {"label": "(hidden)" if face else n.get("object_label"), "type": n.get("object_type")},
            "attributes": attrs, "coords": _coords(m.get("objectCoords")),
            "crowd": ({"estimate": n.get("crowd_estimate"), "threshold": n.get("threshold"), "status": n.get("crowd_status"),
                       "region": n.get("region")} if n.get("crowd_estimate") is not None else None),
            "pictures": pics, "video": bool(m.get("videoUrl")), "local": local,
            "lon": n.get("lon"), "lat": n.get("lat"), "twin_alert_id": n.get("twin_alert_id")}


# ------------------------------------------------------------------------------------------------ evidence proxy
def evidence(url):
    """Fetch an evidence image / frame / clip with the API key. Only hosts of the configured platform are allowed."""
    c = cfg()
    host = urllib.parse.urlparse(url).hostname or ""
    ok = {urllib.parse.urlparse(c["base_url"]).hostname or ""} | {h.strip() for h in str(c["evidence_hosts"] or "").split(",") if h.strip()}
    ok.discard("")
    if host not in ok:
        raise PermissionError("Evidence host is not the configured Pro model server")
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + c["api_key"]})
    with urllib.request.urlopen(req, timeout=20, context=_ctx(c) if url.startswith("https") else None) as r:
        return r.read(), r.headers.get("Content-Type", "application/octet-stream")


# ------------------------------------------------------------------------------------------------ replay (stored Metafusion alerts, e.g. the sandbox file)
def replay(world, items, gap_s=1.5, test_link=False, user=None):
    """Feed stored Metafusion alerts through the same webhook path, oldest first, with gaps compressed to ≤ gap_s.
    test_link: Metafusion cameras that are in no Excel row are paired with unlinked Excel cameras, marked TEST."""
    items = [m for m in items if isinstance(m, dict)]
    items.sort(key=lambda m: str(m.get("timeStamp") or ""))
    for m in items:
        _note_seen(m)
    if test_link:
        rows, extra = match()
        free = [r for r in rows if r["state"] != "linked"]
        seen = []
        for m in items:
            if m.get("cameraId") and m["cameraId"] not in seen:
                seen.append(m["cameraId"])
        linked = {r["mf_id"] for r in rows if r["state"] == "linked"}
        for mf_id in [s for s in seen if s not in linked]:
            if not free:
                break
            r = free.pop(0)
            set_link(r["id"], mf_id, user=user, test=True)
    apply(world)
    state["replay"] = {"status": "running", "total": len(items), "done": 0, "accepted": 0, "duplicates": 0, "rejected": 0, "started": _now_utc()}

    def run():
        prev = None
        for m in items:
            t = _parse_ts(m.get("timeStamp"))
            if prev and t:
                time.sleep(min(gap_s, max(0.05, (t - prev).total_seconds())))
            prev = t or prev
            try:
                m2 = dict(m)
                r = receive(world, m2, "replay", replay=True)
                k = "duplicates" if r.get("duplicate") else "accepted" if r.get("ok") else "rejected"
                state["replay"][k] += 1
            except Exception as e:  # pragma: no cover
                log.warning("replay: %s", e)
                state["replay"]["rejected"] += 1
            state["replay"]["done"] += 1
        state["replay"]["status"] = "done"
    threading.Thread(target=run, daemon=True, name="mf-replay").start()
    return state["replay"]


# ------------------------------------------------------------------------------------------------ engine hooks
_sig = {"v": None, "t": 0.0}


def startup(world):
    """Called when the twin loads: its tables (additive, created if missing), rules, camera links, first Camera API sync."""
    db.meta.create_all(db.engine, tables=[db.mf_alert_raw, db.mf_alert, db.mf_correlation])
    for old in [k for k in world.d["rules"] if k.startswith("MF-")]:      # rules saved under the earlier ids
        world.d["rules"].pop(old, None)
        db.delete_doc("rules", old)
    for r in EXTRA_RULES:
        if r["id"] not in world.d["rules"]:
            world.d["rules"][r["id"]] = dict(r)
            world.save("rules", world.d["rules"][r["id"]])
    try:
        apply(world)
    except Exception as e:  # pragma: no cover
        log.warning("Pro model camera links: %s", e)
    c = cfg()
    if c["enabled"] != "off" and c["base_url"]:
        _sig["t"] = time.time()
        threading.Thread(target=sync_api, args=(world,), daemon=True, name="mf-sync").start()


def tick(world):
    """Engine tick: re-link when the camera list changed; periodic Camera API sync."""
    from . import inbox
    if world.tick_n % 5:
        return
    sig = (len(inbox._cameras), tuple(sorted(c["id"] for c in inbox._cameras))[:200], len(links()), len(mf_cameras()))
    if sig != _sig["v"]:
        _sig["v"] = sig
        try:
            apply(world)
        except Exception as e:  # pragma: no cover
            log.warning("Pro model re-link: %s", e)
        threading.Thread(target=auto_register, args=(world,), daemon=True, name="mf-autoreg").start()
    c = cfg()
    every = float(c["sync_min"] or 60) * 60
    if not state.get("sync_ok") or (state.get("registration") or {}).get("status") not in (None, 200):
        every = min(every, 300)                      # server not reached / registration failed: try again every 5 min
    if c["enabled"] != "off" and c["base_url"] and time.time() - _sig["t"] > every:
        _sig["t"] = time.time()
        threading.Thread(target=sync_api, args=(world,), daemon=True, name="mf-sync").start()


if __name__ == "__main__":                       # server-side configuration:  python -m app.services.metafusion base_url=https://10.0.0.5:8443
    import sys
    kv = dict(a.split("=", 1) for a in sys.argv[1:] if "=" in a)
    print(json.dumps(set_cfg(**kv), indent=1))
