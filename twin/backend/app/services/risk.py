"""UC-11 Commissioner's zone risk score: Σ weight × factor score (0–100); weights from settings."""
from shapely.geometry import Point

from ..geo import from_gj
from . import waterlevel


def band(score, bands):
    """Band-harmonisation table: Green 0–39, Amber 40–59, Orange 60–74, Red 75–100."""
    if score >= bands.get("red", 75):
        return "Red"
    if score >= bands.get("orange", 60):
        return "Orange"
    if score >= bands.get("amber", 40):
        return "Amber"
    return "Green"

SEV_W = {"Critical": 60, "High": 40, "Medium": 20, "Low": 10}
ACTIONS = {
    "density": "Regulate entry at zone gates / open holding area",
    "trend": "Pre-position police & volunteers; prepare diversion option",
    "traffic": "Divert vehicles and protect emergency corridor",
    "weather": "Open shade & water points; PA advisory",
    "river": "Stop bathing at submerged / water-edge steps; rope barricade at the new water line",
    "incidents": "Expedite open alerts in the zone",
    "facility": "Reinforce nearest medical post",
}


def compute(world):
    w = world.settings["risk_weights"]
    total_w = sum(w.values()) or 1
    bands = world.settings["risk_bands"]
    open_alerts = [a for a in world.d["alerts"].values() if a["status"] in ("Detected", "Assigned", "Responding", "Resolved")]
    med_posts = [f for f in world.d["facilities"].values() if f["type"] == "medical_post"]
    for zid, z in world.d["zones"].items():
        st = world.zone_state[zid]
        b = world.bands(zid)
        geom = world.zone_geom[zid]
        f = {}
        f["density"] = min(100.0, st["smoothed"] / b["critical"] * 100)
        f["trend"] = max(0.0, min(100.0, st["trend10"] * 2))
        near = [r for e, r in world.road_ratio.items() if world.edge_line[e].distance(geom) < 250 and world.edges[e]["kind"] != "highway" and e not in world.closures]
        f["traffic"] = (1 - min(near)) * 100 if near else 0.0
        wx = world.weather
        f["weather"] = min(100.0, max(0.0, (wx["heat_index"] - 30) * 8) + wx["rain_mmh"] * 4)
        f["river"] = waterlevel.river_factor(world, zid)      # spatial: only ghats affected at the current gauge reading
        f["incidents"] = min(100.0, sum(SEV_W.get(a["severity"], 10) for a in open_alerts if a.get("zone_id") == zid))
        c = geom.centroid
        mp = min(med_posts, key=lambda m: from_gj(m["geometry"]).distance(c)) if med_posts else None
        f["facility"] = float(mp.get("load_pct", 0)) if mp else 0.0
        score = sum(w.get(k, 0) * v for k, v in f.items()) / total_w
        st["risk"] = round(score, 1)
        st["risk_factors"] = {k: round(v, 1) for k, v in f.items()}
        st["risk_color"] = band(score, bands)


def explain(world, zid):
    st = world.zone_state[zid]
    w = world.settings["risk_weights"]
    tw = sum(w.values()) or 1
    contrib = sorted(((k, round(w.get(k, 0) * v / tw, 1), v) for k, v in st["risk_factors"].items()), key=lambda x: -x[1])
    top = contrib[0][0] if contrib else "density"
    return {"zone_id": zid, "score": st["risk"], "color": st.get("risk_color"),
            "factors": [{"factor": k, "score": v, "contribution": c, "weight_pct": round(w.get(k, 0) / tw * 100, 1)} for k, c, v in contrib],
            "suggested_action": ACTIONS.get(top, "Review zone"), "top_factor": top}
