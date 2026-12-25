# Pushkaralu Digital Twin – Web Portal (EoI Proof of Concept)

A working, open-source digital-twin portal for the **Rajamahendravaram–Kovvur Godavari Pushkaralu 2027** PoC, built from the
*Functional & Non-Functional Requirements (FRS/NFR)* and the *10-day Quick-Build plan*.

> Cameras and feeds → placed on the map → turned into density, risk and forecasts → rules raise alerts → each alert becomes a
> task for a named team → the system confirms the area is back to normal → everything is logged for replay.

It covers **AOI-1 Pushkar Ghat / Godavari ghats** and **AOI-2 Kovvur–Gopadhala Ghat**. It implements all 9 shared processes (P-01…P-09),
all 17 use cases (UC-01…UC-17), the camera-integrated AI assistant and the proposed UC-18 voice avatar. It follows the
**FRS v2.3 review updates** and the internal kick-off deck v0.3.3 (see *What changed in v2.3* below). A built-in **simulated-data facility** generates every
live feed in the agreed interface formats, marked **SIM** on screen.

---

## Quick start

| Option | Command | Then open |
|---|---|---|
| Docker (one command) | `docker compose up --build` | http://localhost:8000 |
| Docker + open-source LLM | `docker compose --profile ai up --build` then `docker compose exec ollama ollama pull qwen2.5:3b-instruct` | http://localhost:8000 |
| Local – Mac / Linux (Python 3.11+) | `./run.sh` | http://localhost:8000 |
| Local – Windows (Python 3.11+, no admin, no Node) | double-click `run.bat` | http://localhost:8000 |
| Local dev (hot reload) | `./run.sh --dev` | http://localhost:5173 |

On first start the server builds the twin on the real base and trains the forecast model (~40 s). It then warms up 35 simulated minutes,
so screens open with data.

### Windows laptop (virtual environment, no admin rights)

The web portal ships prebuilt in `frontend/dist`, so **only Python 3.11–3.13 is needed**. Everything installs into
`backend\.venv`; nothing is installed system-wide.

1. Extract the portal ZIP (or the `twin` folder of branch `claude/pushkaralu-digital-twin-gis-q8aacm`), e.g. to `C:\Users\<you>\pushkaralu`.
   Use a short path without spaces if you can; do not run it from inside the ZIP viewer.
2. Double-click `run.bat`. The first run creates `backend\.venv` and downloads the packages (~150 MB, a few minutes). Later runs start in seconds.
3. The browser opens http://localhost:8000. Log in as `operator` / `pushkaralu123`.

Manual steps (same thing, in **Command Prompt**):

```bat
cd C:\Users\<you>\pushkaralu\backend
py -3 -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On a company network, set the proxy first (`set HTTPS_PROXY=http://proxy:port` and `set HTTP_PROXY=…`). In PowerShell,
`Activate.ps1` is often blocked by policy; you do not need it, because the commands above call `.venv\Scripts\python` directly.
Delete `backend\data` to start from a fresh synthetic twin. Databases from older builds are rebuilt automatically.

### Ubuntu (22.04 / 24.04)

```bash
sudo apt install -y python3 python3-venv python3-pip      # once
unzip pushkaralu_twin.zip && cd pushkaralu_twin
./run.sh                                                    # creates backend/.venv, installs, starts on :8000
```

The department data folder is `/data/pushkaralu` when it exists (else the bundled `pushkaralu_data`); set `PDT_INBOX` to use another one.

### Department data, elevation models and 3D models

The survey data shared by GPMA ships with the portal (`backend/app/data/department/`, not in git) and is always read;
the data folder (`D:\pushkaralu`, `/data/pushkaralu` or the bundled `pushkaralu_data`) adds to it. Put a DEM / DTM /
orthophoto GeoTIFF in `terrain/` and meshes (glTF / OBJ) in `models_3d/`: the DEM becomes the terrain under every map and
is chosen under **Layers ▸ 3D ▸ Elevation model** (the global SRTM 30 m stays as fallback). Details in `pushkaralu_data/README.md`.
Reading rasters needs `rasterio` (in `requirements.txt`; pip installs it with GDAL on Windows and Ubuntu).

### Demo users (password `pushkaralu123`)

| User | Role | Lands on |
|---|---|---|
| `commissioner` | R1 Leadership (2FA) | Risk dashboard |
| `operator` | R2 Control-room operator | Live Monitor |
| `zonein` | R3 Zone in-charge (approves diversions) | Live Monitor |
| `health`, `traffic`, `municipal` | R4 Department officers | Alerts & Tasks (own department only) |
| field teams | R5 – open **/field** on a phone, pick a team, OTP | Field view |
| `helpdesk` | R6 Help desk | Missing persons |
| `planner` | R7 Planner / GIS analyst | Planning workbench |
| `admin` | R8 Administrator (2FA) | Everything |

The OTP for 2FA logins is "sent" to the message outbox (SIM SMS) and shown on screen for the demo.

---


## Video analytics: Simulated · Local models · Pro model

Every camera analytic (crowd count, vehicles, weapons, women safety, loitering …) from all three systems is shown together on
**Video Analytics → VA Overview**, with a system and an analytic drop-down. *Simulated* is the built-in simulator, *Local models* are
the on-premise video models, *Pro model* is the external camera-analytics server set up below.

### Pro model set-up

The portal receives the Pro model's video-analytics alerts and runs them through the same twin as the simulated data.
Without any Pro model settings the app runs as before (SIM data) and the **Pro Model** page shows "Not set up".

1. **Camera list:** put the department camera Excel (same layout as `CCTV_Location_coordinates_58.xlsx`; 3 demo rows now, 58 later) in
   `pushkaralu_data/cameras/`. Optional columns *Pro model Camera ID* / *Camera IP* make the match exact.
2. **Pro model address and keys (server only, never in the UI):** environment variables, or
   `cd backend && .venv/bin/python -m app.services.metafusion base_url=https://<ip>:<port> api_key=<key> enabled=live`

   | Variable | Meaning |
   |---|---|
   | `MF_BASE_URL` | Pro model platform address (IP or host, with scheme and port) |
   | `MF_API_KEY` | Pro model API key (Camera API, registration, evidence) |
   | `MF_ENABLED` | `off` · `dry-run` (default: receive alerts, never register) · `live` |
   | `MF_INTERNAL_IP` / `MF_PORT` | **default set-up – Pro model on the same server:** webhook `http://<internal IP>:<port>/api/metafusion/alerts`, token `http://<internal IP>:<port>/api/auth/token`. Blank IP → detected; blank port → `PDT_PORT` / `PORT` / 8000 |
   | `MF_PUBLIC_URL` | only if Pro model reaches us at another address, e.g. `https://<portal>` |
   | `MF_PUSH_URL` | full webhook URL, only if it differs from `MF_PUBLIC_URL` + `/api/metafusion/alerts` (e.g. a gateway) |
   | `MF_SVC_USER` / `MF_SVC_PASSWORD` | service account Pro model uses at `/api/auth/token` |
   | `MF_ALLOWED_IPS` | optional source-IP allow-list (comma separated) |
   | `MF_TLS_VERIFY` | `true` / `false` / path to a CA bundle |
   | `MF_AUTO_REGISTER` | `true` (default): register linked cameras and tasks by itself as soon as the server answers |
3. **Automatic registration.** With `MF_ENABLED=live`, every linked camera is registered with these tasks as soon as the
   Pro model server answers (retried every 5 min while it is unreachable; registered again only when cameras, tasks or webhook change):

   | Task | Task id |
   |---|---|
   | Crowd Estimation | `659baefa98110e3a0071bda6` |
   | Crowd Count | `65d7465dfa080ceb48b6440a` |
   | Intruder Alert | `659baefa98110e3a0071bda9` |
   | Loitering | `664304ad5a47efb23244ab6e` |
   | Queue Management | `66d188490fe484f60a379c47` |
   | Person Attribute | `6729cb3918398cbb5b349b7c` |
   | Vehicle Attribute | `6729cb3918398cbb5b349b7d` |
   | Water Level Detection | `6826d01735a2dfa1ba2bfeb7` |
   | Traffic Congestion | `6a01b88bc3fbb5692b26c573` |
   | Edge Crossing | `6ad1cee5415bd7aa2bf1073a` |

   To check or change: sign in as `admin` → **Video Analytics → Pro Model** → *Cameras* (confirm links) → *Set-up* (tasks, *Register*).
4. **No Pro model server yet?** `python3 tools/mf_mock.py --port 9100 --key demo-key`, then start the portal with
   `MF_BASE_URL=http://127.0.0.1:9100 MF_API_KEY=demo-key MF_ENABLED=live MF_INTERNAL_IP=127.0.0.1 MF_SVC_USER=prouser MF_SVC_PASSWORD=<any>`.
   A saved Pro model alert export (JSON) can also be replayed from the *Replay* tab.

Details, data model and open questions: `docs/Metafusion_Integration_Plan.md` (vendor integration plan).

## Real data: just drop it in the data folders

Put map layers (KML / KMZ / Shapefile / GeoJSON / GeoPackage), camera lists (Excel / CSV with latitude / longitude), CCTV videos and VA counts into the sub-folders of `pushkaralu_data/` – the portal reads, converts and uses them (every map's Layers menu, CCTV Videos, crowd density). See [pushkaralu_data/README.md](pushkaralu_data/README.md).

**Department folder as it is – `D:\pushkaralu`.** When `D:\pushkaralu` exists, `run.bat` loads it directly; no need to rearrange
anything. Every file is sorted by what it is: CCTV videos (camera = sub-folder or file name), Excel / CSV with camera
names and coordinates (camera lists, placed on the map and matched to the videos), SHP / KMZ / KML / GeoJSON (map layers,
grouped by what their folder and file names say – roads, parking, ghats, boundaries, flood, utilities …), VA count CSVs,
other tables (rows with coordinates appear on the map) and documents. Nothing is written into that folder; converted copies
go to `backend/data/inbox_cache`. The folder is watched: files added later load by themselves. Another location:
`set PDT_INBOX=E:\some\folder` before `run.bat`.

## Offline demo for UI / UX testing

[`demo/Pushkaralu-Twin-Demo.html`](demo/Pushkaralu-Twin-Demo.html) is the portal in one HTML file (about 2.5 MB): double-click
to open, no server or installation. See [demo/README.md](demo/README.md).

## Demo script (simulated data)

Use **🎬 Scenarios** in the top bar to inject events. Use the speed selector or **⏩** to run the Mela clock faster
(one tick = one 30 s VA cycle).

1. **UC-06 Peak-day overcrowding (7 steps)**: as `operator`, open Scenarios and pick *Crowd surge at Pushkar Ghat*.
   - CR-02 *fast rise* fires, then CR-01 when the density reaches the High band. The alert shows on the map and in the list, with a sound.
   - Open the alert to see the heatmap, the forecast (+30/60/90 min with range and "critical in N min") and the playbook.
   - Click **Simulate**: options A/B/C are projected 30 min ahead with peak density and time to normal.
   - **Approve C** (alternate route to Kotilingala Ghat): it waits for R3. Sign in as `zonein` and click **Approve (R3)**.
     Gate G-02 is regulated, routing avoids Pushkar Ghat, and VMS / PA / app messages go out.
   - Click **Assign nearest (all tasks)**: nearest teams are chosen by route time and move on the map.
   - The alert goes Responding → Resolved → auto-**Closed** once the zone stays Normal for 15 min. R3 then ends the diversion.
   - If R3 does not answer within 3 min and the zone is Critical, the operator gets **Emergency override** (logged).
2. **UC-08 Medical**: inject *Person fall at water edge*. The alert is raised one severity higher at the water edge.
   Then **Confirm**, **Assign nearest** (medical team plus 108 ambulance by drive + walk time) and **Activate corridor** (3 m restricted corridor plus a PA message).
3. **UC-07 Missing child**: as `helpdesk`, click **+ New case**, pin the last-seen point and enter clothing (e.g. *yellow frock*).
   - **Search cameras** (500 m / 60 min), then confirm or reject matches. The trail, walk-time search area and next likely cameras appear.
   - **Alert nearest QRT**, then **Reunited**: the case closes and the photo is deleted.
   - The AI assistant can also *"Find a child wearing a yellow frock"*.
4. **UC-09 Kovvur**: inject *Darshan queue overflow*. Segments go red, wait time (Little's law) rises, the Q-01 overflow alert fires,
   and you can open holding lane H-K1 or block / clear corridors.
5. **UC-10 Calendar**: the Maha Pushkara Snanam restrictions trigger automatically at T−3 h (closures, SMS, VMS).
   Sobha Yatra processions move with ETAs. Use **Test trigger**, **Confirm** and **Release**.
6. **UC-11 Risk dashboard** (`commissioner`): a 3D risk map. Click a zone to see factor contributions, trend, suggested action and **Assign**.
7. **UC-12 Camera alerts**: random VA events (falls, women safety, loitering, abandoned object, watch-list, vehicle) are placed on the map,
   de-duplicated within 60 s and routed by event type to the right department.
8. **UC-13 Traffic**: inject *Congestion on Innespeta Road*. You get a suggested diversion avoiding congested segments plus the best lot.
   **Send diversion** pushes VMS / app messages and a Traffic Police task.
9. **P-06 Feeds**: simulate a *VA crowd feed outage*. Zones turn grey / "stale" everywhere and the admin is e-mailed.
10. **Planning (UC-01…UC-05, P-01)** as `planner`:
    - draw a zone (snapping, overlap check, owner required), then recalculate net area;
    - capacity table and day comparison, then **Confirm limits** (R3) drafts CR-01;
    - camera viewsheds and blind spots: place planned cameras, get suggestions and a drone patrol route;
    - PA audibility: change the crowd-noise level, find gaps, suggest speaker spots;
    - site suitability with weight sliders, exclusions and top-N sites, then **Publish as Planned**;
    - crowd simulation A/B, then **Drill** (plays the scenario on the Live Monitor), with JuPedSim / Vadere package export and import.
11. **Post-Mela (UC-14…UC-17)**:
    - replay with incident marks, department SLA table and **Export PDF**;
    - decommissioning (Remove / Reuse / Retain, restoration with photo);
    - reuse package build and re-import into a clean environment;
    - environmental thematic maps and trends with CSV / PDF export.
12. **AI assistant** (🤖 on the Live Monitor or the AI Assistant page):
    - *"How crowded is Pushkar Ghat Gate 2 now?"* answers with proof cards (frames, data, time) and map highlights;
    - *"Who is the man in red?"* is refused, because the assistant never identifies people;
    - SOP questions, 30-min summaries and nearest-resource questions also work;
    - *"Where are 4–5 people together for more than 15 minutes?"* lists the small groups that have stayed in one place on the priority cameras (from detected positions with video analytics, a seeded SIM schedule otherwise);
    - *"Find a person in a black shirt and blue jeans"* searches the clothing read from the priority cameras every 30 s (colour + garment, bag, cap) – a description match, never identification;
    - *"Forecast for the next 2 hours"* gives the zones expected to reach High / Critical, the simulated peaks and the scheduled events;
    - *"Any weapon seen in the last hour?"*, *"kahin hathiyar dikha?"*, *"Is there a traffic jam?"*, *"vehicles per minute"*,
      *"any woman in danger?"*, *"anyone loitering near Pushkar Ghat?"*, *"any unattended bag?"*, *"did anyone fall?"* answer from the
      video-analytics detections (VA webhook, live video or SIM) with the camera, time and alert;
    - any other question is searched across everything the feeds gave (scene descriptions, detections, alerts) and is answered with
      what matches plus the situation now (busiest zones, open alerts, detections, weather) – never a dead end;
    - drafts (alert / case) need operator confirmation.

---

## POC scenarios – NH-16 (Vijayawada) → Gowthami riverfront corridor (v2.6)

The department's POC brief is covered end to end, on simulated data (every feed tagged **SIM**). New menu group **POC Scenarios**:

| Page | What it shows |
|---|---|
| **M0 · Baseline Snanam Day** | The whole access chain NH → Outer Parking → APSRTC shuttle (1,800 buses, each simulated) → Inner Parking → walking corridor → holding areas S1–S3 → Saraswathi Ghat / Ayyappa Ghat / Gowthami Ghat ghats → egress. Live answers to the five baseline questions, circulation map with flow arrows and buses, click a zone for trend + next 3 h, ranked bottlenecks, time to fill, safe capacity per walking cell. |
| **M1 · Ghat Flood & Evacuation** | Rainfall + Polavaram release → SCS-CN runoff, unit hydrograph, level-pool dam, Muskingum routing (2.3 h), issued Gowthami / Saraswathi stage–discharge tables, 20-run ensemble (P10/P50/P90). Which step / platform / road floods and when; the 60-minute evacuation plan (latest start, extra exits, contraflow), upstream pauses (holding → IP → shuttles → NH), approval → tasks per department → executed on the live twin. River grid clipped to the mapped river surface; cameras on the ghats, holding areas and routes are on the map – click one to watch its feed during the evacuation. Inputs editable live; sensitivity tornado. Calibrated on the 23–26 Jul 2026 flood. |
| **M2 · Shuttle Incident at J1** | Breakdown / accident at Pathardi Phata: lanes lost, queue per arm, spillback to J0 and the OP gate, recovery; traffic-police playbook P1–P6 with what each step saves; alternate-route load at J4; T+0 / T+15 / T+45. |
| **Registers & Models** | Assumption Register (every capacity, threshold, LoS band, rate with justification), Synthetic Data Register (logic, range, seed), model cards, demo-day protocol and probe questions. |
| **Count Check** | Model vs hand count per camera, day / night, before / after the fix; camera views vs the zone map; people per m² per zone. |
| **POC Explainer** | The explainer document (also in `docs/POC_Explainer.html`; regenerate with `cd backend && .venv/bin/python -m app.poc.explainer ../docs/POC_Explainer.html`). |

Both scenarios are walked through the six stages DETECT → CONNECT → FORESEE → AI ENGINE → ENABLE → ACT on their pages. The corridor layout is indicative until the issued KML is imported (`POST /api/poc/layout/kml`). Code: `backend/app/poc/`, API `backend/app/api/poc.py`, pages `frontend/src/pages/poc/`.

---

## Video-analytics models – what the cameras detect (v2.7)

**Administration ▸ Video Analytics** lists each analytic with its model, training data, alert and department, and how many
detections came in the last hour; below it the detections and the vehicle counts per road camera (API `GET /api/va/analytics`).

| Analytic | Model | Trained / tuned on | Alert |
|---|---|---|---|
| People count, crowd density | person detector (YOLOX-S / YOLOv8 class) + density-map counting (CSRNet class) for dense scenes | COCO person, CrowdHuman, Pushkaralu ghat footage | CR-01…CR-05 |
| Loitering | detector + tracker (ByteTrack class), dwell time per track | rule on tracks (`loiter_min`, default 10) | EV-03 |
| Woman in distress | detector + tracker + attribute model (gender, age band) + pose (SOS gesture); encirclement, chasing, lone woman at night | PA-100K / PETA, COCO keypoints, staged SOS clips | EV-02 |
| Traffic jam | vehicle detector + tracker, speed and queue in the road region (`jam_vehicles` 8, `jam_speed_kmh` 5) | UA-DETRAC, IDD | EV-09 (Traffic Police) |
| Vehicle count | vehicle detector with Indian classes (car, 2-wheeler, auto, bus, truck) + counting | IDD + COCO; auto-rickshaw by fine-tuning | – |
| Weapon | weapon detector (gun, pistol, rifle, knife, sword, axe) with **religious-item classes** | open weapon sets + hard negatives from Pushkaralu / procession footage | EV-08 (Police QRT, Critical) |
| Fall, abandoned object, vehicle in pedestrian zone, watch-list | detector + pose / tracker / zone rules; vendor face engine (restricted, never names) | COCO, staged clips | EV-01, EV-04, EV-06, EV-05 |

**Models used on live video (downloaded once into `backend/data/models`, ~185 MB; copy them there on a blocked network):**

| File | Model | Source / licence | Checked here |
|---|---|---|---|
| `yolox_s.onnx` | YOLOX-S, COCO (person, vehicles, knife, bags) | Megvii, Apache-2.0 | – |
| `weapon.onnx` + `weapon.names` | YOLOv8s fine-tuned on ≈31.6k images: Pistol / Rifle / Knife | [WeaponShield-AI](https://github.com/Halok600/WeaponShield-AI), MIT; datasets CC BY 4.0 | [OD-WeaponDetection](https://github.com/ari-dasci/OD-WeaponDetection) pictures at threshold 0.6: pistol 80/80, knife 49/50, 4 false hits in 80 look-alikes (camera, scissors) |
| `face_deploy.prototxt` + `face_ssd.caffemodel` | ResNet-10 SSD face detector | OpenCV samples, BSD | – |
| `fairface.onnx` | FairFace ResNet-34: gender + age band from the face crop (race output is not used) | [fairface-onnx](https://github.com/yakhyo/fairface-onnx), MIT; FairFace dataset CC BY 4.0, balanced incl. Indian faces | 7 / 8 sample portraits right |

How they are used: a weapon must be seen on 2 analysed frames in a row; gender is a vote over several frames per tracked
person and is read only where a face is at least ~15 px – otherwise the women-safety cue stays neutral ("person encircled –
check"). With gender read: *lone woman at night* (nobody within 8 m for 1 min, 21:00–05:00), *woman encircled by a group of
men*, *woman being chased*, *woman followed for 3 min* (a man 1–4 m behind her). An SOS hand gesture needs a pose model and is
not in this build. Check the models on your own Pushkaralu pictures with `python tools/va_eval.py <folder>` (sub-folders such as
`pistol/`, `trishul/`, `female/`, `other/`) before relying on them; tune the threshold if needed.

**Religious items are never weapons.** Trishul, gada, chakra, danda, chimta, shankh, dhwaja and other items carried by
pilgrims and devotees are classes of their own in the weapon model. A detection of one – or a weapon box overlapping one – is
logged as *"religious item, not a weapon"* and raises no alert; a sword inside an Sobha Yatra procession on its route is logged only.
The pistol / rifle / knife model has no trishul class and could read a trishul's shaft as a rifle or its prongs as a knife, so a
long upright pole taller than the people around it (how a trishul, danda or dhwaja is carried) is relabelled *staff-like
religious item* and only logged. For production, fine-tune the weapon model with trishul / gada / danda / chimta pictures from
Pushkaralu footage as their own classes (hard negatives); the portal already treats those class names as religious.

**Where detections come from.** The VA webhook (`POST /api/ingest/va`) takes the agreed schema or the VA vendor's own alert
format (`eventType`, `cameraId`, `objectLabel`, `lat`/`lng` …; camera addresses and images are dropped, names never stored).
Live video (below) runs the same analytics on each analysed frame: COCO vehicles and knife from YOLOX, person tracks for
loitering / encirclement / chasing, bags left alone, and an optional custom weapon model (`backend/data/models/weapon.onnx` +
`weapon.names`, YOLOv8 export) whose religious-item classes suppress overlapping weapon boxes. The simulator produces the same
events (SIM) on the twin cameras and vehicle counts on the road cameras; *Inject* has `weapon`, `religious_item`,
`traffic_jam`, `women_safety`, `loitering` …

## Live video analytics, whole-area density and queue management (v2.5)

**Department recordings loop from system start.** Every recording (from `video_feeds/` or the data folder's videos, all
of them by default – `PDT_AUTO_VIDEO_FEEDS`, 0 = off) starts at T0, the moment the system starts, and loops at its own length:
an 11 s clip, a 2 min clip, a 1 h and a 3 h recording all keep playing side by side. The frame analysed is the one "on air"
(time since T0 modulo the clip length), so people count, density, vehicles, loitering, women-safety cues, weapons and bags keep
updating. With many recordings the analysis interval grows with the load (≈ 0.25 s CPU per frame; `PDT_VA_WORKERS`), so every
clip keeps updating. Administration ▸ Video Analytics shows each clip's position (e.g. `1:23 / 2:00 · loop 5`); the assistant
answers *"which recordings are playing and how many people?"*.

**Real video in.** Put a video (or an RTSP / HTTP stream address) in `video_feeds/` with a camera file of the
same name (position, mount height, direction, tilt, field of view), or use **Administration ▸ Video Analytics ▸
Add video feed** and click the camera position on the map. See `video_feeds/README.md` for the file format.

* Every 2 s the current frame is analysed (files play in real time and loop). People are detected with
  **YOLOX-S** (Apache-2.0 ONNX model run by OpenCV, ~0.2 s per frame on a laptop CPU; downloaded once into
  `backend/data/models/`, or copy `yolox_s.onnx` there on a blocked network). Without the model, OpenCV HOG is used.
* The foot point of each box is projected to the ground with the camera's homography (from the pose, or from
  ≥ 6 surveyed control points), and only people inside the camera's counting area are kept.
* The ground positions go through the same ingest as the VA webhook. Inside the camera view the density follows
  where people actually stand (each person spread over ~3 m to allow for position error). A video can replace a
  simulated twin camera (`camera_id`); the simulator then stops writing for that camera.
* The page shows the live annotated frame (green = counted, grey = outside the counting area), people as dots on
  the map, and the counting area. Frames need a signed-in user.
* Dense crowds hide people behind each other, so a person detector under-counts above roughly 2 p/m².
  For that range a density-map counting model (CSRNet / DM-Count class) is the next step; the connector keeps the
  same output, so it can be swapped in.

**Density for the whole area.** Cameras only see part of each zone. Every walkable 7 m cell that no camera sees
now gets an estimate: inverse-distance weighting of the nearest measured cells, blended with the zone's measured
mean (or neighbouring zones' when the zone has no camera) by distance, with confidence = exp(−distance / 40 m).
Estimated cells are drawn fainter (Live Monitor ▸ Layers ▸ *Estimated density – whole area*), each zone shows
"x % measured, rest estimated", and estimates never raise alerts.

**Queue management (UC-09).** Arrivals at entry G-T2 vs darshan at the temple (42 per minute); lanes fill from the
temple end. When the lanes are full, newcomers go to holding lane H-K1 if it is open, otherwise they bunch up
outside the entry (counted against the entry segment and the queue zone's density). **Meter entry G-T2** admits
no faster than darshan, so the lanes stop growing; H-K1 feeds back into the lanes first as room appears. The page
shows arrivals vs darshan, wait for a new arrival, time until the lanes (and H-K1) are full, people outside, and a
plain-language recommendation with one-click actions. Alerts: **Q-02** lanes full predicted within 10 min,
**Q-01** queue backed up to the entry for 3 min.

**Next 2 hours (forecast + simulation).**
* The forecast (P-07) now covers **+30 / +60 / +90 / +120 min** with a p10–p90 range. Its inputs include the day's
  arrival curve and the **ritual calendar**: each scheduled event adds a bell-shaped crowd peak to its ghat zones
  around its start (High +60 %, Medium +30 %), in the live simulator, in the model's training runs and in every
  projection, so a procession 90 minutes away shows up in the forecast.
* Until the model passes the validation gate, operators see a fallback that follows the day's arrival curve and the
  calendar from the current density (the recent change persists ~20 min), instead of a straight line.
* **Simulated from now**: every 5 minutes the zone dynamics run 2 hours forward from the live densities with the
  current gates, diversions, holding areas, surges and calendar. Shown next to the forecast on Live Monitor and in
  alerts; Live Monitor's zone list adds +1 h, +2 h and the 2-hour peak.
* **Operations ▸ Next 2 Hours**: every zone ranked by its expected peak, forecast vs simulation at +1 h / +2 h, time
  to High / Critical by both, calendar events ahead, a top-5 chart and the darshan queue's next 2 hours.
* Alert what-if (**Simulate**) can look 30 min, 1 h or 2 h ahead and reports the first and second hour's peak
  separately (an action can help now and hurt later).
* Darshan **slot bookings** now scale queue arrivals per hour, and the queue is projected 2 hours ahead (when the
  lanes fill, peak wait, people outside) with advance advice.
* Accuracy at 1-2 h still depends on real footfall and transport-arrival data from trials; until then the model
  learns from simulation runs.

**People flow simulation (no video).** Operations ▸ **People Flow (SIM)**: pilgrims arrive at the entry gates
(set rate per gate, optionally following the day's arrival curve), walk the pedestrian network to their ghat or
temple (speed falls with local density, Weidmann), take the dip and leave by another gate (one-way circulation).
One dot = 5–50 people; tilt the map to see them as 3D figures. The area's cameras count the walkers in their view
and send VA-format messages (ground positions, people per dot, walking direction, how mixed it is) into the same
pipeline as real video, so density, hotspots, counter-flow, forecasts and alerts all work.
* **Gates:** open (clear width × 1.3 p/m/s), regulated (half) or closed (arrivals sent to the nearest open gate,
  counted). From the page or from any crowd alert (**Entry gates in this area**).
* **Scenarios:** surge ×3 towards a ghat; turn-back (people near a ghat suddenly walk away); back to normal.
* **New alerts:** **CR-05** hotspot above Critical in a camera view (the zone average can hide a crush near an
  entrance); **FL-01** flow reversal – most people suddenly walking away from the ghat / temple (> 120° from the
  usual direction, aligned, while 2–15 min earlier they were heading in; a gradual exodus after the dip does not
  trigger it). Counter-flow (CR-03) now uses the mixing of directions inside each camera view when the feed
  reports it.
* Scenarios ▸ *Flow reversal* works on the standard simulated feed too.
* **Walkers keep to streets and lanes:** routes follow the real street shapes and avoid street links drawn through
  mapped buildings; each walker keeps to the open width of the street (limited by the gap to the nearest building),
  and anyone ending up inside a footprint (street / building data mismatch) is moved just outside it.
* **People or density:** show walkers as small 3D people (body + head; tilt the map), as a 5 m density grid
  (people / m²), or both.
* **Planning ▸ Approach Lanes:** draw the barricaded approach / queue lanes from an entry gate to a ghat or the
  temple (way in, way out or both, clear width). Each lane is checked against buildings and water. Walkers use a lane
  where one links their gate and ghat, and the street network otherwise.

## UI (v2.4 – ICCC workbench look)

- **Light "ICCC" theme by default** (navy sidebar, white top bar); the dark "Control room" theme is under the user menu (top right), with text size, language, alert sound, field view, API docs and *Reset twin (demo)* for R8.
- **Top bar:** AOI selector (flies the map), search across places, zones, cameras and gates, sim clock, `SIM feed` / `OSM base` source tags, notifications, simulation play/pause and *Scenarios* (speed, fast-forward and **jump to a time of the mela day** are inside it: 03:30 Brahma muhurta, 06:00 peak snan & morning aarti, 09:00, 13:00 lull, 16:30 evening arrivals, 18:30 Godavari Maha-aarti, 21:00 dispersal – the same buttons are on M0).
- **Side menu by type or by mela period:** the switch at the top of the menu arranges the same screens *by type* or *by mela period* – Pre-Mela (plan & prepare), During the Mela (operate live), Post-Mela (review & hand over) – each with the departments' use cases inside.
- **Units everywhere:** scenario times read *T+85 min* (minutes after the scenario started); flows in cusecs, densities in p/m².
- **Maps:** a 2D / 3D switch and one *Layers* menu split into operational layers, base maps (satellite, streets, topo, dark…), place / street names and 3D options.
- **P-01 Zones workbench** follows the reference workflow: 1 turn on layers → 2 draw the boundary (snapping to roads / river, overlap check) → 3 fill zone properties → 4 recalculate walkable area (gross − water − stalls − barricades − buildings − steps + usable step × 0.8) → 5 zone in-charge confirms with remarks and an effective period. Draft → Review → Active. The planner can also draw obstructions and add gates there.
- Icons are plain SVG line icons (no emoji). The click-by-click user journeys for every use case and role are in the shared *User Journeys* doc.

## What changed in v2.3 (FRS review updates)

| Area | Change in the build |
|---|---|
| **P-09 Camera calibration** (new) | Planning ▸ Camera Calibration. Camera registry (video-system ID, height, azimuth, tilt, H/V FoV, resolution, presets, survey source) → ≥ 6 image↔ground control points → normalised DLT homography with RANSAC → accepted when reprojection error ≤ 0.5 m at 30 m → R8 approves a version (older versions kept, *Superseded*). Monitored area = ROI ∩ walkable ∩ counting range (40 m). Gate tripwires and danger zones are stored in pixels. *Export to CV partner* writes IF-01…IF-06. PTZ cameras off their preset, and cameras not yet calibrated, never feed density. |
| **P-03 density** | Uses only the calibrated monitored area. Zones whose coverage is below the floor (50 %) are flagged **low confidence** (dashed outline, LC badge). Edge densities feed routing. Gate tripwires give in/out/net per minute. VA events are located by foot point → homography, with an error radius drawn on the map. |
| **Band harmonisation** | One 4-level table everywhere: Green / Amber / Orange / Red for density, capacity use (70 / 90 / 100 %) and risk (40 / 60 / 75). |
| **UC-02 capacity + water line** | Ghat = waiting area + steps + bathing front, each with its own safe density (flat 2.5, steps 1.8, bathing 1.5, sample). Throughput comes from the bathing front. A gauge-linked water-level layer (1 m step tiers) removes submerged steps, moves the bathing front and the danger strip, and recalculates capacity and the river factor. R8/R2 can set the gauge (SIM). |
| **P-02 rules / UC-06** | CR-02 rise rule gated at Moderate, new CR-04 pre-alert (≤ 15 min to critical). Playbook option **P** (Amber: PA + VMS advisory, no approval) vs **A/B/C** (Red: gate / holding / alternate route, R3 approval). |
| **P-07 forecast gate** | The LightGBM model runs in shadow. Operators see a labelled *trend projection* until the model's +30 min MAE is within the agreed limit on enough samples and R8 approves (Admin ▸ Forecast Accuracy). |
| **P-08 routing** | Weidmann speed–density with a steps factor. Ambulances avoid Red zones. Corridors are clipped to walkable ground. |
| **UC-03 coverage** | 3D viewshed (buildings, temporary structures, obstructions with heights). DORI pixel density (Detect 25 / Observe 62 / Recognise 125 / Identify 250 px/m). Counting % (Observe+) and search % (Recognise+) per zone. Planned cameras take tilt / VFoV / resolution and never feed live density. |
| **UC-04** | Labelled *indicative – not STI certified*. |
| **UC-07** | Search area = walk-time isochrone from the last-seen point. Cameras inside it are ranked by walking time. *Extend window +15 min* replaces "widen +500 m". |
| **UC-08** | Reported emergencies (helpline, field, help desk) and **Pushkaralu app SOS via API** (`POST /api/app/sos`, header `x-app-key`) → nearest cameras + zone band → PB-MED-REPORTED. *Pre-alert hospital* button. |
| **UC-18 voice avatar** (proposed) | 🎙 in the top bar for R1/R2/R3. Telugu / Hindi / English, auto-detected. Speech in via on-prem Whisper (if installed) or the browser engine, or typed. Intents: heat map, red zones, nearest resource, compare days, alerts, crowd now, draft action. The map flies, toggles layers, highlights and draws routes. The reply is spoken and states its data time. State-changing requests are drafts that need **Confirm**. |
| **Data sourcing** | Admin ▸ Data Sources: D-01…D-23 with department / public / survey / synthetic route, what this build uses, real-vs-simulated table, use cases by wave (nav items carry W1/W2/W3 badges). Live **Open-Meteo** weather (public, falls back to SIM). |
| **CRS & exchange** | Analysis in EPSG:32644 (UTM 44N, local false origin) via pyproj, exchange in EPSG:4326. The reuse package adds a real **GeoPackage** (`layers.gpkg`) and **CityJSON 2.0** LoD1 buildings. |
| **Accessibility** | Skip link, visible focus, text size A / A+ / A++, `lang` attribute follows the UI language, footer with data time and SIM note. |

---

## Open map data (real basemaps, 3D buildings, terrain)

Every map has a **🗺** button with these options:
- **Base map:** OpenStreetMap, CARTO Positron, OpenTopoMap or Sentinel-2 cloudless (EOX).
- **3D terrain + hillshade:** AWS Terrain Tiles, which are SRTM 30 m over India.
- **Real 3D buildings.**

**Location reference:** the **Dark / Street / Satellite / Terrain** buttons switch between the free basemaps. These are CARTO Dark Matter (the default), OSM standard, CARTO Voyager / Positron, OSM Humanitarian, OpenTopoMap, Esri World Imagery (free for display) and Sentinel-2. An optional **street-name overlay** (CARTO labels) is drawn *above* the twin. **Place names** come from the bundled OSM / Overture data and work offline: river and kunds, ghats, key temples, roads, chowks, hospitals, bus stands and zone names, each appearing at the right zoom. A cursor **lat / lon readout** with *OSM ↗ / Google ↗* links opens the same spot elsewhere. If the server cannot reach a tile provider, the browser loads the tiles directly (useful when only the browser has the company proxy). The choice applies to all maps and is remembered in the browser. Tiles are fetched and cached by the portal itself
(`/api/tiles/...`), so the browser only talks to localhost. Requests go through `HTTPS_PROXY` on a company network, and the
map keeps working offline once an area has been viewed.

**Admin ▸ Data Sources ▸ Open map data** (R7 / R8) loads the data:

| Data | Source | Licence | How |
|---|---|---|---|
| Buildings | OpenStreetMap via Overpass (height from `height` / `building:levels`) | ODbL | *Fetch OpenStreetMap buildings* |
| Buildings | Google Open Buildings v3 CSV (WKT geometry, confidence ≥ 0.7) | CC BY 4.0 / ODbL | *Import file…* |
| Buildings | Microsoft Global ML Building Footprints GeoJSONL (height, −1 = unknown) | ODbL | *Import file…* |
| Buildings | Overture Maps GeoJSON (`overturemaps download --bbox=… -f geojson --type=building`) | ODbL / CDLA | *Import file…* |
| Terrain | AWS Terrain Tiles (terrarium, SRTM 30 m) – used for slope in UC-01 Site Suitability | open data | *Fetch terrain for analysis* |

Missing heights are estimated from footprint area and flagged *estimated*. **Google Photorealistic 3D Tiles and Google / Bing / Esri
basemaps are not open**: they need a licence key and allow display only (no caching or analysis). They can be added as a
display-only CesiumJS / deck.gl layer if GPMA holds a licence.

> Since the real-base update the twin itself is built on the same open data (see *Real base geometry* below), so basemaps,
> terrain and buildings line up with the river, ghats and roads.

`PDT_OVERPASS_URL` sets the Overpass endpoint, and `PDT_TILE_TIMEOUT` (default 8 s) sets the tile fetch timeout.

---

## FRS coverage

| FRS item | Where | How it is implemented |
|---|---|---|
| **P-01** Zones & walkable area | Planning ▸ Zones | Draw polygon → snap to river edge / roads (≤5 m) → topology check (no overlaps) → required owner dept → net area = zone − water − obstructions − buildings − steps; usable step area = tread × 0.8 → R3 confirm → Active (valid-from/to) |
| **P-02** Threshold & alert rules | Admin ▸ Alert Rules | threshold / rise / event / schedule rules, minimum duration, repeat suppression, plain-language summary, density bands per zone type, *Save & activate* (versioned, rollback, audited), capacity drafts approval |
| **P-03** Live density & heatmap | Live Monitor | VA crowd message per camera → calibrated monitored area (P-09) → density per camera → grid inside coverage, overlaps averaged → heat surface → zone density, coverage %, class, 10-min trend, counter-flow; stale after 2 cycles; offline cameras reduce coverage |
| **P-04** Alert → playbook → task | Alert drawer | Detected → Assigned → Responding → Resolved → Closed / Dismissed (reason), escalation 2 / 5 min, simulate options, approve, tasks with nearest team, outcome check (15 min Normal), full history + audit log |
| **P-05** Field view | `/field` (phone) | OTP once per shift + location consent, task card with route, Accept / Navigate / Arrived / Done (photo required for High), report incident with pin & photo; simulated teams auto-respond (toggle) |
| **P-06** Feed health | Admin ▸ Data Feeds | 11 feeds with source, last message, delay, errors, OK / Stale / Error, lineage, history, integration-health %, outage simulation, stale marks on all screens |
| **P-07** Forecast | Live Monitor, alert drawer, Admin ▸ Forecast | LightGBM quantile models (p10/p50/p90) for +30/60/90 min, trained on simulation runs, refreshed every 5 sim-min, time-to-band, confidence, forecast-vs-actual MAE/MAPE, recalibration with live data; trend fallback |
| **P-09** Camera calibration | Planning ▸ Camera Calibration | registry, control points, DLT + RANSAC homography, error limit, R8 versioned approval, monitored area, tripwires, danger zones, IF-01…06 export |
| **P-08** Routing & nearest resource | Routing page + used everywhere | NetworkX Dijkstra on walking / vehicle network, Weidmann-style speed–density curve, closures, diverted zones, corridors for responders, nearest teams / ambulances / facilities, walk-time areas (isochrones) |
| **UC-01** Site suitability | Planning ▸ Site Suitability | 20 m weighted overlay (slope from DTM, flood, road access, network distance to ghats & hospitals), exclusions, min-area / spacing best-location search, publish as Planned |
| **UC-02** Capacity | Planning ▸ Capacity | (net + step area) × safe density, throughput = capacity × 60 ÷ dip time, use % bands, Normal / Parvani / Maha Pushkara Snanam comparison, sample values marked red, R3 confirm → zones + draft rule |
| **UC-03** CCTV / drone coverage | Planning ▸ Camera Coverage | 3D ray-cast viewshed with DORI classes, coverage % & blind-spot polygons per zone, place planned cameras (instant recalculation), suggestions, A* drone route avoiding no-fly |
| **UC-04** PA audibility | Planning ▸ PA Audibility | −20·log10(d), −15 dB line-of-sight loss, energy sum, Good/Weak/None vs crowd noise, gaps, greedy max-coverage speaker suggestions, add speakers |
| **UC-05** Crowd simulation & drills | Planning ▸ Crowd Simulation | macroscopic network-flow model (gate widths, specific flow 1.3 p/m/s, Weidmann, dwell, holding areas, alternate routes), A/B synced maps, comparison table, drill playback on Live Monitor, JuPedSim/Vadere package export + CSV import, copy scenario |
| **UC-06** Overcrowding (7 steps) | Live Monitor + drawer | detect (CR-01/02/03) → map → predict → reroute (R3 approval / emergency override, VMS/PA/app) → regulate gate & holding area → respond (nearest teams) → restore (auto-close, end diversion) |
| **UC-07** Missing person | Missing Persons | case MP-nnnn, camera search by buffer + time (simulated partner results with decoys), confirm/reject, trail, walk-time search area, next cameras 3–4 min ahead, extend window +15 min, alert QRT, located / reunited, photo deletion, role masking |
| **UC-08** Medical / fall | Alert drawer | fall event (one severity higher at water edge), confirm / false alarm, nearest medical team + ambulance by route time, 3 m corridor, PA, timeline to closure, false alarms per camera report |
| **UC-09** Kovvur twin | Kovvur | 3D precinct, queue segments by % capacity, Little's-law wait, overflow alert after 3 min with holding lane, corridors Blocked / Clear (routing), darshan slots vs entries |
| **UC-10** Ritual calendar | Calendar & Processions | schedule rule at T−3 h (closures, notices, VMS), test trigger, officer confirmation, procession tracking with linear referencing & ETA, release |
| **UC-11** Risk dashboard | Risk Dashboard | factor scores 0–100 (density, trend, traffic, weather, river, incidents, facility load), configurable weights, Red/Amber/Green, reasons, suggested action, assign to owner department |
| **UC-12** Camera alerts on map | Alerts & Tasks | 7 event types located on camera coverage, 60 s de-duplication counter, routing table → department, filters (type, severity, dept, time), restricted watch-list visibility |
| **UC-13** Traffic & parking | Traffic & Parking | roads by speed / free-flow, lots by % full, diversion avoiding congested segments, best-available lot within reach, send diversion (VMS / app / task) |
| **UC-14** Debrief | Replay & Debrief | time-slider replay of zone density / class / risk, incident marks → alert history, department median ack/resolve & % SLA, peaks, PDF report |
| **UC-15** Decommissioning | Decommissioning | assets past valid-to, Remove / Reuse / Retain, restoration status with photo, retain → permanent layer with history; Planned → Built → Active → Removed |
| **UC-16** Reuse package | Reuse Package | GeoJSON / JSON package with catalogue, re-import into clean environment, copy scenario to new event |
| **UC-17** Environment | Environment | water quality, sanitation, waste, resource use; zonal thematic map, trends, zone comparison, CSV / PDF export |
| **AI assistant** | 🤖 panel, AI Assistant page | Tool-calling orchestrator (Ollama open-weight LLM when available, deterministic tool router otherwise), scene-description index every 30 s, TF-IDF search, SOP library, proof cards, map highlights, confirm-before-create drafts, never identifies, confidence < 0.6 → "cannot determine", Q&A log |
| **NFR** | | RBAC R1–R8, OTP 2FA (R1, R8, field), audit log (who/when/before/after), stale marks, OpenAPI at `/docs`, REST + WebSocket, one-command container, English + Hindi / Telugu labels, desktop + phone layouts |

---

## Architecture

```mermaid
flowchart LR
  subgraph SIM["Simulated-data facility (SIM)"]
    VA[VA crowd + events] ; ITMS[ITMS / parking] ; GPS[EMS / police / procession GPS]
    WX[Weather / river gauge] ; Q[Queue counts / darshan]
  end
  EXT[Real VA partner\nPOST /api/ingest/va] --> ING
  SIM --> ING[Ingest + validation\nP-06 feed health]
  ING --> P03[P-03 spatialise\ncoverage grid → zone density, heat]
  P03 --> RULES[P-02 rule engine]
  P03 --> FC[P-07 LightGBM forecast]
  RULES --> LIFE[P-04 alert / playbook / task\nUC-06 diversions · UC-08 corridor]
  LIFE --> ROUTE[P-08 routing\nNetworkX + speed–density]
  LIFE --> OUT[Outbox: VMS · PA · app · SMS · e-mail]
  P03 & FC & LIFE --> WS[(WebSocket live state)]
  WS --> UI[React + MapLibre GL portal\n& /field phone view]
  UI --> API[FastAPI REST · OpenAPI]
  API --> PLAN[Planning: suitability · capacity · viewshed · audibility · crowd-sim]
  API --> AI[AI assistant\nOllama LLM / tool router · TF-IDF index]
  LIFE & P03 --> DB[(SQLite / PostgreSQL\ndocs · density history · events · audit)]
```

* **Backend**: Python 3.11+ with FastAPI and Uvicorn. Modules:
  - `app/engine/` – world state, simulator, P-03 pipeline, rules, lifecycle, scheduler, loop
  - `app/services/` – routing, forecast, crowd sim, capacity, coverage, audibility, suitability, risk, missing, traffic, assistant, reports, package
  - `app/api/` – REST routers
* **Frontend**: React 18, Vite and MapLibre GL JS (2D + 3D extrusions, heatmap). There is no proprietary map SDK; the OSM raster basemap is optional.
* **Storage**: SQLAlchemy Core. The default is SQLite in `backend/data/`; other databases can be set via `DATABASE_URL`.
  The PostgreSQL path has not been exercised by the test-suite and needs the `psycopg` driver.
* **Time model**: one engine tick = one 30 s VA cycle on the Mela clock (starts `2027-08-31 04:30 IST`, a sample Maha Pushkara Snanam day).
  The real-time pace is set by `PDT_TICK_SECONDS` or the speed selector. All SLAs, holds and escalations run on the Mela clock.

### Open-source components and models

| Purpose | Component |
|---|---|
| API / realtime | FastAPI, Uvicorn, WebSockets |
| Geometry / spatial analysis | Shapely 2 (GEOS), NumPy |
| Routing | NetworkX (Dijkstra, A*) |
| Forecasting | LightGBM quantile regression (scikit-learn fallback utilities) |
| Text search for AI | scikit-learn TF-IDF + cosine similarity |
| LLM orchestrator (optional) | Ollama serving an open-weight model (default `qwen2.5:3b-instruct`, tool calling) |
| Reports | ReportLab (PDF) |
| Coordinate systems | pyproj (EPSG:32644 ↔ 4326) |
| Camera calibration | NumPy normalised DLT + RANSAC homography |
| Speech-to-text (optional) | faster-whisper (on-prem); browser Web Speech API otherwise; browser speech synthesis for replies |
| Live weather | Open-Meteo public API (no key) |
| Web map | MapLibre GL JS, OpenStreetMap tiles (optional) |
| UI | React, React Router, Vite |

### Simulated-data facility

`backend/app/seed.py` generates a deterministic synthetic twin with these entities:
- the Godavari river and Gopadhala Pushkar Ghat;
- 19 zones, with steps, a water-edge danger strip, stalls and ~400 LoD1/2 buildings;
- a walking and vehicle network (~600 edges);
- 10 gates and ~120 cameras with ray-cast viewsheds;
- PA speakers and VMS boards;
- medical posts, help desks, hospitals and parking;
- 21 field teams and 6 vehicles;
- corridors, queue lanes and procession routes;
- the ritual calendar, rules, playbooks and message templates;
- temporary assets with validity dates and 55 days of environmental samples.

`backend/app/engine/simulator.py` produces every live feed in the agreed formats each tick:
- VA crowd counts per camera, with direction of movement;
- VA events (fall, women safety, loitering, abandoned object, watch-list, vehicle), with duplicates;
- ITMS speeds and parking occupancy;
- GPS for EMS, field teams and processions;
- queue counts and darshan slots;
- weather and river gauge.

Scenarios (surge, counter-flow, fall, queue overflow, congestion, camera offline, feed outage, river rise, rain) drive the
same pipeline, rules and workflows that real data would. **Admin ▸ Users & Settings ▸ Reset demo data** reseeds everything.

### Integration interfaces

* **VA webhook (IF-08)**: `POST /api/ingest/va` with header `x-api-key`, accepting a single message or a list:
  ```json
  {"camera_id":"CAM-PG-01","time":"2027-08-31T07:05:00+05:30","event_type":"crowd","count":312,"density":2.4,
   "bbox":null,"confidence":0.91,"snapshot_url":"…","direction_deg":170}
  ```
  `event_type` is one of `crowd | fall | women_safety | loitering | abandoned_object | watchlist_match | vehicle_intrusion`.
* **Full REST API with OpenAPI / Swagger**: `/docs`. **Live state**: `ws://host/ws?token=…`.
* **Simulation package (IF-09…IF-12)**: GeoJSON + CSV export; results import as `minute,zone_id,density`.

### Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `PDT_DATA_DIR` | `backend/data` | SQLite DB, uploads |
| `DATABASE_URL` | SQLite file | SQLAlchemy URL |
| `PDT_SECRET` | dev value | token signing key – **change in production** |
| `PDT_TICK_SECONDS` | `2` | real seconds per 30 s VA cycle |
| `PDT_SIM_START` | `2027-08-31T04:30:00+05:30` | Mela clock start |
| `PDT_INGEST_KEY` | `sim-ingest-key` | API key for the VA webhook |
| `OLLAMA_URL` / `OLLAMA_MODEL` | `http://localhost:11434` / `qwen2.5:3b-instruct` | open-weight LLM for the assistant |
| `PDT_USE_LLM` | `auto` | `auto` / `on` / `off` |
| `PDT_GEOMETRY` | `real` | `real` (OSM / Overture base, bundled) or `synthetic` (original demo frame) |
| `PDT_LIVE_WEATHER` | `auto` | Open-Meteo live weather: `auto` (fall back to SIM if unreachable) / `on` / `off` |
| `PDT_STT` | `auto` | on-prem speech-to-text for the voice avatar (`auto` uses faster-whisper if installed) |
| `PDT_WHISPER_MODEL` | `small` | faster-whisper model name |
| `PDT_APP_KEY` | `pushkaralu-app-key` | API key the Pushkaralu app sends in `x-app-key` for SOS – **change in production** |

---

## Tests

```bash
cd backend && .venv/bin/pip install pytest && .venv/bin/python -m pytest -q
```

`tests/test_poc.py` covers the POC: the five M0 answers, the flood model against the issued rating table and the 2026 event, the M1 plan reacting to a changed dam release, the M2 playbook preventing spillback, the registers and the count check.

The 33 end-to-end API tests exercise every shared process and use case. They pass on both the real base and the synthetic frame (`PDT_GEOMETRY=synthetic`). Fifteen cover the later changes: the open-data imports, the real-base geometry checks (ghats on the real water edge, no zone overlaps, a real walking route) and the v2.3 changes:
calibration flow, PTZ preset, foot-point location, tripwire webhook, water level, capacity parts, rules, forecast gate,
reported medical / app SOS, corridor clipping, voice commands in three languages, datasets / DORI, GeoPackage / CityJSON,
walk-time missing-person search). Among them:
- the full UC-06 seven-step flow, with R3 approval and auto-close after the hold period;
- medical corridor, field-view OTP / photo rules, missing-person search → reunite;
- queue overflow, calendar triggers and processions, risk scores, traffic diversion;
- rule versioning / rollback, feed staleness, forecast accuracy;
- zone topology checks, suitability / capacity / coverage / PA / A-B simulation, routing, the assistant's guard-rails;
- PDF reports and reuse-package re-import.

---

## Real base geometry (OSM / Overture)

The twin is built on **real open data** for both AOIs, bundled in `backend/app/data/real/` (1.2 MB). It is an extract of the
Overture Maps release `2026-09-23.1`, which contains OpenStreetMap plus Google and Microsoft building footprints.

| Layer | Real source | How the twin uses it |
|---|---|---|
| River and kunds | OSM water polygons and the Godavari centreline: Godavari, Pushkar Ghat, Gopadhala Ghat, Gautam Talav | water, water-edge danger strips, the step tiers of the water-level layer and the river factor |
| Roads, lanes, footpaths, steps | OSM segments, split at their connectors | walking and vehicle graph, about 3,400 edges with the real curved geometry. Widths come from the road class; mapped crossings become bridges |
| Buildings | about 5,600 footprints (Google Open Buildings, OSM, Microsoft) | 3D extrusions, viewshed and coverage blockers, net walkable area. Heights are estimated where unmapped |
| Temples, ghats, hospitals, parking | OSM land use, places and infrastructure | Markandeya Temple, Lanchila Revu, Venugopala Swamy and Kovvur temple footprints, the Kovvur precinct, District Hospital, Rajamahendravaram, real parking lots |

**Indicative (drawn by `app/realgeo.py` on the real banks until GPMA shares its plans):**
- Zones are laid out with a chainage frame on the real Godavari, with s = 0 at Pushkar Ghat and + downstream:
  - Ghats are 45 m bands from the real water edge: Padmavathi Ghat, Pushkar Ghat on both banks, Lanchila Revu, Markandeya Ghat, Venugopala Swamy, Kalabhairava, and Kotilingala (alternate).
  - The plaza and sectors sit behind them, and Padmavathi riverfront (H-1) is on the north bank of the upstream pool.
- Also indicative: gates, cameras, steps, holding areas, and the Kovvur darshan queue complex (labelled schematic).

All IDs (zones, gates, cameras, parking, teams) are unchanged, so rules, playbooks and the crowd model work as before.
Ghat promenades and closures follow the real network: processions close carriageways, not footpaths.

- **Refresh the data:** `python tools/fetch_real_data.py` (needs `pyarrow`). It reads only the matching row groups from AWS Open Data.
- **Synthetic frame:** `PDT_GEOMETRY=synthetic` switches back to the original fully synthetic demo frame. All tests pass in both modes.
- **Licences:** © OpenStreetMap contributors (ODbL), Overture Maps Foundation, Google Open Buildings (CC BY 4.0),
  Microsoft ML Building Footprints (ODbL). They are shown in the map attribution.

## What is simulated and what is next

The PoC follows the FRS rule that *feeds not yet available are replaced by sample data in the same format, labelled SIM*:

* **Base geometry is real** (OSM / Overture): river, kunds, roads, footpaths, buildings and named landmarks.
  **Zones, gates, cameras, steps and holding areas are indicative** on that base. Replace them with the Pushkaralu sector plan, the ghat survey
  (drone ortho / LoD3) and the ICCC camera register through the same layers (the GeoJSON formats are in the reuse package).
  Building heights are estimated where the source has none.
* **Thresholds, safe densities, arrival curves and the calendar** are sample values and are marked as such on screen.
* **Camera frames** are synthetic SVG images. There are no faces or identities. Scene descriptions come from a SIM describer;
  `assistant.py` has the Ollama orchestrator, and a vision model (e.g. Qwen2.5-VL) can be wired to real JPEG snapshots.
* **3D** uses MapLibre extrusions (LoD1/2). CesiumJS / 3D Tiles and the UE5 video wall are separate tracks in the plan.
* **Crowd simulation** uses a built-in macroscopic engine. JuPedSim / Vadere plug in via the export / import package.
* **Messaging** (VMS, PA, app, SMS, e-mail) goes to an outbox with test endpoints. Replace it with real adapters.
