# REST API

Base path `/api`. Interactive OpenAPI documentation with request/response
schemas is served by FastAPI at **`/docs`** (Swagger UI) and `/openapi.json`.
Errors are JSON: `{"detail": "message"}` or, for validation, `{"detail": {"errors": ["...", ...]}}`.

## Meta
| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness + database type |
| GET | `/meta` | feature-type catalogue, engines (+versions, licences), presets, model assumptions & units |
| GET/POST/PUT | `/threshold-profiles[/{id}]` | configurable density limits; approval requires `approved_by` + `approved_on` |

## Sites, features, GIS data
| Method | Path | Purpose |
|---|---|---|
| GET/POST | `/sites` | list / create (name, origin lon/lat, `is_synthetic`, basemap) |
| GET/PATCH/DELETE | `/sites/{id}` | detail incl. dataset provenance |
| GET | `/sites/{id}/features?pk_type=&bbox=` | GeoJSON FeatureCollection (PostGIS `&&` index when available) |
| POST/PUT/DELETE | `/sites/{id}/features[/{fid}]` | create/edit/delete a feature (validated: type, geometry, width, role, capacity) |
| POST | `/sites/{id}/import` | multipart: `file`, `license` (required), `attribution`, `is_synthetic`, `is_surveyed`, `pk_type` or `type_field` + `type_map` (JSON), `layer` — GeoJSON/GPKG/zipped SHP/KML/… or DEM raster |
| POST | `/sites/{id}/layers` | list layers of an uploaded GeoPackage |
| GET | `/sites/{id}/datasets` | provenance records (licence, attribution, CRS, SHA-256, synthetic/surveyed flags) |
| GET | `/sites/{id}/terrain` | resampled DEM heightmap used by the 3D viewer |
| GET | `/sites/{id}/network` | derived pedestrian network (nodes/links GeoJSON, walkable polygon, stats, warnings) |
| POST | `/sites/{id}/routes` | `{from_id,to_id,k,closed_corridors,allow_emergency}` → alternative routes with free-flow time and bottleneck capacity |
| GET | `/sites/{id}/export.geojson` | all features |
| GET/POST | `/sites/{id}/observations` | observed/forecast counts (JSON); `POST /observations/csv` upload; `DELETE /observations/{oid}` |

## Data folder
| Method | Path | Purpose |
|---|---|---|
| POST | `/ingest` | scan `PK_SITES_DIR` (default `data/sites/`) and load new or changed files (vectors, DTM/DEM, terrain, 3D Tiles, glTF, imagery) |
| GET | `/ingest` | report of the last scan |
| GET | `/sitedata/<folder>/<path>` (no `/api`) | files of the data folder (3D Tiles, terrain tiles, models); pre-gzipped tiles get `Content-Encoding: gzip` |

## Zones (P-01)
| Method | Path | Purpose |
|---|---|---|
| GET | `/sites/{id}/zones` | zone register: every zone-like polygon with type, owner department, status, net walkable area |
| POST | `/sites/{id}/zones/{fid}/area` | net walkable area breakdown (gross, water, obstructions, barricades, DTM step-surface gain, geometries) + topology check; stored on the feature |
| POST | `/sites/{id}/zones/approve` | `{fids, status: review/active/retired, approved_by, approval_remarks, effective_from, effective_to}` – activation requires `approved_by` and valid topology |

Zone metadata (`zone_type`, `parent_id`, `owner_department`, `valid_from`, `valid_to`, `description`) is edited with the feature endpoints.

## Scenarios
| Method | Path | Purpose |
|---|---|---|
| GET/POST | `/sites/{id}/scenarios` | list / create (validated against the site) |
| GET/PUT/DELETE | `/scenarios/{id}` | read / update / delete |
| POST | `/sites/{id}/scenarios/validate` | validate a `ScenarioConfig` without saving: returns expected population, network size, warnings, or 422 with all errors |
| GET | `/sites/{id}/presets` | the 10 preset configurations generated from this site's features |
| POST | `/sites/{id}/presets/create` | store the presets as scenarios |
| GET | `/scenarios/{id}/layout.geojson` | proposed circulation layout (directions, closures, holding capacities, diversion targets) |

`ScenarioConfig` (see `backend/app/sim/config.py` or `/docs`): `engine`
(`jupedsim` \| `macro_ctm`), `pedestrian_model`, `duration_s`, `time_step_s`,
`output_interval_s`, `seed`, `walking_speed{mean,sd,min,max}`,
`route_choice{strategy,k,logit_theta}`, `initial_population[]`, `demand[]`,
`destinations[]`, `holding_stops[]`, `exit_gate_ids[]`, `corridor_overrides[]`,
`gate_overrides[]`, `holding_overrides[]`, `entry_restrictions[]`,
`diversion{activation_s,destinations,close_corridors,reroute_existing}`,
`evacuation{trigger_s,affected_zone_ids,exit_gate_ids,assembly_point_ids,strategy,assignments,close_corridors,capacity_reductions,stop_arrivals,use_emergency_corridors}`,
`density_grid_cell_m`, `threshold_profile_id`.

## Runs
| Method | Path | Purpose |
|---|---|---|
| POST | `/scenarios/{id}/runs` | start asynchronously (`{seed?, engine?}`) → 202 with run record |
| GET | `/runs?site_id=&scenario_id=` | list |
| GET | `/runs/{id}` | status, progress, summary metrics, provenance (config, engine version, seed, data hash, thresholds) |
| GET | `/runs/{id}/events` | server-sent events stream of status/progress |
| POST | `/runs/{id}/cancel` | cancel queued/running run |
| POST | `/runs/{id}/rerun` | reproduce from the stored data snapshot + config + seed |
| DELETE | `/runs/{id}` | delete run and result files |
| GET | `/runs/{id}/analysis` | all computed metrics (summary, zones, bottlenecks, corridor flow, exits, queues, holding, evacuation, interventions, events, warnings) |
| GET | `/runs/{id}/series` | time series (zones, queues, exits, corridor flow, holding occupancy, events) |
| GET | `/runs/{id}/grid?every=n` | density-grid definition + sparse frames, max and time-above grids |
| GET | `/runs/{id}/agents?every=n` | agent positions per frame (agent-based runs) |
| GET | `/runs/{id}/links?every=n` | link geometry + density per frame (macroscopic runs) |
| PATCH | `/runs/{id}/review` | review/approval record (`draft/reviewed/approved/rejected`, names, comments) |
| GET | `/runs/{id}/report.pdf` | SOP/drill report |
| GET | `/runs/{id}/export.zip` | CSVs (summary, zones, exits, bottlenecks, holding, corridor flow, time series, evacuation) |
| GET | `/runs/{id}/density.geojson?which=max\|above` | density grid as polygons |
| GET | `/runs/{id}/bottlenecks.geojson` | bottleneck points |

## Comparison
| Method | Path | Purpose |
|---|---|---|
| GET | `/compare?a=&b=` | metric rows (baseline, alternative, difference, %, single-metric assessment) + warnings when methods/data/thresholds differ |
| GET | `/compare/report.pdf?a=&b=` | comparison PDF |
| GET | `/compare/export.csv?a=&b=` | comparison CSV |

## Live operations (AMNEX use cases) – `/api/ops/{site}`

All values are **SIMULATED** unless a real source posts to the ingest webhook; responses carry `"sim": true`.
`role` is the acting user type `U1`…`U11` (no login in the PoC; approval rights are enforced per role).
Mapping to use cases: [AMNEX_TRACEABILITY.md](AMNEX_TRACEABILITY.md).

| Method | Path | Use case | Purpose |
|---|---|---|---|
| GET | `/api/ops/user-types` | – | U1–U11, home screens, agencies |
| GET | `/state?role=` | I1 | SIM clock, live zones (density, count, band), cameras, environment, gate queues, controls, alert counts, open alerts, vehicles, notifications, feed health, parking |
| POST | `/clock` | – | `{action: play\|pause\|speed\|jump\|step\|sim_field, speed?, to?: "HH:MM", seconds?, sim_field?}` |
| POST | `/scenario/{kind}` | drills | `surge`, `level`, `river_rise`, `river_normal`, `camera_offline`, `camera_online`, `unattended_object`, `lost_child`, `sos`, `medical`, `source_outage`, `reset` |
| GET | `/zones/{zid}`, `/zones-geo` | I1 | zone detail (series, cameras, forecast, alternates, geometry); zone polygons |
| GET | `/coverage?include=all\|existing` | C1 | viewsheds, zone coverage, blind spots, risk points, duplicates |
| GET | `/cameras/nearest?lon&lat`, `/cameras/{id}/frame.svg`, `/snapshot/{ref}.svg` | C2 / I2 | cameras that see a point; SIM frame; SIM VA snapshot |
| GET | `/cameras/export.{csv,geojson}`; POST `/cameras/auto-place` | C1 | camera register; propose cameras for uncovered areas |
| GET/PUT | `/wall` | C2 | video-wall tiles |
| GET/POST | `/alerts`, POST `/alerts/{id}/{edit\|send\|approve\|reject\|dismiss\|close}` | A1 | alerts with SOP actions and audit log |
| GET | `/tasks?role&agency`; POST `/tasks/{id}/{ack\|done\|reassign}` | A1 | agency tasks with acknowledge timer / escalation |
| GET/PUT | `/config/{thresholds\|rules\|calendar\|history\|traffic}`; POST `/config/reset/{name}`, `/config/calendar/csv` | D12 / D6 / D7 | configuration |
| GET/POST | `/cases`, POST `/cases/{id}/photo`, `/cases/{id}/{confirm\|reject\|assign\|found\|close}`; GET `/va-events` | I2 | lost & found |
| GET/POST/DELETE | `/sources`, POST `/sources/test` | I3 | connectors (http_push, rest_pull, mqtt, websocket) with field mapping |
| POST | `/api/ingest/{site}/{key}` (header `X-Source-Token`) | I3 | webhook for any source; `va` accepts counts (`camera_id`, `person_count`) and events |
| GET | `/forecast`, `/forecast/{zid}`; POST `/forecast/detailed` | S3 | 15/30-min forecast, Why, accuracy; next-hours simulation from live counts |
| GET | `/traffic/live`; POST `/traffic/run` `{plan_a, plan_b}`, `/traffic/plan` | S2 | road load, parking, A/B comparison |
| POST | `/emergency`; GET/POST `/sops` | S4 | evacuation from the live crowd, access route, saved SOPs |
| GET | `/dashboard?role`, `/replay`, `/reports/daily.{pdf,xlsx,csv,geojson}?role` | A2 | command dashboard, replay, daily report |
| GET | `/search?q`, `/card/{fid}`, `/facilities/gaps`; GET/POST `/layouts`, `/layouts/compare`, POST `/layouts/{key}/publish` | V1 / V2 | search, info card, facility gaps, plan layouts |
| GET | `/api/app/{site}/home?lon&lat`; POST `/api/app/{site}/sos`, `/api/app/{site}/missing` | A3 | pilgrim app |
| POST | `/videos` (multipart: `file`, `name`, `sample_fps`, `model`) | C2 | upload a clip; person detection (YOLOX-S) runs in the background |
| GET | `/videos`, `/videos/{vid}`, `/videos/{vid}/frames/{i}.jpg`, `/videos/{vid}/frame-at.jpg?t`, `/videos/{vid}/source`; DELETE `/videos/{vid}` | C2 | status / progress, per-frame counts, annotated frames, original file |
| POST | `/videos/{vid}/camera` (`lon`, `lat`, optional `bearing_deg`, `height_m`, `fov_deg`, `range_m`, `counted_area_m2`, `walk_share`) | C2 / I1 | place the clip on the map as camera `VID-nn`: its counts replace the SIM count there (looped on the mela clock) |
| GET | `/road-density?camera_id&buffer_m=6000&walk_share&attrition_pct_km&direction=to_ghat\|from_ghat&horizon_s` | I1 | density on every road segment within the buffer, carried from that camera's flow (see MODELS.md §6) |

```bash
# your own clip as a camera on the north approach road, then the road density 6 km around it
curl -F file=@street.mp4 -F name="North road" localhost:8000/api/ops/2/videos          # -> {"id": "<vid>", ...}
curl localhost:8000/api/ops/2/videos/<vid>                                               # wait for "status": "done"
curl -X POST localhost:8000/api/ops/2/videos/<vid>/camera -H 'content-type: application/json' -d '{"lon":81.77284,"lat":17.01758}'
curl 'localhost:8000/api/ops/2/road-density?camera_id=VID-19&buffer_m=6000'
# a real VA engine pushing a count for one camera (overrides the SIM count of CAM-06)
curl -X POST localhost:8000/api/ingest/2/va -H 'content-type: application/json' \
     -d '{"camera_id":"CAM-06","person_count":1840,"timestamp":"2027-07-23T06:10:00+05:30"}'
```

## Example

```bash
curl -s localhost:8000/api/sites                                   # find the site id
curl -s -X POST localhost:8000/api/scenarios/1/runs -H 'content-type: application/json' -d '{"engine":"macro_ctm"}'
curl -N localhost:8000/api/runs/<run_id>/events                    # follow progress
curl -o report.pdf localhost:8000/api/runs/<run_id>/report.pdf
curl -F file=@survey.gpkg -F license="Survey of India – authorised use" -F type_field=class \
     -F 'type_map={"footpath":"corridor","ghat":"ghat"}' localhost:8000/api/sites/3/import
```
