# Live video feeds

Put a video here together with a camera file of the same name, then click **Video Analytics ▸ Rescan folder**
(or restart the server). You can also do it from the portal: **Video Analytics ▸ Add video feed**.

```
video_feeds/
  pushkarghat-east.mp4
  pushkarghat-east.json
```

`pushkarghat-east.json`:

```json
{
  "name": "Pushkar Ghat east",
  "lon": 81.76715, "lat": 17.00641,
  "height_m": 8,
  "azimuth_deg": 210,
  "tilt_deg": 28,
  "hfov_deg": 70,
  "counting_range_m": 40
}
```

| Key | Meaning |
|---|---|
| `lon`, `lat` | Camera position (WGS 84). Not needed when `camera_id` links an existing twin camera. |
| `height_m` | Mount height above the ground the people stand on. |
| `azimuth_deg` | Viewing direction, degrees clockwise from north. |
| `tilt_deg` | How far the camera looks down from horizontal. |
| `hfov_deg` | Horizontal field of view of the lens. |
| `counting_range_m` | People further away than this are not counted (too small / inaccurate). |
| `camera_id` | Optional: an existing twin camera (e.g. `CAM-PG-01`) whose simulated feed this video replaces. |
| `video` | Optional: another file name, or a stream address `rtsp://…` / `http://…`. |
| `interval_s` | Optional: seconds between analysed frames (default 2). |
| `min_confidence` | Optional: detector score threshold (default 0.35). |
| `gcps` | Optional: ≥ 6 surveyed control points `[{"px": [u, v], "ground": [lon, lat]}, …]` for a surveyed calibration instead of the pose. |

Files play in real time and loop. People are detected with YOLOX-S (downloaded once, ~36 MB, into
`backend/data/models/`; on a blocked network copy `yolox_s.onnx` there by hand) or with OpenCV HOG as a fallback.
Videos in this folder are not committed to git.
