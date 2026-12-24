# Metafusion ICCC integration – plan for review

**Status:** this is a plan for review (revision 3, 21 Dec: real data drives the twin in the same format as the synthetic data – section 8; Excel ↔ Metafusion camera matching always on, 3 demo rows now, 58 later – section 4). No code, database schema, configuration or Metafusion subscription has been changed. Work starts only after written approval.
**Branch:** `meta`, which holds the full app plus this plan.
**Inputs reviewed:**
- *Metafusion ICCC API Documentation v0.0.1* (17 pages)
- Samples 01–04: camera locations, webhook registration, alert payloads, crowd estimation
- The earlier sandbox file `08_Sandbox_Webhook_Alerts_100.json`
- The camera list `CCTV_Location_coordinates_58.xlsx`
- The current Digital Twin source: backend, database, APIs, simulator and map

---

## 1. What already exists and will be reused

| Need | Already in the app | File | Reuse / change |
|---|---|---|---|
| Webhook endpoint for a VA vendor | `POST /api/ingest/va`. It accepts our agreed schema IF-08 **and** the vendor format (`eventType`, `cameraId`, `objectLabel`, `lat/lng`). | `backend/app/api/core.py:148` | Keep it as it is. Metafusion gets its own path (section 6) so the auth, raw storage and idempotency rules can differ. Both paths then use the same normaliser. |
| Normalise a vendor message | `va_analytics.normalize()`. It maps `eventType` to a twin type with `VENDOR_TYPES` regexes, keeps `objectAttributes`, and hides face names (`face` / `watchlist_match`). | `backend/app/services/va_analytics.py:120` | Extend it for the Metafusion-specific fields (section 7). |
| Map an alert to a twin camera | `_camera_for()` tries, in order: twin id, then `vendor_id` / `vendor_name` / `name`, then the nearest camera within 150 m. | `va_analytics.py:97` | Replace the 150 m guess with the confirmed mapping table (section 4). Keep it as a fallback that is shown as "unconfirmed". |
| Crowd count into the twin | `pipeline.ingest_crowd()`. It feeds zone density, `cam_state` and the forecast. Cameras with `live_source` set are skipped by the simulator. | `backend/app/engine/pipeline.py`, `engine/simulator.py` | **Main reuse.** Metafusion counts enter here as `live_source = metafusion`, so the output and analytics are the same as for SIM (section 8). |
| Alert creation, de-duplication, routing | `rules.on_event()`. It locates the event, finds the zone, de-duplicates (60 s), raises severity in danger strips, routes to the department, and emits on the websocket. | `backend/app/engine/rules.py:257` | Reuse it for event-type alerts such as Intruder, Loitering and Weapon. |
| VA event log for the assistant | `world.va_log`. It is an **in-memory** deque of 6,000 entries. | `va_analytics.py:78` | Keep it for the assistant, and add persistent tables (section 5). |
| Database | SQLAlchemy Core. SQLite by default, PostgreSQL through `DATABASE_URL`. It has `docs` (JSON documents), `event_log`, `audit`, `density_history` and `qa_log`. | `backend/app/db.py` | New tables are **additive** and use the same `meta.create_all()`. Existing tables are not altered. |
| Camera file import | The data-folder inbox reads camera lists from xlsx/csv/kml. It parses lat/long including DMS (`16°59'45"N`). | `backend/app/services/inbox.py:449` | Reuse the parser for the camera list file. |
| Synthetic crowd / population / movement | Simulator, `zone_state` (density, count, coverage, cls), `cam_state`, the heat and heat-estimate grids, the People Flow page, and the peak-day demand model. | `engine/simulator.py`, `engine/world.py`, `poc/demand.py` | This is the "SIM" side of the correlation. It is read only and never overwritten. |
| GIS map | **MapLibre GL 4.7.1** (`TwinMap.jsx`) with a 2D/3D toggle, terrain, layer panel and data-folder layers. **The app has no Cesium viewer.** | `frontend/src/components/TwinMap.jsx` | Add Metafusion layers to the existing Live Monitor map. No second viewer and no Cesium. |
| Live camera view | `CameraFeed.jsx`, `/api/video/frame/{cid}.jpg` (from `video_feeds/*.json`) and `/api/cameras/{cid}/snapshot.svg`. | `components/CameraFeed.jsx`, `api/video.py` | Live viewing stays on this existing setup. **We do not open the Metafusion `camUri` (RTSP) streams.** |
| Alert drawer with camera feeds | `AlertDrawer.jsx` with `feed_cameras()`. | `operations.py:69` | Add the Metafusion evidence frame, fetched through a backend proxy (section 9). |
| Ingest key, users, roles | `PDT_INGEST_KEY`, JWT `auth.sign/verify`, roles R1–R8, org hierarchy. | `api/core.py:17`, `auth.py`, `services/org.py` | Add a service account for Metafusion (section 6). |

---

## 2. Findings that need attention before building

| # | Finding | Impact | Proposed handling |
|---|---|---|---|
| F1 | `CCTV_Location_coordinates_58.xlsx` has 3 cameras: Pushkar Ghat East, Towards Kotagummam Karanja and Kotipalli Stand. **Confirmed 21 Dec: these 3 are for the demo. The production list of 58 cameras comes in the same Excel format.** | None. | The importer reads this exact layout (title row, then `Sr No · Camera Name · Lat Long · Type`) for any number of rows. The demo runs on 3 rows; production drops in the 58-row file with no code change. |
| F2 | The location is one text column, "Lat Long". Two rows are decimal (`17.00641, 81.76715`); one is DMS (`16°59'45.1"N, 81°46'01"E`). | Mixed formats. | Use the existing inbox parser, which handles both. The DMS value works out to 16.99587, 81.76177, about 1.3 km from Pushkar Ghat, so it is plausible. |
| F3 | The xlsx has **no Metafusion `cameraId` / `camUri`** column today. | IDs have to be matched. | Match automatically against the Camera API: **camera ID first** (if an ID column is added to the Excel), then name, then distance. Section 4. |
| F4 | All 3 sandbox cameras are in **Ahmedabad** (lat ≈ 23.03–23.13), not Rajamahendravaram. | Sandbox alerts cannot be placed on the Rajamahendravaram map. The 150 m nearest-camera rule finds nothing. | Replay sandbox alerts against a **test mapping** that is clearly labelled TEST (Phase 2). Production uses real Rajamahendravaram cameras only. |
| F5 | The crowd count is in `objectAttributes.crowdEstimate` (plus `Threshold` and `Average Crowd Count`). The current normaliser looks for `count` / `Count` / `people`. | Crowd alerts would arrive with **count = None**. | Add these keys to the normaliser. Also parse the `description` JSON string as a fallback. |
| F6 | Crowd `objectLabel` is either `OVERCROWD : region1` or **`NORMAL : region1`**. In the sandbox, 85 % of alerts are P4 NORMAL. | NORMAL messages are measurements, not alarms. | NORMAL → store as an observation only, never raise an alert. OVERCROWD → crowd alert. The `P1,P2` priority filter would **drop all NORMAL readings** (see Q-M6). |
| F7 | The priority field is `priority` in the samples but `eventPriority` in table 2.1 of the PDF. | Schema drift. | Accept both. |
| F8 | `camUri` is an **IP only** in alerts (`10.20.30.41`), but a **full RTSP URL** in the Camera API and the registration request. | Joining alerts to cameras by `camUri` is unreliable. | Join on `cameraId` (UUID). Keep `camUri` as information only, and never use it for streaming. |
| F9 | `lat`/`lng` are in the alert samples but missing from table 2.1 of the PDF. The PDF says latitude/longitude in the Camera API are "if available". | An alert may arrive without a position. | Use the position from the mapping table first, the alert's lat/lng second, and otherwise put the alert in an "unplaced" queue. |
| F10 | `timeStamp` is UTC (`Z`). The twin runs on its simulated IST clock. | Time correlation. | Store the UTC original. Convert to IST, and record **both** the real time and the twin time at receipt. |
| F11 | Webhook auth option (a) has Metafusion call our token URL with username/password and expect `{token}`. Our `/api/auth/login` can return `otp_required` for 2FA users. | Metafusion cannot complete an OTP. | Add a dedicated non-interactive service account and token endpoint (section 6). |
| F12 | Evidence URLs (`imageUrl`, `frameUrl`, `videoUrl`) need `Authorization: Bearer <API_KEY>`. | A browser cannot fetch them directly, and the API key must never reach the browser. | Use a backend proxy endpoint with an allow-list for the configured host (section 9). |
| F13 | There is **no documented API to read or delete a registration** (only `POST /iccc`). Re-posting may create duplicate consumers. | Duplicate alerts, and no clean rollback. | Register only once, after approval. Store the returned `id`. Questions Q-M1 and Q-M2. |
| F14 | `va_log` is in memory only. | Alerts are lost on restart, and there is no audit. | Add persistent raw and normalised tables (section 5). |
| F15 | The request mentions a Cesium viewer, but the app uses MapLibre. | — | Stay on MapLibre and the existing `TwinMap`. No new viewer. |
| F16 | There is a standing rule: no login, IP allow-list or certificate details in the frontend. | The Metafusion IP, keys and tokens are configuration. | Keep them in **server configuration only**. The web portal shows only status (connected / last alert / counts), never the IP, keys or URLs. |

---

## 3. Target architecture

```mermaid
flowchart LR
  subgraph MF["Metafusion platform (IP configurable)"]
    CAPI["Camera API<br/>GET /api/third-party/v1/cameras"]
    REG["Registration API<br/>POST /api/third-party/v1/iccc"]
    EVT["Alert push<br/>(webhook POST)"]
    EVD["Evidence store<br/>image / frame / video"]
  end

  subgraph DT["Pushkaralu Digital Twin – existing FastAPI backend"]
    CFG["metafusion config<br/>(env + server file, never sent to the UI)"]
    CLI["mf_client<br/>(new, small HTTP client)"]
    IMP["Camera import & mapping<br/>(reuses inbox lat/long parser)"]
    TOK["/api/auth/token<br/>(service account, no OTP)"]
    WH["/api/metafusion/alerts<br/>(new webhook)"]
    RAW[("mf_alert_raw<br/>original JSON, unchanged")]
    NORM["Normaliser<br/>(extends va_analytics.normalize)"]
    NRM[("mf_alert<br/>normalised")]
    COR["Correlator<br/>(reads SIM, never writes it)"]
    SIM[("Synthetic twin<br/>zone_state, cam_state, heat,<br/>people flow, demand")]
    RISK[("mf_correlation<br/>risk indicators")]
    RULES["rules.on_event / ops alerts<br/>(existing)"]
    WS["websocket emit<br/>(existing)"]
    PX["/api/metafusion/evidence/{id}<br/>(proxy, adds API key)"]
  end

  subgraph UI["Existing React portal"]
    MAP["Live Monitor – TwinMap (MapLibre)<br/>+ MF cameras, MF alerts, SIM heat, correlated events"]
    DRW["Alert drawer<br/>+ evidence frame, CameraFeed (existing)"]
    ADM["Metafusion page (admin)<br/>status, camera mapping, analytics selection"]
  end

  CFG --> CLI
  CLI -->|API key| CAPI --> IMP
  CLI -->|after approval| REG
  EVT -->|Bearer token| WH
  EVT -.->|get token| TOK
  WH --> RAW --> NORM --> NRM --> COR
  SIM --> COR --> RISK
  NRM --> RULES --> WS --> MAP
  RISK --> WS
  DRW --> PX -->|API key| EVD
  IMP --> MAP
  ADM --> IMP
```

**Principles**
- **One backend, one map, one database.** The Metafusion pieces are a small client, a webhook, a normaliser extension, a correlator, and additive tables.
- **Same output as the synthetic data, same analytics (your direction, 21 Dec).** A camera fed by Metafusion, or by an issued data file, is handled like a synthetic camera. Its count enters the same pipeline (`pipeline.ingest_crowd`) and produces the same structures. Every existing analytic runs on it unchanged. See section 8.
- **Original first, SIM only where nothing real exists.** This is the same rule the data folders already follow (`folder_twin`): per camera and per zone, real data replaces SIM as soon as it arrives. SIM continues only for cameras and zones with no real feed.
- **The originals are still kept untouched.** The raw Metafusion JSON is stored unchanged (`mf_alert_raw`). Every derived value carries a `source` tag (`Metafusion`, `VA file`, `video`, `SIM`), so the twin can always show where a number came from.
- **Configurable Metafusion address.** `MF_BASE_URL` (IP or host, with port) is read at startup and can be changed in the server config file without a rebuild. It is never sent to the browser.
- **No RTSP / camUri streaming.** Live viewing stays on the existing `video_feeds` and snapshot setup.

### Configuration (server side only)

| Key | Example | Purpose |
|---|---|---|
| `MF_ENABLED` | `off` / `dry-run` / `live` | `off`: nothing runs. `dry-run`: camera pulls and webhook receive work, but registration is only previewed. `live`: registration is allowed after admin approval. |
| `MF_BASE_URL` | `https://10.x.x.x:port` or a host name | **Metafusion IP / host – configurable** |
| `MF_API_KEY` | (secret) | `Authorization` header for the Camera / Registration / evidence calls |
| `MF_TLS_VERIFY` | `true` / path to CA bundle | Metafusion uses a private IP, so it may have a self-signed certificate |
| `MF_PUSH_URL` | `https://<our host>/api/metafusion/alerts` | The webhook URL given to Metafusion |
| `MF_AUTH_MODE` | `token` / `ip_allowlist` | Option (a) or (b) from the docs |
| `MF_SVC_USER` / `MF_SVC_PASSWORD` | (secret) | Service account for option (a) |
| `MF_ALLOWED_IPS` | `10.x.x.x/32` | Used in both modes as a second check |
| `MF_CAMERA_SYNC_MIN` | `60` | Camera API re-sync interval, in minutes |
| `MF_CONSUMER_NAME` | `rajahmundry-pushkaralu-dt` | `name` in the registration |

The values are stored in `.env` or `DATA_DIR/metafusion.json` (mode 600). The admin page shows only "Configured ✓ / Reachable ✓ / Last sync / Last alert".

---

## 4. Camera import, validation and mapping (58 cameras)

### 4.1 Sources
1. **Our Excel (the master list for locations):** the same file format as `CCTV_Location_coordinates_58.xlsx` – today 3 demo rows, in production 58 rows. It is dropped into `pushkaralu_data/cameras/` (the existing inbox picks it up and re-reads it on every change).
   - Columns read: `Sr No`, `Camera Name`, `Lat Long` (decimal or DMS in one cell), `Type`. Separate `Latitude` / `Longitude` columns are also accepted.
   - **Optional columns, used when present:** `Metafusion Camera ID` (or `cameraId` / `Camera ID`), `Camera IP` / `camUri`, `Camera Group`, `Zone`.
   - Extra columns and sheets are ignored, so the same file can carry other department fields.
2. **Metafusion Camera API:** `GET /cameras`, which returns `cameraId`, `cameraLabel`, `cameraGroup`, `cameraLocation`, `latitude`, `longitude` and `camUri`. It is pulled at start-up, every `MF_CAMERA_SYNC_MIN` minutes, and on demand.

**Always on.** Matching runs by itself whenever either side changes: a new Excel is dropped, or the API returns new or moved cameras. Every Excel camera is put on the map **at once, from the Excel location**. The Metafusion link only adds its status (linked / proposed / not found) and its alerts.

### 4.2 Validation rules (per row; the result is shown in a table)

| Check | Rule | Result |
|---|---|---|
| Name present | not empty, trimmed | error |
| Lat/long parse | decimal, `lat, lon`, `lon, lat` (auto-swap when lat > 60), DMS | error if it cannot be parsed |
| Inside the Pushkaralu area | inside the Rajamahendravaram–Kovvur bounding box (≈ 19.85–20.10 N, 73.45–73.95 E) | error |
| Not in water or 0,0 | not 0,0; flag if inside the river polygon (allowed for bridge cameras) | warning |
| Duplicates | same name, or within 5 m of another camera | warning |
| Type | PTZ / Fixed / ANPR / Dome / other | informational |
| Count | rows found vs 58 expected | warning listing what is missing |

### 4.3 Matching the Excel to Metafusion `cameraId` (automatic, enabled by default)

```mermaid
flowchart TD
  A[Excel camera row] --> I{Metafusion Camera ID<br/>column filled?}
  I -- yes --> I2{ID exists in Camera API?}
  I2 -- yes --> M0[Match: ID]
  I2 -- no --> X[Flag: ID not on Metafusion]
  I -- no --> P{Camera IP / camUri column<br/>matches an API camUri?}
  P -- yes --> M1[Match: IP]
  P -- no --> B{Exact name match<br/>with cameraLabel?}
  B -- yes --> M2[Match: name]
  B -- no --> C{Fuzzy name ≥ 0.85<br/>AND distance ≤ 50 m?}
  C -- yes --> M3[Match: name + distance]
  C -- no --> D{Only one MF camera<br/>within 25 m?}
  D -- yes --> M4[Match: distance only]
  D -- no --> U[Unmatched – shown on map from Excel, no MF link]
  M0 & M1 & M2 --> CK{Excel vs MF position<br/>≤ 50 m, or MF has no position?}
  CK -- yes --> OK[Linked automatically]
  CK -- no --> R[Proposed – admin checks the position]
  M3 & M4 --> R
  R --> H{Admin confirms?}
  H -- yes --> OK
  H -- no --> U
```

- **Linked automatically:** an ID, IP or exact-name match whose position agrees with Metafusion (≤ 50 m). With the 58-row Excel this should cover most cameras with no clicks.
- **Proposed:** fuzzy or distance-only matches, or a position mismatch over 50 m. They go to one review list on the Metafusion page.
- **Position on the map always comes from the Excel** (the department's surveyed location). If Metafusion's lat/long differs by more than 50 m, both are shown and the difference is flagged. Metafusion's position is never used to move an Excel camera silently.
- Metafusion cameras **not in the Excel** are listed as "on Metafusion, not in our list". They are placed from the API lat/long and marked so, until they are added to the Excel.
- Alerts follow the link: `alert.cameraId` → linked Excel camera → twin camera → zone. Alerts from proposed or unmatched cameras are stored and shown in the unplaced list until the link is confirmed.
- Every mapping is stored in the `mf_camera_map` table (section 5) with its state: `proposed`, `confirmed`, `rejected` or `unmatched`.
- Each mapped camera also links to a **twin camera**. Either an existing camera at that spot is reused, or a new twin camera record is created with `source = "Metafusion"`. The camera's view footprint (height / tilt / FOV) is taken from the existing defaults for its type until a survey value is entered.
- The Camera API is re-synced hourly. New, moved (more than 10 m) or removed cameras are flagged for review and never applied silently.

---

## 5. Database changes (additive only)

The new tables use the existing SQLAlchemy `meta`, created through `init_db()` / `create_all`. Existing tables are not altered, so no migration of current data is needed. They work on both SQLite and PostgreSQL.

| Table | Key columns | Notes |
|---|---|---|
| `mf_camera_map` | `mf_camera_id` PK, `mf_label`, `mf_group`, `mf_location`, `mf_lat`, `mf_lon`, `mf_cam_uri_hash`, `our_name`, `our_lat`, `our_lon`, `twin_camera_id`, `match_method`, `distance_m`, `state`, `confirmed_by`, `confirmed_at`, `last_sync` | `camUri` is stored hashed plus masked (for example `rtsp://10.20.*.*`). It is never used for streaming. |
| `mf_task_selection` | `task_id` PK, `task_name`, `enabled`, `camera_scope` (all / list / group), `priority_filter` | The analytics we register for |
| `mf_registration` | `id` (Metafusion consumer id), `name`, `request_json` (secrets removed), `response_json`, `status`, `created_by`, `created_at` | A history of every registration attempt |
| `mf_alert_raw` | `alert_id` PK, `received_at` (UTC), `twin_tsec`, `source_ip`, `payload` (JSON, **unchanged**), `sha256`, `delivery_count` | Idempotent: a repeat `alertId` only increments `delivery_count` |
| `mf_alert` | `alert_id` PK/FK, `event_type` (twin), `mf_event_type`, `task_id`, `priority`, `score`, `ts_utc`, `ts_ist`, `mf_camera_id`, `twin_camera_id`, `zone_id`, `lon`, `lat`, `place_method`, `object_type`, `object_label` (masked for FR), `crowd_estimate`, `threshold`, `avg_count`, `region`, `status` (NORMAL / OVERCROWD / EVENT), `twin_alert_id`, `has_image/frame/video` | Normalised and placed |
| `mf_correlation` | `id`, `alert_id`, `zone_id`, `twin_tsec`, `window_s`, `sim_density`, `sim_count`, `sim_cls`, `sim_forecast30`, `sim_flow_in/out`, `obs_count`, `obs_density`, `deviation_pct`, `indicators` (JSON), `risk_score`, `risk_band`, `explain` | Derived. Links to the raw alert and to a SIM snapshot. It never changes either one. |

**Retention:** 90 days for raw alerts and evidence links; 1 year for normalised alerts and correlations (to be confirmed, Q-I5). Facial Recognition payloads are stored, but labels are masked in the UI. This follows the existing rule: "never names".

---

## 6. Webhook: receive, authenticate, validate, store

### 6.1 Endpoints (new)

| Method | Path | Who calls it | Purpose |
|---|---|---|---|
| POST | `/api/auth/token` | Metafusion | Body `{username, password}` (JSON or OAuth2 form) → `{token, access_token, expires_in}`. Service account only (role `SVC-MF`, no OTP, no UI access). |
| POST | `/api/metafusion/alerts` | Metafusion | Alert webhook (one object or an array) |
| GET | `/api/metafusion/status` | Portal (admin) | Configured / reachable / last sync / last alert / counts. **No IP or keys.** |
| POST | `/api/metafusion/cameras/sync` | Portal (admin) | Pull the Camera API and propose mappings |
| GET / PUT | `/api/metafusion/cameras` | Portal (admin) | Mapping table; confirm or reject |
| GET / PUT | `/api/metafusion/tasks` | Portal (admin) | Analytics selection |
| POST | `/api/metafusion/register/preview` | Portal (admin) | Builds the registration JSON and shows it with secrets masked. **Sends nothing.** |
| POST | `/api/metafusion/register` | Portal (admin) | Sends it to Metafusion. Allowed only in `MF_ENABLED=live`, needs a typed confirmation, and is audited. |
| GET | `/api/metafusion/alerts` | Portal | Normalised alerts, filtered by time / zone / type / priority |
| GET | `/api/metafusion/evidence/{alert_id}/{image\|frame\|video}` | Portal | Proxy that adds the API key. Only for the configured Metafusion host (prevents SSRF). |
| GET | `/api/metafusion/correlations` | Portal | Risk indicators per zone and per alert |

### 6.2 Receive flow

```mermaid
sequenceDiagram
  participant MF as Metafusion
  participant T as /api/auth/token
  participant W as /api/metafusion/alerts
  participant DB as mf_alert_raw
  participant Q as in-process queue
  participant N as Normaliser + mapping
  participant R as rules.on_event / correlator
  participant UI as Portal (websocket)

  MF->>T: POST {username,password}
  T-->>MF: 200 {token}
  MF->>W: POST alert (Bearer token)
  W->>W: 1. source IP in MF_ALLOWED_IPS?<br/>2. token valid, role SVC-MF?<br/>3. size ≤ 256 KB, JSON, required fields
  alt invalid auth
    W-->>MF: 401 (MF refreshes token and retries)
  else bad payload
    W->>DB: store as rejected (reason)
    W-->>MF: 200 {accepted:0, rejected:1}  (no retry storm)
  else ok
    W->>DB: insert or ignore by alertId (idempotent)
    W-->>MF: 200 {accepted:n}   (target < 200 ms)
    W->>Q: enqueue alertId
    Q->>N: normalise, map cameraId→twin camera→zone
    N->>R: event alert → rules.on_event (existing)<br/>crowd → observation + correlation
    R-->>UI: alert / mf_alert / mf_correlation events
  end
```

**Validation:**
- Required fields: `alertId`, `cameraId`, `taskId` or `eventType`, and `timeStamp` in ISO-8601.
- Optional, accepted when present: `priority` or `eventPriority` in P1–P4; `eventScore` in 0–1; `lat`/`lng` within range.
- Unknown fields are kept in raw and never cause a rejection.

**Server errors:** if our database is down we return 503, and Metafusion retries ("on server errors we retry"). The webhook never returns 5xx for bad data. Bad data is stored as rejected so it does not loop.

---

## 7. Normalisation (Metafusion → twin)

| Metafusion task (ID) | Twin event type | Becomes an alert? | Notes |
|---|---|---|---|
| Crowd Estimation `…bda6` | `crowd` | OVERCROWD → yes (CR rule). NORMAL → no, observation only. | `crowdEstimate`, `Threshold`, `Average Crowd Count`, `Region Name` (from `objectAttributes`, or `description` as fallback) |
| Crowd Count `65d7…440a` | `crowd` | Observation | Payload not documented (Q-M4) |
| Queue Management `66d1…9c47` | `queue` | Above threshold → yes | Payload not documented (Q-M4) |
| Intruder Alert `…bda9` / Intrusion `6a54…dd0c` | `intrusion` | yes | Restricted / ghat edge zones |
| Loitering `6643…ab6e` | `loitering` | yes | existing EV-03 |
| Woman In Isolation `669e…7c23` / Woman Hailing Help `…7c24` | `women_safety` | yes | existing EV-02 |
| Violence Detection `6643…ab6d` | `violence` | yes (P1) | new rule |
| Weapon Detection `6adf…f4c4` | `weapon` | yes, after the **religious-item filter** (existing) | trishul / gada etc. are not alarmed |
| Fire and Smoke `674f…4567` | `fire_smoke` | yes | |
| Person Slip `…bdab` | `fall` | yes | existing EV-01 |
| Abandoned Bag `…bda8` | `abandoned_object` | yes | existing EV-04 |
| Water Level `6826…feb7` | `water_level` | yes | Can feed the M1 flood module as an *observed* gauge (kept separate from the SIM river) |
| Traffic Congestion `6a01…c573` / ATCC `68a9…7462` / Wrong Way `660e…c762` | `traffic_jam` / `vehicle_count` / `vehicle_intrusion` | jam / wrong way → yes | Traffic Police |
| Facial Recognition `…bda7` | `face` / `watchlist_match` | only enrolled matches, restricted | Names are never shown (existing rule) |
| Camera Tampering `…bdaa` | `camera_health` | yes (ICCC admin) | marks the camera "degraded" |

**Normalised record:** `{alert_id, source:"Metafusion", event_type, mf_task, priority, severity (P1→Critical, P2→High, P3→Medium, P4→Low), score, ts_utc, ts_ist, twin_tsec, mf_camera_id, twin_camera_id, zone_id, lon, lat, place_method (mapping | alert_latlng | unplaced), object{type,label,bbox}, crowd{estimate, threshold, avg, region, status}, evidence{image,frame,video: bool}}`.

Severity from Metafusion and severity from our rules are **both kept**. The twin alert uses the higher of the two, and the UI shows both.

---

## 8. Same output and same analytics as the synthetic data

### 8.0 How real data enters (the existing mechanism)

The twin already has a switch for this. A camera with `live_source` set is **skipped by the simulator** (`engine/simulator.py:157`, `:195`, `:494`). Its counts come in through `pipeline.ingest_crowd()`, the same function the simulator's VA messages use. Everything downstream is identical. The `video` worker and the `va_counts` data folder (`live_source = "va_file"`) already work this way. Metafusion becomes a third real source on the same rails:

```mermaid
flowchart LR
  subgraph IN["Inputs – any of these, per camera"]
    A1["Metafusion API / webhook<br/>live_source = metafusion"]
    A2["Issued files in data folders<br/>va_counts CSV/XLSX → va_file"]
    A3["CCTV video + our detector<br/>→ video"]
    A4["Simulator<br/>(only when none of the above)"]
  end
  A1 & A2 & A3 & A4 --> P["pipeline.ingest_crowd()<br/>same message format<br/>{camera_id, count | density, time, source}"]
  P --> CS["cam_state<br/>count, density, last, source"]
  CS --> ZS["zone_state<br/>density, count, coverage, cls, risk"]
  ZS --> H["heat / heat-estimate grids"]
  ZS --> F["30-min forecast (LightGBM)"]
  ZS --> R["crowd rules CR-01…05 → alerts"]
  ZS --> PF["people flow, holding, gates"]
  ZS --> DH[("density_history<br/>replay, debrief, reports")]
  ZS --> AS["AI assistant, Count Check,<br/>camera-vs-zone, M0/M1/M2"]
```

**So the output data has the same shape and the same analytics:** same `cam_state` / `zone_state` fields, same heatmap, same forecast, same crowd bands and rules, same alerts and routing, same `density_history` rows, same reports and exports, same assistant answers. The only difference is the `source` tag on each value.

### 8.0.1 Turning Metafusion messages into the twin's crowd messages

| Metafusion input | Twin message | Notes |
|---|---|---|
| Crowd Estimation, `NORMAL` or `OVERCROWD` | `{camera_id, count: crowdEstimate, density: crowdEstimate / region_area_m², time, source: "Metafusion"}` | Both NORMAL and OVERCROWD carry the count, so both feed the twin. OVERCROWD **also** raises the twin's crowd alert through the existing rules. |
| Crowd Count | `{camera_id, count, …}` | Payload format to be confirmed (Q-M4) |
| Queue Management | queue length → the existing queue zone state | Q-M4 |
| ATCC / Traffic Congestion | `vehicle_count` / `traffic_jam` in `va_analytics` (already handled) | Feeds the Traffic and Routing pages the same way SIM does |
| Water Level | an observed gauge next to the SIM river (M1) | Kept as a separate series; the SIM river model is not replaced (needs gauge calibration) |
| Event analytics (Intruder, Loitering, Woman safety, Violence, Weapon, Fire, Slip, Abandoned bag, Tampering) | `va_analytics.ingest()` → `rules.on_event()` | Same event log, alerts and routing as SIM events |

**Region area:** use the region polygon area if Metafusion shares it (Q-M5). Otherwise use the camera's ground footprint (`monitored_area_m2`) that the twin already computes from height, tilt and lens. This is the same area the SIM density uses.

**Between messages:** if Metafusion sends counts only every few minutes, the last value is held for `MF_HOLD_MIN` (default 5 min), the same as the existing VA timeout. After that the camera is marked **stale**. The twin then falls back to SIM for that camera, labelled `SIM (MF stale)`, until real data returns. Nothing silently mixes.

**Movement / direction:** Metafusion crowd alerts give counts, not walking direction. Direction and flow therefore keep coming from the twin's movement model, **scaled to the observed counts**. The source tag shows `count: Metafusion · direction: model`. Tripwire analytics (if Metafusion has line-crossing) would replace this; that is question Q-M16.

### 8.0.2 Two ways to bring the original data in, same result

1. **Live, through the Metafusion API:** webhook (section 6), plus the Camera API for locations.
2. **Direct files:** exports from Metafusion or any VA system dropped into `pushkaralu_data/va_counts/` (CSV/XLSX: camera, time, count; optional area or density), and camera lists into `pushkaralu_data/cameras/`. This path **already exists**. Its only extension is reading the Metafusion column names (`cameraId`, `timeStamp`, `crowdEstimate`, `Region Name`) as well.

Both produce identical twin messages. A **replay** mode feeds a stored Metafusion export (for example the 100-alert sandbox file) through the same path at twin speed, so demos run on original data without a live link.

### 8.0.3 Comparing real with synthetic (kept)

For every camera on a real feed, the simulator still computes, in the background, what SIM would have said. It stores this in `cam_state.sim_shadow` and `zone_state.sim_shadow` **only**. That keeps the "Observed vs SIM" comparison and deviation indicators below without the SIM ever driving the shown value where real data exists.

### 8.1 Join keys
- **Where:** `mf_camera_id` → `twin_camera_id` → the camera's view footprint (`monitored` polygon) → the zones it overlaps. The area-weighted share comes from the existing alignment code in `poc/footage.alignment`.
- **When:** alert `ts_ist` is matched to a twin time. There are two modes:
  - **Live:** the twin clock is set to real time; window ±60 s.
  - **Replay / demo:** the alert's time of day is mapped onto the twin's simulated day. The mode is shown in the UI.
- **SIM values at that time and place:**
  - `zone_state` (density, count, cls, coverage)
  - `cam_state` (camera count and density)
  - heat-grid cells inside the footprint
  - people-flow in/out on the zone's edges
  - the 30-minute forecast
  - demand-model arrivals for the hour

### 8.2 Derived indicators (stored with their inputs, so each can be explained)

| Indicator | Formula (initial, tunable) | Meaning |
|---|---|---|
| Observed density `obs_density` | `crowdEstimate / region_area_m²` (region area from the camera footprint until Metafusion shares region polygons, Q-M5) | Real people per m² |
| Model deviation `deviation_pct` | `(obs_density − sim_density) / sim_density` | How far the SIM differs from reality at this spot |
| Threshold pressure `tp` | `crowdEstimate / Threshold` | Above 1 means over the Metafusion threshold |
| Crowd pressure index `CPI` | `0.4·norm(obs_density) + 0.25·norm(sim_forecast30) + 0.2·norm(net_inflow) + 0.15·tp` | 0–100; Normal / Moderate / High / Critical using the existing bands |
| Alert intensity `AI` | count of P1/P2 alerts in the zone over 15 min, decayed | Hot spots |
| Confirmation | an event alert inside a SIM High/Critical zone → "confirmed by model"; inside a Normal zone → "check camera" | Reduces false alarms |
| Data freshness | minutes since the last Metafusion message per camera | Offline or stale cameras |

Each correlation row records `sim_snapshot_tsec` and `alert_id`. The original alert and the SIM values can therefore always be shown side by side.

---

## 9. UI changes (existing portal only)

1. **Live Monitor map** (existing `TwinMap`, new toggles in the existing layer panel):
   - *Metafusion cameras:* icon by state (confirmed / proposed / offline / tampering) and the view footprint.
   - *Metafusion alerts (live):* pins coloured by priority, pulsing for P1. Crowd pins show "53 / 50", coloured by `tp`.
   - *SIM crowd heatmap:* the existing `heat` / `heatest` layers, unchanged and labelled SIM.
   - *Correlated events:* rings sized by CPI, with a tooltip showing observed vs SIM.
   - A legend states **MF = real**, **SIM = synthetic**, **Derived = computed**.
2. **Alert drawer** (existing):
   - Metafusion details, plus the evidence frame / image / clip through the proxy.
   - A "Observed vs SIM" mini-table.
   - Live view stays on the existing `CameraFeed`. It does not use camUri.
3. **New "Metafusion" page** under *Data & system set-up* (admin / ICCC roles):
   - Tab 1, Status: connected, last sync, alerts per hour by type, rejected count. **No IP, keys or URLs.**
   - Tab 2, Cameras: validation table and mapping (confirm / reject), plus a map of our list vs Metafusion positions.
   - Tab 3, Analytics: tick boxes for the tasks per camera group, priority filter, registration **preview** and approval button.
   - Tab 4, Alerts log: filterable list with raw / normalised / correlation tabs, and an export through the existing ExportMenu.
4. **Alerts & Tasks page:** a source filter (SIM / Metafusion / video worker).
5. **AI assistant:** questions like "Metafusion alerts at Pushkar Ghat in the last hour" work through the existing VA log tools.

---

## 10. Implementation phases and acceptance criteria

| Phase | Scope | Acceptance criteria |
|---|---|---|
| **P0 – Configuration & client** (0.5 day) | `MF_*` settings, `mf_client` with timeouts and retry, `MF_ENABLED=off` default, status endpoint | With the IP changed in config and the server restarted, `/status` shows reachable / not reachable. No secret appears in any API response or page. |
| **P1 – Camera import & mapping** (1.5 days) | Excel importer (same format, any N rows, optional ID / IP columns), Camera API pull, automatic ID → IP → name → distance matching, review list, twin camera creation, re-match on every Excel or API change | **Demo:** the 3-row Excel shows 3 cameras on the map, each with its Metafusion link status. **Production:** the 58-row Excel in the same format imports with no code change; every row is validated with errors and warnings listed; ID / IP / exact-name matches with positions within 50 m link automatically; the rest appear in the review list. Re-sync flags moved or new cameras and never moves an Excel camera silently. |
| **P2 – Webhook receive & store** (1.5 days) | `/api/auth/token`, `/api/metafusion/alerts`, IP + token checks, validation, raw store, idempotency, queue; sandbox replay tool (100 alerts) with a TEST mapping | Replaying the 100 sandbox alerts gives 100 raw rows. A second replay adds 0 rows (idempotent). Bad auth → 401. Bad JSON → stored as rejected and answered 200. p95 response < 200 ms. |
| **P3 – Normalise & alert** (1 day) | Normaliser extension (crowdEstimate, NORMAL / OVERCROWD, eventPriority, description JSON), task mapping, `rules.on_event` reuse, FR masking | All sample payloads (01–04 and the sandbox) normalise with no missing count. NORMAL does not create an alert. OVERCROWD does. An Intruder sample creates a routed alert on the websocket. |
| **P4 – Same-output feed, correlation & risk** (2 days) | `live_source = metafusion` cameras into `pipeline.ingest_crowd`; hold / stale → SIM fallback; `va_counts` reader for Metafusion columns; replay mode; `sim_shadow`; correlator and indicators | A mapped camera with Metafusion counts shows the **same fields and pages** as a SIM camera (cam/zone state, heatmap, forecast, crowd rules, people flow, density history, reports, assistant), each tagged `Metafusion`. Cameras with no real feed stay SIM. A stale camera falls back to SIM, labelled. The sandbox replay drives the twin end to end. A correlation row exists for each placed crowd reading. |
| **P5 – UI** (2 days) | Map layers, legend, drawer evidence proxy, Metafusion page, source filter | All four layers toggle on one map. Evidence loads without exposing the key (checked in browser dev-tools). The page shows no IP, key or URL. Report export works. |
| **P6 – Registration (live)** (0.5 day, after your approval) | Preview → approval → POST `/iccc`, store the consumer id | The preview JSON is reviewed and approved by you. One registration is created. The first real alert appears on the map within 5 s of receipt. |
| **P7 – Hardening & handover** (1 day) | Tests, runbook, retention job, port of the safe parts to the no-VA repo (if wanted), demo rebuild | Tests pass. The runbook covers token rotation, IP change, re-registration and rollback. |

The total is about 9–10 working days. P0–P5 can be fully demonstrated with the sandbox file, **without touching the live Metafusion subscription**.

---

## 11. Questions for Metafusion

| # | Question |
|---|---|
| Q-M1 | Is there an API to **list, read, update and delete** an ICCC consumer registration? If we POST again with the same `name`, does it update the consumer or create a duplicate? |
| Q-M2 | Can one consumer have several `pushURL`s (for example primary and DR)? How do we change the pushURL later? |
| Q-M3 | Retry policy: how many retries, at what intervals, and for which status codes (5xx only, or also timeouts and 401)? Is there a dead-letter queue, or a way to re-pull missed alerts by time range? |
| Q-M4 | Payload samples for **Crowd Count, Queue Management, Intrusion, Water Level, Traffic Congestion, ATCC and Camera Tampering**. Only LPR, Intruder, Crowd Estimation and FR were supplied. |
| Q-M5 | Crowd regions: can we get each region's **polygon** (in image or ground coordinates) and its area, so that people/m² is exact? Is `crowdEstimate` an instant value or averaged, and over what window? |
| Q-M6 | How often is a **NORMAL** crowd message sent per region? Does a priority filter of `["P1","P2"]` drop all NORMAL readings? We need NORMAL readings to compare with the model. |
| Q-M7 | Which field is authoritative: `priority` or `eventPriority`? Are `lat`/`lng` always present on alerts? `camUri` is an IP in alerts but an RTSP URL in the Camera API. Which is correct? |
| Q-M8 | Is `timeStamp` always UTC? Is it the detection time or the send time? |
| Q-M9 | Webhook auth: token lifetime expected; JSON vs OAuth2 form for the token call; the source IP(s) Metafusion sends from (for our allow-list); TLS requirements (will they accept our certificate chain; do they need mTLS?). |
| Q-M10 | Is there a signature or HMAC on webhook payloads, so a delivery can be verified beyond the token? |
| Q-M11 | Evidence URLs: how long do they live? Are there rate limits? Does the API key need `Bearer` for evidence but no prefix for the API, as the samples show? |
| Q-M12 | The **58 Rajamahendravaram cameras** in Metafusion: are they already added with lat/long? Can we have the Camera API output, or a list mapping `cameraId` to name? |
| Q-M13 | Can thresholds (crowd region thresholds, loitering time) be set by us through an API, or only on the Metafusion side? |
| Q-M14 | Expected peak alert rate (per second) during a Snanam day, and the maximum payload size. |
| Q-M15 | Is the sandbox (`sentry.metafusion.ai`, Ahmedabad cameras) available to test registration end to end before production? |
| Q-M16 | Is there a **line-crossing / tripwire** or direction analytic with counts in and out? It would let walking direction come from real data instead of the model. |

## 12. Questions for you (internal)

| # | Question |
|---|---|
| Q-A1 | ~~Full 58-row list?~~ **Answered 21 Dec:** the 3 rows are for the demo; the 58 come later in the same Excel. *Request:* if possible, add a `Metafusion Camera ID` column (or the camera IP) to that Excel. It makes every link exact instead of name / distance based. |
| Q-I1 | Which **analytics** to register in the first go? Proposed: Crowd Estimation, Crowd Count, Queue Management, Intrusion / Intruder, Loitering, Woman in Isolation / Hailing Help, Violence, Weapon, Fire & Smoke, Person Slip, Abandoned Bag, Camera Tampering, Water Level (ghat cameras), Traffic Congestion / Wrong Way (road cameras). Facial Recognition only if Police approve. |
| Q-I2 | **Priority filter:** all priorities (recommended, so NORMAL crowd readings arrive), or P1–P2 only? |
| Q-I3 | ~~Calibrate SIM or keep it side by side?~~ **Answered 21 Dec:** real data drives the twin wherever it exists, in the same format with the same analytics; SIM fills only the gaps. |
| Q-I4 | Webhook auth mode: (a) token with service account (recommended), plus IP allow-list as a second check; or (b) IP allow-list only? |
| Q-I5 | Retention periods (raw 90 days / normalised 1 year proposed), and whether evidence images should be **copied** locally or only linked. |
| Q-I6 | Public HTTPS URL and certificate for `pushURL`: will the server be reachable from the Metafusion platform (VPN, or a public IP)? |
| Q-I7 | Should the safe parts (camera mapping, alert layer) also go to the no-VA repo, or stay only in the VA app (this branch)? |

---

## 13. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Duplicate registrations or no rollback (F13) | One registration only, after preview and approval; store the consumer id; confirm Q-M1 first |
| Alert flood on a Snanam day | Async queue, idempotency, per-camera de-duplication (existing 60 s), NORMAL kept out of the alert path |
| Wrong camera placement | Only confirmed mappings place alerts; distance and name checks; hourly re-sync review |
| Real and SIM values confused | Every value carries a `source` tag; the map legend and drawer show it; the SIM what-if is kept only as `sim_shadow`; stale real feeds fall back to SIM visibly |
| Secret leakage | Server-side config only; evidence proxy; secrets masked in audit and preview; nothing in the UI |
| Metafusion IP change | `MF_BASE_URL` in config; one restart; the status page shows reachability |
| Sandbox cameras outside Rajamahendravaram (F4) | TEST mapping, clearly labelled, for replay only |

---

**Next step:** please review sections 2, 10, 11 and 12. On your approval, and with answers to Q-A1, Q-I1, Q-I2 and Q-I4, implementation starts with P0–P2 on the `meta` branch. P6 (live registration) is done only after a separate confirmation.

---

## 14. Implementation status and runbook (branch `meta`)

**Built:** P0–P5 — server-side config, Excel ↔ Metafusion camera matching (always on), HTTPS webhook with service-account token,
raw + normalised alert store (idempotent), twin feed (same cam/zone/heat/forecast/rules path as SIM), correlation (CPI band),
portal page **Metafusion CCTV** (Live map · Cameras · Alerts · Analytics & registration · Replay) and a *Metafusion alerts* layer on Live Monitor.
Live video never uses `camUri`; the existing feed set-up is kept.

**Our webhook endpoint (give this to Metafusion):**

| | |
|---|---|
| Alerts (push) | `POST http://<internal IP>:<port>/api/metafusion/alerts` — one alert object or a JSON array (≤ 500, ≤ 512 KB) |
| Token (authUrl) | `POST http://<internal IP>:<port>/api/auth/token` — `{"username","password"}` → `{"token"}`; then `Authorization: Bearer <token>` on every push |
| Answers | 200 accepted / duplicate / rejected-with-reason · 401 bad or missing token · 403 IP not allowed · 413 too large · 503 integration off |

Metafusion and the portal run on the same server, so the default is this server's internal IP (detected, or `MF_INTERNAL_IP`) and port (`MF_PORT`, default 8000). Traffic stays inside the server/LAN. `MF_PUBLIC_URL` or `MF_PUSH_URL` override it if that ever changes.

**Set the Metafusion address (server only, never in the UI):**

```bash
# either environment variables …
export MF_BASE_URL=https://<metafusion-host>  MF_API_KEY=<key>  MF_ENABLED=live
export MF_INTERNAL_IP=<server internal IP>  MF_PORT=8000  MF_SVC_USER=metafusion  MF_SVC_PASSWORD=<strong>
# … or the saved config file (DATA_DIR/metafusion.json)
cd backend && .venv/bin/python -m app.services.metafusion base_url=https://<metafusion-host> enabled=live
```

`enabled`: `off` (webhook 503) · `dry-run` (default: receives and shows alerts, never registers) · `live` (Admin can register analytics).

**Cameras:** put the department camera Excel (demo: 3 rows; production: the 58-row sheet, same format) in the data folder `cameras/`.
Optional columns *Metafusion Camera ID* / *Camera IP* make the match exact; otherwise ID → IP → name + distance (≤ 50 m) is used and
anything uncertain is shown as *proposed* for an Admin to confirm on the Cameras tab.

**Try without Metafusion:** `python3 tools/mf_mock.py --port 9100 --key demo-key` then `MF_BASE_URL=http://127.0.0.1:9100 MF_API_KEY=demo-key`,
sync cameras, tick analytics and press *Register* — the mock pushes crowd and event alerts every few seconds. A Metafusion alert JSON
export can also be replayed from the Replay tab.

**Tests:** `backend/tests/test_metafusion.py` (link, twin feed, duplicate, reject, correlation, webhook auth, no secrets in API output).

**Open with Metafusion:** see section 11 (payloads for tasks other than crowd, retry/backoff policy, evidence URL lifetime, IP list).
