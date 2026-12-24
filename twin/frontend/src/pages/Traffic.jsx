import React, { useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Bar, Card, PageHead, Table } from '../components/ui'
import { AOI, baseLayers } from '../mapstyle'

export default function Traffic() {
  const { layers: L, toast } = useLive()
  const [origin, setOrigin] = useState('VMS-02')
  const [dest, setDest] = useState('Z-PE')
  const st = useAsync(() => api.get('/api/traffic'), [], 5000)
  const sug = useAsync(() => api.get(`/api/traffic/suggest?origin=${origin}&dest=${dest}`), [origin, dest], 8000)
  const s = sug.data
  const layers = useMemo(() => {
    if (!L || !st.data) return []
    const segs = { type: 'FeatureCollection', features: st.data.segments.map((x) => ({ type: 'Feature', geometry: x.geometry, properties: x })) }
    const lots = { type: 'FeatureCollection', features: st.data.lots.map((x) => ({ type: 'Feature', geometry: x.geometry, properties: x })) }
    const out = [...baseLayers(L, { network: false }),
      { id: 'roads', type: 'line', data: segs, paint: { 'line-color': ['interpolate', ['linear'], ['get', 'ratio'], 0.1, '#e74c3c', 0.3, '#e67e22', 0.6, '#f1c40f', 0.9, '#2ecc71'], 'line-width': 5 },
        tooltip: (p) => `<b>${p.name}</b><br>${p.speed_kmh} km/h (${Math.round(p.ratio * 100)}% of free-flow)${p.closed ? '<br>CLOSED' : ''}` },
      { id: 'lots', type: 'fill', data: lots, paint: { 'fill-color': ['interpolate', ['linear'], ['get', 'pct'], 0, '#2ecc71', 70, '#f1c40f', 90, '#e74c3c'], 'fill-opacity': 0.7 },
        tooltip: (p) => `<b>${p.name}</b><br>${p.occupied}/${p.capacity} (${p.pct}%) · ${p.free} free` },
      { id: 'vms', type: 'circle', data: L.vms, paint: { 'circle-radius': 6, 'circle-color': '#f39c12', 'circle-stroke-color': '#111', 'circle-stroke-width': 2 }, onClick: (f) => setOrigin(f.properties.id), tooltip: (p) => `<b>${p.name}</b> – click to use as origin` }]
    if (s?.base_route) out.push({ id: 'base', type: 'line', data: { type: 'Feature', geometry: s.base_route.geometry, properties: {} }, paint: { 'line-color': '#8a9bb5', 'line-width': 3, 'line-dasharray': [2, 2] } })
    if (s?.diversion_route) out.push({ id: 'div', type: 'line', data: { type: 'Feature', geometry: s.diversion_route.geometry, properties: {} }, paint: { 'line-color': '#00e5ff', 'line-width': 4 } })
    if (s?.best_lot?.route) out.push({ id: 'lotroute', type: 'line', data: { type: 'Feature', geometry: s.best_lot.route, properties: {} }, paint: { 'line-color': '#9b59b6', 'line-width': 3, 'line-dasharray': [1, 1] } })
    return out
  }, [L, st.data, s])
  return (
    <div className="page">
      <PageHead title="Traffic, parking & mobility" tag="SIM ITMS / parking"
        desc="UC-13 · Roads coloured by speed vs free-flow; lots by % full. The system suggests a diversion avoiding congested segments and the lot with most free space within reach; Send diversion pushes VMS / app messages and a Traffic Police task." />
      <div className="row">
        <label className="row">Origin VMS <select value={origin} onChange={(e) => setOrigin(e.target.value)}>{L?.vms.features.filter((f) => f.properties.aoi === 'AOI-1').map((f) => <option key={f.properties.id} value={f.properties.id}>{f.properties.name}</option>)}</select></label>
        <label className="row">Destination <select value={dest} onChange={(e) => setDest(e.target.value)}>{['Z-PE', 'Z-MT', 'Z-KO', 'Z-MR', 'Z-NB'].map((z) => <option key={z}>{z}</option>)}</select></label>
        <button className="primary" onClick={async () => { try { const r = await api.post('/api/traffic/send', { origin, dest }); toast(`Diversion sent: ${r.messages.length} messages, task ${r.task}`, 'ok') } catch (e) { toast(e.message, 'danger') } }}>Send diversion</button>
        {st.data?.stale && <Badge v="Stale">ITMS feed stale</Badge>}
      </div>
      <div className="split">
        <TwinMap center={AOI['AOI-1'].center} zoom={15.1} layers={layers} style={{ minHeight: 520 }}>
          <div className="map-overlay bl legend"><div className="item"><span className="sw" style={{ background: '#00e5ff' }} />Suggested diversion</div><div className="item"><span className="sw" style={{ background: '#8a9bb5' }} />Usual route</div><div className="item"><span className="sw" style={{ background: '#9b59b6' }} />To best lot</div></div>
        </TwinMap>
        <div className="col">
          {s && <Card title="Suggestion">
            <div style={{ fontSize: 13 }}>{s.congested_segments.length} congested segment(s) (&lt; 30% free-flow).</div>
            {s.diversion_route && <div>Diversion: <b>{s.diversion_route.eta_min} min</b> / {Math.round(s.diversion_route.distance_m)} m {s.base_route && <span className="muted">(usual {s.base_route.eta_min} min)</span>}</div>}
            {s.best_lot && <div>Best lot: <b>{s.best_lot.name}</b> – {s.best_lot.free} free ({s.best_lot.pct}%), {s.best_lot.drive_min} min</div>}
            {s.full_lots.length > 0 && <div>Redirect arrivals from: {s.full_lots.map((l) => l.name).join(', ')}</div>}
          </Card>}
          <Card title="Parking" flush><Table rows={st.data?.lots || []} cols={[{ h: 'Lot', k: 'name' }, { h: 'Occupied', r: (l) => `${l.occupied}/${l.capacity}` }, { h: '%', r: (l) => <div style={{ width: 90 }}><Bar pct={l.pct} color={l.pct > 90 ? 'var(--critical)' : l.pct > 70 ? 'var(--moderate)' : 'var(--ok)'} /><small>{l.pct}%</small></div> }]} /></Card>
          <Card title="Most congested" flush><Table maxHeight={220} rows={(st.data?.segments || []).slice().sort((a, b) => a.ratio - b.ratio).slice(0, 8)} cols={[{ h: 'Segment', r: (x) => <>{x.name} <span className="muted">{x.id}</span></> }, { h: 'km/h', k: 'speed_kmh' }, { h: '%ff', r: (x) => Math.round(x.ratio * 100) }]} /></Card>
        </div>
      </div>
    </div>
  )
}
