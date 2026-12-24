"""Open map data services: catalogue, tile cache guard, place names, building import."""
import json


def _site(client):
    return next(s for s in client.get("/api/sites").json() if "Rajamahendravaram" in s["name"])["id"]


def test_catalogue_tiles_labels_buildings(client):
    cat = client.get("/api/opendata").json()
    ids = {b["id"] for b in cat["basemaps"]}
    assert {"osm", "esri-imagery", "carto", "carto-dark", "topo", "none"} <= ids
    assert cat["terrain"]["tiles"][0].startswith("/api/tiles/terrain/")
    assert client.get("/api/tiles/not-a-source/1/0/0").status_code == 404      # not an open proxy
    assert client.get("/api/tiles/osm/30/0/0").status_code == 404              # beyond max zoom
    sid = _site(client)
    labels = client.get(f"/api/labels?site_id={sid}").json()
    assert any(lb["kind"] == "water" for lb in labels) and all({"name", "lon", "lat", "rank"} <= set(lb) for lb in labels)
    b = client.get(f"/api/opendata/buildings?site_id={sid}").json()
    assert b["features"] == []
    g = next(lb for lb in labels if lb["kind"] == "landmark")
    lon, lat = g["lon"], g["lat"]
    sq = [[lon, lat], [lon + 0.0002, lat], [lon + 0.0002, lat + 0.0002], [lon, lat + 0.0002], [lon, lat]]
    fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"building:levels": 3, "name": "Test"}, "geometry": {"type": "Polygon", "coordinates": [sq]}},
                                                    {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [0.001, 0], [0.001, 0.001], [0, 0]]]}}]}
    r = client.post("/api/opendata/buildings/import", data={"site_id": str(sid)}, files={"file": ("b.geojson", json.dumps(fc), "application/json")})
    assert r.status_code == 200 and r.json()["count"] == 1 and r.json()["with_height"] == 1
    f = client.get(f"/api/opendata/buildings?site_id={sid}").json()["features"][0]
    assert f["properties"]["height_m"] == 9.6 and f["properties"]["height_src"] == "levels"
    assert client.get("/api/opendata").json()["loaded"]["buildings"][str(sid)]["count"] == 1
    client.delete(f"/api/opendata/buildings?site_id={sid}")
    assert client.get(f"/api/opendata/buildings?site_id={sid}").json()["features"] == []
