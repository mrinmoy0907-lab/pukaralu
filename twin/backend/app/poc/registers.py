"""Assumption Register, Synthetic Data Register and model cards – the single source used by the models,
the portal and the explainer document. Every number a model uses is declared here with its basis.

No department data has been issued for the PoC yet, so every value is a declared assumption ("assumed") until GPMA,
the Water Resources Department or the police issue the data; each one is replaced one-for-one when they do."""

A = {}          # id -> assumption dict
_ORDER = []


def _a(id_, group, item, value, unit, basis, source="assumed", sensitive=False):
    A[id_] = {"id": id_, "group": group, "item": item, "value": value, "unit": unit, "basis": basis, "source": source,
              "sensitive": sensitive}
    _ORDER.append(id_)


def v(id_):
    return A[id_]["value"]


# ---------------------------------------------------------------- demand
_a("D01", "Demand", "Peak-day pilgrims on the NH-16 (Vijayawada) corridor", 1660000, "pilgrims/day", "Assumed: road pilgrims to Rajamahendravaram on a Maha Pushkara Snanam day arriving by NH-16 from the Vijayawada / Eluru side")
_a("D02", "Demand", "Peak-day cars on the corridor", 83000, "veh/day", "NH-16 (Vijayawada) corridor vehicle mix")
_a("D03", "Demand", "Peak-day two-wheelers", 37727, "veh/day", "NH-16 (Vijayawada) corridor vehicle mix")
_a("D04", "Demand", "Peak-day auto / Vikram", 23714, "veh/day", "NH-16 (Vijayawada) corridor vehicle mix")
_a("D05", "Demand", "Peak-day bus / tempo / tractor", 18260, "veh/day", "NH-16 (Vijayawada) corridor vehicle mix")
_a("D06", "Demand", "Occupancy – car", 5.0, "pilgrims/veh", "Family groups on Snanam days; with D07-D09 reproduces 16.5 L ≈ D01", sensitive=True)
_a("D07", "Demand", "Occupancy – two-wheeler", 2.0, "pilgrims/veh", "Rider + pillion")
_a("D08", "Demand", "Occupancy – auto / Vikram", 8.0, "pilgrims/veh", "Shared six-seater Vikram, overloaded on Snanam days")
_a("D09", "Demand", "Occupancy – bus / tempo", 53.0, "pilgrims/veh", "Tourist bus 45-55 seats; balances D01", sensitive=True)
_a("D10", "Demand", "Share of corridor pilgrims through parking", 0.95, "fraction", "Assumed: on the NH-16 corridor all vehicles go to the OP except 5% drop-off / direct walk")
_a("D11", "Demand", "Gowthami riverfront direct ghat load (residents + rail)", 600000, "pilgrims/day", "Assumed: residents of Rajamahendravaram and rail arrivals at Rajahmundry / Godavari stations walking straight to the riverfront ghats")
_a("D12", "Demand", "Share of Gowthami riverfront direct load reaching POC ghats in the modelled window", 0.5, "fraction", "Residents / devotees bathe across the day; half falls in the modelled peak window")
_a("D13", "Demand", "Peak-day hourly arrival profile at the NH entry", "evening build-up, peak 02:00-05:00", "", "Maha Pushkara Snanam pattern: pilgrims travel overnight for the early-morning muhurtham; 24 hourly shares in chain.PROFILE", sensitive=True)

# ---------------------------------------------------------------- road / parking / shuttle
_a("R01", "Road", "NH-16 lanes per direction", 3, "lanes", "NH-16 six-lane section at Rajamahendravaram, 10.5 m per direction")
_a("R02", "Road", "NH lane capacity", 2000, "pcu/h/lane", "IRC-64 multi-lane highway capacity, mixed fleet")
_a("R08", "Road", "Contraflow lanes inbound on the peak night", 2, "lanes", "Assumed: the night peak exceeds 3-lane capacity; Pushkaralu traffic plans open part of the outbound carriageway inbound", sensitive=True)
_a("R03", "Road", "PCU factors car / 2W / auto / bus", "1.0 / 0.5 / 0.8 / 2.2", "pcu", "IRC-106 urban PCU values")
_a("R04", "Road", "NH approach length entry → OP", 6.0, "km", "Indicative until KML; OP placed on NH-16 at Morampudi")
_a("R05", "Parking", "OP entry lanes × processing time", "44 lanes × 15 s", "", "Marshalled entry across the OP lots → 10,560 veh/h, above the night peak")
_a("R06", "Parking", "OP capacity", "1.15 × baseline peak accumulation", "ECS", "No parking plan issued: capacity set so the baseline day peaks at ~87% (OP near capacity on the peak day)", sensitive=True)
_a("R07", "Parking", "ECS per vehicle car / 2W / auto / bus", "1.0 / 0.25 / 0.5 / 3.5", "ECS", "Parking bay equivalents (MoHUA parking guideline practice)")
_a("S01", "Shuttle", "APSRTC shuttle fleet on OP ↔ IP", 1800, "buses", "Sized so baseline boarding waits stay < 20 min except at the overnight peak", sensitive=True)
_a("S02", "Shuttle", "Shuttle capacity (crush)", 60, "pilgrims/bus", "52 seated + standing on short shuttle runs")
_a("S03", "Shuttle", "Running speed OP ↔ IP (free)", 28, "km/h", "Dedicated shuttle corridor on peak days (no private vehicles)")
_a("S04", "Shuttle", "Boarding / alighting time per bus", "4 / 2.5", "min", "60 pilgrims through two doors with marshals")
_a("S05", "Shuttle", "Loading bays at OP / IP", "120 / 100", "bays", "Indicative bay layout")
# ---------------------------------------------------------------- pedestrian / holding / ghats
_a("P01", "Pedestrian", "Free walking speed (pilgrims, luggage, elderly)", 1.2, "m/s", "Below the 1.34 m/s adult norm for Pushkaralu crowds")
_a("P02", "Pedestrian", "Specific flow at bottlenecks", 1.3, "persons/m/s", "Fruin / Weidmann practical maximum", sensitive=True)
_a("P03", "Pedestrian", "Speed-density relation", "Weidmann (1993), jam 5.4 p/m²", "", "Standard macroscopic pedestrian fundamental diagram")
_a("P04", "Pedestrian", "Corridor IP → Gowthami riverfront: widths", "IP plaza 40 m · Stadium Road 30 m · FOB 24 m · riverfront approach 26 m · railway under-bridge 22 m · Saraswathi riverfront road 26 m", "", "Indicative until the KML / RMC road widths are loaded")
_a("H01", "Holding", "Safe density in holding areas", 2.0, "p/m²", "LoS C/D for standing waiting crowds")
_a("H02", "Holding", "Batch release interval", 10, "min", "Managed batch release (holding → ghat)")
_a("G01", "Ghat", "Safe density – flat / steps / bathing front", "2.5 / 1.8 / 1.5", "p/m²", "Twin capacity model (UC-02); sample values until GPMA sets them", sensitive=True)
_a("G02", "Ghat", "Dip time on a Maha Pushkara Snanam", 8, "min", "Twin setting dip_time_min", sensitive=True)
_a("G03", "Ghat", "LoS bands (density)", "A–F: <0.5, 0.5–1, 1–2, 2–3, 3–4, >4 p/m²", "", "Fruin walkway LoS adapted for standing crowds")
# ---------------------------------------------------------------- flood (assumed until the WRD / CWC data are issued)
_a("F01", "Flood", "Polavaram dam → Godavari Bridge gauge travel time", 5.0, "h", "Assumed: ≈ 35–40 km reach at monsoon flood-wave celerity", sensitive=True)
_a("F02", "Flood", "Polavaram spillway capacity", 5000000, "cusecs", "Design figure, 48 radial gates")
_a("F03", "Flood", "Blue line – 1st flood warning", 28317, "cumecs", "≈ 10 lakh cusecs (Dowleswaram practice); bathing stopped at the ghats")
_a("F04", "Flood", "Red line – 3rd flood warning", "49,554", "cumecs", "≈ 17.5 lakh cusecs; riverfront evacuated")
_a("F05", "Flood", "Reference flood peak at the Godavari Bridge gauge", 2580000, "cusecs", "Assumed reference hydrograph, order of the July 2022 flood")
_a("F06", "Flood", "Stage–discharge, Saraswathi Ghat", "RL 14.2→21.4 m for 1→30 lakh cusecs", "", "Assumed rating; Dowleswaram pond level ≈ RL 13.7 m")
_a("F07", "Flood", "Stage–discharge, Gowthami Ghat", "Saraswathi rating − 0.25 m", "", "Assumed: ≈ 400 m downstream")
_a("F08", "Flood", "Ayyappa Ghat rating", "interpolated between Saraswathi and Gowthami by chainage", "", "No section issued – declared synthetic")
_a("F09", "Flood", "Muskingum routing", "10 sub-reaches, K = 5 h total, X = 0.2", "", "Stable for 15-min steps; re-calibrated when the gauge record is issued")
_a("F10", "Flood", "SCS curve numbers (monsoon, wet AMC III)", "Polavaram intermediate 80 · Torrigadda 84 · drains 90 · urban 92", "CN", "Land use (forest / agriculture / urban); wet antecedent conditions in monsoon", sensitive=True)
_a("F11", "Flood", "Sub-catchment areas", "Polavaram intermediate 6,200 · Torrigadda 180 · Kambala / Gowthami drains 30 · urban 45", "km²", "Indicative; replace with the flood study sub-catchments")
_a("F12", "Flood", "Polavaram live storage / start level", "2,130 Mm³ / 97% full", "", "Monsoon operating level on Snanam days (assumed)", sensitive=True)
_a("F13", "Flood", "Forecast uncertainty", "rainfall ×0.8–1.25, travel time ±15%, CN ±4", "", "20-member ensemble → P10 / P50 / P90")
# ---------------------------------------------------------------- evacuation
_a("E01", "Evacuation", "Warning-to-move (pre-movement) time", 5, "min", "PA + marshals; crowds already alert at the ghat", sensitive=True)
_a("E02", "Evacuation", "Exit capacity", "clear width × 1.3 p/m/s × Weidmann factor", "", "Same pedestrian model as the baseline day")
_a("E03", "Evacuation", "Safety margin before water reaches a level", 10, "min", "Level must be clear 10 min before predicted inundation")
_a("E04", "Evacuation", "Stampede-like risk index", "density ≥ 4 p/m² and demand / capacity ≥ 1.2 at a pinch point", "", "Crush risk where queues pile against a constrained exit")
# ---------------------------------------------------------------- junction (M2)
_a("J01", "Junction", "Saturation flow", 1800, "pcu/h/lane", "IRC-SP-41 for urban signalised approaches", sensitive=True)
_a("J02", "Junction", "Cycle / NH green split (baseline)", "120 s / 0.70", "", "Peak-day plan: NH through movement priority, side roads 0.11 each")
_a("J03", "Junction", "Blocked-lane neighbour capacity loss (rubbernecking)", 0.15, "fraction", "HCM incident capacity reduction")
_a("J04", "Junction", "Clearance time – breakdown / accident", "25 / 45", "min", "Tow crane 15 min + hook-up; accident adds ambulance, police formalities", sensitive=True)
_a("J05", "Junction", "Jam spacing in queue", "7 m per pcu", "m", "Standing queue spacing for mixed traffic")
_a("J06", "Junction", "Re-route share (shuttles) – default", 0.4, "fraction", "Share of shuttles re-routed when no detour has been chosen; a chosen detour sets its own share from its capacity")

# ---------------------------------------------------------------- early-warning thresholds (M0 → triggers M1 / M2)
_a("T01", "Alerts", "OP occupancy warning", 85, "% of capacity", "Time to divert to the next OP before it fills")
_a("T02", "Alerts", "Shuttle boarding wait at OP", 30, "min", "Pilgrims start walking on the NH beyond this")
_a("T03", "Alerts", "Pedestrian cell density (FOB, river crossing)", 3.0, "p/m²", "LoS E: shuffling, crush risk at steps / ramps", sensitive=True)
_a("T04", "Alerts", "Holding area occupancy", 90, "% of capacity", "Release or open the next holding area")
_a("T05", "Alerts", "Ghat occupancy", 90, "% of capacity", "Stop releases to this ghat")
_a("T06", "Alerts", "NH-16 queue at the OP entry", 1.5, "km", "Queue reaching the NH carriageway / toll plaza")
_a("T07", "Alerts", "River at the Godavari Bridge gauge rising towards ghat steps", "forecast step inundation < 90 min", "", "Triggers flood evacuation planning")


def assumptions():
    return [A[i] for i in _ORDER]


# ---------------------------------------------------------------- Synthetic Data Register 
SYNTH = [
    {"feed": "Rainfall (mm/h) by sub-catchment", "fields": "time, sub-catchment, mm/h", "logic": "Design storm: user peak intensity × duration with an SCS Type-II-like shape; 15-min steps",
     "range": "0–120 mm/h", "seed": "deterministic (no noise); ensemble members ±20–25%", "anchor": "Flood study sub-catchments; monsoon context (Pushkaralu dates fall in the monsoon)"},
    {"feed": "Dam release schedule (cusecs)", "fields": "time, release step (cusecs), notification time", "logic": "Operator release steps + automatic spill above full storage (level-pool)",
     "range": "0–50 lakh cusecs", "seed": "deterministic", "anchor": "Polavaram release steps of 1–3 lakh cusecs; ≈ 5 h travel to the Godavari Bridge gauge"},
    {"feed": "River stage at Godavari Bridge gauge / ghats", "fields": "time, RL (m), discharge (cusecs)", "logic": "Muskingum-routed release + SCS runoff; stage from the assumed stage–discharge ratings; 'observed' = forecast truth member ±3% noise",
     "range": "RL 13.7–22 m", "seed": "2027", "anchor": "Assumed reference flood (peak 25.8 lakh cusecs); assumed Saraswathi / Gowthami ratings"},
    {"feed": "Parking occupancy (OP / IP)", "fields": "lot, vehicles by type, ECS, fill %, entries / exits per min", "logic": "Chain model: NH arrivals by hourly profile × vehicle mix; departures when the vehicle's pilgrims return",
     "range": "0–100% of capacity", "seed": "2027", "anchor": "NH-16 (Vijayawada) corridor peak-day vehicle mix (1.63 L vehicles)"},
    {"feed": "Synthetic traffic counts on NH", "fields": "time, flow (veh/h, pcu/h), speed, queue length", "logic": "BPR travel time on 3 lanes; queue at OP entry when arrivals exceed entry capacity",
     "range": "0–10,000 pcu/h", "seed": "2027", "anchor": "1.63 L vehicles; 3 lanes per direction (+2 contraflow at the night peak)"},
    {"feed": "Shuttle AVL / GPS", "fields": "bus id, position, state, load, headway", "logic": "Each of 1,800 APSRTC buses simulated on the OP ↔ IP route; dispatch when full, at ≥ 90% after 6 min, or after 12 min",
     "range": "0–60 pilgrims/bus", "seed": "2027", "anchor": "OP → IP shuttle-only rule on peak days"},
    {"feed": "Weather (wind, temperature, humidity)", "fields": "hourly values", "logic": "Diurnal curve + scenario rain; public Open-Meteo when online",
     "range": "18–36 °C", "seed": "2027", "anchor": "Bidder-sourced or simulated"},
    {"feed": "Other crowd sensors (gates)", "fields": "sensor, location, counts in/out, time", "logic": "Tripwire counts at ghat / holding release gates from the chain flows",
     "range": "0–2,000 /min", "seed": "2027", "anchor": "Camera master; CCTV coverage gaps"},
    {"feed": "Synthetic crowd counts (CCTV gaps)", "fields": "zone, count, density, flow, time", "logic": "Camera counts from the twin's density field (VA schema); uncovered cells estimated by distance-weighted interpolation, labelled 'estimated'",
     "range": "0–6 p/m²", "seed": "2027", "anchor": "Blind lanes / ghat areas; matched to nearby cameras"},
    {"feed": "Junction counts & signal phases (shuttle incident)", "fields": "arm, lane, arrivals, queue (pcu), signal phase", "logic": "Shuttle and local flows per arm; deterministic queueing per 30 s",
     "range": "0–1,800 pcu/h/lane", "seed": "2027", "anchor": "Peak-day shuttle flows from the chain model"},
    {"feed": "Breakdown / accident inject (shuttle incident)", "fields": "time, arm, lanes blocked, type", "logic": "Operator inject; clearance per type (25 / 45 min)",
     "range": "1–3 lanes", "seed": "reproducible (no randomness)", "anchor": "Junction case timeline T+0 / T+15 / T+45"},
]

# ---------------------------------------------------------------- model cards
MODELS = [
    {"id": "MC-1", "name": "Connected-zone chain model (baseline day)", "technique": "Stock-and-flow cell transmission over the corridor: NH link (BPR) → OP (queue + accumulation) → shuttle fleet (agent per bus) → IP → pedestrian cells (Weidmann) → holding areas (batch release) → ghats (dip time) → egress → return shuttles → vehicles depart",
     "inputs": "Peak-day demand and vehicle mix (D01-D13), road / parking / shuttle / pedestrian / ghat assumptions (R, S, P, H, G), live gate and holding status",
     "outputs": "Vehicles and pilgrims in every node, flow rates, queues and waits, time to fill, bottlenecks ranked, department to act",
     "training": "No training: physics / queueing model. Calibrated so the daily totals reproduce the assumed 16.6 L pilgrims and 1.63 L vehicles", "validation": "Mass balance checked each step; totals vs the assumed demand; sensitivity (tornado) for key assumptions",
     "limits": "Indicative layout until the KML is loaded; occupancy and capacities are assumptions; no intra-day behavioural change"},
    {"id": "MC-2", "name": "Flood forecast (ghat flood)", "technique": "SCS curve-number runoff + SCS unit hydrograph per sub-catchment; Polavaram level-pool reservoir with operator releases; 10-reach Muskingum routing to the Godavari Bridge gauge; stage from the assumed stage–discharge ratings (monotone interpolation); 20-member ensemble",
     "inputs": "Rainfall (mm/h) per sub-catchment, storm duration, Polavaram start level and release schedule (cusecs), curve numbers, travel time 5 h, assumed ghat ratings (Saraswathi, Ayyappa, Gowthami)",
     "outputs": "Hydrograph at Godavari Bridge gauge (P10/P50/P90), stage RL per ghat, time each step / platform / road goes under, depth over time, blue / red line crossings",
     "training": "Replay of the assumed reference flood (peak 25.8 lakh cusecs at the Godavari Bridge gauge) through the assumed rating tables", "validation": "Assumed reference peak 25.8 lakh cusecs → Gowthami Ghat level above the retaining-wall mark (RL 18.80 m, assumed); to be recalibrated on CWC / WRD gauge data",
     "limits": "Lumped catchments; no 2-D hydraulics (inundation per ghat level, not a flood map of the city); rating extrapolation beyond the tables"},
    {"id": "MC-3", "name": "Evacuation planner (ghat flood)", "technique": "Time-stepped network evacuation on the ghat zones: exits with capacity = width × 1.3 p/m/s × Weidmann factor; zones assigned to exits to minimise the worst clearance vs time-to-inundation; corridors switched entry → exit; stampede-like risk index at pinch points",
     "inputs": "Live crowd per ghat level (CCTV / twin), exits and widths, flood timeline per level, upstream controls (holding, IP, shuttles)",
     "outputs": "Clearance time per zone vs flood arrival, routes and gates (open / close / meter / switch), what to pause upstream and when, people still in danger at T-0",
     "training": "None (deterministic flow model)", "validation": "Cross-checked with the UC-05 crowd-flow engine; mass balance",
     "limits": "Macroscopic: no individual behaviour, assumes compliance after the warning; exit widths indicative"},
    {"id": "MC-4", "name": "Junction queue model (shuttle incident)", "technique": "Lane-group deterministic queueing (input–output) per 30 s with signal capacity s × lanes × g/C, blocked-lane and rubbernecking losses, spillback when the queue exceeds the link length; playbook interventions change capacities / demand",
     "inputs": "Arm demand from the chain (shuttles) + local traffic, lanes, signal plan, inject (arm, lanes, breakdown / accident), interventions",
     "outputs": "Queue per arm (pcu, m, buses), spillback time to the upstream junction and OP, effect of each intervention, detour options on the road network and the load they take, upstream hold and phased release",
     "training": "None", "validation": "Baseline v/c and delays vs HCM signalised-intersection values",
     "limits": "No lane-changing microsimulation; turning shares fixed"},
    {"id": "MC-5", "name": "Crowd analytics on CCTV", "technique": "Person detection (YOLOX-S ONNX, OpenCV HOG fallback) → foot point → homography to ground → density per counting area; hand-count check per camera day / night",
     "inputs": "Video frames, camera pose / control points (P-09)", "outputs": "Count and density per camera and zone; 'not measured' when a camera fails",
     "training": "Pre-trained COCO weights; to be fine-tuned on the issued dense-crowd footage (dataset 1)", "validation": "Hand count vs model count per camera, day and night (Count Check page)",
     "limits": "Under-counts above ~2 p/m² (occlusion) – density-map model planned"},
    {"id": "MC-7", "name": "People-flow agent simulation (walkers)", "technique": "Individual walkers on the pedestrian network: arrivals at entry gates, shortest path to the chosen ghat on a one-way circulation, dwell for the dip, exit by another gate; speed falls with local density (Weidmann); gate capacity = width × 1.3 p/m/s, closed gates redirect walkers",
     "inputs": "Arrival rate per gate, destination shares, gate state (open / regulated / closed), pedestrian network and approach lanes, people per dot", "outputs": "Walker positions, counts and mean direction per camera counting area (VA schema), gate queues, redirected people, counter-flow / reversal",
     "training": "None (rule-based)", "validation": "Flows at gates vs capacity; density field vs the zone model",
     "limits": "Simplified interactions (no social-force collisions); used where no video is available"},
    {"id": "MC-8", "name": "Crowd simulation and drills (UC-05)", "technique": "Macroscopic pedestrian network flow (cell-transmission style) over the zone graph: links with capacity = clear width × 1.3 p/m/s × Weidmann factor shared by both directions, zones with a jam limit of 5.4 p/m²",
     "inputs": "Arrival curve and multiplier, origin shares, alternate-route share, gate regulation, holding areas, closures", "outputs": "Density per zone per minute, peak, minutes above critical, clearance time, longest queue; export to JuPedSim / Vadere",
     "training": "None", "validation": "Against the live twin's zone dynamics; exportable for microscopic cross-check",
     "limits": "Zone-level, not individual"},
    {"id": "MC-6", "name": "Crowd forecast (P-07)", "technique": "LightGBM quantile regression (+30 … +120 min) + simulation from the live state",
     "inputs": "Zone density history, day profile, calendar", "outputs": "P10 / P50 / P90 density, time to High / Critical",
     "training": "Simulation runs until trial data exists; validation gate before operators see it", "validation": "Forecast-vs-actual MAE per horizon",
     "limits": "Trained on simulation – accuracy unproven until trial days"},
]
