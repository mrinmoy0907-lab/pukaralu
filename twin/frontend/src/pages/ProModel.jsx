import React, { useMemo, useRef, useState } from 'react'
import Persons from './ProPersons'
import { api, auth, withToken } from '../api'
import TwinMap from '../components/TwinMap'
import Icon from '../components/Icon'
import { AOI, heatData, heatPaint, zonesLive, zoneFill } from '../mapstyle'
import { useAsync, useLive } from '../store'
import { Badge, Card, Empty, Field, Kpi, Modal, PageHead, Table, Tabs, useBusy } from '../components/ui'

const LINK_COL = { linked: '#2ecc71', proposed: '#f39c12', unmatched: '#95a5a6', only: '#9b59b6' }
const STATE = { linked: 'Linked', proposed: 'To confirm', unmatched: 'Not linked', 'metafusion-only': 'Pro model only' }
const PRI_COL = { P1: '#e74c3c', P2: '#e67e22', P3: '#f1c40f', P4: '#3498db' }
const BAND_COL = { Critical: '#c0392b', High: '#e67e22', Moderate: '#f1c40f', Normal: '#2ecc71' }
const SRC_NAME = (s) => (s === 'Pro model' ? 'Pro model' : s?.startsWith('SIM') ? 'Simulated' : s ? 'Local models' : '—')
const SRC = (s) => <Badge v={s === 'Pro model' ? 'OK' : s?.startsWith('SIM (') ? 'High' : 'Medium'}>{SRC_NAME(s)}</Badge>
const when = (t) => (t ? t.replace('T', ' ').slice(0, 19) : '—')

function LiveMap({ mapd }) {
  const { state, layers: L } = useLive()
  const [show, setShow] = useState({ heat: true, zones: true, cams: true, alerts: true, corr: true })
  const [aoi, setAoi] = useState('AOI-1')
  const layers = []
  if (show.zones && L?.zones) layers.push({ id: 'mf-z', type: 'fill', data: zonesLive(L, state), paint: zoneFill(0.18) })
  if (show.heat && state?.heat) layers.push({ id: 'mf-heat', type: 'heatmap', data: heatData(state.heat), paint: heatPaint })
  if (mapd && show.corr) layers.push({ id: 'mf-corr', type: 'circle', data: { ...mapd.alerts, features: mapd.alerts.features.filter((f) => f.properties.cpi != null) },
    paint: { 'circle-radius': ['interpolate', ['linear'], ['get', 'cpi'], 0, 8, 100, 34], 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-width': 2.5,
      'circle-stroke-color': ['match', ['get', 'band'], 'Critical', BAND_COL.Critical, 'High', BAND_COL.High, 'Moderate', BAND_COL.Moderate, BAND_COL.Normal] },
    tooltip: (p) => `<b>Correlated · CPI ${p.cpi} (${p.band})</b><br>${p.what} ${p.crowd ? '· ' + p.crowd + ' people' : ''}<br>${when(p.time)}` })
  if (mapd && show.alerts) layers.push({ id: 'mf-al', type: 'circle', data: mapd.alerts,
    paint: { 'circle-radius': ['match', ['get', 'priority'], 'P1', 8, 'P2', 7, 5], 'circle-color': ['match', ['get', 'priority'], 'P1', PRI_COL.P1, 'P2', PRI_COL.P2, 'P3', PRI_COL.P3, PRI_COL.P4], 'circle-opacity': 0.85, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1,
      'circle-translate': [10, -10] },
    tooltip: (p) => `<b>${p.what}</b> · ${p.priority}${p.test ? ' · TEST' : ''}<br>${p.crowd ? p.crowd + ' people · ' + p.status : ''}<br>${when(p.time)}` })
  if (mapd && show.cams) layers.push({ id: 'mf-cam', type: 'circle', data: mapd.cameras,
    paint: { 'circle-radius': 7, 'circle-color': ['match', ['get', 'state'], 'linked', LINK_COL.linked, 'proposed', LINK_COL.proposed, 'metafusion-only', LINK_COL.only, LINK_COL.unmatched], 'circle-stroke-color': ['case', ['get', 'tampered'], '#e74c3c', '#111'], 'circle-stroke-width': 2.5 },
    tooltip: (p) => `<b>${p.name}</b><br>${STATE[p.state] || p.state}${p.test ? ' (TEST)' : ''}<br>${SRC_NAME(p.source)} · ${p.count} people · ${p.density}/m²` })
  return (
    <Card title="Live map" flush right={<span className="seg">{['AOI-1', 'AOI-2'].map((k) => <button key={k} className={aoi === k ? 'on' : ''} onClick={() => setAoi(k)}>{k === 'AOI-1' ? 'Pushkar Ghat' : 'Kovvur'}</button>)}</span>}>
      <div className="area-legend">
        {[['cams', 'Cameras'], ['alerts', 'Pro model alerts'], ['corr', 'Correlated risk'], ['heat', 'Crowd heatmap'], ['zones', 'Zone bands']].map(([k, l]) =>
          <label key={k} style={{ cursor: 'pointer' }}><input type="checkbox" checked={show[k]} onChange={() => setShow({ ...show, [k]: !show[k] })} /> {l}</label>)}
        <span><i style={{ background: LINK_COL.linked }} />Linked</span><span><i style={{ background: LINK_COL.proposed }} />To confirm</span><span><i style={{ background: LINK_COL.unmatched }} />Not linked</span><span><i style={{ background: LINK_COL.only }} />Pro model only</span>
      </div>
      <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom} flyTo={AOI[aoi]} style={{ minHeight: 560 }} layers={layers} />
    </Card>
  )
}

function Cameras({ data, reload }) {
  const [busy, run] = useBusy()
  const [assign, setAssign] = useState(null)
  if (!data) return <div className="muted">Loading…</div>
  const set = (row, body) => run(() => api.put(`/api/metafusion/cameras/${encodeURIComponent(row.id)}`, body).then(reload))
  const mfOpts = [...data.cameras.filter((r) => r.mf_id).map((r) => ({ id: r.mf_id, label: r.mf_label })), ...data.metafusion_only.map((e) => ({ id: e.mf_id, label: e.label }))]
  return (
    <>
      <Card title={`Cameras – ${data.cameras.length}`} flush right={<button className="sm" disabled={busy} onClick={() => run(() => api.post('/api/metafusion/cameras/sync').then(reload))}><Icon name="refresh" size={14} />Sync cameras</button>}>
        <Table rows={data.cameras} rowKey={(r) => r.id} maxHeight={520} cols={[
          { h: '#', k: 'sr', r: (r) => r.sr ?? '' },
          { h: 'Camera', k: 'n', r: (r) => <><b>{r.name}</b><div className="muted" style={{ fontSize: 11 }}>{r.type || ''} · {r.lat?.toFixed(5)}, {r.lon?.toFixed(5)}{r.zone ? ' · ' + r.zone : ''}</div></> },
          { h: 'Pro model camera', k: 'm', r: (r) => (r.mf_id ? <><b>{r.mf_label}</b><div className="muted mono" style={{ fontSize: 11 }}>{r.mf_id.slice(0, 13)}… · {r.mf_group || ''} · {r.mf_uri}</div></> : '—') },
          { h: 'Link', k: 's', r: (r) => <><Badge v={r.state === 'linked' ? 'OK' : r.state === 'proposed' ? 'High' : 'Medium'}>{STATE[r.state] || r.state}{r.test ? ' · TEST' : ''}</Badge><div className="muted" style={{ fontSize: 11 }}>{r.method || ''}{r.distance_m != null ? ` · ${r.distance_m} m` : ''}</div>{r.note && <div style={{ fontSize: 11, color: 'var(--high)' }}>{r.note}</div>}</> },
          { h: 'Now', k: 'src', r: (r) => <>{SRC(r.source)}<div className="muted" style={{ fontSize: 11 }}>{r.count} people · {r.density}/m²{r.sim_shadow != null && r.source === 'Pro model' ? ` · simulated ${r.sim_shadow}` : ''}</div></> },
          { h: '', k: 'a', r: (r) => <div className="row" style={{ gap: 4, flexWrap: 'wrap' }}>
            {r.state === 'proposed' && <button className="sm" disabled={busy} onClick={() => set(r, { mf_id: r.mf_id })}>Confirm</button>}
            {r.state !== 'unmatched' && <button className="sm" disabled={busy} onClick={() => set(r, { reject: true })}>Reject</button>}
            <button className="sm" disabled={busy} onClick={() => setAssign(r)}>Assign…</button>
            {r.method?.startsWith('manual') || r.note === 'link rejected by admin' ? <button className="sm" disabled={busy} onClick={() => set(r, {})}>Auto</button> : null}
          </div> }]} />
      </Card>
      {data.metafusion_only.length > 0 && <Card title="Pro model only" flush>
        <Table rows={data.metafusion_only} rowKey={(r) => r.mf_id} cols={[{ h: 'Camera', k: 'l', r: (r) => <b>{r.label}</b> }, { h: 'ID', k: 'i', r: (r) => <span className="mono">{r.mf_id}</span> }, { h: 'Group', k: 'g', r: (r) => r.group || '—' }, { h: 'Position', k: 'p', r: (r) => (r.lat != null ? `${(+r.lat).toFixed(5)}, ${(+r.lon).toFixed(5)}` : '—') }]} />
      </Card>}
      {assign && <Modal title={`Link "${assign.name}"`} onClose={() => setAssign(null)} actions={<button onClick={() => setAssign(null)}>Close</button>}>
        {mfOpts.length ? mfOpts.map((o) => <button key={o.id} className="sm" style={{ margin: 3 }} onClick={() => { set(assign, { mf_id: o.id }); setAssign(null) }}>{o.label} <span className="muted mono">{o.id.slice(0, 8)}</span></button>) : <Empty>No Pro model cameras yet</Empty>}
      </Modal>}
    </>
  )
}

function Alerts() {
  const al = useAsync(() => api.get('/api/metafusion/alerts?limit=300'), [], 5000).data
  const [sel, setSel] = useState(null)
  const raw = useAsync(() => (sel ? api.get(`/api/metafusion/alerts/${sel.alert_id}/raw`) : Promise.resolve(null)), [sel?.alert_id]).data
  if (!al) return <div className="muted">Loading…</div>
  return (
    <div className="grid" style={{ gridTemplateColumns: sel ? 'minmax(0, 3fr) minmax(320px, 2fr)' : '1fr', gap: 14 }}>
      <Card title={`Alerts (${al.length})`} flush>
        <Table rows={al} rowKey={(r) => r.alert_id} maxHeight={640} onRow={setSel} selected={sel?.alert_id} empty="No alerts yet" cols={[
          { h: 'Time (IST)', k: 't', r: (r) => <span className="mono" style={{ fontSize: 12 }}>{when(r.ts_ist)}</span> },
          { h: 'Analytic', k: 'e', r: (r) => <><b>{r.mf_event_type}</b>{r.test ? <div className="muted" style={{ fontSize: 11 }}>TEST</div> : null}</> },
          { h: 'Pri', k: 'p', r: (r) => <b style={{ color: PRI_COL[r.priority] }}>{r.priority}</b> },
          { h: 'Camera', k: 'c', r: (r) => (r.twin_camera_id ? r.twin_camera_id : <span style={{ color: 'var(--high)' }}>not linked</span>) },
          { h: 'Crowd', k: 'n', r: (r) => (r.crowd_estimate != null ? <>{r.crowd_estimate}{r.threshold ? ` / ${r.threshold}` : ''} <span className="muted">{r.crowd_status}</span></> : '—') },
          { h: 'Correlated risk', k: 'r', r: (r) => (r.correlation ? <b style={{ color: BAND_COL[r.correlation.band] }}>{r.correlation.cpi} {r.correlation.band}</b> : '—') },
          { h: 'Twin alert', k: 'a', r: (r) => r.twin_alert_id || '—' }]} />
      </Card>
      {sel && <AlertCard sel={sel} raw={raw} onClose={() => setSel(null)} />}
    </div>
  )
}

// ---------------------------------------------------------------- alert card: what happened, where, and the picture
const ADVICE = {
  crowd: 'Check the zone on the live map; if the count keeps rising, ask the zone in-charge to hold or divert the inflow.',
  queue: 'Open more counters or split the queue; inform the zone in-charge.',
  person_attribute: 'Description of a person in view (clothing, carried items). Use it to match a missing-person or look-out report – it is not an identity.',
  intrusion: 'Send the nearest team to the restricted area and confirm on the camera.',
  fall: 'Send the nearest medical team; confirm on the camera.',
  abandoned: 'Ask the nearest police team to check the object; keep people away until cleared.',
  violence: 'Alert the police control room and the nearest team at once.',
  fire: 'Call the fire service and clear the area.',
  weapon: 'Alert the police control room at once; do not approach alone.',
  watchlist_match: 'Verify with the police control room before any action.',
}
const human = (k) => String(k).replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[_-]+/g, ' ').replace(/^./, (c) => c.toUpperCase())
const ago = (iso) => { if (!iso) return ''; const s = (Date.now() - Date.parse(iso)) / 1000; return s < 0 ? '' : s < 90 ? `${Math.round(s)} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago` }

function Evidence({ ev, color }) {
  const opts = useMemo(() => [...(ev.pictures || []).map((p) => ({ k: p.kind, label: p.label, url: withToken(`/api/metafusion/evidence/${ev.alert_id}/${p.kind}`) })),
    ...(ev.local?.frame_time_utc ? [{ k: 'local', label: 'Local camera', url: withToken(`/api/metafusion/evidence/${ev.alert_id}/local`) }] : [])], [ev.alert_id, ev.local?.frame_time_utc])
  const [bad, setBad] = useState({})
  const [pick, setPick] = useState(null)
  const [dim, setDim] = useState(null)
  const ok = opts.filter((o) => !bad[o.k])
  const cur = ok.find((o) => o.k === pick) || ok[0]
  const shapes = ev.coords || []
  const pix = shapes.some((sh) => sh.some(([x, y]) => x > 1.5 || y > 1.5))
  const W_ = cur && dim ? dim[0] : 1600, H_ = cur && dim ? dim[1] : 900
  const sc = ([x, y]) => (pix ? [x, y] : [x * W_, y * H_])
  const boxes = shapes.map((sh) => { const p = sh.map(sc); const xs = p.map((q) => q[0]), ys = p.map((q) => q[1]); return { p, x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys) } })
  const overlay = shapes.length > 0 && (!pix || dim)
  return (
    <div className="ev-box">
      {ok.length > 1 && <div className="row" style={{ gap: 6, marginBottom: 6 }}>{ok.map((o) => <button key={o.k} className={`sm ${cur?.k === o.k ? 'primary' : ''}`} onClick={() => setPick(o.k)}>{o.label}</button>)}</div>}
      <div className="ev-frame" style={{ aspectRatio: cur && dim ? `${dim[0]} / ${dim[1]}` : '16 / 9' }}>
        {cur ? <img key={cur.url} src={cur.url} alt={cur.label} onLoad={(e) => setDim([e.currentTarget.naturalWidth, e.currentTarget.naturalHeight])} onError={() => { setBad({ ...bad, [cur.k]: true }); setDim(null) }} />
          : <div className="ev-none"><Icon name="camera" size={22} /><div>{opts.length ? 'The picture could not be loaded' : 'The Pro model sent no picture with this alert'}</div>
            <small>{shapes.length ? 'Showing where in the camera view it was detected' : 'No detection position either'}</small></div>}
        {overlay && <svg className="ev-ov" viewBox={`0 0 ${W_} ${H_}`} preserveAspectRatio="none">
          {boxes.map((b, i) => <g key={i}>
            {b.p.length > 2 && <polygon points={b.p.map((q) => q.join(',')).join(' ')} fill={color} fillOpacity="0.18" stroke={color} strokeWidth={W_ / 400} />}
            <rect x={b.x0} y={b.y0} width={Math.max(b.x1 - b.x0, W_ / 160)} height={Math.max(b.y1 - b.y0, H_ / 90)} fill="none" stroke={color} strokeWidth={W_ / 300} strokeDasharray={b.p.length > 2 ? `${W_ / 120} ${W_ / 200}` : undefined} />
            {b.p.length <= 2 && b.p.map((q, j) => <circle key={j} cx={q[0]} cy={q[1]} r={W_ / 160} fill={color} stroke="#fff" strokeWidth={W_ / 800} />)}
          </g>)}
        </svg>}
        {cur && <span className="ev-tag">{cur.label}</span>}
      </div>
      {cur?.k === 'local' && <div className={ev.local.at_alert_time ? 'ev-src' : 'warnbox'} style={{ marginTop: 6, fontSize: 12 }}>
        {ev.local.at_alert_time ? <>Frame from <b>{ev.local.feed}</b> at the alert moment ({ev.local.offset_s >= 0 ? '+' : ''}{ev.local.offset_s} s) · matched by {ev.local.matched_by}</>
          : <>Latest frame from <b>{ev.local.feed}</b> – no frame was kept for the alert moment, so this is the current view, not the event · matched by {ev.local.matched_by}</>}</div>}
      {shapes.length > 0 && <div className="muted" style={{ fontSize: 11.5, marginTop: 4 }}><i className="ev-key" style={{ borderColor: color }} />Detected {ev.object?.label || 'object'} – outline sent by the Pro model</div>}
      {ev.video && <div className="muted" style={{ fontSize: 11.5 }}>A video clip is kept on the Pro model server for this alert.</div>}
    </div>
  )
}

export function AlertCard({ sel, raw, onClose }) {
  const ev = useAsync(() => api.get(`/api/metafusion/alerts/${sel.alert_id}/evidence`), [sel.alert_id]).data
  const col = PRI_COL[sel.priority] || '#3498db'
  const sev = { P1: 'Critical', P2: 'High', P3: 'Medium', P4: 'Low' }[sel.priority] || sel.severity
  const fact = (k, v) => v != null && v !== '' && <div className="ev-fact"><span>{k}</span><b>{v}</b></div>
  const cr = ev?.crowd
  const attrs = Object.entries(ev?.attributes || {}).filter(([k]) => !/^(crowd ?estimate|count|threshold|region ?name|average crowd count)$/i.test(k))
  return (
    <Card title={<div className="ev-title"><span className="ev-pri" style={{ background: col }}>{sel.priority}</span>{sel.mf_event_type}</div>}
      right={<button className="iconbtn" onClick={onClose} aria-label="Close"><Icon name="close" size={14} /></button>}>
      <div className="ev-head">
        <Badge v={sev === 'Critical' ? 'Critical' : sev === 'High' ? 'High' : sev === 'Medium' ? 'Medium' : 'Low'}>{sev}</Badge>
        <span className="mono">{when(sel.ts_ist)} IST</span><span className="muted">{ago(sel.ts_utc)}</span>
        {sel.test ? <Badge v="Medium">Test camera</Badge> : null}
      </div>
      {!ev ? <div className="muted" style={{ padding: 20 }}>Loading…</div> : <>
        <Evidence ev={ev} color={col} />
        {ev.score > 0 && <div className="ev-conf"><span>Confidence</span><div className="ev-bar"><i style={{ width: `${Math.round((ev.score || 0) * 100)}%`, background: col }} /></div><b>{Math.round((ev.score || 0) * 100)} %</b></div>}
        {cr && <div className="ev-crowd">
          <div className="row" style={{ justifyContent: 'space-between' }}><span>People counted{cr.region ? ` · ${cr.region}` : ''}</span><b style={{ color: cr.status === 'OVERCROWD' ? PRI_COL.P1 : 'var(--text)' }}>{cr.estimate}{cr.threshold ? ` of ${cr.threshold} allowed` : ''} {cr.status && <small>{cr.status === 'OVERCROWD' ? 'Over the limit' : human(cr.status.toLowerCase())}</small>}</b></div>
          {cr.threshold ? <div className="ev-bar" style={{ marginTop: 6 }}><i style={{ width: `${Math.min(100, (cr.estimate / cr.threshold) * 100)}%`, background: cr.estimate > cr.threshold ? PRI_COL.P1 : '#2ecc71' }} /></div> : null}
        </div>}
        <div className="ev-facts">
          {fact('Camera', ev.camera.name)}
          {fact('Location', ev.camera.location)}
          {fact('Twin camera', ev.camera.twin_id ? `${ev.camera.twin_id}${ev.camera.twin_name ? ' · ' + ev.camera.twin_name : ''}` : <span style={{ color: 'var(--high)' }}>Not linked – link it in Cameras</span>)}
          {fact('Zone', ev.camera.zone_name || ev.camera.zone_id)}
          {fact('Detected', [ev.object.label, ev.object.type].filter(Boolean).filter((v, i, a) => a.indexOf(v) === i).join(' · '))}
          {fact('Twin alert', ev.twin_alert_id)}
        </div>
        {attrs.length > 0 && <><h4 className="ev-h">What the camera saw</h4><div className="ev-chips">{attrs.map(([k, v]) => <span key={k}><small>{human(k)}</small>{typeof v === 'number' ? (Math.abs(v) <= 1 && !Number.isInteger(v) ? `${Math.round(v * 100)} %` : v) : String(v)}</span>)}</div></>}
        {ADVICE[ev.event_type] && <div className="ev-advice"><Icon name="alert" size={14} />{ADVICE[ev.event_type]}</div>}
      </>}
      {sel.correlation && <>
        <h4 className="ev-h">Pro model vs simulated</h4>
        <Table rows={[
          { k: 'People in view', a: sel.correlation.obs_count, b: sel.correlation.sim_count != null ? Math.round(sel.correlation.sim_count) : '—' },
          { k: 'People per m²', a: sel.correlation.obs_density, b: sel.correlation.sim_density ?? '—' },
          { k: 'Zone now / in 30 min', a: sel.correlation.zone_density, b: sel.correlation.forecast30 ?? '—' },
          { k: 'Deviation from simulated', a: sel.correlation.deviation_pct != null ? sel.correlation.deviation_pct + ' %' : '—', b: '' },
          { k: 'Region limit used', a: sel.correlation.threshold_pressure != null ? Math.round(sel.correlation.threshold_pressure * 100) + ' %' : '—', b: '' },
          { k: 'Crowd pressure index', a: <b style={{ color: BAND_COL[sel.correlation.band] }}>{sel.correlation.cpi} · {sel.correlation.band}</b>, b: '' }]} rowKey={(r) => r.k}
          cols={[{ h: '', k: 'k', r: (r) => r.k }, { h: 'Pro model', k: 'a', r: (r) => r.a }, { h: 'Simulated', k: 'b', r: (r) => r.b }]} />
      </>}
      {raw && <details className="ev-raw"><summary>Technical details (original alert)</summary>
        <pre className="mono">{JSON.stringify(raw.payload, null, 1)}</pre>
        <div className="muted" style={{ fontSize: 11 }}>Received {when(raw.received_at)} UTC · delivered {raw.delivery_count}×</div></details>}
    </Card>
  )
}

function Setup({ st, reload }) {
  const tasks = useAsync(() => api.get('/api/metafusion/tasks'), [])
  const prev = useAsync(() => api.get('/api/metafusion/register/preview'), [st?.linked])
  const [busy, run] = useBusy()
  const [confirm, setConfirm] = useState('')
  const [msg, setMsg] = useState(null)
  const file = useRef()
  const [testLink, setTestLink] = useState(true)
  const sel = new Set((tasks.data || []).filter((t) => t.selected).map((t) => t.id))
  const toggle = (id) => { const s = new Set(sel); s.has(id) ? s.delete(id) : s.add(id); run(() => api.put('/api/metafusion/tasks', { tasks: [...s] }).then(() => { tasks.reload(); prev.reload() })) }
  const replay = (f) => f && f.text().then((t) => {
    let js
    try { js = JSON.parse(t) } catch { setMsg('That file is not JSON.'); return }
    const alerts = Array.isArray(js) ? js : js.alerts || js.data || []
    run(() => api.post('/api/metafusion/replay', { alerts, test_link: testLink, gap_s: 0.4 }).then((r) => { setMsg(`Replaying ${r.total} alerts…`); reload() }))
  })
  const p = prev.data
  return (
    <div className="grid" style={{ gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: 14 }}>
      <Card title="Analytics" flush>
        <Table rows={tasks.data || []} rowKey={(r) => r.id} maxHeight={520} cols={[
          { h: '', k: 's', r: (r) => <input type="checkbox" checked={sel.has(r.id)} disabled={busy} onChange={() => toggle(r.id)} /> },
          { h: 'Analytic', k: 'n', r: (r) => <><b>{r.name}</b></> },
          { h: 'Type', k: 't', r: (r) => <span className="mono" style={{ fontSize: 12 }}>{r.twin_type}</span> }]} />
      </Card>
      <div className="col" style={{ gap: 14 }}>
        <Card title="Registration">
          {p ? <>
            {p.cameras_without_uri?.length ? <div style={{ fontSize: 12, color: 'var(--high)' }}>{p.cameras_without_uri.length} camera(s) without stream address</div> : null}
            <div style={{ fontSize: 13, margin: '6px 0' }}>Webhook: <span className="mono">{p.request.pushURL}</span></div>
            <pre className="mono" style={{ fontSize: 11, maxHeight: 220, overflow: 'auto', background: 'var(--panel-2)', padding: 8, borderRadius: 6 }}>{JSON.stringify({ ...p.request, cameras: `${p.request.cameras.length} cameras × ${p.request.cameras[0]?.tasks?.length || 0} analytics` }, null, 1)}</pre>
            {p.registration && <div style={{ fontSize: 13, margin: '6px 0' }}>Last registration: <b>{p.registration.status === 200 ? 'registered' : 'failed (' + p.registration.status + ')'}</b> · {p.registration.cameras} cameras · {when(p.registration.at)} UTC</div>}
            {p.can_register ? <div className="row" style={{ gap: 6 }}>
              <input placeholder="Type REGISTER" value={confirm} onChange={(e) => setConfirm(e.target.value)} style={{ width: 160 }} />
              <button className="primary" disabled={busy || confirm !== 'REGISTER'} onClick={() => run(() => api.post('/api/metafusion/register', { confirm }).then((r) => { setMsg(r.status === 200 ? 'Registered' : `Registration failed (${r.status}): ${r.message}`); setConfirm(''); prev.reload(); reload() }))}>Register</button>
            </div> : <Badge v="Medium">Registration off ({p.mode})</Badge>}
          </> : 'Loading…'}
        </Card>
        <Card title="Replay alerts">
          <label style={{ fontSize: 13 }}><input type="checkbox" checked={testLink} onChange={() => setTestLink(!testLink)} /> Pair unknown cameras with unlinked cameras (TEST)</label>
          <div className="row" style={{ gap: 6, marginTop: 6 }}>
            <input ref={file} type="file" accept=".json,application/json" onChange={(e) => replay(e.target.files[0])} />
          </div>
          {st?.replay && <div style={{ fontSize: 13, marginTop: 6 }}>Replay {st.replay.status}: {st.replay.done} / {st.replay.total} · {st.replay.accepted} accepted · {st.replay.duplicates} already received · {st.replay.rejected} rejected</div>}
        </Card>
        {msg && <div className="banner">{msg}</div>}
      </div>
    </div>
  )
}

// Connection settings: the administrator enters the Pro model API link and token here. Secrets are write-only.
const MODES = [['off', 'Off'], ['dry-run', 'Dry run – receive alerts, sync cameras, preview registration'], ['live', 'Live – also register cameras and tasks']]
function Connection({ reload }) {
  const s = useAsync(() => api.get('/api/metafusion/settings'), [])
  const [f, setF] = useState({})
  const [busy, run] = useBusy()
  const [msg, setMsg] = useState(null)
  const [test, setTest] = useState(null)
  const doc = useRef()
  const cur = s.data?.settings || {}
  const val = (k) => (k in f ? f[k] : cur[k]?.value ?? '')
  const lock = (k) => cur[k]?.locked
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const txt = (k, label, ph, x) => (
    <Field label={label} x={lock(k) ? 'Set on the server (MF_' + k.toUpperCase() + '); change it there.' : x}>
      <input value={val(k)} placeholder={ph} disabled={lock(k)} onChange={set(k)} />
    </Field>)
  const secret = (k, label) => (
    <Field label={label} x={lock(k) ? 'Set on the server; change it there.' : 'Stored on the server only – never shown again. Leave blank to keep the saved one.'}>
      <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
        <input type="password" autoComplete="new-password" value={f[k] || ''} disabled={lock(k)} placeholder={cur[k]?.set ? '•••••••• (saved)' : 'not set'} onChange={set(k)} style={{ flex: 1 }} />
        {cur[k]?.set && !lock(k) && <button className="sm" disabled={busy} onClick={() => run(() => api.put('/api/metafusion/settings', { [k]: '__clear__' }).then(() => { s.reload(); reload() }))}>Clear</button>}
      </div>
    </Field>)
  const save = () => run(() => api.put('/api/metafusion/settings', f).then(() => { setF({}); s.reload(); reload(); setMsg('Saved.') }).catch((e) => setMsg(e.message)))
  const check = () => run(() => api.post('/api/metafusion/settings/test').then(setTest).catch((e) => setTest({ ok: false, error: e.message })))
  const up = (file) => file && run(() => { const fd = new FormData(); fd.append('file', file); return api.post('/api/metafusion/docs', fd).then(() => { s.reload(); doc.current.value = '' }).catch((e) => setMsg(e.message)) })
  if (!s.data) return <Card title="Connection"><Empty>Loading…</Empty></Card>
  const docs = s.data.docs || []
  return (
    <div className="grid g2">
      <Card title="Connection – API link and token" sub="Pro model (Metafusion) platform">
        <div className="form">
          <Field label="Mode">
            <select value={val('enabled')} disabled={lock('enabled')} onChange={set('enabled')}>{MODES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          </Field>
          {txt('base_url', 'API link (base URL)', 'https://10.0.0.20:8443', 'Pro model platform address with scheme and port.')}
          {secret('api_key', 'API token / key')}
          <Field label="Certificate check">
            <select value={String(val('tls_verify'))} disabled={lock('tls_verify')} onChange={set('tls_verify')}><option value="true">Verify (recommended)</option><option value="false">Do not verify (test server with self-signed certificate)</option></select>
          </Field>
          {txt('public_url', 'Portal address as the Pro model reaches it', 'http://10.0.0.5:8000', 'Alerts are pushed to <this address>/api/metafusion/alerts. Blank = this server’s internal IP.')}
          <Field label="Alert webhook check">
            <select value={val('auth_mode')} disabled={lock('auth_mode')} onChange={set('auth_mode')}><option value="token">Service account token</option><option value="ip_allowlist">Sender address list</option></select>
          </Field>
          {val('auth_mode') === 'token' ? <>{txt('svc_user', 'Service account user', 'pro-model')}{secret('svc_password', 'Service account password')}</>
            : txt('allowed_ips', 'Allowed sender addresses', '10.0.0.20, 10.0.1.0/24')}
          {txt('sync_min', 'Camera sync every (min)', '60')}
          {txt('priority', 'Alert priorities to accept', 'blank = all, e.g. P1,P2')}
        </div>
        <div style={{ display: 'flex', gap: 8, marginTop: 12, alignItems: 'center' }}>
          <button className="primary" disabled={busy || !Object.keys(f).length} onClick={save}>Save</button>
          <button disabled={busy} onClick={check}>Test connection</button>
          {test && <span style={{ fontSize: 13 }}>{test.ok ? <Badge v="OK">Connected</Badge> : <Badge v="High">Not reachable</Badge>} {test.ok ? `${test.cameras ?? 0} cameras in the list · ${test.linked ?? 0} linked · ${test.metafusion_only ?? 0} only in the Pro model` : test.error || ''}</span>}
        </div>
        {msg && <div className="banner" style={{ marginTop: 10 }}>{msg}</div>}
      </Card>
      <Card title="API documents" sub="API guide, Postman / OpenAPI file, camera list – kept on the server">
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 10 }}>
          <input ref={doc} type="file" accept=".pdf,.doc,.docx,.json,.yaml,.yml,.txt,.md,.xlsx,.csv,.zip,.html,.htm" onChange={(e) => up(e.target.files[0])} />
        </div>
        {docs.length ? <Table rows={docs} cols={[
          { h: 'Document', k: 'name' },
          { h: 'Size', k: 'size', r: (r) => (r.size / 1024).toFixed(0) + ' KB' },
          { h: 'Added', k: 'time', r: (r) => new Date(r.time * 1000).toLocaleString() },
          { h: '', k: 'a', r: (r) => <span style={{ display: 'flex', gap: 6 }}>
            <button className="sm" onClick={() => api.download('/api/metafusion/docs/' + encodeURIComponent(r.name), r.name)}>Download</button>
            <button className="sm" disabled={busy} onClick={() => run(() => api.del('/api/metafusion/docs/' + encodeURIComponent(r.name)).then(() => s.reload()))}>Remove</button></span> },
        ]} /> : <Empty>No document yet. Attach the API document shared by the Pro model team.</Empty>}
      </Card>
    </div>
  )
}

export default function ProModel() {
  const s = useAsync(() => api.get('/api/metafusion/status'), [], 4000)
  const cams = useAsync(() => api.get('/api/metafusion/cameras'), [], 8000)
  const mapd = useAsync(() => api.get('/api/metafusion/map'), [], 5000).data
  const admin = auth.user?.role === 'R8'
  const [tab, setTab] = useState(null)
  const st = s.data
  // an administrator lands on Connection while no API link has been entered yet
  const cur = tab || (admin && st && !st.configured ? 'conn' : 'map')
  const reload = () => { s.reload(); cams.reload() }
  return (
    <div className="page">
      <PageHead title="Pro Model" tag="camera analytics" actions={admin && <button className={cur === 'conn' ? 'primary' : ''} onClick={() => setTab('conn')}><Icon name="api" />API connection</button>} />
      {admin && st && !st.configured && cur !== 'conn' && <div className="warnbox">The Pro model API is not connected yet. Open <b>API connection</b> to enter the API link and token and attach the API document.</div>}
      {st && <div className="kpis">
        <Kpi label="Connection" value={st.mode === 'off' ? 'Off' : st.camera_api_ok ? 'Connected' : st.configured ? 'Not reachable' : 'Not set up'} color={st.camera_api_ok ? 'var(--ok)' : 'var(--high)'} sub={`${st.mode} · sync ${when(st.last_sync).slice(11) || '—'}`} />
        <Kpi label="Cameras linked" value={`${st.linked} / ${st.excel_cameras}`} sub={`${st.proposed} to confirm · ${st.unmatched} not linked · ${st.metafusion_only} Pro model only`} />
        <Kpi label="Live now" value={st.fed_now} sub="cameras" color="var(--ok)" />
        <Kpi label="Alerts received" value={st.alerts.accepted} sub={`${st.alerts.rejected} rejected · ${st.alerts.unplaced} not linked`} />
        <Kpi label="Last alert" value={st.last_alert ? when(st.last_alert).slice(11) : '—'} />
      </div>}
      <Tabs value={cur} onChange={setTab} tabs={[{ id: 'map', label: 'Live map' }, { id: 'cams', label: 'Cameras' }, { id: 'alerts', label: 'Alerts' }, ...(['R8', 'R1', 'R2', 'R6'].includes(auth.user?.role) ? [{ id: 'persons', label: 'Persons (face recognition)' }] : []), { id: 'setup', label: 'Set-up' }, ...(admin ? [{ id: 'conn', label: 'API connection' }] : [])]} />
      {cur === 'map' && <LiveMap mapd={mapd} />}
      {cur === 'cams' && <Cameras data={cams.data} reload={reload} />}
      {cur === 'alerts' && <Alerts />}
      {cur === 'persons' && <Persons />}
      {cur === 'setup' && <Setup st={st} reload={reload} />}
      {cur === 'conn' && <Connection reload={reload} />}
    </div>
  )
}
