import React, { useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api } from '../api'
import { useAsync, useLive } from '../store'
import { Bar, Card, Field, Kpi, PageHead, Table, Tabs } from '../components/ui'

const DORI_COLOR = { Identify: '#2ecc71', Recognise: '#4dabf7', Observe: '#f1c40f', Detect: '#e67e22' }
import { AOI, baseLayers, fc, pt } from '../mapstyle'

export default function Coverage() {
  const { layers: L, toast, reloadLayers } = useLive()
  const [aoi, setAoi] = useState('AOI-1')
  const cov = useAsync(() => api.get(`/api/coverage?aoi=${aoi}`), [aoi])
  const [place, setPlace] = useState(false)
  const [cam, setCam] = useState({ height: 8, azimuth: 0, tilt: 20, fov: 70, vfov: 40, resolution: 1920, range: 55 })
  const [view, setView] = useState('dori')
  const [sug, setSug] = useState(null)
  const [drone, setDrone] = useState(null)
  const d = cov.data
  const layers = useMemo(() => {
    if (!L || !d) return []
    const out = [...baseLayers(L, { threeD: true }),
      view === 'cones' ? { id: 'cones', type: 'fill', data: d.cones, paint: { 'fill-color': ['case', ['get', 'planned'], '#f39c12', '#4dabf7'], 'fill-opacity': 0.16, 'fill-outline-color': '#4dabf7' } }
        : { id: 'dori', type: 'fill', data: d.dori, paint: { 'fill-color': ['match', ['get', 'class'], 'Identify', DORI_COLOR.Identify, 'Recognise', DORI_COLOR.Recognise, 'Observe', DORI_COLOR.Observe, DORI_COLOR.Detect], 'fill-opacity': 0.45 },
          tooltip: (p) => `DORI: <b>${p.class}</b> (≥ ${d.dori_thresholds_ppm[p.class]} px/m)` },
      { id: 'blind', type: 'fill', data: d.blind_spots, paint: { 'fill-color': '#e74c3c', 'fill-opacity': 0.55 }, tooltip: (p) => `Blind spot ${p.area_m2} m² (${p.zone_id})` },
      { id: 'cams', type: 'circle', data: L.cameras, paint: { 'circle-radius': 3.5, 'circle-color': ['case', ['get', 'planned'], '#f39c12', '#e6edf7'] }, tooltip: (p) => `<b>${p.id}</b><br>h ${p.height_m} m · az ${p.azimuth}° · fov ${p.fov_deg}° · ${p.range_m} m` }]
    if (sug) out.push({ id: 'sug', type: 'circle', data: fc(sug.map((s, i) => pt(s.lon, s.lat, { ...s, n: i + 1 }))), paint: { 'circle-radius': 8, 'circle-color': 'transparent', 'circle-stroke-color': '#2ecc71', 'circle-stroke-width': 3 },
      onClick: (f) => setCam({ ...cam, azimuth: f.properties.azimuth }), tooltip: (p) => `Suggested camera #${p.n}<br>covers blind spot ${p.blind_area_m2} m²` })
    if (drone?.nofly) out.push({ id: 'nofly', type: 'fill', data: { type: 'Feature', geometry: drone.nofly, properties: {} }, paint: { 'fill-color': '#9b59b6', 'fill-opacity': 0.25 } })
    if (drone?.route) out.push({ id: 'drone', type: 'line', data: { type: 'Feature', geometry: drone.route, properties: {} }, paint: { 'line-color': '#f1c40f', 'line-width': 2.5, 'line-dasharray': [3, 2] } })
    return out
  }, [L, d, sug, drone, view])
  const add = async (ll) => {
    if (!place) return
    try {
      const r = await api.post('/api/coverage/camera', { lon: ll.lng, lat: ll.lat, ...cam })
      cov.setData(r.analysis); toast(`${r.camera.id} placed – coverage now ${r.analysis.overall_pct}%`, 'ok'); reloadLayers()
    } catch (e) { toast(e.message, 'danger') }
  }
  return (
    <div className="page">
      <PageHead title="CCTV & drone coverage planning" desc="UC-03 · 3D viewshed from camera height / tilt / FoV / resolution, blocked by buildings, temporary structures and obstructions with heights; pixel density gives DORI classes (Detect 25 · Observe 62 · Recognise 125 · Identify 250 px/m). Counting needs Observe or better, person search Recognise or better. Blind = walkable − coverage. Planning only: density uses the P-09 calibrated monitored area." />
      <div className="row">
        {['AOI-1', 'AOI-2'].map((a) => <button key={a} className={aoi === a ? 'primary' : ''} onClick={() => { setAoi(a); setSug(null); setDrone(null) }}>{a}</button>)}
        <button className={place ? 'primary' : ''} onClick={() => setPlace(!place)}>{place ? 'Click map to place…' : 'Place planned camera'}</button>
        {Object.keys(cam).map((k) => <Field key={k} label={k}><input type="number" style={{ width: 80 }} value={cam[k]} onChange={(e) => setCam({ ...cam, [k]: Number(e.target.value) })} /></Field>)}
        <button onClick={async () => setSug(await api.get(`/api/coverage/suggest?aoi=${aoi}`))}>Suggest camera spots</button>
        <button onClick={async () => setDrone(await api.get(`/api/coverage/drone?aoi=${aoi}`))}>Drone patrol route</button>
      </div>
      {d && <div className="kpis"><Kpi label="Detect coverage" value={`${d.overall_pct}%`} />
        <Kpi label="Observe+ (counting)" value={`${d.overall_dori_pct.Observe}%`} /><Kpi label="Recognise+ (search)" value={`${d.overall_dori_pct.Recognise}%`} /><Kpi label="Blind-spot polygons" value={d.blind_spots.features.length} />
        <Kpi label="Cameras" value={d.cones.features.length} sub={`${d.cones.features.filter((f) => f.properties.planned).length} planned`} />
        {drone && <Kpi label="Drone route" value={`${drone.length_m || 0} m`} sub={`${drone.waypoints} waypoints · ~${drone.flight_min} min`} />}</div>}
      <div className="split">
        <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom} flyTo={AOI[aoi]} layers={layers} onClick={add} style={{ minHeight: 520 }}>
          <div className="map-overlay tl"><Tabs value={view} onChange={setView} tabs={[{ id: 'dori', label: 'DORI' }, { id: 'cones', label: 'View cones' }]} /></div>
          <div className="map-overlay bl legend">{view === 'dori' ? Object.entries(DORI_COLOR).map(([k, c]) => <div className="item" key={k}><span className="sw" style={{ background: c }} />{k} ≥ {d?.dori_thresholds_ppm?.[k]} px/m</div>)
            : <><div className="item"><span className="sw" style={{ background: '#4dabf7' }} />Existing coverage</div><div className="item"><span className="sw" style={{ background: '#f39c12' }} />Planned</div></>}<div className="item"><span className="sw" style={{ background: '#e74c3c' }} />Blind spot (walkable)</div><div className="item"><span className="sw" style={{ background: '#9b59b6' }} />No-fly</div></div>
        </TwinMap>
        <div className="col"><Card title="Coverage per zone" flush><Table maxHeight={430} rows={d?.zones || []} rowKey={(r) => r.zone_id} cols={[{ h: 'Zone', k: 'name' },
          { h: 'Coverage', r: (r) => <div style={{ width: 120 }}><Bar pct={r.coverage_pct} color={r.coverage_pct < 50 ? 'var(--critical)' : r.coverage_pct < 75 ? 'var(--moderate)' : 'var(--ok)'} /><small>{r.coverage_pct}%</small></div> },
          { h: 'Counting', r: (r) => <span style={{ color: r.counting_pct < 50 ? 'var(--high)' : undefined }}>{r.counting_pct}%</span> }, { h: 'Search', r: (r) => `${r.search_pct}%` },
          { h: 'Blind m²', r: (r) => r.blind_m2.toLocaleString('en-IN') }]} /></Card>
          {d?.rules && <Card title="Rules"><ul style={{ margin: 0, paddingLeft: 18, fontSize: 12.5 }}>{d.rules.map((r) => <li key={r}>{r}</li>)}</ul></Card>}</div>
      </div>
    </div>
  )
}
