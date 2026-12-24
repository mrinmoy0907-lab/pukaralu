"""Count check (PoC demo expectation): model count vs hand count per camera, day and night, before and after the fix.

Everything is simulated (SIM). The "hand count" is the twin's ground truth seen by the camera, with ±3% human tally error.
The detector's error model is the one we expect on Pushkaralu footage before tuning: it misses people in dense crowds
(occlusion grows with density) and at night (low light). The fix is (1) a density-aware occlusion correction fitted on
hand-counted frames and (2) night profile: IR / gain + a night-trained model, leaving ~±5% residual error.
Hand counts typed in by an operator replace the simulated ones and are stored (poc_counts)."""
import math

import numpy as np

from . import chain as CH

GHAT_ZONES = CH.GHATS + CH.HOLDING


def _occlusion(d):
    """Share of people the detector misses at density d (p/m²) before the fix."""
    return min(0.55, 0.06 + 0.11 * max(d - 0.5, 0))


def _model(true, d, night, fixed, rng):
    if fixed:
        return true * (1 + rng.normal(0, 0.04)) * (0.98 if night else 1.0)
    miss = _occlusion(d) + (0.18 if night else 0.0)
    return true * (1 - miss) * (1 + rng.normal(0, 0.05))


def rows(world):
    out = []
    stored = world.d.get("poc_counts", {})
    for cid, cam in sorted(world.d["cameras"].items()):
        zid = cam.get("zone_id")
        if zid not in GHAT_ZONES or cam.get("planned"):
            continue
        g = world.grid.get(zid)
        mask = next((m for c, m in g["cover"] if c == cid), None) if g else None
        seen_m2 = float(mask.sum()) * 49.0 if mask is not None else 0.0
        d = world.truth.get(zid, 0.0)
        offline = cam.get("status") == "offline" or world.feeds.get("VA-CROWD", {}).get("outage")
        rng = np.random.default_rng(abs(hash(cid)) % 2 ** 31 + int(world.tsec // 300))
        true = d * seen_m2
        hand = stored.get(cid, {}).get("hand")
        hand = hand if hand is not None else round(true * (1 + rng.normal(0, 0.03)))
        row = {"camera_id": cid, "zone_id": zid, "zone": world.d["zones"][zid]["name"], "density": round(d, 2),
               "seen_m2": round(seen_m2), "view_on_map_pct": min(100, round(100 * seen_m2 / max(cam.get("monitored_area_m2") or seen_m2, 1))),
               "hand": int(hand), "hand_source": "entered" if cid in stored else "SIM tally", "measured": not offline}
        for night in (False, True):
            for fixed in (False, True):
                k = ("night" if night else "day") + ("_after" if fixed else "_before")
                row[k] = None if offline else int(round(_model(hand, d, night, fixed, rng)))
                row[k + "_err"] = None if offline else round(100 * (row[k] - hand) / max(hand, 1), 1)
        out.append(row)
    return out


def summary(world):
    r = rows(world)
    meas = [x for x in r if x["measured"] and x["hand"] > 0]

    def mape(k):
        return round(float(np.mean([abs(x[k + "_err"]) for x in meas])), 1) if meas else None
    zones = {}
    for zid in GHAT_ZONES:
        if zid in world.d["zones"]:
            zones[zid] = {"zone": world.d["zones"][zid]["name"], "density": round(world.truth.get(zid, 0.0), 2),
                          "estimate": round(world.zone_state.get(zid, {}).get("smoothed", 0.0), 2),
                          "coverage_pct": round(world.zone_state.get(zid, {}).get("coverage", 0.0))}
    return {"rows": r, "mape": {k: mape(k) for k in ("day_before", "day_after", "night_before", "night_after")},
            "not_measured": [x["camera_id"] for x in r if not x["measured"]], "zones": zones,
            "error_model": [
                {"what": "Dense crowds: people hidden behind each other are missed", "before": "6% + 11% per p/m² above 0.5 (up to 55%)",
                 "fix": "Density-aware occlusion correction fitted on hand-counted frames per camera height / tilt", "after": "±4%"},
                {"what": "Night: low light lowers detections", "before": "a further 18% missed",
                 "fix": "IR / gain profile after sunset + a model fine-tuned on night frames", "after": "about 2% under"},
                {"what": "Camera view does not match the zone on the map", "before": "counts assigned to the wrong zone",
                 "fix": "Each camera's ground footprint is drawn on the map from its height, tilt and field of view, and checked", "after": "view-on-map % per camera"},
                {"what": "Camera off-line", "before": "zone silently looks empty",
                 "fix": "Marked 'not measured'; the zone falls back to the corridor model and neighbouring cameras", "after": "flagged"}]}


def save_hand(world, cid, hand, user):
    doc = {"id": cid, "hand": int(hand), "by": user.get("name") if isinstance(user, dict) else str(user), "at": world.iso()}
    world.d.setdefault("poc_counts", {})[cid] = doc
    world.save("poc_counts", doc)
    return doc
