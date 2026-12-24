import Icon from '../components/Icon'
import React, { useEffect, useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api, auth } from '../api'
import { useLive } from '../store'
import { Badge, Card, Field, PageHead, Table, useBusy } from '../components/ui'
import { AOI, baseLayers, fc, pt } from '../mapstyle'

const EMPTY = { name: '', gate_id: '', zone_id: '', direction: 'in', width_m: 4, kind: 'approach' }
const lenM = (c) => c.slice(1).reduce((s, p, i) => { const q = c[i]; const dx = (p[0] - q[0]) * 111320 * Math.cos(20 * Math.PI / 180), dy = (p[1] - q[1]) * 111320; return s + Math.hypot(dx, dy) }, 0)

export default function Lanes() {
  const { layers: L, toast } = useLive()
  const can = ['R7', 'R3', 'R8'].includes(auth.user.role)
  const [aoi, setAoi] = useState('AOI-1')
  const [list, setList] = useState([])
  const [form, setForm] = useState(null)
  const [pts, setPts] = useState([])
  const [busy, run] = useBusy()
  const load = () => api.get('/api/lanes').then(setList).catch(() => {})
  useEffect(() => { load() }, [])
  const zAoi = useMemo(() => Object.fromEntries((L?.zones.features || []).map((f) => [f.properties.id, f.properties])), [L])
  const gates = (L?.gates.features || []).map((f) => f.properties).filter((g) => zAoi[g.zone_id]?.aoi === aoi && g.id !== 'G-T2')
  const dests = Object.values(zAoi).filter((z) => z.aoi === aoi && ['ghat', 'temple', 'plaza', 'queue'].includes(z.type))
  const gateLL = (id) => L?.gates.features.find((f) => f.properties.id === id)?.geometry.coordinates

  const layers = useMemo(() => {
    if (!L) return []
    const out = [...baseLayers(L)]
    out.push({ id: 'lnall', type: 'line', data: fc(list.map((l) => ({ type: 'Feature', geometry: l.geometry, properties: { id: l.id, name: l.name, w: l.width_m, dir: l.direction, warn: (l.warnings || []).length > 0 } }))),
      paint: { 'line-color': ['case', ['get', 'warn'], '#e67e22', '#7b61ff'], 'line-width': ['interpolate', ['exponential', 2], ['zoom'], 15, 2.5, 19, ['*', ['get', 'w'], 6]], 'line-opacity': 0.55 },
      tooltip: (p) => `<b>${p.id} ${p.name}</b><br>${p.w} m wide · ${p.dir === 'in' ? 'way in' : p.dir === 'out' ? 'way out' : 'both ways'}${p.warn ? '<br><b>check: crosses buildings or water</b>' : ''}` })
    out.push({ id: 'lngates', type: 'circle', data: fc(gates.map((g) => pt(...gateLL(g.id), g))), paint: { 'circle-radius': 8, 'circle-color': '#2ecc71', 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 }, tooltip: (p) => `<b>${p.id}</b> ${p.name}` })
    if (pts.length) {
      out.push({ id: 'lndraw', type: 'line', data: { type: 'Feature', geometry: { type: 'LineString', coordinates: pts }, properties: {} }, paint: { 'line-color': '#00b8d9', 'line-width': ['interpolate', ['exponential', 2], ['zoom'], 15, 3, 19, (form?.width_m || 4) * 6], 'line-opacity': 0.6 } })
      out.push({ id: 'lndrawp', type: 'circle', data: fc(pts.map((c) => pt(c[0], c[1]))), paint: { 'circle-radius': 4, 'circle-color': '#00b8d9', 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5 } })
    }
    return out
  }, [L, list, pts, form?.width_m, aoi])

  const startDraw = () => { setForm({ ...EMPTY, gate_id: gates[0]?.id || '', zone_id: dests[0]?.id || '' }); setPts([]) }
  const click = (ll) => {
    if (!form) return
    const c = [Number(ll.lng.toFixed(7)), Number(ll.lat.toFixed(7))]
    if (!pts.length && form.gate_id && gateLL(form.gate_id)) setPts([gateLL(form.gate_id), c])     // lanes start at the chosen gate
    else setPts([...pts, c])
  }
  const save = () => run(async () => {
    try {
      const r = await api.post('/api/lanes', { ...form, geometry: { type: 'LineString', coordinates: pts } })
      toast(r.warnings?.length ? `${r.id} saved – check: ${r.warnings.join('; ')}` : `${r.id} saved – walkers from ${r.gate_id} to ${zAoi[r.zone_id]?.name} will use it`, r.warnings?.length ? 'info' : 'ok')
      setForm(null); setPts([]); load()
    } catch (e) { toast(e.message, 'danger') }
  })

  return (
    <div className="page">
      <PageHead title="Approach and queue lanes" desc="Draw the barricaded lanes pilgrims must use between an entry gate and a ghat or the temple (way in, way out, or both). The people-flow simulation keeps walkers inside these lanes; where no lane is drawn they follow the street network. Each lane is checked against buildings and water."
        actions={<><div className="seg">{['AOI-1', 'AOI-2'].map((a) => <button key={a} className={aoi === a ? 'on' : ''} onClick={() => { setAoi(a); setForm(null); setPts([]) }}>{a === 'AOI-1' ? 'Pushkar Ghat' : 'Kovvur'}</button>)}</div>
          {can && !form && <button className="primary" onClick={startDraw}><Icon name="plus" />Draw lane</button>}</>} />
      <div className="split">
        <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom + 0.6} flyTo={{ ...AOI[aoi], zoom: AOI[aoi].zoom + 0.6 }} layers={layers} drawing={!!form} onClick={click} style={{ minHeight: 600 }}>
          <div className="map-overlay bl legend">
            <div className="item"><span className="sw" style={{ background: '#7b61ff' }} />Planned lane</div>
            <div className="item"><span className="sw" style={{ background: '#e67e22' }} />Lane to check (buildings / water)</div>
            <div className="item"><span className="sw" style={{ background: '#2ecc71', borderRadius: 6 }} />Entry gate</div>
          </div>
        </TwinMap>
        <div className="col">
          {form && <Card title="New lane" right={<button className="sm ghost" aria-label="Close" onClick={() => { setForm(null); setPts([]) }}><Icon name="close" size={14} /></button>}>
            <div className="hint" style={{ marginBottom: 8 }}>Choose the gate, then click along the lane on the map up to the ghat. The lane starts at the gate. Follow the open street – the check flags any part through buildings or water.</div>
            <div className="form">
              <Field label="Name"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Pushkar Ghat approach – barricaded" /></Field>
              <Field label="Entry gate"><select value={form.gate_id} onChange={(e) => { setForm({ ...form, gate_id: e.target.value }); setPts([]) }}>{gates.map((g) => <option key={g.id} value={g.id}>{g.id} – {g.name}</option>)}</select></Field>
              <Field label="Destination"><select value={form.zone_id} onChange={(e) => setForm({ ...form, zone_id: e.target.value })}>{dests.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}</select></Field>
              <Field label="Use"><select value={form.direction} onChange={(e) => setForm({ ...form, direction: e.target.value })}><option value="in">Way in (gate → ghat)</option><option value="out">Way out (ghat → gate)</option><option value="both">Both ways</option></select></Field>
              <Field label="Clear width (m)"><input type="number" min="1" max="20" step="0.5" value={form.width_m} onChange={(e) => setForm({ ...form, width_m: Number(e.target.value) })} /></Field>
              <Field label="Type"><select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}><option value="approach">Approach lane</option><option value="queue">Queue lane</option></select></Field>
            </div>
            <div className="row" style={{ marginTop: 10 }}>
              <span className="muted">{pts.length} points · {Math.round(lenM(pts))} m</span>
              <button onClick={() => setPts(pts.slice(0, -1))} disabled={!pts.length}>Undo point</button>
              <button className="primary right" disabled={busy || pts.length < 2 || !form.gate_id || !form.zone_id} onClick={save}>Save lane</button>
            </div>
          </Card>}
          <Card title={`Lanes (${list.filter((l) => zAoi[l.zone_id]?.aoi === aoi).length})`} flush>
            <Table rows={list.filter((l) => zAoi[l.zone_id]?.aoi === aoi)} rowKey={(l) => l.id} empty="No lanes yet – walkers follow the street network"
              cols={[{ h: 'Lane', r: (l) => <><b>{l.id}</b> {l.name}<div className="muted" style={{ fontSize: 11 }}>{l.gate_id} → {zAoi[l.zone_id]?.name}</div></> },
                { h: 'Use', r: (l) => (l.direction === 'in' ? 'way in' : l.direction === 'out' ? 'way out' : 'both ways') },
                { h: 'Width', r: (l) => `${l.width_m} m` }, { h: 'Length', r: (l) => `${Math.round(l.length_m)} m` },
                { h: 'Check', r: (l) => (l.warnings?.length ? <Badge v="Medium" title={l.warnings.join('; ')}>{l.warnings.join('; ')}</Badge> : <Badge v="OK">clear</Badge>) },
                { h: '', r: (l) => can && <button className="sm ghost" aria-label={`Delete ${l.id}`} onClick={() => run(async () => { if (!confirm(`Delete ${l.id}?`)) return; await api.del(`/api/lanes/${l.id}`); load(); toast(`${l.id} deleted`, 'ok') })}><Icon name="trash" size={13} /></button> }]} />
          </Card>
          <div className="hint">Restart the people-flow simulation after changing lanes so walkers pick them up.</div>
        </div>
      </div>
    </div>
  )
}
