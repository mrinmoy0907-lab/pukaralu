# Corridor Digital Twin POC (SIM)

A proof-of-concept layer on top of the Pushkaralu twin for one complete **arrival → ghat corridor**:
NH approach → Outer Parking (OP) → shuttle → Inner Parking (IP) → walk / e-rickshaw → holding areas → ghats → egress.
It runs three scenarios, each walked through six stages
(DETECT → CONNECT → FORESEE → AI ENGINE → ENABLE → ACT):

| | Scenario | What it answers |
|---|---|---|
| **M0** | Baseline bathing day | Counts per node now, time per leg, time to capacity, supply vs demand, ranked bottlenecks, circulation map, peak-hour precinct crowd densities |
| **M1** | Flood + evacuation | Rain + dam releases → discharge at the ghats → flood lines → stage-wise inundation per ghat level (P10/P50/P90) → latest safe evacuation trigger, exits, phasing, crowd pressure → cascade up the chain to the NH and the region |
| **M2** | Junction incident | Stalled bus / accident on an approach: lane-group queues and spillback, clearance ensemble, police playbook, alternate routes, held-and-phased release, IP surge |

**Every value is declared SIM** (seeded, tagged on screen, listed in the registers) unless an issued override is
loaded (see *Issued values* below).

## Where it lives

| Part | Path |
|---|---|
| Site (SIM layout on the corridor) | `data/sites/04_sim_nashik_corridor/` (regenerate: `backend/scripts/make_nashik_site.py`) |
| Assumption Register (all inputs) | `data/sites/04_sim_nashik_corridor/poc/corridor_sim.json` |
| Issued overrides (never committed) | `data/sites/04_sim_nashik_corridor/poc/private/*.json` (git-ignored) |
| Models | `backend/app/poc/` – `chain.py`, `regional.py`, `flood.py`, `evac.py`, `junction.py`, `crowd.py`, `scenarios.py`, `feeds.py`, `docs.py` |
| API | `backend/app/api/poc.py` (`/api/poc/...`) |
| Portal | `frontend/src/poc/` – menu group **Corridor POC** |
| Tests | `backend/tests/test_poc.py` |

## Portal (menu: Corridor POC)

- **POC Overview** – layered access chain, the six stages, regional footfall → two ghat nodes → eight corridors
  (vehicles by class and per lane per direction).
- **Baseline Snan Day (M0)** – run; chain strip with counts at a chosen "now"; Q2–Q4 tables; ranked bottlenecks;
  load, arrival-channel and shuttle supply charts; shuttles on the map at any time; precinct crowd simulation; circulation map.
- **Flood & Evacuation (M1)** – storm, releases (per dam), forecast start, exit gates (open / metered / closed),
  manual trigger; hydrograph with flood lines; ghat section diagram with a time slider and the per-level
  sequence (cumec and cusec); evacuation plan, exit pressure, phasing; cascade table and chart; calibration;
  crowd-simulated evacuation check.
- **Junction Incident (M2)** – arm, lanes, kind, location, time, alternate, playbook steps; queue chart
  (no action vs plan), spill probabilities, playbook table, alternates, knock-on on the chain, IP surge runs.
- **Registers & Evidence** – deliverables (walkthrough note, registers workbook, model card, circulation map),
  ±20 % sensitivity with action flips, synthetic feed register (CSV), Assumption Register, camera count accuracy
  against hand counts (day / night, before / after the low-light fix), camera health, vehicle counts and stalled bus,
  **camera ↔ zone-map alignment** (≥4 point pairs → homography → persons and p/m² per zone in view).

Each scenario page has a **What-if** box (any numeric register value), the crowd-simulation engine choice
(CTM default, JuPedSim if installed) and **ACT → Alerts & SOP**, which raises the scenario's alert with timed
actions in the live twin's approval workflow.

The portal shows the solution only: the backend's access controls (named users, IP allow-list, access log,
purge with deletion certificate – `app/security.py`) are off by default, configured by environment, and have no
front-end screens.

## Models (summary – details in the code docstrings and the generated model card)

| Model | Method | Main inputs |
|---|---|---|
| Regional footfall | Deterministic allocation: pilgrims → channels → nodes → corridors → vehicles → per lane | `regional.*` |
| Corridor chain | 1-min stock-flow, discrete shuttle fleet, Weidmann walk speed, batch holding release, side channels (rail → designated holding, local walk-in, direct-to-ghat, drop-off), e-rickshaws; time-windowed controls | `demand.*`, `op.*`, `shuttle.*`, `ip.*`, `holding.*`, `ghats.*` |
| Precinct crowd | Multi-commodity Cell Transmission Model, Weidmann triangular FD (1.22 p/m/s, 5.4 p/m²); optional JuPedSim CFSM | Chain state at the peak / trigger / surge; precinct geometry |
| Flood | SCS-CN + triangular UH per sub-catchment; per-dam lag-and-route (translation + linear reservoir); base flow; per-ghat rating (cumec or cusec); flood-line crossings; 50-member ensemble | `flood.*`, `ghats.items[].rating / element_rl` |
| Evacuation | Exit capacity = specific flow × width × metering; P50 / P90; deadline = P10 water − margin; latest safe trigger; 10-min corridor phasing; crowd pressure ρ·Var(v) | `evacuation.*`, `flood.safety_margin_min` |
| Junction | Lane-group queueing at 10 s, HCM incident factors, lognormal clearance (Monte-Carlo), Webster, BPR, cumulative playbook, phased release; chain re-run | `junction.*`, `release.*` |
| VA | YOLOX-s, CLAHE + gamma + tiling at night, camera health, homography | uploaded clips, hand counts |

## Issued values

Values from an issued brief or data package go only in `poc/private/*.json` (git-ignored). Files there are
deep-merged over `corridor_sim.json` at load, in name order; results are then tagged **SIM + issued**.
A file may also set `scenario_defaults` (`m0` / `m1` / `m2`) and per-ghat sections:

```json
{"ghats": {"items": [{"id": "ghat_main", "rating_units": "cusec",
  "rating": [[Q1, RL1], [Q2, RL2]],
  "element_rl": {"bath": RL, "lower": RL, "upper": RL, "platform": RL, "plaza": RL, "road": RL}}]}}
```

`PK_POC_PRIVATE=0` ignores the overrides (pure SIM; the tests set it).

## API

| Method | Path | |
|---|---|---|
| GET | `/api/poc/{site}` | registers, feeds, playbook, exits, ghats, defaults, regional flow |
| GET | `/api/poc/{site}/layers` | corridor and precinct GeoJSON |
| POST | `/api/poc/{site}/run/{m0\|m1\|m2}` | body `{input, whatif, crowd, crowd_engine, use_live}` |
| POST | `/api/poc/{site}/sensitivity` | body `{scenario, kpi, delta, paths, limit}` |
| GET | `/api/poc/{site}/buses?clock=HH:MM` | shuttle positions |
| GET | `/api/poc/{site}/feeds[/{key}?format=csv]` | synthetic feed register / series |
| GET | `/api/poc/{site}/circulation.geojson \| .pdf`, `registers.xlsx`, `model-card.pdf`, `walkthrough.pdf` | deliverables |
| POST | `/api/poc/{site}/act` | raise the scenario alert with timed actions |
| GET/POST | `/api/ops/{site}/videos/{vid}/handcounts`, `/accuracy`, `/health`, `/vehicles`, `/calibration`, `GET /ground?frame=` | VA accuracy and alignment |
