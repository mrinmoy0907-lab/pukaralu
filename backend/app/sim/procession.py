"""Akhada procession kinematics and the closures it causes.

A procession is a column of ``length_m`` metres whose head walks the route at
``speed_mps``. Outbound it walks from ``from_id`` (via ``via_ids``) to the
snan ghat ``to_id``; the column then gathers at the ghat, bathes for
``snan_duration_s`` and, if ``return_to_id`` is set, walks back out.

From this timeline the module derives, for the public:

* corridor closure windows: a corridor is closed ``clear_before_s`` before the
  head reaches its first point on the route and reopens ``reopen_after_s``
  after the tail has passed its last point;
* area windows: areas the column passes through (and the snan ghat, when
  reserved) cannot be entered by the public in their window;
* the column footprint (route segment between tail and head, buffered by the
  cordon width) used for display and procession density.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from shapely.geometry import LineString
from shapely.ops import linemerge, substring, unary_union

from ..geo.routing import RoutingError, shortest_path
from ..geo.site_model import SiteModel
from .config import Procession

INF = math.inf


@dataclass
class Window:
    t0: float
    t1: float
    corridors: set[str] = field(default_factory=set)
    areas: set[str] = field(default_factory=set)
    reason: str = ""

    def active(self, t: float) -> bool:
        return self.t0 <= t < self.t1


@dataclass
class Leg:
    nodes: list[int]
    line: LineString
    t_start: float  # head leaves the first point

    @property
    def length(self) -> float:
        return self.line.length


@dataclass
class ProcessionPlan:
    cfg: Procession
    out: Leg
    back: Leg | None
    t_head_arrive: float
    t_tail_arrive: float
    t_snan_end: float
    t_clear: float  # tail has left the ghat / route end
    windows: list[Window]
    reserve: Window | None
    destination_area: str | None

    # ----------------------------------------------------------- footprint
    def _segment(self, leg: Leg, t: float):
        v = self.cfg.speed_mps
        head = (t - leg.t_start) * v
        tail = head - self.cfg.length_m
        if head <= 0 or tail >= leg.length:
            return None
        a, b = max(0.0, tail), min(leg.length, head)
        if b - a < 0.5:
            return None
        return substring(leg.line, a, b)

    def phase(self, t: float) -> str:
        c = self.cfg
        if t < c.start_s:
            return "waiting"
        if t < self.t_tail_arrive:
            return "outbound"
        if t < self.t_snan_end:
            return "snan"
        if self.back is not None and t < self.t_clear:
            return "return"
        return "done"

    def footprint(self, t: float, model: SiteModel):
        """Column footprint (local metres) at time t, or None."""
        parts = []
        for leg in (self.out, self.back):
            if leg is None:
                continue
            seg = self._segment(leg, t)
            if seg is not None:
                parts.append(seg.buffer(self.cfg.cordon_width_m / 2.0, cap_style="flat"))
        t_leave = self.t_snan_end + (self.cfg.length_m / self.cfg.speed_mps if self.back is not None else 0.0)
        if self.destination_area and self.t_head_arrive <= t < t_leave:
            parts.append(model.areas[self.destination_area].polygon.intersection(model.walkable))
        if not parts:
            return None
        return unary_union(parts)


def _node_of(model: SiteModel, fid: str) -> int:
    if fid in model.gates and model.gates[fid].node is not None:
        return model.gates[fid].node
    if fid in model.areas and model.areas[fid].node is not None:
        return model.areas[fid].node
    raise RoutingError(f"procession: '{fid}' is not a connected gate or area")


def _route(model: SiteModel, ids: list[str]) -> list[int]:
    g = model.graph(allow_emergency=True)
    nodes: list[int] = []
    for a, b in zip(ids[:-1], ids[1:]):
        p = shortest_path(g, _node_of(model, a), _node_of(model, b))
        nodes += p if not nodes else p[1:]
    return nodes


def _line(model: SiteModel, nodes: list[int]) -> LineString:
    coords = []
    for u, v in zip(nodes[:-1], nodes[1:]):
        c = list(model.link_between(u, v).geom.coords)
        coords += c if not coords else c[1:]
    return LineString(coords) if len(coords) >= 2 else LineString([coords[0], coords[0]])


def _leg_windows(model: SiteModel, leg: Leg, cfg: Procession, skip_area: str | None) -> list[Window]:
    """Closure windows for corridors and pass-through areas along one leg."""
    v = cfg.speed_mps
    out: dict[tuple[str, str], list[float]] = {}
    d = 0.0
    for u, w in zip(leg.nodes[:-1], leg.nodes[1:]):
        lk = model.link_between(u, w)
        d0, d1 = d, d + lk.length
        d = d1
        keys = []
        if lk.corridor_id:
            keys.append(("c", lk.corridor_id))
        for n in (u, w):
            kind = model.node_kind.get(n, "")
            if kind.startswith("area:") and kind[5:] != skip_area:
                keys.append(("a", kind[5:]))
        t_close = leg.t_start + d0 / v - cfg.clear_before_s
        t_open = leg.t_start + (d1 + cfg.length_m) / v + cfg.reopen_after_s
        for k in keys:
            cur = out.get(k)
            out[k] = [min(cur[0], t_close), max(cur[1], t_open)] if cur else [t_close, t_open]
    wins = []
    for (kind, fid), (t0, t1) in out.items():
        w = Window(max(0.0, t0), t1, reason=f"{cfg.name}: procession route")
        (w.corridors if kind == "c" else w.areas).add(fid)
        wins.append(w)
    return wins


def plan_procession(model: SiteModel, cfg: Procession) -> ProcessionPlan:
    out_nodes = _route(model, [cfg.from_id, *cfg.via_ids, cfg.to_id])
    v = cfg.speed_mps
    out = Leg(out_nodes, _line(model, out_nodes), cfg.start_s)
    t_head = cfg.start_s + out.length / v
    t_tail = t_head + cfg.length_m / v
    t_snan_end = t_tail + cfg.snan_duration_s
    dest = cfg.to_id if cfg.to_id in model.areas else None
    back = None
    t_clear = t_snan_end
    if cfg.return_to_id:
        back_nodes = _route(model, [cfg.to_id, cfg.return_to_id])
        back = Leg(back_nodes, _line(model, back_nodes), t_snan_end)
        t_clear = t_snan_end + (back.length + cfg.length_m) / v
    windows = _leg_windows(model, out, cfg, dest)
    if back is not None:
        windows += _leg_windows(model, back, cfg, dest)
    reserve = None
    if dest and cfg.reserve_destination:
        t_leave = t_snan_end + (cfg.length_m / v if back is not None else 0.0)
        reserve = Window(max(0.0, t_head - cfg.reserve_before_s), t_leave + cfg.reopen_after_s, areas={dest},
                         reason=f"{cfg.name}: ghat reserved for snan")
        windows.append(reserve)
    return ProcessionPlan(cfg, out, back, t_head, t_tail, t_snan_end, t_clear, windows, reserve, dest)


def merged_route(plan: ProcessionPlan) -> LineString:
    lines = [plan.out.line] + ([plan.back.line] if plan.back is not None else [])
    m = linemerge(lines)
    return m if m.geom_type == "LineString" else plan.out.line
