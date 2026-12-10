"""M2: shuttle-bus breakdown / accident at a signalised junction on the OP -> IP route.

Deterministic lane-group queueing (10 s steps, average signal capacity ``s x lanes x g/C``):

* the incident blocks lanes on one arm's approach (or exit); the remaining capacity uses the HCM incident capacity factors
  for ``blocked/total`` lanes; a free-left slip lane keeps running unless every lane is blocked;
* clearance time: lognormal from the median / P90 for breakdown or accident (Monte-Carlo, 30 draws by default);
* queue length = queue / (lanes x jam density); spillback to the upstream junction when the queue reaches the link length
  and to the OP exit when it reaches link + OP-exit link;
* the playbook actions (police manual control, Webster retiming, close the cross arm, divert shuttles to an alternate
  route, VMS diversion, hold at OP with phased release, pre-positioned tow) are applied from their start minute and the
  whole incident is re-simulated, so every step shows its effect on queues, spillback and recovery;
* outputs feed the chain model (M0): bus delay at J1 per minute and the window in which buses cannot leave OP.
"""
from __future__ import annotations

import math

import numpy as np

from .config import PocError, v

DT = 10.0  # s
MOVES_TO = {"S": {"T": "N", "L": "W", "R": "E"}, "N": {"T": "S", "L": "E", "R": "W"},
            "W": {"T": "E", "L": "S", "R": "N"}, "E": {"T": "W", "L": "N", "R": "S"}}

PLAYBOOK = [
    {"id": "secure", "label": "Secure the scene; police take manual control of J1", "agency": "Traffic Police", "delay_min": 5,
     "effect": "lost time per phase halved while police direct (manual flushing of the long queue)"},
    {"id": "retime", "label": "Re-time J1 (Webster) for the reduced capacity", "agency": "ICCC (ATCS)", "delay_min": 8,
     "effect": "cycle and greens recomputed from the incident saturation flows"},
    {"id": "close_cross", "label": "Close the cross arms (W/E) to through traffic", "agency": "Traffic Police", "delay_min": 12,
     "effect": "E-W phase removed; its green goes to the N-S through movement"},
    {"id": "divert_shuttles", "label": "Divert shuttles to an alternate route", "agency": "MSRTC / Traffic", "delay_min": 10,
     "effect": "shuttle PCU leave the blocked arm; alternate travel time by BPR"},
    {"id": "vms", "label": "VMS diversion of general traffic upstream (J2)", "agency": "ICCC", "delay_min": 6,
     "effect": "a share of general traffic avoids J1"},
    {"id": "hold_op", "label": "Hold vehicles at OP; phased release after clearance", "agency": "Traffic / OP marshals", "delay_min": 5,
     "effect": "OP share of the arm demand held; released in steps after the lanes reopen"},
    {"id": "tow", "label": "Pre-positioned tow crane dispatched", "agency": "Traffic / MSRTC depot", "delay_min": 0,
     "effect": "clearance time scaled by the pre-positioned factor"},
]


def lognormal_params(median: float, p90: float) -> tuple[float, float]:
    return math.log(median), max(math.log(p90 / median) / 1.2816, 1e-6)


def incident_factor(cfg: dict, blocked: int, lanes: int) -> float:
    tab = v(cfg, "junction.incident_capacity")
    if blocked <= 0:
        return 1.0
    if blocked >= lanes:
        return 0.0
    key = f"{blocked}/{lanes}"
    if key in tab:
        return float(tab[key])
    return max(0.0, (lanes - blocked) / lanes * 0.7)  # fallback: lanes left, with rubber-necking loss


def _groups(cfg: dict) -> list[dict]:
    out = []
    for a in cfg["junction"]["arms"]:
        for g in a["groups"]:
            share = sum(a["turn"].get(m, 0.0) for m in g["moves"])
            out.append({**g, "arm": a["id"], "share": share, "to": [MOVES_TO[a["id"]][m] for m in g["moves"]]})
    return out


def webster(cfg: dict, factors: dict[str, float], demand: dict[str, float], phases: list[dict], lost: float) -> dict:
    """Webster optimum cycle and greens. ``factors``: capacity factor per group; ``demand``: PCU/h per group."""
    s = float(v(cfg, "junction.sat_flow_pcu_h_lane"))
    grp = {g["id"]: g for g in _groups(cfg)}
    ys = {}
    for p in phases:
        y = 0.0
        for gid, g in grp.items():
            if g.get("phase") == p["id"]:
                cap = s * g["lanes"] * factors.get(gid, 1.0)
                y = max(y, demand.get(gid, 0.0) / cap if cap > 0 else 0.0)
        ys[p["id"]] = y
    Y = sum(ys.values())
    L = lost * len(phases)
    c0 = 180.0 if Y >= 0.95 else min(max((1.5 * L + 5) / (1 - Y), 60.0), 180.0)
    g_tot = c0 - L
    greens = {pid: max(g_tot * y / Y if Y > 0 else g_tot / len(phases), 8.0) for pid, y in ys.items()}
    k = g_tot / sum(greens.values())
    return {"cycle_s": round(c0, 1), "greens": {p: round(g * k, 1) for p, g in greens.items()}, "Y": round(Y, 3), "y": ys}


def _bpr(t0: float, vol: float, cap: float) -> float:
    return t0 * (1 + 0.15 * (vol / cap) ** 4)


def alternates(cfg: dict, extra_pcu_h: float) -> list[dict]:
    out = []
    for a in v(cfg, "junction.alternates"):
        t0 = a["extra_km"] / a["free_kmh"] * 60.0
        base = _bpr(t0, a["base_pcu_h"], a["cap_pcu_h"])
        new = _bpr(t0, a["base_pcu_h"] + extra_pcu_h, a["cap_pcu_h"])
        out.append({**a, "vc_before": round(a["base_pcu_h"] / a["cap_pcu_h"], 2), "vc_after": round((a["base_pcu_h"] + extra_pcu_h) / a["cap_pcu_h"], 2),
                    "extra_min_free": round(t0, 1), "extra_min": round(new, 1), "added_delay_min": round(new - base, 1),
                    "junctions_after": [{"id": j["id"], "vc_after": round(j["vc"] + extra_pcu_h / a["cap_pcu_h"], 2)} for j in a["junctions"]]})
    out.sort(key=lambda x: x["extra_min"])
    return out


def simulate(cfg: dict, incident: dict, actions: list[dict] | None = None, *, horizon_min: int = 240, clearance_min: float | None = None) -> dict:
    """``incident``: {arm, lanes_blocked, kind: breakdown|accident, location: approach|exit, start_min (0)}.
    ``actions``: [{id, start_min, (alt), (share)}] from PLAYBOOK."""
    j = cfg["junction"]
    arms = {a["id"]: a for a in j["arms"]}
    if incident["arm"] not in arms:
        raise PocError(f"unknown arm {incident['arm']}")
    actions = {a["id"]: a for a in (actions or [])}
    s = float(v(cfg, "junction.sat_flow_pcu_h_lane"))
    lost = float(v(cfg, "junction.lost_s_phase"))
    jam = float(v(cfg, "junction.jam_density_pcu_km_lane"))
    phases = j["phases"]
    grp = _groups(cfg)
    base_green = {p["id"]: float(p["green_s"]) for p in phases}
    base_cycle = sum(base_green.values()) + lost * len(phases)
    arm = arms[incident["arm"]]
    t_inc = float(incident.get("start_min", 0.0))
    kind = incident.get("kind", "breakdown")
    clr = v(cfg, f"junction.clearance.{kind}")
    if clearance_min is None:
        clearance_min = float(clr["median_min"])
    if "tow" in actions:
        clearance_min *= float(v(cfg, "junction.tow_prepositioned_factor"))
    t_clear = t_inc + clearance_min
    blocked = int(incident.get("lanes_blocked", 1))
    loc = incident.get("location", "approach")
    lanes_ref = arm["lanes_in"] if loc == "approach" else arm["lanes_out"]
    f_inc = incident_factor(cfg, blocked, lanes_ref)
    shuttle = float(v(cfg, "junction.shuttle_pcu_h"))
    vms = float(v(cfg, "junction.vms_divert_share"))
    steps = list(v(cfg, "release.steps"))

    def factor(g: dict, t: float) -> float:
        if not (t_inc <= t < t_clear):
            return 1.0
        if loc == "approach" and g["arm"] == arm["id"]:
            if g.get("slip"):
                return 0.0 if blocked >= lanes_ref else 1.0
            return f_inc
        if loc == "exit" and arm["id"] in g["to"]:
            return f_inc
        return 1.0

    def demand(g: dict, t: float) -> float:
        a = arms[g["arm"]]
        d = a["demand_pcu_h"] * g["share"]
        if "close_cross" in actions and t >= actions["close_cross"]["start_min"] and g["arm"] in ("E", "W") and t < t_clear + 15:
            return 0.0
        if g["arm"] in ("S", "N") and "divert_shuttles" in actions and actions["divert_shuttles"]["start_min"] <= t < t_clear + 10:
            d = max(d - shuttle * g["share"], 0.0)
        if "vms" in actions and actions["vms"]["start_min"] <= t < t_clear + 10 and g["arm"] == arm["id"]:
            d *= 1 - vms
        if "hold_op" in actions and g["arm"] == arm["id"] and a.get("op_share", 0) > 0 and t >= actions["hold_op"]["start_min"]:
            if t < t_clear:
                rel = 0.0
            else:
                k = int((t - t_clear) // 10)
                rel = steps[k] if k < len(steps) else 1.0
            d *= (1 - a["op_share"]) + a["op_share"] * rel
        return d

    def plan(t: float, factors: dict) -> tuple[float, dict]:
        """(cycle, greens) in force at t."""
        if "retime" in actions and actions["retime"]["start_min"] <= t < t_clear + 15:
            ph = [p for p in phases if not ("close_cross" in actions and t >= actions["close_cross"]["start_min"] and p["id"] == "P3")]
            w = webster(cfg, factors, {g["id"]: demand(g, t) for g in grp}, ph, lost)
            g = {p["id"]: 0.0 for p in phases}
            g.update(w["greens"])
            return w["cycle_s"], g
        g = dict(base_green)
        if "close_cross" in actions and actions["close_cross"]["start_min"] <= t < t_clear + 15:
            g["P1"] += g["P3"] + lost
            g["P3"] = 0.0
        return base_cycle, g

    q = {g["id"]: 0.0 for g in grp}
    gs = [g for g in grp if g["arm"] == arm["id"] and not g.get("slip")]
    spare = sum(max(0.95 * s * g["lanes"] * base_green[g["phase"]] / base_cycle - arm["demand_pcu_h"] * g["share"], 0.0) for g in gs)
    spare_share = sum(g["share"] for g in gs) or 1.0
    held_pcu_h = 0.0
    hold_q = 0.0  # vehicles held at OP (PCU)
    series, spill = [], {"upstream_min": None, "op_exit_min": None}
    delay_pcu_h = 0.0
    max_len = {a: 0.0 for a in arms}
    n = int(horizon_min * 60 / DT)
    normal_at = None
    for i in range(n):
        t = i * DT / 60.0
        # held OP vehicles join the arm once the release is complete, using only the spare capacity (95 % of normal)
        drain = spare if (hold_q > 0 and t >= t_clear + 10 * len(steps)) else 0.0
        factors = {g["id"]: factor(g, t) for g in grp}
        cyc, greens = plan(t, factors)
        lost_eff = lost * (0.5 if "secure" in actions and t >= actions["secure"]["start_min"] and t < t_clear + 15 else 1.0)
        for g in grp:
            extra = drain * g["share"] / spare_share if (g["arm"] == arm["id"] and not g.get("slip")) else 0.0
            d = (demand(g, t) + extra) / 3600.0 * DT
            if g.get("slip"):
                cap = g["cap_pcu_h"] / 3600.0 * DT * factors[g["id"]]
            else:
                gr = greens.get(g["phase"], 0.0)
                eff = gr + (lost - lost_eff) if gr > 0 else 0.0  # manual control: lost time recovered as green
                cap = s * g["lanes"] / 3600.0 * DT * factors[g["id"]] * eff / cyc
            q[g["id"]] += d
            out = min(q[g["id"]], cap)
            q[g["id"]] -= out
        if "hold_op" in actions and arm.get("op_share", 0) > 0 and t >= actions["hold_op"]["start_min"]:
            held_rate = arm["demand_pcu_h"] - sum(demand(g, t) for g in grp if g["arm"] == arm["id"])  # PCU/h kept at OP
            hold_q = max(hold_q + (held_rate - drain) / 3600 * DT, 0.0)
        delay_pcu_h += sum(q.values()) * DT / 3600.0
        held_pcu_h += hold_q * DT / 3600.0
        lens = {}
        for a in arms.values():
            qa = sum(q[g["id"]] for g in grp if g["arm"] == a["id"] and not g.get("slip"))
            lens[a["id"]] = qa / (a["lanes_in"] * jam / 1000.0)
            max_len[a["id"]] = max(max_len[a["id"]], lens[a["id"]])
        L = lens[arm["id"]]
        if spill["upstream_min"] is None and L >= arm["link_m"]:
            spill["upstream_min"] = round(t, 1)
        if arm.get("op_share", 0) > 0 and spill["op_exit_min"] is None and L >= arm["link_m"] + float(v(cfg, "junction.op_exit_link_m")):
            spill["op_exit_min"] = round(t, 1)
        if t > t_clear and normal_at is None and all(x < 5 for x in q.values()) and hold_q < 5:
            normal_at = round(t, 1)
        if i % 6 == 0:
            arm_q = {a: round(sum(q[g["id"]] for g in grp if g["arm"] == a)) for a in arms}
            series.append({"min": round(t, 1), "queue": arm_q, "length_m": {a: round(x) for a, x in lens.items()},
                           "cycle_s": round(cyc, 1), "greens": {k: round(x, 1) for k, x in greens.items()},
                           "bus_delay_min": round(_bus_delay(q, grp, arm["id"], s, factors, greens, cyc), 1),
                           "held_at_op": round(hold_q)})
        if normal_at is not None and t > normal_at + 10:
            break
    return {"incident": {**incident, "factor": f_inc, "clearance_min": round(clearance_min, 1), "clear_at_min": round(t_clear, 1)},
            "actions": sorted(actions.values(), key=lambda a: a["start_min"]), "series": series, "spillback": spill,
            "max_queue_m": {a: round(x) for a, x in max_len.items()}, "delay_pcu_h": round(delay_pcu_h, 1), "held_at_op_pcu_h": round(held_pcu_h, 1),
            "normal_at_min": normal_at, "base_cycle_s": base_cycle, "base_greens": base_green}


def _bus_delay(q: dict, grp: list[dict], arm_id: str, s: float, factors: dict, greens: dict, cyc: float) -> float:
    g = next((x for x in grp if x["arm"] == arm_id and "T" in x["moves"]), None)
    if g is None:
        return 0.0
    cap_min = s * g["lanes"] / 60.0 * factors[g["id"]] * greens.get(g["phase"], 0.0) / cyc
    if cap_min <= 0:
        return 60.0
    return min(q[g["id"]] / cap_min + cyc / 120.0, 180.0)


def default_actions(cfg: dict, start_min: float = 0.0, ids: list[str] | None = None, alt: str | None = None) -> list[dict]:
    ids = ids or [p["id"] for p in PLAYBOOK]
    alts = alternates(cfg, float(v(cfg, "junction.shuttle_pcu_h")))
    out = []
    for p in PLAYBOOK:
        if p["id"] in ids:
            a = {"id": p["id"], "start_min": start_min + p["delay_min"]}
            if p["id"] == "divert_shuttles":
                a["alt"] = alt or alts[0]["id"]
            out.append(a)
    return out


def ensemble(cfg: dict, incident: dict, actions: list[dict] | None = None, *, n: int = 30, seed: int = 21) -> dict:
    kind = incident.get("kind", "breakdown")
    clr = v(cfg, f"junction.clearance.{kind}")
    mu, sg = lognormal_params(float(clr["median_min"]), float(clr["p90_min"]))
    rng = np.random.default_rng(seed)
    draws = np.exp(rng.normal(mu, sg, n))
    runs = [simulate(cfg, incident, actions, clearance_min=float(c), horizon_min=360) for c in draws]
    arm = incident["arm"]
    mq = np.array([r["max_queue_m"][arm] for r in runs])
    up = [r["spillback"]["upstream_min"] for r in runs]
    op = [r["spillback"]["op_exit_min"] for r in runs]
    nor = [r["normal_at_min"] for r in runs if r["normal_at_min"] is not None]

    def pct(xs, p):
        xs = sorted(x for x in xs if x is not None)
        return None if not xs else round(float(xs[min(int(p / 100 * len(xs)), len(xs) - 1)]), 1)

    return {"n": n, "seed": seed, "clearance_min": {"p10": round(float(np.percentile(draws, 10)), 1), "p50": round(float(np.median(draws)), 1),
                                                     "p90": round(float(np.percentile(draws, 90)), 1)},
            "max_queue_m": {"p50": round(float(np.median(mq))), "p90": round(float(np.percentile(mq, 90)))},
            "p_spill_upstream": round(sum(x is not None for x in up) / n, 2), "spill_upstream_min_p50": pct(up, 50),
            "p_spill_op_exit": round(sum(x is not None for x in op) / n, 2), "spill_op_exit_min_p50": pct(op, 50),
            "normal_at_min": {"p50": pct(nor, 50), "p90": pct(nor, 90)},
            "delay_pcu_h": {"p50": round(float(np.median([r["delay_pcu_h"] for r in runs])), 1),
                            "p90": round(float(np.percentile([r["delay_pcu_h"] for r in runs], 90)), 1)}}


def playbook(cfg: dict, incident: dict, *, alt: str | None = None) -> dict:
    """Cumulative playbook: each step added in order and re-simulated; ensemble for 'no action' and the full plan."""
    steps, acts = [], []
    base = simulate(cfg, incident, [])
    prev = base
    for p in PLAYBOOK:
        acts = acts + default_actions(cfg, float(incident.get("start_min", 0.0)), [p["id"]], alt)
        r = simulate(cfg, incident, acts)
        arm = incident["arm"]
        steps.append({**p, "start_min": acts[-1]["start_min"], "max_queue_m": r["max_queue_m"][arm], "delay_pcu_h": r["delay_pcu_h"],
                      "spill_upstream_min": r["spillback"]["upstream_min"], "spill_op_exit_min": r["spillback"]["op_exit_min"],
                      "held_at_op_pcu_h": r["held_at_op_pcu_h"], "normal_at_min": r["normal_at_min"], "gain_pcu_h": round(prev["delay_pcu_h"] - r["delay_pcu_h"], 1)})
        prev = r
    return {"no_action": base, "with_plan": prev, "steps": steps, "alternates": alternates(cfg, float(v(cfg, "junction.shuttle_pcu_h"))),
            "ensemble_no_action": ensemble(cfg, incident, []), "ensemble_plan": ensemble(cfg, incident, acts),
            "phases_base": cfg["junction"]["phases"]}


def chain_controls(cfg: dict, run: dict, *, chain_start_min: float) -> dict:
    """J1 bus delay series and OP-exit stall window, in chain minutes (incident minute 0 = ``chain_start_min``)."""
    delay = [(chain_start_min + s["min"], s["bus_delay_min"]) for s in run["series"]]
    items = []
    sp = run["spillback"]["op_exit_min"]
    if sp is not None:
        end = run["normal_at_min"] or run["series"][-1]["min"]
        items.append({"kind": "shuttle_dispatch", "value": 0.0, "start_min": chain_start_min + sp, "end_min": chain_start_min + end})
    return {"j1_delay": delay, "items": items}
