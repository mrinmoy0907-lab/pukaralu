import Icon from '../components/Icon'
import React, { useEffect, useMemo, useRef, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Field, LineChart, PageHead, Table, useBusy } from '../components/ui'
import { AOI, baseLayers, CLS_COLOR } from '../mapstyle'

const densColor = ['interpolate', ['linear'], ['get', 'd'], 0, '#13233a', 0.5, '#1f6f8b', 1.5, '#2ecc71', 2.5, '#f1c40f', 3.5, '#e67e22', 4.5, '#e74c3c']

function SimMap({ L, frame, label }) {
  const layers = useMemo(() => {
    if (!L) return []
    const data = { ...L.zones, features: L.zones.features.filter((f) => f.properties.aoi === 'AOI-1').map((f) => ({ ...f, properties: { ...f.properties, d: frame?.[f.properties.id] ?? 0 } })) }
    return [...baseLayers(L, { network: false, zones: false }), { id: 'sim', type: 'fill-extrusion', data, paint: { 'fill-extrusion-color': densColor, 'fill-extrusion-height': ['*', ['get', 'd'], 12], 'fill-extrusion-opacity': 0.85 },
      tooltip: (p) => `<b>${p.name}</b><br>${Number(p.d).toFixed(2)} p/m²` }]
  }, [L, frame])
  return <TwinMap center={[81.7675, 17.0060]} zoom={15.6} pitch={45} layers={layers} style={{ height: 380 }}><div className="map-overlay tl"><b>{label}</b></div></TwinMap>
}

export default function Simulation() {
  const { layers: L, toast } = useLive()
  const role = auth.user.role
  const scen = useAsync(() => api.get('/api/crowdsim/scenarios'), [])
  const [edit, setEdit] = useState(null)
  const [A, setA] = useState(null)
  const [B, setB] = useState(null)
  const [cmp, setCmp] = useState(null)
  const [t, setT] = useState(60)
  const [play, setPlay] = useState(false)
  const [busy, run] = useBusy()
  const timer = useRef(null)
  useEffect(() => {
    if (!play) return
    timer.current = setInterval(() => setT((x) => (x + 2) % Math.max(A?.minutes || 1, B?.minutes || 1)), 120)
    return () => clearInterval(timer.current)
  }, [play, A, B])
  const runScn = (id, slot) => run(async () => {
    try {
      const r = await api.post('/api/crowdsim/run', { scenario_id: id })
      slot === 'A' ? setA(r) : setB(r)
      toast(`Run ${r.id} (${slot}) finished: peak ${r.metrics.peak_density} p/m²`, 'ok')
      const other = slot === 'A' ? B : A
      if (other) setCmp(await api.post('/api/crowdsim/compare', slot === 'A' ? { a: r.id, b: other.id } : { a: other.id, b: r.id }))
    } catch (e) { toast(e.message, 'danger') }
  })
  const save = () => run(async () => { try { await api.post('/api/crowdsim/scenarios', edit); toast('Scenario saved', 'ok'); setEdit(null); scen.reload() } catch (e) { toast(e.message, 'danger') } })
  const peakZone = A?.metrics.peak_zone || 'Z-PG'
  const series = [A && { name: `A ${peakZone}`, color: '#e67e22', points: A.frames.map((f, i) => [i, f[peakZone] || 0]) }, B && { name: `B ${peakZone}`, color: '#2ecc71', points: B.frames.map((f, i) => [i, f[peakZone] || 0]) }].filter(Boolean)
  const p = edit?.params || {}
  const setP = (k, v) => setEdit({ ...edit, params: { ...edit.params, [k]: v } })
  return (
    <div className="page">
      <PageHead title="Crowd simulation & drills" tag="sample arrivals"
        desc="UC-05 · Built-in macroscopic pedestrian network-flow engine (gate widths × 1.3 p/m/s, Weidmann speed–density, dwell at ghats, holding areas). Run A (base) and B (plan), watch synchronised maps, compare peak density / minutes above critical / clearance time / max queue, then play on Live Monitor in Drill mode. Export the JuPedSim / Vadere input package or import their results." />
      <div className="split-l">
        <Card title="Scenarios" right={role === 'R7' || role === 'R8' ? <button className="sm" onClick={() => setEdit({ name: 'New scenario', event: 'Pushkaralu 2027', aoi: 'AOI-1', params: { arrival_profile: 'shahi_snan', arrival_multiplier: 1.0, duration_min: 240, alt_route_share: 0, gate_regulation: {}, holding: [], total_pilgrims: 160000 } })}>+ New</button> : null}>
          {(scen.data || []).map((s) => (
            <div key={s.id} className="card" style={{ marginBottom: 8, padding: 10 }}>
              <div className="row"><b>{s.name}</b><span className="muted right">{s.id}</span></div>
              <div className="muted" style={{ fontSize: 11.5 }}>{s.event} · ×{s.params.arrival_multiplier} arrivals · alt route {Math.round((s.params.alt_route_share || 0) * 100)}% · gates {JSON.stringify(s.params.gate_regulation || {})} · holding {(s.params.holding || []).join(', ') || '—'}</div>
              <div className="row" style={{ marginTop: 6 }}>
                <button className="sm primary" disabled={busy} onClick={() => runScn(s.id, 'A')}>Run as A</button>
                <button className="sm primary" disabled={busy} onClick={() => runScn(s.id, 'B')}>Run as B</button>
                {['R7', 'R8'].includes(role) && <button className="sm" onClick={() => setEdit(JSON.parse(JSON.stringify(s)))}>Edit</button>}
                <button className="sm ghost" onClick={() => api.download(`/api/crowdsim/scenarios/${s.id}/package`, `${s.id}_sim_package.zip`)}><Icon name="download" size={14} />Package</button>
              </div>
            </div>
          ))}
          {['R7', 'R8'].includes(role) && <label className="field">Import external results (CSV minute,zone_id,density)<input type="file" accept=".csv" onChange={async (e) => {
            const f = e.target.files[0]; if (!f) return
            const fd = new FormData(); fd.append('file', f)
            try { const r = await fetch('/api/crowdsim/import', { method: 'POST', body: fd, headers: { Authorization: 'Bearer ' + auth.token } }).then((x) => x.json()); toast(`Imported ${r.id}: ${r.minutes} minutes`, 'ok'); setB(await api.get(`/api/crowdsim/runs/${r.id}`)) } catch (er) { toast(er.message, 'danger') }
          }} /></label>}
        </Card>
        <div className="col">
          {edit && <Card title={`Scenario editor – ${edit.id || 'new'}`}><div className="form">
            <Field label="Name"><input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Field>
            <Field label="Event"><input value={edit.event} onChange={(e) => setEdit({ ...edit, event: e.target.value })} /></Field>
            <Field label="Arrival profile"><select value={p.arrival_profile} onChange={(e) => setP('arrival_profile', e.target.value)}><option value="shahi_snan">Maha Pushkara Snanam</option><option value="parvani">Parvani</option><option value="normal">Normal</option></select></Field>
            <Field label="Total pilgrims"><input type="number" value={p.total_pilgrims || 160000} onChange={(e) => setP('total_pilgrims', Number(e.target.value))} /></Field>
            <Field label="Arrival multiplier"><input type="number" step="0.05" value={p.arrival_multiplier} onChange={(e) => setP('arrival_multiplier', Number(e.target.value))} /></Field>
            <Field label="Duration (min)"><input type="number" value={p.duration_min} onChange={(e) => setP('duration_min', Number(e.target.value))} /></Field>
            <Field label={`Alternate route share to Kotilingala: ${Math.round((p.alt_route_share || 0) * 100)}%`}><input type="range" min="0" max="0.7" step="0.05" value={p.alt_route_share || 0} onChange={(e) => setP('alt_route_share', Number(e.target.value))} /></Field>
            <Field label={`Gate G-02 regulation factor: ${p.gate_regulation?.['G-02'] ?? 1}`}><input type="range" min="0.3" max="1" step="0.05" value={p.gate_regulation?.['G-02'] ?? 1} onChange={(e) => setP('gate_regulation', { ...(p.gate_regulation || {}), 'G-02': Number(e.target.value) })} /></Field>
            <Field label="Holding areas" full><div className="row">{['H-1', 'H-2'].map((h) => <label key={h} className="row"><input type="checkbox" checked={(p.holding || []).includes(h)} onChange={() => setP('holding', (p.holding || []).includes(h) ? p.holding.filter((x) => x !== h) : [...(p.holding || []), h])} />{h}</label>)}</div></Field>
          </div><div className="row" style={{ marginTop: 8 }}><button className="primary" onClick={save}>Save scenario</button>
            {edit.id && <button onClick={async () => { const ev = prompt('Copy to which event?', 'Pushkaralu 2039'); if (ev) { await api.post(`/api/crowdsim/scenarios/${edit.id}/copy`, { event: ev }); toast('Scenario copied to ' + ev, 'ok'); scen.reload() } }}>Copy to new event</button>}
            <button className="ghost" onClick={() => setEdit(null)}>Close</button></div></Card>}
          <div className="grid g2">
            <SimMap L={L} frame={A?.frames[Math.min(t, (A?.minutes || 1) - 1)]} label={A ? `A – ${A.name}` : 'A – run a scenario'} />
            <SimMap L={L} frame={B?.frames[Math.min(t, (B?.minutes || 1) - 1)]} label={B ? `B – ${B.name}` : 'B – run a scenario'} />
          </div>
          <Card>
            <div className="row">
              <button className="sm" onClick={() => setPlay(!play)}><Icon name={play ? 'pause' : 'play'} size={14} /></button>
              <input type="range" className="grow" min="0" max={Math.max(A?.minutes || 1, B?.minutes || 1) - 1} value={t} onChange={(e) => setT(Number(e.target.value))} />
              <span className="mono">minute {t} (05:00 + {Math.floor(t / 60)}h{String(t % 60).padStart(2, '0')})</span>
            </div>
            <div className="row" style={{ fontSize: 11 }}>{[['0', '#13233a'], ['0.5', '#1f6f8b'], ['1.5', '#2ecc71'], ['2.5', '#f1c40f'], ['3.5', '#e67e22'], ['4.5+', '#e74c3c']].map(([k, c]) => <span key={k}><span className="dot" style={{ background: c }} /> {k}</span>)} <span className="muted">p/m² (extrusion height ∝ density)</span></div>
          </Card>
          {cmp && <Card title="A / B comparison" right={<>{A && <button className="sm" onClick={async () => { await api.post('/api/crowdsim/drill', { run_id: A.id, start_min: t }); toast('Drill mode: playing A on Live Monitor', 'ok') }}>Drill A</button>}
            {B && <button className="sm" onClick={async () => { await api.post('/api/crowdsim/drill', { run_id: B.id, start_min: t }); toast('Drill mode: playing B on Live Monitor', 'ok') }}>Drill B</button>}
            <button className="sm ghost" onClick={async () => { await api.post('/api/crowdsim/drill/stop'); toast('Drill stopped') }}>Stop drill</button></>}>
            <Table rows={cmp.rows} rowKey={(r) => r.metric} cols={[{ h: 'Metric', k: 'metric' }, { h: 'A (base)', r: (r) => <b>{String(r.A)}</b> }, { h: 'B (plan)', r: (r) => <b>{String(r.B)}</b> },
              { h: 'Δ', r: (r) => r.delta == null ? '—' : <Badge v={r.delta < 0 ? 'OK' : r.delta > 0 ? 'Critical' : 'Stale'}>{r.delta > 0 ? '+' : ''}{r.delta}</Badge> }]} />
            <div className="muted" style={{ fontSize: 12 }}>Peak zone A: {cmp.peak_zone_A} · B: {cmp.peak_zone_B} · bottlenecks A: {A?.metrics.bottlenecks.map((b) => `${b.zone_id} (${b.minutes_critical} min)`).join(', ') || '—'}</div>
          </Card>}
          {series.length > 0 && <Card title={`Density over time – ${peakZone}`}><LineChart series={series} vline={t} hlines={[{ y: 4, color: CLS_COLOR.Critical, label: 'Critical' }, { y: 3, color: CLS_COLOR.High, label: 'High' }]} xFormat={(m) => `${Math.round(m)} min`} /></Card>}
        </div>
      </div>
    </div>
  )
}
