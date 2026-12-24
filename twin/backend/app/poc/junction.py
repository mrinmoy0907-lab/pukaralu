"""M2 – APSRTC shuttle breakdown / accident at J1 (busy junction on the OP → IP corridor).

Lane-group deterministic queueing every 30 s: arrivals per arm (shuttles from the chain model + local traffic) vs
capacity = saturation flow × open lanes × green split (− rubbernecking next to a blocked lane). A queue longer than
its link spills back to the upstream junction (J0) and then to the OP gate. The traffic-police playbook changes
capacities and demand step by step; each step's effect is shown by re-running without it."""
import copy

import numpy as np

from .registers import v

SAT = v("J01")                     # pcu/h/lane
CYCLE = 120.0
JAM_SPACING = 7.0                  # m per pcu in a standing queue
BUS_PCU = 2.2
CLEAR = {"breakdown": 25.0, "accident": 45.0}
LANES_BLOCKED = {"breakdown": 1, "accident": 2}

ARMS = {  # arm: approach lanes, green split, base local demand (pcu/h), link length to the next junction upstream (m), what lies upstream
    "S": {"name": "NH from OP (towards IP)", "lanes": 3, "g": 0.70, "local": 120, "link_m": None, "upstream": "J0 – OP exit junction"},
    "N": {"name": "NH from IP (returning shuttles)", "lanes": 3, "g": 0.70, "local": 120, "link_m": 3600, "upstream": "J2 – Vijayawada Naka"},
    "E": {"name": "Ambad side road", "lanes": 2, "g": 0.13, "local": 420, "link_m": 650, "upstream": "MIDC junction"},
    "W": {"name": "Pathardi village road", "lanes": 2, "g": 0.13, "local": 380, "link_m": 550, "upstream": "Pathardi chowk"},
}
PLAYBOOK = [  # id, minute after the incident, action, effect, department
    ("P1", 2, "Traffic police at the site: cones + barricade around the bus; open the shoulder as a temporary lane", "+0.6 lane on the blocked arm", "Traffic Police"),
    ("P2", 4, "Signal re-timing until the lanes reopen: NH green split 0.70 → 0.80, side roads 0.13 → 0.08", "more green to the NH arms; reverts after clearance", "Traffic Police (signals)"),
    ("P3", 5, "Close the side-road (W) entry at the junction; divert local traffic", "W demand → 0; +0.04 NH green", "Traffic Police"),
    ("P4", 5, "Green corridor for the tow crane and ambulance via the N-arm shoulder", "clearance time −30%", "Traffic Police + Health (108)"),
    ("P5", 8, "Re-route shuttles round the incident on the chosen detour", "S demand − detour share; load moves to the detour roads", "APSRTC + Traffic Police"),
    ("P6", 10, "Hold inflow upstream of OP (NH VMS) and meter shuttle departures; phased release as the site recovers", "arrivals ≤ capacity at the site; held vehicles released in phases", "Traffic Police + APSRTC"),
]


def run(inc, demand_s_pcu_h, demand_n_pcu_h, link_s_m, op_link_m, active=None, minutes=240, before_min=10):
    """inc: {type, arm, t0_rel (0 = incident time)}. active: {playbook id: minute applied} (None = all at their default minute).
    Returns per-arm series and the key times (minutes from the incident)."""
    typ = inc.get("type", "breakdown")
    arm_b = inc.get("arm", "S")
    blocked = inc.get("lanes", LANES_BLOCKED[typ])
    active = {p[0]: p[1] for p in PLAYBOOK} if active is None else active
    signal = inc.get("signal", True)                    # False: mid-block site – no signal, no side roads
    clear = CLEAR[typ] * (0.7 if "P4" in active else 1.0)
    Q = {a: 0.0 for a in ARMS}
    held = 0.0
    series = []
    spill = {"J0": None, "OP": None}
    recovered = None
    peak = {a: 0.0 for a in ARMS}
    j4_extra = 0.0
    dt = 0.5
    for k in range(int((minutes + before_min) / dt)):
        t = k * dt - before_min                         # minutes from the incident
        on = lambda pid: pid in active and t >= active[pid]
        lanes_lost = blocked if 0 <= t < clear else (max(0, blocked - 1) if clear <= t < clear + 5 and typ == "accident" else 0)
        retime = on("P2") and t < clear + 5                # P2 reverts to the normal plan 5 min after the lanes reopen
        g_ns = 0.70 + (0.10 if retime else 0) + (0.03 if on("P3") else 0) if signal else 1.0
        g_side = 0.13 - (0.05 if retime else 0)
        share = inc.get("detour_share", v("J06"))      # share of shuttles sent round the detour (P5)
        dem = {"S": demand_s_pcu_h * (1 - share if on("P5") else 1.0) + ARMS["S"]["local"], "N": demand_n_pcu_h + ARMS["N"]["local"],
               "E": ARMS["E"]["local"] if signal else 0.0, "W": 0.0 if on("P3") or not signal else ARMS["W"]["local"]}
        j4_extra = demand_s_pcu_h * share if on("P5") else 0.0
        cap = {}
        for a, spec in ARMS.items():
            lanes = spec["lanes"]
            g = g_ns if a in ("S", "N") else g_side
            eff = lanes
            if a == arm_b and lanes_lost:
                eff = lanes - lanes_lost + (0.6 if on("P1") else 0)
                eff *= (1 - v("J03"))                    # rubbernecking next to the blocked lanes
            elif lanes_lost and a in ("S", "N"):
                eff *= (1 - v("J03") / 2)                # opposite carriageway slows too
            cap[a] = SAT * max(eff, 0.2) * g
        # P6: hold vehicles upstream so S arrivals do not exceed what J1 can pass; release the held volume as it recovers
        if on("P6"):
            room = max(0.0, cap["S"] * 0.95 - dem["S"]) if Q["S"] < 20 else 0.0
            want = dem["S"]
            allow = min(want, cap["S"] * 0.95)
            held += (want - allow) * dt / 60
            rel = min(held, room * dt / 60)
            held -= rel
            dem["S"] = allow + rel * 60 / dt
        row = {"t": t, "lanes_lost": lanes_lost, "held": round(held)}
        for a in ARMS:
            Q[a] = max(0.0, Q[a] + (dem[a] - cap[a]) * dt / 60)
            peak[a] = max(peak[a], Q[a])
            length = Q[a] * JAM_SPACING / max(ARMS[a]["lanes"] - (lanes_lost if a == arm_b else 0), 1)
            row[a] = round(Q[a], 1)
            row[a + "_m"] = round(length)
            row[a + "_vc"] = round(dem[a] / max(cap[a], 1), 2)
            row[a + "_delay"] = round(Q[a] / max(cap[a], 1) * 60 + CYCLE * (1 - (g_ns if a in "SN" else g_side)) ** 2 / 2 / 60, 1)
        if spill["J0"] is None and row["S_m"] >= link_s_m and t >= 0:
            spill["J0"] = t
        if spill["OP"] is None and row["S_m"] >= link_s_m + op_link_m and t >= 0:
            spill["OP"] = t
        if recovered is None and t > clear and all(Q[a] < 15 for a in ARMS) and held < 20:
            recovered = t
        row["S_buses"] = round(Q["S"] / BUS_PCU * min(1.0, demand_s_pcu_h / max(demand_s_pcu_h + ARMS["S"]["local"], 1)))
        series.append(row)
    return {"series": series[::2], "clearance_min": round(clear, 1), "spillback_J0_min": spill["J0"], "spillback_OP_min": spill["OP"],
            "recovered_min": recovered, "peak_queue_pcu": {a: round(x) for a, x in peak.items()},
            "peak_queue_m": {a: max(r[a + "_m"] for r in series) for a in ARMS}, "j4_extra_pcu_h": round(j4_extra),
            "held_peak": max(r["held"] for r in series)}


def playbook_effects(inc, ds, dn, link_s, op_link, active):
    """Value of each step: re-run without it (others as applied)."""
    base = run(inc, ds, dn, link_s, op_link, active)
    rows = []
    for pid, minute, action, effect, dept in PLAYBOOK:
        on = pid in active
        alt = dict(active)
        if on:
            alt.pop(pid)
        else:
            alt[pid] = minute
        other = run(inc, ds, dn, link_s, op_link, alt)
        with_, without = (base, other) if on else (other, base)
        rows.append({"id": pid, "minute": active.get(pid, minute), "action": action, "effect": effect, "dept": dept, "applied": on,
                     "peak_S_with": with_["peak_queue_m"]["S"], "peak_S_without": without["peak_queue_m"]["S"],
                     "recovered_with": with_["recovered_min"], "recovered_without": without["recovered_min"],
                     "spill_op_with": with_["spillback_OP_min"], "spill_op_without": without["spillback_OP_min"]})
    return base, rows
