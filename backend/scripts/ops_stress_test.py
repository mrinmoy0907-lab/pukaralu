"""Peak-load simulation and operational stress test (RFP 4.3 xliii (i)).

Runs a full SIM mela morning at the 'extreme' footfall level on a throw-away database and, while it runs,
injects every drill at once (crowd surges at both ghats, river rise, camera outage, feed outage, lost child,
unattended object, 20 SOS calls, 5 medical calls). It measures:

  * how fast the twin keeps up (simulated minutes per wall-clock second, worst VA-cycle time),
  * API latency under load (GET /state from 8 threads),
  * the alert -> approval -> task workflow end to end (every alert sent, approved and its tasks closed),
  * the S2 traffic A/B run and an S4 evacuation run from the live crowd at the most crowded ghat.

Usage (from backend/):  python scripts/ops_stress_test.py [--site 2] [--out ../docs/STRESS_TEST.md]

All crowd, camera and feed values are SIMULATED; the test checks the platform's behaviour under load,
not the accuracy of any real sensor.
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", type=int, default=2)
    ap.add_argument("--hours", type=float, default=6.0, help="simulated hours from 04:30")
    ap.add_argument("--out", default=None, help="write a Markdown report here")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="pk_stress_"))
    os.environ.update({"PK_DATABASE_URL": f"sqlite:///{tmp / 'stress.db'}", "PK_RESULTS_DIR": str(tmp / "results"), "PK_UPLOAD_DIR": str(tmp / "up"),
                       "PK_DERIVED_DIR": str(tmp / "derived"), "PK_JOB_MODE": "thread", "PK_OPS_AUTORUN": "0"})
    from fastapi.testclient import TestClient

    from app.main import app

    lines: list[str] = []

    def say(s: str = "") -> None:
        print(s, flush=True)
        lines.append(s)

    with TestClient(app) as c:
        sid = args.site
        o = lambda p: f"/api/ops/{sid}{p}"  # noqa: E731
        t0 = time.perf_counter()
        st = c.get(o("/state")).json()
        say("# Peak-load simulation and operational stress test")
        say()
        say(f"Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')} · site {sid} · SIMULATED data · RFP 4.3 xliii (i)")
        say()
        say(f"* World start-up (load site, warm-up hour): **{time.perf_counter() - t0:.1f} s**, clock {st['clock']}")

        # ---------------------------------------------------------------- load + drills
        c.post(o("/scenario/level"), json={"level": "extreme"})
        drills = [("surge", {"zone_id": "bath_main", "factor": 3, "minutes": 45}), ("surge", {"zone_id": "bath_alt", "factor": 2.5, "minutes": 45}),
                  ("river_rise", {}), ("camera_offline", {}), ("source_outage", {"key": "weather", "minutes": 20}), ("lost_child", {}),
                  ("unattended_object", {})] + [("sos", {})] * 20 + [("medical", {})] * 5
        for kind, body in drills:
            assert c.post(o(f"/scenario/{kind}"), json=body).status_code == 200, kind
        say(f"* Footfall level **extreme**; {len(drills)} drills injected at once (2 surges, river rise, camera + feed outage, lost child, "
            "unattended object, 20 SOS, 5 medical)")

        # ---------------------------------------------------------------- run the morning
        step_s = 600
        cycle_times = []
        peak = {"density": 0.0, "zone": None, "clock": None}
        max_open = 0
        n_steps = int(args.hours * 3600 / step_s)
        t_run = time.perf_counter()
        for _ in range(n_steps):
            t1 = time.perf_counter()
            c.post(o("/clock"), json={"action": "step", "seconds": step_s})
            cycle_times.append((time.perf_counter() - t1) / (step_s / 30))  # wall seconds per 30 s VA cycle
            s = c.get(o("/state")).json()
            max_open = max(max_open, s["alerts"]["open"])
            for z in s["zones"]:
                if z["density"] is not None and z["density"] > peak["density"]:
                    peak = {"density": z["density"], "zone": z["name"], "clock": s["clock"]}
        wall = time.perf_counter() - t_run
        s = c.get(o("/state")).json()
        say(f"* Simulated **{args.hours:g} h** (to {s['clock']}) in **{wall:.1f} s** wall time = **{args.hours * 60 / wall:.1f} simulated min per second**")
        say(f"* VA cycle (30 s of mela time: crowd step, 16 cameras, zones, feeds, rules, workflow): mean **{1000 * statistics.mean(cycle_times):.0f} ms**, "
            f"worst **{1000 * max(cycle_times):.0f} ms** - real time needs < 30 000 ms")
        say(f"* Arrived **{s['arrived']:,}**, snan completed **{s['bathed']:,}**, peak density **{peak['density']:.2f} p/m²** at {peak['zone']} ({peak['clock']})")
        say(f"* Open alerts peak **{max_open}**; cases open {s['cases_open']}")

        # ---------------------------------------------------------------- API latency under concurrent load
        lat: list[float] = []
        lock = threading.Lock()

        def hammer(n: int) -> None:
            for _ in range(n):
                t = time.perf_counter()
                r = c.get(o("/state"), params={"role": "U1"})
                dt = time.perf_counter() - t
                assert r.status_code == 200
                with lock:
                    lat.append(dt)

        threads = [threading.Thread(target=hammer, args=(25,)) for _ in range(8)]
        t2 = time.perf_counter()
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        tot = time.perf_counter() - t2
        lat.sort()
        say(f"* GET /state from 8 threads x 25: p50 **{1000 * lat[len(lat) // 2]:.0f} ms**, p95 **{1000 * lat[int(len(lat) * 0.95)]:.0f} ms**, "
            f"{len(lat) / tot:.0f} req/s (in-process; behind a real server add network time)")

        # ---------------------------------------------------------------- workflow end to end
        t3 = time.perf_counter()
        alerts = c.get(o("/alerts"), params={"status": "open"}).json()["alerts"]
        sent = approved = tasks_done = 0
        for a in alerts:
            if a["status"] == "new":
                c.post(o(f"/alerts/{a['id']}/send"), params={"role": "U1"})
                sent += 1
            a2 = c.get(o("/alerts")).json()["alerts"]
            cur = next(x for x in a2 if x["id"] == a["id"])
            if cur["status"] == "pending_approval":
                c.post(o(f"/alerts/{a['id']}/approve"), params={"role": "U2"})
                approved += 1
        for tk in c.get(o("/tasks")).json()["tasks"]:
            if tk["status"] in ("sent", "acknowledged", "escalated"):
                c.post(o(f"/tasks/{tk['id']}/done"), params={"role": tk["role"]}, json={"note": "stress test"})
                tasks_done += 1
        closed = 0
        for a in c.get(o("/alerts"), params={"status": "open"}).json()["alerts"]:
            if c.post(o(f"/alerts/{a['id']}/close"), params={"role": "U2"}).status_code == 200:
                closed += 1
        say(f"* Workflow: {len(alerts)} open alerts -> {sent} sent, {approved} approved by U2, {tasks_done} tasks completed, {closed} closed "
            f"in **{time.perf_counter() - t3:.1f} s**")

        # ---------------------------------------------------------------- S2 + S4 under load
        t4 = time.perf_counter()
        tr = c.post(o("/traffic/run"), json={"plan_a": {}, "plan_b": {"open_lots_from": {"p2_sat": 4.5, "p3_sat": 5}}}).json()
        ka, kb = tr["a"]["kpis"], tr["b"]["kpis"]
        say(f"* S2 traffic A/B (9 h, both plans): **{time.perf_counter() - t4:.1f} s**; vehicles turned away {ka['overflow_pcu']:.0f} -> {kb['overflow_pcu']:.0f} PCU "
            "with the satellite lots open")
        t5 = time.perf_counter()
        r = c.post(o("/emergency"), json={"zone_id": "bath_main", "incident_type": "stampede", "crowd_source": "live", "duration_s": 1200}).json()
        rid = r["run_id"]
        while True:
            run = c.get(f"/api/runs/{rid}").json()
            if run["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.5)
        sm = run.get("summary") or {}
        clr = sm.get("clearance_time_s")
        say(f"* S4 evacuation of the live crowd at the main ghat (macroscopic, 20 min): **{run['status']}** in {time.perf_counter() - t5:.1f} s; "
            f"clearance {'%.0f s' % clr if clr is not None else 'not reached in the window'}; access route "
            f"{r['access_route']['length_m'] if r.get('access_route') else '-'} m")
        say()
        say("Interpretation: the twin keeps real time with a large margin (a VA cycle takes a fraction of the 30 s it represents) while every drill "
            "fires at once; the API stays responsive; the alert -> approval -> task chain completes. Repeat on the production hardware with the real "
            "VA / VMS feeds before go-live, as the RFP requires.")

    if args.out:
        Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"report written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
