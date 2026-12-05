"""I3 ICCC & department feeds: connectors, field mapping to a common schema, health,
and the SIM generators for feeds that are not connected in the PoC (D8 weather /
AQI / river level, D9 GPS / AVL).

Common schema of every incoming value::

    {source, type, entity_id, value, unit, lat, lon, t, extra}

Connectors: HTTP push (webhook ``POST /api/ingest/{site}/{source}``, token in
``X-Source-Token``), REST pull (poll a URL), MQTT (paho-mqtt subscriber) and
WebSocket (client). Fields are mapped with dotted paths into the payload
(``data.level``, ``readings.0.value``) or constants (``const:river_level``).
"""
from __future__ import annotations

import json
import logging
import math
import queue
import secrets
import threading
import time
from dataclasses import dataclass, field

import networkx as nx
import numpy as np

from ..geo.site_model import SiteModel

log = logging.getLogger("pushkaralu.feeds")

COMMON_FIELDS = ["type", "entity_id", "value", "unit", "lat", "lon", "timestamp"]
PROTOCOLS = ["sim", "http_push", "rest_pull", "mqtt", "websocket"]

BUILTIN_SOURCES = [
    {"key": "va", "code": "D4", "name": "Video analytics engine (counts & events)", "protocol": "sim", "interval_s": 30,
     "type": "person_count", "as_layer": False, "widget": False, "owner": "VA partner",
     "note": "SIM: counts generated from the crowd model in the VA message format; real feed via POST /api/ingest/{site}/va"},
    {"key": "vms", "code": "D5", "name": "VMS live streams", "protocol": "sim", "interval_s": 30, "type": "stream_status",
     "owner": "VMS / Police", "note": "SIM: no VMS connected; stream URLs in the camera registry are played when set"},
    {"key": "weather", "code": "D8", "name": "Weather (IMD / APSDPS)", "protocol": "sim", "interval_s": 300, "type": "weather",
     "widget": True, "owner": "IMD / APSDPS", "note": "SIM diurnal pattern"},
    {"key": "aqi", "code": "D8", "name": "Air quality (APPCB)", "protocol": "sim", "interval_s": 300, "type": "aqi", "widget": True,
     "limit_above": 150, "owner": "APPCB", "note": "SIM"},
    {"key": "river", "code": "D8", "name": "River level - Dowleswaram gauge", "protocol": "sim", "interval_s": 60, "type": "river_level",
     "widget": True, "limit_above": 15.5, "unit": "m", "owner": "Water Resources Dept / CWC", "note": "SIM gauge level"},
    {"key": "gps", "code": "D9", "name": "GPS / AVL (ambulances, patrols, SDRF, staff)", "protocol": "sim", "interval_s": 10,
     "type": "vehicle_position", "as_layer": True, "owner": "108 EMS / Police / SDRF", "note": "SIM vehicles on the network"},
    {"key": "traffic", "code": "D10", "name": "Traffic & parking counts", "protocol": "sim", "interval_s": 60, "type": "vehicle_count",
     "owner": "Traffic Police / Transport", "note": "SIM inflow by hour; ANPR / ATCS later"},
    {"key": "app", "code": "D11", "name": "Pilgrim app reports", "protocol": "http_push", "interval_s": 0, "type": "pilgrim_report",
     "owner": "Pushkaralu Authority", "note": "Mock-up app in this PoC (/#/app)"},
    {"key": "calendar", "code": "D6", "name": "Event calendar (bathing timings, VIP movement)", "protocol": "sim", "interval_s": 0,
     "type": "event", "owner": "Endowments / Police", "note": "Manual / CSV"},
    {"key": "history", "code": "D7", "name": "Historical footfall by ghat and hour", "protocol": "sim", "interval_s": 0, "type": "footfall",
     "owner": "Pushkaralu Authority", "note": "SIM profile until 2015 Pushkaralu data is shared"},
]


def resolve(payload, path: str):
    if path is None or path == "":
        return None
    if isinstance(path, str) and path.startswith("const:"):
        return path[6:]
    cur = payload
    for part in str(path).replace("$.", "").split("."):
        if part == "":
            continue
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
        if cur is None:
            return None
    return cur


def map_payload(payload, src: dict, t: float) -> list[dict]:
    """Map a payload (object, list, or object with a list at ``root_path``) to common-schema records."""
    root = resolve(payload, src.get("root_path")) if src.get("root_path") else payload
    items = root if isinstance(root, list) else [root]
    mp = src.get("mapping") or {}
    out = []
    for it in items:
        rec = {"source": src["key"], "type": resolve(it, mp.get("type")) or src.get("type") or "value", "t": t}
        for k in ("entity_id", "value", "unit", "lat", "lon", "timestamp"):
            if mp.get(k):
                rec[k] = resolve(it, mp[k])
        for k in ("value", "lat", "lon"):
            if rec.get(k) is not None:
                try:
                    rec[k] = float(rec[k])
                except (TypeError, ValueError):
                    rec[k] = None
        if rec.get("unit") is None and src.get("unit"):
            rec["unit"] = src["unit"]
        rec["entity_id"] = str(rec.get("entity_id") or src["key"])
        out.append(rec)
    return out


@dataclass
class SourceState:
    cfg: dict
    last_t: float | None = None
    last_wall: float | None = None
    count: int = 0
    errors: int = 0
    last_error: str = ""
    last_payload: object = None
    silent_until: float = -1.0
    latest: dict = field(default_factory=dict)  # entity_id -> record
    inbox: "queue.Queue" = field(default_factory=queue.Queue)
    thread: threading.Thread | None = None
    stop: threading.Event = field(default_factory=threading.Event)
    client: object = None

    def status(self, t: float) -> str:
        iv = float(self.cfg.get("interval_s") or 0)
        if self.cfg.get("enabled") is False:
            return "disabled"
        if self.errors and self.last_error and (self.last_t is None):
            return "error"
        if iv <= 0:
            return "ok" if self.count or self.cfg["protocol"] == "sim" else "waiting"
        if self.last_t is None:
            return "waiting"
        return "ok" if t - self.last_t <= 3 * iv else "stale"


class Integration:
    """Registry of sources with their connectors and latest values."""

    def __init__(self, configs: list[dict]):
        self.sources: dict[str, SourceState] = {}
        for c in configs:
            self.add(c, start=False)

    def add(self, cfg: dict, start: bool = True) -> SourceState:
        cfg = dict(cfg)
        cfg.setdefault("enabled", True)
        cfg.setdefault("mapping", {})
        if cfg.get("protocol") == "http_push" and not cfg.get("token"):
            cfg["token"] = secrets.token_urlsafe(12)
        old = self.sources.get(cfg["key"])
        if old:
            self._stop(old)
        st = SourceState(cfg)
        if old:
            st.latest, st.count, st.last_t = old.latest, old.count, old.last_t
        self.sources[cfg["key"]] = st
        if start:
            self.start(st)
        return st

    def remove(self, key: str) -> None:
        st = self.sources.pop(key, None)
        if st:
            self._stop(st)

    def _stop(self, st: SourceState) -> None:
        st.stop.set()
        try:
            if st.client is not None and hasattr(st.client, "loop_stop"):
                st.client.loop_stop()
                st.client.disconnect()
        except Exception:  # pragma: no cover - best effort
            pass

    def start(self, st: SourceState) -> None:
        p = st.cfg.get("protocol")
        if p == "mqtt" and st.cfg.get("endpoint"):
            try:
                import paho.mqtt.client as mqtt

                host, _, port = str(st.cfg["endpoint"]).replace("mqtt://", "").partition(":")
                cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

                def on_message(_c, _u, msg):
                    try:
                        st.inbox.put(json.loads(msg.payload.decode("utf-8")))
                    except Exception as exc:  # noqa: BLE001
                        st.errors += 1
                        st.last_error = f"bad JSON: {exc}"

                cli.on_message = on_message
                cli.connect_async(host, int(port or 1883))
                cli.subscribe(st.cfg.get("topic") or "#")
                cli.loop_start()
                st.client = cli
            except Exception as exc:  # noqa: BLE001
                st.errors += 1
                st.last_error = f"MQTT: {exc}"
        elif p == "websocket" and st.cfg.get("endpoint"):
            def run():
                from websockets.sync.client import connect

                while not st.stop.is_set():
                    try:
                        with connect(st.cfg["endpoint"], open_timeout=5) as ws:
                            while not st.stop.is_set():
                                try:
                                    st.inbox.put(json.loads(ws.recv(timeout=1)))
                                except TimeoutError:
                                    continue
                    except Exception as exc:  # noqa: BLE001
                        st.errors += 1
                        st.last_error = f"WebSocket: {exc}"
                        st.stop.wait(10)

            st.thread = threading.Thread(target=run, daemon=True)
            st.thread.start()

    def poll(self, t: float) -> list[dict]:
        """Drain connector inboxes and run REST pulls that are due. Returns new records."""
        out = []
        for st in list(self.sources.values()):
            if st.cfg.get("enabled") is False:
                continue
            p = st.cfg.get("protocol")
            if p == "rest_pull" and st.cfg.get("endpoint"):
                iv = max(float(st.cfg.get("interval_s") or 60), 5.0)
                if st.last_wall is None or time.time() - st.last_wall >= iv:
                    st.last_wall = time.time()
                    try:
                        import httpx

                        r = httpx.get(st.cfg["endpoint"], timeout=5)
                        r.raise_for_status()
                        st.inbox.put(r.json())
                    except Exception as exc:  # noqa: BLE001
                        st.errors += 1
                        st.last_error = f"REST: {exc}"[:300]
            while not st.inbox.empty():
                out += self.ingest(st.cfg["key"], st.inbox.get(), t)
        return out

    def ingest(self, key: str, payload, t: float) -> list[dict]:
        st = self.sources.get(key)
        if st is None:
            raise KeyError(key)
        if t < st.silent_until:
            return []
        recs = map_payload(payload, st.cfg, t)
        st.last_payload = payload
        st.last_t = t
        st.count += len(recs)
        for r in recs:
            st.latest[r["entity_id"]] = r
        return recs

    def touch(self, key: str, t: float, records: list[dict] | None = None) -> None:
        """Record a message from a built-in SIM source."""
        st = self.sources.get(key)
        if st is None or t < st.silent_until:
            return
        st.last_t = t
        st.count += len(records or [1])
        for r in records or []:
            st.latest[r["entity_id"]] = r

    def health(self, t: float) -> list[dict]:
        rows = []
        for st in self.sources.values():
            c = st.cfg
            rows.append({k: c.get(k) for k in ("key", "code", "name", "protocol", "endpoint", "topic", "interval_s", "type", "unit", "owner",
                                                "note", "as_layer", "widget", "limit_above", "limit_below", "mapping", "root_path", "enabled",
                                                "custom")}
                        | {"status": st.status(t), "last_t": st.last_t, "messages": st.count, "errors": st.errors, "last_error": st.last_error,
                           "token": c.get("token") if c.get("protocol") == "http_push" else None,
                           "latest": list(st.latest.values())[-20:],
                           "last_payload": st.last_payload if isinstance(st.last_payload, (dict, list)) else None})
        return rows


# ---------------------------------------------------------------------- SIM environment (D8)
class Environment:
    def __init__(self, seed: int = 7, river_base_m: float = 14.2):
        self.rng = np.random.default_rng(seed)
        self.river_base = river_base_m
        self.river_extra = 0.0
        self.river_target = 0.0
        self.values: dict[str, dict] = {}

    def step(self, t: float, dt: float) -> dict:
        h = (t / 3600.0) % 24
        temp = 27.5 + 5.5 * math.sin((h - 9) / 24 * 2 * math.pi) + float(self.rng.normal(0, 0.15))
        hum = 72 - 14 * math.sin((h - 9) / 24 * 2 * math.pi)
        aqi = 85 + 35 * math.exp(-((h - 8.5) ** 2) / 6) + 25 * math.exp(-((h - 19.5) ** 2) / 5)
        # river level relaxes towards the target (scenario: release from the barrage)
        k = min(1.0, dt / 900.0)
        self.river_extra += (self.river_target - self.river_extra) * k
        level = self.river_base + 0.05 * math.sin(t / 5400.0) + self.river_extra
        self.values = {
            "weather": {"temperature_c": round(temp, 1), "humidity_pct": round(hum, 0), "rain_mm_h": 0.0, "wind_kmh": round(9 + 4 * math.sin(h / 3), 1)},
            "aqi": {"aqi": round(aqi), "pm25": round(aqi * 0.42, 1)},
            "river": {"level_m": round(level, 2), "trend_m_h": round((self.river_target - self.river_extra) * 4, 2)},
        }
        return self.values


# ---------------------------------------------------------------------- SIM GPS / AVL (D9)
@dataclass
class Vehicle:
    id: str
    name: str
    kind: str  # ambulance | patrol | sdrf | staff
    agency: str
    speed: float
    home: int
    node: int
    path: list = field(default_factory=list)
    along: float = 0.0
    x: float = 0.0
    y: float = 0.0
    task: str | None = None
    target: tuple[float, float] | None = None


class Fleet:
    def __init__(self, model: SiteModel, seed: int = 11):
        self.model = model
        self.g = model.graph(allow_emergency=True)
        self.rng = np.random.default_rng(seed)
        nodes = [n for n in self.g.nodes if self.g.degree(n) > 0]
        self.nodes = nodes
        self.vehicles: dict[str, Vehicle] = {}
        if not nodes:
            return

        def near(kind: str) -> int:
            pts = [f for f in model.areas.values() if f.node is not None]
            return pts[0].node if pts else nodes[0]

        spec = [("AMB-1", "108 Ambulance 1", "ambulance", "Health", 3.0), ("AMB-2", "108 Ambulance 2", "ambulance", "Health", 3.0),
                ("PTL-1", "Police patrol 1", "patrol", "Police", 1.3), ("PTL-2", "Police patrol 2", "patrol", "Police", 1.3),
                ("PTL-3", "Police patrol 3", "patrol", "Police", 1.3), ("SDRF-1", "SDRF team 1", "sdrf", "SDRF", 1.4),
                ("MED-1", "Medical team 1", "staff", "Health", 1.2), ("VOL-1", "Volunteer squad 1", "staff", "Volunteers", 1.1)]
        for i, (vid, name, kind, ag, sp) in enumerate(spec):
            n = nodes[int(self.rng.integers(len(nodes)))] if kind != "ambulance" else nodes[i % len(nodes)]
            p = self.g.nodes[n]
            self.vehicles[vid] = Vehicle(vid, name, kind, ag, sp, n, n, x=p["x"], y=p["y"])

    def nearest(self, x: float, y: float, kinds: tuple[str, ...] | None = None, agency: str | None = None) -> tuple[Vehicle, float] | None:
        best = None
        tgt = min(self.nodes, key=lambda n: (self.g.nodes[n]["x"] - x) ** 2 + (self.g.nodes[n]["y"] - y) ** 2) if self.nodes else None
        if tgt is None:
            return None
        rg = self.g.reverse(copy=False)
        dist = nx.single_source_dijkstra_path_length(rg, tgt, weight="length")
        for v in self.vehicles.values():
            if kinds and v.kind not in kinds:
                continue
            if agency and v.agency != agency:
                continue
            d = dist.get(v.node)
            if d is None:
                continue
            if v.task:
                d += 1e5  # busy vehicles last
            if best is None or d < best[1]:
                best = (v, d)
        return best

    def dispatch(self, vid: str, x: float, y: float, task: str | None) -> float | None:
        v = self.vehicles[vid]
        tgt = min(self.nodes, key=lambda n: (self.g.nodes[n]["x"] - x) ** 2 + (self.g.nodes[n]["y"] - y) ** 2)
        try:
            path = nx.dijkstra_path(self.g, v.node, tgt, weight="length")
        except nx.NetworkXNoPath:
            return None
        v.path, v.along, v.task, v.target = path, 0.0, task, (x, y)
        length = sum(self.g[a][b]["length"] for a, b in zip(path[:-1], path[1:]))
        return length / v.speed

    def step(self, dt: float) -> None:
        for v in self.vehicles.values():
            if len(v.path) < 2:
                if v.task is None and v.kind in ("patrol", "staff") and self.nodes:
                    nb = list(self.g.successors(v.node))
                    if nb:
                        v.path = [v.node, nb[int(self.rng.integers(len(nb)))]]
                        v.along = 0.0
                continue
            move = v.speed * dt
            while move > 0 and len(v.path) >= 2:
                a, b = v.path[0], v.path[1]
                L = self.g[a][b]["length"]
                if v.along + move >= L:
                    move -= L - v.along
                    v.path.pop(0)
                    v.node = b
                    v.along = 0.0
                else:
                    v.along += move
                    move = 0
            if len(v.path) >= 2:
                a, b = v.path[0], v.path[1]
                L = self.g[a][b]["length"] or 1.0
                f = v.along / L
                pa, pb = self.g.nodes[a], self.g.nodes[b]
                v.x, v.y = pa["x"] + (pb["x"] - pa["x"]) * f, pa["y"] + (pb["y"] - pa["y"]) * f
            else:
                p = self.g.nodes[v.node]
                v.x, v.y = p["x"], p["y"]

    def records(self, t: float) -> list[dict]:
        out = []
        for v in self.vehicles.values():
            lon, lat = self.model.proj.xy_to_lonlat(v.x, v.y)
            out.append({"source": "gps", "type": "vehicle_position", "entity_id": v.id, "value": None, "lat": float(lat), "lon": float(lon), "t": t,
                        "extra": {"name": v.name, "kind": v.kind, "agency": v.agency, "task": v.task, "moving": len(v.path) >= 2}})
        return out
