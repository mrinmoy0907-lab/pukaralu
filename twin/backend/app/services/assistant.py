"""Camera-integrated AI assistant.

Orchestrator: an open-weight small LLM served by Ollama (e.g. Qwen2.5-3B-Instruct) with tool calls
when reachable; otherwise a deterministic tool-routing orchestrator. Tools read the twin (zone density,
forecast, cameras covering a place, latest frames + scene descriptions, alerts, SOPs, routing).
Scene descriptions for priority cameras are written every 30 s into a search index (TF-IDF here;
SigLIP/CLIP-class embeddings when a GPU model is configured). Rules: never identifies people, never
controls cameras, never creates alerts/cases without operator confirmation, answers "cannot determine"
when proof is missing or confidence < 0.6, logs every question / tool call / answer.
"""
import logging
import json
import re
import time

import httpx
import numpy as np
from shapely.geometry import Point

from .. import db
from ..config import OLLAMA_URL, OLLAMA_MODEL, USE_LLM
from ..geo import from_gj
from . import missing as missing_svc
from . import routing
from . import scene_watch

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
except Exception:  # pragma: no cover
    TfidfVectorizer = None

SOPS = [
    ("SOP-CROWD-01", "Crowd build-up at a ghat", "When a ghat zone reaches the High band (3 p/m² sample) the operator acknowledges within 2 minutes, "
     "regulates entry at the zone gate, opens the nearest holding area and, with zone in-charge (R3) approval, activates the alternate route "
     "to Kotilingala Ghat. VMS, PA and app messages use approved templates only. Close only after the zone stays Normal for 15 minutes."),
    ("SOP-MED-01", "Medical emergency / fall at ghat", "Confirm the fall from the snapshot, assign the nearest medical team and ambulance by route time, "
     "activate a 3 m emergency corridor, announce on PA and keep volunteers on the corridor. Falls near the water edge are one severity higher."),
    ("SOP-MP-01", "Missing child / lost pilgrim", "Open a case at the help desk with description, last seen place and time. Search cameras within 500 m and "
     "60 minutes, confirm or reject each match, alert the nearest QRT with photo and search area, widen by 500 m if no match. Photos are deleted "
     "when the case closes. The assistant never identifies people."),
    ("SOP-QUEUE-01", "Kovvur queue overflow", "When a queue segment stays above capacity for 3 minutes open holding lane H-K1, hold the queue entry "
     "and inform the temple trust. Wait time = people in queue ÷ people leaving per minute."),
    ("SOP-PROC-01", "Maha Pushkara Snanam procession day", "Route closures start 3 hours before the event; officers confirm in the portal. Processions are tracked "
     "on the route with ETA. Restrictions are released by the zone in-charge after the last Sobha Yatra."),
    ("SOP-TRAFFIC-01", "Traffic and parking", "When road speed falls below 30% of free-flow suggest a diversion avoiding congested segments and redirect "
     "arrivals to the parking lot with most free space within reach. Keep emergency corridors clear."),
    ("SOP-ABANDON-01", "Abandoned object", "Cordon 50 m, move the crowd away, call bomb-disposal squad, keep PA calm messaging."),
    ("SOP-RIVER-01", "River level danger", "When the Godavari gauge crosses the danger mark stop bathing at affected ghats, rope barricade the water edge and announce on PA."),
]

_llm_state = {"checked": 0, "ok": False}


def llm_available():
    if USE_LLM == "off":
        return False
    if time.time() - _llm_state["checked"] < 60:
        return _llm_state["ok"]
    try:
        r = httpx.get(f"{OLLAMA_URL}/api/tags", timeout=0.6)
        names = [m.get("name", "") for m in r.json().get("models", [])]
        _llm_state["ok"] = any(OLLAMA_MODEL.split(":")[0] in n for n in names)
    except Exception:
        _llm_state["ok"] = False
    _llm_state["checked"] = time.time()
    return _llm_state["ok"]


# --------------------------------------------------------------------------- scene descriptions
LEVEL = [(0.5, "light"), (1.5, "moderate"), (2.5, "dense"), (3.5, "very dense"), (99, "crush-risk")]


def _level(d):
    return next(l for t, l in LEVEL if d < t)


def describe_scenes(world):
    interval = max(30, world.settings.get("ai", {}).get("interval_s", 30))
    last = getattr(world, "_scene_last", None)
    if last is not None and 0 <= world.tsec - last < interval:
        return
    world._scene_last = world.tsec
    try:
        scene_watch.observe(world)
    except Exception as e:  # pragma: no cover
        logging.getLogger("pdt.assistant").warning("group tracking failed: %s", e)
    recent_events = {}
    for a in world.d["alerts"].values():
        if a.get("camera_id") and world.tsec - a["created_tsec"] < 300 and a["type"] not in ("crowd",):
            recent_events.setdefault(a["camera_id"], []).append(a["type"].replace("_", " "))
    for cid, cam in world.d["cameras"].items():
        if not cam.get("priority") or cam.get("status") == "offline":
            continue
        st = world.cam_state[cid]
        z = world.d["zones"].get(cam.get("zone_id") or "", {})
        lvl = _level(st["density"])
        mv = "people moving in opposite directions (counter-flow)" if world.scn["conflict"].get(cam.get("zone_id")) else "steady movement towards the water edge" if z.get("type") == "ghat" else "steady movement"
        text = f"{z.get('name', cid)}: {lvl} crowd, about {st['count']} people ({st['density']:.1f} per m²), {mv}."
        tags = [lvl, "crowd"]
        for c in missing_svc.scene_hits(world, cid, world.tsec):
            text += f" A {c.get('age') or ''}-year-old {('child' if (c.get('age') or 30) < 14 else 'person')} wearing {c.get('clothing') or 'unknown clothing'} is visible, apparently alone."
            tags.append("alone person")
        n_view = st["count"] or int((world.zone_state.get(cam.get("zone_id") or "", {}).get("smoothed") or 0) * (cam.get("monitored_area_m2") or 0))
        ppl = scene_watch.persons(world, cid, n_view)
        if ppl:
            text += " Visible: " + "; ".join(p["text"] for p in ppl) + "."
            tags += [p["upper_colour"] + " " + p["upper"] for p in ppl]
        evs = recent_events.get(cid)
        if evs:
            text += " Unusual activity: " + ", ".join(sorted(set(evs))) + "."
            tags += evs
        else:
            text += " No unusual activity."
        world.scene_index.append({"camera_id": cid, "zone_id": cam.get("zone_id"), "tsec": world.tsec, "time": world.iso(), "text": text,
                                  "tags": tags, "persons": ppl, "frame_url": f"/api/cameras/{cid}/snapshot.svg?t={world.tsec}", "source": "SIM scene describer"})


# --------------------------------------------------------------------------- place resolution
ALIASES = {"pushkar ghat": "Z-PG", "pushkarghat": "Z-PG", "pushkar": "Z-PG", "markandeya ghat": "Z-MK", "padmavathi": "Z-PD", "lanchila": "Z-LR",
           "kotilingala": "Z-KT", "venugopala": "Z-VG", "kalabhairava": "Z-KB", "entry plaza": "Z-PE", "plaza": "Z-PE", "markandeya temple": "Z-MT",
           "kotagummam": "Z-KO", "innespeta": "Z-MR", "north riverfront": "Z-NB", "goshpada": "Z-GK", "kovvur temple": "Z-GK", "temple": "Z-GK",
           "queue": "Z-GQ", "darshan": "Z-GQ", "gopadhala": "Z-GD", "kovvur ghat": "Z-GD", "kovvur main road": "Z-KV", "h-1": "H-1", "padmavathi riverfront": "H-1",
           "saraswathi": "Z-SR", "saraswati": "Z-SR", "ayyappa": "Z-AY", "gowthami": "Z-GW", "gautami": "Z-GW", "markandeya": "Z-MK",
           "h-2": "H-2", "h-k1": "H-K1"}


def resolve_place(world, q):
    if isinstance(q, dict):
        return q
    qu = q.strip().upper()
    if qu in world.d["gates"]:
        return {"kind": "gate", "id": qu, "zone_id": world.d["gates"][qu]["zone_id"]}
    if qu in world.d["zones"]:
        return {"kind": "zone", "id": qu, "zone_id": qu}
    if qu in world.d["cameras"]:
        return {"kind": "camera", "id": qu, "zone_id": world.d["cameras"][qu].get("zone_id")}
    ql = q.lower()
    m = re.search(r"cam[-\s]?([a-z]{2})[-\s]?(\d{1,2})", ql)
    if m:
        cid = f"CAM-{m.group(1).upper()}-{int(m.group(2)):02d}"
        if cid in world.d["cameras"]:
            return {"kind": "camera", "id": cid, "zone_id": world.d["cameras"][cid].get("zone_id")}
    m = re.search(r"gate\s*(?:no\.?\s*)?(t?\d+)", ql)
    if m:
        g = m.group(1).upper()
        gid = f"G-{g}" if g.startswith("T") else f"G-{int(g):02d}"
        if gid in world.d["gates"]:
            return {"kind": "gate", "id": gid, "zone_id": world.d["gates"][gid]["zone_id"]}
    for k in sorted(ALIASES, key=len, reverse=True):
        if k in ql:
            return {"kind": "zone", "id": ALIASES[k], "zone_id": ALIASES[k]}
    for zid, z in world.d["zones"].items():
        if z["name"].lower() in ql:
            return {"kind": "zone", "id": zid, "zone_id": zid}
    return None


# --------------------------------------------------------------------------- tools
def tool_cameras_for(world, place):
    if place["kind"] == "camera":
        return [place["id"]]
    if place["kind"] == "gate":
        p = from_gj(world.d["gates"][place["id"]]["geometry"]).buffer(25)
        cams = [c for c in world.d["cameras"] if not world.d["cameras"][c].get("planned") and world.cam_cov[c].intersects(p)]
    else:
        cams = [c for c, cam in world.d["cameras"].items() if cam.get("zone_id") == place["zone_id"] and not cam.get("planned")]
    maxc = world.settings.get("ai", {}).get("max_cameras", 8)
    return cams[:maxc]


def tool_zone_status(world, zid):
    st = world.zone_state[zid]
    z = world.d["zones"][zid]
    fc = st.get("forecast") or {}
    return {"zone_id": zid, "zone": z["name"], "density": round(st["smoothed"], 2), "class": st["cls"], "count": st["count"],
            "coverage_pct": st["coverage"], "trend10_pct": round(st["trend10"], 0), "stale": st["stale"],
            "forecast_30": (fc.get("horizons") or {}).get(30), "time_to_critical_min": fc.get("time_to_critical_min"),
            "risk": st.get("risk"), "bands": world.bands(zid)}


def tool_frames(world, cams):
    out = []
    for c in cams:
        st = world.cam_state[c]
        desc = next((s for s in reversed(world.scene_index) if s["camera_id"] == c), None)
        out.append({"camera_id": c, "time": world.iso(), "frame_url": f"/api/cameras/{c}/snapshot.svg?t={world.tsec}",
                    "count": st["count"], "density": round(st["density"], 2), "online": world.d["cameras"][c].get("status") != "offline",
                    "fresh": st["last"] is not None and world.tsec - st["last"] <= 60, "description": desc["text"] if desc else None,
                    "location": world.camera_ll(c)})
    return out


def tool_search_descriptions(world, text, k=6):
    docs = list(world.scene_index)
    if not docs or TfidfVectorizer is None:
        return []
    vec = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
    M = vec.fit_transform([d["text"] for d in docs] + [text])
    sims = cosine_similarity(M[-1], M[:-1]).ravel()
    idx = np.argsort(-sims)[:k * 3]
    out, seen = [], set()
    for i in idx:
        d = docs[i]
        key = d["camera_id"]
        if key in seen or sims[i] <= 0:
            continue
        seen.add(key)
        out.append({**d, "similarity": round(float(sims[i]), 3), "location": world.camera_ll(d["camera_id"])})
        if len(out) >= k:
            break
    return out


def tool_sop(text, k=2):
    if TfidfVectorizer is None:
        return [{"id": s[0], "title": s[1], "text": s[2]} for s in SOPS[:k]]
    vec = TfidfVectorizer(stop_words="english")
    M = vec.fit_transform([s[1] + " " + s[2] for s in SOPS] + [text])
    sims = cosine_similarity(M[-1], M[:-1]).ravel()
    return [{"id": SOPS[i][0], "title": SOPS[i][1], "text": SOPS[i][2], "score": round(float(sims[i]), 2)} for i in np.argsort(-sims)[:k] if sims[i] > 0]


def tool_alerts(world, zid=None, minutes=30):
    since = world.tsec - minutes * 60
    al = [a for a in world.d["alerts"].values() if a["created_tsec"] >= since and (zid is None or a.get("zone_id") == zid)]
    return [{"id": a["id"], "time": a["created"], "title": a["title"], "severity": a["severity"], "status": a["status"]}
            for a in sorted(al, key=lambda a: -a["created_tsec"])][:15]


def tool_outlook(world, minutes=120, aoi=None):
    """Next N minutes for every crowd zone: forecast (p50 and range) and the simulation run from the live state; plus events."""
    rank = {"Critical": 3, "High": 2, "Moderate": 1, "Normal": 0}
    hz = min([30, 60, 90, 120], key=lambda h: abs(h - minutes))
    rows = []
    for zid, st in world.zone_state.items():
        z = world.d["zones"][zid]
        if z["type"] == "holding" or (aoi and z["aoi"] != aoi):
            continue
        fc, o = st.get("forecast") or {}, st.get("outlook") or {}
        h = (fc.get("horizons") or {}).get(hz) or {}
        rows.append({"zone_id": zid, "zone": z["name"], "now": round(st["smoothed"], 2), "class_now": st["cls"],
                     "forecast_p50": h.get("p50"), "range": [h.get("p10"), h.get("p90")], "class_then": world.classify(zid, h["p50"]) if h.get("p50") is not None else None,
                     "sim_peak": o.get("peak"), "sim_peak_in_min": o.get("peak_in_min"), "sim_peak_class": o.get("peak_cls"),
                     "time_to_high_min": fc.get("time_to_high_min"), "time_to_critical_min": fc.get("time_to_critical_min")})
    rows.sort(key=lambda r: (-rank.get(r["sim_peak_class"] or r["class_then"] or "Normal", 0), -(r["sim_peak"] or r["forecast_p50"] or 0)))
    ev = [{"name": e["name"], "in_min": round((e["t"] - world.tsec) / 60)} for e in (world.scn.get("events") or []) if 0 <= (e["t"] - world.tsec) / 60 <= minutes]
    return {"horizon_min": hz, "zones": rows, "events": ev}


VA_LABEL = {"weapon": "weapon", "traffic_jam": "traffic jam", "vehicle_count": "vehicle count", "loitering": "loitering",
            "women_safety": "woman in distress", "fall": "person fall", "abandoned_object": "abandoned object",
            "vehicle_intrusion": "vehicle in pedestrian zone", "watchlist_match": "watch-list match", "crowd": "crowd count", "face": "face (not enrolled)"}
VA_INTENTS = [
    ("weapon", r"weapon|\bguns?\b|pistol|revolver|rifle|knife|knives|sword|talwar|hathiyar|chaa?ku|katta|\baxe\b|machete|armed|trishul|trident"),
    ("women_safety", r"(women|woman|mahila|ladies|lady|girl|female|aurat)\w*\b.*\b(danger|unsafe|safe|safety|harass\w*|distress|trouble|sos|help|attack\w*|follow\w*|chas\w*|encircl\w*|surround\w*|alone|khatre)"
                     r"|harass|eve.?teas|\bsos\b|distress|molest|chased|being followed|encircl"),
    ("traffic_jam", r"traffic|\bjam\b|jammed|congest|road (block|choke)|vehicles?|gaa?di|\bcars?\b|\bbus(es)?\b|trucks?|two.?wheeler|\bbikes?\b|\bauto\b|rickshaw|anpr"),
    ("loitering", r"loiter|hanging around|suspicious\w* (person|people|standing|waiting)|ghoom|idle for long|same place for"),
    ("fall", r"\bfall\b|\bfell\b|fallen|slip\w*|collaps\w*|faint\w*|gir (gaya|gayi|gaye)"),
    ("abandoned_object", r"abandon\w*|unattended|left (bag|object|luggage)|suspicious (bag|object|package)|lawaa?ris|bomb"),
]


def tool_va_events(world, types=None, zone_id=None, minutes=60):
    """VA events (from the VA webhook, video analytics or SIM) in the last N minutes."""
    from . import va_analytics as vaa
    rows = vaa.recent(world, types=types, minutes=minutes, zone_id=zone_id)
    return [{k: r.get(k) for k in ("time", "type", "label", "camera_id", "zone_id", "confidence", "alert_id", "note", "source", "count", "lon", "lat")} for r in rows]


TOOLS_SPEC = [
    {"type": "function", "function": {"name": "va_events", "description": "Video-analytics detections in the last N minutes: weapon (religious items like trishul are logged, not alarmed), traffic_jam, vehicle_count, loitering, women_safety, fall, abandoned_object, vehicle_intrusion",
                                      "parameters": {"type": "object", "properties": {"types": {"type": "array", "items": {"type": "string"}}, "place": {"type": "string"}, "minutes": {"type": "integer"}}}}},
    {"type": "function", "function": {"name": "video_feeds", "description": "Recorded / live video feeds: position on each recording's loop since system start, people counted, density, detections",
                                      "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "vehicles", "description": "Latest vehicle count per road camera (per minute, by class) with speed",
                                      "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "zone_status", "description": "Live crowd density, class, trend, coverage and forecast for a zone, gate or camera",
                                      "parameters": {"type": "object", "properties": {"place": {"type": "string"}}, "required": ["place"]}}},
    {"type": "function", "function": {"name": "camera_frames", "description": "Latest frames and scene descriptions from cameras covering a place",
                                      "parameters": {"type": "object", "properties": {"place": {"type": "string"}}, "required": ["place"]}}},
    {"type": "function", "function": {"name": "search_descriptions", "description": "Search stored camera scene descriptions (e.g. clothing, activity)",
                                      "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}},
    {"type": "function", "function": {"name": "recent_alerts", "description": "Alerts in the last N minutes, optionally for a place",
                                      "parameters": {"type": "object", "properties": {"place": {"type": "string"}, "minutes": {"type": "integer"}}}}},
    {"type": "function", "function": {"name": "sop_lookup", "description": "Standard operating procedure text for a situation",
                                      "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}},
    {"type": "function", "function": {"name": "group_dwell", "description": "Small groups of people standing together in one place on the priority cameras, with how long they have been there",
                                      "parameters": {"type": "object", "properties": {"n_min": {"type": "integer"}, "n_max": {"type": "integer"}, "minutes": {"type": "integer"}}}}},
    {"type": "function", "function": {"name": "search_people", "description": "Find people in camera view by clothing description (colour + garment, bag, cap). Description only – never identity",
                                      "parameters": {"type": "object", "properties": {"text": {"type": "string"}, "minutes": {"type": "integer"}}, "required": ["text"]}}},
    {"type": "function", "function": {"name": "outlook", "description": "Crowd forecast for the next N minutes (up to 120) for all zones and the scheduled events",
                                      "parameters": {"type": "object", "properties": {"minutes": {"type": "integer"}}}}},
    {"type": "function", "function": {"name": "nearest_resource", "description": "Nearest team or facility of a type to a place, ranked by route time",
                                      "parameters": {"type": "object", "properties": {"place": {"type": "string"}, "kind": {"type": "string"}}, "required": ["place", "kind"]}}},
]


# --------------------------------------------------------------------------- orchestration
IDENTIFY = re.compile(r"\b(who is|identify (the |this |that |a )?(person|man|woman|boy|girl|people|him|her|them|face|devotee)|identity|name of (the|this) (person|man|woman)"
                      r"|recogni[sz]e (him|her|face)|face match|whose face)\b", re.I)
WHO = re.compile(r"\b(who is|whose|name of|face (match|recogni)|recogni[sz]e (him|her|face)|identity)\b", re.I)
CONTROL = re.compile(r"\b(pan|tilt|zoom|rotate|move|turn) (the )?camera\b", re.I)


def ask(world, question, user, context=None):
    t0 = time.time()
    context = context or {}
    q = question.strip()
    tools_used, proofs, highlights = [], [], {"cameras": [], "zones": []}
    draft = None
    conf = 0.0
    engine = "tool-routing orchestrator (rules)"
    describe_only = bool(scene_watch.parse_attributes(q)) and not WHO.search(q)
    if IDENTIFY.search(q) and not describe_only:
        answer = ("I can't identify people. Identity checks are only done through the authorised Police watch-list system. "
                  "I can describe what cameras show (clothing, activity, location) or help open a missing-person case.")
        conf = 1.0
    elif CONTROL.search(q):
        answer = "I don't control cameras. Please use the VMS client for PTZ control; I can show the latest frames from cameras covering a place."
        conf = 1.0
    else:
        res = None
        if llm_available():
            try:
                res = _ask_llm(world, q, context)
                engine = f"Ollama {OLLAMA_MODEL} (tool calls)"
            except Exception as e:  # fall back on any LLM failure
                res = None
                logging.getLogger("pdt.assistant").warning("LLM orchestrator failed: %s", e)
                engine = "tool-routing orchestrator"
        if res is None:
            res = _ask_rules(world, q, context)
        answer, conf, tools_used, proofs, highlights, draft = res
    min_c = world.settings.get("ai", {}).get("min_confidence", 0.6)
    if conf < min_c:
        answer = f"Cannot determine with enough confidence ({conf:.2f} < {min_c}). " + (answer if answer.startswith("No") or answer.startswith("I") else "Proof is missing or data is stale/low-coverage.")
        proofs = [p for p in proofs if p.get("type") != "frame"]
        draft = None
    elapsed = round(time.time() - t0, 2)
    db.write_qa(world.tsec, user["id"], q, answer, tools_used, conf, engine)
    return {"question": q, "answer": answer, "confidence": round(conf, 2), "proofs": proofs, "highlights": highlights,
            "tools": tools_used, "draft": draft, "engine": engine, "seconds": elapsed, "time": world.iso()}


def _run_tool(world, name, args, tools_used, proofs, highlights):
    tools_used.append({"tool": name, "args": args})
    if name in ("zone_status", "camera_frames", "nearest_resource", "recent_alerts", "va_events") and args.get("place"):
        place = resolve_place(world, args["place"])
        if not place:
            return {"error": f"Unknown place {args['place']}"}
        if not place.get("zone_id"):
            return {"error": f"{place['id']} is not in a crowd zone"}
    else:
        place = None
    if name == "zone_status":
        st = tool_zone_status(world, place["zone_id"])
        highlights["zones"].append(place["zone_id"])
        proofs.append({"type": "data", "title": f"{st['zone']} live density", "data": st, "time": world.iso()})
        return st
    if name == "camera_frames":
        cams = tool_cameras_for(world, place)
        frames = tool_frames(world, cams)
        highlights["cameras"] += cams
        for f in frames[:4]:
            proofs.append({"type": "frame", "title": f["camera_id"], **f})
        return frames
    if name == "search_descriptions":
        hits = tool_search_descriptions(world, args["text"])
        for h in hits[:4]:
            proofs.append({"type": "frame", "title": f"{h['camera_id']} @ {h['time'][11:19]}", "camera_id": h["camera_id"], "frame_url": h["frame_url"],
                           "description": h["text"], "similarity": h["similarity"], "time": h["time"], "location": h["location"]})
            highlights["cameras"].append(h["camera_id"])
        return hits
    if name == "group_dwell":
        g = scene_watch.groups(world, int(args.get("n_min") or 4), int(args.get("n_max") or 6), int(args.get("minutes") or 15))
        for x in g[:4]:
            proofs.append({"type": "frame", "title": f"{x['camera_id']} · {x['people']} people · {x['minutes']} min", "camera_id": x["camera_id"],
                           "frame_url": x["frame_url"], "description": f"{x['people']} people together since {x['since']} ({x['minutes']} min) at {x['zone'] or x['camera_id']} – {x['source']}",
                           "time": world.iso(), "location": x["location"], "fresh": True})
            highlights["cameras"].append(x["camera_id"])
        proofs.append({"type": "data", "title": "Groups standing together", "data": g, "time": world.iso()})
        return g
    if name == "search_people":
        want, hits = scene_watch.search_people(world, args["text"], int(args.get("minutes") or 60))
        for h in hits[:4]:
            proofs.append({"type": "frame", "title": f"{h['camera_id']} @ {h['time'][11:19]}", "camera_id": h["camera_id"], "frame_url": h["frame_url"],
                           "description": h["person"]["text"], "time": h["time"], "location": h["location"], "fresh": True})
            highlights["cameras"].append(h["camera_id"])
        return {"looking_for": [" ".join(x for x in w if x) for w in want], "matches": hits}
    if name == "outlook":
        o = tool_outlook(world, int(args.get("minutes") or 120))
        proofs.append({"type": "data", "title": f"Next {o['horizon_min']} min – zones", "data": o["zones"][:12], "time": world.iso()})
        highlights["zones"] += [r["zone_id"] for r in o["zones"][:5]]
        return o
    if name == "va_events":
        zid = place["zone_id"] if place else None
        ev = tool_va_events(world, args.get("types") or None, zid, int(args.get("minutes") or 60))
        proofs.append({"type": "data", "title": "Video-analytics detections", "data": ev[:40], "time": world.iso()})
        cams = list(dict.fromkeys(e["camera_id"] for e in ev if e.get("camera_id") in world.d["cameras"]))[:4]
        for f in tool_frames(world, cams):
            proofs.append({"type": "frame", "title": f["camera_id"], **f})
        highlights["cameras"] += cams
        return ev
    if name == "video_feeds":
        v = tool_video_feeds(world)
        proofs.append({"type": "data", "title": "Video feeds", "data": v, "time": world.iso()})
        return v
    if name == "vehicles":
        from . import va_analytics as vaa
        v = vaa.vehicles(world)
        proofs.append({"type": "data", "title": "Vehicle count per road camera (per min)", "data": v, "time": world.iso()})
        highlights["cameras"] += [r["camera_id"] for r in v[:4] if r["camera_id"] in world.d["cameras"]]
        return v
    if name == "recent_alerts":
        al = tool_alerts(world, place["zone_id"] if place else None, int(args.get("minutes") or 30))
        proofs.append({"type": "data", "title": "Alerts", "data": al, "time": world.iso()})
        return al
    if name == "sop_lookup":
        s = tool_sop(args["text"])
        for x in s:
            proofs.append({"type": "sop", "title": f"{x['id']} {x['title']}", "text": x["text"]})
        return s
    if name == "nearest_resource":
        x, y = world.zone_center(place["zone_id"])
        if place["kind"] == "gate":
            p = from_gj(world.d["gates"][place["id"]]["geometry"])
            x, y = p.x, p.y
        r = routing.nearest_resources(world, (x, y), args.get("kind", "Medical"), limit=3)
        proofs.append({"type": "data", "title": f"Nearest {args.get('kind')}", "data": [{k: v for k, v in i.items() if k not in ('route', 'x', 'y')} for i in r]})
        return [{k: v for k, v in i.items() if k not in ("route", "x", "y")} for i in r]
    return {"error": "unknown tool"}


def _ask_rules(world, q, context):
    ql = q.lower()
    tools_used, proofs, highlights = [], [], {"cameras": [], "zones": []}
    draft = None
    place = resolve_place(world, q) or (resolve_place(world, context.get("zone_id", "")) if context.get("zone_id") else None)
    if context.get("camera_id") and not place:
        place = {"kind": "camera", "id": context["camera_id"], "zone_id": world.d["cameras"][context["camera_id"]].get("zone_id")}
    vf = _ask_videos(world, ql, tools_used, proofs, highlights)
    if vf:
        return vf
    va = _ask_va(world, q, ql, place, tools_used, proofs, highlights)
    if va:
        return va
    # small groups standing together for a long time
    if re.search(r"\b(group|together|gather\w*|huddl\w*|loiter\w*|standing|crowding)\b", ql) and re.search(r"\b(person|persons|people|men|women|group|together)\b", ql):
        nums = [int(n) for n in re.findall(r"\b(\d{1,2})\b", ql)]
        mm = re.search(r"(\d{1,3})\s*(min|minutes|mins)", ql)
        mins = int(mm.group(1)) if mm else 15
        cnt = [n for n in nums if n != mins] or [4, 6]
        n_min, n_max = (min(cnt), max(cnt)) if len(cnt) > 1 else (cnt[0], cnt[0] + 1)
        g = _run_tool(world, "group_dwell", {"n_min": n_min, "n_max": n_max, "minutes": mins}, tools_used, proofs, highlights)
        if g:
            ans = (f"{len(g)} place(s) where {n_min}–{n_max} people have been standing together for {mins} min or more: " +
                   "; ".join(f"{x['zone'] or x['camera_id']} ({x['camera_id']}) – {x['people']} people since {x['since']}, {x['minutes']} min" for x in g[:5]) +
                   ". Check the frames before sending anyone; it may be a family resting.")
            return ans, 0.82, tools_used, proofs, highlights, None
        return (f"No group of {n_min}–{n_max} people has stayed together in one place for {mins} min or more on the "
                f"{sum(1 for c in world.d['cameras'].values() if c.get('priority'))} priority cameras right now."), 0.8, tools_used, proofs, highlights, None
    # crowd forecast for the next hours (no place named → all zones)
    if re.search(r"\b(forecast|outlook|predict\w*|next\s+\d*\s*(hour|hours|hrs|h|min|minutes))\b", ql) and not place:
        hm = re.search(r"(\d+(?:\.\d)?)\s*(hour|hours|hrs|h)\b", ql)
        mm = re.search(r"(\d+)\s*(min|minutes)", ql)
        mins = int(float(hm.group(1)) * 60) if hm else int(mm.group(1)) if mm else 120
        if "two hour" in ql or "2 hour" in ql:
            mins = 120
        mins = max(30, min(120, mins))
        o = _run_tool(world, "outlook", {"minutes": mins}, tools_used, proofs, highlights)
        hot = [r for r in o["zones"] if (r["sim_peak_class"] in ("High", "Critical")) or (r["class_then"] in ("High", "Critical"))]
        top = o["zones"][:4]
        ans = f"Next {mins // 60 if mins % 60 == 0 else mins} {'hours' if mins % 60 == 0 and mins > 60 else 'hour' if mins == 60 else 'min'}: "
        if hot:
            ans += (f"{len(hot)} zone(s) expected to reach High/Critical – " + "; ".join(
                f"{r['zone']} {r['now']} → {r['forecast_p50']} p/m² ({r['class_then'] or '—'})" + (f", simulated peak {r['sim_peak']} p/m² in {r['sim_peak_in_min']} min" if r.get("sim_peak") is not None else "")
                for r in hot[:5]) + ". ")
        else:
            ans += "no zone is expected to reach High or Critical. Busiest: " + "; ".join(f"{r['zone']} {r['now']} → {r['forecast_p50']} p/m²" for r in top) + ". "
        if o["events"]:
            ans += "Scheduled: " + "; ".join(f"{e['name']} in {e['in_min']} min" for e in o["events"][:4]) + ". "
        ans += "Densities in people per m² (p/m²); forecast = P50 of the zone model, range in the table."
        return ans, 0.86, tools_used, proofs, highlights, None
    # people by clothing (description match – never identity)
    want = scene_watch.parse_attributes(q)
    if any(c is not None or g != "child" for c, g in want) and (re.search(r"\b(find|search|look\w*|where|spot|any|identify|show|track|locate|person|man|woman|child|someone)\b", ql)):
        mm = re.search(r"last (\d+)\s*min", ql)
        r = _run_tool(world, "search_people", {"text": q, "minutes": int(mm.group(1)) if mm else 60}, tools_used, proofs, highlights)
        lf, hits = " + ".join(r["looking_for"]), r["matches"]
        # a reported missing person seen alone on a camera comes first
        alone = [h for h in tool_search_descriptions(world, q) if h["similarity"] >= 0.15 and "apparently alone" in h["text"]]
        if alone:
            a = alone[0]
            tools_used.append({"tool": "search_descriptions", "args": {"text": q}})
            proofs.insert(0, {"type": "frame", "title": f"{a['camera_id']} @ {a['time'][11:19]}", "camera_id": a["camera_id"], "frame_url": a["frame_url"],
                              "description": a["text"], "similarity": a["similarity"], "time": a["time"], "location": a["location"]})
            highlights["cameras"].insert(0, a["camera_id"])
            return (f"Possible match on {a['camera_id']} ({world.d['zones'].get(a['zone_id'] or '', {}).get('name', '')}) at {a['time'][11:19]}: “{a['text']}”. "
                    f"{len(hits)} other person(s) in matching clothing. Suggestions only – please confirm on the frames."), min(0.93, 0.45 + a["similarity"]), tools_used, proofs, highlights, \
                {"kind": "case", "label": "Create missing-person case", "data": {"description": q, "last_seen_lon": a["location"][0], "last_seen_lat": a["location"][1], "last_seen_place": a["camera_id"]}}
        if hits:
            ans = (f"{len(hits)} person(s) seen matching “{lf}” in the last {int(mm.group(1)) if mm else 60} min: " +
                   "; ".join(f"{h['camera_id']} ({world.d['zones'].get(h['zone_id'] or '', {}).get('name', '')}) at {h['time'][11:16]} – {h['person']['text']}" for h in hits[:5]) +
                   ". This is a clothing match only, not identification – confirm on the frames.")
            top = hits[0]
            draft = {"kind": "case", "label": "Create missing-person case", "data": {"description": q, "last_seen_lon": top["location"][0],
                                                                                      "last_seen_lat": top["location"][1], "last_seen_place": top["camera_id"]}}
            return ans, min(0.9, 0.65 + 0.05 * len(hits)), tools_used, proofs, highlights, draft
        return (f"Nobody matching “{lf}” was seen on the priority cameras in the last {int(mm.group(1)) if mm else 60} min. "
                "Clothing is read only on priority cameras every 30 s."), 0.75, tools_used, proofs, highlights, None
    # person search by description
    if re.search(r"\b(find|search|look(ing)? for|where is|spot|any)\b.*\b(child|boy|girl|man|woman|person|kid|wearing|shirt|saree|sari|kurta|frock|dress|alone)\b", ql) \
            or re.search(r"\bwearing\b", ql):
        hits = _run_tool(world, "search_descriptions", {"text": q}, tools_used, proofs, highlights)
        good = [h for h in hits if h["similarity"] >= 0.12]
        if good:
            top = good[0]
            conf = min(0.93, 0.45 + top["similarity"])
            answer = (f"Possible match on {top['camera_id']} ({world.d['zones'].get(top['zone_id'] or '', {}).get('name', '')}) at {top['time'][11:19]}: "
                      f"\"{top['text']}\". {len(good) - 1} other candidate(s). These are suggestions only – please confirm on the frames.")
            draft = {"kind": "case", "label": "Create missing-person case", "data": {"description": q, "last_seen_lon": top["location"][0],
                                                                                      "last_seen_lat": top["location"][1], "last_seen_place": top["camera_id"]}}
        else:
            conf = 0.3
            answer = "No stored scene description matches that description in the indexed cameras."
        return answer, conf, tools_used, proofs, highlights, draft
    if re.search(r"\b(sop|procedure|what should|how (do|to) (we )?handle|steps|playbook|protocol)\b", ql):
        s = _run_tool(world, "sop_lookup", {"text": q}, tools_used, proofs, highlights)
        if s:
            return f"{s[0]['title']}: {s[0]['text']}", 0.9, tools_used, proofs, highlights, None
        return "No SOP found for that question.", 0.3, tools_used, proofs, highlights, None
    if re.search(r"\b(summar\w*|what happened|last \d+ ?min\w*|incidents?|alerts?)\b", ql):
        m = re.search(r"last (\d+)\s*min", ql)
        mins = int(m.group(1)) if m else 30
        al = _run_tool(world, "recent_alerts", {"place": place["id"] if place else None, "minutes": mins}, tools_used, proofs, highlights)
        crit = [z for z, st in world.zone_state.items() if st["cls"] in ("High", "Critical")]
        txt = f"In the last {mins} min: {len(al)} alert(s)" + (f" at {world.d['zones'][place['zone_id']]['name']}" if place else "") + ". "
        if al:
            txt += "Latest: " + "; ".join(f"{a['time'][11:16]} {a['title']} ({a['severity']}, {a['status']})" for a in al[:4]) + ". "
        txt += ("Zones in High/Critical now: " + ", ".join(world.d["zones"][z]["name"] for z in crit) + ".") if crit else "No zone is in the High/Critical band now."
        return txt, 0.9, tools_used, proofs, highlights, None
    if re.search(r"\b(nearest|closest|how long|route|reach)\b", ql) and place:
        kind = "Medical" if re.search(r"medic|doctor|ambulance|health", ql) else "QRT" if "qrt" in ql else "Police" if "police" in ql else \
            "help_desk" if "help" in ql else "medical_post" if "post" in ql else "Medical"
        if "ambulance" in ql:
            kind = "ambulance"
        r = _run_tool(world, "nearest_resource", {"place": place["id"], "kind": kind}, tools_used, proofs, highlights)
        highlights["zones"].append(place["zone_id"])
        if r:
            pname = world.d["zones"].get(place["zone_id"], {}).get("name", place["id"]) if place["kind"] == "zone" else place["id"]
            return (f"Nearest {kind} to {pname}: " + ", ".join(f"{x['id']} ({x['eta_min']} min)" for x in r[:3]) +
                    ". Times use the walking network with live crowd slow-down."), 0.88, tools_used, proofs, highlights, None
        return "No available resource of that type.", 0.4, tools_used, proofs, highlights, None
    if place:
        st = _run_tool(world, "zone_status", {"place": place["id"]}, tools_used, proofs, highlights)
        frames = _run_tool(world, "camera_frames", {"place": place["id"]}, tools_used, proofs, highlights)
        fresh = [f for f in frames if f["fresh"] and f["online"]]
        if st["stale"] or not fresh:
            return f"Data for {st['zone']} is stale or no camera covering it is online.", 0.35, tools_used, proofs, highlights, None
        conf = min(0.95, 0.55 + 0.4 * min(1.0, st["coverage_pct"] / 70) * (len(fresh) / max(len(frames), 1)))
        where = world.d["gates"][place["id"]]["name"] if place["kind"] == "gate" else place["id"] if place["kind"] == "camera" else st["zone"]
        cams_density = np.mean([f["density"] for f in fresh])
        if re.search(r"forecast|will|next|later|critical in|predict", ql):
            fc = st.get("forecast_30") or {}
            answer = (f"{st['zone']} is {st['class']} now ({st['density']} p/m²). Forecast in 30 min: {fc.get('p50', '—')} p/m² "
                      f"(range {fc.get('p10', '—')}–{fc.get('p90', '—')})" + (f"; critical in about {st['time_to_critical_min']} min." if st.get('time_to_critical_min') is not None else "; not expected to reach critical in 90 min."))
        else:
            desc = next((f["description"] for f in fresh if f.get("description")), None)
            answer = (f"{where}: {st['class']} – about {cams_density:.1f} people/m² in camera view, zone {st['density']} p/m² "
                      f"(≈{st['count']} people, trend {st['trend10_pct']:+.0f}% in 10 min, coverage {st['coverage_pct']}%). "
                      + (f"Scene: {desc}" if desc else "") + f" Based on {len(fresh)} camera(s) at {world.iso()[11:19]}.")
        if "draft alert" in ql or "raise alert" in ql:
            draft = {"kind": "alert", "label": "Draft crowd alert", "data": {"zone_id": place["zone_id"], "title": f"Operator alert: crowd at {st['zone']}", "severity": "High"}}
        return answer, conf, tools_used, proofs, highlights, draft
    return _ask_anything(world, q, ql, tools_used, proofs, highlights)


WORDNUM = {"a": 1, "an": 1, "one": 1, "ek": 1, "two": 2, "do": 2, "three": 3, "teen": 3, "four": 4, "char": 4, "five": 5, "paanch": 5,
           "six": 6, "twelve": 12, "half": 0.5, "aadha": 0.5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty five": 45}


def _minutes_in(ql, default=60):
    """Period asked for: 'last 2 hours', 'last two hours', 'pichhle do ghante', 'past 30 min', 'today'."""
    num = r"(\d+(?:\.\d)?|" + "|".join(sorted(WORDNUM, key=len, reverse=True)) + r")"
    hm = re.search(r"(?:last|past|pichhle|pichle|previous|in the)?\s*" + num + r"\s*(hour|hours|hrs|hr|h|ghante|ghanta|ghanton)\b", ql)
    mm = re.search(r"(?:last|past|pichhle|pichle|previous|in the)?\s*" + num + r"\s*(min|mins|minutes|minute|minat)\b", ql)
    val = lambda g: float(g) if g[0].isdigit() else WORDNUM[g]
    if hm:
        return int(val(hm.group(1)) * 60)
    if mm:
        return int(val(mm.group(1)))
    if re.search(r"\b(last|past|pichhle|previous) hour\b", ql):
        return 60
    if re.search(r"\btoday|aaj\b", ql):
        return 24 * 60
    return default


def _where(world, e):
    z = world.d["zones"].get(e.get("zone_id") or "", {}).get("name")
    c = world.d["cameras"].get(e.get("camera_id") or "", {}).get("name")
    return z or c or e.get("camera_id") or "unknown camera"


def tool_video_feeds(world):
    """Recorded / live video feeds: what each is playing now (position on its loop since system start), people counted, detections."""
    from . import videova, va_analytics as vaa
    out = []
    for f in videova.feeds.values():
        if not f.get("camera_id"):
            continue
        cid = f["camera_id"]
        st = world.cam_state.get(cid, {})
        pos, loops = videova.playhead(f["duration_s"]) if f.get("duration_s") else (None, None)
        ev = [r for r in vaa.recent(world, minutes=60, camera_id=cid) if r["type"] not in ("vehicle_count", "crowd")]
        veh = vaa.vehicle_state(world).get(cid)
        out.append({"feed": f["id"], "camera_id": cid, "name": world.d["cameras"].get(cid, {}).get("name", cid), "status": f.get("status"),
                    "length_s": f.get("duration_s"), "position_s": round(pos, 1) if pos is not None else None, "loops": loops,
                    "people": f.get("count"), "density": round(st.get("density", 0), 2) if st else None,
                    "zone": world.d["zones"].get(world.d["cameras"].get(cid, {}).get("zone_id") or "", {}).get("name"),
                    "vehicles_per_min": veh["total"] if veh else None, "detections_60min": len(ev),
                    "latest_detection": f"{VA_LABEL.get(ev[0]['type'], ev[0]['type'])} at {ev[0]['time'][11:16]}" if ev else None})
    return out


def _mmss(s):
    s = int(s or 0)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _ask_videos(world, ql, tools_used, proofs, highlights):
    """Questions about the recorded / live video feeds."""
    if not re.search(r"\b(videos?|recordings?|clips?|footage|cctv feeds?|video feeds?|playing|loop\w*)\b", ql):
        return None
    from . import videova
    tools_used.append({"tool": "video_feeds", "args": {}})
    v = tool_video_feeds(world)
    proofs.append({"type": "data", "title": "Video feeds", "data": v, "time": world.iso()})
    run = [x for x in v if x["status"] == "running"]
    highlights["cameras"] += [x["camera_id"] for x in run[:6]]
    for x in run[:3]:
        proofs.append({"type": "frame", "title": x["camera_id"], "camera_id": x["camera_id"], "frame_url": f"/api/video/frame/{x['camera_id']}.jpg",
                       "description": f"{x['people']} people counted", "time": world.iso(), "fresh": True})
    if not v:
        return ("No video feed is running. Recordings put in the data folder (videos) or added on Administration ▸ Video Analytics start "
                "playing from system start and loop at their own length."), 0.8, tools_used, proofs, highlights, None
    up = time.time() - videova.T0
    txt = (f"{len(run)} of {len(v)} video feed(s) running; recordings started together {_mmss(up)} ago and each loops at its own length. " +
           "; ".join(f"{x['name']}" + (f" ({x['zone']})" if x["zone"] else "") + f": {x['people'] if x['people'] is not None else '—'} people"
                     + (f", {x['density']} p/m²" if x["density"] else "")
                     + (f", at {_mmss(x['position_s'])} of {_mmss(x['length_s'])}, loop {x['loops'] + 1}" if x["length_s"] else ", live stream")
                     + (f", {x['vehicles_per_min']} vehicles/min" if x["vehicles_per_min"] is not None else "")
                     + (f", {x['detections_60min']} detection(s) in 60 min (latest {x['latest_detection']})" if x["detections_60min"] else "")
                     for x in v[:8]) + ".")
    return txt, 0.88, tools_used, proofs, highlights, None


def _ask_va(world, q, ql, place, tools_used, proofs, highlights):
    """Questions about what the video analytics detected: weapon, women in distress, traffic / vehicles, loitering, fall,
    abandoned object. Answers from the VA event log (VA webhook, video analytics, SIM) – any wording, any place."""
    kinds = [k for k, pat in VA_INTENTS if re.search(pat, ql)]
    if not kinds:
        return None
    from . import va_analytics as vaa
    if "loitering" in kinds and re.search(r"\b\d{1,2}\s*[-–to]+\s*\d{1,2}\b|\bgroup\b|together", ql):
        return None                                              # "4–5 people together for 15 min" → group dwell
    mins = _minutes_in(ql, 60)
    pl = place if place and place.get("zone_id") else None
    parts = []
    conf = 0.86
    for k in kinds:
        if k == "traffic_jam":
            v = _run_tool(world, "vehicles", {}, tools_used, proofs, highlights)
            jams = _run_tool(world, "va_events", {"types": ["traffic_jam"], "minutes": mins}, tools_used, proofs, highlights)
            open_j = [a for a in world.d["alerts"].values() if a.get("type") == "traffic_jam" and a["status"] in ("Detected", "Assigned", "Responding")]
            slow_roads = sorted(((r, world.edges[e].get("name") or e) for e, r in world.road_ratio.items() if r < 0.4), key=lambda x: x[0])
            names = list(dict.fromkeys(n for _, n in slow_roads))
            itms = (f"Road speeds (ITMS): {len(slow_roads)} segment(s) under 40% of free speed" + (f" – {', '.join(names[:4])}" if names else "")
                    + "." if slow_roads else "Road speeds (ITMS): traffic moving on all segments.")
            if world.closures:
                itms += f" {len(world.closures)} road closure(s) active."
            if not v and not jams:
                parts.append("No camera vehicle-count feed has reported in the last 15 min. " + itms)
                continue
            tot = sum(r["per_min"] for r in v)
            since = world.tsec - mins * 60
            passed = 0
            for st in vaa.vehicle_state(world).values():           # one count per camera per minute → vehicles in the period
                h = [(t, n) for t, n, _ in st["hist"] if t >= since]
                if len(h) > 1:
                    dt = max(60.0, (h[-1][0] - h[0][0]) / max(len(h) - 1, 1))
                    passed += sum(n for _, n in h) * dt / 60.0
            txt = (f"Total vehicles: ≈{int(round(passed)):,} passed the road cameras in the last {mins} min; right now {tot} per min" if passed else f"Vehicles: {tot} per min")
            txt += (f" on {len(v)} road camera(s)" + (" – " + "; ".join(
                f"{r['name']} {r['per_min']}/min ({', '.join(f'{n} {c}' for c, n in r['by_class'].items() if n)}), {r['speed_kmh'] if r['speed_kmh'] is not None else '—'} km/h"
                for r in v[:4]) if v else "") + ". ")
            slow = [r for r in v if r.get("speed_kmh") is not None and r["speed_kmh"] < 10]
            if jams or slow:
                txt += (f"Traffic jam: {len(jams)} detection(s) in the last {mins} min" + (", latest " + "; ".join(
                    f"{_where(world, e)} at {e['time'][11:16]} – {e['label'] or ''}" for e in jams[:3]) if jams else "") +
                        (f"; slow (<10 km/h) now at {', '.join(r['name'] for r in slow)}" if slow else "") +
                        (f"; {len(open_j)} open jam alert(s) with Traffic Police" if open_j else "") + ".")
            else:
                txt += "No traffic jam – all road cameras show moving traffic."
            parts.append(txt + " " + itms)
            continue
        ev = _run_tool(world, "va_events", {"types": [k], "place": pl["id"] if pl else None, "minutes": mins}, tools_used, proofs, highlights)
        where = f" at {world.d['zones'][pl['zone_id']]['name']}" if pl else ""
        if k == "weapon":
            real = [e for e in ev if not e.get("note")]
            rel = [e for e in ev if e.get("note")]
            if real:
                txt = (f"Weapon: {len(real)} detection(s){where} in the last {mins} min – " + "; ".join(
                    f"{e['label'] or 'weapon'} on {_where(world, e)} at {e['time'][11:16]} (confidence {e['confidence']}" + (f", alert {e['alert_id']}" if e.get("alert_id") else "") + ")"
                    for e in real[:4]) + ". Police QRT is routed on each alert; verify on the frame.")
            else:
                txt = f"No weapon seen{where} in the last {mins} min."
            if rel:
                kinds_rel = sorted({(e['label'] or 'religious item').lower() for e in rel})
                txt += f" {len(rel)} religious item(s) ({', '.join(kinds_rel[:5])}) were seen and NOT treated as weapons."
            if re.search(r"trishul|trident|gada|chakra|danda|chimta|religio|mytholog", ql):
                txt = ("Trishul, gada, chakra, danda, chimta, shankh and other religious items are not weapons: the weapon model has them as "
                       "separate classes and never raises an alert on them (a sword in an Sobha Yatra procession on its route is also only logged). ") + txt
            parts.append(txt)
            continue
        name = VA_LABEL.get(k, k)
        if ev:
            parts.append(f"{name.capitalize()}: {len(ev)} detection(s){where} in the last {mins} min – " + "; ".join(
                f"{_where(world, e)} at {e['time'][11:16]}" + (f" ({e['label']})" if e.get("label") else "") + (f", alert {e['alert_id']}" if e.get("alert_id") else "")
                for e in ev[:5]) + ".")
        else:
            parts.append(f"No {name} detected{where} in the last {mins} min.")
    from . import va_analytics as vaa
    srcs = sorted({r["source"] for r in vaa.recent(world, minutes=mins)})
    if srcs:
        parts.append(f"Sources: {', '.join(srcs)}.")
    return " ".join(parts), conf, tools_used, proofs, highlights, None


def _ask_anything(world, q, ql, tools_used, proofs, highlights):
    """Any other question: search everything the feeds gave (camera scene descriptions, VA detections, alerts) for the words
    of the question, and answer with what matches plus the current situation – never a dead end."""
    from . import va_analytics as vaa
    words = [w for w in re.findall(r"[a-z\u0900-\u097f]{3,}", ql) if w not in STOP]
    hits = []
    if words:
        for d in tool_search_descriptions(world, q):
            if d["similarity"] >= 0.12:
                hits.append(("scene", d["similarity"], d))
        for r in vaa.recent(world, minutes=180):
            text = " ".join(str(x) for x in (r["type"], VA_LABEL.get(r["type"], ""), r.get("label"), r.get("note"), _where(world, r))).lower()
            sc = sum(1 for w in words if w in text) / len(words)
            if sc > 0 and r["type"] not in ("vehicle_count", "crowd"):
                hits.append(("va", sc, r))
        for a in world.d["alerts"].values():
            if world.tsec - a.get("created_tsec", 0) > 3 * 3600:
                continue
            sc = sum(1 for w in words if w in (a["title"] + " " + a.get("type", "")).lower()) / len(words)
            if sc > 0:
                hits.append(("alert", sc, a))
    hits.sort(key=lambda h: -h[1])
    tools_used.append({"tool": "search_all_feeds", "args": {"text": q}})
    lines = []
    for kind, sc, h in hits[:5]:
        if kind == "scene":
            lines.append(f"{h['camera_id']} at {h['time'][11:16]}: “{h['text']}”")
            proofs.append({"type": "frame", "title": f"{h['camera_id']} @ {h['time'][11:19]}", "camera_id": h["camera_id"], "frame_url": h["frame_url"],
                           "description": h["text"], "time": h["time"], "location": h["location"]})
            highlights["cameras"].append(h["camera_id"])
        elif kind == "va":
            lines.append(f"{VA_LABEL.get(h['type'], h['type'])} on {_where(world, h)} at {h['time'][11:16]}" + (f" ({h['label']})" if h.get("label") else ""))
        else:
            lines.append(f"alert {h['id']} {h['title']} ({h['severity']}, {h['status']})")
    # current situation, always
    busy = sorted(world.zone_state.items(), key=lambda kv: -kv[1]["smoothed"])
    hot = [(z, st) for z, st in busy if st["cls"] in ("High", "Critical")]
    openal = [a for a in world.d["alerts"].values() if a["status"] in ("Detected", "Assigned", "Responding")]
    from collections import Counter
    s = dict(Counter(r["type"] for r in vaa.recent(world, minutes=60) if not r.get("note")))
    sit = (f"Now ({world.iso()[11:16]}): " + (f"{len(hot)} zone(s) High/Critical – " + ", ".join(f"{world.d['zones'][z]['name']} {st['smoothed']:.1f} p/m²" for z, st in hot[:4])
                                          if hot else "no zone High/Critical; busiest " + ", ".join(f"{world.d['zones'][z]['name']} {st['smoothed']:.1f} p/m²" for z, st in busy[:3]))
           + f"; {len(openal)} open alert(s)")
    va_txt = ", ".join(f"{n} {VA_LABEL.get(k, k)}" for k, n in s.items() if k not in ("vehicle_count", "crowd"))
    if va_txt:
        sit += f"; video analytics in the last hour: {va_txt}"
    try:
        from . import videova
        nv = sum(1 for f in videova.feeds.values() if f.get("status") == "running")
        if nv:
            sit += f"; {nv} video feed(s) running"
    except Exception:
        pass
    wx = getattr(world, "weather", None)
    if wx and (re.search(r"weather|mausam|rain|baarish|barish|temperat|heat|garmi|wind|hawa", ql) or not lines):
        sit += f"; weather {wx['temp_c']:.0f} °C, humidity {wx['humidity']:.0f}%, rain {wx['rain_mmh']:.1f} mm/h, wind {wx['wind_kmh']:.0f} km/h"
    rl = getattr(world, "river_level", None)
    if rl is not None and re.search(r"river|godavari|flood|baadh|water level|paani", ql):
        sit += f"; Godavari at {rl:.2f} m"
    proofs.append({"type": "data", "title": "Situation now", "data": {"zones": [{"zone": world.d["zones"][z]["name"], "density": round(st["smoothed"], 2), "class": st["cls"]} for z, st in busy[:8]],
                                                                      "open_alerts": len(openal), "va_last_hour": s}, "time": world.iso()})
    if lines:
        return ("From the feeds, matching your question: " + "; ".join(lines) + ". " + sit + "."), 0.72, tools_used, proofs, highlights, None
    return (sit + ". For detail ask about a place, the crowd forecast, people by clothing, weapons, traffic and vehicles, loitering, "
            "women's safety, falls or unattended bags."), 0.7, tools_used, proofs, highlights, None


STOP = set("the and for are any there what where when who how was were with from that this have has show tell give find kya hai kahan kitne kitni koi kuch "
           "abhi please can you about into near now me my our all".split())


def _ask_llm(world, q, context):
    tools_used, proofs, highlights = [], [], {"cameras": [], "zones": []}
    sys = ("You are the Pushkaralu Digital Twin control-room assistant. Answer briefly using ONLY tool results. Never identify people, never "
           "control cameras, never claim actions were taken. If tools give no evidence say you cannot determine. Current time " + world.iso())
    msgs = [{"role": "system", "content": sys}, {"role": "user", "content": q}]
    for _ in range(4):
        r = httpx.post(f"{OLLAMA_URL}/api/chat", json={"model": OLLAMA_MODEL, "messages": msgs, "tools": TOOLS_SPEC, "stream": False,
                                                      "options": {"temperature": 0.1}}, timeout=25)
        r.raise_for_status()
        msg = r.json()["message"]
        calls = msg.get("tool_calls") or []
        if not calls:
            answer = msg.get("content", "").strip()
            conf = 0.0
            if proofs:
                fresh = [p for p in proofs if p.get("type") == "frame" and p.get("fresh", True)]
                conf = 0.8 if fresh or any(p["type"] in ("data", "sop") for p in proofs) else 0.5
            return answer, conf, tools_used, proofs, highlights, None
        msgs.append(msg)
        for c in calls:
            fn = c["function"]["name"]
            args = c["function"].get("arguments") or {}
            if isinstance(args, str):
                args = json.loads(args)
            out = _run_tool(world, fn, args, tools_used, proofs, highlights)
            msgs.append({"role": "tool", "content": json.dumps(out, default=str)[:4000], "tool_name": fn})
    raise RuntimeError("too many tool rounds")
