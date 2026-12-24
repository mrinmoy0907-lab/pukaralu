"""Refresh the real (open) base data bundled with the twin: backend/app/data/real/aoi1.json.gz, aoi2.json.gz.

Source: Overture Maps (https://overturemaps.org) GeoParquet on AWS Open Data – OpenStreetMap roads, paths, water, land use,
places and infrastructure (ODbL) plus OpenStreetMap / Google Open Buildings / Microsoft ML building footprints.
Reads only the row groups whose bbox intersects each AOI (a few MB per theme).

    pip install pyarrow shapely
    python tools/fetch_real_data.py                # latest release found on S3
    python tools/fetch_real_data.py 2026-09-23.1   # pin a release

Attribution: © OpenStreetMap contributors, Overture Maps Foundation, Google Open Buildings (CC BY 4.0), Microsoft (ODbL).
"""
import gzip
import json
import os
import re
import sys
import time
import urllib.request

import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.fs as pfs
import shapely

BUCKET = "overturemaps-us-west-2"
OUT = os.path.join(os.path.dirname(__file__), "..", "backend", "app", "data", "real")
AOIS = {"aoi1": (81.752, 16.955, 81.815, 17.030),       # Rajamahendravaram ghats (Kotilingala - Pushkar - Saraswati - Gowthami) + NH-16 at Morampudi
        "aoi2": (81.722, 17.003, 81.748, 17.028)}       # Kovvur: Goshpada Kshetram / Gopadhala Pushkar Ghat
LAYERS = [("base", "water"), ("base", "land_use"), ("base", "infrastructure"), ("transportation", "segment"),
          ("buildings", "building"), ("places", "place")]


def latest_release():
    url = f"https://{BUCKET}.s3.us-west-2.amazonaws.com/?list-type=2&prefix=release/&delimiter=/"
    xml = urllib.request.urlopen(url, timeout=60).read().decode()
    return sorted(re.findall(r"<Prefix>release/([^<]+)/</Prefix>", xml))[-1]


def _name(row):
    n = row.get("names")
    return (n or {}).get("primary") if isinstance(n, dict) else None


def compact(typ, row, geom):
    g = shapely.geometry.mapping(shapely.set_precision(geom, 1e-6))
    p = {"id": row["id"][:12]}
    name = _name(row)
    if name:
        p["name"] = name
    for k in ("class", "subtype", "height", "num_floors"):
        if row.get(k) is not None:
            p[k] = row[k]
    if typ == "segment":
        p["connectors"] = [[c["connector_id"][:12], round(c["at"], 5)] for c in (row.get("connectors") or [])]
        flags = {v for rf in (row.get("road_flags") or []) for v in (rf.get("values") or [])}
        if flags:
            p["flags"] = sorted(flags)
    if typ == "place":
        cat = None
        for k in ("categories", "taxonomy"):            # Overture renamed categories -> taxonomy in late 2026
            if isinstance(row.get(k), dict) and row[k].get("primary"):
                cat = row[k]["primary"]
                break
        cat = cat or row.get("basic_category")
        if cat:
            p["category"] = cat
    if typ == "building":
        src = (row.get("sources") or [{}])[0].get("dataset")
        if src:
            p["src"] = src
    return {"type": "Feature", "geometry": g, "properties": p}


def main(release=None):
    release = release or latest_release()
    fs = pfs.S3FileSystem(anonymous=True, region="us-west-2", connect_timeout=30, request_timeout=180)
    os.makedirs(OUT, exist_ok=True)
    for aoi, (x0, y0, x1, y1) in AOIS.items():
        out = {"release": release, "bbox": [x0, y0, x1, y1], "attribution": __doc__.strip().splitlines()[-1].split("Attribution: ")[-1]}
        for theme, typ in LAYERS:
            t0 = time.time()
            d = ds.dataset(f"{BUCKET}/release/{release}/theme={theme}/type={typ}/", filesystem=fs, format="parquet")
            flt = (pc.field("bbox", "xmin") < x1) & (pc.field("bbox", "xmax") > x0) & (pc.field("bbox", "ymin") < y1) & (pc.field("bbox", "ymax") > y0)
            cols = [c for c in ("id", "geometry", "names", "class", "subtype", "height", "num_floors", "connectors", "road_flags", "categories", "taxonomy", "basic_category", "sources")
                    if c in d.schema.names]
            rows = d.to_table(filter=flt, columns=cols).to_pylist()
            out[typ] = [compact(typ, r, shapely.from_wkb(r["geometry"])) for r in rows]
            print(f"{aoi} {typ}: {len(rows)} features ({time.time() - t0:.1f} s)")
        with gzip.open(os.path.join(OUT, f"{aoi}.json.gz"), "wt", encoding="utf-8") as f:
            json.dump(out, f, separators=(",", ":"))
    print("written to", os.path.abspath(OUT))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
