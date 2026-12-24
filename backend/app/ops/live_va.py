"""Live video analytics on RTSP / HTTP camera streams with the local model (M11 AI analytics & crowd density).

Cameras come from
* ``<data folder>/live_cameras/*.csv | *.json`` (department list; on the VM ``D:\\pushkaralu\\live_cameras``), and
* cameras added in the portal (Admin > Video Analytics > Live cameras), kept in ``<var>/live_cameras.json``.
A row: ``name, url`` plus either ``camera_id`` (a twin camera whose SIM feed the stream replaces) or ``lon, lat``
(a new twin camera there). Optional: ``area_m2`` (ground seen, for density), ``pedestrian_only`` (yes = vehicles
alarm), ``interval_s`` (seconds between analysed frames, default 2), ``loiter_s`` (default 180).
Stream addresses carry the camera password: they stay on the server and are shown masked in the portal.

Every stream has a reader thread that keeps only the newest frame (no lag) and reconnects with back-off. One
analyser thread goes round the cameras: YOLOX-S (COCO, ONNX on the CPU) finds people, vehicles, bags and knives,
a small tracker follows them between frames, and the analytics below run on the tracks. What they find enters the
twin through the same paths as the SIM data: person counts replace the camera's SIM count (zone density, forecast,
alerts follow) and events become VA events / alerts. Analytics a stream cannot give (no such scene in view, or a
model the local engine does not have) stay on the Pro model or SIM - see ``catalogue()``.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import math
import os
import re
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np

from ..config import get_settings

log = logging.getLogger("pushkaralu.live_va")
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|stimeout;8000000")

PERSON, KNIFE = 0, 43
VEHICLES = {1: "bicycle", 2: "car", 3: "two_wheeler", 5: "bus", 7: "truck"}
BAGS = {24: "backpack", 26: "handbag", 28: "suitcase"}
KEEP = {PERSON: "person", KNIFE: "knife", **VEHICLES, **BAGS}
THR = {PERSON: 0.35, KNIFE: 0.5}
OFFLINE_S = 20.0

# what the VA engine gives, and where each analytic comes from: local model on the RTSP cameras, Pro model, SIM
CATALOGUE = [
    {"id": "people_count", "name": "People count & crowd density", "local": True, "pro": True, "alert": "density_crowded / density_critical",
     "model": "YOLOX-S person detector, full frame + 2x2 tiles; density = count / ground area seen (p/m²), bands <2 · 2-4 · 4-5 · >5",
     "dept": "Zone in-charge (Police)"},
    {"id": "crowd_surge", "name": "Crowd surge", "local": True, "pro": False, "alert": "va_crowd_surge",
     "model": "count now vs the last 2-5 minutes on the same camera (> 1.5x and at least 15 people)", "dept": "Police"},
    {"id": "counter_flow", "name": "Reverse / counter flow", "local": True, "pro": False, "alert": "va_counter_flow",
     "model": "tracker (IoU + centroid) direction of every moving person; share against the main direction", "dept": "Police"},
    {"id": "loitering", "name": "Loitering", "local": True, "pro": True, "alert": "va_loitering",
     "model": "tracker dwell time in one place (default 3 min)", "dept": "Police"},
    {"id": "fall", "name": "Person fall / slip (water edge)", "local": True, "pro": True, "alert": "va_fall",
     "model": "tracked person box turns wider than tall for 2 frames", "dept": "Health / SDRF"},
    {"id": "abandoned_object", "name": "Abandoned object", "local": True, "pro": True, "alert": "unattended_object",
     "model": "COCO backpack / handbag / suitcase still for 60 s with nobody next to it", "dept": "Police (BDDS)"},
    {"id": "women_safety", "name": "Person encircled (women safety cue)", "local": True, "pro": True, "alert": "va_encircled",
     "model": "a person with 4+ others close around in a thin scene; gender cues come from the Pro model (Woman in isolation / hailing help)",
     "dept": "Police (women's cell)"},
    {"id": "weapon", "name": "Weapon (knife)", "local": True, "pro": True, "alert": "va_weapon",
     "model": "COCO knife confirmed on 2 frames; guns / swords need the Pro model's weapon task", "dept": "Police (QRT)"},
    {"id": "vehicle_count", "name": "Vehicle count by class", "local": True, "pro": True, "alert": "-",
     "model": "COCO car / two-wheeler / bus / truck / bicycle, tracked, per minute", "dept": "Traffic Police"},
    {"id": "traffic_jam", "name": "Traffic jam / queue", "local": True, "pro": True, "alert": "traffic_jam",
     "model": "6+ tracked vehicles slower than ~5 km/h for 60 s", "dept": "Traffic Police"},
    {"id": "vehicle_intrusion", "name": "Vehicle in a pedestrian zone", "local": True, "pro": True, "alert": "va_vehicle_intrusion",
     "model": "vehicle on a camera marked pedestrian-only, 2 frames", "dept": "Traffic Police"},
    {"id": "camera_health", "name": "Camera health / tampering", "local": True, "pro": True, "alert": "camera_offline / va_camera_tamper",
     "model": "no frame for 20 s, frozen picture, covered or dark lens", "dept": "Camera SI"},
    {"id": "fire_smoke", "name": "Fire & smoke", "local": False, "pro": True, "alert": "va_fire_smoke", "model": "Pro model task", "dept": "Fire"},
    {"id": "violence", "name": "Violence", "local": False, "pro": True, "alert": "va_violence", "model": "Pro model task", "dept": "Police"},
    {"id": "intrusion", "name": "Intrusion / edge crossing (river edge, barricade)", "local": False, "pro": True, "alert": "va_intrusion",
     "model": "Pro model task", "dept": "Police / SDRF"},
    {"id": "water_level", "name": "Water level at the ghat", "local": False, "pro": True, "alert": "va_water_level", "model": "Pro model task",
     "dept": "Irrigation / SDRF"},
    {"id": "anpr", "name": "Number plates (ANPR)", "local": False, "pro": True, "alert": "-", "model": "Pro model task", "dept": "Traffic Police"},
    {"id": "face", "name": "Watch-list match (restricted)", "local": False, "pro": True, "alert": "va_watchlist", "model": "Pro model task; names never shown",
     "dept": "Police"},
]
CAT = {c["id"]: c for c in CATALOGUE}

_lock = threading.RLock()
_cams: dict[str, "Stream"] = {}
_pending: deque = deque(maxlen=500)  # events waiting for the twin
_log: deque = deque(maxlen=2000)  # every event, for the portal
pro_counts: dict[str, tuple[float, float]] = {}  # twin camera id -> (count, real time) from the Pro model
PRO_HOLD_S = 300.0
SIM_EVERY_S = 1200.0  # twin seconds between SIM events for analytics no live camera or Pro model gives
_stats = {"started": None, "detector": None, "error": None}
_threads = {"analyser": None, "stop": False}


# ---------------------------------------------------------------------------------------------- configuration
def store_path() -> Path:
    s = get_settings()
    p = Path(s.results_dir).parent / "live_cameras.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def mask(url: str) -> str:
    return re.sub(r"//[^/@]*@", "//•••@", url or "")


def _bool(v) -> bool:
    return str(v or "").strip().lower() in ("1", "y", "yes", "true", "on")


def _f(v, d=None):
    try:
        return float(v) if v not in (None, "") else d
    except (TypeError, ValueError):
        return d


def _row(r: dict, origin: str) -> dict | None:
    r = {str(k).strip().lower().replace(" ", "_"): v for k, v in r.items() if k is not None}
    url = str(r.get("url") or r.get("rtsp") or r.get("stream") or r.get("rtsp_url") or "").strip()
    if not url:
        return None
    name = str(r.get("name") or r.get("camera_name") or url.split("@")[-1]).strip()
    cid = str(r.get("camera_id") or r.get("twin_camera") or "").strip() or None
    key = str(r.get("key") or "").strip() or re.sub(r"[^a-z0-9]+", "-", (cid or name).lower()).strip("-")
    return {"key": key, "name": name, "url": url, "camera_id": cid, "lon": _f(r.get("lon") or r.get("longitude")),
            "lat": _f(r.get("lat") or r.get("latitude")), "area_m2": _f(r.get("area_m2") or r.get("counted_area_m2")),
            "pedestrian_only": _bool(r.get("pedestrian_only")), "interval_s": _f(r.get("interval_s"), 2.0),
            "loiter_s": _f(r.get("loiter_s"), 180.0), "origin": origin, "enabled": not _bool(r.get("disabled"))}


def _store() -> list[dict]:
    try:
        d = json.loads(store_path().read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _write_store(rows: list[dict]) -> None:
    store_path().write_text(json.dumps(rows, indent=1), encoding="utf-8")


def _from_files() -> list[dict]:
    out, seen = [], set()
    folder = Path(get_settings().data_folder) / "live_cameras"
    files = sorted(folder.glob("*.csv")) + sorted(folder.glob("*.json")) if folder.is_dir() else []
    for p in files:
        try:
            if p.suffix == ".csv":
                rows = list(csv.DictReader(io.StringIO(p.read_text(encoding="utf-8-sig"))))
            else:
                d = json.loads(p.read_text(encoding="utf-8"))
                rows = d if isinstance(d, list) else d.get("cameras", [d])
            for r in rows:
                c = _row(r, f"data folder: live_cameras/{p.name}")
                if c and c["key"] not in seen:
                    seen.add(c["key"])
                    out.append(c)
        except Exception as exc:  # noqa: BLE001
            log.warning("live cameras %s: %s", p, exc)
    return out


def configured() -> list[dict]:
    """Cameras of the data-folder list, with the changes made in the portal on top, then cameras added in the portal."""
    files = _from_files()
    fkeys = {c["key"]: c for c in files}
    edits = {}
    for r in _store():
        c = _row(r, "added in the portal")
        if c:
            edits[c["key"]] = c
    out = []
    for c in files:
        e = edits.pop(c["key"], None)
        out.append({**e, "origin": c["origin"] + " · edited in the portal", "edited": True} if e else {**c, "edited": False})
    out += [{**c, "edited": False} for k, c in edits.items() if k not in fkeys]
    return out


def camera(key: str) -> dict:
    c = next((x for x in configured() if x["key"] == key), None)
    if c is None:
        raise KeyError(key)
    return c


_FIELDS = ("name", "url", "camera_id", "lon", "lat", "area_m2", "pedestrian_only", "interval_s", "loiter_s")


def _as_row(c: dict) -> dict:
    r = {k: c.get(k) for k in _FIELDS}
    r.update(key=c["key"], disabled=not c.get("enabled", True))
    return r


def add_camera(row: dict) -> dict:
    c = _row(row, "added in the portal")
    if c is None:
        raise ValueError("a stream address (rtsp://… or http://…) is needed")
    if any(x["key"] == c["key"] for x in configured()):
        raise ValueError(f"a camera '{c['key']}' already exists - edit it instead")
    _write_store(_store() + [_as_row({**c, "enabled": True})])
    restart()
    return public(c)


def update_camera(key: str, changes: dict) -> dict:
    """Edit any camera (data-folder ones too: the change is kept in the portal, the department file is not touched)."""
    cur = camera(key)
    new = {**cur, **{k: v for k, v in changes.items() if k in _FIELDS or k == "enabled"}}
    if not str(new.get("url") or "").strip():
        raise ValueError("a stream address (rtsp://… or http://…) is needed")
    new["camera_id"] = (str(new.get("camera_id") or "").strip() or None)
    rows = [r for r in _store() if (_row(r, "") or {}).get("key") != key] + [_as_row(new)]
    _write_store(rows)
    restart()
    return public(camera(key))


def remove_camera(key: str) -> str:
    """A camera added in the portal is removed; a data-folder camera goes back to what its file says."""
    cur = _store()
    left = [r for r in cur if (_row(r, "") or {}).get("key") != key]
    if len(left) == len(cur):
        raise KeyError(key)
    _write_store(left)
    restart()
    return "reverted" if any(c["key"] == key for c in _from_files()) else "removed"


def public(c: dict) -> dict:
    return {**{k: v for k, v in c.items() if k != "url"}, "url": mask(c["url"])}


# ---------------------------------------------------------------------------------------------- tracker
class Tracks:
    """Greedy IoU / centroid tracker in pixels; enough for dwell, direction and stillness at 0.5 fps."""

    def __init__(self):
        self.items: dict[int, dict] = {}
        self.next = 1

    def update(self, boxes: list[list[float]], now: float, max_age: float = 8.0) -> list[dict]:
        live = [t for t in self.items.values() if now - t["seen"] <= max_age]
        used, out = set(), []
        for b in boxes:
            cx, cy, h = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, max(b[3] - b[1], 1.0)
            best, bd = None, 1e9
            for t in live:
                if t["id"] in used:
                    continue
                d = math.hypot(cx - t["cx"], cy - t["cy"]) / max(h, t["h"])
                if d < 1.2 and d < bd:
                    best, bd = t, d
            if best is None:
                best = {"id": self.next, "first": now, "x0": cx, "y0": cy, "path": deque(maxlen=12), "flags": {}}
                self.next += 1
                self.items[best["id"]] = best
            dt = max(now - best.get("seen", now), 1e-3)
            best["v"] = ((cx - best["cx"]) / dt, (cy - best["cy"]) / dt) if "cx" in best else (0.0, 0.0)
            best.update(cx=cx, cy=cy, h=h, w=b[2] - b[0], seen=now, box=b)
            best["path"].append((now, cx, cy))
            used.add(best["id"])
            out.append(best)
        for k in [k for k, t in self.items.items() if now - t["seen"] > max_age]:
            del self.items[k]
        return out


# ---------------------------------------------------------------------------------------------- streams
class Stream:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.frame = None
        self.frame_t = 0.0
        self.jpeg = None
        self.status = "connecting"
        self.error = None
        self.fps = None
        self.size = None
        self.stop = False
        self.people = Tracks()
        self.vehicles = Tracks()
        self.bags = Tracks()
        self.counts: deque = deque(maxlen=200)  # (t, persons)
        self.vehicle_counts: dict[str, int] = {}
        self.last = {}
        self.cool: dict[str, float] = {}
        self.knife_hits = 0
        self.veh_hits = 0
        self.still_since = None
        self.prev_small = None
        self.analysed = 0
        self.th = threading.Thread(target=self._read, name=f"rtsp-{cfg['key']}", daemon=True)
        self.th.start()

    def _read(self):
        import cv2

        back = 3.0
        while not self.stop:
            cap = cv2.VideoCapture(self.cfg["url"], cv2.CAP_FFMPEG)
            if not cap.isOpened():
                self.status, self.error = "offline", "stream does not open (address, password, network or camera off)"
                cap.release()
                time.sleep(back)
                back = min(back * 2, 60.0)
                continue
            self.status, self.error, back = "online", None, 3.0
            self.fps = cap.get(cv2.CAP_PROP_FPS) or None
            is_file = not re.match(r"^[a-z]+://", self.cfg["url"], re.I)
            while not self.stop:
                ok, fr = cap.read()
                if not ok:
                    if is_file:  # a local file used as a test stream: loop it
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        continue
                    self.status, self.error = "offline", "stream stopped"
                    break
                with _lock:
                    self.frame, self.frame_t = fr, time.time()
                    self.size = [int(fr.shape[1]), int(fr.shape[0])]
                if is_file:
                    time.sleep(1.0 / (self.fps or 25.0))
            cap.release()
            time.sleep(back)

    def emit(self, kind: str, label: str, conf: float = 0.8, cool_s: float = 300.0, **extra) -> None:
        now = time.time()
        if now - self.cool.get(kind, 0) < cool_s:
            return
        self.cool[kind] = now
        ev = {"kind": kind, "label": label, "confidence": round(float(conf), 2), "camera_key": self.cfg["key"], "camera": self.cfg["name"],
              "camera_id": self.cfg.get("camera_id"), "real_t": now, "source": "Local model (RTSP)", **extra}
        _pending.append(ev)
        _log.append(ev)


def restart() -> None:
    stop()
    start()


def start() -> None:
    with _lock:
        for c in configured():
            if c["enabled"] and c["key"] not in _cams:
                _cams[c["key"]] = Stream(c)
        _stats["started"] = time.time()
        if _threads["analyser"] is None and _cams:
            _threads["stop"] = False
            th = threading.Thread(target=_analyser, name="live-va", daemon=True)
            _threads["analyser"] = th
            th.start()


def stop() -> None:
    with _lock:
        for s in _cams.values():
            s.stop = True
        _cams.clear()
        _threads["stop"] = True
        _threads["analyser"] = None


# ---------------------------------------------------------------------------------------------- detection + analytics
def detect(sess, img) -> dict[int, np.ndarray]:
    from . import video_va as V

    out, r = V._raw(sess, img)
    res = {}
    for c in KEEP:
        d, _ = V._boxes(out, r, out[:, 4] * out[:, 5 + c], THR.get(c, 0.4))
        res[c] = V._nms(d)
    if img.shape[1] > 960:  # small, distant people: tiles like the clip analysis
        res[PERSON] = V.detect_people(sess, img)
    return res


def _dets(res, classes) -> list[list[float]]:
    return [list(map(float, b[:4])) + [float(b[4])] for c in classes for b in res.get(c, [])]


def analyse(s: Stream, img, res: dict, now: float) -> None:
    import cv2

    cfg = s.cfg
    persons = _dets(res, [PERSON])
    tp = s.people.update([b[:4] for b in persons], now)
    n = len(persons)
    s.counts.append((now, n))
    # crowd surge: now vs 2-5 minutes ago
    old = [c for t, c in s.counts if 120 <= now - t <= 300]
    if old and n >= 15 and n > 1.5 * (sum(old) / len(old)):
        s.emit("crowd_surge", f"Crowd surge: {n} people now, {sum(old) / len(old):.0f} a few minutes ago", 0.75, count=n)
    # direction of movement; counter flow
    mv = [(t["v"][0] / t["h"], t["v"][1] / t["h"]) for t in tp if t.get("v") and math.hypot(*t["v"]) / t["h"] > 0.15]
    flow = None
    if len(mv) >= 6:
        mx, my = np.mean([m[0] for m in mv]), np.mean([m[1] for m in mv])
        flow = math.degrees(math.atan2(mx, -my)) % 360
        if math.hypot(mx, my) > 0.05:
            opp = [m for m in mv if (m[0] * mx + m[1] * my) / (math.hypot(*m) * math.hypot(mx, my) + 1e-9) < -0.5]
            if len(opp) >= 4 and len(opp) / len(mv) >= 0.25:
                s.emit("counter_flow", f"Counter flow: {len(opp)} of {len(mv)} moving people walk against the main direction", 0.7)
    # loitering
    for t in tp:
        if now - t["first"] > cfg["loiter_s"] and math.hypot(t["cx"] - t["x0"], t["cy"] - t["y0"]) < 1.5 * t["h"] and n <= 25:
            s.emit("loitering", f"Person in one place for {int((now - t['first']) / 60)} min", 0.7, cool_s=600)
    # fall: box wider than tall on two frames for a track that was upright
    for t in tp:
        lying = t["w"] > 1.2 * t["h"]
        f = t["flags"]
        if not lying:
            f["upright"] = True
            f["lying"] = 0
        elif f.get("upright"):
            f["lying"] = f.get("lying", 0) + 1
            if f["lying"] >= 2:
                s.emit("fall", "Person down / slipped", 0.65, cool_s=180)
    # person encircled (thin scene, 4+ people tightly around one)
    if 5 <= n <= 14:
        for t in tp:
            near = [u for u in tp if u is not t and math.hypot(u["cx"] - t["cx"], u["cy"] - t["cy"]) < 1.1 * t["h"]]
            if len(near) >= 4:
                s.emit("women_safety", f"Person encircled by a group of {len(near)}", 0.55, cool_s=600)
                break
    # abandoned object
    tb = s.bags.update([b[:4] for b in _dets(res, BAGS)], now)
    for t in tb:
        still = math.hypot(t["cx"] - t["x0"], t["cy"] - t["y0"]) < 0.5 * max(t["h"], 10)
        alone = all(math.hypot(u["cx"] - t["cx"], u["cy"] - t["cy"]) > 1.5 * u["h"] for u in tp)
        if still and alone and now - t["first"] > 60:
            s.emit("abandoned_object", "Bag left alone for over a minute", 0.7, cool_s=900)
    # weapon (knife), confirmed on 2 frames
    s.knife_hits = s.knife_hits + 1 if len(res.get(KNIFE, [])) else 0
    if s.knife_hits >= 2:
        s.emit("weapon", "Knife seen", float(res[KNIFE][0][4]), cool_s=300)
    # vehicles: counts, jam, intrusion
    vb = [(VEHICLES[c], list(map(float, b[:4]))) for c in VEHICLES for b in res.get(c, [])]
    tv = s.vehicles.update([b for _, b in vb], now)
    cls_count: dict[str, int] = {}
    for c, _ in vb:
        cls_count[c] = cls_count.get(c, 0) + 1
    s.vehicle_counts = cls_count
    slow = [t for t in tv if now - t["first"] > 10 and math.hypot(*t.get("v", (0, 0))) / t["h"] * 1.5 < 1.4]
    f = s.last
    if len(slow) >= 6:
        f.setdefault("jam_since", now)
        if now - f["jam_since"] >= 60:
            s.emit("traffic_jam", f"Traffic jam: {len(slow)} vehicles near standstill for {int(now - f['jam_since'])} s", 0.7, cool_s=600,
                   vehicles=len(slow))
    else:
        f.pop("jam_since", None)
    s.veh_hits = s.veh_hits + 1 if (cfg["pedestrian_only"] and vb) else 0
    if s.veh_hits >= 2:
        s.emit("vehicle_intrusion", f"{vb[0][0].replace('_', '-')} in a pedestrian-only area", 0.7, cool_s=300)
    # camera health: covered / dark / frozen picture
    small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (64, 36))
    if small.std() < 6 or small.mean() < 12:
        s.emit("camera_health", "Camera view blocked, covered or dark", 0.8, cool_s=900, health="blocked")
    if s.prev_small is not None and np.abs(small.astype(int) - s.prev_small.astype(int)).mean() < 0.3:
        s.still_since = s.still_since or now
        if now - s.still_since > 120 and n == 0:
            s.emit("camera_health", "Picture frozen for 2 minutes", 0.6, cool_s=900, health="frozen")
    else:
        s.still_since = None
    s.prev_small = small
    s.last.update(t=now, persons=n, vehicles=len(vb), flow_deg=None if flow is None else round(flow, 0), tracks=len(tp))
    # annotated frame for the portal
    vis = img.copy()
    for b in persons:
        cv2.rectangle(vis, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (60, 200, 60), 2)
    for c, b in vb:
        cv2.rectangle(vis, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (40, 160, 255), 2)
    for b in _dets(res, BAGS) + _dets(res, [KNIFE]):
        cv2.rectangle(vis, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (0, 0, 255), 2)
    txt = f"{cfg['name']}  people {n}  vehicles {len(vb)}  {time.strftime('%H:%M:%S')}"
    cv2.rectangle(vis, (0, 0), (vis.shape[1], 30), (20, 30, 60), -1)
    cv2.putText(vis, txt, (8, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
    sc = 960 / vis.shape[1] if vis.shape[1] > 960 else 1.0
    if sc < 1:
        vis = cv2.resize(vis, (int(vis.shape[1] * sc), int(vis.shape[0] * sc)))
    ok, buf = cv2.imencode(".jpg", vis, [cv2.IMWRITE_JPEG_QUALITY, 75])
    if ok:
        s.jpeg = buf.tobytes()
    s.analysed += 1


def _analyser():
    from . import video_va as V

    try:
        sess = V._session("yolox_s")
        _stats["detector"] = "YOLOX-S (COCO), ONNX Runtime CPU"
    except Exception as exc:  # noqa: BLE001
        _stats["error"] = f"local model not available: {exc}"
        log.warning("live VA: %s", _stats["error"])
        return
    nxt: dict[str, float] = {}
    while not _threads["stop"]:
        with _lock:
            cams = list(_cams.values())
        did = False
        for s in cams:
            now = time.time()
            if s.status != "online" or s.frame is None:
                if now - (s.frame_t or _stats["started"] or now) > OFFLINE_S:
                    s.emit("camera_offline", "Stream offline: " + (s.error or "no picture"), 0.9, cool_s=900, health="offline")
                continue
            if now - s.frame_t > OFFLINE_S:
                s.status = "stale"
                s.emit("camera_offline", "No new picture for 20 s", 0.9, cool_s=900, health="offline")
                continue
            if now < nxt.get(s.cfg["key"], 0):
                continue
            nxt[s.cfg["key"]] = now + max(s.cfg["interval_s"], 0.5)
            with _lock:
                img = s.frame.copy()
            try:
                analyse(s, img, detect(sess, img), now)
            except Exception as exc:  # noqa: BLE001
                s.error = f"analysis: {exc}"
                log.exception("live VA %s", s.cfg["key"])
            did = True
        time.sleep(0.05 if did else 0.3)


# ---------------------------------------------------------------------------------------------- into the twin
ALERT_OF = {"crowd_surge": "va_crowd_surge", "counter_flow": "va_counter_flow", "loitering": "va_loitering", "fall": "va_fall",
            "women_safety": "va_encircled", "abandoned_object": "unattended_object", "weapon": "va_weapon", "traffic_jam": "traffic_jam",
            "vehicle_intrusion": "va_vehicle_intrusion", "fire_smoke": "va_fire_smoke", "violence": "va_violence", "intrusion": "va_intrusion",
            "water_level": "va_water_level", "face_match": "va_watchlist", "overcrowd": "density_crowded"}


def twin_camera(world, cfg: dict):
    if cfg.get("camera_id"):
        return next((c for c in world.cams if c.camera_id == cfg["camera_id"]), None)
    return next((c for c in world.cams if c.props.get("live_key") == cfg["key"]), None)


def feed(world) -> None:
    """Called from the twin's VA cycle: live counts replace the SIM count of the linked camera; events become VA events
    and alerts (VA events from the Pro model arrive the same way)."""
    with _lock:
        cams = list(_cams.values())
    src = world.integration.sources.get("va")
    for s in cams:
        c = twin_camera(world, s.cfg)
        if c is None or not s.last.get("t") or time.time() - s.last["t"] > OFFLINE_S:
            continue
        if src is not None:
            src.latest[c.camera_id] = {"entity_id": c.camera_id, "value": s.last["persons"], "t": world.t, "source": "Local model (RTSP)"}
    for cid, (cnt, rt) in list(pro_counts.items()):
        if time.time() - rt <= PRO_HOLD_S and src is not None and not (src.latest.get(cid) or {}).get("source", "").startswith("Local"):
            src.latest[cid] = {"entity_id": cid, "value": cnt, "t": world.t, "source": "Pro model"}
    while _pending:
        ev = _pending.popleft()
        push_event(world, ev)
    _sim_event(world)


def _sim_event(world) -> None:
    """Analytics with no live camera and no Pro model feed are kept alive by SIM events (log only, labelled SIM)."""
    nxt = getattr(world, "_va_sim_next", None)
    if nxt is None:
        world._va_sim_next = world.t + SIM_EVERY_S / 4
        return
    if world.t < nxt:
        return
    world._va_sim_next = world.t + SIM_EVERY_S * float(world.rng.uniform(0.6, 1.4))
    cat = {c["id"]: c for c in catalogue()}
    pool = [k for k, c in cat.items() if c["sources"] == ["SIM"] and k not in ("people_count", "vehicle_count", "face", "anpr")]
    cams = [c for c in world.cams if c.stage == "existing" and world.cam_online(c) and not c.props.get("live_key")]
    if not pool or not cams:
        return
    k = pool[int(world.rng.integers(len(pool)))]
    c = cams[int(world.rng.integers(len(cams)))]
    push_event(world, {"kind": k, "label": f"{CAT[k]['name']} (SIM)", "confidence": 0.8, "camera_id": c.camera_id, "source": "SIM", "sim": True})


def push_event(world, ev: dict) -> dict | None:
    from .world import hhmm

    c = twin_camera(world, {"camera_id": ev.get("camera_id"), "key": ev.get("camera_key")}) if ev.get("camera_key") else None
    if c is None and ev.get("camera_id"):
        c = next((x for x in world.cams if x.camera_id == ev["camera_id"]), None)
    zone = c.zone_id if c else None
    e = {"id": f"VA-{int(world.t)}-{len(world.va_events)}", "event_type": ev["kind"], "camera_id": c.camera_id if c else ev.get("camera"),
         "confidence": ev.get("confidence"), "t": world.t, "clock": hhmm(world.t, True), "label": ev.get("label"), "source": ev.get("source"),
         "lon": c.lon if c else None, "lat": c.lat if c else None, "sim": ev.get("sim", False)}
    world.va_events.append(e)
    typ = None if ev.get("sim") else ALERT_OF.get(ev["kind"])
    if ev["kind"] == "camera_health" and c is not None and not ev.get("sim"):
        typ = "camera_offline" if ev.get("health") == "offline" else "va_camera_tamper"
    if typ is None or typ == "density_crowded":
        return None
    fmt = {"camera": c.camera_id if c else ev.get("camera", ""), "road": ev.get("camera", ""), "what": ev.get("label", "")}
    try:
        return world.raise_alert(typ, key=f"{typ}:{e['camera_id']}", zone_id=zone, source="va", fmt=fmt, details=e,
                                 location={"lon": e["lon"], "lat": e["lat"]} if e["lon"] is not None else None)
    except Exception:  # noqa: BLE001
        log.exception("VA alert %s", typ)
        return None


# ---------------------------------------------------------------------------------------------- read API
def status() -> dict:
    with _lock:
        rows = []
        for c in configured():
            s = _cams.get(c["key"])
            rows.append({**public(c), "status": s.status if s else ("disabled" if not c["enabled"] else "stopped"), "error": s.error if s else None,
                         "last": dict(s.last) if s else {}, "vehicles_by_class": dict(s.vehicle_counts) if s else {},
                         "analysed_frames": s.analysed if s else 0, "frame_size": s.size if s else None,
                         "series": [[round(t), n] for t, n in list(s.counts)[-90:]] if s else []})
        return {"cameras": rows, "detector": _stats["detector"], "error": _stats["error"], "events": list(_log)[-200:][::-1]}


def jpeg(key: str) -> bytes | None:
    s = _cams.get(key)
    return s.jpeg if s else None


def catalogue(pro_seen: dict | None = None) -> list[dict]:
    """Every analytic with where it comes from now: local model (live RTSP), Pro model or SIM."""
    pro_seen = pro_seen or {}
    with _lock:
        live = [s for s in _cams.values() if s.last.get("t") and time.time() - s.last["t"] < 60]
    seen = {}
    for e in _log:
        seen[e["kind"]] = seen.get(e["kind"], 0) + 1
    out = []
    for c in CATALOGUE:
        src = []
        if c["local"] and live:
            src.append("Local model")
        if pro_seen.get(c["id"]):
            src.append("Pro model")
        if not src:
            src.append("SIM")
        out.append({**c, "sources": src, "live_cameras": len(live) if c["local"] else 0, "events_local": seen.get(c["id"], 0),
                    "events_pro": pro_seen.get(c["id"], 0)})
    return out


def ensure_twin_cameras() -> list[str]:
    """Live cameras given with lon / lat (and no twin camera id) get a camera on the twin site."""
    from sqlalchemy import select

    from ..db import SessionLocal
    from ..models import Feature, Site
    from ..services import sites as svc

    want = [c for c in configured() if not c.get("camera_id") and c.get("lon") is not None and c.get("lat") is not None]
    if not want:
        return []
    db = SessionLocal()
    added = []
    try:
        site = next((s for s in db.scalars(select(Site)) if (s.assets or {}).get("source_folder") == get_settings().data_folder_site), None)
        if site is None:
            return []
        have = {(f.properties or {}).get("live_key") for f in db.scalars(select(Feature).where(Feature.site_id == site.id)) if f.pk_type == "camera"}
        for i, c in enumerate(want):
            if c["key"] in have:
                continue
            cid = f"LIVE-{i + 1:02d}"
            props = {"pk_type": "camera", "name": c["name"], "camera_id": cid, "live_key": c["key"], "height_m": 8, "bearing_deg": 0, "fov_deg": 70,
                     "tilt_deg": 30, "range_m": 40, "status": "online", "stage": "existing", "feed": "RTSP (local model)",
                     "counted_area_m2": c.get("area_m2") or 150.0, "owner_department": "Police Department"}
            svc.add_features(db, site, [{"type": "Feature", "id": f"live_{c['key']}", "geometry": {"type": "Point", "coordinates": [c["lon"], c["lat"]]},
                                         "properties": props}], source="live camera")
            added.append(cid)
        db.commit()
    finally:
        db.close()
    return added
