import React, { useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api } from '../api'
import { useAsync, useLive } from '../store'
import { Card, Field, Kpi, PageHead, Table } from '../components/ui'
import { AOI, baseLayers, fc, pt } from '../mapstyle'

export default function PA() {
  const { layers: L, toast } = useLive()
  const [noise, setNoise] = useState(75)
  const [aoi, setAoi] = useState('AOI-1')
  const r = useAsync(() => api.get(`/api/pa?aoi=${aoi}&noise=${noise}`), [aoi, noise])
  const [sug, setSug] = useState(null)
  const [adding, setAdding] = useState(false)
  const [db, setDb] = useState(115)
  const d = r.data
  const layers = useMemo(() => {
    if (!L || !d) return []
    const sp = fc(d.speakers.map((s) => ({ type: 'Feature', geometry: s.geometry, properties: s })))
    const out = [...baseLayers(L, { threeD: false }),
      { id: 'aud', type: 'fill', data: d.areas, paint: { 'fill-color': ['match', ['get', 'class'], 'Good', '#2ecc71', 'Weak', '#f1c40f', '#e74c3c'], 'fill-opacity': 0.45 }, tooltip: (p) => `Audibility: <b>${p.class}</b>` },
      { id: 'sp', type: 'circle', data: sp, paint: { 'circle-radius': 6, 'circle-color': ['case', ['==', ['get', 'status'], 'proposed'], '#f39c12', '#00d2d3'], 'circle-stroke-color': '#111', 'circle-stroke-width': 2 }, tooltip: (p) => `<b>${p.id}</b> ${p.db_1m} dB @1 m (${p.status})` }]
    if (sug) out.push({ id: 'sug', type: 'circle', data: fc(sug.suggestions.map((s, i) => pt(s.lon, s.lat, { ...s, n: i + 1 }))), paint: { 'circle-radius': 10, 'circle-color': 'transparent', 'circle-stroke-color': '#2ecc71', 'circle-stroke-width': 3 }, tooltip: (p) => `Suggested speaker #${p.n} covers ${p.covers_m2} m²` })
    return out
  }, [L, d, sug])
  const click = async (ll) => {
    if (!adding) return
    try { await api.post('/api/pa/speaker', { lon: ll.lng, lat: ll.lat, db_1m: db }); toast('Speaker added – recalculating', 'ok'); r.reload() } catch (e) { toast(e.message, 'danger') }
  }
  return (
    <div className="page">
      <PageHead title="PA / audibility coverage" desc="UC-04 · Simple documented sound model: L = L(1 m) − 20·log10(d) (−6 dB per doubling), −15 dB when LoD buildings block line of sight, energy sum across speakers. Good ≥ crowd noise + 10 dB, Weak ≥ noise, else None. Indicative only – not speech-intelligibility (STI) certified." tag="indicative · not STI" />
      <div className="row">
        {['AOI-1', 'AOI-2'].map((a) => <button key={a} className={aoi === a ? 'primary' : ''} onClick={() => { setAoi(a); setSug(null) }}>{a}</button>)}
        <Field label={`Crowd noise: ${noise} dB`}><input type="range" min="55" max="90" value={noise} onChange={(e) => setNoise(Number(e.target.value))} /></Field>
        <button onClick={async () => setSug(await api.get(`/api/pa/suggest?aoi=${aoi}&noise=${noise}&k=3`))}>Find gaps → Suggest spots</button>
        <button className={adding ? 'primary' : ''} onClick={() => setAdding(!adding)}>{adding ? 'Click map to add…' : 'Add speaker'}</button>
        <Field label="dB @1 m"><input type="number" style={{ width: 80 }} value={db} onChange={(e) => setDb(Number(e.target.value))} /></Field>
      </div>
      {d && <div className="kpis"><Kpi label="Good" value={`${d.pct.good}%`} color="var(--ok)" /><Kpi label="Weak" value={`${d.pct.weak}%`} color="var(--moderate)" /><Kpi label="None" value={`${d.pct.none}%`} color="var(--critical)" /><Kpi label="Speakers" value={d.speakers.length} />{sug && <Kpi label="Speaker reach" value={`${sug.reach_m} m`} sub="for Good at this noise" />}</div>}
      <div className="split">
        <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom} flyTo={AOI[aoi]} layers={layers} onClick={click} style={{ minHeight: 500 }} />
        <Card title="Gaps (no audibility)" flush><Table maxHeight={480} rows={d?.gaps || []} rowKey={(g, i) => i} cols={[{ h: 'Zone', r: (g) => g.zone }, { h: 'Area m²', r: (g) => g.area_m2.toLocaleString('en-IN') }]} empty="No gaps at this noise level" /></Card>
      </div>
    </div>
  )
}
