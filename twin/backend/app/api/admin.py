"""Admin APIs: P-02 rules & settings, P-06 feeds, P-07 forecast accuracy, users, audit, AI log."""
import copy

from fastapi import APIRouter, Depends, HTTPException

from .. import db
from ..auth import current_user, require, ROLE_NAMES
from ..engine import ops, rules as rule_engine
from ..engine.loop import engine
from ..services import forecast as fc_svc

router = APIRouter()


def W():
    return engine.world


@router.get("/api/rules")
async def rules(user=Depends(current_user)):
    out = []
    for r in sorted(W().d["rules"].values(), key=lambda r: r["id"]):
        out.append({**r, "summary": rule_engine.plain_language(r)})
    return out


@router.post("/api/rules/preview")
async def rule_preview(body: dict, user=Depends(current_user)):
    return {"summary": rule_engine.plain_language(body)}


@router.put("/api/rules/{rid}")
async def rule_save(rid: str, body: dict, user=Depends(require("R8"))):
    """Save & activate: new version goes live at next refresh, previous version kept, change logged."""
    w = W()
    old = w.d["rules"].get(rid)
    new = {k: v for k, v in body.items() if k not in ("history", "summary", "version", "draft")}
    new["id"] = rid
    if old:
        hist = old.get("history", []) + [{k: v for k, v in old.items() if k != "history"}]
        new["history"] = hist[-20:]
        new["version"] = old.get("version", 1) + 1
        new["draft"] = old.get("draft")
    else:
        new["history"], new["version"] = [], 1
    for f in ("name", "type", "severity"):
        if not new.get(f):
            raise HTTPException(400, f"Missing {f}")
    if not new.get("owner"):
        raise HTTPException(400, "Every rule needs an owner department (or 'zone')")
    new["updated_by"] = user["id"]
    new["updated"] = w.iso()
    w.save("rules", new)
    ops.audit(w, user, "rule.save_activate", "rule", rid, {k: v for k, v in (old or {}).items() if k != "history"}, {k: v for k, v in new.items() if k != "history"})
    return {**new, "summary": rule_engine.plain_language(new)}


@router.post("/api/rules/{rid}/rollback")
async def rule_rollback(rid: str, user=Depends(require("R8"))):
    w = W()
    r = w.d["rules"][rid]
    if not r.get("history"):
        raise HTTPException(400, "No previous version")
    prev = r["history"][-1]
    new = {**prev, "history": r["history"][:-1], "version": r["version"] + 1, "updated_by": user["id"], "updated": w.iso()}
    w.save("rules", new)
    ops.audit(w, user, "rule.rollback", "rule", rid, r["version"], prev.get("version"))
    return new


@router.post("/api/rules/{rid}/approve_draft")
async def rule_approve_draft(rid: str, user=Depends(require("R8"))):
    w = W()
    r = w.d["rules"][rid]
    d = r.get("draft")
    if not d:
        raise HTTPException(400, "No draft")
    r["approved_capacity"] = d.get("zone_capacity")
    r["draft"] = None
    r["version"] = r.get("version", 1) + 1
    w.save("rules", r)
    ops.audit(w, user, "rule.approve_draft", "rule", rid, None, d)
    return r


@router.get("/api/settings")
async def settings(user=Depends(current_user)):
    return W().settings


@router.put("/api/settings")
async def settings_save(body: dict, user=Depends(require("R8"))):
    w = W()
    old = copy.deepcopy(w.settings)
    s = {**w.settings, **{k: v for k, v in body.items() if k != "id"}, "id": "settings"}
    if "risk_weights" in body:
        tot = sum(float(v) for v in body["risk_weights"].values())
        if tot <= 0:
            raise HTTPException(400, "Weights must add to more than 0")
        s["risk_weights"] = {k: float(v) / tot for k, v in body["risk_weights"].items()}
    w.save("settings", s)
    ops.audit(w, user, "settings.save", "settings", "settings", {k: old.get(k) for k in body}, {k: s.get(k) for k in body})
    return s


@router.get("/api/playbooks")
async def playbooks(user=Depends(current_user)):
    return list(W().d["playbooks"].values())


@router.get("/api/templates")
async def templates(user=Depends(current_user)):
    return list(W().d["message_templates"].values())


@router.get("/api/feeds")
async def feeds(user=Depends(current_user)):
    w = W()
    out = []
    for f in w.feeds.values():
        out.append({k: v for k, v in f.items() if k != "history"} | {"last": w.tsec_to_iso(f["last_tsec"]) if f["last_tsec"] is not None else None})
    integ = round(100 * sum(w.integration_samples) / max(len(w.integration_samples), 1), 1)
    return {"feeds": out, "integration_health_pct": integ, "target_pct": 99}


@router.get("/api/feeds/{fid}")
async def feed(fid: str, user=Depends(current_user)):
    w = W()
    f = w.feeds[fid]
    return {**f, "history": f["history"][::-1], "events": db.query_events(ref=fid, limit=50)}


@router.post("/api/feeds/{fid}/outage")
async def feed_outage(fid: str, body: dict, user=Depends(require("R8", "R2"))):
    w = W()
    w.feeds[fid]["outage"] = bool(body.get("on", True))
    ops.audit(w, user, "feed.outage", "feed", fid, None, w.feeds[fid]["outage"])
    return {"id": fid, "outage": w.feeds[fid]["outage"]}


@router.get("/api/forecast_admin/accuracy")
async def accuracy(user=Depends(current_user)):
    w = W()
    return {"engine": engine.forecaster.engine, "trained_at": engine.forecaster.trained_at, "train_rows": engine.forecaster.train_rows,
            "train_seconds": engine.forecaster.train_seconds, "by_engine": fc_svc.accuracy(w), "gate": fc_svc.gate_status(w)}


@router.post("/api/forecast_admin/retrain")
async def retrain(body: dict = None, user=Depends(require("R8"))):
    w = W()
    extra = engine.forecaster.live_training_rows(w) if (body or {}).get("include_live", True) else None
    engine.forecaster.train(w, extra=extra)
    engine.forecaster.run_all(w)
    ops.audit(w, user, "forecast.retrain", "forecast", None, None, {"rows": engine.forecaster.train_rows})
    return {"engine": engine.forecaster.engine, "train_rows": engine.forecaster.train_rows, "live_rows": int(len(extra[0])) if extra else 0}


@router.get("/api/users")
async def users(user=Depends(require("R8", "R1"))):
    return [{k: v for k, v in u.items() if k != "password"} | {"role_name": ROLE_NAMES.get(u["role"])} for u in W().d["users"].values()]


@router.post("/api/users")
async def user_save(body: dict, user=Depends(require("R8"))):
    w = W()
    if body.get("role") not in ROLE_NAMES:
        raise HTTPException(400, "role")
    old = w.d["users"].get(body["id"], {})
    u = {"id": body["id"], "name": body.get("name", body["id"]), "role": body["role"], "dept": body.get("dept"),
         "password": body.get("password") or old.get("password") or "pushkaralu123", "two_factor": body.get("two_factor", body["role"] in ("R1", "R8"))}
    w.save("users", u)
    ops.audit(w, user, "user.save", "user", u["id"], {k: v for k, v in old.items() if k != "password"}, {k: v for k, v in u.items() if k != "password"})
    return {k: v for k, v in u.items() if k != "password"}


@router.get("/api/audit")
async def audit_log(limit: int = 300, entity: str = None, ref: str = None, user=Depends(require("R8", "R1"))):
    return db.query_audit(limit, entity, ref)


@router.get("/api/assistant/log")
async def qa(user=Depends(require("R8", "R1", "R2"))):
    return db.query_qa()


# ------------------------------------------------------------------ user hierarchy, area allotment, data & map control
from ..services import org as org_svc, inbox as inbox_svc   # noqa: E402


def _manager(user):
    if org_svc.level_of(W(), user) not in ("admin", "supervisor"):
        raise HTTPException(403, "Only the administrator and supervisors manage users")
    return user


@router.get("/api/org/me")
async def org_me(user=Depends(current_user)):
    w = W()
    u = w.d["users"].get(user["id"])
    if not u:
        return {"id": user["id"], "level": None, "area": None, "team": []}
    boss = w.d["users"].get(u.get("reports_to") or "")
    return {**org_svc.pub(w, u), "manager": boss and {"id": boss["id"], "name": boss["name"], "level": boss.get("level")},
            "area_feature": org_svc.area_feature(w, u), "team": [org_svc.pub(w, w.d["users"][x]) for x in org_svc.team(w, u["id"])],
            "can_manage": org_svc.level_of(w, user) in ("admin", "supervisor"),
            "access": {c["key"]: ("edit" if org_svc.allowed(w, user, c["key"], "edit") else "view" if org_svc.allowed(w, user, c["key"]) else "none")
                       for c in org_svc.CONTROLS}}


@router.get("/api/org/tree")
async def org_tree(user=Depends(current_user)):
    _manager(user)
    w = W()
    t = org_svc.tree(w)
    if org_svc.level_of(w, user) == "supervisor":        # a supervisor sees their own branch
        mine = w.d["users"][user["id"]]
        node = org_svc.pub(w, mine)
        def build(n):
            n["team"] = [build(org_svc.pub(w, w.d["users"][k])) for k, v in w.d["users"].items() if v.get("reports_to") == n["id"]]
            return n
        t["roots"] = [build(node)]
    areas = [f for f in (org_svc.area_feature(w, u) for u in w.d["users"].values() if u.get("level") in ("supervisor", "planner", "operator")) if f]
    for f in areas:
        f["properties"]["level"] = w.d["users"][f["properties"]["user"]].get("level")
    return {**t, "areas": {"type": "FeatureCollection", "features": areas}}


@router.get("/api/org/users")
async def org_users(user=Depends(current_user)):
    _manager(user)
    w = W()
    ids = list(w.d["users"]) if org_svc.level_of(w, user) == "admin" else [user["id"]] + org_svc.team(w, user["id"])
    out = []
    for i in ids:
        u = w.d["users"][i]
        p = org_svc.pub(w, u)
        boss = w.d["users"].get(u.get("reports_to") or "")
        p["reports_to_name"] = boss["name"] if boss else None
        p["team_size"] = len(org_svc.team(w, i))
        p["role_name"] = ROLE_NAMES.get(u["role"])
        p["can_edit"] = org_svc.can_manage(w, user, i) and i != user["id"] or org_svc.level_of(w, user) == "admin"
        out.append(p)
    order = {lvl: n for n, lvl in enumerate(org_svc.LEVELS)}
    return {"users": sorted(out, key=lambda r: (order.get(r["level"], 9), r["reports_to"] or "", r["name"])),
            "levels": org_svc.LEVEL_NAMES, "roles": ROLE_NAMES, "parent_level": org_svc.PARENT_LEVEL,
            "zones": [{"id": z["id"], "name": z["name"], "aoi": z["aoi"], "type": z["type"]} for z in sorted(w.d["zones"].values(), key=lambda z: (z["aoi"], z["name"]))]}


@router.post("/api/org/users")
async def org_user_save(body: dict, user=Depends(current_user)):
    _manager(user)
    w = W()
    uid = (body.get("id") or "").strip()
    old = w.d["users"].get(uid)
    if old and not org_svc.can_manage(w, user, uid):
        raise HTTPException(403, "This user is not in your team")
    if not old and body.get("new") is False:
        raise HTTPException(404, "No such user")
    if old and body.get("new"):
        raise HTTPException(400, f"Username {uid} is already taken")
    try:
        u = org_svc.validate(w, user, body, old)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if old and old.get("level") != u["level"] and org_svc.team(w, uid):
        raise HTTPException(400, "Move this user's team to another manager before changing their level")
    w.save("users", u)
    ops.audit(w, user, "user.create" if not old else "user.update", "user", uid,
              {k: v for k, v in (old or {}).items() if k != "password"}, {k: v for k, v in u.items() if k != "password"})
    return org_svc.pub(w, u)


@router.post("/api/org/users/{uid}/active")
async def org_user_active(uid: str, body: dict, user=Depends(current_user)):
    _manager(user)
    w = W()
    if uid not in w.d["users"] or not org_svc.can_manage(w, user, uid) or uid == user["id"]:
        raise HTTPException(403, "You cannot switch this account")
    u = w.d["users"][uid]
    u["active"] = bool(body.get("active"))
    w.save("users", u)
    ops.audit(w, user, "user.activate" if u["active"] else "user.deactivate", "user", uid)
    return org_svc.pub(w, u)


@router.post("/api/org/users/{uid}/password")
async def org_user_password(uid: str, body: dict, user=Depends(current_user)):
    _manager(user)
    w = W()
    if uid not in w.d["users"] or not org_svc.can_manage(w, user, uid):
        raise HTTPException(403, "This user is not in your team")
    pw = (body.get("password") or "").strip()
    if len(pw) < 6:
        raise HTTPException(400, "Password: at least 6 characters")
    w.d["users"][uid]["password"] = pw
    w.save("users", w.d["users"][uid])
    ops.audit(w, user, "user.password_reset", "user", uid)
    return {"ok": True}


@router.put("/api/org/users/{uid}/area")
async def org_user_area(uid: str, body: dict, user=Depends(current_user)):
    _manager(user)
    w = W()
    u = w.d["users"].get(uid)
    if not u or not org_svc.can_manage(w, user, uid):
        raise HTTPException(403, "This user is not in your team")
    area = {"zones": [z for z in body.get("zones") or [] if z in w.d["zones"]], "polygon": body.get("polygon")}
    boss = w.d["users"].get(u.get("reports_to") or "")
    try:
        if boss:
            org_svc.check_within(w, boss, area)
        # a supervisor's area must still hold every team member's area
        for k in org_svc.team(w, uid):
            m = w.d["users"][k]
            if m.get("reports_to") == uid:
                org_svc.check_within(w, {**u, "area": area}, m.get("area") or {})
    except ValueError as e:
        raise HTTPException(400, str(e))
    old = u.get("area")
    u["area"] = area
    w.save("users", u)
    ops.audit(w, user, "user.area", "user", uid, old, area)
    return {**org_svc.pub(w, u), "area_feature": org_svc.area_feature(w, u)}


@router.get("/api/org/access")
async def org_access(user=Depends(current_user)):
    _manager(user)
    w = W()
    acc = org_svc.access(w)
    groups = sorted({m["group"] for m in inbox_svc.layers()})
    rows = [{**c, "levels": acc.get(c["key"], {})} for c in org_svc.CONTROLS]
    for g in groups:
        key = "folder:" + g
        n = sum(1 for m in inbox_svc.layers() if m["group"] == g)
        rows.append({"key": key, "label": g, "kind": "Data folder layers", "what": f"{n} map layer{'s' if n != 1 else ''} from the data folders",
                     "levels": {**org_svc.FOLDER_DEFAULT, **acc.get(key, {})}, "view_only": True})
    return {"rows": rows, "levels": org_svc.LEVEL_NAMES, "editable": org_svc.level_of(w, user) == "admin"}


@router.put("/api/org/access")
async def org_access_save(body: dict, user=Depends(require("R8"))):
    w = W()
    acc = dict(w.settings.get("layer_access") or {})
    for key, lv in (body.get("levels") or {}).items():
        acc[key] = {k: v for k, v in lv.items() if k in org_svc.LEVELS and v in org_svc.RANK and k != "admin"}
    s = {**w.settings, "layer_access": acc}
    w.save("settings", s)
    ops.audit(w, user, "access.save", "settings", "layer_access", None, acc)
    return {"ok": True}
