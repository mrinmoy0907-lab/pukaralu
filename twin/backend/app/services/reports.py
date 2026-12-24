"""UC-14 debrief report and UC-17 utilisation report (PDF via ReportLab)."""
import io
import statistics
from collections import defaultdict

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

from .. import db


def dept_stats(world, t0=None, t1=None):
    rows = defaultdict(lambda: {"alerts": 0, "ack": [], "resolve": [], "within_sla": 0, "closed": 0})
    for a in world.d["alerts"].values():
        if t0 is not None and a["created_tsec"] < t0:
            continue
        if t1 is not None and a["created_tsec"] > t1:
            continue
        r = rows[a.get("owner_dept") or "Unassigned"]
        r["alerts"] += 1
        esc = world.settings["escalation"].get(a["severity"], world.settings["escalation"]["Medium"])
        if a.get("ack_tsec") is not None:
            r["ack"].append((a["ack_tsec"] - a["created_tsec"]) / 60)
        if a.get("resolved_tsec") is not None:
            mins = (a["resolved_tsec"] - a["created_tsec"]) / 60
            r["resolve"].append(mins)
            if mins <= esc["resolve"]:
                r["within_sla"] += 1
        if a["status"] in ("Closed", "Dismissed"):
            r["closed"] += 1
    out = []
    for d, r in rows.items():
        out.append({"dept": d, "alerts": r["alerts"], "closed": r["closed"],
                    "median_ack_min": round(statistics.median(r["ack"]), 1) if r["ack"] else None,
                    "median_resolve_min": round(statistics.median(r["resolve"]), 1) if r["resolve"] else None,
                    "pct_within_sla": round(100 * r["within_sla"] / len(r["resolve"]), 0) if r["resolve"] else None})
    return sorted(out, key=lambda r: -r["alerts"])


def peaks(world, t0, t1):
    rows = db.query_density(t0, t1)
    best = {}
    for r in rows:
        if r["zone_id"] not in best or r["density"] > best[r["zone_id"]]["density"]:
            best[r["zone_id"]] = r
    out = []
    for zid, r in best.items():
        z = world.d["zones"].get(zid, {})
        out.append({"zone_id": zid, "name": z.get("name", zid), "peak_density": r["density"], "at": world.tsec_to_iso(r["tsec"]),
                    "class": r["cls"], "minutes_high": sum(1 for x in rows if x["zone_id"] == zid and x["cls"] in ("High", "Critical")) * 0.5})
    return sorted(out, key=lambda r: -r["peak_density"])


def _table(data, widths=None):
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a5f")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("FONTSIZE", (0, 0), (-1, -1), 8), ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef2f7")])]))
    return t


def debrief_pdf(world, t0, t1, area="AOI-1"):
    ss = getSampleStyleSheet()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title="Pushkaralu DT – Event Debrief")
    el = [Paragraph("Pushkaralu Digital Twin – Event Debrief (PoC, simulated data)", ss["Title"]),
          Paragraph(f"Period: {world.tsec_to_iso(t0)} → {world.tsec_to_iso(t1)} · Area: {area}", ss["Normal"]), Spacer(1, 10)]
    pk = [p for p in peaks(world, t0, t1) if world.d["zones"].get(p["zone_id"], {}).get("aoi") == area or area == "ALL"]
    el.append(Paragraph("Peak density by zone", ss["Heading2"]))
    el.append(_table([["Zone", "Peak p/m²", "At", "Class", "Minutes High/Critical"]] +
                     [[p["name"], p["peak_density"], p["at"][11:16], p["class"], p["minutes_high"]] for p in pk[:15]]))
    el.append(Spacer(1, 8))
    el.append(Paragraph("Department response", ss["Heading2"]))
    ds = dept_stats(world, t0, t1)
    el.append(_table([["Department", "Alerts", "Closed", "Median ack (min)", "Median resolve (min)", "% within SLA"]] +
                     [[d["dept"], d["alerts"], d["closed"], d["median_ack_min"], d["median_resolve_min"], d["pct_within_sla"]] for d in ds]))
    el.append(Spacer(1, 8))
    el.append(Paragraph("Incidents", ss["Heading2"]))
    al = sorted([a for a in world.d["alerts"].values() if t0 <= a["created_tsec"] <= t1], key=lambda a: a["created_tsec"])
    el.append(_table([["Alert", "Time", "Type", "Severity", "Zone", "Status"]] +
                     [[a["id"], a["created"][11:16], a["type"], a["severity"], (a.get("zone_id") or "—"), a["status"]] for a in al[:60]]))
    el.append(Spacer(1, 8))
    el.append(Paragraph("Bottlenecks and recommendations", ss["Heading2"]))
    recs = []
    for p in pk[:3]:
        if p["minutes_high"] > 0:
            recs.append(f"{p['name']}: {p['minutes_high']:.0f} min in High/Critical band – add holding capacity upstream and pre-approve "
                        f"alternate-route option; review gate widths.")
    slow = [d for d in ds if d["median_ack_min"] and d["median_ack_min"] > 2]
    for d in slow:
        recs.append(f"{d['dept']}: median acknowledgement {d['median_ack_min']} min – exceeds 2-min target for High alerts; add desk staff.")
    if not recs:
        recs.append("No zone exceeded the High band; keep current plan and thresholds.")
    for r in recs:
        el.append(Paragraph("• " + r, ss["Normal"]))
    el.append(Spacer(1, 12))
    el.append(Paragraph("Generated by Pushkaralu DT PoC. All live feeds were simulated (SIM) unless stated; thresholds are sample values pending GPMA SOPs.", ss["Italic"]))
    doc.build(el)
    return buf.getvalue()


def env_pdf(world, theme, rows, zone_stats):
    ss = getSampleStyleSheet()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title="Pushkaralu DT – Utilisation report")
    el = [Paragraph(f"Environmental & utilisation analysis – {theme}", ss["Title"]),
          Paragraph("Sample (simulated) data for PoC", ss["Normal"]), Spacer(1, 10),
          _table([["Zone", "Mean", "Max", "Min", "Trend (last 7 d vs prev 7 d)"]] +
                 [[z["name"], z["mean"], z["max"], z["min"], z["trend"]] for z in zone_stats])]
    doc.build(el)
    return buf.getvalue()
