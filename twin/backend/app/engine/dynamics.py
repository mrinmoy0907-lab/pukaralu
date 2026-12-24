"""Zone-level crowd dynamics shared by the live simulator, the short-horizon what-if (P-04 / UC-06)
and the generator of training runs for the forecast model (P-07)."""
import math

PROFILES = {
    # (peak hour, width, amplitude) gaussian bumps + base
    # Snanam peaks around 06:00 (bathing from Brahma muhurta ~04:00 to ~09:00, morning aarti), a smaller late-morning wave,
    # and the evening Godavari aarti at the ghats around 18:30–19:00
    "shahi_snan": (0.25, [(6.0, 1.7, 0.95), (10.5, 2.0, 0.35), (18.7, 1.1, 0.42)]),
    "parvani": (0.20, [(6.3, 2.0, 0.70), (18.7, 1.1, 0.35)]),
    "normal": (0.15, [(7.0, 2.5, 0.45), (18.6, 1.3, 0.30)]),
}
_PEAK = {}


def day_profile(hour, profile="shahi_snan"):
    base, bumps = PROFILES.get(profile, PROFILES["shahi_snan"])
    v = base + sum(a * math.exp(-((hour - h) / w) ** 2) for h, w, a in bumps)
    if profile not in _PEAK:
        _PEAK[profile] = max(base + sum(a * math.exp(-((x / 10 - h) / w) ** 2) for h, w, a in bumps) for x in range(0, 240))
    return v / _PEAK[profile]


# zone relationships used by interventions
UPSTREAM = {"Z-PG": "Z-PE", "Z-MK": "Z-PE", "Z-PD": "Z-KO", "Z-GK": "Z-KV", "Z-GD": "Z-KV"}
HOLDING_FOR = {"H-1": ["Z-PG", "Z-PE", "Z-MK", "Z-PD"], "H-2": ["Z-VG", "Z-KB"], "H-K1": ["Z-GK", "Z-GQ"]}
SURGE_GROUP = {"Z-PG": ["Z-PG", "Z-PE"], "Z-VG": ["Z-VG"], "Z-GK": ["Z-GK", "Z-KV"]}


# UC-10 calendar: a ritual / procession draws extra pilgrims to its ghat zones around the start time
EVENT_ZONES = {"AOI-1": ["Z-PG", "Z-PE", "Z-MK", "Z-PD"], "AOI-2": ["Z-GD", "Z-KV", "Z-GK"]}
EVENT_AMP = {"High": 0.6, "Medium": 0.3, "Low": 0.15}


def event_mult(events, zid, tsec):
    """Multiplier from scheduled events: a bell curve around each event's start (± width) for its zones."""
    m = 1.0
    for ev in events or ():
        if zid in ev["zones"]:
            m += ev["amp"] * math.exp(-((tsec - ev["t"]) / (ev.get("width_min", 50) * 60)) ** 2)
    return m


def calendar_events(world):
    """Scheduled events of the ritual calendar in the form the dynamics use (sim seconds)."""
    from datetime import datetime
    from ..config import SIM_START
    out = []
    for e in world.d.get("calendar", {}).values():
        if e.get("status") == "Cancelled":
            continue
        t = int((datetime.fromisoformat(e["start"]) - SIM_START).total_seconds())
        out.append({"id": e["id"], "t": t, "zones": e.get("zones") or EVENT_ZONES.get(e.get("aoi"), []),
                    "amp": EVENT_AMP.get(e.get("impact"), 0.3), "width_min": e.get("crowd_width_min", 50), "name": e.get("name")})
    return out


def surge_mult(surge, tsec):
    if not surge:
        return 1.0
    el = (tsec - surge["start"]) / 60.0
    if el < 0:
        return 1.0
    return 1.0 + (surge["intensity"] - 1.0) * min(1.0, el / surge.get("ramp_min", 16))


def targets(zones, hour, tsec, profile, mode_mult, scn, gate_zone):
    """Target density per zone (p/m2) given scenario & interventions.
    zones: {zid: {"base_peak", "type", "area"}}; gate_zone: {gate_id: zone_id}."""
    prof = day_profile(hour, profile) * mode_mult
    tgt = {}
    extra = {}
    for zid, z in zones.items():
        if z["type"] == "holding":
            continue
        m = surge_mult(scn["surges"].get(zid), tsec) * event_mult(scn.get("events"), zid, tsec)
        if zid in scn["diverted"]:
            alt = scn["diverted"][zid]
            moved = z["base_peak"] * prof * m * 0.5
            extra[alt] = extra.get(alt, 0.0) + moved * z["area"] / max(zones.get(alt, z)["area"], 1) * 0.35
            m *= 0.5
        for gid in scn["regulated"]:
            if gate_zone.get(gid) == zid:
                m *= 0.8
                up = UPSTREAM.get(zid)
                if up:
                    extra[up] = extra.get(up, 0.0) + 0.08 * z["base_peak"] * prof
        for hid in scn["holding_open"]:
            if zid in HOLDING_FOR.get(hid, []):
                m *= 0.85
        tgt[zid] = z["base_peak"] * prof * m
    for zid, v in extra.items():
        if zid in tgt:
            tgt[zid] += v
    return tgt


# a typical Pushkaralu day at the ghats – the times the twin can jump to (hour, label, what happens)
DAY_SCHEDULE = [
    (3.5, "03:30 Brahma muhurta", "Sobha Yatra processions start on Maha Pushkara Snanam days; ghats fill from the holding areas"),
    (6.0, "06:00 Peak snan & morning aarti", "Highest bathing load of the day; holding releases and shuttles at their limit"),
    (9.0, "09:00 Late-morning snan", "Second wave of bathers; return flow to parking starts"),
    (13.0, "13:00 Midday lull", "Lowest crowd; return shuttles busy"),
    (16.5, "16:30 Evening arrivals", "Pilgrims move to the ghats for the aarti"),
    (18.5, "18:30 Godavari Maha-aarti", "Evening aarti at Pushkar Ghat and the ghats: second crowd peak"),
    (21.0, "21:00 Dispersal after aarti", "Ghats empty; heavy outbound walking and shuttle demand"),
]


def step(current, tgt, k=0.12):
    return {zid: current.get(zid, 0.0) + (tgt[zid] - current.get(zid, 0.0)) * k for zid in tgt}


def project(zones, current, hour0, tsec0, profile, mode_mult, scn, gate_zone, minutes=30, dt_s=30, k=None):
    """Deterministic forward projection. Returns list of {zid: density} per step."""
    cur = dict(current)
    out = []
    n = int(minutes * 60 / dt_s)
    for i in range(1, n + 1):
        ts = tsec0 + i * dt_s
        h = hour0 + i * dt_s / 3600
        tg = targets(zones, h, ts, profile, mode_mult, scn, gate_zone)
        cur.update(step(cur, tg, k if k is not None else 1 - (1 - 0.12) ** (dt_s / 30)))
        out.append(dict(cur))
    return out
