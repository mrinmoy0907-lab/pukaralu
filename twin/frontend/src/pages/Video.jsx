import Icon from '../components/Icon'
import React, { useEffect, useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import VaModels from '../components/VaModels'
import { api, auth, withToken } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Field, PageHead, Table, useBusy } from '../components/ui'
import { AOI, baseLayers, fc, pt, heatPaint, heatData, heatPaintEst, heatEstData } from '../mapstyle'

const mmss = (s) => { s = Math.floor(s || 0); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = String(s % 60).padStart(2, '0'); return h ? `${h}:${String(m).padStart(2, '0')}:${x}` : `${m}:${x}` }

const EMPTY = { name: '', camera_id: '', lon: '', lat: '', height_m: 8, azimuth_deg: 0, tilt_deg: 25, hfov_deg: 70, counting_range_m: 40, url: '' }

// view wedge on the ground, drawn from the form values before the feed is saved (approximation of the camera view)
function wedge(lon, lat, az, fov, range) {
  const R = 6378137, k = Math.PI / 180, pts = [[lon, lat]]
  for (let i = 0; i <= 16; i++) {
    const a = (az - fov / 2 + (fov * i) / 16) * k
    pts.push([lon + (range * Math.sin(a)) / (R * Math.cos(lat * k)) / k, lat + (range * Math.cos(a)) / R / k])
  }
  pts.push([lon, lat])
  return { type: 'Feature', geometry: { type: 'Polygon', coordinates: [pts] }, properties: {} }
}

export default function Video() {
  const { layers: L, state, toast, reloadLayers } = useLive()
  const role = auth.user.role
  const canEdit = ['R7', 'R8'].includes(role)
  const d = useAsync(() => api.get('/api/video/feeds'), [], 3000)
  const [sel, setSel] = useState(null)
  const [form, setForm] = useState(null)
  const [file, setFile] = useState(null)
  const [busy, run] = useBusy()
  const [tick, setTick] = useState(0)
  const [view, setView] = useState('live')          // live = continuous video · boxes = the analysed frame with detections
  const [wall, setWall] = useState(false)
  const [show, setShow] = useState('local')        // local = the portal's own video feeds · pro = cameras registered on the Pro model
  const [src, setSrc] = useState('local')          // analytics shown for the selected local feed: local model or Pro model
  const [pcam, setPcam] = useState(null)
  const pro = useAsync(() => api.get('/api/metafusion/procams'), [], 5000).data || []
  useEffect(() => { const t = setInterval(() => setTick((x) => x + 1), 2000); return () => clearInterval(t) }, [])
  const feeds = d.data?.feeds || []
  const f = feeds.find((x) => x.id === sel) || feeds.find((x) => x.status === 'running') || feeds[0]
  const fp = f?.camera_id ? pro.find((p) => p.local_camera_id === f.camera_id || p.twin_camera_id === f.camera_id) : null
  const cam = f?.camera_id && L ? L.cameras.features.find((c) => c.properties.id === f.camera_id) : null
  const centre = form?.lon ? [Number(form.lon), Number(form.lat)] : f?.twin?.location || AOI['AOI-1'].center

  const layers = useMemo(() => {
    if (!L) return []
    const out = [...baseLayers(L)]
    if (state) {
      out.push({ id: 'vest', type: 'heatmap', data: heatEstData(state.heat_est), paint: { ...heatPaintEst, 'heatmap-opacity': 0.22, 'heatmap-radius': 14 } })
      out.push({ id: 'vheat', type: 'heatmap', data: heatData(state.heat), paint: { ...heatPaint, 'heatmap-opacity': 0.55, 'heatmap-radius': 16 } })
    }
    const views = feeds.filter((x) => x.twin?.monitored).map((x) => ({ type: 'Feature', geometry: x.twin.monitored, properties: { id: x.camera_id, on: x.id === f?.id } }))
    out.push({ id: 'vview', type: 'fill', data: fc(views), paint: { 'fill-color': '#00b8d9', 'fill-opacity': ['case', ['get', 'on'], 0.18, 0.08], 'fill-outline-color': '#00b8d9' }, tooltip: (p) => `Counting area of ${p.id}` })
    out.push({ id: 'vviewl', type: 'line', data: fc(views), paint: { 'line-color': '#00b8d9', 'line-width': ['case', ['get', 'on'], 2.5, 1.2] } })
    out.push({ id: 'vcam', type: 'circle', data: fc(feeds.filter((x) => x.twin?.location).map((x) => pt(x.twin.location[0], x.twin.location[1], { id: x.camera_id, on: x.id === f?.id }))),
      paint: { 'circle-radius': ['case', ['get', 'on'], 8, 6], 'circle-color': '#00b8d9', 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 }, tooltip: (p) => `<b>${p.id}</b> live video` })
    if (state?.people?.length) out.push({ id: 'vppl', type: 'circle', data: fc(state.people.map(([lon, lat]) => pt(lon, lat))), paint: { 'circle-radius': 3.5, 'circle-color': '#fff', 'circle-stroke-color': '#0b1424', 'circle-stroke-width': 1.2 }, tooltip: () => 'Detected person' })
    if (form?.lon) {
      out.push({ id: 'fview', type: 'fill', data: wedge(Number(form.lon), Number(form.lat), Number(form.azimuth_deg), Number(form.hfov_deg), Number(form.counting_range_m)), paint: { 'fill-color': '#f39c12', 'fill-opacity': 0.2, 'fill-outline-color': '#f39c12' } })
      out.push({ id: 'fcam', type: 'circle', data: pt(Number(form.lon), Number(form.lat)), paint: { 'circle-radius': 7, 'circle-color': '#f39c12', 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 } })
    }
    return out
  }, [L, state, feeds.map((x) => x.id + x.status).join(), f?.id, form])

  const save = () => run(async () => {
    const fd = new FormData()
    Object.entries(form).forEach(([k, v]) => { if (v !== '' && v != null) fd.append(k, v) })
    if (f && form.feed_id) fd.append('feed_id', form.feed_id)
    if (file) fd.append('file', file)
    try {
      const r = await api.post('/api/video/feeds', fd)
      toast(`${r.id} started – counting into ${r.camera_id}`, 'ok')
      setForm(null); setFile(null); setSel(r.id); d.reload(); reloadLayers?.()
    } catch (e) { toast(e.message, 'danger') }
  })

  return (
    <div className="page">
      <PageHead title="Live video analytics" tag="real video"
        desc="P-03 · People are detected in real video, each person's foot point is projected to the ground with the camera calibration (P-09), and the positions feed the same density pipeline as the VA partner. Areas no camera sees are estimated from nearby measurements and shown fainter."
        actions={<>{canEdit && <button className="primary" onClick={() => setForm({ ...EMPTY })}><Icon name="plus" />Add video feed</button>}
          {feeds.some((r) => r.camera_id && r.status === 'running') && <button onClick={() => setWall(!wall)}><Icon name="camera" />{wall ? 'Close video wall' : 'Video wall'}</button>}
          <button onClick={() => run(async () => { try { await api.post('/api/video/reload'); d.reload(); reloadLayers?.(); toast('Feeds refreshed', 'ok') } catch (e) { toast(e.message, 'danger') } })} disabled={busy}><Icon name="refresh" />Refresh feeds</button></>} />
      {d.data && <div className="row" style={{ marginBottom: 10, gap: 8 }}>
        {d.data.available ? <Badge v="Active">{d.data.detector}</Badge> : <Badge v="Draft">Video analytics not set up on this server</Badge>}
        {d.data.since_t0_s != null && <span className="muted" style={{ fontSize: 12 }}>Playing · {mmss(d.data.since_t0_s)}</span>}
      </div>}
      <div className="row sys-pick">
        <label className="row" style={{ gap: 6 }}>Show
          <select value={show} onChange={(e) => setShow(e.target.value)} aria-label="Camera system">
            <option value="local">Local model feeds (this portal's video analytics)</option>
            <option value="pro">Pro model cameras ({pro.length} registered)</option>
          </select></label>
      </div>
      {show === 'pro' && <ProCams cams={pro} sel={pcam} setSel={setPcam} />}
      {show === 'local' && wall && <Card title="Video wall · live" right={<span className="muted" style={{ fontSize: 12 }}>click a picture for full screen</span>}>
        <div className="vwall">
          {feeds.filter((r) => r.camera_id && r.status === 'running').map((r) => <figure key={r.id}>
            <img src={withToken(`/api/video/live/${r.camera_id}.mjpg`)} alt={`Live ${r.camera_id}`} onClick={(e) => e.currentTarget.requestFullscreen?.()} />
            <figcaption><b>{r.id}</b> · {r.camera_id} · {r.count ?? '—'} people now</figcaption></figure>)}
        </div></Card>}
      {show === 'local' && <div className="split-even">
        <div className="col">
          <Card title="Feeds" flush>
            <Table rows={feeds} onRow={(r) => setSel(r.id)} selected={f?.id} empty="No video feeds yet – click Add video feed"
              cols={[{ h: 'Feed', r: (r) => <><b>{r.id}</b><div className="muted" style={{ fontSize: 11 }}>{r.source}</div></> },
                { h: 'Camera', r: (r) => r.camera_id || '—' },
                { h: 'Status', r: (r) => <Badge v={r.status === 'running' ? 'Active' : r.status === 'error' ? 'Critical' : 'Draft'}>{r.status}</Badge> },
                { h: 'People now', r: (r) => r.count != null ? <b>{r.count}</b> : '—' },
                { h: 'Playing', r: (r) => <span style={{ fontSize: 11 }}>{r.duration_s ? <>{mmss(r.position_s)} / {mmss(r.duration_s)}{r.loops ? ` · loop ${r.loops + 1}` : ''}</> : r.status === 'running' ? 'live stream' : '—'}</span> },
                { h: 'Analysed', r: (r) => <span style={{ fontSize: 11 }}>{r.status === 'running' ? `every ${r.interval_s || r.spec?.interval_s || 2} s` : '—'}</span> }]} />
          </Card>
          {f && <Card title={`${f.id}${f.camera_id ? ` → ${f.camera_id}` : ''}`} right={canEdit && f.spec && <div className="row"><button className="sm" onClick={() => setForm({ ...EMPTY, ...f.spec, feed_id: f.id, lon: f.spec.lon ?? f.twin?.location?.[0] ?? '', lat: f.spec.lat ?? f.twin?.location?.[1] ?? '', azimuth_deg: f.spec.azimuth_deg ?? f.twin?.azimuth ?? 0, hfov_deg: f.spec.hfov_deg ?? f.twin?.fov_deg ?? 70 })}><Icon name="pencil" size={13} />Edit camera</button>
            <button className="sm ghost" onClick={() => run(async () => { if (!confirm(`Stop using ${f.id}? The video file is kept.`)) return; await api.del(`/api/video/feeds/${f.id}`); d.reload(); toast('Feed stopped', 'ok') })}><Icon name="trash" size={13} /></button></div>}>
            {f.error && <div className="warnbox">{f.error}</div>}
            {f.warning && <div className="warnbox">{f.warning}</div>}
            {f.camera_id && <div className="row" style={{ gap: 8, marginBottom: 8 }}><span className="muted" style={{ fontSize: 12.5 }}>Live view & count from</span>
              <select value={src} onChange={(e) => setSrc(e.target.value)} aria-label="Analytics source">
                <option value="local">Local model (this portal)</option>
                <option value="pro">Pro model{fp ? ` · ${fp.name}` : ' – no matching Pro model camera'}</option>
              </select></div>}
            {src === 'pro' && f.camera_id && (fp ? <ProCamPanel id={fp.mf_id} localCount={f.count} />
              : <div className="warnbox">No Pro model camera is matched to this feed. Link it on Pro Model → Cameras, or put <code>"mf_camera_id"</code> in the feed's camera file; or open <b>Show → Pro model cameras</b> above to watch any registered camera.</div>)}
            {src === 'local' && f.camera_id && f.status === 'running' && <>
              <div className="seg" role="tablist" style={{ marginBottom: 6 }}>
                <button className={view === 'live' ? 'on' : ''} onClick={() => setView('live')}>Live video</button>
                <button className={view === 'boxes' ? 'on' : ''} onClick={() => setView('boxes')}>Detections (every {f.interval_s || f.spec?.interval_s || 2} s)</button>
              </div>
              {view === 'live'
                ? <img key={'live' + f.camera_id} src={withToken(`/api/video/live/${f.camera_id}.mjpg`)} alt={`Live video ${f.camera_id}`} title="Click for full screen" onClick={(e) => e.currentTarget.requestFullscreen?.()} style={{ width: '100%', borderRadius: 6, background: '#000', display: 'block', cursor: 'zoom-in' }} />
                : <img key={tick} src={withToken(`/api/video/frame/${f.camera_id}.jpg`) + `&t=${tick}`} alt={`Analysed frame ${f.camera_id}`} style={{ width: '100%', borderRadius: 6, background: '#000', display: 'block' }} />}
            </>}
            {src === 'local' && f.camera_id && <table className="calc" style={{ marginTop: 8 }}><tbody>
              <tr><td>People counted in the counting area</td><td><b>{f.count ?? '—'}</b> (detected {f.detected ?? '—'})</td></tr>
              <tr><td>Density in the counting area</td><td>{f.twin?.density ?? '—'} p/m² over {f.monitored_m2} m²</td></tr>
              <tr><td>Twin zone</td><td>{(f.twin?.zones_seen || []).join(', ') || '—'}</td></tr>
              <tr><td>Calibration</td><td>{f.calibration}</td></tr>
              <tr><td>Video</td><td>{f.size?.join(' × ')} px · {f.fps} fps{f.duration_s ? ` · length ${mmss(f.duration_s)}, now at ${mmss(f.position_s)}` : ''}{f.loops ? ` · looped ${f.loops}×` : ''} · {f.frames} frames analysed</td></tr>
            </tbody></table>}
            <div className="hint" style={{ marginTop: 6 }}>Live video plays continuously from the camera through the portal (the camera address and password never reach the browser). Detections: green boxes are counted (inside the camera's counting area on the ground), grey boxes are outside it.</div>
          </Card>}
        </div>
        <div className="col">
          <TwinMap center={centre} zoom={18} flyTo={{ center: centre, zoom: 18 }} layers={layers} drawing={!!form} style={{ minHeight: 520 }}
            onClick={form ? (ll) => setForm({ ...form, lon: ll.lng.toFixed(6), lat: ll.lat.toFixed(6) }) : undefined}>
            <div className="map-overlay bl legend">
              <div className="item"><span className="sw" style={{ background: '#00b8d9' }} />Video camera · counting area</div>
              <div className="item"><span className="sw" style={{ background: '#fff', border: '1px solid #333' }} />Detected person</div>
              <div className="item"><span className="sw" style={{ background: 'linear-gradient(90deg,#2ecc71,#f1c40f,#e74c3c)' }} />Density – measured</div>
              <div className="item"><span className="sw" style={{ background: 'linear-gradient(90deg,#2ecc71,#f1c40f,#e74c3c)', opacity: 0.4 }} />Density – estimated</div>
            </div>
          </TwinMap>
          {form && <Card title={form.feed_id ? `Camera for ${form.feed_id}` : 'Add video feed'} right={<button className="sm ghost" onClick={() => setForm(null)} aria-label="Close"><Icon name="close" size={14} /></button>}>
            <div className="hint" style={{ marginBottom: 8 }}>Click the camera position on the map. The orange wedge shows the direction and width of the view; match it to what the video shows.</div>
            <div className="form">
              <Field label="Name"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Pushkar Ghat east" /></Field>
              <Field label="Video file">{form.feed_id && !file ? <span className="muted">keep current ({f?.source}) – <label style={{ cursor: 'pointer', textDecoration: 'underline' }}>replace<input type="file" accept="video/*" hidden onChange={(e) => setFile(e.target.files[0])} /></label></span>
                : <input type="file" accept="video/*" onChange={(e) => setFile(e.target.files[0])} />}</Field>
              <Field label="…or stream address (RTSP / HTTP)"><input value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} placeholder="rtsp://user:pass@host/stream" /></Field>
              <Field label="Replace a twin camera (optional)"><select value={form.camera_id || ''} onChange={(e) => setForm({ ...form, camera_id: e.target.value })}>
                <option value="">new camera</option>{(L?.cameras.features || []).filter((c) => !c.properties.planned).map((c) => <option key={c.properties.id} value={c.properties.id}>{c.properties.id} – {c.properties.name}</option>)}</select></Field>
              <Field label="Longitude"><input value={form.lon} onChange={(e) => setForm({ ...form, lon: e.target.value })} /></Field>
              <Field label="Latitude"><input value={form.lat} onChange={(e) => setForm({ ...form, lat: e.target.value })} /></Field>
              <Field label="Mount height (m)"><input type="number" step="0.5" value={form.height_m} onChange={(e) => setForm({ ...form, height_m: e.target.value })} /></Field>
              <Field label="Direction / azimuth (° from north)"><input type="number" value={form.azimuth_deg} onChange={(e) => setForm({ ...form, azimuth_deg: e.target.value })} /></Field>
              <Field label="Tilt down (°)"><input type="number" value={form.tilt_deg} onChange={(e) => setForm({ ...form, tilt_deg: e.target.value })} /></Field>
              <Field label="Horizontal field of view (°)"><input type="number" value={form.hfov_deg} onChange={(e) => setForm({ ...form, hfov_deg: e.target.value })} /></Field>
              <Field label="Counting range (m)"><input type="number" value={form.counting_range_m} onChange={(e) => setForm({ ...form, counting_range_m: e.target.value })} /></Field>
            </div>
            <div className="row" style={{ marginTop: 10 }}><button className="primary" disabled={busy || !form.name || (!file && !form.url && !form.feed_id) || (!form.lon && !form.camera_id)} onClick={save}>{busy ? 'Starting…' : 'Save and start'}</button>
              <span className="hint">Recorded videos play in a loop. For survey-grade accuracy the GIS team can add 6 or more measured reference points for this camera.</span></div>
          </Card>}
        </div>
      </div>}
      <div style={{ marginTop: 12 }}><VaModels /></div>
    </div>
  )
}


// ---------------------------------------------------------------- Pro model cameras: live view through the portal + the Pro model's own count
const agoS = (s) => (s == null ? '' : s < 90 ? `${s} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`)

function ProCamPanel({ id, localCount }) {
  const r = useAsync(() => api.get(`/api/metafusion/procams/${id}`), [id], 3000).data
  if (!r) return <div className="muted">Loading…</div>
  const p = r.pro
  const stale = p && p.age_s > 300
  const over = p && p.threshold && p.count > p.threshold
  return (
    <div>
      {r.has_stream && r.stream?.status !== 'unreachable' ? <img key={id} src={withToken(`/api/metafusion/procams/${id}/live.mjpg`)} alt={`Live ${r.name}`} title="Click for full screen"
        onClick={(e) => e.currentTarget.requestFullscreen?.()} style={{ width: '100%', borderRadius: 6, background: '#000', display: 'block', minHeight: 120 }} />
        : !r.has_stream ? <div className="warnbox">The Pro model gave no stream address for this camera, so it cannot be played here.</div> : null}
      {r.stream?.error && <div className="warnbox" style={{ marginTop: 6 }}>{r.stream.error}</div>}
      <div className="pc-count">
        <div><span>Pro model count</span>{p ? <b style={{ color: over ? 'var(--crit, #e74c3c)' : undefined }}>{p.count}{p.threshold ? <small> of {p.threshold} allowed</small> : null}</b> : <b className="muted">—</b>}
          <small className="muted">{p ? `${p.status ? (p.status === 'OVERCROWD' ? 'Over the limit · ' : 'Normal · ') : ''}${p.region ? p.region + ' · ' : ''}${agoS(p.age_s)}` : 'no crowd count received from the Pro model yet'}</small></div>
        {localCount != null || r.local_count != null ? <div><span>Local model count</span><b>{localCount ?? r.local_count}</b><small className="muted">same camera, this portal's detector</small></div> : null}
        <div><span>Pro model alerts</span><b>{r.alerts_15m}</b><small className="muted">last 15 min</small></div>
      </div>
      {stale && <div className="warnbox" style={{ marginTop: 6 }}>The last Pro model count is {agoS(p.age_s)} – the Pro model may have stopped sending crowd counts for this camera.</div>}
      {p?.threshold ? <div className="ev-bar" style={{ marginTop: 6 }}><i style={{ width: `${Math.min(100, (p.count / p.threshold) * 100)}%`, background: over ? '#e74c3c' : '#2ecc71' }} /></div> : null}
      <table className="calc" style={{ marginTop: 8 }}><tbody>
        <tr><td>Pro model camera</td><td><b>{r.name}</b>{r.location ? ` · ${r.location}` : ''}</td></tr>
        <tr><td>Stream</td><td>{r.uri || '—'}{r.stream?.shared_with ? ` · same stream as local feed ${r.stream.shared_with}` : ''}</td></tr>
        <tr><td>Twin camera</td><td>{r.twin_camera_id || 'not linked'}</td></tr>
      </tbody></table>
      {r.recent?.length > 0 && <><h4 style={{ margin: '10px 0 4px', fontSize: 13 }}>Latest Pro model alerts</h4>
        <Table rows={r.recent} rowKey={(x) => x.alert_id} maxHeight={200} cols={[{ h: 'Time (IST)', r: (x) => <span className="mono" style={{ fontSize: 12 }}>{(x.ts_ist || '').replace('T', ' ').slice(11, 19)}</span> },
          { h: 'Analytic', k: 'mf_event_type' }, { h: 'Pri', k: 'priority' }]} /></>}
    </div>
  )
}

function ProCams({ cams, sel, setSel }) {
  const cur = cams.find((c) => c.mf_id === sel) || cams[0]
  if (!cams.length) return <Card title="Pro model cameras"><div className="muted">No cameras registered on the Pro model yet. Open Pro Model → API connection, then sync the cameras.</div></Card>
  return (
    <div className="split-even">
      <Card title="Pro model cameras" flush>
        <Table rows={cams} rowKey={(c) => c.mf_id} onRow={(c) => setSel(c.mf_id)} selected={cur?.mf_id} maxHeight={620} cols={[
          { h: 'Camera', r: (c) => <><b>{c.name}</b><div className="muted" style={{ fontSize: 11 }}>{c.location || c.uri || ''}</div></> },
          { h: 'Pro count', r: (c) => (c.pro ? <><b>{c.pro.count}</b>{c.pro.threshold ? <span className="muted"> / {c.pro.threshold}</span> : null}<div className="muted" style={{ fontSize: 11 }}>{agoS(c.pro.age_s)}</div></> : '—') },
          { h: 'Local count', r: (c) => (c.local_count != null ? c.local_count : '—') },
          { h: 'Alerts 15 min', k: 'alerts_15m' },
          { h: 'Live', r: (c) => (c.has_stream ? <Badge v="Active">stream</Badge> : <Badge v="Draft">none</Badge>) }]} />
      </Card>
      {cur && <Card title={cur.name}><ProCamPanel id={cur.mf_id} /></Card>}
    </div>
  )
}
