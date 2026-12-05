import type { Tab } from "../store";

export interface UseCase {
  id: string;
  group: string;
  title: string;
  roles: string[];
  users?: string;
  rfp?: string;
  goal: string;
  tab: Tab;
  steps: string[];
}

/**
 * The 14 use cases of the AMNEX techno-functional spec (See / Watch / Connect / Predict / Act), with the
 * users, RFP clauses and screen-by-screen journey quoted from the spec, followed by the planning toolkit
 * use cases of the earlier release. Also used for docs/user-journeys.pdf.
 */
export const USE_CASES: UseCase[] = [
  {
    "group": "See",
    "id": "V1",
    "title": "3D Digital Twin, layer by layer",
    "roles": [
      "U1",
      "U4",
      "U5"
    ],
    "users": "U1, U4, U5 (all others view)",
    "rfp": "4.3 (i), (ii), (iii-a), (xvi), (xvii); 4.18",
    "goal": "A geospatially enabled 3D twin of the event area, with configurable layers, 2D/3D views and object-level navigation.",
    "tab": "twin",
    "steps": [
      "User logs in; role decides the home view. System opens the 3D scene of the PoC area, Layers panel on the left.",
      "User opens the Layers panel. System lists Terrain, Ghats & river front, Roads, Sectors, Holding areas, Parking, Facilities, Cameras.",
      "User switches layers on one by one. System adds each to the scene with its legend.",
      "User toggles 2D / 3D, zooms, rotates, flies along the river front. System keeps layers in sync in both views.",
      "User clicks a ghat. System shows an info card: name, length, steps, facilities nearby, cameras, zone capacity.",
      "User searches a ghat or landmark. System flies to it and highlights it."
    ]
  },
  {
    "group": "See",
    "id": "V2",
    "title": "Area, Zones & Facilities",
    "roles": [
      "U1",
      "U3",
      "U4",
      "U5",
      "U6"
    ],
    "users": "U5 (creates); U1, U3, U4, U6 (view)",
    "rfp": "4.3 (iii-b), (iii-h), (ix), (xxiv)",
    "goal": "Spatial risk and departmental asset visualization; holding-area analytics and inflow/outflow estimation.",
    "tab": "areas",
    "steps": [
      "U5 opens Planning › Draw zone. System shows drawing tools and zone types.",
      "U5 draws a holding area. System shows area in m² and safe capacity at the configured density.",
      "U5 adds facilities as points. System places icons and recomputes nearest-facility distances.",
      "System highlights sectors beyond the set distance from a medical camp or police post.",
      "U5 saves Layout A, edits, saves Layout B, opens Compare. System shows both with capacity totals.",
      "U5 publishes the approved layout. System makes it a layer for all roles."
    ]
  },
  {
    "group": "Watch",
    "id": "C1",
    "title": "Camera Planning & Coverage",
    "roles": [
      "U1",
      "U2",
      "U3",
      "U11"
    ],
    "users": "U1, U2, U11 (plan, edit); U3 (view)",
    "rfp": "4.3 (xiv), (xv), (xviii-a)",
    "goal": "Operations for ~2,000 cameras (scalable to 2,500) and visualization of cameras on the GIS interface.",
    "tab": "cameras",
    "steps": [
      "User switches on the Cameras layer. System shows existing and proposed cameras in different colours.",
      "User clicks a camera. System opens its editable card: height, direction, lens, zone, stream, status.",
      "User changes the direction. System redraws the cone, cut by buildings and trees.",
      "User opens Coverage report. System lists zones with % covered and highlights blind spots.",
      "User adds a camera at a blind spot. System recomputes and the gap closes.",
      "User clicks Export. System downloads the camera list (CSV / GeoJSON)."
    ]
  },
  {
    "group": "Watch",
    "id": "C2",
    "title": "Live Camera Overlay",
    "roles": [
      "U1",
      "U2",
      "U4"
    ],
    "users": "U1 (main), U2, U4",
    "rfp": "4.3 (xviii), (xxxv-a to d)",
    "goal": "Live video overlays, GIS-linked video streams, camera trigger from the GIS map, synchronised visualization.",
    "tab": "live",
    "steps": [
      "U1 opens the map with the Cameras layer. System colours pins online / offline.",
      "U1 clicks a pin. System opens the live feed and draws the footprint.",
      "U1 right-clicks a point › Nearest cameras. System opens up to 4 covering cameras in a grid.",
      "U1 clicks Send to video wall. System pushes it to the chosen tile.",
      "U1 sees an incident and clicks Raise incident. System creates it at the camera location (to A1)."
    ]
  },
  {
    "group": "Connect",
    "id": "I1",
    "title": "AI Video Analytics: Crowd Density",
    "roles": [
      "U1",
      "U2",
      "U3",
      "U4"
    ],
    "users": "U1, U2, U3, U4",
    "rfp": "4.3 (iii-c), (x-b), (xlii-d)",
    "goal": "Real-time crowd density in the 3D twin, ingested from the AI analytics platform.",
    "tab": "density",
    "steps": [
      "U1 switches on the Density layer. System colours zones and shows the legend with threshold values.",
      "U1 clicks a zone. System shows estimated count, density, % of safe capacity, 60-min trend.",
      "U1 clicks View cameras. System opens the cameras behind that count, live.",
      "U1 drags the time slider back 2 hours. System replays the zone colours.",
      "A zone changes band. System highlights it, sounds and adds it to the Alerts panel (to A1)."
    ]
  },
  {
    "group": "Connect",
    "id": "I2",
    "title": "Lost Person & Unattended Object",
    "roles": [
      "U1",
      "U3",
      "U8"
    ],
    "users": "U8 (creates), U1, U3",
    "rfp": "4.3 (xix), (xlii-d)",
    "goal": "Multi-source event correlation and incident visualization from the AI analytics platform.",
    "tab": "lostfound",
    "steps": [
      "U8 opens Lost & found › New case, enters details and the photo. System starts the search.",
      "System lists matches as they arrive: time, camera, confidence, snapshot.",
      "U1 opens the case on the map. System draws the track; the latest match pulses.",
      "U1 clicks a match. System plays the clip from that camera and time.",
      "U1 clicks Assign team. System sends location and photo to the nearest U3.",
      "U3 marks Found. System closes the case and logs the time taken."
    ]
  },
  {
    "group": "Connect",
    "id": "I3",
    "title": "ICCC & Department Feeds",
    "roles": [
      "U1",
      "U6",
      "U7",
      "U10"
    ],
    "users": "U10 (configures), U1, U6, U7",
    "rfp": "4.3 (x), (xxxii), (xlii)",
    "goal": "Ingest and correlate surveillance, IoT, GPS, weather, AQI and river data through REST, SDK, WebSocket or MQTT.",
    "tab": "integration",
    "steps": [
      "U10 opens Integration. System lists sources with protocol, last message, status.",
      "U10 clicks Add source, enters the endpoint, maps fields, clicks Test. System shows sample records.",
      "U10 saves. System starts ingesting and offers Add as layer / widget.",
      "U1 opens the dashboard. System shows weather, AQI and river level with limits.",
      "U1 switches on GPS. System shows ambulances, patrols and staff moving."
    ]
  },
  {
    "group": "Predict",
    "id": "S1",
    "title": "Crowd Movement Simulation",
    "roles": [
      "U2",
      "U3",
      "U4",
      "U5"
    ],
    "users": "U5 (runs); U2, U3, U4 (use results)",
    "rfp": "4.3 (iii-d), (xx-a to d), (xxii); PoC xliii (b)",
    "goal": "Crowd movement simulation, pedestrian flow modelling, density forecasting, crowd accumulation, reverse-flow and abnormal-movement modelling.",
    "tab": "scenarios",
    "steps": [
      "U5 opens Simulation › New scenario. System asks for ghat, time window, footfall level, entry points.",
      "U5 picks the ghat, 4:00–10:00, Peak, three entries. System shows the arrivals curve.",
      "U5 clicks Run. System plays the crowd moving, with time bar and speed control.",
      "System builds the heatmap; bottleneck markers appear with time and peak density.",
      "U5 opens Results. System lists bottlenecks and reverse-flow lanes by severity.",
      "U5 adds a barricade line or changes a route, runs as B.",
      "U5 clicks Compare A / B. System shows both side by side.",
      "U5 clicks Share recommendations. System sends the actions to the chosen users."
    ]
  },
  {
    "group": "Predict",
    "id": "S2",
    "title": "Traffic & Parking Simulation",
    "roles": [
      "U4",
      "U5",
      "U7"
    ],
    "users": "U7 (runs, uses); U5, U4",
    "rfp": "4.3 (iii-f), (xxiii), (xxiv), (xxv)",
    "goal": "Traffic movement simulation, congestion and route analytics, parking occupancy and dynamic mobility planning.",
    "tab": "traffic",
    "steps": [
      "U7 opens Simulation › Traffic. System shows corridors and parking lots.",
      "U7 sets inflow by hour and type, or picks a preset. System shows the inflow chart.",
      "U7 clicks Run. System plays vehicles; jammed segments turn red.",
      "U7 opens Parking. System shows each lot filling and when it is full.",
      "U7 draws a diversion or one-way, runs as B.",
      "U7 clicks Compare. System shows travel time, queue length and parking full times for A and B."
    ]
  },
  {
    "group": "Predict",
    "id": "S3",
    "title": "Congestion Forecast & Trends",
    "roles": [
      "U1",
      "U2",
      "U3",
      "U4"
    ],
    "users": "U1, U2, U3, U4",
    "rfp": "4.3 (iii-e), (xx-e to j); PoC xliii (c), (d)",
    "goal": "Predictive congestion analytics, hotspot forecasting, queue build-up prediction, for 15–30-minute windows.",
    "tab": "forecast",
    "steps": [
      "U1 opens the Prediction panel. System ranks zones by +30 min forecast, with time-to-limit.",
      "U1 clicks the top zone. System shows live actual, +15 / +30 band and the safe limit.",
      "U1 opens Why. System shows inputs: trend, entry inflow, events in the window, historical pattern.",
      "U1 switches the heatmap to Forecast. Zones coloured by forecast band.",
      "U1 clicks View live camera to confirm on the ground.",
      "System suggests: divert to Ghat B via road X. U1 clicks Send to Action (A1)."
    ]
  },
  {
    "group": "Predict",
    "id": "S4",
    "title": "Evacuation Modelling",
    "roles": [
      "U2",
      "U3",
      "U5",
      "U6"
    ],
    "users": "U5, U6 (plan); U2, U3 (use)",
    "rfp": "4.3 (iii-g), (xxvi); PoC xliii (e)",
    "goal": "Emergency scenario simulation, evacuation modelling, route analysis, safe-zone planning, exit capacity and response-time estimation.",
    "tab": "emergency",
    "steps": [
      "U5 opens Simulation › Emergency. System asks for location, type and crowd source.",
      "U5 picks a ghat, Flooding, live crowd. System marks the affected area.",
      "U5 clicks Run. System draws routes and plays the crowd moving out.",
      "System shows load per exit and time to clear; overloaded exits in red.",
      "System draws the fire and ambulance access route.",
      "U5 widens an exit or adds one, runs again. Time to clear updates.",
      "U5 clicks Save as SOP for that ghat and incident type."
    ]
  },
  {
    "group": "Act",
    "id": "A1",
    "title": "Recommended Actions & SOP",
    "roles": [
      "U1",
      "U2",
      "U3",
      "U6",
      "U7",
      "U9"
    ],
    "users": "U1, U2 (decide); U3, U6, U7 (act); U9 (advisories)",
    "rfp": "4.3 (xxi), (xxv), (xxvii) to (xxx); PoC xliii (d), (g)",
    "goal": "Crowd diversion, alternate routes, automated recommendations, SOP workflows, escalation and multi-agency coordination.",
    "tab": "alerts",
    "steps": [
      "System raises an alert. U1 sees zone, severity, source (live / forecast / simulation).",
      "U1 opens it. System shows the zone, its live camera and recommended actions with owners.",
      "U1 edits if needed and sends for approval. U2 approves.",
      "System creates tasks: surveillance (U1), barricade (U3), divert (U3 + app), volunteers (U5).",
      "U3 gets the task on mobile with a map pin, taps Acknowledge; on timeout the system escalates.",
      "U3 marks Done with a photo. System updates status and watches the next readings.",
      "Zone back to Normal: U2 closes the alert. System saves the full log."
    ]
  },
  {
    "group": "Act",
    "id": "A2",
    "title": "Command Dashboards & Reports",
    "roles": [
      "U2",
      "U4",
      "U5",
      "U6",
      "U7"
    ],
    "users": "U4 (main); U2, U5, U6, U7 (agency views)",
    "rfp": "4.3 (iii-j), (xxxiii), (xxxiv), (xxxvi), (xxxvii); PoC xliii (f)",
    "goal": "Centralised, predictive and executive dashboards; agency views; reports in PDF, XLSX, CSV and GIS formats.",
    "tab": "command",
    "steps": [
      "U4 logs in. System opens the command view: KPIs, density map, incidents, weather, river.",
      "U4 clicks a ghat. System drills to its zones, trend, cameras, open tasks.",
      "U6 logs in. System opens the Health view only.",
      "U2 opens Reports › Daily and exports PDF and XLSX.",
      "U2 opens Replay for the morning peak. System replays density, alerts and actions."
    ]
  },
  {
    "group": "Act",
    "id": "A3",
    "title": "Pilgrim Mobile App",
    "roles": [
      "U1",
      "U3",
      "U9"
    ],
    "users": "U9 (pilgrim); U3, volunteers; U1 (receives reports)",
    "rfp": "Amendment 01-12-2026; PoC: mock-up linked to the twin",
    "goal": "Multilingual app: crowd levels, location-based alerts, SOS, lost & found.",
    "tab": "app",
    "steps": [
      "U9 opens the app. App shows nearby ghats with crowd level.",
      "A1 diverts from Ghat A. App shows an advisory: use Ghat B, with directions.",
      "U9 taps SOS. App shares location; ICCC sees a new incident.",
      "U9 reports a missing person with a photo. A new I2 case opens."
    ]
  },
{
    group: "Planning",
    id: "P-01",
    title: "Zone and walkable-area setup",
    roles: ["U5", "U3"],
    goal: "Define operational zones and calculate usable crowd area (excluding water, stalls and barricades).",
    tab: "zones",
    steps: ["Turn on layers", "Draw zone boundary", "Fill zone properties", "Recalculate walkable area", "Review and confirm"],
  },
  {
    group: "Planning",
    id: "P-02",
    title: "Load surveyed GIS, DTM and 3D models",
    roles: ["U5", "U4"],
    goal: "Bring surveyed vectors, DTM/DEM, 3D Tiles, glTF models and orthophotos into the Digital Twin from the data folder.",
    tab: "data",
    steps: ["Copy files into data/sites/<site>", "Scan data folder", "Check provenance and licences", "Verify in 3D"],
  },
  {
    group: "Planning",
    id: "P-03",
    title: "Corridors, gates and network check",
    roles: ["U5"],
    goal: "Draw pedestrian corridors and gates and verify the walkable network is connected.",
    tab: "workbench",
    steps: ["Draw corridor / add gate", "Set width, direction, surface", "Show the pedestrian network", "Fix warnings"],
  },
  {
    group: "Planning",
    id: "P-04",
    title: "Alternative routes and diversions",
    roles: ["U5"],
    goal: "Compare alternative routes between gates and areas, with closures and route capacities.",
    tab: "workbench",
    steps: ["Pick origin and destination", "Close corridors", "Compare routes and bottleneck capacities"],
  },
  {
    group: "Planning",
    id: "P-05",
    title: "Holding-area capacity",
    roles: ["U5", "U2"],
    goal: "Estimate occupancy over time, time to reach the limit and alternative holding areas.",
    tab: "results",
    steps: ["Run the overcrowded-holding preset", "Open holding-area capacity", "Read suggestions"],
  },
  {
    group: "Planning",
    id: "P-06",
    title: "Scenario setup",
    roles: ["U5"],
    goal: "Create a scenario from a preset and edit arrivals, destinations, behaviour and circulation plan.",
    tab: "scenarios",
    steps: ["New from preset", "Edit parameters", "Validate", "Save"],
  },
  {
    group: "Planning",
    id: "P-07",
    title: "Run and monitor a simulation",
    roles: ["U5"],
    goal: "Run agent-based or macroscopic simulations in the background and follow progress.",
    tab: "runs",
    steps: ["Save & run", "Follow progress", "Cancel or reproduce", "Open results"],
  },
  {
    group: "Planning",
    id: "P-08",
    title: "Density, queues and bottlenecks",
    roles: ["U2"],
    goal: "Replay agents and density heatmaps; inspect zone densities, queues and bottlenecks.",
    tab: "results",
    steps: ["Open results", "Replay timeline", "Inspect zones and bottlenecks"],
  },
  {
    group: "Planning",
    id: "P-09",
    title: "Blocked corridor and route failure",
    roles: ["U5", "U2"],
    goal: "Block a corridor or let a route fail mid-run and re-run with diversions.",
    tab: "scenarios",
    steps: ["Disable corridor / closure", "Run", "Check re-routing and new bottlenecks"],
  },
  {
    group: "Planning",
    id: "P-10",
    title: "Emergency evacuation",
    roles: ["U2", "U4"],
    goal: "Simulate an evacuation with chosen exits, closures and routing strategy; read clearance times.",
    tab: "scenarios",
    steps: ["Configure evacuation", "Run", "Read clearance by zone and exit use"],
  },
  {
    group: "Planning",
    id: "P-11",
    title: "Compare baseline and alternative",
    roles: ["U2"],
    goal: "Compare two runs with computed metrics and synchronised 3D views.",
    tab: "compare",
    steps: ["Choose baseline and alternative", "Read metric differences", "Synchronised 3D"],
  },
  {
    group: "Planning",
    id: "P-12",
    title: "Reports, SOP and drill package",
    roles: ["U2", "U4"],
    goal: "Download PDF/CSV/GeoJSON outputs and record review and approval.",
    tab: "reports",
    steps: ["Download report", "Export layout GeoJSON", "Record review / approval"],
  },
  {
    group: "Planning",
    id: "P-13",
    title: "Observed and forecast counts",
    roles: ["U5"],
    goal: "Upload manual or counter counts and compare them with simulated values.",
    tab: "forecast",
    steps: ["Upload CSV", "Compare with simulated counts"],
  },
  {
    group: "Planning",
    id: "P-14",
    title: "Density thresholds approval",
    roles: ["U4", "U2"],
    goal: "Configure density limits and record approval by the competent authority.",
    tab: "config",
    steps: ["Edit limits", "Record approver and date", "Save profile"],
  }
];
