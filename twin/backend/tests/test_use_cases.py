"""End-to-end checks of the FRS shared processes and use cases through the HTTP API.
Tests run in file order and share one simulated world (ticks are driven explicitly)."""
from conftest import ticks, login


def test_auth_and_rbac(client, H):
    assert client.get("/api/layers").status_code == 401
    r = client.post("/api/auth/login", json={"username": "admin", "password": "pushkaralu123"})
    assert r.json()["otp_required"] is True                     # 2FA for admin
    assert client.post("/api/auth/otp", json={"username": "admin", "otp": "bad"}).status_code == 401
    assert client.put("/api/rules/CR-02", json={}, headers=H("operator")).status_code == 403
    assert client.get("/api/auth/me", headers=H("operator")).json()["role"] == "R2"


def test_layers_and_live_density_p03(client, H, engine):
    L = client.get("/api/layers", headers=H("operator")).json()
    assert len(L["zones"]["features"]) >= 19 and len(L["cameras"]["features"]) > 50
    s = client.get("/api/state", headers=H("operator")).json()
    rk = s["zones"]["Z-PG"]
    assert rk["d"] > 0 and 0 < rk["cov"] <= 100 and rk["cls"] in ("Normal", "Moderate", "High", "Critical")
    assert len(s["heat"]) > 1000
    # camera offline → reduced coverage
    client.post("/api/sim/inject", json={"kind": "camera_offline", "params": {"camera_id": "CAM-PG-01"}}, headers=H("operator"))
    ticks(engine, 3)
    s2 = client.get("/api/state", headers=H("operator")).json()
    assert s2["zones"]["Z-PG"]["cov"] < rk["cov"] and "CAM-PG-01" in s2["offline_cams"]
    client.post("/api/sim/inject", json={"kind": "camera_offline", "params": {"camera_id": "CAM-PG-01", "offline": False}}, headers=H("operator"))


def test_va_webhook_ingest_and_dedup_uc12(client, H):
    msg = {"camera_id": "CAM-PG-01", "time": "2027-08-31T05:10:00+05:30", "event_type": "crowd", "count": 300, "density": 2.2}
    r = client.post("/api/ingest/va", json=msg, headers={"x-api-key": "sim-ingest-key"})
    assert r.json()["accepted"] == 1
    ev = {"camera_id": "CAM-MK-01", "time": "2027-08-31T05:10:00+05:30", "event_type": "abandoned_object", "confidence": 0.9}
    r = client.post("/api/ingest/va", json=[ev, ev], headers={"x-api-key": "sim-ingest-key"})
    a1, a2 = r.json()["results"][0]["alert"], r.json()["results"][1]["alert"]
    assert a1 == a2                                              # merged duplicate within 60 s
    assert client.get(f"/api/alerts/{a1}", headers=H("operator")).json()["count"] == 2
    assert client.post("/api/ingest/va", json=msg).status_code == 401


def test_uc06_overcrowding_seven_steps(client, H, engine):
    op, zi = H("operator"), H("zonein")
    # 1 Detect
    client.post("/api/sim/inject", json={"kind": "surge", "params": {"zone_id": "Z-PG", "intensity": 2.6}}, headers=op)
    alert = None
    for _ in range(80):
        ticks(engine, 1)
        al = [a for a in client.get("/api/alerts?zone_id=Z-PG", headers=op).json() if a["type"] == "crowd"]
        if al:
            alert = al[0]
            break
    assert alert, "crowd alert not raised"
    aid = alert["id"]
    # 2 Map / 3 Predict
    d = client.get(f"/api/alerts/{aid}", headers=op).json()
    assert d["zone_live"]["forecast"] and d["owner_dept"] == "Police"
    # 4 Simulate options
    sim = client.post(f"/api/alerts/{aid}/simulate", headers=op).json()
    res = {r["id"]: r for r in sim["results"]}
    assert res["C"]["peak_density"] <= res["0"]["peak_density"]
    # 5 Reroute: operator proposes C → needs R3
    r = client.post(f"/api/alerts/{aid}/approve", json={"option": "C"}, headers=op).json()
    assert r["status"] == "awaiting_r3"
    did = r["diversion"]["id"]
    assert client.post(f"/api/diversions/{did}/approve", headers=op).status_code == 403
    r = client.post(f"/api/diversions/{did}/approve", headers=zi).json()
    assert r["status"] == "executed" and r["messages"]
    s = client.get("/api/state", headers=op).json()
    assert s["gates"]["G-02"] == "Regulated" and "Z-PG" in s["avoid_zones"]
    L = client.get("/api/messages?ref=" + did, headers=op).json()
    assert any(m["channel"] == "VMS" for m in L) and any(m["channel"] == "PA" for m in L)
    # 6 Regulate + holding, Respond (assign nearest)
    client.post("/api/holding/H-1", json={"open": True}, headers=op)
    out = client.post(f"/api/alerts/{aid}/assign_all", headers=op).json()
    assert all(t.get("team_id") for t in out)
    # 7 Restore: auto-field teams accept/arrive/done; zone back to normal; auto-close after hold
    st = None
    for _ in range(500):
        ticks(engine, 1)
        st = client.get(f"/api/alerts/{aid}", headers=op).json()["status"]
        if st == "Closed":
            break
    assert st == "Closed", f"alert not closed, status {st}"
    hist = [h["action"] for h in client.get(f"/api/alerts/{aid}", headers=op).json()["history"]]
    for step in ("Detected", "Acknowledged", "Simulated", "Approved", "Team assigned", "Responding", "Resolved", "Closed"):
        assert step in hist, step
    dv = [d for d in client.get("/api/diversions", headers=op).json() if d["id"] == did][0]
    assert dv["status"] == "Verified"
    assert client.post(f"/api/diversions/{did}/end", headers=zi).json()["status"] == "Ended"


def test_uc08_medical(client, H, engine):
    op = H("operator")
    r = client.post("/api/sim/inject", json={"kind": "fall", "params": {"zones": ["Z-VG"]}}, headers=op).json()
    aid = r["message"].split("→ ")[-1]
    a = client.get(f"/api/alerts/{aid}", headers=op).json()
    assert a["water_edge"] and a["severity"] == "Critical"       # one severity higher at water edge
    client.post(f"/api/alerts/{aid}/confirm", json={"confirm": True}, headers=op)
    res = client.post(f"/api/alerts/{aid}/assign_nearest_medical", headers=op).json()
    assert res["medical_teams"] and res["ambulances"] and len(res["tasks"]) == 2
    cor = client.post(f"/api/alerts/{aid}/corridor", headers=op).json()
    assert cor["status"] == "Active" and cor["edges"]
    for _ in range(120):
        ticks(engine, 1)
        if client.get(f"/api/alerts/{aid}", headers=op).json()["status"] in ("Resolved", "Closed"):
            break
    assert client.get(f"/api/alerts/{aid}", headers=op).json()["status"] in ("Resolved", "Closed")


def test_field_view_p05(client, H, engine):
    op = H("operator")
    r = client.post("/api/field/login", json={"team_id": "POL-2"}).json()
    assert client.post("/api/field/verify", json={"team_id": "POL-2", "otp": r["sim_otp"], "consent": False}).status_code == 400
    r = client.post("/api/field/login", json={"team_id": "POL-2"}).json()
    tok = client.post("/api/field/verify", json={"team_id": "POL-2", "otp": r["sim_otp"], "consent": True}).json()["token"]
    fh = {"Authorization": f"Bearer {tok}"}
    t = client.post("/api/tasks", json={"title": "Check barricade", "zone_id": "Z-PE", "team_id": "POL-2", "severity": "High"}, headers=op).json()
    mine = client.get("/api/tasks?status=open", headers=fh).json()
    assert any(x["id"] == t["id"] for x in mine)
    assert client.post(f"/api/tasks/{t['id']}/accept", json={}, headers=fh).json()["status"] == "Accepted"
    assert client.post(f"/api/tasks/{t['id']}/arrive", json={"lon": 81.767, "lat": 17.007}, headers=fh).json()["status"] == "Arrived"
    assert client.post(f"/api/tasks/{t['id']}/done", json={}, headers=fh).status_code == 400   # photo required
    assert client.post(f"/api/tasks/{t['id']}/done", json={"photo": "/api/sim/photo.svg"}, headers=fh).json()["status"] == "Done"
    rep = client.post("/api/alerts", json={"type": "field_report", "lon": 81.7676, "lat": 17.0073, "title": "Railing broken"}, headers=fh)
    assert rep.status_code == 200


def test_uc07_missing_person(client, H, engine):
    hd, op = H("helpdesk"), H("operator")
    c = client.post("/api/missing", json={"name": "Asha", "age": 7, "clothing": "yellow frock", "last_seen_lon": 81.7672,
                                          "last_seen_lat": 17.0073, "last_seen_place": "Pushkar Ghat steps", "minutes_ago": 25}, headers=hd).json()
    cid = c["id"]
    ticks(engine, 4)
    c = client.post(f"/api/missing/{cid}/search", headers=hd).json()
    if not c["matches"]:
        c = client.post(f"/api/missing/{cid}/extend", headers=hd).json()
    assert c["matches"]
    best = c["matches"][0]
    c = client.post(f"/api/missing/{cid}/review", json={"match_id": best["id"], "decision": "confirm"}, headers=op).json()
    assert c["sightings"] and c["search_area"]
    t = client.post(f"/api/missing/{cid}/alert_team", json={}, headers=op).json()
    assert t["team_id"].startswith("QRT")
    assert client.get(f"/api/missing/{cid}", headers=H("commissioner")).json()["name"].endswith("***")   # masked for R1
    c = client.post(f"/api/missing/{cid}/status", json={"status": "Reunited", "desk": "HD-1"}, headers=hd).json()
    assert c["status"] == "Closed" and c["photo"] is None


def test_uc09_kovvur_and_queue(client, H, engine):
    op, zi = H("operator"), H("zonein")
    d = client.get("/api/kovvur", headers=op).json()
    assert len(d["segments"]) == 8 and d["avg_wait_min"] >= 0
    client.post("/api/sim/inject", json={"kind": "queue_overflow", "params": {"mult": 4}}, headers=op)   # arrivals well above darshan at any hour
    for _ in range(160):
        ticks(engine, 1)
        if client.get("/api/kovvur", headers=op).json()["overflow_alerts"]:
            break
    assert client.get("/api/kovvur", headers=op).json()["overflow_alerts"]
    client.post("/api/sim/inject", json={"kind": "queue_normal"}, headers=op)
    assert client.post("/api/corridors/TC-1", json={"status": "Blocked"}, headers=zi).json()["status"] == "Blocked"
    client.post("/api/corridors/TC-1", json={"status": "Clear"}, headers=zi)


def test_uc10_calendar(client, H, engine):
    zi = H("zonein")
    cal = client.get("/api/calendar", headers=zi).json()
    e1 = [e for e in cal["events"] if e["id"] == "CAL-1"][0]
    assert e1["status"] == "Restrictions active"        # triggered automatically at T−3 h
    t = client.post("/api/calendar/CAL-3/test", headers=zi).json()
    assert t["test"] is True
    for _ in range(12):                                  # processions leave 90 min before the Snanam (06:30 on the sample day)
        ticks(engine, 20)
        cal = client.get("/api/calendar", headers=zi).json()
        if cal["processions"]:
            break
    assert cal["processions"] and all("eta_min" in p for p in cal["processions"]), engine.world.iso()
    assert client.post("/api/calendar/CAL-1/confirm", headers=zi).json()["confirmations"]
    assert client.post("/api/calendar/CAL-1/release", headers=zi).json()["status"] == "Released"


def test_uc11_risk(client, H):
    R1 = H("commissioner")
    r = client.get("/api/risk", headers=R1).json()
    assert len(r["zones"]) >= 19 and all(0 <= z["score"] <= 100 for z in r["zones"])
    z = client.get("/api/risk/Z-PG", headers=R1).json()
    assert z["factors"] and z["suggested_action"]
    assert client.post("/api/risk/Z-PG/assign", headers=R1).json()["dept"]


def test_uc12_filters(client, H):
    op = H("operator")
    al = client.get("/api/alerts?status=all&type=abandoned_object", headers=op).json()
    assert al and all(a["type"] == "abandoned_object" for a in al)
    tr = client.get("/api/alerts?status=all", headers=H("traffic")).json()
    assert all(a["owner_dept"] == "Traffic" for a in tr)


def test_uc13_traffic(client, H, engine):
    op = H("operator")
    client.post("/api/sim/inject", json={"kind": "traffic_jam"}, headers=op)
    ticks(engine, 8)
    s = client.get("/api/traffic/suggest?origin=VMS-02&dest=Z-PE", headers=op).json()
    assert s["congested_segments"] and s["best_lot"] and s["diversion_route"]
    r = client.post("/api/traffic/send", json={"origin": "VMS-02", "dest": "Z-PE"}, headers=op).json()
    assert r["messages"] and r["task"]
    client.post("/api/sim/inject", json={"kind": "clear_traffic"}, headers=op)


def test_p02_rules_p06_feeds_p07_forecast(client, H, engine):
    ad = H("admin")
    rules = client.get("/api/rules", headers=ad).json()
    cr2 = [r for r in rules if r["id"] == "CR-02"][0]
    cr2["rise_pct"] = 40
    r = client.put("/api/rules/CR-02", json=cr2, headers=ad).json()
    assert r["version"] == 2 and "40%" in r["summary"]
    assert client.post("/api/rules/CR-02/rollback", headers=ad).json()["rise_pct"] == 50
    client.post("/api/feeds/VA-CROWD/outage", json={"on": True}, headers=ad)
    ticks(engine, 4)
    f = client.get("/api/feeds", headers=ad).json()
    assert [x for x in f["feeds"] if x["id"] == "VA-CROWD"][0]["status"] == "Stale"
    assert client.get("/api/state", headers=ad).json()["zones"]["Z-PG"]["st"] is True
    client.post("/api/feeds/VA-CROWD/outage", json={"on": False}, headers=ad)
    ticks(engine, 2)
    acc = client.get("/api/forecast_admin/accuracy", headers=ad).json()
    assert acc["by_engine"]["model"]["30"]["n"] > 0 and acc["by_engine"]["trend"]["30"]["mae"] is not None
    fc = client.get("/api/forecast/Z-PG", headers=ad).json()
    assert set(fc["horizons"]) == {"30", "60", "90", "120"} and fc["simulated"]


def test_p01_zones(client, H):
    pl, zi = H("planner"), H("zonein")
    poly = {"type": "Polygon", "coordinates": [[[81.7741, 17.0132], [81.7749, 17.0132], [81.7749, 17.0138], [81.7741, 17.0138], [81.7741, 17.0132]]]}
    bad = client.post("/api/zones", json={"name": "X", "type": "sector", "geometry": poly}, headers=pl)
    assert bad.status_code == 400                                     # owner required
    z = client.post("/api/zones", json={"name": "Test camp zone", "type": "sector", "owner_dept": "Municipal", "geometry": poly}, headers=pl).json()
    assert z["status"] == "Draft" and z["net_area_m2"] > 0
    rk = [f for f in client.get("/api/layers", headers=pl).json()["zones"]["features"] if f["properties"]["id"] == "Z-PG"][0]["geometry"]
    ov = client.post("/api/zones", json={"name": "Overlap", "type": "sector", "owner_dept": "Police", "geometry": rk}, headers=pl)
    assert ov.status_code == 400 and "overlap" in ov.text.lower()
    assert z["id"] in client.post("/api/zones/confirm", json={"ids": [z["id"]]}, headers=zi).json()["confirmed"]



def test_p01_review_workflow(client, H):
    """Reference P-01 flow: validate -> draft -> submit -> obstruction/gate -> area -> confirm with remarks."""
    pl, zi = H("planner"), H("zonein")
    poly = {"type": "Polygon", "coordinates": [[[81.7761, 17.0152], [81.7767, 17.0152], [81.7767, 17.0157], [81.7761, 17.0157], [81.7761, 17.0152]]]}
    v = client.post("/api/zones/validate", json={"geometry": poly, "options": {"snap_roads": True}}, headers=pl).json()
    assert v["valid"] and v["area"]["gross"] > 0.85 * 3500                     # snapping keeps the outline
    z = client.post("/api/zones", json={"name": "Review flow zone", "type": "plaza", "owner_dept": "Police", "description": "t", "geometry": poly}, headers=pl).json()
    assert z["status"] == "Draft"
    assert client.post(f"/api/zones/{z['id']}/submit", headers=zi).status_code == 403
    assert client.post(f"/api/zones/{z['id']}/submit", headers=pl).json()["status"] == "Review"
    ob = {"type": "Polygon", "coordinates": [[[81.7763, 17.0154], [81.7764, 17.0154], [81.7764, 17.0155], [81.7763, 17.0155], [81.7763, 17.0154]]]}
    o = client.post("/api/obstructions", json={"geometry": ob, "type": "stall"}, headers=pl)
    assert o.status_code == 200 and o.json()["id"].startswith("OB-P")
    g = client.post("/api/gates", json={"lon": 81.7761, "lat": 17.01545, "clear_width_m": 5, "zone_id": z["id"]}, headers=pl).json()
    assert g["zone_id"] == z["id"] and g["max_flow_pps"] == 6.5
    far = client.post("/api/gates", json={"lon": 81.7851, "lat": 17.0292, "zone_id": z["id"]}, headers=pl)
    assert far.status_code == 400
    a = client.get(f"/api/zones/{z['id']}/area", headers=pl).json()
    assert a["topology_valid"] and a["area"]["obstructions"] > 0 and a["area"]["net_total"] < a["area"]["gross"]
    c = client.post("/api/zones/confirm", json={"ids": [z["id"]], "remarks": "verified", "effective_from": "2027-07-01", "effective_to": "2027-09-30"}, headers=zi).json()
    assert z["id"] in c["confirmed"]

def test_uc01_to_uc05_planning(client, H):
    pl, zi = H("planner"), H("zonein")
    s = client.post("/api/suitability/run", json={"facility": "medical_camp", "n_sites": 5}, headers=pl).json()
    assert len(s["sites"]) == 5 and s["seconds"] < 60 and s["sites"][0]["breakdown"]
    assert client.post("/api/suitability/publish", json={"run_id": s["run_id"], "ranks": [1, 2]}, headers=pl).json()["published"]
    # recommendation first (AHP, consistent), then the planner's own components, weights and class values
    rec = client.get("/api/suitability/recommend?facility=toilet_block", headers=pl).json()
    assert rec["consistency_ratio"] < 0.1 and abs(sum(rec["weights"].values()) - 100) <= 1 and rec["context"]
    assert s["mode"] == "recommended" and set(s["weights_pct"]) == set(client.get("/api/suitability/recommend?facility=medical_camp", headers=pl).json()["weights"])
    mine = client.post("/api/suitability/run", json={"facility": "toilet_block", "components": ["flood", "cctv"], "weights": {"flood": 70, "cctv": 30},
                                                     "classes": {"flood": [[150, 0], [None, 100]]}, "n_sites": 3}, headers=pl).json()
    assert mine["mode"] == "custom" and set(mine["weights_pct"]) == {"flood", "cctv"} and mine["classes"]["flood"] == [[150.0, 0.0], [None, 100.0]]
    assert all(x["raw"]["flood"] > 150 for x in mine["sites"]) and all(set(x["breakdown"]) == {"flood", "cctv"} for x in mine["sites"])
    assert client.post("/api/suitability/run", json={"facility": "toilet_block", "components": []
                                                     , "weights": {"flood": 0}}, headers=pl).status_code == 400
    cap = client.post("/api/capacity/calc", json={"day": "shahi_snan"}, headers=pl).json()
    rk = [c for c in cap if c["zone_id"] == "Z-PG"][0]
    assert abs(rk["capacity"] - (rk["cap_waiting"] + rk["cap_steps"] + rk["cap_bathing"])) <= 2   # waiting + steps + bathing front
    assert client.post("/api/capacity/compare", json={}, headers=pl).json()[0]["shahi_snan"]
    assert client.post("/api/capacity/confirm", json={"rows": cap[:3]}, headers=zi).json()["draft_rule"] == "CR-01"
    cov = client.get("/api/coverage?aoi=AOI-1", headers=pl).json()
    before = cov["overall_pct"]
    sug = client.get("/api/coverage/suggest", headers=pl).json()
    add = client.post("/api/coverage/camera", json={"lon": sug[0]["lon"], "lat": sug[0]["lat"], "azimuth": sug[0]["azimuth"], "fov": 90, "range": 60}, headers=pl).json()
    assert add["analysis"]["overall_pct"] >= before
    assert client.get("/api/coverage/drone", headers=pl).json()["route"]
    pa = client.get("/api/pa?noise=75", headers=pl).json()
    assert pa["areas"]["features"] and "good" in pa["pct"]
    assert client.get("/api/pa/suggest", headers=pl).json()["suggestions"]
    a = client.post("/api/crowdsim/run", json={"scenario_id": "SCN-BASE"}, headers=pl).json()
    b = client.post("/api/crowdsim/run", json={"scenario_id": "SCN-PLAN"}, headers=pl).json()
    cmp = client.post("/api/crowdsim/compare", json={"a": a["id"], "b": b["id"]}, headers=pl).json()
    peak = cmp["rows"][0]
    assert peak["B"] < peak["A"]
    assert client.post("/api/crowdsim/drill", json={"run_id": a["id"]}, headers=pl).json()["ok"]
    client.post("/api/crowdsim/drill/stop", headers=pl)
    pkg = client.get("/api/crowdsim/scenarios/SCN-BASE/package", headers=pl)
    assert pkg.status_code == 200 and pkg.content[:2] == b"PK"


def test_routing_p08(client, H):
    op = H("operator")
    r = client.post("/api/route", json={"from": [81.7651, 17.0092], "to": [81.7676, 17.0073]}, headers=op).json()
    assert r["distance_m"] > 0 and r["eta_min"] > 0
    n = client.post("/api/route/nearest", json={"at": [81.7672, 17.0073], "kind": "Medical"}, headers=op).json()
    assert n and n[0]["eta_min"] <= n[-1]["eta_min"]
    iso = client.post("/api/route/isochrone", json={"at": [81.7672, 17.0073], "minutes": [3, 5]}, headers=op).json()
    assert iso[1]["area_m2"] > iso[0]["area_m2"]


def test_assistant(client, H, engine):
    op = H("operator")
    r = client.post("/api/assistant/ask", json={"question": "How crowded is Pushkar Ghat Gate 2 now?"}, headers=op).json()
    assert r["confidence"] >= 0.6 and r["proofs"] and r["highlights"]["cameras"], r
    r = client.post("/api/assistant/ask", json={"question": "Who is the man in the red shirt?"}, headers=op).json()
    assert "can't identify" in r["answer"]
    r = client.post("/api/assistant/ask", json={"question": "What is the SOP for a medical emergency at the ghat?"}, headers=op).json()
    assert "corridor" in r["answer"].lower()
    r = client.post("/api/assistant/ask", json={"question": "Summarise the last 30 minutes"}, headers=op).json()
    assert "alert" in r["answer"]
    assert client.get("/api/assistant/log", headers=op).json()


def test_assistant_custom_camera_queries(client, H, engine):
    """Groups standing together, people by clothing (description only) and the 2-hour forecast."""
    from app.services import assistant, scene_watch
    op = H("operator")
    w = engine.world
    for _ in range(4):                       # a few rounds of scene descriptions 30 s apart
        w.t += __import__("datetime").timedelta(seconds=30)
        assistant.describe_scenes(w)
    assert any(s.get("persons") for s in w.scene_index)
    # find a clothing combination that is really in view and ask for it
    p = next(p for s in reversed(w.scene_index) for p in (s.get("persons") or []) if p["lower"])
    q = f"identify person with {p['upper_colour']} {p['upper']} {p['lower_colour']} {p['lower']}"
    r = client.post("/api/assistant/ask", json={"question": q}, headers=op).json()
    assert "not identification" in r["answer"] and r["proofs"], r
    assert any(t["tool"] == "search_people" for t in r["tools"])
    # groups: jump to a time with a simulated group on some priority camera
    r = client.post("/api/assistant/ask", json={"question": "find if anywhere there are 4-5 persons together for more than 15 minutes"}, headers=op).json()
    assert r["tools"][0]["tool"] == "group_dwell" and r["tools"][0]["args"] == {"n_min": 4, "n_max": 5, "minutes": 15}
    assert r["confidence"] >= 0.6 and ("standing together" in r["answer"] or "No group" in r["answer"])
    g = scene_watch.groups(w, 3, 8, 0)
    assert all(x["people"] >= 3 and x["location"] for x in g)
    r = client.post("/api/assistant/ask", json={"question": "give me the forecast of next 2 hours"}, headers=op).json()
    assert r["answer"].startswith("Next 2 hours") and r["tools"][0]["tool"] == "outlook", r
    r = client.post("/api/assistant/ask", json={"question": "Who is the man in the black shirt?"}, headers=op).json()
    assert "can't identify" in r["answer"]


def test_post_mela(client, H, engine):
    R1, pl, ad = H("commissioner"), H("planner"), H("admin")
    rg = client.get("/api/replay/range", headers=R1).json()
    fr = client.get(f"/api/replay/frames?t0={rg['t0']}&t1={rg['t1']}&step=300", headers=R1).json()
    assert fr["frames"] and fr["incidents"]
    assert client.get("/api/replay/departments", headers=R1).json()
    pdf = client.get(f"/api/replay/report.pdf?t0={rg['t0']}&t1={rg['t1']}", headers=R1)
    assert pdf.content[:4] == b"%PDF"
    dec = client.get("/api/decom", headers=pl).json()
    assert dec["assets"]
    aid = dec["assets"][0]["id"]
    assert client.post(f"/api/decom/{aid}/decision", json={"decision": "Remove"}, headers=pl).json()["restoration"] == "Pending"
    assert client.post(f"/api/decom/{aid}/restoration", json={"status": "Restored", "photo": "/api/sim/photo.svg"}, headers=pl).json()["status"] == "Removed"
    aid2 = dec["assets"][1]["id"]
    assert client.post(f"/api/decom/{aid2}/retain", headers=pl).json()["layer"] == "permanent"
    env = client.get("/api/env?theme=water_quality", headers=pl).json()
    assert env["zones"] and env["zones"][0]["series"]
    assert client.get("/api/env/export?theme=waste&fmt=pdf", headers=pl).content[:4] == b"%PDF"
    pkg = client.post("/api/reuse/build", json={}, headers=pl)
    assert pkg.content[:2] == b"PK"
    sc = client.post("/api/crowdsim/scenarios/SCN-PLAN/copy", json={"event": "Pushkaralu 2039"}, headers=pl).json()
    assert sc["event"] == "Pushkaralu 2039"
    # re-import into a clean environment
    r = client.post("/api/reuse/import", files={"file": ("pkg.zip", pkg.content, "application/zip")}, headers=ad).json()
    assert "imported" in r, r
    assert r["imported"]["zones"] >= 19, r
    s = client.get("/api/state", headers=login(client, "operator")).json()
    assert s["zones"]


def test_va_analytics_weapons_traffic_and_any_question(client, H, engine):
    """VA catalogue: weapon alarms but trishul does not, traffic jam + vehicle counts on road cameras, vendor webhook format,
    and the assistant answers any question from the feeds."""
    op = H("operator")
    w = engine.world
    lon, lat = w.camera_ll("CAM-PG-01")
    r = client.post("/api/sim/inject", json={"kind": "weapon", "params": {"camera_id": "CAM-PG-01", "label": "pistol"}}, headers=op).json()
    r = client.post("/api/ingest/va", headers={"x-api-key": "sim-ingest-key"}, json=[
        {"eventType": "Weapon Detection", "cameraId": "V-17", "camUri": "rtsp://10.0.0.5/s", "objectLabel": "Trishul", "lat": lat, "lng": lon, "eventScore": 0.9},
        {"eventType": "Loitering", "cameraId": "V-17", "objectLabel": "person", "lat": lat, "lng": lon, "eventScore": 0.8}]).json()
    assert r["accepted"] == 2
    assert r["results"][0]["alert"] is None and "religious item" in r["results"][0]["note"]
    assert r["results"][1]["alert"]
    client.post("/api/sim/inject", json={"kind": "traffic_jam", "params": {}}, headers=op)
    for _ in range(6):
        engine.tick()
    d = client.get("/api/va/analytics", headers=op).json()
    ids = {c["id"] for c in d["catalogue"]}
    assert {"crowd", "loitering", "women_safety", "traffic_jam", "vehicle_count", "weapon"} <= ids
    assert d["vehicles"] and all("by_class" in v for v in d["vehicles"])
    assert any(e["type"] == "traffic_jam" for e in d["events"])
    assert not any("rtsp" in str(e) for e in d["events"])
    assert any(a["type"] == "weapon" for a in w.d["alerts"].values())
    a = client.post("/api/assistant/ask", json={"question": "kahin hathiyar dikha?"}, headers=op).json()
    assert "pistol" in a["answer"] and "NOT treated as weapons" in a["answer"]
    a = client.post("/api/assistant/ask", json={"question": "Is trishul a weapon?"}, headers=op).json()
    assert "not weapons" in a["answer"]
    a = client.post("/api/assistant/ask", json={"question": "Is there a traffic jam?"}, headers=op).json()
    assert "per min" in a["answer"] and a["confidence"] >= 0.8
    a = client.post("/api/assistant/ask", json={"question": "how is the mela going and what is the weather"}, headers=op).json()
    assert a["confidence"] >= 0.6 and "weather" in a["answer"]
