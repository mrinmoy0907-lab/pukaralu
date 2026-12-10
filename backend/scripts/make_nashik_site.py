"""Writes the SIM DATA Nashik POC corridor site: data/sites/04_sim_nashik_corridor/.

Everything here is ILLUSTRATIVE SIMULATED DATA for building and demonstrating the NTKMA POC scenarios
(M0 baseline day, M1 ghat flood + evacuation, M2 shuttle breakdown at a junction) before the issued data
package arrives. Positions are approximate, on the real Nashik basemap; no value is surveyed or issued.

* the ghat precinct (ghats, bathing areas, holding areas, corridors, gates, cameras) reuses the tested SIM
  precinct layout, placed on a SIM river channel near the Nashik ghats;
* the arrival chain: Mumbai NH approach -> Outer Parking (OP) -> MSRTC shuttle route with junctions -> Inner
  Parking (IP) -> pedestrian route -> holding areas -> ghats;
* ``poc/corridor_sim.json``: every capacity, rate, threshold, flood and junction parameter of the POC models,
  each with its justification (Assumption Register). Issued values go in ``poc/private/*.json`` (git-ignored),
  which override the SIM file key by key.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from shapely.geometry import LineString, Polygon, box, mapping

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "scripts"))

from app.geo.crs import LocalProjection  # noqa: E402
import generate_synthetic_site as gss  # noqa: E402
import make_ops_layout as mol  # noqa: E402

ORIGIN = (73.7921, 20.0076)  # near the Nashik ghats (approximate)
OUT = ROOT / "data" / "sites" / "04_sim_nashik_corridor"
P = LocalProjection(*ORIGIN)
SIM = {"source": "synthetic", "synthetic": True}
FRAME = ((0.0, 1.0), (1.0, 0.0))  # layout x (along the bank) -> north, layout y (inland) -> east


def ll(x, y):
    lon, lat = P.xy_to_lonlat(x, y)
    return [round(float(lon), 7), round(float(lat), 7)]


def feat(fid, pk, name, geom, **props):
    g = P.to_wgs84(geom)
    return {"type": "Feature", "id": fid, "geometry": mapping(g), "properties": {"pk_type": pk, "name": name, **props, **SIM}}


def line(fid, pk, name, pts, **props):
    return feat(fid, pk, name, LineString(pts), **props)


# ---------------------------------------------------------------- regional chain (local metres, x east, y north)
OP_C, IP_C = (-6500.0, -9500.0), (1800.0, -2600.0)
J1, J2, J3 = (-2900.0, -5900.0), (-4800.0, -7800.0), (-500.0, -4000.0)
OP_EXIT, IP_GATE = (-6200.0, -9250.0), (1650.0, -2700.0)
NH_IN = [(-16000.0, -17000.0), (-11500.0, -13200.0), (-8600.0, -10600.0), (-6850.0, -9750.0)]
MAIN = [OP_EXIT, J2, J1, J3, IP_GATE]
ALT_A = [J2, (-5200.0, -5600.0), (-3600.0, -3600.0), (-1500.0, -2800.0), (1450.0, -2550.0)]
ALT_B = [J2, (-3600.0, -8600.0), (-1000.0, -7000.0), (600.0, -4800.0), (1500.0, -4200.0), (1800.0, -2830.0)]
CROSS_J1 = [(-4500.0, -5200.0), J1, (-1200.0, -6600.0)]
CROSS_J3 = [(-1800.0, -2900.0), J3, (900.0, -5000.0)]
WALK = [(1800.0, -2470.0), (1500.0, -1600.0), (900.0, -900.0), (470.0, -800.0)]


def regional() -> list[dict]:
    nh = dict(lanes=3, width_m=10.5, speed_kmh=60, road_class="NH")
    return [
        line("nh_mumbai", "road", "Mumbai NH approach (SIM)", NH_IN, entry=True, chain="arrival", **nh),
        feat("op", "parking", "Outer Parking OP (SIM)", box(OP_C[0] - 450, OP_C[1] - 320, OP_C[0] + 450, OP_C[1] + 320),
             chain="op", capacity_vehicles=6600, satellite=True, pedestrian_network=False, owner_department="Traffic Police"),
        feat("op_board", "bus_terminal", "OP shuttle boarding bays (SIM)", box(OP_EXIT[0] - 120, OP_EXIT[1] - 60, OP_EXIT[0] + 60, OP_EXIT[1] + 40),
             chain="op_board", pedestrian_network=False, owner_department="MSRTC"),
        line("sh_main", "road", "MSRTC shuttle route OP -> IP (SIM)", MAIN, chain="shuttle", lanes=2, width_m=7.5, speed_kmh=40,
             shuttle_only=True, road_class="arterial"),
        line("sh_alt_a", "road", "Alternate route A - ring road (SIM)", ALT_A, chain="alt", lanes=2, width_m=7.0, speed_kmh=35, road_class="ring"),
        line("sh_alt_b", "road", "Alternate route B - east link (SIM)", ALT_B, chain="alt", lanes=1, width_m=5.5, speed_kmh=30, road_class="collector"),
        line("cross_j1", "road", "Cross street at J1 (SIM)", CROSS_J1, lanes=2, width_m=7.0, speed_kmh=30),
        line("cross_j3", "road", "Cross street at J3 (SIM)", CROSS_J3, lanes=1, width_m=6.0, speed_kmh=30),
        feat("ip", "parking", "Inner Parking IP & drop-off bays (SIM)", box(IP_C[0] - 180, IP_C[1] - 130, IP_C[0] + 180, IP_C[1] + 130),
             chain="ip", capacity_vehicles=400, pedestrian_network=False, owner_department="Traffic Police"),
        line("walk_ip", "road", "Pedestrian route IP -> holding areas (SIM)", WALK, chain="walk", width_m=12, pedestrian_only=True),
        *[feat(f"jn_{k}", "control_point", f"Junction {k.upper()} (SIM)", LineString([p, (p[0] + 1, p[1])]).buffer(18).centroid.buffer(18),
               junction=k, owner_department="Traffic Police") for k, p in (("j1", J1), ("j2", J2), ("j3", J3))],
        feat("gangapur_dam", "control_point", "Upstream dam (SIM, ~15 km)", LineString([(-13000, 3800), (-12990, 3800)]).buffer(60),
             role="dam", owner_department="Water Resources Department"),
        feat("gauge_hb", "control_point", "River gauge near the ghats (SIM)", LineString([(-140, 420), (-130, 420)]).buffer(10),
             role="gauge", owner_department="Water Resources Department"),
    ]


def river() -> dict:
    # SIM channel west of the precinct bank (x < 0), meandering gently
    west = [(-260 - 40 * ((i % 3) - 1), y) for i, y in enumerate(range(-3000, 3001, 500))]
    east = [(0.0 if -500 <= y <= 500 else -15 * ((i % 2)), y) for i, y in enumerate(range(3000, -3001, -500))]
    return feat("river_sim", "river", "Godavari - SIM channel (not the surveyed river)", Polygon(west + east), flood_line_rl=556.5)


def traffic_cams() -> list[dict]:
    def c(cid, x, y, bearing, purpose, **kw):
        return mol.point(f"cam_{cid.lower().replace('-', '_')}", "camera", cid, x, y, camera_id=cid, height_m=kw.get("h", 10.0),
                         bearing_deg=bearing, fov_deg=kw.get("fov", 60.0), tilt_deg=25.0, range_m=kw.get("rng", 120.0), zone_id=None,
                         status="online", stage="existing", stream_url="", purpose=purpose, owner_department="Traffic Police")
    return [
        c("TC-J1-S", J1[0] - 40, J1[1] - 40, 225, "junction J1 south arm (from OP)"),
        c("TC-J1-N", J1[0] + 40, J1[1] + 40, 45, "junction J1 north arm (to IP)"),
        c("TC-J1-W", J1[0] - 40, J1[1] + 30, 300, "junction J1 west arm"),
        c("TC-J1-E", J1[0] + 40, J1[1] - 30, 120, "junction J1 east arm"),
        c("TC-OP", OP_EXIT[0] + 30, OP_EXIT[1] + 30, 220, "OP exit / boarding"),
        c("TC-IP", IP_GATE[0] + 20, IP_GATE[1] + 20, 210, "IP drop-off"),
        c("ANPR-NH", NH_IN[2][0], NH_IN[2][1], 230, "NH ANPR / traffic counts", fov=40, rng=150),
    ]


# ---------------------------------------------------------------- POC model configuration (all SIM)
def A(value, unit, why, source="SIM assumption", sensitivity=None):
    """An Assumption Register entry."""
    return {"value": value, "unit": unit, "justification": why, "source": source, **({"sens": sensitivity} if sensitivity else {})}


def corridor() -> dict:
    return {
        "name": "SIM Nashik POC corridor (Mumbai NH -> OP -> shuttle -> IP -> holding -> ghats)",
        "sim": True,
        "note": "All values are declared SIM assumptions for building the POC before the issued data arrive. Override with poc/private/*.json.",
        "demand": {
            "corridor_pilgrims_day": A(120000, "pilgrims/day", "SIM peak-day pilgrims on the POC corridor reaching this ghat cluster", sensitivity=0.2),
            "hourly_profile": A([0.5, 0.5, 1, 2, 5, 8, 10, 11, 10, 9, 8, 7, 6, 5, 4, 3, 3, 2, 2, 1.5, 1, 0.5, 0.5, 0.5], "% of day per hour (00-23)",
                                "SIM Snan-day profile: night arrivals, morning peak 05-09 h"),
            "mode_share": A({"road_parking": 0.68, "train": 0.04, "local_walk": 0.19, "sadhugram": 0.04, "dropoff": 0.05}, "share",
                            "SIM arrival channels of the layered access model: road via OP + shuttle, train (station -> IP), "
                            "local walk-in, Sadhugram (direct to its ghat), drop-off / walk bypassing parking"),
            "sadhugram_ghat": A("ghat_alt", "ghat id", "SIM: Sadhugram load goes directly to its designated ghat"),
            "train_holding": A("hold_w", "holding id", "SIM: on peak days rail arrivals are restricted to designated ghats (via this holding area)"),
            "vehicle_mix": A({"car": 0.51, "two_wheeler": 0.23, "auto": 0.15, "bus": 0.11}, "share of vehicles", "SIM peak-day vehicle mix"),
            "occupancy": A({"car": 4.5, "two_wheeler": 1.8, "auto": 5.0, "bus": 45.0}, "persons/vehicle", "SIM pilgrim occupancy per vehicle class",
                           sensitivity=0.15),
            "pcu": A({"car": 1.0, "two_wheeler": 0.5, "auto": 0.8, "bus": 3.0}, "PCU", "IRC-style passenger car units"),
        },
        "regional": {
            # footfall flow logic of a peak day (shape of the issued model; every number here is SIM)
            "snan_pilgrims_day": A(2_000_000, "pilgrims/day", "SIM peak-day Snan-seeking pilgrims (whole event)", sensitivity=0.2),
            "not_routed_share": A(0.07, "share", "SIM: stay home / emergency, not routed to ghats"),
            "channels": A({"local": 0.22, "sadhugram": 0.03, "train": 0.03, "road": 0.72}, "share of routed pilgrims", "SIM arrival-channel split"),
            "node_share": A({"local": {"nashik": 0.67, "trimbak": 0.33}, "sadhugram": {"nashik": 1.0, "trimbak": 0.0},
                             "train": {"nashik": 0.67, "trimbak": 0.33}, "road": {"nashik": 0.67, "trimbak": 0.33}},
                            "share", "SIM split of each channel between the two ghat nodes"),
            "road_dropoff_share": A(0.05, "share of road", "SIM drop-off / direct walk bypassing parking"),
            "vehicle_mix": A({"bus": 0.11, "car": 0.51, "two_wheeler": 0.23, "auto": 0.15}, "share", "SIM vehicle mix on all corridors"),
            "corridors": A([
                {"id": "dhule", "name": "Dhule", "road": "NH", "lanes": 3, "width_m": 10.5, "share": 0.16},
                {"id": "sambhajinagar", "name": "Ch. Sambhajinagar", "road": "SH", "lanes": 2, "width_m": 7.0, "share": 0.15},
                {"id": "pune", "name": "Pune", "road": "NH", "lanes": 3, "width_m": 10.5, "share": 0.21},
                {"id": "mumbai", "name": "Mumbai (POC corridor)", "road": "NH", "lanes": 3, "width_m": 10.5, "share": 0.15, "poc": True},
                {"id": "trimbak", "name": "From Trimbak", "road": "NH", "lanes": 2, "width_m": 7.0, "share": 0.10},
                {"id": "gangapur", "name": "Gangapur", "road": "MDR", "lanes": 1, "width_m": 3.75, "share": 0.05},
                {"id": "peth", "name": "Peth", "road": "SH", "lanes": 1, "width_m": 3.5, "share": 0.08},
                {"id": "dindori", "name": "Dindori", "road": "SH", "lanes": 1, "width_m": 3.5, "share": 0.10},
            ], "", "SIM route shares of incoming road footfall (eight entry corridors)"),
        },
        "op": {
            "nh_storage_km": A(6.0, "km", "SIM NH length before the queue reaches the district boundary (regional spillover)"),
            "capacity_vehicles": A(6600, "vehicles", "SIM bays at Outer Parking", sensitivity=0.15),
            "entry_capacity_vph": A(2400, "vehicles/h", "SIM: 2 entry lanes x 1,200 veh/h"),
            "dwell_h": A(7.0, "h", "SIM: pilgrims return to their vehicle after ~7 h"),
        },
        "shuttle": {
            "fleet": A(160, "buses", "SIM MSRTC buses on the OP -> IP shuttle", sensitivity=0.2),
            "capacity": A(60, "persons/bus", "SIM standing + seated load"),
            "board_min": A(3.0, "min", "SIM boarding dwell at OP"),
            "alight_min": A(2.0, "min", "SIM alighting dwell at IP"),
            "layover_min": A(4.0, "min", "SIM turnaround at each end"),
            "route_km": A(11.2, "km", "SIM shuttle route OP -> IP (sh_main)"),
            "speed_kmh": A(32.0, "km/h", "SIM mean shuttle speed in free flow on the shuttle-only route"),
        },
        "ip": {
            "bays": A(24, "bus bays", "SIM drop-off bays at IP"),
            "walk_km": A(3.4, "km", "SIM walk IP -> holding areas (walk_ip)"),
            "walk_width_m": A(12.0, "m", "SIM effective pedestrian route width"),
            "e_rickshaw": A({"share": 0.06, "fleet": 60, "seats": 6, "speed_kmh": 12}, "", 
                            "SIM: inside IP only pedestrians, golf carts / e-rickshaws (elderly, differently-abled, VIP) and emergency vehicles"),
        },
        "holding": {
            "areas": [{"id": "hold_w", "capacity": 6000, "serves": ["ghat_main"]}, {"id": "hold_e", "capacity": 6000, "serves": ["ghat_alt", "ghat_main"]}],
            "release_batch": A(900, "persons", "SIM batch released per slot (ghat slot size)", sensitivity=0.2),
            "release_interval_min": A(10, "min", "SIM slot interval"),
        },
        "ghats": {
            "items": [
                {"id": "ghat_main", "name": "Ghat A (SIM)", "bath_zone": "bath_main", "area_m2": 3600, "capacity": 7200, "dwell_min": 15,
                 "rating_offset_m": 0.0},
                {"id": "ghat_alt", "name": "Ghat B (SIM)", "bath_zone": "bath_alt", "area_m2": 1000, "capacity": 2000, "dwell_min": 15,
                 "rating_offset_m": -0.3},
            ],
            "los_limit_p_m2": A(2.0, "persons/m2", "Fruin LoS D/E boundary used as safe ghat capacity", source="Fruin (1971)"),
            # elements per ghat in layout coordinates (x along the bank, y inland, metres) with crest RL (SIM datum, m)
            "elements": [
                {"key": "bath", "name": "Bathing ledge", "y0": -12, "y1": 0, "rl": 552.0},
                {"key": "lower", "name": "Lower steps", "y0": 0, "y1": 8, "rl": 552.8},
                {"key": "upper", "name": "Upper steps", "y0": 8, "y1": 17, "rl": 553.9},
                {"key": "platform", "name": "Ghat platform", "y0": 17, "y1": 25, "rl": 554.9},
                {"key": "plaza", "name": "Ghat-front plaza", "y0": 25, "y1": 55, "rl": 556.2},
                {"key": "road", "name": "Ghat-parallel / approach road", "y0": 55, "y1": 70, "rl": 557.0},
            ],
            "ghat_x": {"ghat_main": [-150, 150], "ghat_alt": [250, 350]},
            "occupancy_share": A({"bath": 0.40, "lower": 0.25, "upper": 0.15, "platform": 0.10, "plaza": 0.10}, "share of ghat crowd",
                                 "SIM distribution of the ghat crowd over its levels"),
        },
        "flood": {
            "sim": True,
            "catchments": [
                {"id": "c1", "name": "Upper main-river catchment below the dams (SIM)", "area_km2": 380, "cn": 78, "tc_h": 3.0, "lag_to_gauge_h": 2.5},
                {"id": "c2", "name": "Urban tributary (SIM)", "area_km2": 140, "cn": 82, "tc_h": 1.5, "lag_to_gauge_h": 0.8},
                {"id": "c3", "name": "Minor tributary (SIM)", "area_km2": 60, "cn": 80, "tc_h": 1.0, "lag_to_gauge_h": 0.5},
            ],
            # upstream storage dams: a release names its dam; each dam has its own flood-wave travel time to the ghats
            "dams": [
                {"id": "dam_main", "name": "Main storage dam ~15 km upstream (SIM)", "travel_h": 2.0, "spillway_cap_cumec": 2400, "gates": 9},
                {"id": "dam_up2", "name": "Second upstream dam (SIM)", "travel_h": 3.5, "spillway_cap_cumec": 900, "gates": 4},
            ],
            "blue_line_cumec": A(1900, "m3/s", "SIM 25-year flood line at the reference bridge: prohibitive zone above"),
            "red_line_cumec": A(2500, "m3/s", "SIM 100-year flood line (spillway release): restrictive zone above"),
            "red_line_breach_cumec": A(3300, "m3/s", "SIM 100-year line with a breaching section"),
            "rating_units": A("cumec", "", "Units of the stage-discharge tables (cumec or cusec, as issued in the ghat sections)"),
            "base_flow_cumec": A(120, "m3/s", "SIM monsoon base flow at the gauge"),
            "dam": {"name": "Upstream dam (SIM)", "max_release_cumec": 2400, "travel_h": A(2.0, "h", "SIM dam -> ghats flood-wave travel time",
                                                                                          sensitivity=0.15)},
            "attenuation_k_h": A(0.5, "h", "SIM linear-reservoir attenuation of the dam wave (calibrate on the observed hydrograph)", sensitivity=0.2),
            "rating_ghat_a": A([[50, 551.2], [300, 552.0], [800, 553.0], [1500, 554.2], [2500, 555.6], [3500, 556.8], [4500, 557.8]],
                               "[Q m3/s, RL m]", "SIM stage-discharge at Ghat A (monotone interpolation)", sensitivity=0.15),
            "rating_unc_m": A(0.15, "m", "SIM uncertainty of the rating curve"),
            "ensemble": A(50, "runs", "Monte-Carlo runs for P10/P50/P90"),
            "safety_margin_min": A(15, "min", "Precinct must be clear this long before the P10 water arrival", sensitivity=0.3),
        },
        "evacuation": {
            "specific_flow": A(1.3, "persons/(m s)", "Maximum specific flow through a gate / corridor", source="SFPE / Weidmann"),
            "walk_speed": A(1.0, "m/s", "Evacuation walking speed in dense crowds", sensitivity=0.2),
            "exits": [
                {"id": "c_exit_w", "name": "West exit road", "width_m": 6, "serves": ["ghat_main"], "dist_m": 260},
                {"id": "c_hw_south", "name": "West holding lane", "width_m": 5, "serves": ["ghat_main"], "dist_m": 180},
                {"id": "c_he_south", "name": "East holding lane", "width_m": 5, "serves": ["ghat_main", "ghat_alt"], "dist_m": 200},
                {"id": "c_exit_e2", "name": "East exit road", "width_m": 6, "serves": ["ghat_alt"], "dist_m": 150},
                {"id": "c_temple_st", "name": "Temple street", "width_m": 5, "serves": ["ghat_main"], "dist_m": 220},
            ],
            "pressure_threshold": A(0.02, "1/s2", "Crowd pressure (density x velocity variance) above which turbulence was observed",
                                    source="Helbing, Johansson & Al-Abideen (2007)"),
        },
        "junction": {
            "id": "j1", "name": "Junction J1 on the OP -> IP shuttle route (SIM)",
            "cycle_s": A(120, "s", "SIM fixed-time cycle (sum of greens + lost time)"),
            "sat_flow_pcu_h_lane": A(1800, "PCU/h/lane", "IRC / HCM base saturation flow", sensitivity=0.15),
            "lost_s_phase": A(4, "s", "Start-up + clearance lost time per phase"),
            "arms": [
                # lane groups: signalised groups take a phase; the free left turn runs on a slip lane (no signal)
                {"id": "S", "name": "South arm (from OP)", "lanes_in": 3, "lanes_out": 3, "link_m": 2700, "upstream": "J2",
                 "demand_pcu_h": 1900, "turn": {"T": 0.85, "L": 0.05, "R": 0.10}, "op_share": 0.7,
                 "groups": [{"id": "S-T", "moves": ["T"], "lanes": 2, "phase": "P1"}, {"id": "S-R", "moves": ["R"], "lanes": 1, "phase": "P2"},
                            {"id": "S-L", "moves": ["L"], "slip": True, "cap_pcu_h": 1200}]},
                {"id": "N", "name": "North arm (from IP)", "lanes_in": 3, "lanes_out": 3, "link_m": 3300, "upstream": "J3",
                 "demand_pcu_h": 1100, "turn": {"T": 0.85, "L": 0.10, "R": 0.05}, "op_share": 0.0,
                 "groups": [{"id": "N-T", "moves": ["T"], "lanes": 2, "phase": "P1"}, {"id": "N-R", "moves": ["R"], "lanes": 1, "phase": "P2"},
                            {"id": "N-L", "moves": ["L"], "slip": True, "cap_pcu_h": 1200}]},
                {"id": "W", "name": "West arm (cross street)", "lanes_in": 2, "lanes_out": 2, "link_m": 1800, "upstream": None,
                 "demand_pcu_h": 550, "turn": {"T": 0.6, "L": 0.2, "R": 0.2}, "op_share": 0.0,
                 "groups": [{"id": "W-TR", "moves": ["T", "R"], "lanes": 2, "phase": "P3"}, {"id": "W-L", "moves": ["L"], "slip": True, "cap_pcu_h": 900}]},
                {"id": "E", "name": "East arm (cross street)", "lanes_in": 2, "lanes_out": 2, "link_m": 1900, "upstream": None,
                 "demand_pcu_h": 500, "turn": {"T": 0.6, "L": 0.2, "R": 0.2}, "op_share": 0.0,
                 "groups": [{"id": "E-TR", "moves": ["T", "R"], "lanes": 2, "phase": "P3"}, {"id": "E-L", "moves": ["L"], "slip": True, "cap_pcu_h": 900}]},
            ],
            "phases": [
                {"id": "P1", "name": "N-S through", "arms": ["N", "S"], "moves": ["T"], "green_s": 60},
                {"id": "P2", "name": "N-S right", "arms": ["N", "S"], "moves": ["R"], "green_s": 18},
                {"id": "P3", "name": "E-W through + right", "arms": ["E", "W"], "moves": ["T", "R"], "green_s": 30},
            ],
            "shuttle_pcu_h": A(450, "PCU/h", "SIM shuttle buses through J1 each way (about 150 buses/h x 3 PCU)"),
            "alternates": A([
                {"id": "alt_a", "name": "Alternate A (west loop)", "line": "sh_alt_a", "extra_km": 3.6, "cap_pcu_h": 1400, "base_pcu_h": 850,
                 "free_kmh": 35, "junctions": [{"id": "J2", "vc": 0.71}]},
                {"id": "alt_b", "name": "Alternate B (east loop)", "line": "sh_alt_b", "extra_km": 5.1, "cap_pcu_h": 1200, "base_pcu_h": 600,
                 "free_kmh": 35, "junctions": [{"id": "J3", "vc": 0.62}]},
            ], "", "SIM alternate shuttle routes OP -> IP avoiding J1 (BPR alpha 0.15, beta 4)"),
            "vms_divert_share": A(0.2, "share", "Share of general traffic that follows a VMS diversion", sensitivity=0.5),
            "tow_prepositioned_factor": A(0.6, "x clearance", "Clearance time with a tow crane pre-positioned at J2"),
            "jam_density_pcu_km_lane": A(140, "PCU/km/lane", "Jam density for queue length"),
            "clearance": {
                "breakdown": A({"median_min": 25, "p90_min": 45}, "min", "SIM tow arrival + removal", sensitivity=0.3),
                "accident": A({"median_min": 45, "p90_min": 90}, "min", "SIM injury response + tow + police formalities", sensitivity=0.3),
            },
            "incident_capacity": A({"1/2": 0.35, "1/3": 0.49, "2/3": 0.17, "0": 0.0}, "share of capacity",
                                   "Capacity remaining with lanes blocked (blocked/total)", source="HCM incident capacity factors"),
            "op_exit_link_m": A(2100, "m", "SIM distance OP exit -> J2"),
        },
        "release": {
            "hold_trigger_op_fill": A(0.90, "share", "Hold NH inflow upstream of OP above this fill"),
            "hold_trigger_spill_min": A(20, "min", "...or when spillback is predicted to reach the OP exit within this time"),
            "steps": A([0.25, 0.5, 1.0], "share of normal inflow", "Phased release steps"),
        },
    }


def main() -> None:
    (OUT / "vector").mkdir(parents=True, exist_ok=True)
    (OUT / "poc").mkdir(parents=True, exist_ok=True)
    # precinct (same tested SIM layout), placed on the Nashik frame
    fc = gss.to_geojson(P, frame=FRAME, skip=("river", "road"), origin=ORIGIN, title="SIM DATA precinct on the Nashik map - illustrative")
    for f in fc["features"]:
        if f["id"] == "ghat_main":
            f["properties"]["name"] = "Ghat A steps (SIM)"
        if f["id"] == "ghat_alt":
            f["properties"]["name"] = "Ghat B steps (SIM)"
        if f["id"] == "bath_main":
            f["properties"]["name"] = "Ghat A bathing area (SIM)"
        if f["id"] == "bath_alt":
            f["properties"]["name"] = "Ghat B bathing area (SIM)"
    (OUT / "vector" / "precinct_sim.geojson").write_text(json.dumps(fc, indent=1))
    ops = mol.build(P, regional=False) + [
        mol.line("rd_south_in", "South approach (inner)", [(470, -800), (470, -378)], lanes=2, speed_kmh=30, capacity_pcu_h=1600, entry=True),
        mol.line("rd_north", "North approach road", [(470, 1100), (470, 4)], entry=True, lanes=2, speed_kmh=40, capacity_pcu_h=1800),
    ] + regional() + [river()] + traffic_cams()
    (OUT / "vector" / "corridor_sim.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "name": "corridor_sim", "description": "SIM DATA: Nashik POC corridor, precinct ops layers, cameras",
         "features": ops}, indent=1))
    (OUT / "poc" / "corridor_sim.json").write_text(json.dumps(corridor(), indent=1))
    (OUT / "site.json").write_text(json.dumps({
        "name": "SIM Nashik POC corridor - Mumbai NH to the ghats",
        "description": ("NTKMA POC scenarios on SIMULATED data: Mumbai NH approach, Outer Parking, MSRTC shuttle route with junctions, "
                        "Inner Parking, pedestrian route, holding areas and ghats. All geometry and values are illustrative SIM DATA "
                        "on the real basemap, not the issued KML / NMC layers; replace them when the data package is issued."),
        "is_synthetic": True, "origin": list(ORIGIN), "basemap": "osm", "create_presets": True,
        "defaults": {"license": "CC0-1.0 (synthetic)", "attribution": "Synthetic SIM DATA (POC)", "is_synthetic": True, "is_surveyed": False},
    }, indent=2))
    print("wrote", OUT)


if __name__ == "__main__":
    main()
