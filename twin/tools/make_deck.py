"""Builds the POC walkthrough deck: one self-contained HTML slide deck with screenshots of the portal.

    node tools/deck_shots.js            # (server running) writes the screenshots to ./deck
    python tools/make_deck.py deck demo/Pushkaralu-Twin-POC-Deck.html

Arrow keys / space / swipe to move, O for the slide list, F for full screen, click a screenshot to enlarge it.
"""
import base64
import html
import io
import os
import sys

from PIL import Image

SHOTS = sys.argv[1] if len(sys.argv) > 1 else "deck"
OUT = sys.argv[2] if len(sys.argv) > 2 else "Pushkaralu-Twin-POC-Deck.html"


def img(name, width=1700, q=72):
    p = os.path.join(SHOTS, name + ".png")
    im = Image.open(p).convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "WEBP", quality=q, method=6)
    return "data:image/webp;base64," + base64.b64encode(b.getvalue()).decode()


E = html.escape

# ----------------------------------------------------------------------------------------------- slides
# kinds: title · section · shot (step with screenshot) · text (cards / table) · chain
S = []


def title(**k): S.append({"kind": "title", **k})
def section(**k): S.append({"kind": "section", **k})
def shot(**k): S.append({"kind": "shot", **k})
def text(**k): S.append({"kind": "text", **k})
def pipe(**k): S.append({"kind": "pipe", **k})


title(kicker="Rajamahendravaram – Kovvur Pushkaralu 2027 · Digital Twin POC",
      h="How the Digital Twin works",
      sub="A step-by-step walkthrough of the portal and the three department use cases – "
          "M0 Baseline Snanam Day, M1 Ghat Flood & Evacuation, M2 Shuttle Incident.",
      note="All live feeds in the POC are simulated and marked SIM. Screens are from the running portal.")

S.append({"kind": "chain", "h": "The solution in one page",
          "lead": "The twin models the whole access chain of one corridor – from the NH-16 (Vijayawada) to the Gowthami riverfront ghats and back – "
                  "as connected places. An event anywhere (a full parking lot, a stalled shuttle, rising water) is seen with its knock-on effect up- and downstream.",
          "nodes": [("NH-16 (Vijayawada)", "3 lanes / direction"), ("Outer Parking", "OP · J0"), ("APSRTC shuttle", "1,800 buses via J1"),
                    ("Inner Parking", "IP"), ("Walk corridor", "FOB · river crossing"), ("Holding areas", "S1 · S2 · S3"),
                    ("Gowthami riverfront ghats", "Saraswathi Ghat · Ayyappa Ghat · Gowthami")],
          "back": "Return: ghats → Gowthami riverfront road → IP → return shuttle → OP → vehicles leave",
          "facts": [("1", "corridor, 7 connected places"), ("3", "department scenarios"), ("8", "models working together"), ("30 s", "the twin updates every 30 seconds")]})

text(h="Every scenario follows the same six stages",
     lead="Each scenario page carries a six-stage bar. The highlighted stage tells the operator what to do next; its button does it.",
     cards=[("1 · DETECT", "What the sensors say now – river gauge, cameras, parking, shuttle GPS. A camera that stops reporting is shown as “not measured”."),
            ("2 · CONNECT", "How the event spreads along the chain – parking, shuttle, walking corridor, holding areas, ghats."),
            ("3 · FORESEE", "What happens next – when a place fills, when water reaches a step, how far a queue grows."),
            ("4 · AI ENGINE", "Which model produced the answer, with its range (best / worst case) and model card."),
            ("5 · ENABLE", "The recommended action, with its time and the department that owns it."),
            ("6 · ACT", "The commander approves; each department receives its task; the twin tracks it until it is closed.")])

text(h="Who uses the portal",
     lead="The same task is visible on three views. Every warning becomes a task for one department: alert → acknowledge → act → close, with an audit trail.",
     table=[("View", "Who", "What they see"),
            ("ICCC operations", "Operators, zone in-charge, commander", "Live map, alerts and tasks, scenario pages, approvals"),
            ("Field (phone)", "Police, APSRTC and health teams on the ground", "Their own tasks with location; acknowledge and close in one tap"),
            ("Leadership", "Mela officer, commissioner", "Risk dashboard, next 2 hours, scenario verdicts, plan approvals")],
     table2=[("Department", "Typical POC tasks"),
             ("Traffic Police – Parking", "Divert NH arrivals when OP passes 85%; hold pilgrims at IP"),
             ("APSRTC", "Shuttle dispatch, re-routing on the chosen detour, halting shuttles"),
             ("Police – crowd control", "Holding releases, ghat gates, evacuation, contraflow"),
             ("Traffic Police (signals)", "J1 re-timing, closures, barricades, green corridor"),
             ("Disaster Management Cell", "Flood warning and evacuation decision"),
             ("Health (108)", "Ambulance path")])

text(h="Which model answers which question",
     lead="Every number on the scenario pages comes from a named model. Each model has a card (inputs, method, check, limits) on Registers & Models.",
     table=[("Use case / question", "Model", "Method", "Built with"),
            ("M0 · pilgrims and vehicles per place, door-to-door time, time to fill", "MC-1 Corridor chain model (timing simulation)", "Stock-and-flow cell transmission every 30 s: BPR road link, OP queue, agent per shuttle bus, Weidmann walking cells, holding batch release, ghat dip time", "Python · NumPy"),
            ("M1 · which ghat floods, how deep, when", "MC-2 Flood forecast", "SCS curve-number runoff → SCS unit hydrograph → Polavaram level-pool dam → Muskingum routing (4 reaches) → issued stage–discharge tables; 20-run ensemble", "Python · NumPy"),
            ("M1 · evacuation start, exits, upstream pauses", "MC-3 Evacuation planner", "Time-stepped network evacuation; exit capacity = width × 1.3 p/m/s × Weidmann factor; contraflow; pinch-point risk", "Python · NumPy"),
            ("M1 · walking routes ghat → holding area", "Routing (P-08)", "Dijkstra shortest path on the real road / footpath network, speed slowed by density", "NetworkX · OpenStreetMap roads"),
            ("M2 · bus queue, spillback, recovery", "MC-4 Junction queue model", "Lane-group input–output queueing per 30 s; capacity = 1,800 pcu/h/lane × lanes × green split; spillback by link length", "Python · NumPy"),
            ("Crowd count and density from CCTV", "MC-5 Crowd analytics", "YOLOX-S person detector → foot point → ground homography → people ÷ ground seen", "OpenCV DNN · ONNX"),
            ("Crowd in 30 / 60 / 90 / 120 min", "MC-6 Crowd forecast", "LightGBM quantile regression (P10 / P50 / P90) + simulation run forward from now", "LightGBM"),
            ("People-flow, drills, what-if", "MC-7 Walkers · MC-8 Crowd simulation", "Agent walkers on the footpath network; macroscopic cell-transmission over the zone graph", "NetworkX · Shapely")])

shot(n="01_overview", model="Crowd density from cameras (MC-5) · crowd forecast (MC-6, LightGBM) · zone risk score", step="Start here", h="Overview – the command-centre picture",
     do=["Open <b>Overview</b> from the left menu.", "Top cards: pilgrims now, crowd density, open alerts, traffic and river level.",
         "The map shows the crowd heat map from cameras, routes, facilities and every layer from the data folders."],
     twin="Refreshes every few seconds from the live twin. Click any zone or camera for its numbers and trend.",
     who="ICCC operator · commander")

shot(n="02_data", model="No model – automatic file reader: KML / KMZ / SHP / GeoJSON / Excel / video, matched to twin zones by name", step="Data", h="Data folders – drop files, the twin updates itself",
     do=["Copy map layers (KML, KMZ, SHP, GeoJSON), camera lists (Excel), CCTV videos and tables into the data folder.",
         "Open <b>Data Folders</b>: every file is listed with what it is and whether it was read."],
     twin="Files are sorted automatically. A layer whose name matches a zone, parking lot or corridor line replaces it in the twin; "
          "new ghats or holding areas appear as draft zones to confirm. Files added later are picked up within seconds.",
     who="GIS planner · administrator")

text(h="Data and feeds used in the POC",
     lead="All live feeds are synthetic and reproducible (fixed seeds). They follow the same message formats as the real feeds, so replacing a simulated feed with a real one changes no screen.",
     table=[("Feed", "How it is simulated"),
            ("Rainfall and dam release", "Design storm with the operator's release steps; spill above full storage"),
            ("River stage at the ghats", "Routed release + runoff; stage from the issued stage–discharge tables"),
            ("Parking occupancy (OP / IP)", "Chain model: NH arrivals by hourly profile × vehicle mix"),
            ("Shuttle GPS (AVL)", "Each of 1,800 APSRTC buses simulated on the OP ↔ IP route"),
            ("Crowd counts (CCTV)", "Camera counts from the twin's density field; gaps estimated and labelled"),
            ("Junction counts (M2)", "Shuttle and local flows per arm, queueing per 30 s"),
            ("Breakdown / accident inject", "Operator inject: 1 lane ~25 min or 2 lanes ~45 min")],
     table2=[("Issued data", "Used for"),
             ("Pilgrim and vehicle totals, corridor shares, lanes", "Demand of the chain model"),
             ("Polavaram dam, travel time, 2026 observed flood", "Flood model inputs and calibration"),
             ("Gowthami / Saraswathi stage–discharge tables", "When each ghat level goes under water"),
             ("Camera master, zone map, footage", "Camera views, count check, crowd analytics")])

# ---------------------------------------------------------------- M0
section(tag="M0", h="Baseline Snanam Day", sub="Traffic Police · APSRTC · Police crowd control",
        lead="A normal peak Snanam day along NH-16 (Vijayawada) → Outer Parking → shuttle → Inner Parking → walk → holding areas → ghats. "
             "The page answers five questions and shows where the chain will choke first.",
        qs=["How many vehicles and pilgrims are at each place now?", "How fast are people moving and where do queues form?",
            "Which place fills next, and when?", "Are shuttles, holding releases and ghat slots keeping pace?", "Which department must act?"])

pipe(tag="M0 model", h="Timing simulation – MC-1 Corridor chain model",
     lead="One model follows every vehicle and pilgrim along the chain, in 30-second steps. Door-to-door time is the sum of the time spent in each stage; “time to fill” runs the same model 3 hours ahead.",
     steps=[("NH-16 (Vijayawada)", "Road link: travel time rises with traffic", "BPR: t = t₀ (1 + 0.15 (v/c)⁴)"),
            ("OP entry", "Queue when arrivals exceed the 44 entry lanes", "wait = queue ÷ entry rate"),
            ("Outer Parking", "Vehicles by type in ECS", "car 1 · 2W 0.25 · auto 0.5 · bus 3.5 ECS"),
            ("APSRTC shuttle", "Each of 1,800 buses simulated: board, ride via J1, alight, return", "leaves full, at ≥ 90% after 6 min, or at 12 min · 28 km/h"),
            ("Walk IP → ghats", "Six walking cells; speed falls with density", "Weidmann v(ρ); capacity = width × 1.3 p/m/s"),
            ("Holding areas", "Fill to safe density, release in batches", "2.0 p/m² · batch every 10 min"),
            ("Ghats", "Dip and leave", "8 min dip · capacity from usable ghat steps")],
     cards=[("Inputs", "Peak-day pilgrims on the corridor (16.6 lakh), vehicle mix, occupancy, hourly arrival profile, OP / IP bays, fleet and speed, cell widths, holding and ghat capacity."),
            ("Outputs", "Vehicles and pilgrims per place, queues and waits, door-to-door time, time to 90% / full, ranked bottlenecks, department to act."),
            ("Check", "Mass balance every step (nobody created or lost); OP and IP fill compared with the brief's daily totals."),
            ("Limits", "Layout indicative until the issued KML is loaded; occupancy and capacities are assumptions (Assumption Register).")])

shot(n="10_m0_status", model="MC-1 Corridor chain model (timing simulation), every 30 s", step="M0 · Step 1", h="Live status – the whole chain at a glance",
     do=["Open <b>M0 · Baseline Snanam Day</b>.", "Read the top row: pilgrims in the chain, Outer Parking fill, shuttles on the road, Inner Parking, holding areas, ghats, door-to-door time.",
         "The map shows flow direction on the NH, shuttle route and walking corridor, every bus, and the fill of each place."],
     twin="The chain model runs every 30 s. The six-stage bar already names the next action – here “Send task to Police – crowd control”.",
     who="ICCC operator")

shot(n="11_m0_bottle", model="MC-1 chain model: load = flow ÷ capacity, occupancy ÷ safe capacity", step="M0 · Step 2", h="Bottlenecks – ranked worst first",
     do=["Click the <b>Bottlenecks</b> tab.", "Each row shows the load (flow ÷ capacity or occupancy ÷ safe capacity), when it fills, the action and the department.",
         "Click a row to zoom the map to that spot."],
     twin="“Act” rows are above the safe limit now, “Watch” rows will be soon. The action text is ready to send.",
     who="ICCC operator")

shot(n="12_m0_fill", model="MC-1 chain model run 3 hours ahead on the planned arrivals", step="M0 · Step 3", h="Time to fill – the next 3 hours",
     do=["Click <b>Time to fill</b>.", "For each place: fill now, the 3-hour trend line, and the time it reaches 90% and 100%."],
     twin="The model is run 3 hours ahead on the planned arrivals, so the operator sees which place fills next before it happens.",
     who="ICCC operator · zone in-charge")

shot(n="13_m0_routes", model="Weidmann speed–density · cell capacity = width × 1.3 p/m/s", step="M0 · Step 4", h="Walking routes – safe capacity per stretch",
     do=["Click <b>Walking routes</b>.", "Each stretch of the walk (IP plaza, FOB, river crossing, Gowthami riverfront road…) shows width × length, people, density, speed and flow against capacity."],
     twin="Walking speed falls as density rises (Weidmann). Capacity of a stretch = clear width × 1.3 persons per metre per second.",
     who="Police – crowd control")

shot(n="14_m0_sent", model="Alert rules and task workflow (escalation timers)", step="M0 · Step 5", h="Send the task to the department",
     do=["Press <b>Send task</b> on a bottleneck (or the button in the six-stage bar).", "The task opens with its owner department, status and message log."],
     twin="The department sees the task on its desk and on the field phone. Unacknowledged tasks escalate automatically; closing needs a note. Every step is audited.",
     who="ICCC operator → Police / Traffic Police / APSRTC")

# ---------------------------------------------------------------- M1
section(tag="M1", h="Ghat Flood & 60-minute Evacuation", sub="Disaster Management Cell · Police · Traffic Police · APSRTC",
        lead="Heavy rain and a Polavaram dam release raise the Godavari at the Gowthami riverfront ghats. The twin forecasts which ghat steps flood and when, "
             "builds the evacuation plan and pauses the chain upstream so everyone is out before the water.",
        timeline=[("T−120", "Rainfall, dam level and release plan come in"), ("T−60", "Two forecasts and the river gauge agree – evacuation starts"),
                  ("T−60 → T0", "Ghats cleared within 60 minutes; the chain is paused upstream in steps"), ("T0", "Water reaches the last way out of the first ghat – nobody is left on it")])

pipe(tag="M1 model", h="Flood model – MC-2 Flood forecast",
     lead="Standard hydrology, chained from the rain on the catchment to the steps of each ghat. It runs in 15-minute steps over 8 hours.",
     steps=[("Rainfall", "mm/h on 4 sub-catchments (dam 373 km², Torrigadda, urban, Kambala drain)", "design storm, SCS Type-II shape"),
            ("Runoff", "How much rain becomes flow", "SCS curve number: Q = (P − 0.2S)² ÷ (P + 0.8S)"),
            ("Unit hydrograph", "When the runoff reaches the river", "SCS triangular unit hydrograph"),
            ("Polavaram dam", "Storage, operator releases, spill when full", "level-pool reservoir · spillway ≤ 81,000 cusecs"),
            ("River routing", "Flood wave travels ~15 km to Godavari Bridge gauge", "Muskingum, 4 reaches, K = 2.3 h, X = 0.2"),
            ("Water level", "Discharge → level at each ghat", "issued Gowthami / Saraswathi stage–discharge tables"),
            ("Ghat steps", "Which step, platform or road goes under, when and how deep", "level vs surveyed step levels")],
     cards=[("Range, not one number", "20 runs with rainfall ×0.8–1.25, travel time ±15% and curve number ±4 give P10 / P50 / P90."),
            ("Corrected to the gauge", "The forecast is bias-corrected to the river gauge every 5 minutes."),
            ("Calibrated", "The assumed reference flood (assumed peak 25.8 lakh cusecs) is replayed through the assumed ratings; recalibrate on CWC gauge data."),
            ("Limits", "Lumped catchments; no 2-D city flood map – the forecast is per ghat level, from the issued rating tables.")])

pipe(tag="M1 model", h="Evacuation model – MC-3 Evacuation planner",
     lead="Works on top of the flood forecast. For each ghat it compares the time needed to empty it with the time left before its last way out floods.",
     steps=[("People on the ghat", "From cameras; chain model where a camera is down", "people per ghat level"),
            ("Deadline", "Earliest flooding of the last way out, minus a safety margin", "P90 flood time − margin"),
            ("Exit capacity", "How fast people can leave", "clear width × 1.3 p/m/s × Weidmann factor"),
            ("Latest start", "When clearing must begin", "deadline − people ÷ exit capacity − pre-movement"),
            ("Add measures", "If short of time: emergency barricade openings, then contraflow on Gowthami riverfront road", "+6 m per ghat · +12 m road"),
            ("Upstream pauses", "Holding releases → IP exit → shuttles → NH VMS", "run on a copy of the chain model"),
            ("Pinch-point risk", "Where the queue gets dangerous", "density ≥ 4 p/m² and demand ≥ 1.2 × capacity")],
     cards=[("Destinations", "Holding areas are ranked by walking time (Dijkstra on the real footpaths, NetworkX) and room left. The commander chooses."),
            ("False-alarm design", "An alert needs the P90 forecast to reach an occupied level within 90 min and two forecasts in a row to agree."),
            ("Output", "Evacuation start, routes and gates, pause schedule, and the verdict: everyone out before the water?")])

shot(n="20_m1_start", model="MC-2 Flood forecast, calibrated on the July 2026 flood", step="M1 · Step 1", h="Enter the rain and dam numbers",
     do=["Open <b>M1 · Ghat Flood &amp; Evacuation</b>.", "Rainfall (mm/h) and duration, Polavaram storage %, and the two dam release steps (cusecs).",
         "Press <b>Start flood scenario</b>."],
     twin="The right panel shows the model checked against the real July 2026 flood at Godavari Bridge gauge: the observed peak reproduces the issued level within a few centimetres.",
     who="Disaster Management Cell")

shot(n="21_m1_detect", model="MC-2 Flood forecast: SCS-CN → unit hydrograph → level-pool dam → Muskingum → rating tables; 20-run ensemble", step="M1 · Step 2", h="DETECT – the flood alert arrives",
     do=["Top cards: river at the ghats now, forecast peak (with P90), the latest time to start evacuation, and the verdict – everyone out before the water?",
         "The six-stage bar asks the operator to <b>Acknowledge flood alert</b>."],
     twin="The flood chain runs 20 forecasts (rainfall, travel time and soil wetness varied) and corrects to the river gauge every 5 minutes. "
          "An alert is raised only when the worst case reaches an occupied level within 90 minutes and two forecasts agree – this keeps false alarms down.",
     who="ICCC operator · Disaster Management Cell")

shot(n="22_m1_six", model="MC-3 Evacuation planner + crowd per ghat from CCTV (MC-5)", step="M1 · Step 3", h="CONNECT → FORESEE – people on the ghats and the time left",
     do=["Press <b>Acknowledge flood alert</b>.", "“Ghats – last way out and clearance”: for each ghat, people on it, which exit floods last and when, how long it takes to empty, the latest start and the spare minutes."],
     twin="Pilgrims per ghat come from the cameras (with coverage); a camera that is down shows “not measured” and the ghat falls back to the chain model.",
     who="Disaster Management Cell · commander")

shot(n="23_m1_flood", model="MC-2 Muskingum routing along the river (400 m cells) + issued stage–discharge tables", step="M1 · Step 4", h="Play the flood on the map",
     do=["Press <b>▶</b> on the map slider (or “Play flood on map”).", "The river from the dam to the ghats is coloured by depth for the chosen minute; ghat steps turn blue as they go under."],
     twin="The slider runs over the 8-hour forecast. Water passing any river cell reaches the ghats after the remaining share of the ~2.3 h travel time.",
     who="Commander")

shot(n="24_m1_dest", model="Dijkstra routing on real footpaths (NetworkX) + holding capacity (area × safe density)", step="M1 · Step 5", h="Choose where each ghat goes",
     do=["In <b>Where each ghat goes</b>, every ghat lists the holding areas it can evacuate to, ranked by walking time and room left.",
         "The twin marks one option “twin suggests” – but nothing is chosen until the commander picks one per ghat.",
         "Point at an option to see its walking route on the map."],
     twin="Walking times are computed on the real road network; room left is the holding area's safe capacity minus people already there.",
     who="Commander / zone in-charge")

shot(n="25_m1_chosen", model="MC-2 ensemble range (P10 / P50 / P90) + MC-3 evacuation run", step="M1 · Step 6", h="Destinations chosen – the plan is complete",
     do=["Pick one option for each ghat (the chosen route turns solid on the map).", "When all ghats are covered the page says “All destinations chosen – the plan can be approved”."],
     twin="Below: the river forecast with its range (P10 / P50 / P90) and the simulated number of people on each ghat during the evacuation.",
     who="Commander")

shot(n="26_m1_routes_map", model="MC-3 Evacuation planner: latest start, exits, contraflow, pause schedule", step="M1 · Step 7", h="ENABLE – approve the evacuation plan",
     do=["The six-stage bar now shows <b>Approve evacuation plan</b>.", "The plan contains the evacuation start time, the routes chosen, and the upstream pauses: holding releases → Inner Parking → shuttles → NH."],
     twin="Start time = latest safe start of the tightest ghat − 5 minutes. Extra exits or contraflow are added until every ghat clears with a margin.",
     who="Commander")

shot(n="27_m1_approved", model="MC-3 plan executed on the MC-1 chain model", step="M1 · Step 8", h="ACT – the plan runs on the live twin",
     do=["After approval the Plan card shows <b>Approved</b> with the approver's name.", "ACT counts actions done and ghats clear; follow it until every ghat is empty."],
     twin="Each ghat and each upstream pause becomes a timed task for its department. The twin simulates the ghats emptying and the chain pausing.",
     who="Police · Traffic Police · APSRTC")

shot(n="28_m1_tasks", model="Task workflow (alert → acknowledge → act → close)", step="M1 · Step 9", h="Every department gets its own task",
     do=["Open <b>Alerts &amp; Tasks</b>.", "Evacuate each ghat to its chosen holding area (Police), stop holding releases, hold pilgrims at IP (Traffic Police – Parking), hold APSRTC shuttles at OP, VMS on the NH."],
     twin="Each task has its start time, owner department and status. When all ghats are clear the operator presses <b>End scenario</b>.",
     who="All departments")

text(h="What M1 answers",
     table=[("The question", "Where it is answered"),
            ("Which ghats flood, how deep and when", "FORESEE – flood time and depth for each ghat level, with earliest–latest"),
            ("Evacuation routes and gates; corridors switched entry → exit", "ENABLE – ghats “last way out”, destinations, switches"),
            ("What to pause upstream, and when", "Pause schedule: holding → IP → shuttles → NH"),
            ("Stampede-like risk at pinch points", "Flagged where density ≥ 4 p/m² and demand ≥ 1.2 × capacity"),
            ("Is everyone out before the water?", "The verdict card – Yes / short of time per ghat"),
            ("Change one input live", "“Change an input live” – forecast, start time and pauses recompute at once")])

# ---------------------------------------------------------------- M2
section(tag="M2", h="Shuttle Breakdown / Accident", sub="Traffic Police · APSRTC · Health (108)",
        lead="A shuttle breaks down or an accident blocks lanes on the Outer Parking → Inner Parking route. The twin predicts how far the bus queue grows, "
             "whether it spills back to J0 and the Outer Parking gate, and recommends the smallest set of traffic-police steps that prevents it.",
        timeline=[("T+0", "Incident: lanes lost; queue starts to build"), ("T+15", "Steps ordered; queue growth slows"), ("T+45", "Lanes reopen; queue clears; tasks close")])

pipe(tag="M2 model", h="Traffic model – MC-4 Junction queue model",
     lead="Counts vehicles in and out of each approach every 30 seconds. When more arrive than can pass, a queue builds; when the queue is longer than the road to the junction behind, it spills back.",
     steps=[("Demand per arm", "Shuttles measured from the 1,800 simulated buses + local traffic", "bus = 2.2 pcu"),
            ("Capacity per arm", "What the junction can pass", "1,800 pcu/h/lane × open lanes × green ÷ cycle"),
            ("Incident", "Lanes lost and for how long", "breakdown 1 lane ~25 min · accident 2 lanes ~45 min"),
            ("Queue", "Input − output every 30 s", "queue length = vehicles × 7 m"),
            ("Spillback", "Queue reaches J0, then the OP gate", "queue > link length"),
            ("Playbook", "P1–P6 change capacity or demand", "each step re-run without it to show its value"),
            ("Recommendation", "Smallest set of steps with no spillback and fastest recovery", "combinations tested")],
     cards=[("Location", "From the bus GPS (AVL), CCTV or a patrol report; snapped to the route. Near J0 / J1 / J2 it is a signal junction, otherwise open road."),
            ("Outputs", "Queue per arm, time it reaches J0 and the OP gate, recovery time, T+0 / T+15 / T+45 table."),
            ("Sensitivity", "Each input ±20% – which one moves the recovery time most."),
            ("Check / limits", "Baseline delays checked against HCM signal-junction values; no lane-changing microsimulation, turning shares fixed.")])

shot(n="30_m2_start", model="MC-1 shuttle agents (bus positions)", step="M2 · Step 1", h="What happened?",
     do=["Open <b>M2 · Shuttle Incident</b>.", "Choose <b>Bus breakdown</b> (1 of 3 lanes, ~25 min) or <b>Accident</b> (2 of 3 lanes, ~45 min).",
         "Default spot is Pathardi Phata junction (J1), the busiest point between OP and IP."],
     twin="The map shows the shuttle route and every bus on it (blue to Inner Parking, green returning).",
     who="ICCC operator · Traffic Police")

shot(n="31_m2_gps", model="Bus GPS (AVL) snapped to the route; junction or open road within 200 m", step="M2 · Step 2", h="Where is it? – take it from the bus GPS",
     do=["Press <b>Use a shuttle's GPS</b>, or click the route or a bus on the map.", "The spot is shown with its distance from Outer Parking and whether it is a signal junction or open road.",
         "Press <b>Start incident →</b>."],
     twin="In operation the location comes from the bus's live GPS (it stops off-schedule on the carriageway), or from CCTV / a patrol report. "
          "Within 200 m of J0, J1 or J2 it is treated as a signal junction.",
     who="ICCC operator")

shot(n="32_m2_impact", model="MC-4 Junction queue model: input–output queueing, spillback", step="M2 · Step 3", h="If we do nothing",
     do=["The first card shows the predicted bus queue and when it reaches the Outer Parking gate.", "The map draws the queue in red back along the route; the chart shows it growing over time.",
         "Press <b>I've seen it – acknowledge</b>."],
     twin="A lane-group queueing model fed with the shuttle flow measured from the 1,800 simulated buses; spillback times to J0 and the OP gate are computed.",
     who="ICCC operator")

shot(n="33_m2_plan", model="MC-4 with playbook combinations; value of each step by re-run without it", step="M2 · Step 4", h="Recommended plan – the smallest set of steps that works",
     do=["The middle card lists the recommended steps with their department.", "“With plan” shows the queue, whether it stays on the road, and when traffic is back to normal.",
         "Press <b>Apply recommended plan</b>."],
     twin="The twin tests the playbook steps in combination and picks the set that avoids spillback and clears soonest; the value of each step is found by re-running without it.",
     who="Traffic Police · APSRTC · Health (108)")

shot(n="34_m2_applied", model="MC-4 re-run with the ordered steps", step="M2 · Step 5", h="Track & close",
     do=["The queue shrinks from kilometres to about a kilometre; no spillback.", "“Tasks sent” lists each step with its department and status.",
         "When the road is clear press <b>Close incident</b>."],
     twin="“Advanced” shows the lane-by-lane junction view, every playbook step and its effect, the T+0 / T+15 / T+45 table and sensitivity.",
     who="Traffic Police · APSRTC")

text(h="The traffic-police playbook in M2",
     table=[("Step", "When", "Action", "Effect in the model", "Department"),
            ("P1", "T+2", "Cones and barricade around the bus; open the shoulder as a temporary lane", "+0.6 lane on the blocked arm", "Traffic Police"),
            ("P2", "T+4", "Signal re-timing until the lanes reopen", "More green to the NH arms", "Traffic Police (signals)"),
            ("P3", "T+5", "Close the side-road entry; divert local traffic", "Side-road demand → 0", "Traffic Police"),
            ("P4", "T+5", "Green corridor for the tow crane and ambulance", "Clearance time −30%", "Traffic Police + Health (108)"),
            ("P5", "T+8", "Re-route shuttles on the detour the commander picks (road network)", "Shuttle demand − detour share; load moves to the detour", "APSRTC + Traffic Police"),
            ("P6", "T+10", "Hold inflow upstream of OP (VMS); meter shuttle departures; phased release", "Arrivals ≤ capacity at the site", "Traffic Police + APSRTC")])

# ---------------------------------------------------------------- trust
section(tag="Trust", h="Can the numbers be trusted?", sub="Cameras · count check · registers",
        lead="Every number on the scenario pages can be traced back: from camera count to density, from model to hand count, from assumption to source.")

pipe(tag="Density model", h="Crowd density – MC-5 Crowd analytics on CCTV",
     lead="The same pipeline serves real video, the VA vendor's counts and the simulated feeds, so every screen reads density the same way.",
     steps=[("Video frame", "Every 2 s from each camera (file or live stream)", "RTSP / HTTP / video file"),
            ("Detect people", "Person detector on the frame", "YOLOX-S (ONNX) on OpenCV DNN · HOG fallback"),
            ("Foot point", "Bottom-centre of each person box", "where the person stands"),
            ("To the ground", "Pixel → map position", "camera homography (≥ 6 surveyed points or camera pose)"),
            ("Ground seen", "Only the walkable area the camera really sees", "counting area ∩ walkable ∩ range"),
            ("Density", "People ÷ ground seen, spread over a grid", "p/m² per camera and per cell"),
            ("Zone density", "Cells added up per zone; gaps estimated", "people ÷ covered area · coverage %")],
     cards=[("Forecast", "MC-6: LightGBM quantile regression gives P10 / P50 / P90 density at +30 … +120 min, plus a 2-hour simulation from the live state."),
            ("Correction", "Dense-crowd occlusion and night under-counting are corrected per camera, fitted on hand-counted frames (Count Check)."),
            ("Camera down", "Shown as “not measured”; the zone falls back to the model and is flagged."),
            ("Limits", "Under-counts above ~2 p/m² before correction (people hidden behind each other); a density-map model is planned.")])

shot(n="40_cam", model="MC-5: YOLOX-S detector (OpenCV DNN) → ground homography → density grid", step="Cameras", h="Camera → Density",
     do=["Open <b>Camera → Density</b>.", "Five steps: camera counts people → divide by the ground it sees → density per camera → spread over the map → zone density.",
         "Click a camera to see its count, ground area and density."],
     twin="Areas no camera sees are estimated from neighbouring cameras and labelled “estimated”.",
     who="ICCC operator · GIS planner")

shot(n="41_counts", model="Density-aware occlusion correction + night profile, per camera", step="Accuracy", h="Count Check – model vs hand count",
     do=["Open <b>Count Check</b>.", "For every camera: model count against hand count, by day and by night, before and after the fix."],
     twin="The detector under-counts in dense crowds and at night. A density-aware correction per camera and a night profile bring the error down (e.g. night 26% → 3.6%).",
     who="Evaluators · ICCC")

shot(n="42_reg", model="One-at-a-time sensitivity (±20%), tornado chart", step="Registers", h="Registers & Models",
     do=["Open <b>Registers &amp; Models</b>.", "Assumption Register (65 items, each with value, justification and source), Synthetic Data Register, Model cards, and Sensitivity."],
     twin="Sensitivity changes each input ±20% and shows which one moves the action most (M1: evacuation start; M2: recovery time). Those are marked “sensitive”.",
     who="Evaluators · planners")

text(h="Software and data behind the portal",
     cards=[("Web portal", "React + MapLibre GL map (2D / 3D), one page per role; field view on the phone; live updates over WebSocket."),
            ("Twin engine", "Python (FastAPI) – one engine ticks every 30 s and runs all models on the same live state."),
            ("Maths and geometry", "NumPy / SciPy for the models; Shapely + pyproj for zones, steps, camera footprints and areas."),
            ("Networks and routing", "NetworkX – Dijkstra on the OpenStreetMap / Overture road and footpath network."),
            ("Machine learning", "LightGBM (crowd forecast); YOLOX-S person detector on OpenCV DNN (ONNX); scikit-learn for the assistant's search."),
            ("Data in", "KML, KMZ, Shapefile, GeoJSON, Excel / CSV, videos – read straight from the data folders; issued rating tables and dam data.")])

text(h="Demo day – 45 minutes",
     table=[("Part", "What is shown"),
            ("Set-up", "Twin reset; simulated feeds with fixed seeds, so the run is repeatable"),
            ("M0 · 10 min", "Walk the chain; live status; click a row or zone for trend and forecast; bottlenecks and time to fill"),
            ("M1 · 15 min", "Start at T−120; forecast with range; levels and times; choose destinations; approve; ghats clear before the water"),
            ("M2 · 10 min", "Pick the location (map or bus GPS); lanes lost; queue on the map; spillback; playbook with savings; T+0 / T+15 / T+45"),
            ("Six stages", "Step through DETECT → ACT; switch a camera off to show “not measured”"),
            ("Count check", "Model vs hand count per camera, day / night, before / after")],
     cards=[("Change one input live", "Change the dam release or rainfall on M1, or switch a playbook step on M2 – the recommendations change at once."),
            ("What the model got wrong", "Under-counting in dense crowds and at night – and the per-camera fix, on Count Check."),
            ("Which assumption matters most", "Run sensitivity on M1 / M2 – the tornado chart ranks the inputs.")])

text(h="From POC to Pushkaralu 2027",
     table=[("In the POC", "For Pushkaralu 2027"),
            ("One corridor (NH-16 (Vijayawada)) with 7 places", "All 8 road corridors into Rajamahendravaram and the Kovvur chain – same building blocks"),
            ("Simulated feeds (SIM)", "Live CCTV analytics, parking sensors, APSRTC GPS, gate counters, rainfall, dam releases, river gauges – same formats"),
            ("Indicative corridor geometry", "Issued KML and surveyed widths, loaded through the data folders"),
            ("Parameters from the Assumption Register", "Re-calibrated on trial days and rehearsals; forecasts retrained on real history"),
            ("Demo scenarios M1, M2", "Standing playbooks for floods, junction incidents and other hazards, exercised in drills")])

title(kicker="Pushkaralu Digital Twin", h="Thank you",
      sub="Detect early · connect the chain · foresee · act together.",
      note="Use ← → to go back through the steps · O for the slide list.")


# ----------------------------------------------------------------------------------------------- render
def lis(xs):
    return "".join(f"<li>{x}</li>" for x in xs)


def table(rows):
    h, *body = rows
    th = "".join(f"<th>{E(c)}</th>" for c in h)
    tb = "".join("<tr>" + "".join(f"<td>{E(c)}</td>" for c in r) + "</tr>" for r in body)
    return f'<table><thead><tr>{th}</tr></thead><tbody>{tb}</tbody></table>'


def render(i, s):
    k = s["kind"]
    if k == "title":
        return (f'<section class="slide s-title"><div class="t-wrap"><div class="kicker">{E(s["kicker"])}</div>'
                f'<h1>{E(s["h"])}</h1><p class="sub">{E(s["sub"])}</p><div class="pill">SIM</div><p class="note">{E(s["note"])}</p></div></section>')
    if k == "section":
        extra = ""
        if s.get("qs"):
            extra = '<ol class="qs">' + lis(E(q) for q in s["qs"]) + "</ol>"
        if s.get("timeline"):
            extra = '<div class="tl">' + "".join(f'<div class="tl-i"><b>{E(a)}</b><span>{E(b)}</span></div>' for a, b in s["timeline"]) + "</div>"
        return (f'<section class="slide s-section"><div class="sec-tag">{E(s["tag"])}</div><div class="sec-body">'
                f'<h1>{E(s["h"])}</h1><div class="depts">{E(s["sub"])}</div><p class="lead">{E(s["lead"])}</p>{extra}</div></section>')
    if k == "chain":
        nodes = '<span class="arr">→</span>'.join(f'<div class="node"><b>{E(a)}</b><span>{E(b)}</span></div>' for a, b in s["nodes"])
        facts = "".join(f'<div class="fact"><b>{E(a)}</b><span>{E(b)}</span></div>' for a, b in s["facts"])
        return (f'<section class="slide s-text"><h2>{E(s["h"])}</h2><p class="lead">{E(s["lead"])}</p>'
                f'<div class="chain">{nodes}</div><div class="back">↩ {E(s["back"])}</div><div class="facts">{facts}</div></section>')
    if k == "pipe":
        st = "".join(f'<div class="ps"><div class="pn">{n + 1}</div><b>{E(a)}</b><span>{E(b)}</span><code>{E(c)}</code></div>'
                     for n, (a, b, c) in enumerate(s["steps"]))
        cards = "".join(f'<div class="card"><b>{E(a)}</b><p>{E(b)}</p></div>' for a, b in s.get("cards", []))
        return (f'<section class="slide s-text"><div class="step">{E(s["tag"])}</div><h2>{E(s["h"])}</h2><p class="lead">{E(s["lead"])}</p>'
                f'<div class="pipe">{st}</div><div class="cards">{cards}</div></section>')
    if k == "text":
        body = ""
        if s.get("cards"):
            body += '<div class="cards">' + "".join(f'<div class="card"><b>{E(a)}</b><p>{E(b)}</p></div>' for a, b in s["cards"]) + "</div>"
        if s.get("table"):
            body = (f'<div class="tables{" two" if s.get("table2") else ""}">' + table(s["table"]) + (table(s["table2"]) if s.get("table2") else "") + "</div>") + body
        lead = f'<p class="lead">{E(s["lead"])}</p>' if s.get("lead") else ""
        return f'<section class="slide s-text"><h2>{E(s["h"])}</h2>{lead}{body}</section>'
    # shot
    src = img(s["n"])
    return (f'<section class="slide s-shot"><div class="side"><div class="step">{E(s["step"])}</div><h2>{E(s["h"])}</h2>'
            f'<div class="blk"><div class="lbl">What you do</div><ol>{lis(s["do"])}</ol></div>'
            f'<div class="blk tw"><div class="lbl">What the twin does</div><p>{s["twin"]}</p></div>'
            + (f'<div class="mdl"><span>Model</span>{E(s["model"])}</div>' if s.get("model") else "")
            + f'<div class="who"><span>Who</span>{E(s["who"])}</div></div>'
            f'<figure class="frame"><div class="bar"><i></i><i></i><i></i><span>Pushkaralu Digital Twin · {E(s["h"])}</span><em>click to enlarge</em></div>'
            f'<img loading="lazy" src="{src}" alt="{E(s["h"])}"></figure></section>')


CSS = r"""
:root{--bg:#f4f6fa;--ink:#14213d;--mute:#5b6478;--line:#dfe4ee;--acc:#1f6feb;--acc2:#0f9d8a;--card:#fff;--deep:#0b1730;--sim:#b7791f}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#0d1526;--ink:#e8eefb;--mute:#9aa7c0;--line:#22314f;--card:#13203a;--deep:#060d1c}}
:root[data-theme=dark]{--bg:#0d1526;--ink:#e8eefb;--mute:#9aa7c0;--line:#22314f;--card:#13203a;--deep:#060d1c}
*{box-sizing:border-box}html,body{margin:0;height:100%;background:var(--bg);color:var(--ink);font:16px/1.45 Inter,"Segoe UI",system-ui,sans-serif;overflow:hidden}
#deck{position:fixed;inset:0}
.slide{position:absolute;inset:0;padding:48px 64px 70px;display:none;overflow:auto}
.slide.on{display:flex;animation:fade .25s ease}
@keyframes fade{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
h1{font-size:54px;line-height:1.08;margin:0 0 16px;letter-spacing:-.5px}h2{font-size:32px;margin:0 0 12px;letter-spacing:-.3px}
.lead{font-size:19px;color:var(--mute);max-width:1100px;margin:0 0 22px}
.s-title{align-items:center;justify-content:center;background:radial-gradient(1200px 600px at 20% 10%,#1d3b72 0,#0b1730 60%);color:#fff}
.s-title .t-wrap{max-width:1000px}.kicker{text-transform:uppercase;letter-spacing:2px;font-size:14px;color:#8fb4ff;margin-bottom:18px}
.s-title .sub{font-size:22px;color:#c9d6f2;max-width:900px}.s-title .note{color:#8fa1c4;font-size:15px;margin-top:22px}
.pill{display:inline-block;border:1px solid var(--sim);color:#f6c26b;border-radius:6px;padding:2px 10px;font-weight:700;font-size:13px;margin-top:8px}
.s-section{align-items:center;gap:56px;background:linear-gradient(120deg,var(--deep),#173264);color:#fff}
.sec-tag{font-size:150px;font-weight:800;line-height:1;color:#5b8cff;min-width:260px;text-align:center}
.sec-body{max-width:900px}.s-section .lead{color:#c9d6f2}.depts{display:inline-block;background:#ffffff1a;border-radius:20px;padding:4px 14px;font-size:14px;margin-bottom:16px}
.qs{margin:0;padding-left:22px;font-size:18px;color:#e4ecff}.qs li{margin:6px 0}
.tl{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}.tl-i{background:#ffffff14;border-left:3px solid #5b8cff;border-radius:6px;padding:10px 12px}
.tl-i b{display:block;font-size:20px;color:#9cc0ff}.tl-i span{font-size:14px;color:#dbe5fb}
.s-text{flex-direction:column}
.chain{display:flex;flex-wrap:wrap;align-items:stretch;gap:8px;margin:8px 0}
.node{background:var(--card);border:1px solid var(--line);border-top:4px solid var(--acc);border-radius:10px;padding:12px 14px;min-width:130px;flex:1}
.node b{display:block;font-size:17px}.node span{font-size:13px;color:var(--mute)}.arr{align-self:center;font-size:24px;color:var(--acc)}
.back{margin:10px 0 26px;color:var(--acc2);font-weight:600}
.facts{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}.fact{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}
.fact b{font-size:40px;color:var(--acc);display:block;line-height:1}.fact span{color:var(--mute)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px;margin-top:6px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px}.card b{color:var(--acc);font-size:17px}.card p{margin:6px 0 0;color:var(--mute)}
.tables{display:grid;gap:18px;margin-bottom:16px}.tables.two{grid-template-columns:1.1fr 1fr}
table{border-collapse:collapse;width:100%;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden;font-size:15px}
th{text-align:left;background:var(--acc);color:#fff;padding:9px 12px;font-weight:600}td{padding:8px 12px;border-top:1px solid var(--line);vertical-align:top}
tbody tr:nth-child(even) td{background:color-mix(in srgb,var(--line) 35%,transparent)}
.s-shot{gap:28px;align-items:stretch}
.side{flex:0 0 360px;display:flex;flex-direction:column;gap:12px}
.step{display:inline-block;align-self:flex-start;background:var(--acc);color:#fff;font-weight:700;border-radius:20px;padding:3px 12px;font-size:13px}
.side h2{font-size:27px}.blk ol{margin:4px 0 0;padding-left:20px}.blk li{margin:5px 0}.blk p{margin:4px 0 0}
.lbl{font-size:12px;text-transform:uppercase;letter-spacing:1.2px;color:var(--mute);font-weight:700}
.tw{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--acc2);border-radius:10px;padding:10px 14px;font-size:15px}
.pipe{display:grid;grid-template-columns:repeat(7,1fr);gap:8px;margin:4px 0 18px;counter-reset:x}
.ps{position:relative;background:var(--card);border:1px solid var(--line);border-top:4px solid var(--acc);border-radius:10px;padding:10px 10px 12px;display:flex;flex-direction:column;gap:4px}
.ps:not(:last-child)::after{content:"→";position:absolute;right:-12px;top:38%;color:var(--acc);font-weight:700;z-index:1}
.pn{width:22px;height:22px;border-radius:50%;background:var(--acc);color:#fff;font-size:12px;font-weight:700;display:grid;place-items:center}
.ps b{font-size:15px}.ps span{font-size:13px;color:var(--mute)}.ps code{margin-top:auto;font:12px/1.35 ui-monospace,Consolas,monospace;background:color-mix(in srgb,var(--acc) 10%,transparent);color:var(--ink);border-radius:6px;padding:5px 6px}
.mdl{font-size:13.5px;background:color-mix(in srgb,var(--acc) 9%,transparent);border-radius:8px;padding:8px 10px}.mdl span{display:block;font-size:11px;text-transform:uppercase;letter-spacing:1.2px;font-weight:700;color:var(--acc);margin-bottom:2px}
.s-text>.step{margin-bottom:8px}
.who{font-size:14px;color:var(--mute);margin-top:auto}.who span{font-weight:700;color:var(--ink);margin-right:8px}
.frame{flex:1;margin:0;display:flex;flex-direction:column;min-width:0;border-radius:12px;overflow:hidden;box-shadow:0 14px 40px #0b173040;border:1px solid var(--line);background:#0b1730}
.bar{height:30px;background:#1c2944;display:flex;align-items:center;gap:6px;padding:0 12px;color:#9fb0d0;font-size:12px}
.bar i{width:10px;height:10px;border-radius:50%;background:#ff5f57}.bar i:nth-child(2){background:#febc2e}.bar i:nth-child(3){background:#28c840}.bar em{margin-left:auto;font-style:normal;opacity:.7;white-space:nowrap}.bar span{margin-left:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.frame img{width:100%;height:100%;object-fit:contain;object-position:top;cursor:zoom-in;background:#0b1730;display:block;min-height:0;flex:1}
#hud{position:fixed;left:0;right:0;bottom:0;height:50px;display:flex;align-items:center;gap:10px;padding:0 20px;background:color-mix(in srgb,var(--bg) 88%,transparent);backdrop-filter:blur(6px);border-top:1px solid var(--line);z-index:5}
#hud button{background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:6px 12px;cursor:pointer;font:inherit;font-size:14px}
#hud button:hover{border-color:var(--acc)}#count{font-variant-numeric:tabular-nums;color:var(--mute);font-size:14px;min-width:64px;text-align:center}
#prog{position:fixed;left:0;top:0;height:3px;background:var(--acc);z-index:6;transition:width .25s}
#ttl{flex:1;color:var(--mute);font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#zoom{position:fixed;inset:0;background:#000d;display:none;z-index:20;cursor:zoom-out;overflow:auto}#zoom img{display:block;max-width:none;width:min(2280px,100vw);margin:auto}
#toc{position:fixed;inset:0;background:var(--bg);z-index:15;display:none;overflow:auto;padding:30px 40px}
#toc h3{margin:0 0 14px}#toc ol{columns:3;column-gap:30px;padding-left:24px}#toc li{margin:4px 0;cursor:pointer;break-inside:avoid}#toc li:hover{color:var(--acc)}
@media (max-width:900px){.slide{padding:22px 16px 70px}.s-shot{flex-direction:column}.side{flex:none}h1{font-size:34px}h2{font-size:24px}
.sec-tag{font-size:72px;min-width:0}.s-section{flex-direction:column;align-items:flex-start;gap:10px}.facts{grid-template-columns:1fr 1fr}.tables.two{grid-template-columns:1fr}
.frame img{height:auto}.pipe{grid-template-columns:1fr 1fr}.ps::after{display:none}#toc ol{columns:1}#ttl{display:none}table{font-size:13px}}
"""

JS = r"""
const sl=[...document.querySelectorAll('.slide')];let i=0;
const T=sl.map(s=>(s.querySelector('h1,h2')||{}).textContent||'');
function go(n){i=Math.max(0,Math.min(sl.length-1,n));sl.forEach((s,k)=>s.classList.toggle('on',k===i));
document.getElementById('count').textContent=(i+1)+' / '+sl.length;document.getElementById('prog').style.width=((i+1)/sl.length*100)+'%';
document.getElementById('ttl').textContent=T[i];try{history.replaceState(null,'','#'+(i+1))}catch(e){}}
const toc=document.getElementById('toc'),zoom=document.getElementById('zoom');
document.getElementById('list').innerHTML=T.map((t,k)=>'<li data-k="'+k+'">'+t.replace(/</g,'&lt;')+'</li>').join('');
document.getElementById('list').onclick=e=>{const k=e.target.dataset.k;if(k!=null){toc.style.display='none';go(+k)}};
function tocT(){toc.style.display=toc.style.display==='block'?'none':'block'}
function fs(){document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen().catch(()=>{})}
document.getElementById('prev').onclick=()=>go(i-1);document.getElementById('next').onclick=()=>go(i+1);
document.getElementById('tocb').onclick=tocT;document.getElementById('fsb').onclick=fs;
document.addEventListener('click',e=>{if(e.target.matches('.frame img')){zoom.innerHTML='<img src="'+e.target.src+'">';zoom.style.display='block'}});
zoom.onclick=()=>zoom.style.display='none';
document.addEventListener('keydown',e=>{if(zoom.style.display==='block'){if(e.key==='Escape')zoom.style.display='none';return}
if(['ArrowRight','PageDown',' ','Enter'].includes(e.key)){e.preventDefault();go(i+1)}else if(['ArrowLeft','PageUp','Backspace'].includes(e.key)){e.preventDefault();go(i-1)}
else if(e.key==='Home')go(0);else if(e.key==='End')go(sl.length-1);else if(e.key==='o'||e.key==='O')tocT();else if(e.key==='f'||e.key==='F')fs();else if(e.key==='Escape')toc.style.display='none'});
let x0=null;document.addEventListener('touchstart',e=>{x0=e.touches[0].clientX},{passive:true});
document.addEventListener('touchend',e=>{if(x0==null)return;const d=e.changedTouches[0].clientX-x0;if(Math.abs(d)>60)go(i+(d<0?1:-1));x0=null});
go((parseInt(location.hash.slice(1))||1)-1);
"""


def build():
    slides = "\n".join(render(i, s) for i, s in enumerate(S))
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Digital Twin POC walkthrough</title><style>{CSS}</style></head><body>
<div id="prog"></div><div id="deck">{slides}</div>
<div id="hud"><button id="prev" title="Previous (←)">←</button><span id="count"></span><button id="next" title="Next (→)">→</button>
<span id="ttl"></span><button id="tocb" title="Slide list (O)">Slides</button><button id="fsb" title="Full screen (F)">Full screen</button></div>
<div id="toc"><h3>Slides</h3><ol id="list"></ol></div><div id="zoom"></div>
<script>{JS}</script></body></html>"""
    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    open(OUT, "w", encoding="utf-8").write(doc)
    print(OUT, f"{len(S)} slides", f"{os.path.getsize(OUT) / 1e6:.1f} MB")


if __name__ == "__main__":
    build()
