"""Queue management: batch release from holding areas and gate admission control."""
import pytest

from app.geo.site_model import build_site_model
from app.sim.analytics import analyse
from app.sim.config import GateMeter, ScenarioConfig
from app.sim.ctm_engine import CTMEngine
from app.sim.jupedsim_engine import JuPedSimEngine
from app.sim.queues import GateController
from app.sim.thresholds import DEFAULT_PROFILE

from .conftest import ORIGIN


def test_gate_controller_token_bucket_and_hysteresis():
    gc = GateController(GateMeter(gate_id="g", max_rate_per_min=60, watch_zone_id="z", stop_above_ppm2=2, resume_below_ppm2=1))
    admitted = 0.0
    for _ in range(600):  # 60 s at 0.1 s
        gc.tick(0.1)
        n = min(5.0, gc.allowance())
        gc.admitted(n)
        admitted += n
    assert admitted == pytest.approx(61, abs=2)  # 1 per second (+ initial token)
    gc.observe(10, 2.5)
    assert gc.stopped and gc.allowance() == 0
    gc.observe(11, 1.5)
    assert gc.stopped  # still above the resume threshold
    gc.observe(12, 0.9)
    assert not gc.stopped and len(gc.events) == 2


def cfg(engine, **kw):
    base = dict(name="q", engine=engine, time_step_s=1.0 if engine == "macro_ctm" else 0.05, duration_s=1500,
                demand=[{"gate_id": "g_bus", "rate_per_min": 120}],
                destinations=[{"target_id": "bath_main", "share": 1, "dwell_s": 60}],
                holding_stops=[{"holding_id": "hold_w", "share": 1.0, "dwell_s": 30}],
                holding_releases=[{"holding_id": "hold_w", "interval_s": 300, "batch_size": 150, "first_release_s": 300}],
                gate_metering=[{"gate_id": "g_bus", "max_rate_per_min": 90}])
    base.update(kw)
    return ScenarioConfig.model_validate(base)


def test_ctm_batch_release_and_metering(demo_features):
    c = cfg("macro_ctm")
    m = build_site_model(demo_features, ORIGIN)
    r = CTMEngine().run(m, c, DEFAULT_PROFILE)
    rel = r["release"]["hold_w"]
    assert rel["batches"] == 5  # at 300, 600, 900, 1200, 1500 s
    assert rel["released"] <= 5 * 150 + 1e-6
    assert max(rel["queue"]) > 100  # people wait for their batch
    # metering: admissions never exceed 90/min
    adm = r["gates"]["g_bus"]["admitted"]
    assert adm <= 90 / 60 * 1500 + 2
    assert max(r["queues"]["g_bus"]) > 50  # so an entry queue forms (120/min arrive)
    a = analyse(r, m, c, DEFAULT_PROFILE)
    qm = a["queue_management"]
    h = qm["holding_releases"][0]
    assert h["release_capacity_per_h"] == 1800 and not h["keeps_up"]
    assert h["max_wait_s"] > h["mean_wait_s"] > 0
    assert qm["interventions"]


def test_jupedsim_batch_release(demo_features):
    c = cfg("jupedsim", duration_s=700, demand=[{"gate_id": "g_bus", "rate_per_min": 60}],
            holding_releases=[{"holding_id": "hold_w", "interval_s": 200, "batch_size": 40, "first_release_s": 400}],
            gate_metering=[])
    m = build_site_model(demo_features, ORIGIN)
    r = JuPedSimEngine().run(m, c, DEFAULT_PROFILE)
    rel = r["release"]["hold_w"]
    assert rel["batches"] == 2 and rel["released"] <= 80
    assert all(w >= 0 for w in rel["waits"]) and rel["waits"]
    # nobody reaches the ghat before the first release at 400 s
    i400 = 399
    assert max(r["rec"].zone_counts["bath_main"][:i400]) == 0
    assert max(r["rec"].zone_counts["bath_main"][i400 + 120:]) > 0


def test_invalid_release_rejected(demo_features):
    from app.sim.planning import PlanningError, TripPlanner

    m = build_site_model(demo_features, ORIGIN)
    with pytest.raises(PlanningError, match="holding stop"):
        TripPlanner(m, cfg("macro_ctm", holding_stops=[]))
