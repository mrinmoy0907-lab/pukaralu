"""User hierarchy and area allotment.

One administrator manages several supervisors; each supervisor manages several planners and operators; every planner /
operator is allotted an area (a set of zones, optionally a hand-drawn outline). A supervisor's area is the union of
what they may allot to their team. Data & map control says, per level, which data layers a user sees and what they may edit.
"""
from shapely.geometry import shape
from shapely.ops import unary_union

LEVELS = ["admin", "supervisor", "planner", "operator"]
LEVEL_NAMES = {"admin": "Administrator", "supervisor": "Supervisor", "planner": "Planner", "operator": "Operator"}
PARENT_LEVEL = {"supervisor": "admin", "planner": "supervisor", "operator": "supervisor"}
DEFAULT_ROLE = {"admin": "R8", "supervisor": "R3", "planner": "R7", "operator": "R2"}
ROLE_LEVEL = {"R8": "admin", "R1": "supervisor", "R3": "supervisor", "R7": "planner"}

# what each level may do with each kind of map / data content; "edit" > "view" > "none"
CONTROLS = [
    {"key": "zones", "label": "Zones & walkable areas", "kind": "Twin layer", "what": "Draw, change and delete zones (inside the allotted area)"},
    {"key": "planning", "label": "Planning outputs", "kind": "Twin layer", "what": "Publish suitable sites, confirm capacity, place cameras and PA speakers"},
    {"key": "data_scan", "label": "Data folders – re-read", "kind": "Data", "what": "Re-read the data folders on the server"},
    {"key": "export", "label": "Reports & export", "kind": "Data", "what": "Export maps, tables and layers as a report"},
]
RANK = {"none": 0, "view": 1, "edit": 2}
DEFAULT_ACCESS = {"zones": {"admin": "edit", "supervisor": "edit", "planner": "edit", "operator": "view"},
                  "planning": {"admin": "edit", "supervisor": "edit", "planner": "edit", "operator": "view"},
                  "data_scan": {"admin": "edit", "supervisor": "edit", "planner": "view", "operator": "view"},
                  "export": {"admin": "edit", "supervisor": "edit", "planner": "edit", "operator": "edit"}}
FOLDER_DEFAULT = {"admin": "view", "supervisor": "view", "planner": "view", "operator": "view"}

# sample team (added once if missing): id, name, level, reports_to, role, dept, zones (None = by AOI)
SAMPLE = [
    ("sup_kovvur", "Supervisor – Kovvur", "supervisor", "admin", "R3", "Police", "AOI-2"),
    ("planner_kovvur", "Planner – Kovvur", "planner", "sup_kovvur", "R7", "Mela Admin", ["Z-KV", "Z-GQ", "H-K1"]),
    ("op_kovvur", "Operator – Gopadhala Ghat & Temple", "operator", "sup_kovvur", "R2", "Police", ["Z-GD", "Z-GK"]),
    ("planner_tapovan", "Planner – Innespeta & Gowthami riverfront", "planner", "zonein", "R7", "Mela Admin", ["Z-MR", "Z-GS", "HA-S1"]),
    ("op_ghats", "Operator – Pushkar Ghat ghats", "operator", "zonein", "R2", "Police", ["Z-PG", "Z-MK", "Z-VG", "Z-PD", "Z-PE"]),
]
# where the seeded users sit (level, reports_to, zones)
PLACE = {
    "admin": ("admin", None, "ALL"),
    "commissioner": ("supervisor", "admin", "ALL"),
    "zonein": ("supervisor", "admin", "AOI-1"),
    "planner": ("planner", "zonein", "AOI-1"),
    "operator": ("operator", "zonein", "AOI-1"),
    "helpdesk": ("operator", "zonein", ["Z-PE", "Z-PG", "Z-KO"]),
    "field": ("operator", "zonein", ["Z-PG", "Z-MK", "Z-PE"]),
    "health": ("operator", "commissioner", "ALL"),
    "traffic": ("operator", "commissioner", "ALL"),
    "municipal": ("operator", "commissioner", "ALL"),
}


def _zones_for(w, spec):
    if spec == "ALL":
        return sorted(w.d["zones"])
    if isinstance(spec, str):
        return sorted(z for z, v in w.d["zones"].items() if v.get("aoi") == spec)
    return [z for z in spec if z in w.d["zones"]]


def ensure(w):
    """Give every user a level, a manager and an area (once); add the sample team if missing."""
    changed = []
    for uid, name, lvl, boss, role, dept, spec in SAMPLE:
        if uid not in w.d["users"] and boss in w.d["users"]:
            w.d["users"][uid] = {"id": uid, "name": name, "role": role, "dept": dept, "password": "pushkaralu123", "two_factor": False,
                                 "level": lvl, "reports_to": boss, "area": {"zones": _zones_for(w, spec), "polygon": None}, "active": True}
            changed.append(uid)
    for uid, u in w.d["users"].items():
        if u.get("level") in LEVELS:
            continue
        lvl, boss, spec = PLACE.get(uid) or (ROLE_LEVEL.get(u["role"], "operator"), None, "AOI-1")
        if boss is None and lvl != "admin":
            boss = "admin" if lvl == "supervisor" else next((x for x, v in w.d["users"].items() if v.get("level") == "supervisor"), "admin")
        u.update(level=lvl, reports_to=boss, area={"zones": _zones_for(w, spec), "polygon": None}, active=u.get("active", True))
        changed.append(uid)
    for uid in changed:
        w.save("users", w.d["users"][uid])
    return changed


def pub(w, u):
    a = u.get("area") or {}
    return {"id": u["id"], "name": u["name"], "role": u["role"], "dept": u.get("dept"), "level": u.get("level"),
            "level_name": LEVEL_NAMES.get(u.get("level")), "reports_to": u.get("reports_to"), "active": u.get("active", True),
            "two_factor": u.get("two_factor", False), "area": {"zones": a.get("zones") or [], "polygon": a.get("polygon")},
            "area_label": area_label(w, u)}


def area_label(w, u):
    zs = (u.get("area") or {}).get("zones") or []
    if u.get("level") == "admin" or len(zs) >= len(w.d["zones"]):
        return "Whole mela area"
    aois = {w.d["zones"][z].get("aoi") for z in zs if z in w.d["zones"]}
    for aoi, nm in (("AOI-1", "Pushkar Ghat / Godavari ghats"), ("AOI-2", "Kovvur – Gopadhala Ghat")):
        if aois == {aoi} and set(zs) >= {z for z, v in w.d["zones"].items() if v.get("aoi") == aoi}:
            return nm
    names = [w.d["zones"][z]["name"] for z in zs if z in w.d["zones"]]
    extra = " + drawn outline" if (u.get("area") or {}).get("polygon") else ""
    if not names:
        return ("Drawn outline" if extra else "Not allotted")
    return (", ".join(names[:3]) + (f" +{len(names) - 3} more" if len(names) > 3 else "")) + extra


def area_geom(w, u):
    """Allotted area as one lon/lat shapely geometry (None = no limit)."""
    if u.get("level") == "admin":
        return None
    a = u.get("area") or {}
    parts = [shape(w.d["zones"][z]["geometry"]) for z in a.get("zones") or [] if z in w.d["zones"]]
    if a.get("polygon"):
        try:
            parts.append(shape(a["polygon"].get("geometry", a["polygon"])))
        except Exception:
            pass
    if not parts:
        return None
    return unary_union([p.buffer(0) for p in parts])


def area_feature(w, u):
    g = area_geom(w, u)
    if g is None:
        return None
    from shapely.geometry import mapping
    return {"type": "Feature", "geometry": mapping(g.simplify(0.00002)), "properties": {"user": u["id"], "name": u["name"], "label": area_label(w, u)}}


def team(w, uid):
    """Everyone under a user (any depth)."""
    out, todo = [], [uid]
    while todo:
        cur = todo.pop()
        kids = [x for x, v in w.d["users"].items() if v.get("reports_to") == cur and x != cur]
        out += kids
        todo += kids
    return out


def can_manage(w, actor, target_id):
    lvl = level_of(w, actor)
    if lvl == "admin":
        return True
    return lvl == "supervisor" and target_id in team(w, actor["id"])


def level_of(w, user):
    u = w.d["users"].get(user["id"]) or {}
    if user.get("role") == "R8" and u.get("level") is None:
        return "admin"
    return u.get("level") or ROLE_LEVEL.get(user.get("role"), "operator")


def tree(w):
    users = {k: pub(w, v) for k, v in w.d["users"].items()}
    for u in users.values():
        u["team"] = []
    roots = []
    for u in sorted(users.values(), key=lambda x: (LEVELS.index(x["level"]) if x["level"] in LEVELS else 9, x["name"])):
        p = users.get(u["reports_to"]) if u["reports_to"] != u["id"] else None
        (p["team"] if p else roots).append(u)
    counts = {lvl: sum(1 for u in users.values() if u["level"] == lvl) for lvl in LEVELS}
    return {"roots": roots, "counts": counts, "levels": LEVEL_NAMES}


def validate(w, actor, body, old):
    """Returns the cleaned user dict or raises ValueError with a plain message."""
    uid = (body.get("id") or "").strip()
    if not uid or not uid.replace("_", "").replace("-", "").replace(".", "").isalnum():
        raise ValueError("Username: letters, digits, dot, dash or underscore only")
    lvl = body.get("level") or (old or {}).get("level") or "operator"
    if lvl not in LEVELS:
        raise ValueError("Unknown level")
    alvl = level_of(w, actor)
    if alvl != "admin" and lvl in ("admin", "supervisor"):
        raise ValueError("Only the administrator can create administrators and supervisors")
    boss = body.get("reports_to", (old or {}).get("reports_to"))
    if lvl == "admin":
        boss = None
    else:
        if alvl == "supervisor":
            boss = boss or actor["id"]
            if boss != actor["id"] and boss not in team(w, actor["id"]):
                raise ValueError("You can only add people to your own team")
        b = w.d["users"].get(boss or "")
        if not b:
            raise ValueError(f"{LEVEL_NAMES[lvl]} must report to a {LEVEL_NAMES[PARENT_LEVEL[lvl]].lower()}")
        if b.get("level") != PARENT_LEVEL[lvl] and not (lvl == "supervisor" and b.get("level") == "admin"):
            raise ValueError(f"A {LEVEL_NAMES[lvl].lower()} reports to a {LEVEL_NAMES[PARENT_LEVEL[lvl]].lower()}, not to a {LEVEL_NAMES.get(b.get('level'), '?').lower()}")
        if boss == uid or (old and boss in team(w, uid)):
            raise ValueError("A user cannot report to themselves or to someone in their own team")
    area = body.get("area", (old or {}).get("area")) or {"zones": [], "polygon": None}
    area = {"zones": [z for z in area.get("zones") or [] if z in w.d["zones"]], "polygon": area.get("polygon")}
    if lvl != "admin" and boss:
        check_within(w, w.d["users"][boss], area)
    role = body.get("role") or (old or {}).get("role") or DEFAULT_ROLE[lvl]
    return {**(old or {}), "id": uid, "name": body.get("name") or (old or {}).get("name") or uid, "role": role,
            "dept": body.get("dept", (old or {}).get("dept")), "level": lvl, "reports_to": boss, "area": area,
            "active": bool(body.get("active", (old or {}).get("active", True))),
            "two_factor": bool(body.get("two_factor", (old or {}).get("two_factor", lvl == "admin"))),
            "password": body.get("password") or (old or {}).get("password") or "pushkaralu123"}


def check_within(w, boss, area):
    """A team member's area must lie inside the manager's area."""
    if boss.get("level") == "admin":
        return
    bz = set((boss.get("area") or {}).get("zones") or [])
    outside = [z for z in area.get("zones") or [] if z not in bz]
    bg = area_geom(w, boss)
    if outside and bg is not None:
        outside = [z for z in outside if not bg.buffer(0.0003).contains(shape(w.d["zones"][z]["geometry"]))]
    if outside:
        raise ValueError(f"Outside {boss['name']}'s area: " + ", ".join(w.d["zones"][z]["name"] for z in outside[:4]))
    if area.get("polygon") and bg is not None:
        p = shape(area["polygon"].get("geometry", area["polygon"]))
        if not bg.buffer(0.0003).contains(p):
            raise ValueError(f"The drawn outline goes outside {boss['name']}'s area")


# ------------------------------------------------------------------ data & map control
def access(w):
    acc = {k: dict(v) for k, v in DEFAULT_ACCESS.items()}
    for k, v in (w.settings.get("layer_access") or {}).items():
        acc.setdefault(k, {}).update(v)
    return acc


def allowed(w, user, key, need="view"):
    lvl = level_of(w, user)
    if lvl == "admin":
        return True
    acc = access(w)
    v = acc.get(key, FOLDER_DEFAULT if key.startswith("folder:") else {}).get(lvl, "view" if key.startswith("folder:") else "none")
    return RANK.get(v, 0) >= RANK[need]


def in_area(w, user, lonlat=None, zone_id=None, near=False):
    """True when the point / zone lies inside the user's allotted area (or the user has no limit)."""
    u = w.d["users"].get(user["id"])
    if not u or level_of(w, user) == "admin":
        return True
    zs = (u.get("area") or {}).get("zones") or []
    if zone_id is not None and zone_id in zs:
        return True
    g = area_geom(w, u)
    if g is None:
        return True
    from shapely.geometry import Point
    if zone_id is not None and zone_id in w.d["zones"]:
        zg = shape(w.d["zones"][zone_id]["geometry"])      # a zone belongs to the area when most of it lies inside
        return zg.intersection(g.buffer(0.00005)).area >= 0.5 * zg.area if zg.area > 0 else g.buffer(0.0003).contains(zg.representative_point())
    if lonlat is not None:
        if near:      # something new drawn in open ground around the area (within ≈ 1.2 km)
            return g.convex_hull.buffer(0.012).contains(Point(*lonlat))
        return g.buffer(0.0005).contains(Point(*lonlat))
    return True
