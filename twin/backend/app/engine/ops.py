"""P-04 Alert → playbook → task lifecycle, diversions (UC-06), medical response (UC-08) and field
movement. All state transitions are recorded in the alert history, the event log and the audit log."""
import copy
import math

import shapely

from shapely.geometry import Point, LineString

from .. import db
from ..geo import gj, from_gj, to_ll, to_xy
from . import dynamics
from ..services import routing

OPEN_STATES = ("Detected", "Assigned", "Responding", "Resolved")
SEV = ["Low", "Medium", "High", "Critical"]


def sev_up(s):
    return SEV[min(SEV.index(s) + 1, len(SEV) - 1)]


def _hist(world, alert, user, action, text):
    alert.setdefault("history", []).append({"tsec": world.tsec, "time": world.iso(), "user": user, "action": action, "text": text})
    world.log("alert", alert["id"], f"{action}: {text}", {"status": alert["status"], "user": user})


def audit(world, user, action, entity, ref, before=None, after=None):
    db.write_audit(world.tsec, user.get("id") if isinstance(user, dict) else user,
                   user.get("role") if isinstance(user, dict) else "SYS", action, entity, ref, before, after)


def uname(user):
    return user.get("id") if isinstance(user, dict) else str(user)


# ------------------------------------------------------------------------------------------ alerts
def create_alert(world, atype, title, severity, zone_id=None, x=None, y=None, rule_id=None, owner_dept=None,
                 playbook=None, camera_id=None, extra=None, user="system"):
    if x is None and zone_id:
        x, y = world.zone_center(zone_id)
    if owner_dept in (None, "zone") and zone_id:
        owner_dept = world.d["zones"][zone_id]["owner_dept"]
    aid = world.next_id("AL")
    lon, lat = to_ll(x, y) if x is not None else (None, None)
    a = {"id": aid, "type": atype, "title": title, "severity": severity, "status": "Detected", "zone_id": zone_id,
         "camera_id": camera_id, "location": [round(lon, 6), round(lat, 6)] if lon is not None else None, "x": x, "y": y,
         "rule_id": rule_id, "owner_dept": owner_dept, "playbook": playbook, "created_tsec": world.tsec, "created": world.iso(),
         "ack_tsec": None, "resolved_tsec": None, "closed_tsec": None, "escalation_level": 0, "count": 1, "tasks": [],
         "options_sim": None, "chosen_option": None, "diversion_id": None, "normal_since": None, "history": [],
         "confirmed": None, "corridor": None, "restricted": False, "source": "SIM" if user == "system" else "user"}
    if extra:
        a.update(extra)
    _hist(world, a, user, "Detected", f"{title} (severity {severity}, owner {owner_dept or '—'})")
    world.save("alerts", a)
    world.emit("alert_new", {"alert": summary(a), "sound": severity in ("High", "Critical")})
    world.outbox("push", "Control room", f"[{severity}] {title}", ref=aid)
    return a


def summary(a):
    keys = ["id", "type", "title", "severity", "status", "zone_id", "camera_id", "location", "owner_dept", "created",
            "created_tsec", "count", "escalation_level", "restricted", "rule_id", "confirmed"]
    return {k: a.get(k) for k in keys}


def get_alert(world, aid):
    a = world.d["alerts"].get(aid)
    if not a:
        raise KeyError(f"Alert {aid} not found")
    return a


def acknowledge(world, aid, user):
    a = get_alert(world, aid)
    if not a.get("owner_dept"):
        raise ValueError("Alert has no owner department – set an owner before assigning (P-04 rule)")
    if a["status"] != "Detected":
        return a
    before = a["status"]
    a["status"] = "Assigned"
    a["ack_tsec"] = world.tsec
    a["ack_by"] = uname(user)
    _hist(world, a, uname(user), "Acknowledged", f"Assigned to {a['owner_dept']}; escalation timer stopped")
    world.save("alerts", a)
    audit(world, user, "alert.acknowledge", "alert", aid, before, a["status"])
    world.emit("alert_update", {"alert": summary(a)})
    return a


def set_owner(world, aid, dept, user):
    a = get_alert(world, aid)
    before = a.get("owner_dept")
    a["owner_dept"] = dept
    _hist(world, a, uname(user), "Owner changed", f"{before} → {dept}")
    world.save("alerts", a)
    audit(world, user, "alert.owner", "alert", aid, before, dept)
    return a


def dismiss(world, aid, reason, user):
    if reason not in ("false alarm", "duplicate", "test"):
        raise ValueError("Dismiss requires a reason: false alarm, duplicate or test")
    a = get_alert(world, aid)
    before = a["status"]
    a["status"] = "Dismissed"
    a["dismiss_reason"] = reason
    a["closed_tsec"] = world.tsec
    _hist(world, a, uname(user), "Dismissed", reason)
    if a.get("camera_id") and reason == "false alarm":
        c = world.d["counters"].get("false_alarms", {"id": "false_alarms", "by_camera": {}})
        c["by_camera"][a["camera_id"]] = c["by_camera"].get(a["camera_id"], 0) + 1
        world.save("counters", c)
    _release_effects(world, a)
    world.save("alerts", a)
    audit(world, user, "alert.dismiss", "alert", aid, before, {"status": "Dismissed", "reason": reason})
    world.emit("alert_update", {"alert": summary(a)})
    return a


def close(world, aid, user, reason=None):
    a = get_alert(world, aid)
    if a["status"] not in ("Resolved",) and not reason:
        raise ValueError("Alert can close only when resolved and zone is normal, or with an operator reason")
    before = a["status"]
    a["status"] = "Closed"
    a["closed_tsec"] = world.tsec
    a["close_reason"] = reason or "Operator closed after resolution"
    _hist(world, a, uname(user), "Closed", a["close_reason"])
    _release_effects(world, a)
    world.save("alerts", a)
    audit(world, user, "alert.close", "alert", aid, before, "Closed")
    world.emit("alert_update", {"alert": summary(a)})
    return a


def _release_effects(world, a):
    # end simulated surge for the zone group (the "situation" is over)
    if a["type"] == "crowd" and a.get("zone_id"):
        for z in dynamics.SURGE_GROUP.get(a["zone_id"], [a["zone_id"]]):
            world.scn["surges"].pop(z, None)
        world.scn["conflict"].pop(a["zone_id"], None)
    if a.get("corridor"):
        for eid in a["corridor"].get("edges", []):
            world.restricted_edges.pop(eid, None)
        a["corridor"]["status"] = "Released"
    if a.get("diversion_id"):
        dv = world.d["diversions"].get(a["diversion_id"])
        if dv and dv["status"] == "Executed":
            dv["status"] = "Verified"
            dv["verified_tsec"] = world.tsec
            dv.setdefault("history", []).append({"time": world.iso(), "text": "Zone back to normal – awaiting R3 to end diversion"})
            world.save("diversions", dv)
            world.outbox("push", "Zone in-charge (R3)", f"{dv['id']}: zone normal, please confirm end of diversion", ref=dv["id"])
    for vid in a.get("vehicles", []):
        v = world.d["vehicles"].get(vid)
        if v:
            v["status"] = "available"
            world.save("vehicles", v)


# ------------------------------------------------------------------------------- what-if options
def zone_specs(world):
    return {zid: {"base_peak": z.get("base_peak", 1.0), "type": z["type"], "area": z.get("net_area_m2", 1000)}
            for zid, z in world.d["zones"].items()}


def gate_zone(world):
    return {g["id"]: g["zone_id"] for g in world.d["gates"].values()}


def holding_for_zone(world, zid):
    for hid, zs in dynamics.HOLDING_FOR.items():
        if zid in zs and hid in world.d["zones"]:
            return hid
    return None


def gates_for_zone(world, zid):
    return [g["id"] for g in world.d["gates"].values() if g["zone_id"] == zid]


def apply_option_to_scn(world, scn, zid, opt):
    act = opt.get("actions", {})
    group = dynamics.SURGE_GROUP.get(zid, [zid])
    if act.get("regulate_gate"):
        for g in gates_for_zone(world, zid):
            scn["regulated"].add(g)
    if act.get("open_holding"):
        h = holding_for_zone(world, zid)
        if h:
            scn["holding_open"].add(h)
    if act.get("diversion"):
        alt = act.get("alt_zone", "Z-KT")
        for z in group:
            scn["diverted"][z] = alt
    return scn


def simulate_options(world, aid, user=None, minutes=30):
    a = get_alert(world, aid)
    zid = a.get("zone_id")
    pb = world.d["playbooks"].get(a.get("playbook") or "", {"options": []})
    if not zid:
        raise ValueError("Alert has no zone")
    current = {z: world.zone_state[z]["smoothed"] for z in world.zone_state}
    base_scn = {"surges": copy.deepcopy(world.scn["surges"]), "diverted": dict(world.scn["diverted"]),
                "regulated": set(world.scn["regulated"]), "holding_open": set(world.scn["holding_open"]),
                "events": list(world.scn.get("events") or [])}
    minutes = int(minutes) if int(minutes) in (30, 60, 120) else 30
    opts = [{"id": "0", "name": "No action (baseline)", "actions": {}, "needs_r3": False}] + pb.get("options", [])
    b = world.bands(zid)
    mode_mult = 1.0 if world.settings.get("mode") == "peak" else 0.6
    results = []
    for o in opts:
        scn = copy.deepcopy(base_scn)
        apply_option_to_scn(world, scn, zid, o)
        proj = dynamics.project(zone_specs(world), current, world.hour(), world.tsec,
                                world.settings.get("day_profile", "shahi_snan"), mode_mult, scn, gate_zone(world), minutes=minutes)
        series = [p.get(zid, 0) for p in proj]
        peak = max(series) if series else 0
        ipk = max(range(len(series)), key=lambda i: series[i]) if series else 0
        ttn = None if ipk >= len(series) - 2 and peak >= b["moderate"] else next(
            (i * 0.5 for i, v in enumerate(series) if i >= ipk and v < b["moderate"]), None)
        above_high = sum(0.5 for v in series if v >= b["high"])
        alt = o.get("actions", {}).get("alt_zone")
        res = {"id": o["id"], "name": o["name"], "needs_r3": o.get("needs_r3", False), "band": o.get("band"), "peak_density": round(peak, 2),
               "time_to_normal_min": ttn, "minutes_above_high": above_high, "final_density": round(series[-1], 2) if series else None,
               "series": [round(v, 2) for v in series[::2 if minutes <= 30 else 10]], "peak_class": world.classify(zid, peak),
               "minutes_above_critical": sum(0.5 for v in series if v >= b["critical"])}
        if minutes >= 60:              # first and second hour separately: an action can help now and hurt later
            res["peak_h1"] = round(max(series[:120]), 2)
            res["peak_h2"] = round(max(series[120:]), 2) if len(series) > 120 else None
        if alt:
            res["alt_zone"] = alt
            res["alt_peak"] = round(max(p.get(alt, 0) for p in proj), 2)
        results.append(res)
    a["options_sim"] = {"made": world.iso(), "zone_id": zid, "results": results, "minutes": minutes,
                        "engine": f"UC-05 crowd-flow engine ({minutes}-min what-if, includes the ritual calendar)"}
    _hist(world, a, uname(user or "system"), "Simulated", "Options " + ", ".join(f"{r['id']}: peak {r['peak_density']} p/m²" for r in results))
    world.save("alerts", a)
    return a["options_sim"]


# -------------------------------------------------------------------------- approve & execute
def approve_option(world, aid, option_id, user):
    a = get_alert(world, aid)
    if not a.get("owner_dept"):
        raise ValueError("Alert has no owner department")
    if a["status"] == "Detected":
        acknowledge(world, aid, user)
    pb = world.d["playbooks"].get(a.get("playbook") or "PB-GENERIC")
    opt = next((o for o in pb.get("options", []) if o["id"] == option_id), None) if option_id else None
    role = user.get("role") if isinstance(user, dict) else "SYS"
    if opt and opt.get("needs_r3") and role not in ("R3", "R1", "R8"):
        dv = _new_diversion(world, a, opt, user, status="Proposed")
        _hist(world, a, uname(user), "Proposed", f"Option {opt['id']} ({opt['name']}) proposed – awaiting R3 approval ({dv['id']})")
        world.outbox("push", "Zone in-charge (R3)", f"Approval needed: {opt['name']} for {a['title']} ({dv['id']})", ref=dv["id"])
        world.save("alerts", a)
        audit(world, user, "alert.propose_option", "alert", aid, None, option_id)
        return {"status": "awaiting_r3", "diversion": dv}
    return _execute_option(world, a, opt, user)


def _new_diversion(world, a, opt, user, status):
    did = world.next_id("DV", 3)
    zid = a["zone_id"]
    dv = {"id": did, "alert_id": a["id"], "zone_id": zid, "option": opt["id"], "option_name": opt["name"],
          "alt_zone": opt.get("actions", {}).get("alt_zone"), "status": status, "proposed_by": uname(user),
          "proposed_tsec": world.tsec, "approved_by": None, "override": False, "messages": [], "history": [
              {"time": world.iso(), "text": f"{status} by {uname(user)}"}]}
    world.save("diversions", dv)
    a["diversion_id"] = did
    world.emit("diversion", {"diversion": dv})
    return dv


def approve_diversion(world, did, user, override=False):
    dv = world.d["diversions"][did]
    if dv["status"] != "Proposed":
        raise ValueError(f"Diversion is {dv['status']}")
    role = user.get("role") if isinstance(user, dict) else "SYS"
    if override:
        waited = (world.tsec - dv["proposed_tsec"]) / 60
        cls = world.zone_state[dv["zone_id"]]["cls"]
        if waited < world.settings.get("r3_timeout_min", 3) or cls != "Critical":
            raise ValueError(f"Emergency override allowed only after {world.settings.get('r3_timeout_min', 3)} min without R3 "
                             f"response and Critical density (waited {waited:.1f} min, zone {cls})")
        dv["override"] = True
    elif role not in ("R3", "R1", "R8"):
        raise PermissionError("Diversion needs R3 (zone in-charge) approval")
    a = world.d["alerts"][dv["alert_id"]]
    pb = world.d["playbooks"].get(a.get("playbook"))
    opt = next(o for o in pb["options"] if o["id"] == dv["option"])
    dv["approved_by"] = uname(user)
    dv["history"].append({"time": world.iso(), "text": ("EMERGENCY OVERRIDE by " if override else "Approved by ") + uname(user)})
    world.save("diversions", dv)
    audit(world, user, "diversion.override" if override else "diversion.approve", "diversion", did, "Proposed", "Approved")
    return _execute_option(world, a, opt, user, dv)


def _execute_option(world, a, opt, user, dv=None):
    zid = a.get("zone_id")
    zname = world.d["zones"][zid]["name"] if zid else ""
    created_tasks = []
    msgs = []
    if opt:
        act = opt.get("actions", {})
        if act.get("advisory"):
            tplt = {t["id"]: t for t in world.d["message_templates"].values()}
            for p_ in world.d["pa"].values():
                if world.zone_geom[zid].buffer(120).contains(from_gj(p_["geometry"])):
                    msgs.append(world.outbox("PA", p_["id"], f"Attention pilgrims: {zname} is getting crowded. Please move slowly, "
                                                             f"keep exits clear and follow volunteers.", ref=a["id"], template="MT-PA-ADVISORY")["id"])
            for vid in ("VMS-03", "VMS-02"):
                if vid in world.d["vms"]:
                    msgs.append(world.outbox("VMS", vid, f"{zname}: heavy crowd. Expect delays; follow police directions.",
                                             ref=a["id"], template="MT-VMS-ADVISORY")["id"])
        if act.get("regulate_gate"):
            for gid in gates_for_zone(world, zid):
                set_gate(world, gid, "Regulated", user, quiet=True)
        if act.get("open_holding"):
            h = holding_for_zone(world, zid)
            if h:
                open_holding(world, h, user, quiet=True)
        if act.get("diversion"):
            alt = act.get("alt_zone", "Z-KT")
            altname = world.d["zones"][alt]["name"]
            if dv is None:
                dv = _new_diversion(world, a, opt, user, status="Approved")
            for z in dynamics.SURGE_GROUP.get(zid, [zid]):
                world.scn["diverted"][z] = alt
            world.avoid_zones[zid] = f"diversion {dv['id']}"
            dv["status"] = "Executed"
            dv["executed_tsec"] = world.tsec
            dv["history"].append({"time": world.iso(), "text": "Executed – alternate route active, messages sent"})
            tpl = {t["id"]: t for t in world.d["message_templates"].values()}
            for vid in ("VMS-03", "VMS-02", "VMS-05", "VMS-01"):
                if vid in world.d["vms"]:
                    ok = world.rng.random() > 0.08
                    m = world.outbox("VMS", vid, tpl["MT-DIVERT"]["text"].format(zone=zname, alt=altname), ref=dv["id"],
                                     template="MT-DIVERT", status="sent" if ok else "failed")
                    msgs.append(m["id"])
                    if not ok:
                        t = create_task(world, a, f"Manual announcement – {world.d['vms'][vid]['name']} unreachable", "Police",
                                        "Police", from_gj(world.d["vms"][vid]["geometry"]).coords[0])
                        created_tasks.append(t["id"])
            for p in world.d["pa"].values():
                pp = from_gj(p["geometry"])
                if world.zone_geom[zid].buffer(120).contains(pp):
                    m = world.outbox("PA", p["id"], tpl["MT-PA-DIVERT"]["text"].format(zone=zname, alt=altname), ref=dv["id"], template="MT-PA-DIVERT")
                    msgs.append(m["id"])
            m = world.outbox("app", "Pushkaralu app (all users near AOI-1)", tpl["MT-APP"]["text"].format(zone=zname, alt=altname), ref=dv["id"], template="MT-APP")
            msgs.append(m["id"])
            dv["messages"] = msgs
            world.save("diversions", dv)
            world.emit("diversion", {"diversion": dv})
        if dv is not None and not act.get("diversion") and dv["status"] in ("Proposed", "Approved"):
            dv["status"] = "Executed"
            dv["executed_tsec"] = world.tsec
            dv["history"].append({"time": world.iso(), "text": f"Executed – {opt['name']}"})
            world.save("diversions", dv)
            world.emit("diversion", {"diversion": dv})
        a["chosen_option"] = opt["id"]
        _hist(world, a, uname(user), "Approved", f"Option {opt['id']}: {opt['name']}" + (f" ({len(msgs)} messages sent)" if msgs else ""))
    # tasks from playbook steps
    pb = world.d["playbooks"].get(a.get("playbook") or "PB-GENERIC", world.d["playbooks"].get("PB-GENERIC"))
    loc = (a["x"], a["y"])
    if zid and a["type"] == "crowd":
        gs = gates_for_zone(world, zid)
        if gs:
            loc = from_gj(world.d["gates"][gs[0]]["geometry"]).coords[0]
    for s in pb.get("steps", []):
        if any(world.d["tasks"][t]["title"] == s["title"] for t in a["tasks"] if t in world.d["tasks"]):
            continue
        t = create_task(world, a, s["title"], s["dept"], s["team_type"], loc)
        created_tasks.append(t["id"])
    world.save("alerts", a)
    audit(world, user, "alert.approve_option", "alert", a["id"], None, {"option": opt["id"] if opt else None, "tasks": created_tasks})
    world.emit("alert_update", {"alert": summary(a)})
    return {"status": "executed", "tasks": created_tasks, "messages": msgs, "diversion": dv}


def end_diversion(world, did, user):
    dv = world.d["diversions"][did]
    if dv["status"] not in ("Executed", "Verified", "Approved"):
        raise ValueError(f"Diversion is {dv['status']}")
    zid = dv["zone_id"]
    for z in dynamics.SURGE_GROUP.get(zid, [zid]):
        world.scn["diverted"].pop(z, None)
    world.avoid_zones.pop(zid, None)
    for gid in gates_for_zone(world, zid):
        set_gate(world, gid, "Open", user, quiet=True)
    h = holding_for_zone(world, zid)
    if h and h in world.scn["holding_open"]:
        world.scn["holding_open"].discard(h)
    dv["status"] = "Ended"
    dv["ended_tsec"] = world.tsec
    dv["history"].append({"time": world.iso(), "text": f"Diversion ended by {uname(user)}; routing back to normal"})
    for vid in ("VMS-03", "VMS-02", "VMS-05", "VMS-01"):
        if vid in world.d["vms"]:
            world.outbox("VMS", vid, "", ref=did, template="clear")
    world.save("diversions", dv)
    audit(world, user, "diversion.end", "diversion", did, "Executed", "Ended")
    world.emit("diversion", {"diversion": dv})
    return dv


def set_gate(world, gid, status, user, quiet=False):
    g = world.d["gates"][gid]
    before = g["status"]
    g["status"] = status
    if status == "Regulated":
        world.scn["regulated"].add(gid)
    else:
        world.scn["regulated"].discard(gid)
    world.save("gates", g)
    world.log("gate", gid, f"Gate {gid} {before} → {status}")
    audit(world, user, "gate.status", "gate", gid, before, status)
    world.emit("gate", {"gate": {"id": gid, "status": status}})
    return g


def open_holding(world, hid, user, quiet=False, open_=True):
    if open_:
        world.scn["holding_open"].add(hid)
    else:
        world.scn["holding_open"].discard(hid)
    world.log("holding", hid, f"Holding area {hid} {'opened' if open_ else 'closed'}")
    audit(world, user, "holding.open" if open_ else "holding.close", "zone", hid)
    return {"id": hid, "open": open_}


# ------------------------------------------------------------------------------------- tasks
def create_task(world, alert, title, dept, team_type, loc_xy, case_id=None, extra=None):
    tid = world.next_id("TK")
    lon, lat = to_ll(*loc_xy)
    sev = alert["severity"] if alert else "Medium"
    t = {"id": tid, "alert_id": alert["id"] if alert else None, "case_id": case_id, "title": title, "dept": dept,
         "team_type": team_type, "team_id": None, "status": "Pending", "x": loc_xy[0], "y": loc_xy[1],
         "location": [round(lon, 6), round(lat, 6)], "zone_id": alert.get("zone_id") if alert else None,
         "created_tsec": world.tsec, "created": world.iso(), "photo_required": sev in ("High", "Critical"),
         "photo": None, "note": None, "route": None, "eta_min": None, "history": [{"time": world.iso(), "text": "Created"}],
         "severity": sev}
    if extra:
        t.update(extra)
    world.save("tasks", t)
    if alert:
        alert.setdefault("tasks", []).append(tid)
        world.save("alerts", alert)
    world.emit("task", {"task": t})
    return t


def suggest_team(world, task):
    return routing.nearest_resources(world, (task["x"], task["y"]), task["team_type"], limit=3)


def assign_task(world, tid, team_id, user):
    t = world.d["tasks"][tid]
    if not team_id:
        sug = suggest_team(world, t)
        if not sug:
            raise ValueError(f"No available {t['team_type']} team")
        team_id = sug[0]["id"]
    team = world.d["teams"].get(team_id)
    vehicle = world.d["vehicles"].get(team_id)
    if team is None and vehicle is None:
        raise KeyError(team_id)
    if team:
        r = routing.responder_route(world, "walk", (team["x"], team["y"]), (t["x"], t["y"]))
        team["status"] = "busy"
        team["task_id"] = tid
        world.save("teams", team)
        world.outbox("SMS", team["phone"], f"Task {tid}: {t['title']}. Open field view: /field?team={team_id}", ref=tid)
    else:
        r = routing.responder_route(world, "vehicle", (vehicle["x"], vehicle["y"]), (t["x"], t["y"]))
        vehicle["status"] = "dispatched"
        vehicle["task_id"] = tid
        world.save("vehicles", vehicle)
    t["team_id"] = team_id
    t["status"] = "Assigned"
    t["assigned_tsec"] = world.tsec
    t["route"] = r["geometry"] if r else None
    t["eta_min"] = r["eta_min"] if r else None
    t["history"].append({"time": world.iso(), "text": f"Assigned to {team_id} by {uname(user)} (ETA {t['eta_min']} min)"})
    if r:
        world.team_paths[team_id] = {"line": r["geom"], "pos": 0.0, "speed": max(r["distance_m"] / max(r["time_s"], 1), 0.3),
                                     "task_id": tid, "moving": False}
    world.save("tasks", t)
    if t.get("alert_id") and t["alert_id"] in world.d["alerts"]:
        a = world.d["alerts"][t["alert_id"]]
        _hist(world, a, uname(user), "Team assigned", f"{tid} → {team_id} (ETA {t['eta_min']} min)")
        world.save("alerts", a)
    audit(world, user, "task.assign", "task", tid, None, team_id)
    world.emit("task", {"task": t})
    return t


def task_action(world, tid, action, user, photo=None, note=None, pos=None):
    t = world.d["tasks"][tid]
    before = t["status"]
    if action == "accept":
        t["status"] = "Accepted"
        t["accepted_tsec"] = world.tsec
        if t["team_id"] in world.team_paths:
            world.team_paths[t["team_id"]]["moving"] = True
        if t["team_id"] in world.d["vehicles"]:
            world.team_paths[t["team_id"]]["moving"] = True
    elif action == "arrive":
        t["status"] = "Arrived"
        t["arrived_tsec"] = world.tsec
        if pos:
            t["arrived_pos"] = pos
    elif action == "done":
        if t.get("photo_required") and not (photo or t.get("photo")):
            raise ValueError("High-severity tasks need a photo to close (P-05 rule)")
        t["status"] = "Done"
        t["done_tsec"] = world.tsec
        t["photo"] = photo or t.get("photo")
        t["note"] = note
        tm = world.d["teams"].get(t["team_id"])
        if tm:
            tm["status"] = "available"
            tm.pop("task_id", None)
            world.save("teams", tm)
        world.team_paths.pop(t["team_id"], None)
    elif action == "reject":
        t["status"] = "Pending"
        tm = world.d["teams"].get(t["team_id"])
        if tm:
            tm["status"] = "available"
            world.save("teams", tm)
        world.team_paths.pop(t["team_id"], None)
        t["team_id"] = None
    else:
        raise ValueError(action)
    t["history"].append({"time": world.iso(), "text": f"{action} by {uname(user)}" + (f" – {note}" if note else "")})
    world.save("tasks", t)
    audit(world, user, f"task.{action}", "task", tid, before, t["status"])
    world.emit("task", {"task": t})
    _after_task_change(world, t, user)
    return t


def _after_task_change(world, t, user):
    a = world.d["alerts"].get(t.get("alert_id") or "")
    if a and a["status"] in OPEN_STATES:
        tasks = [world.d["tasks"][x] for x in a.get("tasks", []) if x in world.d["tasks"]]
        if t["status"] in ("Accepted", "Arrived") and a["status"] in ("Detected", "Assigned"):
            a["status"] = "Responding"
            _hist(world, a, uname(user), "Responding", f"{t['team_id']} accepted {t['id']}")
        if tasks and all(x["status"] == "Done" for x in tasks) and a["status"] != "Resolved":
            a["status"] = "Resolved"
            a["resolved_tsec"] = world.tsec
            a["normal_since"] = None
            _hist(world, a, "system", "Resolved", "All tasks done – watching zone for hold period")
        world.save("alerts", a)
        world.emit("alert_update", {"alert": summary(a)})
    if t.get("case_id") and t["status"] == "Done":
        from ..services import missing
        missing.on_task_done(world, t)


# ------------------------------------------------------------------------------- medical (UC-08)
def confirm_incident(world, aid, user, confirm=True, reason=None):
    a = get_alert(world, aid)
    if confirm:
        a["confirmed"] = True
        a["owner_dept"] = "Health" if a["type"] == "fall" else a["owner_dept"]
        _hist(world, a, uname(user), "Confirmed", "Snapshot reviewed – incident confirmed")
        world.outbox("push", "Health desk", f"[{a['severity']}] Medical: {a['title']}", ref=aid)
        world.save("alerts", a)
        audit(world, user, "incident.confirm", "alert", aid)
        return a
    return dismiss(world, aid, reason or "false alarm", user)


def assign_nearest_medical(world, aid, user):
    a = get_alert(world, aid)
    if a["status"] == "Detected":
        acknowledge(world, aid, user)
    loc = (a["x"], a["y"])
    teams = routing.nearest_resources(world, loc, "Medical", limit=3)
    ambs = routing.nearest_resources(world, loc, "ambulance", limit=3, avoid_red=True)
    out = {"medical_teams": teams, "ambulances": ambs, "tasks": []}
    if teams:
        t = create_task(world, a, "Attend patient and stabilise", "Health", "Medical", loc)
        assign_task(world, t["id"], teams[0]["id"], user)
        out["tasks"].append(t["id"])
    if ambs:
        t = create_task(world, a, "Ambulance – evacuate patient", "Health", "ambulance", loc)
        assign_task(world, t["id"], ambs[0]["id"], user)
        a.setdefault("vehicles", []).append(ambs[0]["id"])
        out["tasks"].append(t["id"])
    _hist(world, a, uname(user), "Nearest assigned", f"Medical {teams[0]['id'] if teams else '—'} ({teams[0]['eta_min'] if teams else '—'} min), "
                                                      f"ambulance {ambs[0]['id'] if ambs else '—'} ({ambs[0]['eta_min'] if ambs else '—'} min)")
    world.save("alerts", a)
    return out


def activate_corridor(world, aid, user):
    a = get_alert(world, aid)
    amb_id = (a.get("vehicles") or [None])[0]
    start = None
    if amb_id:
        v = world.d["vehicles"][amb_id]
        start = (v["x"], v["y"])
    else:
        mp = routing.nearest_resources(world, (a["x"], a["y"]), "medical_post", limit=1)
        start = (mp[0]["x"], mp[0]["y"]) if mp else None
    if not start:
        raise ValueError("No responder to build corridor from")
    r = routing.responder_route(world, "vehicle" if amb_id else "walk", start, (a["x"], a["y"]))
    if not r:
        raise ValueError("No route")
    raw = r["geom"].buffer(1.5)
    ground = shapely.union_all([g for g in world.zone_walk.values() if g.intersects(raw)] +
                               [world.edge_line[eid].buffer(max(world.edges[eid]["width"] / 2, 2)) for eid in world.edge_line
                                if world.edge_line[eid].intersects(raw)])
    buf = raw.intersection(ground) if not ground.is_empty else raw        # clipped to walkable area, steps and roads
    if buf.is_empty:
        buf = raw
    edges = [eid for eid, ln in world.edge_line.items() if ln.within(raw.buffer(3)) and not world.edges[eid].get("vehicle")]
    for eid in edges:
        world.restricted_edges[eid] = f"corridor {aid}"
    a["corridor"] = {"geometry": gj(buf), "line": r["geometry"], "edges": edges, "status": "Active", "eta_min": r["eta_min"],
                     "width_m": 3}
    zname = world.d["zones"].get(a.get("zone_id") or "", {}).get("name", "incident")
    for p in world.d["pa"].values():
        if from_gj(p["geometry"]).distance(Point(a["x"], a["y"])) < 150:
            world.outbox("PA", p["id"], f"Please keep the emergency corridor near {zname} clear for the medical team.", ref=aid, template="MT-CORRIDOR")
    t = create_task(world, a, "Volunteers – hold 3 m corridor clear", "Mela Admin", "Volunteer", (a["x"], a["y"]))
    try:
        assign_task(world, t["id"], None, user)
    except ValueError:
        pass
    _hist(world, a, uname(user), "Corridor", f"3 m corridor activated along best route ({r['distance_m']:.0f} m, ETA {r['eta_min']} min)")
    world.save("alerts", a)
    audit(world, user, "incident.corridor", "alert", aid)
    return a["corridor"]


# ------------------------------------------------------------------------ per-tick lifecycle
def tick(world):
    s = world.settings
    now = world.tsec
    for a in list(world.d["alerts"].values()):
        if a["status"] not in OPEN_STATES:
            continue
        age = (now - a["created_tsec"]) / 60
        esc = s["escalation"].get(a["severity"], s["escalation"]["Medium"])
        if a["status"] == "Detected":
            lvl = 0
            if age >= esc["ack"]:
                lvl = 1
            if age >= esc["ack"] + 3:
                lvl = 2
            if lvl > a.get("escalation_level", 0):
                a["escalation_level"] = lvl
                who = s["escalation_chain"][lvl - 1]["notify"] if lvl - 1 < len(s["escalation_chain"]) else "Supervisor"
                _hist(world, a, "system", "Escalated", f"Not acknowledged in {age:.0f} min → {who}")
                world.outbox("SMS", who, f"ESCALATION L{lvl}: {a['title']} not acknowledged ({a['id']})", ref=a["id"])
                world.save("alerts", a)
                world.emit("alert_update", {"alert": summary(a)})
        if a["status"] != "Resolved" and age >= esc["resolve"] and not a.get("resolve_overdue"):
            a["resolve_overdue"] = True
            _hist(world, a, "system", "SLA", f"Resolve SLA ({esc['resolve']} min) exceeded")
            world.save("alerts", a)
        if a["status"] == "Resolved":
            zid = a.get("zone_id")
            cls = world.zone_state[zid]["cls"] if zid else "Normal"
            hold = s.get("autoclose_hold_min", 15)
            if cls in ("High", "Critical") and a["type"] == "crowd":
                a["status"] = "Responding"
                a["normal_since"] = None
                _hist(world, a, "system", "Reopened", f"Zone {cls} during hold period")
                world.save("alerts", a)
            elif cls == "Normal" or a["type"] != "crowd":
                if a.get("normal_since") is None:
                    a["normal_since"] = now
                    world.save("alerts", a)
                elif (now - a["normal_since"]) / 60 >= (hold if a["type"] == "crowd" else min(hold, 5)):
                    a["status"] = "Closed"
                    a["closed_tsec"] = now
                    a["close_reason"] = f"Auto-closed: zone normal for {hold} min" if a["type"] == "crowd" else "Auto-closed after resolution"
                    _hist(world, a, "system", "Closed", a["close_reason"])
                    _release_effects(world, a)
                    world.save("alerts", a)
                    world.emit("alert_update", {"alert": summary(a)})
            else:
                if a.get("normal_since") is not None:
                    a["normal_since"] = None
                    world.save("alerts", a)
    _move_responders(world)
    if s.get("auto_field", True):
        _auto_field(world)


def _move_responders(world):
    for rid, p in list(world.team_paths.items()):
        if not p.get("moving"):
            continue
        p["pos"] += p["speed"] * 30
        pt = p["line"].interpolate(min(p["pos"], p["line"].length))
        obj = world.d["teams"].get(rid) or world.d["vehicles"].get(rid)
        if obj is None:
            world.team_paths.pop(rid, None)
            continue
        obj["x"], obj["y"] = pt.x, pt.y
        if p["pos"] >= p["line"].length:
            p["moving"] = False
            p["arrived"] = True
            t = world.d["tasks"].get(p["task_id"])
            if t and t["status"] == "Accepted":
                if obj.get("manual"):
                    pass
                else:
                    task_action(world, t["id"], "arrive", "auto-field")


def _auto_field(world):
    for t in list(world.d["tasks"].values()):
        if not t.get("team_id") or t["status"] in ("Done", "Pending"):
            continue
        team = world.d["teams"].get(t["team_id"])
        if team and team.get("manual"):
            continue
        age = (world.tsec - t.get("assigned_tsec", world.tsec)) / 60
        if t["status"] == "Assigned" and age >= 0.5:
            task_action(world, t["id"], "accept", f"{t['team_id']} (auto-field)")
        elif t["status"] == "Arrived":
            work = 2.0 if t["team_type"] != "ambulance" else 3.0
            if (world.tsec - t.get("arrived_tsec", world.tsec)) / 60 >= work:
                task_action(world, t["id"], "done", f"{t['team_id']} (auto-field)", photo="/api/sim/photo.svg?task=" + t["id"],
                            note="Completed (simulated field team)")
                if t["team_type"] == "ambulance":
                    v = world.d["vehicles"].get(t["team_id"])
                    if v:
                        v["status"] = "available"
                        world.save("vehicles", v)


# ------------------------------------------------------------- reported medical emergency (UC-08 SOP 2)
def report_medical(world, lon, lat, source, description, user, severity="High", reporter=None):
    """Helpline / Pushkaralu-app SOS (API) / field report: geo-locate, list nearest cameras and the zone crowd band."""
    x, y = to_xy(lon, lat)
    zid = world.zone_at(x, y)
    cams = sorted((c for c in world.d["cameras"].values() if not c.get("planned") and c.get("status") != "offline"),
                  key=lambda c: world.cam_xy[c["id"]].distance(Point(x, y)))[:4]
    near = [{"camera_id": c["id"], "distance_m": round(world.cam_xy[c["id"]].distance(Point(x, y)), 0),
             "snapshot_url": f"/api/cameras/{c['id']}/snapshot.svg?t={world.tsec}"} for c in cams]
    band = world.zone_state[zid]["cls"] if zid else None
    title = f"Medical emergency reported ({source}) at {world.d['zones'][zid]['name'] if zid else 'location'}"
    a = create_alert(world, "medical_report", title, severity, zone_id=zid, x=x, y=y, rule_id="manual", owner_dept="Health",
                     playbook="PB-MED-REPORTED", extra={"family": f"medrep-{world.tsec}", "target": source, "report_source": source,
                                                        "description": description, "reporter": reporter, "nearest_cameras": near,
                                                        "zone_band": band, "location_method": "reported location"},
                     user=uname(user) if source != "Pushkaralu app SOS (API)" else "system")
    audit(world, user, "medical.report", "alert", a["id"], None, {"source": source})
    return a


def prealert_hospital(world, aid, user):
    a = get_alert(world, aid)
    hosp = routing.nearest_resources(world, (a["x"], a["y"]), "hospital", limit=1)
    if not hosp:
        raise ValueError("No hospital in the facility layer")
    h = hosp[0]
    world.outbox("SMS", h["name"], f"PRE-ALERT {a['id']}: patient from {a.get('zone_id') or 'Mela area'} – ambulance en route; "
                                   f"severity {a['severity']}", ref=aid)
    a["hospital_prealert"] = {"hospital": h["id"], "name": h["name"], "time": world.iso()}
    _hist(world, a, uname(user), "Hospital pre-alert", f"{h['name']} pre-alerted")
    world.save("alerts", a)
    audit(world, user, "medical.prealert", "alert", aid, None, h["id"])
    return a["hospital_prealert"]
