"""Synthetic (SIM) twin generator.

Creates a plausible, deterministic dataset for AOI-1 (Pushkar Ghat / Godavari ghats) and AOI-2
(Kovvur / Gopadhala Ghat) in the agreed data model: zones, walkable area, steps, buildings,
walking + vehicle network, gates, cameras (with 2D viewshed), PA, VMS, facilities, teams,
parking, corridors, queue segments, procession routes, calendar, rules, playbooks, settings,
temporary assets and environmental samples. Every generated record carries source="SIM".
Geometry is approximate and only for demonstration; replace with GPMA / survey data.
"""
import math
import random
from datetime import timedelta

import numpy as np
from shapely.geometry import Polygon, LineString, Point, box
from shapely.affinity import rotate, translate
from shapely.ops import unary_union
from shapely.strtree import STRtree

import os

from . import db, realgeo
from .config import SIM_START, RANDOM_SEED
from .geo import gj, from_gj, kovvur_xy, sector, bearing
from .config import sim_date

# ---------------------------------------------------------------- river frame (AOI-1)
CENTER = LineString([(-1100, -200), (-600, -110), (-300, -40), (0, 0), (300, 40), (600, 130), (1100, 240)])
S0 = CENTER.project(Point(0, 0))
RIVER_HALF = 35.0


def P(s, d):
    """Point at along-river distance s (m, 0 = Pushkar Ghat) and signed offset d (m, + = north bank)."""
    a = CENTER.interpolate(S0 + s - 1)
    b = CENTER.interpolate(S0 + s + 1)
    dx, dy = b.x - a.x, b.y - a.y
    L = math.hypot(dx, dy) or 1
    c = CENTER.interpolate(S0 + s)
    return (c.x - dy / L * d, c.y + dx / L * d)


def tangent_deg(s):
    a = CENTER.interpolate(S0 + s - 1)
    b = CENTER.interpolate(S0 + s + 1)
    return math.degrees(math.atan2(b.y - a.y, b.x - a.x))


def bank_poly(s0, s1, d0, d1, step=10):
    n = max(2, int(abs(s1 - s0) / step) + 1)
    ss = np.linspace(s0, s1, n)
    pts = [P(s, d0) for s in ss] + [P(s, d1) for s in ss[::-1]]
    return Polygon(pts).buffer(0)


def rect(cx, cy, w, h, ang=0.0):
    r = box(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    return rotate(r, ang, origin=(cx, cy)) if ang else r


def doc_geom(g):
    return gj(g)


def use_real_geometry():
    """Real OSM / Overture base by default; PDT_GEOMETRY=synthetic restores the fully synthetic demo frame."""
    return os.environ.get("PDT_GEOMETRY", "real").lower() != "synthetic" and realgeo.available()


# ---------------------------------------------------------------- main
def build(rng=None):
    rng = rng or random.Random(RANDOM_SEED)
    out = {k: [] for k in ["calibrations", "zones", "layers", "cameras", "gates", "pa", "vms", "facilities", "teams", "vehicles",
                           "parking", "corridors", "queue_segments", "procession_routes", "calendar", "rules",
                           "playbooks", "settings", "temp_assets", "users", "env_data", "network",
                           "darshan_slots", "scenarios", "routing_table", "message_templates"]}
    TX, TY = kovvur_xy()

    # ------------------------------------------------------------ water, steps, zones
    zdefs = [
        # id, name, type, owner, parent, (s0,s1,d0,d1), base peak density (p/m2)
        ("Z-PG", "Pushkar Ghat", "ghat", "Police", "S-KOTAGUMMAM", (-80, 80, 35, 85), 1.75),
        ("Z-MK", "Markandeya Ghat", "ghat", "Police", "S-KOTAGUMMAM", (80, 220, 35, 85), 1.40),
        ("Z-PD", "Padmavathi Ghat", "ghat", "Police", "S-KOTAGUMMAM", (-220, -80, 35, 85), 1.25),
        ("Z-LR", "Lanchila Revu", "ghat", "Police", "S-KOTAGUMMAM", (-380, -230, 35, 85), 0.95),
        ("Z-KT", "Kotilingala Ghat (alternate)", "ghat", "Police", "S-INNESPETA", (380, 560, 35, 85), 0.55),
        ("Z-VG", "Venugopala Swamy Ghat", "ghat", "Police", "S-NORTH", (-150, 50, -35, -85), 1.30),
        ("Z-KB", "Kalabhairava Ghat", "ghat", "Police", "S-NORTH", (50, 250, -35, -85), 1.00),
        ("Z-PE", "Pushkar Ghat Entry Plaza", "plaza", "Police", "S-KOTAGUMMAM", (-80, 80, 85, 135), 1.50),
        ("Z-MT", "Markandeya Temple Approach", "sector", "Mela Admin", "S-KOTAGUMMAM", (-60, 120, 180, 250), 1.05),
        ("Z-KO", "Kotagummam Sector", "sector", "Mela Admin", "S-KOTAGUMMAM", (-300, -80, 85, 300), 0.75),
        ("Z-MR", "Main Road Sector", "sector", "Mela Admin", "S-INNESPETA", (220, 560, 85, 220), 0.60),
        ("Z-NB", "North Riverfront Sector", "sector", "Mela Admin", "S-NORTH", (-200, 250, -85, -220), 0.70),
        ("H-1", "Holding Area H-1 (Padmavathi riverfront)", "holding", "Police", "S-INNESPETA", (230, 370, 38, 82), 0.0),
        ("H-2", "Holding Area H-2 (Kotilingala)", "holding", "Police", "S-NORTH", (280, 450, -40, -120), 0.0),
        # POC corridor – Gowthami riverfront (Innespeta): ghats, holding areas, sector (indicative until the issued KML is loaded)
        ("Z-SR", "Saraswathi Ghat", "ghat", "Police", "S-GOWTHAMI", (600, 740, 35, 85), 1.10),
        ("Z-AY", "Ayyappa Ghat", "ghat", "Police", "S-GOWTHAMI", (760, 900, 35, 85), 1.10),
        ("Z-GW", "Gowthami Ghat", "ghat", "Police", "S-GOWTHAMI", (920, 1120, 35, 90), 1.20),
        ("HA-S1", "Holding Area S1 (Saraswathi riverfront)", "holding", "Police", "S-GOWTHAMI", (600, 900, 95, 170), 0.0),
        ("HA-S2", "Holding Area S2 (River Bay / ISKCON)", "holding", "Police", "S-GOWTHAMI", (920, 1120, 100, 180), 0.0),
        ("HA-S3", "Holding Area S3 (Godavari Bridge riverfront)", "holding", "Police", "S-GOWTHAMI", (600, 850, -40, -140), 0.0),
        ("Z-GS", "Gowthami – ISKCON Sector", "sector", "Mela Admin", "S-GOWTHAMI", (600, 1120, 180, 320), 0.55),
    ]
    tdefs = [
        ("Z-GK", "Goshpada Kshetram Precinct", "temple", "Temple Trust", "S-KOVVUR", (0, 0, 120, 100), 1.55),
        ("Z-GQ", "Darshan Queue Complex", "queue", "Temple Trust", "S-KOVVUR", (0, -120, 160, 80), 2.0),
        ("Z-GD", "Gopadhala Pushkar Ghat", "ghat", "Police", "S-KOVVUR", (-150, 60, 70, 70), 1.35),
        ("Z-KV", "Kovvur Main Road Sector", "sector", "Mela Admin", "S-KOVVUR", (-30, 140, 260, 60), 0.85),
        ("H-K1", "Holding Area H-K1", "holding", "Police", "S-KOVVUR", (180, -60, 80, 80), 0.0),
    ]
    meta = {d[0]: (d[1], d[2], d[3], d[4], "AOI-1", d[6]) for d in zdefs} | {d[0]: (d[1], d[2], d[3], d[4], "AOI-2", d[6]) for d in tdefs}
    G = realgeo.geometry(meta, rng) if use_real_geometry() else None
    if G is not None:                  # real base (OSM / Overture) with indicative zones on the real banks
        water, zones, steps, danger, tiers = G["water"], G["zones"], G["steps"], G["danger"], G["tiers"]
        nodes, edges, net_union = G["nodes"], G["edges"], G["net_union"]
        kund = next(w["geom"] for w in water if w["id"] == "W-GOPADHALA")
        TX, TY = G["temple_xy"]
    else:
        river = CENTER.buffer(RIVER_HALF, cap_style=2)
        kund = rect(TX - 150, TY + 60, 30, 30)  # Gopadhala Ghat kund water
        water = [{"id": "W-GODAVARI", "name": "Godavari river", "aoi": "AOI-1", "geom": river},
                 {"id": "W-GOPADHALA", "name": "Gopadhala Pushkar Ghat", "aoi": "AOI-2", "geom": kund}]

        zones = []
        for zid, name, ztype, owner, parent, (s0, s1, d0, d1), peak in zdefs:
            g = bank_poly(s0, s1, d0, d1)
            zones.append(dict(id=zid, name=name, type=ztype, owner_dept=owner, parent=parent, aoi="AOI-1",
                              geom=g, base_peak=peak, s_range=(s0, s1), d_range=(d0, d1)))
        for zid, name, ztype, owner, parent, (cx, cy, w, h), peak in tdefs:
            zones.append(dict(id=zid, name=name, type=ztype, owner_dept=owner, parent=parent, aoi="AOI-2",
                              geom=rect(TX + cx, TY + cy, w, h), base_peak=peak))

        # steps (ghat stairs at the water edge) and danger strip
        steps, danger, tiers = [], [], []
        for z in zones:
            if z["type"] != "ghat":
                continue
            if z["aoi"] == "AOI-1":
                s0, s1 = z["s_range"]
                sign = 1 if z["d_range"][0] > 0 else -1
                st = bank_poly(s0, s1, sign * 35, sign * 47)
                dg = bank_poly(s0, s1, sign * 35, sign * 39)
            else:
                st = kund.buffer(10, join_style=2).difference(kund)
                dg = kund.buffer(3, join_style=2).difference(kund)
            steps.append({"id": "ST-" + z["id"][2:], "zone_id": z["id"], "geom": st, "tread_m": 0.45, "riser_m": 0.18,
                          "step_count": 26, "usable_factor": 0.8})
            danger.append({"id": "DG-" + z["id"][2:], "zone_id": z["id"], "geom": dg})
            # water-level layer: each 1 m step tier mapped to its elevation on the gauge datum (SIM until LoD3 / DTM)
            for k in range(12 if z["aoi"] == "AOI-1" else 10):
                if z["aoi"] == "AOI-1":
                    tg = bank_poly(s0, s1, sign * (35 + k), sign * (36 + k))
                else:
                    tg = kund.buffer(k + 1, join_style=2).difference(kund.buffer(k, join_style=2))
                tiers.append({"id": f"TR-{z['id'][2:]}-{k:02d}", "zone_id": z["id"], "tier": k, "geom": tg,
                              "elevation_m": round(3.25 + 0.30 * k, 2)})

        # ------------------------------------------------------------ walking / vehicle network
        nodes, edges = {}, []

        def add_node(nid, xy, aoi):
            nodes[nid] = {"id": nid, "x": round(xy[0], 2), "y": round(xy[1], 2), "aoi": aoi}

        lanes = {40: (8, False), 110: (6, False), 170: (4, False), 260: (12, True), 380: (5, False), 520: (15, True)}
        s_vals = list(range(-900, 901, 100))
        for side in (1, -1):
            for d, (w, veh) in lanes.items():
                for s in s_vals:
                    add_node(f"A{'N' if side > 0 else 'S'}_{s}_{d}", P(s, side * d), "AOI-1")

        def add_edge(a, b, width, vehicle, name, kind="lane", pedestrian=True):
            na, nb = nodes[a], nodes[b]
            L = math.hypot(na["x"] - nb["x"], na["y"] - nb["y"])
            edges.append({"id": f"E{len(edges) + 1}", "a": a, "b": b, "length": round(L, 1), "width": width,
                          "vehicle": vehicle, "pedestrian": pedestrian, "name": name, "kind": kind,
                          "free_speed_kmh": 35 if width >= 15 else (25 if vehicle else 0)})

        lane_names = {40: "Ghat promenade", 110: "Ghat lane", 170: "Inner lane", 260: "Innespeta / Kotagummam Road",
                      380: "Back lane", 520: "Outer ring road"}
        for side, tag in ((1, "N"), (-1, "S")):
            for d, (w, veh) in lanes.items():
                for i in range(len(s_vals) - 1):
                    add_edge(f"A{tag}_{s_vals[i]}_{d}", f"A{tag}_{s_vals[i + 1]}_{d}", w, veh,
                             f"{lane_names[d]} ({'north' if side > 0 else 'south'})", "road" if veh else "lane")
            ds = sorted(lanes)
            for s in s_vals:
                vehicle_cross = s % 300 == 0
                for j in range(len(ds) - 1):
                    veh = vehicle_cross and ds[j] >= 110
                    add_edge(f"A{tag}_{s}_{ds[j]}", f"A{tag}_{s}_{ds[j + 1]}", 10 if veh else 5, veh,
                             f"Cross street s{s} ({tag})", "road" if veh else "lane")
        add_edge("AN_-100_40", "AS_-100_40", 6, False, "Pushkar Ghat footbridge", "bridge")
        add_edge("AN_400_110", "AS_400_110", 12, True, "Arch bridgebai Godavari Bridge gauge bridge", "bridge")
        add_edge("AN_-600_110", "AS_-600_110", 12, True, "Old Godavari bridge", "bridge")
        # AOI-2 grid
        xs = [-300, -240, -180, -120, -60, 0, 60, 120, 180, 240, 300]
        ys = [-200, -150, -100, -60, 0, 60, 95, 140, 200]
        for x in xs:
            for y in ys:
                if (x, y) == (0, 0):
                    continue  # temple sanctum
                add_node(f"T_{x}_{y}", (TX + x, TY + y), "AOI-2")
        for y in ys:
            for i in range(len(xs) - 1):
                a, b = f"T_{xs[i]}_{y}", f"T_{xs[i + 1]}_{y}"
                if a in nodes and b in nodes:
                    veh = y in (140, -200)
                    add_edge(a, b, 10 if veh else 4, veh, "Kovvur main road" if y == 140 else f"Kovvur lane y{y}",
                             "road" if veh else "lane")
        for x in xs:
            for i in range(len(ys) - 1):
                a, b = f"T_{x}_{ys[i]}", f"T_{x}_{ys[i + 1]}"
                if a in nodes and b in nodes:
                    veh = x in (-300, 300)
                    add_edge(a, b, 10 if veh else 4, veh, f"Kovvur cross lane x{x}", "road" if veh else "lane")
        add_edge("T_300_140", "AS_-900_520", 14, True, "Rajamahendravaram–Kovvur road-cum-rail bridge", "highway", pedestrian=False)
        edges[-1]["length"] = 28000.0

        # assign zone to edges
        for e in edges:
            na, nb = nodes[e["a"]], nodes[e["b"]]
            mid = Point((na["x"] + nb["x"]) / 2, (na["y"] + nb["y"]) / 2)
            e["zone_id"] = next((z["id"] for z in zones if z["geom"].buffer(1).contains(mid)), None)

        edge_lines = [LineString([(nodes[e["a"]]["x"], nodes[e["a"]]["y"]), (nodes[e["b"]]["x"], nodes[e["b"]]["y"])])
                      .buffer(e["width"] / 2 + 3) for e in edges if e["kind"] != "highway"]
        net_union = unary_union(edge_lines)

    # ------------------------------------------------------------ parking
    if G is not None:
        parking = G["parking"]
    else:
        pdefs = [("P1", "Innespeta Parking", (700, 600), "AN_700_520"), ("P2", "Kotagummam Parking", (-700, 600), "AN_-700_520"),
                 ("P3", "Gokavaram Road Parking", (0, -600), "AS_0_520"), ("P4", "Kotipalli Road Parking", (-500, -600), "AS_-500_520"),
                 ("P5", "Kakinada Road Parking", (600, -600), "AS_600_520")]
        parking = []
        for pid, name, (s, d), node in pdefs:
            x, y = P(s, d)
            g = rect(x, y, 110, 70, tangent_deg(s))
            parking.append({"id": pid, "name": name, "aoi": "AOI-1", "geom": g, "capacity": int(g.area / 22), "node": node})
        g = rect(TX + 240, TY + 175, 80, 40)
        parking.append({"id": "P-T1", "name": "Kovvur Bus Stand Parking", "aoi": "AOI-2", "geom": g,
                        "capacity": int(g.area / 22), "node": "T_240_200"})
    park_union = unary_union([p["geom"].buffer(4) for p in parking])

    # ------------------------------------------------------------ buildings
    if G is not None:
        buildings = G["buildings"]
    else:
        buildings = []
        special = [("B-MARKANDEYA", "Markandeya Temple", P(25, 315), 32, 48, 26, "temple", tangent_deg(25)),
                   ("B-ISKCON", "ISKCON Temple", P(-300, 135), 14, 18, 14, "temple", tangent_deg(-300)),
                   ("B-VENUGOPALA", "Venugopala Swamy Temple", P(-50, -140), 14, 16, 15, "temple", tangent_deg(-50)),
                   ("B-GOSHPADA", "Goshpada Kshetram Temple", (TX, TY), 36, 36, 30, "temple", 0)]
        for bid, name, (x, y), w, h, ht, use, ang in special:
            g = rect(x, y, w, h, ang)
            buildings.append({"id": bid, "name": name, "geom": g, "height_m": ht, "floors": 1, "use": use, "lod": 2})
        zone_block = unary_union([z["geom"] for z in zones if z["type"] in ("ghat", "plaza", "holding", "queue", "temple")])
        placed = unary_union([b["geom"] for b in buildings])
        attempts = 0
        while attempts < 2600 and len(buildings) < 420:
            attempts += 1
            if attempts % 3 == 0:
                x, y = TX + rng.uniform(-320, 320), TY + rng.uniform(-230, 230)
                ang = 0
            else:
                s = rng.uniform(-980, 980)
                d = rng.choice([1, -1]) * rng.uniform(55, 660)
                x, y = P(s, d)
                ang = tangent_deg(s)
            w, h = rng.uniform(10, 28), rng.uniform(9, 20)
            g = rect(x, y, w, h, ang + rng.uniform(-6, 6))
            if g.intersects(river) or g.intersects(net_union) or g.intersects(zone_block) or g.intersects(park_union) \
                    or g.buffer(2).intersects(placed) or g.intersects(kund.buffer(15)):
                continue
            floors = rng.choice([1, 2, 2, 3, 3, 4, 5, 6])
            buildings.append({"id": f"B-{len(buildings) + 1:04d}", "name": None, "geom": g,
                              "height_m": round(floors * 3.3 + rng.uniform(0, 2), 1), "floors": floors,
                              "use": rng.choice(["residential", "residential", "commercial", "mixed", "dharmashala"]), "lod": 1})
            placed = placed.union(g)
    btree = STRtree([b["geom"] for b in buildings])

    # obstructions: stalls inside zones (temporary) + buildings inside sector zones
    obstructions = []
    for z in zones:
        if z["type"] in ("holding",):
            continue
        n_st = 3 if z["type"] in ("ghat", "plaza", "sector") else 2
        minx, miny, maxx, maxy = z["geom"].bounds
        tries = 0
        while n_st > 0 and tries < 60:
            tries += 1
            c = Point(rng.uniform(minx, maxx), rng.uniform(miny, maxy))
            g = rect(c.x, c.y, rng.uniform(3, 6), rng.uniform(2.5, 4), rng.uniform(0, 90))
            st = next((s["geom"] for s in steps if s["zone_id"] == z["id"]), None)
            if z["geom"].contains(g) and (st is None or not st.intersects(g)):
                obstructions.append({"id": f"OB-{len(obstructions) + 1:03d}", "zone_id": z["id"], "kind": "stall",
                                     "geom": g, "valid_from": sim_date("2027-07-15"), "valid_to": sim_date("2027-09-30")})
                n_st -= 1

    # ------------------------------------------------------------ walkable area & net area (P-01)
    for z in zones:
        g = z["geom"]
        blocked = [w["geom"] for w in water] + [o["geom"] for o in obstructions if o["zone_id"] == z["id"]]
        blocked += [b for b in btree.geometries.take(btree.query(g))]
        st = [s for s in steps if s["zone_id"] == z["id"]]
        flat = g.difference(unary_union(blocked)) if blocked else g
        step_area = 0.0
        for s in st:
            sg = s["geom"].intersection(g)
            flat = flat.difference(sg)
            step_area += sg.area * s["usable_factor"]
        z["walkable"] = flat
        z["net_area_m2"] = round(flat.area, 1)
        z["step_area_m2"] = round(step_area, 1)
        z["gross_area_m2"] = round(g.area, 1)

    # ------------------------------------------------------------ gates
    if G is not None:
        gates = G["gates"]
    else:
        gdefs = [("G-01", "Padmavathi Ghat Gate", P(-150, 85), "Z-PD", 8), ("G-02", "Pushkar Ghat Gate 2", P(0, 85), "Z-PG", 10),
                 ("G-03", "Markandeya Ghat Gate", P(150, 85), "Z-MK", 8), ("G-04", "Kotilingala Ghat Gate", P(470, 85), "Z-KT", 12),
                 ("G-05", "Venugopala Swamy Gate", P(-50, -85), "Z-VG", 8), ("G-06", "Kalabhairava Gate", P(150, -85), "Z-KB", 8),
                 ("G-07", "Pushkar Ghat Plaza North Gate", P(0, 135), "Z-PE", 12),
                 ("G-T1", "Kovvur East Gate", (TX + 60, TY), "Z-GK", 6),
                 ("G-T2", "Darshan Queue Entry", (TX - 80, TY - 150), "Z-GQ", 4),
                 ("G-T3", "Gopadhala Ghat Gate", (TX - 150, TY + 95), "Z-GD", 6),
                 ("G-08", "Saraswathi Ghat Gate", P(670, 85), "Z-SR", 10), ("G-09", "Ayyappa Ghat Gate", P(830, 85), "Z-AY", 10),
                 ("G-10", "Gowthami Ghat Gate", P(1020, 90), "Z-GW", 12), ("G-H1", "Holding S1 release gate", P(750, 95), "HA-S1", 12),
                 ("G-H2", "Holding S2 release gate", P(1020, 100), "HA-S2", 12), ("G-H3", "Holding S3 release gate", P(720, -40), "HA-S3", 10)]
        gates = []
        for gid, name, (x, y), zid, w in gdefs:
            gates.append({"id": gid, "name": name, "geom": Point(x, y), "zone_id": zid, "clear_width_m": w,
                          "max_flow_pps": round(w * 1.3, 1), "status": "Open", "node": None})

    # ------------------------------------------------------------ cameras (with 2D viewshed against buildings)
    def viewshed(x, y, az, fov, rngm, step=3):
        pts = [(x, y)]
        cands = btree.geometries.take(btree.query(Point(x, y).buffer(rngm)))
        for k in range(int(fov / step) + 1):
            a = math.radians(az - fov / 2 + k * step)
            ex, ey = x + rngm * math.sin(a), y + rngm * math.cos(a)
            ray = LineString([(x, y), (ex, ey)])
            dist = rngm
            for b in cands:
                if b.contains(Point(x, y)):
                    continue
                inter = ray.intersection(b)
                if not inter.is_empty:
                    dist = min(dist, Point(x, y).distance(inter))
            pts.append((x + dist * math.sin(a), y + dist * math.cos(a)))
        return Polygon(pts).buffer(0)

    from .services import calibration as calib
    cameras = []
    for z in zones:
        if z["type"] == "holding":
            n = 1
        else:
            n = max(2, round(z["gross_area_m2"] / (850 if z["type"] in ("ghat", "plaza", "temple", "queue") else 2300)))
            if z["type"] == "sector":
                n = min(n, 10)                       # large real sectors: street cameras, not blanket coverage
        parts = sorted([g for g in getattr(z["geom"], "geoms", [z["geom"]]) if g.area > 1200], key=lambda g: -g.area) or \
            [max(getattr(z["geom"], "geoms", [z["geom"]]), key=lambda g: g.area)]
        for k in range(n):
            part = parts[k % len(parts)]                    # multi-part zones (both banks): cameras on every part
            ring, c = part.exterior, part.centroid
            kk, nn = k // len(parts), -(-n // len(parts))
            pt = ring.interpolate((kk + rng.uniform(0.15, 0.85)) / nn, normalized=True)
            az = (bearing(pt.x, pt.y, c.x, c.y) + rng.uniform(-25, 25)) % 360
            fov = rng.choice([60, 70, 80, 90])
            rngm = 60 if z["type"] in ("ghat", "plaza", "queue", "temple") else 75
            cam_id = f"CAM-{z['id'].split('-')[1]}-{k + 1:02d}"
            ctype = rng.choice(["fixed", "fixed", "PTZ"])
            cameras.append({"id": cam_id, "name": f"{z['name']} cam {k + 1}", "zone_id": z["id"], "aoi": z["aoi"],
                            "x": pt.x, "y": pt.y, "height_m": rng.choice([6, 8, 9, 10, 12]), "azimuth": round(az, 1),
                            "tilt_deg": rng.choice([15, 18, 20, 25]), "fov_deg": fov, "vfov_deg": round(fov * 9 / 16, 1),
                            "resolution_px": 2560 if ctype == "PTZ" else 1920, "range_m": rngm, "counting_range_m": 40,
                            "type": ctype, "status": "online", "planned": False, "presets": ["P1"] if ctype == "PTZ" else [],
                            "on_preset": True,
                            "priority": z["id"] in ("Z-PG", "Z-PE", "Z-MK", "Z-VG", "Z-GK", "Z-GQ", "Z-GD", "Z-KT")})
    # road cameras for vehicle / traffic events
    road_sites = G["road_cams"] if G is not None else [
        {"x": P(s_, d)[0], "y": P(s_, d)[1], "azimuth": round((tangent_deg(s_) * -1 + 90) % 360, 1)}
        for s_, d in [(0, 260), (-600, 260), (600, 260), (0, -260), (400, 110), (-900, 520)]]
    for k, rs in enumerate(road_sites):
        x, y = rs["x"], rs["y"]
        cameras.append({"id": f"CAM-RD-{k + 1:02d}", "name": f"Road camera {k + 1}", "zone_id": None, "aoi": "AOI-1",
                        "x": x, "y": y, "height_m": 10, "azimuth": rs["azimuth"], "tilt_deg": 20,
                        "fov_deg": 60, "vfov_deg": 34, "resolution_px": 1920, "range_m": 80, "counting_range_m": 35, "type": "ANPR",
                        "status": "online", "planned": False, "presets": [], "on_preset": True, "priority": False})
    calibrations = []
    walk_all = unary_union([z["walkable"] for z in zones] + [st["geom"] for st in steps])   # flat ground + ghat steps
    pending = {"CAM-KO-03", "CAM-NB-05"}           # demo: cameras still awaiting enough control points (P-09)
    for i, cam in enumerate(cameras):
        cam["video_system_id"] = f"ICCC-RJY-{i + 1:04d}" if cam["aoi"] == "AOI-1" else f"ICCC-KVR-{i + 1:04d}"
        cam["survey"] = {"position_src": "SIM (marked from imagery)", "height_src": "SIM", "azimuth_src": "SIM", "surveyed": sim_date("2027-07-20")}
        vs = viewshed(cam["x"], cam["y"], cam["azimuth"], cam["fov_deg"], cam["range_m"])
        cam["coverage"] = vs                                     # UC-03 planning only
        cam["_x"], cam["_y"] = cam["x"], cam["y"]
        walk = walk_all if cam["zone_id"] else net_union
        gcps = calib.synthetic_gcps(cam, n=4 if cam["id"] in pending else 8, rnd=random.Random(1000 + i), outlier=(i % 17 == 5))
        v1 = calib.build_version(cam, gcps, walk, 1, "seed (R7 survey, SIM)", status="Approved")
        if v1["accepted"]:
            v1["status"] = "Approved"
            v1["approved_by"] = "admin (seed)"
        cal = {"id": cam["id"], "versions": [v1], "active_version": 1 if v1["accepted"] else None}
        calibrations.append(cal)
        mon = from_gj(v1["monitored"]).buffer(0) if v1.get("monitored") else Polygon()
        cam["calib_status"] = "Calibrated" if v1["accepted"] else "Pending calibration"
        cam["monitored"] = mon if v1["accepted"] else Polygon()
        cam["monitored_area_m2"] = round(cam["monitored"].area, 1)
        cam["zones_seen"] = [z["id"] for z in zones if not cam["monitored"].is_empty and cam["monitored"].intersection(z["geom"]).area > 20]
        cam["homography_ref"] = f"calibration/{cam['id']}/v1"
        cam["source"] = "SIM"
        cam.pop("_x", None)
        cam.pop("_y", None)

    # ------------------------------------------------------------ PA / VMS
    if G is not None:
        pa, vms = G["pa"], G["vms"]
    else:
        pa = []
        pa_spots = [(-300, 70), (-150, 70), (0, 70), (150, 70), (470, 70), (-50, -70), (150, -70), (0, 120),
                    (30, 215), (-200, 200), (350, 150), (0, -160), (300, 60)]
        for k, (s, d) in enumerate(pa_spots):
            x, y = P(s, d)
            pa.append({"id": f"PA-{k + 1:02d}", "name": f"Speaker {k + 1}", "geom": Point(x, y), "db_1m": rng.choice([112, 115, 118, 120]),
                       "height_m": 6, "aoi": "AOI-1", "status": "existing"})
        for k, (x, y) in enumerate([(0, -60), (-150, 100), (60, 140), (0, -160)]):
            pa.append({"id": f"PA-T{k + 1}", "name": f"Kovvur speaker {k + 1}", "geom": Point(TX + x, TY + y),
                       "db_1m": 115, "height_m": 6, "aoi": "AOI-2", "status": "existing"})
        vms = []
        for k, (s, d, name) in enumerate([(-900, 520, "Kotagummam entry VMS"), (900, 520, "Innespeta entry VMS"),
                                          (0, 260, "Pushkar Ghat approach VMS"), (0, -520, "Gokavaram Road VMS"),
                                          (400, 110, "Arch bridge VMS"), (-600, -260, "Old Godavari bridge VMS")]):
            x, y = P(s, d)
            vms.append({"id": f"VMS-{k + 1:02d}", "name": name, "geom": Point(x, y), "aoi": "AOI-1", "message": "",
                        "zones_served": []})
        vms.append({"id": "VMS-T1", "name": "Kovvur main road VMS", "geom": Point(TX + 240, TY + 140), "aoi": "AOI-2",
                    "message": "", "zones_served": []})

    # ------------------------------------------------------------ facilities, teams, vehicles
    if G is not None:
        facilities = G["facilities"]
    else:
        fdefs = [("MP-1", "Medical Post 1 (Pushkar Ghat)", "medical_post", P(-40, 145)), ("MP-2", "Medical Post 2 (Venugopala Swamy)", "medical_post", P(0, -150)),
                 ("MP-3", "Medical Post 3 (Kotilingala)", "medical_post", P(470, 140)), ("MP-4", "Medical Post 4 (Kotagummam)", "medical_post", P(-250, 180)),
                 ("MP-T1", "Medical Post Kovvur", "medical_post", (TX + 60, TY + 75)),
                 ("HD-1", "Help Desk 1 (Pushkar Ghat)", "help_desk", P(60, 145)), ("HD-2", "Help Desk 2 (South bank)", "help_desk", P(-150, -150)),
                 ("HD-T1", "Help Desk Kovvur", "help_desk", (TX - 60, TY + 75)),
                 ("PP-1", "Police Post Kotagummam", "police_post", P(-100, 160)), ("PP-2", "Police Post Kotilingala", "police_post", P(300, -150)),
                 ("PP-T1", "Police Post Kovvur", "police_post", (TX + 120, TY + 100)),
                 ("HOSP-1", "District Hospital, Rajamahendravaram", "hospital", P(300, -560)), ("HOSP-2", "Area Hospital Kovvur", "hospital", (TX + 300, TY - 200))]
        facilities = []
        for fid, name, ftype, (x, y) in fdefs:
            facilities.append({"id": fid, "name": name, "type": ftype, "geom": Point(x, y),
                               "aoi": "AOI-2" if name.find("Kovvur") >= 0 else "AOI-1", "staffing": rng.randint(4, 12),
                               "contact": f"+91-98{rng.randint(10000000, 99999999)}", "load_pct": 0})
        for k in range(8):
            s = rng.choice([-350, -200, -100, 100, 300, 450, -50, 200])
            x, y = P(s + rng.uniform(-30, 30), rng.choice([1, -1]) * rng.uniform(140, 170))
            facilities.append({"id": f"TL-{k + 1}", "name": f"Toilet block {k + 1}", "type": "toilet", "geom": Point(x, y),
                               "aoi": "AOI-1", "staffing": 2, "contact": "", "load_pct": 0})
            x, y = P(s + rng.uniform(-40, 40), rng.choice([1, -1]) * rng.uniform(100, 120))
            facilities.append({"id": f"WP-{k + 1}", "name": f"Water point {k + 1}", "type": "water_point", "geom": Point(x, y),
                               "aoi": "AOI-1", "staffing": 1, "contact": "", "load_pct": 0})

    tdefs2 = [("QRT-1", "QRT 1", "QRT", "Police", P(-100, 170)), ("QRT-2", "QRT 2", "QRT", "Police", P(200, 110)),
              ("QRT-3", "QRT 3", "QRT", "Police", P(-50, -110)), ("QRT-4", "QRT 4", "QRT", "Police", (TX + 60, TY + 140)),
              ("POL-1", "Police team 1", "Police", "Police", P(-60, 110)), ("POL-2", "Police team 2", "Police", "Police", P(60, 110)),
              ("POL-3", "Police team 3", "Police", "Police", P(-200, 110)), ("POL-4", "Police team 4", "Police", "Police", P(450, 110)),
              ("POL-5", "Police team 5", "Police", "Police", P(100, -110)), ("POL-6", "Police team 6", "Police", "Police", (TX + 0, TY - 100)),
              ("VOL-1", "Volunteers 1", "Volunteer", "Mela Admin", P(-30, 40)), ("VOL-2", "Volunteers 2", "Volunteer", "Mela Admin", P(150, 40)),
              ("VOL-3", "Volunteers 3", "Volunteer", "Mela Admin", P(0, -40)), ("VOL-4", "Volunteers 4", "Volunteer", "Mela Admin", (TX - 120, TY + 60)),
              ("MED-1", "Medical team 1", "Medical", "Health", P(-40, 150)), ("MED-2", "Medical team 2", "Medical", "Health", P(0, -150)),
              ("MED-3", "Medical team 3", "Medical", "Health", P(470, 150)), ("MED-4", "Medical team T", "Medical", "Health", (TX + 60, TY + 80)),
              ("TRF-1", "Traffic police 1", "Traffic", "Traffic", P(0, 260)), ("TRF-2", "Traffic police 2", "Traffic", "Traffic", P(400, 520)),
              ("MUN-1", "Municipal crew 1", "Municipal", "Municipal", P(-200, 170))]
    teams = []
    for tid, name, ttype, dept, (x, y) in tdefs2:
        teams.append({"id": tid, "name": name, "type": ttype, "dept": dept, "x": x, "y": y,
                      "phone": f"+91-90{rng.randint(10000000, 99999999)}", "status": "available", "manual": False,
                      "aoi": "AOI-2" if tid in ("QRT-4", "POL-6", "VOL-4", "MED-4") else "AOI-1"})
        if G is not None:
            teams[-1]["x"], teams[-1]["y"] = G["team_xy"][tid]
    vehicles = []
    for vid, name, vtype, (x, y) in [("AMB-1", "108 Ambulance 1", "ambulance", P(0, 260)), ("AMB-2", "108 Ambulance 2", "ambulance", P(0, -260)),
                                     ("AMB-3", "108 Ambulance 3", "ambulance", P(600, 260)), ("AMB-T1", "108 Ambulance Kovvur", "ambulance", (TX + 240, TY + 140)),
                                     ("PCR-1", "Police PCR van 1", "police_vehicle", P(-300, 260)), ("PCR-2", "Police PCR van 2", "police_vehicle", P(300, -260))]:
        if G is not None:
            x, y = G["vehicle_xy"][vid]
        vehicles.append({"id": vid, "name": name, "type": vtype, "x": x, "y": y, "status": "available"})

    # ------------------------------------------------------------ corridors, queue segments, processions
    def node_line(ids):
        return LineString([(nodes[i]["x"], nodes[i]["y"]) for i in ids])
    corridors = G["corridors"] if G is not None else [
        {"id": "EC-1", "name": "Pushkar Ghat emergency corridor", "aoi": "AOI-1", "geom": node_line(["AN_0_260", "AN_0_170", "AN_0_110", "AN_0_40"]), "width_m": 3, "status": "Clear"},
        {"id": "EC-2", "name": "Venugopala Swamy emergency corridor", "aoi": "AOI-1", "geom": node_line(["AS_0_260", "AS_0_170", "AS_0_110", "AS_0_40"]), "width_m": 3, "status": "Clear"},
        {"id": "TC-1", "name": "Temple east corridor", "aoi": "AOI-2", "geom": node_line(["T_60_140", "T_60_95", "T_60_60", "T_60_0"]), "width_m": 3, "status": "Clear"},
        {"id": "TC-2", "name": "Gopadhala Ghat corridor", "aoi": "AOI-2", "geom": node_line(["T_-120_140", "T_-120_95", "T_-120_60"]), "width_m": 3, "status": "Clear"},
        {"id": "TC-3", "name": "Queue complex exit corridor", "aoi": "AOI-2", "geom": node_line(["T_120_-150", "T_120_-100", "T_120_-60", "T_120_0"]), "width_m": 3, "status": "Clear"},
    ]
    qpath = G["queue_path"] if G is not None else LineString([(TX - 75, TY - 150), (TX + 75, TY - 150), (TX + 75, TY - 130), (TX - 75, TY - 130), (TX - 75, TY - 110),
                        (TX + 75, TY - 110), (TX + 75, TY - 92), (TX, TY - 92), (TX, TY - 22)])
    queue_segments = []
    nseg = 8
    for k in range(nseg):
        from shapely.ops import substring
        seg = substring(qpath, k / nseg, (k + 1) / nseg, normalized=True)
        cap = int(seg.length * 2.0 * 2.5)
        queue_segments.append({"id": f"Q-{k + 1}", "name": f"Queue segment {k + 1}", "geom": seg, "capacity": cap,
                               "order": k + 1, "lane_width_m": 2.0})

    pr1 = LineString([P(900, 260), P(600, 260), P(300, 260), P(0, 260), P(0, 170), P(0, 110), P(0, 45)])
    pr2 = LineString([(TX + 300, TY + 140), (TX + 120, TY + 140), (TX - 120, TY + 140), (TX - 150, TY + 95)])
    if G is not None:
        pr1, pr2 = G["procession_lines"]
    procession_routes = [
        {"id": "PR-1", "name": "Innespeta → Pushkar Ghat Shahi route", "aoi": "AOI-1", "geom": pr1,
         "closure_edges": [], "akharas": ["Godavari Harathi procession", "Digambar Ani Sobha Yatra", "Nirvani Ani Sobha Yatra"]},
        {"id": "PR-2", "name": "Kovvur main road → Gopadhala Ghat", "aoi": "AOI-2", "geom": pr2,
         "closure_edges": [], "akharas": ["Markandeya Swamy utsavam", "Niranjani Sobha Yatra", "Mahanirvani Sobha Yatra"]},
    ]
    for pr in procession_routes:
        buf = pr["geom"].buffer(4)
        pr["closure_edges"] = [e["id"] for e in edges if e["kind"] != "highway" and (G is None or e["vehicle"] or e["kind"] == "bridge") and
                               LineString([(nodes[e["a"]]["x"], nodes[e["a"]]["y"]), (nodes[e["b"]]["x"], nodes[e["b"]]["y"])]).within(buf.buffer(2))]

    # snap gates & facilities to network nodes
    node_pts = {nid: Point(n["x"], n["y"]) for nid, n in nodes.items()}

    def nearest_node(pt, vehicle=False):
        best, bd = None, 1e18
        for nid, p in node_pts.items():
            if vehicle and not any(e["vehicle"] for e in edges if e["a"] == nid or e["b"] == nid):
                continue
            d = p.distance(pt)
            if d < bd:
                best, bd = nid, d
        return best
    for g in gates:
        g["node"] = nearest_node(g["geom"])
    # P-09 gate tripwires (ground + image coordinates) for VA line-crossing counts (IF-05)
    zgeo = {z["id"]: z["geom"] for z in zones}
    cam_by_id = {c["id"]: c for c in cameras}
    for g in gates:
        gp = g["geom"]
        zc = zgeo[g["zone_id"]].centroid
        b = math.atan2(zc.x - gp.x, zc.y - gp.y)                      # into-zone direction
        hw = g["clear_width_m"] / 2
        line = LineString([(gp.x - hw * math.cos(b), gp.y + hw * math.sin(b)), (gp.x + hw * math.cos(b), gp.y - hw * math.sin(b))])
        cands = [c for c in cameras if not c["monitored"].is_empty and c["monitored"].distance(gp) < 6]
        if not cands:
            cands = sorted([c for c in cameras if c.get("zone_id") == g["zone_id"] and not c["monitored"].is_empty],
                           key=lambda c: Point(c["x"], c["y"]).distance(gp))[:1]
        cam = cands[0] if cands else None
        g["tripwire"] = {"geometry": gj(line), "camera_id": cam["id"] if cam else None, "in_bearing": round(math.degrees(b) % 360, 1),
                         "px": calib.to_pixels(cam, line) if cam else [], "kind": "queue_exit" if g["zone_id"] == "Z-GQ" else "gate"}

    # ------------------------------------------------------------ settings, rules, playbooks
    settings = {
        "id": "settings",
        "mode": "peak",
        "day_profile": "shahi_snan",
        "density_bands": {
            "ghat": {"moderate": 2.0, "high": 3.0, "critical": 4.0},
            "plaza": {"moderate": 2.0, "high": 3.0, "critical": 4.0},
            "temple": {"moderate": 2.0, "high": 3.0, "critical": 4.0},
            "sector": {"moderate": 1.5, "high": 2.5, "critical": 3.5},
            "queue": {"moderate": 2.5, "high": 3.5, "critical": 4.5},
            "holding": {"moderate": 2.0, "high": 3.0, "critical": 4.0},
        },
        "bands_are_sample": True,
        "safe_density": {"ghat": 2.5, "plaza": 2.5, "temple": 2.5, "sector": 2.0, "queue": 3.0, "holding": 2.0},
        "safe_density_is_sample": True,
        "safe_density_steps": 1.8,
        "safe_density_bathing_front": 1.5,
        "bathing_front_width_m": 3.0,
        "usable_step_factor": 0.8,
        "dip_time_min": {"shahi_snan": 8, "parvani": 10, "normal": 12},
        "use_bands_pct": {"amber": 70, "orange": 90, "red": 100},
        "band_table": [
            {"level": "Normal", "colour": "Green", "hex": "#2ecc71", "density": "< 2.0", "capacity": "< 70 %", "risk": "0–39"},
            {"level": "Moderate", "colour": "Amber", "hex": "#f1c40f", "density": "2.0 – 3.0", "capacity": "70–90 %", "risk": "40–59"},
            {"level": "High", "colour": "Orange", "hex": "#e67e22", "density": "3.0 – 4.0", "capacity": "90–100 %", "risk": "60–74"},
            {"level": "Critical", "colour": "Red", "hex": "#e74c3c", "density": "≥ 4.0", "capacity": "> 100 %", "risk": "75–100"}],
        "fast_rise": {"pct": 50, "window_min": 10, "floor": "band:moderate"},
        "forecast": {"horizons": [30, 60, 90], "refresh_min": 5},
        "forecast_gate": {"max_mae": 0.35, "min_samples": 60, "passed": False, "passed_at": None, "approved_by": None},
        "coverage_floor_pct": 50,
        "calibration": {"min_points": 6, "max_err_m_at_30": 0.5, "counting_range_m": 40},
        "water_level": {"normal_m": 3.1, "tier_base_m": 3.25, "tier_step_m": 0.30, "source": "SIM hydrograph (D-10)"},
        "dori_ppm": {"Detect": 25, "Observe": 62, "Recognise": 125, "Identify": 250},
        "weidmann": {"v0": 1.34, "rho_max": 5.4, "gamma": 1.913, "steps_factor": 0.6},
        "pre_alert_min": 15,
        "live_weather": "auto",
        "dedup_seconds": 60,
        "stale_factor": 2,
        "autoclose_hold_min": 15,
        "escalation": {"Critical": {"ack": 1, "resolve": 10}, "High": {"ack": 2, "resolve": 15},
                       "Medium": {"ack": 5, "resolve": 30}, "Low": {"ack": 15, "resolve": 120}},
        "escalation_chain": [{"after_min": 2, "notify": "Zone in-charge (R3)"}, {"after_min": 5, "notify": "Control-room supervisor"}],
        "risk_weights": {"density": 1 / 7, "trend": 1 / 7, "traffic": 1 / 7, "weather": 1 / 7, "river": 1 / 7, "incidents": 1 / 7, "facility": 1 / 7},
        "risk_bands": {"red": 75, "orange": 60, "amber": 40},
        "route_closure_hours": 3,
        "missing_person": {"window_min": 60, "extend_min": 15, "next_cam_walk_min": [3, 4], "max_area_min": 45},
        "ai": {"interval_s": 30, "min_confidence": 0.6, "max_cameras": 8},
        "holding_suggest_pct": 90,
        "r3_timeout_min": 3,
        "river_danger_m": 4.5,
        "speed_density_curve": [[0, 1.34], [1, 1.04], [2, 0.65], [3, 0.33], [4, 0.16], [5, 0.04], [6, 0.03]],
        "auto_field": True,
        "language": "en",
    }
    rules = [
        dict(id="CR-01", name="Density above High band", type="threshold", metric="density", op=">=", value="band:high",
             scope={"zone_types": ["ghat", "plaza", "sector", "temple", "queue", "holding"]}, mode="all", min_duration_min=2,
             severity="High", owner="zone", playbook="PB-CROWD", active=True),
        dict(id="CR-02", name="Fast rise in crowd density", type="rise", metric="density", rise_pct=50, window_min=10,
             min_value="band:moderate", scope={"zone_types": ["ghat", "plaza", "temple", "sector"]}, mode="all", min_duration_min=2,
             severity="High", owner="zone", playbook="PB-CROWD", active=True),
        dict(id="CR-03", name="Bottleneck from direction of movement", type="threshold", metric="flow_conflict", op=">=", value=0.6,
             min_density="band:moderate", scope={"zone_types": ["ghat", "plaza", "sector"]}, mode="peak", min_duration_min=2,
             severity="Medium", owner="zone", playbook="PB-CROWD", active=True),
        dict(id="CR-04", name="Pre-alert: trend projects Red band", type="threshold", metric="minutes_to_critical", op="<=", value=15,
             scope={"zone_types": ["ghat", "plaza", "temple", "sector"]}, mode="all", min_duration_min=1,
             severity="Medium", owner="zone", playbook="PB-CROWD", active=True),
        dict(id="EV-01", name="Person fall / slip", type="event", event_type="fall", scope={}, mode="all", min_duration_min=0,
             severity="High", owner="Health", playbook="PB-MED", active=True, danger_zone_upgrade=True),
        dict(id="EV-02", name="Woman hailing / isolation", type="event", event_type="women_safety", scope={}, mode="all",
             min_duration_min=0, severity="Medium", owner="Police", playbook="PB-POLICE", active=True),
        dict(id="EV-03", name="Loitering in restricted area", type="event", event_type="loitering", scope={}, mode="all",
             min_duration_min=0, severity="Low", owner="Police", playbook="PB-POLICE", active=True),
        dict(id="EV-04", name="Abandoned object", type="event", event_type="abandoned_object", scope={}, mode="all",
             min_duration_min=0, severity="High", owner="Police", playbook="PB-ABANDONED", active=True),
        dict(id="EV-05", name="Watch-list match (restricted)", type="event", event_type="watchlist_match", scope={}, mode="all",
             min_duration_min=0, severity="High", owner="Police", playbook="PB-POLICE", active=True, restricted=True),
        dict(id="EV-06", name="Vehicle in pedestrian zone", type="event", event_type="vehicle_intrusion", scope={}, mode="all",
             min_duration_min=0, severity="Medium", owner="Traffic", playbook="PB-TRAFFIC", active=True),
        dict(id="EV-08", name="Weapon seen (religious items such as trishul exempt)", type="event", event_type="weapon", scope={}, mode="all",
             min_duration_min=0, severity="Critical", owner="Police", playbook="PB-POLICE", active=True),
        dict(id="EV-09", name="Traffic jam on approach road", type="event", event_type="traffic_jam", scope={}, mode="all",
             min_duration_min=0, severity="Medium", owner="Traffic", playbook="PB-TRAFFIC", active=True),
        dict(id="EV-07", name="Field report", type="event", event_type="field_report", scope={}, mode="all",
             min_duration_min=0, severity="Medium", owner="zone", playbook="PB-GENERIC", active=True),
        dict(id="Q-01", name="Queue segment overflow", type="threshold", metric="queue_pct", op=">=", value=100,
             scope={"aoi": "AOI-2"}, mode="all", min_duration_min=3, severity="High", owner="Temple Trust", playbook="PB-QUEUE", active=True),
        dict(id="CR-05", name="Hotspot above Critical in a camera view", type="threshold", metric="local_density", op=">=", value="band:critical",
             scope={"zone_types": ["ghat", "plaza", "sector", "temple", "queue", "holding"]}, mode="all", min_duration_min=1, severity="High",
             owner="zone", playbook="PB-CROWD", active=True),
        dict(id="FL-01", name="Flow reversal – people turning back", type="threshold", metric="flow_reversal", op="==", value=1,
             scope={"zone_types": ["ghat", "plaza", "temple", "queue"]}, mode="all", min_duration_min=1, severity="High",
             owner="zone", playbook="PB-CROWD", active=True),
        dict(id="Q-02", name="Queue full predicted", type="threshold", metric="queue_full_min", op="<=", value=10,
             scope={"aoi": "AOI-2"}, mode="all", min_duration_min=1, severity="Medium", owner="Temple Trust", playbook="PB-QUEUE", active=True),
        dict(id="TR-01", name="Road congestion", type="threshold", metric="speed_ratio", op="<=", value=0.3,
             scope={}, mode="all", min_duration_min=5, severity="Medium", owner="Traffic", playbook="PB-TRAFFIC", active=True),
        dict(id="PK-01", name="Parking nearly full", type="threshold", metric="parking_pct", op=">=", value=90,
             scope={}, mode="all", min_duration_min=2, severity="Low", owner="Traffic", playbook="PB-PARKING", active=True),
        dict(id="HA-01", name="Holding area nearly full", type="threshold", metric="holding_pct", op=">=", value=90,
             scope={}, mode="all", min_duration_min=1, severity="Medium", owner="Police", playbook="PB-HOLDING", active=True),
        dict(id="RV-01", name="River level above danger mark", type="threshold", metric="river_level", op=">=", value=4.5,
             scope={}, mode="all", min_duration_min=2, severity="High", owner="Municipal", playbook="PB-RIVER", active=True),
        dict(id="SC-01", name="Ritual calendar T-minus actions", type="schedule", offset_hours=3, scope={}, mode="all",
             min_duration_min=0, severity="Medium", owner="Police", playbook="PB-CALENDAR", active=True),
    ]
    for r in rules:
        r.update(version=1, notify=["Control room"], updated_by="seed", history=[])
    playbooks = [
        {"id": "PB-CROWD", "name": "Crowd build-up at ghat / zone", "steps": [
            {"title": "Regulate entry at the zone gate", "team_type": "Police", "dept": "Police"},
            {"title": "Clear bottleneck and keep exits open", "team_type": "QRT", "dept": "Police"},
            {"title": "Guide pilgrims to alternate ghat / holding area", "team_type": "Volunteer", "dept": "Mela Admin"}],
         "options": [
             {"id": "P", "name": "Amber playbook: PA announcement + VMS advisory", "actions": {"advisory": True}, "needs_r3": False, "band": "Amber"},
             {"id": "A", "name": "Regulate gate only", "actions": {"regulate_gate": True}, "needs_r3": True, "band": "Red"},
             {"id": "B", "name": "Gate hold + divert to holding area", "actions": {"regulate_gate": True, "open_holding": True}, "needs_r3": True, "band": "Red"},
             {"id": "C", "name": "Alternate route to Kotilingala Ghat + gate regulation", "actions": {"regulate_gate": True, "diversion": True, "alt_zone": "Z-KT"}, "needs_r3": True, "band": "Red"}]},
        {"id": "PB-MED", "name": "Medical emergency / fall", "steps": [
            {"title": "Attend patient and stabilise", "team_type": "Medical", "dept": "Health"},
            {"title": "Clear corridor for stretcher / ambulance", "team_type": "Volunteer", "dept": "Mela Admin"}], "options": []},
        {"id": "PB-MED-REPORTED", "name": "Medical emergency (reported)", "steps": [
            {"title": "Dispatch ambulance to incident", "team_type": "ambulance", "dept": "Health"},
            {"title": "Police: clear access corridor, hold crowd at gates if needed", "team_type": "Police", "dept": "Police"}], "options": []},
        {"id": "PB-POLICE", "name": "Police verification", "steps": [{"title": "Verify and assist on site", "team_type": "Police", "dept": "Police"}], "options": []},
        {"id": "PB-ABANDONED", "name": "Abandoned object", "steps": [
            {"title": "Cordon 50 m and move crowd away", "team_type": "Police", "dept": "Police"},
            {"title": "Bomb-disposal check (BDDS)", "team_type": "QRT", "dept": "Police"}], "options": []},
        {"id": "PB-QUEUE", "name": "Queue overflow", "steps": [
            {"title": "Open holding lane H-K1 and divert queue tail", "team_type": "Police", "dept": "Police"},
            {"title": "Volunteers to hold queue entry and distribute water", "team_type": "Volunteer", "dept": "Mela Admin"}], "options": []},
        {"id": "PB-TRAFFIC", "name": "Traffic congestion / vehicle", "steps": [{"title": "Divert traffic at junction", "team_type": "Traffic", "dept": "Traffic"}], "options": []},
        {"id": "PB-PARKING", "name": "Parking full", "steps": [{"title": "Redirect arrivals to alternate lot", "team_type": "Traffic", "dept": "Traffic"}], "options": []},
        {"id": "PB-HOLDING", "name": "Holding area full", "steps": [{"title": "Open next holding area and guide flow", "team_type": "Police", "dept": "Police"}], "options": []},
        {"id": "PB-RIVER", "name": "River level danger", "steps": [
            {"title": "Stop bathing at affected ghats", "team_type": "Police", "dept": "Police"},
            {"title": "PA announcement and rope barricade at water edge", "team_type": "Volunteer", "dept": "Mela Admin"}], "options": []},
        {"id": "PB-MISSING", "name": "Missing person search", "steps": [{"title": "Search assigned area with photo", "team_type": "QRT", "dept": "Police"}], "options": []},
        {"id": "PB-CALENDAR", "name": "Ritual calendar restrictions", "steps": [{"title": "Confirm closures at barricade points", "team_type": "Police", "dept": "Police"}], "options": []},
        {"id": "PB-GENERIC", "name": "General response", "steps": [{"title": "Attend and report", "team_type": "Police", "dept": "Police"}], "options": []},
        {"id": "PB-RISK", "name": "Zone risk action", "steps": [{"title": "Review zone and act on top risk factor", "team_type": "Police", "dept": "Police"}], "options": []},
    ]
    routing_table = [
        {"id": "crowd", "dept": "zone"}, {"id": "fall", "dept": "Health"}, {"id": "women_safety", "dept": "Police"},
        {"id": "loitering", "dept": "Police"}, {"id": "abandoned_object", "dept": "Police"}, {"id": "watchlist_match", "dept": "Police"},
        {"id": "vehicle_intrusion", "dept": "Traffic"}, {"id": "field_report", "dept": "zone"},
        {"id": "weapon", "dept": "Police"}, {"id": "traffic_jam", "dept": "Traffic"},
    ]
    message_templates = [
        {"id": "MT-DIVERT", "channel": "VMS", "text": "{zone} is full. Please use {alt} via the marked route.",
         "hi": "{zone} भरा हुआ है। कृपया {alt} का उपयोग करें।", "te": "{zone} రద్దీగా ఉంది. దయచేసి {alt} ఉపయోగించండి."},
        {"id": "MT-PA-DIVERT", "channel": "PA", "text": "Attention pilgrims: {zone} is crowded. Please follow volunteers to {alt}.",
         "hi": "श्रद्धालु ध्यान दें: {zone} में भीड़ है, कृपया {alt} की ओर जाएँ।", "te": "భక్తులకు గమనిక: {zone} వద్ద రద్దీ ఎక్కువగా ఉంది, దయచేసి {alt} వైపు వెళ్ళండి."},
        {"id": "MT-APP", "channel": "app", "text": "Advisory: {zone} crowded. Suggested: {alt}.", "hi": "", "te": ""},
        {"id": "MT-CORRIDOR", "channel": "PA", "text": "Please keep the emergency corridor near {zone} clear for medical team.", "hi": "", "te": ""},
        {"id": "MT-CLOSURE", "channel": "VMS", "text": "Maha Pushkara Snanam procession: {route} closed from {start}. Use alternate roads.", "hi": "", "te": ""},
        {"id": "MT-PARK", "channel": "VMS", "text": "{lot} full. Please proceed to {alt_lot}.", "hi": "", "te": ""},
        {"id": "MT-TRAFFIC", "channel": "VMS", "text": "Congestion on {road}. Diversion via {via}.", "hi": "", "te": ""},
        {"id": "MT-MISSING", "channel": "app", "text": "Lost person alert {case}: please contact the nearest help desk.", "hi": "", "te": ""},
    ]

    # ------------------------------------------------------------ calendar
    start = SIM_START
    cal = [
        {"id": "CAL-1", "name": "Maha Pushkara Snanam — Sobha Yatras at Pushkar Ghat (sample)", "aoi": "AOI-1",
         "start": (start + timedelta(hours=3, minutes=30)).isoformat(), "impact": "High", "route_id": "PR-1",
         "t_minus_hours": 3, "status": "Scheduled", "actions": {"close_route": True, "notify": ["Zone in-charge AOI-1", "Traffic desk"],
                                                                 "vms_template": "MT-CLOSURE"},
         "procession_start_offsets_min": [-90, -75, -60], "confirmations": []},
        {"id": "CAL-2", "name": "Maha Pushkara Snanam — Shaiva Sobha Yatras at Gopadhala Ghat (sample)", "aoi": "AOI-2",
         "start": (start + timedelta(hours=5)).isoformat(), "impact": "High", "route_id": "PR-2", "t_minus_hours": 3,
         "status": "Scheduled", "actions": {"close_route": True, "notify": ["Zone in-charge AOI-2"], "vms_template": "MT-CLOSURE"},
         "procession_start_offsets_min": [-60, -50, -40], "confirmations": []},
        {"id": "CAL-3", "name": "Parvani Snanam (sample)", "aoi": "AOI-1", "start": (start + timedelta(days=1, hours=2)).isoformat(),
         "impact": "Medium", "route_id": None, "t_minus_hours": 3, "status": "Scheduled",
         "actions": {"close_route": False, "notify": ["Zone in-charge AOI-1"], "vms_template": None}, "procession_start_offsets_min": [], "confirmations": []},
    ]

    # ------------------------------------------------------------ temporary assets (time-bound layer)
    temp_assets = []
    for o in obstructions[:6]:
        temp_assets.append({"id": "TA-" + o["id"], "name": f"Stall cluster {o['id']}", "type": "stall", "geom": o["geom"],
                            "valid_from": sim_date("2027-07-15"), "valid_to": sim_date("2027-08-25"), "status": "Active", "decision": None,
                            "restoration": None, "layer": "temporary", "history": []})
    for z in zones:
        if z["type"] == "holding":
            temp_assets.append({"id": "TA-" + z["id"], "name": z["name"], "type": "holding_area", "geom": z["geom"],
                                "valid_from": sim_date("2027-07-20"), "valid_to": sim_date("2027-09-20"), "status": "Active", "decision": None,
                                "restoration": None, "layer": "temporary", "history": []})
    camps = G["camps"] if G is not None else [
        (name, rect(*P(s, d), 140, 90, tangent_deg(s)), vto)
        for s, d, name, vto in [(650, 700, "Tent city A (Innespeta)", sim_date("2027-08-28")), (-650, 700, "Tent city B (Kotagummam)", sim_date("2027-08-20")),
                                (200, -700, "Sobha Yatra camp C", sim_date("2027-09-15")), (-300, -700, "Volunteer camp D", sim_date("2027-08-26"))]]
    for k, (name, cg, vto) in enumerate(camps):
        temp_assets.append({"id": f"TA-CAMP-{k + 1}", "name": name, "type": "camp", "geom": cg,
                            "valid_from": sim_date("2027-07-10"), "valid_to": vto, "status": "Active", "decision": None, "restoration": None,
                            "layer": "temporary", "history": []})
    barr = G["barricades"] if G is not None else [LineString([P(s - 15, d), P(s + 15, d)]) for s, d in [(-80, 100), (80, 100), (0, 140)]]
    for k, bl in enumerate(barr):
        temp_assets.append({"id": f"TA-BARR-{k + 1}", "name": f"Barricade line {k + 1}", "type": "barricade",
                            "geom": bl, "valid_from": sim_date("2027-08-25"), "valid_to": sim_date("2027-09-05"),
                            "status": "Built", "decision": None, "restoration": None, "layer": "temporary", "history": []})
    for f in facilities:
        if f["type"] in ("medical_post", "help_desk", "toilet"):
            temp_assets.append({"id": "TA-" + f["id"], "name": f["name"], "type": f["type"], "geom": f["geom"],
                                "valid_from": sim_date("2027-07-25"), "valid_to": rng.choice([sim_date("2027-08-27"), sim_date("2027-09-10"), sim_date("2027-09-25")]),
                                "status": "Active", "decision": None, "restoration": None, "layer": "temporary", "history": []})

    # ------------------------------------------------------------ users
    users = [
        ("commissioner", "Mela Commissioner (sample)", "R1", None), ("operator", "ICCC Operator", "R2", None),
        ("zonein", "Zone In-charge AOI-1", "R3", "Police"), ("health", "Health Desk Officer", "R4", "Health"),
        ("traffic", "Traffic Desk Officer", "R4", "Traffic"), ("municipal", "Municipal Desk Officer", "R4", "Municipal"),
        ("field", "Field Team (use team login)", "R5", None), ("helpdesk", "Help Desk (Lost & Found)", "R6", None),
        ("planner", "GIS Planner", "R7", None), ("admin", "Platform Administrator", "R8", None),
    ]
    users_out = [{"id": u, "name": n, "role": r, "dept": d, "password": "pushkaralu123", "two_factor": r in ("R1", "R8")}
                 for u, n, r, d in users]

    # ------------------------------------------------------------ environmental & utilisation (UC-17)
    env = []
    day0 = SIM_START.date() - timedelta(days=40)
    for z in zones:
        if z["type"] == "holding":
            continue
        base_bod = 2.5 + (1.5 if z["type"] == "ghat" else 0.5)
        for dd in range(55):
            day = day0 + timedelta(days=dd)
            snan = abs(dd - 40) < 2 or abs(dd - 28) < 1
            crowd = (1.6 if snan else 1.0) * (1 + 0.4 * math.sin(dd / 6))
            env.append({"id": f"{z['id']}|{day.isoformat()}", "zone_id": z["id"], "date": day.isoformat(),
                        "water_do_mgl": round(max(2.5, 7.2 - crowd * (1.2 if z['type'] == 'ghat' else 0.4) + rng.gauss(0, 0.3)), 2),
                        "water_bod_mgl": round(base_bod * crowd + rng.gauss(0, 0.3), 2),
                        "water_ph": round(7.4 + rng.gauss(0, 0.15), 2),
                        "faecal_coliform_mpn": int(400 * crowd ** 2 * (2 if z['type'] == 'ghat' else 0.6) + rng.uniform(0, 150)),
                        "toilet_use_pct": round(min(100, 45 * crowd + rng.uniform(-5, 10)), 1),
                        "cleanliness_score": round(max(30, 92 - 18 * (crowd - 1) * 2 + rng.gauss(0, 4)), 1),
                        "waste_tonnes": round(z["gross_area_m2"] / 4000 * crowd * rng.uniform(0.8, 1.2), 2),
                        "water_kl": round(z["gross_area_m2"] / 600 * crowd * rng.uniform(0.85, 1.15), 1),
                        "power_kwh": round(z["gross_area_m2"] / 90 * rng.uniform(0.9, 1.1), 0)})

    darshan = []
    for h in range(4, 22):
        darshan.append({"id": f"SLOT-{h:02d}", "hour": h, "capacity": 2600, "booked": int(2600 * rng.uniform(0.7, 1.0)), "entries": 0})

    scenarios = [
        {"id": "SCN-BASE", "name": "Pushkar Ghat peak — base plan (A)", "event": "Pushkaralu 2027", "aoi": "AOI-1",
         "params": {"arrival_profile": "shahi_snan", "arrival_multiplier": 1.25, "duration_min": 240, "alt_route_share": 0.0,
                    "gate_regulation": {}, "holding": [], "closures": []}},
        {"id": "SCN-PLAN", "name": "Pushkar Ghat peak — diversion + regulation plan (B)", "event": "Pushkaralu 2027", "aoi": "AOI-1",
         "params": {"arrival_profile": "shahi_snan", "arrival_multiplier": 1.25, "duration_min": 240, "alt_route_share": 0.35,
                    "gate_regulation": {"G-02": 0.7}, "holding": ["H-1"], "closures": []}},
    ]

    # ------------------------------------------------------------ serialise
    def zone_doc(z):
        return {"id": z["id"], "name": z["name"], "type": z["type"], "owner_dept": z["owner_dept"], "parent": z["parent"],
                "aoi": z["aoi"], "geometry": doc_geom(z["geom"]), "walkable": doc_geom(z["walkable"]),
                "net_area_m2": z["net_area_m2"], "step_area_m2": z["step_area_m2"], "gross_area_m2": z["gross_area_m2"],
                "base_peak": z["base_peak"], "status": "Active", "valid_from": sim_date("2027-07-01"), "valid_to": sim_date("2027-09-30"),
                "capacity": None, "confirmed_by": "seed", "source": "indicative on real base (OSM)" if G is not None else "SIM"}

    out["zones"] = [zone_doc(z) for z in zones]
    layers = []
    for w in water:
        layers.append({"id": w["id"], "layer": "water", "name": w["name"], "geometry": doc_geom(w["geom"])})
    for s in steps:
        layers.append({"id": s["id"], "layer": "steps", "zone_id": s["zone_id"], "geometry": doc_geom(s["geom"]),
                       "tread_m": s["tread_m"], "riser_m": s["riser_m"], "step_count": s["step_count"], "usable_factor": s["usable_factor"]})
    for t in tiers:
        layers.append({"id": t["id"], "layer": "step_tiers", "zone_id": t["zone_id"], "tier": t["tier"],
                       "elevation_m": t["elevation_m"], "geometry": doc_geom(t["geom"])})
    for d in danger:
        layers.append({"id": d["id"], "layer": "danger", "zone_id": d["zone_id"], "geometry": doc_geom(d["geom"])})
    for o in obstructions:
        layers.append({"id": o["id"], "layer": "obstructions", "zone_id": o["zone_id"], "kind": o["kind"], "geometry": doc_geom(o["geom"]),
                       "valid_from": o["valid_from"], "valid_to": o["valid_to"]})
    for b in buildings:
        layers.append({"id": b["id"], "layer": "buildings", "name": b["name"], "height_m": b["height_m"], "floors": b["floors"],
                       "use": b["use"], "lod": b["lod"], "geometry": gj(b["geom"], 7),
                       "height_src": b.get("height_src", "SIM"), "source": b.get("src", "SIM")})
    out["layers"] = layers
    out["cameras"] = [{k: v for k, v in c.items() if k not in ("coverage", "monitored", "x", "y")} |
                      {"geometry": doc_geom(Point(c["x"], c["y"])), "coverage": doc_geom(c["coverage"]),
                       "monitored": doc_geom(c["monitored"]) if not c["monitored"].is_empty else None} for c in cameras]
    out["calibrations"] = calibrations
    out["gates"] = [{k: v for k, v in g.items() if k != "geom"} | {"geometry": doc_geom(g["geom"])} for g in gates]
    out["pa"] = [{k: v for k, v in p.items() if k != "geom"} | {"geometry": doc_geom(p["geom"])} for p in pa]
    out["vms"] = [{k: v for k, v in p.items() if k != "geom"} | {"geometry": doc_geom(p["geom"])} for p in vms]
    out["facilities"] = [{k: v for k, v in f.items() if k != "geom"} | {"geometry": doc_geom(f["geom"]), "source": "SIM"} for f in facilities]
    out["teams"] = teams
    out["vehicles"] = vehicles
    out["parking"] = [{k: v for k, v in p.items() if k != "geom"} | {"geometry": doc_geom(p["geom"])} for p in parking]
    out["corridors"] = [{k: v for k, v in c.items() if k != "geom"} | {"geometry": doc_geom(c["geom"])} for c in corridors]
    out["queue_segments"] = [{k: v for k, v in q.items() if k != "geom"} | {"geometry": doc_geom(q["geom"])} for q in queue_segments]
    out["procession_routes"] = [{k: v for k, v in p.items() if k != "geom"} | {"geometry": doc_geom(p["geom"])} for p in procession_routes]
    out["calendar"] = cal
    out["rules"] = rules
    out["playbooks"] = playbooks
    out["settings"] = [settings]
    out["temp_assets"] = [{k: v for k, v in t.items() if k != "geom"} | {"geometry": doc_geom(t["geom"])} for t in temp_assets]
    out["users"] = users_out
    out["env_data"] = env
    out["network"] = [{"id": "network", "nodes": list(nodes.values()), "edges": edges}]
    out["base_meta"] = [{"id": "base", "geometry": "real" if G is not None else "synthetic", "attribution": G["attribution"] if G else "SIM",
                         "release": G.get("release") if G else None}]
    out["darshan_slots"] = darshan
    out["scenarios"] = scenarios
    out["routing_table"] = routing_table
    out["message_templates"] = message_templates
    return out


SEED_VERSION = "2.5-poc"   # bump when the synthetic twin's schema changes; older demo databases are rebuilt


def seed_database(force=False):
    db.init_db()
    if db.count_docs() > 0 and not force:
        if db.load_kind("seed_meta").get("version", {}).get("value") == SEED_VERSION:
            return False
        force = True                          # demo data from an older build – rebuild it
    if force:
        db.reset_db()
    data = build()
    data["seed_meta"] = [{"id": "version", "value": SEED_VERSION}]
    for kind, objs in data.items():
        db.save_many(kind, objs)
    return True
