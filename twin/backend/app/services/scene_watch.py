"""What the priority cameras see, beyond a head count – for the camera-integrated assistant.

1. People standing together: small groups (default 4–6 people within 1.5 m of each other) followed from one
   observation to the next. A group that stays in the same place (centroid within 3 m) keeps its start time, so
   "4–5 people together for more than 15 minutes" is a query on these tracks. With video analytics the groups come
   from the detected ground positions; on simulated cameras (SIM) they come from a seeded schedule.
2. Clothing / carried-item attributes of people in view (pedestrian attribute recognition: upper / lower garment and
   colour, head cover, bag). Simulated (SIM) on cameras without a model. These are descriptions only – the system never
   identifies who anyone is.
Everything here is refreshed every 30 s of twin time with the scene descriptions."""
import hashlib
import math

import numpy as np
from shapely.geometry import Point

from ..geo import to_ll, to_xy

GROUP_R = 1.5          # m – people closer than this are "together"
SAME_PLACE = 3.0       # m – a group whose centre moves less than this is the same group
KEEP_S = 120           # s – a group not seen again for this long is closed

COLOURS = ["black", "white", "blue", "red", "yellow", "green", "orange", "saffron", "grey", "brown", "pink", "maroon"]
UPPER = [("shirt", 3), ("t-shirt", 3), ("kurta", 3), ("saree", 3), ("jacket", 1), ("dhoti-kurta", 1), ("frock", 1), ("salwar kameez", 2)]
LOWER = {"shirt": ["jeans", "trousers", "dhoti"], "t-shirt": ["jeans", "trousers", "shorts"], "kurta": ["pyjama", "jeans", "dhoti"],
         "jacket": ["jeans", "trousers"], "saree": [], "dhoti-kurta": [], "frock": [], "salwar kameez": []}
LOWER_COL = {"jeans": ["blue", "black", "grey"], "trousers": ["black", "grey", "brown", "white"], "shorts": ["blue", "black", "grey"],
             "pyjama": ["white", "cream"], "dhoti": ["white", "saffron", "cream"]}
EXTRA = ["carrying a backpack", "carrying a cloth bag", "with a cap", "with a turban", "carrying a child", "holding a phone", "with an umbrella", "", "", ""]
AGE = ["child", "young adult", "adult", "adult", "adult", "elderly person"]
GARMENT_WORDS = {"shirt", "t-shirt", "tshirt", "kurta", "saree", "sari", "jacket", "dhoti", "frock", "dress", "salwar", "kameez", "jeans",
                 "trousers", "pants", "shorts", "pyjama", "cap", "turban", "backpack", "bag", "umbrella", "child", "phone", "top"}
SYN = {"sari": "saree", "tshirt": "t-shirt", "pants": "trousers", "dress": "frock", "top": "shirt", "kameez": "salwar kameez", "salwar": "salwar kameez"}


def _rng(*key):
    h = hashlib.blake2b("|".join(map(str, key)).encode(), digest_size=8).digest()
    return np.random.default_rng(int.from_bytes(h, "little"))


def _wpick(rng, items):
    w = np.array([x[1] for x in items], float)
    return items[int(rng.choice(len(items), p=w / w.sum()))][0]


# ----------------------------------------------------------------------------------- people attributes (PAR)
def persons(world, cid, n_people):
    """Attribute lists for up to 6 people in view on a camera; the set changes every 5 minutes (SIM)."""
    win = world.tsec // 300
    rng = _rng("par", cid, win)
    k = int(min(int(rng.integers(2, 7)), max(0, int(n_people))))
    out = []
    for i in range(k):
        up = _wpick(rng, UPPER)
        uc = str(rng.choice(COLOURS))
        lw = LOWER[up]
        low = str(rng.choice(lw)) if lw else None
        lc = str(rng.choice(LOWER_COL[low])) if low else None
        age = "child" if up == "frock" else str(rng.choice(AGE))
        ex = str(rng.choice(EXTRA))
        if age == "child" and ex in ("carrying a child", "with a turban", "holding a phone"):
            ex = ""
        gender = "woman" if up in ("saree", "salwar kameez") else ("man" if up in ("dhoti-kurta",) else None)
        who = "child" if age == "child" else gender or ("elderly person" if age == "elderly person" else "person")
        txt = f"{who} in a {uc} {up}" + (f" and {lc} {low}" if low else "") + (f", {ex}" if ex else "")
        out.append({"id": f"{cid}-{win}-{i}", "who": who, "upper": up, "upper_colour": uc, "lower": low, "lower_colour": lc,
                    "extra": ex, "text": txt})
    return out


def parse_attributes(q):
    """Colour–garment pairs from a description such as "black shirt blue jeans" → [("black", "shirt"), ("blue", "jeans")]."""
    ql = q.lower().replace("t shirt", "t-shirt")
    toks = [t.strip(".,;:!?") for t in ql.split()]
    want = []
    last_col = None
    for t in toks:
        t2 = SYN.get(t, t)
        if t2 in COLOURS or t2 in ("cream", "dark", "light", "navy"):
            last_col = "blue" if t2 == "navy" else t2
            continue
        if t2 in GARMENT_WORDS or t2 in SYN.values():
            want.append((last_col, t2))
            last_col = None
    return want


def match_person(p, want):
    """Share of the requested colour–garment pairs this person has (0–1)."""
    if not want:
        return 0.0
    hit = 0.0
    for col, g in want:
        slots = [(p["upper_colour"], p["upper"]), (p["lower_colour"], p["lower"])]
        if g in ("child",):
            hit += 1.0 if p["who"] == "child" else 0
            continue
        if g in ("backpack", "bag", "cap", "turban", "umbrella", "phone"):
            hit += 1.0 if g in (p["extra"] or "") else 0
            continue
        for c, gg in slots:
            if gg and (gg == g or (g == "salwar kameez" and gg == g)):
                hit += 1.0 if (col is None or c == col) else 0.4
                break
    return hit / len(want)


def search_people(world, q, minutes=60, k=8):
    """Scene-index entries (last N minutes) with people matching the described clothing."""
    want = parse_attributes(q)
    if not want:
        return want, []
    since = world.tsec - minutes * 60
    best = {}
    for s in reversed(world.scene_index):
        if s["tsec"] < since:
            break
        for p in s.get("persons") or []:
            sc = match_person(p, want)
            if sc < 0.99:
                continue
            key = p["id"]
            if key not in best:
                best[key] = {"camera_id": s["camera_id"], "zone_id": s.get("zone_id"), "time": s["time"], "tsec": s["tsec"], "person": p,
                             "score": round(sc, 2), "frame_url": s["frame_url"], "location": world.camera_ll(s["camera_id"]), "source": s.get("source")}
    hits = sorted(best.values(), key=lambda h: (-h["score"], -h["tsec"]))
    return want, hits[:k]


# ----------------------------------------------------------------------------------- groups that stay together
def _clusters(xy):
    """Single-link clusters of ground points within GROUP_R; returns lists of indices."""
    n = len(xy)
    if n == 0:
        return []
    parent = list(range(n))

    def f(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(n):
        d = np.hypot(xy[i + 1:, 0] - xy[i, 0], xy[i + 1:, 1] - xy[i, 1])
        for j in np.nonzero(d <= GROUP_R)[0]:
            parent[f(i)] = f(i + 1 + int(j))
    out = {}
    for i in range(n):
        out.setdefault(f(i), []).append(i)
    return list(out.values())


def _sim_groups(world, cid):
    """Seeded schedule of small stationary groups on a simulated camera: in each hour 0–2 groups of 3–8 people arrive and
    stay 5–50 min at a spot inside the camera's monitored area."""
    mon = world.cam_mon.get(cid)
    if mon is None or mon.is_empty:
        return []
    out = []
    hr = world.tsec // 3600
    for h in (hr - 1, hr):
        rng = _rng("grp", cid, h)
        for g in range(int(rng.choice(3, p=[0.6, 0.3, 0.1]))):
            t0 = h * 3600 + int(rng.integers(0, 3600))
            dur = int(rng.integers(5, 51)) * 60
            if not (t0 <= world.tsec <= t0 + dur):
                continue
            minx, miny, maxx, maxy = mon.bounds
            for _ in range(20):
                x, y = rng.uniform(minx, maxx), rng.uniform(miny, maxy)
                if mon.contains(Point(x, y)):
                    break
            out.append({"key": f"{cid}:{h}:{g}", "n": int(rng.integers(3, 9)), "x": float(x), "y": float(y), "since": t0})
    return out


def observe(world):
    """Update the group tracks from every priority camera (called with the scene descriptions)."""
    tr = world.__dict__.setdefault("group_tracks", {})
    now = world.tsec
    for cid, cam in world.d["cameras"].items():
        if not cam.get("priority") or cam.get("status") == "offline" or cam.get("planned"):
            continue
        st = world.cam_state.get(cid) or {}
        found = []
        pxy = st.get("pts_xy")
        if pxy is not None and len(pxy) and float(st.get("pt_w") or 1) <= 1.01 and st.get("last") is not None and now - st["last"] <= 90:
            for idx in _clusters(np.asarray(pxy)):
                if 3 <= len(idx) <= 10:
                    c = np.asarray(pxy)[idx].mean(axis=0)
                    found.append({"n": len(idx), "x": float(c[0]), "y": float(c[1]), "src": "video analytics"})
        else:
            n_view = int(st.get("count") or 0) or int((world.zone_state.get(cam.get("zone_id") or "", {}).get("smoothed") or 0) * (cam.get("monitored_area_m2") or 0))
            for g in _sim_groups(world, cid):
                if n_view >= 2 * g["n"]:                       # only where people are actually in view
                    found.append({**g, "src": "SIM"})
        for g in found:
            if "key" in g:                                     # simulated: the schedule knows its own start
                key = g["key"]
                t = tr.get(key) or {"id": key, "camera_id": cid, "first": g["since"]}
            else:
                key = next((k for k, t in tr.items() if t["camera_id"] == cid and now - t["last"] <= KEEP_S and
                            math.hypot(t["x"] - g["x"], t["y"] - g["y"]) <= SAME_PLACE), None)
                t = tr.get(key) if key else None
                if t is None:
                    key = f"{cid}:{now}:{len(tr)}"
                    t = {"id": key, "camera_id": cid, "first": now}
            t.update({"n": g["n"], "x": g["x"], "y": g["y"], "last": now, "zone_id": cam.get("zone_id"), "src": g["src"]})
            tr[key] = t
    for k in [k for k, t in tr.items() if now - t["last"] > max(KEEP_S, 900)]:
        tr.pop(k)


def groups(world, n_min=4, n_max=6, min_minutes=15):
    """Groups of n_min–n_max people seen together in one place for at least min_minutes, still there now."""
    now = world.tsec
    out = []
    for t in (getattr(world, "group_tracks", {}) or {}).values():
        if now - t["last"] > KEEP_S or not (n_min <= t["n"] <= n_max):
            continue
        dwell = (t["last"] - t["first"]) / 60
        if dwell + 1e-6 < min_minutes:
            continue
        lon, lat = to_ll(t["x"], t["y"])
        out.append({"camera_id": t["camera_id"], "zone_id": t["zone_id"], "zone": world.d["zones"].get(t["zone_id"] or "", {}).get("name"),
                    "people": t["n"], "minutes": round(dwell), "since": world.tsec_to_iso(t["first"])[11:16], "location": [round(lon, 6), round(lat, 6)],
                    "frame_url": f"/api/cameras/{t['camera_id']}/snapshot.svg?t={now}", "source": t["src"]})
    out.sort(key=lambda g: -g["minutes"])
    return out
