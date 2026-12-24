"""UC-13 Traffic, parking and mobility coordination."""
from shapely.geometry import Point
from shapely.ops import unary_union

from ..geo import gj, from_gj, to_ll
from ..engine import ops
from . import routing


def state(world):
    segs = []
    for eid, r in world.road_ratio.items():
        e = world.edges[eid]
        if e["kind"] == "highway":
            continue
        segs.append({"id": eid, "name": e["name"], "ratio": r, "speed_kmh": round((e.get("free_speed_kmh") or 25) * r, 1),
                     "free_kmh": e.get("free_speed_kmh"), "closed": eid in world.closures, "geometry": gj(world.edge_line[eid])})
    lots = []
    for pid, p in world.d["parking"].items():
        occ = world.parking_occ[pid]
        lots.append({"id": pid, "name": p["name"], "capacity": p["capacity"], "occupied": int(occ),
                     "pct": round(occ / p["capacity"] * 100, 1), "free": int(p["capacity"] - occ), "geometry": p["geometry"]})
    return {"segments": segs, "lots": lots, "congested": [s for s in segs if s["ratio"] < 0.3], "stale": world.feeds["ITMS"]["status"] == "Stale"}


def suggest(world, origin_vms="VMS-02", dest_zone="Z-PE", threshold=0.3):
    v = world.d["vms"][origin_vms]
    o = from_gj(v["geometry"])
    congested = [e for e, r in world.road_ratio.items() if r < threshold]
    dx, dy = world.zone_center(dest_zone)
    base = routing.route(world, (o.x, o.y), (dx, dy), "vehicle")
    alt = routing.route(world, (o.x, o.y), (dx, dy), "vehicle", avoid_edges=congested)
    lots = []
    for pid, p in world.d["parking"].items():
        if world.d["parking"][pid].get("aoi", "AOI-1") != "AOI-1":
            continue
        c = from_gj(p["geometry"]).centroid
        r = routing.route(world, (o.x, o.y), (c.x, c.y), "vehicle", avoid_edges=congested)
        free = p["capacity"] - world.parking_occ[pid]
        if r:
            lots.append({"id": pid, "name": p["name"], "free": int(free), "pct": round(world.parking_occ[pid] / p["capacity"] * 100, 1),
                         "drive_min": r["eta_min"], "route": r["geometry"]})
    reach = [l for l in lots if l["drive_min"] <= 20 and l["pct"] < 90] or lots
    best_lot = max(reach, key=lambda l: l["free"]) if reach else None
    full = [l for l in lots if l["pct"] >= 90]
    return {"origin": origin_vms, "congested_segments": congested,
            "base_route": base and {"geometry": base["geometry"], "eta_min": base["eta_min"], "distance_m": base["distance_m"]},
            "diversion_route": alt and {"geometry": alt["geometry"], "eta_min": alt["eta_min"], "distance_m": alt["distance_m"]},
            "best_lot": best_lot, "full_lots": full, "lots": lots}


def send_diversion(world, origin_vms, dest_zone, user):
    sug = suggest(world, origin_vms, dest_zone)
    msgs = []
    road = ", ".join(sorted({world.edges[e]["name"] for e in sug["congested_segments"]})[:2]) or "the approach road"
    via = "the marked diversion"
    for vid in (origin_vms, "VMS-03"):
        msgs.append(world.outbox("VMS", vid, f"Congestion on {road}. Diversion via {via}.", template="MT-TRAFFIC")["id"])
    if sug["best_lot"]:
        for lot in sug["full_lots"]:
            world.scn.setdefault("parking_redirect", {})[lot["id"]] = sug["best_lot"]["id"]
            msgs.append(world.outbox("VMS", origin_vms, f"{lot['name']} full. Please proceed to {sug['best_lot']['name']}.", template="MT-PARK")["id"])
    msgs.append(world.outbox("app", "Pushkaralu app (drivers)", f"Traffic advisory: congestion on {road}; park at {sug['best_lot']['name'] if sug['best_lot'] else 'nearest lot'}.")["id"])
    c = sug["congested_segments"][0] if sug["congested_segments"] else None
    loc = world.edge_line[c].interpolate(0.5, normalized=True).coords[0] if c else world.zone_center(dest_zone)
    a = ops.create_alert(world, "traffic", f"Traffic diversion active from {world.d['vms'][origin_vms]['name']}", "Medium", None, loc[0], loc[1],
                         rule_id="TR-01", owner_dept="Traffic", playbook="PB-TRAFFIC", extra={"family": "TR-DIV", "target": origin_vms}, user=user["id"])
    ops.acknowledge(world, a["id"], user)
    t = ops.create_task(world, a, "Divert traffic at junction and guide to alternate lot", "Traffic", "Traffic", loc)
    try:
        ops.assign_task(world, t["id"], None, user)
    except ValueError:
        pass
    ops.audit(world, user, "traffic.diversion", "vms", origin_vms, None, {"messages": msgs})
    return {"suggestion": sug, "messages": msgs, "alert": a["id"], "task": t["id"]}
