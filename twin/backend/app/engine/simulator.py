"""Simulated feeds (marked SIM) in the same format as the real interfaces, plus scenario injection.

Every tick (= one 30 s VA cycle) it advances the ground-truth crowd model and emits:
VA crowd messages per camera, random VA events, ITMS speeds, parking occupancy, queue counts,
weather / river gauge, darshan slot entries. Messages flow through the same ingest code a live
webhook / MQTT adapter would use.
"""
import math

import numpy as np
from shapely.geometry import Point

from ..geo import from_gj, to_ll
from . import dynamics, pipeline, rules
from ..services import waterlevel
from ..services import metafusion as _mf
from ..services import va_analytics as vaa

FEEDS = [
    ("VA-CROWD", "CCTV video analytics – crowd counts", "VA partner (SIM)", "Webhook / MQTT", 30, ["Heatmap", "Zone density", "Alert engine", "Forecast", "Risk"]),
    ("VA-EVENTS", "CCTV video analytics – events", "VA partner (SIM)", "Webhook", 30, ["Camera alerts", "Medical", "AI assistant"]),
    ("ITMS", "Traffic speed (ITMS)", "Traffic system (SIM)", "REST", 60, ["Traffic layer", "Vehicle routing", "Risk"]),
    ("PARKING", "Parking occupancy", "Parking system (SIM)", "REST", 60, ["Parking layer", "Parking redirect"]),
    ("GPS-EMS", "108 EMS ambulance GPS", "108 EMS (SIM)", "Stream", 30, ["Ambulances", "Nearest resource"]),
    ("GPS-FIELD", "Field team positions", "Field view (live + SIM)", "REST", 30, ["Teams layer", "Nearest team"]),
    ("GPS-PROC", "Procession lead-vehicle GPS", "Police (SIM)", "Stream", 30, ["Procession tracking"]),
    ("QUEUE", "Darshan queue lane counts", "VA lane counting (SIM)", "Webhook", 30, ["Kovvur twin"]),
    ("WEATHER", "Weather", "Weather provider (SIM)", "REST / file", 900, ["Risk"]),
    ("RIVER", "River gauge – Godavari", "Water Resources (SIM)", "REST / file", 900, ["Risk", "River alert"]),
    ("DARSHAN", "Darshan slot bookings", "Temple trust (SIM)", "REST", 900, ["Slot use"]),
]

EVENT_RATES = {"women_safety": 0.0025, "loitering": 0.003, "abandoned_object": 0.0012, "vehicle_intrusion": 0.002,
               "fall": 0.0015, "watchlist_match": 0.0006, "weapon": 0.0004, "religious_item": 0.004}
SIM_WEAPONS = ["knife", "pistol", "sword", "axe"]
SIM_RELIGIOUS = ["trishul", "gada", "chimta", "danda", "trishul", "chakra"]
SIM_WOMEN = ["lone woman at night", "woman encircled by a group", "SOS hand gesture", "woman followed for 3 min"]
VEH_SHARE = {"car": 0.34, "2w": 0.38, "auto": 0.14, "bus": 0.08, "truck": 0.06}


def init_feeds(world):
    for fid, name, src, transport, exp, lineage in FEEDS:
        world.feeds.setdefault(fid, {"id": fid, "name": name, "source": src, "transport": transport, "expected_s": exp,
                                     "lineage": lineage, "last_tsec": None, "msgs": 0, "errors": 0, "status": "OK",
                                     "outage": False, "delay_s": 0, "history": [], "sim": True, "last_error": None})


def feed_msg(world, fid, summary, delay_s=None):
    f = world.feeds[fid]
    f["last_tsec"] = world.tsec
    f["msgs"] += 1
    f["delay_s"] = delay_s if delay_s is not None else round(world.rng.uniform(0.4, 3.5), 1)
    f["history"].append({"time": world.iso(), "summary": summary, "delay_s": f["delay_s"]})
    if len(f["history"]) > 30:
        del f["history"][:-30]


def feed_error(world, fid, err):
    f = world.feeds[fid]
    f["errors"] += 1
    f["last_error"] = {"time": world.iso(), "error": err}


def update_feed_status(world):
    sf = world.settings.get("stale_factor", 2)
    ok = 0
    for f in world.feeds.values():
        prev = f["status"]
        if f["last_tsec"] is None:
            f["status"] = "Stale" if world.tick_n > 3 else "OK"
        else:
            age = world.tsec - f["last_tsec"]
            f["age_s"] = age
            if age > sf * f["expected_s"]:
                f["status"] = "Stale"
            elif f.get("last_error") and world.tsec - _ts(world, f["last_error"]["time"]) < 120:
                f["status"] = "Error"
            else:
                f["status"] = "OK"
        if f["status"] == "OK":
            ok += 1
        if prev != f["status"] and f["status"] != "OK":
            world.outbox("email", "Platform admin (R8)", f"Feed {f['id']} is {f['status']}", ref=f["id"])
            world.log("feed", f["id"], f"Feed {f['id']} {prev} → {f['status']}")
            world.emit("feed", {"feed": {k: f[k] for k in ("id", "status")}})
    world.integration_samples.append(ok / max(len(world.feeds), 1))


def _ts(world, iso):
    from datetime import datetime
    from ..config import SIM_START
    return int((datetime.fromisoformat(iso) - SIM_START).total_seconds())


# --------------------------------------------------------------------------------- tick
def settle(world):
    """Put every (non-corridor) zone straight at its target density for the current clock – used after a time jump."""
    s = world.settings
    profile = s.get("day_profile", "shahi_snan")
    mode_mult = 1.0 if s.get("mode", "peak") == "peak" else 0.6
    zspec = {zid: {"base_peak": z.get("base_peak", 1.0), "type": z["type"], "area": z.get("net_area_m2", 1000)}
             for zid, z in world.d["zones"].items()}
    gz = {g["id"]: g["zone_id"] for g in world.d["gates"].values()}
    world.scn["events"] = dynamics.calendar_events(world)
    tg = dynamics.targets(zspec, world.hour(), world.tsec, profile, mode_mult, world.scn, gz)
    poc = getattr(world, "poc_zones", ())
    for zid, v in tg.items():
        if zid not in poc:
            world.truth[zid] = v


def tick(world):
    s = world.settings
    rng = world.rng
    profile = s.get("day_profile", "shahi_snan")
    mode_mult = 1.0 if s.get("mode", "peak") == "peak" else 0.6
    hour = world.hour()
    zspec = {zid: {"base_peak": z.get("base_peak", 1.0), "type": z["type"], "area": z.get("net_area_m2", 1000)}
             for zid, z in world.d["zones"].items()}
    gz = {g["id"]: g["zone_id"] for g in world.d["gates"].values()}
    world.scn["events"] = dynamics.calendar_events(world)
    tg = dynamics.targets(zspec, hour, world.tsec, profile, mode_mult, world.scn, gz)
    drill = world.scn.get("drill")
    if drill:
        idx = int((world.tsec - drill["start_tsec"]) / 60)
        frames = drill["frames"]
        if idx >= len(frames):
            world.scn["drill"] = None
            world.log("drill", drill["run_id"], "Drill playback finished")
        else:
            for zid, v in frames[idx].items():
                if zid in tg:
                    tg[zid] = v
    prev_truth = dict(world.truth)
    nxt = dynamics.step(world.truth, tg)
    poc = getattr(world, "poc_zones", ())
    for zid, v in nxt.items():
        if zid in poc:                     # POC corridor zones follow the chain model (poc.m0)
            continue
        world.truth[zid] = max(0.0, v * (1 + rng.gauss(0, 0.015)))
    # holding areas
    for hid in world.holding_occ:
        if hid == QUEUE_HOLDING or hid in getattr(world, "poc_zones", ()):   # fed by the queue / corridor models
            continue
        z = world.d["zones"][hid]
        cap = z.get("capacity") or z["net_area_m2"] * s["safe_density"]["holding"]
        if hid in world.scn["holding_open"]:
            world.holding_occ[hid] = min(cap * 1.02, world.holding_occ[hid] + cap * 0.018)
        else:
            world.holding_occ[hid] = max(0.0, world.holding_occ[hid] - cap * 0.03)
        world.truth[hid] = world.holding_occ[hid] / max(z["net_area_m2"], 1)
    _queue(world, hour, profile, mode_mult)
    world.truth["Z-GQ"] = (world.queue_total + getattr(world, "queue_outside", 0.0)) / 1306.0 if "Z-GQ" in world.truth else 0
    # ---- VA crowd messages
    if not world.feeds["VA-CROWD"]["outage"]:
        n = 0
        for cid, cam in world.d["cameras"].items():
            if cam.get("status") == "offline" or cam.get("planned") or not cam.get("zones_seen"):
                continue
            mf_cam = cam.get("live_source") == "metafusion"
            if cam.get("live_source") and not mf_cam:
                continue          # live_source: a real video / VA feed counts this camera
            mf_fresh = mf_cam and _mf.fresh(world, cid)
            cnt = 0.0
            g_area = 0.0
            for zid in cam["zones_seen"]:
                g = world.grid.get(zid)
                if not g:
                    continue
                m = next((mask for c, mask in g["cover"] if c == cid), None)
                if m is None:
                    continue
                a = float(m.sum()) * 49.0
                cnt += world.truth.get(zid, 0) * a
                g_area += a
            if g_area <= 0:
                continue
            cnt *= (1 + rng.gauss(0, 0.06))
            area = max(cam.get("monitored_area_m2") or g_area, 1)
            dens = cnt / g_area
            base_dir = (world.zone_flow.get(cam.get("zone_id"), cam["azimuth"]) + rng.gauss(0, 14)) % 360
            zc = world.scn["conflict"].get(cam.get("zone_id"))
            if zc and rng.random() < 0.5:
                base_dir = (base_dir + 180) % 360
            if cam.get("zone_id") in world.scn.get("reverse", {}):          # turn-back: everyone walks away from the ghat
                base_dir = (world.zone_flow.get(cam.get("zone_id"), cam["azimuth"]) + 180 + rng.gauss(0, 14)) % 360
            msg = {"camera_id": cid, "time": world.iso(), "event_type": "crowd", "count": int(max(0, dens * area)),
                   "density": round(max(0, dens), 3), "bbox": None, "confidence": round(rng.uniform(0.82, 0.97), 2),
                   "snapshot_url": f"/api/cameras/{cid}/snapshot.svg", "direction_deg": round(base_dir, 1),
                   "direction_spread": 0.6 if zc else 0.2, "source": "SIM"}
            if mf_fresh:                  # Metafusion drives this camera: hold its last count, keep SIM only as a shadow
                st = world.cam_state[cid]
                st["sim_shadow"] = {"count": msg["count"], "density": msg["density"], "tsec": world.tsec}
                st["last"] = world.tsec
                st["dir"] = msg["direction_deg"]
                n += 1
                continue
            if mf_cam:
                msg["source"] = "SIM (Pro model stale)"
                world.cam_state[cid]["sim_shadow"] = {"count": msg["count"], "density": msg["density"], "tsec": world.tsec}
            try:
                pipeline.ingest_crowd(world, msg)
                n += 1
            except Exception as e:  # pragma: no cover
                feed_error(world, "VA-CROWD", str(e))
        feed_msg(world, "VA-CROWD", f"{n} camera messages")
        _tripwires(world, prev_truth)
    # ---- VA events
    if not world.feeds["VA-EVENTS"]["outage"]:
        cams = [c for c in world.d["cameras"].values() if c.get("status") != "offline" and not c.get("planned") and not c.get("live_source")]
        if s.get("random_events", True):
            for et, p in EVENT_RATES.items():
                if rng.random() < p * (1.5 if s.get("mode") == "peak" else 0.6):
                    pool = [c for c in cams if (c["type"] == "ANPR") == (et == "vehicle_intrusion")]
                    if pool:
                        c = rng.choice(pool)
                        ev = event_at(world, c, "weapon" if et == "religious_item" else et, round(rng.uniform(0.66, 0.95), 2))
                        if et == "weapon":
                            ev["label"] = rng.choice(SIM_WEAPONS)
                        elif et == "religious_item":            # the weapon model sees a trishul / gada → logged, never alarmed
                            ev["label"] = rng.choice(SIM_RELIGIOUS)
                        elif et == "women_safety":
                            ev["label"] = rng.choice(SIM_WOMEN)
                        elif et == "loitering":
                            ev["label"] = f"{rng.choice([1, 1, 2, 3])} person(s) for {rng.randint(10, 35)} min"
                        vaa.ingest(world, ev)
                        if et == "religious_item":
                            continue
                        # VA engines often repeat an event for a few frames → exercise de-duplication
                        if rng.random() < 0.5:
                            world.scn.setdefault("repeat", []).append((world.tsec + 30, ev))
        for due, ev in list(world.scn.get("repeat", [])):
            if due <= world.tsec:
                world.scn["repeat"].remove((due, ev))
                rules.on_event(world, dict(ev, time=world.iso()))
        _early_events(world, cams)
        _road_cameras(world, hour, profile, mode_mult)
        feed_msg(world, "VA-EVENTS", "heartbeat")
    # ---- traffic
    if not world.feeds["ITMS"]["outage"] and world.tick_n % 2 == 0:
        prof = dynamics.day_profile(hour, profile) * mode_mult
        for eid in world.road_ratio:
            e = world.edges[eid]
            f = 0.7 + (int(eid[1:]) * 37 % 50) / 100
            base = 1 - 0.55 * prof * f
            jam = world.scn["jams"].get(eid)
            if jam:
                base = min(base, jam)
            if eid in world.closures:
                base = 0.05
            world.road_ratio[eid] = round(max(0.05, min(1.0, 0.6 * world.road_ratio[eid] + 0.4 * (base + rng.gauss(0, 0.03)))), 3)
        feed_msg(world, "ITMS", f"{len(world.road_ratio)} segments")
    # ---- parking
    if not world.feeds["PARKING"]["outage"] and world.tick_n % 2 == 0:
        prof = dynamics.day_profile(hour + 0.7, profile) * mode_mult
        for pid, occ in world.parking_occ.items():
            cap = world.d["parking"][pid]["capacity"]
            attract = {"P1": 1.25, "P2": 1.15, "P3": 0.9, "P4": 0.7, "P5": 0.8}.get(pid, 0.9)
            redirect = world.scn.get("parking_redirect", {})
            if pid in redirect:
                attract *= 0.3
            if pid in redirect.values():
                attract *= 1.4
            arr = cap * 0.03 * prof * attract
            dep = occ * 0.018 * (1.1 - prof)
            world.parking_occ[pid] = max(0.0, min(cap * 1.0, occ + arr - dep + rng.gauss(0, cap * 0.002)))
        feed_msg(world, "PARKING", f"{len(world.parking_occ)} lots")
    # ---- GPS
    feed_msg(world, "GPS-EMS", f"{len(world.d['vehicles'])} vehicles")
    feed_msg(world, "GPS-FIELD", f"{len(world.d['teams'])} teams")
    if world.processions:
        feed_msg(world, "GPS-PROC", f"{len(world.processions)} processions")
    else:
        feed_msg(world, "GPS-PROC", "heartbeat (no active procession)")
    # ---- weather / river / darshan (15 min interval)
    w = world.weather
    lw = getattr(world, "live_weather", None)
    if lw:   # D-21 public route: Open-Meteo current conditions applied to the Mela clock
        w["temp_c"] = lw["temp_c"]
        w["rain_mmh"] = round(lw["rain_mmh"] + world.scn["rain"], 1)
        w["source"] = "Open-Meteo (public, live)"
    else:
        w["temp_c"] = round(21 + 9 * math.sin((hour - 9) / 24 * 2 * math.pi) + rng.gauss(0, 0.1), 1)
        w["rain_mmh"] = round(max(0.0, world.scn["rain"] + rng.gauss(0, 0.2) if world.scn["rain"] else 0.0), 1)
        w["source"] = "SIM"
    w["humidity"] = round(min(100, 70 + w["rain_mmh"] * 3 + rng.gauss(0, 1)), 0)
    w["heat_index"] = round(w["temp_c"] + 0.1 * max(0, w["humidity"] - 40) / 4, 1)
    target_level = 3.1 + 0.15 * math.sin(world.tsec / 7200) + world.scn["river_boost"] + w["rain_mmh"] * 0.02
    world.river_level = round(world.river_level + (target_level - world.river_level) * 0.05, 3)
    waterlevel.apply(world)
    if world.tick_n % 30 == 0 or world.feeds["WEATHER"]["last_tsec"] is None:
        if not world.feeds["WEATHER"]["outage"]:
            feed_msg(world, "WEATHER", f"{w['temp_c']}°C rain {w['rain_mmh']} mm/h ({w.get('source')})")
            world.feeds["WEATHER"]["sim"] = w.get("source") == "SIM"
            world.feeds["WEATHER"]["source"] = "Open-Meteo (public)" if not world.feeds["WEATHER"]["sim"] else "Weather provider (SIM)"
        if not world.feeds["RIVER"]["outage"]:
            feed_msg(world, "RIVER", f"level {world.river_level:.2f} m")
        if not world.feeds["DARSHAN"]["outage"]:
            feed_msg(world, "DARSHAN", "slot bookings")
    update_feed_status(world)


QUEUE_HOLDING = "H-K1"      # holding lane linked to the darshan queue
QUEUE_ENTRY = "G-T2"        # queue entry gate (tripwire counts arrivals; can be metered)
DARSHAN_PM = 42.0           # darshan throughput the temple can sustain (people / min)


def queue_step(q, h_occ, outside, lam, mu, cap_q, metered, h_open, h_cap, dt):
    """One step of the darshan queue (dt minutes). Returns the new state and the flows of the step.

    Arrivals reach the entry G-T2. The lanes take people while they have room; darshan empties the front at the
    temple's throughput. When the lanes are full, newcomers go into holding lane H-K1 if it is open, otherwise
    they bunch up outside the entry (the dangerous case). Metering G-T2 admits no faster than the darshan rate,
    so the lanes stop growing; people held back wait in H-K1 or outside. H-K1 feeds back into the lanes first."""
    exits = min(q, mu * dt)
    room = max(0.0, cap_q - (q - exits))
    admit_cap = mu * dt if metered else float("inf")
    from_h = min(h_occ, room, admit_cap)                            # 1) held people go in before newcomers
    h_occ -= from_h
    room -= from_h
    admit_cap -= from_h
    from_out = min(outside, room, admit_cap)
    outside -= from_out
    room -= from_out
    admit_cap -= from_out
    arr = lam * dt                                                  # 2) newcomers
    new_in = min(arr, room, admit_cap)
    rest = arr - new_in
    if h_open:                                                      # 3) the rest: H-K1 if open, else outside the entry
        to_h = min(rest + outside, max(0.0, h_cap - h_occ))
        h_occ += to_h
        take_out = min(outside, max(0.0, to_h - rest))
        outside -= take_out
        rest = max(0.0, rest - (to_h - take_out))
    outside = max(0.0, outside + rest - outside * 0.02 * dt / 0.5)  # a few give up and leave
    q = max(0.0, q - exits + from_h + from_out + new_in)
    return q, h_occ, outside, exits, (from_h + from_out + new_in) / dt


def slot_factor(world, hour):
    """Darshan slot bookings for that hour relative to a typical day (≈ 85 % booked) – more bookings, more arrivals."""
    slot = world.d["darshan_slots"].get(f"SLOT-{int(hour) % 24:02d}")
    if not slot or not slot.get("capacity"):
        return 1.0
    return min(1.6, max(0.5, slot["booked"] / slot["capacity"] / 0.85))


def queue_arrivals(world, hour, profile, mode_mult):
    return 46 * dynamics.day_profile(hour, profile) * mode_mult * world.scn["queue_mult"] * slot_factor(world, hour)


def _queue(world, hour, profile, mode_mult):
    """UC-09 darshan queue, one 30 s cycle (see queue_step)."""
    if world.feeds["QUEUE"]["outage"]:
        return
    rng = world.rng
    s = world.scn
    segs = sorted(world.d["queue_segments"].values(), key=lambda q: -q["order"])  # front (near temple) first
    cap_q = sum(q["capacity"] for q in segs)
    lam = queue_arrivals(world, hour, profile, mode_mult) * (1 + rng.gauss(0, 0.04))   # arrivals / min
    mu = DARSHAN_PM
    metered = world.d["gates"].get(QUEUE_ENTRY, {}).get("status") == "Regulated"
    hz = world.d["zones"].get(QUEUE_HOLDING)
    h_cap = (hz.get("capacity") or hz["net_area_m2"] * world.settings["safe_density"]["holding"]) if hz else 0
    h_open = QUEUE_HOLDING in s["holding_open"]
    q, h_occ, outside, exits, admitted_pm = queue_step(world.queue_total, world.holding_occ.get(QUEUE_HOLDING, 0.0),
                                                       getattr(world, "queue_outside", 0.0), lam, mu, cap_q, metered, h_open, h_cap, 0.5)
    world.queue_total = max(0.0, q + rng.gauss(0, 2))
    world.queue_outside = outside
    world.holding_occ[QUEUE_HOLDING] = h_occ                        # closing H-K1 with people inside: they still enter first
    if hz:
        world.truth[QUEUE_HOLDING] = h_occ / max(hz["net_area_m2"], 1)
    remaining = world.queue_total
    total_ahead = 0.0
    for seg in segs:
        cap = seg["capacity"]
        take = min(remaining, cap)
        remaining -= take
        total_ahead += take
        world.queue_state[seg["id"]] = {"count": int(take), "capacity": cap, "pct": round(take / cap * 100, 1),
                                        "exit_rate": round(mu, 1), "wait_min": round(total_ahead / mu, 1)}
    if outside >= 1 and segs:                                       # people bunched at the entry count against the entry segment
        e = world.queue_state[segs[-1]["id"]]
        e["pct"] = round((e["count"] + outside) / e["capacity"] * 100, 1)
        e["outside"] = int(outside)
    free = max(0.0, cap_q - world.queue_total)
    m = {"arrivals_pm": round(lam, 1), "admitted_pm": round(admitted_pm, 1), "darshan_pm": mu, "net_pm": round(lam - mu, 1),
         "capacity": cap_q, "fill_pct": round(world.queue_total / cap_q * 100, 1), "outside": int(outside), "metered": metered,
         "holding": {"id": QUEUE_HOLDING, "open": h_open, "occ": int(h_occ), "cap": int(h_cap), "pct": round(h_occ / h_cap * 100, 1) if h_cap else 0},
         "wait_new_min": round((world.queue_total + h_occ + outside) / mu, 1), "slot_factor": round(slot_factor(world, hour), 2)}
    grow = (min(lam, mu) if metered else lam) - mu                  # how fast the lanes fill at the current admission
    m["time_to_full_min"] = 0.0 if free < 1 else round(free / grow, 1) if grow > 0.5 else None
    spill = lam - (mu if (metered or free < 1) else lam)            # arrivals that cannot enter the lanes
    m["holding_full_min"] = (round(max(0.0, h_cap - h_occ) / spill, 0) if h_open and spill > 0.5 else None)
    m["time_to_clear_min"] = round((world.queue_total + h_occ + outside) / (mu - lam), 0) if lam < mu - 0.5 else None
    prev = (getattr(world, "queue_metrics", None) or {}).get("outlook")
    m["outlook"] = queue_outlook(world, hour, profile, mode_mult, cap_q, metered, h_open, h_cap) if world.tick_n % 10 == 0 or not prev else prev
    m["advice"] = _queue_advice(m)
    world.queue_metrics = m
    slot = world.d["darshan_slots"].get(f"SLOT-{int(hour):02d}")
    if slot:
        slot["entries"] = slot.get("entries", 0) + int(exits)
    feed_msg(world, "QUEUE", f"{len(segs)} segments, total {int(world.queue_total)}")


def queue_outlook(world, hour, profile, mode_mult, cap_q, metered, h_open, h_cap, minutes=120):
    """Next 2 h of the darshan queue at the planned arrival curve × slot bookings, with today's entry / H-K1 settings."""
    q, h, out = world.queue_total, world.holding_occ.get(QUEUE_HOLDING, 0.0), getattr(world, "queue_outside", 0.0)
    pts, full_at, peak_out, peak_wait = [], None, (0, 0.0), (0, 0.0)
    for t in range(1, minutes + 1):
        lam = queue_arrivals(world, hour + t / 60, profile, mode_mult)
        q, h, out, _, _ = queue_step(q, h, out, lam, DARSHAN_PM, cap_q, metered, h_open, h_cap, 1.0)
        wait = (q + h + out) / DARSHAN_PM
        if full_at is None and q >= cap_q - 1:
            full_at = t
        if out > peak_out[1]:
            peak_out = (t, out)
        if wait > peak_wait[1]:
            peak_wait = (t, wait)
        if t % 5 == 0:
            pts.append({"min": t, "lanes": int(q), "holding": int(h), "outside": int(out), "wait_min": round(wait, 1),
                        "arrivals_pm": round(lam, 1)})
    return {"points": pts, "lanes_full_in_min": 0 if q >= cap_q - 1 and full_at == 1 else full_at,
            "peak_outside": int(peak_out[1]), "peak_outside_in_min": peak_out[0] if peak_out[1] >= 1 else None,
            "peak_wait_min": round(peak_wait[1], 0), "peak_wait_in_min": peak_wait[0],
            "assumes": ("entry metered" if metered else "entry open") + (", H-K1 open" if h_open else ", H-K1 closed")}


def _queue_advice(m):
    """Plain-language recommendation for the operator (what to do now and why)."""
    h = m["holding"]
    out = []
    if m["outside"] >= 20:
        out.append(("High", f"{m['outside']} people are waiting outside entry G-T2 because the lanes are full. "
                            + ("Open holding lane H-K1 now." if not h["open"] else "H-K1 is full – meter entry and hold arrivals upstream.")))
    ttf = m["time_to_full_min"]
    if ttf is not None and ttf <= 15 and m["outside"] < 20:
        when = "Lanes are full" if ttf < 1 else f"Lanes full in about {ttf:.0f} min"
        out.append(("Medium" if ttf > 5 else "High",
                    f"{when}: arrivals {m['arrivals_pm']:.0f}/min vs darshan {m['darshan_pm']:.0f}/min. "
                    + ("Open holding lane H-K1." if not h["open"] else f"H-K1 is taking the overflow ({h['occ']} of {h['cap']}).")))
    if m["net_pm"] > 4 and not m["metered"] and m["fill_pct"] < 99 and (ttf is not None and ttf <= 30 or m["outside"] >= 20):
        out.append(("Medium", f"Meter entry G-T2 to the darshan rate ({m['darshan_pm']:.0f}/min) so the lanes stop growing."))
    o = m.get("outlook") or {}
    if m["outside"] < 20 and o.get("peak_outside", 0) >= 50:
        out.append(("Medium", f"Next 2 h: about {o['peak_outside']} people would wait outside the entry in ≈{o['peak_outside_in_min']} min "
                              f"(planned arrivals × darshan bookings, {o['assumes']}). "
                              + ("Open H-K1 before then." if not h["open"] else "Hold arrivals upstream before then.")))
    elif o.get("lanes_full_in_min") and o["lanes_full_in_min"] > 15 and m["fill_pct"] < 99 and not m["metered"]:
        out.append(("Low", f"Next 2 h: lanes fill in ≈{o['lanes_full_in_min']} min at the planned arrivals – plan H-K1 / entry metering."))
    if h["open"] and m.get("holding_full_min") is not None and m["holding_full_min"] <= 20:
        out.append(("High", f"Holding lane H-K1 full in about {m['holding_full_min']:.0f} min – stop arrivals upstream (VMS / police at the approach roads)."))
    if h["open"] and h["occ"] == 0 and m["fill_pct"] < 60 and m["outside"] == 0:
        out.append(("Low", "Holding lane H-K1 is empty and the lanes have room – it can be closed."))
    if m["metered"] and m["net_pm"] < -4 and m["outside"] == 0 and h["occ"] == 0:
        out.append(("Low", "Arrivals are below the darshan rate – entry metering at G-T2 can be lifted."))
    if not out:
        out.append(("Low", "Queue under control – no action needed."))
    return [{"level": lv, "text": t} for lv, t in out]


EARLY = [(3, "weapon", "pistol"), (4, "religious_item", "trishul"), (6, "weapon", "knife"), (8, "religious_item", "gada"),
         (10, "women_safety", "woman encircled by a group"), (12, "loitering", "2 person(s) for 18 min"), (15, "weapon", "sword"),
         (18, "religious_item", "trishul"), (25, "abandoned_object", "bag left alone for 4 min")]


def _early_events(world, cams):
    """SIM: a few VA detections in the first minutes after the twin starts (weapons, religious items that must NOT alarm,
    women safety, loitering, a bag), so every analytic has something to show without waiting for the random rates."""
    if not world.settings.get("random_events", True) and not world.scn.get("early_va"):
        return
    if "early_va" not in world.scn:
        world.scn["early_va"] = [(world.tsec + m * 60, k, lab) for m, k, lab in EARLY]
    rng = world.rng
    due = [e for e in world.scn["early_va"] if e[0] <= world.tsec]
    for e in due:
        world.scn["early_va"].remove(e)
        _, k, lab = e
        pool = [c for c in cams if c["type"] != "ANPR" and c.get("zone_id")]
        if not pool:
            continue
        c = rng.choice(pool)
        ev = event_at(world, c, "weapon" if k == "religious_item" else k, round(rng.uniform(0.75, 0.93), 2))
        ev["label"] = lab
        vaa.ingest(world, ev)


def _anpr_edges(world):
    """Road camera → the vehicle road segment it looks at (nearest within 120 m)."""
    if getattr(world, "_anpr_edge", None) is None:
        world._anpr_edge = {}
        for cid, c in world.d["cameras"].items():
            if c.get("type") != "ANPR" or c.get("planned"):
                continue
            p = world.cam_xy[cid]
            best = min(((ln.distance(p), eid) for eid, ln in world.edge_line.items() if eid in world.road_ratio), default=(1e9, None))
            world._anpr_edge[cid] = best[1] if best[0] <= 120 else None
    return world._anpr_edge


def _road_cameras(world, hour, profile, mode_mult):
    """SIM vehicle counting on road cameras (every minute) and a traffic-jam event when the road it sees is jammed:
    many vehicles, speed under 10 km/h."""
    if world.tick_n % 2:
        return
    rng = world.rng
    for cid, eid in _anpr_edges(world).items():
        cam = world.d["cameras"][cid]
        if cam.get("status") == "offline" or cam.get("live_source"):
            continue
        ratio = world.road_ratio.get(eid, 1.0) if eid else 1.0
        free = 40.0 if not eid else (60.0 if world.edges[eid].get("kind") == "highway" else 35.0)
        speed = round(max(2.0, free * ratio + rng.gauss(0, 1.5)), 1)
        prof = dynamics.day_profile(hour, profile) * mode_mult
        flow = max(2, int(rng.gauss(25 + 70 * prof, 6) * (0.45 if ratio < 0.25 else 1.0)))   # a stalled queue passes fewer per minute
        by = {k: int(round(flow * v * rng.uniform(0.8, 1.2))) for k, v in VEH_SHARE.items()}
        queued = int(flow * (1 - ratio) * 4)
        vaa.ingest(world, {"camera_id": cid, "time": world.iso(), "event_type": "vehicle_count", "count": sum(by.values()), "by_class": by,
                           "speed_kmh": speed, "queued": queued, "source": "SIM"})
        if speed < 10 and queued >= 40:
            ev = event_at(world, cam, "traffic_jam", round(rng.uniform(0.8, 0.95), 2))
            ev.update(label=f"queue of ~{queued} vehicles at {speed:.0f} km/h", count=queued, speed_kmh=speed)
            vaa.ingest(world, ev)


def event_at(world, cam, etype, conf, pt=None):
    """SIM VA event in the agreed schema: detection box in image pixels for a ground point the camera sees.
    The twin later projects the box foot point back to the ground with the P-09 homography."""
    from shapely.geometry import Point
    from ..services import calibration as calib
    rng = world.rng
    mon = world.cam_mon.get(cam["id"])
    if pt is None and mon is not None and not mon.is_empty:
        minx, miny, maxx, maxy = mon.bounds
        for _ in range(30):
            q = Point(rng.uniform(minx, maxx), rng.uniform(miny, maxy))
            if mon.contains(q):
                pt = q
                break
    ev = {"camera_id": cam["id"], "time": world.iso(), "event_type": etype, "confidence": conf, "source": "SIM"}
    cal = world.d["calibrations"].get(cam["id"])
    if pt is not None and cal and cal.get("active_version"):
        c2 = dict(cam, _x=world.cam_xy[cam["id"]].x, _y=world.cam_xy[cam["id"]].y)
        foot = calib.project(c2, pt.x, pt.y)
        if foot:
            W, _ = calib.image_size(cam)
            d = max(3.0, pt.distance(world.cam_xy[cam["id"]]))
            fpx = (W / 2) / math.tan(math.radians(cam["fov_deg"]) / 2)
            h = 1.7 * fpx / d * (0.55 if etype == "fall" else 1.0)
            wbox = h * (1.6 if etype == "fall" else 0.45)
            ev["bbox"] = [round(foot[0] - wbox / 2, 1), round(foot[1] - h, 1), round(wbox, 1), round(h, 1)]
            ev["foot_point_px"] = [round(foot[0], 1), round(foot[1], 1)]
            return ev
    if pt is not None:
        from ..geo import to_ll
        ev["ground_xy"] = list(to_ll(pt.x, pt.y))
    return ev


def _tripwires(world, prev_truth):
    """SIM line-crossing counts at gate tripwires (P-09 / IF-05): in / out per 30 s."""
    rng = world.rng
    by_zone = {}
    for g in world.d["gates"].values():
        by_zone.setdefault(g["zone_id"], []).append(g)
    for zid, gs in by_zone.items():
        z = world.d["zones"].get(zid)
        if not z:
            continue
        rho = world.truth.get(zid, 0)
        area = z.get("net_area_m2", 1000) + z.get("step_area_m2", 0)
        delta = (rho - prev_truth.get(zid, rho)) * area / len(gs)
        for g in gs:
            if not (g.get("tripwire") or {}).get("camera_id"):
                continue
            through = g["clear_width_m"] * 0.35 * 30 * min(rho, 3) / 3
            cin = max(0.0, through / 2 + max(delta, 0) + rng.gauss(0, 2))
            cout = max(0.0, through / 2 + max(-delta, 0) + rng.gauss(0, 2))
            if g["status"] == "Regulated":
                cin *= 0.6
            pipeline.ingest_tripwire(world, {"camera_id": g["tripwire"]["camera_id"], "gate_id": g["id"], "event_type": "line_crossing",
                                             "count_in": int(cin), "count_out": int(cout), "period_s": 30})


# --------------------------------------------------------------------------------- injection
def inject(world, kind, params=None):
    """Scenario injection for demos and drills (Admin ▸ Simulator)."""
    p = params or {}
    rng = world.rng
    if kind == "surge":
        zid = p.get("zone_id", "Z-PG")
        for z in dynamics.SURGE_GROUP.get(zid, [zid]):
            world.scn["surges"][z] = {"start": world.tsec, "intensity": float(p.get("intensity", 2.4)),
                                      "ramp_min": float(p.get("ramp_min", 14))}
        world.scn["conflict"][dynamics.UPSTREAM.get(zid, zid)] = True
        return f"Crowd surge started at {zid} (×{p.get('intensity', 2.4)})"
    if kind == "reversal":
        zid = p.get("zone_id", "Z-PG")
        world.scn.setdefault("reverse", {})
        for z in {zid, dynamics.UPSTREAM.get(zid, zid)}:
            world.scn["reverse"][z] = world.tsec
        from ..services import agents
        if agents.sim.get("active"):
            n = agents.turn_back(world, zid)
            return f"Turn-back at {zid}: about {n} people walk away from the ghat"
        return f"Flow reversal at {zid}: people walk away from the ghat"
    if kind == "end_reversal":
        world.scn.get("reverse", {}).clear()
        from ..services import agents
        if agents.sim.get("active"):
            agents.calm()
        return "Flow back to normal"
    if kind == "end_surge":
        world.scn["surges"].clear()
        world.scn["conflict"].clear()
        return "Surges ended"
    if kind == "bottleneck":
        zid = p.get("zone_id", "Z-PE")
        world.scn["conflict"][zid] = True
        return f"Counter-flow injected at {zid}"
    if kind in ("fall", "women_safety", "loitering", "abandoned_object", "watchlist_match", "vehicle_intrusion", "weapon", "religious_item"):
        cid = p.get("camera_id")
        if not cid:
            pool = [c for c in world.d["cameras"].values() if (c["type"] == "ANPR") == (kind == "vehicle_intrusion")
                    and c.get("zone_id") in (p.get("zones") or ["Z-PG", "Z-MK", "Z-VG", "Z-PD"] if kind == "fall" else [c.get("zone_id")])]
            cid = rng.choice(pool or list(world.d["cameras"].values()))["id"]
        target = None
        if kind == "fall" and p.get("water_edge", True) and not p.get("camera_id"):
            zones = p.get("zones") or ["Z-PG", "Z-MK", "Z-VG", "Z-PD"]
            opts = []
            for c in world.d["cameras"].values():
                mon = world.cam_mon.get(c["id"])
                if c.get("zone_id") not in zones or mon is None or mon.is_empty:
                    continue
                dz = world.danger.get("DG-" + c["zone_id"][2:])
                if dz is not None and not dz.is_empty and mon.intersects(dz):
                    inter = mon.intersection(dz)
                    if inter.area > 2:
                        opts.append((c, inter))
            if opts:
                c, area = rng.choice(opts)
                cid, target = c["id"], area.representative_point()
        cam = world.d["cameras"][cid]
        ev = event_at(world, cam, "weapon" if kind == "religious_item" else kind, round(rng.uniform(0.78, 0.95), 2), target)
        if kind in ("weapon", "religious_item", "women_safety"):
            ev["label"] = p.get("label") or rng.choice({"weapon": SIM_WEAPONS, "religious_item": SIM_RELIGIOUS, "women_safety": SIM_WOMEN}[kind])
        r = vaa.ingest(world, ev)
        a = r.get("alert")
        return f"{kind} event from {cid}" + (f" → {a['id']}" if a else "") + (f" – {r['note']}" if r.get("note") else "")
    if kind == "camera_offline":
        cid = p.get("camera_id") or "CAM-PG-01"
        world.d["cameras"][cid]["status"] = "offline" if p.get("offline", True) else "online"
        world.save("cameras", world.d["cameras"][cid])
        return f"{cid} {'offline' if p.get('offline', True) else 'online'}"
    if kind == "feed_outage":
        fid = p.get("feed_id", "VA-CROWD")
        world.feeds[fid]["outage"] = bool(p.get("on", True))
        return f"Feed {fid} outage {'ON' if world.feeds[fid]['outage'] else 'OFF'}"
    if kind == "traffic_jam":
        eids = p.get("edges") or [e for e in world.road_ratio if world.edges[e]["name"].startswith("Innespeta") and "north" in world.edges[e]["name"]][3:7]
        cams = _anpr_edges(world)
        cid = p.get("camera_id") or next((c for c, e in cams.items() if e), None)
        if cams.get(cid):                               # the road a camera sees jams too, so its VA reports the queue
            eids = list(eids) + [cams[cid]]
        for e in eids:
            world.scn["jams"][e] = 0.12
            world.road_ratio[e] = min(world.road_ratio.get(e, 1.0), 0.2)
        return f"Congestion on {len(eids)} segments" + (f" (seen by {cid})" if cams.get(cid) else "")
    if kind == "clear_traffic":
        world.scn["jams"].clear()
        return "Traffic cleared"
    if kind == "queue_overflow":
        world.scn["queue_mult"] = float(p.get("mult", 2.0))
        return f"Darshan arrivals ×{world.scn['queue_mult']:g}"
    if kind == "queue_normal":
        world.scn["queue_mult"] = 1.0
        return "Darshan arrivals normal"
    if kind == "river_rise":
        world.scn["river_boost"] = float(p.get("boost", 1.8))
        return "River rising"
    if kind == "river_normal":
        world.scn["river_boost"] = 0.0
        return "River normalising"
    if kind == "rain":
        world.scn["rain"] = float(p.get("mmh", 18))
        return "Heavy rain"
    if kind == "rain_stop":
        world.scn["rain"] = 0.0
        return "Rain stopped"
    raise ValueError(f"Unknown scenario {kind}")
