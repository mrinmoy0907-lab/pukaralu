"""Peak-day (Maha Pushkara Snanam) demand: access chain, footfall flow, ghat demand build-up and the eight road corridors.

Planning figures (lakh pilgrims) are ASSUMED for the PoC and follow a route-share model with editable inputs; the corridor table scales with
the road demand routed to Rajamahendravaram. Live numbers on the access chain come from the M0 chain model.
"""

DEFAULTS = {
    "total_l": 100.0,          # snan-seeking pilgrims on the peak day (lakh, assumed), all routed to a ghat
    "stay_home_l": 8.0,        # not routed to ghats (outside the snan-seeking total)
    "emergency_l": 2.0,
    "local_l": 30.0,           # local population, direct walk-in
    "sadhugram_l": 4.0,        # direct at the Gowthami riverfront (Rajamahendravaram)
    "train_l": 8.0,            # Rajahmundry / Godavari / Kovvur stations -> inner parking -> ghat
    "dropoff_pct": 8.0,        # share of road pilgrims dropped off / walking direct (bypasses parking)
    "rajahmundry_pct": 75.0,   # share of local, train and road demand going to Rajamahendravaram ghats (rest to Kovvur)
}
LIMITS = {"total_l": (20, 300), "stay_home_l": (0, 60), "emergency_l": (0, 20), "local_l": (0, 80), "sadhugram_l": (0, 20),
          "train_l": (0, 30), "dropoff_pct": (0, 30), "rajahmundry_pct": (30, 95)}

# Peak-day route-wise incoming footfall to Rajamahendravaram – ASSUMED planning figures, not department data
# (base: 40.02 L road pilgrims via parking; footfall = share x base; ~11.5 pilgrims per vehicle, bus 10 / car 48 / 2W 26 / auto 16 %)
BASE_ROAD_RAJAHMUNDRY_L = 40.02
CORRIDORS = [
    # id, entry, road, lanes/dir, width m, share %, footfall, vehicles, bus, car, 2W, auto, bearing (deg from N), poc
    ("vizag", "Visakhapatnam / Rajanagaram (NH-16)", "NH", 3, 10.5, 22.0, 880440, 76560, 7656, 36749, 19906, 12249, 60, False),
    ("kakinada", "Kakinada (ADB road)", "SH", 2, 7.0, 14.0, 560280, 48720, 4872, 23386, 12667, 7795, 95, False),
    ("dindori", "Mandapeta / Ramachandrapuram", "SH", 1, 3.5, 6.0, 240120, 20880, 2088, 10022, 5429, 3341, 130, False),
    ("mumbai", "Vijayawada / Eluru (NH-16 via Morampudi)", "NH", 3, 10.5, 20.0, 800400, 69600, 6960, 33408, 18096, 11136, 150, True),
    ("konaseema", "Amalapuram via Dowleswaram barrage", "SH", 2, 7.0, 12.0, 480240, 41760, 4176, 20045, 10858, 6681, 185, False),
    ("kovvur", "From Kovvur (road-cum-rail bridge)", "NH", 2, 7.0, 10.0, 400200, 34800, 3480, 16704, 9048, 5568, 262, False),
    ("gangapur", "Polavaram / Gokavaram", "MDR", 1, 3.75, 8.0, 320160, 27840, 2784, 13363, 7238, 4455, 320, False),
    ("peth", "Korukonda", "SH", 1, 3.5, 8.0, 320160, 27840, 2784, 13363, 7238, 4455, 15, False),
]

CHAIN = [
    {"id": "arrival", "name": "Arrival", "where": "Road corridors, 5 railway stations, airport, intercity buses",
     "rule": "NH-16 (Vijayawada) is the corridor modelled live", "dept": "Traffic Police"},
    {"id": "op", "name": "Outer Parking (OP)", "where": "Within or outside city limits; absorbs all incoming vehicles",
     "rule": "No private vehicles, taxis or other operators OP → IP on peak days", "dept": "Parking Cell"},
    {"id": "shuttle", "name": "APSRTC shuttle", "where": "Only mode OP → Inner Parking on peak days",
     "rule": "Dedicated corridor, drop-off bays, emergency lane", "dept": "APSRTC"},
    {"id": "ip", "name": "Inner Parking (IP)", "where": "Pedestrian zone begins; ~3–6 km walk to the main ghats",
     "rule": "Inside IP: pedestrians, golf carts / e-rickshaws (elderly, differently-abled, VIP), emergency and authorised vehicles only", "dept": "Police (crowd)"},
    {"id": "holding", "name": "Holding areas", "where": "Pilgrims wait after IP; released in managed batches to the ghats",
     "rule": "Rail arrivals move holding area → pickup; restricted to designated ghats on peak days", "dept": "Mela Administration"},
    {"id": "ghat", "name": "Ghat zone", "where": "Queues, bathing, egress",
     "rule": "Alternate ghats carry spare capacity for redistribution / evacuation", "dept": "Ghat Management"},
]
# high-churn interfaces between consecutive stages (index of the left stage)
CHURN = {1: "OP and the shuttle corridors to IP – continuous, very high demand",
         3: "IP drop-off → pedestrian transition points – very high density and churn",
         4: "Holding areas, tent city and accommodation – repeated daily trips to the ghats"}


def _clean(inp):
    out = dict(DEFAULTS)
    for k, x in (inp or {}).items():
        if k in DEFAULTS and x is not None:
            lo, hi = LIMITS[k]
            out[k] = max(lo, min(hi, float(x)))
    return out


def compute(inp=None):
    p = _clean(inp)
    ns = p["rajahmundry_pct"] / 100
    routed = p["total_l"]  # snan-seeking pilgrims all reach a ghat; stay-home / emergency are counted outside this total
    road = max(routed - p["local_l"] - p["sadhugram_l"] - p["train_l"], 0.0)
    drop = road * p["dropoff_pct"] / 100
    via_park = road - drop
    ch = {
        "local": {"total": p["local_l"], "rajahmundry": p["local_l"] * ns, "kovvur": p["local_l"] * (1 - ns), "path": "Direct ghat load (walk-in)"},
        "sadhugram": {"total": p["sadhugram_l"], "rajahmundry": p["sadhugram_l"], "kovvur": 0.0, "path": "Direct ghat load at Gowthami Ghat"},
        "train": {"total": p["train_l"], "rajahmundry": p["train_l"] * ns, "kovvur": p["train_l"] * (1 - ns), "path": "Station → inner parking → ghat"},
        "road": {"total": road, "rajahmundry": via_park * ns, "kovvur": via_park * (1 - ns), "path": "Outer → inner parking",
                 "dropoff": drop, "dropoff_rajahmundry": drop * ns, "dropoff_kovvur": drop * (1 - ns)},
    }
    r = lambda x: round(x, 2)
    build = {}
    for node, key in (("Rajamahendravaram", "rajahmundry"), ("Kovvur", "kovvur")):
        parts = [{"id": "road", "label": "Road via parking", "value": r(ch["road"][key])},
                 {"id": "local", "label": "Local population", "value": r(ch["local"][key])},
                 {"id": "sadhugram", "label": "Gowthami riverfront", "value": r(ch["sadhugram"][key])},
                 {"id": "train", "label": "Train", "value": r(ch["train"][key])},
                 {"id": "dropoff", "label": "Drop-off / walk", "value": r(ch["road"]["dropoff_" + key])}]
        tot = sum(x["value"] for x in parts)
        # Rajamahendravaram rail arrivals are picked up at inner parking; Kovvur rail arrivals walk from the station
        through = ch["road"][key] + (ch["train"][key] if key == "rajahmundry" else 0)
        build[node] = {"parts": parts, "total": r(tot), "via_parking": r(through), "via_parking_pct": round(through / tot * 100, 1) if tot else 0}
    scale = round(ch["road"]["rajahmundry"], 2) / BASE_ROAD_RAJAHMUNDRY_L
    cors = []
    for (cid, name, road_t, lanes, width, share, foot, veh, bus, car, tw, auto, brg, poc) in CORRIDORS:
        vv = veh * scale
        cors.append({"id": cid, "entry": name, "road": road_t, "lanes": lanes, "width_m": width, "share_pct": share,
                     "footfall": round(foot * scale), "vehicles": round(vv), "bus": round(bus * scale), "car": round(car * scale),
                     "two_wheeler": round(tw * scale), "auto": round(auto * scale), "per_lane": round(vv / lanes), "bearing": brg, "poc": poc})
    tot = {k: sum(c[k] for c in cors) for k in ("footfall", "vehicles", "bus", "car", "two_wheeler", "auto")}
    worst = max(cors, key=lambda c: c["per_lane"])
    return {
        "inputs": p, "defaults": DEFAULTS, "limits": LIMITS,
        "flow": {"total": r(p["total_l"]), "not_routed": {"stay_home": r(p["stay_home_l"]), "emergency": r(p["emergency_l"])},
                 "routed": r(routed), "channels": {k: {kk: (r(x) if isinstance(x, float) else x) for kk, x in c.items()} for k, c in ch.items()}},
        "build": build, "corridors": cors, "corridor_total": tot, "scale": round(scale, 3),
        "car_share_pct": round(tot["car"] / tot["vehicles"] * 100, 1) if tot["vehicles"] else 0,
        "worst_lane": {"entry": worst["entry"], "per_lane": worst["per_lane"]},
        "chain": CHAIN, "churn": CHURN,
    }


def live_chain(snap):
    """Live load at each access-chain stage on the POC corridor (from the corridor chain model)."""
    hold = snap["holding"]
    gh = snap["ghats"]
    hp = sum(h["people"] for h in hold.values())
    hc = sum(h["capacity"] for h in hold.values()) or 1
    gp = sum(g["people"] for g in gh.values())
    gc = sum(g["capacity"] for g in gh.values()) or 1
    sh = snap["shuttle"]
    return {
        "arrival": {"value": f"{snap['nh']['vehicles']:,} vehicles on the NH", "sub": f"queue {snap['nh']['queue_veh']:,} · {snap['nh']['queue_km']} km", "pct": None},
        "op": {"value": f"{snap['op']['total']:,} vehicles parked", "sub": f"{snap['op']['pilgrims_waiting']:,} pilgrims waiting to board", "pct": snap["op"]["pct"]},
        "shuttle": {"value": f"{sh['to_ip'] + sh['to_op']:,} of {sh['fleet']} buses running", "sub": f"{sh['pilgrims_on_board']:,} pilgrims on board", "pct": None},
        "ip": {"value": f"{snap['ip']['exiting']:,} leaving IP on foot", "sub": f"{snap['ip']['waiting_return']:,} waiting for a return shuttle", "pct": None},
        "holding": {"value": f"{hp:,} waiting", "sub": f"{len(hold)} areas", "pct": round(hp / hc * 100, 1)},
        "ghat": {"value": f"{gp:,} on the ghats", "sub": f"{len(gh)} ghats", "pct": round(gp / gc * 100, 1)},
    }
