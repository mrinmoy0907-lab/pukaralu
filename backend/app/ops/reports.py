"""A2 command dashboard KPIs, replay and daily / event reports (PDF, XLSX, CSV, GeoJSON)."""
from __future__ import annotations

import csv
import io
import json
import statistics
from datetime import datetime, timezone

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from shapely.geometry import mapping

from ..db import SessionLocal
from ..models import OpsSeries
from .world import World, hhmm

ROLE_AGENCIES = {"U3": {"Police", "BDDS"}, "U6": {"Health", "Fire", "SDRF"}, "U7": {"Traffic"}, "U8": {"Help desk"}, "U11": {"Camera SI"},
                 "U10": {"Admin"}, "U5": {"Municipal", "Volunteers", "Authority"}}


def _median(xs):
    return round(statistics.median(xs), 1) if xs else None


def kpis(w: World, role: str = "U4") -> dict:
    with w.lock:
        t = w.t
        zones = [z for z in w.live_zones.values() if z["level"] == "area"]
        meas = [z for z in zones if z["measured"]]
        bands = {b: sum(1 for z in meas if z["band"] == b) for b in ("normal", "crowded", "critical")}
        alerts = list(w.alerts.values())
        if role in ROLE_AGENCIES:
            ag = ROLE_AGENCIES[role]
            mine = {tk["alert_id"] for tk in w.tasks.values() if tk["agency"] in ag}
            alerts = [a for a in alerts if a["id"] in mine]
        open_a = [a for a in alerts if a["status"] not in ("closed", "dismissed")]
        per_hour = []
        for h in range(6, 0, -1):
            t0, t1 = t - h * 3600, t - (h - 1) * 3600
            per_hour.append({"hour": hhmm(t0), "alerts": sum(1 for a in alerts if t0 <= a["created_t"] < t1)})
        tasks = list(w.tasks.values())
        if role in ROLE_AGENCIES:
            tasks = [tk for tk in tasks if tk["agency"] in ROLE_AGENCIES[role]]
        ack = [(tk["ack_t"] - tk["created_t"]) / 60 for tk in tasks if tk.get("ack_t") is not None]
        done = [(tk["done_t"] - tk["created_t"]) / 60 for tk in tasks if tk.get("done_t") is not None]
        closed = [(a["closed_t"] - a["created_t"]) / 60 for a in alerts if a.get("closed_t") is not None and a["status"] == "closed"]
        by_agency = {}
        for tk in tasks:
            r = by_agency.setdefault(tk["agency"], {"agency": tk["agency"], "open": 0, "escalated": 0, "done": 0})
            if tk["status"] in ("sent", "acknowledged", "escalated"):
                r["open"] += 1
            if tk["status"] == "escalated":
                r["escalated"] += 1
            if tk["status"] == "done":
                r["done"] += 1
        src = w.integration.health(t)
        ok = sum(1 for s in src if s["status"] == "ok")
        est = sum(z["count"] for z in meas)
        ghats = sorted([z for z in zones if z["kind"] in ("bathing_area", "ghat")], key=lambda z: -(z.get("pct_capacity") or 0))
        return {
            "clock": hhmm(t, True), "day": w.day, "role": role, "sim": True,
            "footfall": {"in_measured_zones": est, "in_site_model": round(w.dyn.in_site()), "arrived_today": round(w.dyn.arrived),
                         "snan_completed": round(w.dyn.bathed),
                         "note": "in_measured_zones = VA-based estimate in camera-covered zones; the other figures come from the SIM crowd model"},
            "zones_by_band": bands, "zones_not_measured": len(zones) - len(meas),
            "alerts": {"open": len(open_a), "high": sum(a["severity"] == "high" for a in open_a), "pending_approval": sum(a["status"] == "pending_approval" for a in open_a),
                       "per_hour": per_hour},
            "tasks": {"open": sum(tk["status"] in ("sent", "acknowledged", "escalated") for tk in tasks), "escalated": sum(tk["status"] == "escalated" for tk in tasks),
                      "median_ack_min": _median(ack), "median_done_min": _median(done), "by_agency": list(by_agency.values())},
            "median_alert_close_min": _median(closed),
            "incidents_open": sum(1 for a in open_a if a["type"] in ("medical", "sos", "unattended_object", "incident", "lost_person_match")),
            "cases_open": sum(c["status"] not in ("found", "closed") for c in w.cases.values()),
            "sources_ok_pct": round(100 * ok / len(src), 0) if src else None,
            "env": w.env.values, "ghats": [{k: z.get(k) for k in ("zone_id", "name", "band", "density", "count", "pct_capacity")} for z in ghats],
            "parking": w.traffic_live.get("lots", []),
            "top_alerts": sorted([{k: a.get(k) for k in ("id", "title", "severity", "status", "clock", "zone_id")} for a in open_a],
                                 key=lambda a: {"high": 0, "medium": 1, "low": 2}.get(a["severity"], 3))[:8],
        }


def series_window(w: World, t0: float, t1: float, step_s: float = 60.0) -> list[dict]:
    """Snapshots from memory when available, else from the database (same day)."""
    snaps = [s for s in w.series if t0 <= s["t"] <= t1]
    if not snaps or snaps[0]["t"] > t0 + step_s:
        db = SessionLocal()
        try:
            rows = (db.query(OpsSeries).filter(OpsSeries.site_id == w.site_id, OpsSeries.day == str(w.day), OpsSeries.t >= t0, OpsSeries.t <= t1)
                    .order_by(OpsSeries.t).all())
            snaps = [r.data for r in rows] or snaps
        finally:
            db.close()
    out, last = [], -1e9
    for s in snaps:
        if s["t"] - last >= step_s - 1:
            out.append(s)
            last = s["t"]
    return out


def replay(w: World, t0: float, t1: float, step_s: float = 60.0) -> dict:
    snaps = series_window(w, t0, t1, step_s)
    alerts = [{k: a.get(k) for k in ("id", "title", "severity", "status", "created_t", "closed_t", "zone_id", "location", "type")}
              for a in w.alerts.values() if a["created_t"] <= t1 and (a.get("closed_t") is None or a["closed_t"] >= t0)]
    actions = []
    for tk in w.tasks.values():
        for e in tk.get("log", []):
            if t0 <= e["t"] <= t1:
                actions.append({"t": e["t"], "clock": e["clock"], "task": tk["id"], "agency": tk["agency"], "text": e["text"]})
    actions.sort(key=lambda x: x["t"])
    return {"t0": t0, "t1": t1, "snapshots": [{"t": s["t"], "clock": hhmm(s["t"]), "zones": s["zones"]} for s in snaps], "alerts": alerts,
            "actions": actions[-300:]}


def _zone_peaks(w: World, snaps: list[dict]) -> list[dict]:
    rows = []
    for zid, z in w.live_zones.items():
        ds = [(s["t"], s["zones"].get(zid, {}).get("d")) for s in snaps if s["zones"].get(zid, {}).get("d") is not None]
        if not ds:
            continue
        tp, dp = max(ds, key=lambda x: x[1])
        crit = sum(1 for s in snaps if s["zones"].get(zid, {}).get("b") == "critical")
        rows.append({"zone_id": zid, "name": z["name"], "level": z["level"], "peak_density": round(dp, 2), "peak_at": hhmm(tp),
                     "critical_minutes": round(crit * 30 / 60, 1) if snaps else 0, "band_now": z["band"]})
    rows.sort(key=lambda r: -r["peak_density"])
    return rows


def report_data(w: World, t0: float | None = None, t1: float | None = None) -> dict:
    with w.lock:
        t1 = w.t if t1 is None else t1
        t0 = max(0.0, t1 - 12 * 3600) if t0 is None else t0
        snaps = series_window(w, t0, t1, 30.0)
        alerts = [a for a in w.alerts.values() if t0 <= a["created_t"] <= t1]
        tasks = [tk for tk in w.tasks.values() if t0 <= tk["created_t"] <= t1]
        return {"site": w.site_name, "day": w.day, "from": hhmm(t0), "to": hhmm(t1), "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "kpis": kpis(w, "U4"), "zones": _zone_peaks(w, snaps), "alerts": alerts, "tasks": tasks, "cases": list(w.cases.values()),
                "snapshots": snaps, "sim": True}


def to_csv(d: dict) -> bytes:
    buf = io.StringIO()
    wr = csv.writer(buf)
    zones = sorted({z for s in d["snapshots"] for z in s["zones"]})
    wr.writerow(["clock", "t_s"] + [f"{z}_density" for z in zones] + [f"{z}_count" for z in zones] + ["in_site", "river_m", "aqi"])
    for s in d["snapshots"]:
        wr.writerow([hhmm(s["t"], True), s["t"]] + [s["zones"].get(z, {}).get("d") for z in zones] + [s["zones"].get(z, {}).get("c") for z in zones]
                    + [s.get("in_site"), s.get("river"), s.get("aqi")])
    return buf.getvalue().encode()


def to_geojson(w: World, d: dict) -> bytes:
    feats = []
    peaks = {r["zone_id"]: r for r in d["zones"]}
    for zid, z in w.zones.items():
        g = w.model.proj.to_wgs84(z["polygon"])
        live = w.live_zones.get(zid, {})
        feats.append({"type": "Feature", "id": zid, "geometry": mapping(g),
                      "properties": {"name": z["name"], "kind": z["kind"], "level": z["level"], "band_now": live.get("band"),
                                     "density_now": live.get("density"), "count_now": live.get("count"), **{k: v for k, v in peaks.get(zid, {}).items() if k != "name"}}})
    for a in d["alerts"]:
        if a.get("location"):
            feats.append({"type": "Feature", "id": a["id"], "geometry": {"type": "Point", "coordinates": [a["location"]["lon"], a["location"]["lat"]]},
                          "properties": {"kind": "alert", "title": a["title"], "severity": a["severity"], "status": a["status"], "clock": a["clock"]}})
    return json.dumps({"type": "FeatureCollection", "name": f"pushkaralu_day{d['day']}_report", "features": feats}).encode()


def to_xlsx(d: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    k = d["kpis"]
    rows = [("Site", d["site"]), ("Day", d["day"]), ("Window", f"{d['from']} - {d['to']}"), ("Generated (UTC)", d["generated"]),
            ("Data", "SIM DATA - simulated feeds; not real Pushkaralu observations"),
            ("Footfall in measured zones (VA estimate)", k["footfall"]["in_measured_zones"]), ("Arrived today (SIM model)", k["footfall"]["arrived_today"]),
            ("Snan completed (SIM model)", k["footfall"]["snan_completed"]), ("Open alerts", k["alerts"]["open"]),
            ("Median acknowledgement (min)", k["tasks"]["median_ack_min"]), ("Median task completion (min)", k["tasks"]["median_done_min"]),
            ("Median alert closure (min)", k["median_alert_close_min"])]
    for r in rows:
        ws.append(r)
    for c in ws["A"]:
        c.font = Font(bold=True)
    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 50

    def sheet(name, header, data):
        s = wb.create_sheet(name)
        s.append(header)
        for c in s[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="0A2149")
        for r in data:
            s.append(r)
        for i, _h in enumerate(header):
            s.column_dimensions[chr(65 + i) if i < 26 else "Z"].width = 18

    sheet("Zones", ["Zone", "Level", "Peak p/m2", "Peak at", "Critical (min)", "Band now"],
          [(z["name"], z["level"], z["peak_density"], z["peak_at"], z["critical_minutes"], z["band_now"]) for z in d["zones"]])
    sheet("Alerts", ["ID", "Time", "Type", "Severity", "Title", "Status", "Approved by", "Closed"],
          [(a["id"], a["clock"], a["type"], a["severity"], a["title"], a["status"], a.get("approved_by"), hhmm(a.get("closed_t"))) for a in d["alerts"]])
    sheet("Tasks", ["ID", "Alert", "Agency", "Action", "Status", "Sent", "Ack (min)", "Done (min)"],
          [(t["id"], t["alert_id"], t["agency"], t["label"], t["status"], hhmm(t["created_t"]),
            round((t["ack_t"] - t["created_t"]) / 60, 1) if t.get("ack_t") is not None else None,
            round((t["done_t"] - t["created_t"]) / 60, 1) if t.get("done_t") is not None else None) for t in d["tasks"]])
    sheet("Lost & found", ["Case", "Opened", "Name / description", "Status", "Matches", "Time to find (min)"],
          [(c["id"], c["clock"], c["name"] or c["description"], c["status"], len(c["matches"]), c.get("time_to_find_min")) for c in d["cases"]])
    zones = sorted({z for s in d["snapshots"] for z in s["zones"]})
    sheet("Density series", ["Clock"] + zones, [[hhmm(s["t"], True)] + [s["zones"].get(z, {}).get("d") for z in zones] for s in d["snapshots"][::2]])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(d: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                            title=f"Pushkaralu daily report - day {d['day']}")
    ss = getSampleStyleSheet()
    small = ss["BodyText"].clone("small", fontSize=8, leading=10)
    el = [Paragraph(f"Godavari Pushkaralu Digital Twin - Daily report, day {d['day']}", ss["Title"]),
          Paragraph(f"{d['site']} · window {d['from']}-{d['to']} · generated {d['generated']} UTC", small),
          Paragraph("<font color='#a8321f'><b>SIM DATA</b>: feeds, counts and events are simulated for the proof of concept; figures are not "
                    "observations of the real event.</font>", small), Spacer(1, 4 * mm)]
    k = d["kpis"]

    def table(rows, widths=None):
        tb = Table(rows, colWidths=widths, repeatRows=1)
        tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0A2149")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                                ("FONTSIZE", (0, 0), (-1, -1), 7.5), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D9E1EC")),
                                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F6FB")]), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return tb

    el.append(table([["KPI", "Value"], ["Footfall in measured zones (VA estimate)", k["footfall"]["in_measured_zones"]],
                     ["Arrived today (SIM model)", k["footfall"]["arrived_today"]], ["Snan completed (SIM model)", k["footfall"]["snan_completed"]],
                     ["Zones Normal / Crowded / Critical now", f"{k['zones_by_band']['normal']} / {k['zones_by_band']['crowded']} / {k['zones_by_band']['critical']}"],
                     ["Alerts in window / open now", f"{len(d['alerts'])} / {k['alerts']['open']}"],
                     ["Median acknowledgement / completion (min)", f"{k['tasks']['median_ack_min']} / {k['tasks']['median_done_min']}"],
                     ["Lost & found cases (open)", f"{len(d['cases'])} ({k['cases_open']})"]], [110 * mm, 80 * mm]))
    el += [Spacer(1, 4 * mm), Paragraph("Zones: peak density and time at Critical", ss["Heading3"])]
    el.append(table([["Zone", "Level", "Peak p/m2", "Peak at", "Critical (min)", "Band now"]] +
                    [[z["name"], z["level"], z["peak_density"], z["peak_at"], z["critical_minutes"], z["band_now"]] for z in d["zones"][:25]]))
    el += [Spacer(1, 4 * mm), Paragraph("Alerts and actions", ss["Heading3"])]
    el.append(table([["ID", "Time", "Severity", "Title", "Status", "Tasks"]] +
                    [[a["id"], a["clock"], a["severity"], Paragraph(a["title"], small), a["status"], len(a["tasks"])] for a in d["alerts"][:60]],
                    [20 * mm, 15 * mm, 18 * mm, 140 * mm, 25 * mm, 15 * mm]))
    by = k["tasks"]["by_agency"]
    if by:
        el += [Spacer(1, 4 * mm), Paragraph("Tasks by agency", ss["Heading3"])]
        el.append(table([["Agency", "Open", "Escalated", "Done"]] + [[r["agency"], r["open"], r["escalated"], r["done"]] for r in by]))
    el.append(Spacer(1, 4 * mm))
    el.append(Paragraph("Decision support only. Actions require approval by authorised officials.", small))
    doc.build(el)
    return buf.getvalue()
