"""Live M1 / M2 scenarios on the M0 baseline: state, coupling to the corridor model, six-stage walkthrough, sensitivity.

DETECT → CONNECT → FORESEE → AI ENGINE → ENABLE → ACT."""
import copy
import logging
import math

import numpy as np

from . import chain as CH, detour as DT, evac, flood, junction as JN, layout as LY
from .m0 import raise_or_clear, plain
from .registers import v, MODELS

log = logging.getLogger("pdt.poc")


def S(world):
    if not hasattr(world, "poc_scn"):
        world.poc_scn = {"m1": None, "m2": None}
    return world.poc_scn


def rel_min(world, start):
    return (world.tsec - start) / 60.0


# ====================================================================================================== M1
def m1_start(world, inputs=None, user="system"):
    inp = copy.deepcopy(flood.DEFAULT_INPUTS)
    inp.update(inputs or {})
    S(world)["m1"] = {"start": world.tsec, "inputs": inp, "truth": dict(inp, rain_factor=1.08, k_factor=0.95), "approved": None,
                      "applied": [], "fc": None, "plan": None, "obs": [], "by": user}
    m1_refresh(world, force=True)
    return S(world)["m1"]


def m1_set_inputs(world, inputs):
    m = S(world)["m1"]
    m["inputs"].update(inputs)
    m["truth"] = dict(m["inputs"], rain_factor=1.08, k_factor=0.95)    # the committee's change is the new reality too
    m1_refresh(world, force=True)
    return m


def m1_observed(world, m):
    """River gauge reading (DETECT): the 'truth' member at the current time ± 3% instrument noise."""
    r = flood.run(m["truth"], horizon_h=8)
    now = rel_min(world, m["start"])
    q = float(np.interp(now, r["t_min"], r["ghats_cusecs"]))
    rng = np.random.default_rng(int(world.tsec) % 99991)
    return q * (1 + rng.normal(0, 0.03))


def m1_refresh(world, force=False):
    m = S(world)["m1"]
    if not m:
        return
    now = rel_min(world, m["start"])
    q_obs = m1_observed(world, m)
    m["obs"].append([round(now, 1), round(q_obs)])
    del m["obs"][:-200]
    if force or world.tick_n % 10 == 0 or m["fc"] is None:
        m["fc"] = flood.forecast(m["inputs"], now, observed_q=q_obs if now > 0 else None)
        m["plan"] = evac.plan(world, m["fc"], now, m["start"])
    # early warning: an occupied step will flood within 90 min (T07)
    soon = []
    for g, d in m["fc"]["ghats"].items():
        for l in d["levels"]:
            if not l["wet_at_start"] and l["t_flood_early"] is not None and 0 <= l["t_flood_early"] - now <= 90:
                soon.append((l["t_flood_early"] - now, g, l["label"]))
    if soon:
        soon.sort()
        mins, g, lab = soon[0]
        last = min((x for x in (m["plan"] or {}).get("ghats", []) if x.get("deadline_rel") is not None), key=lambda x: x["deadline_rel"], default=None)
        tail = f"; last way out at {last['name']} under water in ≈{max(last['deadline_rel'] - now, 0):.0f} min" if last else ""
        raise_or_clear(world, "M1-FLOOD", True, f"Flood forecast: water rising at {world.d['zones'][g]['name']} ({lab} in ≈{mins:.0f} min){tail} – plan evacuation",
                       "Critical" if mins <= 60 else "High", "Disaster Management Cell", world.zone_center(g), zone_id=g)


def m1_approve(world, user):
    """ACT: the commander approves the plan → executed on the corridor at the planned times; departments are told."""
    m = S(world)["m1"]
    p = m["plan"]
    if not p or p.get("evac_start_rel") is None:
        raise ValueError("No evacuation needed in the current forecast")
    missing = [g["name"] for g in p["ghats"] if g.get("people", 0) > 0 and not m.get("routes", {}).get(g["zone_id"])]
    if missing:
        raise ValueError("Choose where pilgrims go from: " + ", ".join(missing))
    m["approved"] = {"by": user.get("name", user.get("id", "user")) if isinstance(user, dict) else str(user), "at_rel": rel_min(world, m["start"]),
                     "plan": copy.deepcopy({k: p[k] for k in ("evac_start_rel", "pause", "switch", "measures", "extra_w", "ghats")}),
                     "routes": dict(m.get("routes", {}))}
    from ..engine import ops
    ops.audit(world, user, "poc.m1.approve", "scenario", "M1", None, {"evac_start_rel": p["evac_start_rel"]})
    for g in p["ghats"]:
        if g["deadline_rel"] is not None:
            dest = world.d["zones"].get(m["routes"].get(g["zone_id"]), {}).get("name")
            raise_or_clear(world, f"M1-EVAC-{g['zone_id']}", True, f"Evacuate {g['name']}" + (f" to {dest}" if dest else "") +
                           f": start at T+{p['evac_start_rel']:.0f} min, clear by T+{g['deadline_rel']:.0f} min ({g['people']:,} people)",
                           "Critical", "Zone in-charge (Police)", world.zone_center(g["zone_id"]), zone_id=g["zone_id"])
    for s_ in p["pause"]:
        raise_or_clear(world, f"M1-{s_['control']}", True, f"{s_['what']} (from T+{s_['at_rel']:.0f} min)", "High", s_["dept"], world.zone_center("Z-GS"))
    return m


def m1_apply(world):
    """Execute an approved plan on the live corridor model as the times come."""
    m = S(world)["m1"]
    if not m or not m["approved"]:
        return
    now = rel_min(world, m["start"])
    ap = m["approved"]["plan"]
    ch = world.poc_chain
    for s_ in ap["pause"]:
        if now >= s_["at_rel"] and s_["control"] not in m["applied"]:
            ch.controls[s_["control"]] = True
            m["applied"].append(s_["control"])
            world.log("poc", "Ghat flood", s_["what"])
    if now >= ap["evac_start_rel"] and "evacuate" not in m["applied"]:
        ch.controls["evacuate"] = {g: True for g in CH.GHATS}
        ch.controls["exit_extra_w"] = ap.get("extra_w", {})
        ch.controls["ghat_closed"] = set(CH.GHATS)
        m["applied"].append("evacuate")
        world.log("poc", "Ghat flood", "Evacuation of the Gowthami riverfront ghats started")


def m1_stop(world):
    m = S(world)["m1"]
    if m:
        ch = world.poc_chain
        for k in ("pause_holding", "pause_ip", "halt_shuttles", "nh_hold"):
            ch.controls[k] = False
        ch.controls["evacuate"], ch.controls["exit_extra_w"], ch.controls["ghat_closed"] = {}, {}, set()
        for a in world.d["alerts"].values():
            if a.get("rule_id", "").startswith("M1-") and a["status"] not in ("Closed", "Resolved", "Dismissed"):
                raise_or_clear(world, a["rule_id"], False, a["title"], a["severity"], a.get("owner_dept"), (a.get("x") or 0, a.get("y") or 0))
    S(world)["m1"] = None


def m1_view(world):
    m = S(world)["m1"]
    if not m:
        return {"active": False, "defaults": flood.DEFAULT_INPUTS, "validation": flood.validate_2026()}
    now = rel_min(world, m["start"])
    fc, p = m["fc"], m["plan"]
    snap = world.poc_chain.snapshot()
    stages = m1_stages(world, m, fc, p, snap, now)
    return plain({"active": True, "now_rel": round(now, 1), "start": world.tsec_to_iso(m["start"]), "inputs": m["inputs"], "forecast": fc,
                  "plan": p, "approved": m["approved"], "applied": m["applied"], "observed": m["obs"], "stages": stages,
                  "levels_geo": flood_tiers(world, fc, now), "validation": flood.validate_2026(), "river": _river(),
                  "river_grid": _river_grid(world, fc), "evac_routes": _evac_options(world, m, p), "cameras": _m1_cameras(world),
                  "alerts": [{"id": a["id"], "title": a["title"], "dept": a.get("owner_dept"), "status": a["status"], "rule": a.get("rule_id")}
                             for a in world.d["alerts"].values() if a.get("rule_id", "").startswith("M1-")]})


def _river_grid(world, fc, cell_m=240.0):
    """Godavari along the Rajamahendravaram bank (Kotilingala → Gowthami) cut into ~400 m cells; per cell the discharge and an indicative depth at each
    forecast step. Water passing a cell reaches the ghats after the remaining share of the routing travel time, so
    Q(cell, t) = Q(ghats, t + lag). Depth from a wide-channel power law calibrated to the ghat rating (indicative between gauges)."""
    import gzip, json, os
    from shapely.geometry import LineString, mapping
    from shapely.ops import substring
    from ..geo import to_xy, to_ll
    fn = os.path.join(os.path.dirname(LY.__file__), "..", "data", "real", "poc_river.json.gz")
    try:
        with gzip.open(fn, "rt", encoding="utf-8") as f:
            rv = json.load(f)
    except Exception:
        return None
    line = LineString([to_xy(x, y) for x, y in rv["centreline"]])
    L = line.length
    from shapely.geometry import shape
    from shapely.ops import unary_union
    from shapely import transform as _tf
    # the actual river surface (OpenStreetMap water areas) – cells are clipped to it so the grid never spills onto the banks
    try:
        water = unary_union([_tf(shape(g), lambda a: np.array([to_xy(x, y) for x, y in a])) for g in rv["water"]]).buffer(0)
    except Exception:
        water = None
    travel = L / 2.0 / 60.0                                    # minutes: flood-wave celerity ≈ 2 m/s along this reach (assumed)
    t = list(fc["t_min"])
    dt = (t[1] - t[0]) if len(t) > 1 else 15
    q = list(fc["ghats_p50"])
    cells, segs, depth, flow = [], [], [], []
    n = max(1, int(L // cell_m))
    from shapely.geometry import Polygon as _P
    taken = _P()
    def normal(sv):                                             # unit normal to the centreline at chainage sv
        a, b2 = line.interpolate(max(0.0, sv - 20)), line.interpolate(min(L, sv + 20))
        dx, dy = b2.x - a.x, b2.y - a.y
        m = max(math.hypot(dx, dy), 1e-9)
        return line.interpolate(sv), (-dy / m, dx / m)
    HALF_W = 6000.0                                               # wider than the river: each cell spans the whole channel, bank to bank
    for i in range(n):
        s0, s1 = i * L / n, (i + 1) * L / n
        seg = substring(line, s0, s1)
        (p0, n0), (p1, n1) = normal(s0), normal(s1)
        box = _P([(p0.x - n0[0] * HALF_W, p0.y - n0[1] * HALF_W), (p0.x + n0[0] * HALF_W, p0.y + n0[1] * HALF_W),
                  (p1.x + n1[0] * HALF_W, p1.y + n1[1] * HALF_W), (p1.x - n1[0] * HALF_W, p1.y - n1[1] * HALF_W)]).buffer(0)
        box = box.union(seg.buffer(160, cap_style=2))            # tight bends: the quad can pinch – keep the old band as well
        poly = box.intersection(water).difference(taken) if water is not None else None
        if poly is None or poly.is_empty or poly.area < 400:
            poly = seg.buffer(18, cap_style=2)                   # no mapped water here: a narrow channel along the centreline
        poly = poly.simplify(2)
        taken = taken.union(poly.buffer(0.5))
        props = {"id": f"R{i + 1:02d}", "km": round(s1 / 1000, 1), "to_ghats_km": round((L - s1) / 1000, 1)}
        cells.append([poly, props])
        gap = (s1 - s0) * 0.06                                   # small gap so the grid reads as cells
        sg = substring(line, s0 + gap, s1 - gap)
        segs.append({"type": "Feature", "geometry": mapping(LineString([to_ll(x, y) for x, y in sg.coords])), "properties": props})
        lag = (L - (s0 + s1) / 2) / L * travel
        k = int(round(lag / dt))
        qq = [q[min(len(q) - 1, j + k)] for j in range(len(t))]
        flow.append([round(x) for x in qq])
        depth.append([round(0.42 * (max(x, 0) / 1000) ** 0.55 + 0.4, 2) for x in qq])
    # water no strip took (behind bends, side channels, islands' far side) joins the cell nearest along the river
    if water is not None:
        rest = water.difference(unary_union([c[0] for c in cells]).buffer(1))
        for piece in getattr(rest, "geoms", [rest]):
            if piece.is_empty or piece.area < 2000:
                continue
            j = min(n - 1, int(line.project(piece.representative_point()) / (L / n)))
            cells[j][0] = cells[j][0].union(piece.buffer(0.6)).buffer(-0.5).simplify(2)
    cells = [{"type": "Feature", "geometry": mapping(_tf(poly, lambda a: np.array([to_ll(x, y) for x, y in a]))), "properties": props}
             for poly, props in cells]
    return {"cells": {"type": "FeatureCollection", "features": cells}, "segs": {"type": "FeatureCollection", "features": segs}, "t": t, "q": flow, "depth": depth,
            "centreline": rv["centreline"], "water": rv["water"], "length_km": round(L / 1000, 1),
            "dam": rv["centreline"][0], "note": "© OpenStreetMap contributors"}


def _m1_cameras(world):
    """Cameras that watch the evacuation: on the Gowthami riverfront ghats, the holding areas and the sector between them (plus any
    camera from the data folder within 250 m). Each with the latest frame address – a live video frame when a feed runs."""
    from ..geo import from_gj
    zs = world.d["zones"]
    want = set(CH.GHATS) | set(CH.HOLDING) | {CH.SECTOR}
    area = None
    for z in want:
        if z in zs:
            g = from_gj(zs[z]["geometry"]).buffer(250)
            area = g if area is None else area.union(g)
    out = []
    for cid, c in world.d["cameras"].items():
        if c.get("planned"):
            continue
        zid = c.get("zone_id")
        if zid not in want and not (area is not None and area.contains(world.cam_xy[cid])):
            continue
        st = world.cam_state.get(cid, {})
        video = c.get("live_source") == "video"
        role = "ghat" if zid in CH.GHATS else "holding" if zid in CH.HOLDING else "route"
        out.append({"id": cid, "name": c.get("name") or cid, "zone_id": zid, "zone": zs.get(zid or "", {}).get("name"), "role": role,
                    "location": [round(x, 6) for x in world.camera_ll(cid)], "online": c.get("status") != "offline",
                    "count": int(st.get("count") or 0), "density": round(float(st.get("density") or 0), 2),
                    "video": video, "frame": f"/api/video/frame/{cid}.jpg" if video else f"/api/cameras/{cid}/snapshot.svg"})
    out.sort(key=lambda x: ({"ghat": 0, "holding": 1, "route": 2}[x["role"]], x["id"]))
    return out


WALK_EVAC_MS = 0.9          # m/s – a dense evacuating crowd on the landward roads


def _evac_options(world, m, p):
    """For every ghat in the plan: each holding area it could go to, ranked by the twin (walk time on the road network,
    room left there, crossings of the flooded river). The commander picks one per ghat – nothing is picked for them."""
    from ..geo import to_ll
    from ..services import routing
    zs = world.d["zones"]
    ch = world.poc_chain
    hold = [h for h in ch.hold_cap if h in zs] or [z for z in zs if z.startswith("HA-S")]
    cache = m.setdefault("opt_cache", {})
    chosen = m.setdefault("routes", {})
    occ = ch.snapshot()["holding"]
    # room left in each holding area after the ghats already sent there
    room = {h: max(0, (occ.get(h, {}).get("capacity", 0) - occ.get(h, {}).get("people", 0))) for h in hold}
    for gi in p["ghats"]:
        h = chosen.get(gi["zone_id"])
        if h in room:
            room[h] -= gi["people"]
    out = []
    for gi in p["ghats"]:
        g = gi["zone_id"]
        gc = world.zone_center(g)
        opts = []
        for h in hold:
            key = f"{g}>{h}"
            if key not in cache:
                r = routing.route(world, gc, world.zone_center(h), "walk")
                if r is None:
                    from shapely.geometry import LineString
                    ln = LineString([gc, world.zone_center(h)])
                    cache[key] = {"coords": [list(to_ll(*gc)), list(to_ll(*world.zone_center(h)))], "dist": round(ln.length * 1.3), "road": False}
                else:
                    cache[key] = {"coords": [[round(x, 6), round(y, 6)] for x, y in r["geometry"]["coordinates"]], "dist": r["distance_m"], "road": True}
            c = cache[key]
            walk = round(c["dist"] / WALK_EVAC_MS / 60, 1)
            free = room[h] + (gi["people"] if chosen.get(g) == h else 0)       # its own people do not count against it
            fits = free >= gi["people"]
            why = [f"{walk:.0f} min walk ({c['dist'] / 1000:.1f} km{'' if c['road'] else ', straight line – no road found'})",
                   f"room for {max(free, 0):,}" + ("" if fits else f" – {gi['people'] - max(free, 0):,} more than it can take")]
            opts.append({"to": h, "to_name": zs[h]["name"], "coords": c["coords"], "distance_m": round(c["dist"]), "walk_min": walk,
                         "free": int(max(free, 0)), "fits": fits, "why": why, "score": walk + (0 if fits else 60)})
        opts.sort(key=lambda o: o["score"])
        for i, o in enumerate(opts):
            o["rank"] = i + 1
            o["label"] = "Suggested" if i == 0 and o["fits"] else f"Option {i + 1}"
        sel = chosen.get(g)
        cur = next((o for o in opts if o["to"] == sel), None)
        out.append({"ghat": g, "name": gi["name"], "people": gi.get("people"), "from_ll": list(to_ll(*gc)), "start_by": gi.get("latest_start_rel"),
                    "clear_min": gi.get("clear_min"), "margin_min": gi.get("margin_min"), "ok": gi.get("ok"), "exit_w": gi.get("exit_w"),
                    "options": opts, "chosen": sel, "to": sel, "to_name": cur["to_name"] if cur else None,
                    "to_ll": cur["coords"][-1] if cur else None, "coords": cur["coords"] if cur else None})
    return out


def m1_choose(world, ghat, to):
    """Commander / zone in-charge picks where a ghat's pilgrims go (one of the holding areas offered)."""
    m = S(world)["m1"]
    if not m:
        raise ValueError("Start the flood scenario first")
    if m.get("approved"):
        raise ValueError("The plan is already approved – stop and restart the scenario to change destinations")
    if ghat not in {g["zone_id"] for g in (m["plan"] or {}).get("ghats", [])}:
        raise ValueError(f"{ghat} is not in the evacuation plan")
    rs = m.setdefault("routes", {})
    if to:
        if to not in world.d["zones"]:
            raise ValueError(f"Unknown holding area {to}")
        rs[ghat] = to
    else:
        rs.pop(ghat, None)
    return m


def _river():
    r = LY.river_ll()
    return [[round(x, 6), round(y, 6)] for x, y in r.coords] if r is not None else []


def flood_tiers(world, fc, now_rel):
    """GeoJSON of the step tiers per ghat with the time each goes under (P50) – for the map."""
    feats = []
    for l in world.d["layers"].values():
        if l["layer"] != "step_tiers" or l["zone_id"] not in fc["ghats"]:
            continue
        lv = next((x for x in fc["ghats"][l["zone_id"]]["levels"] if l["tier"] in (x.get("tiers") or [])), None)
        if lv is None:
            continue
        t = lv["t_flood_min"]
        feats.append({"type": "Feature", "geometry": l["geometry"], "properties": {"zone_id": l["zone_id"], "label": lv["label"], "rl": lv["rl"],
                      "t": t, "wet": lv["wet_at_start"] or (t is not None and t <= now_rel), "early": lv["t_flood_early"]}})
    return {"type": "FeatureCollection", "features": feats}


def m1_stages(world, m, fc, p, snap, now):
    z = world.d["zones"]
    measured = []
    for g in CH.GHATS:
        st = world.zone_state[g]
        measured.append({"zone": z[g]["name"], "density": round(st["smoothed"], 2), "people": st["count"], "coverage": st["coverage"],
                         "status": "not measured" if st["stale"] or st["coverage"] < 5 else ("low confidence" if st.get("low_conf") else "measured"),
                         "flow_dir": st.get("flow_dir"), "reversed": st.get("flow_reversed", False)})
    obs_q = m["obs"][-1][1] if m["obs"] else None
    i_now = int(np.argmin(np.abs(np.array(fc["t_min"]) - now)))
    first = []
    for g, d in fc["ghats"].items():
        for l in d["levels"]:
            if not l["wet_at_start"] and l["t_flood_min"] is not None:
                first.append({"ghat": z[g]["name"], "level": l["label"], "rl": l["rl"], "p50": l["t_flood_min"], "early": l["t_flood_early"], "late": l["t_flood_late"],
                              "depth_max": l["max_depth_m"]})
    first.sort(key=lambda r: r["p50"])
    risk_pts = p.get("risk", []) if p else []
    return {
        "DETECT": {"summary": f"River at the ghats {obs_q:,} cusecs (gauge, SIM) · Gowthami RL {fc['ghats']['Z-GW']['stage_p50'][i_now]} m · crowd on the ghats from {sum(1 for x in measured if x['status'] == 'measured')}/{len(measured)} measured zones",
                   "crowd": measured, "river_cusecs": obs_q, "not_measured": [x["zone"] for x in measured if x["status"] == "not measured"]},
        "CONNECT": {"summary": "As the ghats are cleared the load shifts upstream: holding areas stop releasing, IP fills, shuttles back up at OP, the NH is held by VMS",
                    "peaks": p.get("cascade_peaks") if p else None, "series": (p or {}).get("series", [])[::2]},
        "FORESEE": {"summary": ((f"Water reaches {first[0]['ghat']} – {first[0]['level']} at T+{first[0]['p50']:.0f} min (earliest T+{first[0]['early']:.0f} min); bathers step back. " if first else "No dry level floods within 8 h. ") +
                                (("Last way out under water: " + "; ".join(f"{g['name']} – {g['deadline_level']} at T+{g['deadline_rel']:.0f} min" for g in p["ghats"] if g.get("deadline_rel") is not None)) if p else "")),
                    "levels": first[:12], "peak_cusecs": fc["peak_cusecs"], "peak_t": fc["peak_t_min"], "blue_line": fc["blue_line_cusecs"],
                    "risk_points": risk_pts[:8]},
        "AI ENGINE": {"summary": "SCS-CN runoff + Polavaram level-pool + Muskingum routing + issued stage–discharge tables, 20-member ensemble; evacuation = network flow with Weidmann exits; crowd from CCTV analytics",
                      "models": [x for x in MODELS if x["id"] in ("MC-2", "MC-3", "MC-5")],
                      "false_alarm": "A flood alert needs the ensemble's P90 to reach an occupied level within 90 min and two consecutive forecasts to agree; the forecast is bias-corrected to the gauge every 5 min."},
        "ENABLE": {"summary": (f"Start evacuation at T+{p['evac_start_rel']:.0f} min; {len(p['measures'])} extra measure(s); pause upstream in 4 steps" if p and p.get("evac_start_rel") is not None else "No evacuation needed"),
                   "plan": p},
        "ACT": {"summary": ("Plan approved by " + m["approved"]["by"] + f" at T+{m['approved']['at_rel']:.0f} min; executing" if m["approved"] else "Waiting for the commander to approve the plan"),
                "alerts": [{"id": a["id"], "title": a["title"], "dept": a.get("owner_dept"), "status": a["status"]} for a in world.d["alerts"].values() if a.get("rule_id", "").startswith("M1-")]},
    }


# ====================================================================================================== M2
def _links(world, m=None):
    """Queue room before the queue reaches J0 (m) and then the OP gate (m), from the incident site back along the route."""
    ch = world.poc_chain
    m = m or S(world).get("m2") or {}
    s_inc = (m.get("inc", {}).get("site") or {}).get("s_m", ch.s_j1)
    if s_inc <= ch.s_j0 + 50:                                   # at / before J0: the queue runs straight back to the OP gate
        return max(150.0, s_inc), 0.0
    return max(150.0, s_inc - ch.s_j0), ch.s_j0


JUNCTIONS = ("j0", "j1", "j2")


def site_of(world, lon=None, lat=None, source=None):
    """Snap a point to the main shuttle route; a signalised junction if within 200 m of J0 / J1 / J2, else mid-block."""
    L = LY.layout(world)
    main = L["shuttle_main"]["geom"]
    if lon is None:
        g = L["j1"]["geom"]
        lon, lat = g.x, g.y
    s_m, (slon, slat), off = LY.chainage(main, lon, lat)
    best = None
    for j in JUNCTIONS:
        sj, _, _ = LY.chainage(main, L[j]["geom"].x, L[j]["geom"].y)
        if abs(sj - s_m) <= 200 and (best is None or abs(sj - s_m) < best[1]):
            best = (j, abs(sj - s_m), sj)
    if best:
        name = L[best[0]]["name"].split(" (")[0]
        return {"lon": round(slon, 6), "lat": round(slat, 6), "s_m": round(best[2], 1), "junction": best[0], "name": name, "signal": True,
                "source": source or "map", "off_route_m": round(off)}
    km = s_m / 1000
    return {"lon": round(slon, 6), "lat": round(slat, 6), "s_m": round(s_m, 1), "junction": None, "name": f"NH shuttle route, {km:.1f} km from OP (mid-block)",
            "signal": False, "source": source or "map", "off_route_m": round(off)}


def _demands(world):
    """Shuttle pcu/h through J1 each way: the chain's measured bus flow at J1 (15-min moving average) × PCU."""
    s = world.poc_chain.s
    return s.get("j1_bph_in", 0.0) * JN.BUS_PCU, s.get("j1_bph_out", 0.0) * JN.BUS_PCU


def _retitle(world, a, title):
    """Keep an open task's title in step with the plan (e.g. a different detour was chosen)."""
    if a and a.get("title") != title:
        from ..engine import ops
        a["title"] = title
        ops._hist(world, a, "system", "Updated", title)
        world.save("alerts", a)


def m2_start(world, typ="breakdown", arm="S", user="system", lon=None, lat=None, source=None, bus=None):
    from ..engine import ops
    for a in list(world.d["alerts"].values()):         # tasks of an earlier incident are closed, not reopened
        if a.get("rule_id", "").startswith("M2-") and a["status"] in ops.OPEN_STATES:
            a["status"] = "Closed"
            ops._hist(world, a, "system", "Closed", "Earlier incident")
            world.save("alerts", a)
    ds, dn = _demands(world)
    site = site_of(world, lon, lat, source)
    if bus:
        site["bus"] = bus
    S(world)["m2"] = {"start": world.tsec, "inc": {"type": typ, "arm": arm, "lanes": JN.LANES_BLOCKED[typ], "site": site, "signal": site["signal"]},
                      "active": {}, "ds": ds, "dn": dn, "by": user}
    world.poc_chain.controls["inc_s"] = site["s_m"]
    S(world)["m2"]["detours"] = _detours(world, site, ds)
    raise_or_clear(world, "M2-INCIDENT", True, f"APSRTC shuttle {typ}{' (' + bus + ')' if bus else ''} at {site['name']} – {JN.LANES_BLOCKED[typ]} lane(s) towards IP blocked",
                   "High" if typ == "breakdown" else "Critical", "Traffic Police", _j1_xy(world))
    return S(world)["m2"]


def _detours(world, site, ds):
    """Detour options on the road network, with the share of shuttles each can take beside its own traffic."""
    try:
        opts = DT.options(world, site)
    except Exception:
        log.exception("detour search failed")
        return []
    for o in opts:
        # police give the detour priority (marshals at its junctions), so most of its capacity is free for diverted traffic
        k = 0.8 if o["suits"].startswith("Buses") else 0.35 if "escorted" in o["suits"] else 0.0
        o["share"] = round(min(0.6, k * o["capacity_pcu_h"] / max(ds, 1.0)), 2) if k else 0.0
    return opts


def m2_detour(world, did, user):
    """The commander picks a detour: traffic is diverted on it (playbook P5) and the departments get their tasks."""
    m = S(world)["m2"]
    opt = next((o for o in m.get("detours") or [] if o["id"] == did), None)
    if opt is None:
        raise ValueError("Unknown detour")
    m["detour"] = opt
    m["inc"]["detour_share"] = opt["share"]
    ch = world.poc_chain
    try:
        line = DT.bus_line(world, opt)
        ch.alt_geom = line
        ch.route_len = [ch.route_len[0], LY.length_m(line)]
    except Exception:
        log.exception("detour bus line failed")
    from ..engine import ops
    ops.audit(world, user, "poc.m2.detour", "scenario", did, None, {"divert": opt["divert"]["name"], "rejoin": opt["rejoin"]["name"]})
    title = (f"Divert traffic at {opt['divert']['name']} onto detour {opt['label']} ({opt['roads']}); back on the NH at {opt['rejoin']['name']} – "
             f"barricade, signage and marshals at both points")
    _retitle(world, raise_or_clear(world, "M2-DETOUR", True, title, "High", "Traffic Police", _xy(opt["divert"])), title)
    m2_intervene(world, "P5", opt["share"] > 0, user)
    m.pop("_cache", None)
    return m


def _xy(p):
    from ..geo import to_xy
    return to_xy(p["lon"], p["lat"])


def _j1_xy(world):
    """Incident site (x, y) – J1 when no incident is running."""
    from ..geo import to_xy
    site = ((S(world).get("m2") or {}).get("inc") or {}).get("site")
    if site:
        return to_xy(site["lon"], site["lat"])
    g = LY.layout(world)["j1"]["geom"]
    return to_xy(g.x, g.y)


def m2_intervene(world, pid, on, user):
    m = S(world)["m2"]
    now = rel_min(world, m["start"])
    if on:
        m["active"][pid] = round(max(now, 0), 1)
    else:
        m["active"].pop(pid, None)
    from ..engine import ops
    ops.audit(world, user, "poc.m2.playbook", "scenario", pid, None, {"on": on, "at_min": now})
    m.pop("_cache", None)                              # re-run the junction model with the new playbook
    step = next(p for p in JN.PLAYBOOK if p[0] == pid)
    text = step[2]
    if pid == "P5" and m.get("detour"):
        d = m["detour"]
        text = f"Send {round(d['share'] * 100)}% of shuttles round detour {d['label']} – leave the NH at {d['divert']['name']}, back on it at {d['rejoin']['name']} (+{d['extra_min']:.0f} min)"
    a = raise_or_clear(world, f"M2-{pid}", on, f"Incident playbook {pid}: {text}", "Medium", step[4], _j1_xy(world))
    if on:
        _retitle(world, a, f"Incident playbook {pid}: {text}")
    return m


def m2_model(world, m):
    link_s, op_link = _links(world)
    return JN.playbook_effects(m["inc"], m["ds"], m["dn"], link_s, op_link, m["active"])


def m2_apply(world):
    """Live coupling: J1 delay for shuttles, OP exit blocked by spillback, re-routing share, upstream hold."""
    m = S(world)["m2"]
    ch = world.poc_chain
    if not m:
        return
    now = rel_min(world, m["start"])
    base, _ = m.get("_cache") or (None, None)
    if base is None or world.tick_n % 4 == 0:
        m["_cache"] = m2_model(world, m)
        base = m["_cache"][0]
    row = min(base["series"], key=lambda r: abs(r["t"] - now))
    ch.controls["j1_delay_min"] = row["S_delay"]
    ch.controls["op_exit_blocked"] = bool(base["spillback_OP_min"] is not None and base["spillback_OP_min"] <= now and row["S_m"] >= _links(world)[0] + _links(world)[1])
    ch.controls["alt_share"] = m["inc"].get("detour_share", v("J06")) if "P5" in m["active"] and now >= m["active"]["P5"] else 0.0
    ch.controls["nh_hold"] = bool("P6" in m["active"] and row["lanes_lost"] > 0)
    ch.controls["release_rate"] = 0.08
    if base["recovered_min"] is not None and now >= base["recovered_min"]:
        raise_or_clear(world, "M2-INCIDENT", False, "", "", "", (0, 0))


def m2_recommend(world, m):
    """Greedy search over the playbook: add the step that most improves (no OP spillback, earliest recovery, shortest
    peak queue) until the next step adds little. Steps that need a signal are skipped at a mid-block site."""
    link_s, op_link = _links(world, m)
    signal = m["inc"].get("signal", True)
    act = dict(m["active"])
    cand = [p for p in JN.PLAYBOOK if p[0] not in act and (signal or p[0] not in ("P2", "P3"))
            and (p[0] != "P5" or not m.get("detours") or m.get("detour"))]

    def score(r):
        return (r["spillback_OP_min"] is not None, r["recovered_min"] if r["recovered_min"] is not None else 9999, r["peak_queue_m"]["S"])

    def summ(r):
        return {"peak_m": r["peak_queue_m"]["S"], "spill_op": r["spillback_OP_min"], "spill_j0": r["spillback_J0_min"], "recovered": r["recovered_min"]}
    base = JN.run(m["inc"], m["ds"], m["dn"], link_s, op_link, act)
    cur, last, steps = score(base), base, []
    while cand:
        best = None
        for p in cand:
            a2 = dict(act)
            a2[p[0]] = p[1]
            r = JN.run(m["inc"], m["ds"], m["dn"], link_s, op_link, a2)
            sc = score(r)
            if sc < cur and (best is None or sc < best[1]):
                best = (p, sc, r)
        if not best:
            break
        p, sc, r = best
        if sc[0] == cur[0] and cur[1] - sc[1] < 2 and (cur[2] - sc[2]) < 0.03 * max(cur[2], 1):
            break
        act[p[0]] = p[1]
        cand.remove(p)
        steps.append({"id": p[0], "action": p[2], "dept": p[4], "minute": p[1], **summ(r)})
        cur, last = sc, r
    return {"steps": steps, "now": summ(base), "after": summ(last)}


def m2_stop(world):
    ch = world.poc_chain
    ch.controls.update(j1_delay_min=0.0, op_exit_blocked=False, alt_share=0.0, nh_hold=False, inc_s=None)
    if getattr(ch, "alt_geom", None) is not None:
        ch.alt_geom = None
        ch.route_len = [ch.route_len[0], LY.length_m(LY.layout(world)["shuttle_alt"]["geom"])]
    for a in list(world.d["alerts"].values()):
        if a.get("rule_id", "").startswith("M2-"):
            raise_or_clear(world, a["rule_id"], False, a["title"], a["severity"], a.get("owner_dept"), (0, 0))
    S(world)["m2"] = None


def m2_view(world):
    m = S(world)["m2"]
    if not m:
        return {"active": False, "playbook": [{"id": p[0], "minute": p[1], "action": p[2], "effect": p[3], "dept": p[4]} for p in JN.PLAYBOOK],
                "arms": JN.ARMS}
    now = rel_min(world, m["start"])
    base, effects = m.get("_cache") or m2_model(world, m)
    snap = world.poc_chain.snapshot()
    row = min(base["series"], key=lambda r: abs(r["t"] - now))
    link_s, op_link = _links(world)
    if m.get("detour"):
        d = m["detour"]
        effects = [dict(e, action=f"Re-route {round(d['share'] * 100)}% of shuttles round detour {d['label']} ({d['divert']['name']} → {d['rejoin']['name']}, +{d['extra_min']:.0f} min)") if e["id"] == "P5" else e for e in effects]
    stages = {
        "DETECT": {"summary": f"{m['inc']['type'].title()} at {m['inc']['site']['name']}: {m['inc']['lanes']} of 3 lanes towards IP blocked ({'bus GPS stopped – ' + m['inc']['site']['bus'] if m['inc']['site'].get('bus') else 'CCTV / patrol report'}) · queues now S {row['S_m']} m, N {row['N_m']} m, E {row['E_m']} m, W {row['W_m']} m · OP at {snap['op']['pct']}%",
                   "row": row, "op_pct": snap["op"]["pct"]},
        "CONNECT": {"summary": f"Shuttles held at the site: {snap['shuttle']['held_j1']} · boarding queue at OP {snap['op']['pilgrims_waiting']:,} pilgrims · IP arrivals {snap['flows'].get('ip_arrive_ppm', 0):.0f}/min · " + (f"detour {m['detour']['label']} takes {base['j4_extra_pcu_h']} pcu/h" if m.get("detour") else f"{len(m.get('detours') or [])} detour options found on the road network"),
                    "shuttle": snap["shuttle"]},
        "FORESEE": {"summary": f"Clearance {base['clearance_min']} min; S-arm queue peaks at {base['peak_queue_m']['S']:,} m; spillback to J0 " + (f"at T+{base['spillback_J0_min']:.0f} min" if base["spillback_J0_min"] is not None else "avoided") +
                               ", to the OP gate " + (f"at T+{base['spillback_OP_min']:.0f} min" if base["spillback_OP_min"] is not None else "avoided") +
                               f"; recovered " + (f"at T+{base['recovered_min']:.0f} min" if base["recovered_min"] is not None else "beyond 4 h"),
                    "link_s_m": round(link_s), "op_link_m": round(op_link)},
        "AI ENGINE": {"summary": "Stalled-bus detection from shuttle GPS (AVL: bus stopped off-schedule on the carriageway) and CCTV; lane-group queueing model (input–output) with spillback; playbook effects by counterfactual re-runs",
                      "models": [x for x in MODELS if x["id"] in ("MC-4", "MC-1")]},
        "ENABLE": {"summary": f"{sum(1 for e in effects if e['applied'])} of {len(effects)} playbook steps applied", "playbook": effects},
        "ACT": {"summary": "Each applied step raises a task to its department and is audited",
                "alerts": [{"id": a["id"], "title": a["title"], "dept": a.get("owner_dept"), "status": a["status"], "rule": a.get("rule_id")} for a in world.d["alerts"].values()
                           if a.get("rule_id", "").startswith("M2-") and a.get("created_tsec", 0) >= m["start"]]},
    }
    return plain({"active": True, "now_rel": round(now, 1), "inc": m["inc"], "active_steps": m["active"], "model": base, "effects": effects,
                  "stages": stages, "arms": JN.ARMS, "link_s_m": link_s, "op_link_m": op_link, "recommend": m2_recommend(world, m),
                  "detours": m.get("detours") or [], "detour": (m.get("detour") or {}).get("id")})


# ====================================================================================================== tick + sensitivity
def tick(world):
    sc = S(world)
    if getattr(world, "poc_chain", None) is None:
        return
    if sc["m1"]:
        try:
            m1_refresh(world)
            m1_apply(world)
        except Exception:
            log.exception("M1 tick failed")
    if sc["m2"]:
        try:
            m2_apply(world)
        except Exception:
            log.exception("M2 tick failed")


def sensitivity(world, which="m1"):
    """Q3: which assumption changes the recommended action most? ±20% on each key input, effect on the margin."""
    rows = []
    if which == "m1":
        base_inp = copy.deepcopy((S(world)["m1"] or {}).get("inputs") or flood.DEFAULT_INPUTS)
        plan_people = {g["zone_id"]: g["people"] for g in ((S(world)["m1"] or {}).get("plan") or {}).get("ghats", [])}

        def margin(inp, exit_f=1.0, crowd_f=1.0, tt=None):
            fc = flood.forecast(inp, 0)
            dls = []
            ch = world.poc_chain
            for g in CH.GHATS:
                dl, _ = evac._deadline(fc["ghats"][g], 0)
                if dl is None:
                    continue
                people = plan_people.get(g, ch.s["ghat"][g]) * crowd_f
                cap = ch.gate_w.get(g, 10) * exit_f * v("P02") * 60 * 0.8
                dls.append(dl - (v("E01") + people / cap + 3))
            return min(dls) if dls else 999
        base = margin(base_inp)
        tests = [("Rainfall intensity", lambda f: margin(dict(base_inp, rain_mm_h=base_inp["rain_mm_h"] * f))),
                 ("Dam release (cusecs)", lambda f: margin(dict(base_inp, releases=[dict(r, cusecs=r["cusecs"] * f) for r in base_inp["releases"]]))),
                 ("Dam → Godavari Bridge gauge travel time", lambda f: margin(dict(base_inp, k_factor=f))),
                 ("Curve numbers (wetness)", lambda f: margin(dict(base_inp, cn_shift=(f - 1) * 20))),
                 ("Crowd on the ghats", lambda f: margin(base_inp, crowd_f=f)),
                 ("Exit capacity (1.3 p/m/s)", lambda f: margin(base_inp, exit_f=f))]
        for name, fn in tests:
            lo, hi = fn(0.8), fn(1.2)
            rows.append({"input": name, "low": round(lo - base, 1), "high": round(hi - base, 1), "swing": round(abs(hi - lo), 1)})
        metric = "latest safe evacuation start (min of slack vs. the tightest ghat)"
    else:
        link_s, op_link = _links(world)
        m2 = S(world)["m2"] or {}
        ds, dn = (m2["ds"], m2["dn"]) if "ds" in m2 else _demands(world)
        inc = (S(world)["m2"] or {}).get("inc") or {"type": "breakdown", "arm": "S", "lanes": 1}
        active = (S(world)["m2"] or {}).get("active", {})

        def rec(ds_=ds, sat=1.0, clear=1.0):
            old = JN.SAT, dict(JN.CLEAR)
            JN.SAT = old[0] * sat
            JN.CLEAR = {k: x * clear for k, x in old[1].items()}
            try:
                r = JN.run(inc, ds_, dn, link_s, op_link, active)
            finally:
                JN.SAT, JN.CLEAR = old
            return r["recovered_min"] if r["recovered_min"] is not None else 250
        base = rec()
        for name, fn in (("Shuttle demand through the site", lambda f: rec(ds_=ds * f)), ("Saturation flow", lambda f: rec(sat=f)),
                         ("Clearance time (tow / accident)", lambda f: rec(clear=f))):
            lo, hi = fn(0.8), fn(1.2)
            rows.append({"input": name, "low": round(lo - base, 1), "high": round(hi - base, 1), "swing": round(abs(hi - lo), 1)})
        metric = "minutes until the site has recovered"
    rows.sort(key=lambda r: -r["swing"])
    return plain({"scenario": which, "metric": metric, "base": round(base, 1), "rows": rows})
