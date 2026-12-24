"""In-memory runtime state of the twin (single event-loop thread), backed by the document store."""
import math
import random
from collections import deque, defaultdict
from datetime import datetime, timedelta

import networkx as nx
import numpy as np
import shapely
from shapely.geometry import Point, LineString, Polygon, shape
from shapely.strtree import STRtree

from .. import db
from ..config import SIM_START, SIM_STEP_SECONDS, TICK_REAL_SECONDS, RANDOM_SEED, IST
from ..geo import from_gj, gj, to_ll, to_xy

KINDS = ["zones", "layers", "cameras", "gates", "pa", "vms", "facilities", "teams", "vehicles", "parking", "corridors",
         "queue_segments", "procession_routes", "calendar", "rules", "playbooks", "settings", "temp_assets", "users",
         "env_data", "network", "darshan_slots", "scenarios", "routing_table", "message_templates",
         "alerts", "tasks", "diversions", "cases", "messages", "counters", "forecast_eval", "suitability_runs",
         "sim_runs", "packages", "feeds_cfg", "calibrations", "base_meta", "lanes", "poc_meta", "poc_layout", "poc_counts"]

GRID_M = 7.0  # display / aggregation grid for heatmap & coverage (FRS: 2 m; coarser here for browser rendering)
SEV_ORDER = ["Low", "Medium", "High", "Critical"]


def _valid(g):
    if g.is_valid:
        return g
    v = g.buffer(0)
    return v if v.is_valid and not v.is_empty else shapely.make_valid(g)


class World:
    def __init__(self):
        self.rng = random.Random(RANDOM_SEED + 7)
        self.subscribers = set()
        self.pending_events = []
        self.load()

    # ------------------------------------------------------------------ loading
    def load(self):
        self.d = {k: db.load_kind(k) for k in KINDS}
        self.settings = self.d["settings"].get("settings", {})
        st = self.d["counters"].get("clock")
        self.t = datetime.fromisoformat(st["t"]) if st else SIM_START
        self.tick_n = st["tick"] if st else 0
        if st:
            self._move_to_today(st)
        self.running = True
        self.tick_seconds = TICK_REAL_SECONDS
        self.ff_ticks = 0
        self._build_geometry()
        self._build_network()
        self._init_live()
        from ..services import waterlevel
        waterlevel.apply(self, force=True)      # builds walkable (flat + dry steps), danger strip and grid
        self._build_flow()
        from ..services import org
        org.ensure(self)                         # user hierarchy and allotted areas

    def _build_geometry(self):
        self.zone_geom, self.zone_walk, self.zone_flat = {}, {}, {}
        for z in self.d["zones"].values():
            self.zone_geom[z["id"]] = _valid(from_gj(z["geometry"]))
            self.zone_flat[z["id"]] = _valid(from_gj(z["walkable"])) if z.get("walkable") else self.zone_geom[z["id"]]
            self.zone_walk[z["id"]] = self.zone_flat[z["id"]]
        self.zone_tiers = defaultdict(list)
        for l in self.d["layers"].values():
            if l["layer"] == "step_tiers" and l["zone_id"] in self.zone_geom:
                self.zone_tiers[l["zone_id"]].append({"id": l["id"], "tier": l["tier"], "elev": l["elevation_m"],
                                                      "geom": _valid(from_gj(l["geometry"]))})
        for v in self.zone_tiers.values():
            v.sort(key=lambda t: t["tier"])
        self.buildings = [_valid(from_gj(l["geometry"])) for l in self.d["layers"].values() if l["layer"] == "buildings"]
        self.btree = STRtree(self.buildings) if self.buildings else None
        self.water = [_valid(from_gj(l["geometry"])) for l in self.d["layers"].values() if l["layer"] == "water"]
        self.danger = {l["id"]: _valid(from_gj(l["geometry"])) for l in self.d["layers"].values() if l["layer"] == "danger"}
        self.cam_xy = {c["id"]: from_gj(c["geometry"]) for c in self.d["cameras"].values()}
        # P-03 denominator = calibrated monitored area from P-09 (never the UC-03 viewshed)
        self.cam_mon = {c["id"]: self._monitored(c) for c in self.d["cameras"].values()}
        self.cam_cov = {c["id"]: _valid(from_gj(c["coverage"])) for c in self.d["cameras"].values()}
        self.zone_parts = {}
        self.water_sub = {}
        self.water_info = {}

    def _monitored(self, c):
        if c.get("planned") or c.get("calib_status") != "Calibrated" or not c.get("monitored") or c.get("on_preset") is False:
            return Polygon()
        return _valid(from_gj(c["monitored"]))

    def refresh_camera(self, cid):
        """Re-read one camera's calibration (new version approved / preset change) and rebuild affected grids."""
        c = self.d["cameras"][cid]
        old = self.cam_mon.get(cid, Polygon())
        self.cam_mon[cid] = self._monitored(c)
        zids = [z for z, g in self.zone_walk.items() if (not old.is_empty and old.intersects(g)) or (not self.cam_mon[cid].is_empty and self.cam_mon[cid].intersects(g))]
        if zids:
            self._build_grid(zids)

    def _build_flow(self):
        """Prevailing pedestrian flow bearing per zone (towards the water / nearest ghat) for simulated VA direction."""
        from ..geo import bearing
        from shapely.ops import nearest_points
        water = shapely.union_all(self.water) if self.water else None
        ghats = {zid: g.centroid for zid, g in self.zone_geom.items() if self.d["zones"][zid]["type"] in ("ghat", "temple")}
        self.zone_flow = {}
        for zid, g in self.zone_geom.items():
            c = g.centroid
            if water is not None and g.distance(water) < 60:
                tgt = nearest_points(c, water)[1]
            else:
                cands = [p for z, p in ghats.items() if z != zid and self.d["zones"][z]["aoi"] == self.d["zones"][zid]["aoi"]]
                tgt = min(cands, key=lambda p: p.distance(c)) if cands else c
            self.zone_flow[zid] = bearing(c.x, c.y, tgt.x, tgt.y)

    def _build_grid(self, zids=None):
        """Per-zone sample grid on walkable area (flat + dry steps) + which calibrated cameras see each point."""
        if zids is None or not hasattr(self, "grid"):
            self.grid = {}
            zids = list(self.zone_walk)
        cam_ids = list(self.d["cameras"].keys())
        for zid in zids:
            walk = self.zone_walk[zid]
            minx, miny, maxx, maxy = walk.bounds
            xs, ys = np.meshgrid(np.arange(minx + GRID_M / 2, maxx, GRID_M), np.arange(miny + GRID_M / 2, maxy, GRID_M))
            xs, ys = xs.ravel(), ys.ravel()
            inside = shapely.contains_xy(walk, xs, ys)
            xs, ys = xs[inside], ys[inside]
            cover = []
            for cid in cam_ids:
                mon = self.cam_mon[cid]
                if mon.is_empty or not mon.intersects(walk):
                    continue
                m = shapely.contains_xy(mon, xs, ys)
                if m.any():
                    cover.append((cid, m))
            # water-edge proximity weight for local hotspots (people cluster at the steps)
            edge_w = np.ones(len(xs))
            dz = [g for k, g in self.danger.items() if k[3:] == zid[2:]]
            if dz:
                d = shapely.distance(dz[0], shapely.points(xs, ys))
                edge_w = 1.0 + 0.45 * np.exp(-d / 12.0)
            lon, lat = to_ll(xs, ys)
            self.grid[zid] = {"x": xs, "y": ys, "lon": np.round(lon, 6), "lat": np.round(lat, 6), "cover": cover,
                              "edge_w": edge_w, "vals": np.full(len(xs), np.nan)}
        self._build_edge_samples()

    def _build_edge_samples(self):
        """P-08 edge-density assignment: each walking edge samples the grid cells it crosses."""
        if not hasattr(self, "edge_line"):
            return
        from scipy.spatial import cKDTree
        zl, idx, pts = [], [], []
        for zid, g in self.grid.items():
            for i in range(len(g["x"])):
                zl.append(zid)
                idx.append(i)
            pts.append(np.c_[g["x"], g["y"]])
        if not pts:
            self.edge_samples = {}
            return
        allp = np.vstack(pts)
        tree = cKDTree(allp)
        self.edge_samples = {}
        for eid, ln in self.edge_line.items():
            e = self.edges[eid]
            if e.get("kind") == "highway":
                continue
            n = max(2, int(ln.length / 4))
            sp = np.array([ln.interpolate(k / (n - 1), normalized=True).coords[0] for k in range(n)])
            d, j = tree.query(sp, distance_upper_bound=GRID_M)
            ok = np.isfinite(d)
            self.edge_samples[eid] = [(zl[jj], idx[jj]) for jj in j[ok]]
        steps = shapely.union_all([t["geom"] for v in self.zone_tiers.values() for t in v]) if self.zone_tiers else None
        for eid, ln in self.edge_line.items():
            self.edges[eid]["steps"] = bool(steps is not None and ln.interpolate(0.5, normalized=True).within(steps.buffer(1)))

    def _build_network(self):
        net = self.d["network"].get("network", {"nodes": [], "edges": []})
        G = nx.Graph()
        for n in net["nodes"]:
            G.add_node(n["id"], x=n["x"], y=n["y"], aoi=n["aoi"])
        for e in net["edges"]:
            G.add_edge(e["a"], e["b"], **e)
        self.G = G
        self.edges = {e["id"]: e for e in net["edges"]}
        self.node_ids = list(G.nodes)
        self.node_xy = np.array([[G.nodes[n]["x"], G.nodes[n]["y"]] for n in self.node_ids]) if self.node_ids else np.zeros((0, 2))
        self.vehicle_nodes = [n for n in self.node_ids if any(G.edges[n, m].get("vehicle") for m in G.neighbors(n))]
        self.vehicle_xy = np.array([[G.nodes[n]["x"], G.nodes[n]["y"]] for n in self.vehicle_nodes])
        self.edge_line = {e["id"]: LineString(e["geometry_xy"]) if e.get("geometry_xy") else      # real (curved) road geometry when known
                          LineString([(G.nodes[e["a"]]["x"], G.nodes[e["a"]]["y"]), (G.nodes[e["b"]]["x"], G.nodes[e["b"]]["y"])])
                          for e in net["edges"]}

    def _init_live(self):
        self.zone_state = {}
        for zid in self.d["zones"]:
            self.zone_state[zid] = {"density": 0.0, "smoothed": 0.0, "count": 0, "coverage": 0.0, "cls": "Normal",
                                    "trend10": 0.0, "stale": False, "flow_conflict": 0.0, "last_update": None,
                                    "hist": deque(maxlen=400), "risk": 0.0, "risk_factors": {}, "forecast": None}
        self.truth = {zid: 0.0 for zid in self.d["zones"]}       # simulator ground truth
        self.cam_state = {cid: {"count": 0, "density": 0.0, "dir": 0.0, "spread": 0.2, "last": None, "msgs": 0}
                          for cid in self.d["cameras"]}
        self.scn = {"surges": {}, "diverted": {}, "regulated": set(g["id"] for g in self.d["gates"].values() if g.get("status") == "Regulated"),
                    "holding_open": set(), "jams": {}, "queue_mult": 1.0, "river_boost": 0.0, "rain": 0.0, "conflict": {},
                    "drill": None}
        self.holding_occ = {zid: 0.0 for zid, z in self.d["zones"].items() if z["type"] == "holding"}
        self.parking_occ = {pid: p["capacity"] * 0.25 for pid, p in self.d["parking"].items()}
        self.road_ratio = {eid: 1.0 for eid, e in self.edges.items() if e.get("vehicle")}
        self.queue_total = 2300.0
        self.queue_outside = 0.0       # people bunched outside the queue entry when the lanes are full
        self.queue_metrics = {}
        self.queue_state = {}
        self.weather = {"temp_c": 24.0, "humidity": 78.0, "rain_mmh": 0.0, "wind_kmh": 8.0, "heat_index": 25.0}
        self.river_level = 3.1
        self.processions = {}
        self.closures = {}         # edge_id -> reason
        self.avoid_zones = {}      # zone_id -> reason (diversions)
        self.restricted_edges = {} # edge_id -> reason (emergency corridors)
        self.heat = []
        self.edge_density = {}
        self.gate_flow = {g: {"in_pm": 0.0, "out_pm": 0.0, "net_pm": 0.0, "in_total": 0, "out_total": 0} for g in self.d["gates"]}
        self.cond_since = {}
        self.suppress_until = {}
        self.last_event_alert = {}
        self.feeds = {}
        self.scene_index = deque(maxlen=3000)
        self.forecast_model = None
        self.forecast_pending = deque(maxlen=20000)
        self.forecast_errors = defaultdict(list)
        self.team_paths = {}
        self.vehicle_paths = {}
        self.integration_samples = deque(maxlen=2000)
        self.last_heat_full = []

    def _move_to_today(self, st):
        """A twin saved on an earlier day (or with another start) is moved to today's start: the clock and the ritual
        calendar shift by the same amount, so elapsed twin time, events and forecasts stay consistent."""
        old = datetime.fromisoformat(st["start"]) if st.get("start") else self.t - timedelta(seconds=self.tick_n * SIM_STEP_SECONDS)
        delta = SIM_START - old
        if abs(delta.total_seconds()) < 1:
            return
        self.t = self.t + delta
        for e in self.d.get("calendar", {}).values():
            if e.get("start"):
                e["start"] = (datetime.fromisoformat(e["start"]) + delta).isoformat()
                db.save_doc("calendar", e)
        days = round(delta.total_seconds() / 86400)
        if days:                                     # planning validity dates move by whole days
            from datetime import date
            for kind in ("zones", "temp_assets"):
                for o in self.d.get(kind, {}).values():
                    moved = False
                    for k in ("valid_from", "valid_to"):
                        try:
                            o[k] = (date.fromisoformat(o[k]) + timedelta(days=days)).isoformat()
                            moved = True
                        except (TypeError, ValueError, KeyError):
                            pass
                    if moved:
                        db.save_doc(kind, o)
        self.persist_clock()

    # ------------------------------------------------------------------ clock helpers
    @property
    def tsec(self):
        return int((self.t - SIM_START).total_seconds())

    def iso(self, t=None):
        return (t or self.t).astimezone(IST).isoformat(timespec="seconds")

    def tsec_to_iso(self, tsec):
        return (SIM_START + timedelta(seconds=tsec)).astimezone(IST).isoformat(timespec="seconds")

    def hour(self, t=None):
        t = (t or self.t).astimezone(IST)
        return t.hour + t.minute / 60 + t.second / 3600

    def advance(self):
        self.t += timedelta(seconds=SIM_STEP_SECONDS)
        self.tick_n += 1

    def persist_clock(self):
        db.save_doc("counters", {"id": "clock", "t": self.t.isoformat(), "tick": self.tick_n, "start": SIM_START.isoformat()})

    # ------------------------------------------------------------------ doc helpers
    def save(self, kind, obj):
        self.d[kind][obj["id"]] = obj
        db.save_doc(kind, obj)
        if kind == "settings":
            self.settings = obj

    def remove(self, kind, id_):
        self.d[kind].pop(id_, None)
        db.delete_doc(kind, id_)

    def next_id(self, prefix, width=4):
        c = self.d["counters"].get(prefix, {"id": prefix, "n": 0})
        c["n"] += 1
        self.save("counters", c)
        return f"{prefix}-{c['n']:0{width}d}"

    # ------------------------------------------------------------------ pub/sub
    def emit(self, etype, payload):
        self.pending_events.append({"type": etype, "t": self.iso(), **payload})

    def log(self, kind, ref, text, data=None):
        db.log_event(self.tsec, kind, ref, text, data)

    def outbox(self, channel, target, text, ref=None, template=None, status="sent"):
        mid = self.next_id("MSG", 5)
        m = {"id": mid, "tsec": self.tsec, "time": self.iso(), "channel": channel, "target": target, "text": text,
             "ref": ref, "template": template, "status": status}
        self.save("messages", m)
        if channel == "VMS" and target in self.d["vms"]:
            v = self.d["vms"][target]
            v["message"] = text
            self.save("vms", v)
        self.emit("message", {"message": m})
        return m

    # ------------------------------------------------------------------ geo helpers
    def nearest_node(self, x, y, vehicle=False, aoi=None):
        arr, ids = (self.vehicle_xy, self.vehicle_nodes) if vehicle else (self.node_xy, self.node_ids)
        if len(ids) == 0:
            return None
        d = (arr[:, 0] - x) ** 2 + (arr[:, 1] - y) ** 2
        return ids[int(np.argmin(d))]

    def node_point(self, nid):
        n = self.G.nodes[nid]
        return n["x"], n["y"]

    def zone_at(self, x, y):
        p = Point(x, y)
        for zid, g in self.zone_geom.items():
            if g.contains(p):
                return zid
        best, bd = None, 60.0
        for zid, g in self.zone_geom.items():
            d = g.distance(p)
            if d < bd:
                best, bd = zid, d
        return best

    def zone_center(self, zid):
        c = self.zone_geom[zid].centroid
        return c.x, c.y

    def bands(self, zid):
        z = self.d["zones"][zid]
        return self.settings["density_bands"].get(z["type"], self.settings["density_bands"]["ghat"])

    def classify(self, zid, dens):
        b = self.bands(zid)
        if dens >= b["critical"]:
            return "Critical"
        if dens >= b["high"]:
            return "High"
        if dens >= b["moderate"]:
            return "Moderate"
        return "Normal"

    def camera_ll(self, cid):
        p = self.cam_xy[cid]
        return list(to_ll(p.x, p.y))

    def in_danger_strip(self, x, y):
        p = Point(x, y)
        return any(g.buffer(2).contains(p) for g in self.danger.values())
