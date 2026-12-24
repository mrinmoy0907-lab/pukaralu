"""PoC Data Sourcing Plan (FRS v2.3 / kick-off deck): one route per dataset, in the order
department data shared → public actual data fit for use → survey if allowed → synthetic (labelled SIM).
Department data later replaces public or synthetic data through the same adapter and schema, with no screen change.
`in_build` states what THIS build uses today."""

DATASETS = [
    ("D-01", "Satellite imagery", "VHR ortho (GPMA / RMC) or purchase", "Sentinel-2, 10 m (free); Google imagery display only", "Drone ortho, AOI-1 / AOI-2", "—", "Public",
     "Basemap switcher: OSM / CARTO / OpenTopoMap / Sentinel-2 cloudless (EOX), cached by the portal"),
    ("D-02", "DEM / terrain", "Survey DEM / contours", "Copernicus GLO-30 / SRTM / CartoDEM, 30 m", "Drone DSM / DTM; ghat steps", "—", "Public",
     "AWS Terrain Tiles (SRTM 30 m): 3D terrain on every map and UC-01 slope once fetched; synthetic DTM fallback"),
    ("D-03", "Permanent structures (footprints, 3D)", "Municipal building layer", "Google Open Buildings / Microsoft footprints / OSM", "Drone 3D, LoD2 / LoD3", "Building heights estimated", "Public + synthetic",
     "~5,600 real footprints (Google Open Buildings / OSM / Microsoft via Overture); heights estimated from footprint where not mapped"),
    ("D-04", "Road network", "PWD / RMC road GIS", "OSM", "—", "Width, direction, capacity", "Public + synthetic", "Real OSM roads, lanes and footpaths via Overture (~3,400 edges, topology from connectors); widths by road class (estimated)"),
    ("D-05", "Pedestrian corridors, ghat approaches", "Mela route plan", "OSM footpaths (partial)", "—", "Indicative routes digitised", "Synthetic", "Real OSM footpaths + indicative ghat promenades; emergency corridors routed on the real network"),
    ("D-06", "River line, ghats and steps", "Ghat survey", "OSM river line; digitised from imagery", "Handheld LiDAR / photos", "Step levels assumed", "Public + indicative",
     "Real Godavari, Pushkar Ghat and Gopadhala Ghat water polygons (OSM); steps and 1 m tiers as bands from the real water edge, elevations assumed"),
    ("D-07", "Temporary structures (Gowthami riverfront, holding areas, parking, toilets, posts)", "Mela layout plan", "—", "—", "Indicative placement (recurring Pushkaralu structures)", "Synthetic",
     "Synthetic camps, holding areas, stalls, barricades, posts with valid-from / valid-to"),
    ("D-08", "Zones / sectors with capacity and safe density", "Pushkaralu sector plan; SOP limits", "Ward boundaries, where published", "—", "Zones drawn; illustrative limits", "Synthetic",
     "19 indicative zones drawn on the real banks (pending the Pushkaralu sector plan); sample safe densities and bands shown in red"),
    ("D-09", "Rainfall", "—", "IMD gridded rainfall; Open-Meteo", "—", "Design-storm scenarios", "Public + synthetic", "Open-Meteo precipitation when reachable + 'Heavy rain' scenario"),
    ("D-10", "River water level", "Irrigation dept. gauge", "CWC / India-WRIS (Rajamahendravaram station: cannot verify)", "—", "Simulated hydrograph", "Synthetic",
     "Simulated gauge hydrograph driving the water-level layer (SIM)"),
    ("D-11", "Camera registry (position, azimuth, FoV)", "ICCC asset register", "—", "Field inventory", "Positions marked on ghats from imagery", "Synthetic (true location)",
     "Synthetic registry with video-system IDs; P-09 calibration from synthetic GCPs (SIM)"),
    ("D-12", "Response assets (medical / police posts, PA, VMS)", "Department asset lists", "OSM POIs (hospitals, police)", "—", "Mela posts, PA, VMS placed", "Public + synthetic",
     "Synthetic posts, hospitals, PA speakers, VMS boards"),
    ("D-13", "CCTV feed / snapshots", "ICCC video system", "—", "—", "CV partner feed from another site, mapped to ghat camera", "Synthetic / replay",
     "Synthetic SVG frames (no faces); real VA events accepted on /api/ingest/va"),
    ("D-14", "Crowd count / density", "VA output", "—", "—", "Simulated per zone, time-stepped", "Synthetic", "Simulator → VA crowd messages per calibrated camera"),
    ("D-15", "VA alerts (overcrowding, fall, unattended object, loitering)", "VA output", "—", "—", "CV partner simulator / replayed events", "Synthetic",
     "Simulator → VA events with detection boxes (foot point via P-09)"),
    ("D-16", "Face-match / missing-person events", "Police / ICCC", "—", "—", "Simulated match events; no real faces", "Synthetic", "Simulated matches with decoys"),
    ("D-17", "City and event-area traffic", "Traffic police / ITMS", "Google traffic display layer only", "—", "Simulated counts and speeds", "Synthetic", "Simulated ITMS speeds"),
    ("D-18", "Parking occupancy, vehicle counts", "Parking / ANPR", "—", "—", "Simulated", "Synthetic", "Simulated lot occupancy"),
    ("D-19", "Bus / train arrivals", "APSRTC / Railways", "Railway timetables", "—", "Special train / bus schedule", "Public + synthetic", "Arrival curve in UC-05 (sample arrivals)"),
    ("D-20", "Emergency calls, ambulance GPS", "108 EMS / Health", "—", "—", "Simulated incidents and tracks", "Synthetic", "Simulated ambulances; Pushkaralu app SOS via /api/app/sos"),
    ("D-21", "Weather (live)", "—", "Open-Meteo / IMD", "—", "—", "Public", "Open-Meteo current weather (live) when reachable, else SIM"),
    ("D-22", "Ritual calendar (Maha Pushkara Snanam / Parvani)", "GPMA schedule", "Published dates (verify)", "—", "—", "Public", "Sample calendar (dates to verify)"),
    ("D-23", "Event history (footfall, alerts, incidents)", "ICCC logs", "—", "—", "Generated by PoC simulation runs", "Synthetic", "Built up by this twin's simulation runs (replay, debrief)"),
]
FIELDS = ["id", "data", "department", "public", "survey", "synthetic", "route", "in_build"]

USE_CASES = [
    ("UC-01", "Site Suitability of Temporary Infrastructure", "Wave 1", "Week 1"), ("UC-02", "Ghat and Zone Capacity Planning", "Wave 1", "Week 1"),
    ("UC-03", "CCTV and Drone Coverage Planning", "Wave 1", "Week 1"), ("UC-04", "PA / Audibility Coverage Planning", "Wave 1", "Week 1"),
    ("UC-05", "Crowd Simulation and Drills", "Wave 1", "Week 1"), ("UC-06", "Peak-Day Ghat Overcrowding and Dynamic Crowd Management", "Wave 2", "Week 1-2"),
    ("UC-07", "Missing Child / Lost Pilgrim Identification and Reunification", "Wave 2", "Week 1-2"), ("UC-08", "Medical Emergency / Person Fall at Ghat", "Wave 2", "Week 1-2"),
    ("UC-09", "Kovvur and Gopadhala Ghat Operating Twin", "Wave 2", "Week 1-2"), ("UC-10", "Ritual Calendar and Sobha Yatra Procession Intelligence", "Wave 1", "Week 1"),
    ("UC-11", "Commissioner's Zone Risk Dashboard", "Wave 2", "Week 1-2"), ("UC-12", "Camera Alerts on the Map", "Wave 2", "Week 1-2"),
    ("UC-13", "Traffic, Parking and Mobility Coordination", "Wave 1", "Week 1"), ("UC-14", "Event Debrief and Review", "Wave 3", "Week 2"),
    ("UC-15", "Infrastructure Decommissioning", "Wave 3", "Week 2"), ("UC-16", "Future-Event Planning and Reuse", "Wave 3", "Week 2"),
    ("UC-17", "Environmental and Utilisation Analysis", "Wave 3", "Week 2"), ("AI", "Camera-Integrated AI Assistant", "Wave 2", "Week 1-2"),
    ("UC-18", "AI Voice Avatar (proposed)", "Wave 3", "Week 2"),
]
SHARED = {"Wave 1": ["P-01", "P-02", "P-04", "P-05", "P-06", "P-08", "P-09"], "Wave 2": ["P-03", "P-07"]}

REAL_VS_SIM = [
    ("Base map and 3D", "Public imagery, 30 m DEM, building footprints, OSM roads (D-01 to D-04)", "Building heights, temporary structures, zones and limits (D-03, D-07, D-08)", "UC-01 to UC-05"),
    ("Camera registry", "Camera positions and directions marked at their true location on the ghats", "Video feed taken from another site, only to show VA capability", "UC-03, UC-06 to UC-08, UC-12"),
    ("During-Mela feeds", "Map, routing graph, alert engine, playbooks, field view", "Crowd counts, VA alerts, traffic, incidents, ambulance tracks; same event schema as live", "UC-06 to UC-13"),
    ("Post-Mela", "Debrief, replay, decommissioning and reuse functions", "Whole event history, generated from PoC simulation runs", "UC-14 to UC-17"),
    ("AI layer", "AI assistant and voice-avatar workflows", "Answers drawn from simulated data", "AI assistant, UC-18 (proposed)"),
]


def catalogue(world=None):
    rows = [dict(zip(FIELDS, d)) for d in DATASETS]
    if world is not None:
        live = getattr(world, "live_weather", None)
        from . import inbox
        used = inbox.used_for()
        for r in rows:
            if r["id"] in used:
                r["route"] = "Department"
                r["status_now"] = "Department data – " + ", ".join(used[r["id"]][:4]) + (" …" if len(used[r["id"]]) > 4 else "")
        for r in rows:
            if r["id"] in ("D-09", "D-21"):
                r["status_now"] = "Public – Open-Meteo live" if live else "Fallback – SIM (Open-Meteo unreachable or disabled)"
    counts = {}
    for r in rows:
        counts[r["route"]] = counts.get(r["route"], 0) + 1
    return {"datasets": rows, "route_counts": counts,
            "order": ["Department data shared?", "Public actual fit for use?", "Survey allowed and feasible?", "Synthetic, labelled SIM"],
            "swap_rule": "Department data replaces public or synthetic data through the same adapter and schema, with no screen change.",
            "use_cases": [{"id": u, "name": n, "wave": w, "week": wk} for u, n, w, wk in USE_CASES], "shared_processes": SHARED,
            "real_vs_sim": [{"area": a, "real": r, "simulated": s, "use_cases": u} for a, r, s, u in REAL_VS_SIM],
            "notes": ["No historical Pushkaralu dataset exists (Corrigendum); crowd and alert baselines are synthetic.",
                      "Licence terms for Google layers and any public footage to be checked before use; Google imagery and traffic for display only.",
                      "Waves open for discussion; UC-18 voice avatar proposed, not frozen."]}
