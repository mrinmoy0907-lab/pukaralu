"""Post-Mela APIs: UC-14 replay & debrief, UC-15 decommissioning, UC-16 reuse package, UC-17 environment."""
import csv
import io
import statistics
from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response

from .. import db, seed
from ..auth import current_user, require
from ..engine import ops
from ..engine.loop import engine
from ..geo import from_gj
from ..services import package, reports

router = APIRouter()
POST = ("R1", "R3", "R7", "R8")


def W():
    return engine.world


# ---------------------------------------------------------------------------------- UC-14
@router.get("/api/replay/range")
async def replay_range(user=Depends(require(*POST, "R2"))):
    w = W()
    t0, t1 = db.density_range()
    return {"t0": t0, "t1": t1, "t0_iso": w.tsec_to_iso(t0 or 0), "t1_iso": w.tsec_to_iso(t1 or 0), "now": w.tsec}


@router.get("/api/replay/frames")
async def replay_frames(t0: int, t1: int, step: int = 60, area: str = "ALL", user=Depends(require(*POST, "R2"))):
    w = W()
    rows = db.query_density(t0, t1)
    frames = defaultdict(dict)
    for r in rows:
        if (r["tsec"] - t0) % step:
            continue
        z = w.d["zones"].get(r["zone_id"])
        if z and (area == "ALL" or z["aoi"] == area):
            frames[r["tsec"]][r["zone_id"]] = {"d": r["density"], "cls": r["cls"], "r": r["risk"], "c": r["count"], "f30": r["forecast30"]}
    ev = db.query_events(t0, t1)
    marks = [e for e in ev if e["kind"] == "alert" and e["text"].startswith("Detected")]
    return {"frames": [{"tsec": t, "time": w.tsec_to_iso(t), "zones": z} for t, z in sorted(frames.items())],
            "incidents": [{"tsec": e["tsec"], "time": w.tsec_to_iso(e["tsec"]), "ref": e["ref"], "text": e["text"][10:]} for e in marks],
            "events": [{"tsec": e["tsec"], "kind": e["kind"], "ref": e["ref"], "text": e["text"]} for e in ev][-800:]}


@router.get("/api/replay/alert/{aid}")
async def replay_alert(aid: str, user=Depends(require(*POST, "R2"))):
    w = W()
    a = w.d["alerts"][aid]
    return {"alert": ops.summary(a), "history": a.get("history", []), "events": db.query_events(ref=aid)}


@router.get("/api/replay/departments")
async def dept(t0: int = None, t1: int = None, user=Depends(require(*POST, "R2"))):
    return reports.dept_stats(W(), t0, t1)


@router.get("/api/replay/peaks")
async def peaks(t0: int, t1: int, user=Depends(require(*POST, "R2"))):
    return reports.peaks(W(), t0, t1)


@router.get("/api/replay/report.pdf")
async def debrief(t0: int, t1: int, area: str = "AOI-1", user=Depends(require(*POST))):
    pdf = reports.debrief_pdf(W(), t0, t1, area)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": 'attachment; filename="pushkaralu_debrief.pdf"'})


# ---------------------------------------------------------------------------------- UC-15
@router.get("/api/decom")
async def decom(past_only: bool = True, user=Depends(require(*POST, "R5", "R4"))):
    w = W()
    today = w.t.date().isoformat()
    out = []
    for t in w.d["temp_assets"].values():
        past = (t.get("valid_to") or "9999") < today
        if past_only and not past and t.get("status") != "Removed" and not t.get("decision"):
            continue
        out.append({k: v for k, v in t.items()} | {"past_valid_to": past})
    return {"today": today, "assets": sorted(out, key=lambda t: t.get("valid_to") or "")}


@router.post("/api/decom/{aid}/decision")
async def decom_decision(aid: str, body: dict, user=Depends(require("R7"))):
    w = W()
    t = w.d["temp_assets"][aid]
    if body["decision"] not in ("Remove", "Reuse", "Retain"):
        raise HTTPException(400, "Remove / Reuse / Retain")
    before = t.get("decision")
    t["decision"] = body["decision"]
    t.setdefault("history", []).append({"time": w.iso(), "text": f"Decision {body['decision']} by {user['id']}"})
    if body["decision"] in ("Remove", "Reuse"):
        t["restoration"] = t.get("restoration") or "Pending"
        tk = ops.create_task(w, None, f"{body['decision']} {t['name']} and restore land", "Municipal", "Municipal",
                             from_gj(t["geometry"]).centroid.coords[0],
                             extra={"asset_id": aid, "photo_required": True, "severity": "Low"})
        t["task_id"] = tk["id"]
    w.save("temp_assets", t)
    ops.audit(w, user, "decom.decision", "temp_asset", aid, before, body["decision"])
    return t


@router.post("/api/decom/{aid}/restoration")
async def decom_restoration(aid: str, body: dict, user=Depends(require("R7", "R5", "R4"))):
    w = W()
    t = w.d["temp_assets"][aid]
    if body["status"] not in ("Pending", "In progress", "Restored"):
        raise HTTPException(400, "status")
    if body["status"] == "Restored" and not body.get("photo"):
        raise HTTPException(400, "Photo required to mark restored")
    t["restoration"] = body["status"]
    t["restoration_photo"] = body.get("photo")
    if body["status"] == "Restored":
        t["status"] = "Removed"
    t.setdefault("history", []).append({"time": w.iso(), "text": f"Restoration {body['status']} by {user['id']}"})
    w.save("temp_assets", t)
    ops.audit(w, user, "decom.restoration", "temp_asset", aid, None, body["status"])
    return t


@router.post("/api/decom/{aid}/retain")
async def decom_retain(aid: str, user=Depends(require("R7"))):
    w = W()
    t = w.d["temp_assets"][aid]
    t["layer"] = "permanent"
    t["decision"] = "Retain"
    t["status"] = "Permanent"
    t.setdefault("history", []).append({"time": w.iso(), "text": f"Moved to permanent layer by {user['id']} (version kept)"})
    w.save("temp_assets", t)
    ops.audit(w, user, "decom.retain", "temp_asset", aid)
    return t


@router.post("/api/temp_assets/{aid}/status")
async def asset_status(aid: str, body: dict, user=Depends(require("R7", "R5"))):
    w = W()
    t = w.d["temp_assets"][aid]
    if body["status"] not in ("Planned", "Built", "Active", "Removed"):
        raise HTTPException(400, "Planned → Built → Active → Removed")
    t["status"] = body["status"]
    t.setdefault("history", []).append({"time": w.iso(), "text": f"Status {body['status']} by {user['id']}"})
    w.save("temp_assets", t)
    return t


# ---------------------------------------------------------------------------------- UC-16
@router.get("/api/reuse/items")
async def reuse_items(user=Depends(require(*POST))):
    w = W()
    return [{"item": k, "description": v, "records": len(w.d.get(k, {}))} for k, v in package.PACKAGE_ITEMS.items()]


@router.post("/api/reuse/build")
async def reuse_build(body: dict, user=Depends(require("R7", "R8"))):
    w = W()
    data, cat = package.build(w, body.get("items") or list(package.PACKAGE_ITEMS), body.get("event", "Pushkaralu 2027 PoC"))
    pid = w.next_id("PKG", 3)
    w.save("packages", {"id": pid, "catalogue": cat, "by": user["id"], "time": w.iso(), "bytes": len(data)})
    ops.audit(w, user, "reuse.build", "package", pid, None, {"items": len(cat["items"])})
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="pushkaralu_reuse_{pid}.zip"'})


@router.get("/api/reuse/packages")
async def reuse_packages(user=Depends(require(*POST))):
    return sorted(W().d["packages"].values(), key=lambda p: p["id"], reverse=True)


@router.post("/api/reuse/import")
async def reuse_import(file: UploadFile = File(...), user=Depends(require("R8"))):
    """Re-import a package into a clean environment (resets the database)."""
    data = await file.read()
    res = package.import_package(data, reset=True)
    base = seed.build()
    from .. import db as _db
    filled = []
    for kind in ("settings", "network", "rules", "playbooks", "users", "routing_table", "message_templates", "layers", "zones", "calibrations", "cameras"):
        if not _db.load_kind(kind):
            _db.save_many(kind, base[kind])
            filled.append(kind)
    engine.reload()
    res["filled_from_defaults"] = filled
    return res


# ---------------------------------------------------------------------------------- UC-17
THEMES = {"water_quality": ["water_do_mgl", "water_bod_mgl", "water_ph", "faecal_coliform_mpn"],
          "sanitation": ["toilet_use_pct", "cleanliness_score"], "waste": ["waste_tonnes"], "resource_use": ["water_kl", "power_kwh"]}


@router.get("/api/env")
async def env(theme: str = "water_quality", metric: str = None, d0: str = None, d1: str = None, user=Depends(require(*POST, "R4"))):
    w = W()
    metric = metric or THEMES[theme][0]
    rows = [r for r in w.d["env_data"].values() if (not d0 or r["date"] >= d0) and (not d1 or r["date"] <= d1)]
    by_zone = defaultdict(list)
    for r in rows:
        by_zone[r["zone_id"]].append(r)
    zones = []
    for zid, rs in by_zone.items():
        rs.sort(key=lambda r: r["date"])
        vals = [r[metric] for r in rs]
        last7 = vals[-7:]
        prev7 = vals[-14:-7] or vals[:7]
        tr = (statistics.mean(last7) - statistics.mean(prev7)) / max(abs(statistics.mean(prev7)), 1e-6) * 100 if prev7 else 0
        zones.append({"zone_id": zid, "name": w.d["zones"].get(zid, {}).get("name", zid), "mean": round(statistics.mean(vals), 2),
                      "max": round(max(vals), 2), "min": round(min(vals), 2), "trend": f"{tr:+.0f}%", "trend_pct": round(tr, 1),
                      "series": [[r["date"], r[metric]] for r in rs]})
    dates = sorted({r["date"] for r in rows})
    return {"theme": theme, "metric": metric, "metrics": THEMES[theme], "themes": list(THEMES), "zones": sorted(zones, key=lambda z: -z["mean"]),
            "dates": [dates[0], dates[-1]] if dates else [], "sample": True}


@router.get("/api/env/export")
async def env_export(theme: str = "water_quality", fmt: str = "csv", user=Depends(require(*POST, "R4"))):
    w = W()
    if fmt == "pdf":
        res = await env(theme, None, None, None, user)
        pdf = reports.env_pdf(w, f"{theme} ({res['metric']})", None, res["zones"])
        return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="pushkaralu_{theme}.pdf"'})
    s = io.StringIO()
    keys = ["zone_id", "date"] + THEMES[theme]
    wr = csv.writer(s)
    wr.writerow(keys)
    for r in sorted(w.d["env_data"].values(), key=lambda r: (r["zone_id"], r["date"])):
        wr.writerow([r[k] for k in keys])
    return Response(s.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="pushkaralu_{theme}.csv"'})
