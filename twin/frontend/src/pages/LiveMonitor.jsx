import Icon from '../components/Icon'
import React, { useEffect, useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import AlertDrawer from '../components/AlertDrawer'
import Assistant from '../components/Assistant'
import { useLive } from '../store'
import { api, auth } from '../api'
import { Badge, Kpi, LineChart, Card } from '../components/ui'
import { AOI, baseLayers, zonesLive, zoneFill, heatPaint, heatData, heatPaintEst, heatEstData, fc, pt, CLS_COLOR, SEV_COLOR, fmtTime, takePendingActions } from '../mapstyle'

// circle polygon (metres) for VA location-error radius
const circle = (lon, lat, r, n = 40) => ({ type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [Array.from({ length: n + 1 }, (_, i) => {
  const a = (i / n) * 2 * Math.PI; return [lon + (r * Math.cos(a)) / (111320 * Math.cos((lat * Math.PI) / 180)), lat + (r * Math.sin(a)) / 110540] })] } })
const dist = (a, b) => { const k = Math.cos((a[1] * Math.PI) / 180); return Math.hypot((a[0] - b[0]) * 111320 * k, (a[1] - b[1]) * 110540) }

const TEAM_COLOR = { available: '#4dabf7', busy: '#f39c12', dispatched: '#f39c12' }
const LAYERS = [['heat', 'Heatmap (measured)'], ['est', 'Estimated density – whole area'], ['people', 'People detected (live video)'], ['zones', 'Zone colours'], ['cams', 'Cameras'], ['cones', 'View cones'], ['gates', 'Gates & holding'],
  ['teams', 'Teams & vehicles'], ['fac', 'Facilities'], ['vms', 'VMS / PA'], ['alerts', 'Alert pins'], ['proc', 'Processions & closures'], ['tiers', 'Ghat steps & water line'], ['mf', 'Pro model alerts'], ['trip', 'Gate tripwires'], ['mon', 'Monitored areas (P-09)']]

export default function LiveMonitor() {
  const { state, layers: L } = useLive()
  const [aoi, setAoi] = useState('AOI-1')
  const [show, setShow] = useState({ heat: true, est: true, people: true, zones: true, cams: true, cones: false, gates: true, teams: true, fac: true, vms: false, alerts: true, proc: true, tiers: true, mf: true, trip: false, mon: false })
  const [sel, setSel] = useState(null)
  const [zoneSel, setZoneSel] = useState('Z-PG')
  const [fly, setFly] = useState(null)
  const [hl, setHl] = useState(null)
  const [ai, setAi] = useState(null)
  const [showAi, setShowAi] = useState(false)
  const [zfc, setZfc] = useState(null)
  const [mfMap, setMfMap] = useState(null)
  useEffect(() => {
    if (!show.mf) return
    let on = true
    const get = () => api.get('/api/metafusion/map').then((d) => on && setMfMap(d)).catch(() => {})
    get(); const id = setInterval(get, 6000)
    return () => { on = false; clearInterval(id) }
  }, [show.mf])
  const [vroute, setVroute] = useState(null)
  const [measure, setMeasure] = useState(null)
  const [selA, setSelA] = useState(null)

  // UC-18 voice avatar → map actions (fly / layer / panel / highlight / route)
  const applyActions = React.useCallback((acts) => {
    for (const a of acts || []) {
      if (a.type === 'fly') { setFly({ center: a.center, zoom: a.zoom || 17.5, k: Date.now() }); if (a.center?.[0] < 73.65) setAoi('AOI-2'); else if (a.center) setAoi('AOI-1') }
      if (a.type === 'layer') setShow((s) => ({ ...s, [a.layer]: a.on !== false }))
      if (a.type === 'panel' && a.zone_id) setZoneSel(a.zone_id)
      if (a.type === 'highlight') setHl({ zones: a.zones || [], cameras: a.cameras || [] })
      if (a.type === 'route') setVroute(a.geometry)
    }
  }, [])
  React.useEffect(() => {
    const p = takePendingActions(); if (p) setTimeout(() => applyActions(p), 400)
    const h = (e) => { takePendingActions(); applyActions(e.detail) }
    window.addEventListener('pdt-map-actions', h)
    return () => window.removeEventListener('pdt-map-actions', h)
  }, [applyActions])
  React.useEffect(() => { if (!sel) { setSelA(null); return } api.get(`/api/alerts/${sel}`).then(setSelA).catch(() => {}) }, [sel])

  React.useEffect(() => {
    let stop = false
    const load = () => api.get(`/api/forecast/${zoneSel}`).then((d) => !stop && setZfc(d)).catch(() => {})
    load(); const t = setInterval(load, 10000)
    return () => { stop = true; clearInterval(t) }
  }, [zoneSel])

  const camFC = useMemo(() => {
    if (!L || !state) return null
    const off = new Set(state.offline_cams)
    const hlc = new Set(hl?.cameras || [])
    return fc(L.cameras.features.map((f) => ({ ...f, properties: { ...f.properties, off: off.has(f.properties.id), hl: hlc.has(f.properties.id) } })))
  }, [L, state?.offline_cams?.join(','), hl])

  const dyn = useMemo(() => {
    if (!state || !L) return {}
    const gates = fc(L.gates.features.map((f) => ({ ...f, properties: { ...f.properties, status: state.gates[f.properties.id] } })))
    const holding = fc(L.zones.features.filter((f) => f.properties.type === 'holding').map((f) => ({ ...f, properties: { ...f.properties, ...(state.holding[f.properties.id] || {}) } })))
    const teams = fc([...state.teams.map((t) => pt(t.lon, t.lat, { ...t, kind: 'team' })), ...state.vehicles.map((v) => pt(v.lon, v.lat, { ...v, kind: 'vehicle' }))])
    const alerts = fc(state.open_alerts.filter((a) => a.location).map((a) => pt(a.location[0], a.location[1], { id: a.id, severity: a.severity, title: a.title, status: a.status })))
    const procs = fc(state.processions.map((p) => pt(p.lon, p.lat, { id: p.id, akhara: p.akhara, eta: p.eta_min, pct: p.pct, status: p.status })))
    const vms = fc(L.vms.features.map((f) => ({ ...f, properties: { ...f.properties, message: state.vms[f.properties.id] || '' } })))
    return { gates, holding, teams, alerts, procs, vms }
  }, [state, L])

  const mapLayers = useMemo(() => {
    if (!L || !state) return []
    const out = baseLayers(L, { network: true })
    const zl = zonesLive(L, state)
    if (show.zones) out.push({ id: 'zfill', type: 'fill', data: zl, paint: zoneFill(0.22), onClick: (f) => setZoneSel(f.properties.id),
      tooltip: (p) => `<b>${p.name}</b><br>${p.d} p/m² · <b>${p.cls}</b>${p.lc ? ' · <i>low confidence</i>' : ''}<br>≈${p.c} people · coverage ${p.cov}% · trend ${p.tr}%${p.use != null ? ` · capacity used ${p.use}%` : ''}`
        + (p.ed != null ? `<br><span style="opacity:.8">Whole zone (${p.em}% measured, rest estimated): ${p.ed} p/m² · ≈${p.ep} people · confidence ${Math.round(p.ec * 100)}%${p.eo ? ' · <b>no camera – estimate only</b>' : ''}</span>` : '') })
    if (show.zones) out.push({ id: 'zlc', type: 'line', data: zl, filter: ['==', ['get', 'lc'], true], paint: { 'line-color': '#bdc3c7', 'line-width': 2.5, 'line-dasharray': [0.6, 1.2] } })
    out.push({ id: 'zline', type: 'line', data: zl, paint: { 'line-color': ['match', ['get', 'cls'], 'Normal', CLS_COLOR.Normal, 'Moderate', CLS_COLOR.Moderate, 'High', CLS_COLOR.High, 'Critical', CLS_COLOR.Critical, '#7f8c8d'], 'line-width': ['case', ['in', ['get', 'id'], ['literal', hl?.zones || []]], 4, 1.6] } })
    if (state.avoid_zones && Object.keys(state.avoid_zones).length) out.push({ id: 'avoid', type: 'line', data: L.zones, filter: ['in', ['get', 'id'], ['literal', Object.keys(state.avoid_zones)]], paint: { 'line-color': '#ff4d6d', 'line-width': 4, 'line-dasharray': [1, 1] } })
    if (show.tiers && L.step_tiers) {
      const sub = state.water?.submerged_tiers || [], dng = state.water?.danger_tiers || []
      out.push({ id: 'tiers', type: 'fill', data: L.step_tiers, paint: { 'fill-color': ['case', ['in', ['get', 'id'], ['literal', sub]], '#2f7fb3', ['in', ['get', 'id'], ['literal', dng]], '#c0392b', '#8d7b62'], 'fill-opacity': ['case', ['in', ['get', 'id'], ['literal', dng]], 0.7, 0.5] },
        tooltip: (p) => `Step tier ${p.tier} · ${p.elevation_m} m${sub.includes(p.id) ? ' · <b>submerged</b>' : dng.includes(p.id) ? ' · <b>danger strip</b>' : ''}<br>gauge ${state.water?.level_m} m` })
    }
    if (show.mon && L.monitored) out.push({ id: 'mon', type: 'fill', data: L.monitored, paint: { 'fill-color': '#2ecc71', 'fill-opacity': 0.12, 'fill-outline-color': '#2ecc71' }, tooltip: (p) => `Monitored area ${p.id}` })
    if (show.est) out.push({ id: 'heatest', type: 'heatmap', data: heatEstData(state.heat_est), paint: heatPaintEst })
    if (show.heat) out.push({ id: 'heat', type: 'heatmap', data: heatData(state.heat), paint: heatPaint })
    if (show.people && state.people?.length) out.push({ id: 'people', type: 'circle', data: fc(state.people.map(([lon, lat]) => pt(lon, lat))),
      paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 15, 1.5, 19, 4], 'circle-color': '#ffffff', 'circle-stroke-color': '#0b1424', 'circle-stroke-width': 1 },
      tooltip: () => 'Person detected in live video (foot point projected with the camera calibration)' })
    if (show.proc) {
      out.push({ id: 'closures', type: 'line', data: L.network, filter: ['in', ['get', 'id'], ['literal', state.closures]], paint: { 'line-color': '#ff4d6d', 'line-width': 4, 'line-opacity': 0.8 },
        tooltip: () => 'Closed (procession / corridor)' })
      out.push({ id: 'corr', type: 'line', data: L.network, filter: ['in', ['get', 'id'], ['literal', state.restricted_edges]], paint: { 'line-color': '#00e5ff', 'line-width': 5 }, tooltip: () => 'Emergency corridor (restricted)' })
      out.push({ id: 'proute', type: 'line', data: L.procession_routes, paint: { 'line-color': '#d7aefb', 'line-width': 2, 'line-dasharray': [2, 2] } })
      out.push({ id: 'procs', type: 'circle', data: dyn.procs, paint: { 'circle-radius': 8, 'circle-color': '#9b59b6', 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 },
        tooltip: (p) => `<b>${p.akhara}</b><br>${p.status} · ${p.pct}% of route · ETA ${p.eta} min` })
    }
    if (show.cones) out.push({ id: 'cones', type: 'fill', data: L.cones, paint: { 'fill-color': '#4dabf7', 'fill-opacity': 0.08, 'fill-outline-color': '#4dabf7' } })
    if (show.gates) {
      out.push({ id: 'hold', type: 'fill', data: dyn.holding, paint: { 'fill-color': ['case', ['get', 'open'], '#9b59b6', '#3b2d4d'], 'fill-opacity': 0.45 },
        tooltip: (p) => `<b>${p.name}</b><br>${p.open ? 'OPEN' : 'closed'} · ${p.occ}/${p.cap} (${p.pct}%)` })
      out.push({ id: 'gates', type: 'circle', data: dyn.gates, paint: { 'circle-radius': 6, 'circle-color': ['match', ['get', 'status'], 'Regulated', '#f1c40f', 'Closed', '#e74c3c', '#2ecc71'], 'circle-stroke-color': '#111', 'circle-stroke-width': 2 },
        tooltip: (p) => { const g = state.gate_flow?.[p.id]; return `<b>${p.id} ${p.name}</b><br>${p.status} · clear width ${p.clear_width_m} m${g ? `<br>tripwire: in ${g.in_pm}/min · out ${g.out_pm}/min · net ${g.net_pm}/min` : ''}` } })
      if (show.trip && L.tripwires) out.push({ id: 'trip', type: 'line', data: L.tripwires, paint: { 'line-color': '#00e5ff', 'line-width': 3 }, tooltip: (p) => `Tripwire ${p.gate_id} · ${p.camera_id}` })
    }
    if (show.fac) out.push({ id: 'fac', type: 'circle', data: L.facilities, filter: ['in', ['get', 'type'], ['literal', ['medical_post', 'help_desk', 'police_post', 'hospital']]],
      paint: { 'circle-radius': 5, 'circle-color': ['match', ['get', 'type'], 'medical_post', '#ff6b81', 'hospital', '#ff2d55', 'help_desk', '#4dabf7', '#a29bfe'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 1 },
      tooltip: (p) => `<b>${p.name}</b><br>${p.type.replace('_', ' ')}` })
    if (show.vms) {
      out.push({ id: 'vms', type: 'circle', data: dyn.vms, paint: { 'circle-radius': 6, 'circle-color': ['case', ['!=', ['get', 'message'], ''], '#f39c12', '#576574'] }, tooltip: (p) => `<b>${p.name}</b><br>${p.message || '<i>blank</i>'}` })
      out.push({ id: 'pa', type: 'circle', data: L.pa, paint: { 'circle-radius': 3.5, 'circle-color': '#00d2d3' }, tooltip: (p) => `<b>${p.id}</b> ${p.db_1m} dB@1m` })
    }
    if (show.cams) out.push({ id: 'cams', type: 'circle', data: camFC, paint: { 'circle-radius': ['case', ['get', 'hl'], 8, 3.5], 'circle-color': ['case', ['get', 'off'], '#7f8c8d', ['get', 'hl'], '#00e5ff', '#e6edf7'], 'circle-stroke-color': '#0b1424', 'circle-stroke-width': 1 },
      tooltip: (p) => `<b>${p.id}</b> ${p.off ? '(offline)' : ''}${p.live_source === 'video' ? ' · <b>live video</b>' : ''}<br><img src="${p.live_source === 'video' ? `/api/video/frame/${p.id}.jpg?token=${encodeURIComponent(auth.token)}&t=${state.tsec}` : `/api/cameras/${p.id}/snapshot.svg?t=${state.tsec}`}" width="260"/>` })
    if (show.teams) out.push({ id: 'teams', type: 'circle', data: dyn.teams, paint: { 'circle-radius': ['case', ['==', ['get', 'kind'], 'vehicle'], 7, 5], 'circle-color': ['match', ['get', 'status'], 'available', '#4dabf7', '#f39c12'], 'circle-stroke-color': ['case', ['==', ['get', 'kind'], 'vehicle'], '#ff2d55', '#fff'], 'circle-stroke-width': 2 },
      tooltip: (p) => `<b>${p.id}</b> ${p.type}<br>${p.status}${p.manual ? ' · on phone' : ''}` })
    if (show.alerts) out.push({ id: 'apins', type: 'circle', data: dyn.alerts, paint: { 'circle-radius': 9, 'circle-color': ['match', ['get', 'severity'], 'Critical', SEV_COLOR.Critical, 'High', SEV_COLOR.High, 'Medium', SEV_COLOR.Medium, SEV_COLOR.Low], 'circle-stroke-color': '#fff', 'circle-stroke-width': 2, 'circle-opacity': 0.92 },
      onClick: (f) => setSel(f.properties.id), tooltip: (p) => `<b>${p.title}</b><br>${p.severity} · ${p.status}` })
    if (show.mf && mfMap?.alerts?.features?.length) out.push({ id: 'mfal', type: 'circle', data: mfMap.alerts,
      paint: { 'circle-radius': ['match', ['get', 'priority'], 'P1', 7, 'P2', 6, 4], 'circle-color': ['match', ['get', 'priority'], 'P1', '#e74c3c', 'P2', '#e67e22', 'P3', '#f1c40f', '#3498db'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 1, 'circle-translate': [9, -9] },
      tooltip: (p) => `<b>${p.what}</b> · ${p.priority} · Pro model${p.test ? ' (TEST)' : ''}<br>${p.crowd ? p.crowd + ' people · ' + p.status + '<br>' : ''}${p.cpi != null ? 'Correlated risk ' + p.cpi + ' ' + p.band + '<br>' : ''}${(p.time || '').replace('T', ' ').slice(0, 19)}` })
    if (vroute) out.push({ id: 'vroute', type: 'line', data: { type: 'Feature', geometry: vroute, properties: {} }, paint: { 'line-color': '#00e5ff', 'line-width': 5, 'line-opacity': 0.85 } })
    if (selA?.location && selA.error_radius_m) out.push({ id: 'errr', type: 'fill', data: circle(selA.location[0], selA.location[1], selA.error_radius_m), paint: { 'fill-color': '#ff4d6d', 'fill-opacity': 0.18, 'fill-outline-color': '#ff4d6d' },
      tooltip: () => `Location ±${selA.error_radius_m} m (${selA.location_method})` })
    if (measure?.length) {
      out.push({ id: 'meas-l', type: 'line', data: { type: 'Feature', geometry: { type: 'LineString', coordinates: measure }, properties: {} }, paint: { 'line-color': '#ffd166', 'line-width': 2.5, 'line-dasharray': [2, 1] } })
      out.push({ id: 'meas-p', type: 'circle', data: fc(measure.map((c) => pt(c[0], c[1]))), paint: { 'circle-radius': 4, 'circle-color': '#ffd166' } })
    }
    return out
  }, [L, state, show, camFC, dyn, hl, vroute, selA, measure, mfMap])

  if (!state || !L) return <div className="page muted">Connecting to live twin…</div>
  const zs = Object.entries(state.zones).filter(([id]) => L.zones.features.find((f) => f.properties.id === id)?.properties.aoi === aoi)
  const zName = (id) => L.zones.features.find((f) => f.properties.id === id)?.properties.name || id
  const people = zs.reduce((s, [, z]) => s + z.c, 0)
  const hot = zs.filter(([, z]) => z.cls === 'High' || z.cls === 'Critical').length
  const soon = zs.filter(([, z]) => (z.ttc != null && z.ttc > 0) || (z.spc === 'Critical' && z.cls !== 'Critical')).length
  const crit = state.open_alerts.filter((a) => a.severity === 'Critical').length
  const busy = state.teams.filter((t) => t.status !== 'available').length
  const z = state.zones[zoneSel]
  const simT = (tsec) => { const ms = new Date(state.t).getTime() - (state.tsec - tsec) * 1000; return new Date(ms + 19800000).toISOString().slice(11, 16) }

  return (
    <div className="page" style={{ height: '100%' }}>
      <div className="kpis">
        <Kpi label={`People in ${aoi}`} value={people.toLocaleString('en-IN')} sub="estimated from VA counts" />
        <Kpi label="Zones High / Critical" value={hot} color={hot ? 'var(--high)' : undefined} sub={`${zs.length} zones`} />
        <Kpi label="Critical within 2 h" value={soon} color={soon ? 'var(--critical)' : undefined} sub="forecast P-07 or simulated from now" />
        <Kpi label="Open alerts" value={state.open_alerts.length} sub={`${crit} critical`} color={crit ? 'var(--critical)' : undefined} />
        <Kpi label="Teams busy" value={`${busy}/${state.teams.length}`} sub={`${state.vehicles.filter((v) => v.status !== 'available').length} vehicles out`} />
        <Kpi label="River / weather" value={`${state.river_level.toFixed(2)} m`} sub={`${(state.water?.submerged_tiers || []).length} steps under · ${state.weather.temp_c}°C · rain ${state.weather.rain_mmh} mm/h · ${state.weather_source || 'SIM'}`} />
      </div>
      <div className="split" style={{ flex: 1, minHeight: 560 }}>
        <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom} layers={mapLayers} flyTo={fly} style={{ height: '100%', minHeight: 520 }} onClick={(ll) => measure && setMeasure([...measure, [ll.lng, ll.lat]])}
          toggles={LAYERS.map(([k, label]) => ({ key: k, label, on: show[k], onChange: () => setShow((x) => ({ ...x, [k]: !x[k] })) }))}>
          <div className="map-overlay tl" style={{ padding: 6 }}>
            <div className="row" style={{ gap: 6 }}>
              <span className="seg">{['AOI-1', 'AOI-2'].map((a) => <button key={a} className={aoi === a ? 'on' : ''} onClick={() => { setAoi(a); setFly({ ...AOI[a], k: Date.now() }) }}>{a === 'AOI-1' ? 'Pushkar Ghat' : 'Kovvur'}</button>)}</span>
              <button className={'sm ' + (measure ? 'primary' : '')} title="Measure distance (click points on the map)" aria-label="Measure distance" onClick={() => setMeasure(measure ? null : [])}><Icon name="ruler" />Measure</button>
            </div>
          </div>
          <div className="map-overlay bl legend">
            <b style={{ fontSize: 11 }}>Density (p/m², sample bands)</b>
            {Object.entries(CLS_COLOR).map(([k, c]) => <div className="item" key={k}><span className="sw" style={{ background: c }} />{k}</div>)}
            <div className="item"><span className="sw" style={{ background: '#7f8c8d' }} />Stale / no data</div>
            <div className="item"><span className="sw lc" style={{ border: '1px dashed #bdc3c7' }} />Low confidence (coverage &lt; floor)</div>
            {show.tiers && <><div className="item"><span className="sw" style={{ background: '#2f7fb3' }} />Submerged step (gauge {state.water?.level_m} m)</div><div className="item"><span className="sw" style={{ background: '#c0392b' }} />Danger strip at water line</div></>}
          </div>
          {measure && <div className="map-overlay tr" style={{ right: 50, top: 50 }}>{measure.length < 2 ? 'Click points on the map' : `${Math.round(measure.slice(1).reduce((s, c, i) => s + dist(measure[i], c), 0))} m`} <button className="sm ghost" onClick={() => setMeasure([])}>reset</button></div>}
          {vroute && <button className="sm map-overlay" style={{ left: '50%', top: 10 }} onClick={() => setVroute(null)}>clear route</button>}
          {state.drill && <div className="map-overlay tr" style={{ right: 50, color: 'var(--critical)', fontWeight: 700 }}>DRILL – scenario playback</div>}
          <button className="primary" style={{ position: 'absolute', right: 12, bottom: 30, zIndex: 6 }} onClick={() => setShowAi(!showAi)}>Ask AI</button>
        </TwinMap>
        <div className="col" style={{ minHeight: 0 }}>
          <Card title={`Alerts (${state.open_alerts.length})`} style={{ maxHeight: 330, display: 'flex', flexDirection: 'column' }}>
            <div className="alist scroll" style={{ flex: 1 }}>
              {state.open_alerts.length === 0 && <div className="muted">No open alerts</div>}
              {state.open_alerts.map((a) => (
                <div key={a.id} className={'aitem sev-' + a.severity} onClick={() => { setSel(a.id); a.location && setFly({ center: a.location, zoom: 17.5, k: a.id }) }}>
                  <div className="title">{a.title}</div>
                  <div className="meta"><Badge v={a.severity} /><Badge v={a.status} /><span>{fmtTime(a.created)}</span><span>{a.owner_dept}</span>{a.count > 1 && <span>×{a.count}</span>}{a.escalation_level > 0 && <span style={{ color: 'var(--critical)' }}>escalated L{a.escalation_level}</span>}</div>
                </div>
              ))}
            </div>
          </Card>
          <Card title={zName(zoneSel)} right={z && <><Badge v={z.st ? 'Stale' : z.cls} /><span className="muted">{z.d} p/m²</span></>}>
            {z && <div className="row" style={{ fontSize: 12.5, marginBottom: 4 }}>
              <span>≈{z.c.toLocaleString('en-IN')} people</span><span>trend {z.tr > 0 ? '+' : ''}{z.tr}%</span><span>coverage {z.cov}%</span><span>risk {z.r}</span>
              {z.fc > 0.5 && <Badge v="High">counter-flow {z.fc}</Badge>}
              {z.lc && <Badge v="LowConf" title="Monitored coverage below the floor – value is indicative">low confidence</Badge>}
              {z.use != null && <span>capacity used {z.use}%</span>}
            </div>}
            {zfc && <LineChart height={120} xFormat={simT}
              series={[{ name: 'Density', color: '#4dabf7', points: zfc.history, area: true },
                { name: 'Forecast p50', color: '#f39c12', dash: true, points: [[state.tsec, zfc.now], ...[30, 60, 90, 120].map((h) => [state.tsec + h * 60, zfc.horizons[h].p50])] },
                ...(zfc.simulated?.length ? [{ name: 'Simulated from now', color: '#9b59b6', dash: true, points: [[state.tsec, zfc.now], ...zfc.simulated] }] : [])]}
              hlines={[{ y: zfc.bands.high, color: '#e67e22', label: 'High' }, { y: zfc.bands.critical, color: '#e74c3c', label: 'Critical' }]} />}
            {zfc && <div className="muted" style={{ fontSize: 11.5 }}>
              Forecast: {zfc.time_to_critical_min != null ? <b>Critical in {zfc.time_to_critical_min} min</b> : 'not critical within 2 h'}
              {' · '}simulated from now: {zfc.sim_time_to_critical_min != null ? <b>Critical in {zfc.sim_time_to_critical_min} min</b> : zfc.sim_time_to_high_min != null ? `High in ${zfc.sim_time_to_high_min} min` : 'stays below High'}
              {' · '}+1 h {zfc.horizons[60].p50} · +2 h {zfc.horizons[120].p50} ({zfc.horizons[120].p10}–{zfc.horizons[120].p90}) p/m²
              {zfc.events?.map((e) => <div key={e.name}><Badge v="Medium">calendar</Badge> {e.name} {e.in_min >= 0 ? `in ${e.in_min} min` : `started ${-e.in_min} min ago`}</div>)}
              <div>conf {zfc.confidence} · {zfc.fallback ? <span className="fallback">{zfc.engine}</span> : zfc.engine}</div></div>}
          </Card>
          <Card title="Zones" flush style={{ flex: 1, minHeight: 160, display: 'flex', flexDirection: 'column' }}>
            <div className="scroll" style={{ flex: 1 }}>
              <table className="t">
                <thead><tr><th>Zone</th><th>p/m²</th><th>Class</th><th title="forecast p50">+1 h</th><th title="forecast p50">+2 h</th><th title="peak of the simulation from now (next 2 h)">2 h peak</th></tr></thead>
                <tbody>
                  {zs.sort((a, b) => b[1].d - a[1].d).map(([id, v]) => (
                    <tr key={id} className={'click ' + (id === zoneSel ? 'sel' : '')} onClick={() => setZoneSel(id)}>
                      <td>{zName(id)}</td><td><b>{v.d}</b></td><td><Badge v={v.st ? 'Stale' : v.cls} />{v.lc && <Badge v="LowConf" title="low confidence">LC</Badge>}</td><td>{v.f60 ?? '—'}</td><td>{v.f120 ?? '—'}</td><td>{v.sp != null ? <span title={`in ${v.spt} min`} style={{ color: CLS_COLOR[v.spc] && v.spc !== 'Normal' ? CLS_COLOR[v.spc] : undefined, fontWeight: v.spc !== 'Normal' ? 600 : 400 }}>{v.sp}</span> : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      </div>
      {sel && <AlertDrawer id={sel} onClose={() => setSel(null)} onAsk={(a) => { setShowAi(true); setAi({ key: a.id + Date.now(), question: a.zone_id ? `How crowded is ${zName(a.zone_id)} now?` : a.title, context: { zone_id: a.zone_id, camera_id: a.camera_id } }) }} />}
      {showAi && (
        <div className="drawer" style={{ width: 'min(460px, 100vw)', zIndex: 45 }}>
          <div className="dh"><b>AI assistant</b><span className="muted" style={{ fontSize: 12 }}>camera-integrated, with proof</span><button className="sm right" aria-label="Close" onClick={() => setShowAi(false)}><Icon name="close" size={14} /></button></div>
          <div className="db" style={{ flex: 1 }}><Assistant compact initial={ai} onHighlight={(h) => { setHl(h); if (h.cameras?.length) { const c = L.cameras.features.find((f) => f.properties.id === h.cameras[0]); c && setFly({ center: c.geometry.coordinates, zoom: 18, k: Date.now() }) } }} /></div>
        </div>
      )}
    </div>
  )
}
