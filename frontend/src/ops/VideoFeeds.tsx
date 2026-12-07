/**
 * Your own video as a camera feed (C2) and the road density it implies over a 5-6 km buffer (I1).
 *
 * Upload a clip -> person-detection VA (YOLOX) runs on the server -> "Place on map" -> click the map:
 * a camera VID-nn is created there whose counts come from the clip (looped on the mela clock).
 * The road-density panel carries the flow that camera sees along the roads around it.
 */
import { useEffect, useRef, useState } from "react";
import { Area, CartesianGrid, ComposedChart, Legend as RLegend, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useStore } from "../store";
import { ops } from "./api";
import { BAND_COLOR, fmt, useOps, useSid } from "./store";

export function VideoFeedsCard() {
  const sid = useSid();
  const { placeVideo, set } = useOps();
  const [list, setList] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [fps, setFps] = useState(2);
  const [preview, setPreview] = useState<Record<string, number>>({});
  const fileRef = useRef<HTMLInputElement>(null);

  async function load() {
    if (!sid) return;
    try {
      setList(await ops.videos(sid));
    } catch (e) {
      useStore.getState().fail(e, "Loading videos");
    }
  }
  const features = useStore((s) => s.features);
  useEffect(() => {
    load();
  }, [sid, features]);
  // poll while something is being analysed
  const pending = list?.videos?.some((v: any) => v.status === "queued" || v.status === "processing");
  useEffect(() => {
    if (!pending) return;
    const id = setInterval(load, 1500);
    return () => clearInterval(id);
  }, [pending, sid]);
  // step through the annotated frames of finished clips
  useEffect(() => {
    const id = setInterval(() => setPreview((p) => {
      const n: Record<string, number> = {};
      for (const v of list?.videos ?? []) if (v.status === "done") n[v.id] = ((p[v.id] ?? 0) + 1) % Math.max(1, v.frames_done ?? 1);
      return n;
    }), 900);
    return () => clearInterval(id);
  }, [list]);

  async function upload() {
    const f = fileRef.current?.files?.[0];
    if (!f) return;
    setBusy(true);
    try {
      await ops.uploadVideo(sid, f, name || f.name.replace(/\.[^.]+$/, ""), fps);
      useStore.getState().toast("success", "Video uploaded – person detection is running on the server");
      setName("");
      if (fileRef.current) fileRef.current.value = "";
      await load();
    } catch (e) {
      useStore.getState().fail(e, "Uploading the video");
    } finally {
      setBusy(false);
    }
  }

  async function remove(v: any) {
    if (!confirm(`Delete video "${v.name}"${v.cameras?.length ? ` (its camera(s) ${v.cameras.join(", ")} stop counting)` : ""}?`)) return;
    try {
      await ops.deleteVideo(sid, v.id);
      await useStore.getState().reloadFeatures();
      await load();
    } catch (e) {
      useStore.getState().fail(e, "Deleting the video");
    }
  }

  return (
    <div className="card" style={{ marginTop: 10 }} data-testid="video-feeds">
      <div className="card-head">
        <b>Your video as a camera feed</b>
        <span className="pill inline">real VA</span>
      </div>
      <div className="small muted">
        Upload a clip (MP4, AVI, MOV, MKV, WEBM; up to 1 GB, first 20 min analysed). People are detected in {fps} frames per second with
        {" "}YOLOX-S on the server, then place the clip on the map as a camera: its counts replace the SIM count there and
        feed the zone density and the road-density panel below.
      </div>
      <div className="row wrap" style={{ marginTop: 6 }}>
        <input ref={fileRef} type="file" accept="video/*,.avi,.mkv,.mov,.mp4,.webm" />
        <input placeholder="Name (e.g. NH-16 Kotilingala junction)" value={name} onChange={(e) => setName(e.target.value)} style={{ minWidth: 220 }} />
        <label className="small">
          frames/s{" "}
          <select value={fps} onChange={(e) => setFps(Number(e.target.value))}>
            {[1, 2, 4].map((x) => (
              <option key={x} value={x}>
                {x}
              </option>
            ))}
          </select>
        </label>
        <button onClick={upload} disabled={busy}>
          {busy ? "Uploading…" : "Upload & analyse"}
        </button>
      </div>
      {placeVideo && (
        <div className="place-hint" data-testid="place-hint">
          Click on a road on the map (2D or 3D) to place the camera.{" "}
          <button className="secondary small" onClick={() => set({ placeVideo: null })}>
            cancel
          </button>
        </div>
      )}
      <div className="list" style={{ marginTop: 8 }}>
        {(list?.videos ?? []).map((v: any) => (
          <div key={v.id} className="list-item video-item">
            {v.status === "done" ? (
              <img className="video-thumb" src={ops.videoFrameUrl(sid, v.id, preview[v.id] ?? 0)} alt={v.name} />
            ) : (
              <div className="video-thumb empty-tile small muted">{v.status === "failed" ? "failed" : `${Math.round(100 * (v.progress ?? 0))} %`}</div>
            )}
            <div style={{ flex: 1, minWidth: 0 }}>
              <div className="row spread">
                <b>{v.name}</b>
                <span className={`ops-status s-${v.status === "processing" ? "running" : v.status}`}>{v.status}</span>
              </div>
              <div className="small muted">
                {v.width}×{v.height} · {fmt(v.duration_s)} s · {v.frames_done ?? 0} frames analysed
                {v.stats?.seconds_per_frame ? ` · ${v.stats.seconds_per_frame} s/frame` : ""}
              </div>
              {v.status === "processing" && (
                <div className="progress">
                  <div style={{ width: `${Math.round(100 * (v.progress ?? 0))}%` }} />
                  <span>{Math.round(100 * (v.progress ?? 0))} %</span>
                </div>
              )}
              {v.stats && (
                <div className="small">
                  persons in view: mean <b>{v.stats.mean}</b> · p90 <b>{v.stats.p90}</b> · max <b>{v.stats.max}</b>
                </div>
              )}
              {v.stats?.dense_warning && (
                <div className="small" style={{ color: BAND_COLOR.crowded }}>
                  Very dense scene: boxes overlap, so the count is a lower bound (detectors undercount above about 2 persons/m²).
                </div>
              )}
              {v.error && <div className="small" style={{ color: BAND_COLOR.critical }}>{v.error}</div>}
              <div className="row wrap small" style={{ marginTop: 4 }}>
                {v.cameras?.length ? <span>on the map as <b>{v.cameras.join(", ")}</b></span> : <span className="muted">not on the map yet</span>}
                {v.status === "done" && (
                  <button className="small" onClick={() => set({ placeVideo: v.id })}>
                    {v.cameras?.length ? "Place another camera" : "Place on map"}
                  </button>
                )}
                <a className="small" href={ops.videoSourceUrl(sid, v.id)} target="_blank" rel="noreferrer">
                  original
                </a>
                <button className="secondary small" onClick={() => remove(v)}>
                  delete
                </button>
              </div>
            </div>
          </div>
        ))}
        {list && !list.videos?.length && <div className="small muted">No video uploaded yet.</div>}
      </div>
      {list && (
        <div className="small muted" style={{ marginTop: 6 }}>
          Detector: {list.model_licence}. {list.limits}
        </div>
      )}
    </div>
  );
}

export function RoadDensityCard() {
  const sid = useSid();
  const { live, roadDens, set, tick } = useOps();
  const features = useStore((s) => s.features);
  const vidCams: any[] = (features ?? []).filter((f: any) => f.properties?.pk_type === "camera" && f.properties?.va_video);
  const [cam, setCam] = useState<string>("");
  const [buffer, setBuffer] = useState(6);
  const [walk, setWalk] = useState(0.6);
  const [attr, setAttr] = useState(0);
  const [dir, setDir] = useState("to_ghat");
  const [auto, setAuto] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const camId = cam || vidCams[0]?.properties?.camera_id || "";

  const zoomed = useRef<string>("");
  function zoomToRoads(r: any = roadDens) {
    const pts: number[][] = (r?.segments ?? []).flatMap((x: any) => x.coords);
    if (!pts.length) return;
    const xs = pts.map((p) => p[0]);
    const ys = pts.map((p) => p[1]);
    useStore.setState({ focus: { fid: "", ts: Date.now(), bbox: [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] } });
  }

  async function compute() {
    if (!sid || !camId) return;
    try {
      const r = await ops.roadDensity(sid, { camera_id: camId, buffer_m: buffer * 1000, walk_share: walk, attrition_pct_km: attr, direction: dir });
      set({ roadDens: r });
      setErr(null);
      const k = `${camId}:${buffer}`;
      if (zoomed.current !== k) {
        zoomed.current = k;
        zoomToRoads(r);
      }
    } catch (e: any) {
      setErr(e?.message ?? String(e));
    }
  }
  useEffect(() => {
    compute();
  }, [sid, camId, buffer, walk, attr, dir]);
  useEffect(() => {
    if (auto && roadDens && tick % 2 === 0) compute();
  }, [tick]);
  useEffect(() => () => set({ roadDens: null }), []);

  const s = roadDens?.summary;
  const rows: any[] = [];
  if (roadDens?.profile) {
    for (const p of [...(roadDens.profile.downstream ?? [])].reverse()) rows.push({ x: -p.dist_m / 1000, d: p.density, band: [p.low, p.high] });
    rows.push({ x: 0, d: roadDens.camera.density, band: [roadDens.camera.density, roadDens.camera.density] });
    for (const p of roadDens.profile.upstream ?? []) rows.push({ x: p.dist_m / 1000, d: p.density, band: [p.low, p.high] });
  }

  return (
    <div className="card" style={{ marginTop: 10 }} data-testid="road-density">
      <div className="card-head">
        <b>Road density from a video camera ({buffer} km buffer)</b>
        {roadDens?.sim && <span className="pill sim">SIM ROADS</span>}
      </div>
      {!vidCams.length ? (
        <div className="small muted">Place an uploaded video on a road first (panel above).</div>
      ) : (
        <>
          <div className="row wrap small">
            <label>
              camera{" "}
              <select value={camId} onChange={(e) => setCam(e.target.value)}>
                {vidCams.map((f: any) => (
                  <option key={f.properties.camera_id} value={f.properties.camera_id}>
                    {f.properties.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              buffer{" "}
              <select value={buffer} onChange={(e) => setBuffer(Number(e.target.value))}>
                {[1, 2, 3, 4, 5, 6, 8, 10].map((k) => (
                  <option key={k} value={k}>
                    {k} km
                  </option>
                ))}
              </select>
            </label>
            <label title="Share of the carriageway pilgrims can use (vehicles, stalls, parked cars take the rest)">
              walkable share{" "}
              <input type="number" min={0.1} max={1} step={0.1} value={walk} onChange={(e) => setWalk(Number(e.target.value))} style={{ width: 56 }} />
            </label>
            <label title="People leaving (+) or joining (−) the stream per km">
              attrition %/km{" "}
              <input type="number" min={-50} max={50} step={1} value={attr} onChange={(e) => setAttr(Number(e.target.value))} style={{ width: 56 }} />
            </label>
            <select value={dir} onChange={(e) => setDir(e.target.value)}>
              <option value="to_ghat">stream walking to the ghats</option>
              <option value="from_ghat">stream walking away from the ghats</option>
            </select>
            <button className="secondary small" onClick={() => zoomToRoads()}>
              zoom map to roads
            </button>
            <label className="check small">
              <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> follow the clip
            </label>
          </div>
          {err && <div className="small" style={{ color: BAND_COLOR.critical }}>{err}</div>}
          {roadDens && (
            <>
              <div className="kpis" style={{ marginTop: 6 }}>
                <div className="kpi">
                  <div className="kpi-v">{roadDens.camera.density.toFixed(2)}</div>
                  <div className="kpi-l">p/m² at the camera ({roadDens.clock})</div>
                </div>
                <div className="kpi">
                  <div className="kpi-v">{fmt(roadDens.camera.flow_pph)}</div>
                  <div className="kpi-l">persons/h passing ({roadDens.camera.width_m} m walkable)</div>
                </div>
                <div className="kpi" style={{ borderColor: BAND_COLOR[s.max_density >= roadDens.limits?.critical ? "critical" : s.max_density >= roadDens.limits?.crowded ? "crowded" : "normal"] }}>
                  <div className="kpi-v">{s.max_density?.toFixed(2)}</div>
                  <div className="kpi-l">
                    max p/m² · {s.max_at} ({fmt(s.max_dist_m)} m)
                  </div>
                </div>
                <div className="kpi">
                  <div className="kpi-v">{fmt(s.persons_on_roads)}</div>
                  <div className="kpi-l">persons on {s.road_km} km of road</div>
                </div>
                <div className="kpi" style={s.bottlenecks ? { borderColor: BAND_COLOR.critical } : undefined}>
                  <div className="kpi-v">{s.bottlenecks}</div>
                  <div className="kpi-l">bottleneck segments{s.queue_segments ? ` · ${s.queue_segments} queued` : ""}</div>
                </div>
              </div>
              <ResponsiveContainer width="100%" height={180}>
                <ComposedChart data={rows} margin={{ top: 6, right: 8, bottom: 0, left: -18 }}>
                  <CartesianGrid stroke="#eef1f5" />
                  <XAxis dataKey="x" type="number" domain={["dataMin", "dataMax"]} tick={{ fontSize: 10 }} tickFormatter={(v) => `${v} km`} />
                  <YAxis tick={{ fontSize: 10 }} />
                  <Tooltip
                    labelFormatter={(v: any) => `${Number(v) < 0 ? "towards ghats" : Number(v) > 0 ? "away from ghats" : "camera"} ${Math.abs(Number(v)).toFixed(1)} km`}
                    formatter={(v: any) => (Array.isArray(v) ? `${v[0]?.toFixed(2)}–${v[1]?.toFixed(2)}` : Number(v).toFixed(2)) + " p/m²"}
                  />
                  <RLegend wrapperStyle={{ fontSize: 10 }} />
                  <Area dataKey="band" stroke="none" fill="#93c5fd" fillOpacity={0.35} isAnimationActive={false} name="uncertainty" />
                  <Line dataKey="d" stroke="#1d5fd6" dot={false} strokeWidth={2} isAnimationActive={false} name="max density per 100 m" />
                  <ReferenceLine x={0} stroke="#0b1f4b" label={{ value: "camera", fontSize: 10, position: "top" }} />
                  {roadDens.limits && <ReferenceLine y={roadDens.limits.crowded} stroke={BAND_COLOR.crowded} strokeDasharray="4 3" />}
                  {roadDens.limits && <ReferenceLine y={roadDens.limits.critical} stroke={BAND_COLOR.critical} strokeDasharray="4 3" />}
                </ComposedChart>
              </ResponsiveContainer>
              <div className="small muted">
                Left of the camera: towards the ghats; right: away. Map: road segments coloured by density band, dashed = queue behind a bottleneck.
                {" "}{roadDens.method} Uncertainty {roadDens.params.uncertainty}.
              </div>
              {live && !live.cameras?.some((c: any) => c.camera_id === camId && c.status === "online") && (
                <div className="small" style={{ color: BAND_COLOR.crowded }}>This camera is offline in the live state.</div>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}
