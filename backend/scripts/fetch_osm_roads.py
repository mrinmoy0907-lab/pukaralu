"""Fetch the real road network around a site from OpenStreetMap (Overpass API) into the site's data folder.

    python scripts/fetch_osm_roads.py --site-dir ../data/sites/02_sim_layout_on_real_map_rajahmundry --lon 81.7684 --lat 17.004 --km 7

Writes ``vector/osm_roads.geojson`` (pk_type "road", width from OSM width / lanes / highway class).
The data folder scan imports it; the road-density panel (C2) then uses real roads instead of the SIM
approach roads. Delete the SIM ``rd_*_far`` lines from ops_layers_sim.geojson (or disable them) once the
real roads are in. Needs internet access. Data (c) OpenStreetMap contributors, ODbL 1.0.
"""
from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request
from pathlib import Path

OVERPASS = "https://overpass-api.de/api/interpreter"
# typical carriageway widths (m) where OSM has no width / lanes tag
CLASS_WIDTH = {"trunk": 14, "primary": 12, "secondary": 9, "tertiary": 7, "unclassified": 6, "residential": 6, "service": 4,
               "living_street": 5, "pedestrian": 6, "footway": 2.5, "path": 2, "track": 3, "steps": 2}
KEEP = "|".join(["motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street",
                 "service", "pedestrian", "footway", "path", "steps", "track"] + [f"{k}_link" for k in ("motorway", "trunk", "primary", "secondary", "tertiary")])


def fetch(lon: float, lat: float, km: float) -> dict:
    q = f'[out:json][timeout:120];way["highway"~"^({KEEP})$"](around:{int(km * 1000)},{lat},{lon});out geom tags;'
    data = urllib.parse.urlencode({"data": q}).encode()
    req = urllib.request.Request(OVERPASS, data=data, headers={"User-Agent": "pushkaralu-digital-twin/1.0"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)


def width_of(tags: dict) -> float:
    for k in ("width", "est_width"):
        try:
            return float(str(tags[k]).replace("m", "").strip())
        except (KeyError, ValueError):
            pass
    try:
        return int(tags["lanes"]) * 3.5 + 2.0
    except (KeyError, ValueError):
        pass
    hw = tags.get("highway", "").replace("_link", "")
    return float(CLASS_WIDTH.get(hw, 6))


def to_geojson(osm: dict) -> dict:
    feats = []
    for el in osm.get("elements", []):
        if el.get("type") != "way" or len(el.get("geometry", [])) < 2:
            continue
        t = el.get("tags", {})
        feats.append({"type": "Feature", "id": f"osm_w{el['id']}",
                      "geometry": {"type": "LineString", "coordinates": [[g["lon"], g["lat"]] for g in el["geometry"]]},
                      "properties": {"pk_type": "road", "name": t.get("name") or t.get("ref") or f"{t.get('highway')} {el['id']}",
                                     "highway": t.get("highway"), "width_m": round(width_of(t), 1), "oneway": t.get("oneway") == "yes",
                                     "source": "OpenStreetMap", "licence": "ODbL 1.0, (c) OpenStreetMap contributors", "osm_id": el["id"]}})
    return {"type": "FeatureCollection", "name": "osm_roads", "features": feats}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site-dir", required=True, type=Path)
    ap.add_argument("--lon", required=True, type=float)
    ap.add_argument("--lat", required=True, type=float)
    ap.add_argument("--km", type=float, default=7.0, help="radius (default 7 km, covers a 6 km road buffer)")
    a = ap.parse_args()
    gj = to_geojson(fetch(a.lon, a.lat, a.km))
    out = a.site_dir / "vector" / "osm_roads.geojson"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(gj))
    print(f"wrote {len(gj['features'])} roads to {out}")


if __name__ == "__main__":
    main()
