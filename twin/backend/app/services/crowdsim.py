"""UC-05 Crowd simulation and drills.

Built-in engine: macroscopic pedestrian network-flow model (cell-transmission style) over the zone
graph of AOI-1. Pilgrims arrive at origin sectors following an arrival curve, walk to their ghat,
dip (dwell), and walk back. Links have capacity = clear width × specific flow (1.3 p/m/s) scaled by
a Weidmann-style speed–density factor, shared by both directions; receiving zones have a jam limit.
Scenarios set the arrival multiplier, alternate-route share, gate regulation, holding areas and
closures. Results: density per zone per minute, peak density, minutes above critical, clearance
time, max queue. A JuPedSim / Vadere package (GeoJSON + CSV) can be exported and results imported.
"""
import csv
import io
import json
import math
import zipfile
from collections import defaultdict

import networkx as nx

from ..geo import from_gj, gj, fc
from ..engine import dynamics

SPECIFIC_FLOW = 1.3   # persons / m / s at free flow
JAM = 5.4             # persons / m2
ORIGINS = {"Z-KO": 0.35, "Z-MR": 0.25, "Z-NB": 0.25, "Z-MT": 0.15}
DESTS = {"Z-PG": 0.40, "Z-MK": 0.14, "Z-PD": 0.12, "Z-VG": 0.15, "Z-KB": 0.08, "Z-LR": 0.06, "Z-KT": 0.05}
VIRTUAL_LINKS = [("Z-NB", "Z-VG", 14), ("Z-NB", "Z-KB", 14), ("Z-MT", "Z-PE", 12), ("Z-KO", "Z-PE", 10),
                 ("Z-MR", "Z-KT", 12), ("Z-MR", "Z-MK", 8), ("Z-PE", "Z-MR", 8), ("Z-VG", "Z-PG", 6)]


def _area(z):
    return max(z.get("net_area_m2", 0) + z.get("step_area_m2", 0), 50)


def build_graph(world, aoi="AOI-1"):
    zones = {zid: z for zid, z in world.d["zones"].items() if z["aoi"] == aoi and z["type"] != "holding"}
    G = nx.Graph()
    for zid in zones:
        G.add_node(zid)
    ids = list(zones)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if world.zone_geom[a].buffer(8).intersects(world.zone_geom[b]):
                shared = world.zone_geom[a].buffer(8).intersection(world.zone_geom[b].buffer(8))
                width = min(20.0, max(4.0, shared.length / 4)) if not shared.is_empty else 8.0
                G.add_edge(a, b, width=width, gate=None)
    for a, b, w in VIRTUAL_LINKS:
        if a in zones and b in zones and not G.has_edge(a, b):
            G.add_edge(a, b, width=w, gate=None)
    for g in world.d["gates"].values():
        dz = g["zone_id"]
        if dz not in zones:
            continue
        p = from_gj(g["geometry"])
        best = None
        for nb in G.neighbors(dz):
            d = world.zone_geom[nb].distance(p)
            if best is None or d < best[0]:
                best = (d, nb)
        if best and best[0] < 20:
            G.edges[dz, best[1]]["width"] = g["clear_width_m"]
            G.edges[dz, best[1]]["gate"] = g["id"]
    return zones, G


def arrival_curve(profile, duration, mult):
    """people/min fraction per minute (placeholder until GPMA footfall arrives)."""
    vals = []
    for m in range(duration):
        h = 5.0 + m / 60
        vals.append(dynamics.day_profile(h, profile) if m < duration * 0.75 else 0.0)
    s = sum(vals) or 1
    return [v / s * mult for v in vals]


def run(world, params, aoi="AOI-1", label="run"):
    p = {"arrival_profile": "shahi_snan", "arrival_multiplier": 1.0, "duration_min": 240, "alt_route_share": 0.0,
         "gate_regulation": {}, "holding": [], "closures": [], "dip_time_min": None, "total_pilgrims": 160000}
    p.update(params or {})
    zones, G = build_graph(world, aoi)
    for a, b in [tuple(x) for x in p.get("closures", [])]:
        if G.has_edge(a, b):
            G.remove_edge(a, b)
    area = {z: _area(zones[z]) for z in zones}
    crit = {z: world.bands(z)["critical"] for z in zones}
    dip = p["dip_time_min"] or world.settings["dip_time_min"].get(p["arrival_profile"], 8)
    dur = int(p["duration_min"])
    curve = arrival_curve(p["arrival_profile"], dur, 1.0)
    total = p["total_pilgrims"] * p["arrival_multiplier"]
    paths = {}
    for o in ORIGINS:
        for d in DESTS:
            if o in G and d in G and nx.has_path(G, o, d):
                paths[(o, d)] = nx.shortest_path(G, o, d)
                paths[(d, o)] = list(reversed(paths[(o, d)]))
    # state: occupancy packets per zone keyed by (target, origin, phase)
    occ = {z: defaultdict(float) for z in zones}
    dwell = defaultdict(list)  # zone -> [(release_min, count, origin)]
    hold_occ = {h: 0.0 for h in p["holding"]}
    hold_store = {h: defaultdict(float) for h in p["holding"]}
    hold_cap = {h: world.d["zones"][h]["net_area_m2"] * world.settings["safe_density"]["holding"] for h in p["holding"] if h in world.d["zones"]}
    hold_for = {h: [z for z in dynamics.HOLDING_FOR.get(h, [])] for h in p["holding"]}
    frames, queues = [], []
    above_crit = defaultdict(float)
    exited = 0.0
    entered = 0.0
    for t in range(dur + 360):
        # arrivals
        if t < dur:
            a = total * curve[t]
            for o, so in ORIGINS.items():
                if o not in zones:
                    continue
                for d, sd in DESTS.items():
                    share = sd
                    if d == "Z-PG" and p["alt_route_share"] > 0:
                        share = sd * (1 - p["alt_route_share"])
                    if d == "Z-KT" and p["alt_route_share"] > 0:
                        share = sd + DESTS["Z-PG"] * p["alt_route_share"]
                    if (o, d) in paths:
                        occ[o][(d, o, "in")] += a * so * share
                        entered += a * so * share
        # releases from dwell
        for z in list(dwell):
            keep = []
            for rel, cnt, o in dwell[z]:
                if rel <= t:
                    if z == o:
                        exited += cnt
                    else:
                        occ[z][(o, o, "out")] += cnt
                else:
                    keep.append((rel, cnt, o))
            dwell[z] = keep
        dens = {z: (sum(occ[z].values()) + sum(c for _, c, _ in dwell[z])) / area[z] for z in zones}
        # demands per link (u -> v)
        demand = defaultdict(float)
        moves = []
        for u in zones:
            for key, cnt in occ[u].items():
                if cnt <= 1e-6:
                    continue
                target, origin, phase = key
                if u == target:
                    continue
                path = _path(paths, u, target, origin, phase)
                if not path:
                    continue
                nxt = path[path.index(u) + 1] if u in path and path.index(u) + 1 < len(path) else None
                if nxt is None:
                    continue
                demand[(u, nxt)] += cnt
                moves.append((u, nxt, key, cnt))
        # capacities (shared both directions)
        cap = {}
        for (u, v) in demand:
            e = G.edges[u, v]
            w = e["width"]
            if e.get("gate") and e["gate"] in p["gate_regulation"]:
                w *= float(p["gate_regulation"][e["gate"]])
            sf = _speed_factor(dens[u])
            cap[(u, v)] = w * SPECIFIC_FLOW * 60 * sf
        pair_total = defaultdict(float)
        for (u, v), d in demand.items():
            pair_total[frozenset((u, v))] += d
        inflow_req = defaultdict(float)
        for (u, v), d in demand.items():
            inflow_req[v] += d
        supply = {z: max(0.0, (JAM * 0.85 - dens[z]) * area[z]) for z in zones}
        frac = {}
        for (u, v), d in demand.items():
            pt = pair_total[frozenset((u, v))]
            c_share = cap[(u, v)] * d / pt if pt else 0
            s_share = supply[v] * d / inflow_req[v] if inflow_req[v] else 0
            frac[(u, v)] = min(1.0, c_share / d, s_share / d) if d > 0 else 0
        qtot = 0.0
        for u, v, key, cnt in moves:
            mv = cnt * frac[(u, v)]
            qtot += cnt - mv
            target, origin, phase = key
            occ[u][key] -= mv
            if v == target:
                if phase == "in":
                    dwell[v].append((t + dip * (1 + 0.15 * max(0, dens[v] - 2)), mv, origin))
                else:
                    exited += mv
            else:
                occ[v][key] += mv
        # holding areas absorb people waiting for regulated ghats and release them when it eases
        for h, served in hold_for.items():
            if h not in hold_cap:
                continue
            for z in served:
                if z not in occ:
                    continue
                waiting = {k: c for k, c in occ[z].items() if k[2] == "in" and c > 1e-6}
                wsum = sum(waiting.values())
                if dens.get(z, 0) > 2.2 and hold_occ[h] < hold_cap[h] and wsum > 0:
                    mv = min(wsum * 0.25, hold_cap[h] - hold_occ[h], 400)
                    for k, c in waiting.items():
                        part = c / wsum * mv
                        occ[z][k] -= part
                        hold_store[h][(z, k)] += part
                    hold_occ[h] += mv
                elif dens.get(z, 0) < 1.4:
                    for (zz, k), c in list(hold_store[h].items()):
                        if zz != z or c <= 0:
                            continue
                        rel = min(c, 150)
                        hold_store[h][(zz, k)] -= rel
                        hold_occ[h] -= rel
                        occ[z][k] += rel
        dens = {z: (sum(occ[z].values()) + sum(c for _, c, _ in dwell[z])) / area[z] for z in zones}
        for h in hold_cap:
            dens[h] = hold_occ[h] / max(world.d["zones"][h]["net_area_m2"], 1)
        for z in zones:
            if dens[z] >= crit[z]:
                above_crit[z] += 1
        frames.append({z: round(v, 3) for z, v in dens.items()})
        queues.append(round(qtot, 0))
        in_system = sum(sum(o.values()) for o in occ.values()) + sum(sum(c for _, c, _ in d) for d in dwell.values()) + sum(hold_occ.values())
        if t >= dur and in_system < 0.02 * max(entered, 1):
            break
    peak_by_zone = {z: round(max(f.get(z, 0) for f in frames), 2) for z in list(zones) + list(hold_cap)}
    peak_zone = max(zones, key=lambda z: peak_by_zone[z])
    clearance = None
    last_arrival = max((i for i, c in enumerate(curve) if c > 0), default=0)
    for i in range(last_arrival, len(frames)):
        if all(frames[i][z] < 0.5 for z in zones):
            clearance = i - last_arrival
            break
    bottlenecks = sorted(((z, v) for z, v in above_crit.items() if v > 0), key=lambda x: -x[1])[:5]
    return {"label": label, "params": p, "minutes": len(frames), "frames": frames, "queues": queues,
            "metrics": {"peak_density": peak_by_zone[peak_zone], "peak_zone": peak_zone, "peak_by_zone": peak_by_zone,
                        "minutes_above_critical": round(sum(above_crit.values()), 0),
                        "minutes_above_critical_by_zone": {z: v for z, v in above_crit.items()},
                        "clearance_time_min": clearance if clearance is not None else f">{len(frames) - last_arrival}",
                        "max_queue": max(queues) if queues else 0, "pilgrims": int(entered), "exited": int(exited),
                        "bottlenecks": [{"zone_id": z, "minutes_critical": v} for z, v in bottlenecks]},
            "engine": "Built-in macroscopic network-flow model (cell transmission, Weidmann speed–density) – PoC stand-in; "
                      "microscopic JuPedSim / Vadere runs plug in via the export / import package",
            "sample_arrivals": True}


def _path(paths, u, target, origin, phase):
    if phase == "in":
        return paths.get((origin, target))
    return paths.get((u, target)) or _reverse_from(paths, u, target)


def _reverse_from(paths, u, target):
    for (a, b), pth in paths.items():
        if b == target and u in pth:
            return pth[pth.index(u):]
    return None


def _speed_factor(rho):
    # Weidmann-style normalised speed for capacity (1 at free flow, → 0 at jam)
    if rho <= 0.5:
        return 1.0
    return max(0.12, 1 - math.exp(-1.913 * (1 / max(rho, 0.01) - 1 / JAM))) / (1 - math.exp(-1.913 * (2 - 1 / JAM)))


def compare(a, b):
    ma, mb = a["metrics"], b["metrics"]

    def num(v):
        return v if isinstance(v, (int, float)) else None
    rows = []
    for key, label in (("peak_density", "Peak density (p/m²)"), ("minutes_above_critical", "Zone-minutes above critical"),
                       ("clearance_time_min", "Clearance time (min)"), ("max_queue", "Max queue at links (people)")):
        va, vb = ma[key], mb[key]
        delta = (num(vb) - num(va)) if num(va) is not None and num(vb) is not None else None
        rows.append({"metric": label, "A": va, "B": vb, "delta": round(delta, 2) if delta is not None else None})
    return {"rows": rows, "peak_zone_A": ma["peak_zone"], "peak_zone_B": mb["peak_zone"]}


def export_package(world, scenario, aoi="AOI-1"):
    """IF-09…IF-12 simulation input package for JuPedSim / Vadere."""
    zones, G = build_graph(world, aoi)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("walkable.geojson", json.dumps(fc({"type": "Feature", "geometry": z["walkable"], "properties": {"zone_id": zid, "type": z["type"]}}
                                                    for zid, z in zones.items())))
        obs = [l for l in world.d["layers"].values() if l["layer"] in ("obstructions", "buildings")]
        zf.writestr("obstacles.geojson", json.dumps(fc({"type": "Feature", "geometry": l["geometry"], "properties": {"id": l["id"], "layer": l["layer"]}} for l in obs)))
        zf.writestr("steps.geojson", json.dumps(fc({"type": "Feature", "geometry": l["geometry"], "properties": {"zone_id": l["zone_id"], "tread_m": l["tread_m"]}}
                                                 for l in world.d["layers"].values() if l["layer"] == "steps")))
        zf.writestr("gates.geojson", json.dumps(fc({"type": "Feature", "geometry": g["geometry"], "properties": {k: g[k] for k in ("id", "name", "clear_width_m", "max_flow_pps", "zone_id")}}
                                                 for g in world.d["gates"].values())))
        hz = [z for z in world.d["zones"].values() if z["type"] == "holding" and z["aoi"] == aoi]
        zf.writestr("holding_areas.geojson", json.dumps(fc({"type": "Feature", "geometry": z["geometry"], "properties": {"id": z["id"], "capacity": int(z["net_area_m2"] * 2)}} for z in hz)))
        s = io.StringIO()
        wr = csv.writer(s)
        wr.writerow(["origin_zone", "destination_zone", "share"])
        for o, so in ORIGINS.items():
            for d, sd in DESTS.items():
                wr.writerow([o, d, round(so * sd, 4)])
        zf.writestr("od.csv", s.getvalue())
        s = io.StringIO()
        wr = csv.writer(s)
        wr.writerow(["minute", "persons_per_min"])
        params = scenario.get("params", {})
        curve = arrival_curve(params.get("arrival_profile", "shahi_snan"), int(params.get("duration_min", 240)), 1.0)
        tot = params.get("total_pilgrims", 160000) * params.get("arrival_multiplier", 1.0)
        for m, c in enumerate(curve):
            wr.writerow([m, round(tot * c, 1)])
        zf.writestr("arrival_curve.csv", s.getvalue())
        zf.writestr("scenario.json", json.dumps({"id": scenario.get("id"), "name": scenario.get("name"), "params": params,
                                                 "crs": "EPSG:4326 (convert to EPSG:32644 for simulation)", "sample_arrivals": True}, indent=2))
        zf.writestr("README.txt", "Pushkaralu DT simulation package (IF-09..IF-12). Import results as CSV with columns minute,zone_id,density.\n")
    return buf.getvalue()


def import_results(text, label="imported"):
    rd = csv.DictReader(io.StringIO(text))
    frames = defaultdict(dict)
    for r in rd:
        frames[int(r["minute"])][r["zone_id"]] = float(r["density"])
    fr = [frames[m] for m in sorted(frames)]
    zones = set(k for f in fr for k in f)
    peak = {z: max(f.get(z, 0) for f in fr) for z in zones}
    pz = max(peak, key=peak.get) if peak else None
    return {"label": label, "frames": fr, "minutes": len(fr), "queues": [],
            "metrics": {"peak_density": round(peak.get(pz, 0), 2), "peak_zone": pz, "peak_by_zone": peak,
                        "minutes_above_critical": None, "clearance_time_min": None, "max_queue": None},
            "engine": "External (JuPedSim / Vadere) results import"}
