"""Department elevation models, orthophotos and 3D models from the data folders; bundled (built-in) department data."""
import io
import math
import os

import numpy as np
import pytest

rasterio = pytest.importorskip("rasterio")


def _tile(lon, lat, z):
    n = 2 ** z
    return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)


def _write_fixture(root):
    from rasterio.transform import from_origin
    os.makedirs(os.path.join(root, "terrain"), exist_ok=True)
    os.makedirs(os.path.join(root, "models_3d"), exist_ok=True)
    w, h = 400, 400
    z = (14 + np.arange(w)[None, :] / w * 10 + np.zeros((h, 1))).astype("float32")
    with rasterio.open(os.path.join(root, "terrain", "ghat_dtm.tif"), "w", driver="GTiff", height=h, width=w, count=1, dtype="float32",
                       crs="EPSG:32644", transform=from_origin(581500, 1880800, 1, 1), nodata=-9999) as d:
        d.write(z, 1)
    rgb = np.full((3, h, w), 90, "uint8")
    with rasterio.open(os.path.join(root, "terrain", "ghat_ortho.tif"), "w", driver="GTiff", height=h, width=w, count=3, dtype="uint8",
                       crs="EPSG:32644", transform=from_origin(581500, 1880800, 1, 1)) as d:
        d.write(rgb)
    cx, cy = 581700, 1880600
    v = [(cx + dx * 10, cy + dy * 10, 15 + dz * 5) for dx in (-1, 1) for dy in (-1, 1) for dz in (0, 1)]
    with open(os.path.join(root, "models_3d", "block.obj"), "w") as f:
        f.write("\n".join(f"v {a} {b} {c}" for a, b, c in v) + "\nf 1 2 4 3\nf 5 6 8 7\n")
    with open(os.path.join(root, "models_3d", "kiosk.glb"), "wb") as f:
        f.write(b"glTF")
    with open(os.path.join(root, "models_3d", "kiosk.json"), "w") as f:
        f.write('{"lon": 81.7672, "lat": 17.0068, "height_m": 14, "rotation_deg": 30}')
    with open(os.path.join(root, "models_3d", "lost.glb"), "wb") as f:
        f.write(b"glTF")


def test_dem_ortho_and_models_from_the_folder(client, H):
    from app.services import inbox
    _write_fixture(inbox.ROOT)
    inbox.scan()
    op = H("operator")
    src = client.get("/api/terrain/sources", headers=op).json()
    assert src["reader"] and src["srtm"]["maxzoom"] == 15
    dem = next(d for d in src["dems"] if d["name"] == "ghat dtm")
    assert src["default"] == dem["id"] and dem["resolution_m"] == 1.0 and 13.9 <= dem["min_m"] <= 14.1 and 23.9 <= dem["max_m"] <= 24.1
    assert dem["maxzoom"] >= 17 and dem["tiles"][0].startswith("/api/dem/")
    assert any(i["name"] == "ghat ortho" for i in src["images"])
    # terrarium tile over the model decodes to the model's heights
    lon, lat = 81.7680, 17.0070
    x, y = _tile(lon, lat, 17)
    r = client.get(f"/api/dem/{dem['id']}/17/{x}/{y}.png", headers=op)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    from PIL import Image
    im = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"), dtype=float)
    hgt = im[..., 0] * 256 + im[..., 1] + im[..., 2] / 256 - 32768
    assert 13 < float(np.median(hgt)) < 25
    assert 14 <= client.get(f"/api/terrain/height?lon={lon}&lat={lat}", headers=op).json()["height_m"] <= 24
    img = next(i for i in src["images"])
    assert client.get(img["tiles"][0].format(z=17, x=x, y=y), headers=op).status_code == 200
    # department data needs sign-in
    assert client.get(f"/api/dem/{dem['id']}/17/{x}/{y}.png").status_code == 401
    # models: OBJ in UTM is placed by its own coordinates, glb by its position file, the third one is reported
    ms = {m["name"]: m for m in src["models"]}
    assert ms["block"]["placed_by"].startswith("projected") and abs(ms["block"]["lon"] - 81.7675) < 0.002 and ms["block"]["height_m"] == 15
    assert ms["kiosk"]["rotation_deg"] == 30 and ms["kiosk"]["placed_by"] == "position file"
    assert "lost" not in ms
    rep = {i["path"]: i for i in inbox.summary()["items"]}
    assert rep["models_3d/lost.glb"]["status"] == "check" and "Position unknown" in rep["models_3d/lost.glb"]["reason"]
    obj = client.get(ms["block"]["url"], headers=op).text
    assert obj.startswith("v ") and "581" not in obj.split("\n")[0]              # re-centred copy
    r = client.get(f"/api/models3d/{ms['block']['id']}/file/..%2F..%2F..%2Fetc%2Fpasswd", headers=op)
    assert r.status_code == 404 and "root:" not in r.text                     # only files of the model's own folder
    # files removed → gone again
    for sub, fn in (("terrain", "ghat_dtm.tif"), ("terrain", "ghat_ortho.tif"), ("models_3d", "block.obj"), ("models_3d", "kiosk.glb"),
                    ("models_3d", "kiosk.json"), ("models_3d", "lost.glb")):
        os.remove(os.path.join(inbox.ROOT, sub, fn))
    inbox.scan()
    src = client.get("/api/terrain/sources", headers=op).json()
    assert not src["dems"] and not src["models"] and src["default"] == "srtm"


def test_builtin_department_data_is_read_and_overridden(client, H, tmp_path):
    """Bundled department data is always read; a file with the same name in the data folder replaces it."""
    from app.services import inbox
    old = inbox.BUILTIN
    b = tmp_path / "department" / "map_layers" / "boundaries"
    b.mkdir(parents=True)
    gj = '{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"name":"%s"},"geometry":{"type":"Polygon","coordinates":[[[81.76,17.0],[81.77,17.0],[81.77,17.01],[81.76,17.0]]]}}]}'
    (b / "survey_aoi.geojson").write_text(gj % "Built-in AOI")
    inbox.BUILTIN = str(tmp_path / "department")
    try:
        inbox.scan()
        paths = {i["path"] for i in inbox.summary()["items"]}
        assert "built-in/map_layers/boundaries/survey_aoi.geojson" in paths
        lay = next(m for m in inbox.layers() if m["path"].startswith("built-in/"))
        assert client.get(f"/api/inbox/layers/{lay['id']}", headers=H("operator")).status_code == 200
        own = os.path.join(inbox.ROOT, "map_layers", "boundaries")
        os.makedirs(own, exist_ok=True)
        with open(os.path.join(own, "survey_aoi.geojson"), "w") as f:
            f.write(gj % "Folder AOI")
        inbox.scan()
        paths = {i["path"] for i in inbox.summary()["items"]}
        assert "built-in/map_layers/boundaries/survey_aoi.geojson" not in paths and "map_layers/boundaries/survey_aoi.geojson" in paths
        os.remove(os.path.join(own, "survey_aoi.geojson"))
    finally:
        inbox.BUILTIN = old
        inbox.scan()
