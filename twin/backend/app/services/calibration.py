"""P-09 Camera registry and geo-calibration.

Each camera (camera_id = video-system ID) is geo-calibrated from 6–8 ground control points (pixel ↔ ground
pairs). The image-to-ground transform is a planar homography estimated by normalised DLT with RANSAC;
reprojection error is reported per point in metres and normalised to 30 m. The VA counting ROI is authored
on the ground; monitored area = ROI on ground ∩ walkable area ∩ effective counting range. Gate / queue-exit
tripwires and danger zones are stored in both ground and image coordinates for the CV partner (IF-02, IF-03,
IF-05, IF-06). The viewshed (UC-03) is a planning output only and is never the density denominator.

In the PoC the GCP pixel coordinates are synthetic: they come from a pinhole model of the surveyed camera
(position, mount height, azimuth, tilt, FoV, resolution) plus measurement noise, labelled SIM.
"""
import math
import random

import numpy as np
from shapely.geometry import Point, Polygon, LineString
from shapely.ops import unary_union

from ..geo import gj, from_gj, to_ll, to_xy, sector

MIN_POINTS = 6
MAX_ERR_AT_30 = 0.5


# ------------------------------------------------------------------------------- camera model
def cpos(cam):
    if "_x" in cam:
        return cam["_x"], cam["_y"]
    if "x" in cam:
        return cam["x"], cam["y"]
    p = from_gj(cam["geometry"])
    return p.x, p.y


def _axes(az, tilt):
    a, t = math.radians(az), math.radians(tilt)
    f = np.array([math.sin(a) * math.cos(t), math.cos(a) * math.cos(t), -math.sin(t)])
    r = np.array([math.cos(a), -math.sin(a), 0.0])
    down = -np.cross(r, f)
    return f, r, down


def image_size(cam):
    w = int(cam.get("resolution_px", 1920))
    return w, int(cam.get("resolution_h_px") or round(w * 9 / 16))


def project(cam, x, y, cx=None, cy=None):
    """Ground point (local EPSG:32644 metres, z=0) -> pixel (u, v), or None if behind the camera."""
    W, H = image_size(cam)
    fpx = (W / 2) / math.tan(math.radians(cam["fov_deg"]) / 2)
    f, r, d = _axes(cam["azimuth"], cam.get("tilt_deg", 25))
    px_, py_ = cpos(cam)
    C = np.array([cx if cx is not None else px_, cy if cy is not None else py_, cam["height_m"]])
    v = np.array([x, y, 0.0]) - C
    zc = v @ f
    if zc <= 0.5:
        return None
    return (W / 2 + fpx * (v @ r) / zc, H / 2 + fpx * (v @ d) / zc)


def near_far(cam):
    """Ground distances seen between bottom and top of the image (vertical FoV + tilt)."""
    h = cam["height_m"]
    t = cam.get("tilt_deg", 25)
    vf = cam.get("vfov_deg") or cam["fov_deg"] * 9 / 16
    d_near = h / math.tan(math.radians(min(89.0, t + vf / 2)))
    upper = t - vf / 2
    d_far = h / math.tan(math.radians(upper)) if upper > 0.5 else 1e9
    return d_near, d_far


# ------------------------------------------------------------------------------- homography
def _normalise(pts):
    pts = np.asarray(pts, float)
    c = pts.mean(axis=0)
    s = math.sqrt(2) / max(np.sqrt(((pts - c) ** 2).sum(axis=1)).mean(), 1e-9)
    T = np.array([[s, 0, -s * c[0]], [0, s, -s * c[1]], [0, 0, 1]])
    ph = np.c_[pts, np.ones(len(pts))] @ T.T
    return ph, T


def dlt(src, dst):
    """Homography H with dst ~ H · src (normalised DLT)."""
    s, Ts = _normalise(src)
    d, Td = _normalise(dst)
    A = []
    for (x, y, _), (u, v, _) in zip(s, d):
        A.append([-x, -y, -1, 0, 0, 0, u * x, u * y, u])
        A.append([0, 0, 0, -x, -y, -1, v * x, v * y, v])
    _, _, Vt = np.linalg.svd(np.asarray(A))
    Hn = Vt[-1].reshape(3, 3)
    H = np.linalg.inv(Td) @ Hn @ Ts
    return H / H[2, 2]


def apply(H, pts):
    p = np.c_[np.asarray(pts, float), np.ones(len(pts))] @ np.asarray(H).T
    return p[:, :2] / p[:, 2:3]


def ransac(px, ground, iters=200, thresh_m=1.0, seed=7):
    """Robust pixel -> ground homography. Returns (H_img2ground, inlier mask)."""
    rnd = random.Random(seed)
    n = len(px)
    best, best_in = None, np.zeros(n, bool)
    if n < 4:
        return None, best_in
    for _ in range(iters if n > 4 else 1):
        idx = rnd.sample(range(n), 4)
        try:
            H = dlt(px[idx], ground[idx])
        except np.linalg.LinAlgError:
            continue
        err = np.linalg.norm(apply(H, px) - ground, axis=1)
        inl = err < thresh_m
        if inl.sum() > best_in.sum():
            best, best_in = H, inl
    if best_in.sum() >= 4:
        best = dlt(px[best_in], ground[best_in])
    return best, best_in


# ------------------------------------------------------------------------------- synthetic GCPs
def synthetic_gcps(cam, n=8, rnd=None, outlier=False):
    """SIM: pick ground points in front of the camera, project with the pinhole model, add noise."""
    rnd = rnd or random.Random(hash(cam["id"]) & 0xffff)
    d_near, d_far = near_far(cam)
    rng = min(cam.get("counting_range_m", 35), d_far, cam.get("range_m", 60))
    out = []
    tries = 0
    while len(out) < n and tries < 400:
        tries += 1
        a = math.radians(cam["azimuth"] + rnd.uniform(-0.42, 0.42) * cam["fov_deg"])
        dist = rnd.uniform(max(d_near + 1, 4), max(d_near + 2, rng))
        ox, oy = cpos(cam)
        gx, gy = ox + dist * math.sin(a), oy + dist * math.cos(a)
        p = project(cam, gx, gy)
        W, H = image_size(cam)
        if p is None or not (0 <= p[0] <= W and 0 <= p[1] <= H):
            continue
        u, v = p[0] + rnd.gauss(0, 0.8), p[1] + rnd.gauss(0, 0.8)
        sx, sy = gx + rnd.gauss(0, 0.04), gy + rnd.gauss(0, 0.04)        # DGPS survey noise
        out.append({"px": [round(u, 1), round(v, 1)], "xy": [round(sx, 3), round(sy, 3)],
                    "ground": [round(c, 7) for c in to_ll(sx, sy)], "dist_m": round(dist, 1)})
    if outlier and out:
        out[-1]["px"] = [out[-1]["px"][0] + 140, out[-1]["px"][1] - 60]  # mis-clicked point
    return out


# ------------------------------------------------------------------------------- calibration
def compute(cam, gcps):
    """Fit, report errors and acceptance per the P-09 rules."""
    res = {"n_points": len(gcps), "accepted": False, "reason": None, "points": []}
    if len(gcps) < MIN_POINTS:
        res["reason"] = f"Minimum {MIN_POINTS} control points (has {len(gcps)})"
        return res
    px = np.array([g["px"] for g in gcps], float)
    ground = np.array([g.get("xy") or to_xy(*g["ground"]) for g in gcps], float)
    H, inl = ransac(px, ground)
    if H is None:
        res["reason"] = "Homography could not be estimated"
        return res
    pred = apply(H, px)
    err = np.linalg.norm(pred - ground, axis=1)
    ox, oy = cpos(cam)
    dist = np.hypot(ground[:, 0] - ox, ground[:, 1] - oy)
    err30 = err * 30 / np.maximum(dist, 30)          # error normalised to the 30 m reference distance
    for i, g in enumerate(gcps):
        res["points"].append({"px": g["px"], "ground": g["ground"], "err_m": round(float(err[i]), 3),
                              "err_at_30_m": round(float(err30[i]), 3), "dist_m": round(float(dist[i]), 1), "inlier": bool(inl[i])})
    ok = err30[inl]
    res["rmse_m"] = round(float(np.sqrt((err[inl] ** 2).mean())), 3)
    res["max_err_at_30_m"] = round(float(ok.max()), 3) if len(ok) else None
    res["outliers"] = int((~inl).sum())
    res["H_img2ground"] = np.round(H, 9).tolist()
    res["H_ground2img"] = np.round(np.linalg.inv(H), 9).tolist()
    if inl.sum() < MIN_POINTS:
        res["reason"] = f"Only {int(inl.sum())} inlier points after RANSAC – add points"
    elif res["max_err_at_30_m"] > MAX_ERR_AT_30:
        res["reason"] = f"Reprojection error {res['max_err_at_30_m']} m at 30 m exceeds {MAX_ERR_AT_30} m"
    else:
        res["accepted"] = True
    return res


def roi_and_monitored(cam, walkable, counting_range=None):
    """Ground VA counting ROI (authored in GIS) and monitored area = ROI ∩ walkable ∩ counting range."""
    d_near, d_far = near_far(cam)
    rng = min(counting_range or cam.get("counting_range_m", 35), d_far, cam.get("range_m", 60))
    ox, oy = cpos(cam)
    roi = sector(ox, oy, cam["azimuth"], cam["fov_deg"] * 0.92, rng).difference(Point(ox, oy).buffer(d_near))
    circle = Point(ox, oy).buffer(rng)
    mon = roi.intersection(walkable).intersection(circle) if walkable is not None and not walkable.is_empty else roi
    return roi, mon, rng


def to_pixels(cam, geom):
    pts = []
    coords = geom.exterior.coords if geom.geom_type == "Polygon" else geom.coords
    for x, y in coords:
        p = project(cam, x, y)
        if p:
            pts.append([round(p[0], 1), round(p[1], 1)])
    return pts


def foot_point_to_ground(cal, bbox):
    """VA detection box [x, y, w, h] (pixels) -> ground foot point (local xy) via the active homography."""
    H = np.asarray(cal["H_img2ground"])
    u, v = bbox[0] + bbox[2] / 2, bbox[1] + bbox[3]
    g = apply(H, [[u, v]])[0]
    return float(g[0]), float(g[1])


def error_radius(cal, cam, x, y):
    ox, oy = cpos(cam)
    d = math.hypot(x - ox, y - oy)
    return round(max(0.5, (cal.get("rmse_m") or 0.3) * max(d, 30) / 30 * 2), 2)


def build_version(cam, gcps, walkable, version, by, counting_range=None, status="Draft"):
    c = compute(cam, gcps)
    roi, mon, rng = roi_and_monitored(cam, walkable, counting_range)
    return {"version": version, "status": status if c["accepted"] else "Rejected" if status == "Approved" else "Draft",
            "created_by": by, "gcps": gcps, "fit": {k: v for k, v in c.items() if k not in ("H_img2ground", "H_ground2img")},
            "accepted": c["accepted"], "reason": c["reason"], "rmse_m": c.get("rmse_m"), "max_err_at_30_m": c.get("max_err_at_30_m"),
            "H_img2ground": c.get("H_img2ground"), "H_ground2img": c.get("H_ground2img"),
            "counting_range_m": round(rng, 1), "roi_ground": gj(roi), "roi_px": to_pixels(cam, roi) if not roi.is_empty and roi.geom_type == "Polygon" else [],
            "monitored": gj(mon) if not mon.is_empty else None, "monitored_area_m2": round(mon.area, 1)}
