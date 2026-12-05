# Peak-load simulation and operational stress test

Generated 2026-12-05T13:27:05+00:00 · site 2 · SIMULATED data · RFP 4.3 xliii (i)

* World start-up (load site, warm-up hour): **0.8 s**, clock 05:30:00
* Footfall level **extreme**; 32 drills injected at once (2 surges, river rise, camera + feed outage, lost child, unattended object, 20 SOS, 5 medical)
* Simulated **6 h** (to 11:30:00) in **13.3 s** wall time = **27.1 simulated min per second**
* VA cycle (30 s of mela time: crowd step, 16 cameras, zones, feeds, rules, workflow): mean **18 ms**, worst **25 ms** - real time needs < 30 000 ms
* Arrived **181,513**, snan completed **131,083**, peak density **5.40 p/m²** at Synthetic parking area (08:30:00)
* Open alerts peak **40**; cases open 1
* GET /state from 8 threads x 25: p50 **63 ms**, p95 **80 ms**, 125 req/s (in-process; behind a real server add network time)
* Workflow: 40 open alerts -> 37 sent, 4 approved by U2, 32 tasks completed, 40 closed in **1.6 s**
* S2 traffic A/B (9 h, both plans): **0.3 s**; vehicles turned away 5427 -> 486 PCU with the satellite lots open
* S4 evacuation of the live crowd at the main ghat (macroscopic, 20 min): **completed** in 8.3 s; clearance not reached in the window; access route 571 m

Interpretation: the twin keeps real time with a large margin (a VA cycle takes a fraction of the 30 s it represents) while every drill fires at once; the API stays responsive; the alert -> approval -> task chain completes. Repeat on the production hardware with the real VA / VMS feeds before go-live, as the RFP requires.
