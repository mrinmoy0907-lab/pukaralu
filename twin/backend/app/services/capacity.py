"""UC-02 Ghat and zone capacity planning (FRS v2.3).

Net area = zone − obstructions − water, with the water line from the live gauge-linked water-level layer;
submerged steps are excluded. Each ghat zone is split into a waiting area (flat), usable steps and a bathing
front (water-edge strip). Capacity = waiting × safe density (flat) + step area × safe density (steps) +
bathing front × safe density (bathing front); step area = tread area of dry steps × usable factor.
Throughput / h = bathing-front capacity × 60 ÷ dip time (waiting area not included).
Use % = expected peak ÷ capacity → band-harmonisation table: Green < 70 %, Amber 70–90 %, Orange 90–100 %, Red > 100 %.
"""
from . import waterlevel

DAY_FACTORS = {"normal": 0.45, "parvani": 0.8, "shahi_snan": 1.35}


def band_for_use(world, use):
    b = world.settings.get("use_bands_pct", {"amber": 70, "orange": 90, "red": 100})
    if use > b.get("red", 100):
        return "Red"
    if use >= b.get("orange", 90):
        return "Orange"
    if use >= b.get("amber", 70):
        return "Amber"
    return "Green"


def expected_peak(world, zid, day):
    z = world.d["zones"][zid]
    if z.get("expected_peak", {}).get(day) is not None:
        return z["expected_peak"][day]
    area = z.get("net_area_m2", 0) + z.get("step_area_m2", 0)
    return int(z.get("base_peak", 0.5) * area * DAY_FACTORS.get(day, 1.0))


def zone_capacity(world, zid, safe_density=None, include_steps=True, dip_time=None, day="shahi_snan"):
    s = world.settings
    z = world.d["zones"][zid]
    a = waterlevel.zone_areas(world, zid)
    sd = (safe_density or {}).get(zid) or (safe_density or {}).get(z["type"]) or s["safe_density"].get(z["type"], 2.0)
    sd_steps = (safe_density or {}).get("steps") or s.get("safe_density_steps", 1.8)
    sd_bath = (safe_density or {}).get("bathing_front") or s.get("safe_density_bathing_front", 1.5)
    steps = a["steps_m2"] if include_steps else 0.0
    bath = a["bathing_front_m2"] if include_steps else 0.0
    cap_wait = a["waiting_m2"] * sd
    cap_steps = steps * sd_steps
    cap_bath = bath * sd_bath
    cap = cap_wait + cap_steps + cap_bath
    dt = dip_time or s["dip_time_min"].get(day, 10)
    thr = cap_bath * 60 / dt if bath > 0 else None
    return {"waiting_m2": a["waiting_m2"], "steps_m2": round(steps, 1), "bathing_front_m2": round(bath, 1),
            "submerged_m2": a["submerged_m2"], "submerged_tiers": a["submerged_tiers"],
            "sd_flat": sd, "sd_steps": sd_steps, "sd_bathing": sd_bath, "cap_waiting": int(cap_wait), "cap_steps": int(cap_steps),
            "cap_bathing": int(cap_bath), "capacity": int(cap), "throughput_per_h": int(thr) if thr else None, "dip_time_min": dt,
            "trace": (f"{a['waiting_m2']:.0f} m² × {sd} + {steps:.0f} m² steps × {sd_steps} + {bath:.0f} m² bathing front × {sd_bath}"
                      f" = {cap:.0f} people" + (f" · {a['submerged_tiers']} step tier(s) submerged" if a["submerged_tiers"] else ""))}


def calculate(world, zone_ids=None, day="shahi_snan", safe_density=None, dip_time=None, include_steps=True, footfall=None):
    s = world.settings
    out = []
    for zid, z in world.d["zones"].items():
        if zone_ids and zid not in zone_ids:
            continue
        c = zone_capacity(world, zid, safe_density, include_steps, dip_time, day)
        peak = (footfall or {}).get(zid) or expected_peak(world, zid, day)
        use = peak / c["capacity"] * 100 if c["capacity"] else 0
        out.append({"zone_id": zid, "name": z["name"], "type": z["type"], "aoi": z["aoi"], "gross_area_m2": z.get("gross_area_m2"),
                    "net_area_m2": c["waiting_m2"], "step_area_m2": c["steps_m2"], **c,
                    "safe_density": c["sd_flat"], "safe_density_is_sample": s.get("safe_density_is_sample", True),
                    "expected_peak": int(peak), "use_pct": round(use, 1), "color": band_for_use(world, use)})
    return out


def compare_days(world, zone_ids=None, **kw):
    res = {}
    for day in ("normal", "parvani", "shahi_snan"):
        for r in calculate(world, zone_ids, day=day, **kw):
            res.setdefault(r["zone_id"], {"zone_id": r["zone_id"], "name": r["name"], "capacity": r["capacity"]})
            res[r["zone_id"]][day] = {"expected_peak": r["expected_peak"], "use_pct": r["use_pct"], "color": r["color"]}
    return list(res.values())


def live_use(world, zid):
    """Live % of capacity, computed on the covered area only (P-03)."""
    st = world.zone_state[zid]
    c = zone_capacity(world, zid)
    if not c["capacity"]:
        return None
    return round(st["count"] / c["capacity"] * 100, 1)


def confirm_limits(world, rows, user):
    """Store capacity on zones and draft rule thresholds (P-02) for R8 approval."""
    from ..engine import ops
    changed = []
    for r in rows:
        z = world.d["zones"].get(r["zone_id"])
        if not z:
            continue
        before = z.get("capacity")
        z["capacity"] = r["capacity"]
        z["capacity_confirmed_by"] = user["id"]
        z["capacity_confirmed"] = world.iso()
        world.save("zones", z)
        changed.append(z["id"])
        ops.audit(world, user, "zone.capacity", "zone", z["id"], before, r["capacity"])
    rule = world.d["rules"].get("CR-01")
    if rule:
        rule["draft"] = {"zone_capacity": {r["zone_id"]: r["capacity"] for r in rows}, "by": user["id"], "time": world.iso(),
                         "note": "Capacity confirmed in UC-02 – review zone limits and approve"}
        world.save("rules", rule)
    return {"zones": changed, "draft_rule": "CR-01"}
