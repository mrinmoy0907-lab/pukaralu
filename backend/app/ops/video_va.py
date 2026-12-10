"""Video analytics on uploaded footage: person detection and counting (C2 / I1 with your own video).

An uploaded clip is analysed once in a background thread:

* frames are sampled at ``sample_fps`` (default 2 per second);
* every sampled frame goes through a YOLOX person detector (ONNX, run with onnxruntime on the CPU).
  Large frames are also cut into 2 x 2 overlapping tiles so that small, distant people are found; the
  detections of the full frame and the tiles are merged with non-maximum suppression;
* the result is a person-count time series plus annotated JPEG frames (boxes and count) for the video wall.

Model: YOLOX-S (Megvii, Apache-2.0), COCO-trained; class 0 = person. Downloaded once to ``var/models``.

Limits (shown in the UI): a box detector counts people it can see. In dense crowds (above about
2 persons/m2) people hide each other and the count is LOW; dense crowds need a crowd-counting
(density-map) model trained on such footage. Density = count / ground area seen by the camera, so it is
only as good as that area (from the camera's position, height, tilt and field of view, or entered by hand).
"""
from __future__ import annotations

import json
import shutil
import threading
import time
import urllib.request
import uuid
from pathlib import Path

import numpy as np

from ..config import REPO_ROOT, get_settings

MODELS = {
    "yolox_s": "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx",
    "yolox_nano": "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.onnx",
    "yolox_m": "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_m.onnx",
}
MODEL_LICENCE = "YOLOX (Megvii), Apache-2.0, COCO-trained"
VIDEO_EXT = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpg", ".mpeg"}
MAX_BYTES = 1024 * 1024 * 1024  # 1 GB
MAX_ANALYSE_S = 20 * 60  # analyse at most the first 20 minutes
SCORE_THR = 0.35
NMS_IOU = 0.5
DENSE_WARN_BOXES = 150  # many boxes in one frame: occlusion likely, count is a lower bound

_lock = threading.Lock()
_sessions: dict[str, object] = {}
_queue_lock = threading.Semaphore(1)  # one analysis at a time (CPU bound)


class VideoError(ValueError):
    pass


def _deps():
    try:
        import cv2  # noqa: F401
        import onnxruntime  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on the installation
        raise VideoError("video analytics needs opencv-python-headless and onnxruntime: pip install -r backend/requirements.txt") from exc


def videos_root(site_id: int) -> Path:
    p = get_settings().upload_dir / "videos" / str(site_id)
    p.mkdir(parents=True, exist_ok=True)
    return p


def model_path(name: str | None = None) -> Path:
    name = name or "yolox_s"
    return REPO_ROOT / "var" / "models" / f"{name}.onnx"


def ensure_model(name: str | None = None) -> Path:
    """Model file, downloaded on first use (about 36 MB for yolox_s)."""
    name = name or "yolox_s"
    if name not in MODELS:
        raise VideoError(f"unknown model '{name}' (use one of {', '.join(MODELS)})")
    p = model_path(name)
    if p.exists() and p.stat().st_size > 1_000_000:
        return p
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".part")
    try:
        with urllib.request.urlopen(MODELS[name], timeout=120) as r, tmp.open("wb") as f:
            shutil.copyfileobj(r, f)
    except OSError as exc:
        raise VideoError(f"could not download the {name} model from GitHub ({exc}). Copy {name}.onnx into {p.parent} by hand.") from exc
    tmp.replace(p)
    return p


def _session(name: str):
    with _lock:
        if name not in _sessions:
            import onnxruntime as ort

            so = ort.SessionOptions()
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            _sessions[name] = ort.InferenceSession(str(ensure_model(name)), so, providers=["CPUExecutionProvider"])
        return _sessions[name]


# ---------------------------------------------------------------------------------------------- detection

def _grids(size: int):
    grids, strides = [], []
    for s in (8, 16, 32):
        n = size // s
        xv, yv = np.meshgrid(np.arange(n), np.arange(n))
        grids.append(np.stack((xv, yv), 2).reshape(-1, 2))
        strides.append(np.full((n * n, 1), s))
    return np.concatenate(grids, 0).astype(np.float32), np.concatenate(strides, 0).astype(np.float32)


_GRID_CACHE: dict[int, tuple[np.ndarray, np.ndarray]] = {}


def _raw(sess, img: np.ndarray) -> tuple[np.ndarray, float]:
    """Decoded YOLOX output rows [cx, cy, w, h, obj, cls...] at network scale and the resize ratio."""
    import cv2

    inp = sess.get_inputs()[0]
    size = int(inp.shape[2]) if isinstance(inp.shape[2], int) else 640
    h, w = img.shape[:2]
    r = min(size / h, size / w)
    pad = np.full((size, size, 3), 114, dtype=np.uint8)
    pad[: int(h * r), : int(w * r)] = cv2.resize(img, (int(w * r), int(h * r)), interpolation=cv2.INTER_LINEAR)
    x = pad.transpose(2, 0, 1)[None].astype(np.float32)
    out = sess.run(None, {inp.name: x})[0][0]
    if size not in _GRID_CACHE:
        _GRID_CACHE[size] = _grids(size)
    grids, strides = _GRID_CACHE[size]
    out[:, :2] = (out[:, :2] + grids) * strides
    out[:, 2:4] = np.exp(out[:, 2:4]) * strides
    return out, r


def _boxes(out: np.ndarray, r: float, score: np.ndarray, thr: float) -> tuple[np.ndarray, np.ndarray]:
    keep = score > thr
    o, s = out[keep], score[keep]
    boxes = np.stack([o[:, 0] - o[:, 2] / 2, o[:, 1] - o[:, 3] / 2, o[:, 0] + o[:, 2] / 2, o[:, 1] + o[:, 3] / 2], 1) / r if len(o) else np.zeros((0, 4))
    return np.concatenate([boxes, s[:, None]], 1).astype(np.float32) if len(o) else np.zeros((0, 5), np.float32), keep


def _detect(sess, img: np.ndarray, thr: float = SCORE_THR) -> np.ndarray:
    """Person boxes [x0, y0, x1, y1, score] in pixel coordinates of ``img`` (BGR)."""
    out, r = _raw(sess, img)
    return _boxes(out, r, out[:, 4] * out[:, 5], thr)[0]  # objectness x person class


COCO_VEHICLES = {2: "car", 3: "two_wheeler", 5: "bus", 7: "truck"}


def detect_vehicles(sess, img: np.ndarray, thr: float = 0.35) -> list[dict]:
    """Vehicle boxes by class (COCO car / motorcycle / bus / truck), NMS per class."""
    out, r = _raw(sess, img)
    res = []
    for c, name in COCO_VEHICLES.items():
        d, _ = _boxes(out, r, out[:, 4] * out[:, 5 + c], thr)
        for x0, y0, x1, y1, sc in _nms(d):
            res.append({"cls": name, "box": [float(x0), float(y0), float(x1), float(y1)], "score": round(float(sc), 3)})
    return res


def _nms(dets: np.ndarray, iou: float = NMS_IOU) -> np.ndarray:
    if len(dets) == 0:
        return dets
    x0, y0, x1, y1, s = dets.T
    area = np.maximum(0, x1 - x0) * np.maximum(0, y1 - y0)
    order = s.argsort()[::-1]
    keep = []
    while order.size:
        i = order[0]
        keep.append(i)
        xx0 = np.maximum(x0[i], x0[order[1:]])
        yy0 = np.maximum(y0[i], y0[order[1:]])
        xx1 = np.minimum(x1[i], x1[order[1:]])
        yy1 = np.minimum(y1[i], y1[order[1:]])
        inter = np.maximum(0, xx1 - xx0) * np.maximum(0, yy1 - yy0)
        ov = inter / np.maximum(area[i] + area[order[1:]] - inter, 1e-6)
        order = order[1:][ov < iou]
    return dets[keep]


def detect_people(sess, frame: np.ndarray, tiles: bool | None = None, thr: float = SCORE_THR) -> np.ndarray:
    """Full frame plus (for frames wider than 960 px) 2 x 2 overlapping tiles, merged by NMS."""
    h, w = frame.shape[:2]
    dets = [_detect(sess, frame, thr)]
    if tiles if tiles is not None else w > 960:
        tw, th = int(w * 0.6), int(h * 0.6)
        for ox in (0, w - tw):
            for oy in (0, h - th):
                d = _detect(sess, frame[oy:oy + th, ox:ox + tw], thr)
                if len(d):
                    d[:, [0, 2]] += ox
                    d[:, [1, 3]] += oy
                    dets.append(d)
    d = np.concatenate(dets, 0)
    # drop implausible boxes (tiny slivers at tile edges)
    if len(d):
        bw, bh = d[:, 2] - d[:, 0], d[:, 3] - d[:, 1]
        d = d[(bw > 3) & (bh > 6)]
    return _nms(d)


def _annotate(frame: np.ndarray, dets: np.ndarray, count: int, t: float) -> np.ndarray:
    import cv2

    img = frame.copy()
    for x0, y0, x1, y1, _ in dets:
        cv2.rectangle(img, (int(x0), int(y0)), (int(x1), int(y1)), (40, 200, 255), 2)
    h, w = img.shape[:2]
    scale = 960 / w if w > 960 else 1.0
    if scale < 1:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    bar = img.copy()
    cv2.rectangle(bar, (0, 0), (img.shape[1], 34), (20, 20, 20), -1)
    img = cv2.addWeighted(bar, 0.6, img, 0.4, 0)
    txt = f"VA persons: {count}   t={int(t // 60):02d}:{t % 60:04.1f}"
    cv2.putText(img, txt, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (120, 255, 160), 2, cv2.LINE_AA)
    return img


# ---------------------------------------------------------------------------------------------- storage

def _dir(site_id: int, vid: str) -> Path:
    if not vid.isalnum():
        raise VideoError("bad video id")
    return videos_root(site_id) / vid


def read_meta(site_id: int, vid: str) -> dict:
    p = _dir(site_id, vid) / "meta.json"
    if not p.exists():
        raise KeyError(vid)
    return json.loads(p.read_text())


def _write_meta(site_id: int, vid: str, meta: dict) -> None:
    p = _dir(site_id, vid) / "meta.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, indent=1))
    tmp.replace(p)


def list_videos(site_id: int) -> list[dict]:
    out = []
    for d in sorted(videos_root(site_id).iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if (d / "meta.json").exists():
            out.append(json.loads((d / "meta.json").read_text()))
    return out


def read_series(site_id: int, vid: str) -> list[dict]:
    p = _dir(site_id, vid) / "series.json"
    return json.loads(p.read_text()) if p.exists() else []


def frame_path(site_id: int, vid: str, idx: int) -> Path:
    return _dir(site_id, vid) / "frames" / f"{idx:05d}.jpg"


def series_at(series: list[dict], t: float, duration: float) -> tuple[int, dict | None]:
    """Sample of the (looped) series at clock time ``t``."""
    if not series or duration <= 0:
        return -1, None
    tt = t % duration
    i = min(range(len(series)), key=lambda k: abs(series[k]["t"] - tt))
    return i, series[i]


def probe(path: Path) -> dict:
    import cv2

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise VideoError("the file could not be opened as a video (try MP4 / H.264)")
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    n = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    ok, _ = cap.read()
    cap.release()
    if not ok or w <= 0:
        raise VideoError("no frames could be decoded from the file (try MP4 / H.264)")
    fps = fps if 1 <= fps <= 240 else 25.0
    return {"fps": round(fps, 3), "frames": int(n), "duration_s": round(n / fps, 2) if n > 0 else None, "width": w, "height": h}


def create(site_id: int, filename: str, fileobj, name: str | None = None, sample_fps: float = 2.0, model: str = "yolox_s") -> dict:
    _deps()
    ext = Path(filename or "").suffix.lower()
    if ext not in VIDEO_EXT:
        raise VideoError(f"unsupported file type '{ext}' (use {', '.join(sorted(VIDEO_EXT))})")
    if model not in MODELS:
        raise VideoError(f"unknown model '{model}'")
    vid = uuid.uuid4().hex[:12]
    d = _dir(site_id, vid)
    d.mkdir(parents=True)
    src = d / f"source{ext}"
    size = 0
    with src.open("wb") as f:
        while chunk := fileobj.read(1 << 20):
            size += len(chunk)
            if size > MAX_BYTES:
                f.close()
                shutil.rmtree(d, ignore_errors=True)
                raise VideoError("the file is larger than 1 GB; cut the clip first")
            f.write(chunk)
    try:
        info = probe(src)
    except VideoError:
        shutil.rmtree(d, ignore_errors=True)
        raise
    meta = {"id": vid, "site_id": site_id, "name": (name or Path(filename).stem)[:80], "filename": Path(filename).name, "bytes": size,
            "source": src.name, **info, "sample_fps": float(min(max(sample_fps, 0.2), 10.0)), "model": model, "model_licence": MODEL_LICENCE,
            "status": "queued", "progress": 0.0, "error": None, "created": time.time(), "frames_done": 0, "stats": None}
    _write_meta(site_id, vid, meta)
    threading.Thread(target=_analyse, args=(site_id, vid), daemon=True, name=f"va-{vid}").start()
    return meta


def delete(site_id: int, vid: str) -> None:
    read_meta(site_id, vid)
    shutil.rmtree(_dir(site_id, vid), ignore_errors=True)


def _analyse(site_id: int, vid: str) -> None:
    import cv2

    with _queue_lock:
        meta = read_meta(site_id, vid)
        meta.update(status="processing", started=time.time())
        _write_meta(site_id, vid, meta)
        d = _dir(site_id, vid)
        (d / "frames").mkdir(exist_ok=True)
        try:
            sess = _session(meta["model"])
            cap = cv2.VideoCapture(str(d / meta["source"]))
            fps = meta["fps"]
            step = max(1, int(round(fps / meta["sample_fps"])))
            total = meta["frames"] or int((meta["duration_s"] or 60) * fps)
            total = min(total, int(MAX_ANALYSE_S * fps))
            series, idx, k = [], 0, 0
            last_write = 0.0
            while k < total:
                ok = cap.grab()
                if not ok:
                    break
                if k % step == 0:
                    ok, frame = cap.retrieve()
                    if not ok:
                        break
                    t = k / fps
                    dets = detect_people(sess, frame)
                    n = int(len(dets))
                    cv2.imwrite(str(d / "frames" / f"{idx:05d}.jpg"), _annotate(frame, dets, n, t), [cv2.IMWRITE_JPEG_QUALITY, 78])
                    h, w = frame.shape[:2]
                    # foot points (bottom centre of each box), normalised: where people stand in the image
                    feet = [[round(float((x0 + x1) / 2 / w), 4), round(float(y1 / h), 4)] for x0, _, x1, y1, _ in dets[:400]]
                    series.append({"i": idx, "t": round(t, 2), "count": n, "mean_score": round(float(dets[:, 4].mean()), 3) if n else None,
                                   "feet": feet})
                    idx += 1
                    if time.time() - last_write > 1.0:
                        meta.update(progress=round(min(0.99, k / max(total, 1)), 3), frames_done=idx)
                        _write_meta(site_id, vid, meta)
                        last_write = time.time()
                k += 1
            cap.release()
            if not series:
                raise VideoError("no frames were analysed")
            (d / "series.json").write_text(json.dumps(series))
            counts = np.array([s["count"] for s in series], float)
            dur = series[-1]["t"] + 1.0 / meta["sample_fps"]
            meta.update(status="done", progress=1.0, frames_done=idx, analysed_s=round(dur, 2), finished=time.time(),
                        stats={"mean": round(float(counts.mean()), 1), "max": int(counts.max()), "min": int(counts.min()),
                               "p90": round(float(np.percentile(counts, 90)), 1),
                               "dense_warning": bool(counts.max() >= DENSE_WARN_BOXES),
                               "seconds_per_frame": round((time.time() - meta["started"]) / idx, 3)})
        except Exception as exc:  # noqa: BLE001 - report any failure on the video card
            meta.update(status="failed", error=str(exc)[:500])
        _write_meta(site_id, vid, meta)


def resume_interrupted() -> None:
    """At start-up: analyses cut short by a restart are queued again."""
    root = get_settings().upload_dir / "videos"
    if not root.exists():
        return
    for site_dir in root.iterdir():
        if not site_dir.is_dir() or not site_dir.name.isdigit():
            continue
        for d in site_dir.iterdir():
            m = d / "meta.json"
            if m.exists():
                meta = json.loads(m.read_text())
                if meta.get("status") in ("queued", "processing"):
                    threading.Thread(target=_analyse, args=(int(site_dir.name), meta["id"]), daemon=True).start()

