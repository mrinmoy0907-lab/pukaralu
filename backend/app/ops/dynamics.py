"""Zone-level crowd dynamics for the live operations picture (SIM truth) and the
short-horizon simulation nowcast (S3).

The pilgrims' trip is a chain of *stages*: the links of the pedestrian network
(corridors, gate and area connectors) and the areas they pass (holding areas,
plaza, ghat steps, bathing area). Every route goes from an entry gate to a
bathing area (snan) and from there to the nearest exit gate. In each step:

* arrivals enter the first stage (limited by the gate's capacity, the excess
  waits outside the gate, counted as the gate queue);
* each stage releases ``pop * dt / tau`` where ``tau`` is the time to cross it at
  the Weidmann (1993) speed for its current density, or the snan dwell at the
  bathing area;
* releases are limited by the stage's capacity (specific flow 1.3 p/(m s) x
  width) and by the room left downstream (jam density 5.4 p/m2), shared
  in proportion to demand (a crude cell-transmission scheme).

Operator actions change the model the same way they would change the ground:
divert new arrivals to another ghat, hold arrivals in a holding area and
release them at a set rate, regulate or close an entry gate, close the lower
steps of a ghat (less bathing area). This is a deliberately simple, fast model
(tens of stages, sub-millisecond steps); the detailed models are the
macroscopic CTM and the agent-based JuPedSim engine in ``app.sim``.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

import numpy as np

from ..geo.routing import RoutingError, nearest_target, shortest_path
from ..geo.site_model import SiteModel

V0 = 1.34  # free walking speed m/s (Weidmann 1993)
JAM = 5.4  # p/m2
SPECIFIC_FLOW = 1.3  # p/(m s)
DEST_KINDS = ("bathing_area", "ghat")


def weidmann_speed(rho: float) -> float:
    if rho <= 0.05:
        return V0
    if rho >= JAM:
        return 0.05
    return max(0.05, V0 * (1.0 - math.exp(-1.913 * (1.0 / rho - 1.0 / JAM))))


@dataclass
class Element:
    key: str  # "L:<link id>" or "A:<area id>"
    area_m2: float
    length_m: float
    width_m: float
    zone: str | None  # area id this element belongs to (for zone occupancy)
    sector_pt: tuple[float, float]


@dataclass
class Route:
    gate: str
    dest: str
    exit: str
    stages: list[str]
    dest_index: int
    hold_index: dict[str, int] = field(default_factory=dict)  # holding area id -> stage index


@dataclass
class Controls:
    dest_share: dict[str, dict[str, float]] = field(default_factory=dict)  # gate -> dest -> share
    divert: dict[str, str] = field(default_factory=dict)  # from dest -> to dest
    holds: dict[str, float] = field(default_factory=dict)  # holding area -> release rate p/s (0 = full hold)
    gate_factor: dict[str, float] = field(default_factory=dict)  # gate -> capacity factor (0 closed)
    closed_steps: dict[str, float] = field(default_factory=dict)  # bathing area -> usable fraction
    surge: dict[str, tuple[float, float]] = field(default_factory=dict)  # dest -> (factor, until_t)


class CrowdDynamics:
    def __init__(self, model: SiteModel, snan_dwell_s: float = 900.0):
        self.model = model
        self.snan_dwell_s = snan_dwell_s
        self.controls = Controls()
        self.elements: dict[str, Element] = {}
        self.routes: list[Route] = []
        self.pop: list[np.ndarray] = []  # per route, per stage
        self.gate_queue: dict[str, float] = {}
        self.arrived = 0.0
        self.exited = 0.0
        self.bathed = 0.0
        self._build()

    # ------------------------------------------------------------------ build
    def _el(self, key: str) -> Element:
        if key in self.elements:
            return self.elements[key]
        m = self.model
        if key.startswith("A:"):
            a = m.areas[key[2:]]
            usable = max(a.usable_area, 1.0)
            side = math.sqrt(usable)
            c = a.polygon.centroid
            el = Element(key, usable, side, side, a.id, (c.x, c.y))
        else:
            lk = m.links[int(key[2:])]
            zone = None
            for n in (lk.u, lk.v):
                k = m.node_kind.get(n, "")
                if k.startswith("area:") and lk.kind == "area":
                    zone = k[5:]
            mid = lk.geom.interpolate(0.5, normalized=True)
            # short connectors get a minimum storage length so they do not become artificial bottlenecks
            el = Element(key, max(max(lk.length, 20.0) * lk.width, 1.0), max(lk.length, 1.0), max(lk.width, 0.5), zone, (mid.x, mid.y))
        self.elements[key] = el
        return el

    def _path_stages(self, path: list[int]) -> list[str]:
        m = self.model
        st: list[str] = []
        for i, n in enumerate(path):
            k = m.node_kind.get(n, "")
            if k.startswith("area:") and (not st or st[-1] != f"A:{k[5:]}"):
                st.append(f"A:{k[5:]}")
            if i + 1 < len(path):
                st.append(f"L:{m.link_between(n, path[i + 1]).id}")
        return st

    def _build(self) -> None:
        m = self.model
        g = m.graph()
        dests = [a for a in m.areas.values() if a.pk_type == "bathing_area" and a.node is not None]
        if not dests:
            dests = [a for a in m.areas.values() if a.pk_type in DEST_KINDS and a.node is not None]
        exits = [gt for gt in m.exit_gates() if not gt.emergency_exit] or m.exit_gates()
        self.dest_ids = [d.id for d in dests]
        for gt in m.entry_gates():
            for d in dests:
                try:
                    p_in = shortest_path(g, gt.node, d.node)
                except RoutingError:
                    continue
                res = nearest_target(g, d.node, [e.node for e in exits if e.node is not None])
                if res is None:
                    continue
                ex_node, p_out = res
                ex = next(e for e in exits if e.node == ex_node)
                s_in = self._path_stages(p_in)
                s_out = self._path_stages(p_out)
                stages = s_in + s_out[1:] if s_out and s_out[0] == s_in[-1] else s_in + s_out
                r = Route(gt.id, d.id, ex.id, stages, len(s_in) - 1)
                for i, s in enumerate(stages[: r.dest_index]):
                    if s.startswith("A:") and m.areas[s[2:]].pk_type == "holding_area":
                        r.hold_index[s[2:]] = i
                for s in stages:
                    self._el(s)
                self.routes.append(r)
                self.pop.append(np.zeros(len(stages)))
        self.gates = sorted({r.gate for r in self.routes})
        for gid in self.gates:
            self.gate_queue[gid] = 0.0
        # default destination preference: the largest bathing area gets the larger share
        sizes = {d: self.elements[f"A:{d}"].area_m2 for d in self.dest_ids if f"A:{d}" in self.elements}
        tot = sum(sizes.values()) or 1.0
        for gid in self.gates:
            avail = {r.dest for r in self.routes if r.gate == gid}
            s = {d: sizes.get(d, 0) / tot for d in avail}
            ss = sum(s.values()) or 1.0
            self.controls.dest_share[gid] = {d: v / ss for d, v in s.items()}

    # ------------------------------------------------------------------ capacity helpers
    def bathing_capacity_pps(self) -> float:
        """Snan throughput at the critical density: persons per second for all bathing areas."""
        return sum(self.elements[f"A:{d}"].area_m2 * 2.5 for d in self.dest_ids if f"A:{d}" in self.elements) / self.snan_dwell_s

    def gate_capacity_pps(self, gid: str) -> float:
        gt = self.model.gates[gid]
        return gt.width * SPECIFIC_FLOW * self.controls.gate_factor.get(gid, 1.0)

    # ------------------------------------------------------------------ state
    def occupancy(self) -> dict[str, float]:
        occ: dict[str, float] = {}
        for r, p in zip(self.routes, self.pop):
            for s, v in zip(r.stages, p):
                occ[s] = occ.get(s, 0.0) + float(v)
        return occ

    def zone_population(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for k, v in self.occupancy().items():
            z = self.elements[k].zone
            if z:
                out[z] = out.get(z, 0.0) + v
        return out

    def zone_area(self) -> dict[str, float]:
        """Walking surface (m2) of the elements that make up each zone (the area plus links assigned to it)."""
        out: dict[str, float] = {}
        for el in self.elements.values():
            if el.zone:
                out[el.zone] = out.get(el.zone, 0.0) + el.area_m2
        return out

    def element_population(self) -> dict[str, float]:
        return self.occupancy()

    def in_site(self) -> float:
        return float(sum(p.sum() for p in self.pop))

    def snapshot(self) -> dict:
        return {"pop": [p.copy() for p in self.pop], "gate_queue": dict(self.gate_queue), "controls": copy.deepcopy(self.controls),
                "arrived": self.arrived, "exited": self.exited, "bathed": self.bathed}

    def restore(self, snap: dict) -> None:
        self.pop = [p.copy() for p in snap["pop"]]
        self.gate_queue = dict(snap["gate_queue"])
        self.controls = copy.deepcopy(snap["controls"])
        self.arrived, self.exited, self.bathed = snap["arrived"], snap["exited"], snap["bathed"]

    def clone(self) -> "CrowdDynamics":
        c = copy.copy(self)
        c.restore(self.snapshot())
        return c

    def seed_zone_counts(self, counts: dict[str, float]) -> None:
        """Set the population of areas from measured counts (used by the nowcast from live state)."""
        for zid, n in counts.items():
            idx = [(ri, si) for ri, r in enumerate(self.routes) for si, s in enumerate(r.stages) if s == f"A:{zid}"]
            if not idx:
                continue
            cur = sum(self.pop[ri][si] for ri, si in idx)
            if cur > 1e-6:
                f = n / cur
                for ri, si in idx:
                    self.pop[ri][si] *= f
            else:
                for ri, si in idx:
                    self.pop[ri][si] = n / len(idx)

    # ------------------------------------------------------------------ step
    def step(self, t: float, dt: float, arrivals_pps: dict[str, float]) -> None:
        """Advance dt seconds. ``arrivals_pps`` = arrival rate at each entry gate (persons/s)."""
        c = self.controls
        occ = self.occupancy()
        dens = {k: occ.get(k, 0.0) / el.area_m2 for k, el in self.elements.items()}
        for d, frac in c.closed_steps.items():
            k = f"A:{d}"
            if k in dens:
                dens[k] = occ.get(k, 0.0) / max(self.elements[k].area_m2 * frac, 1.0)
        # --- demand of every stage
        demands: list[np.ndarray] = []
        for r, p in zip(self.routes, self.pop):
            dem = np.zeros(len(p))
            for i, s in enumerate(r.stages):
                if p[i] <= 1e-9:
                    continue
                el = self.elements[s]
                v = weidmann_speed(dens.get(s, 0.0))
                if i == r.dest_index:
                    tau = self.snan_dwell_s
                elif s.startswith("A:"):
                    tau = max(20.0, el.length_m / v)
                else:
                    tau = max(dt, el.length_m / v)
                out = p[i] * min(1.0, dt / tau)
                cap = el.width_m * SPECIFIC_FLOW * dt
                if s.startswith("L:"):
                    out = min(out, cap * p[i] / max(occ.get(s, 1e-9), 1e-9))
                hz = s[2:] if s.startswith("A:") else None
                if hz is not None and hz in r.hold_index and hz in c.holds:
                    rate = c.holds[hz]
                    tot = sum(pp[rr.hold_index[hz]] for rr, pp in zip(self.routes, self.pop) if hz in rr.hold_index) or 1e-9
                    out = min(out, rate * dt * p[i] / tot)
                dem[i] = out
            demands.append(dem)
        # --- room downstream (per element), shared in proportion to demand
        want: dict[str, float] = {}
        for r, dem in zip(self.routes, demands):
            for i in range(len(dem) - 1):
                if dem[i] > 0:
                    want[r.stages[i + 1]] = want.get(r.stages[i + 1], 0.0) + dem[i]
        factor: dict[str, float] = {}
        for k, w in want.items():
            el = self.elements[k]
            area = el.area_m2
            if k[2:] in c.closed_steps:
                area *= c.closed_steps[k[2:]]
            room = max(0.0, JAM * 0.92 * area - occ.get(k, 0.0))
            factor[k] = min(1.0, room / w) if w > 0 else 1.0
        # --- apply moves
        for r, p, dem in zip(self.routes, self.pop, demands):
            moved = np.zeros(len(p))
            for i in range(len(p)):
                if dem[i] <= 0:
                    continue
                if i == len(p) - 1:
                    moved[i] = dem[i]
                    self.exited += dem[i]
                    continue
                mv = dem[i] * factor.get(r.stages[i + 1], 1.0)
                moved[i] = mv
            for i in range(len(p)):
                if moved[i] <= 0:
                    continue
                p[i] -= moved[i]
                if i + 1 < len(p):
                    p[i + 1] += moved[i]
                if i == r.dest_index:
                    self.bathed += moved[i]
            np.maximum(p, 0.0, out=p)
        # --- surge: spill-over along the riverfront (a neighbouring ghat, an akhada
        # procession released at the bank) enters the surge target directly at
        # 0.5 (factor - 1) x that ghat's bathing service rate; it bypasses gates and approaches.
        for d, (f, until) in c.surge.items():
            k = f"A:{d}"
            if t >= until or f <= 1 or k not in self.elements:
                continue
            rts = [(ri, r) for ri, r in enumerate(self.routes) if r.dest == d]
            if not rts:
                continue
            area = self.elements[k].area_m2
            rate = 0.5 * (f - 1) * area * 2.5 / self.snan_dwell_s
            room = max(0.0, JAM * 0.92 * area - sum(self.pop[ri][r.dest_index] for ri, r in enumerate(self.routes) if r.stages[r.dest_index] == k))
            add = min(rate * dt, room)
            for ri, r in rts:
                self.pop[ri][r.dest_index] += add / len(rts)
            self.arrived += add
        # --- arrivals: split by destination share, divert, surge; gate capacity -> queue
        for gid in self.gates:
            lam = arrivals_pps.get(gid, 0.0)
            q = self.gate_queue.get(gid, 0.0) + lam * dt
            cap = self.gate_capacity_pps(gid) * dt
            entering = min(q, cap)
            # room at the first stage
            routes = [(ri, r) for ri, r in enumerate(self.routes) if r.gate == gid]
            if not routes:
                continue
            first = routes[0][1].stages[0]
            room = max(0.0, JAM * 0.92 * self.elements[first].area_m2 - occ.get(first, 0.0))
            entering = min(entering, room)
            self.gate_queue[gid] = q - entering
            self.arrived += entering
            shares = self._shares(gid, t)
            for ri, r in routes:
                self.pop[ri][0] += entering * shares.get(r.dest, 0.0)

    def _shares(self, gid: str, t: float) -> dict[str, float]:
        c = self.controls
        s = dict(c.dest_share.get(gid, {}))
        for d, (f, until) in c.surge.items():
            if t < until and d in s:
                s[d] *= f
        for a, b in c.divert.items():
            if a in s and b in s:
                s[b] += s[a] * 0.9
                s[a] *= 0.1
        tot = sum(s.values()) or 1.0
        return {k: v / tot for k, v in s.items()}
