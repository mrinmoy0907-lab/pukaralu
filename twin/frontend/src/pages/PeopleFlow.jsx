import Icon from '../components/Icon'
import React, { useEffect, useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import AlertDrawer from '../components/AlertDrawer'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Field, Kpi, LineChart, PageHead, Table, useBusy } from '../components/ui'
import { AOI, baseLayers, zonesLive, zoneFill, fc, pt } from '../mapstyle'

const KIND = [['Walking in', '#2f80ed'], ['At the ghat', '#8e8e93'], ['Walking out', '#f39c12'], ['Turned back', '#e74c3c']]
const GATE_COLOR = { Open: '#2ecc71', Regulated: '#f1c40f', Closed: '#e74c3c' }

// little 3D person per dot: 8-sided body (0.3 m radius, 1.35 m) and head (0.16 m, 1.45–1.78 m) – visible when the map is tilted
const MLAT = 1 / 111320, MLON = 1 / (111320 * Math.cos(20 * Math.PI / 180))
const ring = (lon, lat, r) => { const c = []; for (let i = 0; i <= 8; i++) { const a = (i % 8) * Math.PI / 4; c.push([lon + Math.cos(a) * r * MLON, lat + Math.sin(a) * r * MLAT]) } return [c] }
function figures(dots, kinds, r) {
  return fc(dots.map(([lon, lat], i) => ({ type: 'Feature', properties: { k: kinds[i] }, geometry: { type: 'Polygon', coordinates: ring(lon, lat, r) } })))
}
const DENS_COLOR = ['interpolate', ['linear'], ['get', 'd'], 0.2, '#b9e4c9', 1, '#2ecc71', 2, '#f1c40f', 3, '#e67e22', 4, '#e74c3c', 5.5, '#8e1b1b']
function densityCells(cells, size) {
  const h = size / 2
  return fc((cells || []).map(([lon, lat, d]) => ({ type: 'Feature', properties: { d: Math.round(d * 10) / 10 },
    geometry: { type: 'Polygon', coordinates: [[[lon - h * MLON, lat - h * MLAT], [lon + h * MLON, lat - h * MLAT], [lon + h * MLON, lat + h * MLAT], [lon - h * MLON, lat + h * MLAT], [lon - h * MLON, lat - h * MLAT]]] } })))
}

const C_PAST = '#2f80ed', C_ASNOW = '#8e8e93', C_PLAN = '#f39c12'
const n_ = (n) => (n == null ? '—' : Number(n).toLocaleString('en-IN'))
const clock = (h, m) => { const t = ((h * 60 + m) % 1440 + 1440) % 1440; return `${String(Math.floor(t / 60)).padStart(2, '0')}:${String(Math.round(t % 60)).padStart(2, '0')}` }

function PastNowFuture({ aoi }) {
  const [p, setP] = useState({ arrivals_pct: 100, gates_open: '', dwell_min: 20, follow_profile: true, horizon_min: 120 })
  const q = new URLSearchParams({ aoi, arrivals_pct: p.arrivals_pct, dwell_min: p.dwell_min, follow_profile: p.follow_profile, horizon_min: p.horizon_min, ...(p.gates_open !== '' ? { gates_open: p.gates_open } : {}) })
  const d = useAsync(() => api.get(`/api/agents/projection?${q}`), [q.toString()], 6000).data
  if (!d) return null
  const maxY = Math.max(...d.past.map((x) => x[1]), ...d.plan.map((x) => x[1]), ...d.as_now.map((x) => x[1]))
  const hl = d.safe <= maxY * 1.4 ? [{ y: d.safe, label: 'Safe limit', color: '#e67e22' }, ...(d.critical <= maxY * 1.4 ? [{ y: d.critical, label: 'Critical', color: '#e74c3c' }] : [])] : []
  const diff = d.plan_peak.people - d.as_now_peak.people
  const set = (k, v) => setP({ ...p, [k]: v })
  return (
    <>
      <div className="pf-story">
        <div className="pf-step" style={{ '--c': C_PAST }}>
          <div className="st-k">1 · Past</div>
          <div className="st-v">{n_(d.past_start)} → {n_(d.people_now)}</div>
          <div className="st-s">last {Math.round(d.past_min)} min · {n_(d.arrivals_pm)} arriving / min</div>
        </div>
        <div className="pf-step" style={{ '--c': 'var(--accent)' }}>
          <div className="st-k">2 · Now · {clock(d.hour, 0)}</div>
          <div className="st-v">{n_(d.people_now)}</div>
          <div className="st-s">people in {d.zones} zones · {n_(d.leaving_pm)} leaving / min</div>
        </div>
        <div className="pf-step" style={{ '--c': C_PLAN }}>
          <div className="st-k">3 · Future · next {p.horizon_min / 60} h</div>
          <div className="st-v">{n_(d.plan_end)} <small style={{ fontSize: 13, fontWeight: 500 }}>at {clock(d.hour, p.horizon_min)}</small></div>
          <div className="st-s">{d.plan_peak.min > 0 ? `peak ${n_(d.plan_peak.people)} at ${clock(d.hour, d.plan_peak.min)} · ` : ''}{d.plan_over_safe_min != null ? <b style={{ color: 'var(--critical)' }}>over safe limit at {clock(d.hour, d.plan_over_safe_min)}</b> : 'within safe limit'}{diff ? ` · ${diff > 0 ? '+' : ''}${n_(diff)} vs as now` : ''}</div>
        </div>
      </div>
      <div className="split" style={{ gridTemplateColumns: 'minmax(0, 3fr) minmax(280px, 1fr)', marginBottom: 12 }}>
        <Card title="People in the area · past → now → future">
          <LineChart height={230} vline={0} hlines={hl} yFormat={(y) => (y >= 1e5 ? (y / 1e5).toFixed(1) + ' L' : y >= 1000 ? Math.round(y / 1000) + 'k' : y)}
            xFormat={(m) => clock(d.hour, m)}
            series={[{ name: 'Past (cameras)', color: C_PAST, area: true, points: d.past },
              { name: 'Future · as now', color: C_ASNOW, dash: true, points: d.as_now },
              { name: 'Future · with settings', color: C_PLAN, width: 2.5, points: d.plan }]} />
        </Card>
        <Card title="Settings">
          <div className="form">
            <Field label={`Arrivals · ${p.arrivals_pct} % of now (${n_(d.plan_arrivals_pm)} / min)`}><input type="range" min="25" max="250" step="5" value={p.arrivals_pct} onChange={(e) => set('arrivals_pct', Number(e.target.value))} /></Field>
            <Field label="Entry gates open"><select value={p.gates_open === '' ? d.gates : p.gates_open} onChange={(e) => set('gates_open', Number(e.target.value))}>{Array.from({ length: d.gates + 1 }, (_, i) => <option key={i} value={i}>{i} of {d.gates}</option>)}</select></Field>
            <Field label="Time at the ghat (min)"><input type="number" min="5" max="90" value={p.dwell_min} onChange={(e) => set('dwell_min', Number(e.target.value) || 20)} /></Field>
            <Field label="Look ahead"><span className="seg">{[60, 120, 180].map((m) => <button key={m} className={p.horizon_min === m ? 'on' : ''} onClick={() => set('horizon_min', m)}>{m / 60} h</button>)}</span></Field>
          </div>
          <label className="row" style={{ fontSize: 13, marginTop: 6 }}><input type="checkbox" checked={p.follow_profile} onChange={(e) => set('follow_profile', e.target.checked)} />Follow the day's arrival curve</label>
          <button className="sm" style={{ marginTop: 8 }} onClick={() => setP({ arrivals_pct: 100, gates_open: '', dwell_min: 20, follow_profile: true, horizon_min: 120 })}>Reset</button>
        </Card>
      </div>
    </>
  )
}

export default function PeopleFlow() {
  const { layers: L, state, toast } = useLive()
  const role = auth.user.role
  const can = ['R2', 'R3', 'R7', 'R8'].includes(role)
  const [d, setD] = useState(null)
  const [cfg, setCfg] = useState({ aoi: 'AOI-1', inflow_pm: 200, dwell_min: 20, scale: 20, follow_profile: false })
  const [target, setTarget] = useState('Z-PG')
  const [sel, setSel] = useState(null)
  const [busy, run] = useBusy()
  const [view, setView] = useState('both')
  const [lanes, setLanes] = useState([])
  useEffect(() => { api.get('/api/lanes').then(setLanes).catch(() => {}) }, [])
  useEffect(() => {
    let stop = false
    const load = () => api.get('/api/agents').then((x) => { if (!stop) { setD(x); if (x.active) setCfg((c) => ({ ...c, ...x.config })) } }).catch(() => {})
    load()
    const t = setInterval(load, 2000)
    return () => { stop = true; clearInterval(t) }
  }, [])
  const active = d?.active
  const aoi = active ? d.aoi : cfg.aoi
  const dests = active ? Object.keys(d.destinations) : Object.keys(d?.defaults?.destinations?.[cfg.aoi] || {})
  useEffect(() => { if (dests.length && !dests.includes(target)) setTarget(dests[0]) }, [dests.join()])
  const zName = (id) => L?.zones.features.find((f) => f.properties.id === id)?.properties.name || id

  const layers = useMemo(() => {
    if (!L) return []
    const out = [...baseLayers(L), { id: 'pfz', type: 'fill', data: zonesLive(L, state), paint: zoneFill(0.16) }]
    if (L.monitored) out.push({ id: 'pfmon', type: 'fill', data: L.monitored, paint: { 'fill-color': '#00b8d9', 'fill-opacity': 0.06, 'fill-outline-color': '#00b8d9' }, tooltip: (p) => `Camera counting area ${p.id}` })
    const lf = fc(lanes.map((l) => ({ type: 'Feature', geometry: l.geometry, properties: { id: l.id, name: l.name, w: l.width_m, used: (d?.lanes_used || []).includes(l.id) } })))
    out.push({ id: 'pflane', type: 'line', data: lf, paint: { 'line-color': '#7b61ff', 'line-width': ['interpolate', ['exponential', 2], ['zoom'], 15, 2, 19, ['*', ['get', 'w'], 6]], 'line-opacity': 0.35 },
      tooltip: (p) => `<b>${p.id} ${p.name}</b><br>planned lane, ${p.w} m wide${p.used ? ' · in use' : ''}` })
    if ((view === 'density' || view === 'both') && d?.density?.length) out.push({ id: 'pfdens', type: 'fill', data: densityCells(d.density, d.density_cell_m || 5),
      paint: { 'fill-color': DENS_COLOR, 'fill-opacity': view === 'density' ? 0.8 : 0.45 }, tooltip: (p) => `${p.d} people / m²` })
    if ((view === 'people' || view === 'both') && d?.dots?.length) {
      const col = ['match', ['get', 'k'], 0, KIND[0][1], 1, KIND[1][1], 2, KIND[2][1], KIND[3][1]]
      out.push({ id: 'pfdots', type: 'circle', data: fc(d.dots.map(([lon, lat], i) => pt(lon, lat, { k: d.kind[i] }))),
        paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 14, 1.2, 17, 2.2, 19, 3.5], 'circle-color': col, 'circle-opacity': 0.9 } })
      out.push({ id: 'pfbody', type: 'fill-extrusion', data: figures(d.dots, d.kind, 0.3), paint: { 'fill-extrusion-color': col, 'fill-extrusion-height': 1.35, 'fill-extrusion-opacity': 0.95 } })
      out.push({ id: 'pfhead', type: 'fill-extrusion', data: figures(d.dots, d.kind, 0.16), paint: { 'fill-extrusion-color': '#e0b58c', 'fill-extrusion-base': 1.45, 'fill-extrusion-height': 1.78, 'fill-extrusion-opacity': 0.95 } })
    }
    if (d?.gates) out.push({ id: 'pfgates', type: 'circle', data: fc(d.gates.map((g) => pt(g.lon, g.lat, g))),
      paint: { 'circle-radius': 9, 'circle-color': ['match', ['get', 'status'], 'Closed', GATE_COLOR.Closed, 'Regulated', GATE_COLOR.Regulated, GATE_COLOR.Open], 'circle-stroke-color': '#fff', 'circle-stroke-width': 2.5 },
      tooltip: (p) => `<b>${p.id} ${p.name}</b><br>${p.status} · ${p.inflow_pm}/min of ${p.capacity_pm}/min${p.waiting_outside ? `<br><b>${p.waiting_outside} waiting outside</b>` : ''}` })
    return out
  }, [L, state, d, view, lanes])

  const go = (path, body, msg) => run(async () => { try { const r = await api.post(path, body); toast(msg || r.message, 'ok'); const x = await api.get('/api/agents'); setD(x) } catch (e) { toast(e.message, 'danger') } })
  const alerts = (state?.open_alerts || []).filter((a) => ['crowd', 'flow_reversal', 'local_density'].includes(a.type) && L?.zones.features.find((f) => f.properties.id === a.zone_id)?.properties.aoi === aoi)

  return (
    <div className="page">
      <PageHead title="People flow simulation" tag="SIM"
        actions={can && (active
          ? <button onClick={() => go('/api/agents/stop', {}, 'Simulation stopped – cameras back to the standard feed')}><Icon name="pause" />Stop</button>
          : <button className="primary" disabled={busy} onClick={() => go('/api/agents/start', cfg, 'People flow started')}><Icon name="play" />Start</button>)} />
      <PastNowFuture aoi={aoi} />
      <h3 className="pf-sub">Walkers on the map</h3>
      {active && <div className="kpis">
        <Kpi label="People in the area" value={d.people.toLocaleString('en-IN')} sub={`1 dot = ${d.scale} people`} />
        <Kpi label="Walking in" value={d.inbound.toLocaleString('en-IN')} color={KIND[0][1]} />
        <Kpi label="At the ghats" value={d.at_ghat.toLocaleString('en-IN')} />
        <Kpi label="Walking out" value={d.outbound.toLocaleString('en-IN')} color={KIND[2][1]} />
        <Kpi label="Turned back" value={d.panic.toLocaleString('en-IN')} color={d.panic ? 'var(--critical)' : undefined} />
        <Kpi label="Crowd / flow alerts" value={alerts.length} color={alerts.length ? 'var(--high)' : undefined} sub="in this area" />
      </div>}
      <div className="split">
        <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom + 0.4} flyTo={{ ...AOI[aoi], zoom: AOI[aoi].zoom + 0.4 }} layers={layers} style={{ minHeight: 620 }}>
          <div className="map-overlay tl"><div className="seg">{[['people', 'People'], ['density', 'Density'], ['both', 'Both']].map(([k, l]) => <button key={k} className={view === k ? 'on' : ''} onClick={() => setView(k)}>{l}</button>)}</div></div>
          <div className="map-overlay bl legend">
            {view !== 'density' && KIND.map(([n, c]) => <div className="item" key={n}><span className="sw" style={{ background: c }} />{n}</div>)}
            {view !== 'people' && [['< 1', '#2ecc71'], ['1–2', '#f1c40f'], ['2–3', '#e67e22'], ['3–4', '#e74c3c'], ['> 4 people / m²', '#8e1b1b']].map(([n, c]) => <div className="item" key={n}><span className="sw" style={{ background: c }} />{n}</div>)}
            {lanes.length > 0 && <div className="item"><span className="sw" style={{ background: '#7b61ff', opacity: 0.5 }} />Planned lane</div>}
            {Object.entries(GATE_COLOR).map(([n, c]) => <div className="item" key={n}><span className="sw" style={{ background: c, borderRadius: 6 }} />Gate {n.toLowerCase()}</div>)}
            <div className="hint" style={{ marginTop: 4 }}>Tilt the map (3D) to see people as figures</div>
          </div>
        </TwinMap>
        <div className="col">
          {!active && <Card title="Walker settings">
            <div className="form">
              <Field label="Area"><select value={cfg.aoi} onChange={(e) => setCfg({ ...cfg, aoi: e.target.value })}><option value="AOI-1">Pushkar Ghat / Godavari ghats</option><option value="AOI-2">Kovvur</option></select></Field>
              <Field label="Arrivals per gate (people / min)"><input type="number" min="10" max="800" value={cfg.inflow_pm} onChange={(e) => setCfg({ ...cfg, inflow_pm: Number(e.target.value) })} /></Field>
              <Field label="Time at the ghat (min)"><input type="number" min="3" max="90" value={cfg.dwell_min} onChange={(e) => setCfg({ ...cfg, dwell_min: Number(e.target.value) })} /></Field>
              <Field label="People per dot"><select value={cfg.scale} onChange={(e) => setCfg({ ...cfg, scale: Number(e.target.value) })}>{[5, 10, 20, 50].map((x) => <option key={x} value={x}>{x}</option>)}</select></Field>
            </div>
            <label className="row" style={{ fontSize: 13, marginTop: 6 }}><input type="checkbox" checked={cfg.follow_profile} onChange={(e) => setCfg({ ...cfg, follow_profile: e.target.checked })} />Follow the day's arrival curve</label>
            <div className="hint" style={{ marginTop: 6 }}>Destinations: {dests.map(zName).join(', ')}. Walkers use the planned approach lanes (Planning ▸ Approach Lanes) where a lane links a gate to a ghat, and the street network otherwise. While it runs, the cameras of this area count the walkers instead of the standard simulated feed (real video feeds keep priority).</div>
          </Card>}
          {active && can && <Card title="Scenarios">
            <div className="row" style={{ marginBottom: 6 }}><span>Ghat</span><select value={target} onChange={(e) => setTarget(e.target.value)}>{dests.map((z) => <option key={z} value={z}>{zName(z)}</option>)}</select></div>
            <div className="row">
              <button onClick={() => go('/api/agents/scenario', { kind: 'surge', mult: 3, zone_id: target })}>Surge ×3 towards {zName(target).split(' ')[0]}</button>
              <button className="danger" onClick={() => go('/api/agents/scenario', { kind: 'turn_back', zone_id: target })}>Turn-back at {zName(target).split(' ')[0]}</button>
              <button onClick={() => go('/api/agents/scenario', { kind: 'calm' })}>Back to normal</button>
            </div>
            <div className="hint" style={{ marginTop: 6 }}>Surge: more arrivals at every gate, most heading to that ghat – expect hotspot and density alerts. Turn-back: people near the ghat suddenly walk away – expect the flow-reversal alert within a minute.</div>
          </Card>}
          {active && <Card title="Entry gates" flush>
            <Table rows={d.gates} rowKey={(g) => g.id} cols={[
              { h: 'Gate', r: (g) => <><b>{g.id}</b><div className="muted" style={{ fontSize: 11 }}>{g.name}</div></> },
              { h: 'Status', r: (g) => <Badge v={g.status === 'Closed' ? 'Critical' : g.status === 'Regulated' ? 'Medium' : 'OK'}>{g.status}</Badge> },
              { h: 'In / min', r: (g) => <>{g.inflow_pm}<span className="muted"> / {g.capacity_pm}</span></> },
              { h: 'Outside', r: (g) => g.waiting_outside ? <b style={{ color: 'var(--critical)' }}>{g.waiting_outside}</b> : '—' },
              { h: 'Sent on', r: (g) => g.redirected || '—' },
              { h: '', r: (g) => can && <div className="row" style={{ gap: 4 }}>{['Open', 'Regulated', 'Closed'].filter((x) => x !== g.status).map((x) => <button key={x} className={'sm ' + (x === 'Closed' ? 'danger' : '')} onClick={() => go(`/api/gates/${g.id}`, { status: x }, `${g.id} ${x === 'Regulated' ? 'regulated (half capacity)' : x === 'Closed' ? 'closed – arrivals sent to the nearest open gate' : 'opened'}`)}>{x === 'Regulated' ? 'Regulate' : x === 'Closed' ? 'Close' : 'Open'}</button>)}</div> }]} />
          </Card>}
          {active && <Card title={`Alerts in this area (${alerts.length})`}>
            {alerts.length === 0 && <div className="muted">No crowd or flow alerts.</div>}
            {alerts.slice(0, 8).map((a) => <div key={a.id} className={`aitem sev-${a.severity}`} onClick={() => setSel(a.id)} style={{ cursor: 'pointer' }}>
              <div className="title">{a.title}</div><div className="meta"><Badge v={a.severity} /><Badge v={a.status} />{a.id}</div></div>)}
          </Card>}
        </div>
      </div>
      {sel && <AlertDrawer id={sel} onClose={() => setSel(null)} />}
    </div>
  )
}
