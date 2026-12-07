# AMNEX PoC – use case traceability

This maps the AMNEX *Godavari Pushkaralu Digital Twin PoC* storyline (v3) and techno-functional
specification to what this repository implements, screen by screen, with the RFP clauses they answer
and what is still simulated. **Every live value in this PoC (VA counts, camera frames, weather, AQI,
river gauge, GPS, traffic counts, field-team responses) is SIMULATED** and labelled SIM in the UI,
the API (`"sim": true`) and every report. A real feed can replace a simulated one without code changes;
see I3 below.

Open the app, pick the user type (U1–U11) at the top right, and the home screen of that user opens.
The SIM mela clock (top bar) runs at 20× by default; **Drill ▾** injects scenarios for demonstrations.

## The 14 use cases

| Code | Use case | Screen (nav) | What works in this build | API | Method (module) | Still SIM / not in PoC |
|---|---|---|---|---|---|---|
| **V1** | 3D twin, layer by layer | See › 3D Twin & Layers | Cesium 3D + OpenLayers 2D in sync; terrain (DTM), river, ghats, roads, sectors, holding, parking, facilities, cameras switch on one by one; search flies to any object; info card (area, steps, frontage, safe capacity, nearby facilities by walking distance, cameras, live density) | `/api/ops/{site}/search`, `/card/{fid}` | `api/ops.py`, `CesiumView`, `PlanMap` | Survey data (orthophoto, DEM, 3D mesh) – drop into `data/sites/<site>/` ([DATA_FOLDER.md](DATA_FOLDER.md)); the bundled layout is SIM geometry on the real OSM river |
| **V2** | Area, zones & facilities | See › Areas & Facilities (+ Zones, Workbench) | Zone register with owners and validity; usable area and capacity; facility gaps by **network walking distance** per sector (toilet 250 m, water 200 m, first aid 300 m, control 300 m – configurable); save plan layouts, compare A/B, publish | `/facilities/gaps`, `/layouts`, `/layouts/compare`, `/layouts/{key}/publish` | multi-source Dijkstra on the walk network | Facility limits are defaults to be confirmed by the Authority |
| **C1** | Camera planning & coverage | Watch › Camera Planning | Ray-cast viewshed per camera (height, bearing, FOV, tilt, range) against buildings/obstructions; coverage % per zone, blind spots, uncovered risk points (gates, chokepoints, steps), duplicate coverage; propose cameras for uncovered areas; register export CSV/GeoJSON | `/coverage`, `/cameras/auto-place`, `/cameras/export.{csv,geojson}` | `ops/coverage.py` | 18 SIM camera positions; occluder heights from the layout |
| **C2** | Live camera overlay | Watch › Live Cameras; `#/wall` | Nearest cameras that *see* a zone, frames with VA count, send to the video wall, raise an incident or a camera-fault ticket from a frame | `/cameras/nearest`, `/cameras/{id}/frame.svg`, `/wall`, `/videos`, `/videos/{vid}/camera`, `/road-density` | `ops/frames.py`, `ops/video_va.py`, `ops/roadflow.py` | **No VMS connected**: frames are synthetic SVGs. **Your own video works now**: upload a clip, real person detection (YOLOX-S) runs on it, place it on a road as camera `VID-nn`; its counts replace SIM there (looped on the mela clock) and the road density over a 5–6 km buffer is extrapolated from it (marked SIM while the roads are SIM) |
| **I1** | VA crowd density | Connect › Crowd Density (U1 home) | Density = Σ VA counts / Σ counted ground area of the zone's online cameras; Normal / Crowded / Critical bands per zone kind; zone card with 60-min trend + 30-min forecast, cameras behind the count, alternatives; replay of the day on the map; 3D pilgrims coloured by density | `/state`, `/zones/{zid}`, `/replay` | `ops/world.py` (`_va_cycle`) | **No VA engine**: counts come from the SIM crowd model (±8 % noise); a real VA posts to `POST /api/ingest/{site}/va` and overrides the SIM count per camera |
| **I2** | Lost person & unattended object | Connect › Lost & Found (U8 home) | Case with photo (deleted on close), SIM face-search sightings with confidence and snapshots, confirm/reject, assign field team, found, close; unattended-object VA events become alerts | `/cases`, `/cases/{id}/{action}`, `/va-events` | `ops/lostfound.py` | Face search is **simulated** (hidden walk + decoys); a real VA posts `face_match` / `unattended_object` events to the same webhook |
| **I3** | ICCC & department feeds | Connect › Feeds & Integration (U10 home) | Source registry (VA D4, VMS D5, weather/AQI/river D8, GPS D9, traffic D10, app D11, calendar D6, history D7); add any source: HTTP push (token), REST pull, MQTT, WebSocket; dotted-path field mapping to the common schema; test with a sample; health ok/stale; limits raise alerts | `/sources`, `/sources/test`, `POST /api/ingest/{site}/{key}` | `ops/feeds.py` | Built-in sources are simulators until endpoints are configured |
| **S1** | Crowd simulation | Predict › Crowd Simulation, Runs, Results, Compare | Agent-based (JuPedSim) and macroscopic (CTM) runs from presets or the editor; density heatmap, bottlenecks, holding capacity, A/B comparison, PDF/CSV/GeoJSON | `/api/scenarios`, `/api/runs`, `/api/compare` | `sim/` ([MODELS.md](MODELS.md)) | Not calibrated against real Pushkaralu data |
| **S2** | Traffic & parking | Predict › Traffic & Parking (U7 home) | Road v/c, queues, travel time (BPR), parking fill and "full at" per lot, satellite lots, plan A vs plan B (open lots from a time, close roads), apply plan live | `/traffic/live`, `/traffic/run`, `/traffic/plan` | `ops/traffic.py` | Mesoscopic point-queue + BPR, **not SUMO**; vehicle inflow is a SIM profile until D10 counts are connected |
| **S3** | Congestion forecast 15–30 min | Predict › Congestion Forecast | Every 2 min per zone: damped Holt trend blended with the D7 history ratio × D6 event factor; +15/+30 with 80 % band; minutes to Crowded/Critical; Why panel; 30-min simulation nowcast as cross-check; accuracy tracker (MAE/MAPE vs what VA measured later); next-hours simulation forecast | `/forecast`, `/forecast/{zid}`, `/forecast/detailed` | `ops/forecast_stat.py` | Calendar and history are SIM; LightGBM is the planned next step **once real history exists** (spec §S3) |
| **S4** | Evacuation & emergency | Predict › Evacuation | Incident at a zone (flooding/fire/stampede/structural): evacuate the **live** crowd (or the planning preset) with the hazard area and its corridors closed; emergency access route from the hospital; save as the zone's SOP (versioned) | `/emergency`, `/sops` | CTM / JuPedSim + CCRP routing | – |
| **A1** | Alerts, recommended actions & SOP | Act › Alerts & SOP (U2 home), Field Tasks (U3/U6 home) | 16 rule types raise alerts with SOP actions (hold, divert to the alternate ghat with spare capacity, advisory, close steps, dispatch nearest vehicle, open satellite parking, divert traffic, video wall); operator edits and sends; **U2/U4 approve**; tasks per agency with acknowledge timer and **escalation**; effects applied to the twin and lifted on close; full audit log | `/alerts`, `/alerts/{id}/{action}`, `/tasks`, `/config/rules` | `ops/rules.py`, `ops/world.py` | Field teams are SIM by default (toggle off to act as U3/U6 yourself); no SMS/radio gateway |
| **A2** | Command dashboards & reports | Act › Command & Reports (U4 home) | Footfall, ghats, alerts per hour, tasks by agency, parking, environment, feed health; role-specific daily report PDF / XLSX / CSV / GeoJSON; replay | `/dashboard`, `/reports/daily.{pdf,xlsx,csv,geojson}`, `/replay` | `ops/reports.py` | – |
| **A3** | Pilgrim mobile app | Act › Pilgrim App; `#/app` | Ghat status in plain words, geofenced advisories from approved alerts, nearby facilities, SOS with location (becomes an A1 alert), missing-person report (becomes an I2 case); English / Telugu / Hindi | `/api/app/{site}/home`, `/sos`, `/missing` | `PilgrimApp.tsx` | Web mock-up (spec: "mock-up linked to the twin"); Telugu/Hindi strings need native-speaker review |

## RFP 4.3 xliii – what is demonstrated at PoC

| xliii | Requirement | Where |
|---|---|---|
| (a) | GIS visualization | V1, V2, C1 (3D + 2D, layers, search, cards) |
| (b) | Crowd simulation | S1 (JuPedSim + CTM), live SIM crowd model behind I1 |
| (c) | Congestion forecasting | S3 (15/30 min, time to limit, Why, accuracy) |
| (d) | Predictive alerts | S3 → A1 rule `forecast_critical` raises an alert before the limit is crossed |
| (e) | Evacuation modelling | S4 (live crowd, hazard closure, access route, SOP) |
| (f) | Dashboard functionality | A2 command dashboard, role views U1–U11 |
| (g) | Workflow automation | A1 send → approve → tasks → acknowledge/escalate → close, with effects on the twin |
| (h) | Multi-system integration | I3 connectors (HTTP push, REST, MQTT, WebSocket) + common schema |
| (i) | Peak-load simulation and operational stress test | `backend/scripts/ops_stress_test.py` → [STRESS_TEST.md](STRESS_TEST.md) |

## User types (U1–U11)

| | User type | Home screen |
|---|---|---|
| U1 | ICCC Operator | I1 Crowd Density |
| U2 | ICCC Supervisor / Shift In-charge | A1 Alerts (approves) |
| U3 | Police Sector / Field Officer | Field Tasks |
| U4 | Mela Officer / District Collector | A2 Command |
| U5 | Planner / GIS Analyst | V2 Areas & Facilities |
| U6 | Health / Fire / SDRF Team | Field Tasks |
| U7 | Traffic & Transport Officer | S2 Traffic & Parking |
| U8 | Lost & Found Help Desk | I2 Lost & Found |
| U9 | Pilgrim | A3 app (`#/app`) |
| U10 | System Administrator / Integrator | I3 Feeds & Integration |
| U11 | Camera SI / VA Partner | C1 Camera Planning |

There is no login in the PoC: the user type is a selector (`?role=U4` in the URL opens U4's home).
Approval and closing rights are enforced per user type by the API (e.g. only U2/U4 approve).

## Data sources (D1–D12)

| | Data | In this build |
|---|---|---|
| D1 | Orthophoto, DEM/DTM, 3D mesh | Data folder loader (GeoTIFF, quantized-mesh, 3D Tiles, glTF); bundled DEM is synthetic |
| D2 | GIS layers (ghats, roads, sectors, facilities…) | SIM layout on the real OSM river; replace via the data folder |
| D3 | Camera register | 18 SIM cameras (`ops_layers_sim.geojson`), editable on the map, exportable |
| D4 | VA counts & events | SIM generator; webhook ready |
| D5 | VMS streams | SIM frames; `stream_url` per camera |
| D6 | Event calendar (muhurtham, VIP) | SIM calendar; edit in Admin › Configuration or upload CSV |
| D7 | Historical footfall profile | SIM 24-h profile; edit in Configuration |
| D8 | Weather, AQI, river gauge | SIM; river and AQI limits raise alerts |
| D9 | GPS of response vehicles | 8 SIM vehicles; nearest is dispatched by A1 |
| D10 | Traffic counts | SIM inflow profile per approach road |
| D11 | Pilgrim app | A3 web app (SOS, missing person) |
| D12 | Thresholds, rules, SOP, agencies | Admin › Configuration (defaults are **literature-indicative and not approved**) |

## Honest limits of this PoC

* **No real VA, VMS, GPS, weather, river or traffic feed is connected.** The simulated feeds produce
  plausible behaviour for demonstrating the workflow; they are not measurements. The connectors and
  the common schema are ready; the platform switches a camera or a source to real data as soon as
  records arrive.
* **Your own video** runs real person detection (YOLOX-S), but: counts undercount dense crowds (people
  hide each other above about 2 p/m²); density depends on the counted ground area, which is estimated
  from the camera's height, tilt and range on flat ground unless you enter the measured area; the clip
  loops on the mela clock. The 5–6 km road density is an **extrapolation** of that one camera's flow
  along the road network (Weidmann fundamental diagram, split at junctions by width, ±15 % + 10 %/km),
  not a measurement of the far road; the long approach roads in site 02 are SIM until real roads are
  fetched with `backend/scripts/fetch_osm_roads.py` (needs internet).
* **Forecast accuracy cannot be claimed.** The pre-bid answer mentions "98 % accuracy"; on SIM data
  the accuracy tracker only verifies the method. Real accuracy depends on VA count accuracy, camera
  coverage (24–27 % of the crowd area in the SIM layout) and real history (D7), and must be measured
  on site with an agreed metric (MAE in p/m² at +15/+30 min is what the tracker reports).
* **Statistical forecast**: damped Holt + history × events (the spec's first-PoC model). LightGBM is
  the next step once real history exists; deep learning is deliberately not used.
* **Traffic** is a mesoscopic point-queue model with BPR delays, not a SUMO microsimulation.
* **Density thresholds** are defaults (Crowded = 60 % and Critical = 100 % of the zone kind's limit)
  and must be set and approved by the Authority.
* **Field response** (acknowledge / done) is simulated unless the SIM field teams are switched off.
* No authentication; user types are a selector. Audit logs are kept per alert, task and case.
* Telugu / Hindi app strings are draft translations.
