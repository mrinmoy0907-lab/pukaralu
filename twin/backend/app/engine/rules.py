"""P-02 multi-tier alert engine: threshold / rise / event / schedule rules with minimum duration,
repeat suppression and de-duplication. Rules are data (editable in Admin ▸ Alert Rules)."""
from shapely.geometry import Point

from ..geo import from_gj
from . import ops

CROWD_RULES = ("CR-01", "CR-02", "CR-03", "CR-04", "CR-05")


def _resolve(world, zid, value):
    if isinstance(value, str) and value.startswith("band:"):
        return world.bands(zid)[value.split(":")[1]]
    return float(value)


def _cmp(op, a, b):
    return {">=": a >= b, ">": a > b, "<=": a <= b, "<": a < b, "==": a == b}.get(op, False)


def _in_scope(world, rule, zid=None, aoi=None):
    sc = rule.get("scope") or {}
    if zid:
        z = world.d["zones"][zid]
        if sc.get("zone_types") and z["type"] not in sc["zone_types"]:
            return False
        if sc.get("zone_ids") and zid not in sc["zone_ids"]:
            return False
        aoi = z["aoi"]
    if sc.get("aoi") and aoi and sc["aoi"] != aoi:
        return False
    return True


def _mode_ok(world, rule):
    m = rule.get("mode", "all")
    return m == "all" or m == world.settings.get("mode", "peak") or (m == "nonpeak" and world.settings.get("mode") == "non-peak")


def plain_language(rule):
    t = rule.get("type")
    dur = rule.get("min_duration_min", 0)
    if t == "threshold":
        v = rule["value"]
        vs = f"the zone's {v.split(':')[1]} band" if isinstance(v, str) and v.startswith("band:") else v
        if rule.get("metric") == "minutes_to_critical":
            return f"Raise a {rule['severity']} pre-alert when the forecast / trend projects the Red band within {vs} min (lasting {dur} min)."
        return f"Raise a {rule['severity']} alert when {rule['metric']} {rule['op']} {vs} for at least {dur} min."
    if t == "rise":
        mv = rule.get("min_value", 0)
        floor = f"the zone's {mv.split(':')[1]} band" if isinstance(mv, str) and mv.startswith("band:") else mv
        return (f"Raise a {rule['severity']} alert when {rule['metric']} rises by ≥ {rule['rise_pct']}% within "
                f"{rule['window_min']} min, only when density ≥ {floor} (absolute floor), lasting {dur} min.")
    if t == "event":
        return f"Raise a {rule['severity']} alert for each '{rule['event_type']}' camera event (duplicates merged within 60 s)."
    if t == "schedule":
        return f"Run calendar actions {rule.get('offset_hours', 3)} h before each ritual event."
    return ""


def _open_alert(world, rule_family, target):
    for a in world.d["alerts"].values():
        if a["status"] in ops.OPEN_STATES and a.get("target") == target and a.get("family") == rule_family:
            return a
    return None


def _fire(world, rule, target, zid, value, x=None, y=None, label=None):
    family = "crowd" if rule["id"] in CROWD_RULES else rule["id"]
    existing = _open_alert(world, family, target)
    if existing:
        if rule["id"] not in existing.get("rules_fired", []):
            existing.setdefault("rules_fired", []).append(rule["id"])
            ops._hist(world, existing, "system", "Rule", f"{rule['id']} {rule['name']} also fired (value {value})")
            world.save("alerts", existing)
        _maybe_upgrade(world, existing, zid, value)
        return existing
    key = (rule["id"], target)
    if world.suppress_until.get(key, -1) > world.tsec:
        return None
    sev = rule["severity"]
    atype = "crowd" if family == "crowd" else rule.get("metric", rule["id"])
    zname = world.d["zones"][zid]["name"] if zid else (label or target)
    title = {"CR-01": f"Density above High band at {zname}",
             "CR-02": f"Fast rise in crowd at {zname}",
             "CR-03": f"Bottleneck / counter-flow at {zname}",
             "CR-04": f"Pre-alert: {zname} projected to reach Red band ({label})"}.get(rule["id"], f"{rule['name']} – {label or zname}")
    if zid and family == "crowd" and value >= world.bands(zid)["critical"] and rule["metric"] == "density":
        sev = "Critical"
    extra = {"family": family, "target": target, "rules_fired": [rule["id"]], "metrics": {"value": round(value, 2)}}
    if family == "crowd" and zid:
        st = world.zone_state[zid]
        extra["metrics"].update({"density": round(st["smoothed"], 2), "trend10_pct": round(st["trend10"], 0),
                                 "count": st["count"], "coverage": st["coverage"], "low_confidence": st.get("low_conf", False)})
        if rule["id"] == "CR-04":
            sev = "Medium"
        if st.get("forecast"):
            extra["forecast"] = st["forecast"]
        cams = [c for c in world.d["cameras"].values() if c.get("zone_id") == zid]
        if cams:
            extra["camera_id"] = cams[0]["id"]
    a = ops.create_alert(world, atype, title, sev, zone_id=zid, x=x, y=y, rule_id=rule["id"], owner_dept=rule.get("owner"),
                         playbook=rule.get("playbook"), extra=extra)
    world.suppress_until[key] = world.tsec + 300
    return a


def _maybe_upgrade(world, a, zid, value):
    if zid and a["type"] == "crowd":
        cls = world.zone_state[zid]["cls"]
        if cls == "Critical" and a["severity"] != "Critical":
            a["severity"] = "Critical"
            ops._hist(world, a, "system", "Severity", "Upgraded to Critical (density in Critical band)")
            world.save("alerts", a)
            world.emit("alert_update", {"alert": ops.summary(a), "sound": True})


def _check(world, rule, target, cond, value, zid=None, x=None, y=None, label=None):
    key = (rule["id"], target)
    if cond:
        since = world.cond_since.setdefault(key, world.tsec)
        if (world.tsec - since) / 60 >= rule.get("min_duration_min", 0):
            _fire(world, rule, target, zid, value, x, y, label)
    else:
        world.cond_since.pop(key, None)


def evaluate(world):
    rules = [r for r in world.d["rules"].values() if r.get("active") and _mode_ok(world, r)]
    for r in rules:
        t, m = r["type"], r.get("metric")
        if t == "threshold" and m in ("density", "flow_conflict"):
            for zid, st in world.zone_state.items():
                if not _in_scope(world, r, zid) or st["stale"]:
                    continue
                val = st["smoothed"] if m == "density" else st["flow_conflict"]
                cond = _cmp(r["op"], val, _resolve(world, zid, r["value"]))
                if cond and r.get("min_density"):
                    cond = st["smoothed"] >= _resolve(world, zid, r["min_density"])
                _check(world, r, zid, cond, val if m == "density" else st["smoothed"], zid)
        elif t == "rise":
            win = r.get("window_min", 10) * 60
            for zid, st in world.zone_state.items():
                if not _in_scope(world, r, zid) or st["stale"]:
                    continue
                past = next((v for ts, v in reversed(st["hist"]) if ts <= world.tsec - win), None)
                if past is None or past <= 0.05:
                    _check(world, r, zid, False, 0, zid)
                    continue
                rise = (st["smoothed"] - past) / past * 100
                cond = rise >= r.get("rise_pct", 50) and st["smoothed"] >= _resolve(world, zid, r.get("min_value", 0))
                _check(world, r, zid, cond, st["smoothed"], zid)
        elif t == "threshold" and m == "minutes_to_critical":
            # pre-alert: forecast / trend projects the Red (Critical) band within N minutes
            for zid, st in world.zone_state.items():
                if not _in_scope(world, r, zid) or st["stale"]:
                    continue
                ttc = (st.get("forecast") or {}).get("time_to_critical_min")
                cond = ttc is not None and 0 < ttc and _cmp(r["op"], ttc, float(r["value"])) and st["cls"] != "Critical"
                _check(world, r, zid, cond, st["smoothed"], zid, label=f"critical in ≈{ttc} min")
        elif t == "threshold" and m == "queue_pct":
            # lanes fill from the temple end, so full front segments are a normal packed queue; overflow is the
            # ENTRY segment reaching the limit (queue backed up to the entry, people bunching outside it)
            segs = sorted(world.d["queue_segments"].values(), key=lambda q: q["order"])
            if segs and segs[0]["id"] in world.queue_state:
                g, q = segs[0], world.queue_state[segs[0]["id"]]
                p = from_gj(g["geometry"]).interpolate(0.5, normalized=True)
                out = q.get("outside", 0)
                _check(world, r, g["id"], _cmp(r["op"], q["pct"], float(r["value"])), q["pct"], "Z-GQ", p.x, p.y,
                       label=f"queue backed up to the entry ({g['name']} {q['pct']:.0f}%" + (f", {out} waiting outside" if out else "")
                             + ") – open holding lane H-K1 / meter entry G-T2")
        elif t == "threshold" and m == "local_density":
            # hotspot: one camera view above the limit even when the zone average is lower
            for zid, st in world.zone_state.items():
                if not _in_scope(world, r, zid) or st["stale"]:
                    continue
                v = st.get("local_max") or 0.0
                cond = _cmp(r["op"], v, _resolve(world, zid, r["value"]))
                _check(world, r, zid, cond, v, zid, label=f"hotspot {v:.1f} p/m² in view of {st.get('local_cam')} (zone average {st['smoothed']:.1f})" if cond else None)
        elif t == "threshold" and m == "flow_reversal":
            for zid, st in world.zone_state.items():
                if not _in_scope(world, r, zid) or st["stale"]:
                    continue
                cond = bool(st.get("flow_reversed"))
                _check(world, r, zid, cond, st.get("flow_vs_expected"), zid,
                       label=f"people walking away from the ghat ({st.get('flow_vs_expected', 0):.0f}° from the usual direction, "
                             f"{int(st.get('flow_R', 0) * 100)}% moving together)" if cond else None)
        elif t == "threshold" and m == "queue_full_min":
            # pre-alert: at the current arrival and darshan rates the lanes fill within N minutes
            qm = getattr(world, "queue_metrics", {}) or {}
            ttf = qm.get("time_to_full_min")
            g = world.d["gates"].get("G-T2")
            p = from_gj(g["geometry"]) if g else None
            cond = ttf is not None and 0 < ttf and _cmp(r["op"], ttf, float(r["value"]))
            _check(world, r, "QUEUE", cond, ttf, "Z-GQ", p.x if p else None, p.y if p else None,
                   label=f"Darshan queue full in ≈{ttf:.0f} min (arrivals {qm.get('arrivals_pm', 0):.0f}/min vs darshan {qm.get('darshan_pm', 0):.0f}/min)" if ttf else None)
        elif t == "threshold" and m == "speed_ratio":
            if world.feeds.get("ITMS", {}).get("status") == "Stale":
                continue
            for eid, ratio in world.road_ratio.items():
                e = world.edges[eid]
                if e["kind"] == "highway" or eid in world.closures:
                    world.cond_since.pop((r["id"], eid), None)
                    continue
                mid = world.edge_line[eid].interpolate(0.5, normalized=True)
                _check(world, r, eid, _cmp(r["op"], ratio, float(r["value"])), ratio, None, mid.x, mid.y,
                       label=f"{e['name']} ({eid}) speed {ratio * 100:.0f}% of free-flow")
        elif t == "threshold" and m == "parking_pct":
            for pid, occ in world.parking_occ.items():
                p = world.d["parking"][pid]
                pct = occ / p["capacity"] * 100
                c = from_gj(p["geometry"]).centroid
                _check(world, r, pid, _cmp(r["op"], pct, float(r["value"])), pct, None, c.x, c.y, label=f"{p['name']} {pct:.0f}% full")
        elif t == "threshold" and m == "holding_pct":
            for hid, occ in world.holding_occ.items():
                z = world.d["zones"][hid]
                cap = z.get("capacity") or z["net_area_m2"] * world.settings["safe_density"]["holding"]
                pct = occ / cap * 100
                nxt = next((h for h in world.holding_occ if h != hid and world.d["zones"][h]["aoi"] == z["aoi"]), None)
                _check(world, r, hid, _cmp(r["op"], pct, float(r["value"])), pct, hid,
                       label=f"{z['name']} {pct:.0f}% full – suggest {nxt or 'next holding area'}")
        elif t == "threshold" and m == "river_level":
            x, y = world.zone_center("Z-PG")
            _check(world, r, "river", _cmp(r["op"], world.river_level, float(r["value"])), world.river_level, "Z-PG", x, y,
                   label=f"Godavari at {world.river_level:.2f} m")


def locate_event(world, ev, cam):
    """Event location, best first: ground position sent by VA → foot point of the detection box projected with
    the camera's P-09 homography (with error radius) → camera's calibrated monitored area → camera position."""
    from ..geo import to_xy
    from ..services import calibration as calib
    if ev.get("x") is not None:
        return ev["x"], ev["y"], "twin internal", None
    g = ev.get("ground_xy") or ([ev["lon"], ev["lat"]] if ev.get("lon") is not None else None)
    if g:
        x, y = to_xy(*g)
        return x, y, "ground position from VA", 1.0
    if cam:
        cal = world.d["calibrations"].get(cam["id"])
        ver = next((v for v in (cal or {}).get("versions", []) if v["version"] == (cal or {}).get("active_version")), None)
        box = ev.get("bbox") or ([ev["foot_point_px"][0], ev["foot_point_px"][1], 0, 0] if ev.get("foot_point_px") else None)
        if box and ver and ver.get("H_img2ground") and cam.get("on_preset", True):
            x, y = calib.foot_point_to_ground(ver, box)
            c2 = dict(cam, _x=world.cam_xy[cam["id"]].x, _y=world.cam_xy[cam["id"]].y)
            if Point(x, y).distance(world.cam_xy[cam["id"]]) < 200:
                return x, y, f"foot point via P-09 homography v{ver['version']}", calib.error_radius(ver, c2, x, y)
        mon = world.cam_mon.get(cam["id"])
        if mon is not None and not mon.is_empty:
            c = mon.representative_point()
            return c.x, c.y, "camera monitored area (no calibrated foot point)", round(max(5.0, (mon.area ** 0.5) / 2), 1)
        p = world.cam_xy[cam["id"]]
        return p.x, p.y, "camera position (uncalibrated)", 25.0
    return None, None, None, None


def on_event(world, ev):
    """VA event ingest → located, de-duplicated, routed alert (UC-12)."""
    etype = ev["event_type"]
    rule = next((r for r in world.d["rules"].values() if r.get("type") == "event" and r.get("event_type") == etype and r.get("active")), None)
    if rule is None:
        return None
    cam = world.d["cameras"].get(ev.get("camera_id") or "")
    x, y, method, err_r = locate_event(world, ev, cam)
    if x is None:
        return None
    zid = world.zone_at(x, y)
    # de-duplicate repeats from the same camera within the window
    window = world.settings.get("dedup_seconds", 60)
    key = (ev.get("camera_id"), etype)
    last = world.last_event_alert.get(key)
    if last and world.tsec - last[1] <= window:
        a = world.d["alerts"].get(last[0])
        if a and a["status"] in ops.OPEN_STATES:
            a["count"] = a.get("count", 1) + 1
            world.last_event_alert[key] = (a["id"], world.tsec)
            world.save("alerts", a)
            world.emit("alert_update", {"alert": ops.summary(a)})
            return a
    sev = rule["severity"]
    danger = world.in_danger_strip(x, y)
    if rule.get("danger_zone_upgrade") and danger:
        sev = ops.sev_up(sev)
    rt = {r["id"]: r["dept"] for r in world.d["routing_table"].values()}
    dept = rt.get(etype, rule.get("owner"))
    labels = {"overcrowd": "Overcrowding (camera region)", "intrusion": "Intrusion", "violence": "Violence", "fire_smoke": "Fire / smoke",
              "camera_health": "Camera tampering", "queue": "Queue over limit", "water_level": "Water level alarm", "fall": "Person fall", "women_safety": "Woman hailing / isolation", "loitering": "Loitering",
              "abandoned_object": "Abandoned object", "watchlist_match": "Watch-list match", "vehicle_intrusion": "Vehicle in pedestrian zone",
              "field_report": "Field report", "crowd": "Crowd", "weapon": "Weapon seen", "traffic_jam": "Traffic jam"}
    zname = world.d["zones"][zid]["name"] if zid else "road"
    title = f"{labels.get(etype, etype)} at {zname}" + (" (water edge)" if danger else "")
    if ev.get("title"):
        title = ev["title"]
    extra = {"family": rule["id"], "target": f"{ev.get('camera_id')}:{world.tsec}", "confidence": ev.get("confidence"),
             "snapshot_url": ev.get("snapshot_url") or (f"/api/cameras/{cam['id']}/snapshot.svg?event={etype}&t={world.tsec}" if cam else None),
             "restricted": bool(rule.get("restricted")), "water_edge": danger, "event": {k: v for k, v in ev.items() if k not in ("x", "y")},
             "camera_id": ev.get("camera_id"), "location_method": method, "error_radius_m": err_r}
    a = ops.create_alert(world, etype, title, sev, zone_id=zid, x=x, y=y, rule_id=rule["id"],
                         owner_dept=dept, playbook=rule.get("playbook"), extra=extra, user=ev.get("user", "system"))
    world.last_event_alert[key] = (a["id"], world.tsec)
    return a
