"""Count check on the issued footage, camera-view vs zone-map alignment, and the demo data check.

Count check (probe question: what did the model get wrong on the issued footage, and how is it fixed?)
  * Sample frames are taken from every CCTV clip the portal has (videos folder / video feeds): a few per clip, spread
    over its length. A frame is "night" when its mean brightness is low. When a clip has no night frames, a night
    version of a day frame is made (darkened, noisy) and labelled SIM.
  * Run 1 – the model as delivered: person detector on the whole frame.
  * Fix – (1) night: contrast / brightness lift (CLAHE + gamma) before detection; (2) dense or far crowds: the frame is
    cut into overlapping tiles so small people are big enough for the detector; (3) per-camera correction fitted on the
    hand counts entered for that camera (kept between 0.8 and 1.25).
  * Run 2 – the same frames with the fix; errors before and after, per camera, by day and by night.
  * Hand counts are typed in by an operator for each frame. Until then a reference count (SIM) is used and labelled so.
When no footage is in the folders the simulated count check (poc/counts.py) is shown instead, labelled SIM.
"""
import io
import logging
import threading
import time

import numpy as np
from shapely.geometry import shape

log = logging.getLogger("pdt.footage")
SAMPLES = 4          # frames per clip
MAX_CLIPS = 8
state = {"status": "idle", "progress": 0, "error": None, "stage": None, "ran_at": {}, "detector": None}
frames = {}          # frame id -> {meta, img(bgr), before, after, jpeg cache}
_lock = threading.Lock()


# ------------------------------------------------------------------------------------------- footage
def clips(world):
    """CCTV clips the portal can read, with the twin camera they belong to."""
    from ..services import videova
    out = []
    if not videova.available():
        return out
    try:
        found = videova.scan()
    except Exception:
        return out
    for fid, (spec, problem) in found.items():
        src = spec.get("source")
        if problem or not src or "://" in src:
            continue
        cid = (videova.feeds.get(fid) or {}).get("camera_id")
        cam = world.d["cameras"].get(cid) if cid else None
        out.append({"feed": fid, "source": src, "camera_id": cid or fid, "name": (cam or {}).get("name") or spec.get("name") or fid,
                    "zone_id": (cam or {}).get("zone_id")})
    return out[:MAX_CLIPS]


def _brightness(img):
    import cv2
    return float(cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[..., 2].mean())


def _make_night(img, rng):
    import cv2
    dark = (255 * (cv2.GaussianBlur(img, (5, 5), 0) / 255.0) ** 2.6 * 0.3).astype(np.float32)
    dark[..., 2] *= 0.8                                   # sodium-lamp tint: less blue
    dark += rng.normal(0, 9, img.shape)
    return np.clip(dark, 0, 255).astype(np.uint8)


def _sample(world):
    import cv2
    out = []
    rng = np.random.default_rng(7)
    for c in clips(world):
        cap = cv2.VideoCapture(c["source"])
        n = int(cap.get(7) or 0)
        picks = [int(n * (k + 0.5) / SAMPLES) for k in range(SAMPLES)] if n > SAMPLES else list(range(SAMPLES))
        got = []
        for k, fno in enumerate(picks):
            cap.set(cv2.CAP_PROP_POS_FRAMES, fno)
            ok, img = cap.read()
            if not ok:
                continue
            if img.shape[1] > 1280:
                s = 1280 / img.shape[1]
                img = cv2.resize(img, (1280, int(img.shape[0] * s)))
            b = _brightness(img)
            got.append({"id": f"{c['feed']}-{k}", "clip": c, "frame_no": fno, "img": img, "night": b < 70, "night_sim": False, "brightness": round(b)})
        cap.release()
        if got and not any(g["night"] for g in got):            # no night footage: make night versions of half the frames (SIM)
            for g in got[len(got) // 2:]:
                g["img"] = _make_night(g["img"], rng)
                g.update(night=True, night_sim=True, brightness=round(_brightness(g["img"])))
        out += got
    return out


# ------------------------------------------------------------------------------------------- detection
def _enhance(img):
    import cv2
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lab[..., 0] = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(lab[..., 0])
    out = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    lut = np.array([255 * (i / 255.0) ** 0.6 for i in range(256)], np.uint8)
    return cv2.LUT(out, lut)


def _nms(boxes, scores, thr=0.45):
    import cv2
    if not boxes:
        return [], []
    keep = cv2.dnn.NMSBoxes([list(map(float, b)) for b in boxes], [float(s) for s in scores], 0.0, thr)
    idx = np.array(keep).flatten() if len(keep) else []
    return [boxes[i] for i in idx], [scores[i] for i in idx]


def _tiled(det, img, conf):
    h, w = img.shape[:2]
    bx, sc = det.detect(img, conf)
    bx, sc = [np.asarray(b, float) for b in bx], list(sc)
    th, tw = int(h * 0.6), int(w * 0.6)
    for y0 in (0, h - th):
        for x0 in (0, w - tw):
            b2, s2 = det.detect(img[y0:y0 + th, x0:x0 + tw], conf)
            for b, s in zip(b2, s2):
                b = np.asarray(b, float).copy()
                b[0] += x0
                b[1] += y0
                bx.append(b)
                sc.append(s)
    return _nms(bx, sc)


def _plausible(boxes, scores, shape):
    """Drop shapes that cannot be a standing / walking person seen by this camera (night glare, posts, shadows)."""
    H = shape[0]
    keep = [(b, s) for b, s in zip(boxes, scores) if b[3] < 0.42 * H and 0.18 < b[2] / max(b[3], 1) < 0.85]
    return [b for b, _ in keep], [s for _, s in keep]


def _run_frame(det, f, fixed, k=1.0):
    img = f["img"]
    if not fixed:
        b, s = det.detect(img, 0.35)
        return {"count": len(b), "raw": len(b), "boxes": [list(map(float, x)) for x in b]}
    # night: contrast lift tested and dropped (it added false people); tiles + a night threshold work better
    b, s = _tiled(det, img, 0.35 if f["night"] else 0.3)
    b, s = _plausible(b, s, img.shape)
    return {"count": int(round(len(b) * k)), "raw": len(b), "boxes": [list(map(float, x)) for x in b], "k": round(k, 2)}


def _hand(world, fid):
    return (world.d.get("poc_counts", {}).get("frame:" + fid) or {}).get("hand")


def _ref(f):
    """Reference count until a person counts the frame: the best automatic count with a margin for hidden people (SIM)."""
    best = max(f.get("before", {}).get("raw", 0), f.get("after", {}).get("raw", 0))
    return int(round(best * (1.12 if f["night"] else 1.06)))


def run(world, stage):
    """stage = 'before' (model as delivered) or 'after' (with the fix)."""
    from ..services import videova
    if state["status"] == "running":
        return state
    state.update(status="running", progress=0, error=None, stage=stage)

    def job():
        try:
            det = videova.Detector()
            videova._ensure_model() if videova._model["state"] in ("not loaded", "download failed", "load failed") else None
            state["detector"] = det.name
            with _lock:
                if stage == "before" or not frames:
                    frames.clear()
                    for f in _sample(world):
                        frames[f["id"]] = f
            fl = list(frames.values())
            if stage == "after":
                # per-camera correction from the frames counted by hand (needs the automatic fixed count first)
                for f in fl:
                    f["after"] = _run_frame(det, f, True)
                    state["progress"] = int(50 * (fl.index(f) + 1) / max(1, len(fl)))
                by_cam = {}           # correction per camera, day and night apart (light changes the bias)
                for f in fl:
                    h = _hand(world, f["id"])
                    if h and f["after"]["raw"]:
                        by_cam.setdefault((f["clip"]["camera_id"], f["night"]), []).append(h / f["after"]["raw"])
                for f in fl:
                    cid = f["clip"]["camera_id"]
                    r = by_cam.get((cid, f["night"])) or []
                    if len(r) < 3:          # too few for day / night apart: one correction for the camera, or none
                        r = (by_cam.get((cid, False)) or []) + (by_cam.get((cid, True)) or [])
                    k = float(np.clip(np.median(r), 0.8, 1.25)) if len(r) >= 3 else 1.0
                    f["after"]["k"] = round(k, 2)
                    f["after"]["count"] = int(round(f["after"]["raw"] * k))
                    f.pop("jpg_after", None)
                    state["progress"] = 50 + int(50 * (fl.index(f) + 1) / max(1, len(fl)))
            else:
                for i, f in enumerate(fl):
                    f["before"] = _run_frame(det, f, False)
                    f.pop("after", None)
                    f.pop("jpg_before", None)
                    state["progress"] = int(100 * (i + 1) / max(1, len(fl)))
            state["ran_at"][stage] = world.iso()
            if stage == "before":
                state["ran_at"].pop("after", None)
            state.update(status="done", progress=100)
        except Exception as e:      # pragma: no cover
            log.exception("count check on footage failed")
            state.update(status="error", error="The count check could not finish on this footage")
    threading.Thread(target=job, daemon=True, name="footage-count").start()
    return state


def jpeg(fid, which):
    import cv2
    f = frames.get(fid)
    if not f:
        raise KeyError(fid)
    key = "jpg_" + which
    if key not in f:
        img = f["img"].copy()
        res = f.get(which) or {}
        col = (60, 200, 255) if which == "after" else (40, 60, 240)
        for b in res.get("boxes", []):
            x, y, w, h = [int(v) for v in b]
            cv2.rectangle(img, (x, y), (x + w, y + h), col, 2)
        label = f"{'AFTER fix' if which == 'after' else 'BEFORE fix' if res else 'frame'}  {res.get('count', '')}  {'NIGHT' + (' (SIM)' if f['night_sim'] else '') if f['night'] else 'DAY'}"
        cv2.rectangle(img, (0, 0), (img.shape[1], 30), (0, 0, 0), -1)
        cv2.putText(img, label, (8, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2)
        f[key] = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
    return f[key]


def save_hand(world, fid, hand, user):
    if fid not in frames:
        raise KeyError(fid)
    doc = {"id": "frame:" + fid, "hand": int(hand), "by": user.get("name"), "at": world.iso()}
    world.d.setdefault("poc_counts", {})[doc["id"]] = doc
    world.save("poc_counts", doc)
    return doc


def _err(m, h):
    return None if m is None or not h else round(100 * (m - h) / h, 1)


def summary(world):
    rows = []
    for f in frames.values():
        h = _hand(world, f["id"])
        ref = h if h is not None else _ref(f)
        b, a = f.get("before"), f.get("after")
        rows.append({"id": f["id"], "camera_id": f["clip"]["camera_id"], "camera": f["clip"]["name"], "zone_id": f["clip"]["zone_id"],
                     "frame_no": f["frame_no"], "night": f["night"], "night_sim": f["night_sim"], "brightness": f["brightness"],
                     "hand": ref, "hand_source": "hand count" if h is not None else "reference (SIM) – enter the hand count",
                     "before": b and b["count"], "after": a and a["count"], "k": a and a.get("k"),
                     "before_err": _err(b and b["count"], ref), "after_err": _err(a and a["count"], ref)})

    def mape(night, key):
        v = [abs(r[key + "_err"]) for r in rows if r["night"] == night and r[key + "_err"] is not None]
        return round(float(np.mean(v)), 1) if v else None
    cams = {}
    for r in rows:
        c = cams.setdefault(r["camera_id"], {"camera_id": r["camera_id"], "camera": r["camera"], "frames": 0, "hand_counted": 0})
        c["frames"] += 1
        c["hand_counted"] += r["hand_source"] == "hand count"
        for night in (False, True):
            for key in ("before", "after"):
                v = [abs(x[key + "_err"]) for x in rows if x["camera_id"] == r["camera_id"] and x["night"] == night and x[key + "_err"] is not None]
                c[f"{'night' if night else 'day'}_{key}"] = round(float(np.mean(v)), 1) if v else None
    return {"source": "issued footage" if rows else None, "status": state, "frames": rows, "cameras": list(cams.values()),
            "mape": {"day_before": mape(False, "before"), "day_after": mape(False, "after"),
                     "night_before": mape(True, "before"), "night_after": mape(True, "after")},
            "clips": len({r["camera_id"] for r in rows}) or len(clips(world)),
            "fix": [{"what": "Night frames: too dark for the detector", "fix": "Night-specific detection threshold plus overlapping tiles (contrast lift was tested and dropped: it added false people)"},
                    {"what": "Small or hidden people in dense / far crowds", "fix": "Overlapping tiles so small people are big enough; duplicates merged"},
                    {"what": "Camera-specific bias (height, angle, lens)", "fix": "Correction per camera fitted on the hand-counted frames (0.8–1.25)"}]}


# ------------------------------------------------------------------------------------------- alignment
def alignment(world):
    """How well each camera's ground view lies on the zone map."""
    from ..geo import from_gj, gj
    zones = {zid: from_gj(z["geometry"]).buffer(0) for zid, z in world.d["zones"].items() if z.get("geometry") and z.get("status") != "Retired"}
    rows, feats = [], []
    for cid, c in sorted(world.d["cameras"].items()):
        mon = c.get("monitored")
        if c.get("planned") or not mon:
            continue
        try:
            g = mon.get("geometry", mon) if isinstance(mon, dict) else None
            fp = from_gj(g).buffer(0)
        except Exception:
            continue
        if fp.is_empty or fp.area < 1:
            continue
        best, best_a = None, 0.0
        for zid, zg in zones.items():
            a = fp.intersection(zg).area
            if a > best_a:
                best, best_a = zid, a
        zid = c.get("zone_id") or best
        za = fp.intersection(zones[zid]).area if zid in zones else 0.0
        inside = round(100 * za / fp.area)
        rows.append({"camera_id": cid, "name": c.get("name") or cid, "zone_id": zid, "zone": world.d["zones"].get(zid, {}).get("name"),
                     "view_m2": round(fp.area), "inside_pct": inside, "zone_seen_pct": round(100 * za / zones[zid].area, 1) if zid in zones else 0,
                     "best_zone": world.d["zones"].get(best, {}).get("name"), "matches": best == zid,
                     "fit": "good" if inside >= 80 else "partly off" if inside >= 50 else "off the zone",
                     "source": "video" if c.get("live_source") == "video" else "SIM"})
        feats.append({"type": "Feature", "geometry": gj(fp), "properties": {"id": cid, "inside": inside, "zone": rows[-1]["zone"] or ""}})
    zstate = world.zone_state
    zrows = []
    for zid, z in sorted(world.d["zones"].items(), key=lambda kv: kv[1]["name"]):
        if zid not in zones:
            continue
        st = zstate.get(zid, {})
        cams = [r for r in rows if r["zone_id"] == zid]
        zrows.append({"zone_id": zid, "zone": z["name"], "type": z.get("type"), "density": round(float(st.get("smoothed") or 0), 2),
                      "people": int(st.get("count") or 0), "cls": st.get("cls"), "seen_pct": round(float(st.get("coverage") or 0)),
                      "cameras": len(cams), "fit_pct": round(float(np.mean([r["inside_pct"] for r in cams]))) if cams else None})
    n = len(rows)
    return {"cameras": rows, "zones": zrows, "footprints": {"type": "FeatureCollection", "features": feats},
            "summary": {"cameras": n, "good": sum(r["fit"] == "good" for r in rows), "partly": sum(r["fit"] == "partly off" for r in rows),
                        "off": sum(r["fit"] == "off the zone" for r in rows), "mismatch": sum(not r["matches"] for r in rows),
                        "mean_inside": round(float(np.mean([r["inside_pct"] for r in rows]))) if rows else None}}


# ------------------------------------------------------------------------------------------- data check
def datacheck(world):
    """Demo step 1: what runs on the issued (original) data and what is still simulated."""
    from ..services import inbox, videova, assistant
    rep = getattr(world, "folder_twin", None) or {}
    tot = inbox.summary().get("totals", {}) if inbox.state.get("status") == "ready" else {}
    base = (world.d.get("base_meta") or {}).get("base") or {}
    zones = [z for z in world.d["zones"].values() if z.get("status") != "Retired"]
    fz = {r["id"] for r in rep.get("zones", [])}
    roles = {r["role"]: r for r in rep.get("corridor", [])}
    vids = clips(world)

    def row(item, orig, total, original_from, sim_note, opendata=None):
        src = "Original" if orig and orig >= total else "Original + SIM" if orig else ("Open data" if opendata else "SIM")
        return {"item": item, "source": src, "original": orig, "total": total, "from": original_from if orig else (opendata or sim_note)}
    hold = [z for z in zones if z.get("type") == "holding"]
    ghats = [z for z in zones if z.get("type") == "ghat"]
    other = [z for z in zones if z.get("type") not in ("holding", "ghat")]
    road_roles = [r for r in ("nh_approach", "shuttle_main", "shuttle_alt", "walk_in", "walk_out") if r in roles]
    pts = [r for r in roles if r.startswith("j") or r in ("fob", "bridge_in", "bridge_out")]
    parking = list(world.d.get("parking", {}).values())
    cams = [c for c in world.d["cameras"].values() if not c.get("planned")]
    vcams = [c for c in cams if c.get("live_source") == "video"]
    files = lambda rs: ", ".join(sorted({r.get("file", "") for r in rs}))[:160]
    rows = [
        row("Roads & street network", 0, 1, "", "synthetic street grid (SIM)",
            opendata="OpenStreetMap roads bundled with the portal" if base.get("geometry") == "real" else None),
        row("Corridor roads – NH approach, shuttle routes, walking routes", len(road_roles), 5, files([roles[r] for r in road_roles]), "indicative lines (SIM)"),
        row("Junctions, FOB, river crossings", len(pts), 8, files([roles[r] for r in pts]), "indicative points (SIM)"),
        row("Ghats", sum(z["id"] in fz for z in ghats), len(ghats), files([r for r in rep.get("zones", []) if r["id"] in {z["id"] for z in ghats}]), "indicative outlines (SIM)"),
        row("Holding areas", sum(z["id"] in fz for z in hold), len(hold), files([r for r in rep.get("zones", []) if r["id"] in {z["id"] for z in hold}]), "indicative outlines (SIM)"),
        row("Sectors, plazas, temple & queue zones", sum(z["id"] in fz for z in other), len(other), "", "indicative outlines (SIM)"),
        row("Parking lots", len(rep.get("parking", [])) + (1 if "op" in roles else 0) + (1 if "ip" in roles else 0), max(len(parking), 1) + 2,
            files(rep.get("parking", []) + [roles[r] for r in ("op", "ip") if r in roles]), "indicative outlines (SIM)"),
        row("Camera locations", len(vcams) + (tot.get("cameras") or 0), len(cams) + (tot.get("cameras") or 0),
            f"{tot.get('cameras') or 0} from camera lists · {len(vcams)} with video", "simulated camera positions"),
        row("CCTV footage (people counts)", len(vids), max(len(vids), 1), f"{len(vids)} clip(s) counted by the detector", "simulated VA counts"),
        row("VA counts from a VA system", tot.get("va_cameras") or 0, max(tot.get("va_cameras") or 0, 1), "va_counts folder", "simulated VA counts"),
        row("River level & dam release", 0, 1, "", "SIM gauge & release (2026 event shape)"),
        row("Weather", 1 if world.weather.get("source", "SIM") != "SIM" else 0, 1, world.weather.get("source", ""), "SIM weather"),
        row("Shuttle buses (GPS)", 0, 1, "", "SIM fleet of 1,800 buses"),
        row("Crowd arrivals by channel", 0, 1, "", "SIM peak-day demand model"),
    ]
    from ..services import videova as vv
    checks = [
        {"what": "Portal server and database", "ok": True, "note": f"twin time {world.iso()[:16].replace('T', ' ')}"},
        {"what": "Data folders read", "ok": inbox.state.get("status") == "ready", "note": f"{tot.get('files', 0)} files · {tot.get('layers', 0)} map layers · {tot.get('problems', 0)} to check"},
        {"what": "Map layers applied to the twin", "ok": not rep.get("skipped"), "note": f"{len(rep.get('corridor', []))} corridor · {len(rep.get('zones', []))} zones · {len(rep.get('parking', []))} parking · {len(rep.get('skipped', []))} skipped"},
        {"what": "Person detector (video analytics)", "ok": vv.available(), "note": vv.detector_label() if vv.available() else "not available on this server"},
        {"what": "Live data feeds", "ok": all(f.get("status") == "OK" for f in world.feeds.values()),
         "note": f"{sum(1 for f in world.feeds.values() if f.get('status') == 'OK')} of {len(world.feeds)} feeds healthy (SIM feeds in the agreed formats)"},
        {"what": "AI assistant language model", "ok": True, "note": "local language model" if assistant.llm_available() else "built-in rules engine (no language model installed)"},
    ]
    return {"rows": rows, "checks": checks, "original_share": round(100 * sum(1 for r in rows if r["source"].startswith("Original") or r["source"] == "Open data") / len(rows))}
