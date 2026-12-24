"""FRS v2.3 / kick-off deck changes."""
import io
import json
import sqlite3
import tempfile
import zipfile

from conftest import ticks, login


def test_p09_calibration_flow(client, H, engine):
    pl, ad = H("planner"), H("admin")
    lst = client.get("/api/calibration", headers=pl).json()
    assert lst["summary"]["calibrated"] >= lst["summary"]["total"] - 3
    pending = [c for c in lst["cameras"] if c["status"] != "Calibrated"]
    assert pending, "seed keeps cameras awaiting calibration"
    cid = pending[0]["camera_id"]
    det = client.get(f"/api/calibration/{cid}", headers=pl).json()
    assert det["calibration"]["versions"][0]["reason"].startswith("Minimum 6")
    gcps = client.post(f"/api/calibration/{cid}/autopick", json={"n": 8}, headers=pl).json()["gcps"]
    v = client.post(f"/api/calibration/{cid}/compute", json={"gcps": gcps}, headers=pl).json()
    assert v["accepted"] and v["max_err_at_30_m"] <= 0.5 and v["monitored_area_m2"] > 0
    assert client.post(f"/api/calibration/{cid}/approve", json={}, headers=pl).status_code == 403     # R8 approves
    r = client.post(f"/api/calibration/{cid}/approve", json={"version": v["version"]}, headers=ad).json()
    assert r["active_version"] == v["version"]
    assert [c for c in client.get("/api/calibration", headers=pl).json()["cameras"] if c["camera_id"] == cid][0]["status"] == "Calibrated"
    bad = [dict(g) for g in gcps[:5]]
    v2 = client.post(f"/api/calibration/{cid}/compute", json={"gcps": bad}, headers=pl).json()
    assert not v2["accepted"]
    exp = client.get("/api/calibration_export", headers=pl).json()
    assert exp["tripwires"] and exp["cameras"][0]["homography_img2ground_epsg32644_local"]


def test_p03_ptz_off_preset_and_low_confidence(client, H, engine):
    op = H("operator")
    w = engine.world
    cid = next(c for c, cam in w.d["cameras"].items() if cam.get("zone_id") == "Z-PG" and cam.get("calib_status") == "Calibrated")
    before = client.get("/api/state", headers=op).json()["zones"]["Z-PG"]["cov"]
    client.post(f"/api/calibration/{cid}/preset", json={"on_preset": False}, headers=op)
    ticks(engine, 2)
    after = client.get("/api/state", headers=op).json()["zones"]["Z-PG"]
    assert after["cov"] < before and "lc" in after
    client.post(f"/api/calibration/{cid}/preset", json={"on_preset": True}, headers=op)


def test_va_webhook_foot_point_and_tripwire(client, H, engine):
    op = H("operator")
    w = engine.world
    from app.engine import simulator
    cam = next(c for c in w.d["cameras"].values() if c.get("zone_id") == "Z-PG" and c.get("calib_status") == "Calibrated")
    ev = simulator.event_at(w, cam, "abandoned_object", 0.9)
    assert "bbox" in ev
    ev = {k: v for k, v in ev.items() if k in ("camera_id", "time", "event_type", "confidence", "bbox")}
    r = client.post("/api/ingest/va", json=ev, headers={"x-api-key": "sim-ingest-key"}).json()
    a = client.get(f"/api/alerts/{r['results'][0]['alert']}", headers=op).json()
    assert a["location_method"].startswith("foot point") and a["error_radius_m"] > 0
    g = next(g for g in w.d["gates"].values() if (g.get("tripwire") or {}).get("camera_id"))
    tw = {"camera_id": g["tripwire"]["camera_id"], "gate_id": g["id"], "time": "2027-08-31T06:00:00+05:30", "event_type": "line_crossing",
          "count_in": 120, "count_out": 30, "period_s": 30}
    assert client.post("/api/ingest/va", json=tw, headers={"x-api-key": "sim-ingest-key"}).json()["accepted"] == 1
    assert client.get("/api/state", headers=op).json()["gate_flow"][g["id"]]["in_total"] >= 120


def test_water_level_layer(client, H, engine):
    ad, pl = H("admin"), H("planner")
    base = client.get("/api/water", headers=pl).json()
    rk0 = next(g for g in base["ghats"] if g["zone_id"] == "Z-PG")
    assert rk0["submerged_tiers"] == 0
    r = client.post("/api/water/gauge", json={"level_m": 4.9}, headers=ad).json()
    assert "Z-PG" in r["zones_changed"]
    hi = client.get("/api/water", headers=pl).json()
    rk1 = next(g for g in hi["ghats"] if g["zone_id"] == "Z-PG")
    assert rk1["submerged_tiers"] > 0 and rk1["capacity"] < rk0["capacity"] and rk1["river_factor"] > rk0["river_factor"]
    cap = [c for c in client.post("/api/capacity/calc", json={}, headers=pl).json() if c["zone_id"] == "Z-PG"][0]
    assert cap["submerged_tiers"] > 0 and abs(cap["throughput_per_h"] - cap["cap_bathing"] * 60 / cap["dip_time_min"]) <= 10
    risk = client.get("/api/risk/Z-PG", headers=H("commissioner")).json()
    assert next(f for f in risk["factors"] if f["factor"] == "river")["score"] > 0
    risk_sector = client.get("/api/risk/Z-KO", headers=H("commissioner")).json()
    assert next(f for f in risk_sector["factors"] if f["factor"] == "river")["score"] == 0          # spatial, not city-wide
    client.post("/api/water/gauge", json={"level_m": 3.1}, headers=ad)
    engine.world.scn["river_boost"] = 0.0


def test_capacity_parts_and_bands(client, H):
    pl = H("planner")
    rows = client.post("/api/capacity/calc", json={"day": "shahi_snan"}, headers=pl).json()
    rk = [r for r in rows if r["zone_id"] == "Z-PG"][0]
    assert rk["bathing_front_m2"] > 0 and rk["sd_steps"] < rk["sd_flat"]
    assert rk["capacity"] == rk["cap_waiting"] + rk["cap_steps"] + rk["cap_bathing"] or abs(rk["capacity"] - (rk["cap_waiting"] + rk["cap_steps"] + rk["cap_bathing"])) <= 2
    assert {r["color"] for r in rows} <= {"Green", "Amber", "Orange", "Red"}


def test_rise_floor_and_prealert_rule(client, H):
    ad = H("admin")
    rules = {r["id"]: r for r in client.get("/api/rules", headers=ad).json()}
    assert rules["CR-02"]["min_value"] == "band:moderate" and "absolute floor" in rules["CR-02"]["summary"]
    assert rules["CR-04"]["metric"] == "minutes_to_critical" and "pre-alert" in rules["CR-04"]["summary"]


def test_forecast_validation_gate(client, H, engine):
    ad, op = H("admin"), H("operator")
    fc = client.get("/api/forecast/Z-PG", headers=op).json()
    assert fc["fallback"] and "validation gate" in fc["engine"]
    g = client.get("/api/forecast_admin/gate", headers=ad).json()
    assert g["passed"] is False
    assert client.post("/api/forecast_admin/gate", json={"action": "approve", "force": True}, headers=op).status_code == 403
    g = client.post("/api/forecast_admin/gate", json={"action": "approve", "force": True}, headers=ad).json()
    assert g["passed"]
    fc = client.get("/api/forecast/Z-PG", headers=op).json()
    assert not fc["fallback"] and "LightGBM" in fc["engine"]
    client.post("/api/forecast_admin/gate", json={"action": "reset"}, headers=ad)


def test_reported_medical_and_app_sos(client, H, engine):
    op, hd = H("operator"), H("health")
    a = client.post("/api/medical/report", json={"lon": 81.7672, "lat": 17.0072, "source": "Helpline", "description": "elderly man collapsed"}, headers=op).json()
    assert a["owner_dept"] == "Health" and a["nearest_cameras"] and a["zone_band"]
    r = client.post(f"/api/alerts/{a['id']}/prealert_hospital", headers=hd).json()
    assert r["hospital"].startswith("HOSP")
    res = client.post(f"/api/alerts/{a['id']}/assign_nearest_medical", headers=op).json()
    assert res["ambulances"]
    sos = client.post("/api/app/sos", json={"lon": 81.7676, "lat": 17.0070, "description": "SOS"}, headers={"x-app-key": "pushkaralu-app-key"})
    assert sos.status_code == 200 and sos.json()["alert_id"]
    assert client.post("/api/app/sos", json={"lon": 1, "lat": 1}).status_code == 401


def test_corridor_clipped(client, H, engine):
    op = H("operator")
    r = client.post("/api/sim/inject", json={"kind": "fall", "params": {"zones": ["Z-PG"]}}, headers=op).json()
    aid = r["message"].split("→ ")[-1]
    a = client.get(f"/api/alerts/{aid}", headers=op).json()
    assert a["water_edge"] and a["location_method"].startswith("foot point")
    client.post(f"/api/alerts/{aid}/assign_nearest_medical", headers=op)
    cor = client.post(f"/api/alerts/{aid}/corridor", headers=op).json()
    from shapely.geometry import shape
    from app.geo import from_gj
    w = engine.world
    import shapely
    poly = shapely.make_valid(from_gj(cor["geometry"]))
    water = shapely.make_valid(shapely.union_all([shapely.make_valid(g) for g in w.water]))   # GEOS 3.14 is stricter on touching rings
    bridges = __import__("shapely").union_all([w.edge_line[e].buffer(8) for e, d in w.edges.items() if d["kind"] == "bridge"] or [poly.buffer(-1e6)])
    assert poly.intersection(water).difference(bridges).area < 0.5     # never routed over the river except on a real bridge


def test_voice_avatar_three_languages(client, H):
    op = H("operator")
    outs = [client.post("/api/voice/command", json={"text": t}, headers=op).json() for t in
            ("పుష్కర్ ఘాట్ హీట్ మ్యాప్ చూపించు", "पुष्कर घाट का हीट मैप दिखाओ", "Show me the heat map of Pushkar Ghat")]
    assert [o["lang"] for o in outs] == ["te", "hi", "en"]
    for o in outs:
        assert o["intent"] == "heatmap" and o["zone_id"] == "Z-PG" and o["sim"]
        assert {a["type"] for a in o["actions"]} >= {"fly", "layer", "panel"}
    assert "హీట్ మ్యాప్" in outs[0]["reply"] and "हीट मैप" in outs[1]["reply"] and "heat map" in outs[2]["reply"]
    red = client.post("/api/voice/command", json={"text": "ప్రస్తుతం ఏ జోన్లు రెడ్ బ్యాండ్‌లో ఉన్నాయి?"}, headers=op).json()
    assert red["intent"] == "red_zones" and red["lang"] == "te"
    amb = client.post("/api/voice/command", json={"text": "Nearest ambulance to Gopadhala Ghat?"}, headers=op).json()
    assert amb["intent"] == "nearest" and amb["zone_id"] == "Z-GD"
    cmp_ = client.post("/api/voice/command", json={"text": "आज और कल की भीड़ की तुलना करो"}, headers=op).json()
    assert cmp_["intent"] == "compare" and cmp_["lang"] == "hi"
    ask = client.post("/api/voice/command", json={"text": "हीट मैप दिखाओ"}, headers=op).json()
    assert ask["clarify"]                                   # asks back instead of guessing
    who = client.post("/api/voice/command", json={"text": "Who is the man near Pushkar Ghat?"}, headers=op).json()
    assert who["intent"] == "identity" and not who["actions"]
    gate = client.post("/api/voice/command", json={"text": "Gate hold at Pushkar Ghat"}, headers=op).json()
    assert gate["draft"]["needs_confirmation"]
    assert client.post("/api/voice/command", json={"text": "heat map pushkarghat"}, headers=H("planner")).status_code == 403


def test_datasets_and_coverage_dori(client, H):
    pl = H("planner")
    d = client.get("/api/datasets", headers=pl).json()
    assert len(d["datasets"]) == 23 and d["route_counts"]["Synthetic"] + d["route_counts"].get("Department", 0) >= 10
    assert any(u["id"] == "UC-18" for u in d["use_cases"])
    cov = client.get("/api/coverage?aoi=AOI-1", headers=pl).json()
    od = cov["overall_dori_pct"]
    assert od["Detect"] >= od["Observe"] >= od["Recognise"] >= od["Identify"]
    assert all("counting_pct" in z and "search_pct" in z for z in cov["zones"])


def test_uc16_geopackage_and_cityjson(client, H):
    pl = H("planner")
    pkg = client.post("/api/reuse/build", json={"items": ["zones", "cameras", "layers", "gates"]}, headers=pl)
    zf = zipfile.ZipFile(io.BytesIO(pkg.content))
    names = zf.namelist()
    assert "layers.gpkg" in names and "buildings.city.json" in names
    with tempfile.NamedTemporaryFile(suffix=".gpkg") as f:
        f.write(zf.read("layers.gpkg"))
        f.flush()
        con = sqlite3.connect(f.name)
        assert con.execute("PRAGMA application_id").fetchone()[0] == 1196444487
        tables = {r[0] for r in con.execute("SELECT table_name FROM gpkg_contents")}
        assert {"zones", "cameras", "gates"} <= tables
        assert con.execute('SELECT count(*) FROM "zones"').fetchone()[0] >= 19
        blob = con.execute('SELECT geom FROM "zones" LIMIT 1').fetchone()[0]
        assert blob[:2] == b"GP"
    cj = json.loads(zf.read("buildings.city.json"))
    assert cj["type"] == "CityJSON" and cj["version"] == "2.0" and "32644" in cj["metadata"]["referenceSystem"]
    assert len(cj["CityObjects"]) > 100 and cj["vertices"]


def test_missing_walk_time_search(client, H, engine):
    hd = H("helpdesk")
    c = client.post("/api/missing", json={"name": "Ravi", "age": 9, "clothing": "red shirt", "last_seen_lon": 81.7672,
                                          "last_seen_lat": 17.0073, "last_seen_place": "Pushkar Ghat", "minutes_ago": 12}, headers=hd).json()
    c = client.post(f"/api/missing/{c['id']}/search", headers=hd).json()
    assert c["walk_area"] and c["walk_area_min"] > 0 and c["search_cameras_ranked"]
    walks = [x["walk_min"] for x in c["search_cameras_ranked"]]
    assert walks == sorted(walks)                            # ranked by adjacency (walking time)
    w0 = c["window_min"]
    c = client.post(f"/api/missing/{c['id']}/extend", headers=hd).json()
    assert c["window_min"] == w0 + 15


def test_open_map_data(client, H, engine):
    """Open data: catalogue, building import (Google CSV / Microsoft GeoJSONL), heights, tile endpoint fails fast offline."""
    import json
    from app.services import opendata
    pl = H("planner")
    cat = client.get("/api/opendata", headers=pl).json()
    assert {b["id"] for b in cat["basemaps"]} >= {"none", "osm", "s2"} and cat["terrain"]["encoding"] == "terrarium"
    assert all(b["tiles"][0].startswith("/api/tiles/") for b in cat["basemaps"] if b.get("tiles"))
    assert any("Google Photorealistic" in n for n in cat["not_open"])
    sq = lambda x: [[[x, 17.0076], [x + 0.0002, 17.0076], [x + 0.0002, 17.0078], [x, 17.0078], [x, 17.0076]]]
    gl = "\n".join(json.dumps({"type": "Feature", "properties": {"height": h}, "geometry": {"type": "Polygon", "coordinates": sq(81.767 + i * 0.001)}})
                   for i, h in enumerate([12.5, -1, 7]))
    r = client.post("/api/opendata/buildings/import", headers=pl, data={"aoi": "AOI-1"},
                    files={"file": ("india.geojsonl", gl.encode(), "application/octet-stream")})
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 3 and r.json()["with_height"] == 2
    fc = client.get("/api/opendata/buildings?aoi=AOI-1", headers=pl).json()
    assert {f["properties"]["height_src"] for f in fc["features"]} == {"source", "estimated"}
    csv = ('latitude,longitude,area_in_meters,confidence,geometry\n17.0077,81.7672,80,0.85,"POLYGON ((81.7671 17.0076, 81.7673 17.0076, 81.7673 17.0078, 81.7671 17.0078, 81.7671 17.0076))"\n'
           '20.0,81.77,80,0.5,"POLYGON ((81.7681 17.0076, 81.7683 17.0076, 81.7683 17.0078, 81.7681 17.0078, 81.7681 17.0076))"\n')
    r = client.post("/api/opendata/buildings/import", headers=pl, data={"aoi": "AOI-1"}, files={"file": ("open_buildings.csv", csv.encode(), "text/csv")})
    assert r.json()["count"] == 1 and "Google" in r.json()["source"]          # low-confidence footprint dropped
    osm = {"elements": [{"type": "way", "tags": {"building": "temple", "building:levels": "4"}, "geometry": [{"lon": lo, "lat": la} for lo, la in sq(81.770)[0]]}]}
    assert opendata._finish(list(opendata.parse_overpass(osm)), "OSM", "AOI-1", engine.world)["with_height"] == 1
    assert client.post("/api/opendata/buildings/import", headers=H("operator"), data={"aoi": "AOI-1"},
                       files={"file": ("x.csv", b"a", "text/csv")}).status_code == 403
    assert client.get("/api/tiles/not-a-source/1/1/1").status_code == 404     # not an open proxy


def test_real_base_geometry(client, H, engine):
    """Default twin sits on the real OSM / Overture base: real river and kunds, ghats on the real banks, real road graph."""
    import pytest
    import shapely
    from app import seed
    if not seed.use_real_geometry():
        pytest.skip("synthetic geometry selected")
    w = engine.world
    meta = client.get("/api/opendata", headers=H("operator")).json()
    assert "real open data" in meta["alignment_note"]
    names = {l["name"] for l in w.d["layers"].values() if l["layer"] == "water"}
    assert {"Godavari river at Rajamahendravaram (OSM)", "Godavari river at Kovvur (OSM)"} <= names
    water = shapely.union_all(w.water)
    for zid, z in w.d["zones"].items():
        if z["type"] == "ghat" and z.get("source") != "data folder":     # drafts from (sample) data files are checked by the zone in-charge
            assert w.zone_geom[zid].distance(water) < 3, zid             # every ghat is on a real water edge (stored river outline is simplified)
    zs = list(w.zone_geom.values())
    assert all(a.intersection(b).area < 5 for i, a in enumerate(zs) for b in zs[i + 1:])   # no overlaps (P-01)
    bl = [l for l in w.d["layers"].values() if l["layer"] == "buildings"]
    assert len(bl) > 3000 and any(l.get("source") == "Google Open Buildings" for l in bl)
    assert sum(1 for e in w.edges.values() if e.get("geometry_xy")) > 2000
    assert any(e["kind"] == "bridge" for e in w.edges.values())
    from app.geo import to_ll
    lon, lat = to_ll(*w.zone_geom["Z-PG"].centroid.coords[0])
    assert abs(lon - 81.767) < 0.003 and abs(lat - 17.007) < 0.003            # Pushkar Ghat ghat at the real Pushkar Ghat
    a = list(to_ll(*w.zone_geom["Z-PE"].representative_point().coords[0]))
    b = list(to_ll(*w.zone_geom["Z-KT"].representative_point().coords[0]))
    r = client.post("/api/route", json={"from": a, "to": b, "mode": "walk"}, headers=H("operator"))
    assert r.status_code == 200, r.text
    d = r.json()
    assert 600 < d["distance_m"] < 3000                                       # walk along the real streets / ghats
    from app.geo import from_gj
    bridges = shapely.union_all([w.edge_line[e].buffer(8) for e, x in w.edges.items() if x["kind"] == "bridge"])
    assert from_gj(d["geometry"]).intersection(water.buffer(-2)).difference(bridges).length < 3


def test_location_reference(client):
    """Offline place names (OSM / Overture) and free basemaps + label overlays for location reference."""
    from app import seed
    labels = client.get("/api/labels").json()                  # public: also used by the field phone view
    names = {l["name"] for l in labels}
    assert any(l["kind"] == "zone" for l in labels)
    if seed.use_real_geometry():
        assert {"Pushkar Ghat", "Pushkarala Revu", "Kotilingala Revu", "Saraswathi Ghat", "Gowthami Ghat"} <= names
        assert any(l["kind"] == "road" for l in labels) and all(-90 < l["lat"] < 90 for l in labels)
    cat = client.get("/api/opendata").json()
    ids = {b["id"] for b in cat["basemaps"]}
    assert {"carto-dark", "osm", "esri-imagery", "topo", "carto-voyager"} <= ids
    assert {o["id"] for o in cat["overlays"]} == {"labels-dark", "labels-light"}
    assert all(o["tiles"][0].startswith("/api/tiles/") and o["upstream"].startswith("https://") for o in cat["overlays"])
