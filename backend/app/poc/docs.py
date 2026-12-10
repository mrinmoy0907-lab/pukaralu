"""POC deliverables: circulation map (GeoJSON + PDF), Assumption / Synthetic Data registers (XLSX), Model Card (PDF, 2 pages)
and Walkthrough Note (PDF, <= 10 pages). Every page carries the SIM banner: all inputs are declared synthetic values."""
from __future__ import annotations

import io
import math
from datetime import datetime, timezone

from reportlab.graphics.shapes import Circle, Drawing, PolyLine, Polygon as RLPolygon, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

from ..reports.pdf import _fmt, _styles, _table, line_chart
from .config import assumptions

SIM_BANNER = "SIM - every input on this page is a declared synthetic value (Assumption / Synthetic Data Register); not issued data."


def _hf(title):
    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#8a1c1c"))
        canvas.drawString(15 * mm, 8 * mm, SIM_BANNER)
        canvas.setFillColor(colors.black)
        canvas.drawString(15 * mm, 287 * mm, title)
        canvas.drawRightString(195 * mm, 8 * mm, f"page {doc.page}")
        canvas.restoreState()
    return draw


def _doc(buf, title):
    return SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=16 * mm, bottomMargin=16 * mm, title=title)


# ------------------------------------------------------------------ circulation map
ROLE_BY_CHAIN = {"arrival": "nh", "op": "op", "op_board": "shuttle", "shuttle": "shuttle", "ip": "walk", "walk": "walk", "alt": None}


def _ratio_colour(r):
    if r is None:
        return "#7f8c8d"
    if r >= 0.95:
        return "#c0392b"
    if r >= 0.8:
        return "#e67e22"
    if r >= 0.6:
        return "#f1c40f"
    return "#27ae60"


def circulation_geojson(cfg: dict, m0: dict, corridor: dict, precinct: dict) -> dict:
    bn = {b["id"]: b for b in m0["bottlenecks"]}
    ttc = {x["id"]: x for x in m0["answers"]["q3_time_to_capacity"]}
    feats = []

    def add(f, node, label):
        b = bn.get(node, {})
        t = ttc.get(node, {})
        p = {"name": f["properties"].get("name"), "node": node, "label": label, "capacity": b.get("capacity"), "peak_ratio": b.get("peak_ratio"),
             "peak_at": b.get("peak_at"), "rank": b.get("rank"), "time_to_capacity_min": t.get("minutes", b.get("time_to_capacity_min")),
             "fill_now": t.get("fill_now"), "colour": _ratio_colour(b.get("peak_ratio")), "tag": "SIM"}
        feats.append({"type": "Feature", "geometry": f["geometry"], "properties": p})

    for f in corridor["features"]:
        pr = f["properties"]
        ch = pr.get("chain")
        if ch in ROLE_BY_CHAIN and ROLE_BY_CHAIN[ch]:
            add(f, ROLE_BY_CHAIN[ch], {"arrival": "NH arrivals", "op": "Outer Parking", "op_board": "Boarding bays", "shuttle": "Shuttle OP -> IP",
                                       "ip": "Inner Parking", "walk": "Walk IP -> holding"}[ch])
            if f["geometry"]["type"] == "LineString":
                feats.extend(_arrows(f["geometry"]["coordinates"], ROLE_BY_CHAIN[ch]))
        elif ch == "alt":
            feats.append({"type": "Feature", "geometry": f["geometry"], "properties": {"name": pr.get("name"), "node": "alt", "label": "Alternate (standby)",
                                                                                        "colour": "#7f8c8d", "tag": "SIM"}})
        elif pr.get("junction"):
            feats.append({"type": "Feature", "geometry": f["geometry"], "properties": {"name": pr.get("name"), "node": pr["junction"], "label": "Junction",
                                                                                        "colour": "#34495e", "tag": "SIM"}})
    for f in precinct["features"]:
        n = (f["properties"].get("name") or "")
        if f["properties"].get("pk_type") == "holding_area":
            add(f, "hold_w" if "West" in n else "hold_e", n)
        elif f["properties"].get("pk_type") == "ghat":
            add(f, "ghat_main" if "Ghat A" in n else "ghat_alt", n)
    return {"type": "FeatureCollection", "features": feats, "properties": {"title": "Circulation map - baseline Snan day (SIM)",
                                                                           "bottlenecks": m0["bottlenecks"], "now": m0["answers"]["now"]}}


def _arrows(coords, node, every=4):
    out = []
    for i in range(1, len(coords), max(1, len(coords) // every)):
        (x0, y0), (x1, y1) = coords[i - 1][:2], coords[i][:2]
        brg = (math.degrees(math.atan2(x1 - x0, y1 - y0)) + 360) % 360
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [(x0 + x1) / 2, (y0 + y1) / 2]},
                    "properties": {"arrow": True, "bearing_deg": round(brg, 1), "node": node, "tag": "SIM"}})
    return out


def _map_drawing(gj: dict, width=180 * mm, height=120 * mm) -> Drawing:
    xs, ys = [], []

    def walk(c):
        if isinstance(c[0], (int, float)):
            xs.append(c[0])
            ys.append(c[1])
        else:
            for x in c:
                walk(x)

    for f in gj["features"]:
        walk(f["geometry"]["coordinates"])
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    k = math.cos(math.radians((y0 + y1) / 2))
    sx = (width - 10) / max((x1 - x0) * k, 1e-9)
    sy = (height - 10) / max(y1 - y0, 1e-9)
    s = min(sx, sy)

    def pt(c):
        return 5 + (c[0] - x0) * k * s, 5 + (c[1] - y0) * s

    d = Drawing(width, height)
    for f in sorted(gj["features"], key=lambda f: f["geometry"]["type"] != "Polygon"):
        g, p = f["geometry"], f["properties"]
        col = colors.HexColor(p.get("colour", "#555555"))
        if g["type"] == "Polygon":
            pts = [v for c in g["coordinates"][0] for v in pt(c)]
            d.add(RLPolygon(pts, fillColor=col, strokeColor=colors.black, strokeWidth=0.3, fillOpacity=0.5))
        elif g["type"] == "LineString":
            pts = [v for c in g["coordinates"] for v in pt(c)]
            d.add(PolyLine(pts, strokeColor=col, strokeWidth=2.2 if p.get("node") != "alt" else 1, strokeDashArray=None if p.get("node") != "alt" else [3, 2]))
        elif g["type"] == "Point" and p.get("arrow"):
            cx, cy = pt(g["coordinates"])
            a = math.radians(p["bearing_deg"])
            tip = (cx + 5 * math.sin(a), cy + 5 * math.cos(a))
            l = (cx + 3 * math.sin(a + 2.5), cy + 3 * math.cos(a + 2.5))
            r = (cx + 3 * math.sin(a - 2.5), cy + 3 * math.cos(a - 2.5))
            d.add(RLPolygon([*tip, *l, *r], fillColor=colors.black, strokeColor=None))
        if p.get("rank") and g["type"] != "Point":
            c = g["coordinates"][0][0] if g["type"] == "Polygon" else g["coordinates"][len(g["coordinates"]) // 2]
            cx, cy = pt(c)
            d.add(Circle(cx, cy, 5, fillColor=colors.white, strokeColor=col, strokeWidth=1))
            d.add(String(cx - 2, cy - 2.5, str(p["rank"]), fontSize=6))
    return d


def circulation_pdf(gj: dict, m0: dict) -> bytes:
    buf = io.BytesIO()
    ss = _styles()
    doc = _doc(buf, "Circulation map (SIM)")
    st = [Paragraph("Circulation map - baseline Snan day (SIM corridor)", ss["Title"]),
          Paragraph(f"OP -> MSRTC shuttle -> IP -> walk -> holding -> ghat. Colours: worst demand/capacity over the day "
                    f"(green &lt; 0.6, yellow &lt; 0.8, orange &lt; 0.95, red &ge; 0.95). Numbers = bottleneck rank. Snapshot {m0['answers']['now']['clock']}.",
                    ss["small"]), Spacer(1, 3 * mm), _map_drawing(gj), Spacer(1, 3 * mm),
          Paragraph("Ranked bottlenecks", ss["Heading3"])]
    rows = [["#", "Node", "Capacity", "Peak demand/capacity", "Peak at", "Minutes to 95 %"]]
    for b in m0["bottlenecks"]:
        rows.append([b["rank"], b["name"], b["capacity"], _fmt(b["peak_ratio"], 2), b["peak_at"], _fmt(b["time_to_capacity_min"])])
    st.append(_table(rows, [8 * mm, 60 * mm, 40 * mm, 30 * mm, 18 * mm, 24 * mm]))
    st += [Spacer(1, 3 * mm), Paragraph("Time to capacity from the snapshot", ss["Heading3"])]
    rows = [["Node", "Fill now", "Minutes to 95 %", "At"]]
    for x in m0["answers"]["q3_time_to_capacity"]:
        rows.append([x["name"], f"{x['fill_now']:.0%}", _fmt(x["minutes"]), x["at"] or "-"])
    st.append(_table(rows, [70 * mm, 25 * mm, 30 * mm, 25 * mm]))
    doc.build(st, onFirstPage=_hf("Circulation map (SIM)"), onLaterPages=_hf("Circulation map (SIM)"))
    return buf.getvalue()


# ------------------------------------------------------------------ registers
def registers_xlsx(cfg: dict, feeds_meta: list[dict], sens: dict[str, dict] | None = None, accuracy: dict | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    head = Font(bold=True)
    fill = PatternFill("solid", fgColor="E8EEF5")

    def sheet(ws, header, rows, widths):
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill = head, fill
        for r in rows:
            ws.append(r)
        for i, w in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = w
        ws.freeze_panes = "A2"

    ws = wb.active
    ws.title = "Assumption Register"
    rows = []
    for i, a in enumerate(assumptions(cfg), 1):
        val = a["value"] if isinstance(a["value"], (int, float, str)) else str(a["value"])
        rows.append([f"A{i:03d}", a["path"], val, a["unit"], a["justification"], a["source"], a["sens"] if a["sens"] is not None else "",
                     "SIM" if "SIM" in a["source"] or a["source"].startswith(("HCM", "IRC")) else "issued"])
    sheet(ws, ["ID", "Parameter", "Value", "Unit", "Justification", "Source", "Sensitivity band (+/-)", "Status"], rows, [7, 42, 22, 14, 60, 22, 12, 9])
    ws = wb.create_sheet("Synthetic Data Register")
    sheet(ws, ["Feed", "Name", "Unit", "Cadence (min)", "Seed", "Tag", "Generator", "Used by"],
          [[f["key"], f["name"], f["unit"], f["cadence_min"], f["seed"], f["tag"], f["generator"], f["used_by"]] for f in feeds_meta],
          [14, 36, 18, 12, 8, 6, 70, 10])
    for sc, s in (sens or {}).items():
        ws = wb.create_sheet(f"Sensitivity {sc.upper()}")
        sheet(ws, ["Parameter", "Base value", f"KPI at -{s['delta']:.0%}", f"KPI at +{s['delta']:.0%}", "Swing", "Action flips"],
              [[r["path"], r["value"] if not isinstance(r["value"], dict) else str(r["value"]), r.get("low"), r.get("high"), r["swing"],
                "; ".join(f"{x['side']}: {x['decision']}" for x in r["flips"])] for r in s["rows"]], [44, 12, 14, 14, 10, 70])
        ws.insert_rows(1)
        ws["A1"] = f"KPI: {s['kpi']} (base {s['base']}). {s['method']}"
    if accuracy:
        ws = wb.create_sheet("VA accuracy")
        sheet(ws, ["Camera", "Condition", "Pipeline", "Frames", "MAE (persons)", "MAPE %", "Bias"],
              [[r["camera"], r["condition"], r["pipeline"], r["n"], r["mae"], r["mape_pct"], r["bias"]] for r in accuracy.get("rows", [])],
              [14, 12, 12, 8, 12, 10, 10])
    ws = wb.create_sheet("Overrides")
    sheet(ws, ["Issued file (git-ignored poc/private/)"], [[x] for x in cfg.get("_overrides", [])] or [["none - all values SIM"]], [60])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ model card (2 pages)
MODELS = [
    ("M0 - Corridor chain (stock-flow)",
     "Minute-step stock-flow model NH -> OP -> MSRTC shuttle (discrete fleet) -> IP -> walk -> holding -> ghat -> return.",
     "Hourly demand profile, mode share, vehicle mix and occupancy, OP bays and entry rate, fleet / capacity / speed, IP bays, walk width, holding "
     "capacity and release batches, ghat area and dwell.",
     "Counts per node (Q1), leg times and queues (Q2), time to capacity (Q3), supply vs demand per interface (Q4), ranked bottlenecks (Q5), "
     "circulation map.",
     "Deterministic means; no individual behaviour; walk speed from Weidmann fundamental diagram; dwell fixed per ghat."),
    ("M1 - Flood forecast + evacuation",
     "SCS-CN runoff + triangular unit hydrograph per catchment; dam release lagged and routed (translation + linear reservoir); stage from "
     "rating curve; 50-member ensemble (rain, release timing, attenuation, rating). Evacuation: exit capacity = specific flow x width, "
     "P90 clearance at -15 % flow / -20 % speed, deadline = P10 water arrival - margin; crowd pressure rho Var(v) at exits; "
     "upstream cascade re-run on M0.",
     "Rain depth / duration, dam release schedule, catchment CN / tc / lag, rating curve, element levels, exits and widths, live crowd.",
     "Water arrival per ghat element (P10/P50/P90), latest safe trigger, clearance, 10-min corridor phasing, exit pressure, timed upstream actions.",
     "Lumped hydrology, no 2-D inundation; rating extrapolated above the table; clearance assumes compliance after a 3-min reaction."),
    ("M2 - Junction incident",
     "Lane-group deterministic queueing at 10 s; HCM incident capacity factors; Webster retiming; BPR for alternate routes; "
     "lognormal clearance (30-draw Monte-Carlo); queue length from jam density; spillback to upstream junction and OP exit; "
     "J1 delays and OP stall fed back into M0.",
     "Arm demand, turn shares, lanes, signal plan, saturation flow, clearance distributions, alternates, VMS compliance.",
     "Arm queues and lengths, spillback times and probabilities, playbook step effects, recovery time, effect on shuttles / OP.",
     "Average-capacity signal model (no cycle-level platoons); no lane-changing friction beyond the HCM factors."),
]


def model_card_pdf(cfg: dict, calib: dict | None = None) -> bytes:
    buf = io.BytesIO()
    ss = _styles()
    doc = _doc(buf, "Model Card (SIM)")
    st = [Paragraph("Model Card - Corridor Digital Twin POC", ss["Title"]),
          Paragraph(f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. Inputs: {len(assumptions(cfg))} register entries, "
                    f"{'issued overrides: ' + ', '.join(cfg['_overrides']) if cfg.get('_overrides') else 'all SIM'}.", ss["small"])]
    for name, method, inputs, outputs, lim in MODELS:
        st += [Paragraph(name, ss["Heading3"]),
               _table([["Method", Paragraph(method, ss["small"])], ["Inputs", Paragraph(inputs, ss["small"])],
                       ["Outputs", Paragraph(outputs, ss["small"])], ["Limitations", Paragraph(lim, ss["small"])]],
                      [25 * mm, 155 * mm], header=False)]
    st += [Paragraph("Validation status", ss["Heading3"])]
    rows = [["Check", "Result", "Note"]]
    if calib:
        rows.append(["M1 hydrograph vs SIM observed event", f"peak {calib['peak_error_pct']:+.1f} %, timing {calib['timing_error_min']:+.0f} min, NSE {calib['nse']:.3f}",
                     "synthetic event - to be repeated on gauge records"])
    rows += [["M0 vs counts", "pending issued counts", "compare node counts per 15 min"],
             ["M2 vs incident logs", "pending issued logs", "compare queue lengths and clearance"],
             ["VA counts vs hand counts", "see VA accuracy sheet", "per camera, day / night, before / after fix"]]
    st.append(_table(rows, [60 * mm, 60 * mm, 60 * mm]))
    st += [Paragraph("Intended use", ss["Heading3"]),
           Paragraph("Decision support for the ICCC and field agencies during the POC: planning baseline, what-if, and drill rehearsal. "
                     "Not for unattended control; every action is approved by an authorised officer. Results are estimates on SIM inputs.", ss["small"])]
    doc.build(st, onFirstPage=_hf("Model Card (SIM)"), onLaterPages=_hf("Model Card (SIM)"))
    return buf.getvalue()


# ------------------------------------------------------------------ walkthrough note (<= 10 pages)
def walkthrough_pdf(cfg: dict, results: dict, stages: dict, sens: dict, accuracy: dict | None = None) -> bytes:
    buf = io.BytesIO()
    ss = _styles()
    doc = _doc(buf, "Walkthrough Note (SIM)")
    st = [Paragraph("Walkthrough Note - Corridor Digital Twin POC", ss["Title"]),
          Paragraph("Three scenarios walked through DETECT -> CONNECT -> FORESEE -> AI ENGINE -> ENABLE -> ACT on declared SIM inputs. "
                    "Each scenario ends with the three probes: change an input live, what the model got wrong, and sensitivity.", ss["BodyText"])]
    titles = {"m0": "M0 - Baseline Snan day", "m1": "M1 - Ghat flood and 60-minute evacuation", "m2": "M2 - Shuttle breakdown at J1"}
    for sc in ("m0", "m1", "m2"):
        if sc not in results:
            continue
        r = results[sc]
        st += [PageBreak(), Paragraph(titles[sc], ss["Heading2"])]
        rows = [["Stage", "What", "Result (summary)"]]
        for s in stages[sc]:
            rows.append([s["stage"], Paragraph(s["what"], ss["small"]), Paragraph(_summ(s.get("result")), ss["small"])])
        st.append(_table(rows, [22 * mm, 55 * mm, 103 * mm]))
        st.append(Spacer(1, 3 * mm))
        st.append(_scenario_chart(sc, r))
        st.append(Paragraph("Probe 1 - change an input live", ss["Heading4"]))
        st.append(Paragraph("Every Assumption Register value can be changed in the console (what-if); the scenario re-runs in under 5 s "
                            "and the decision and KPIs are compared side by side.", ss["small"]))
        st.append(Paragraph("Probe 2 - what the model got wrong", ss["Heading4"]))
        st.append(Paragraph(_wrong(sc, r), ss["small"]))
        s = sens.get(sc)
        if s:
            st.append(Paragraph(f"Probe 3 - sensitivity of {s['kpi']} (base {_fmt(s['base'], 2)}), +/- {s['delta']:.0%}", ss["Heading4"]))
            rows = [["Parameter", "Low", "High", "Swing", "Action flips"]]
            for x in s["rows"][:8]:
                rows.append([x["path"], _fmt(x.get("low"), 2), _fmt(x.get("high"), 2), _fmt(x["swing"], 2),
                             Paragraph("; ".join(f"{f['side']}: {f['decision']}" for f in x["flips"]) or "-", ss["small"])])
            st.append(_table(rows, [60 * mm, 18 * mm, 18 * mm, 16 * mm, 68 * mm]))
    if accuracy and accuracy.get("rows"):
        st += [PageBreak(), Paragraph("Video analytics - hand count vs model", ss["Heading2"])]
        rows = [["Camera", "Condition", "Pipeline", "Frames", "MAE", "MAPE %", "Bias"]]
        for x in accuracy["rows"]:
            rows.append([x["camera"], x["condition"], x["pipeline"], x["n"], _fmt(x["mae"]), _fmt(x["mape_pct"]), _fmt(x["bias"])])
        st.append(_table(rows))
    doc.build(st, onFirstPage=_hf("Walkthrough Note (SIM)"), onLaterPages=_hf("Walkthrough Note (SIM)"))
    return buf.getvalue()


def _summ(x, depth=0) -> str:
    if x is None:
        return "-"
    if isinstance(x, (int, float, str, bool)):
        return _fmt(x, 2)
    if isinstance(x, dict):
        items = list(x.items())[:8]
        return "; ".join(f"{k}: {_summ(v, depth + 1) if depth < 1 else (_fmt(v, 2) if not isinstance(v, (dict, list)) else '...')}" for k, v in items)
    if isinstance(x, list):
        if not x:
            return "-"
        if isinstance(x[0], dict):
            keys = [k for k in x[0] if k not in ("why", "effect", "agency_role")][:4]
            return "<br/>".join(", ".join(f"{k} {_fmt(e.get(k), 1) if not isinstance(e.get(k), (dict, list)) else '...'}" for k in keys) for e in x[:6])
        return ", ".join(_fmt(e) for e in x[:10])
    return str(x)


def _scenario_chart(sc, r):
    if sc == "m0":
        s = r["series"]
        xs = [x["min"] for x in s]
        return line_chart([("OP fill %", xs, [100 * x["op_fill"] for x in s]),
                           ("Holding max fill %", xs, [100 * max(x["holding_fill"].values()) for x in s]),
                           ("Ghat max fill %", xs, [100 * max(x["ghat_fill"].values()) for x in s])], "fill % vs minutes from 03:00")
    if sc == "m1":
        s = r["forecast"]["series"]
        xs = [x["min"] for x in s]
        return line_chart([("River flow m3/s / 10", xs, [x["q"] / 10 for x in s]), ("Dam at gauge / 10", xs, [x["dam_at_gauge"] / 10 for x in s])],
                          "flow vs forecast minutes")
    s = r["playbook"]
    na, pl = s["no_action"]["series"], s["with_plan"]["series"]
    arm = r["input"]["arm"]
    return line_chart([("Queue m, no action", [x["min"] for x in na], [x["length_m"][arm] for x in na]),
                       ("Queue m, playbook", [x["min"] for x in pl], [x["length_m"][arm] for x in pl])], "queue length vs minutes")


def _wrong(sc, r) -> str:
    if sc == "m1":
        c = r.get("calibration", {})
        return (f"Against the SIM observed event the hydrograph peak was {c.get('peak_error_pct', 0):+.1f} % off (NSE {c.get('nse', 0):.3f}); "
                "the lumped model under-predicts sharp local peaks. The rating curve is extrapolated above the highest table point.")
    if sc == "m2":
        return ("The average-capacity signal model smooths platoons, so the first 1-2 cycles after the incident are under-estimated; "
                "lane-change friction beyond the HCM factor is not represented.")
    return ("Dwell at the ghats is fixed per ghat, so a surge of long dwells (special muhurat) is not captured; walk speed uses one "
            "fundamental diagram for the whole route; return flows are lagged by a fixed 45 min.")
