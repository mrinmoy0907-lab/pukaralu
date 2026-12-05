"""S2 traffic & parking simulation (mesoscopic, 1-minute steps).

Road network: the site's ``road`` features with ``capacity_pcu_h`` (per
direction), ``speed_kmh``, ``lanes``; roads marked ``entry`` bring the inflow,
roads with ``lot`` lead to a parking lot (``parking`` / ``bus_terminal``
polygons with ``capacity_vehicles`` and ``vehicle_types``).

* Vehicle inflow by hour and type (bus / car / two-wheeler) per entry road,
  converted to PCU (bus 3.0, car 1.0, two-wheeler 0.5).
* Each vehicle class is sent to the nearest open lot that accepts it and has
  space; if none has space it waits on the road (overflow queue).
* Links are point queues: a link passes at most its capacity per minute; the
  travel time follows the BPR volume-delay function
  t = t0 * (1 + 0.15 (v/c)^4).
* Parking is a stock-flow model: occupancy(t) = occupancy(t-1) + arrivals -
  departures, departures after the class's mean dwell (exponential). The time
  each lot reaches 90 % / 100 % is reported.

A diversion plan (closed roads, closed lots, satellite lots opened from a given
time) is run as plan B and compared with A. This is a planning-level model,
not a microscopic simulation: junction signals and lane changes are not
modelled. Eclipse SUMO (microscopic) is the next step for the detailed check.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import networkx as nx
from shapely.geometry import LineString, Point

PCU = {"bus": 3.0, "car": 1.0, "two_wheeler": 0.5}
DWELL_MIN = {"bus": 120, "car": 180, "two_wheeler": 150}
OCC_PER_VEH = {"bus": 45, "car": 3.2, "two_wheeler": 1.6}  # pilgrims per vehicle (indicative)


@dataclass
class Road:
    id: str
    name: str
    u: int
    v: int
    length_m: float
    speed_kmh: float
    cap_pcu_h: float
    entry: bool
    lot: str | None
    line: LineString


@dataclass
class Lot:
    id: str
    name: str
    capacity: int
    types: set[str]
    node: int | None
    satellite: bool
    open_from_min: float = 0.0
    occ: dict[str, float] = field(default_factory=dict)


def build_network(model, features: list[dict]) -> tuple[nx.DiGraph, dict[str, Road], dict[str, Lot], dict[int, tuple[float, float]]]:
    roads: dict[str, Road] = {}
    nodes: dict[int, tuple[float, float]] = {}

    def node(x, y):
        for k, (a, b) in nodes.items():
            if (a - x) ** 2 + (b - y) ** 2 < 9.0:
                return k
        k = len(nodes)
        nodes[k] = (x, y)
        return k

    lots: dict[str, Lot] = {}
    for f in features:
        p = f.get("properties") or {}
        if p.get("pk_type") in ("parking", "bus_terminal"):
            types = set(str(p.get("vehicle_types") or ("bus" if p.get("pk_type") == "bus_terminal" else "car,two_wheeler")).split(","))
            if p.get("capacity_vehicles"):
                cap = int(p["capacity_vehicles"])
            else:  # estimate: 25 m2 per car space (incl. aisles), 90 m2 per bus bay
                area = model.proj.to_local(f["geometry"]).area
                cap = int(area / (90.0 if p.get("pk_type") == "bus_terminal" else 25.0))
            lots[str(f["id"])] = Lot(str(f["id"]), p.get("name") or f["id"], cap, {t.strip() for t in types}, None, bool(p.get("satellite")))
    g = nx.DiGraph()
    for f in features:
        p = f.get("properties") or {}
        if p.get("pk_type") != "road" or not p.get("capacity_pcu_h"):
            continue
        line = model.proj.to_local(f["geometry"])
        (x0, y0), (x1, y1) = line.coords[0], line.coords[-1]
        u, v = node(x0, y0), node(x1, y1)
        rd = Road(str(f["id"]), p.get("name") or f["id"], u, v, line.length, float(p.get("speed_kmh") or 30),
                  float(p.get("capacity_pcu_h") or 1200), bool(p.get("entry")), p.get("lot"), line)
        roads[rd.id] = rd
        g.add_edge(u, v, road=rd.id, t0=rd.length_m / (rd.speed_kmh / 3.6))
        if not p.get("oneway") and not rd.entry:
            g.add_edge(v, u, road=rd.id + "~r", t0=rd.length_m / (rd.speed_kmh / 3.6))
            roads[rd.id + "~r"] = Road(rd.id + "~r", rd.name + " (reverse)", v, u, rd.length_m, rd.speed_kmh, rd.cap_pcu_h, False, None,
                                       LineString(line.coords[::-1]))
        if rd.lot and rd.lot in lots:
            lots[rd.lot].node = v
    if not lots:
        return g, roads, lots, nodes
    for lot in lots.values():
        if lot.node is None:
            # nearest road end
            poly = next(model.proj.to_local(f["geometry"]) for f in features if str(f.get("id")) == lot.id)
            if nodes:
                lot.node = min(nodes, key=lambda k: Point(nodes[k]).distance(poly))
    return g, roads, lots, nodes


def default_inflow(roads: dict[str, Road], level: str = "peak") -> list[dict]:
    """Indicative vehicle inflow per entry road and hour (SIM). 04:00 to 12:00."""
    entries = [r for r in roads.values() if r.entry]
    scale = {"normal": 0.6, "peak": 1.0, "extreme": 1.35}.get(level, 1.0)
    shape = {4: 0.35, 5: 0.75, 6: 1.0, 7: 0.95, 8: 0.7, 9: 0.5, 10: 0.4, 11: 0.35}
    rows = []
    for r in entries:
        share = r.cap_pcu_h / sum(e.cap_pcu_h for e in entries)
        for h, s in shape.items():
            rows.append({"road_id": r.id, "hour": h, "bus": round(80 * share * s * scale), "car": round(700 * share * s * scale),
                         "two_wheeler": round(900 * share * s * scale)})
    return rows


def simulate(model, features: list[dict], *, inflow: list[dict], start_h: float = 4.0, hours: float = 8.0, plan: dict | None = None,
             seed: int = 3) -> dict:
    plan = plan or {}
    g, roads, lots, nodes = build_network(model, features)
    if not roads or not lots:
        return {"ok": False, "reason": "the site has no road network (road features with capacity_pcu_h) or no parking lots"}
    closed = set(plan.get("closed_roads") or [])
    closed_lots = set(plan.get("closed_lots") or [])
    sat_open = {k: float(v) for k, v in (plan.get("open_lots_from") or {}).items()}  # lot -> clock hour
    for lid, lot in lots.items():
        if lot.satellite and lid not in sat_open:
            lot.open_from_min = math.inf if plan.get("satellite_default_closed", True) else 0
        if lid in sat_open:
            lot.open_from_min = (sat_open[lid] - start_h) * 60.0
    for e in list(g.edges):
        rid = g.edges[e]["road"].split("~")[0]
        if rid in closed:
            g.remove_edge(*e)
    steps = int(hours * 60)
    # demand per entry per minute per class
    dem: dict[tuple[str, int], dict[str, float]] = {}
    for row in inflow:
        h = int(row["hour"])
        for k in PCU:
            dem.setdefault((row["road_id"], h), {})[k] = float(row.get(k, 0)) / 60.0
    link_q: dict[str, list] = {rid: [] for rid in roads}  # queue of [remaining_s, cls, n, dest_lot]
    link_series: dict[str, dict[str, list]] = {rid: {"pcu": [], "vc": [], "speed": [], "queue": []} for rid in roads}
    lot_series = {lid: [] for lid in lots}
    full_at: dict[str, dict] = {lid: {} for lid in lots}
    waiting: dict[str, float] = {}  # overflow vehicles (PCU) on entry roads with no lot
    vehicle_minutes_delay = 0.0
    trips, trip_time = 0.0, 0.0
    flow_count = {rid: 0.0 for rid in roads}

    def route_to_lot(src_node: int, cls: str, minute: float):
        cands = [l for l in lots.values() if cls in l.types and l.id not in closed_lots and minute >= l.open_from_min and l.node is not None
                 and sum(l.occ.values()) < l.capacity]
        best = None
        for l in cands:
            try:
                p = nx.dijkstra_path(g, src_node, l.node, weight="t0")
            except (nx.NetworkXNoPath, nx.NodeNotFound):
                continue
            tt = sum(g[a][b]["t0"] for a, b in zip(p[:-1], p[1:]))
            if l.satellite:
                tt += 300  # prefer the near lots while they have space
            if best is None or tt < best[0]:
                best = (tt, l, p)
        return best

    for m in range(steps):
        minute = float(m)
        clock_h = start_h + m / 60.0
        # departures from lots (exponential dwell)
        for lot in lots.values():
            for cls, n in list(lot.occ.items()):
                lot.occ[cls] = max(0.0, n - n / DWELL_MIN[cls])
        # new arrivals
        for rd in roads.values():
            if not rd.entry:
                continue
            d = dem.get((rd.id, int(clock_h)), {})
            for cls, rate in d.items():
                if rate <= 0:
                    continue
                res = route_to_lot(rd.u, cls, minute)
                if res is None:
                    waiting[rd.id] = waiting.get(rd.id, 0.0) + rate * PCU[cls]
                    continue
                _tt, lot, path = res
                edges = [g[a][b]["road"] for a, b in zip(path[:-1], path[1:])]
                link_q[rd.id].append([0.0, cls, rate, lot.id, edges[1:] if edges and edges[0] == rd.id else edges, minute])
        # move vehicles link by link
        for rid, q in link_q.items():
            rd = roads[rid]
            cap = rd.cap_pcu_h / 60.0
            vol = sum(x[2] * PCU[x[1]] for x in q)
            vc = vol / max(cap * max(rd.length_m / (rd.speed_kmh / 3.6) / 60.0, 1.0), 1e-6)
            t_bpr = rd.length_m / (rd.speed_kmh / 3.6) * (1 + 0.15 * min(vc, 3.0) ** 4)
            passed = 0.0
            keep = []
            for item in q:
                item[0] += 60.0
                if item[0] >= t_bpr and passed + item[2] * PCU[item[1]] <= cap + 1e-9:
                    passed += item[2] * PCU[item[1]]
                    flow_count[rid] += item[2]
                    nxt = item[4]
                    if nxt:
                        nr = nxt[0]
                        if nr in link_q:
                            link_q[nr].append([0.0, item[1], item[2], item[3], nxt[1:], item[5]])
                        continue
                    lot = lots[item[3]]
                    if sum(lot.occ.values()) + item[2] <= lot.capacity + 1e-6:
                        lot.occ[item[1]] = lot.occ.get(item[1], 0.0) + item[2]
                        trips += item[2]
                        trip_time += item[2] * (minute - item[5] + 1)
                    else:
                        res = route_to_lot(rd.v, item[1], minute)
                        if res is None:
                            waiting[rid] = waiting.get(rid, 0.0) + item[2] * PCU[item[1]]
                        else:
                            _tt, lot2, path = res
                            edges = [g[a][b]["road"] for a, b in zip(path[:-1], path[1:])]
                            if edges:
                                link_q[edges[0]].append([0.0, item[1], item[2], lot2.id, edges[1:], item[5]])
                            else:
                                lot2.occ[item[1]] = lot2.occ.get(item[1], 0.0) + item[2]
                    continue
                if item[0] >= t_bpr:
                    vehicle_minutes_delay += item[2]
                keep.append(item)
            link_q[rid] = keep
            qv = sum(x[2] * PCU[x[1]] for x in keep if x[0] >= t_bpr)
            s = link_series[rid]
            s["pcu"].append(round(vol, 1))
            s["vc"].append(round(passed / cap if cap else 0, 3))
            s["speed"].append(round(min(rd.speed_kmh, rd.length_m / max(t_bpr, 1) * 3.6), 1))
            s["queue"].append(round(qv, 1))
        for lid, lot in lots.items():
            occ = sum(lot.occ.values())
            pct = 100.0 * occ / lot.capacity if lot.capacity else 0
            pct = min(pct, 100.0)
            lot_series[lid].append(round(pct, 1))
            for th in (90, 100):
                if pct >= th - 0.5 and str(th) not in full_at[lid]:
                    full_at[lid][str(th)] = round(clock_h, 3)
    times = [round(start_h + m / 60.0, 4) for m in range(steps)]

    def hhmm(h):
        if h is None:
            return None
        return f"{int(h) % 24:02d}:{int(round((h - int(h)) * 60)) % 60:02d}"

    road_rows = []
    for rid, rd in roads.items():
        s = link_series[rid]
        if rid.endswith("~r") and max(s["pcu"] or [0]) == 0:
            continue
        mx_vc = max(s["vc"] or [0])
        road_rows.append({"road_id": rid, "name": rd.name, "closed": rid.split("~")[0] in closed, "max_vc": round(mx_vc, 2),
                          "min_speed_kmh": min(s["speed"] or [rd.speed_kmh]), "max_queue_pcu": max(s["queue"] or [0]),
                          "vehicles": round(flow_count[rid]),
                          "jam_from": hhmm(next((times[i] for i, v in enumerate(s["vc"]) if v >= 0.95), None)),
                          "geometry": {"type": "LineString", "coordinates": [list(model.proj.xy_to_lonlat(x, y)) for x, y in rd.line.coords]}})
    lot_rows = [{"lot_id": lid, "name": l.name, "capacity": l.capacity, "types": sorted(l.types), "satellite": l.satellite,
                 "closed": lid in closed_lots, "opens": hhmm(start_h + l.open_from_min / 60) if math.isfinite(l.open_from_min) and l.open_from_min > 0 else
                 ("closed (satellite)" if not math.isfinite(l.open_from_min) else "open"),
                 "peak_pct": max(lot_series[lid] or [0]), "full_90_at": hhmm(full_at[lid].get("90")), "full_at": hhmm(full_at[lid].get("100")),
                 "pilgrims_parked_peak": None}
                for lid, l in lots.items()]
    return {
        "ok": True, "times_h": times, "start_h": start_h, "hours": hours, "plan": plan,
        "roads": road_rows, "lots": lot_rows,
        "series": {"roads": {k: v for k, v in link_series.items()}, "lots": lot_series},
        "kpis": {"mean_trip_min": round(trip_time / trips, 1) if trips else None, "vehicles_parked": round(trips),
                 "delay_vehicle_h": round(vehicle_minutes_delay / 60.0, 1), "overflow_pcu": round(sum(waiting.values()), 1),
                 "max_queue_pcu": max([r["max_queue_pcu"] for r in road_rows] or [0]),
                 "jammed_roads": sum(1 for r in road_rows if r["max_vc"] >= 0.95)},
        "method": ("Mesoscopic point-queue model, 1-min steps, BPR volume-delay t = t0(1 + 0.15 (v/c)^4), parking stock-flow with "
                   "exponential dwell; nearest open lot with space per vehicle class. Junction signals and lane changes are not modelled "
                   "(microscopic check: Eclipse SUMO, roadmap)."),
    }


def compare(a: dict, b: dict) -> dict:
    rows = []
    for k in ("mean_trip_min", "delay_vehicle_h", "max_queue_pcu", "overflow_pcu", "jammed_roads", "vehicles_parked"):
        rows.append({"kpi": k, "a": a["kpis"].get(k), "b": b["kpis"].get(k)})
    lots = []
    for la in a["lots"]:
        lb = next((x for x in b["lots"] if x["lot_id"] == la["lot_id"]), {})
        lots.append({"lot_id": la["lot_id"], "name": la["name"], "a_full_at": la["full_at"], "b_full_at": lb.get("full_at"),
                     "a_peak_pct": la["peak_pct"], "b_peak_pct": lb.get("peak_pct")})
    return {"kpis": rows, "lots": lots}
