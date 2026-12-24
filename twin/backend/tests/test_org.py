"""User hierarchy: admin → supervisors → planners / operators, allotted areas, data & map control."""


def test_hierarchy_and_user_control(client, H):
    ad = H("admin")
    t = client.get("/api/org/tree", headers=ad).json()
    root = t["roots"][0]
    assert root["level"] == "admin"
    sups = root["team"]
    assert len(sups) >= 2 and all(s["level"] == "supervisor" for s in sups)
    for s in sups:
        for m in s["team"]:
            assert m["level"] in ("planner", "operator") and m["reports_to"] == s["id"]
    assert t["counts"]["planner"] >= 2 and t["counts"]["operator"] >= 2
    # a supervisor creates a planner only inside their own area, never a supervisor
    zi = H("zonein")
    r = client.post("/api/org/users", json={"id": "plan_t1", "new": True, "name": "T1", "level": "planner", "area": {"zones": ["Z-GK"]}}, headers=zi)
    assert r.status_code == 400 and "Outside" in r.json()["detail"]
    assert client.post("/api/org/users", json={"id": "sup_x", "new": True, "name": "S", "level": "supervisor"}, headers=zi).status_code == 400
    r = client.post("/api/org/users", json={"id": "plan_t1", "new": True, "name": "T1", "level": "planner", "area": {"zones": ["Z-PG"]}}, headers=zi)
    assert r.status_code == 200 and r.json()["reports_to"] == "zonein"
    # a planner cannot manage users; a supervisor cannot touch another supervisor's team
    assert client.get("/api/org/users", headers=H("planner")).status_code == 403
    assert client.post("/api/org/users/op_kovvur/active", json={"active": False}, headers=zi).status_code == 403
    # switched off → cannot sign in
    assert client.post("/api/org/users/plan_t1/active", json={"active": False}, headers=zi).status_code == 200
    assert client.post("/api/auth/login", json={"username": "plan_t1", "password": "pushkaralu123"}).status_code == 403
    client.post("/api/org/users/plan_t1/active", json={"active": True}, headers=zi)
    assert client.post("/api/auth/login", json={"username": "plan_t1", "password": "pushkaralu123"}).status_code == 200


def test_area_allotment_limits_edits(client, H):
    ad = H("admin")
    r = client.put("/api/org/users/planner_kovvur/area", json={"zones": ["Z-PG"]}, headers=ad)
    assert r.status_code == 400                         # outside the Kovvur supervisor's area
    r = client.put("/api/org/users/planner_kovvur/area", json={"zones": ["Z-KV"]}, headers=ad)
    assert r.status_code == 200 and r.json()["area_feature"]
    pt = H("planner_kovvur")
    me = client.get("/api/org/me", headers=pt).json()
    assert me["area"]["zones"] == ["Z-KV"] and me["manager"]["id"] == "sup_kovvur"
    r = client.put("/api/zones/Z-PG", json={"description": "x"}, headers=pt)
    assert r.status_code == 403 and "outside" in r.json()["detail"]
    assert client.put("/api/zones/Z-KV", json={"description": "kovvur road"}, headers=pt).status_code == 200
    # alerts in my area only
    a = client.get("/api/alerts?mine=1", headers=pt).json()
    assert all(x.get("zone_id") in (None, "Z-KV") for x in a)


def test_data_and_map_control(client, H):
    ad = H("admin")
    acc = client.get("/api/org/access", headers=ad).json()
    assert {r["key"] for r in acc["rows"]} >= {"zones", "planning", "export"}
    assert client.put("/api/org/access", json={"levels": {"zones": {"planner": "view"}}}, headers=H("zonein")).status_code == 403
    assert client.put("/api/org/access", json={"levels": {"zones": {"planner": "view"}}}, headers=ad).status_code == 200
    r = client.put("/api/zones/Z-KO", json={"description": "x"}, headers=H("planner"))
    assert r.status_code == 403 and "Data & map control" in r.json()["detail"]
    assert client.get("/api/org/me", headers=H("planner")).json()["access"]["zones"] == "view"
    client.put("/api/org/access", json={"levels": {"zones": {"planner": "edit"}}}, headers=ad)
    assert client.put("/api/zones/Z-KO", json={"description": "Kotagummam"}, headers=H("planner")).status_code == 200
