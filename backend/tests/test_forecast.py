"""'Next hours' forecast: current state + hourly arrivals, three demand bands."""
import pytest

from app.services.forecast import clock

from .conftest import wait_run


def test_clock():
    assert clock("06:30", 0) == "06:30"
    assert clock("23:30", 3600) == "00:30"
    assert clock("06:00", None) is None


def test_forecast_end_to_end(client):
    syn = next(s for s in client.get("/api/sites").json() if s["has_terrain"])
    sid = syn["id"]
    obs = [{"zone_fid": "hold_w", "count": 1500, "kind": "observed", "t_offset_s": 0, "source": "counter"},
           {"zone_fid": "bath_main", "count": 800, "kind": "observed", "t_offset_s": 0, "source": "cctv"},
           {"zone_fid": "c_bus", "count": 100, "kind": "observed", "t_offset_s": 0},
           {"zone_fid": "hold_w", "count": 9999, "kind": "forecast", "t_offset_s": 60}]
    assert client.post(f"/api/sites/{sid}/observations", json=obs).status_code == 201
    st = client.get(f"/api/sites/{sid}/forecast-state").json()
    used = {u["zone_id"]: u["count"] for u in st["used"]}
    assert used == {"hold_w": 1500, "bath_main": 800}  # forecasts are ignored, corridors cannot be initial states
    assert st["skipped"][0]["zone_id"] == "c_bus"
    body = {"name": "Morning peak", "start_clock": "06:00", "horizon_h": 2,
            "arrivals": [{"gate_id": "g_bus", "hour": 0, "persons_per_hour": 6000},
                         {"gate_id": "g_bus", "hour": 1, "persons_per_hour": 9000},
                         {"gate_id": "g_parking", "hour": 0, "persons_per_hour": 2000}],
            "bands": {"low": 0.6, "expected": 1.0, "high": 1.5}}
    f = client.post(f"/api/sites/{sid}/forecasts", json=body).json()
    assert set(f["runs"]) == {"low", "expected", "high"}
    for r in f["runs"].values():
        assert wait_run(client, r["id"], timeout=400)["status"] == "completed"
    res = client.get(f"/api/forecasts/{f['id']}").json()
    assert res["status"] == "completed"
    r = res["result"]
    assert r["band_summary"]["high"]["peak_population"] > r["band_summary"]["low"]["peak_population"]
    assert len(res["series"]["expected"]["times"]) == 2 * 3600 // 5 + 1
    # higher demand never exceeds a limit later than lower demand
    for z in r["zones"]:
        lo, hi = z["bands"]["low"]["first_exceed_s"], z["bands"]["high"]["first_exceed_s"]
        if lo is not None:
            assert hi is not None and hi <= lo + 5
    assert r["actions"]
    # the expected run starts with the observed people in place
    run = client.get(f"/api/runs/{f['runs']['expected']['id']}").json()
    init = {p["zone_id"]: p["count"] for p in run["config"]["initial_population"]}
    assert init == {"hold_w": 1500, "bath_main": 800}
    assert run["config"]["demand"][1]["start_s"] == pytest.approx(3600)
    assert len(client.get(f"/api/sites/{sid}/forecasts").json()) == 1


def test_forecast_validation(client):
    syn = next(s for s in client.get("/api/sites").json() if s["has_terrain"])
    bad = client.post(f"/api/sites/{syn['id']}/forecasts", json={"name": "x", "start_clock": "25:00", "arrivals": []})
    assert bad.status_code == 422
    bad = client.post(f"/api/sites/{syn['id']}/forecasts", json={"name": "x", "arrivals": [{"gate_id": "nope", "hour": 0, "persons_per_hour": 10}]})
    assert bad.status_code == 422
