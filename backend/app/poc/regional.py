"""Regional peak-day footfall layer (the shape of the issued flow logic, SIM numbers):

Snan-seeking pilgrims -> not routed (stay home / emergency) | routed by channel (local walk-in, Sadhugram, train, road)
-> split between the two ghat nodes -> final ghat demand per node, built up by channel (share through parking);
road pilgrims -> eight entry corridors by route share -> vehicles by class (occupancy) -> vehicles per lane per direction.
The POC corridor row is the one marked ``poc``.
"""
from __future__ import annotations

from .config import v


def flow(cfg: dict) -> dict:
    total = float(v(cfg, "regional.snan_pilgrims_day"))
    nr = float(v(cfg, "regional.not_routed_share"))
    ch = v(cfg, "regional.channels")
    ns = v(cfg, "regional.node_share")
    drop = float(v(cfg, "regional.road_dropoff_share"))
    routed = total * (1 - nr)
    channels = {k: routed * s for k, s in ch.items()}
    nodes: dict[str, dict[str, float]] = {}
    for k, n in channels.items():
        for node, sh in ns[k].items():
            d = nodes.setdefault(node, {})
            if k == "road":
                d["road_via_parking"] = d.get("road_via_parking", 0.0) + n * sh * (1 - drop)
                d["dropoff_walk"] = d.get("dropoff_walk", 0.0) + n * sh * drop
            else:
                d[k] = d.get(k, 0.0) + n * sh
    build = []
    for node, d in nodes.items():
        tot = sum(d.values())
        via_parking = d.get("road_via_parking", 0.0) + d.get("train", 0.0) * (1.0 if node == "nashik" else 0.0)
        build.append({"node": node, "total": round(tot), "by_channel": {k: round(x) for k, x in d.items()},
                      "share_through_parking": round(via_parking / tot, 3) if tot else 0.0})
    # corridors (road pilgrims bound for the Nashik node arrive on the eight corridors)
    road_nashik = channels["road"] * ns["road"].get("nashik", 1.0)
    mix = v(cfg, "regional.vehicle_mix")
    occ = v(cfg, "demand.occupancy")
    mean_occ = sum(mix[k] * occ.get(k, 1.0) for k in mix)
    rows = []
    for c in v(cfg, "regional.corridors"):
        ped = road_nashik * c["share"]
        veh = ped / mean_occ
        rows.append({**c, "pilgrims": round(ped), "vehicles": round(veh), **{k: round(veh * s) for k, s in mix.items()},
                     "vehicles_per_lane_dir": round(veh / max(c["lanes"], 1))})
    tot_row = {"pilgrims": sum(r["pilgrims"] for r in rows), "vehicles": sum(r["vehicles"] for r in rows)}
    poc = next((r for r in rows if r.get("poc")), None)
    return {"tag": "SIM", "snan_pilgrims": round(total), "not_routed": round(total * nr), "routed": round(routed),
            "channels": {k: round(x) for k, x in channels.items()}, "nodes": build, "corridors": rows, "corridor_total": tot_row,
            "poc_corridor": poc, "max_load_per_lane": max(rows, key=lambda r: r["vehicles_per_lane_dir"])["name"] if rows else None,
            "chain_link": {"corridor_pilgrims_day_in_chain": float(v(cfg, "demand.corridor_pilgrims_day")),
                           "note": "The M0 chain models the POC corridor's share that reaches the modelled ghat cluster."},
            "rules": ["No private vehicles, taxis or other operators on OP -> IP routes on peak days (MSRTC shuttle only)",
                      "Inside IP: pedestrians, golf carts / e-rickshaws (elderly, differently-abled, VIP), emergency and authorised vehicles",
                      "Rail arrivals: holding area -> pickup; restricted to designated ghats on peak days"]}
