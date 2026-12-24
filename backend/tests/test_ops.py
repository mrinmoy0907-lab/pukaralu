"""Operations (live twin) API: I1 density, C1 coverage, A1 workflow, I2, I3, S2, S3, A2, A3, V1, V2."""
from __future__ import annotations

import pytest


@pytest.fixture
def ops(client, monkeypatch):
    monkeypatch.setenv("PK_OPS_AUTORUN", "0")
    from app import config

    config.get_settings.cache_clear()
    sites = client.get("/api/sites").json()
    sid = next(s["id"] for s in sites if "Rajamahendravaram" in s["name"])
    return client, sid


def test_live_state_density_and_cameras(ops):
    c, sid = ops
    st = c.get(f"/api/ops/{sid}/state").json()
    assert st["sim"] is True
    zones = {z["zone_id"]: z for z in st["zones"]}
    bm = zones["bath_main"]
    assert bm["measured"] and bm["density"] > 0 and bm["band"] in ("normal", "crowded", "critical")
    # density = sum(counts) / sum(counted areas) of the zone's online cameras
    cams = [x for x in st["cameras"] if x["zone_id"] == "bath_main" and x.get("person_count") is not None]
    assert abs(sum(x["person_count"] for x in cams) / sum(x["counted_area_m2"] for x in cams) - bm["density"]) < 0.01
    assert zones["p2_sat"]["measured"] is False and zones["p2_sat"]["band"] == "unknown"
    assert any(x["status"] == "offline" for x in st["cameras"])
    d = c.get(f"/api/ops/{sid}/zones/bath_main").json()
    assert len(d["series"]) > 50 and d["forecast"]["ok"]
    r = c.get(f"/api/ops/{sid}/cameras/CAM-05/frame.svg")
    assert r.status_code == 200 and "SIM FEED" in r.text


def test_coverage_report(ops):
    c, sid = ops
    r = c.get(f"/api/ops/{sid}/coverage").json()
    assert r["summary"]["cameras"] == 18 and r["summary"]["proposed"] == 2
    cam = next(x for x in r["cameras"] if x["camera_id"] == "CAM-10")
    assert cam["counted_area_m2"] > 1000 and cam["visible"]["type"] in ("Polygon", "MultiPolygon")
    ex = c.get(f"/api/ops/{sid}/coverage?include=existing").json()
    assert ex["summary"]["area_covered_pct"] <= r["summary"]["area_covered_pct"]
    near = c.get(f"/api/ops/{sid}/cameras/nearest", params={"lon": cam["lon"], "lat": cam["lat"]}).json()["cameras"]
    assert near
    assert c.get(f"/api/ops/{sid}/cameras/export.csv").text.startswith("camera_id,")


def test_alert_workflow_surge_divert_and_close(ops):
    c, sid = ops
    assert c.post(f"/api/ops/{sid}/scenario/surge", json={"zone_id": "bath_main", "factor": 3, "minutes": 40}).json()["ok"]
    c.post(f"/api/ops/{sid}/clock", json={"action": "step", "seconds": 1800})
    al = c.get(f"/api/ops/{sid}/alerts").json()["alerts"]
    crit = [a for a in al if a["type"] in ("density_critical", "forecast_critical")]
    assert crit, [a["title"] for a in al]
    a = crit[0]
    assert any(r["effect"] == "divert" for r in a["recommended"])
    # operator sends; it needs supervisor approval
    r = c.post(f"/api/ops/{sid}/alerts/{a['id']}/send?role=U1").json()
    assert r["status"] == "pending_approval"
    assert c.post(f"/api/ops/{sid}/alerts/{a['id']}/approve?role=U1").status_code == 403
    r = c.post(f"/api/ops/{sid}/alerts/{a['id']}/approve?role=U2").json()
    assert r["status"] == "active" and r["tasks"]
    st = c.get(f"/api/ops/{sid}/state").json()
    assert st["controls"]["divert"] or st["controls"]["holds"]
    tasks = c.get(f"/api/ops/{sid}/tasks?role=U3").json()["tasks"]
    tk = next(t for t in tasks if t["alert_id"] == a["id"])
    assert c.post(f"/api/ops/{sid}/tasks/{tk['id']}/ack?role=U3").json()["status"] in ("acknowledged",)
    assert c.post(f"/api/ops/{sid}/tasks/{tk['id']}/done?role=U3", json={"note": "barricade placed"}).json()["status"] == "done"
    assert c.get(f"/api/app/{sid}/home").json()["advisories"]
    r = c.post(f"/api/ops/{sid}/alerts/{a['id']}/close?role=U2").json()
    assert r["status"] == "closed" and any("lifted" in e["text"] for e in r["log"])


def test_escalation_when_not_acknowledged(ops):
    c, sid = ops
    c.post(f"/api/ops/{sid}/clock", json={"action": "sim_field", "sim_field": False})
    a = c.post(f"/api/ops/{sid}/alerts?role=U1", json={"title": "Fight near the plaza", "zone_id": "plaza", "severity": "medium"}).json()
    c.post(f"/api/ops/{sid}/alerts/{a['id']}/send?role=U1")
    c.post(f"/api/ops/{sid}/clock", json={"action": "step", "seconds": 600})
    tasks = [t for t in c.get(f"/api/ops/{sid}/tasks?role=U2").json()["tasks"] if t["alert_id"] == a["id"]]
    assert tasks and tasks[0]["status"] == "escalated"


def test_lost_and_found_flow(ops):
    c, sid = ops
    r = c.post(f"/api/ops/{sid}/scenario/lost_child").json()
    cid = r["case"]
    c.post(f"/api/ops/{sid}/clock", json={"action": "step", "seconds": 2400})
    case = next(x for x in c.get(f"/api/ops/{sid}/cases").json()["cases"] if x["id"] == cid)
    assert case["matches"], "SIM VA search produced no match"
    m = max(case["matches"], key=lambda m: m["confidence"])
    c.post(f"/api/ops/{sid}/cases/{cid}/confirm?role=U1", json={"match_id": m["id"]})
    case = c.post(f"/api/ops/{sid}/cases/{cid}/assign?role=U1").json()
    assert case["status"] == "assigned"
    case = c.post(f"/api/ops/{sid}/cases/{cid}/found?role=U3").json()
    assert case["status"] == "found" and case["time_to_find_min"] > 0
    assert c.post(f"/api/ops/{sid}/cases/{cid}/close?role=U8").json()["status"] == "closed"
    assert c.get(f"/api/ops/{sid}/snapshot/{m['id']}.svg").status_code == 200


def test_integration_custom_source_and_limit(ops):
    c, sid = ops
    src = {"key": "river2", "name": "River gauge (test)", "protocol": "http_push", "type": "river_level", "unit": "m",
           "mapping": {"entity_id": "station", "value": "data.level", "timestamp": "ts"}, "limit_above": 15.0, "widget": True}
    t = c.post(f"/api/ops/{sid}/sources/test", json={"source": src, "sample": {"station": "DWL", "data": {"level": 15.6}, "ts": "x"}}).json()
    assert t["records"][0]["value"] == 15.6 and not t["issues"]
    r = c.post(f"/api/ops/{sid}/sources", json=src).json()
    tok = r["token"]
    assert c.post(f"/api/ingest/{sid}/river2", json={"station": "DWL", "data": {"level": 15.6}}).status_code == 401
    assert c.post(f"/api/ingest/{sid}/river2", json={"station": "DWL", "data": {"level": 15.6}},
                  headers={"X-Source-Token": tok}).json()["accepted"] == 1
    c.post(f"/api/ops/{sid}/clock", json={"action": "step", "seconds": 60})
    al = c.get(f"/api/ops/{sid}/alerts").json()["alerts"]
    assert any(a["type"] == "feed_limit" for a in al)
    s = next(x for x in c.get(f"/api/ops/{sid}/sources").json()["sources"] if x["key"] == "river2")
    assert s["status"] in ("ok", "stale") and s["messages"] == 1


def test_forecast_traffic_dashboard_reports(ops):
    c, sid = ops
    f = c.get(f"/api/ops/{sid}/forecast").json()
    assert f["zones"] and "f30" in f["zones"][0] and "why" not in f["zones"][0]
    z = c.get(f"/api/ops/{sid}/forecast/{f['zones'][0]['zone_id']}").json()
    assert z["forecast"]["why"]["weights"]
    t = c.post(f"/api/ops/{sid}/traffic/run", json={"plan_a": {}, "plan_b": {"open_lots_from": {"p2_sat": 4.5, "p3_sat": 4.5}}}).json()
    assert t["a"]["ok"] and t["compare"]["kpis"]
    a_over = t["a"]["kpis"]["overflow_pcu"]
    assert t["b"]["kpis"]["overflow_pcu"] < a_over
    d = c.get(f"/api/ops/{sid}/dashboard?role=U4").json()
    assert d["footfall"]["in_measured_zones"] > 0 and "zones_by_band" in d
    for fmt, sig in (("pdf", b"%PDF"), ("xlsx", b"PK"), ("csv", b"clock"), ("geojson", b"{")):
        r = c.get(f"/api/ops/{sid}/reports/daily.{fmt}")
        assert r.status_code == 200 and r.content[: len(sig)] == sig, fmt
    rp = c.get(f"/api/ops/{sid}/replay").json()
    assert rp["snapshots"]


def test_search_card_gaps_layouts_app(ops):
    c, sid = ops
    res = c.get(f"/api/ops/{sid}/search", params={"q": "main ghat"}).json()["results"]
    assert res
    card = c.get(f"/api/ops/{sid}/card/bath_main").json()
    assert card["safe_capacity"] > 0 and card["cameras"] and card["facilities_nearby"]
    g = c.get(f"/api/ops/{sid}/facilities/gaps").json()
    assert g["zones"] and any(x["type"] == "toilet" for x in g["gaps"])
    assert c.post(f"/api/ops/{sid}/layouts", json={"name": "Layout A"}).status_code == 201
    assert c.post(f"/api/ops/{sid}/layouts", json={"name": "Layout B"}).status_code == 201
    cmp = c.get(f"/api/ops/{sid}/layouts/compare?a=layout_a&b=layout_b").json()
    assert cmp["a"]["summary"]["holding_capacity"] == 18000
    assert c.post(f"/api/ops/{sid}/layouts/layout_b/publish").json()["status"] == "published"
    sos = c.post(f"/api/app/{sid}/sos", json={"lon": 81.768, "lat": 17.004}).json()
    assert sos["ok"]
    assert c.post(f"/api/app/{sid}/missing", json={"name": "Ramu", "description": "white shirt"}).json()["ok"]


def test_satellite_parking_outside_pedestrian_geometry(ops):
    """Shuttle-served satellite lots (pedestrian_network: false) stay ops / traffic zones but must not add
    unconnected islands to the walkable area, which the agent-based engine rejects."""
    c, sid = ops
    from app.geo.site_model import build_site_model

    site = next(s for s in c.get("/api/sites").json() if s["id"] == sid)
    feats = c.get(f"/api/sites/{sid}/features").json()["features"]
    assert {f["id"] for f in feats if f["properties"].get("pedestrian_network") is not None and not f["properties"]["pedestrian_network"]} == {"p2_sat", "p3_sat"}
    m = build_site_model(feats, tuple(site["origin"]))
    assert m.walkable.geom_type == "Polygon"
    zones = {z["zone_id"] for z in c.get(f"/api/ops/{sid}/state").json()["zones"]}
    assert {"p2_sat", "p3_sat"} <= zones
