"""3D tile services: local tileset folder, path safety, centre from the root, API listing and serving."""
import json
import os


def test_local_tileset_and_api(client, H, tmp_path):
    from app.services import tiles3d
    d = tmp_path / "models_3d" / "ghat_mesh"
    d.mkdir(parents=True)
    # root box around an earth-centred point near Pushkar Ghat (ECEF), one child tile
    root = {"asset": {"version": "1.1"}, "geometricError": 100,
            "root": {"boundingVolume": {"box": [933434.0, 6008178.0, 1853600.0, 50, 0, 0, 0, 50, 0, 0, 0, 20]},
                     "geometricError": 10, "refine": "ADD", "content": {"uri": "0/0.glb"}}}
    (d / "tileset.json").write_text(json.dumps(root))
    (d / "0").mkdir()
    (d / "0" / "0.glb").write_bytes(b"glTF" + b"\0" * 16)
    t = tiles3d.register_local(str(d / "tileset.json"), "models_3d/ghat_mesh/tileset.json")
    assert t["kind"] == "3dtiles" and t["version"] == "1.1" and t["georeferenced"]
    assert 80 < t["lon"] < 82 and 16 < t["lat"] < 18
    data, ct = tiles3d.fetch(t["id"], "0/0.glb")
    assert data.startswith(b"glTF") and ct == "model/gltf-binary"
    for bad in ("../tileset.json", "0/../../x", "/etc/passwd"):
        try:
            tiles3d.fetch(t["id"], bad)
            assert bad == "/etc/passwd" and False
        except (PermissionError, KeyError):
            pass
    h = H("planner")
    ls = client.get("/api/tiles3d", headers=h).json()
    assert any(x["id"] == t["id"] and x["root"].endswith("/tileset.json") and "_dir" not in x for x in ls)
    assert any(x["id"] == "agi-hq" for x in ls)                      # the sample is listed (off until switched on)
    r = client.get(f"/api/tiles3d/{t['id']}/0/0.glb", headers=h)
    assert r.status_code == 200 and r.content.startswith(b"glTF")
    assert client.get(f"/api/tiles3d/{t['id']}/0/0.glb").status_code == 401
    assert client.get(f"/api/tiles3d/{t['id']}/nope.b3dm", headers=h).status_code == 404
    assert client.post("/api/tiles3d", headers=H("operator"), json={"name": "x", "url": "https://example.org/tileset.json"}).status_code == 403
    assert client.post("/api/tiles3d", headers=h, json={"name": "x", "url": "ftp://bad"}).status_code == 400
    tiles3d.keep_local(set())
    assert not any(x["id"] == t["id"] for x in tiles3d.listing())


def test_ecef_round_trip():
    from app.services.tiles3d import ecef_to_ll
    lon, lat, h = ecef_to_ll(1216406.841449723, -4736461.695716812, 4081475.752131637)
    assert abs(lon + 75.5967) < 0.001 and abs(lat - 40.0388) < 0.001
