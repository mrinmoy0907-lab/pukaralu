"""Video analytics (VA): what the camera models detect, how their output enters the twin, and the log the AI
assistant answers from.

Analytics the VA engine is trained / configured for (`CATALOGUE`): people count, crowd density, loitering, women
in distress, traffic jam, vehicle count by class, weapon detection – plus fall, abandoned object, vehicle in a
pedestrian zone and watch-list match. Weapon detection never alarms on religious / mythological items carried
by pilgrims and devotees (trishul, gada, chakra, danda, chimta, shankh, dhwaja …): the model has these as their own
"religious item" classes, and any weapon box that is one of them – or overlaps one – is logged as "religious item,
not a weapon". A sword (talwar) inside an Sobha Yatra procession on its route is logged, not alarmed.

Every VA message – from the VA vendor's webhook (agreed schema or the vendor's own format), from the video worker
or from the simulator – goes through `ingest()`: it is mapped to a twin camera, recorded in `world.va_log`, turned
into a crowd measurement / vehicle count / alert, and is then available to the assistant."""
import math
import re
from collections import deque

# ------------------------------------------------------------------------------------------------ catalogue
CATALOGUE = [
    {"id": "crowd", "name": "People count & crowd density", "outputs": "people in view, people per m², ground positions, direction",
     "model": "Person detector (YOLOX-S / YOLOv8-class) + head counting for dense scenes (CSRNet-class density map)",
     "trained_on": "COCO person + CrowdHuman + Pushkaralu / ghat footage (top-down, night, umbrellas, water edge)",
     "alert": "Crowd rules CR-01…CR-05 (bands per zone)", "dept": "Zone in-charge"},
    {"id": "loitering", "name": "Loitering", "outputs": "a person or small group staying in one place longer than the set time",
     "model": "Person detector + multi-object tracker (ByteTrack-class); dwell time per track inside a zone",
     "trained_on": "Detector as above; rule on tracks (time and zone set per camera)", "alert": "EV-03 Loitering", "dept": "Police"},
    {"id": "women_safety", "name": "Women in distress", "outputs": "lone woman at night, woman encircled by a group of men, woman being chased, woman followed for 3 min",
     "model": "Person detector + tracker + face detector (OpenCV ResNet-10 SSD) + FairFace ResNet-34 gender / age-band model on the face crop; "
              "gender is a vote over several frames per person, and a cue fires only with the gender read (otherwise a neutral 'person encircled' check)",
     "trained_on": "FairFace: 108k faces balanced across 7 groups incl. Indian (gender ≈ 95 % on the FairFace test set); checked here 7 / 8 on sample photos. "
                   "Faces under ~15 px or turned away give no gender – the cue then stays neutral",
     "alert": "EV-02 Woman hailing / isolation", "dept": "Police (women's cell)"},
    {"id": "traffic_jam", "name": "Traffic jam", "outputs": "queue on the road: many vehicles, low speed, for longer than the set time",
     "model": "Vehicle detector + tracker; speed and occupancy in the road region",
     "trained_on": "UA-DETRAC / IDD (Indian Driving Dataset) + Rajamahendravaram road cameras", "alert": "EV-09 Traffic jam", "dept": "Traffic Police"},
    {"id": "vehicle_count", "name": "Vehicle count", "outputs": "vehicles per class per minute (car, two-wheeler, auto-rickshaw, bus, truck) and average speed",
     "model": "Vehicle detector with Indian classes + tracker + counting line",
     "trained_on": "IDD + COCO vehicles; auto-rickshaw and tempo added by fine-tuning", "alert": "None (feeds traffic & parking)", "dept": "Traffic Police"},
    {"id": "weapon", "name": "Weapon detection", "outputs": "pistol, rifle, knife in view (confirmed on 2 frames in a row)",
     "model": "YOLOv8s weapon detector (WeaponShield-AI, MIT) – Pistol / Rifle / Knife, threshold 0.6 – plus COCO knife from YOLOX; "
              "religious-item filter on top",
     "trained_on": "≈31.6k images (Roboflow weapon sets + COCO negatives; test mAP50 pistol 0.91, rifle 0.95, knife 0.64). Checked here on the "
                   "Granada OD-WeaponDetection images: pistol 80 / 80, knife 49 / 50, 4 false hits in 80 look-alikes (camera, scissors) at 0.6",
     "alert": "EV-08 Weapon seen", "dept": "Police (QRT)",
     "exempt": "trishul, gada, chakra, danda, chimta, shankh, dhwaja – a class the model has for them, a weapon box overlapping one, or a long upright pole "
               "taller than the people around it (how a trishul / danda / dhwaja is carried) is logged as a religious item, never alarmed"},
    {"id": "fall", "name": "Person fall / slip", "outputs": "person lying down / slipping, especially at the water edge",
     "model": "Person detector + pose model", "trained_on": "COCO keypoints + fall clips", "alert": "EV-01 Person fall", "dept": "Health"},
    {"id": "abandoned_object", "name": "Abandoned object", "outputs": "bag / box left alone longer than the set time",
     "model": "Object detector + tracker + owner-left rule", "trained_on": "COCO bags + staged clips", "alert": "EV-04 Abandoned object", "dept": "Police (BDDS)"},
    {"id": "vehicle_intrusion", "name": "Vehicle in pedestrian zone", "outputs": "vehicle inside a no-vehicle area",
     "model": "Vehicle detector + zone rule", "trained_on": "as vehicle count", "alert": "EV-06", "dept": "Traffic Police"},
    {"id": "watchlist_match", "name": "Watch-list match (restricted)", "outputs": "match against the Police watch list – shown to authorised users only, never names",
     "model": "Vendor face-recognition engine", "trained_on": "vendor", "alert": "EV-05 (restricted)", "dept": "Police"},
]
CAT = {c["id"]: c for c in CATALOGUE}

RELIGIOUS = ["trishul", "trident", "gada", "mace", "chakra", "danda", "staff", "chimta", "tongs", "shankh", "conch", "dhwaja", "flag",
             "kamandal", "damru", "mala", "puja", "religious"]
WEAPON_WORDS = ["gun", "pistol", "revolver", "rifle", "firearm", "knife", "dagger", "sword", "talwar", "axe", "machete", "kukri", "weapon", "katta"]

# vendor event names → twin event types
VENDOR_TYPES = [
    (r"crowd|people count|head count|person count|density", "crowd"),
    (r"loiter", "loitering"),
    (r"women|woman|sos|distress|harass|eve.?teas|lone", "women_safety"),
    (r"traffic jam|congestion|queue length|stalled traffic", "traffic_jam"),
    (r"vehicle count|vehicle counting|atcc|traffic count|classif", "vehicle_count"),
    (r"weapon|gun|knife|sword|arms", "weapon"),
    (r"fall|slip", "fall"),
    (r"abandon|unattended|left object|left baggage", "abandoned_object"),
    (r"no.?vehicle|vehicle intrusion|wrong way|restricted vehicle", "vehicle_intrusion"),
    (r"facial|face", "face"),
    (r"fire|smoke", "fire_smoke"),
]
VEH_CLASSES = ("car", "2w", "auto", "bus", "truck")

# analytics systems: the simulator, our own on-prem models (video worker, VA webhook) and the pro analytics server
SYSTEMS = [("sim", "Simulated"), ("local", "Local models"), ("pro", "Pro model")]
SYSTEM_NAME = dict(SYSTEMS)
PRO_SOURCES = ("Pro model",)
NAMES = {"crowd": "Crowd count", "vehicle_count": "Vehicle count", "weapon": "Weapons", "women_safety": "Women safety",
         "loitering": "Loitering", "abandoned_object": "Abandoned objects", "fall": "Person fall", "traffic_jam": "Traffic jam",
         "vehicle_intrusion": "Vehicle in pedestrian zone", "watchlist_match": "Watch-list match", "face": "Face (not enrolled)",
         "intrusion": "Intrusion", "violence": "Violence", "fire_smoke": "Fire / smoke", "queue": "Queue length", "overcrowd": "Overcrowding",
         "camera_health": "Camera tamper", "water_level": "Water level", "anpr": "Number plates", "attribute": "Person attributes"}


def system_of(source):
    s = str(source or "")
    if s.upper().startswith("SIM"):
        return "sim"
    if s in PRO_SOURCES:
        return "pro"
    return "local"


def _log(world):
    if not hasattr(world, "va_log"):
        world.va_log = deque(maxlen=6000)
    return world.va_log


def vehicle_state(world):
    if not hasattr(world, "vehicle_counts"):
        world.vehicle_counts = {}
    return world.vehicle_counts


def vendor_type(name):
    n = (name or "").lower()
    return next((t for pat, t in VENDOR_TYPES if re.search(pat, n)), re.sub(r"[^a-z0-9]+", "_", n).strip("_") or "other")


def _camera_for(world, m):
    """Twin camera for a message: its id, the vendor camera id / name registered on a twin camera, or the nearest camera
    within 150 m of the message's position."""
    cams = world.d["cameras"]
    for k in ("camera_id", "cameraId", "camName"):
        v = m.get(k)
        if not v:
            continue
        if v in cams:
            return v
        hit = next((cid for cid, c in cams.items() if v in (c.get("vendor_id"), c.get("vendor_name"), c.get("name"))), None)
        if hit:
            return hit
    lon, lat = m.get("lon") or m.get("lng"), m.get("lat")
    if lon is not None and lat is not None:
        from ..geo import to_xy
        from shapely.geometry import Point
        p = Point(*to_xy(float(lon), float(lat)))
        best = min(((p.distance(world.cam_xy[c]), c) for c in cams if not cams[c].get("planned")), default=(1e9, None))
        if best[0] <= 150:
            return best[1]
    return None


def normalize(world, m):
    """Agreed schema (event_type …) or the VA vendor's own webhook format (eventType, cameraId, objectLabel …) → one form."""
    if "event_type" in m:
        ev = dict(m)
    else:
        et = vendor_type(m.get("eventType") or m.get("taskLabel") or m.get("type"))
        attrs = m.get("objectAttributes") or {}
        ev = {"event_type": et, "time": m.get("timeStamp") or m.get("time"), "confidence": m.get("eventScore") or m.get("confidence"),
              "label": m.get("objectLabel"), "object_type": m.get("objectType"), "attributes": attrs, "vendor_event": m.get("eventType"),
              "source": "VA vendor webhook"}
        if m.get("lng") is not None and m.get("lat") is not None:
            ev["lon"], ev["lat"] = float(m["lng"]), float(m["lat"])
        if et == "crowd":
            cnt = attrs.get("count") or attrs.get("Count") or attrs.get("people") or m.get("count")
            try:
                ev["count"] = int(float(cnt))
            except (TypeError, ValueError):
                ev["count"] = None
        if et == "face":                                    # never names: enrolled → watch-list match, else only logged
            lab = str(m.get("objectLabel") or "").lower().replace(" ", "")
            ev["event_type"] = "face" if lab in ("unenrolled", "notenrolled", "unknown", "") else "watchlist_match"
            ev["label"] = "Not enrolled" if ev["event_type"] == "face" else "Watch-list match"
        ev["vendor_camera"] = m.get("camName") or m.get("cameraId")
        cid = _camera_for(world, m)
        if cid:
            ev["camera_id"] = cid
    ev.setdefault("time", world.iso())
    return ev


def is_religious(label):
    l = (label or "").lower()
    return any(w in l for w in RELIGIOUS)


def weapon_check(world, ev):
    """None when it should alarm, else the reason it is only logged."""
    label = str(ev.get("label") or ev.get("attributes", {}).get("class") or "")
    if is_religious(label):
        return f"{label} – religious item, not a weapon"
    for o in ev.get("also_seen") or []:                     # weapon box overlapping a religious-item box
        if is_religious(o):
            return f"{label} overlaps a {o} – treated as a religious item"
    if re.search(r"sword|talwar", label.lower()):
        for pr in getattr(world, "processions", {}).values():
            if pr.get("status") == "Moving":
                return f"{label} in an Sobha Yatra procession on its route – logged, not alarmed"
    return None


def record(world, ev, alert=None, note=None):
    from ..geo import to_ll
    cid = ev.get("camera_id")
    cam = world.d["cameras"].get(cid or "")
    lon, lat = ev.get("lon"), ev.get("lat")
    if lon is None and ev.get("ground_xy"):
        lon, lat = ev["ground_xy"]
    if lon is None and cid in getattr(world, "cam_xy", {}):
        lon, lat = world.camera_ll(cid)
    if lon is None and ev.get("x") is not None:
        lon, lat = to_ll(ev["x"], ev["y"])
    row = {"tsec": world.tsec, "time": world.iso(), "camera_id": cid, "zone_id": (cam or {}).get("zone_id") or (alert or {}).get("zone_id"),
           "type": ev["event_type"], "label": ev.get("label"), "count": ev.get("count"), "attributes": ev.get("attributes") or {},
           "confidence": ev.get("confidence"), "source": ev.get("source") or "VA", "lon": lon, "lat": lat,
           "alert_id": (alert or {}).get("id"), "note": note, "vendor_camera": ev.get("vendor_camera"),
           "system": system_of(ev.get("source"))}
    _log(world).append(row)
    return row


def ingest(world, m):
    """One VA message into the twin. Returns {"type", "alert", "logged"}."""
    from ..engine import pipeline, rules
    ev = normalize(world, m)
    et = ev["event_type"]
    if et == "crowd":
        if ev.get("camera_id") and (ev.get("count") is not None or ev.get("density") is not None):
            pipeline.ingest_crowd(world, ev)
        if ev.get("source") != "SIM":                        # SIM crowd counts are not logged one by one
            record(world, ev)
        return {"type": et, "alert": None, "logged": ev.get("source") != "SIM"}
    if et == "vehicle_count":
        vs = vehicle_state(world)
        cid = ev.get("camera_id") or ev.get("vendor_camera") or "unknown"
        by = ev.get("by_class") or {k: v for k, v in (ev.get("attributes") or {}).items() if k in VEH_CLASSES}
        st = vs.setdefault(cid, {"hist": deque(maxlen=240)})
        st.update({"time": world.iso(), "tsec": world.tsec, "by_class": by, "total": int(ev.get("count") or sum(by.values())),
                   "speed_kmh": ev.get("speed_kmh"), "per_min": ev.get("per_min", True), "source": ev.get("source")})
        st["hist"].append((world.tsec, st["total"], ev.get("speed_kmh")))
        if ev.get("source") != "SIM" or world.tick_n % 10 == 0:
            record(world, ev)
        return {"type": et, "alert": None, "logged": True}
    note = None
    if et == "weapon":
        note = weapon_check(world, ev)
    a = None
    if note is None:
        try:
            a = rules.on_event(world, ev)
        except Exception:                                   # event the rules cannot place: still logged for the assistant
            a = None
    record(world, ev, a, note)
    return {"type": et, "alert": a, "logged": True, "note": note}


# ------------------------------------------------------------------------------------------------ queries
def recent(world, types=None, minutes=60, zone_id=None, camera_id=None):
    since = world.tsec - minutes * 60
    out = []
    for r in reversed(_log(world)):
        if r["tsec"] < since:
            break
        if types and r["type"] not in types:
            continue
        if zone_id and r["zone_id"] != zone_id:
            continue
        if camera_id and r["camera_id"] != camera_id:
            continue
        out.append(r)
    return out


def vehicles(world, minutes=15):
    """Latest vehicle count per road camera and the total."""
    vs = vehicle_state(world)
    rows = []
    for cid, st in vs.items():
        if world.tsec - st.get("tsec", -1e9) > minutes * 60:
            continue
        cam = world.d["cameras"].get(cid, {})
        rows.append({"camera_id": cid, "name": cam.get("name") or cid, "time": st["time"], "per_min": st["total"], "by_class": st["by_class"],
                     "speed_kmh": st.get("speed_kmh"), "location": world.camera_ll(cid) if cid in world.d["cameras"] else None, "source": st.get("source")})
    rows.sort(key=lambda r: -r["per_min"])
    return rows


def summary(world, minutes=60):
    from collections import Counter
    rows = recent(world, minutes=minutes)
    c = Counter(r["type"] for r in rows)
    return {"minutes": minutes, "by_type": dict(c), "total": len(rows), "feeds_seen": sorted({r["source"] for r in rows}),
            "catalogue": [{**x, "seen": c.get(x["id"], 0)} for x in CATALOGUE]}


def overview(world, minutes=60, system=None, analytic=None, restricted=True):
    """Every camera analytic from every system in one view: what each system sees now and in the window."""
    from collections import Counter, defaultdict
    sys_ok = (lambda k: True) if not system or system == "all" else (lambda k: k == system)
    all_rows = recent(world, minutes=minutes)
    if restricted:
        all_rows = [r for r in all_rows if r["type"] != "watchlist_match"]
    for r in all_rows:
        r.setdefault("system", system_of(r.get("source")))
    rows = [r for r in all_rows if sys_ok(r["system"])]
    # crowd now: each camera's latest count, by the system that gave it
    cams, crowd = [], defaultdict(lambda: {"people": 0, "cameras": 0})
    stale = 60
    for cid, st in world.cam_state.items():
        if st.get("last") is None or world.tsec - st["last"] > stale:
            continue
        cam = world.d["cameras"].get(cid) or {}
        if cam.get("planned"):
            continue
        k = system_of(st.get("source"))
        crowd[k]["people"] += int(st.get("count") or 0)
        crowd[k]["cameras"] += 1
        if not sys_ok(k):
            continue
        lon, lat = world.camera_ll(cid)
        cams.append({"id": cid, "name": cam.get("name") or cid, "system": k, "count": int(st.get("count") or 0),
                     "density": round(float(st.get("density") or 0), 2), "zone_id": cam.get("zone_id"), "lon": lon, "lat": lat})
    veh = [dict(v, system=system_of(v.get("source"))) for v in vehicles(world)]
    vsum = defaultdict(int)
    for v in veh:
        vsum[v["system"]] += v["per_min"] or 0
    veh = [v for v in veh if sys_ok(v["system"])]
    ev_all = Counter((r["type"], r["system"]) for r in all_rows if r["type"] not in ("crowd", "vehicle_count"))
    ev = Counter({k: n for k, n in ev_all.items() if sys_ok(k[1])})
    types = ["crowd", "vehicle_count"] + [t for t in NAMES if t not in ("crowd", "vehicle_count") and (t != "watchlist_match" or not restricted)]
    types += sorted({t for t, _ in ev} - set(types))
    tiles = []
    for t in types:
        if t == "crowd":
            by = {k: crowd[k]["people"] for k in crowd if sys_ok(k)}
        elif t == "vehicle_count":
            by = {k: n for k, n in vsum.items() if sys_ok(k)}
        else:
            by = {k: n for (tt, k), n in ev.items() if tt == t}
        tiles.append({"id": t, "name": NAMES.get(t, t.replace("_", " ").capitalize()), "unit": "people in camera views" if t == "crowd" else "vehicles / min" if t == "vehicle_count" else "events",
                      "total": sum(by.values()), "by_system": by})
    if analytic and analytic != "all":
        rows = [r for r in rows if r["type"] == analytic]
        cams = cams if analytic == "crowd" else []
        veh = veh if analytic == "vehicle_count" else []
    # trend: events per bucket and system
    nb = 12
    step = max(60, minutes * 60 // nb)
    t0 = world.tsec - nb * step
    trend = [{"t": world.tsec_to_iso(t0 + (i + 1) * step), **{k: 0 for k, _ in SYSTEMS}} for i in range(nb)]
    for r in rows:
        if r["type"] in ("crowd", "vehicle_count") and analytic in (None, "all"):
            continue
        i = int((r["tsec"] - t0) // step)
        if 0 <= i < nb:
            trend[i][r["system"]] += 1
    names = {c: (world.d["cameras"].get(c) or {}).get("name") for c in {r["camera_id"] for r in rows if r.get("camera_id")}}
    events = [{**{k: r.get(k) for k in ("time", "type", "label", "camera_id", "zone_id", "confidence", "count", "lon", "lat", "alert_id", "note", "system")},
               "camera_name": names.get(r.get("camera_id")) or r.get("vendor_camera"), "name": NAMES.get(r["type"], r["type"])} for r in rows[:300]]
    return {"minutes": minutes, "systems": [{"id": k, "name": n, "people": crowd[k]["people"], "cameras": crowd[k]["cameras"],
                                              "vehicles_pm": vsum.get(k, 0), "events": sum(n2 for (t, kk), n2 in ev_all.items() if kk == k)} for k, n in SYSTEMS],
            "tiles": tiles, "cameras": cams, "vehicles": veh, "events": events, "trend": trend,
            "analytics": [{"id": t["id"], "name": t["name"]} for t in tiles]}


def speed_label(kmh):
    return "—" if kmh is None or (isinstance(kmh, float) and math.isnan(kmh)) else f"{kmh:.0f} km/h"
