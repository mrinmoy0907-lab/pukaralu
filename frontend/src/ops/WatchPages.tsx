import { useEffect, useState } from "react";
import { useStore } from "../store";
import { ops } from "./api";
import { download, PageHead, SimNote, StatusChip, ZoneSelect } from "./common";
import { fmt, useOps, useSid } from "./store";
import { RoadDensityCard, VideoFeedsCard } from "./VideoFeeds";

// ======================================================================== C1
export function CameraPlanningPage() {
  const sid = useSid();
  const { coverage, loadCoverage, layers, set, act } = useOps();
  const reloadFeatures = useStore((s) => s.reloadFeatures);
  const [include, setInclude] = useState("all");
  useEffect(() => {
    if (sid) loadCoverage(include);
    set({ layers: { ...useOps.getState().layers, cameras: true, cones: true, blind: true } });
  }, [sid, include]);
  const sm = coverage?.summary;

  async function autoPlace() {
    const r = await act(ops.autoPlace(sid));
    if (r) {
      useStore.getState().toast("success", `${r.added.length} proposed camera(s) added – review and move them on the map`);
      await reloadFeatures();
      setTimeout(() => loadCoverage(include), 400);
    }
  }

  return (
    <div>
      <PageHead code="C1" title="Camera Planning & Coverage" sub="Viewshed of every camera against buildings and obstructions; blind spots, uncovered risk points, duplicate coverage." />
      <div className="row spread">
        <div className="seg">
          <button className={include === "all" ? "active" : ""} onClick={() => setInclude("all")}>
            Existing + proposed
          </button>
          <button className={include === "existing" ? "active" : ""} onClick={() => setInclude("existing")}>
            Existing only
          </button>
        </div>
        <div className="row">
          <label className="check small">
            <input type="checkbox" checked={layers.cones} onChange={(e) => set({ layers: { ...layers, cones: e.target.checked } })} /> cones
          </label>
          <label className="check small">
            <input type="checkbox" checked={layers.blind} onChange={(e) => set({ layers: { ...layers, blind: e.target.checked } })} /> blind spots
          </label>
        </div>
      </div>
      {sm && (
        <div className="kpis">
          <div className="kpi">
            <div className="kpi-v">{sm.area_covered_pct} %</div>
            <div className="kpi-l">Crowd area covered</div>
          </div>
          <div className="kpi">
            <div className="kpi-v">
              {sm.existing} <small>+{sm.proposed} proposed</small>
            </div>
            <div className="kpi-l">Cameras ({sm.offline} offline)</div>
          </div>
          <div className={`kpi ${sm.risk_points_uncovered ? "warn" : ""}`}>
            <div className="kpi-v">{sm.risk_points_uncovered}</div>
            <div className="kpi-l">Risk points not covered</div>
          </div>
        </div>
      )}
      <div className="small muted">{coverage?.method}</div>
      <h4>Zones</h4>
      <table className="tbl">
        <thead>
          <tr>
            <th>Zone</th>
            <th>Covered</th>
            <th>Blind</th>
            <th>Cameras</th>
          </tr>
        </thead>
        <tbody>
          {(coverage?.zones ?? [])
            .filter((z: any) => z.level === "area")
            .sort((a: any, b: any) => a.covered_pct - b.covered_pct)
            .map((z: any) => (
              <tr key={z.zone_id} className={z.covered_pct < 30 ? "warn-row" : ""}>
                <td>{z.name}</td>
                <td>{z.covered_pct} %</td>
                <td>{fmt(z.blind_m2)} m²</td>
                <td>{z.cameras.join(", ") || "–"}</td>
              </tr>
            ))}
        </tbody>
      </table>
      <h4>Risk points (gates, chokepoints, steps)</h4>
      <div className="list">
        {(coverage?.risk_points ?? []).map((r: any) => (
          <div key={r.id} className="list-item">
            <span>
              {r.name} <span className="muted small">{r.kind}</span>
            </span>
            {r.covered ? <span className="pill ok">{r.covered_by.join(", ")}</span> : <span className="pill warn">not covered</span>}
          </div>
        ))}
      </div>
      {coverage?.duplicates?.length > 0 && (
        <>
          <h4>Duplicate coverage</h4>
          <div className="small">
            {coverage.duplicates.map((d: any) => (
              <div key={d.a + d.b}>
                {d.a} ↔ {d.b}: {d.overlap_pct} % of the smaller view overlaps – consider re-aiming one.
              </div>
            ))}
          </div>
        </>
      )}
      <h4>Cameras</h4>
      <table className="tbl">
        <thead>
          <tr>
            <th>Camera</th>
            <th>Stage</th>
            <th>Zone</th>
            <th>Counted</th>
            <th>Occl.</th>
          </tr>
        </thead>
        <tbody>
          {(coverage?.cameras ?? []).map((c: any) => (
            <tr key={c.fid} onClick={() => useStore.getState().set({ selected: c.fid, focus: { fid: c.fid, ts: Date.now() } })} style={{ cursor: "pointer" }}>
              <td>
                {c.camera_id} <StatusChip s={c.live_status ?? c.status} />
              </td>
              <td>{c.stage}</td>
              <td>{c.zone_id ?? "–"}</td>
              <td>{fmt(c.counted_area_m2)} m²</td>
              <td>{c.occluded_pct} %</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="small muted">Click a camera to edit height, bearing, FOV, tilt, range and stage in the inspector; the coverage updates on save.</div>
      <div className="row wrap" style={{ marginTop: 8 }}>
        <button className="small" onClick={autoPlace}>
          Propose cameras for uncovered areas
        </button>
        <button className="secondary small" onClick={() => useStore.getState().set({ drawType: "camera", view: "2d" })}>
          Place a camera
        </button>
        <button className="secondary small" onClick={() => download(`/api/ops/${sid}/cameras/export.csv`)}>
          Camera register CSV
        </button>
        <button className="secondary small" onClick={() => download(`/api/ops/${sid}/cameras/export.geojson`)}>
          GeoJSON
        </button>
      </div>
    </div>
  );
}

// ======================================================================== C2
export function CameraFrame({ sid, cam, tick, onWall, small }: { sid: number; cam: string; tick: number; onWall?: () => void; small?: boolean }) {
  return (
    <div className={`cam-tile ${small ? "small" : ""}`}>
      <img src={ops.frameUrl(sid, cam, tick)} alt={cam} />
      {onWall && (
        <button className="small cam-wall-btn" onClick={onWall} title="Send to video wall">
          ⇪ wall
        </button>
      )}
    </div>
  );
}

export function LiveCamerasPage() {
  const sid = useSid();
  const role = useStore((s) => s.role);
  const { live, zoneId, set, tick, act } = useOps();
  const [near, setNear] = useState<any[]>([]);
  const zid = zoneId ?? live?.zones?.find((z: any) => z.level === "area" && z.measured)?.zone_id ?? null;
  const zone = live?.zones?.find((z: any) => z.zone_id === zid);
  const wall: (string | null)[] = live?.wall?.tiles ?? [null, null, null, null];

  useEffect(() => {
    if (!sid || !zid) return;
    ops.zone(sid, zid).then(async (d) => {
      const g = d.geometry;
      const ring = g?.type === "Polygon" ? g.coordinates[0] : g?.coordinates?.[0]?.[0];
      if (!ring) return;
      const lon = ring.reduce((a: number, p: number[]) => a + p[0], 0) / ring.length;
      const lat = ring.reduce((a: number, p: number[]) => a + p[1], 0) / ring.length;
      setNear((await ops.nearest(sid, lon, lat, 6)).cameras);
    });
  }, [sid, zid]);

  function toWall(cam: string) {
    const free = wall.findIndex((t) => !t);
    const tiles = [...wall];
    tiles[free >= 0 ? free : 0] = cam;
    act(ops.setWall(sid, tiles), `${cam} sent to the video wall`);
  }

  return (
    <div>
      <PageHead
        code="C2"
        title="Live Camera Overlay"
        sub="Pick a zone or a point: the nearest cameras that can actually see it, their live frames and VA counts."
        right={
          <a className="small" href="#/wall" target="_blank" rel="noreferrer">
            Open video wall ↗
          </a>
        }
      />
      <SimNote>No VMS is connected: frames of the registry cameras are synthetic images drawn from the SIM VA count. Upload your own video below to run real person detection on it and place it on the map as a camera.</SimNote>
      <div className="row" style={{ margin: "8px 0" }}>
        <ZoneSelect value={zid} onChange={(v) => set({ zoneId: v })} />
        {zone && <span className="small muted">{zone.density?.toFixed(2) ?? "–"} p/m²</span>}
      </div>
      <div className="cam-grid">
        {near.map((c: any) => (
          <div key={c.camera_id}>
            <CameraFrame sid={sid} cam={c.camera_id} tick={tick} onWall={() => toWall(c.camera_id)} small />
            <div className="row spread small">
              <span>
                <b>{c.camera_id}</b> {fmt(c.distance_m)} m {c.covers_point ? "· sees it" : ""}
              </span>
              <span className="row">
                <button
                  className="secondary small"
                  title="Raise an incident from this camera"
                  onClick={() => {
                    const t = prompt(`Incident seen on ${c.camera_id}:`, "Crowd pushing near barricade");
                    if (t) act(ops.newAlert(sid, role, { title: t, camera_id: c.camera_id, zone_id: c.zone_id ?? zid, severity: "medium", lon: c.lon, lat: c.lat }), "Incident raised");
                  }}
                >
                  !
                </button>
                <button
                  className="secondary small"
                  title="Report camera fault to the Camera SI (U11)"
                  onClick={() => act(ops.newAlert(sid, role, { title: `Camera fault: ${c.camera_id}`, type: "camera_offline", camera_id: c.camera_id, severity: "low", lon: c.lon, lat: c.lat }), "Maintenance ticket raised")}
                >
                  🔧
                </button>
              </span>
            </div>
          </div>
        ))}
        {near.length === 0 && <div className="muted small">No camera near this zone.</div>}
      </div>
      <VideoFeedsCard />
      <RoadDensityCard />
      <h4>Video wall</h4>
      <div className="cam-grid">
        {wall.map((cam, i) => (
          <div key={i} className="wall-slot">
            {cam ? <CameraFrame sid={sid} cam={cam} tick={tick} small /> : <div className="muted small empty-tile">empty</div>}
            {cam && (
              <button
                className="secondary small"
                onClick={() => {
                  const tiles = [...wall];
                  tiles[i] = null;
                  act(ops.setWall(sid, tiles));
                }}
              >
                remove
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

/** Full-screen video wall (route #/wall) for the ICCC display. */
export function VideoWall() {
  const site = useStore((s) => s.site);
  const { live, tick, refresh } = useOps();
  useEffect(() => {
    const id = setInterval(refresh, 3000);
    refresh();
    return () => clearInterval(id);
  }, [site?.id]);
  const tiles: (string | null)[] = live?.wall?.tiles ?? [];
  return (
    <div className="video-wall">
      <div className="wall-bar">
        <b>Video wall</b> · {site?.name} · {live?.clock} <span className="pill sim">SIM FEEDS</span>
      </div>
      <div className="wall-grid">
        {tiles.map((cam, i) => (
          <div key={i} className="wall-cell">
            {cam && site ? <img src={ops.frameUrl(site.id, cam, tick)} alt={cam} /> : <span>empty</span>}
          </div>
        ))}
      </div>
    </div>
  );
}

export default function Pages({ tab }: { tab: string }) {
  if (tab === "cameras") return <CameraPlanningPage />;
  if (tab === "live") return <LiveCamerasPage />;
  return null;
}
