"""P-03 Live crowd density and heatmap (FRS v2.3).

VA crowd message per camera (agreed schema) → the camera's calibrated monitored area from P-09
(ground projection of the VA counting ROI ∩ walkable area ∩ effective counting range; never the
viewshed) → density per camera (count ÷ monitored m²) → grid inside each monitored area, masked to
walkable ground (flat + dry steps), overlaps counted once (density averaged in the overlap only) →
heat surface (no colour on river or roofs) → zone people = Σ density × cell area over the union,
zone density = people ÷ covered area, coverage %, low-confidence flag below the coverage floor,
class, 10-min trend, flow-direction conflict → map, alert engine, forecast and routing edge costs.
"""
import math

import numpy as np

from .world import GRID_M

from ..geo import to_xy

REQUIRED = ("camera_id", "time", "event_type")


def validate(msg):
    missing = [k for k in REQUIRED if k not in msg]
    if missing:
        raise ValueError(f"Missing fields: {missing}")
    if msg["event_type"] == "crowd" and msg.get("count") is None and msg.get("density") is None:
        raise ValueError("crowd message needs count or density")


def ingest_crowd(world, msg):
    validate(msg)
    cid = msg["camera_id"]
    if cid not in world.cam_state:
        raise KeyError(f"Unknown camera {cid}")
    cam = world.d["cameras"][cid]
    area = max(cam.get("monitored_area_m2") or 1.0, 1.0)
    st = world.cam_state[cid]
    st["count"] = int(msg.get("count") if msg.get("count") is not None else msg["density"] * area)
    st["density"] = float(msg["density"]) if msg.get("density") is not None else st["count"] / area
    st["dir"] = float(msg.get("direction_deg") or 0.0)
    st["spread"] = float(msg.get("direction_spread") or 0.2)
    st["last"] = world.tsec
    st["msgs"] += 1
    st["source"] = msg.get("source") or "VA"
    st["spread_measured"] = bool(msg.get("spread_measured"))
    pts = msg.get("ground_points")
    if pts is not None:           # VA / video sent ground positions → density follows where people stand
        st["points"] = [p for p in pts if isinstance(p, (list, tuple)) and len(p) == 2][:4000]
        st["pt_w"] = float(msg.get("point_weight") or 1.0)          # people per point (simulated walkers)
        st["count"] = int(len(st["points"]) * st["pt_w"])
        st["density"] = st["count"] / area
        if st["points"]:
            xs, ys = to_xy(np.array([p[0] for p in st["points"]]), np.array([p[1] for p in st["points"]]))
            st["pts_xy"] = np.c_[xs, ys]
        else:
            st["pts_xy"] = np.zeros((0, 2))
    else:
        st.pop("points", None)
        st.pop("pts_xy", None)


def ingest_tripwire(world, msg):
    """VA line-crossing counts at a gate / queue-exit tripwire (IF-05)."""
    gid = msg.get("gate_id") or next((g["id"] for g in world.d["gates"].values()
                                      if (g.get("tripwire") or {}).get("camera_id") == msg.get("camera_id")), None)
    if gid not in world.gate_flow:
        raise KeyError(f"No tripwire for {msg.get('camera_id')}")
    f = world.gate_flow[gid]
    period = float(msg.get("period_s", 30)) / 60
    cin, cout = int(msg.get("count_in", 0)), int(msg.get("count_out", 0))
    f["in_pm"] = round(0.6 * f["in_pm"] + 0.4 * cin / period, 1)
    f["out_pm"] = round(0.6 * f["out_pm"] + 0.4 * cout / period, 1)
    f["net_pm"] = round(f["in_pm"] - f["out_pm"], 1)
    f["in_total"] += cin
    f["out_total"] += cout


def aggregate(world):
    stale_after = world.settings.get("stale_factor", 2) * 30
    fresh = {cid for cid, st in world.cam_state.items()
             if st["last"] is not None and world.tsec - st["last"] <= stale_after and world.d["cameras"][cid].get("status") != "offline"}
    heat = []
    floor = world.settings.get("coverage_floor_pct", 50)
    for zid, g in world.grid.items():
        zs = world.zone_state[zid]
        n = len(g["x"])
        if n == 0:
            continue
        g["vals"] = np.full(n, np.nan)
        ssum = np.zeros(n)
        cnt = np.zeros(n)
        vx = vy = wsum = 0.0
        spread_w = spread_sum = 0.0
        zs["local_max"], zs["local_cam"] = 0.0, None        # worst camera view of the zone (hotspot)
        for cid, mask in g["cover"]:
            if cid not in fresh:
                continue
            cd = world.cam_state[cid]["density"]
            if cd > zs["local_max"] and (world.d["cameras"][cid].get("monitored_area_m2") or 0) >= 150:
                zs["local_max"], zs["local_cam"] = round(cd, 2), cid
            pxy = world.cam_state[cid].get("pts_xy")
            if pxy is not None:
                d = np.zeros(n)
                d[mask] = _kde(g["x"][mask], g["y"][mask], pxy) * world.cam_state[cid].get("pt_w", 1.0)
            else:
                d = world.cam_state[cid]["density"]
            ssum += mask * d
            cnt += mask
            w = world.cam_state[cid]["count"] + 1
            a = math.radians(world.cam_state[cid]["dir"])
            vx += w * math.sin(a)
            vy += w * math.cos(a)
            wsum += w
            if world.cam_state[cid].get("spread_measured"):
                spread_sum += w * world.cam_state[cid]["spread"]
                spread_w += w
        covered = cnt > 0
        cov = float(covered.mean())
        zs["coverage"] = round(cov * 100, 1)
        zs["low_conf"] = zs["coverage"] < floor
        zs["covered_m2"] = round(float(covered.sum()) * GRID_M ** 2, 0)
        if not covered.any():
            if zs["last_update"] is None or world.tsec - zs["last_update"] > stale_after:
                zs["stale"] = True
            continue
        vals = ssum[covered] / cnt[covered]
        g["vals"][covered] = vals
        dens = float(vals.mean())            # = Σ(density × cell area) over the union ÷ covered area
        zs["density"] = dens
        zs["smoothed"] = dens if zs["last_update"] is None else 0.5 * dens + 0.5 * zs["smoothed"]
        z = world.d["zones"][zid]
        zs["count"] = int(zs["smoothed"] * (z.get("net_area_m2", 0) + z.get("step_area_m2", 0)))
        zs["cls"] = world.classify(zid, zs["smoothed"])
        zs["stale"] = False
        zs["last_update"] = world.tsec
        # counter-flow: measured mixing of directions inside each camera view when the feed reports it (walkers,
        # tracked video); otherwise cameras of the zone pointing opposite ways (legacy VA heuristic)
        zs["flow_conflict"] = (round(spread_sum / spread_w, 2) if spread_w > 0 else
                               round(1 - math.hypot(vx, vy) / wsum, 2) if wsum > 0 else 0.0)
        _flow_direction(world, zid, zs, vx, vy, wsum)
        zs["hist"].append((world.tsec, round(zs["smoothed"], 3)))
        past = next((v for ts, v in reversed(zs["hist"]) if ts <= world.tsec - 600), None)
        zs["trend10"] = ((zs["smoothed"] - past) / past * 100) if past and past > 0.05 else 0.0
        # heat surface: per grid value shaped by water-edge proximity, normalised to keep the zone mean
        # (cells measured from detected positions keep their own shape)
        ew = g["edge_w"][covered]
        shaped = vals * ew / max(ew.mean(), 1e-6)
        point_cells = np.zeros(n, bool)
        for cid, mask in g["cover"]:
            if cid in fresh and world.cam_state[cid].get("pts_xy") is not None:
                point_cells |= mask
        shaped = np.where(point_cells[covered], vals, shaped)
        lon = g["lon"][covered]
        lat = g["lat"][covered]
        for i in range(len(shaped)):
            heat.append((float(lon[i]), float(lat[i]), round(float(shaped[i]), 2)))
    world.heat = heat
    world.people = [p for cid, st in world.cam_state.items() if cid in fresh for p in (st.get("points") or [])][:3000]
    _fill_whole_area(world)
    _edge_density(world)


REVERSAL_R = 0.55          # how aligned the movement must be (0 = every direction, 1 = all the same way)
REVERSAL_DEG = 120         # how far from the expected direction (towards the ghat / temple) counts as reversed


def _angle(a, b):
    return abs((a - b + 180) % 360 - 180)


def _flow_direction(world, zid, zs, vx, vy, wsum):
    """Prevailing walking direction of the zone and reversal detection.

    Expected direction = towards the ghat / water / temple (world.zone_flow). Reversed = most people now move
    the opposite way (aligned within REVERSAL_R, > REVERSAL_DEG from expected) while 5-15 min ago they were
    clearly heading to it. A steady exodus after the dip is not a reversal: its baseline was not ghat-bound."""
    hist = zs.setdefault("flow_hist", [])
    if wsum <= 0:
        zs["flow_reversed"] = False
        return
    d = math.degrees(math.atan2(vx, vy)) % 360
    r = math.hypot(vx, vy) / wsum
    exp = world.zone_flow.get(zid, d)
    zs["flow_dir"], zs["flow_R"], zs["flow_vs_expected"] = round(d, 0), round(r, 2), round(_angle(d, exp), 0)
    hist.append((world.tsec, d, r))
    del hist[:-60]
    base = [(dd, rr) for t, dd, rr in hist if world.tsec - 900 <= t <= world.tsec - 300]
    if len(base) < 4:
        zs["flow_reversed"] = False
        return
    bx = sum(rr * math.sin(math.radians(dd)) for dd, rr in base) / len(base)
    by = sum(rr * math.cos(math.radians(dd)) for dd, rr in base) / len(base)
    b_dir, b_r = math.degrees(math.atan2(bx, by)) % 360, math.hypot(bx, by)
    was_towards = b_r >= 0.25 and _angle(b_dir, exp) <= 80        # before: clearly heading to the ghat / temple (riverfront ghats: people also walk along the bank)
    # and it is sudden: 1.5-6 min ago people were still heading in (a gradual exodus has turned well before);
    # a long riverfront ghat (300-400 m) takes a few minutes to turn round as a whole
    rec = [(dd, rr) for t, dd, rr in hist if world.tsec - 360 <= t <= world.tsec - 90]
    if rec:
        rx = sum(rr * math.sin(math.radians(dd)) for dd, rr in rec) / len(rec)
        ry = sum(rr * math.cos(math.radians(dd)) for dd, rr in rec) / len(rec)
        was_towards = was_towards and _angle(math.degrees(math.atan2(rx, ry)) % 360, exp) <= 90 and math.hypot(rx, ry) >= 0.2
    zs["flow_reversed"] = bool(r >= REVERSAL_R and _angle(d, exp) >= REVERSAL_DEG and was_towards
                               and zs.get("count", 0) >= world.settings.get("reversal_min_people", 80))


KDE_SIGMA_M = 3.0


def _kde(x, y, pts):
    """People per m² at (x, y) from detected ground positions: each person spread as a 3 m Gaussian (position error)."""
    if len(pts) == 0 or len(x) == 0:
        return np.zeros(len(x))
    d2 = (x[:, None] - pts[None, :, 0]) ** 2 + (y[:, None] - pts[None, :, 1]) ** 2
    return np.exp(-d2 / (2 * KDE_SIGMA_M ** 2)).sum(axis=1) / (2 * math.pi * KDE_SIGMA_M ** 2)


FILL_RADIUS_M = 250.0     # measured cells further away than this do not inform an estimate
FILL_LENGTH_M = 40.0      # confidence halves about every 28 m away from the nearest measured cell


def _fill_whole_area(world):
    """Density for the whole walkable area, not only what cameras see.

    Each unseen cell = inverse-distance weighting of the nearest measured cells, blended with a prior by how far
    the nearest measurement is (confidence = exp(−distance / 40 m)). The prior is the zone's own measured mean
    when part of the zone is seen, else the distance-weighted mean of measured zones in the same area. Estimated
    cells are kept apart from measured ones: they are shown as 'estimated' and never raise alerts."""
    from scipy.spatial import cKDTree
    est_heat = []
    by_aoi = {}
    for zid, g in world.grid.items():
        if len(g["x"]):
            by_aoi.setdefault(world.d["zones"][zid]["aoi"], []).append(zid)
    for aoi, zids in by_aoi.items():
        mx, my, mv = [], [], []
        for zid in zids:
            g = world.grid[zid]
            ok = ~np.isnan(g["vals"])
            if ok.any() and not world.zone_state[zid]["stale"]:
                mx.append(g["x"][ok]); my.append(g["y"][ok]); mv.append(g["vals"][ok])
        if not mx:
            for zid in zids:
                world.zone_state[zid]["est"] = None
            continue
        mx, my, mv = np.concatenate(mx), np.concatenate(my), np.concatenate(mv)
        tree = cKDTree(np.c_[mx, my])
        k = min(8, len(mv))
        for zid in zids:
            g, zs = world.grid[zid], world.zone_state[zid]
            vals = g["vals"]
            unc = np.isnan(vals) if not zs["stale"] else np.ones(len(vals), bool)
            seen = ~unc
            if seen.any():
                prior = float(vals[seen].mean())
            else:
                c = world.zone_geom[zid].centroid
                d, j = tree.query([c.x, c.y], k=min(32, len(mv)))
                wgt = 1 / np.maximum(np.atleast_1d(d), 30.0) ** 2
                prior = float((wgt * mv[np.atleast_1d(j)]).sum() / wgt.sum())
            est = vals.copy()
            conf = np.where(seen, 1.0, 0.0)
            if unc.any():
                d, j = tree.query(np.c_[g["x"][unc], g["y"][unc]], k=list(range(1, k + 1)), distance_upper_bound=FILL_RADIUS_M)
                valid = np.isfinite(d)
                wgt = np.where(valid, 1 / np.maximum(d, GRID_M) ** 2, 0.0)
                vv = np.where(valid, mv[np.minimum(j, len(mv) - 1)], 0.0)
                ws = wgt.sum(axis=1)
                idw = np.where(ws > 0, (wgt * vv).sum(axis=1) / np.maximum(ws, 1e-12), prior)
                a = np.where(valid[:, 0], np.exp(-d[:, 0] / FILL_LENGTH_M), 0.0)
                est[unc] = a * idw + (1 - a) * prior
                conf[unc] = a
                lon, lat, eu = g["lon"][unc], g["lat"][unc], est[unc]
                for i in np.nonzero(eu > 0.03)[0]:
                    est_heat.append((float(lon[i]), float(lat[i]), round(float(eu[i]), 2), round(float(a[i]), 2)))
            g["est"], g["conf"] = est, conf
            z = world.d["zones"][zid]
            area = z.get("net_area_m2", 0) + z.get("step_area_m2", 0)
            zd = float(est.mean())
            zs["est"] = {"density": round(zd, 3), "people": int(zd * area), "measured_pct": round(float(seen.mean()) * 100, 1),
                         "confidence": round(float(conf.mean()), 2), "cls": world.classify(zid, zd), "only_estimated": not seen.any()}
    world.heat_est = est_heat


def _edge_density(world):
    """P-08: each walking edge takes the density of the grid cells it crosses; uncovered → zone value, low confidence."""
    out = {}
    for eid, samples in getattr(world, "edge_samples", {}).items():
        vals = [world.grid[z]["vals"][i] for z, i in samples if z in world.grid and i < len(world.grid[z]["vals"])]
        vals = [v for v in vals if v == v]
        if vals:
            out[eid] = (sum(vals) / len(vals), False)
        else:
            zid = world.edges[eid].get("zone_id")
            out[eid] = (world.zone_state[zid]["smoothed"] if zid in world.zone_state else 0.3, True)
    world.edge_density = out


def apply_feed_staleness(world):
    if world.feeds.get("VA-CROWD", {}).get("status") == "Stale":
        for zs in world.zone_state.values():
            zs["stale"] = True
