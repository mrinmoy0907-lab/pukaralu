"""PoC Explainer – one HTML document that explains the Godavari Pushkaralu PoC end to end:
walkthrough note (solution, data / feeds, workflows, mapping to Pushkaralu 2027), the three scenarios through the six
stages, the models (crowd and flood) with their inputs, demo-day protocol and probe questions, and the annexes
(Assumption Register, Synthetic Data Register, model cards). Tables are generated from the code's registers so the
document always matches what the portal runs.

    python -m app.poc.explainer ../docs/POC_Explainer.html
"""
import datetime as _dt
import html
import sys

from . import flood, junction as JN, layout as LY
from .registers import MODELS, SYNTH, assumptions

E = html.escape


def _table(head, rows, cls=""):
    th = "".join(f"<th>{E(str(h))}</th>" for h in head)
    tr = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table class="{cls}"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>'


def _num(x):
    return f"{x:,}" if isinstance(x, (int, float)) else E(str(x))


CHAIN_SVG = """
<svg viewBox="0 0 980 150" role="img" aria-label="POC access chain" class="chain">
  <defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>
  <g font-size="12" text-anchor="middle">
    {boxes}
  </g>
  <path d="M60 118 C 300 150, 680 150, 920 118" fill="none" stroke="var(--c2)" stroke-width="2" stroke-dasharray="6 4" marker-end="url(#ar)"/>
  <text x="490" y="146" font-size="11" text-anchor="middle" fill="var(--muted)">egress: ghats → Gowthami riverfront road → IP → return shuttle → OP → vehicles leave</text>
</svg>"""
NODES = [("NH-16 (Vijayawada)", "3 lanes / dir"), ("Outer Parking", "OP · J0"), ("APSRTC shuttle", "1,800 buses · J1"), ("Inner Parking", "IP"),
         ("Walk corridor", "FOB · river crossing"), ("Holding areas", "S1 · S2 · S3"), ("Gowthami riverfront ghats", "Saraswathi Ghat · Ayyappa Ghat · Gowthami")]


def _chain():
    out = []
    w, gap = 118, 22
    for i, (a, b) in enumerate(NODES):
        x = 10 + i * (w + gap)
        out.append(f'<rect x="{x}" y="30" width="{w}" height="62" rx="10" fill="var(--box)" stroke="var(--c1)" stroke-width="1.5"/>'
                   f'<text x="{x + w / 2}" y="56" font-weight="700" fill="var(--text)">{E(a)}</text>'
                   f'<text x="{x + w / 2}" y="76" font-size="10.5" fill="var(--muted)">{E(b)}</text>')
        if i < len(NODES) - 1:
            out.append(f'<line x1="{x + w + 2}" y1="61" x2="{x + w + gap - 2}" y2="61" stroke="var(--c1)" stroke-width="2" marker-end="url(#ar)" style="color:var(--c1)"/>')
    return CHAIN_SVG.replace("{boxes}", "".join(out))


CSS = """
:root { --bg:#f6f7f9; --paper:#fff; --text:#18202b; --muted:#5b6675; --line:#dde2e8; --c1:#1f5fbf; --c2:#16a085; --box:#eef4fd; --warn:#b9770e; --tag:#fff4d6; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --bg:#0f141b; --paper:#161d27; --text:#e7ecf2; --muted:#9aa6b4; --line:#2a3442; --c1:#6ea8ff; --c2:#3fd0a8; --box:#1b2737; --warn:#f0b74a; --tag:#3a3020; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--text); font:15px/1.55 "Segoe UI", system-ui, -apple-system, Roboto, sans-serif; }
main { max-width: 1060px; margin: 0 auto; padding: 24px 16px 60px; }
section { background:var(--paper); border:1px solid var(--line); border-radius:12px; padding:22px 26px; margin:0 0 18px; box-shadow:0 1px 2px rgba(0,0,0,.04), 0 6px 18px rgba(0,0,0,.05); }
h1 { font-size: 28px; margin: 0 0 6px; } h2 { font-size: 21px; margin: 0 0 12px; border-bottom: 2px solid var(--c1); padding-bottom: 6px; }
h3 { font-size: 16.5px; margin: 18px 0 8px; } h4 { font-size: 14.5px; margin: 14px 0 6px; color: var(--c1); }
p { margin: 6px 0 10px; } .muted { color: var(--muted); } .small { font-size: 13px; }
table { border-collapse: collapse; width: 100%; margin: 8px 0 14px; font-size: 13px; }
th, td { border: 1px solid var(--line); padding: 6px 8px; text-align: left; vertical-align: top; }
th { background: var(--box); font-weight: 650; }
.tag { display:inline-block; background:var(--tag); color:var(--warn); border:1px solid var(--warn); border-radius:5px; font-size:11px; font-weight:700; padding:0 6px; }
.kv { display:grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap:10px; margin:10px 0 14px; }
.kv div { background:var(--box); border-radius:8px; padding:10px 12px; } .kv b { display:block; font-size:19px; } .kv span { font-size:12px; color:var(--muted); }
.stages { display:grid; grid-template-columns: 130px 1fr; gap:0; border:1px solid var(--line); border-radius:8px; overflow:hidden; margin:8px 0 14px; font-size:13.5px; }
.stages > div { padding:8px 10px; border-bottom:1px solid var(--line); } .stages > div:nth-child(odd) { background:var(--box); font-weight:700; color:var(--c1); }
.eq { font-family: "Cambria Math", Georgia, serif; background:var(--box); padding:6px 10px; border-radius:6px; display:inline-block; margin:2px 0; }
.chain { width:100%; height:auto; color:var(--c1); }
nav.toc ol { columns: 2; font-size: 14px; } nav.toc a { color: var(--c1); text-decoration: none; }
.cover { background: linear-gradient(135deg, var(--box), var(--paper)); }
@media (max-width: 700px) { nav.toc ol { columns: 1; } .stages { grid-template-columns: 1fr; } section { padding: 16px; } table { display:block; overflow-x:auto; } }
@media print { body { background:#fff; } section { box-shadow:none; break-inside: avoid-page; } .pb { break-before: page; } }
"""


def build(today=None):
    today = today or _dt.date.today().isoformat()
    val = flood.validate_2026()
    fc = flood.forecast(flood.DEFAULT_INPUTS, 0)
    A = assumptions()
    av = {a["id"]: a for a in A}

    def a(i):
        x = av[i]
        return f"{_num(x['value'])} {E(x['unit'])}".strip()

    cov = [
        ("five baseline questions (vehicles / pilgrims per node, speed and queues, next zone to fill, keeping pace, department to act)", "POC Scenarios ▸ Baseline day Baseline Snanam Day – “Live status” tab (each row opens its location on the map)"),
        ("Common operating picture; click a zone for load, trend and next-hour forecast", "Baseline day map: OP, IP, holding areas and ghats are clickable; chart shows the last hours and the next 3 h"),
        ("Key deliverable: circulation map with flow direction, safe capacity per zone and walking route, time to fill, ranked bottlenecks", "Baseline day map arrows + “Bottlenecks”, “Time to fill”, “Walking routes” tabs"),
        ("Early warning and alert hand-offs to departments", "POC-* alerts in Alerts & Tasks, each with its owner department; acknowledge → escalate → act → close with audit"),
        ("flood forecast from rainfall and dam release: which ghats, how deep, when", "Ghat flood page: hydrograph P10/P50/P90, step-by-step flood map, FORESEE table"),
        ("evacuation routes and gates, corridors switched entry → exit, operator controls gates", "Ghat flood “Ghats – last way out”, “Upstream pauses and switches”; approve to execute"),
        ("what to pause upstream; stampede-like risk at pinch points; everyone out before the water", "Ghat flood pause schedule, cascade peaks, pinch-point risk; verdict KPI"),
        ("Ghat flood timeline T−120 / T−60 / T0", "Ghat flood start screen timeline; scenario clock on every Ghat flood screen"),
        ("lanes and arms lost and for how long; queue growth and spillback per arm to J0 and OP", "Shuttle incident junction schematic with time slider, queue chart with J0 / OP lines, KPIs"),
        ("traffic-police step-by-step actions; detours round the incident found on the road network (choose one) and the load they take; upstream hold and phased release", "Shuttle incident playbook P1–P6 with what each step saves; J4 extra load; held volume"),
        ("Shuttle incident timeline T+0 / T+15 / T+45", "Shuttle incident “T+0 · T+15 · T+45” table"),
        ("Six-stage walkthrough DETECT → CONNECT → FORESEE → AI ENGINE → ENABLE → ACT", "Six-stage panel on the Ghat flood and Shuttle incident pages"),
        ("“Not measured” when a camera fails", "DETECT stage and Count Check flag any camera that stops reporting"),
        ("Probe Q1 – change one input live", "Ghat flood “Change an input live”; Shuttle incident playbook toggles"),
        ("Probe Q2 – what the model got wrong on the footage and the fix", "Count Check page – “Detector error and correction”"),
        ("Probe Q3 – which assumption most changes the action", "“Run sensitivity” on Ghat flood / Shuttle incident and Registers ▸ Sensitivity (tornado)"),
        ("Model count vs hand count per camera, day / night, before / after; camera views vs zone map; people per m² per zone", "Count Check page"),
        ("Assumption Register, Synthetic Data Register, model card annex", "Registers & Models page; Annexes A–C of this document"),
        ("Synthetic feeds tagged SIM, reproducible injects", "SIM tag on every POC page; fixed seeds (Annex B)"),
    ]

    chain_rows = [
        ("NH-16 (Vijayawada) approach", "BPR link, 3 lanes per direction (+2 contraflow at the night peak), queue at the OP entry", f"{a('R01')}; {a('R02')}"),
        ("Outer Parking (OP)", "Vehicles by type; capacity in ECS sized from a baseline day; entry lanes", f"entry {a('R05')}"),
        ("J0 – OP exit junction", "Upstream junction for Shuttle incident spillback", "—"),
        ("APSRTC shuttle OP → IP", "Agent per bus: boarding, ride via J1, alighting, return load", f"fleet {a('S01')}; {a('S02')}/bus; {a('S03')}"),
        ("J1 – Pathardi Phata", "Busy junction; default Shuttle incident incident location (any point on the shuttle route can be chosen)", f"{a('J01')}"),
        ("Inner Parking (IP)", "Alighting plaza; return-shuttle queue", "—"),
        ("Pedestrian corridor", "Cells W1–W6 (IP plaza, Morampudi approach, FOB, river crossing, Gowthami riverfront road); Weidmann speed", E(str(av['P04']['value']))),
        ("Holding areas S1 / S2 / S3", "Fill by free space; batch release every 10 min to the ghats", f"{a('H01')}"),
        ("Gowthami riverfront ghats", "Saraswathi Ghat, Ayyappa Ghat, Gowthami Ghat; dip time; one-way exit", f"{a('G02')} dip"),
        ("Egress", "Cells E1–E3 back to IP → return shuttles → OP → vehicles leave", "—"),
    ]

    crowd_inputs = [
        ("Chain model (Baseline day, MC-1)", "Peak-day pilgrims on the corridor (16.6 L), vehicle mix (bus 18,260 · car 83,000 · 2W 37,727 · auto 23,714), occupancy per vehicle, hourly arrival profile, drop-off share 5%, OP / IP bays, shuttle fleet and speed, corridor cell widths and lengths, holding capacity and release interval, ghat capacity and dip time, live gate / holding controls",
         "Vehicles and pilgrims per node, flows, queues and waits, time to fill, bottlenecks, department to act"),
        ("Pedestrian speed–density (Weidmann)", "Free speed 1.2 m/s, jam density 5.4 p/m², specific flow 1.3 p/m/s", "Speed and capacity of each walking cell and exit"),
        ("Evacuation planner (Ghat flood, MC-3)", "People per ghat level (CCTV / twin), exit widths, flood time per level (from the flood model), pre-movement time, safety margin", "Clearance time per ghat, latest start, extra exits / contraflow, upstream pause times, pinch-point risk"),
        ("Junction queue model (Shuttle incident, MC-4)", "Shuttle flow through J1 (measured from the bus agents), local traffic, lanes, green split, saturation flow, blocked lanes and clearance time, playbook steps", "Queue per arm, spillback times, recovery time, value of each step"),
        ("People-flow walkers (MC-7)", "Arrival rate per gate, destinations, gate state, pedestrian network and approach lanes", "Walker positions → camera messages → density, counter-flow and reversal alerts"),
        ("Crowd simulation and drills (UC-05, MC-8)", "Arrival curve, origin shares, alternate routes, gate regulation, holding, closures", "Density per zone per minute, minutes above critical, clearance time"),
        ("Crowd forecast (P-07, MC-6)", "Density history, day profile, ritual calendar", "P10 / P50 / P90 density at +30 … +120 min"),
        ("Crowd analytics on CCTV (MC-5)", "Video frames, camera pose and control points", "Count and density per camera and zone; “not measured” on failure"),
    ]

    flood_inputs = [
        ("Rainfall", "mm/h over each sub-catchment, storm duration and timing (synthetic feed)", "SCS-CN runoff"),
        ("Sub-catchments", "Polavaram dam 373 km² (CN 78) · Torrigadda 32 km² (CN 85) · Rajamahendravaram urban 28 km² (CN 92) · Kambala / Gowthami drains 95 km² (CN 88)", "SCS-CN + unit hydrograph"),
        ("Polavaram dam", "Live storage ≈ 2,130 Mm³ (assumed), start level %, operator release schedule (cusecs), gated spillway up to 50 lakh cusecs (9 gates), ~15 km upstream", "Level-pool reservoir"),
        ("Travel time", "Polavaram → Godavari Bridge gauge ≈ 2.3 h (observed 19-09-2008)", "Muskingum K (4 reaches), X = 0.2"),
        ("Rating tables", "Saraswathi Ghat (assumed): " + ", ".join(f"{q / 100000:g} L→{rl}" for q, rl in flood.SARASWATHI) + " (lakh cusecs → RL m); Gowthami = Saraswathi − 0.25 m; Ayyappa interpolated", "Stage per ghat (log-Q interpolation)"),
        ("Ghat levels", "Saraswathi: steps RL 14.6–16.4, platform 17.0, ghat-parallel road 17.8. Gowthami: deck and approach road 17.5, retaining wall top 18.8. Ayyappa interpolated (declared synthetic)", "Which step / platform / road goes under"),
        ("Regulatory lines", "Blue line (25-yr) 2,093 cumecs; red line (100-yr) 2,676 / 3,517 cumecs at Godavari Bridge gauge", "Context lines on the hydrograph"),
        ("Calibration event", "Assumed reference flood at the Godavari Bridge gauge, peak 25.8 lakh cusecs (order of the July 2022 flood)", "Replay through the rating tables"),
        ("River gauge", "Discharge at the ghats every 5 min (synthetic, ±3% instrument noise)", "Bias correction of the forecast"),
    ]

    playbook = [(f"<b>{p[0]}</b>", f"T+{p[1]} min", E(p[2]), E(p[3]), E(p[4])) for p in JN.PLAYBOOK]

    walk = [(c[0], E(c[1]), f"{c[2]} × {c[3]} m") for c in LY.WALK_CELLS]

    ann_a = _table(["ID", "Group", "Item", "Value", "Unit", "Justification", "Source"],
                   [(f"<b>{x['id']}</b>", E(x["group"]), E(x["item"]), _num(x["value"]), E(x["unit"]), E(x["basis"]),
                     "assumed") for x in A], "small")
    ann_b = _table(["Feed", "Fields", "Generation logic", "Range", "Seed", "Anchor"],
                   [(f"<b>{E(s['feed'])}</b> <span class=tag>SIM</span>", E(s["fields"]), E(s["logic"]), E(s["range"]), E(s["seed"]), E(s["anchor"])) for s in SYNTH], "small")
    ann_c = "".join(f"<h4>{m['id']} · {E(m['name'])}</h4>" + _table(["", ""], [("Technique", E(m["technique"])), ("Inputs", E(m["inputs"])), ("Outputs", E(m["outputs"])),
                                                                              ("Training / calibration", E(m["training"])), ("Validation", E(m["validation"])), ("Limits", E(m["limits"]))], "small")
                    for m in MODELS)

    first_lv = sorted([(l["t_flood_min"], g, l["label"]) for g, d in fc["ghats"].items() for l in d["levels"] if not l["wet_at_start"] and l["t_flood_min"] is not None])[:3]

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>POC Explainer</title><style>{CSS}</style></head>
<body><main>
<section class="cover">
  <div class="muted small">Rajamahendravaram–Kovvur Pushkaralu 2027 · Digital Twin POC · {today}</div>
  <h1>PoC Explainer – Godavari Pushkaralu 2027 Digital Twin</h1>
  <p>This note explains the Proof of Concept for Rajamahendravaram and Kovvur: what the solution shows, the data and feeds it uses, the workflows,
  the baseline day (Baseline day) and the two scenarios (Ghat flood ghat flood and 60-minute evacuation, Shuttle incident shuttle incident at a busy junction) walked through the six stages,
  the models with their inputs, the demo-day protocol and the annexes. <b>Everything in the POC runs on simulated data</b>; every simulated feed carries the <span class="tag">SIM</span> tag
  and is listed in the Synthetic Data Register (Annex B).</p>
  <div class="kv">
    <div><b>1 corridor</b><span>NH-16 (Vijayawada) → OP → shuttle → IP → walk → holding → Gowthami riverfront ghats</span></div>
    <div><b>3 scenarios</b><span>Baseline day baseline · Ghat flood flood + evacuation · Shuttle incident junction incident</span></div>
    <div><b>{len(MODELS)} models</b><span>crowd, flood, evacuation, traffic, video analytics, forecast</span></div>
    <div><b>{len(A)} assumptions</b><span>each with value, unit and justification</span></div>
    <div><b>{len(SYNTH)} synthetic feeds</b><span>logic, range and seed for each</span></div>
  </div>
  <nav class="toc"><b>Contents</b><ol>
    <li><a href="#s1">The solution in one page</a></li><li><a href="#s2">Study area and access chain</a></li><li><a href="#s3">Data and feeds</a></li>
    <li><a href="#s4">Models and their inputs</a></li><li><a href="#s5">Workflows and role views</a></li><li><a href="#s6">baseline Snanam day</a></li>
    <li><a href="#s7">ghat flood and 60-minute evacuation</a></li><li><a href="#s8">shuttle breakdown / accident on the shuttle route</a></li>
    <li><a href="#s9">Demo-day protocol and probe questions</a></li><li><a href="#s10">Mapping to Pushkaralu 2027</a></li>
    <li><a href="#aa">Annex A – Assumption Register</a></li><li><a href="#ab">Annex B – Synthetic Data Register</a></li><li><a href="#ac">Annex C – Model cards</a></li>
  </ol></nav>
</section>

<section id="s1"><h2>1 · The solution in one page</h2>
  <p>The Digital Twin is a web portal for the ICCC, field officers and leadership. For the POC it models the whole access chain of one corridor – from the NH-16 (Vijayawada) to the Gowthami riverfront ghats and back – as connected zones,
  so that an event anywhere in the chain (a full parking lot, a stalled shuttle, rising water) is seen with its knock-on effect up- and downstream. The same screens serve the three scenarios.</p>
  {_chain()}
  <h3>Where each requirement is answered in the portal</h3>
  {_table(["PoC requirement", "Where in the portal"], [(E(r), E(w)) for r, w in cov])}
</section>

<section id="s2" class="pb"><h2>2 · Study area and access chain</h2>
  <p>About 2.25 crore pilgrims are expected (Rajamahendravaram 152.73 lakh, Kovvur 72.27 lakh); around 70% arrive by road and park, 5% are dropped off.
  The NH-16 (Vijayawada) corridor (3 lanes, 10.5 m per direction) carries about 16.6 lakh pilgrims (16%) and 1,62,701 vehicles on the peak day
  (bus 18,260 · car 83,000 · two-wheeler 37,727 · auto 23,714) – about 54,234 vehicles per lane per direction per day. Vehicles stop at the Outer Parking;
  only APSRTC shuttles run from OP to the Inner Parking; pilgrims then walk through holding areas to the ghats and come back the same way.</p>
  {_table(["Node", "How it is modelled", "Key values"], chain_rows)}
  <h4>Walking corridor cells</h4>
  {_table(["Cell", "Name", "Length × width"], walk)}
  <p class="small muted">The corridor layout is indicative until the department KML is loaded; the portal imports the KML (Outer / Inner Parking, shuttle route, NH, pedestrian corridor, junctions) and the model is rebuilt on it.</p>
</section>

<section id="s3"><h2>3 · Data and feeds</h2>
  <p>All live feeds in the POC are synthetic and reproducible (fixed seeds). They follow the same message formats as the real feeds, so replacing a simulated feed with a real one changes no screen.</p>
  {_table(["Feed", "Logic", "Range"], [(f"{E(s['feed'])} <span class=tag>SIM</span>", E(s["logic"]), E(s["range"])) for s in SYNTH])}
  <h4>Issued data used</h4>
  {_table(["Data", "Used for"], [("Pilgrim and vehicle totals, corridor shares, lanes (data pages)", "Demand of the chain model (Annex A, D- and R-items)"),
     ("Polavaram dam, spillway, travel time, 1st / 3rd warning lines, reference flood", "Flood model inputs and calibration"),
     ("Saraswathi, Ayyappa and Gowthami ghat stage–discharge ratings (assumed) and levels", "Stage and flood time of each ghat level"),
     ("Camera master, zone map, footage", "Camera views on the map, count check, crowd analytics")])}
</section>

<section id="s4" class="pb"><h2>4 · Models and their inputs</h2>
  <h3>4.1 Crowd simulation models</h3>
  {_table(["Model", "Inputs", "Outputs"], [(f"<b>{E(m)}</b>", E(i), E(o)) for m, i, o in crowd_inputs])}
  <p><b>Key relations.</b> Walking speed falls with density (Weidmann):
  <span class="eq">v(ρ) = 1.2 · (1 − exp(−1.913 · (1/ρ − 1/5.4)))</span>; capacity of a corridor or exit
  <span class="eq">C = clear width × 1.3 persons/m/s</span>; road travel time (BPR) <span class="eq">t = t₀ · (1 + 0.15 · (v/c)⁴)</span>;
  junction capacity <span class="eq">c = s × lanes × g/C</span> with s = {a('J01')}.</p>
  <h3>4.2 Flood simulation models</h3>
  <p>The flood model chains standard hydrology from rain to the ghat steps: <b>SCS curve-number runoff</b> → <b>SCS triangular unit hydrograph</b> per sub-catchment →
  <b>Polavaram dam as a level-pool reservoir</b> (operator releases, automatic spill, ≤ 50 lakh cusecs) → <b>Muskingum routing</b> over 4 sub-reaches (K = 2.3 h in total, X = 0.2) →
  discharge at Godavari Bridge gauge (+ Torrigadda, urban and Kambala / Gowthami drains inflows) → <b>stage from the assumed stage–discharge ratings</b> at each ghat →
  time and depth for each step, platform and road. A <b>20-member ensemble</b> (rainfall ×0.8–1.25, travel time ±15%, curve number ±4) gives P10 / P50 / P90, and the forecast is
  bias-corrected to the river gauge every 5 minutes.</p>
  <p><span class="eq">Q = (P − 0.2S)² / (P + 0.8S), S = 25400/CN − 254</span> &nbsp; <span class="eq">O₂ = C₀I₂ + C₁I₁ + C₂O₁</span> &nbsp; <span class="eq">RL = interp(log Q; rating table)</span></p>
  {_table(["Input", "Value / source", "Used in"], [(f"<b>{E(i)}</b>", E(v_), E(u)) for i, v_, u in flood_inputs])}
  <h4>Check on the reference flood</h4>
  <p>Replaying the assumed reference flood (peak {val['peak_cusecs'] / 100000:.1f} lakh cusecs) through the Gowthami rating gives RL {val['kapila_rl_at_peak']} m at the peak, above the retaining wall top (RL 18.80 m). {E(val['note'])}</p>
  <h4>Default Ghat flood storm (reference run)</h4>
  <p>Rain {flood.DEFAULT_INPUTS['rain_mm_h']} mm/h for {flood.DEFAULT_INPUTS['rain_hours']} h, Polavaram {flood.DEFAULT_INPUTS['dam_pct']}% full, releases
  {', '.join(f"{r['cusecs']:,} cusecs from T{r['t_min']:+d} min" for r in flood.DEFAULT_INPUTS['releases'])}: peak at the ghats {fc['peak_cusecs']:,} cusecs (P90 {fc['peak_p90']:,}) at T+{fc['peak_t_min']:.0f} min.
  First levels under water: {E('; '.join(f"{g} {lab} at T+{t:.0f} min" for t, g, lab in first_lv))}.</p>
</section>

<section id="s5"><h2>5 · Workflows and role views</h2>
  <p>Every warning becomes a task for one department. The task moves through <b>alert → acknowledge → escalate → act → close</b>; each step records who did it and when (audit trail).
  An unacknowledged task escalates automatically. Closing a task needs a note. The same task is visible on three views:</p>
  {_table(["View", "Who", "What they see"], [("ICCC operations", "Operators, zone in-charge, commander", "Live map, alerts and tasks, scenario pages, approvals"),
     ("Field (phone)", "Police / APSRTC / health teams on the ground", "Their own tasks with location, acknowledge and close in one tap"),
     ("Leadership", "Mela officer, commissioner", "Risk dashboard, next 2 hours, scenario verdicts, plan approvals")])}
  {_table(["Department", "Typical POC tasks"], [("Traffic Police – Parking", "Divert NH arrivals when OP passes 85%; hold pilgrims at IP"),
     ("APSRTC", "Shuttle dispatch, re-routing on the chosen detour, halting shuttles"), ("Police – crowd control / Zone in-charge", "Holding releases, ghat gates, evacuation, contraflow"),
     ("Traffic Police (signals)", "J1 re-timing, closures, barricades, green corridor"), ("Disaster Management Cell", "Flood warning and evacuation decision"), ("Health (108)", "Ambulance path")])}
</section>

<section id="s6" class="pb"><h2>6 · baseline Snanam day</h2>
  <p>The chain model runs inside the live twin every 30 seconds and is the baseline for Ghat flood and Shuttle incident. The Baseline day page answers five questions:</p>
  {_table(["Question", "How the twin answers it"], [
     ("1. How many vehicles and pilgrims are in OP, IP, holding areas and ghats now?", "Live counts per node from the chain model and the cameras; vehicles by type at OP"),
     ("2. How fast are people moving and where do queues form?", "Time for each leg NH → ghat (drive, wait, ride, walk, hold, dip) and the queues at OP entry, boarding, IP exit and return"),
     ("3. Which zone reaches capacity next, and when?", "The model is run 3 hours ahead on the planned arrivals: minutes to 90% and to full for every node"),
     ("4. Are shuttles, holding releases and ghat slots keeping pace?", "Capacity per hour vs demand per hour for each service"),
     ("5. Which department must act?", "Open POC alerts with their owner department")])}
  <p><b>Key deliverable:</b> the circulation map shows flow direction on the NH, shuttle routes and walking corridors (arrows), every bus on the road, and the fill of OP, IP, holding areas and ghats;
  the side panel ranks bottlenecks by load (flow ÷ capacity, occupancy ÷ safe capacity) and gives time to fill, safe capacity per zone and per walking cell. Clicking a zone shows its trend and next-hour forecast.</p>
</section>

<section id="s7" class="pb"><h2>7 · ghat flood and 60-minute evacuation</h2>
  <p><b>Timeline.</b> T−120: rainfall, dam level and release plan come in. T−60: two consecutive forecasts and the river gauge agree – evacuation starts. T−60 to T0: ghats cleared within 60 minutes while the chain is paused upstream in steps. T0: water reaches the last way out of the first ghat – nobody is left on it.</p>
  <p><b>On the map.</b> The Godavari along the Rajamahendravaram bank (OpenStreetMap river banks) is cut into 400 m cells; each cell is coloured by its depth at the chosen minute – the water passing a cell reaches the ghats after the remaining share of the 2.3 h travel time – and arrows flow downstream. “Play flood on map” runs the slider over the 8-hour forecast; ghat steps turn blue as they go under, and the evacuation routes (ghat → landward holding area) are drawn green when the ghat clears in time and red when it is short.</p>
  <p><b>Operator flow.</b> The page leads the operator through DETECT → ACT: acknowledge the flood alert, play the forecast, approve the plan, follow the timed tasks until every ghat is clear, end the scenario.</p>
  <div class="stages">
    <div>DETECT</div><div>River gauge (discharge, RL at Gowthami); crowd per ghat from CCTV with coverage; any camera down is shown as <b>not measured</b> and the zone falls back to the chain model.</div>
    <div>CONNECT</div><div>Clearing the ghats pushes load back up the chain: holding areas stop releasing, IP fills, shuttles back up at OP, the NH is held by VMS. The cascade peaks are computed and shown.</div>
    <div>FORESEE</div><div>Hydrograph P10 / P50 / P90 to 8 h; for each ghat level the time it goes under (with earliest–latest) and maximum depth; the “last way out” of each ghat and when it floods.</div>
    <div>AI ENGINE</div><div>Flood chain (SCS-CN, unit hydrograph, level-pool dam, Muskingum, assumed ratings, ensemble, gauge bias correction) + evacuation network flow (Weidmann exits). <b>False-alarm design:</b> a flood alert needs the P90 to reach an occupied level within 90 min and two consecutive forecasts to agree.</div>
    <div>ENABLE</div><div>Evacuation start = latest safe start of the tightest ghat − 5 min; extra exits / contraflow added until every ghat clears with a margin; pause schedule upstream (holding → IP → shuttles → NH); gate switches entry → exit.</div>
    <div>ACT</div><div>The commander approves; each ghat and each pause becomes a task for its department at the planned time; the plan executes on the live twin and the ghats empty before the water.</div>
  </div>
  <p><b>Answers the PoC gives:</b> which ghats flood, how deep and when (FORESEE); evacuation routes and gates and which corridors switch from entry to exit (ENABLE); what to pause upstream and when;
  stampede-like risk at pinch points (density ≥ 4 p/m² with demand ≥ 1.2 × capacity is flagged); and the verdict whether everyone is out before the water.</p>
</section>

<section id="s8" class="pb"><h2>8 · APSRTC shuttle breakdown / accident on the shuttle route</h2>
  <p>The incident can be at any point of the OP → IP shuttle route. The operator marks it on the map, or takes it from a shuttle on the map: in operation the breakdown location comes from the live GPS of the bus (AVL – the bus stops off-schedule on the carriageway), or from CCTV / a patrol report. The location is snapped to the route; within 200 m of J0, J1 or J2 it is treated as a signalised junction (side roads included), otherwise as a mid-block site with no signal. J1 (Pathardi Phata), the busiest junction between OP and IP, is the default. A breakdown blocks 1 lane for about 25 min; an accident blocks 2 lanes for about 45 min (3 lanes per direction on the NH). The queue is drawn on the map back along the route from the site (white ring = back of the queue), reaching J0 and the OP gate if it spills back. The twin tests the playbook steps in combination and recommends the set that avoids spillback and clears soonest; “Order recommended steps” orders them in one click and sends the tasks.</p>
  <div class="stages">
    <div>DETECT</div><div>Stalled-bus detection from the shuttle GPS (AVL) or the junction / corridor camera; location and lanes blocked; queue per approach from the camera and the queue model; OP occupancy.</div>
    <div>CONNECT</div><div>Shuttles held at the site slow the whole fleet: boarding queue grows at OP, IP arrivals drop, the walking corridor and the ghats receive fewer people.</div>
    <div>FORESEE</div><div>Queue growth per arm, the time the queue reaches J0 and the OP gate, and when the site is back to normal – at T+0, T+15 and T+45.</div>
    <div>AI ENGINE</div><div>Lane-group queueing model with spillback, fed with the shuttle flow measured from the 1,800 simulated buses; the value of each playbook step by re-running without it.</div>
    <div>ENABLE</div><div>Traffic-police playbook (below), detour options round the incident (road network, leave and rejoin points, extra minutes, which vehicles they suit) – the commander picks one, upstream hold with phased release.</div>
    <div>ACT</div><div>Each step ordered becomes a task for its department; the incident closes when the lanes reopen and the queues clear.</div>
  </div>
  {_table(["Step", "By", "Action", "Effect in the model", "Department"], playbook)}
</section>

<section id="s9" class="pb"><h2>9 · Demo-day protocol and probe questions</h2>
  {_table(["Part", "What is shown"], [
     ("Set-up", "Twin reset; simulated feeds with fixed seeds, so the run is repeatable"),
     ("Baseline day (10 min)", "Walk the chain; live status; click a row or a zone for trend and forecast; bottlenecks and time to fill"),
     ("Ghat flood (15 min)", "Start at T−120 with default inputs; forecast with range; levels and times; plan; approve; ghats clear before the water"),
     ("Shuttle incident (10 min)", "Pick the location (map or a bus’s GPS); accident; lanes lost; queue on the map; spillback to J0 and OP; playbook step by step with savings; T+0 / T+15 / T+45"),
     ("Six stages", "Step through DETECT → ACT on Ghat flood and Shuttle incident; switch a camera off to show “not measured”"),
     ("Count check", "Model vs hand count per camera, day / night, before / after; camera views vs the zone map; people per m² per zone")])}
  <h4>Q1 · Change one input live – do the recommendations change?</h4>
  <p>Yes. On Ghat flood, change the dam release or the rainfall and press Apply: the forecast, the flood time of each level, the evacuation start and the pause times are recomputed at once. On Shuttle incident, switch any playbook step on or off: queues, spillback and recovery change.</p>
  <h4>Q2 · What did the model get wrong on the footage, and how is it fixed?</h4>
  <p>The person detector under-counts in dense crowds (people hidden behind each other) and at night (low light). The fix is a density-aware correction fitted on hand-counted frames for each camera, and a night profile (IR / gain and a night-trained model).
  The Count Check page shows, for every camera, model count against hand count by day and by night, before and after the fix.</p>
  <h4>Q3 · Which assumption most changes the action?</h4>
  <p>One-at-a-time sensitivity (each input ±20%) with a tornado chart: for Ghat flood the effect on the latest safe evacuation start; for Shuttle incident the effect on the junction recovery time. Assumptions tested are marked “sensitive” in Annex A.</p>
</section>

<section id="s10"><h2>10 · Mapping to Pushkaralu 2027</h2>
  {_table(["POC", "Pushkaralu 2027"], [
     ("One corridor (NH-16 (Vijayawada)) with 7 nodes", "All 8 road corridors into Rajamahendravaram and the Kovvur chain – same node types, parameters per corridor"),
     ("Simulated feeds (SIM)", "Live feeds: CCTV analytics, parking sensors, APSRTC AVL, gate counters, IMD / WRD rainfall, dam releases, river gauges – same message formats"),
     ("Indicative corridor geometry", "Issued KML and surveyed widths; loaded through the portal"),
     ("Model parameters from the Assumption Register", "Re-calibrated on trial days and rehearsals; forecast retrained on real history"),
     ("Demo scenarios Ghat flood, Shuttle incident", "Standing playbooks for floods, junction incidents and other hazards, exercised in drills")])}
</section>

<section id="aa" class="pb"><h2>Annex A · Assumption Register</h2>
  <p class="small muted">Every capacity, threshold, level-of-service band and rate used by the twin, with its justification. “Issued data” = taken from the department's material; “assumed” = set by us with the reason given.</p>
  {ann_a}
</section>
<section id="ab" class="pb"><h2>Annex B · Synthetic Data Register</h2>{ann_b}</section>
<section id="ac" class="pb"><h2>Annex C · Model cards</h2>{ann_c}</section>
</main></body></html>"""


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "POC_Explainer.html"
    with open(out, "w", encoding="utf-8") as f:
        f.write(build())
    print("written", out)
