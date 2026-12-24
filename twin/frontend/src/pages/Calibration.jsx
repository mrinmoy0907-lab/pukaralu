import Icon from '../components/Icon'
import React, { useEffect, useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Field, Kpi, PageHead, Table, Tabs, useBusy } from '../components/ui'
import { AOI, baseLayers, fc, pt } from '../mapstyle'

const errColor = (e) => (e == null ? '#7f8c8d' : e <= 0.25 ? '#2ecc71' : e <= 0.5 ? '#f1c40f' : '#e74c3c')
const poly = (pts) => (pts || []).map((p) => p.join(',')).join(' ')

export default function Calibration() {
  const { layers: L, toast, reloadLayers } = useLive()
  const role = auth.user.role
  const list = useAsync(() => api.get('/api/calibration'), [], 15000)
  const [aoi, setAoi] = useState('AOI-1')
  const [flt, setFlt] = useState('')
  const [sel, setSel] = useState(null)
  const [gcps, setGcps] = useState(null)
  const [tab, setTab] = useState('frame')
  const [reg, setReg] = useState(null)
  const [busy, run] = useBusy()
  const det = useAsync(() => (sel ? api.get(`/api/calibration/${sel}`) : Promise.resolve(null)), [sel])
  const d = det.data
  const versions = d?.calibration?.versions || []
  const [verSel, setVerSel] = useState(null)
  useEffect(() => { setGcps(null); setVerSel(null); setReg(null) }, [sel])
  const ver = versions.find((v) => v.version === verSel) || versions.at(-1)
  const shownPts = gcps || ver?.fit?.points?.length ? (gcps || ver.fit.points) : (ver?.gcps || [])
  const rows = (list.data?.cameras || []).filter((c) => c.aoi === aoi && (!flt || c.status === flt))

  const act = (fn, msg) => run(async () => { try { const r = await fn(); msg && toast(typeof msg === 'function' ? msg(r) : msg, 'ok'); det.reload(); list.reload(); return r } catch (e) { toast(e.message, 'danger') } })

  const mapLayers = useMemo(() => {
    if (!L) return []
    const out = [...baseLayers(L, { network: false })]
    out.push({ id: 'mon-all', type: 'fill', data: L.monitored, paint: { 'fill-color': '#2ecc71', 'fill-opacity': 0.1, 'fill-outline-color': '#2ecc71' } })
    out.push({ id: 'cams', type: 'circle', data: L.cameras, filter: ['!', ['get', 'planned']], paint: { 'circle-radius': ['case', ['==', ['get', 'id'], sel || ''], 8, 4],
      'circle-color': ['match', ['get', 'calib_status'], 'Calibrated', '#2ecc71', 'Pending calibration', '#f1c40f', 'Needs recalibration', '#e67e22', '#7f8c8d'], 'circle-stroke-color': '#0b1424', 'circle-stroke-width': 1 },
      onClick: (f) => setSel(f.properties.id), tooltip: (p) => `<b>${p.id}</b> ${p.video_system_id || ''}<br>${p.calib_status} · tilt ${p.tilt_deg}°` })
    if (L.tripwires) out.push({ id: 'trip', type: 'line', data: L.tripwires, paint: { 'line-color': '#00e5ff', 'line-width': 3 }, tooltip: (p) => `Tripwire ${p.gate_id} (${p.camera_id})` })
    if (ver?.roi_ground) out.push({ id: 'roi', type: 'line', data: { type: 'Feature', geometry: ver.roi_ground, properties: {} }, paint: { 'line-color': '#f39c12', 'line-width': 2, 'line-dasharray': [2, 1] } })
    if (ver?.monitored) out.push({ id: 'mon', type: 'fill', data: { type: 'Feature', geometry: ver.monitored, properties: {} }, paint: { 'fill-color': '#2ecc71', 'fill-opacity': 0.35 } })
    if (d) (d.danger_zones || []).forEach((z) => out.push({ id: 'dz-' + z.id, type: 'fill', data: { type: 'Feature', geometry: z.geometry, properties: { id: z.id } }, paint: { 'fill-color': '#e74c3c', 'fill-opacity': 0.5 }, tooltip: () => `Danger zone ${z.id}` }))
    if (shownPts?.length) out.push({ id: 'gcp', type: 'circle', data: fc(shownPts.filter((g) => g.ground).map((g, i) => pt(g.ground[0], g.ground[1], { n: i + 1, err: g.err_m ?? null, c: errColor(g.err_at_30_m), inlier: g.inlier !== false }))),
      paint: { 'circle-radius': 5, 'circle-color': ['get', 'c'], 'circle-stroke-color': ['case', ['get', 'inlier'], '#fff', '#e74c3c'], 'circle-stroke-width': 2 },
      tooltip: (p) => `GCP ${p.n}${p.err != null ? ` · error ${p.err} m` : ''}${p.inlier ? '' : ' (outlier – RANSAC)'}` })
    return out
  }, [L, sel, ver, d, shownPts])

  const s = list.data?.summary
  const R = list.data?.rules
  const W = d?.image.width || 1920, H = d?.image.height || 1080
  const cam = d?.camera
  return (
    <div className="page">
      <PageHead title="Camera calibration (image ground)" tag="SIM control points"
        desc="P-09 · Register each camera (video-system ID, position, height, azimuth, tilt, FoV, resolution) → pick ≥ 6 control points on the frame and the ortho → fit a homography (normalised DLT + RANSAC) → accept if reprojection error ≤ 0.5 m at 30 m → R8 approves a version. Monitored area = ROI ∩ walkable ∩ counting range. Only Calibrated cameras on their preset feed density; earlier versions are kept for replay."
        actions={['R7', 'R8'].includes(role) && <button onClick={() => api.download('/api/calibration_export', 'pushkaralu_calibration_IF01-IF06.json')}><Icon name="download" size={14} />Export to CV partner (IF-01…06)</button>} />
      {s && <div className="kpis">
        <Kpi label="Calibrated" value={`${s.calibrated}/${s.total}`} sub="cameras feeding density" color={s.calibrated < s.total ? 'var(--moderate)' : undefined} />
        <Kpi label="Min control points" value={R.min_points} /><Kpi label="Max error at 30 m" value={`${R.max_err_m_at_30} m`} /><Kpi label="Counting range" value={`${R.counting_range_m} m`} />
        <Kpi label="CRS" value="EPSG:32644" sub="analysis · EPSG:4326 exchange" />
      </div>}
      <div className="split-l">
        <div className="col">
          <Card flush title={<div className="row">{['AOI-1', 'AOI-2'].map((a) => <button key={a} className={'sm ' + (aoi === a ? 'primary' : '')} onClick={() => setAoi(a)}>{a}</button>)}
            <select value={flt} onChange={(e) => setFlt(e.target.value)} aria-label="Filter by status"><option value="">All status</option><option>Calibrated</option><option>Pending calibration</option><option>Needs recalibration</option></select></div>}>
            <Table maxHeight={300} rows={rows} rowKey={(r) => r.camera_id} selected={sel} onRow={(r) => setSel(r.camera_id)} cols={[
              { h: 'Camera', r: (r) => <><b>{r.camera_id}</b><div className="muted" style={{ fontSize: 10.5 }}>{r.video_system_id} · {r.type}</div></> },
              { h: 'Status', r: (r) => <><Badge v={r.status === 'Calibrated' ? 'Calibrated' : r.status === 'Pending calibration' ? 'Medium' : 'High'}>{r.status}</Badge>{r.on_preset === false && <Badge v="LowConf">off preset</Badge>}</> },
              { h: 'v', r: (r) => r.active_version || '—' }, { h: 'RMSE m', r: (r) => r.rmse_m ?? '—' }, { h: 'Area m²', r: (r) => r.monitored_area_m2 ? Math.round(r.monitored_area_m2) : '—' }]} />
          </Card>
          {d && (
            <Card title={`${cam.id} · ${cam.name}`} right={<Badge v={cam.calib_status === 'Calibrated' ? 'Calibrated' : 'Medium'}>{cam.calib_status}</Badge>}>
              <div style={{ fontSize: 12.5 }} className="muted">{cam.video_system_id} · h {cam.height_m} m · az {cam.azimuth}° · tilt {cam.tilt_deg}° · HFoV {cam.fov_deg}° / VFoV {cam.vfov_deg}° · {W}×{H}px · {cam.type}{cam.presets && ` · presets ${cam.presets.join(', ')}`}</div>
              <div className="muted" style={{ fontSize: 11 }}>Survey: {Object.entries(cam.survey || {}).map(([k, v]) => `${k} ${v}`).join(' · ')}</div>
              <div className="row" style={{ marginTop: 8 }}>
                {role === 'R7' || role === 'R8' ? <>
                  <button disabled={busy} onClick={() => act(async () => { const r = await api.post(`/api/calibration/${sel}/autopick`, { n: 8 }); setGcps(r.gcps); setTab('frame'); return r }, (r) => `${r.gcps.length} control points picked (SIM)`)}>Pick control points (SIM)</button>
                  <button className="primary" disabled={busy || !gcps} onClick={() => act(async () => { const r = await api.post(`/api/calibration/${sel}/compute`, { gcps }); setGcps(null); setVerSel(r.version); return r }, (r) => r.accepted ? `v${r.version} fitted – RMSE ${r.rmse_m} m – ready for R8 approval` : `v${r.version} rejected: ${r.reason}`)}>Compute homography</button>
                  <button className="ghost" onClick={() => setReg(reg ? null : { video_system_id: cam.video_system_id, height_m: cam.height_m, azimuth: cam.azimuth, tilt_deg: cam.tilt_deg, fov_deg: cam.fov_deg, vfov_deg: cam.vfov_deg, resolution_px: cam.resolution_px })}>Registry</button>
                </> : <span className="muted">R7 GIS planner edits · R8 approves</span>}
                {role === 'R8' && ver && ver.status === 'Draft' && ver.accepted && <button className="ok" disabled={busy} onClick={() => act(() => api.post(`/api/calibration/${sel}/approve`, { version: ver.version }), (r) => `v${r.active_version} approved – monitored area ${Math.round(r.monitored_area_m2)} m²`).then(reloadLayers)}>Approve v{ver.version} (R8)</button>}
                {cam.type === 'PTZ' && ['R2', 'R7', 'R8'].includes(role) && <button className="sm" onClick={() => act(() => api.post(`/api/calibration/${sel}/preset`, { on_preset: !cam.on_preset }), cam.on_preset ? 'PTZ moved off preset – counts excluded from density' : 'PTZ back on preset').then(reloadLayers)}>{cam.on_preset ? 'Move PTZ off preset (SIM)' : 'Return PTZ to preset'}</button>}
              </div>
              {reg && <div style={{ marginTop: 8 }}>
                <div className="form">{Object.keys(reg).map((k) => <Field key={k} label={k}><input value={reg[k] ?? ''} onChange={(e) => setReg({ ...reg, [k]: e.target.value })} /></Field>)}</div>
                <div className="row" style={{ marginTop: 6 }}><button className="primary sm" onClick={() => act(() => api.put(`/api/calibration/${sel}/registry`, reg), 'Registry saved – camera needs recalibration').then(() => setReg(null))}>Save registry</button><span className="muted" style={{ fontSize: 11 }}>Any change sets the camera to Needs recalibration.</span></div>
              </div>}
              <h3 style={{ margin: '10px 0 4px', fontSize: 13 }}>Versions</h3>
              <Table rows={[...versions].reverse()} rowKey={(v) => v.version} selected={ver?.version} onRow={(v) => { setVerSel(v.version); setGcps(null) }} cols={[
                { h: 'v', k: 'version' }, { h: 'Status', r: (v) => <Badge v={v.status} /> }, { h: 'Points', r: (v) => v.gcps?.length },
                { h: 'RMSE', r: (v) => v.rmse_m ?? '—' }, { h: '@30 m', r: (v) => v.max_err_at_30_m ?? '—' }, { h: 'By', r: (v) => <span style={{ fontSize: 11 }}>{v.created_by}{v.approved_by ? ` / ${v.approved_by}` : ''}</span> },
                { h: 'Note', r: (v) => <span style={{ fontSize: 11 }} className={v.accepted ? 'muted' : 'err'}>{v.reason || (v.accepted ? 'meets limit' : '')}</span> }]} />
            </Card>
          )}
        </div>
        <div className="col">
          {d && <Tabs value={tab} onChange={setTab} tabs={[{ id: 'frame', label: 'Camera frame' }, { id: 'map', label: 'Ground (ortho)' }]} />}
          {(!d || tab === 'map') && <TwinMap center={d?.location || AOI[aoi].center} zoom={d ? 18.3 : AOI[aoi].zoom} flyTo={d ? { center: d.location, zoom: 18.3, k: sel } : { ...AOI[aoi], k: aoi }} layers={mapLayers} style={{ minHeight: 470 }}>
            <div className="map-overlay bl legend"><div className="item"><span className="sw" style={{ background: '#2ecc71' }} />Calibrated / monitored area</div><div className="item"><span className="sw" style={{ background: '#f1c40f' }} />Pending</div>
              <div className="item"><span className="sw" style={{ background: '#e67e22' }} />Needs recalibration</div><div className="item"><span className="sw" style={{ background: '#f39c12' }} />ROI (dashed)</div><div className="item"><span className="sw" style={{ background: '#00e5ff' }} />Tripwire</div><div className="item"><span className="sw" style={{ background: '#e74c3c' }} />Danger zone</div></div>
          </TwinMap>}
          {d && tab === 'frame' && (
            <Card flush>
              <div className="calib-frame">
                <img src={d.frame_url} alt={`Frame from ${cam.id}`} style={{ width: '100%', display: 'block' }} />
                <svg className="ov" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
                  {ver?.roi_px && <polygon points={poly(ver.roi_px)} fill="rgba(46,204,113,.15)" stroke="#f39c12" strokeWidth={W / 400} strokeDasharray={`${W / 120} ${W / 200}`} />}
                  {(d.danger_zones || []).map((z) => <polygon key={z.id} points={poly(z.px)} fill="rgba(231,76,60,.35)" stroke="#e74c3c" strokeWidth={W / 500} />)}
                  {(d.tripwires || []).map((t) => t.px && <polyline key={t.gate_id} points={poly(t.px)} fill="none" stroke="#00e5ff" strokeWidth={W / 260} />)}
                  {(shownPts || []).map((g, i) => <g key={i}><circle cx={g.px[0]} cy={g.px[1]} r={W / 120} fill={errColor(g.err_at_30_m)} stroke={g.inlier === false ? '#e74c3c' : '#fff'} strokeWidth={W / 500} />
                    <text x={g.px[0] + W / 90} y={g.px[1] - W / 120} fill="#fff" fontSize={W / 55} fontFamily="monospace">{i + 1}</text></g>)}
                </svg>
              </div>
              <div className="pad" style={{ padding: 10 }}>
                <div className="muted" style={{ fontSize: 11.5 }}>{gcps ? 'New control points (not yet fitted)' : `Version ${ver?.version || '—'}`} · dot colour = reprojection error at 30 m (green ≤ 0.25, amber ≤ 0.5, red &gt; 0.5 m) · red ring = RANSAC outlier · orange = ROI · cyan = tripwire · red = danger zone</div>
                <Table maxHeight={200} rows={shownPts || []} rowKey={(g, i) => i} cols={[
                  { h: '#', r: (g) => shownPts.indexOf(g) + 1 }, { h: 'Pixel', r: (g) => <span className="mono">{g.px.map((v) => Math.round(v)).join(', ')}</span> },
                  { h: 'Ground (lon, lat)', r: (g) => <span className="mono">{g.ground?.map((v) => v.toFixed(6)).join(', ')}</span> }, { h: 'Dist m', r: (g) => g.dist_m ?? '—' },
                  { h: 'Error m', r: (g) => g.err_m != null ? <span style={{ color: errColor(g.err_at_30_m) }}>{g.err_m}</span> : '—' },
                  { h: '', r: (g) => gcps && <button className="sm ghost" onClick={() => setGcps(gcps.filter((x) => x !== g))} aria-label="Remove point"><Icon name="close" size={14} /></button> }]} empty="No control points" />
              </div>
            </Card>
          )}
        </div>
      </div>
    </div>
  )
}
