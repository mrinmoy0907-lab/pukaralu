"""Writes the SIM DATA operations layers for site 02 (roads, parking lots, sectors,
toilets, water points, CCTV cameras) as GeoJSON in the site's data folder.

All features are ILLUSTRATIVE (synthetic); positions are given in local metres
(x east, y north) from the site origin and converted to WGS84.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.geo.crs import LocalProjection  # noqa: E402

SITE = ROOT / "data" / "sites" / "02_sim_layout_on_real_map_rajahmundry"
SIM = {"source": "synthetic", "synthetic": True}
P = LocalProjection(81.768378, 17.004)  # replaced by build(proj)


def ll(x, y):
    lon, lat = P.xy_to_lonlat(x, y)
    return [round(float(lon), 7), round(float(lat), 7)]


def line(fid, name, pts, **props):
    return {"type": "Feature", "id": fid, "geometry": {"type": "LineString", "coordinates": [ll(*p) for p in pts]},
            "properties": {"pk_type": "road", "name": name, **props, **SIM}}


def rect(fid, pk, name, x0, y0, x1, y1, **props):
    ring = [ll(x0, y0), ll(x1, y0), ll(x1, y1), ll(x0, y1), ll(x0, y0)]
    return {"type": "Feature", "id": fid, "geometry": {"type": "Polygon", "coordinates": [ring]},
            "properties": {"pk_type": pk, "name": name, **props, **SIM}}


def point(fid, pk, name, x, y, **props):
    return {"type": "Feature", "id": fid, "geometry": {"type": "Point", "coordinates": ll(x, y)},
            "properties": {"pk_type": pk, "name": name, **props, **SIM}}


def build(proj: LocalProjection, *, regional: bool = True) -> list[dict]:
    """Ops layers in local metres around ``proj``'s origin. ``regional``: approach roads and satellite parking."""
    global P
    P = proj
    return _precinct() + (_regional() if regional else []) + _cams()


road = dict(lanes=2, speed_kmh=40, capacity_pcu_h=1800)


def _regional() -> list[dict]:
    return [
    line("rd_north", "North approach road", [(470, 1100), (470, 4)], entry=True, **road),
    line("rd_nh_out", "NH-16 approach (outer)", [(1300, 4), (900, 4)], entry=True, lanes=2, speed_kmh=50, capacity_pcu_h=2200),
    line("rd_nh_in", "NH-16 approach (inner)", [(900, 4), (470, 4)], **road),
    line("rd_south_out", "South approach (outer)", [(470, -1100), (470, -800)], entry=True, **road),
    line("rd_south_in", "South approach (inner)", [(470, -800), (470, -378)], **road),
    line("rd_p2", "Satellite parking P2 access", [(900, 4), (900, 40)], lanes=1, speed_kmh=15, capacity_pcu_h=900, lot="p2_sat"),
    line("rd_p3", "Satellite parking P3 access", [(470, -800), (520, -800)], lanes=1, speed_kmh=15, capacity_pcu_h=900, lot="p3_sat"),
    # Long approach roads out to ~6 km (SIM). Pedestrian streams only: no capacity_pcu_h, so the vehicle traffic
    # model ignores them; the road-density extrapolation from a video camera uses them (5-6 km buffer).
    # Replace with real roads from OpenStreetMap: scripts/fetch_osm_roads.py.
    line("rd_north_far", "North approach road (far, SIM)", [(470, 1100), (520, 2200), (430, 3400), (560, 4600), (500, 6000)], width_m=9),
    line("rd_north_link", "Market link road (SIM)", [(520, 2200), (1500, 2350), (2600, 2300)], width_m=6),
    line("rd_north_lane", "Colony lane (SIM)", [(430, 3400), (-400, 3550), (-1300, 3500)], width_m=4),
    line("rd_nh_far", "NH-16 approach (far, SIM)", [(1300, 4), (2500, 120), (3800, 60), (5200, 220), (6300, 150)], width_m=12),
    line("rd_nh_service", "NH-16 service road (SIM)", [(2500, 120), (2600, 1100), (2600, 2300)], width_m=5),
    line("rd_south_far", "South approach road (far, SIM)", [(470, -1100), (380, -2300), (520, -3600), (450, -4800), (480, -6000)], width_m=8),
    line("rd_south_link", "Village road (SIM)", [(520, -3600), (1600, -3700), (2700, -3500)], width_m=5),
    rect("p2_sat", "parking", "Satellite parking P2 (NH-16)", 850, 40, 1000, 200, capacity_vehicles=2500, vehicle_types="car,two_wheeler",
         satellite=True, shuttle_to="bus", pedestrian_network=False),
    rect("p3_sat", "parking", "Satellite parking P3 (South)", 520, -880, 680, -720, capacity_vehicles=1800, vehicle_types="car,two_wheeler",
         satellite=True, shuttle_to="parking", pedestrian_network=False),
    ]


def _precinct() -> list[dict]:
    return [
    line("rd_ghat", "Ghat road", [(470, 4), (470, -378)], lanes=1, speed_kmh=25, capacity_pcu_h=900),
    line("rd_p1", "Parking P1 access", [(470, -378), (234, -378)], lanes=1, speed_kmh=15, capacity_pcu_h=700, lot="parking"),
    line("rd_bus", "Bus terminal access", [(470, 4), (460, 4)], lanes=1, speed_kmh=15, capacity_pcu_h=800, lot="bus"),
    rect("sec_1", "zone", "Sector 1 - Ghat front", -15, -160, 60, 160, kind="sector", owner_department="Police Department"),
    rect("sec_2", "zone", "Sector 2 - West holding & exit", -20, -440, 245, -160, kind="sector", owner_department="Police Department"),
    rect("sec_3", "zone", "Sector 3 - East promenade & Ghat B", -20, 160, 245, 440, kind="sector", owner_department="Police Department"),
    rect("sec_4", "zone", "Sector 4 - Temple street & bus terminal", 60, -160, 470, 160, kind="sector", owner_department="Police Department"),
    point("toilet_1", "toilet", "Toilet block West", 70, -205, capacity_persons_h=600, owner_department="Municipal Corporation"),
    point("toilet_2", "toilet", "Toilet block Bus terminal", 430, -55, capacity_persons_h=500, owner_department="Municipal Corporation"),
    point("water_1", "water_point", "Drinking water W", 45, -100, owner_department="Municipal Corporation"),
    point("water_2", "water_point", "Drinking water Temple St", 150, 30, owner_department="Municipal Corporation"),
]


def cam(n, x, y, bearing, zone, *, h=9.0, fov=70.0, rng=55.0, tilt=30.0, status="online", stage="existing", name=None):
    return point(f"cam_{n:02d}", "camera", name or f"CAM-{n:02d}", x, y, camera_id=f"CAM-{n:02d}", height_m=h, bearing_deg=bearing,
                 fov_deg=fov, tilt_deg=tilt, range_m=rng, zone_id=zone, status=status, stage=stage, stream_url="",
                 owner_department="Police Department")


def _cams() -> list[dict]:
    return [
    cam(1, 58, -150, 330, "plaza"), cam(2, 58, -50, 300, "plaza"), cam(3, 58, 50, 240, "plaza"), cam(4, 58, 150, 210, "plaza"),
    cam(5, 30, -150, 20, "ghat_main", fov=80), cam(6, 30, 0, 270, "bath_main", fov=100, rng=60), cam(7, 30, 150, 160, "ghat_main", fov=80),
    cam(8, 22, 250, 30, "ghat_alt", fov=90), cam(9, 22, 350, 200, "bath_alt", fov=100, rng=60),
    cam(10, 82, -260, 45, "hold_w", h=10, rng=70), cam(11, 162, -178, 225, "hold_w", h=10, rng=70),
    cam(12, 77, 262, 135, "hold_e", h=10, rng=70), cam(13, 158, 181, 315, "hold_e", h=10, rng=70, status="offline"),
    cam(14, 400, 44, 135, "bus", h=8, rng=60), cam(15, 153, -338, 135, "parking", h=8, rng=60),
    cam(16, 3, -331, 135, "assembly_w", h=8, rng=50),
    cam(17, 60, 10, 340, "plaza", stage="proposed", name="CAM-17 (proposed)"),
    cam(18, 30, 300, 270, "ghat_alt", stage="proposed", name="CAM-18 (proposed)"),
]


if __name__ == "__main__":
    feats = build(LocalProjection(81.768378, 17.004))
    out = {"type": "FeatureCollection", "name": "ops_layers_sim",
           "description": "SIM DATA: illustrative roads, parking lots, sectors, facilities and CCTV camera registry", "features": feats}
    (SITE / "vector" / "ops_layers_sim.geojson").write_text(json.dumps(out, indent=1))
    print("wrote", len(feats), "features")
