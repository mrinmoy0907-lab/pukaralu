"""D12 rules, thresholds and SOPs (configured by U10 / approved by the Authority).

Density bands follow the I1 legend: Normal / Crowded / Critical in persons per
m2 per zone kind. The Critical value defaults to the zone limit of the active
threshold profile (literature-indicative, Fruin LoS; NOT approved until the
Authority approves it) and Crowded to 60 % of it.

Each SOP rule maps an alert type and severity to recommended actions, the
owning agency / user type, whether supervisor (U2) approval is needed, and the
acknowledgement timeout after which a task escalates.
"""
from __future__ import annotations

import copy

from ..sim.thresholds import merged

AGENCIES = {
    "ICCC": "ICCC (U1 operator)", "Police": "Police sector (U3)", "Health": "Health (U6)", "Fire": "Fire (U6)", "SDRF": "SDRF (U6)",
    "Traffic": "Traffic / Transport (U7)", "Municipal": "Municipal (U5)", "Volunteers": "Volunteers (U5)", "Camera SI": "Camera SI (U11)",
    "Help desk": "Lost & Found help desk (U8)", "BDDS": "Bomb disposal (Police)", "Admin": "System admin (U10)", "Authority": "Pushkaralu Authority (U5)",
}
AGENCY_ROLE = {"ICCC": "U1", "Police": "U3", "Health": "U6", "Fire": "U6", "SDRF": "U6", "Traffic": "U7", "Municipal": "U5", "Volunteers": "U5",
               "Camera SI": "U11", "Help desk": "U8", "BDDS": "U3", "Admin": "U10", "Authority": "U5"}


def default_thresholds(profile: dict | None) -> dict:
    p = merged(profile)
    per_kind = {}
    for kind, lim in p["limits"].items():
        per_kind[kind] = {"crowded": round(0.6 * float(lim), 2), "critical": float(lim)}
    per_kind.setdefault("sector", {"crowded": 1.2, "critical": 2.0})
    return {
        "per_kind": per_kind,
        "profile_name": p.get("name"),
        "profile_status": p.get("status", "draft"),
        "river_limit_m": 15.5,
        "aqi_limit": 150,
        "parking_full_pct": 90,
        "road_vc_jam": 1.0,
        "forecast_window_min": 30,
        "close_after_normal_s": 600,
        "camera_offline_s": 120,
        "source_silent_factor": 3,
        "facility_max_distance_m": {"toilet": 250, "water_point": 200, "first_aid": 300, "control_point": 300},
        "note": ("Crowded = 60 % and Critical = 100 % of the zone limit of the threshold profile. "
                 "Literature-indicative (Fruin LoS) until approved by the Pushkaralu Authority."),
    }


def band_for(th: dict, kind: str, density: float | None) -> str:
    if density is None:
        return "unknown"
    k = th["per_kind"].get(kind) or th["per_kind"].get("default") or {"crowded": 1.2, "critical": 2.0}
    if density >= k["critical"]:
        return "critical"
    if density >= k["crowded"]:
        return "crowded"
    return "normal"


def limits_for(th: dict, kind: str) -> dict:
    return th["per_kind"].get(kind) or th["per_kind"].get("default") or {"crowded": 1.2, "critical": 2.0}


def _a(code, label, agency, effect=None):
    return {"code": code, "label": label, "agency": agency, "role": AGENCY_ROLE.get(agency, "U1"), "effect": effect}


DEFAULT_RULES = [
    {"type": "density_crowded", "severity": "medium", "title": "{zone} is Crowded", "approval": False, "ack_timeout_s": 300,
     "actions": [_a("surveillance", "Increase surveillance: zone cameras on the video wall", "ICCC", "wall"),
                 _a("volunteers", "Send volunteers to guide the crowd", "Volunteers"),
                 _a("pa", "PA announcement: keep moving, use the alternate ghat", "ICCC")]},
    {"type": "density_critical", "severity": "high", "title": "{zone} is Critical", "approval": True, "ack_timeout_s": 180,
     "actions": [_a("hold", "Hold the inflow at the holding area", "Police", "hold"),
                 _a("divert", "Divert arrivals to the alternate ghat", "Police", "divert"),
                 _a("advisory", "Pilgrim app advisory: use the alternate ghat", "ICCC", "advisory"),
                 _a("barricade", "Barricade / queue line at the chokepoint", "Police"),
                 _a("surveillance", "Zone cameras on the video wall", "ICCC", "wall")]},
    {"type": "forecast_critical", "severity": "medium", "title": "{zone} forecast to reach Critical in ~{minutes} min", "approval": True,
     "ack_timeout_s": 300,
     "actions": [_a("divert", "Pre-emptive diversion to the alternate ghat", "Police", "divert"),
                 _a("hold", "Slow the release from the holding area", "Police", "hold"),
                 _a("advisory", "Pilgrim app advisory", "ICCC", "advisory"),
                 _a("surveillance", "Watch the zone cameras", "ICCC", "wall")]},
    {"type": "queue_build_up", "severity": "medium", "title": "Queue building at {zone}", "approval": False, "ack_timeout_s": 300,
     "actions": [_a("other_entry", "Recommend another entry (signage, PA)", "Police"), _a("volunteers", "More volunteers at the entry", "Volunteers")]},
    {"type": "river_high", "severity": "high", "title": "River level {value} m above the limit {limit} m", "approval": True, "ack_timeout_s": 180,
     "actions": [_a("close_steps", "Close the lower steps of the ghats", "Police", "close_steps"),
                 _a("boats", "Deploy SDRF boats and divers", "SDRF", "dispatch:sdrf"),
                 _a("advisory", "Pilgrim app and PA advisory: do not go beyond the barricade", "ICCC", "advisory")]},
    {"type": "aqi_high", "severity": "low", "title": "AQI {value} above {limit}", "approval": False, "ack_timeout_s": 900,
     "actions": [_a("health_advisory", "Health advisory for elderly pilgrims", "Health")]},
    {"type": "camera_offline", "severity": "low", "title": "Camera {camera} offline", "approval": False, "ack_timeout_s": 900,
     "actions": [_a("maintenance", "Maintenance ticket to the camera SI", "Camera SI"),
                 _a("post_person", "Post a person at the spot until fixed", "Police")]},
    {"type": "unattended_object", "severity": "high", "title": "Unattended object at {zone}", "approval": False, "ack_timeout_s": 120,
     "actions": [_a("verify", "Verify on camera", "ICCC"), _a("cordon", "Cordon and check", "Police", "dispatch:patrol"),
                 _a("bdds", "Inform bomb disposal squad", "BDDS")]},
    {"type": "lost_person_match", "severity": "medium", "title": "Lost-person match: {case}", "approval": False, "ack_timeout_s": 180,
     "actions": [_a("assign_team", "Nearest team to the match location", "Police", "dispatch:patrol")]},
    {"type": "sos", "severity": "high", "title": "SOS from pilgrim app at {zone}", "approval": False, "ack_timeout_s": 120,
     "actions": [_a("police", "Nearest police team", "Police", "dispatch:patrol"), _a("medical", "Nearest medical team / ambulance", "Health", "dispatch:ambulance")]},
    {"type": "medical", "severity": "high", "title": "Medical incident at {zone}", "approval": False, "ack_timeout_s": 120,
     "actions": [_a("medical", "Send the nearest ambulance (GPS)", "Health", "dispatch:ambulance")]},
    {"type": "source_silent", "severity": "low", "title": "Source '{source}' is silent", "approval": False, "ack_timeout_s": 900,
     "actions": [_a("connector", "Check the connector, inform the source owner", "Admin")]},
    {"type": "feed_limit", "severity": "medium", "title": "{source}: {entity} = {value} beyond limit {limit}", "approval": False,
     "ack_timeout_s": 300, "actions": [_a("check", "Check the reading and inform the owner department", "ICCC")]},
    {"type": "parking_full", "severity": "medium", "title": "{lot} {value}% full", "approval": False, "ack_timeout_s": 300,
     "actions": [_a("open_satellite", "Open satellite parking, signage, shuttles", "Traffic", "open_satellite"),
                 _a("advisory", "App advisory: use satellite parking", "ICCC", "advisory")]},
    {"type": "traffic_jam", "severity": "medium", "title": "Jam on {road}", "approval": True, "ack_timeout_s": 300,
     "actions": [_a("divert_traffic", "Divert vehicles, post traffic staff", "Traffic", "divert_traffic"),
                 _a("hold_upstream", "Hold vehicles upstream", "Traffic")]},
    {"type": "ghat_flood_forecast", "severity": "high", "title": "Flood forecast: water at {ghat} in ~{minutes} min (P10)", "approval": True,
     "ack_timeout_s": 120,
     "actions": [_a("evacuate", "Stop bathing; evacuate the ghat steps (PA, app, volunteers)", "Police", "close_steps"),
                 _a("stop_release", "Stop holding releases to the affected ghats", "Police", "hold"),
                 _a("boats", "SDRF boats and divers on standby", "SDRF", "dispatch:sdrf"),
                 _a("advisory", "Pilgrim app advisory: move away from the river", "ICCC", "advisory")]},
    {"type": "junction_blocked", "severity": "high", "title": "{junction}: {kind}, {lanes} lane(s) blocked on the {arm} arm", "approval": True,
     "ack_timeout_s": 180,
     "actions": [_a("secure", "Secure the scene; manual control of the junction", "Traffic", "dispatch:patrol"),
                 _a("tow", "Dispatch the tow crane", "Traffic"),
                 _a("divert_traffic", "Divert shuttles / VMS diversion", "Traffic", "divert_traffic"),
                 _a("hold_upstream", "Hold vehicles at OP; phased release", "Traffic")]},
    {"type": "op_capacity", "severity": "medium", "title": "Outer Parking forecast to fill ({value}%) by {at}", "approval": False, "ack_timeout_s": 300,
     "actions": [_a("vms", "Meter NH inflow with VMS; open overflow parking", "Traffic", "open_satellite"),
                 _a("advisory", "App advisory: use the overflow parking", "ICCC", "advisory")]},
    # video analytics events (local model on the RTSP cameras, Pro model)
    {"type": "va_crowd_surge", "severity": "high", "title": "Crowd surge on {camera} ({zone})", "approval": False, "ack_timeout_s": 120,
     "actions": [_a("verify", "Verify on camera", "ICCC"), _a("hold_upstream", "Hold the inflow upstream", "Police", "hold"),
                 _a("pa", "PA announcement: slow down, keep moving", "ICCC", "advisory")]},
    {"type": "va_counter_flow", "severity": "medium", "title": "Counter flow on {camera} ({zone})", "approval": False, "ack_timeout_s": 180,
     "actions": [_a("verify", "Verify on camera", "ICCC"), _a("marshal", "Volunteers / police to restore one-way flow", "Police", "dispatch:patrol")]},
    {"type": "va_loitering", "severity": "low", "title": "Loitering on {camera} ({zone})", "approval": False, "ack_timeout_s": 600,
     "actions": [_a("verify", "Verify on camera", "ICCC"), _a("check", "Nearest beat to check", "Police", "dispatch:patrol")]},
    {"type": "va_fall", "severity": "high", "title": "Person down on {camera} ({zone})", "approval": False, "ack_timeout_s": 120,
     "actions": [_a("medical", "Nearest medical team", "Health", "dispatch:ambulance"), _a("sdrf", "SDRF / lifeguards if at the water edge", "SDRF", "dispatch:sdrf")]},
    {"type": "va_encircled", "severity": "high", "title": "Person encircled on {camera} ({zone})", "approval": False, "ack_timeout_s": 120,
     "actions": [_a("verify", "Verify on camera", "ICCC"), _a("police", "Women's cell / nearest police team", "Police", "dispatch:patrol")]},
    {"type": "va_weapon", "severity": "high", "title": "Weapon seen on {camera} ({zone})", "approval": False, "ack_timeout_s": 60,
     "actions": [_a("verify", "Verify on camera", "ICCC"), _a("qrt", "Quick reaction team", "Police", "dispatch:patrol")]},
    {"type": "va_vehicle_intrusion", "severity": "medium", "title": "Vehicle in a pedestrian area on {camera}", "approval": False, "ack_timeout_s": 300,
     "actions": [_a("traffic", "Traffic police to remove the vehicle", "Traffic", "dispatch:patrol")]},
    {"type": "va_camera_tamper", "severity": "low", "title": "Camera {camera}: view blocked or frozen", "approval": False, "ack_timeout_s": 900,
     "actions": [_a("maintenance", "Maintenance ticket to the camera SI", "Camera SI")]},
    {"type": "va_fire_smoke", "severity": "high", "title": "Fire / smoke on {camera} ({zone})", "approval": False, "ack_timeout_s": 60,
     "actions": [_a("fire", "Fire tender", "Fire"), _a("clear", "Clear people from the area", "Police", "dispatch:patrol")]},
    {"type": "va_violence", "severity": "high", "title": "Violence on {camera} ({zone})", "approval": False, "ack_timeout_s": 120,
     "actions": [_a("police", "Nearest police team", "Police", "dispatch:patrol")]},
    {"type": "va_intrusion", "severity": "high", "title": "Intrusion / edge crossing on {camera} ({zone})", "approval": False, "ack_timeout_s": 120,
     "actions": [_a("verify", "Verify on camera", "ICCC"), _a("sdrf", "Lifeguards / police to the spot", "SDRF", "dispatch:sdrf")]},
    {"type": "va_water_level", "severity": "high", "title": "Water level alarm on {camera} ({zone})", "approval": True, "ack_timeout_s": 120,
     "actions": [_a("close_steps", "Stop bathing on the ghat steps", "Police", "close_steps"), _a("boats", "SDRF boats on standby", "SDRF", "dispatch:sdrf")]},
    {"type": "va_watchlist", "severity": "high", "title": "Watch-list match on {camera} (restricted)", "approval": False, "ack_timeout_s": 120,
     "actions": [_a("police", "Inform the police control room", "Police")]},
    {"type": "incident", "severity": "medium", "title": "{title}", "approval": False, "ack_timeout_s": 300,
     "actions": [_a("police", "Nearest police team", "Police", "dispatch:patrol")]},
]


def default_rules() -> list[dict]:
    return copy.deepcopy(DEFAULT_RULES)


def rule_for(rules: list[dict], alert_type: str) -> dict:
    for r in rules:
        if r["type"] == alert_type:
            return r
    # rules saved before a rule type existed: use the built-in rule of that type
    return next((r for r in DEFAULT_RULES if r["type"] == alert_type), None) or next(r for r in DEFAULT_RULES if r["type"] == "incident")
