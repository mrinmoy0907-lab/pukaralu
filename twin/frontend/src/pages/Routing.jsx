import React, { useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api } from '../api'
import { useLive } from '../store'
import { Card, PageHead, Table, Badge } from '../components/ui'
import { AOI, baseLayers, fc, pt } from '../mapstyle'

const KINDS = ['Medical', 'QRT', 'Police', 'Volunteer', 'Traffic', 'ambulance', 'medical_post', 'help_desk', 'police_post', 'hospital']

export default function Routing() {
  const { layers: L, toast } = useLive()
  const [mode, setMode] = useState('route')
  const [a, setA] = useState(null)
  const [b, setB] = useState(null)
  const [travel, setTravel] = useState('walk')
  const [avoid, setAvoid] = useState([])
  const [kind, setKind] = useState('Medical')
  const [res, setRes] = useState(null)
  const [near, setNear] = useState(null)
  const [iso, setIso] = useState(null)
  const click = async (ll) => {
    const p = [ll.lng, ll.lat]
    try {
      if (mode === 'route') {
        if (!a || b) { setA(p); setB(null); setRes(null) } else {
          setB(p)
          const t0 = performance.now()
          const r = await api.post('/api/route', { from: a, to: p, mode: travel, avoid_zones: avoid })
          setRes({ ...r, ms: Math.round(performance.now() - t0) })
        }
      } else if (mode === 'nearest') { setA(p); setNear(await api.post('/api/route/nearest', { at: p, kind, only_available: false })) }
      else { setA(p); setIso(await api.post('/api/route/isochrone', { at: p, minutes: [3, 5, 10] })) }
    } catch (e) { toast(e.message, 'danger') }
  }
  const layers = useMemo(() => {
    if (!L) return []
    const out = [...baseLayers(L)]
    if (avoid.length) out.push({ id: 'av', type: 'fill', data: L.zones, filter: ['in', ['get', 'id'], ['literal', avoid]], paint: { 'fill-color': '#e74c3c', 'fill-opacity': 0.25 } })
    if (mode === 'iso' && iso) iso.slice().reverse().forEach((r, i) => out.push({ id: 'iso' + r.minutes, type: 'fill', data: { type: 'Feature', geometry: r.geometry, properties: {} }, paint: { 'fill-color': ['#2ecc71', '#f1c40f', '#e67e22'][2 - i], 'fill-opacity': 0.25 } }))
    if (mode === 'route' && res) out.push({ id: 'r', type: 'line', data: { type: 'Feature', geometry: res.geometry, properties: {} }, paint: { 'line-color': '#00e5ff', 'line-width': 4 } })
    if (mode === 'nearest' && near) out.push({ id: 'nr', type: 'circle', data: fc(near.map((n, i) => pt(n.lon, n.lat, { ...n, rank: i + 1 }))), paint: { 'circle-radius': 8, 'circle-color': '#f39c12' }, tooltip: (p) => `#${p.rank} <b>${p.id}</b> ${p.eta_min} min` })
    out.push({ id: 'ab', type: 'circle', data: fc([a && pt(...a, { k: 'A' }), b && pt(...b, { k: 'B' })].filter(Boolean)), paint: { 'circle-radius': 7, 'circle-color': ['match', ['get', 'k'], 'A', '#2ecc71', '#e74c3c'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 } })
    return out
  }, [L, a, b, res, near, iso, mode, avoid])
  return (
    <div className="page">
      <PageHead title="Routing & nearest resource" desc="P-08 · Dijkstra on the walking / vehicle network. Walking speed falls with live density (Weidmann-style: 1.3 m/s free → 0.3 m/s at 4 p/m²); closures blocked; diverted zones avoided; corridors reserved for responders." />
      <div className="row">
        {[['route', 'Route A → B'], ['nearest', 'Nearest resource'], ['iso', 'Walk-time areas']].map(([k, l]) => <button key={k} className={mode === k ? 'primary' : ''} onClick={() => { setMode(k); setA(null); setB(null) }}>{l}</button>)}
        {mode === 'route' && <select value={travel} onChange={(e) => setTravel(e.target.value)}><option value="walk">Walk</option><option value="vehicle">Vehicle</option></select>}
        {mode === 'nearest' && <select value={kind} onChange={(e) => setKind(e.target.value)}>{KINDS.map((k) => <option key={k}>{k}</option>)}</select>}
        {mode === 'route' && <span className="muted">Avoid zones:</span>}
        {mode === 'route' && ['Z-PG', 'Z-PE', 'Z-MK', 'Z-VG'].map((z) => <span key={z} className={'chip ' + (avoid.includes(z) ? 'on' : '')} onClick={() => setAvoid(avoid.includes(z) ? avoid.filter((x) => x !== z) : [...avoid, z])}>{z}</span>)}
      </div>
      <div className="split">
        <TwinMap center={AOI['AOI-1'].center} zoom={16} layers={layers} onClick={click} style={{ minHeight: 520 }}>
          <div className="map-overlay tl">{mode === 'route' ? (!a || b ? 'Click start point' : 'Click destination') : 'Click a location'}</div>
        </TwinMap>
        <Card title="Result">
          {mode === 'route' && res && <div className="col"><div style={{ fontSize: 22 }}><b>{res.eta_min} min</b> · {Math.round(res.distance_m)} m</div><div className="muted">{res.mode} · {res.nodes.length} network nodes · computed in {res.ms} ms (target ≤ 2 s)</div></div>}
          {mode === 'nearest' && near && <Table rows={near} cols={[{ h: '#', r: (_, i) => near.indexOf(_) + 1 }, { h: 'Resource', r: (n) => <><b>{n.id}</b> {n.name}</> }, { h: 'ETA', r: (n) => `${n.eta_min} min` }, { h: 'Status', r: (n) => n.status ? <Badge v={n.status === 'available' ? 'OK' : 'Medium'}>{n.status}</Badge> : '—' }]} />}
          {mode === 'iso' && iso && iso.map((r) => <div key={r.minutes}>{r.minutes} min walk: <b>{Math.round(r.area_m2).toLocaleString('en-IN')} m²</b></div>)}
          {!res && !near && !iso && <div className="muted">Click on the map.</div>}
        </Card>
      </div>
    </div>
  )
}
