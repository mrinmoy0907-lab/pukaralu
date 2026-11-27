"""Akhada procession and snan drill."""
from pathlib import Path

import pytest

from app.geo.site_model import build_site_model
from app.sim.analytics import analyse
from app.sim.config import ScenarioConfig
from app.sim.ctm_engine import CTMEngine
from app.sim.planning import TripPlanner
from app.sim.runner import load, run_scenario
from app.sim.thresholds import DEFAULT_PROFILE

from .conftest import ORIGIN

PROC = {"name": "Akhada A", "from_id": "g_parking", "to_id": "bath_main", "return_to_id": "g_exit_w", "start_s": 120,
        "speed_mps": 0.6, "length_m": 120, "participants": 600, "snan_duration_s": 300, "public_alternative_ids": ["bath_alt"]}


def cfg(**kw):
    base = dict(name="drill", engine="macro_ctm", time_step_s=1.0, duration_s=3000,
                demand=[{"gate_id": "g_bus", "rate_per_min": 60}],
                destinations=[{"target_id": "bath_main", "share": 1, "dwell_s": 120}],
                initial_population=[{"zone_id": "bath_main", "count": 300, "dwell_s": 1500}],
                processions=[PROC])
    base.update(kw)
    return ScenarioConfig.model_validate(base)


def test_procession_timeline_and_windows(demo_features):
    m = build_site_model(demo_features, ORIGIN)
    pl = TripPlanner(m, cfg())
    pp = pl.processions[0]
    v = PROC["speed_mps"]
    assert pp.t_head_arrive == pytest.approx(PROC["start_s"] + pp.out.length / v)
    assert pp.t_snan_end == pytest.approx(pp.t_head_arrive + PROC["length_m"] / v + PROC["snan_duration_s"])
    route = [w for w in pp.windows if w.reason.endswith("procession route") and w.corridors]
    # corridors close in route order: later corridors close later
    assert [w.t0 for w in route[:3]] == sorted(w.t0 for w in route[:3])
    for w in route:
        assert w.t1 - w.t0 >= PROC["length_m"] / v  # stays closed at least while the column passes
    assert pp.reserve is not None and pp.reserve.t0 < pp.t_head_arrive < pp.t_snan_end <= pp.reserve.t1
    # while reserved, visitors are sent to the alternative ghat
    t = pp.reserve.t0 + 1
    dests = {d.target_id for d in pl._destinations_at(t)}
    assert dests == {"bath_alt"}
    assert pl._destinations_at(0)[0].target_id == "bath_main"
    # the reserved ghat cannot be entered but can be left
    g = pl.graph_at(t)
    n = m.areas["bath_main"].node
    assert g.in_degree(n) == 0 and g.out_degree(n) > 0
    fp = pp.footprint(PROC["start_s"] + 300, m)
    assert fp is not None and fp.area == pytest.approx(PROC["length_m"] * 8, rel=0.25)


def test_drill_ctm_clears_ghat_holds_and_releases(demo_features):
    c = cfg()
    m = build_site_model(demo_features, ORIGIN)
    r = CTMEngine().run(m, c, DEFAULT_PROFILE)
    a = analyse(r, m, c, DEFAULT_PROFILE)
    d = a["drill"]
    pr = d["processions"][0]
    assert pr["ghat_clearance"]["public_at_reservation"] > 100
    assert pr["ghat_clearance"]["cleared_before_arrival"]
    assert d["held"]["peak"] > 10
    held = r["held"]
    assert held[-1] < 0.2 * max(held)  # released after the route reopens
    assert any(e["type"] == "closure" for e in r["events"]) and any(e["type"] == "reopen" for e in r["events"])
    i_res = int(pr["snan_start_s"])
    assert r["rec"].zone_counts["bath_main"][i_res] < 5  # nobody from the public in the ghat during the snan
    assert a["summary"]["held_peak"] == d["held"]["peak"]
    assert d["closures"] and d["interventions"]


def test_drill_outputs_written(demo_features, tmp_path):
    c = cfg(duration_s=1500).model_dump(mode="json")
    a = run_scenario(demo_features, ORIGIN, c, DEFAULT_PROFILE, Path(tmp_path))
    doc = load(Path(tmp_path) / "processions.json.gz")
    frames = doc["processions"][0]["frames"]
    assert len(frames) == 1501
    assert frames[0]["geom"] is None and frames[600]["geom"] is not None
    assert {f["phase"] for f in frames} >= {"waiting", "outbound", "snan"}
    assert load(Path(tmp_path) / "series.json.gz")["held"]
    assert a["drill"]["processions"][0]["name"] == "Akhada A"


def test_invalid_procession_rejected(demo_features):
    from app.sim.planning import PlanningError

    m = build_site_model(demo_features, ORIGIN)
    with pytest.raises(PlanningError, match="unknown"):
        TripPlanner(m, cfg(processions=[{**PROC, "to_id": "nowhere"}]))
