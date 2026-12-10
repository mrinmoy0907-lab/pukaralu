"""Video analytics accuracy and camera calibration for the POC.

* Hand counts: an annotator types the true person count for sampled frames of a clip (day / night tagged); the
  detector is compared against them **before** (the deployed pipeline: full frame + tiles for wide frames, threshold
  0.35) and **after** the fix (CLAHE contrast on the luminance channel, gamma lift on dark frames, forced 2 x 2 tiles,
  threshold 0.25 at night) -> MAE, MAPE, bias per camera x condition x pipeline.
* Camera health per clip: dark (mean luminance), frozen (frame-to-frame difference), blurred (variance of Laplacian).
* Vehicles: COCO classes car / two-wheeler / bus / truck per sample; a bus whose box stays (IoU >= 0.7) for
  ``stall_s`` seconds is reported as a stalled bus (feeds the M2 junction incident).
* Homography: >= 4 image <-> map point pairs give H (image -> local metres); reprojection error in metres; the camera
  footprint on the map (view vs zone-map alignment) and persons per zone with p/m2 for any analysed frame.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import video_va as va

DARK_LUMA = 50.0
FROZEN_DIFF = 0.8
BLUR_LAPVAR = 40.0


# ------------------------------------------------------------------ files
def _p(site_id: int, vid: str, name: str) -> Path:
    return va._dir(site_id, vid) / name


def _read(site_id: int, vid: str, name: str, default):
    f = _p(site_id, vid, name)
    return json.loads(f.read_text()) if f.exists() else default


def _write(site_id: int, vid: str, name: str, data) -> None:
    _p(site_id, vid, name).write_text(json.dumps(data))


# ------------------------------------------------------------------ frames
def _frame_at(site_id: int, vid: str, t: float):
    import cv2

    meta = va.read_meta(site_id, vid)
    cap = cv2.VideoCapture(str(va._dir(site_id, vid) / meta["source"]))
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
    ok, frame = cap.read()
    cap.release()
    if not ok:
        raise va.VideoError(f"no frame at t={t:.1f} s")
    return frame


def luma(frame) -> float:
    import cv2

    return float(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).mean())


def condition_of(frame) -> str:
    return "night" if luma(frame) < 70 else "day"


def enhance(frame):
    """The 'fix': CLAHE on L (LAB) + gamma lift when dark."""
    import cv2

    lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    l = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(l)
    out = cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR)
    if luma(frame) < DARK_LUMA * 1.4:
        lut = np.array([((i / 255.0) ** 0.6) * 255 for i in range(256)], np.uint8)
        out = cv2.LUT(out, lut)
    return out


def count_fixed(sess, frame) -> int:
    night = condition_of(frame) == "night"
    return int(len(va.detect_people(sess, enhance(frame), tiles=True, thr=0.25 if night else 0.3)))


# ------------------------------------------------------------------ hand counts
def annotations(site_id: int, vid: str) -> dict:
    return _read(site_id, vid, "annotations.json", {})


def annotate(site_id: int, vid: str, idx: int, count: int, *, by: str = "annotator", condition: str | None = None,
             points: list | None = None) -> dict:
    series = va.read_series(site_id, vid)
    row = next((s for s in series if s["i"] == idx), None)
    if row is None:
        raise va.VideoError(f"frame {idx} was not analysed")
    if condition is None:
        condition = condition_of(_frame_at(site_id, vid, row["t"]))
    ann = annotations(site_id, vid)
    ann[str(idx)] = {"i": idx, "t": row["t"], "count": int(count), "by": by, "condition": condition, "points": points or []}
    _write(site_id, vid, "annotations.json", ann)
    return ann[str(idx)]


def evaluate(site_id: int, vid: str) -> dict:
    """Before (deployed series) vs after (fixed pipeline) on every annotated frame."""
    ann = annotations(site_id, vid)
    if not ann:
        raise va.VideoError("no hand counts on this clip yet")
    meta = va.read_meta(site_id, vid)
    series = {s["i"]: s for s in va.read_series(site_id, vid)}
    sess = va._session(meta["model"])
    frames = []
    for a in sorted(ann.values(), key=lambda a: a["i"]):
        fr = _frame_at(site_id, vid, a["t"])
        frames.append({"i": a["i"], "t": a["t"], "condition": a["condition"], "truth": a["count"],
                       "before": series.get(a["i"], {}).get("count"), "after": count_fixed(sess, fr)})
    res = {"video": vid, "camera": meta.get("camera_id") or meta["name"], "frames": frames, "summary": _summary(frames)}
    _write(site_id, vid, "accuracy.json", res)
    return res


def _stats(pairs):
    t = np.array([p[0] for p in pairs], float)
    m = np.array([p[1] for p in pairs], float)
    e = m - t
    nz = t > 0
    return {"n": len(pairs), "mae": round(float(np.abs(e).mean()), 2), "bias": round(float(e.mean()), 2),
            "mape_pct": round(float(100 * np.mean(np.abs(e[nz]) / t[nz])), 1) if nz.any() else None}


def _summary(frames: list[dict]) -> list[dict]:
    out = []
    for cond in sorted({f["condition"] for f in frames}) + ["all"]:
        sel = [f for f in frames if cond == "all" or f["condition"] == cond]
        for pipe in ("before", "after"):
            pairs = [(f["truth"], f[pipe]) for f in sel if f[pipe] is not None]
            if pairs:
                out.append({"condition": cond, "pipeline": pipe, **_stats(pairs)})
    return out


def report(db, site_id: int) -> dict:
    """Accuracy rows for every evaluated clip of the site (for the registers / walkthrough note)."""
    rows = []
    for v in va.list_videos(site_id):
        acc = _read(site_id, v["id"], "accuracy.json", None)
        if not acc:
            continue
        cam = v.get("camera_id") or acc.get("camera") or v["name"]
        for s in acc["summary"]:
            rows.append({"camera": cam, "video": v["id"], **s})
    return {"rows": rows, "method": "MAE / MAPE / bias of the VA count against hand counts on sampled frames; "
                                    "'after' = CLAHE + gamma on dark frames + forced tiles + lower threshold at night."}


# ------------------------------------------------------------------ camera health
def health(site_id: int, vid: str, samples: int = 24) -> dict:
    import cv2

    meta = va.read_meta(site_id, vid)
    cap = cv2.VideoCapture(str(va._dir(site_id, vid) / meta["source"]))
    dur = float(meta.get("duration_s") or 60)
    rows, prev = [], None
    for k in range(samples):
        t = dur * (k + 0.5) / samples
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, fr = cap.read()
        if not ok:
            continue
        g = cv2.cvtColor(cv2.resize(fr, (320, int(320 * fr.shape[0] / fr.shape[1]))), cv2.COLOR_BGR2GRAY)
        lap = float(cv2.Laplacian(g, cv2.CV_64F).var())
        diff = float(np.abs(g.astype(float) - prev.astype(float)).mean()) if prev is not None and prev.shape == g.shape else None
        rows.append({"t": round(t, 1), "luma": round(float(g.mean()), 1), "sharpness": round(lap, 1), "motion": None if diff is None else round(diff, 2),
                     "dark": bool(g.mean() < DARK_LUMA), "blurred": bool(lap < BLUR_LAPVAR), "frozen": bool(diff is not None and diff < FROZEN_DIFF)})
        prev = g
    cap.release()
    n = max(len(rows), 1)
    share = {k: round(sum(r[k] for r in rows) / n, 2) for k in ("dark", "blurred", "frozen")}
    issues = [k for k, x in share.items() if x >= 0.5]
    res = {"samples": rows, "share": share, "status": "ok" if not issues else "degraded: " + ", ".join(issues),
           "thresholds": {"dark_luma": DARK_LUMA, "blur_lapvar": BLUR_LAPVAR, "frozen_diff": FROZEN_DIFF}}
    meta["health"] = {"status": res["status"], "share": share}
    va._write_meta(site_id, vid, meta)
    return res


# ------------------------------------------------------------------ vehicles and stalled buses
def _iou(a, b) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def stalled(tracks_in: list[tuple[float, list[dict]]], cls: str = "bus", stall_s: float = 60.0, iou: float = 0.7) -> list[dict]:
    """Boxes of ``cls`` that stay put for ``stall_s``: [(t, detections)] -> events."""
    tracks: list[dict] = []
    for t, dets in tracks_in:
        for d in (x for x in dets if x["cls"] == cls):
            tr = next((k for k in tracks if k["end"] >= t - 15 and _iou(k["box"], d["box"]) >= iou), None)
            if tr:
                tr["end"] = t
                tr["n"] += 1
            else:
                tracks.append({"start": t, "end": t, "box": d["box"], "n": 1})
    return [{"cls": cls, "start_s": k["start"], "duration_s": round(k["end"] - k["start"], 1), "box": [round(x) for x in k["box"]]}
            for k in tracks if k["end"] - k["start"] >= stall_s]


def vehicles(site_id: int, vid: str, every_s: float = 2.0, max_s: float = 600.0, stall_s: float = 60.0) -> dict:
    import cv2

    meta = va.read_meta(site_id, vid)
    sess = va._session(meta["model"])
    cap = cv2.VideoCapture(str(va._dir(site_id, vid) / meta["source"]))
    dur = min(float(meta.get("duration_s") or 60), max_s)
    seq, rows = [], []
    t = 0.0
    while t < dur:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, fr = cap.read()
        if not ok:
            break
        d = va.detect_vehicles(sess, fr)
        seq.append((t, d))
        c = {k: 0 for k in va.COCO_VEHICLES.values()}
        for x in d:
            c[x["cls"]] += 1
        rows.append({"t": round(t, 1), **c})
        t += every_s
    cap.release()
    ev = stalled(seq, "bus", stall_s)
    res = {"series": rows, "stalled_buses": ev, "every_s": every_s, "classes": list(va.COCO_VEHICLES.values()),
           "pcu": {"car": 1.0, "two_wheeler": 0.5, "auto": 1.0, "bus": 3.0, "truck": 3.0}}
    _write(site_id, vid, "vehicles.json", res)
    return res


# ------------------------------------------------------------------ homography
def solve_homography(img_pts: list[list[float]], ground_xy: list[list[float]]) -> dict:
    """``img_pts``: normalised [u, v] (0..1); ``ground_xy``: local metres. Returns H and reprojection error (m)."""
    if len(img_pts) < 4 or len(img_pts) != len(ground_xy):
        raise va.VideoError("at least 4 matching image / map points are needed")
    import cv2

    src = np.array(img_pts, np.float64)
    dst = np.array(ground_xy, np.float64)
    H, _ = cv2.findHomography(src, dst, 0)
    if H is None:
        raise va.VideoError("the points do not define a homography (collinear?)")
    proj = apply_h(H, src)
    err = np.sqrt(((proj - dst) ** 2).sum(1))
    return {"H": H.tolist(), "rmse_m": round(float(np.sqrt((err ** 2).mean())), 2), "max_err_m": round(float(err.max()), 2),
            "residuals_m": [round(float(e), 2) for e in err]}


def apply_h(H, pts) -> np.ndarray:
    H = np.asarray(H, float)
    p = np.c_[np.asarray(pts, float), np.ones(len(pts))] @ H.T
    return p[:, :2] / p[:, 2:3]


def calibrate(site_id: int, vid: str, points: list[dict], proj) -> dict:
    """``points``: [{"img": [u, v] (normalised), "lonlat": [lon, lat]}]."""
    gx = [list(proj.lonlat_to_xy(*p["lonlat"])) for p in points]
    res = solve_homography([p["img"] for p in points], gx)
    # footprint: the lower 70 % of the image (the horizon band is excluded)
    foot = apply_h(res["H"], [[0, 0.3], [1, 0.3], [1, 1], [0, 1]])
    res["footprint_lonlat"] = [list(proj.xy_to_lonlat(float(x), float(y))) for x, y in foot]
    res["points"] = points
    _write(site_id, vid, "calibration.json", res)
    return res


def ground_density(site_id: int, vid: str, idx: int, areas: dict, proj) -> dict:
    """Persons of an analysed frame placed on the ground through H; count and p/m2 per zone (in-view part)."""
    from shapely.geometry import Point, Polygon

    cal = _read(site_id, vid, "calibration.json", None)
    if not cal:
        raise va.VideoError("calibrate the camera first (4 image / map point pairs)")
    s = next((x for x in va.read_series(site_id, vid) if x["i"] == idx), None)
    if s is None:
        raise va.VideoError(f"frame {idx} was not analysed")
    feet = s.get("feet") or []
    pts = apply_h(cal["H"], feet) if feet else np.zeros((0, 2))
    fp = Polygon(apply_h(cal["H"], [[0, 0.3], [1, 0.3], [1, 1], [0, 1]]))
    out = []
    for aid, a in areas.items():
        vis = a.polygon.intersection(fp)
        if vis.area < 1:
            continue
        n = sum(1 for x, y in pts if vis.buffer(0.5).contains(Point(x, y)))
        out.append({"zone": aid, "name": getattr(a, "name", aid), "persons": n, "area_in_view_m2": round(vis.area, 1),
                    "density": round(n / vis.area, 3)})
    out.sort(key=lambda r: -r["density"])
    placed = [list(proj.xy_to_lonlat(float(x), float(y))) for x, y in pts[:400]]
    return {"frame": idx, "t": s["t"], "count": s["count"], "zones": out, "persons_lonlat": placed, "footprint_lonlat": cal["footprint_lonlat"],
            "rmse_m": cal["rmse_m"], "outside_zones": s["count"] - sum(r["persons"] for r in out)}
