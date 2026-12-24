"""UC-16 Future-event planning and reuse: export / import a reuse package (GeoJSON / JSON + catalogue)."""
import io
import json
import zipfile

from ..config import now_iso
from .. import db

PACKAGE_ITEMS = {
    "zones": "Zones with net area, capacity and owners (GeoJSON)",
    "layers": "Base layers: water, steps, danger strip, obstructions, buildings (GeoJSON)",
    "cameras": "Camera registry with view cones and calibration refs (GeoJSON)",
    "gates": "Gates with clear width (GeoJSON)",
    "pa": "PA speakers (GeoJSON)", "vms": "VMS boards (GeoJSON)",
    "facilities": "Facilities: medical posts, help desks, hospitals (GeoJSON)",
    "parking": "Parking lots (GeoJSON)", "corridors": "Emergency corridors (GeoJSON)",
    "queue_segments": "Kovvur queue lanes (GeoJSON)", "procession_routes": "Procession routes (GeoJSON)",
    "temp_assets": "Temporary assets with valid dates (GeoJSON)",
    "network": "Walking / vehicle network (JSON)", "rules": "Alert rules (JSON)", "playbooks": "Playbooks (JSON)",
    "settings": "Thresholds & settings (JSON)", "calibrations": "P-09 camera calibrations: homographies, ROIs, versions (JSON)", "scenarios": "Simulation scenarios (JSON)", "calendar": "Ritual calendar (JSON)",
    "message_templates": "Approved message templates (JSON)", "routing_table": "Event routing table (JSON)",
    "teams": "Teams (JSON)", "vehicles": "Vehicles (JSON)", "darshan_slots": "Darshan slots (JSON)", "users": "Users and roles (JSON)",
    "env_data": "Environmental samples (JSON)",
}
GEO = {"zones", "layers", "cameras", "gates", "pa", "vms", "facilities", "parking", "corridors", "queue_segments",
       "procession_routes", "temp_assets"}


WKT_4326 = ('GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],PRIMEM["Greenwich",0],'
            'UNIT["degree",0.0174532925199433],AUTHORITY["EPSG","4326"]]')


def geopackage(world, kinds):
    """OGC GeoPackage 1.3 (vector, EPSG:4326) – one feature table per layer."""
    import os
    import sqlite3
    import struct
    import tempfile
    import shapely
    from shapely.geometry import shape
    fd, path = tempfile.mkstemp(suffix=".gpkg")
    os.close(fd)
    os.remove(path)
    con = sqlite3.connect(path)
    con.execute("PRAGMA application_id = 1196444487")
    con.execute("PRAGMA user_version = 10300")
    con.executescript("""
    CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY, organization TEXT NOT NULL,
      organization_coordsys_id INTEGER NOT NULL, definition TEXT NOT NULL, description TEXT);
    CREATE TABLE gpkg_contents (table_name TEXT PRIMARY KEY, data_type TEXT NOT NULL, identifier TEXT UNIQUE, description TEXT DEFAULT '',
      last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE,
      srs_id INTEGER, CONSTRAINT fk_gc_r_srs_id FOREIGN KEY (srs_id) REFERENCES gpkg_spatial_ref_sys(srs_id));
    CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL, geometry_type_name TEXT NOT NULL,
      srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL, CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name));
    """)
    con.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,?)", [
        ("Undefined cartesian SRS", -1, "NONE", -1, "undefined", None), ("Undefined geographic SRS", 0, "NONE", 0, "undefined", None),
        ("WGS 84 geodetic", 4326, "EPSG", 4326, WKT_4326, "longitude/latitude coordinates in decimal degrees on the WGS 84 spheroid")])
    for kind in kinds:
        objs = [o for o in world.d[kind].values() if o.get("geometry")]
        if not objs:
            continue
        cols = sorted({k for o in objs for k in o if k not in ("geometry",)} - {"fid"})
        safe = [c.replace("-", "_") for c in cols]
        con.execute(f'CREATE TABLE "{kind}" (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom BLOB, ' + ", ".join(f'"{c}" TEXT' for c in safe) + ")")
        geoms = []
        for o in objs:
            g = shape(o["geometry"])
            geoms.append(g)
            blob = b"GP" + bytes([0, 1]) + struct.pack("<i", 4326) + shapely.to_wkb(g, byte_order=1)
            vals = [json.dumps(o.get(c), default=str) if isinstance(o.get(c), (dict, list)) else (None if o.get(c) is None else str(o.get(c))) for c in cols]
            con.execute(f'INSERT INTO "{kind}" (geom, ' + ", ".join(f'"{c}"' for c in safe) + ") VALUES (?" + ",?" * len(cols) + ")", [blob] + vals)
        minx, miny, maxx, maxy = shapely.union_all(geoms).bounds
        con.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, description, min_x, min_y, max_x, max_y, srs_id) VALUES (?,?,?,?,?,?,?,?,?)",
                    (kind, "features", kind, PACKAGE_ITEMS.get(kind, kind), minx, miny, maxx, maxy, 4326))
        con.execute("INSERT INTO gpkg_geometry_columns VALUES (?,?,?,?,?,?)", (kind, "geom", "GEOMETRY", 4326, 0, 0))
    con.commit()
    con.close()
    with open(path, "rb") as f:
        data = f.read()
    os.remove(path)
    return data


def cityjson(world):
    """CityJSON 2.0 – LoD1 solids for buildings (semantic, editable 3D), EPSG:32644."""
    from ..geo import from_gj, E0, N0
    verts, index, objs = [], {}, {}

    def vid(x, y, z):
        key = (round(x * 1000), round(y * 1000), round(z * 1000))
        if key not in index:
            index[key] = len(verts)
            verts.append(list(key))
        return index[key]
    for l in world.d["layers"].values():
        if l["layer"] != "buildings":
            continue
        g = from_gj(l["geometry"])
        if g.geom_type != "Polygon":
            continue
        ring = list(g.exterior.coords)[:-1]
        if g.exterior.is_ccw is False:
            ring = ring[::-1]
        h = float(l.get("height_m") or 6)
        bottom = [vid(x, y, 0) for x, y in ring]
        top = [vid(x, y, h) for x, y in ring]
        faces = [[bottom[::-1]], [top]]
        n = len(ring)
        for i in range(n):
            j = (i + 1) % n
            faces.append([[bottom[i], bottom[j], top[j], top[i]]])
        objs[l["id"]] = {"type": "Building", "attributes": {"name": l.get("name"), "measuredHeight": h, "storeysAboveGround": l.get("floors"),
                                                           "function": l.get("use"), "lod_source": "SIM"},
                         "geometry": [{"type": "Solid", "lod": "1", "boundaries": [faces]}]}
    return {"type": "CityJSON", "version": "2.0", "transform": {"scale": [0.001, 0.001, 0.001], "translate": [E0, N0, 0.0]},
            "metadata": {"referenceSystem": "https://www.opengis.net/def/crs/EPSG/0/32644", "title": "Pushkaralu DT PoC buildings (synthetic LoD1)"},
            "CityObjects": objs, "vertices": verts}


def build(world, items, event_name="Pushkaralu 2027 PoC"):
    buf = io.BytesIO()
    cat = {"package": "Pushkaralu Digital Twin reuse package", "event": event_name, "created": now_iso(), "sim_time": world.iso(),
           "crs": "EPSG:4326", "items": []}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for k in items:
            if k not in PACKAGE_ITEMS:
                continue
            objs = list(world.d[k].values())
            if k == "users":
                objs = [{**u, "password": None} for u in objs]
            if k in GEO:
                feats = [{"type": "Feature", "geometry": o.get("geometry"), "properties": {kk: vv for kk, vv in o.items() if kk != "geometry"}} for o in objs]
                zf.writestr(f"{k}.geojson", json.dumps({"type": "FeatureCollection", "name": k, "features": feats}, default=str))
                fname = f"{k}.geojson"
            else:
                zf.writestr(f"{k}.json", json.dumps(objs, default=str))
                fname = f"{k}.json"
            cat["items"].append({"item": k, "file": fname, "records": len(objs), "description": PACKAGE_ITEMS[k]})
        geo_items = [k for k in items if k in GEO]
        if geo_items:
            zf.writestr("layers.gpkg", geopackage(world, geo_items))
            cat["items"].append({"item": "geopackage", "file": "layers.gpkg", "records": len(geo_items),
                                 "description": "OGC GeoPackage 1.3 with all vector layers (EPSG:4326)"})
        if "layers" in items:
            zf.writestr("buildings.city.json", json.dumps(cityjson(world)))
            cat["items"].append({"item": "cityjson", "file": "buildings.city.json", "records": sum(1 for l in world.d["layers"].values() if l["layer"] == "buildings"),
                                 "description": "CityJSON 2.0 LoD1 buildings (EPSG:32644) – semantic, editable 3D"})
        cat["formats_note"] = ("GeoPackage (vector), CityJSON (semantic 3D), JSON (scenarios, rules). 3D Tiles, COG rasters and LAZ point "
                               "clouds are added when survey / LoD3 data exist (none in this synthetic PoC).")
        zf.writestr("catalogue.json", json.dumps(cat, indent=2))
    return buf.getvalue(), cat


def import_package(data, reset=True):
    zf = zipfile.ZipFile(io.BytesIO(data))
    cat = json.loads(zf.read("catalogue.json"))
    if reset:
        db.reset_db()
    counts = {}
    for it in cat["items"]:
        if it["item"] in ("geopackage", "cityjson"):
            continue
        raw = json.loads(zf.read(it["file"]))
        if it["file"].endswith(".geojson"):
            objs = [{**f["properties"], "geometry": f["geometry"]} for f in raw["features"]]
        else:
            objs = raw
        if it["item"] == "users":
            for u in objs:
                u["password"] = u.get("password") or "pushkaralu123"
        db.save_many(it["item"], objs)
        counts[it["item"]] = len(objs)
    return {"catalogue": cat, "imported": counts}
