"""Corridor POC (SIM data): M0 chain, M1 flood + evacuation, M2 junction, sensitivity, feeds, API, VA accuracy tools."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
CFG_FILE = ROOT / "data" / "sites" / "04_sim_nashik_corridor" / "poc" / "corridor_sim.json"


@pytest.fixture(scope="module")
def cfg():
    return json.loads(CFG_FILE.read_text())


# ------------------------------------------------------------------ config
def test_register_entries_are_declared_and_whatif_applies(cfg):
    from app.poc import config as pc

    regs = pc.assumptions(cfg)
    assert len(regs) > 40
    assert all(r["justification"] and r["source"] for r in regs)
    c2 = pc.apply_whatif(cfg, {"shuttle.fleet": 99, "junction.clearance.breakdown.median_min": 33})
    assert pc.v(c2, "shuttle.fleet") == 99 and pc.v(c2, "junction.clearance.breakdown")["median_min"] == 33
    assert pc.v(cfg, "shuttle.fleet") != 99  # original untouched
    with pytest.raises(pc.PocError):
        pc.apply_whatif(cfg, {"no.such": 1})


# ------------------------------------------------------------------ M0
def test_chain_conserves_and_answers(cfg):
    from app.poc import chain

    r = chain.simulate(cfg, start_min=180, minutes=600)
    s = r["series"]
    assert all(0 <= x["op_fill"] <= 1.0 for x in s)
    assert all(x["holding"][h] <= r["params"]["holding_capacity"][h] + 1 for x in s for h in x["holding"])
    a = chain.answers(cfg, r, 360)
    assert {n["id"] for n in a["q1_counts"]} >= {"nh", "op", "shuttle", "ip"}
    assert len(a["q4_keeping_pace"]) == 4
    bn = chain.bottlenecks(cfg, r)
    assert [b["rank"] for b in bn] == list(range(1, len(bn) + 1))
    assert bn[0]["peak_ratio"] >= bn[-1]["peak_ratio"]


def test_fewer_buses_make_the_shuttle_the_bottleneck(cfg):
    from app.poc import scenarios as S

    base = S.run(cfg, "m0", light=True)
    few = S.run(cfg, "m0", whatif={"shuttle.fleet": 80}, light=True)
    assert few["decision"] == "shuttle"
    assert few["kpis"]["board_queue_peak"] > 5 * base["kpis"]["board_queue_peak"]


# ------------------------------------------------------------------ M1
def test_flood_forecast_orders_elements_by_level(cfg):
    from app.poc import flood

    fc = flood.forecast(cfg, {"rain_mm": 110, "rain_h": 3, "rain_start_min": 0,
                              "releases": [{"at_min": 15, "cumec": 1500}, {"at_min": 45, "cumec": 2400}], "horizon_min": 300})
    ga = [e for e in fc["elements"] if e["ghat"] == "ghat_main"]
    t = [e["t_p50_min"] for e in ga if e["t_p50_min"] is not None]
    assert t == sorted(t) and len(t) >= 4  # lower steps flood first
    for e in ga:
        if e["t_p10_min"] is not None and e["t_p90_min"] is not None:
            assert e["t_p10_min"] <= e["t_p50_min"] <= e["t_p90_min"]
    cal = flood.calibration(cfg)
    assert cal["nse"] > 0.8


def test_no_rain_no_release_no_evacuation(cfg):
    from app.poc import scenarios as S

    r = S.run(cfg, "m1", {"rain_mm": 0, "releases": []}, light=True)
    assert r["affected"] == [] and r["decision"]["evacuate"] is False


def test_evacuation_trigger_is_latest_safe(cfg):
    from app.poc import evac, flood

    fc = flood.forecast(cfg, {"rain_mm": 110, "rain_h": 3, "rain_start_min": 0,
                              "releases": [{"at_min": 15, "cumec": 1500}, {"at_min": 45, "cumec": 2400}], "horizon_min": 300})
    persons = {"ghat_main": 1700, "ghat_alt": 1700}
    p = evac.plan(cfg, fc, persons)
    assert p["all_out_before_water"] and p["recommended_trigger_min"] is not None
    late = evac.plan(cfg, fc, persons, start_min=p["recommended_trigger_min"] + 10)
    assert not late["all_out_before_water"]
    closed = evac.plan(cfg, fc, persons, start_min=p["recommended_trigger_min"], gates={"c_exit_w": 0})
    assert any(ph["corridors"]["c_exit_w"] == "closed (operator)" for ph in closed["phases"])


def test_crowd_pressure_rises_with_density():
    from app.poc import evac

    assert evac.pressure(1.0) < evac.pressure(4.0) < evac.pressure(6.0)


# ------------------------------------------------------------------ M2
def test_junction_incident_queue_and_playbook(cfg):
    from app.poc import junction as J

    inc = {"arm": "S", "lanes_blocked": 2, "kind": "breakdown", "location": "approach"}
    no = J.simulate(cfg, inc, clearance_min=90)
    assert no["spillback"]["upstream_min"] is not None and no["spillback"]["op_exit_min"] > no["spillback"]["upstream_min"]
    plan = J.simulate(cfg, inc, J.default_actions(cfg), clearance_min=90)
    assert plan["max_queue_m"]["S"] < no["max_queue_m"]["S"] and plan["spillback"]["op_exit_min"] is None
    short = J.simulate(cfg, inc, clearance_min=10)
    assert short["max_queue_m"]["S"] < no["max_queue_m"]["S"]


def test_webster_cycle_bounds(cfg):
    from app.poc import junction as J

    w = J.webster(cfg, {}, {g["id"]: 300 for g in J._groups(cfg)}, cfg["junction"]["phases"], 4)
    assert 60 <= w["cycle_s"] <= 180 and abs(sum(w["greens"].values()) + 12 - w["cycle_s"]) < 1


def test_ensemble_is_reproducible(cfg):
    from app.poc import junction as J

    inc = {"arm": "S", "lanes_blocked": 2, "kind": "accident", "location": "approach"}
    a, b = J.ensemble(cfg, inc, n=8, seed=5), J.ensemble(cfg, inc, n=8, seed=5)
    assert a == b and a["clearance_min"]["p10"] <= a["clearance_min"]["p90"]


# ------------------------------------------------------------------ sensitivity, feeds
def test_sensitivity_rows_and_flips(cfg):
    from app.poc import scenarios as S

    s = S.sensitivity(cfg, "m2", limit=5)
    assert s["kpi"] == "max_queue_m" and len(s["rows"]) == 5
    assert s["rows"][0]["swing"] >= s["rows"][-1]["swing"]


def test_feeds_are_seeded_and_tagged(cfg):
    from app.poc import feeds

    for f in feeds.FEEDS:
        if f["key"] == "shuttle_avl":
            continue
        a, b = feeds.generate(cfg, f["key"]), feeds.generate(cfg, f["key"])
        assert a == b and a and all(r["tag"] == "SIM" and r["seed"] == f["seed"] for r in a)


# ------------------------------------------------------------------ access chain, regional layer, flood structure
def test_arrival_channels_follow_mode_share(cfg):
    from app.poc import chain

    r = chain.simulate(cfg, start_min=180, minutes=600)
    tot = {k: sum(x["channels_ph"][k] for x in r["series"]) for k in r["series"][0]["channels_ph"]}
    ms = cfg["demand"]["mode_share"]["value"] if isinstance(cfg["demand"]["mode_share"], dict) and "value" in cfg["demand"]["mode_share"] else cfg["demand"]["mode_share"]
    assert tot["road"] > tot["local_walk"] > 0 and tot["train"] > 0 and tot["sadhugram"] > 0
    # shares of person arrivals keep the order of the declared mode shares
    assert (tot["train"] < tot["road"]) == (ms["train"] < ms["road_parking"])
    assert any(x["erickshaw_ph"] > 0 for x in r["series"])


def test_regional_flow_conserves_pilgrims(cfg):
    from app.poc import regional

    f = regional.flow(cfg)
    assert f["not_routed"] + f["routed"] == f["snan_pilgrims"]
    assert abs(sum(f["channels"].values()) - f["routed"]) <= 2
    assert abs(sum(n["total"] for n in f["nodes"]) - f["routed"]) <= 4
    assert len(f["corridors"]) == 8 and sum(c.get("poc", False) for c in f["corridors"]) == 1
    for c in f["corridors"]:
        assert c["vehicles"] == pytest.approx(c["bus"] + c["car"] + c["two_wheeler"] + c["auto"], abs=4)
        assert c["vehicles_per_lane_dir"] > 0
    assert all(0.5 < n["share_through_parking"] < 0.9 for n in f["nodes"])


def test_inundation_sequence_and_flood_lines(cfg):
    from app.poc import flood

    seq = flood.inundation_sequence(cfg)
    for g in seq:
        qs = [e["q_cumec"] for e in g["sequence"]]
        assert qs == sorted(qs) and g["sequence"][-1]["key"] == "road"
        assert all(e["q_cusec"] == pytest.approx(e["q_cumec"] * flood.CUSEC, rel=0.01) for e in g["sequence"])
    t = np.arange(0, 300, 5.0)
    q = np.linspace(0, 4000, len(t))
    fl = flood.flood_lines(cfg, t, q)
    crossed = [fl[k]["crossed_at_min"] for k in ("blue_line_cumec", "red_line_cumec", "red_line_breach_cumec")]
    assert all(c is not None for c in crossed) and crossed == sorted(crossed)
    assert flood.flood_lines(cfg, t, q * 0)["blue_line_cumec"]["crossed_at_min"] is None
    # the same rating issued in cusec gives the same table in m3/s
    c2 = json.loads(json.dumps(cfg))
    c2["flood"]["rating_ghat_a"]["value"] = [[x * flood.CUSEC, h] for x, h in cfg["flood"]["rating_ghat_a"]["value"]]
    c2["flood"]["rating_units"]["value"] = "cusec"
    assert np.allclose(flood.rating_table(c2), flood.rating_table(cfg))


def test_each_ghat_can_carry_its_own_section(cfg):
    from app.poc import flood, scenarios as S

    c2 = json.loads(json.dumps(cfg))
    g = c2["ghats"]["items"][1]
    g["rating"] = [[x * flood.CUSEC, h + 1.0] for x, h in cfg["flood"]["rating_ghat_a"]["value"]]  # issued in cusec, 1 m higher
    g["rating_units"] = "cusec"
    g["element_rl"] = {e["key"]: e["rl"] + 1.0 for e in cfg["ghats"]["elements"]}
    a = {x["ghat"]: x for x in flood.inundation_sequence(cfg)}
    b = {x["ghat"]: x for x in flood.inundation_sequence(c2)}
    gid = g["id"]
    # same section shifted by 1 m with levels shifted by 1 m: same discharges, levels +1 m
    assert [e["rl"] for e in b[gid]["sequence"]] == [e["rl"] + 1.0 for e in [x for x in flood.inundation_sequence({**cfg, "ghats": {**cfg["ghats"], "items": [{**g, "rating": None, "element_rl": None}]}})[0]["sequence"]]]
    first = c2["ghats"]["items"][0]["id"]
    assert [e["q_cumec"] for e in b[first]["sequence"]] == [e["q_cumec"] for e in a[first]["sequence"]]
    r = S.run(c2, "m1")
    assert any(e["ghat"] == gid and e["rl"] == cfg["ghats"]["elements"][0]["rl"] + 1.0 for e in r["forecast"]["elements"])


def test_m1_cascade_declares_flood_lines(cfg):
    from app.poc import scenarios as S

    r = S.run(cfg, "m1")
    assert r["forecast"]["flood_lines"]["blue_line_cumec"]["crossed_at_min"] is not None
    acts = [a["action"] for a in r["cascade"]["actions"]]
    assert any("blue line" in a for a in acts) and any("red line" in a for a in acts)
    assert all("nh_queue_km" in x for x in r["cascade"]["with_plan"])


def test_bus_positions_in_lonlat_stay_on_the_route():
    from app.poc import chain

    route = [(73.73, 19.92), (73.80, 19.98)]
    pos = chain.bus_positions(route, [{"state": "to_ip", "km": 5}, {"state": "to_op", "km": 5}], 10)
    assert all(73.72 < p["x"] < 73.81 and 19.91 < p["y"] < 19.99 for p in pos)


# ------------------------------------------------------------------ API
@pytest.fixture
def poc(client, monkeypatch):
    monkeypatch.setenv("PK_OPS_AUTORUN", "0")
    monkeypatch.setenv("PK_POC_PRIVATE", "0")  # SIM only, whatever issued overrides this machine holds
    sites = client.get("/api/sites").json()
    return client, next(s["id"] for s in sites if "Nashik" in s["name"]), next(s["id"] for s in sites if "Nashik" not in s["name"])


def test_poc_api(poc):
    c, sid, other = poc
    assert c.get(f"/api/poc/{other}").status_code == 404
    o = c.get(f"/api/poc/{sid}").json()
    assert o["sim"] and o["stages"][0] == "DETECT" and len(o["feeds"]) == 8
    assert len(o["regional"]["corridors"]) == 8
    r = c.post(f"/api/poc/{sid}/run/m0", json={"whatif": {"shuttle.fleet": 120}, "crowd": False})
    assert r.status_code == 200 and [s["stage"] for s in r.json()["stages"]] == o["stages"]
    assert r.json()["circulation"]["features"]
    assert c.post(f"/api/poc/{sid}/run/m0", json={"whatif": {"bad.path": 1}}).status_code == 422
    assert c.post(f"/api/poc/{sid}/run/m9", json={}).status_code == 422
    b = c.get(f"/api/poc/{sid}/buses?clock=09:00").json()
    assert len(b["buses"]) == 160 and "x" not in b["buses"][0]
    csv = c.get(f"/api/poc/{sid}/feeds/nh_counts?format=csv")
    assert csv.status_code == 200 and csv.text.startswith("clock,")
    for u, kind in (("circulation.pdf", b"%PDF"), ("model-card.pdf", b"%PDF")):
        x = c.get(f"/api/poc/{sid}/{u}")
        assert x.status_code == 200 and x.content.startswith(kind)
    x = c.get(f"/api/poc/{sid}/registers.xlsx?sensitivity=false")
    assert x.status_code == 200 and x.content[:2] == b"PK"


def test_poc_act_raises_alerts_with_timed_actions(poc):
    c, sid, _ = poc
    r = c.post(f"/api/poc/{sid}/act", json={"scenario": "m2"}).json()
    assert r["raised"]
    al = c.get(f"/api/ops/{sid}/alerts").json()
    al = al if isinstance(al, list) else al.get("alerts", [])
    a = next(a for a in al if a["type"] == "junction_blocked")
    assert a["approval_needed"] and all(x.get("at") for x in a["recommended"])


# ------------------------------------------------------------------ VA accuracy tools
def test_stalled_bus_detection():
    from app.ops.accuracy import stalled

    seq = [(t, [{"cls": "bus", "box": [100, 100, 200, 180]}, {"cls": "bus", "box": [10 + 30 * t, 0, 90 + 30 * t, 60]}]) for t in range(0, 120, 2)]
    ev = stalled(seq, "bus", 60)
    assert len(ev) == 1 and ev[0]["duration_s"] >= 100 and ev[0]["box"] == [100, 100, 200, 180]


def test_homography_recovers_ground_points():
    from app.ops.accuracy import apply_h, solve_homography

    H = np.array([[40.0, 5.0, 10.0], [2.0, 60.0, -5.0], [0.01, 0.4, 1.0]])
    img = [[0.1, 0.4], [0.9, 0.4], [0.9, 0.95], [0.1, 0.95], [0.5, 0.7]]
    gnd = apply_h(H, img).tolist()
    r = solve_homography(img, gnd)
    assert r["rmse_m"] < 0.01
    assert np.allclose(apply_h(r["H"], [[0.3, 0.6]]), apply_h(H, [[0.3, 0.6]]), atol=1e-3)


def test_accuracy_summary_before_after():
    from app.ops.accuracy import _summary

    frames = [{"condition": "night", "truth": 20, "before": 10, "after": 18}, {"condition": "day", "truth": 30, "before": 27, "after": 29}]
    rows = {(r["condition"], r["pipeline"]): r for r in _summary(frames)}
    assert rows[("night", "before")]["mae"] == 10 and rows[("night", "after")]["mae"] == 2
    assert rows[("all", "after")]["bias"] < 0
