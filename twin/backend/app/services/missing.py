"""UC-07 Missing child / lost pilgrim identification and reunification.

The VA partner's face / clothing search is simulated: each case has a hidden ground-truth walk on
the network; cameras whose monitored area the person passed produce true matches, plus decoys.
Matches are suggestions – only a human confirmation counts as a sighting.
"""
import math
import random

import networkx as nx
from shapely.geometry import Point, LineString

from ..geo import gj, to_ll, to_xy
from ..engine import ops
from . import routing

STATUSES = ["Open", "Searching", "Match", "Located", "Reunited", "Closed"]


def _truth_walk(world, case, rnd):
    """Pre-compute the person's (hidden) movement: random walk on the walking network."""
    x, y = case["_ls_x"], case["_ls_y"]
    n = world.nearest_node(x, y)
    t = case["last_seen_tsec"]
    pts = [(t, x, y)]
    prev = None
    speed = rnd.uniform(0.35, 0.6)
    for _ in range(40):
        nbrs = [m for m in world.G.neighbors(n) if world.G.edges[n, m].get("pedestrian", True) and m != prev]
        if not nbrs:
            nbrs = list(world.G.neighbors(n))
        m = rnd.choice(nbrs)
        e = world.G.edges[n, m]
        t += e["length"] / speed + rnd.uniform(30, 240)  # walking + stops
        mx, my = world.node_point(m)
        pts.append((t, mx, my))
        prev, n = n, m
    return pts


def _pos_at(walk, tsec):
    if tsec <= walk[0][0]:
        return walk[0][1], walk[0][2]
    for (t0, x0, y0), (t1, x1, y1) in zip(walk[:-1], walk[1:]):
        if t0 <= tsec <= t1:
            f = (tsec - t0) / max(t1 - t0, 1)
            return x0 + (x1 - x0) * f, y0 + (y1 - y0) * f
    return walk[-1][1], walk[-1][2]


def public(case, role):
    c = {k: v for k, v in case.items() if not k.startswith("_")}
    c["matches"] = [{k: v for k, v in m.items() if not k.startswith("_")} for m in case.get("matches", [])]
    if role not in ("R2", "R6", "R8"):
        c["photo"] = None
        c["name"] = (case.get("name") or "")[:1] + "***"
    return c


def create(world, data, user):
    cid = world.next_id("MP")
    lon, lat = data["last_seen_lon"], data["last_seen_lat"]
    x, y = to_xy(lon, lat)
    mins_ago = float(data.get("minutes_ago", 20))
    case = {"id": cid, "name": data.get("name", "Unknown"), "age": data.get("age"), "gender": data.get("gender"),
            "clothing": data.get("clothing", ""), "language": data.get("language", ""), "description": data.get("description", ""),
            "last_seen_place": data.get("last_seen_place", ""), "last_seen": [lon, lat], "_ls_x": x, "_ls_y": y,
            "last_seen_tsec": world.tsec - int(mins_ago * 60), "last_seen_time": world.tsec_to_iso(world.tsec - int(mins_ago * 60)),
            "photo": data.get("photo"), "reporter": data.get("reporter", ""), "reporter_phone": data.get("reporter_phone", ""),
            "help_desk": data.get("help_desk", "HD-1"), "status": "Open", "created": world.iso(), "created_tsec": world.tsec,
            "window_min": world.settings["missing_person"].get("window_min", 60),
            "matches": [], "sightings": [], "search_area": None, "next_cameras": [], "tasks": [], "linked_desks": [],
            "history": [{"time": world.iso(), "text": f"Case created by {user['id']}"}], "zone_id": world.zone_at(x, y)}
    rnd = random.Random(hash(cid) & 0xffff)
    case["_walk"] = _truth_walk(world, case, rnd)
    world.save("cases", case)
    ops.audit(world, user, "case.create", "case", cid)
    world.log("case", cid, f"Missing person case {cid} opened")
    world.emit("case", {"case": {"id": cid, "status": "Open"}})
    return case


def search_area(world, case):
    """Network walk-time area from the last-seen point: elapsed time × density-adjusted walking speed (P-08)."""
    mp = world.settings["missing_person"]
    elapsed = (world.tsec - case["last_seen_tsec"]) / 60
    minutes = max(3.0, min(elapsed, case.get("window_min", mp.get("window_min", 60)), mp.get("max_area_min", 45)))
    poly, _ = routing.isochrone(world, (case["_ls_x"], case["_ls_y"]), minutes)
    return poly, round(minutes, 1)


def search(world, cid, user):
    case = world.d["cases"][cid]
    if not case.get("id"):
        raise ValueError("No search runs without a case number")
    rnd = random.Random(world.tsec + len(case["matches"]))
    t0 = case["last_seen_tsec"]
    t1 = min(world.tsec, t0 + case["window_min"] * 60)
    area, minutes = search_area(world, case)
    # cameras inside the walk-time area, ranked by the camera adjacency graph (walking time from last seen)
    _, times = routing.times_from(world, (case["_ls_x"], case["_ls_y"]), "walk", responder=False)
    cams = []
    for c in world.d["cameras"].values():
        if c.get("type") == "ANPR" or c.get("planned") or world.cam_mon[c["id"]].is_empty:
            continue
        if not area.intersects(world.cam_mon[c["id"]]):
            continue
        n = world.nearest_node(world.cam_xy[c["id"]].x, world.cam_xy[c["id"]].y)
        cams.append((times.get(n, 1e9), c))
    cams.sort(key=lambda t: t[0])
    cams = [c for _, c in cams]
    case["search_cameras_ranked"] = [{"camera_id": c["id"], "walk_min": round(times.get(world.nearest_node(world.cam_xy[c["id"]].x, world.cam_xy[c["id"]].y), 0) / 60, 1)}
                                     for c in cams[:30]]
    found = []
    seen_keys = {(m["camera_id"], m["tsec"]) for m in case["matches"]}
    for c in cams:
        mon = world.cam_mon[c["id"]]
        hits = []
        for ts in range(int(t0), int(t1), 30):
            px, py = _pos_at(case["_walk"], ts)
            if mon.contains(Point(px, py)):
                hits.append(ts)
        if hits:
            ts = hits[len(hits) // 2]
            if (c["id"], ts) not in seen_keys:
                found.append({"camera_id": c["id"], "tsec": ts, "time": world.tsec_to_iso(ts), "confidence": round(rnd.uniform(0.74, 0.95), 2),
                              "true": True})
    decoys = rnd.sample(cams, min(len(cams), rnd.randint(2, 4))) if cams else []
    for c in decoys:
        ts = rnd.randint(int(t0), max(int(t0) + 1, int(t1)))
        found.append({"camera_id": c["id"], "tsec": ts, "time": world.tsec_to_iso(ts), "confidence": round(rnd.uniform(0.38, 0.66), 2), "true": False})
    for f in found:
        f["id"] = f"{cid}-M{len(case['matches']) + 1:02d}"
        f["status"] = "Suggested"
        f["frame_url"] = f"/api/cameras/{f['camera_id']}/snapshot.svg?case={cid}&t={f['tsec']}&hl={'1' if f['true'] else '0'}"
        f["location"] = world.camera_ll(f["camera_id"])
        f["_true"] = f.pop("true")
        case["matches"].append(f)
    case["matches"].sort(key=lambda m: -m["confidence"])
    case["status"] = "Match" if any(m["status"] in ("Suggested", "Confirmed") for m in case["matches"]) else "Searching"
    case["searched_cameras"] = [c["id"] for c in cams]
    case["walk_area"] = gj(area)
    case["walk_area_min"] = minutes
    if not case["sightings"]:
        case["search_area"] = gj(area)
        case["search_minutes"] = minutes
    case["history"].append({"time": world.iso(), "text": f"Search sent to VA for {len(cams)} cameras inside the {minutes}-min walk-time area "
                                                         f"(window {case['window_min']} min) → {len(found)} results"})
    world.save("cases", case)
    ops.audit(world, user, "case.search", "case", cid, None, {"cameras": len(cams), "results": len(found)})
    return case


def review(world, cid, match_id, decision, user):
    case = world.d["cases"][cid]
    m = next(m for m in case["matches"] if m["id"] == match_id)
    m["status"] = "Confirmed" if decision == "confirm" else "Rejected"
    m["reviewed_by"] = user["id"]
    case["sightings"] = sorted([{"camera_id": x["camera_id"], "time": x["time"], "tsec": x["tsec"], "location": x["location"]}
                                for x in case["matches"] if x["status"] == "Confirmed"], key=lambda s: s["tsec"])
    case["history"].append({"time": world.iso(), "text": f"Match {match_id} {m['status'].lower()} by {user['id']}"})
    _update_search_area(world, case)
    world.save("cases", case)
    ops.audit(world, user, f"case.match.{decision}", "case", cid, None, match_id)
    return case


def _update_search_area(world, case):
    if case["sightings"]:
        last = case["sightings"][-1]
        x, y = world.cam_xy[last["camera_id"]].x, world.cam_xy[last["camera_id"]].y
        mins = max(3.0, min(20.0, (world.tsec - last["tsec"]) / 60))
    else:
        x, y = case["_ls_x"], case["_ls_y"]
        mins = max(3.0, min(20.0, (world.tsec - case["last_seen_tsec"]) / 60))
    poly, reach_nodes = routing.isochrone(world, (x, y), mins, speed_factor=1.0)
    case["search_area"] = gj(poly)
    case["search_minutes"] = round(mins, 1)
    # trail line
    if len(case["sightings"]) >= 1:
        pts = [(case["_ls_x"], case["_ls_y"])] + [(world.cam_xy[s["camera_id"]].x, world.cam_xy[s["camera_id"]].y) for s in case["sightings"]]
        case["trail"] = gj(LineString(pts)) if len(pts) > 1 else None
    # next likely cameras 3–4 min walk ahead (camera adjacency by walk time)
    _, times = routing.times_from(world, (x, y), "walk", responder=False, cutoff=6 * 60)
    nxt = []
    seen = {s["camera_id"] for s in case["sightings"]}
    for c in world.d["cameras"].values():
        if c["id"] in seen or c.get("type") == "ANPR" or c.get("planned"):
            continue
        n = world.nearest_node(world.cam_xy[c["id"]].x, world.cam_xy[c["id"]].y)
        if n in times and 150 <= times[n] <= 260:
            nxt.append({"camera_id": c["id"], "walk_min": round(times[n] / 60, 1), "location": world.camera_ll(c["id"])})
    case["next_cameras"] = sorted(nxt, key=lambda c: c["walk_min"])[:8]


def extend(world, cid, user):
    """No match in the current walk-time area: extend the time window and alert all help desks."""
    case = world.d["cases"][cid]
    case["window_min"] += world.settings["missing_person"].get("extend_min", 15)
    case["history"].append({"time": world.iso(), "text": f"Time window extended to {case['window_min']} min; all help desks alerted"})
    for f in world.d["facilities"].values():
        if f["type"] == "help_desk":
            world.outbox("push", f["name"], f"Lost person {cid}: {case.get('age', '')} y, {case.get('clothing', '')}. Last seen {case['last_seen_place']}", ref=cid)
    world.save("cases", case)
    return search(world, cid, user)


widen = extend


def refresh_areas(world):
    """Search area grows with elapsed time automatically (called by the engine every few minutes)."""
    for case in world.d["cases"].values():
        if case["status"] in ("Located", "Reunited", "Closed") or "_ls_x" not in case:
            continue
        if case["sightings"]:
            _update_search_area(world, case)
        else:
            area, minutes = search_area(world, case)
            case["search_area"] = gj(area)
            case["search_minutes"] = minutes
        world.save("cases", case)


def alert_team(world, cid, user, team_id=None):
    case = world.d["cases"][cid]
    if case["sightings"]:
        last = case["sightings"][-1]
        loc = (world.cam_xy[last["camera_id"]].x, world.cam_xy[last["camera_id"]].y)
    else:
        loc = (case["_ls_x"], case["_ls_y"])
    pseudo_alert = None
    t = ops.create_task(world, pseudo_alert, f"Search for missing person {cid} ({case.get('age', '?')} y, {case.get('clothing', '')})",
                        "Police", "QRT", loc, case_id=cid, extra={"search_area": case.get("search_area"), "photo_ref": f"/api/missing/{cid}/photo",
                                                                  "severity": "High", "photo_required": False})
    t = ops.assign_task(world, t["id"], team_id, user)
    case["tasks"].append(t["id"])
    case["status"] = "Searching" if case["status"] == "Open" else case["status"]
    case["history"].append({"time": world.iso(), "text": f"{t['team_id']} alerted with photo and search area (ETA {t['eta_min']} min)"})
    world.save("cases", case)
    world.outbox("app", "Pushkaralu app (AOI-1)", f"Lost person alert {cid}: please contact the nearest help desk.", ref=cid, template="MT-MISSING")
    return t


def on_task_done(world, task):
    case = world.d["cases"].get(task["case_id"])
    if case and case["status"] not in ("Located", "Reunited", "Closed"):
        case["status"] = "Located"
        case["located_by"] = task["team_id"]
        case["history"].append({"time": world.iso(), "text": f"Located by {task['team_id']} – bring to {case['help_desk']} for identity check"})
        world.save("cases", case)


def set_status(world, cid, status, user, desk=None):
    case = world.d["cases"][cid]
    if status not in STATUSES:
        raise ValueError(status)
    case["status"] = status
    if desk and desk not in case["linked_desks"]:
        case["linked_desks"].append(desk)
    case["history"].append({"time": world.iso(), "text": f"{status} by {user['id']}" + (f" at {desk}" if desk else "")})
    if status in ("Reunited", "Closed"):
        case["photo"] = None
        case["photo_deleted"] = world.iso()
        case["history"].append({"time": world.iso(), "text": "Case photo deleted (retention rule)"})
        if status == "Reunited":
            case["status"] = "Closed"
            case["closed"] = world.iso()
        for tid in case["tasks"]:
            t = world.d["tasks"].get(tid)
            if t and t["status"] != "Done":
                t["status"] = "Done"
                t["note"] = "Case closed"
                world.save("tasks", t)
                tm = world.d["teams"].get(t.get("team_id"))
                if tm:
                    tm["status"] = "available"
                    world.save("teams", tm)
    world.save("cases", case)
    ops.audit(world, user, "case.status", "case", cid, None, status)
    return case


def scene_hits(world, cam_id, tsec):
    """Used by the AI scene describer: is any open case's person visible to this camera now?"""
    out = []
    for c in world.d["cases"].values():
        if c["status"] in ("Closed", "Reunited") or "_walk" not in c:
            continue
        px, py = _pos_at(c["_walk"], tsec)
        if world.cam_mon[cam_id].contains(Point(px, py)):
            out.append(c)
    return out
