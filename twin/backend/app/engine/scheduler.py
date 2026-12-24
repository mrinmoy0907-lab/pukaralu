"""UC-10 Ritual calendar and Sobha Yatra procession intelligence.

Schedule rule (SC-01): at T − N hours before each calendar event the route closures, officer
notifications and VMS messages are activated automatically; officers confirm in the portal.
Processions are tracked on their route by linear referencing (simulated lead-vehicle GPS) with ETA.
"""
from datetime import datetime, timedelta

from ..geo import from_gj, to_ll
from . import ops


def _start(ev):
    return datetime.fromisoformat(ev["start"])


def planned_actions(world, ev):
    acts = []
    route = world.d["procession_routes"].get(ev.get("route_id") or "")
    if ev["actions"].get("close_route") and route:
        acts.append({"type": "closure", "text": f"Close {len(route['closure_edges'])} road/lane segments on {route['name']}",
                     "edges": route["closure_edges"]})
    for who in ev["actions"].get("notify", []):
        acts.append({"type": "notify", "text": f"Notify {who}"})
    if ev["actions"].get("vms_template") and route:
        acts.append({"type": "vms", "text": f"VMS: Maha Pushkara Snanam procession: {route['name']} closed. Use alternate roads."})
    return acts


def trigger(world, ev, user="system (SC-01)", test=False):
    acts = planned_actions(world, ev)
    if test:
        world.log("calendar", ev["id"], f"TEST trigger for {ev['name']}: {len(acts)} actions (no changes made)")
        return {"test": True, "actions": acts}
    route = world.d["procession_routes"].get(ev.get("route_id") or "")
    for a in acts:
        if a["type"] == "closure":
            for eid in a["edges"]:
                world.closures[eid] = f"{ev['id']} procession"
        elif a["type"] == "notify":
            world.outbox("SMS", a["text"][7:], f"{ev['name']}: restrictions active from {world.iso()} – please confirm in portal", ref=ev["id"])
        elif a["type"] == "vms":
            for vid, v in world.d["vms"].items():
                if v["aoi"] == ev["aoi"]:
                    world.outbox("VMS", vid, a["text"][5:], ref=ev["id"], template="MT-CLOSURE")
    ev["status"] = "Restrictions active"
    ev["triggered_tsec"] = world.tsec
    ev["triggered_by"] = user if isinstance(user, str) else user.get("id")
    world.save("calendar", ev)
    zid = "Z-PG" if ev["aoi"] == "AOI-1" else "Z-GD"
    a = ops.create_alert(world, "schedule", f"{ev['name']}: route restrictions activated (T−{ev['t_minus_hours']} h)", "Medium",
                         zone_id=zid, rule_id="SC-01", owner_dept="Police", playbook="PB-CALENDAR",
                         extra={"family": "SC-01", "target": ev["id"], "calendar_id": ev["id"]})
    world.log("calendar", ev["id"], f"Restrictions activated for {ev['name']}")
    world.emit("calendar", {"event": ev})
    return {"test": False, "actions": acts, "alert": a["id"]}


def release(world, ev, user):
    for eid, reason in list(world.closures.items()):
        if reason.startswith(ev["id"]):
            world.closures.pop(eid)
    ev["status"] = "Released"
    ev["released_tsec"] = world.tsec
    for pid in [p for p, pr in world.processions.items() if pr["cal_id"] == ev["id"]]:
        world.processions.pop(pid)
    for vid, v in world.d["vms"].items():
        if v["aoi"] == ev["aoi"]:
            world.outbox("VMS", vid, "", ref=ev["id"], template="clear")
    world.save("calendar", ev)
    ops.audit(world, user, "calendar.release", "calendar", ev["id"])
    world.log("calendar", ev["id"], "Restrictions released; routing back to normal")
    return ev


def tick(world):
    for ev in world.d["calendar"].values():
        st = _start(ev)
        if ev["status"] == "Scheduled" and world.t >= st - timedelta(hours=ev.get("t_minus_hours", 3)):
            trigger(world, ev)
        if ev["status"] in ("Restrictions active",) and ev.get("route_id"):
            route = world.d["procession_routes"][ev["route_id"]]
            for i, off in enumerate(ev.get("procession_start_offsets_min", [])):
                pid = f"{ev['id']}-{i + 1}"
                if pid not in world.processions and world.t >= st + timedelta(minutes=off) and not ev.get(f"done_{i}"):
                    world.processions[pid] = {"id": pid, "cal_id": ev["id"], "route_id": route["id"], "akhara": route["akharas"][i % len(route["akharas"])],
                                              "progress_m": 0.0, "speed_mps": 0.33 + 0.04 * world.rng.random(), "status": "Moving",
                                              "started": world.iso()}
                    world.log("procession", pid, f"{route['akharas'][i % len(route['akharas'])]} started")
    for pid, pr in list(world.processions.items()):
        line = from_gj(world.d["procession_routes"][pr["route_id"]]["geometry"])
        if pr["status"] == "Moving":
            v = pr["speed_mps"] * (0.75 + 0.5 * world.rng.random())
            pr["progress_m"] = min(line.length, pr["progress_m"] + v * 30)
            pr["recent_speed"] = round(v, 2)
            if pr["progress_m"] >= line.length:
                pr["status"] = "Arrived at ghat"
                pr["arrived"] = world.iso()
                world.log("procession", pid, f"{pr['akhara']} arrived at ghat")
        p = line.interpolate(pr["progress_m"])
        pr["x"], pr["y"] = p.x, p.y
        pr["lon"], pr["lat"] = to_ll(p.x, p.y)
        rem = line.length - pr["progress_m"]
        pr["remaining_m"] = round(rem, 0)
        pr["eta_min"] = round(rem / max(pr.get("recent_speed", pr["speed_mps"]), 0.05) / 60, 1) if rem > 0 else 0
        pr["pct"] = round(pr["progress_m"] / line.length * 100, 1)
