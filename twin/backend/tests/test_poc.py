"""POC brief: M0 baseline day, M1 ghat flood & 60-min evacuation, M2 shuttle incident at J1, registers and count check."""
from conftest import ticks


def test_m0_answers(client, H, engine):
    r = client.get("/api/poc/m0", headers=H("operator"))
    assert r.status_code == 200, r.text
    a = r.json()["answers"]
    for q in ("q1", "q2", "q3", "q4", "q5"):
        assert q in a
    q1 = a["q1"]
    assert q1["op"]["total"] > 0 and q1["ip"]["pilgrims"] >= 0
    assert set(q1["ghats"]) >= {"Z-SR", "Z-AY", "Z-GW"}
    assert a["bottlenecks"], "ranked bottlenecks expected"
    assert r.json()["layout"]["features"]
    b = client.get("/api/poc/buses", headers=H("operator")).json()
    assert b["summary"]["fleet"] == 1800 and len(b["buses"]) > 0


def test_flood_model_reproduces_2026_event():
    from app.poc import flood
    val = flood.validate_2026()
    assert val["kapila_rl_at_peak"] > val["kapila_drawing_mark"]["rl"]   # reference flood overtops the Gowthami retaining wall
    assert abs(flood.stage(flood.SARASWATHI, 1000000) - 17.30) < 0.01   # assumed rating table point
    assert "Step 1 (bathing front)" in val["levels_under_at_peak"]["Z-SR"]


def test_m1_flood_evacuation(client, H, engine):
    h = H("operator")
    v = client.post("/api/poc/m1/start", json={}, headers=h).json()
    assert v["active"] and v["plan"]["evac_start_rel"] is not None
    assert set(v["stages"]) == {"DETECT", "CONNECT", "FORESEE", "AI ENGINE", "ENABLE", "ACT"}
    start0 = v["plan"]["evac_start_rel"]
    v2 = client.post("/api/poc/m1/inputs", json={"releases": [{"t_min": -60, "cusecs": 8000}, {"t_min": 0, "cusecs": 40000}]}, headers=h).json()
    assert v2["plan"]["evac_start_rel"] <= start0          # probe Q1: a bigger release must bring the evacuation forward
    r = client.post("/api/poc/m1/approve", headers=h)
    assert r.status_code == 400 and "Choose where" in r.json()["detail"]     # the twin never picks the destination itself
    for g in v2["evac_routes"]:
        opts = g["options"]
        assert opts and g["chosen"] is None and opts[0]["rank"] == 1 and len(opts[0]["coords"]) >= 2
        assert [o["score"] for o in opts] == sorted(o["score"] for o in opts)
        v2 = client.post("/api/poc/m1/route", json={"ghat": g["ghat"], "to": opts[-1]["to"]}, headers=h).json()   # any option, not only the first
    assert all(g["chosen"] for g in v2["evac_routes"])
    # the river grid stays on the mapped river surface; evacuation cameras are offered with their feed
    from shapely.geometry import shape
    from shapely.ops import unary_union
    G = v2["river_grid"]
    water = unary_union([shape(g) for g in G["water"]]).buffer(0.0002)
    cells = [shape(f["geometry"]) for f in G["cells"]["features"]]
    assert cells and sum(c.difference(water).area for c in cells) / sum(c.area for c in cells) < 0.08
    cams = v2["cameras"]
    assert any(c["role"] == "ghat" for c in cams) and all(c["frame"] and len(c["location"]) == 2 for c in cams)
    assert client.get(cams[0]["frame"], headers=h).status_code == 200
    assert "min" in v2["stages"]["ENABLE"]["summary"]                      # times carry their unit
    v3 = client.post("/api/poc/m1/approve", headers=h).json()
    assert v3["approved"] and v3["approved"]["routes"]
    alerts = client.get("/api/alerts", headers=h).json()
    items = alerts["items"] if isinstance(alerts, dict) else alerts
    assert any((a.get("rule_id") or "").startswith("M1-") for a in items)
    s = client.get("/api/poc/sensitivity?scenario=m1", headers=h).json()
    assert s["rows"] and max(r["swing"] for r in s["rows"]) > 0
    client.post("/api/poc/m1/stop", headers=h)


def test_m2_junction_playbook(client, H, engine):
    h = H("operator")
    v = client.post("/api/poc/m2/start", json={"type": "accident"}, headers=h).json()
    assert v["active"]
    base = v["model"]
    assert base["peak_queue_m"]["S"] > 0
    for pid in ("P1", "P2", "P3", "P4", "P5", "P6"):
        v = client.post("/api/poc/m2/intervention", json={"id": pid, "on": True}, headers=h).json()
    assert v["model"]["peak_queue_m"]["S"] < base["peak_queue_m"]["S"]
    assert v["model"]["spillback_OP_min"] is None
    assert v["model"]["recovered_min"] is not None
    ticks(engine, 2)
    assert client.get("/api/poc/sensitivity?scenario=m2", headers=h).status_code == 200
    client.post("/api/poc/m2/stop", headers=h)


def test_registers_and_counts(client, H):
    h = H("operator")
    r = client.get("/api/poc/registers", headers=h).json()
    assert len(r["assumptions"]) > 40 and r["synthetic"] and r["models"]
    assert all(a["basis"] for a in r["assumptions"])
    c = client.get("/api/poc/counts", headers=h).json()
    assert c["rows"]
    assert c["mape"]["day_after"] < c["mape"]["day_before"]
    cid = c["rows"][0]["camera_id"]
    c2 = client.post("/api/poc/counts", json={"camera_id": cid, "hand": 123}, headers=h).json()
    assert next(x for x in c2["rows"] if x["camera_id"] == cid)["hand"] == 123
    e = client.get("/api/poc/explainer.html", headers=h)
    assert e.status_code in (200, 404)


def test_poc_flows_and_geometry(client, H, engine):
    """Routes follow the road network; M1 river grid + evacuation routes; M2 recommended playbook; M0 bottleneck → task."""
    h = H("operator")
    lay = client.get("/api/poc/layout", headers=h).json()
    main = next(f for f in lay["features"] if f["properties"]["role"] == "shuttle_main")
    assert len(main["geometry"]["coordinates"]) > 20, "shuttle route should follow the road network"
    v = client.post("/api/poc/m1/start", json={}, headers=h).json()
    g = v["river_grid"]
    assert g and len(g["cells"]["features"]) >= 20 and len(g["depth"][0]) == len(v["forecast"]["t_min"])
    assert len(v["evac_routes"]) == 3
    client.post("/api/poc/m1/stop", headers=h)
    m2 = client.post("/api/poc/m2/start", json={"type": "accident"}, headers=h).json()
    rec = m2["recommend"]
    assert rec["steps"], "an accident should have a recommended playbook"
    after = client.post("/api/poc/m2/recommended", headers=h).json()
    assert {s["id"] for s in rec["steps"]} <= set(after["active_steps"])
    client.post("/api/poc/m2/stop", headers=h)
    bn = client.get("/api/poc/m0", headers=h).json()["answers"]["bottlenecks"]
    assert all(r["action"] and r["level"] in ("Act", "Watch", "Normal") for r in bn)
    t = client.post("/api/poc/m0/act", json={"id": bn[0]["id"]}, headers=h)
    assert t.status_code == 200 and t.json()["id"].startswith("AL-")
    bn2 = client.get("/api/poc/m0", headers=h).json()["answers"]["bottlenecks"]
    assert next(r for r in bn2 if r["id"] == bn[0]["id"])["task"]["id"] == t.json()["id"]


def test_poc_demand(client, H):
    """Peak-day footfall model reproduces the plan figures and responds to inputs; live chain values present."""
    h = H("operator")
    d = client.get("/api/poc/demand", headers=h).json()
    assert d["build"]["Rajamahendravaram"]["total"] == 76.0 and d["build"]["Kovvur"]["total"] == 24.0
    assert d["build"]["Rajamahendravaram"]["via_parking_pct"] == 60.6
    mum = next(c for c in d["corridors"] if c["id"] == "mumbai")
    assert mum["per_lane"] == 23200 and mum["poc"]
    assert set(d["live"]) == {"arrival", "op", "shuttle", "ip", "holding", "ghat"}
    d2 = client.post("/api/poc/demand", json={"inputs": {"train_l": 16}}, headers=h).json()
    assert d2["flow"]["channels"]["road"]["total"] == 50.0 and d2["scale"] < 1


def test_m2_detour_on_road_network(client, H, engine):
    """Any incident spot on the route: detours found on the real roads avoid the closed stretch, come back to the
    route after it, and the chosen one re-routes shuttles (P5) with tasks to Traffic Police and APSRTC."""
    from app.poc import detour as DT
    h = H("operator")
    client.post("/api/poc/m2/stop", headers=h)
    v = client.post("/api/poc/m2/start", json={"type": "accident", "lon": 81.7900, "lat": 16.9905, "source": "map"}, headers=h).json()
    site = v["inc"]["site"]
    assert len(v["detours"]) >= 2
    for d in v["detours"]:
        c = d["geometry"]["coordinates"]
        assert min(DT._seg_m((site["lon"], site["lat"]), tuple(a), tuple(b)) for a, b in zip(c, c[1:])) >= DT.BLOCK_M
        assert d["divert"]["before_m"] > 0 and d["rejoin"]["after_m"] > 0 and d["extra_min"] >= 0
    assert "P5" not in {s["id"] for s in v["recommend"]["steps"]}          # re-routing waits for the commander's choice
    best = max(v["detours"], key=lambda d: d["share"])
    assert best["share"] > 0
    v = client.post("/api/poc/m2/detour", json={"id": best["id"]}, headers=h).json()
    assert v["detour"] == best["id"] and "P5" in v["active_steps"]
    rules = {a["rule"] for a in v["stages"]["ACT"]["alerts"]}
    assert {"M2-DETOUR", "M2-P5"} <= rules
    ch = engine.world.poc_chain
    assert ch.alt_geom is not None and ch.route_len[1] > ch.route_len[0] * 0.9
    assert client.post("/api/poc/m2/detour", json={"id": "nope"}, headers=h).status_code == 400
    client.post("/api/poc/m2/stop", headers=h)
    assert ch.alt_geom is None


def test_jump_to_time_of_day(client, H, engine):
    """Jump the twin's clock to 06:00 (peak snan) and 18:30 (evening aarti); boarding wait never explodes."""
    from app.poc import m0
    h = H("admin")
    w = engine.world
    for hr in (6.0, 18.5):
        r = client.post("/api/sim/control", json={"action": "jump", "hour": hr}, headers=h)
        assert r.status_code == 200, r.text
        assert abs(((w.hour() - hr + 12) % 24) - 12) < 0.05
        a = m0.answers(w)
        assert a["q2"]["total_min"] < 600
        shut = next((b for b in a["bottlenecks"] if b["id"] == "SHUTTLE"), None)
        assert shut is None or float(shut["now"].split()[0]) < 300
    assert client.post("/api/sim/control", json={"action": "jump", "hour": 30}, headers=h).status_code == 400
    sim = client.get("/api/sim", headers=h).json()
    assert len(sim["day_schedule"]) >= 6


def test_stale_ghat_closure_is_cleared_and_held_flow_is_named(client, H, engine):
    """A ghat closure left over from an evacuation (no scenario running) is reset on the next tick; while releases are
    paused, the door-to-door answer names the hold instead of showing thousands of minutes."""
    from app.poc import m0
    from conftest import ticks
    w = engine.world
    ch = w.poc_chain
    ch.controls["ghat_closed"] = set(ch.ghat_cap)
    ticks(engine, 1)
    assert not ch.controls["ghat_closed"]
    ch.s["hold"] = {h: max(x, 500.0) for h, x in ch.s["hold"].items()}
    ch.controls["pause_holding"] = True
    w.poc_cache.pop("snap", None)
    ch.flow["release_ppm"] = 0.0                          # what the next step computes while paused
    a = m0.answers(w)
    leg = next(l for l in a["q2"]["legs"] if l["leg"].startswith("Wait in holding"))
    assert a["q2"]["stopped"] == "releases paused" and leg["minutes"] is None
    assert a["q2"]["total_min"] < 600
    ch.controls["pause_holding"] = False


def test_camera_alert_carries_its_live_feed(client, H, engine):
    """Opening a camera alert gives the feed of that camera first, then nearby cameras."""
    w = engine.world
    cid = next(c for c, v in w.d["cameras"].items() if not v.get("planned") and c in w.cam_xy)
    xy = w.cam_xy[cid]
    a = {"camera_id": cid, "x": xy.x, "y": xy.y}
    from app.api.operations import feed_cameras
    rows = feed_cameras(w, a)
    assert rows[0]["id"] == cid and rows[0]["own"] and rows[0]["frame"]
    assert all(r["distance_m"] <= 200 for r in rows[1:])
    al = next((x for x in client.get("/api/alerts", headers=H("operator")).json() if x.get("camera_id")), None)
    if al:
        d = client.get(f"/api/alerts/{al['id']}", headers=H("operator")).json()
        assert d["feed_cameras"] and d["feed_cameras"][0]["id"] == al["camera_id"]
