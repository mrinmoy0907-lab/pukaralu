"""Queue management controls shared by both simulation engines.

* ``GateController`` – admission metering at an entry gate (token bucket with the
  configured maximum rate) and density-triggered stop/resume (hysteresis on the
  density of a watched zone).
* ``ReleaseController`` – batch release from a holding area: every ``interval_s``
  up to ``batch_size`` waiting visitors are released, first come first served.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import GateMeter, HoldingRelease


@dataclass
class GateController:
    cfg: GateMeter
    tokens: float = 1.0
    stopped: bool = False
    stopped_s: float = 0.0
    events: list[tuple[float, str]] = field(default_factory=list)

    def tick(self, dt: float) -> None:
        if self.cfg.max_rate_per_min is not None:
            rate = self.cfg.max_rate_per_min / 60.0
            self.tokens = min(self.tokens + rate * dt, max(1.0, rate * 10.0))
        if self.stopped:
            self.stopped_s += dt

    def observe(self, t: float, density: float | None) -> None:
        if density is None or not self.cfg.watch_zone_id:
            return
        if not self.stopped and density > self.cfg.stop_above_ppm2:
            self.stopped = True
            self.events.append((t, f"admission stopped at {self.cfg.gate_id}: {self.cfg.watch_zone_id} at {density:.2f} p/m2"))
        elif self.stopped and density < self.cfg.resume_below_ppm2:
            self.stopped = False
            self.events.append((t, f"admission resumed at {self.cfg.gate_id}: {self.cfg.watch_zone_id} at {density:.2f} p/m2"))

    def allowance(self) -> float:
        """How many people may be admitted now."""
        if self.stopped:
            return 0.0
        return self.tokens if self.cfg.max_rate_per_min is not None else float("inf")

    def admitted(self, n: float) -> None:
        if self.cfg.max_rate_per_min is not None:
            self.tokens = max(0.0, self.tokens - n)

    @property
    def state(self) -> int:
        """0 = open, 1 = metered, 2 = stopped (for plotting)."""
        return 2 if self.stopped else (1 if self.cfg.max_rate_per_min is not None else 0)


@dataclass
class ReleaseController:
    cfg: HoldingRelease
    next_t: float = 0.0
    batches: int = 0
    released: float = 0.0

    def __post_init__(self):
        self.next_t = self.cfg.first_release_s

    def due(self, t: float) -> float:
        """Batch size to release at t (0 if no release is due)."""
        if t + 1e-9 >= self.next_t:
            self.next_t += self.cfg.interval_s
            self.batches += 1
            return float(self.cfg.batch_size)
        return 0.0
