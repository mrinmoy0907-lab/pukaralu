"""Engine: advances the sim clock, runs the pipeline / rules / lifecycle and broadcasts live state."""
import asyncio
import json
import logging
import time

from .. import db
from ..geo import to_ll
from ..services import risk
from ..services.forecast import Forecaster
from . import ops, pipeline, rules, scheduler, simulator, dynamics
from .world import World

log = logging.getLogger("pdt.engine")


class Engine:
    def __init__(self):
        self.world = None
        self.forecaster = Forecaster()
        self.task = None
        self.clients = set()
        self.last_tick_ms = 0

    def start(self):
        self.world = World()
        if "Q-02" not in self.world.d["rules"]:        # rule added after older demo databases were seeded
            r = dict(id="Q-02", name="Queue full predicted", type="threshold", metric="queue_full_min", op="<=", value=10,
                     scope={"aoi": "AOI-2"}, mode="all", min_duration_min=1, severity="Medium", owner="Temple Trust",
                     playbook="PB-QUEUE", active=True, version=1, notify=["Control room"], updated_by="upgrade", history=[])
            self.world.d["rules"]["Q-02"] = r
            self.world.save("rules", r)
        if "CR-05" not in self.world.d["rules"]:
            r = dict(id="CR-05", name="Hotspot above Critical in a camera view", type="threshold", metric="local_density", op=">=", value="band:critical",
                     scope={"zone_types": ["ghat", "plaza", "sector", "temple", "queue", "holding"]}, mode="all", min_duration_min=1, severity="High",
                     owner="zone", playbook="PB-CROWD", active=True, version=1, notify=["Control room"], updated_by="upgrade", history=[])
            self.world.d["rules"]["CR-05"] = r
            self.world.save("rules", r)
        if "FL-01" not in self.world.d["rules"]:
            r = dict(id="FL-01", name="Flow reversal – people turning back", type="threshold", metric="flow_reversal", op="==", value=1,
                     scope={"zone_types": ["ghat", "plaza", "temple", "queue"]}, mode="all", min_duration_min=1, severity="High",
                     owner="zone", playbook="PB-CROWD", active=True, version=1, notify=["Control room"], updated_by="upgrade", history=[])
            self.world.d["rules"]["FL-01"] = r
            self.world.save("rules", r)
        for r in (dict(id="EV-08", name="Weapon seen (religious items such as trishul exempt)", type="event", event_type="weapon", scope={}, mode="all",
                       min_duration_min=0, severity="Critical", owner="Police", playbook="PB-POLICE", active=True),
                  dict(id="EV-09", name="Traffic jam on approach road", type="event", event_type="traffic_jam", scope={}, mode="all",
                       min_duration_min=0, severity="Medium", owner="Traffic", playbook="PB-TRAFFIC", active=True)):
            if r["id"] not in self.world.d["rules"]:
                r.update(version=1, notify=["Control room"], updated_by="upgrade", history=[])
                self.world.d["rules"][r["id"]] = r
                self.world.save("rules", r)
        for rid, dept in (("weapon", "Police"), ("traffic_jam", "Traffic")):
            if rid not in self.world.d["routing_table"]:
                self.world.d["routing_table"][rid] = {"id": rid, "dept": dept}
                self.world.save("routing_table", self.world.d["routing_table"][rid])
        from ..services import agents
        agents.stop(self.world)
        simulator.init_feeds(self.world)
        from ..poc import m0
        try:
            m0.init(self.world)
        except Exception:                                  # the twin must start even if the corridor layout is broken
            log.exception("POC corridor model failed to start")
        from ..services import inbox as _inbox
        _inbox.request_apply()
        from ..services import metafusion as _mf
        try:
            _mf.startup(self.world)                        # Metafusion: extra rules, Excel ↔ Metafusion camera links
        except Exception:
            log.exception("Pro model start-up")                             # a reloaded twin re-reads what the map-layer folders give it
        self.forecaster.train(self.world)
        # warm-up so screens open with data, forecasts and history
        for _ in range(int(self.world.settings.get("warmup_ticks", 70))):
            self.tick(broadcast=False)
        self.forecaster.run_all(self.world)
        from ..services import videova
        videova.start(self.world)       # real video feeds in the video_feeds folder (if any)

    def reload(self):
        clients = self.clients
        self.start()
        self.clients = clients

    # ---------------------------------------------------------------- tick
    def jump(self, hour):
        """Move the twin's clock forward to the next time it is `hour` o'clock (IST) – e.g. 06:00 peak snan or 18:30
        evening aarti. Crowd zones are put at their level for that time, the corridor chain is re-warmed to the new clock,
        and 10 minutes are run so measurements, forecasts and bottlenecks are current."""
        from datetime import timedelta
        from ..config import SIM_STEP_SECONDS
        from ..poc import m0, scenarios as poc_scn
        w = self.world
        st = poc_scn.S(w)
        if st.get("m1") or st.get("m2"):
            raise ValueError("End the running ghat flood / shuttle incident scenario before changing the time of day")
        settle_ticks = 20
        dh = (float(hour) - w.hour()) % 24
        sec = int(dh * 3600) - settle_ticks * SIM_STEP_SECONDS
        if sec < 0:
            sec += 24 * 3600
        sec -= sec % SIM_STEP_SECONDS
        w.t += timedelta(seconds=sec)
        simulator.settle(w)
        try:
            m0.init(w)
        except Exception:  # pragma: no cover
            log.exception("POC corridor model failed to re-warm")
        for _ in range(settle_ticks):
            self.tick(broadcast=False)
        self.forecaster.run_all(w)
        w.persist_clock()
        w.log("sim", "clock", f"Twin clock moved to {w.iso()[11:16]} (+{sec / 3600:.1f} h)")
        return w.iso()

    def tick(self, broadcast=True):
        w = self.world
        t0 = time.time()
        w.advance()
        from ..poc import m0, scenarios as poc_scn
        m0.tick(w)
        poc_scn.tick(w)
        simulator.tick(w)
        from ..services import videova
        videova.drain(w)
        from ..services import inbox
        inbox.drain_va(w)
        inbox.apply_pending(w)
        from ..services import metafusion
        metafusion.tick(w)
        from ..services import agents
        agents.step(w)
        pipeline.aggregate(w)
        pipeline.apply_feed_staleness(w)
        scheduler.tick(w)
        rules.evaluate(w)
        ops.tick(w)
        if w.tick_n % 2 == 0:
            risk.compute(w)
            self._facility_load()
            from ..services import capacity
            for zid, st in w.zone_state.items():
                st["use_pct"] = capacity.live_use(w, zid)
        if w.tick_n % 10 == 0:
            self.forecaster.run_all(w)
            try:
                from ..services import missing
                missing.refresh_areas(w)
            except Exception as e:  # pragma: no cover
                log.warning("missing-person area refresh failed: %s", e)
        self.forecaster.evaluate(w)
        try:
            from ..services import assistant
            assistant.describe_scenes(w)
        except Exception as e:  # pragma: no cover
            log.warning("scene description failed: %s", e)
        rows = [{"tsec": w.tsec, "zone_id": zid, "density": round(st["smoothed"], 3), "count": st["count"],
                 "coverage": st["coverage"], "cls": st["cls"], "risk": st.get("risk", 0),
                 "forecast30": (st.get("forecast") or {}).get("horizons", {}).get(30, {}).get("p50")}
                for zid, st in w.zone_state.items()]
        db.add_density_rows(rows)
        if w.tick_n % 10 == 0:
            w.persist_clock()
        self.last_tick_ms = int((time.time() - t0) * 1000)

    def _facility_load(self):
        w = self.world
        prof = dynamics.day_profile(w.hour(), w.settings.get("day_profile", "shahi_snan"))
        open_med = [a for a in w.d["alerts"].values() if a["type"] == "fall" and a["status"] in ops.OPEN_STATES]
        for f in w.d["facilities"].values():
            if f["type"] == "medical_post":
                f["load_pct"] = round(min(100, 15 + 45 * prof + 18 * len(open_med) + w.rng.uniform(-3, 3)), 0)

    # ---------------------------------------------------------------- state payload
    def state(self):
        w = self.world
        zones = {}
        for zid, st in w.zone_state.items():
            fc = st.get("forecast") or {}
            zones[zid] = {"d": round(st["smoothed"], 2), "c": st["count"], "cov": st["coverage"], "cls": st["cls"],
                          "lc": st.get("low_conf", False), "use": st.get("use_pct"),
                          "tr": round(st["trend10"], 0), "st": st["stale"], "fc": st["flow_conflict"], "r": st.get("risk", 0),
                          "rc": st.get("risk_color", "Green"), "f30": (fc.get("horizons") or {}).get(30, {}).get("p50"),
                          "ttc": fc.get("time_to_critical_min"), "est": st.get("est"),
                          "f60": (fc.get("horizons") or {}).get(60, {}).get("p50"), "f120": (fc.get("horizons") or {}).get(120, {}).get("p50"),
                          "sp": (st.get("outlook") or {}).get("peak"), "spc": (st.get("outlook") or {}).get("peak_cls"),
                          "spt": (st.get("outlook") or {}).get("peak_in_min")}
        teams = []
        for t in w.d["teams"].values():
            lon, lat = to_ll(t["x"], t["y"])
            teams.append({"id": t["id"], "type": t["type"], "status": t["status"], "lon": round(lon, 6), "lat": round(lat, 6),
                          "manual": t.get("manual", False)})
        vehicles = []
        for v in w.d["vehicles"].values():
            lon, lat = to_ll(v["x"], v["y"])
            vehicles.append({"id": v["id"], "type": v["type"], "status": v["status"], "lon": round(lon, 6), "lat": round(lat, 6)})
        holding = {}
        for hid, occ in w.holding_occ.items():
            z = w.d["zones"][hid]
            cap = z.get("capacity") or z["net_area_m2"] * w.settings["safe_density"]["holding"]
            holding[hid] = {"occ": int(occ), "cap": int(cap), "pct": round(occ / cap * 100, 1), "open": hid in w.scn["holding_open"]}
        parking = {pid: {"occ": int(o), "cap": w.d["parking"][pid]["capacity"], "pct": round(o / w.d["parking"][pid]["capacity"] * 100, 1)}
                   for pid, o in w.parking_occ.items()}
        # VA → density: each camera's people count ÷ the ground area it sees = its density (the heat map and the
        # zone densities are built from these numbers)
        stale_after = w.settings.get("stale_factor", 2) * 30
        cams = {}
        for cid, st in w.cam_state.items():
            cam = w.d["cameras"][cid]
            if cam.get("planned"):
                continue
            fresh = st.get("last") is not None and w.tsec - st["last"] <= stale_after and cam.get("status") != "offline"
            cams[cid] = {"n": int(st.get("count") or 0), "d": round(float(st.get("density") or 0.0), 2),
                         "a": int(cam.get("monitored_area_m2") or 0), "z": cam.get("zone_id"), "ok": bool(fresh),
                         "c": w.classify(cam["zone_id"], float(st.get("density") or 0.0)) if cam.get("zone_id") in w.d["zones"] else None}
            if cam.get("live_source") in ("video", "va_file") and cid in w.cam_xy:      # real data: name, place, where it came from
                lon, lat = w.camera_ll(cid)
                cams[cid].update(src=cam["live_source"], nm=cam.get("name"), ll=[round(lon, 6), round(lat, 6)], vf=cam.get("video_feed"), inz=bool(cam.get("zones_seen")))
        open_alerts = [ops.summary(a) for a in w.d["alerts"].values() if a["status"] in ops.OPEN_STATES]
        open_alerts.sort(key=lambda a: (-["Low", "Medium", "High", "Critical"].index(a["severity"]), -a["created_tsec"]))
        integ = round(100 * sum(w.integration_samples) / max(len(w.integration_samples), 1), 1)
        return {
            "type": "state", "t": w.iso(), "tsec": w.tsec, "tick": w.tick_n, "running": w.running, "tick_seconds": w.tick_seconds,
            "mode": w.settings.get("mode"), "profile": w.settings.get("day_profile"), "zones": zones, "heat": w.heat,
            "heat_est": getattr(w, "heat_est", []), "people": getattr(w, "people", []), "cams": cams,
            "offline_cams": [c for c, cam in w.d["cameras"].items() if cam.get("status") == "offline"],
            "teams": teams, "vehicles": vehicles, "processions": list(w.processions.values()),
            "gates": {g["id"]: g["status"] for g in w.d["gates"].values()}, "holding": holding, "parking": parking,
            "roads": w.road_ratio, "queue": w.queue_state, "gate_flow": w.gate_flow, "water": w.water_info,
            "forecast_gate": bool(w.settings.get("forecast_gate", {}).get("passed")), "weather_source": w.weather.get("source", "SIM"), "queue_total": int(w.queue_total), "weather": w.weather,
            "river_level": w.river_level, "feeds": {f["id"]: f["status"] for f in w.feeds.values()}, "integration_health": integ,
            "open_alerts": open_alerts[:120], "closures": list(w.closures), "avoid_zones": w.avoid_zones,
            "restricted_edges": list(w.restricted_edges), "vms": {v["id"]: v.get("message", "") for v in w.d["vms"].values()},
            "drill": bool(w.scn.get("drill")), "surges": list(w.scn["surges"]), "tick_ms": self.last_tick_ms,
            "diversions": [d for d in w.d["diversions"].values() if d["status"] in ("Proposed", "Approved", "Executed", "Verified")],
            "events": w.pending_events,
        }

    async def broadcast(self):
        payload = json.dumps(self.state(), default=str)
        self.world.pending_events = []
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    async def weather_task(self):
        """D-21 public route: current weather from Open-Meteo (free, no key) every 15 min; SIM if unreachable."""
        import httpx
        from ..config import LIVE_WEATHER
        from ..geo import LON0, LAT0
        while True:
            mode = LIVE_WEATHER if LIVE_WEATHER != "auto" else self.world.settings.get("live_weather", "auto")
            if mode in ("auto", "on"):
                try:
                    async with httpx.AsyncClient(timeout=8) as c:
                        r = await c.get("https://api.open-meteo.com/v1/forecast", params={
                            "latitude": LAT0, "longitude": LON0, "current": "temperature_2m,precipitation,relative_humidity_2m,wind_speed_10m"})
                        cur = r.json()["current"]
                        self.world.live_weather = {"temp_c": round(cur["temperature_2m"], 1), "rain_mmh": round(cur.get("precipitation", 0) or 0, 1),
                                                   "fetched": cur.get("time")}
                except Exception as e:
                    log.info("live weather unavailable (%s) – using SIM", type(e).__name__)
                    self.world.live_weather = None
            else:
                self.world.live_weather = None
            await asyncio.sleep(900)

    async def run(self):
        asyncio.get_running_loop().create_task(self.weather_task())
        while True:
            try:
                w = self.world
                if getattr(w, "jumping", False):          # the clock is being moved in a worker thread
                    await asyncio.sleep(0.2)
                    continue
                if w.ff_ticks > 0:
                    n = min(w.ff_ticks, 40)
                    for _ in range(n):
                        self.tick(broadcast=False)
                    w.ff_ticks -= n
                    await self.broadcast()
                    await asyncio.sleep(0.05)
                    continue
                if w.running:
                    self.tick()
                    await self.broadcast()
                await asyncio.sleep(w.tick_seconds)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # keep the engine alive; surface the error in logs
                log.exception("engine tick failed: %s", e)
                await asyncio.sleep(1)


engine = Engine()
