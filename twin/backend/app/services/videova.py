"""Live video analytics connector: real video → people on the ground → P-03 density.

Drop a video (or an RTSP / HTTP stream address) into the video_feeds folder together with a small camera
file of the same name (`pushkarghat.mp4` + `pushkarghat.json`):

    {"name": "Pushkar Ghat east", "lon": 81.76715, "lat": 17.00641,
     "height_m": 8, "azimuth_deg": 210, "tilt_deg": 28, "hfov_deg": 70, "counting_range_m": 40}

Optional keys: "camera_id" (an existing twin camera whose simulated feed this video replaces – its surveyed
pose is used where the file leaves a value out), "video" (file name or rtsp://… / http://… address),
"interval_s" (seconds between analysed frames, default 2), "min_confidence" (default 0.35) and
"gcps" (≥ 6 surveyed points [{"px": [u, v], "ground": [lon, lat]}] for a P-09 homography instead of the
pinhole model from the camera pose).

Recordings (department CCTV clips) all start at system start (T0) and each loops at its own length – an 11 s clip
and a 3 h clip both keep playing, and the frame analysed is the one "on air" at that moment (position = time since
T0 modulo the clip length). With many recordings the analysis interval grows with the load (about 0.25 s of CPU per
frame), so every clip keeps updating the counts. Every interval the worker reads the current frame, detects people
(YOLOX-S ONNX through OpenCV DNN, Apache-2.0, downloaded once into data/models; OpenCV HOG when the model
is not available), takes the foot point of each box, projects it to the ground with the camera's
homography, keeps the people inside the camera's monitored area and hands them to the same ingest code as
the VA webhook (ground_points). Density inside the view then follows where people actually stand.

The same frame also feeds the other analytics (see va_analytics.CATALOGUE): vehicles (COCO car / motorcycle /
bicycle / bus / truck) are counted per minute with their speed on the ground, a queue of slow vehicles raises a
traffic-jam event, people are tracked for loitering, encirclement and chasing (women-in-distress cues), and a
knife (COCO) or – with a custom weapon model in data/models/weapon.onnx + weapon.names (YOLOv8 export) – a gun,
sword or axe raises a weapon event. Religious items the weapon model knows (trishul, gada, chakra …) are never
alarmed and suppress a weapon box they overlap. Optional per-camera keys: "loiter_min" (default 10),
"jam_speed_kmh" (5), "jam_vehicles" (8).
"""
import glob
import json
import logging
import math
import os
import queue
import threading
import time
import urllib.request

import numpy as np
from shapely.geometry import Point, Polygon, mapping
from shapely.ops import unary_union

from ..config import BASE_DIR, DATA_DIR
from ..geo import from_gj, gj, sector, to_ll, to_xy
from . import calibration as calib

log = logging.getLogger("pdt.video")

VIDEO_DIR = os.environ.get("PDT_VIDEO_DIR", os.path.join(os.path.dirname(BASE_DIR), "video_feeds"))
MODEL_DIR = os.path.join(DATA_DIR, "models")
MODEL_PATH = os.path.join(MODEL_DIR, "yolox_s.onnx")
WEAPON_PATH = os.path.join(MODEL_DIR, "weapon.onnx")              # optional custom weapon detector (YOLOv8 ONNX export)
COCO_KEEP = {0: "person", 1: "2w", 2: "car", 3: "2w", 5: "bus", 7: "truck", 43: "knife", 24: "bag", 26: "bag", 28: "bag"}
MODEL_URL = os.environ.get("PDT_VA_MODEL_URL", "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
                                               "object_detection_yolox/object_detection_yolox_2022nov.onnx")
DETECTOR = os.environ.get("PDT_VA_DETECTOR", "auto")          # auto | yolox | hog
VIDEO_EXT = (".mp4", ".avi", ".mov", ".mkv", ".m4v", ".mpg", ".mpeg", ".webm")

feeds = {}            # feed id -> status shown in the portal
_frames = {}          # camera id -> latest annotated JPEG
_live = {}            # camera id -> (time, JPEG) of the latest plain frame, refreshed several times a second (live view)
_live_watch = {}      # camera id -> time someone last asked for the live view (frames are only encoded while watched)
LIVE_FPS = float(os.environ.get("PDT_LIVE_FPS", "6"))
_history = {}         # camera id -> deque of (time, plain JPEG): recent frames kept as evidence for Pro model alerts
HISTORY_S = float(os.environ.get("PDT_EVIDENCE_HISTORY_S", "300"))
_results = queue.Queue()
_threads = {}
_stop = threading.Event()
_lock = threading.Lock()
_model = {"state": "not loaded", "net": None}
CPU_WORKERS = max(1, int(os.environ.get("PDT_VA_WORKERS", str(max(1, (os.cpu_count() or 2) // 2)))))
_IST = __import__("datetime").timezone(__import__("datetime").timedelta(hours=5, minutes=30))
T0 = time.time()      # system start: every recording plays from here, each looping at its own length


def playhead(duration_s, now=None):
    """Position (s) and completed loops of a recording that started at system start (T0) and loops at its own length."""
    el = max(0.0, (now or time.time()) - T0)
    if not duration_s or duration_s <= 0:
        return el, 0
    return el % duration_s, int(el // duration_s)


def detector_label():
    """What the portal shows about the detector (no file names or error text – those go to the server log)."""
    if _model["state"] == "ready" and DETECTOR != "hog":
        return "High-accuracy person detector"
    if _model["state"] in ("downloading", "not loaded"):
        return "Preparing the person detector"
    return "Standard person detector"


def available():
    try:
        import cv2  # noqa: F401
        return True
    except Exception:
        return False


# ------------------------------------------------------------------------------------------ detector
# Extra models (downloaded once into data/models next to YOLOX; copy the files there on a blocked network):
#  weapon – YOLOv8s fine-tuned on ~31.6k images for Pistol / Rifle / Knife (WeaponShield-AI, MIT licence; test mAP50 0.83:
#           pistol 0.91, rifle 0.95, knife 0.64). Religious items are handled on top of it (see weapons()).
#  face   – OpenCV ResNet-10 SSD face detector (BSD, OpenCV samples).
#  gender – FairFace ResNet-34 (Kärkkäinen & Joo, WACV 2021; ONNX by yakhyo/fairface-onnx, MIT). Trained on FairFace,
#           108k faces balanced across 7 groups incl. Indian – gender and age band from the face crop. Race is not used.
_RAW = "https://raw.githubusercontent.com"
EXTRA = {
    "weapon": {"files": [("weapon.onnx", f"{_RAW}/Halok600/WeaponShield-AI/7a0b08ed8961a70fe8ceeeedb1b341584eff66f8/model/best.onnx", 20_000_000)],
               "names": ["Pistol", "Rifle", "Knife"], "label": "YOLOv8s weapon detector (pistol, rifle, knife)"},
    "face": {"files": [("face_deploy.prototxt", f"{_RAW}/opencv/opencv/4.x/samples/dnn/face_detector/deploy.prototxt", 10_000),
                       ("face_ssd.caffemodel", f"{_RAW}/opencv/opencv_3rdparty/b2bfc75f6aea5b1f834ff0f0b865a7c18ff1459f/res10_300x300_ssd_iter_140000.caffemodel", 5_000_000)],
             "label": "OpenCV ResNet-10 SSD face detector"},
    "gender": {"files": [("fairface.onnx", "https://github.com/yakhyo/fairface-onnx/releases/download/weights/fairface.onnx", 40_000_000)],
               "label": "FairFace ResNet-34 (gender, age band) on face crops"},
}
_extra = {k: {"state": "not loaded", "net": None} for k in EXTRA}


def _ensure_extras():
    """Download (once) and load the weapon, face and gender models. Each one is optional: missing → that cue is off."""
    import cv2
    for key, spec in EXTRA.items():
        st = _extra[key]
        try:
            for fn, url, min_size in spec["files"]:
                path = os.path.join(MODEL_DIR, fn)
                if os.path.exists(path):
                    continue
                if os.environ.get("PDT_VA_DOWNLOAD", "on") == "off":
                    raise FileNotFoundError(f"{fn} not in {MODEL_DIR} (download is off)")
                st["state"] = "downloading"
                os.makedirs(MODEL_DIR, exist_ok=True)
                urllib.request.urlretrieve(url, path + ".part")
                if os.path.getsize(path + ".part") < min_size:
                    raise ValueError(f"{fn}: download too small – blocked by a proxy?")
                os.replace(path + ".part", path)
            f = [os.path.join(MODEL_DIR, fn) for fn, _, _ in spec["files"]]
            if key == "gender":
                st["net"] = cv2.dnn.readNetFromONNX(f[0])
            elif key == "weapon":
                nf = os.path.join(MODEL_DIR, "weapon.names")
                if not os.path.exists(nf):
                    open(nf, "w", encoding="utf-8").write("\n".join(spec["names"]) + "\n")
                st["net"] = cv2.dnn.readNetFromONNX(f[0])
                st["names"] = [l.strip() for l in open(nf, encoding="utf-8") if l.strip()]
            elif key == "face":
                st["net"] = cv2.dnn.readNetFromCaffe(f[0], f[1])
            st["state"] = "ready"
            log.info("%s ready", spec["label"])
        except Exception as e:
            st["state"] = "missing" if isinstance(e, FileNotFoundError) else "failed"
            log.warning("%s not available: %s", spec["label"], e)


def models_status():
    """Which detection models are running in this deployment (no paths or error text)."""
    out = [{"id": "person", "label": "Person / vehicle / knife / bag detector (YOLOX-S, COCO)" if _model["state"] == "ready" else "Person detector (OpenCV HOG)",
            "state": "ready" if _model["state"] == "ready" or DETECTOR == "hog" or _model["net"] is None else _model["state"]}]
    out += [{"id": k, "label": EXTRA[k]["label"], "state": _extra[k]["state"]} for k in EXTRA]
    return out


def _ensure_model():
    """Download the YOLOX-S model once (≈ 36 MB) in the background; HOG is used until it is ready."""
    import cv2
    if DETECTOR == "hog":
        _model["state"] = "HOG (configured)"
        return
    if not os.path.exists(MODEL_PATH):
        if os.environ.get("PDT_VA_DOWNLOAD", "on") == "off":
            _model["state"] = "missing"
            log.warning("YOLOX model not found at %s (download is off) – using OpenCV HOG", MODEL_PATH)
            return
        _model["state"] = "downloading"
        try:
            os.makedirs(MODEL_DIR, exist_ok=True)
            tmp = MODEL_PATH + ".part"
            urllib.request.urlretrieve(MODEL_URL, tmp)
            if os.path.getsize(tmp) < 5_000_000:
                raise ValueError("download too small – blocked by a proxy?")
            os.replace(tmp, MODEL_PATH)
        except Exception as e:
            _model["state"] = "download failed"
            log.warning("YOLOX download failed (%s) – using OpenCV HOG. Copy the model to %s to enable YOLOX.", e, MODEL_PATH)
            return
    try:
        _model["net"] = cv2.dnn.readNet(MODEL_PATH)
        _model["state"] = "ready"
    except Exception as e:
        _model["state"] = "load failed"
        log.warning("YOLOX model could not be loaded from %s: %s", MODEL_PATH, e)


class Detector:
    def __init__(self):
        import cv2
        self.cv2 = cv2
        self.hog = None
        if hasattr(cv2, "HOGDescriptor"):
            self.hog = cv2.HOGDescriptor()
            self.hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

    @property
    def name(self):
        return "YOLOX-S (ONNX)" if _model["net"] is not None and DETECTOR != "hog" else "OpenCV HOG" if self.hog is not None else "none"

    def detect(self, img, conf=0.35):
        if _model["net"] is not None and DETECTOR != "hog":
            return self._yolox(img, conf)
        if self.hog is not None:
            h, w = img.shape[:2]
            s = min(1.0, 960 / max(w, 1))
            small = self.cv2.resize(img, (int(w * s), int(h * s))) if s < 1 else img
            rects, weights = self.hog.detectMultiScale(small, winStride=(8, 8), padding=(8, 8), scale=1.05)
            out = [(np.array(r, float) / s, float(wt)) for r, wt in zip(rects, np.ravel(weights)) if wt > 0.3]
            return [b for b, _ in out], [c for _, c in out]
        return [], []

    def _yolox(self, img, conf, size=640):
        cv2 = self.cv2
        h, w = img.shape[:2]
        r = min(size / h, size / w)
        pad = np.full((size, size, 3), 114, np.uint8)
        pad[:int(h * r), :int(w * r)] = cv2.resize(img, (int(w * r), int(h * r)))
        with _lock:                                    # one network shared by all feeds
            _model["net"].setInput(cv2.dnn.blobFromImage(pad))
            out = _model["net"].forward().reshape(-1, 85)
        grids, strides = [], []
        for s in (8, 16, 32):
            n = size // s
            yv, xv = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
            grids.append(np.stack([xv, yv], 2).reshape(-1, 2))
            strides.append(np.full((n * n, 1), s))
        g, st = np.concatenate(grids), np.concatenate(strides)
        xy = (out[:, :2] + g) * st
        wh = np.exp(out[:, 2:4]) * st
        cls = np.argmax(out[:, 5:], 1)
        score = out[:, 4] * out[:, 5:][np.arange(len(out)), cls]   # objectness × best class
        keepc = np.isin(cls, list(COCO_KEEP))
        m = (score > conf) & keepc
        boxes = np.c_[xy[m] - wh[m] / 2, wh[m]] / r
        sc, cl = score[m], cls[m]
        keep = cv2.dnn.NMSBoxesBatched(boxes.tolist(), sc.tolist(), cl.tolist(), conf, 0.45) if hasattr(cv2.dnn, "NMSBoxesBatched") \
            else cv2.dnn.NMSBoxes(boxes.tolist(), sc.tolist(), conf, 0.45)
        idx = np.array(keep).flatten() if len(keep) else []
        self.last_objects = [(boxes[i], float(sc[i]), COCO_KEEP[int(cl[i])]) for i in idx if int(cl[i]) != 0]
        return [boxes[i] for i in idx if int(cl[i]) == 0], [float(sc[i]) for i in idx if int(cl[i]) == 0]

    def objects(self):
        """Non-person objects from the last YOLOX frame: (box, score, class) with class car / 2w / bus / truck / knife / bag."""
        return list(getattr(self, "last_objects", []))

    def weapons(self, img, persons=(), conf=0.6):
        """Weapon model. Returns [(box, score, name, religious_overlaps)]. A religious item is never a weapon:
        a class the model has for one (trishul, gada …) is passed through as such, a weapon box overlapping one is
        suppressed by the caller, and a long upright pole – taller than the people around it, as a trishul, danda,
        dhwaja or chimta is carried – is relabelled "staff-like religious item" (the pistol / rifle / knife model has no
        trishul class and may read its prongs as a knife or its shaft as a rifle)."""
        net = _extra["weapon"]["net"] or _weapon_net()
        if net is None:
            return []
        names = _extra["weapon"].get("names") or _weapon["names"] or ["weapon"]
        from .va_analytics import is_religious
        cv2 = self.cv2
        h, w = img.shape[:2]
        r = min(640 / h, 640 / w)                                     # letterbox, as the YOLOv8 export expects
        pad = np.full((640, 640, 3), 114, np.uint8)
        pad[:int(h * r), :int(w * r)] = cv2.resize(img, (int(w * r), int(h * r)))
        blob = cv2.dnn.blobFromImage(pad, 1 / 255.0, (640, 640), swapRB=True)
        with _lock:
            net.setInput(blob)
            out = net.forward()[0]
        out = out.T if out.shape[0] == 4 + len(names) else out          # (N, 4 + classes)
        cls = np.argmax(out[:, 4:], 1)
        sc = out[:, 4:][np.arange(len(out)), cls]
        m = sc > conf
        b, sc, cls = out[m, :4], sc[m], cls[m]
        boxes = np.c_[(b[:, 0] - b[:, 2] / 2) / r, (b[:, 1] - b[:, 3] / 2) / r, b[:, 2] / r, b[:, 3] / r]
        keep = cv2.dnn.NMSBoxes(boxes.tolist(), sc.tolist(), conf, 0.45)
        idx = np.array(keep).flatten() if len(keep) else []
        ph = float(np.median([p[3] for p in persons])) if len(persons) else None
        found = []
        for i in idx:
            name = names[int(cls[i])] if int(cls[i]) < len(names) else "weapon"
            bx = boxes[i]
            if not is_religious(name) and ph and bx[3] > 2.5 * max(bx[2], 1) and bx[3] > 0.9 * ph:
                name = f"staff-like religious item (trishul / danda / dhwaja; model said {name})"
            found.append((bx, float(sc[i]), name))
        rel = [f for f in found if is_religious(f[2])]
        return [f + ([x[2] for x in rel if _iou(f[0], x[0]) > 0.2],) for f in found if not is_religious(f[2])] + \
               [f + ([],) for f in rel]

    def genders(self, img, boxes, max_people=12):
        """Gender per person box from the face (face SSD on the head region → gender CNN). None where no face is
        readable (back to the camera, too small, too far). Returns {box index: ("female"|"male", confidence, age band)}."""
        fnet, gnet = _extra["face"]["net"], _extra["gender"]["net"]
        if fnet is None or gnet is None:
            return {}
        cv2 = self.cv2
        H, W = img.shape[:2]
        out = {}
        order = sorted(range(len(boxes)), key=lambda i: -boxes[i][3])[:max_people]
        for i in order:
            x, y, w, h = (int(v) for v in boxes[i])
            if h < 70:                                                 # face under ~15 px: not readable
                continue
            x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + int(h * 0.4))
            head = img[y0:y1, x0:x1]
            if head.size == 0:
                continue
            with _lock:
                fnet.setInput(cv2.dnn.blobFromImage(head, 1.0, (300, 300), (104, 177, 123)))
                det = fnet.forward()[0, 0]
            det = det[det[:, 2] > 0.6]
            if not len(det):
                continue
            d = det[np.argmax(det[:, 2])]
            hh, ww = head.shape[:2]
            fx0, fy0, fx1, fy1 = (d[3:7] * [ww, hh, ww, hh]).astype(int)
            px, py = int(0.25 * (fx1 - fx0)), int(0.25 * (fy1 - fy0))
            face = head[max(0, fy0 - py):min(hh, fy1 + py), max(0, fx0 - px):min(ww, fx1 + px)]
            if face.size == 0 or min(face.shape[:2]) < 16:
                continue
            x = (cv2.cvtColor(cv2.resize(face, (224, 224)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0 - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
            with _lock:
                gnet.setInput(np.transpose(x, (2, 0, 1))[None].astype(np.float32))
                g_out, a_out = gnet.forward(["gender_output", "age_output"])
            pg = np.exp(g_out[0] - g_out[0].max())
            pg /= pg.sum()                                              # FairFace: 0 = male, 1 = female
            age = ["0-2", "3-9", "10-19", "20-29", "30-39", "40-49", "50-59", "60-69", "70+"][int(np.argmax(a_out[0]))]
            out[i] = ("male", float(pg[0]), age) if pg[0] >= pg[1] else ("female", float(pg[1]), age)
        return out


_weapon = {"net": None, "names": [], "tried": False}


def _weapon_net():
    if not _weapon["tried"]:
        _weapon["tried"] = True
        try:
            import cv2
            if os.path.exists(WEAPON_PATH):
                _weapon["net"] = cv2.dnn.readNetFromONNX(WEAPON_PATH)
                nf = os.path.splitext(WEAPON_PATH)[0] + ".names"
                _weapon["names"] = [l.strip() for l in open(nf, encoding="utf-8") if l.strip()] if os.path.exists(nf) else ["weapon"]
                log.info("weapon model loaded: %s classes", len(_weapon["names"]))
        except Exception as e:  # pragma: no cover
            log.warning("weapon model could not load: %s", e)
    return _weapon["net"]


def _iou(a, b):
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0, min(ax2, bx2) - max(a[0], b[0])), max(0, min(ay2, by2) - max(a[1], b[1]))
    inter = iw * ih
    return inter / max(a[2] * a[3] + b[2] * b[3] - inter, 1e-6)


class Tracks:
    """Greedy nearest-neighbour tracker on ground positions (metres) – enough for dwell, speed and grouping cues."""

    def __init__(self, gate_m):
        self.gate, self.next, self.t = gate_m, 1, {}

    def update(self, pts, now):
        free = dict(self.t)
        out = []
        for p in pts:
            best = min(((math.hypot(p[0] - v["p"][0], p[1] - v["p"][1]), k) for k, v in free.items()), default=(1e9, None))
            if best[1] is not None and best[0] <= self.gate:
                v = free.pop(best[1])
                dt = max(now - v["t"], 1e-3)
                v["v"] = 0.6 * v.get("v", 0) + 0.4 * best[0] / dt
                v["dir"] = math.atan2(p[1] - v["p"][1], p[0] - v["p"][0]) if best[0] > 0.3 else v.get("dir", 0)
                v.update(p=p, t=now)
                if math.hypot(p[0] - v["anchor"][0], p[1] - v["anchor"][1]) > 3.0:
                    v.update(anchor=p, since=now)
                out.append(best[1])
            else:
                k = self.next
                self.next += 1
                self.t[k] = {"p": p, "t": now, "first": now, "anchor": p, "since": now, "v": 0.0, "dir": 0.0}
                out.append(k)
        for k, v in list(self.t.items()):
            if now - v["t"] > 6:
                del self.t[k]
        return out


# ------------------------------------------------------------------------------------------ feed specs
def scan():
    """Video feeds in the folder: (spec, problem). A video without a camera file is listed so it can be set up."""
    os.makedirs(VIDEO_DIR, exist_ok=True)
    out = {}
    for jf in sorted(glob.glob(os.path.join(VIDEO_DIR, "*.json"))):
        fid = os.path.splitext(os.path.basename(jf))[0]
        try:
            spec = json.load(open(jf, encoding="utf-8"))
        except Exception as e:
            log.warning("camera file %s unreadable: %s", jf, e)
            out[fid] = ({"id": fid}, "The camera settings for this video could not be read – open Edit camera and save them again")
            continue
        spec["id"] = fid
        src = spec.get("video")
        if not src:
            src = next((os.path.basename(p) for p in glob.glob(os.path.join(VIDEO_DIR, fid + ".*")) if p.lower().endswith(VIDEO_EXT)), None)
        if not src:
            out[fid] = (spec, "The video for these camera settings is missing – add it with Edit camera")
            continue
        spec["source"] = src if "://" in src else os.path.join(VIDEO_DIR, src)
        if "://" not in src and not os.path.exists(spec["source"]):
            out[fid] = (spec, "The video for these camera settings is missing – add it with Edit camera")
            continue
        out[fid] = (spec, None)
    for vf in sorted(glob.glob(os.path.join(VIDEO_DIR, "*"))):
        fid, ext = os.path.splitext(os.path.basename(vf))
        if ext.lower() in VIDEO_EXT and fid not in out:
            out[fid] = ({"id": fid, "source": vf}, "Camera settings missing – click Edit camera to place the camera on the map")
    return out


def _video_size(src):
    import cv2
    cap = cv2.VideoCapture(src)
    w, h, fps = int(cap.get(3)), int(cap.get(4)), cap.get(5)
    n = int(cap.get(7) or 0)
    cap.release()
    return w, h, (fps if fps and fps > 0 and fps < 240 else 25.0), n


def register(world, spec):
    """Create or update the twin camera for a feed (pose → homography → monitored area). Runs on the engine thread."""
    w_px, h_px, fps, nframes = _video_size(spec["source"])
    if not w_px:
        raise ValueError("The video could not be opened – use an MP4 / AVI file or check the stream address")
    base = world.d["cameras"].get(spec.get("camera_id") or "") or {}
    cid = spec.get("camera_id") or base.get("id") or f"CAM-VID-{spec['id'][:20].upper()}"
    if spec.get("lon") is not None and spec.get("lat") is not None:
        x, y = to_xy(float(spec["lon"]), float(spec["lat"]))
    elif base:
        p = from_gj(base["geometry"])
        x, y = p.x, p.y
    else:
        raise ValueError("Camera position (lon / lat) missing")

    def val(key, alt, default):
        return float(spec[key]) if spec.get(key) is not None else float(base.get(alt, default))
    hfov = val("hfov_deg", "fov_deg", 70)
    cam = dict(base)
    cam.update({"id": cid, "name": spec.get("name") or base.get("name") or f"Video camera {spec['id']}",
                "height_m": val("height_m", "height_m", 8), "azimuth": val("azimuth_deg", "azimuth", 0) % 360,
                "tilt_deg": val("tilt_deg", "tilt_deg", 25), "fov_deg": hfov,
                "vfov_deg": round(math.degrees(2 * math.atan(math.tan(math.radians(hfov) / 2) * h_px / w_px)), 1),
                "resolution_px": w_px, "resolution_h_px": h_px,
                "counting_range_m": float(spec.get("counting_range_m") or base.get("counting_range_m") or 40),
                "range_m": max(float(spec.get("counting_range_m") or 40) + 20, float(base.get("range_m", 60))),
                "type": base.get("type", "fixed"), "status": "online", "planned": False, "presets": base.get("presets", []),
                "on_preset": True, "priority": base.get("priority", True), "live_source": "video", "video_feed": spec["id"],
                "source": "VIDEO", "video_system_id": base.get("video_system_id", f"VIDEO-{spec['id']}")})
    zid = world.zone_at(x, y)
    cam["zone_id"] = base.get("zone_id") or zid
    z = world.d["zones"].get(cam["zone_id"] or "")
    cam["aoi"] = base.get("aoi") or (z["aoi"] if z else "AOI-1")
    cam["geometry"] = gj(Point(x, y))
    cam["coverage"] = gj(sector(x, y, cam["azimuth"], cam["fov_deg"], cam["range_m"]))
    cam["survey"] = {"position_src": "video connector file", "height_src": "video connector file", "azimuth_src": "video connector file"}
    cam["_x"], cam["_y"] = x, y
    # P-09: surveyed control points when given, otherwise the pinhole model of the camera pose
    if len(spec.get("gcps") or []) >= calib.MIN_POINTS:
        gcps = [{"px": g["px"], "ground": g["ground"], "xy": list(to_xy(*g["ground"]))} for g in spec["gcps"]]
        method = f"Surveyed reference points ({len(gcps)})"
    else:
        gcps = _pose_points(cam)
        method = "From camera position and angles (approximate)"
    walk = unary_union([g for zz, g in world.zone_walk.items() if world.d["zones"][zz]["aoi"] == cam["aoi"]])
    cal = world.d["calibrations"].get(cid) or {"id": cid, "versions": [], "active_version": None}
    ver = calib.build_version(cam, gcps, walk, len(cal["versions"]) + 1, "video connector", status="Approved")
    if not ver.get("H_img2ground"):
        raise ValueError("The camera position does not see any ground – check height, direction and tilt")
    ver["status"], ver["approved_by"], ver["accepted"] = "Approved", "video connector", True
    mon = from_gj(ver["monitored"]) if ver.get("monitored") else Polygon()
    in_walk = not mon.is_empty
    view = mon if in_walk else from_gj(ver["roi_ground"])
    if not in_walk and not view.is_empty:
        mon = view           # e.g. a city junction outside the twin zones: density = people ÷ the ground the camera sees
    cal["versions"] = [v for v in cal["versions"] if v.get("created_by") != "video connector"] + [ver]
    cal["active_version"] = ver["version"]
    cam.pop("_x", None)
    cam.pop("_y", None)
    cam["calib_status"] = "Calibrated"
    cam["monitored"] = gj(mon) if not mon.is_empty else None
    cam["monitored_area_m2"] = round(mon.area, 1)
    cam["zones_seen"] = [zz for zz, g in world.zone_walk.items() if not mon.is_empty and mon.intersection(g).area > 20]
    cam["homography_ref"] = f"calibration/{cid}/v{ver['version']}"
    world.d["cameras"][cid] = cam
    world.d["calibrations"][cid] = cal
    world.save("cameras", cam)
    world.save("calibrations", cal)
    world.cam_xy[cid] = Point(x, y)
    world.cam_cov[cid] = from_gj(cam["coverage"])
    world.cam_state.setdefault(cid, {"count": 0, "density": 0.0, "dir": 0.0, "spread": 0.2, "last": None, "msgs": 0})
    world.refresh_camera(cid)
    world.feeds.setdefault("VA-VIDEO", {"id": "VA-VIDEO", "name": "Live video analytics (real video)", "source": "Video connector",
                                        "transport": "Folder / RTSP", "expected_s": 30, "lineage": ["Heatmap", "Zone density", "Alert engine"],
                                        "last_tsec": None, "msgs": 0, "errors": 0, "status": "OK", "outage": False, "delay_s": 0,
                                        "history": [], "sim": False, "last_error": None})
    return {"camera_id": cid, "H": np.asarray(ver["H_img2ground"]), "view": view, "size": (w_px, h_px), "fps": fps, "frames": nframes,
            "calibration": method, "rmse_m": ver.get("rmse_m"), "monitored_m2": round(mon.area, 1), "in_walkable": in_walk}


def _pose_points(cam):
    """Exact pixel ↔ ground pairs from the pinhole model of the camera pose (no measurement noise)."""
    W, H = calib.image_size(cam)
    ox, oy = cam["_x"], cam["_y"]
    out = []
    for frac_d in (0.25, 0.5, 0.8):
        for frac_a in (-0.35, 0, 0.35):
            d_near, d_far = calib.near_far(cam)
            d = d_near + 1 + frac_d * (min(cam["counting_range_m"], d_far) - d_near - 1)
            a = math.radians(cam["azimuth"] + frac_a * cam["fov_deg"])
            gx, gy = ox + d * math.sin(a), oy + d * math.cos(a)
            p = calib.project(cam, gx, gy)
            if p and 0 <= p[0] <= W and 0 <= p[1] <= H:
                out.append({"px": [p[0], p[1]], "xy": [gx, gy], "ground": list(to_ll(gx, gy))})
    return out


# ------------------------------------------------------------------------------------------ workers
def _worker(fid, spec, reg):
    import cv2
    det = Detector()
    st = feeds[fid]
    src = spec["source"]
    interval = float(spec.get("interval_s") or reg.get("auto_interval") or 2)
    conf = float(spec.get("min_confidence", 0.35))
    is_file = "://" not in src
    cap = cv2.VideoCapture(src)
    H = reg["H"]
    view = reg["view"]
    last = time.time()
    ana = {"people": Tracks(3.0), "veh": Tracks(25.0), "bags": Tracks(1.0), "veh_seen": {}, "cool": {}, "flag": set(), "jam_since": None,
           "last_count": time.time(), "streak": {}}
    fps = float(reg.get("fps") or 25.0)
    nfr = int(st.get("video_frames") or 0)
    dur = nfr / fps if is_file and nfr > 0 else None
    if dur:
        st["duration_s"] = round(dur, 1)
    while not _stop.is_set() and _threads.get(fid, {}).get("run"):
        t0 = time.time()
        if dur:                                  # recording: the frame that is "on air" now, counted from system start
            pos, loops = playhead(dur, t0)
            target = min(int(pos * fps), nfr - 1)
            cur = int(cap.get(cv2.CAP_PROP_POS_FRAMES) or 0)
            if target < cur or target - cur > max(150, 3 * fps * interval):
                cap.set(cv2.CAP_PROP_POS_FRAMES, target)     # wrapped round (new loop) or far behind → seek
            else:
                for _ in range(target - cur):
                    cap.grab()
            st.update(loops=loops, position_s=round(pos, 1))
        ok, frame = cap.read()
        if not ok:
            if is_file:
                cap.release()
                cap = cv2.VideoCapture(src)
                st["loops"] = st.get("loops", 0) + 1
                continue
            st["status"], st["error"] = "reconnecting", "The camera stream is not reachable – retrying"
            time.sleep(3)
            cap.release()
            cap = cv2.VideoCapture(src)
            continue
        try:
            boxes, scores = det.detect(frame, conf)
        except Exception as e:  # pragma: no cover
            log.warning("detector error on %s: %s", fid, e)
            st["status"], st["error"] = "error", "Detection paused on this frame – retrying"
            time.sleep(interval)
            continue
        feet = np.array([[b[0] + b[2] / 2, b[1] + b[3]] for b in boxes]) if boxes else np.zeros((0, 2))
        ground = calib.apply(H, feet) if len(feet) else np.zeros((0, 2))
        inside = [bool(view.contains(Point(gx, gy))) for gx, gy in ground] if len(ground) else []
        pts = [list(to_ll(gx, gy)) for (gx, gy), ok_ in zip(ground, inside) if ok_]
        pts = [[round(p[0], 7), round(p[1], 7)] for p in pts]
        # annotated frame for the portal: green = counted (inside the monitored area), grey = outside
        vis = frame.copy()
        for b, ok_, s in zip(boxes, inside, scores):
            x, y, w_, h_ = (int(v) for v in b)
            col = (60, 200, 60) if ok_ else (150, 150, 150)
            cv2.rectangle(vis, (x, y), (x + w_, y + h_), col, 2)
            cv2.circle(vis, (int(x + w_ / 2), y + h_), 3, col, -1)
        cv2.rectangle(vis, (0, 0), (vis.shape[1], 26), (20, 30, 50), -1)
        cv2.putText(vis, f"{reg['camera_id']}   people counted {len(pts)}   (detected {len(boxes)})", (8, 18),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        okj, jpg = cv2.imencode(".jpg", vis, [cv2.IMWRITE_JPEG_QUALITY, 72])
        if okj:
            _frames[reg["camera_id"]] = jpg.tobytes()
        _keep_history(reg["camera_id"], frame, interval)
        try:
            _analyse(det, frame, reg, spec, ana, boxes, scores, ground, inside, time.time())
        except Exception as e:  # pragma: no cover – the crowd count must keep flowing
            log.warning("video analytics error on %s: %s", fid, e)
        _results.put({"camera_id": reg["camera_id"], "event_type": "crowd", "count": len(pts), "ground_points": pts,
                      "confidence": round(float(np.mean([s for s, ok_ in zip(scores, inside) if ok_])), 2) if pts else None,
                      "source": "VIDEO", "detected": len(boxes)})
        st.update({"status": "running", "error": None, "frames": st.get("frames", 0) + 1, "count": len(pts),
                   "detected": len(boxes), "proc_ms": int((time.time() - t0) * 1000), "updated": time.time(), "model": detector_label()})
        # until the next analysis: keep reading the stream (a live camera then never lags behind its buffer) and,
        # while someone watches the live view, hand out a plain frame several times a second
        end = t0 + interval
        while not _stop.is_set() and time.time() < end:
            watched = time.time() - _live_watch.get(reg["camera_id"], 0) < 10
            if dur:                              # recording: follow the play head
                pos, _ = playhead(dur)
                target = min(int(pos * fps), nfr - 1)
                cur = int(cap.get(cv2.CAP_PROP_POS_FRAMES) or 0)
                if target < cur or target - cur > 4 * fps:
                    break                        # wrapped round / far behind: the analysis step seeks
                got = False
                for _ in range(target - cur):
                    got = cap.grab() or got
            elif is_file:                        # length unknown: real time by the clock
                got = False
                for _ in range(max(0, int(round((time.time() - last) * fps)))):
                    got = cap.grab() or got
                last = time.time()
            else:
                got = cap.grab()                 # live stream: blocks until the camera sends the next frame
                if not got:
                    break
            if watched and got and time.time() - _live.get(reg["camera_id"], (0,))[0] >= 1 / LIVE_FPS:
                okr, fr = cap.retrieve()
                if okr:
                    _live_frame(reg["camera_id"], fr, st)
            if is_file or not got:
                _stop.wait(1 / max(LIVE_FPS * 2, 1))
        last = time.time()
    cap.release()


def _emit(reg, ana, etype, label, conf, xy, box=None, cool_s=300, key=None, **extra):
    k = (etype, key or label)
    now = time.time()
    if now - ana["cool"].get(k, -1e9) < cool_s:
        return
    ana["cool"][k] = now
    ev = {"camera_id": reg["camera_id"], "event_type": etype, "label": label, "confidence": round(float(conf), 2), "source": "VIDEO"}
    if xy is not None:
        ev["ground_xy"] = [round(v, 7) for v in to_ll(*xy)]
    if box is not None:
        ev["bbox"] = [int(v) for v in box]
    ev.update(extra)
    _results.put(ev)


def _analyse(det, img, reg, spec, ana, boxes, scores, ground, inside, now):
    """Vehicles, traffic jam, loitering, encirclement / chasing, weapons and left bags from one analysed frame."""
    view, H = reg["view"], reg["H"]
    loiter_s = float(spec.get("loiter_min", 10)) * 60
    # ---- people: loitering, gender, women-in-distress cues
    pidx = [i for i, ok in enumerate(inside) if ok]
    ppl = [(float(ground[i][0]), float(ground[i][1])) for i in pidx]
    ids = ana["people"].update(ppl, now)
    T = ana["people"].t
    # gender from the face (every 2nd frame, votes per track: one frame can be wrong)
    ana["n"] = ana.get("n", 0) + 1
    if ana["n"] % 2 == 0 and len(ids) <= 40:
        try:
            gs = det.genders(img, [boxes[i] for i in pidx])
        except Exception as e:  # pragma: no cover
            gs = {}
            log.debug("gender model error: %s", e)
        for j, (g, c, _age) in gs.items():
            if c >= 0.7:
                v = T[ids[j]]
                v.setdefault("gv", {"female": 0, "male": 0})[g] += 1

    def gender(k):
        gv = T[k].get("gv")
        if not gv or gv["female"] + gv["male"] < 2:
            return None
        return "female" if gv["female"] > 1.5 * gv["male"] else "male" if gv["male"] > 1.5 * gv["female"] else None

    def dist(a, b):
        return math.hypot(T[a]["p"][0] - T[b]["p"][0], T[a]["p"][1] - T[b]["p"][1])

    for k in ids:
        v = T[k]
        if now - v["since"] >= loiter_s and k not in ana["flag"]:
            ana["flag"].add(k)
            _emit(reg, ana, "loitering", f"person in one place for {max(1, round((now - v['since']) / 60))} min", 0.8, v["p"], cool_s=60, key=k)
    G = {k: gender(k) for k in ids}
    night = not (5 <= __import__("datetime").datetime.now(_IST).hour < 21)
    # lone woman at night: nobody else within 8 m for a minute
    for k in ids:
        if G[k] == "female" and night:
            alone = all(dist(k, j) > 8 for j in ids if j != k)
            T[k]["alone_since"] = (T[k].get("alone_since") or now) if alone else None
            if T[k].get("alone_since") and now - T[k]["alone_since"] >= 60:
                _emit(reg, ana, "women_safety", "lone woman at night", 0.7, T[k]["p"], key=f"lone{k}")
    if 5 <= len(ids) <= 25:                                       # encirclement only where the scene is not a dense crowd
        for k in ids:
            v = T[k]
            near = [j for j in ids if j != k and dist(k, j) < 2.0]
            st = ana["streak"]
            st[k] = st.get(k, 0) + 1 if len(near) >= 4 else 0
            if st[k] >= 10 and G[k] != "male":
                men = sum(1 for j in near if G[j] == "male")
                if G[k] == "female":
                    _emit(reg, ana, "women_safety", f"woman encircled by a group ({men} men identified)", 0.78 if men >= 2 else 0.65, v["p"], key="encircle")
                else:
                    _emit(reg, ana, "women_safety", "person encircled by a group (gender not readable – check)", 0.55, v["p"], key="encircle")
    for k in ids:
        for j in ids:
            if j == k:
                continue
            a, b = T[k], T[j]
            same_dir = abs(math.atan2(math.sin(a["dir"] - b["dir"]), math.cos(a["dir"] - b["dir"]))) < 0.5
            # j behind k: the vector k→j points against k's direction of travel
            behind = math.cos(math.atan2(b["p"][1] - a["p"][1], b["p"][0] - a["p"][0]) - a["dir"]) < -0.5
            if j > k and a["v"] > 3 and b["v"] > 3 and dist(k, j) < 4 and same_dir:
                lead = k if behind else j
                label = "woman being chased" if G[lead] == "female" and G[j if lead == k else k] != "female" else "person being chased (check)"
                _emit(reg, ana, "women_safety", label, 0.7 if label.startswith("woman") else 0.55, T[lead]["p"], key="chase")
            # followed: a man keeps 1–4 m behind a moving woman for 3 min
            fk = ("follow", k, j)
            if G[k] == "female" and G[j] == "male" and a["v"] > 0.5 and 1 < dist(k, j) < 4 and same_dir and behind:
                ana["streak"].setdefault(fk, now)
                if now - ana["streak"][fk] >= 180:
                    _emit(reg, ana, "women_safety", "woman followed for 3 min", 0.7, a["p"], key=f"follow{k}")
            else:
                ana["streak"].pop(fk, None)
    # ---- vehicles: count per minute, speed, jam
    objs = det.objects()
    vb = [(o, calib.apply(H, np.array([[o[0][0] + o[0][2] / 2, o[0][1] + o[0][3]]]))[0]) for o in objs if o[2] in ("car", "2w", "bus", "truck")]
    vb = [(o, g) for o, g in vb if view.buffer(15).contains(Point(g[0], g[1]))]
    vids = ana["veh"].update([(float(g[0]), float(g[1])) for _, g in vb], now)
    for k, (o, _) in zip(vids, vb):
        ana["veh_seen"].setdefault(k, (now, o[2]))
    speeds = [ana["veh"].t[k]["v"] * 3.6 for k in vids if now - ana["veh"].t[k]["first"] > 2]
    med = float(np.median(speeds)) if speeds else None
    jam_v, jam_s = int(spec.get("jam_vehicles", 8)), float(spec.get("jam_speed_kmh", 5))
    if len(vids) >= jam_v and med is not None and med < jam_s:
        ana["jam_since"] = ana["jam_since"] or now
        if now - ana["jam_since"] >= 60:
            c = np.mean([g for _, g in vb], 0)
            _emit(reg, ana, "traffic_jam", f"{len(vids)} vehicles in view at {med:.0f} km/h", 0.8, (c[0], c[1]), count=len(vids), speed_kmh=round(med, 1))
    else:
        ana["jam_since"] = None
    if now - ana["last_count"] >= 60:
        recent = [c for t0, c in ana["veh_seen"].values() if t0 >= ana["last_count"]]
        by = {c: recent.count(c) for c in ("car", "2w", "bus", "truck")}
        per_min = sum(by.values()) * 60 / (now - ana["last_count"])
        _results.put({"camera_id": reg["camera_id"], "event_type": "vehicle_count", "count": int(round(per_min)), "by_class": by,
                      "speed_kmh": round(med, 1) if med is not None else None, "in_view": len(vids), "source": "VIDEO"})
        ana["last_count"] = now
        ana["veh_seen"] = {k: v for k, v in ana["veh_seen"].items() if k in ana["veh"].t}
    # ---- weapons: COCO knife, or the custom weapon model; two frames in a row before an event
    found = [(o[0], o[1], "knife", []) for o in objs if o[2] == "knife" and o[1] >= 0.5]
    try:
        found += det.weapons(img, [boxes[i] for i in pidx])
    except Exception as e:  # pragma: no cover
        log.debug("weapon model error: %s", e)
    seen = set()
    for box, sc, name, overl in found:
        key = "w:" + name
        seen.add(key)
        ana["streak"][key] = ana["streak"].get(key, 0) + 1
        if ana["streak"][key] >= 2:
            g = calib.apply(H, np.array([[box[0] + box[2] / 2, box[1] + box[3]]]))[0]
            _emit(reg, ana, "weapon", name, sc, (g[0], g[1]), box, cool_s=120, also_seen=overl)
    for k in [k for k in ana["streak"] if isinstance(k, str) and k.startswith("w:") and k not in seen]:
        ana["streak"][k] = 0
    # ---- bags left alone for 2 min with nobody within 3 m
    bags = [o for o in objs if o[2] == "bag"]
    bg = [calib.apply(H, np.array([[o[0][0] + o[0][2] / 2, o[0][1] + o[0][3]]]))[0] for o in bags]
    bids = ana["bags"].update([(float(g[0]), float(g[1])) for g in bg], now)
    for k in bids:
        b = ana["bags"].t[k]
        alone = all(math.hypot(p[0] - b["p"][0], p[1] - b["p"][1]) > 3 for p in ppl)
        b["alone_since"] = (b.get("alone_since") or now) if alone else None
        if b.get("alone_since") and now - b["alone_since"] >= 120:
            _emit(reg, ana, "abandoned_object", "bag left alone for 2 min", 0.7, b["p"], key=k)


def start(world):
    """Register every complete feed in the folder and start its worker. Safe to call again (reload)."""
    if not available():
        feeds.clear()
        log.warning("OpenCV is not installed (pip install opencv-python-headless) – video analytics is off")
        feeds["_"] = {"id": "_", "status": "unavailable", "error": "Video analytics is not available on this server yet"}
        return feeds
    stop()
    _stop.clear()
    feeds.clear()
    for c in world.d["cameras"].values():          # cameras of removed feeds stop counting (stale) until re-added
        if c.get("live_source") == "video":
            c["status"] = "offline"
    if _model["state"] in ("not loaded", "download failed", "load failed"):
        threading.Thread(target=_ensure_model, daemon=True).start()
    if any(v["state"] in ("not loaded", "failed") for v in _extra.values()):
        for v in _extra.values():
            if v["state"] in ("not loaded", "failed"):
                v["state"] = "loading"
        threading.Thread(target=_ensure_extras, daemon=True).start()
    found = scan()
    n_ok = sum(1 for _, (sp, pr) in found.items() if not pr)
    # one CPU analyses ~4–5 frames / s: with many recordings each is analysed less often, so all keep looping and updating
    per_frame = 0.25 + (0.3 if os.path.exists(os.path.join(MODEL_DIR, "weapon.onnx")) else 0) + \
        (0.15 if os.path.exists(os.path.join(MODEL_DIR, "fairface.onnx")) else 0)      # CPU seconds per analysed frame
    auto_iv = round(max(2.0, min(30.0, per_frame * n_ok / max(1, CPU_WORKERS))), 1)
    for fid, (spec, problem) in found.items():
        st = {"id": fid, "source": os.path.basename(spec.get("source", "")) if "://" not in spec.get("source", "") else spec.get("source"),
              "spec": {k: v for k, v in spec.items() if k not in ("source", "gcps")}, "status": "setup needed" if problem else "starting",
              "error": problem, "frames": 0, "count": None}
        feeds[fid] = st
        if problem:
            continue
        try:
            reg = register(world, spec)
        except Exception as e:
            log.warning("video feed %s could not start: %s", fid, e)
            st["status"], st["error"] = "error", (str(e) if isinstance(e, ValueError) else "The video could not be started – check the file and the camera settings")
            continue
        reg["auto_interval"] = auto_iv
        st.update({k: reg[k] for k in ("camera_id", "fps", "calibration", "rmse_m", "monitored_m2", "in_walkable")})
        st["interval_s"] = float(spec.get("interval_s") or auto_iv)
        st["video_frames"] = reg.pop("frames")
        st["size"] = list(reg["size"])
        if not reg["in_walkable"]:
            st["warning"] = "The counting area lies outside the twin's ghat zones, so this camera's count gives the density at the camera only and does not drive a zone. Use Edit camera (position, direction, view angle) to put the counting area on the ghat steps or the walkway it films; once it overlaps a zone, its live count sets that zone's density."
        _threads[fid] = {"run": True}
        t = threading.Thread(target=_worker, args=(fid, spec, reg), daemon=True, name=f"video-{fid}")
        _threads[fid]["thread"] = t
        t.start()
    return feeds


def stop():
    _stop.set()
    for v in _threads.values():
        v["run"] = False
    for v in list(_threads.values()):
        if v.get("thread"):
            v["thread"].join(timeout=5)
    _threads.clear()


def drain(world):
    """Engine thread: hand the newest result per camera to the P-03 pipeline (same path as the VA webhook)."""
    from ..engine import pipeline, simulator
    from . import va_analytics as vaa
    latest, events = {}, []
    while True:
        try:
            r = _results.get_nowait()
        except queue.Empty:
            break
        if r.get("event_type", "crowd") == "crowd":
            latest[r["camera_id"]] = r
        else:
            events.append(r)
    for ev in events:                                   # vehicles, jam, loitering, women safety, weapon, bags
        if ev["camera_id"] in world.d["cameras"]:
            try:
                vaa.ingest(world, dict(ev, time=world.iso()))
            except Exception as e:  # pragma: no cover
                log.warning("video event not ingested: %s", e)
    for cid, r in latest.items():
        if cid not in world.d["cameras"]:
            continue
        world.d["cameras"][cid]["status"] = "online"
        msg = dict(r, time=world.iso())
        has_feed = "VA-VIDEO" in world.feeds        # missing right after a twin reload, until the feeds are registered again
        try:
            pipeline.ingest_crowd(world, msg)
            if has_feed:
                simulator.feed_msg(world, "VA-VIDEO", f"{cid}: {r['count']} people")
        except Exception as e:  # pragma: no cover
            if has_feed:
                simulator.feed_error(world, "VA-VIDEO", str(e))


def frame(cid):
    return _frames.get(cid)


def _keep_history(cid, fr, interval):
    """Keep the plain (un-annotated) frame of every analysis for a few minutes, so an alert from another system can be
    shown on the frame of its own moment."""
    import collections
    import cv2
    h, w = fr.shape[:2]
    if w > 960:
        fr = cv2.resize(fr, (960, int(h * 960 / w)))
    okj, jpg = cv2.imencode(".jpg", fr, [cv2.IMWRITE_JPEG_QUALITY, 70])
    if not okj:
        return
    n = max(10, min(300, int(HISTORY_S / max(0.5, float(interval or 2))) + 1))
    dq = _history.get(cid)
    if dq is None or dq.maxlen != n:
        dq = _history[cid] = collections.deque(dq or (), maxlen=n)
    dq.append((time.time(), jpg.tobytes()))


def frame_near(cid, t, tol_s=20.0):
    """(time, JPEG) of the kept frame closest to epoch time t, or None when none is within tol_s seconds."""
    dq = _history.get(cid)
    if not dq:
        return None
    best = min(dq, key=lambda x: abs(x[0] - t))
    return best if abs(best[0] - t) <= tol_s else None


def latest_plain(cid):
    dq = _history.get(cid)
    return dq[-1] if dq else None


def _octets(s):
    import re
    m = re.search(r"((?:\d{1,3}|\*)\.(?:\d{1,3}|\*)\.(?:\d{1,3}|\*)\.(?:\d{1,3}|\*))(?::(\d+))?", str(s or ""))
    return (m.group(1).split("."), m.group(2)) if m else (None, None)


def match_feed(mf_camera_id=None, cam_name=None, cam_uri=None, twin_camera_id=None):
    """Local video feed showing the same camera as a Pro model alert: (camera id, feed name, how) or None.
    Order: the twin camera the alert is linked to → a feed marked with this Pro model camera id → same stream host
    (the Pro model masks part of it) and the same camera number in the name / the same port."""
    import re
    import urllib.parse
    rows = []
    for fid, (spec, problem) in scan().items():
        if problem or not spec.get("camera_id"):
            continue
        rows.append((fid, spec))
    for fid, spec in rows:
        if twin_camera_id and spec["camera_id"] == twin_camera_id:
            return spec["camera_id"], spec.get("name") or fid, "linked camera"
    for fid, spec in rows:
        if mf_camera_id and str(spec.get("mf_camera_id") or "") == str(mf_camera_id):
            return spec["camera_id"], spec.get("name") or fid, "Pro model camera id in the feed settings"
    oct_, port = _octets(cam_uri)
    num = re.search(r"(\d+)\D*$", str(cam_name or ""))
    num = num.group(1) if num else None
    cands = []
    for fid, spec in rows:
        src = spec.get("source") or ""
        if "://" not in src:
            continue
        u = urllib.parse.urlparse(src)
        host = (u.hostname or "").split(".")
        if not oct_ or len(host) != 4 or any(a != "*" and a != b for a, b in zip(oct_, host)):
            continue
        if port and u.port and str(u.port) == port:
            return spec["camera_id"], spec.get("name") or fid, "same stream address"
        m = re.search(r"cam(?:era)?\s*[-_ ]?(\d+)", f"{spec.get('name') or ''} {fid}", re.I)
        if num and m and m.group(1) == num:
            cands.append((spec["camera_id"], spec.get("name") or fid, "same stream host and camera number"))
    return cands[0] if len(cands) == 1 else None


def _live_frame(cid, fr, st):
    import cv2
    h, w = fr.shape[:2]
    if w > 1280:                                       # keep the stream light for the browser
        fr = cv2.resize(fr, (1280, int(h * 1280 / w)))
    cv2.rectangle(fr, (0, 0), (fr.shape[1], 26), (20, 30, 50), -1)
    cv2.putText(fr, f"LIVE  {cid}   people counted {st.get('count', 0)}", (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                (255, 255, 255), 1, cv2.LINE_AA)
    okj, jpg = cv2.imencode(".jpg", fr, [cv2.IMWRITE_JPEG_QUALITY, 70])
    if okj:
        _live[cid] = (time.time(), jpg.tobytes())


def live(cid):
    """Latest live frame (time, JPEG); asking for it keeps the live view switched on for this camera."""
    _live_watch[cid] = time.time()
    return _live.get(cid) or (0, _frames.get(cid))


def save_feed(fid, spec):
    """Write / update a feed's camera file from the portal form."""
    os.makedirs(VIDEO_DIR, exist_ok=True)
    keep = {k: spec[k] for k in ("camera_id", "name", "video", "lon", "lat", "height_m", "azimuth_deg", "tilt_deg", "hfov_deg",
                                 "counting_range_m", "interval_s", "min_confidence", "gcps", "mf_camera_id") if spec.get(k) not in (None, "")}
    with open(os.path.join(VIDEO_DIR, f"{fid}.json"), "w", encoding="utf-8") as f:
        json.dump(keep, f, indent=2)
    return keep


def view_geojson(world, cid):
    c = world.d["cameras"].get(cid)
    return c.get("monitored") if c else None


# ------------------------------------------------------------------------------------------------ other cameras' streams
# Live view of a camera that is not a local feed (e.g. a camera registered on the Pro model): a light reader that only
# runs while someone watches. When the address is the same stream a local feed already reads, that feed's frames are used.
_ext = {}             # key -> {"url", "frame": (time, JPEG), "watch": time, "status", "error"}


def _same_stream(a, b):
    import urllib.parse
    pa, pb = urllib.parse.urlparse(a or ""), urllib.parse.urlparse(b or "")
    return bool(pa.hostname) and pa.hostname == pb.hostname and (pa.port or 554) == (pb.port or 554) and (pa.path or "/") == (pb.path or "/")


def local_for_url(url):
    """Camera id of the local feed that reads the same stream, if any."""
    for fid, (spec, problem) in scan().items():
        if not problem and spec.get("camera_id") and "://" in (spec.get("source") or "") and _same_stream(spec["source"], url):
            return spec["camera_id"]
    return None


def _ext_reader(key):
    import cv2
    e = _ext[key]
    cap = None
    try:
        while time.time() - e["watch"] < 20 and not _stop.is_set():
            if cap is None:
                cap = cv2.VideoCapture(e["url"])
                if not cap.isOpened():
                    e.update(status="unreachable", error="The camera stream could not be opened from this server – check the address, "
                                                        "user name and password the Pro model has for this camera")
                    cap.release(); cap = None
                    time.sleep(5)
                    continue
                e.update(status="live", error=None)
            ok, fr = cap.read()
            if not ok:
                e.update(status="reconnecting", error="The camera stream stopped – reconnecting")
                cap.release(); cap = None
                time.sleep(2)
                continue
            if time.time() - (e.get("frame") or (0,))[0] >= 1 / max(LIVE_FPS, 1):
                h, w = fr.shape[:2]
                if w > 1280:
                    fr = cv2.resize(fr, (1280, int(h * 1280 / w)))
                okj, jpg = cv2.imencode(".jpg", fr, [cv2.IMWRITE_JPEG_QUALITY, 70])
                if okj:
                    e["frame"] = (time.time(), jpg.tobytes())
    finally:
        if cap is not None:
            cap.release()
        e["running"] = False
        if e.get("status") == "live":
            e["status"] = "idle"


def ext_live(key, url):
    """Latest (time, JPEG) of another camera's stream; asking keeps it running. Returns (0, None) until a frame arrives."""
    cid = local_for_url(url)
    if cid:
        return live(cid)
    e = _ext.setdefault(key, {"url": url, "frame": None, "watch": 0, "status": "starting", "error": None, "running": False})
    e["url"], e["watch"] = url, time.time()
    if not e["running"]:
        e["running"] = True
        threading.Thread(target=_ext_reader, args=(key,), daemon=True, name=f"ext-{key}").start()
    return e["frame"] or (0, None)


def ext_status(key, url):
    cid = local_for_url(url)
    if cid:
        return {"status": "live", "shared_with": cid, "error": None}
    e = _ext.get(key) or {}
    return {"status": e.get("status") or "not started", "shared_with": None, "error": e.get("error")}
