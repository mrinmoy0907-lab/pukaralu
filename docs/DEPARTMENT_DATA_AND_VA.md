# Department data folder, live video analytics and the Pro model

## 1. Department data folder (`D:\pushkaralu`)

`run.bat` uses `D:\pushkaralu` when that folder exists (the project VM); otherwise it uses the app's own
`pushkaralu_data` folder. You can also set `PK_DATA_FOLDER` to any folder. Git ignores this folder.

The portal reads the files as they are. It never changes or moves them. It checks the folder every 15 seconds
(`PK_DATA_WATCH_S`), so a file you add, change or remove is picked up without a restart. You can also press
**Data Folder → Read folders again**. If a file cannot be read, the list says why.

```
pushkaralu/
  map_layers/
    boundaries/     APSAC study-area boundary (KMZ), ULB / sector boundaries
    ghats_river/    ghat outlines, steps, bathing areas, river edge
    holding_areas/  holding areas
    parking/        satellite / peripheral / city parking
    roads_routes/   approach corridors, shuttle and pilgrim routes, diversions
    utilities/  emergency/  flood/  buildings/  other/
  cameras/          camera lists, .xlsx / .csv: a name column plus lat / long (or one "lat, long" column; DMS is accepted)
  live_cameras/     RTSP camera list for the local model (see 2)
  videos/           CCTV clips; the camera is the part of the file name before "_<date>", or the sub-folder name
  va_counts/        counts from the VA vendor: camera, time, count (optional area_m2 / density)
  tables/           any other Excel / CSV; rows with lat / long also appear on the map
  documents/        PDF, Word, images: listed for download
```

**Map layers.** Accepted formats are KML, KMZ, Shapefile (.shp with its .dbf, .shx and .prj, or zipped),
GeoJSON, GeoPackage and FlatGeobuf. Any coordinate system works: layers are converted to WGS 84. A shapefile
without a .prj is read as UTM 44 N. Attributes that ArcGIS stores inside a KML description table are
unpacked into normal attributes. The layers appear on the 2D and 3D maps in their purpose colour; the
boundary is drawn as a dashed line.

**Shapes that change the twin.** A polygon in `ghats_river`, `holding_areas` or `parking` whose name matches a
twin area (for example `Holding Area West`) replaces that area's outline. The area, safe capacity and crowd
model follow the new outline. Remove the file and the original outline comes back.

## 2. Live cameras: local model on RTSP

Put the list in `live_cameras/*.csv` (or `.json`), or add cameras in **Video Analytics → Live Cameras · Local**:

```
name,url,camera_id,area_m2,pedestrian_only,interval_s
Main Ghat,rtsp://user:password@10.0.0.11:554/stream1,CAM-05,,no,2
```

- **Placing the camera.** `camera_id` links the stream to a twin camera, and the stream's counts replace that
  camera's SIM count. Without `camera_id`, give `lon` and `lat` and a new twin camera is made at that point.
- **Optional settings.** `area_m2` is the ground the camera sees, used for density. `pedestrian_only` set to
  yes makes any vehicle raise an alert. `loiter_s` is the loitering time (default 180 s).
- **Passwords stay on the server.** The portal shows each address with the password hidden.

Each stream has its own reader, which keeps only the newest frame and reconnects by itself when the stream
drops. One analyser goes round all the cameras. It runs YOLOX-S (COCO, ONNX, on the CPU) plus a tracker and
produces:

| Analytic | How | Alert |
|---|---|---|
| People count and crowd density | person detector; density = count / ground area (bands < 2, 2–4, 4–5, > 5 p/m²) | density rules |
| Crowd surge | count now compared with 2–5 minutes ago | `va_crowd_surge` |
| Reverse / counter flow | tracked direction against the main flow | `va_counter_flow` |
| Loitering | dwell time in one place | `va_loitering` |
| Person fall / slip | tracked box turns wider than tall | `va_fall` |
| Abandoned object | bag still for 60 s with nobody near it | `unattended_object` |
| Person encircled (women-safety cue) | 4 or more people tightly around one person in a thin scene | `va_encircled` |
| Weapon (knife) | COCO knife, seen on 2 frames in a row | `va_weapon` |
| Vehicle count by class, traffic jam, vehicle in a pedestrian area | vehicle tracks | `traffic_jam`, `va_vehicle_intrusion` |
| Camera health | no picture, frozen picture, covered lens | `camera_offline`, `va_camera_tamper` |

What the cameras find goes into the twin the same way SIM data does. Counts drive zone density, the forecast and
the density alerts. Events go to the VA events log and become alerts with SOP actions.

Fire and smoke, violence, intrusion / edge crossing, water level, ANPR and watch-list matches come from the Pro
model. When no live camera and no Pro model alert covers an analytic, SIM events keep it running. They are
labelled SIM and raise no alerts. **VA Overview** shows the source of every analytic right now: Local model,
Pro model or SIM.

## 3. Pro model (Metafusion)

Set this up in **Video Analytics → Pro Model**:

1. **API link.** Enter the API address and key, the mode (`off` / `dry-run` / `live`), our address as the
   platform reaches it, the webhook security (token or sender IP allow-list) and the service account. The key
   and passwords stay on the server, in `var/promodel.json`. The page shows only whether each one is set.
2. **API document.** Attach the vendor's API document (PDF, Word, ...). It is kept on the server for reference.
3. **Analytics to subscribe.** Pick the vendor tasks. The defaults are crowd estimation and count, abandoned
   bag, slip, loitering, woman in isolation, water level, fire and smoke, traffic congestion, edge crossing and
   weapon.
4. **Cameras.** **Read cameras** calls `GET /api/third-party/v1/cameras`. Cameras are matched to twin cameras
   by name, or by distance (50 m or less), and you can change any link by hand. **Preview registration** and
   **Register** (live mode only) call `POST /api/third-party/v1/iccc`.

The vendor sends alerts to `POST /api/promodel/alerts`:

- **Authentication.** Each call carries a bearer token: either the webhook key, or a token from
  `POST /api/promodel/token` with the service account.
- **What happens to an alert.** It is stored unchanged in `var/promodel_alerts.jsonl` and then mapped to its
  twin camera. Crowd counts replace that camera's SIM count, and OVERCROWD raises a surge alert. Other tasks
  become VA events and alerts.
- **Testing.** **Send a test alert** checks the whole path without the vendor.

For the vendor to reach the portal from another machine, start it with `PK_HOST=0.0.0.0`.

## 4. Story builder

**Start → Story & Demo Run** tells the demonstration along the proposal's modules M1–M12 and its PoC plan:

- 3D twin and layers
- planning temporary infrastructure
- crowd simulation with actionable outputs
- camera and VA integration

Every step has what to say, the screens to open and, if wanted, a drill (surge, river rise, ...). **Play** opens
the step's screen and starts its drill. You can edit, reorder, add or delete steps, and export or import the
whole story as JSON.

## 5. Sign-in

The login page uses the Pushkaralu artwork.

- **With `PK_AUTH_REQUIRED=1`.** The server checks the user name and password. The first administrator comes
  from `PK_ADMIN_PASSWORD`.
- **Without it (demo mode).** Pick a demo user (operator, supervisor, commander, planner, traffic, field or
  admin) and sign in with the password `pushkaralu123`. Each user opens on the screens for that user type.

## Map

Every screen uses the same map component as the Nashik twin (MapLibre GL):

* **Layers** button: operational layers (crowd density by zone, cameras, view cones, blind spots, road traffic, vehicles,
  alerts, layout groups, simulation overlays), the data-folder layers folder by folder (the APSAC boundary is on by
  default), base-map swatches (ortho imagery, street map, light, dark, terrain, twin only, plus more), opacity,
  offline place names, street names over the twin, coordinates, 3D buildings (tilted view) and terrain + hillshade.
* **2D / 3D**, full-screen button, the coordinates bar with OSM / Google links.
* Tiles go through the portal's cache (`/api/tiles/...`, kept under `var/derived/opendata`); when the server has no
  internet route the browser fetches them directly.
* **Data Folder → Open map data**: fetch OSM place and road names, OSM buildings and terrain for the site, or import
  Google Open Buildings / Microsoft / Overture building files. Fetched data is kept for offline use.
* Planning Workbench and Ghats, Areas & Facilities keep the drawing map (draw zone, obstruction, gate, edit).
