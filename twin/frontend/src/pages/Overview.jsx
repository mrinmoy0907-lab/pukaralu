import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import TwinMap, { getMapPrefs, setMapPrefs } from '../components/TwinMap'
import { loadInboxLayers } from '../components/inboxLayers'
import FolderLayers from '../components/FolderLayers'
import Icon from '../components/Icon'
import { useLive } from '../store'
import { Card, LineChart, Tabs } from '../components/ui'
import { MapLegend } from './poc/common'
import { AOI, baseLayers, zonesLive, zoneFill, heatPaint, heatData, heatPaintEst, heatEstData, fc, pt, CLS_COLOR, SEV_COLOR } from '../mapstyle'

const nIN = (x) => (x == null ? '—' : Math.round(x).toLocaleString('en-IN'))
const CLS_ORDER = ['Normal', 'Moderate', 'High', 'Critical']
const trafficOf = (r) => (r >= 0.75 ? ['Smooth', 'var(--ok)'] : r >= 0.5 ? ['Moderate', 'var(--moderate)'] : ['Heavy', 'var(--critical)'])

function Spark({ values, color = 'var(--accent)', h = 34, w = 110 }) {
  const v = values.filter((x) => x != null && isFinite(x))
  if (v.length < 2) return <svg width={w} height={h} aria-hidden="true" />
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1
  const pts = v.map((y, i) => [(i / (v.length - 1)) * w, h - 3 - ((y - lo) / span) * (h - 8)])
  const d = pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join('')
  return (
    <svg width={w} height={h} className="spark" aria-hidden="true">
      <path d={`${d}L${w} ${h}L0 ${h}Z`} fill={color} opacity=".16" />
      <path d={d} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" />
    </svg>
  )
}

function KpiCard({ icon, label, value, delta, color, series, explain, onClick, sub }) {
  return (
    <button className="ov-kpi" onClick={onClick} data-explain={explain} data-explain-title={label}>
      <span className="ov-kpi-i" style={{ color: color || 'var(--accent)' }}><Icon name={icon} size={26} /></span>
      <span className="ov-kpi-t">
        <span className="ov-kpi-l">{label}</span>
        <span className="ov-kpi-v" style={color ? { color } : null}>{value}{delta && <small className={delta.startsWith('+') ? 'up' : 'down'}>{delta}</small>}</span>
        {sub && <span className="ov-kpi-s">{sub}</span>}
      </span>
      {series && <Spark values={series} color={color || 'var(--accent)'} />}
    </button>
  )
}

const LAYERS = [
  ['heat', 'Crowd heat map (from cameras)', 'users', 'Colours the ground by crowd density. Each camera counts people, divides by the ground it sees, and that density is spread over the map.'],
  ['zones', 'Zone density colours', 'zones', 'Fills each zone green / yellow / orange / red by its density right now.'],
  ['cams', 'Cameras (count → density)', 'camera', 'Shows every camera as a dot: size = people it counts, colour = the density that count gives.'],
  ['est', 'Estimated – areas no camera sees', 'layers', 'Fills the gaps between cameras with an estimate (fainter colours).'],
  ['traffic', 'Routes & traffic', 'traffic', 'Colours roads green / yellow / red by how freely traffic moves.'],
  ['flood', 'Flood risk (ghat steps)', 'water', 'Shows ghat steps under water (blue) and the danger strip next to the water (red).'],
  ['fac', 'Facilities', 'hospital', 'Medical posts, hospitals, help desks and police posts.'],
  ['teams', 'Teams on the ground', 'shield', 'Police, medical, traffic and volunteer teams – blue is free, orange is busy.'],
  ['alerts', 'Alert pins', 'alert', 'Every open alert on the map, coloured by how serious it is. Click one to open it.'],
]

const SCENARIOS = [
  ['/poc/m0', 'Baseline Snanam day', 'Runs a normal peak Snanam day along NH-16 (Vijayawada) → parking → shuttle → ghats and shows where it chokes first.'],
  ['/poc/m1', 'Ghat flood & evacuation', 'Releases water from Polavaram dam, follows it to the ghats and builds the evacuation plan.'],
  ['/poc/m2', 'Shuttle incident', 'A shuttle bus breaks down on the route – shows how far the queue grows and the fix to apply.'],
  ['/planning/simulation', 'Crowd surge – peak hour', 'Tests a sudden crowd surge at the ghats with the crowd simulator.'],
]

export default function Overview() {
  const { state, layers: L, hist } = useLive()
  const nav = useNavigate()
  const [ib, setIb] = useState([])
  const [ibOn, setIbOn] = useState(() => getMapPrefs().inbox || [])
  useEffect(() => {
    const load = () => loadInboxLayers().then(setIb)
    const pr = (e) => setIbOn(e.detail.inbox || [])
    load(); window.addEventListener('pdt-inbox', load); window.addEventListener('pdt-mapprefs', pr)
    return () => { window.removeEventListener('pdt-inbox', load); window.removeEventListener('pdt-mapprefs', pr) }
  }, [])
  const [show, setShow] = useState({ heat: true, zones: true, cams: true, est: false, traffic: true, flood: true, fac: true, teams: false, alerts: true })
  const [gisOpen, setGisOpen] = useState(true)
  const [scn, setScn] = useState(SCENARIOS[0][0])
  const [trend, setTrend] = useState('crowd')

  const zname = useMemo(() => Object.fromEntries((L?.zones?.features || []).map((f) => [f.properties.id, f.properties.name])), [L])
  const k = useMemo(() => {
    if (!state) return null
    const zs = Object.entries(state.zones)
    const people = zs.reduce((a, [, z]) => a + (z.c || 0), 0)
    const cov = zs.filter(([, z]) => z.cov > 0 && !z.st)
    const avg = cov.length ? cov.reduce((a, [, z]) => a + z.d, 0) / cov.length : 0
    const worst = cov.reduce((m, e) => (!m || e[1].d > m[1].d ? e : m), null)
    const byCls = Object.fromEntries(CLS_ORDER.map((c) => [c, zs.filter(([, z]) => z.cls === c).length]))
    const roads = Object.values(state.roads || {})
    const road = roads.length ? roads.reduce((a, r) => a + r, 0) / roads.length : 1
    const med = state.teams.filter((t) => t.type === 'Medical')
    const crit = state.open_alerts.filter((a) => a.severity === 'Critical' || a.severity === 'High').length
    const cams = Object.entries(state.cams || {}).filter(([, c]) => c.ok)
    const seen = cams.reduce((a, [, c]) => a + (c.n || 0), 0)          // people inside the camera views (= VA crowd count)
    return { people, avg, worst, byCls, road, med, crit, cams, seen }
  }, [state])

  const past = (min) => { const tsec = state?.tsec; if (!tsec) return null; return [...hist].reverse().find((h) => h.tsec <= tsec - min * 60) }
  const delta = (key) => { const p = past(10); const now = hist.at(-1); if (!p || !now || !p[key]) return null; const v = ((now[key] - p[key]) / p[key]) * 100; return Math.abs(v) < 0.5 ? null : `${v > 0 ? '+' : ''}${v.toFixed(0)}%` }
  const series = (key) => hist.slice(-120).map((h) => h[key])

  const mapLayers = useMemo(() => {
    if (!L || !state) return []
    const out = baseLayers(L, { network: true })
    if (show.traffic && L.network) {
      const net = fc(L.network.features.filter((f) => f.properties.vehicle).map((f) => ({ ...f, properties: { ...f.properties, r: state.roads?.[f.properties.id] ?? 1, closed: state.closures.includes(f.properties.id) } })))
      out.push({ id: 'ov-traffic', type: 'line', data: net, paint: { 'line-color': ['case', ['get', 'closed'], '#ff4757', ['<', ['get', 'r'], 0.5], '#ff4757', ['<', ['get', 'r'], 0.75], '#ffd23f', '#2ee07a'], 'line-width': ['interpolate', ['linear'], ['zoom'], 13, 2, 18, 7], 'line-opacity': 0.9 },
        tooltip: (p) => `<b>${p.name || 'Road'}</b><br>${p.closed ? 'Closed' : `Traffic moving at ${Math.round(p.r * 100)}% of free speed – ${trafficOf(p.r)[0].toLowerCase()}`}` })
    }
    const zl = zonesLive(L, state)
    if (show.zones) out.push({ id: 'ov-z', type: 'fill', data: zl, paint: zoneFill(0.2), tooltip: (p) => `<b>${p.name}</b><br>${p.d ?? '—'} people per m² · <b>${p.cls}</b><br>≈ ${nIN(p.c)} people · cameras see ${p.cov ?? 0}% of it` })
    out.push({ id: 'ov-zl', type: 'line', data: zl, paint: { 'line-color': ['match', ['get', 'cls'], 'Normal', CLS_COLOR.Normal, 'Moderate', CLS_COLOR.Moderate, 'High', CLS_COLOR.High, 'Critical', CLS_COLOR.Critical, '#7f8c8d'], 'line-width': 1.4 } })
    if (show.flood && L.step_tiers) {
      const sub = state.water?.submerged_tiers || [], dng = state.water?.danger_tiers || []
      out.push({ id: 'ov-tiers', type: 'fill', data: L.step_tiers, filter: ['in', ['get', 'id'], ['literal', [...sub, ...dng]]], paint: { 'fill-color': ['case', ['in', ['get', 'id'], ['literal', sub]], '#2f8cff', '#ff4757'], 'fill-opacity': 0.55 },
        tooltip: (p) => `Ghat step ${p.tier} · ${p.elevation_m} m<br>${sub.includes(p.id) ? '<b>Under water</b> – keep pilgrims off' : '<b>Danger strip</b> – next to the water line'}<br>River gauge ${state.water?.level_m} m` })
    }
    if (show.est) out.push({ id: 'ov-heatest', type: 'heatmap', data: heatEstData(state.heat_est), paint: heatPaintEst })
    if (show.heat) out.push({ id: 'ov-heat', type: 'heatmap', data: heatData(state.heat), paint: heatPaint })
    if (show.fac) out.push({ id: 'ov-fac', type: 'circle', data: L.facilities, filter: ['in', ['get', 'type'], ['literal', ['medical_post', 'help_desk', 'police_post', 'hospital']]],
      paint: { 'circle-radius': 6, 'circle-color': ['match', ['get', 'type'], 'medical_post', '#ff4757', 'hospital', '#ff2d55', 'help_desk', '#2f8cff', '#8b5cf6'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5 },
      tooltip: (p) => `<b>${p.name}</b><br>${p.type.replace('_', ' ')}` })
    if (show.cams && L.cameras) {
      const cams = fc(L.cameras.features.filter((f) => state.cams?.[f.properties.id]).map((f) => { const c = state.cams[f.properties.id]; return { ...f, properties: { id: f.properties.id, n: c.n, d: c.d, a: c.a, z: c.z, ok: c.ok, cls: c.ok ? c.c : 'Off' } } }))
      out.push({ id: 'ov-cams', type: 'circle', data: cams, paint: { 'circle-radius': ['interpolate', ['linear'], ['get', 'n'], 0, 3.5, 300, 7, 1500, 12], 'circle-color': ['match', ['get', 'cls'], 'Normal', CLS_COLOR.Normal, 'Moderate', CLS_COLOR.Moderate, 'High', CLS_COLOR.High, 'Critical', CLS_COLOR.Critical, '#7f8c8d'], 'circle-stroke-color': '#06132a', 'circle-stroke-width': 1.5 },
        onClick: () => nav('/va/density'),
        tooltip: (p) => p.ok ? `<b>${p.id}</b> → ${zname[p.z] || p.z}<br>Counts <b>${nIN(p.n)}</b> people in the <b>${nIN(p.a)} m²</b> it sees<br>${nIN(p.n)} ÷ ${nIN(p.a)} m² = <b>${p.d} people per m²</b> (${p.cls})<br><span style="opacity:.75">This density colours the heat map and the zone</span>` : `<b>${p.id}</b><br>Not reporting – the zone uses neighbouring cameras and the estimate` })
    }
    if (show.teams) out.push({ id: 'ov-teams', type: 'circle', data: fc(state.teams.map((t) => pt(t.lon, t.lat, t))), paint: { 'circle-radius': 5, 'circle-color': ['match', ['get', 'status'], 'available', '#2f8cff', '#ff8a2b'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5 },
      tooltip: (p) => `<b>${p.id}</b> · ${p.type}<br>${p.status === 'available' ? 'Free – can be sent' : 'Busy on a task'}` })
    if (show.alerts) out.push({ id: 'ov-alerts', type: 'circle', data: fc(state.open_alerts.filter((a) => a.location).map((a) => pt(a.location[0], a.location[1], a))),
      paint: { 'circle-radius': 9, 'circle-color': ['match', ['get', 'severity'], 'Critical', SEV_COLOR.Critical, 'High', SEV_COLOR.High, 'Medium', SEV_COLOR.Medium, SEV_COLOR.Low], 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 },
      onClick: () => nav('/alerts'), tooltip: (p) => `<b>${p.title}</b><br>${p.severity} · ${p.status}<br>Click to open Alerts & Tasks` })
    return out
  }, [L, state, show, zname])

  if (!state || !k) return <div className="page muted">Connecting to the live twin…</div>
  const [tLabel, tColor] = trafficOf(k.road)
  const medFree = k.med.filter((t) => t.status === 'available').length
  const riverDanger = (state.water?.submerged_tiers || []).length ? 'Steps under water' : (state.water?.danger_tiers || []).length ? 'Watch the water line' : 'Stable'
  const topCams = [...k.cams].sort((a, b) => b[1].d - a[1].d).slice(0, 5)
  const liveCam = topCams[0]?.[0]
  const scnRow = SCENARIOS.find((s) => s[0] === scn)
  const trendSeries = {
    crowd: [{ name: 'People in the ghat zones', color: 'var(--accent)', points: hist.slice(-240).map((h, i, a) => [-(a.length - 1 - i), h.people]) }],
    density: [{ name: 'Average density (p/m²)', color: '#ffd23f', points: hist.slice(-240).map((h, i, a) => [-(a.length - 1 - i), +h.dens.toFixed(2)]) },
      { name: 'Highest zone (p/m²)', color: '#ff4757', points: hist.slice(-240).map((h, i, a) => [-(a.length - 1 - i), +h.peak.toFixed(2)]) }],
    traffic: [{ name: 'Road speed (% of free flow)', color: '#2ee07a', points: hist.slice(-240).map((h, i, a) => [-(a.length - 1 - i), Math.round(h.road * 100)]) }],
    env: [{ name: 'River gauge (m)', color: '#38d1ff', points: hist.slice(-240).map((h, i, a) => [-(a.length - 1 - i), h.river]) }],
  }
  const checks = [
    [k.byCls.Critical + k.byCls.High === 0, k.byCls.Critical + k.byCls.High === 0 ? 'All zones within safe density' : `${k.byCls.Critical + k.byCls.High} zone(s) High or Critical`, '/live'],
    [k.road >= 0.5, `Traffic: ${tLabel.toLowerCase()} (${Math.round(k.road * 100)}% of free speed)`, '/traffic'],
    [(state.weather?.rain_mmh || 0) < 5, `Weather: ${state.weather?.rain_mmh > 0 ? 'rain' : 'clear'}, ${Math.round(state.weather?.temp_c ?? 0)}°C`, '/post/environment'],
    [!(state.water?.submerged_tiers || []).length, `River: ${riverDanger.toLowerCase()} (${state.water?.level_m} m)`, '/poc/m1'],
    [state.integration_health >= 95, `Data feeds ${state.integration_health}% healthy`, '/admin/feeds'],
  ]
  return (
    <div className="page ov">
      <div className="ov-kpis">
        <KpiCard icon="users" label="Live pilgrim count" value={nIN(k.people)} delta={delta('people')} series={series('people')} onClick={() => nav('/live')}
          sub={`${nIN(k.seen)} counted in camera views`}
          explain="People in the ghat zones now. Cameras count the people inside their views (the VA crowd count); each zone's measured density is then spread over the whole zone, including the ground no camera sees, so this total is larger than the camera count. Click to open the live map." />
        <KpiCard icon="zones" label="Crowd density (avg)" value={`${k.avg.toFixed(2)} p/m²`} series={series('dens')} color={k.avg >= 2 ? 'var(--high)' : undefined} onClick={() => nav('/va/density')}
          sub={k.worst ? `highest ${k.worst[1].d} · ${zname[k.worst[0]] || k.worst[0]}` : null}
          explain="Average people per square metre where cameras see. Click to see how each camera count becomes density." />
        <KpiCard icon="alert" label="Active alerts" value={state.open_alerts.length} sub={`${k.crit} high or critical`} color="var(--critical)" series={series('alerts')} onClick={() => nav('/alerts')}
          explain="Open alerts that still need someone to act. Click to open Alerts & Tasks." />
        <KpiCard icon="hospital" label="Medical units" value={`${medFree} / ${k.med.length}`} sub="free / on duty" onClick={() => nav('/live')}
          explain="Medical teams on duty, and how many are free to send right now." />
        <KpiCard icon="traffic" label="Traffic status" value={tLabel} color={tColor} series={series('road')} sub={`${Math.round(k.road * 100)}% of free speed`} onClick={() => nav('/traffic')}
          explain="How freely vehicles move on the roads around the ghats. Click to open Traffic & Parking." />
        <KpiCard icon="water" label="River level (Godavari)" value={`${state.water?.level_m ?? state.river_level} m`} sub={riverDanger} color="var(--accent-2)" series={series('river')} onClick={() => nav('/poc/m1')}
          explain="River gauge at Pushkar Ghat. Click to open the flood and evacuation scenario." />
      </div>

      <div className="ov-mapcard">
        <TwinMap center={AOI['AOI-1'].center} zoom={16.1} layers={mapLayers} style={{ position: 'absolute', inset: 0, borderRadius: 14 }}>
          <div className={'ov-gis' + (gisOpen ? '' : ' folded')}>
            <button className="ov-gis-h" onClick={() => setGisOpen(!gisOpen)} aria-expanded={gisOpen} data-explain={gisOpen ? 'Hides the layer list to show more map.' : 'Shows the list of map layers you can switch on and off.'} data-explain-quiet="">
              <Icon name="layers" size={16} /><b>GIS Layers</b><span className="muted">{Object.values(show).filter(Boolean).length} on</span><Icon name="chevron" size={13} />
            </button>
            {gisOpen && LAYERS.map(([key, label, ic, why]) => (
              <label key={key} className="ov-gis-row" data-explain={why} data-explain-title={label}>
                <input type="checkbox" checked={!!show[key]} onChange={() => setShow({ ...show, [key]: !show[key] })} />
                <Icon name={ic} size={15} /><span>{label}</span>
              </label>
            ))}
            {gisOpen && ib.length > 0 && <>
              <div className="ov-gis-sub">From the data folders</div>
              <FolderLayers metas={ib} on={ibOn} rowClass="ov-gis-row" compact />
              <button className="sm" style={{ margin: '4px 0 0' }} onClick={() => nav('/data/library')} data-explain="Opens Data Folders: every file on the server and whether it was read.">All data folders</button>
            </>}
          </div>
          <div className="ov-scn">
            <Icon name="scenario" size={16} />
            <select value={scn} onChange={(e) => setScn(e.target.value)} aria-label="Select scenario" data-explain={scnRow[2]}>
              {SCENARIOS.map(([to, l]) => <option key={to} value={to}>{l}</option>)}
            </select>
            <button className="primary" onClick={() => nav(scn)} data-explain={`Opens “${scnRow[1]}” and starts it. ${scnRow[2]}`} data-explain-title="Run simulation"><Icon name="play" size={14} />Run simulation</button>
          </div>
          <MapLegend id="ov" title="Legend" pos="br">
            <div className="legend ov-leg">
              <b>Crowd density</b>
              {[['Normal', 'Low'], ['Moderate', 'Moderate'], ['High', 'High'], ['Critical', 'Critical']].map(([c, l]) => <div className="item" key={c}><span className="sw" style={{ background: CLS_COLOR[c] }} />{l}</div>)}
              <b>Route status</b>
              {[['#2ee07a', 'Open'], ['#ffd23f', 'Congested'], ['#ff4757', 'Closed / jammed']].map(([c, l]) => <div className="item" key={l}><span className="sw" style={{ background: c, height: 4 }} />{l}</div>)}
              <b>Flood risk</b>
              {[['#2f8cff', 'Steps under water'], ['#ff4757', 'Danger strip']].map(([c, l]) => <div className="item" key={l}><span className="sw" style={{ background: c }} />{l}</div>)}
              <b>Key facilities</b>
              {[['#ff4757', 'Medical'], ['#2f8cff', 'Help desk'], ['#8b5cf6', 'Police post']].map(([c, l]) => <div className="item" key={l}><span className="sw" style={{ background: c, borderRadius: '50%', width: 10 }} />{l}</div>)}
              <div className="muted" style={{ marginTop: 4 }}>Camera dot size = people counted</div>
            </div>
          </MapLegend>
        </TwinMap>
      </div>

      <div className="ov-bottom">
        <Card className="ov-trend">
          <Tabs value={trend} onChange={setTrend} tabs={[{ id: 'crowd', label: 'Crowd trends' }, { id: 'density', label: 'Density' }, { id: 'traffic', label: 'Traffic' }, { id: 'env', label: 'River' }]} />
          {hist.length < 3 ? <div className="hint" style={{ padding: 20 }}>Collecting the trend – it fills in as the twin runs.</div>
            : <LineChart height={150} series={trendSeries[trend]} xFormat={(x) => (x === 0 ? 'now' : `${x} ticks`)} />}
        </Card>
        <Card title="Key insights" className="ov-ins">
          <div className="ov-tiles">
            <div><Icon name="users" size={22} /><b>{(k.people / 1e5).toFixed(2)} L</b><span>Pilgrims on site</span></div>
            <div><span className="ov-ring" style={{ '--p': Math.min(100, (k.avg / 4) * 100) }} /><b>{k.avg.toFixed(2)}</b><span>Avg density p/m²</span></div>
            <div><Icon name="gate" size={22} /><b>{nIN(state.queue_total)}</b><span>Waiting at gates</span></div>
            <div><span style={{ color: 'var(--ok)' }}><Icon name="checkcircle" size={22} /></span><b>{state.integration_health}%</b><span>Feed uptime</span></div>
          </div>
        </Card>
        <Card title="Operational summary" className="ov-sum">
          {checks.map(([ok, text, to]) => (
            <button key={text} className="ov-check" onClick={() => nav(to)} data-explain={`Opens the screen behind this line so you can look closer${ok ? '' : ' and act'}.`}>
              <span className={'ov-ck ' + (ok ? 'ok' : 'bad')}>{ok ? '✓' : '!'}</span>{text}
            </button>
          ))}
        </Card>
        <Card title="Camera → density" className="ov-cam" right={<button className="sm" onClick={() => nav('/va/density')} data-explain="Opens the full list of cameras and how their counts become density.">All cameras</button>}>
          {liveCam && <img className="ov-camimg" alt={`Live view ${liveCam}`} src={`/api/cameras/${liveCam}/snapshot.svg?t=${state.tsec}`} />}
          {topCams.map(([id, c]) => (
            <div key={id} className="ov-camrow" data-explain={`${id} counts ${nIN(c.n)} people in ${nIN(c.a)} m² it sees, so density there is ${c.d} people per m². That number colours ${zname[c.z] || c.z} on the map.`}>
              <span className="dot" style={{ background: CLS_COLOR[c.c] || '#7f8c8d' }} /><b className="mono">{id}</b>
              <span className="muted">{nIN(c.n)} ÷ {nIN(c.a)} m²</span><b>{c.d}</b>
            </div>
          ))}
        </Card>
      </div>
    </div>
  )
}
