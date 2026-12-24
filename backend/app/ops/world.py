"""Live operations picture of one site ("the twin running on the Mela clock").

One ``World`` per site runs in a background thread. Each real second the Mela
clock advances ``speed`` seconds. Every 10 s of Mela time the crowd dynamics,
GPS vehicles and river/weather generators step; every 30 s (one VA cycle):

* VA head counts per camera (D4, SIM from the crowd model unless a real VA feed
  posts counts) -> I1 zone density = sum(counts) / sum(counted areas) of the
  zone's online cameras, estimated count, % of safe capacity, band;
* the snapshot is stored (trend, replay, reports, forecast);
* D12 rules raise alerts (density bands, forecast, river, AQI, cameras,
  sources, parking, traffic, VA events), timers escalate unacknowledged tasks,
  simulated field teams respond (can be switched off);
* the S3 forecast is refreshed every 2 min, the simulation nowcast every 5 min.

Everything that is simulated is marked SIM in the API (``sim`` flags) and on
screen.
"""
from __future__ import annotations

import copy
import logging
import threading
import time
from collections import deque

import numpy as np
from shapely.geometry import Point

from ..db import SessionLocal
from ..geo.routing import RoutingError, shortest_path
from ..geo.site_model import build_site_model
from ..models import OpsDoc, OpsSeries, Site, ThresholdProfile
from ..services import sites as site_svc
from . import forecast_stat as fs
from . import rules as R
from . import video_va
from .coverage import cams_from_features, occluders, viewshed, zone_polygons
from .dynamics import CrowdDynamics
from .feeds import BUILTIN_SOURCES, Environment, Fleet, Integration
from .lostfound import LostFound
from .traffic import default_inflow, simulate as traffic_simulate

log = logging.getLogger("pushkaralu.ops")

VA_CYCLE_S = 30.0
SUBSTEP_S = 10.0
DEFAULT_PROFILE_24H = [0.05, 0.05, 0.08, 0.2, 0.55, 0.85, 1.0, 0.95, 0.8, 0.65, 0.55, 0.5, 0.45, 0.42, 0.42, 0.45, 0.55, 0.7, 0.75,
                       0.6, 0.4, 0.25, 0.12, 0.07]
LEVELS = {"normal": 0.45, "peak": 0.7, "extreme": 0.9}


def hhmm(t: float | None, secs: bool = False) -> str | None:
    if t is None:
        return None
    t = int(round(t))
    h, m, s = (t // 3600) % 24, (t % 3600) // 60, t % 60
    return f"{h:02d}:{m:02d}:{s:02d}" if secs else f"{h:02d}:{m:02d}"


def parse_clock(s: str) -> float:
    h, m = s.split(":")[:2]
    return int(h) * 3600 + int(m) * 60


JAM_DENSITY = 5.4  # p/m2: a SIM head count never exceeds jam density (Weidmann)


class World:
    def __init__(self, site_id: int):
        self.site_id = site_id
        self.lock = threading.RLock()
        self.speed = 20.0
        self.running = True
        self.sim_field = True
        self.pushed_records: list[dict] = []  # webhook records waiting for the next rule check
        self.notifications: deque = deque(maxlen=200)
        self._seq = 0
        self.features_dirty = False
        self.rng = np.random.default_rng(site_id * 7919 + 3)
        self.load()

    # ================================================================== load / persistence
    def load(self) -> None:
        db = SessionLocal()
        try:
            site = db.get(Site, self.site_id)
            if site is None:
                raise KeyError(self.site_id)
            self.site_name = site.name
            self.is_synthetic = bool(site.is_synthetic)
            self.features = site_svc.site_features(db, self.site_id)
            self.model = build_site_model(self.features, (site.origin_lon, site.origin_lat))
            prof = db.query(ThresholdProfile).filter(ThresholdProfile.status == "approved").first() or db.query(ThresholdProfile).first()
            self.profile = prof.values if prof else None
            docs = {(d.kind, d.key): d.data for d in db.query(OpsDoc).filter(OpsDoc.site_id == self.site_id)}
        finally:
            db.close()
        self.dyn = CrowdDynamics(self.model)
        self.zones = zone_polygons(self.model, self.features)
        self.cams = cams_from_features(self.features, self.model)
        self.occ = occluders(self.features, self.model)
        self.visible = {c.fid: viewshed(c, self.occ) for c in self.cams}
        self.counted = {}
        for c in self.cams:
            zp = self.zones.get(c.zone_id, {}).get("polygon") if c.zone_id else None
            self.counted[c.fid] = c.counted_area_m2 or (self.visible[c.fid].intersection(zp).area if zp is not None else 0.0)
        # sectors: which areas lie in which sector
        self.sector_of: dict[str, str] = {}
        for z in self.zones.values():
            if z["level"] == "sector":
                for a in self.zones.values():
                    if a["level"] == "area" and z["polygon"].contains(a["polygon"].representative_point()):
                        self.sector_of[a["id"]] = z["id"]
        self.thresholds = docs.get(("config", "thresholds")) or R.default_thresholds(self.profile)
        self.rules = docs.get(("config", "rules")) or R.default_rules()
        self.history = docs.get(("config", "history")) or {"profile_24h": DEFAULT_PROFILE_24H, "sim": True,
                                                           "note": "SIM profile (relative footfall by hour) until historical data is shared"}
        self.calendar = docs.get(("config", "calendar")) or self._default_calendar()
        st = docs.get(("config", "state")) or {}
        self.level = st.get("level", "peak")
        self.day = st.get("day", 1)
        self.t = float(st.get("t", parse_clock("05:30")))
        self.speed = float(st.get("speed", self.speed))
        self.sim_field = bool(st.get("sim_field", True))
        self.alerts: dict[str, dict] = {k: v for (kind, k), v in docs.items() if kind == "alert"}
        self.tasks: dict[str, dict] = {k: v for (kind, k), v in docs.items() if kind == "task"}
        self.cases: dict[str, dict] = {k: v for (kind, k), v in docs.items() if kind == "case"}
        self.advisories: dict[str, dict] = {k: v for (kind, k), v in docs.items() if kind == "advisory"}
        self.layouts: dict[str, dict] = {k: v for (kind, k), v in docs.items() if kind == "layout"}
        self.sops: dict[str, dict] = {k: v for (kind, k), v in docs.items() if kind == "sop"}
        self.wall = docs.get(("config", "wall")) or {"tiles": [None, None, None, None]}
        self.traffic_cfg = docs.get(("config", "traffic")) or None
        custom = [v for (kind, k), v in docs.items() if kind == "source"]
        self.integration = Integration([dict(s) for s in BUILTIN_SOURCES] + custom)
        for s in custom:
            self.integration.start(self.integration.sources[s["key"]])
        for k in ("alert", "task", "case", "advisory"):
            self._seq = max([self._seq] + [int(x.split("-")[-1]) for (kind, x) in docs if kind == k and x.split("-")[-1].isdigit()])
        self.env = Environment(seed=self.site_id)
        self.fleet = Fleet(self.model, seed=self.site_id + 5)
        self.lf = LostFound(self.model, seed=self.site_id + 9)
        self.series: deque = deque(maxlen=int(6 * 3600 / VA_CYCLE_S))
        self.live_zones: dict[str, dict] = {}
        self.live_cams: dict[str, dict] = {}
        self.offline_override: dict[str, bool] = {}
        self.band_hist: dict[str, deque] = {}
        self.normal_since: dict[str, float] = {}
        self.forecasts: dict[str, dict] = {}
        self.forecast_log: deque = deque(maxlen=5000)
        self.accuracy: dict = {}
        self.nowcast: dict[str, dict] = {}
        self.va_events: deque = deque(maxlen=200)
        self.inflow_hist: deque = deque(maxlen=200)
        self._last_va = self.t - VA_CYCLE_S
        self._last_fc = -1e9
        self._last_nc = -1e9
        self._arr_noise = 1.0
        self._last_arrived: dict[str, float] = {}
        self.traffic_live: dict = {}
        self._traffic = None
        self._traffic_key = None
        self.dyn_note = ("SIM crowd: zone dynamics model driven by the D7 profile and D6 calendar; VA counts generated from it "
                         "with +/-8 % noise. Replace by real VA counts via POST /api/ingest/{site}/va.")
        # warm up so screens open with a believable state
        self._warm()

    def _default_calendar(self) -> dict:
        d = sorted(self.dyn.dest_ids, key=lambda k: -self.dyn.elements[f"A:{k}"].area_m2)
        main = d[0] if d else None
        ghat_main = next((a.id for a in self.model.areas.values() if a.pk_type == "ghat"), None)
        plaza = next((a.id for a in self.model.areas.values() if a.pk_type == "plaza"), None)
        gates = self.dyn.gates
        ev = []
        if main:
            ev.append({"id": "EV-1", "name": "Muhurtham snan (auspicious bathing time)", "start": "06:30", "end": "07:45", "zones": [z for z in (main, ghat_main, plaza) if z],
                       "crowd_factor": 1.25, "kind": "bathing"})
            ev.append({"id": "EV-3", "name": "Evening Godavari Harathi", "start": "18:30", "end": "19:30", "zones": [z for z in (plaza, ghat_main) if z],
                       "crowd_factor": 1.3, "kind": "ritual"})
        if gates:
            ev.append({"id": "EV-2", "name": "VIP visit (entry regulated)", "start": "10:30", "end": "11:00", "zones": [], "gate_factor": {gates[0]: 0.5},
                       "kind": "vip"})
        return {"events": ev, "sim": True, "note": "SIM calendar. Replace with the Endowments / Police schedule (CSV)."}

    def events_s(self) -> list[dict]:
        out = []
        for e in self.calendar.get("events", []):
            try:
                out.append({**e, "start_s": parse_clock(e["start"]), "end_s": parse_clock(e["end"])})
            except (KeyError, ValueError):
                continue
        return out

    def _warm(self) -> None:
        t_end = self.t
        self.t = t_end - 3600.0
        self._last_va = self.t - VA_CYCLE_S
        while self.t < t_end:
            self._advance(SUBSTEP_S, record=True, warm=True)

    def save_doc(self, kind: str, key: str, data: dict) -> None:
        db = SessionLocal()
        try:
            d = db.query(OpsDoc).filter_by(site_id=self.site_id, kind=kind, key=key).first()
            if d is None:
                db.add(OpsDoc(site_id=self.site_id, kind=kind, key=key, data=copy.deepcopy(data)))
            else:
                d.data = copy.deepcopy(data)
            db.commit()
        except Exception:  # pragma: no cover - persistence must not stop the loop
            log.exception("saving %s/%s", kind, key)
            db.rollback()
        finally:
            db.close()

    def delete_doc(self, kind: str, key: str) -> None:
        db = SessionLocal()
        try:
            db.query(OpsDoc).filter_by(site_id=self.site_id, kind=kind, key=key).delete()
            db.commit()
        finally:
            db.close()

    def save_state(self) -> None:
        self.save_doc("config", "state", {"t": self.t, "level": self.level, "day": self.day, "speed": self.speed, "sim_field": self.sim_field})

    def next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq:04d}"

    def notify(self, kind: str, text: str, severity: str = "info", ref: str | None = None, roles: list[str] | None = None) -> None:
        self.notifications.append({"id": f"N{len(self.notifications)}-{int(self.t)}-{self.rng.integers(1e6)}", "t": self.t, "clock": hhmm(self.t, True),
                                   "kind": kind, "text": text, "severity": severity, "ref": ref, "roles": roles or []})

    # ================================================================== clock
    def tick(self, real_dt: float) -> None:
        with self.lock:
            if not self.running:
                return
            self.advance(real_dt * self.speed)

    def advance(self, seconds: float) -> None:
        with self.lock:
            n = max(1, int(round(seconds / SUBSTEP_S)))
            for _ in range(n):
                self._advance(seconds / n)

    def _arrivals(self, t: float) -> dict[str, float]:
        base = LEVELS.get(self.level, 0.7) * self.dyn.bathing_capacity_pps()
        prof = self.history.get("profile_24h") or DEFAULT_PROFILE_24H
        h = (t / 3600.0) % 24
        i = int(h)
        p = prof[i % 24] * (1 - (h - i)) + prof[(i + 1) % 24] * (h - i)
        rate = base * p / max(prof)
        ev_f = 1.0
        gate_f: dict[str, float] = {}
        for e in self.events_s():
            if e["start_s"] - 1800 <= t <= e["end_s"]:
                if e.get("crowd_factor"):
                    ramp = min(1.0, (t - (e["start_s"] - 1800)) / 1800)
                    ev_f *= 1 + (e["crowd_factor"] - 1) * ramp
            if e["start_s"] <= t <= e["end_s"]:
                for g, f in (e.get("gate_factor") or {}).items():
                    gate_f[g] = f
        self._arr_noise = 0.97 * self._arr_noise + 0.03 * float(self.rng.normal(1.0, 0.25))
        rate *= ev_f * max(0.6, min(1.4, self._arr_noise))
        surge = 1.0
        for d, (f, until) in self.dyn.controls.surge.items():
            if t < until:
                surge = max(surge, f)
        rate *= 1 + (surge - 1) * 0.6
        gates = self.dyn.gates
        widths = {g: self.model.gates[g].width for g in gates}
        tot = sum(widths.values()) or 1.0
        self._gate_factor_cal = gate_f
        return {g: rate * widths[g] / tot for g in gates}

    def _advance(self, dt: float, record: bool = True, warm: bool = False) -> None:
        t = self.t
        arr = self._arrivals(t)
        # calendar gate regulation on top of operator regulation
        saved = dict(self.dyn.controls.gate_factor)
        for g, f in getattr(self, "_gate_factor_cal", {}).items():
            self.dyn.controls.gate_factor[g] = min(f, saved.get(g, 1.0))
        self.dyn.step(t, dt, arr)
        self.dyn.controls.gate_factor = saved
        self.fleet.step(dt)
        self.env.step(t, dt)
        self.t = t + dt
        if self.t - self._last_va >= VA_CYCLE_S - 1e-6:
            self._last_va = self.t
            self._va_cycle(warm=warm)
        if self.t >= 24 * 3600:
            self.t -= 24 * 3600
            self.day += 1

    # ================================================================== VA cycle / I1
    def cam_online(self, c) -> bool:
        if c.fid in self.offline_override:
            return not self.offline_override[c.fid]
        return c.status == "online"

    def refresh_features(self) -> None:
        """Reload features after edits (cameras moved, facilities added); the crowd state is kept."""
        db = SessionLocal()
        try:
            self.features = site_svc.site_features(db, self.site_id)
        finally:
            db.close()
        self.zones = zone_polygons(self.model, self.features)
        self.cams = cams_from_features(self.features, self.model)
        self.occ = occluders(self.features, self.model)
        self.visible = {c.fid: viewshed(c, self.occ) for c in self.cams}
        self.counted = {}
        for c in self.cams:
            zp = self.zones.get(c.zone_id, {}).get("polygon") if c.zone_id else None
            self.counted[c.fid] = c.counted_area_m2 or (self.visible[c.fid].intersection(zp).area if zp is not None else 0.0)
        self.features_dirty = False

    def _video_series(self, vid: str):
        """(period_s, series) of an analysed video, cached; None while it is still being analysed."""
        cache = self.__dict__.setdefault("_vid_cache", {})
        hit = cache.get(vid)
        if hit is not None and hit[0] is not None:
            return hit[0]
        if hit is not None and time.monotonic() - hit[1] < 5.0:
            return None
        try:
            meta = video_va.read_meta(self.site_id, vid)
            val = None
            if meta.get("status") == "done":
                series = video_va.read_series(self.site_id, vid)
                if series:
                    val = (float(meta.get("analysed_s") or series[-1]["t"] + 1.0), series)
        except (KeyError, ValueError, OSError):
            val = None
        cache[vid] = (val, time.monotonic())
        return val

    def _va_cycle(self, warm: bool = False) -> None:
        if self.features_dirty:
            self.refresh_features()
        t = self.t
        zpop = self.dyn.zone_population()
        zarea = self.dyn.zone_area()
        cams = {}
        for c in self.cams:
            if c.stage != "existing":
                continue
            on = self.cam_online(c)
            row = {"camera_id": c.camera_id, "fid": c.fid, "zone_id": c.zone_id, "status": "online" if on else "offline",
                   "counted_area_m2": round(self.counted.get(c.fid, 0.0), 1)}
            if on and c.zone_id in self.model.areas and self.counted.get(c.fid, 0) > 1:
                # the zone's people stand on the area and on the links assigned to it
                ua = max(self.model.areas[c.zone_id].usable_area, zarea.get(c.zone_id, 0.0), 1.0)
                rho = zpop.get(c.zone_id, 0.0) / ua
                cnt = min(rho * float(np.exp(self.rng.normal(0, 0.08))), JAM_DENSITY) * self.counted[c.fid]
                row.update(person_count=int(round(cnt)), density=round(cnt / self.counted[c.fid], 3), t=t)
            cams[c.camera_id] = row
        # cameras fed by an uploaded video: person counts from the clip (looped on the mela clock) replace the SIM count
        for c in self.cams:
            vid = c.props.get("va_video")
            if not vid or c.camera_id not in cams or cams[c.camera_id]["status"] != "online":
                continue
            vs = self._video_series(vid)
            if vs is None:
                cams[c.camera_id].update(video=vid, video_status="analysing")
                continue
            period, series = vs
            _, s = video_va.series_at(series, t, period)
            ca = self.counted.get(c.fid, 0.0)
            if s is not None and ca > 1:
                cams[c.camera_id].update(person_count=int(s["count"]), density=round(min(s["count"] / ca, JAM_DENSITY), 3), t=t, real=True,
                                         video=vid, video_t=s["t"], video_status="done", sim=False)
        # VA counts from the department data folder (va_counts/) are replayed into the VA source
        try:
            from ..services import datafolder

            datafolder.feed_va(self)
        except Exception:  # noqa: BLE001 - the data folder is optional
            pass
        # live RTSP cameras (local model) and the Pro model: counts and events
        try:
            from . import live_va

            live_va.feed(self)
        except Exception:  # noqa: BLE001
            log.exception("live VA feed")
        # real VA counts (ingested) override the SIM count for that camera when fresh
        for cid, rec in self.integration.sources["va"].latest.items():
            if cid in cams and rec.get("value") is not None and t - rec.get("t", -1e9) <= 3 * VA_CYCLE_S:
                ca = cams[cid]["counted_area_m2"] or 1.0
                cams[cid].update(person_count=int(rec["value"]), density=round(rec["value"] / ca, 3), t=rec["t"], real=True)
        self.live_cams = cams
        self.integration.touch("va", t)
        self.integration.touch("vms", t)
        # zones
        zones = {}
        for z in self.zones.values():
            if z["level"] != "area":
                continue
            zc = [r for r in cams.values() if r["zone_id"] == z["id"] and r.get("person_count") is not None]
            area = max(float(z["polygon"].area), 1.0)
            ua = self.model.areas[z["id"]].usable_area if z["id"] in self.model.areas else area
            lim = R.limits_for(self.thresholds, z["kind"])
            row = {"zone_id": z["id"], "name": z["name"], "kind": z["kind"], "level": "area", "area_m2": round(ua, 1),
                   "safe_capacity": int(ua * lim["critical"]), "limits": lim, "cameras": [r["camera_id"] for r in cams.values() if r["zone_id"] == z["id"]],
                   "sector": self.sector_of.get(z["id"])}
            if zc:
                ca = sum(r["counted_area_m2"] for r in zc)
                cnt = sum(r["person_count"] for r in zc)
                dens = cnt / ca if ca > 0 else 0.0
                est = dens * ua
                row.update(density=round(dens, 3), count=int(round(est)), pct_capacity=round(100 * est / max(row["safe_capacity"], 1), 1),
                           coverage_pct=round(min(100.0, 100 * ca / ua), 1), band=R.band_for(self.thresholds, z["kind"], dens), measured=True)
            else:
                row.update(density=None, count=None, pct_capacity=None, coverage_pct=0.0, band="unknown", measured=False)
            zones[z["id"]] = row
        for z in self.zones.values():
            if z["level"] != "sector":
                continue
            members = [zones[a] for a, s in self.sector_of.items() if s == z["id"] and a in zones]
            meas = [m for m in members if m["measured"]]
            row = {"zone_id": z["id"], "name": z["name"], "kind": "sector", "level": "sector", "area_m2": round(z["polygon"].area, 1),
                   "members": [m["zone_id"] for m in members], "measured": bool(meas)}
            if meas:
                cnt = sum(m["count"] for m in meas)
                ar = sum(m["area_m2"] for m in meas)
                cap = sum(m["safe_capacity"] for m in meas)
                worst = max(meas, key=lambda m: ["unknown", "normal", "crowded", "critical"].index(m["band"]))
                row.update(count=cnt, density=round(cnt / ar, 3) if ar else None, pct_capacity=round(100 * cnt / cap, 1) if cap else None,
                           band=worst["band"], coverage_pct=round(100 * sum(m["area_m2"] * m["coverage_pct"] / 100 for m in meas) / max(row["area_m2"], 1), 1))
            else:
                row.update(count=None, density=None, pct_capacity=None, band="unknown", coverage_pct=0.0)
            zones[z["id"]] = row
        self.live_zones = zones
        # entry inflow (tripwire at the gates), per minute
        inflow = {}
        for g in self.dyn.gates:
            inflow[g] = 0.0
        arr_now = self.dyn.arrived
        prev = self._last_arrived.get("_tot", arr_now)
        self._last_arrived["_tot"] = arr_now
        tot_pm = (arr_now - prev) * 60.0 / VA_CYCLE_S
        rates = self._arrivals(t)
        rs = sum(rates.values()) or 1.0
        for g in self.dyn.gates:
            inflow[g] = round(tot_pm * rates[g] / rs, 1)
        self.inflow_hist.append((t, sum(inflow.values())))
        envv = self.env.values
        self.integration.touch("weather", t, [{"source": "weather", "type": "weather", "entity_id": "weather", "value": envv["weather"]["temperature_c"], "unit": "C", "t": t}])
        self.integration.touch("aqi", t, [{"source": "aqi", "type": "aqi", "entity_id": "aqi", "value": envv["aqi"]["aqi"], "t": t}])
        self.integration.touch("river", t, [{"source": "river", "type": "river_level", "entity_id": "gauge", "value": envv["river"]["level_m"], "unit": "m", "t": t}])
        self.integration.touch("gps", t, self.fleet.records(t))
        self.integration.touch("traffic", t)
        self.integration.touch("calendar", t)
        self.integration.touch("history", t)
        new = self.integration.poll(t)
        snap = {"t": t, "zones": {k: {"d": v.get("density"), "c": v.get("count"), "b": v.get("band")} for k, v in zones.items()},
                "cams": {k: v.get("person_count") for k, v in cams.items()}, "inflow": inflow, "gate_queue": {g: round(q) for g, q in self.dyn.gate_queue.items()},
                "river": envv["river"]["level_m"], "aqi": envv["aqi"]["aqi"], "in_site": round(self.dyn.in_site()), "arrived": round(self.dyn.arrived)}
        self.series.append(snap)
        if not warm:
            self._persist_snapshot(snap)
        self._update_traffic()
        if t - self._last_fc >= 120 or warm:
            self._last_fc = t
            self._forecast()
        if not warm and t - self._last_nc >= 300:
            self._last_nc = t
            self._nowcast()
        if not warm:
            self._score_forecasts()
            new = new + self.pushed_records
            self.pushed_records = []
            self._rules(new)
            self._workflow_timers()
            self._lostfound(VA_CYCLE_S)
        if not warm and int(t) % 600 < VA_CYCLE_S:
            self.save_state()

    def _persist_snapshot(self, snap: dict) -> None:
        db = SessionLocal()
        try:
            db.add(OpsSeries(site_id=self.site_id, day=str(self.day), t=snap["t"], data=snap))
            db.commit()
        except Exception:  # pragma: no cover
            db.rollback()
        finally:
            db.close()

    # ================================================================== S3 forecast
    def _ghat_of(self, zid: str) -> str | None:
        return zid if zid in self.dyn.dest_ids else None

    def zone_series(self, zid: str, minutes: float = 60) -> tuple[list[float], list[float]]:
        ts, vs = [], []
        for s in self.series:
            if s["t"] >= self.t - minutes * 60:
                z = s["zones"].get(zid)
                if z and z.get("d") is not None:
                    ts.append(s["t"])
                    vs.append(z["d"])
        return ts, vs

    def _forecast(self) -> None:
        ev = self.events_s()
        prof = self.history.get("profile_24h") or DEFAULT_PROFILE_24H
        inf_now = self.inflow_hist[-1][1] if self.inflow_hist else None
        inf_prev = next((v for tt, v in reversed(self.inflow_hist) if tt <= self.t - 900), None)
        out = {}
        for zid, z in self.live_zones.items():
            if z["level"] != "area" or not z["measured"]:
                continue
            ts, vs = self.zone_series(zid)
            f = fs.forecast_zone(ts, vs, self.t, profile=prof, events=ev, zone_id=zid, ghat_of_zone=self._ghat_of(zid),
                                 limits=z["limits"], nowcast=(self.nowcast.get(zid) or None), inflow_now=inf_now, inflow_prev=inf_prev)
            f["name"], f["kind"] = z["name"], z["kind"]
            out[zid] = f
            if f.get("ok"):
                for h, v in f["horizons"].items():
                    self.forecast_log.append({"zone_id": zid, "made_t": self.t, "target_t": self.t + int(h) * 60, "h": int(h), "value": v["value"]})
        self.forecasts = out

    def _score_forecasts(self) -> None:
        if not self.series:
            return
        latest = self.series[-1]
        due = [f for f in self.forecast_log if abs(f["target_t"] - latest["t"]) < VA_CYCLE_S / 2]
        if not due:
            return
        actual = {k: v["d"] for k, v in latest["zones"].items() if v.get("d") is not None}
        acc = self.accuracy.setdefault("errors", {"15": [], "30": []})
        for f in due:
            a = actual.get(f["zone_id"])
            if a is None or str(f["h"]) not in acc:
                continue
            acc[str(f["h"])].append((f["value"], a))
            acc[str(f["h"])] = acc[str(f["h"])][-600:]

    def accuracy_report(self) -> dict:
        out = {}
        for h, pairs in (self.accuracy.get("errors") or {}).items():
            if not pairs:
                out[h] = {"n": 0}
                continue
            e = np.array([abs(f - a) for f, a in pairs])
            pct = [abs(f - a) / a for f, a in pairs if a > 0.2]
            out[h] = {"n": len(pairs), "mae_ppm2": round(float(e.mean()), 3), "mape_pct": round(100 * float(np.mean(pct)), 1) if pct else None}
        return {"horizons": out, "note": ("Measured against the VA-derived density when the target time arrives. On SIM data this checks the "
                                          "method only; accuracy on the ground depends on VA count accuracy and on real history.")}

    def _nowcast(self, minutes: float = 30) -> None:
        d = self.dyn.clone()
        counts = {zid: z["count"] for zid, z in self.live_zones.items() if z["level"] == "area" and z.get("count") is not None}
        d.seed_zone_counts(counts)
        t = self.t
        res = {}
        steps = int(minutes * 60 / SUBSTEP_S)
        noise = self._arr_noise
        for i in range(steps):
            arr = self._arrivals(t)
            d.step(t, SUBSTEP_S, arr)
            t += SUBSTEP_S
            if (i + 1) * SUBSTEP_S in (900.0, 1800.0):
                zp = d.zone_population()
                za = d.zone_area()
                for zid, a in self.model.areas.items():
                    res.setdefault(zid, {})[int((i + 1) * SUBSTEP_S / 60)] = zp.get(zid, 0.0) / max(a.usable_area, za.get(zid, 0.0), 1.0)
        self._arr_noise = noise
        self.nowcast = res

    # ================================================================== rules -> alerts
    def _open_alert(self, typ: str, key: str | None) -> dict | None:
        for a in self.alerts.values():
            if a["type"] == typ and a.get("key") == key and a["status"] not in ("closed", "dismissed"):
                return a
        return None

    def zone_location(self, zid: str | None):
        if zid and zid in self.zones:
            p = self.zones[zid]["polygon"].representative_point()
            lon, lat = self.model.proj.xy_to_lonlat(p.x, p.y)
            return {"lon": float(lon), "lat": float(lat)}
        if zid and zid in self.model.gates:
            g = self.model.gates[zid].point
            lon, lat = self.model.proj.xy_to_lonlat(g.x, g.y)
            return {"lon": float(lon), "lat": float(lat)}
        return None

    def raise_alert(self, typ: str, *, key: str | None = None, zone_id: str | None = None, source: str = "live", fmt: dict | None = None,
                    details: dict | None = None, location: dict | None = None, severity: str | None = None, title: str | None = None,
                    actions: list[dict] | None = None) -> dict:
        if key is not None:
            ex = self._open_alert(typ, key)
            if ex:
                return ex
        rule = R.rule_for(self.rules, typ)
        fmtd = {"zone": self.zones.get(zone_id, {}).get("name", zone_id or ""), **(fmt or {})}
        try:
            ttl = title or rule["title"].format(**fmtd)
        except (KeyError, IndexError):
            ttl = title or rule["title"]
        aid = self.next_id("AL")
        recs = self._recommend(rule, zone_id, details or {})
        if actions:  # externally planned actions (e.g. the POC playbooks), with their own timings
            recs = [{"code": x.get("code", f"step{i + 1}"), "label": x["label"], "agency": x.get("agency", "ICCC"),
                     "role": R.AGENCY_ROLE.get(x.get("agency", "ICCC"), "U1"), "effect": x.get("effect"), "selected": True,
                     **({"at": x["at"]} if x.get("at") else {})} for i, x in enumerate(actions)]
        a = {"id": aid, "type": typ, "key": key, "severity": severity or rule["severity"], "title": ttl, "zone_id": zone_id,
             "location": location or self.zone_location(zone_id), "source": source, "status": "new", "created_t": self.t, "updated_t": self.t,
             "clock": hhmm(self.t), "day": self.day, "details": details or {}, "recommended": recs, "approval_needed": bool(rule.get("approval")),
             "ack_timeout_s": rule.get("ack_timeout_s", 300), "tasks": [], "effects": [],
             "log": [{"t": self.t, "clock": hhmm(self.t, True), "role": "system", "text": f"Raised by rule '{typ}' ({source})"}]}
        self.alerts[aid] = a
        self.save_doc("alert", aid, a)
        self.notify("alert", f"{a['severity'].upper()}: {ttl}", a["severity"], aid)
        return a

    def _recommend(self, rule: dict, zone_id: str | None, details: dict) -> list[dict]:
        out = []
        alt = self.alternate_ghats(zone_id)[:1] if zone_id else []
        for act in rule["actions"]:
            r = dict(act)
            r["selected"] = True
            if act.get("effect") == "divert" and alt:
                r["label"] = f"{act['label']}: {alt[0]['name']} (spare {alt[0]['spare']:,} persons, {alt[0]['walk_min']} min walk)"
                r["params"] = {"to": alt[0]["zone_id"]}
            if act.get("effect") == "divert" and not alt:
                r["label"] += " (no alternate ghat with spare capacity found)"
                r["selected"] = False
            if act.get("effect") == "hold":
                h = self.holding_for(zone_id)
                if h:
                    r["label"] = f"{act['label']}: {self.model.areas[h].name}"
                    r["params"] = {"holding": h}
                else:
                    r["label"] += " (no holding area upstream)"
                    r["selected"] = False
            out.append(r)
        return out

    def dests_through(self, zid: str | None) -> list[str]:
        if not zid:
            return []
        if zid in self.dyn.dest_ids:
            return [zid]
        occ = {}
        for r, p in zip(self.dyn.routes, self.dyn.pop):
            if f"A:{zid}" in r.stages[: r.dest_index + 1]:
                occ[r.dest] = occ.get(r.dest, 0.0) + float(p.sum()) + 1e-6
        # ghat steps belong to the bathing area they touch
        if not occ and zid in self.model.areas:
            for d in self.dyn.dest_ids:
                if self.model.areas[d].polygon.buffer(3).intersects(self.model.areas[zid].polygon):
                    occ[d] = 1.0
        return [k for k, _ in sorted(occ.items(), key=lambda kv: -kv[1])]

    def alternate_ghats(self, zid: str | None) -> list[dict]:
        """Rank other bathing areas by spare capacity and walking time (A1 alternate-ghat ranking)."""
        src = self.dests_through(zid)
        g = self.model.graph()
        rows = []
        src_node = self.model.areas[src[0]].node if src else (self.model.areas[zid].node if zid in self.model.areas else None)
        for d in self.dyn.dest_ids:
            if d in src:
                continue
            z = self.live_zones.get(d, {})
            cap = z.get("safe_capacity") or int(self.model.areas[d].usable_area * R.limits_for(self.thresholds, "bathing_area")["critical"])
            cnt = z.get("count") or 0
            f = self.forecasts.get(d, {})
            f30 = (f.get("horizons") or {}).get("30", {}).get("value")
            if f30 is not None:
                cnt = max(cnt, f30 * self.model.areas[d].usable_area)
            spare = int(cap - cnt)
            walk = None
            if src_node is not None and self.model.areas[d].node is not None:
                try:
                    p = shortest_path(g, src_node, self.model.areas[d].node)
                    walk = sum(g[a][b]["time"] for a, b in zip(p[:-1], p[1:])) / 60.0
                except RoutingError:
                    walk = None
            if spare <= 0 or walk is None:
                continue
            rows.append({"zone_id": d, "name": self.model.areas[d].name, "spare": spare, "walk_min": round(walk, 1),
                         "score": round(spare / max(walk, 1.0), 1)})
        rows.sort(key=lambda r: -r["score"])
        return rows

    def holding_for(self, zid: str | None) -> str | None:
        dests = self.dests_through(zid)
        best = {}
        for r, p in zip(self.dyn.routes, self.dyn.pop):
            if dests and r.dest not in dests:
                continue
            for h in r.hold_index:
                best[h] = best.get(h, 0.0) + float(p.sum()) + 1e-6
        return max(best, key=best.get) if best else None

    def _rules(self, new_records: list[dict]) -> None:
        th = self.thresholds
        t = self.t
        for zid, z in self.live_zones.items():
            if z["level"] != "area" or not z["measured"]:
                continue
            hist = self.band_hist.setdefault(zid, deque(maxlen=4))
            hist.append(z["band"])
            stable = len(hist) >= 2 and hist[-1] == hist[-2]
            if not stable:
                continue
            b = z["band"]
            det = {"density": z["density"], "count": z["count"], "pct_capacity": z["pct_capacity"], "limits": z["limits"]}
            if b == "critical":
                a = self.raise_alert("density_critical", key=zid, zone_id=zid, details=det)
                low = self._open_alert("density_crowded", zid)
                if low and low["status"] == "new":
                    self.set_status(low, "closed", "system", f"Superseded by Critical alert {a['id']}")
                self.normal_since.pop(zid, None)
            elif b == "crowded":
                if not self._open_alert("density_critical", zid):
                    self.raise_alert("density_crowded", key=zid, zone_id=zid, details=det)
                self.normal_since.pop(zid, None)
            elif b == "normal":
                self.normal_since.setdefault(zid, t)
                if t - self.normal_since[zid] >= th.get("close_after_normal_s", 600):
                    for typ in ("density_crowded", "density_critical", "forecast_critical"):
                        a = self._open_alert(typ, zid)
                        if a and a["status"] in ("active", "new", "pending_approval"):
                            self.set_status(a, "resolved", "system", f"{z['name']} back to Normal for "
                                            f"{th.get('close_after_normal_s', 600) / 60:.0f} min; supervisor can close")
        win = th.get("forecast_window_min", 30)
        for zid, f in self.forecasts.items():
            if not f.get("ok"):
                continue
            m = f.get("minutes_to_critical")
            z = self.live_zones.get(zid, {})
            if m is not None and 0 < m <= win and z.get("band") != "critical" and not self._open_alert("density_critical", zid):
                self.raise_alert("forecast_critical", key=zid, zone_id=zid, source="forecast", fmt={"minutes": m},
                                 details={"minutes_to_critical": m, "forecast_30": f["horizons"].get("30"), "why": f.get("why")})
        for g, q in self.dyn.gate_queue.items():
            if q > 300:
                self.raise_alert("queue_build_up", key=g, zone_id=g, fmt={"zone": self.model.gates[g].name},
                                 details={"waiting": int(q)}, location=self.zone_location(g))
        lvl = self.env.values.get("river", {}).get("level_m")
        if lvl is not None and lvl > th.get("river_limit_m", 15.5):
            self.raise_alert("river_high", key="river", fmt={"value": lvl, "limit": th.get("river_limit_m")}, source="feed",
                             details={"level_m": lvl}, location=self.zone_location(self.dyn.dest_ids[0] if self.dyn.dest_ids else None))
        aqi = self.env.values.get("aqi", {}).get("aqi")
        if aqi is not None and aqi > th.get("aqi_limit", 150):
            self.raise_alert("aqi_high", key="aqi", fmt={"value": aqi, "limit": th.get("aqi_limit")}, source="feed")
        for c in self.cams:
            if c.stage == "existing" and not self.cam_online(c):
                loc = {"lon": c.lon, "lat": c.lat}
                self.raise_alert("camera_offline", key=c.camera_id, zone_id=c.zone_id, fmt={"camera": c.camera_id}, source="vms",
                                 details={"camera_id": c.camera_id}, location=loc)
        for s in self.integration.health(t):
            if s["status"] == "stale":
                self.raise_alert("source_silent", key=s["key"], fmt={"source": s["name"]}, source="feed", details={"last_t": s["last_t"]})
        for rec in new_records:
            src = self.integration.sources.get(rec["source"])
            if not src or rec.get("value") is None:
                continue
            hi, lo = src.cfg.get("limit_above"), src.cfg.get("limit_below")
            if (hi is not None and rec["value"] > float(hi)) or (lo is not None and rec["value"] < float(lo)):
                self.raise_alert("feed_limit", key=f"{rec['source']}:{rec['entity_id']}", source="feed",
                                 fmt={"source": src.cfg["name"], "entity": rec["entity_id"], "value": rec["value"], "limit": hi if hi is not None else lo},
                                 location={"lon": rec["lon"], "lat": rec["lat"]} if rec.get("lon") is not None else None, details=rec)
        tl = self.traffic_live
        for lot in tl.get("lots", []):
            if lot["pct"] >= th.get("parking_full_pct", 90) and not lot["satellite"]:
                self.raise_alert("parking_full", key=lot["lot_id"], zone_id=lot["lot_id"] if lot["lot_id"] in self.zones else None,
                                 fmt={"lot": lot["name"], "value": round(lot["pct"])}, source="feed", details=lot)
        for rd in tl.get("roads", []):
            if rd["vc"] >= th.get("road_vc_jam", 1.0) and rd["queue"] > 5:
                self.raise_alert("traffic_jam", key=rd["road_id"], fmt={"road": rd["name"]}, source="feed", details=rd,
                                 location={"lon": rd["mid"][0], "lat": rd["mid"][1]})

    # ================================================================== workflow
    def set_status(self, a: dict, status: str, role: str, text: str) -> None:
        a["status"] = status
        a["updated_t"] = self.t
        a["log"].append({"t": self.t, "clock": hhmm(self.t, True), "role": role, "text": text})
        if status in ("closed", "dismissed"):
            a["closed_t"] = self.t
            self._lift(a, role)
        self.save_doc("alert", a["id"], a)

    def alert_action(self, aid: str, action: str, role: str, body: dict) -> dict:
        with self.lock:
            a = self.alerts[aid]
            if action == "edit":
                sel = set(body.get("selected") or [])
                for r in a["recommended"]:
                    r["selected"] = r["code"] in sel
                for extra in body.get("add") or []:
                    a["recommended"].append({"code": extra.get("code") or f"custom{len(a['recommended'])}", "label": extra["label"],
                                             "agency": extra.get("agency", "Police"), "role": R.AGENCY_ROLE.get(extra.get("agency", "Police"), "U3"),
                                             "effect": None, "selected": True})
                a["log"].append({"t": self.t, "clock": hhmm(self.t, True), "role": role, "text": "Edited recommended actions"})
            elif action == "send":
                if a["status"] not in ("new",):
                    raise ValueError(f"alert is {a['status']}")
                if a["approval_needed"] and role not in ("U2", "U4"):
                    self.set_status(a, "pending_approval", role, "Sent for supervisor approval (U2)")
                    self.notify("approval", f"Approval needed: {a['title']}", "medium", aid, roles=["U2", "U4"])
                else:
                    self._approve(a, role)
            elif action == "approve":
                if role not in ("U2", "U4"):
                    raise PermissionError("only the ICCC supervisor (U2) or a senior official (U4) can approve")
                if a["status"] not in ("pending_approval", "new"):
                    raise ValueError(f"alert is {a['status']}")
                self._approve(a, role)
            elif action == "reject":
                if role not in ("U2", "U4"):
                    raise PermissionError("only U2 / U4 can reject")
                self.set_status(a, "new", role, f"Rejected: {body.get('reason') or 'no reason given'}")
            elif action == "dismiss":
                self.set_status(a, "dismissed", role, f"Dismissed: {body.get('reason') or 'false alarm'}")
            elif action == "close":
                if role not in ("U1", "U2", "U4", "U10"):
                    raise PermissionError("closing needs U1/U2/U4")
                self.set_status(a, "closed", role, body.get("note") or "Closed")
            else:
                raise ValueError(f"unknown action {action}")
            a["updated_t"] = self.t
            self.save_doc("alert", aid, a)
            return a

    def _approve(self, a: dict, role: str) -> None:
        a["approved_by"] = role
        a["approved_t"] = self.t
        for r in a["recommended"]:
            if not r.get("selected"):
                continue
            tid = self.next_id("TK")
            task = {"id": tid, "alert_id": a["id"], "code": r["code"], "label": r["label"], "agency": r["agency"], "role": r["role"],
                    "status": "sent", "created_t": self.t, "due_ack_t": self.t + a.get("ack_timeout_s", 300), "location": a.get("location"),
                    "zone_id": a.get("zone_id"), "log": [{"t": self.t, "clock": hhmm(self.t, True), "text": f"Sent to {r['agency']}"}]}
            eff = self._apply_effect(a, r, task)
            if eff:
                task["effect"] = eff
                a["effects"].append(eff)
            if r["role"] == "U1" and r.get("effect") in ("wall", "advisory"):
                task["status"], task["ack_t"], task["done_t"] = "done", self.t, self.t
            if self.sim_field and task["status"] == "sent":
                ok = self.rng.random() < 0.85
                task["_sim_ack_t"] = self.t + float(self.rng.uniform(40, 220)) if ok else None
                task["_sim_done_after"] = float(self.rng.uniform(180, 600))
            self.tasks[tid] = task
            a["tasks"].append(tid)
            self.save_doc("task", tid, task)
            self.notify("task", f"Task for {r['agency']}: {r['label']}", a["severity"], tid, roles=[r["role"]])
        self.set_status(a, "active", role, f"Approved by {role}; {len(a['tasks'])} task(s) sent")

    def _apply_effect(self, a: dict, r: dict, task: dict) -> dict | None:
        eff = r.get("effect")
        zid = a.get("zone_id")
        c = self.dyn.controls
        if eff == "divert":
            to = (r.get("params") or {}).get("to")
            frm = self.dests_through(zid)
            if to and frm:
                c.divert[frm[0]] = to
                self._advise(zid, f"{self.model.areas[frm[0]].name} is crowded. Please use {self.model.areas[to].name}.", a["id"], to)
                return {"type": "divert", "from": frm[0], "to": to}
        elif eff == "hold":
            h = (r.get("params") or {}).get("holding")
            if h:
                c.holds[h] = 1.0
                return {"type": "hold", "holding": h, "release_pps": 1.0}
        elif eff == "advisory":
            alt = self.alternate_ghats(zid)[:1]
            txt = (f"Heavy crowd at {self.zones.get(zid, {}).get('name', 'this area')}." +
                   (f" Please use {alt[0]['name']} ({alt[0]['walk_min']} min walk)." if alt else " Please follow police instructions."))
            if a["type"] == "river_high":
                txt = "River level is high. Bathing only at the upper steps; do not cross the barricade."
            if a["type"] == "parking_full":
                txt = "Main parking is full. Please use the satellite parking; free shuttles to the ghats."
            adv = self._advise(zid, txt, a["id"], alt[0]["zone_id"] if alt else None)
            return {"type": "advisory", "advisory": adv["id"]}
        elif eff == "wall":
            cams = [cc for cc in self.cams if cc.zone_id == zid and cc.stage == "existing"][:4]
            if cams:
                self.wall["tiles"] = [cc.camera_id for cc in cams] + [None] * (4 - len(cams))
                self.save_doc("config", "wall", self.wall)
                return {"type": "wall", "cameras": [cc.camera_id for cc in cams]}
        elif eff == "close_steps":
            for d in self.dyn.dest_ids:
                c.closed_steps[d] = 0.5
            return {"type": "close_steps", "fraction_open": 0.5}
        elif eff and eff.startswith("dispatch:"):
            kind = eff.split(":", 1)[1]
            loc = a.get("location")
            if loc:
                x, y = self.model.proj.lonlat_to_xy(loc["lon"], loc["lat"])
                kinds = {"ambulance": ("ambulance", "staff"), "patrol": ("patrol",), "sdrf": ("sdrf",)}.get(kind, (kind,))
                best = self.fleet.nearest(x, y, kinds=kinds)
                if best:
                    v, _d = best
                    eta = self.fleet.dispatch(v.id, x, y, task["id"])
                    task["vehicle"] = v.id
                    task["eta_s"] = round(eta or 0)
                    task["log"].append({"t": self.t, "clock": hhmm(self.t, True), "text": f"{v.name} dispatched by GPS, ETA {round((eta or 0) / 60, 1)} min"})
                    return {"type": "dispatch", "vehicle": v.id, "eta_s": round(eta or 0)}
        elif eff == "open_satellite":
            plan = dict((self.traffic_cfg or {}).get("plan") or {})
            sats = {f["id"]: round(self.t / 3600, 2) for f in self.features if (f.get("properties") or {}).get("satellite")}
            plan["open_lots_from"] = {**(plan.get("open_lots_from") or {}), **sats}
            self._set_traffic_plan(plan)
            return {"type": "open_satellite", "lots": list(sats)}
        elif eff == "divert_traffic":
            rid = (a.get("details") or {}).get("road_id")
            if rid:
                plan = dict((self.traffic_cfg or {}).get("plan") or {})
                plan["closed_roads"] = sorted(set(plan.get("closed_roads") or []) | {rid.split("~")[0]})
                self._set_traffic_plan(plan)
                return {"type": "divert_traffic", "closed_road": rid}
        return None

    def _lift(self, a: dict, role: str) -> None:
        c = self.dyn.controls
        for e in a.get("effects", []):
            if e.get("lifted"):
                continue
            if e["type"] == "divert":
                c.divert.pop(e["from"], None)
            elif e["type"] == "hold":
                c.holds.pop(e["holding"], None)
            elif e["type"] == "close_steps":
                c.closed_steps.clear()
            elif e["type"] == "advisory":
                adv = self.advisories.get(e["advisory"])
                if adv:
                    adv["active"] = False
                    self.save_doc("advisory", adv["id"], adv)
            else:
                continue
            e["lifted"] = True
            a["log"].append({"t": self.t, "clock": hhmm(self.t, True), "role": role, "text": f"Measure lifted: {e['type']}"})
        for tid in a.get("tasks", []):
            tk = self.tasks.get(tid)
            if tk and tk["status"] in ("sent", "escalated", "acknowledged"):
                tk["status"] = "cancelled"
                self.save_doc("task", tid, tk)

    def _advise(self, zid, text, alert_id, to=None) -> dict:
        aid = self.next_id("ADV")
        adv = {"id": aid, "zone_id": zid, "to_zone": to, "text": text, "alert_id": alert_id, "created_t": self.t, "active": True,
               "location": self.zone_location(zid), "radius_m": 800}
        self.advisories[aid] = adv
        self.save_doc("advisory", aid, adv)
        return adv

    def task_action(self, tid: str, action: str, role: str, note: str = "") -> dict:
        with self.lock:
            tk = self.tasks[tid]
            if action == "ack":
                if tk["status"] not in ("sent", "escalated"):
                    raise ValueError(f"task is {tk['status']}")
                tk["status"], tk["ack_t"] = "acknowledged", self.t
            elif action == "done":
                if tk["status"] not in ("acknowledged", "sent", "escalated"):
                    raise ValueError(f"task is {tk['status']}")
                tk["status"], tk["done_t"] = "done", self.t
                tk.setdefault("ack_t", self.t)
                tk["note"] = note
            elif action == "reassign":
                tk["status"] = "sent"
                tk["due_ack_t"] = self.t + 180
                tk["agency"] = note or tk["agency"]
            else:
                raise ValueError(action)
            tk["log"].append({"t": self.t, "clock": hhmm(self.t, True), "text": f"{action} by {role}" + (f": {note}" if note else "")})
            self.save_doc("task", tid, tk)
            a = self.alerts.get(tk["alert_id"])
            if a:
                a["log"].append({"t": self.t, "clock": hhmm(self.t, True), "role": role, "text": f"Task {tid} ({tk['agency']}) {action}"})
                self.save_doc("alert", a["id"], a)
            return tk

    def _workflow_timers(self) -> None:
        for tk in list(self.tasks.values()):
            if tk["status"] == "sent" and self.t > tk["due_ack_t"]:
                tk["status"] = "escalated"
                tk["escalated_t"] = self.t
                tk["log"].append({"t": self.t, "clock": hhmm(self.t, True), "text": "Not acknowledged in time: escalated to the ICCC supervisor (U2)"})
                a = self.alerts.get(tk["alert_id"])
                if a:
                    a["log"].append({"t": self.t, "clock": hhmm(self.t, True), "role": "system", "text": f"Task {tk['id']} ({tk['agency']}) escalated"})
                    self.save_doc("alert", a["id"], a)
                self.notify("escalation", f"Escalated: {tk['agency']} did not acknowledge '{tk['label']}'", "high", tk["id"], roles=["U2"])
                self.save_doc("task", tk["id"], tk)
            if not self.sim_field:
                continue
            sa = tk.get("_sim_ack_t")
            if tk["status"] in ("sent", "escalated") and sa is not None and self.t >= sa:
                tk["status"], tk["ack_t"] = "acknowledged", self.t
                tk["log"].append({"t": self.t, "clock": hhmm(self.t, True), "text": f"Acknowledged by {tk['agency']} (SIM field team)"})
                self.save_doc("task", tk["id"], tk)
            if tk["status"] == "acknowledged" and tk.get("ack_t") is not None and tk.get("_sim_done_after") and self.t >= tk["ack_t"] + tk["_sim_done_after"]:
                v = self.fleet.vehicles.get(tk.get("vehicle") or "")
                if v and len(v.path) >= 2:
                    continue
                tk["status"], tk["done_t"] = "done", self.t
                tk["note"] = "Done (SIM field team; photo attached in the field app)"
                tk["log"].append({"t": self.t, "clock": hhmm(self.t, True), "text": "Done (SIM field team)"})
                if v:
                    v.task = None
                self.save_doc("task", tk["id"], tk)

    # ================================================================== I2
    def new_case(self, body: dict, role: str) -> dict:
        with self.lock:
            cid = self.next_id("LF")
            ls = body.get("last_seen") or {}
            if ls.get("lon") is None and body.get("last_seen_zone"):
                ls = self.zone_location(body["last_seen_zone"]) or {}
            case = {"id": cid, "kind": body.get("kind", "person"), "name": body.get("name") or "", "age": body.get("age"), "gender": body.get("gender"),
                    "description": body.get("description") or "", "reporter": body.get("reporter") or role, "contact": body.get("contact") or "",
                    "last_seen": {"lon": ls.get("lon"), "lat": ls.get("lat"), "t": self.t, "clock": hhmm(self.t)}, "status": "searching",
                    "matches": [], "created_t": self.t, "clock": hhmm(self.t), "photo": None, "source": body.get("source", "help desk"),
                    "log": [{"t": self.t, "clock": hhmm(self.t, True), "text": f"Case opened by {role}; VA search started (SIM)"}]}
            self.cases[cid] = case
            if case["kind"] == "person":
                self.lf.start(case, self.t)
            self.save_doc("case", cid, case)
            self.notify("case", f"New lost & found case {cid}: {case['name'] or case['description'][:40]}", "medium", cid, roles=["U1", "U8"])
            return case

    def _lostfound(self, dt: float) -> None:
        vis = self.visible
        for cid, m in self.lf.step(self.t, dt, self.cams, vis, self.cases):
            case = self.cases[cid]
            m["id"] = f"{cid}-M{len(case['matches']) + 1}"
            m["status"] = "new"
            m["clock"] = hhmm(self.t, True)
            m["snapshot"] = f"snapshot/{m['id']}.svg"
            truth = m.pop("true")
            m["_true"] = truth
            case["matches"].append(m)
            if case["status"] == "searching":
                case["status"] = "matched"
            self.save_doc("case", cid, case)
            if m["confidence"] >= 0.7:
                self.notify("match", f"{cid}: match on {m['camera_id']} ({m['confidence']:.0%})", "medium", cid, roles=["U1", "U8"])
        for case in self.cases.values():
            if case["status"] == "assigned" and self.sim_field:
                v = self.fleet.vehicles.get((case.get("assigned") or {}).get("vehicle") or "")
                if v and len(v.path) < 2 and self.t - case["assigned"]["t"] > 120:
                    self.case_action(case["id"], "found", "U3", {"note": "Found by the patrol at the match location (SIM)"})

    def case_action(self, cid: str, action: str, role: str, body: dict) -> dict:
        with self.lock:
            c = self.cases[cid]
            if action in ("confirm", "reject"):
                m = next(x for x in c["matches"] if x["id"] == body.get("match_id"))
                m["status"] = "confirmed" if action == "confirm" else "rejected"
            elif action == "assign":
                conf = [m for m in c["matches"] if m["status"] == "confirmed"] or [m for m in c["matches"] if m["confidence"] >= 0.7]
                if not conf:
                    raise ValueError("confirm a match first")
                m = max(conf, key=lambda x: x["t"])
                a = self.raise_alert("lost_person_match", key=cid, fmt={"case": f"{cid} {c['name']}"}, source="va",
                                     location={"lon": m["lon"], "lat": m["lat"]}, details={"case": cid, "match": m["id"]})
                if a["status"] == "new":
                    self._approve(a, role)
                tk = next((self.tasks[t] for t in a["tasks"] if self.tasks[t].get("vehicle")), None)
                c["assigned"] = {"t": self.t, "vehicle": tk.get("vehicle") if tk else None, "task": tk["id"] if tk else None, "alert": a["id"]}
                c["status"] = "assigned"
            elif action == "found":
                c["status"] = "found"
                c["found_t"] = self.t
                c["time_to_find_min"] = round((self.t - c["created_t"]) / 60, 1)
                self.lf.stop(cid)
                a = self._open_alert("lost_person_match", cid)
                if a:
                    self.set_status(a, "resolved", role, "Person found")
            elif action == "close":
                c["status"] = "closed"
                c["closed_t"] = self.t
                if c.get("photo"):
                    from pathlib import Path

                    try:
                        Path(c["photo"]).unlink(missing_ok=True)
                    except OSError:
                        pass
                    c["photo"] = None
                    c["log"].append({"t": self.t, "clock": hhmm(self.t, True), "text": "Photo deleted (privacy)"})
                self.lf.stop(cid)
                a = self._open_alert("lost_person_match", cid)
                if a:
                    self.set_status(a, "closed", role, "Case closed")
            else:
                raise ValueError(action)
            c["log"].append({"t": self.t, "clock": hhmm(self.t, True), "text": f"{action} by {role}" + (f": {body.get('note')}" if body.get("note") else "")})
            self.save_doc("case", cid, c)
            return c

    # ================================================================== traffic (S2 live)
    def traffic_inputs(self) -> dict:
        from .traffic import build_network

        if self.traffic_cfg and self.traffic_cfg.get("inflow"):
            return self.traffic_cfg
        _g, roads, _lots, _n = build_network(self.model, self.features)
        cfg = {"inflow": default_inflow(roads, "peak"), "plan": {}, "start_h": 4.0, "hours": 9.0, "sim": True}
        return cfg

    def _set_traffic_plan(self, plan: dict) -> None:
        cfg = dict(self.traffic_inputs())
        cfg["plan"] = plan
        self.traffic_cfg = cfg
        self.save_doc("config", "traffic", cfg)
        self._traffic_key = None

    def _update_traffic(self) -> None:
        cfg = self.traffic_inputs()
        key = repr((cfg.get("inflow"), cfg.get("plan"), cfg.get("start_h"), cfg.get("hours")))
        if key != self._traffic_key:
            self._traffic = traffic_simulate(self.model, self.features, inflow=cfg["inflow"], start_h=cfg.get("start_h", 4.0),
                                             hours=cfg.get("hours", 9.0), plan=cfg.get("plan"))
            self._traffic_key = key
        res = self._traffic
        if not res or not res.get("ok"):
            self.traffic_live = {}
            return
        h = self.t / 3600.0
        i = int((h - res["start_h"]) * 60)
        if i < 0 or i >= len(res["times_h"]):
            i = max(0, min(len(res["times_h"]) - 1, i))
        roads = []
        for r in res["roads"]:
            s = res["series"]["roads"][r["road_id"]]
            coords = r["geometry"]["coordinates"]
            mid = coords[len(coords) // 2] if len(coords) > 2 else [(coords[0][0] + coords[-1][0]) / 2, (coords[0][1] + coords[-1][1]) / 2]
            roads.append({"road_id": r["road_id"], "name": r["name"], "vc": s["vc"][i], "speed": s["speed"][i], "queue": s["queue"][i],
                          "pcu": s["pcu"][i], "geometry": r["geometry"], "mid": mid})
        lots = [{"lot_id": l["lot_id"], "name": l["name"], "pct": res["series"]["lots"][l["lot_id"]][i], "capacity": l["capacity"],
                 "satellite": l["satellite"], "full_at": l["full_at"], "opens": l["opens"]} for l in res["lots"]]
        self.traffic_live = {"t": self.t, "roads": roads, "lots": lots, "sim": True, "kpis": res["kpis"]}

    # ================================================================== scenarios (demo injections)
    def inject(self, kind: str, body: dict, role: str) -> dict:
        with self.lock:
            zid = body.get("zone_id")
            t = self.t
            if kind == "surge":
                d = (self.dests_through(zid) or self.dyn.dest_ids or [None])[0]
                if d:
                    self.dyn.controls.surge[d] = (float(body.get("factor", 3.0)), t + float(body.get("minutes", 25)) * 60)
                return {"ok": True, "text": f"Crowd surge towards {self.model.areas[d].name if d else '-'} for {body.get('minutes', 25)} min"}
            if kind == "river_rise":
                self.env.river_target = float(body.get("rise_m", 1.8))
                return {"ok": True, "text": "Barrage release: river level rising"}
            if kind == "river_normal":
                self.env.river_target = 0.0
                return {"ok": True, "text": "River level back to normal"}
            if kind == "camera_offline":
                cid = body.get("camera_id")
                c = next((c for c in self.cams if c.camera_id == cid), None) or next((c for c in self.cams if c.stage == "existing" and self.cam_online(c)), None)
                if c:
                    self.offline_override[c.fid] = True
                return {"ok": True, "text": f"{c.camera_id if c else '-'} offline"}
            if kind == "camera_online":
                for c in self.cams:
                    self.offline_override[c.fid] = False
                return {"ok": True, "text": "All cameras back online"}
            if kind == "unattended_object":
                cams = [c for c in self.cams if c.stage == "existing" and self.cam_online(c)]
                c = next((c for c in cams if c.zone_id == zid), None) or cams[int(self.rng.integers(len(cams)))]
                vis = self.visible[c.fid]
                p = vis.representative_point() if not vis.is_empty else Point(c.x, c.y)
                lon, lat = self.model.proj.xy_to_lonlat(p.x, p.y)
                ev = {"id": f"VA-{int(t)}", "event_type": "unattended_object", "camera_id": c.camera_id, "confidence": 0.87, "t": t,
                      "clock": hhmm(t, True), "lon": float(lon), "lat": float(lat), "snapshot": f"snapshot/VA-{int(t)}.svg", "sim": True}
                self.va_events.append(ev)
                a = self.raise_alert("unattended_object", zone_id=c.zone_id, source="va", details=ev, location={"lon": ev["lon"], "lat": ev["lat"]})
                return {"ok": True, "text": f"Unattended object on {c.camera_id}", "alert": a["id"]}
            if kind == "lost_child":
                d = self.dyn.dest_ids[0] if self.dyn.dest_ids else None
                loc = self.zone_location(body.get("zone_id") or d) or {}
                case = self.new_case({"name": body.get("name", "Child, 7 years (SIM)"), "age": 7, "gender": "F",
                                      "description": "Yellow frock, red bangles; Telugu speaking (SIM case)", "last_seen": loc,
                                      "source": "help desk"}, role)
                return {"ok": True, "text": f"Lost child case {case['id']} opened", "case": case["id"]}
            if kind == "sos":
                loc = self.zone_location(zid or (self.dyn.dest_ids[0] if self.dyn.dest_ids else None))
                a = self.raise_alert("sos", zone_id=zid, source="app", location=loc, details={"note": body.get("note", "SOS (SIM)")})
                return {"ok": True, "text": "SOS received", "alert": a["id"]}
            if kind == "medical":
                loc = self.zone_location(zid or "plaza")
                a = self.raise_alert("medical", zone_id=zid or ("plaza" if "plaza" in self.zones else None), source="manual", location=loc,
                                     details={"note": "Elderly pilgrim collapsed (SIM)"})
                return {"ok": True, "text": "Medical incident", "alert": a["id"]}
            if kind == "source_outage":
                key = body.get("source", "weather")
                st = self.integration.sources.get(key)
                if st:
                    st.silent_until = t + float(body.get("minutes", 20)) * 60
                return {"ok": True, "text": f"Source {key} silent"}
            if kind == "level":
                self.level = body.get("level", "peak")
                self.save_state()
                return {"ok": True, "text": f"Footfall level {self.level}"}
            if kind == "reset":
                self.dyn.controls.surge.clear()
                self.env.river_target = 0.0
                self.offline_override.clear()
                return {"ok": True, "text": "Scenarios cleared"}
            raise ValueError(f"unknown scenario {kind}")

    # ================================================================== state for the UI
    def state(self, role: str = "U1") -> dict:
        with self.lock:
            t = self.t
            open_alerts = [a for a in self.alerts.values() if a["status"] not in ("closed", "dismissed")]
            return {
                "site_id": self.site_id, "t": t, "clock": hhmm(t, True), "day": self.day, "running": self.running, "speed": self.speed,
                "level": self.level, "sim_field": self.sim_field, "sim": True, "sim_note": self.dyn_note,
                "zones": list(self.live_zones.values()), "cameras": list(self.live_cams.values()),
                "env": self.env.values, "gate_queue": {g: round(q) for g, q in self.dyn.gate_queue.items()},
                "in_site": round(self.dyn.in_site()), "arrived": round(self.dyn.arrived), "bathed": round(self.dyn.bathed),
                "controls": {"divert": self.dyn.controls.divert, "holds": self.dyn.controls.holds, "closed_steps": self.dyn.controls.closed_steps,
                             "gate_factor": self.dyn.controls.gate_factor,
                             "surge": {k: v[1] for k, v in self.dyn.controls.surge.items() if v[1] > t}},
                "alerts": {"open": len(open_alerts), "high": sum(a["severity"] == "high" for a in open_alerts),
                           "pending_approval": sum(a["status"] == "pending_approval" for a in open_alerts)},
                "open_alerts": [{k: a.get(k) for k in ("id", "type", "title", "severity", "status", "zone_id", "location", "clock")} for a in open_alerts],
                "tasks_open": sum(tk["status"] in ("sent", "acknowledged", "escalated") for tk in self.tasks.values()),
                "escalated": sum(tk["status"] == "escalated" for tk in self.tasks.values()),
                "vehicles": self.fleet.records(t), "wall": self.wall,
                "notifications": [n for n in list(self.notifications)[-30:] if not n["roles"] or role in n["roles"] or role in ("U2", "U4")],
                "sources": [{"key": s["key"], "name": s["name"], "status": s["status"]} for s in self.integration.health(t)],
                "traffic": {"lots": self.traffic_live.get("lots", []), "kpis": self.traffic_live.get("kpis", {})},
                "advisories": [a for a in self.advisories.values() if a["active"]],
                "cases_open": sum(c["status"] not in ("found", "closed") for c in self.cases.values()),
            }


# ====================================================================== registry
class Registry:
    def __init__(self):
        self.worlds: dict[int, World] = {}
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.stop = threading.Event()
        self.autorun = True

    def get(self, site_id: int) -> World:
        with self.lock:
            w = self.worlds.get(site_id)
            if w is None:
                w = World(site_id)
                self.worlds[site_id] = w
            from ..config import get_settings

            if self.autorun and get_settings().ops_autorun and (self.thread is None or not self.thread.is_alive()):
                self.stop.clear()
                self.thread = threading.Thread(target=self._loop, daemon=True, name="ops-clock")
                self.thread.start()
            return w

    def reload(self, site_id: int) -> World | None:
        with self.lock:
            old = self.worlds.pop(site_id, None)
        if old is not None:
            with old.lock:
                old.save_state()
        return None

    def _loop(self) -> None:
        last = time.monotonic()
        while not self.stop.is_set():
            self.stop.wait(1.0)
            now = time.monotonic()
            dt = min(now - last, 5.0)
            last = now
            for w in list(self.worlds.values()):
                try:
                    w.tick(dt)
                except Exception:  # pragma: no cover
                    log.exception("ops tick failed for site %s", w.site_id)

    def shutdown(self) -> None:
        self.stop.set()
        for w in self.worlds.values():
            try:
                w.save_state()
            except Exception:  # pragma: no cover
                pass


_registry: Registry | None = None


def reset_registry() -> None:
    global _registry
    if _registry is not None:
        _registry.shutdown()
    _registry = None


def registry() -> Registry:
    global _registry
    if _registry is None:
        _registry = Registry()
    return _registry
