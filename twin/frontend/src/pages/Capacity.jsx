import React, { useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Bar, Card, Field, PageHead, Table, Tabs } from '../components/ui'
import { AOI, baseLayers, RISK_COLOR, riskExpr, BAND } from '../mapstyle'

export default function Capacity() {
  const { layers: L, toast, state } = useLive()
  const role = auth.user.role
  const [day, setDay] = useState('shahi_snan')
  const [sd, setSd] = useState({ ghat: 2.5, plaza: 2.5, temple: 2.5, sector: 2.0, queue: 3.0, holding: 2.0, steps: 1.8, bathing_front: 1.5 })
  const [dip, setDip] = useState('')
  const [steps, setSteps] = useState(true)
  const [tab, setTab] = useState('calc')
  const [aoi, setAoi] = useState('AOI-1')
  const [gauge, setGauge] = useState(null)
  const level = state?.water?.level_m
  const sub = (state?.water?.submerged_tiers || []).length
  const calc = useAsync(() => api.post('/api/capacity/calc', { day, safe_density: sd, dip_time: dip ? Number(dip) : null, include_steps: steps }), [day, JSON.stringify(sd), dip, steps, sub])
  const cmp = useAsync(() => api.post('/api/capacity/compare', { safe_density: sd, include_steps: steps }), [JSON.stringify(sd), steps, sub])
  const water = useAsync(() => api.get('/api/water'), [sub], 10000)
  const rows = (calc.data || []).filter((r) => r.aoi === aoi)
  const byId = Object.fromEntries((calc.data || []).map((r) => [r.zone_id, r]))
  const layers = useMemo(() => {
    if (!L) return []
    const subT = new Set(state?.water?.submerged_tiers || [])
    return [...baseLayers(L, { steps: false }),
      { id: 'cap', type: 'fill', data: { ...L.zones, features: L.zones.features.map((f) => ({ ...f, properties: { ...f.properties, use: byId[f.properties.id]?.use_pct || 0, color: byId[f.properties.id]?.color || 'Green' } })) },
        paint: { 'fill-color': riskExpr('color'), 'fill-opacity': 0.4 }, tooltip: (p) => `<b>${p.name}</b><br>use ${p.use}%` },
      { id: 'tiers', type: 'fill', data: L.step_tiers, paint: { 'fill-color': ['case', ['in', ['get', 'id'], ['literal', [...subT]]], '#2f7fb3', '#a08b6c'], 'fill-opacity': 0.85 },
        tooltip: (p) => `Step tier ${p.tier} · ${p.elevation_m} m ${subT.has(p.id) ? '<b>(submerged)</b>' : ''}` }]
  }, [L, calc.data, state?.water?.submerged_tiers?.join(',')])
  const canGauge = ['R8', 'R2'].includes(role)
  return (
    <div className="page">
      <PageHead title="Ghat & zone capacity planning" tag="sample safe densities"
        desc="UC-02 · Each ghat = waiting area + usable steps + bathing front (water-edge strip), each with its own safe density. Capacity = waiting × sd(flat) + steps × sd(steps) + bathing front × sd(bathing). Throughput / h = bathing-front capacity × 60 ÷ dip time. Net area follows the live gauge-linked water line: submerged steps drop out and capacity recalculates automatically."
        actions={['R3', 'R8'].includes(role) && <button className="primary" onClick={async () => { try { const r = await api.post('/api/capacity/confirm', { rows: calc.data }); toast(`Limits confirmed for ${r.zones.length} zones; draft rule ${r.draft_rule} awaiting approval`, 'ok') } catch (e) { toast(e.message, 'danger') } }}>Confirm limits (R3)</button>} />
      <div className="grid g2">
        <Card title="Inputs">
          <div className="row">
            <Field label="Day profile"><select value={day} onChange={(e) => setDay(e.target.value)}><option value="normal">Normal</option><option value="parvani">Parvani</option><option value="shahi_snan">Maha Pushkara Snanam</option></select></Field>
            <Field label="Dip time (min)"><input style={{ width: 90 }} placeholder="default" value={dip} onChange={(e) => setDip(e.target.value)} /></Field>
            <label className="row"><input type="checkbox" checked={steps} onChange={() => setSteps(!steps)} /> include steps & bathing front</label>
          </div>
          <div className="row" style={{ marginTop: 6 }}>
            {Object.keys(sd).map((k) => <Field key={k} label={<>{k.replace('_', ' ')} <span className="sample">SAMPLE</span></>}><input style={{ width: 76 }} type="number" step="0.1" value={sd[k]} onChange={(e) => setSd({ ...sd, [k]: Number(e.target.value) })} /></Field>)}
          </div>
          <div className="sample" style={{ marginTop: 6 }}>Safe density for flat ground, steps and bathing front is set by GPMA / Police – sample values shown in red until then.</div>
        </Card>
        <Card title="Water-level layer (gauge-linked)" right={<span className="badge b-SIM">{water.data?.source || 'SIM'}</span>}>
          <div className="row" style={{ fontSize: 13 }}>
            <span>Gauge <b style={{ fontSize: 18 }}>{level?.toFixed(2)} m</b></span><span className="muted">danger mark {water.data?.danger_mark_m} m</span>
            <span>{sub} step tier(s) submerged</span>
          </div>
          {canGauge && <div className="row" style={{ marginTop: 6 }}>
            <input type="range" min="2.8" max="6" step="0.05" value={gauge ?? level ?? 3.1} onChange={(e) => setGauge(Number(e.target.value))} className="grow" />
            <button className="sm" onClick={async () => { try { const r = await api.post('/api/water/gauge', { level_m: gauge ?? level }); toast(`Gauge set to ${r.level_m} m – ${r.zones_changed.length} ghat(s) recalculated`, 'ok'); water.reload(); calc.reload() } catch (e) { toast(e.message, 'danger') } }}>Set gauge {gauge ? gauge.toFixed(2) : ''} m (SIM)</button>
          </div>}
          <Table maxHeight={180} rows={(water.data?.ghats || []).filter((g) => (g.zone_id.startsWith('Z-K') && aoi === 'AOI-2' && g.zone_id === 'Z-GD') || (aoi === 'AOI-1' && g.zone_id !== 'Z-GD'))} rowKey={(g) => g.zone_id} cols={[
            { h: 'Ghat', k: 'name' }, { h: 'Submerged', r: (g) => g.submerged_tiers ? <Badge v="High">{g.submerged_tiers} tiers</Badge> : '—' },
            { h: 'Bathing front m²', k: 'bathing_front_m2' }, { h: 'Capacity', r: (g) => g.capacity.toLocaleString('en-IN') }, { h: 'River factor', k: 'river_factor' }]} />
        </Card>
      </div>
      <Tabs value={tab} onChange={setTab} tabs={[{ id: 'calc', label: 'Capacity table' }, { id: 'cmp', label: 'Compare days' }, { id: 'bands', label: 'Band table' }]} />
      <div className="row">{['AOI-1', 'AOI-2'].map((a) => <button key={a} className={'sm ' + (aoi === a ? 'primary' : '')} onClick={() => setAoi(a)}>{a}</button>)}</div>
      <div className="split">
        {tab === 'calc' && <Card flush><Table rows={rows} rowKey={(r) => r.zone_id} cols={[
          { h: 'Zone', r: (r) => <><b>{r.name}</b><div className="muted mono" style={{ fontSize: 10.5 }}>{r.trace}</div></> },
          { h: 'Waiting m²', r: (r) => Math.round(r.waiting_m2).toLocaleString('en-IN') }, { h: 'Steps m²', r: (r) => Math.round(r.steps_m2).toLocaleString('en-IN') },
          { h: 'Bathing m²', r: (r) => Math.round(r.bathing_front_m2).toLocaleString('en-IN') },
          { h: 'Capacity', r: (r) => <b>{r.capacity.toLocaleString('en-IN')}</b> }, { h: 'Throughput/h', r: (r) => r.throughput_per_h?.toLocaleString('en-IN') ?? '—' },
          { h: 'Expected peak', r: (r) => r.expected_peak.toLocaleString('en-IN') },
          { h: 'Use', r: (r) => <div style={{ width: 110 }}><Bar pct={r.use_pct} color={RISK_COLOR[r.color]} /><small>{r.use_pct}% <Badge v={r.color} /></small></div> }]} /></Card>}
        {tab === 'cmp' && <Card flush><Table rows={(cmp.data || []).filter((r) => byId[r.zone_id]?.aoi === aoi)} rowKey={(r) => r.zone_id} cols={[
          { h: 'Zone', k: 'name' }, { h: 'Capacity', r: (r) => r.capacity.toLocaleString('en-IN') },
          ...['normal', 'parvani', 'shahi_snan'].map((d) => ({ h: d.replace('_', ' '), r: (r) => <>{r[d].expected_peak.toLocaleString('en-IN')} · <b>{r[d].use_pct}%</b> <Badge v={r[d].color} /></> }))]} /></Card>}
        {tab === 'bands' && <Card title="Band-harmonisation table (one set of colours on every screen)"><Table rows={BAND} rowKey={(b) => b.level} cols={[
          { h: 'Level', r: (b) => <><span className="dot" style={{ background: b.hex }} /> <b>{b.level}</b></> }, { h: 'Colour', k: 'colour' }, { h: 'Density (p/m², sample)', k: 'density' },
          { h: 'Capacity used', k: 'capacity' }, { h: 'Risk score', k: 'risk' }]} /></Card>}
        <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom - 0.1} flyTo={AOI[aoi]} layers={layers} style={{ minHeight: 460 }}>
          <div className="map-overlay bl legend">{BAND.map((b) => <div className="item" key={b.level}><span className="sw" style={{ background: b.hex }} />{b.capacity}</div>)}
            <div className="item"><span className="sw" style={{ background: '#2f7fb3' }} />submerged step</div></div>
        </TwinMap>
      </div>
    </div>
  )
}
