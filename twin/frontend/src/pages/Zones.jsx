import React, { useEffect, useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import Icon from '../components/Icon'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Field, PageHead } from '../components/ui'
import { AOI, baseLayers, fc } from '../mapstyle'

const DEPTS = ['Police', 'Health', 'Municipal', 'Traffic', 'Mela Admin', 'Temple Trust']
const TYPES = ['ghat', 'plaza', 'sector', 'holding', 'temple', 'queue']
const PARENTS = ['S-KOTAGUMMAM', 'S-NORTH', 'S-INNESPETA', 'S-KOVVUR']
const STEPS = ['Turn on layers', 'Draw zone boundary', 'Fill zone properties', 'Recalculate walkable area', 'Review and confirm']
const C = { zone: '#1463c4', sel: '#f5a623', draft: '#8e5bd0', review: '#e0731c', walk: '#2ecc71', obst: '#e74c3c', barr: '#f39c12', water: '#4a90d9', steps: '#c9a35f', draw: '#00b8d9' }
const n0 = (v) => (v == null ? '—' : Math.round(v).toLocaleString('en-IN'))
const ring = (pts) => (pts.length > 2 ? [...pts, pts[0]] : pts)

export default function Zones() {
  const { layers: L, toast, reloadLayers } = useLive()
  const role = auth.user.role
  const planner = ['R7', 'R8'].includes(role)
  const approver = ['R3', 'R8'].includes(role)
  const zones = useAsync(() => api.get('/api/zones'), [])
  const [aoi, setAoi] = useState(() => { try { return localStorage.getItem('pdt_aoi') || 'AOI-1' } catch { return 'AOI-1' } })
  const [sel, setSel] = useState(null)
  const [tool, setTool] = useState('select')          // select | zone | obstruction | gate | edit
  const [pts, setPts] = useState([])                   // vertices being drawn [[lon, lat]]
  const [opt, setOpt] = useState({ snap_roads: true, snap_river: true, prevent_overlap: true, show_errors: true })
  const [check, setCheck] = useState(null)              // live validation of the drawn outline
  const [form, setForm] = useState(null)                // properties form (new or edit)
  const [gate, setGate] = useState(null)
  const [show, setShow] = useState({ zones: true, walk: true, obst: true, barr: true, danger: true, gates: true, steps: true })
  const [area, setArea] = useState(null)
  const [picked, setPicked] = useState([])              // register rows ticked for approval
  const [appr, setAppr] = useState({ remarks: '', from: '2027-07-01', to: '2027-09-30' })
  const z = (zones.data || []).find((x) => x.id === sel)
  const rows = (zones.data || []).filter((x) => x.aoi === aoi)

  const act = async (fn, msg) => { try { const r = await fn(); msg && toast(typeof msg === 'function' ? msg(r) : msg, 'ok'); await zones.reload(); reloadLayers(); return r } catch (e) { toast(e.message, 'danger') } }
  const resetTool = (t = 'select') => { setTool(t); setPts([]); setCheck(null); setGate(null) }

  // area calculation of the selected zone
  useEffect(() => { setArea(null); if (sel && tool === 'select') api.get(`/api/zones/${sel}/area`).then(setArea).catch(() => {}) }, [sel, tool, zones.data])
  // live snapping / topology check while drawing a zone
  useEffect(() => {
    if (!['zone', 'edit'].includes(tool) || pts.length < 3) { setCheck(null); return }
    const t = setTimeout(() => api.post('/api/zones/validate', { geometry: { type: 'Polygon', coordinates: [ring(pts)] }, options: opt, id: tool === 'edit' ? sel : undefined })
      .then(setCheck).catch(() => {}), 250)
    return () => clearTimeout(t)
  }, [pts, opt, tool])

  const step = form ? 2 : check ? 3 : ['zone', 'edit'].includes(tool) ? 1 : z?.status === 'Review' ? 4 : z?.status === 'Draft' ? 3 : 0

  const layers = useMemo(() => {
    if (!L) return []
    const zfc = fc((zones.data || []).map((x) => ({ type: 'Feature', geometry: x.geometry, properties: { id: x.id, name: x.name, status: x.status, type: x.type, net: x.net_area_m2 } })))
    const out = [...baseLayers(L, { zones: false })]
    if (show.walk) out.push({ id: 'walk', type: 'fill', data: L.walkable, paint: { 'fill-color': C.walk, 'fill-opacity': 0.22 } })
    if (show.steps) out.push({ id: 'stp', type: 'fill', data: L.steps, paint: { 'fill-color': C.steps, 'fill-opacity': 0.55 } })
    if (show.zones) {
      out.push({ id: 'zf', type: 'fill', data: zfc, paint: { 'fill-color': ['case', ['==', ['get', 'id'], sel || ''], C.sel, ['==', ['get', 'status'], 'Draft'], C.draft, ['==', ['get', 'status'], 'Review'], C.review, C.zone], 'fill-opacity': ['case', ['==', ['get', 'id'], sel || ''], 0.28, 0.12] },
        onClick: (f) => tool === 'select' && setSel(f.properties.id), tooltip: (p) => `<b>${p.name}</b><br>${p.type} · ${p.status} · net ${Math.round(p.net).toLocaleString('en-IN')} m²` })
      out.push({ id: 'zl', type: 'line', data: zfc, paint: { 'line-color': ['case', ['==', ['get', 'id'], sel || ''], C.sel, ['==', ['get', 'status'], 'Draft'], C.draft, ['==', ['get', 'status'], 'Review'], C.review, C.zone], 'line-width': ['case', ['==', ['get', 'id'], sel || ''], 3, 1.6] } })
    }
    if (show.obst) out.push({ id: 'obst', type: 'fill', data: L.obstructions, paint: { 'fill-color': C.obst, 'fill-opacity': 0.75 }, tooltip: (p) => `<b>Obstruction</b> (${p.kind})<br>valid ${p.valid_from} → ${p.valid_to}` })
    if (show.barr && L.temp_assets) out.push({ id: 'barr', type: 'line', data: { ...L.temp_assets, features: L.temp_assets.features.filter((f) => f.properties.type === 'barricade') }, paint: { 'line-color': C.barr, 'line-width': 4, 'line-dasharray': [1, 0.6] }, tooltip: (p) => `<b>${p.name}</b><br>${p.status}` })
    if (show.danger) out.push({ id: 'dg', type: 'fill', data: L.danger, paint: { 'fill-color': '#e74c3c', 'fill-opacity': 0.35 }, tooltip: () => 'Water-edge danger strip' })
    if (show.gates) out.push({ id: 'g', type: 'circle', data: L.gates, paint: { 'circle-radius': 6, 'circle-color': '#ffffff', 'circle-stroke-color': '#1e9e5a', 'circle-stroke-width': 3 }, tooltip: (p) => `<b>${p.id}</b> ${p.name}<br>clear width ${p.clear_width_m} m · max ${p.max_flow_pps} p/s` })
    if (check?.geometry && opt.show_errors) out.push({ id: 'snap', type: 'fill', data: { type: 'Feature', geometry: check.geometry, properties: {} }, paint: { 'fill-color': check.valid ? '#1463c4' : '#e0731c', 'fill-opacity': 0.22 } })
    if (pts.length) {
      out.push({ id: 'dl', type: 'line', data: { type: 'Feature', geometry: { type: 'LineString', coordinates: tool === 'gate' ? pts : ring(pts) }, properties: {} }, paint: { 'line-color': C.draw, 'line-width': 2.5, 'line-dasharray': [2, 1] } })
      out.push({ id: 'dp', type: 'circle', data: fc(pts.map((c) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: c }, properties: {} }))), paint: { 'circle-radius': 5, 'circle-color': '#fff', 'circle-stroke-color': C.draw, 'circle-stroke-width': 2.5 } })
    }
    if (gate) out.push({ id: 'ng', type: 'circle', data: fc([{ type: 'Feature', geometry: { type: 'Point', coordinates: gate.at }, properties: {} }]), paint: { 'circle-radius': 8, 'circle-color': '#1e9e5a', 'circle-stroke-color': '#fff', 'circle-stroke-width': 3 } })
    return out
  }, [L, zones.data, sel, show, pts, check, opt.show_errors, tool, gate])

  const mapClick = (ll) => {
    const c = [ll.lng, ll.lat]
    if (['zone', 'obstruction', 'edit'].includes(tool)) setPts([...pts, c])
    else if (tool === 'gate') setGate({ at: c, name: '', clear_width_m: 6 })
  }
  const finishZone = () => {
    if (pts.length < 3) return toast('Add at least 3 points', 'danger')
    const geometry = check?.geometry && opt.prevent_overlap ? check.geometry : { type: 'Polygon', coordinates: [ring(pts)] }
    if (tool === 'edit') return act(() => api.put(`/api/zones/${sel}`, { geometry, options: opt }), 'Boundary updated – zone back to Draft, area recalculated').then(() => resetTool())
    setForm({ name: '', type: 'ghat', owner_dept: '', parent: aoi === 'AOI-2' ? 'S-KOVVUR' : 'S-KOTAGUMMAM', valid_from: '2027-07-01', valid_to: '2027-09-30', description: '', geometry, options: opt, area: check?.area })
    setTool('select'); setPts([])
  }
  const finishObstruction = () => {
    if (pts.length < 3) return toast('Add at least 3 points', 'danger')
    act(() => api.post('/api/obstructions', { geometry: { type: 'Polygon', coordinates: [ring(pts)] }, kind: 'stall' }),
      (r) => `Obstruction ${r.id} added (${r.area_m2} m²)${r.zone_id ? ` – ${r.zone_id} recalculated: net ${n0(r.zone_net_area_m2)} m²` : ''}`).then(() => resetTool())
  }
  const saveForm = () => {
    if (form.id) return act(() => api.put(`/api/zones/${form.id}`, form), 'Zone properties saved').then((r) => r && setForm(null))
    return act(() => api.post('/api/zones', form), (r) => `${r.id} saved as Draft – net walkable ${n0(r.net_area_m2)} m²`).then((r) => { if (r) { setSel(r.id); setForm(null) } })
  }

  const TOOLS = [['select', 'pointer', 'Select'], ['zone', 'polygon', 'Draw zone'], ['obstruction', 'obstruction', 'Draw obstruction'], ['gate', 'gate', 'Add gate']]
  const counts = rows.reduce((m, x) => ({ ...m, [x.status]: (m[x.status] || 0) + 1 }), {})
  const pend = rows.filter((x) => ['Draft', 'Review'].includes(x.status))
  const br = form?.area || (tool === 'select' ? area?.area : check?.area)

  return (
    <div className="page">
      <PageHead title="Zone and walkable-area setup" desc="P-01 · Define operational zones and calculate the usable crowd area (excluding water, stalls, barricades, buildings and steps). The GIS planner draws and submits; the zone in-charge reviews and activates."
        actions={<span className="seg">{['AOI-1', 'AOI-2'].map((a) => <button key={a} className={aoi === a ? 'on' : ''} onClick={() => { setAoi(a); setSel(null) }}>{a === 'AOI-1' ? 'AOI-1 Pushkar Ghat' : 'AOI-2 Kovvur'}</button>)}</span>} />
      <div className="flowline" aria-label="Workflow">{STEPS.map((t, i) => <span key={t} className={i === step ? 'on' : ''}>{i + 1}. {t}</span>)}</div>

      <div className="split" style={{ gridTemplateColumns: 'minmax(0,1fr) 400px' }}>
        <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom + 0.3} flyTo={{ ...AOI[aoi], zoom: AOI[aoi].zoom + 0.3 }} layers={layers} drawing={tool !== 'select'} onClick={mapClick} style={{ minHeight: 600 }}
          toggles={[['zones', 'Zones (P-01)', C.zone], ['walk', 'Walkable area', C.walk], ['obst', 'Obstructions (stalls)', C.obst], ['barr', 'Barricades', C.barr], ['danger', 'Water-edge danger strip', '#e74c3c'], ['steps', 'Ghat steps', C.steps], ['gates', 'Gates / entry points', '#1e9e5a']]
            .map(([k, label, sw]) => ({ key: k, label, swatch: sw, on: show[k], onChange: () => setShow((s) => ({ ...s, [k]: !s[k] })) }))}>
          <div className="map-overlay tl" style={{ padding: 4 }}>
            <div className="toolbar" style={{ boxShadow: 'none', border: 'none', padding: 0 }}>
              {TOOLS.filter(([id]) => id === 'select' || planner).map(([id, ic, label]) => <button key={id} className={tool === id ? 'on' : ''} onClick={() => { resetTool(id); if (id !== 'select') { setSel(id === 'gate' ? sel : null); setForm(null) } }}><Icon name={ic} />{label}</button>)}
              {planner && <><span className="sep" />
                <button disabled={!z} onClick={() => { setForm({ id: z.id, name: z.name, type: z.type, owner_dept: z.owner_dept, parent: z.parent || '', valid_from: z.valid_from || '', valid_to: z.valid_to || '', description: z.description || '' }); resetTool() }}><Icon name="pencil" />Edit</button>
                <button disabled={!z || z.status === 'Active'} title={z?.status === 'Active' ? 'Active zones are retired by setting valid-to, not deleted' : 'Delete draft'} onClick={() => confirm(`Delete draft ${z.name}?`) && act(() => api.del(`/api/zones/${z.id}`), 'Draft deleted').then(() => setSel(null))}><Icon name="trash" />Delete</button></>}
            </div>
            {tool !== 'select' && <div className="hint" style={{ padding: '6px 6px 2px' }}>
              {tool === 'zone' && `Click on the map to add vertices (${pts.length}). Finish in the panel on the right.`}
              {tool === 'edit' && `Redraw the boundary of ${z?.name}: click to add vertices (${pts.length}).`}
              {tool === 'obstruction' && `Click the corners of the stall / structure (${pts.length}).`}
              {tool === 'gate' && 'Click on a zone edge to place the gate.'}
            </div>}
          </div>
          <div className="map-overlay bl legend">
            {[['Zone (active)', C.zone], ['Draft', C.draft], ['In review', C.review], ['Selected', C.sel], ['Walkable (usable)', C.walk], ['Obstructions (stalls)', C.obst], ['Barricades', C.barr], ['Water (excluded)', C.water]].map(([l, c]) =>
              <div className="item" key={l}><span className="sw" style={{ background: c }} />{l}</div>)}
          </div>
        </TwinMap>

        <div className="col">
          {['zone', 'edit'].includes(tool) && <Card title={<div className="panel-title"><span className="step">2</span>Snapping &amp; validation</div>}>
            {[['snap_roads', 'Snap to roads (≤ 5 m)'], ['snap_river', 'Snap to river edge'], ['prevent_overlap', 'Prevent overlap'], ['show_errors', 'Show topology errors']].map(([k, l]) =>
              <label key={k} className="switch">{l}<input type="checkbox" checked={opt[k]} onChange={() => setOpt({ ...opt, [k]: !opt[k] })} /></label>)}
            <div style={{ marginTop: 8 }}>
              {pts.length < 3 ? <div className="hint">{pts.length} of at least 3 vertices placed.</div>
                : check && (check.valid ? <div className="okbox"><Icon name="checkcircle" />Topology valid – no overlaps or gaps{check.water_removed ? '; water removed' : ''}{check.snapped_m2 ? `; snapped ${check.snapped_m2} m²` : ''}</div>
                  : <div className="warnbox"><Icon name="alert" /><div>{check.issues.map((i, k) => <div key={k}>{i.text}{opt.prevent_overlap && i.kind === 'overlap' ? ' – clipped to the neighbour' : ''}</div>)}</div></div>)}
            </div>
            <div className="row" style={{ marginTop: 10 }}>
              <button className="primary" disabled={pts.length < 3} onClick={finishZone}><Icon name="check" />{tool === 'edit' ? 'Save boundary' : 'Finish boundary'}</button>
              <button disabled={!pts.length} onClick={() => setPts(pts.slice(0, -1))}>Undo point</button>
              <button className="ghost" onClick={() => resetTool()}>Cancel</button>
            </div>
          </Card>}

          {tool === 'obstruction' && <Card title={<div className="panel-title"><Icon name="obstruction" />Draw obstruction</div>}>
            <div className="hint">Stalls, kiosks and other structures inside a zone are taken out of its walkable area; the zone is recalculated when you finish. {pts.length} corner(s) placed.</div>
            <div className="row" style={{ marginTop: 10 }}><button className="primary" disabled={pts.length < 3} onClick={finishObstruction}>Finish obstruction</button><button disabled={!pts.length} onClick={() => setPts(pts.slice(0, -1))}>Undo point</button><button className="ghost" onClick={() => resetTool()}>Cancel</button></div>
          </Card>}

          {tool === 'gate' && <Card title={<div className="panel-title"><Icon name="gate" />Add gate / entry point</div>}>
            {!gate ? <div className="hint">Click on the edge of a zone where people enter.</div> : <>
              <div className="form">
                <Field label="Gate name"><input value={gate.name} onChange={(e) => setGate({ ...gate, name: e.target.value })} placeholder="e.g. Pushkar Ghat east gate" /></Field>
                <Field label="Clear width (m)"><input type="number" min="1" step="0.5" value={gate.clear_width_m} onChange={(e) => setGate({ ...gate, clear_width_m: Number(e.target.value) })} /></Field>
              </div>
              <div className="hint" style={{ marginTop: 6 }}>Maximum flow = clear width × 1.3 persons/m/s = {(gate.clear_width_m * 1.3).toFixed(1)} p/s.</div>
              <div className="row" style={{ marginTop: 10 }}><button className="primary" onClick={() => act(() => api.post('/api/gates', { lon: gate.at[0], lat: gate.at[1], name: gate.name, clear_width_m: gate.clear_width_m, zone_id: z?.id }), (r) => `${r.id} added to ${r.zone_id}`).then((r) => r && resetTool())}>Save gate</button><button className="ghost" onClick={() => resetTool()}>Cancel</button></div>
            </>}
          </Card>}

          {form && <Card title={<div className="panel-title"><span className="step">3</span>Zone properties<span className="right">{form.id ? <Badge v="Draft">editing {form.id}</Badge> : <Badge v="Draft">new</Badge>}</span></div>}>
            <div className="form">
              <Field label="Zone name *" full><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Pushkar Ghat east" /></Field>
              <Field label="Parent zone"><select value={form.parent} onChange={(e) => setForm({ ...form, parent: e.target.value })}>{PARENTS.map((p) => <option key={p}>{p}</option>)}</select></Field>
              <Field label="Type *"><select value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value })}>{TYPES.map((t) => <option key={t}>{t}</option>)}</select></Field>
              <Field label="Owner department *" full><select value={form.owner_dept} onChange={(e) => setForm({ ...form, owner_dept: e.target.value })}><option value="">Select…</option>{DEPTS.map((t) => <option key={t}>{t}</option>)}</select></Field>
              <Field label="Valid from *"><input type="date" value={form.valid_from} onChange={(e) => setForm({ ...form, valid_from: e.target.value })} /></Field>
              <Field label="Valid to *"><input type="date" value={form.valid_to} onChange={(e) => setForm({ ...form, valid_to: e.target.value })} /></Field>
              <Field label="Description" full><textarea rows={2} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="Purpose, rituals, access rules" /></Field>
            </div>
            <div className="row" style={{ marginTop: 10 }}>
              <button className="primary" disabled={!form.name || !form.owner_dept} onClick={saveForm}>{form.id ? 'Save changes' : 'Save as draft'}</button>
              {form.id && <button onClick={() => { setForm(null); setTool('edit'); setPts([]) }}><Icon name="polygon" />Redraw boundary</button>}
              <button className="ghost" onClick={() => setForm(null)}>Cancel</button>
            </div>
          </Card>}

          {(br || z) && !['zone', 'edit', 'obstruction', 'gate'].includes(tool) && <Card title={<div className="panel-title"><span className="step">4</span>Area calculation{z && !form && <span className="right"><Badge v={z.status} /></span>}</div>}>
            {z && !form && <div className="muted" style={{ fontSize: 12.5, marginBottom: 6 }}><b style={{ color: 'var(--text)' }}>{z.name}</b> · {z.id} · {z.type} · owner {z.owner_dept} · {z.valid_from} → {z.valid_to}</div>}
            {br ? <table className="calc"><tbody>
              <tr><td><span className="sw" style={{ background: 'transparent', borderColor: C.zone, borderWidth: 2 }} />Gross polygon area</td><td>{n0(br.gross)} m²</td></tr>
              <tr className="minus"><td><span className="sw" style={{ background: C.water }} />Water excluded</td><td>− {n0(br.water)} m²</td></tr>
              <tr className="minus"><td><span className="sw" style={{ background: C.obst }} />Obstructions (stalls)</td><td>− {n0(br.obstructions)} m²</td></tr>
              <tr className="minus"><td><span className="sw" style={{ background: C.barr }} />Barricades</td><td>− {n0(br.barricades)} m²</td></tr>
              <tr className="minus"><td><span className="sw" style={{ background: '#9aa5b1' }} />Buildings</td><td>− {n0(br.buildings)} m²</td></tr>
              <tr className="minus"><td><span className="sw" style={{ background: C.steps }} />Ghat steps (tread)</td><td>− {n0(br.steps_tread)} m²</td></tr>
              <tr className="plus"><td><span className="sw" style={{ background: C.steps }} />Usable step area (× {br.usable_factor})</td><td>+ {n0(br.usable_step)} m²</td></tr>
              <tr className="total"><td><span className="sw" style={{ background: C.walk }} />Net walkable area</td><td>{n0(br.net_total)} m²</td></tr>
            </tbody></table> : <div className="hint">Calculating…</div>}
            {z && !form && area && (area.topology_valid ? <div className="okbox" style={{ marginTop: 10 }}><Icon name="checkcircle" />Topology valid – no overlaps or gaps detected</div>
              : <div className="warnbox" style={{ marginTop: 10 }}><Icon name="alert" />Overlaps {area.overlaps.map((o) => `${o.name} (${o.area_m2} m²)`).join(', ')}</div>)}
            {z && !form && <div className="row" style={{ marginTop: 10 }}>
              {planner && <button onClick={() => act(() => api.post(`/api/zones/${z.id}/recalculate`), (r) => `Recalculated – net walkable ${n0(r.net_area_m2)} m²`)}><Icon name="refresh" />Recalculate area</button>}
              {planner && z.status === 'Draft' && <button className="primary" onClick={() => act(() => api.post(`/api/zones/${z.id}/submit`, {}), `${z.name} sent to the zone in-charge for review`)}>Submit for review</button>}
            </div>}
            {z?.history?.length > 0 && !form && <div className="timeline" style={{ marginTop: 10 }}>{z.history.slice(-4).map((h, i) => <div className="ev" key={i}><span className="when">{h.time?.slice(11, 16)}</span> {h.action} – {h.by}{h.note ? ` · “${h.note}”` : ''}</div>)}</div>}
          </Card>}

          {!z && !form && tool === 'select' && <Card title={<div className="panel-title"><span className="step">1</span>Start</div>}>
            <div className="hint">Turn layers on or off with <b>Layers</b> on the map. Click a zone to see its area calculation, or use <b>Draw zone</b> to add one{planner ? '' : ' (GIS planner)'}.</div>
          </Card>}
        </div>
      </div>

      <div className="grid" style={{ gridTemplateColumns: approver ? 'minmax(0, 1fr) 380px' : '1fr' }}>
        <Card flush title={<div className="panel-title" style={{ margin: 0 }}>Zone register <span className="muted" style={{ fontWeight: 400, fontSize: 12.5 }}>({rows.length} zones · {counts.Active || 0} active · {counts.Review || 0} in review · {counts.Draft || 0} draft)</span></div>}
          right={planner && <button className="primary sm" onClick={() => { resetTool('zone'); setSel(null); setForm(null) }}><Icon name="plus" />Add zone</button>}>
          <div className="scroll" style={{ maxHeight: 340 }}><table className="t"><thead><tr>
            {approver && <th style={{ width: 30 }} />}<th style={{ width: 36 }}>#</th><th>Zone name</th><th>Type</th><th style={{ textAlign: 'right' }}>Net walkable m²</th><th>Owner department</th><th>Status</th></tr></thead>
            <tbody>{rows.map((x, i) => <tr key={x.id} className={'click ' + (sel === x.id ? 'sel' : '')} onClick={() => { setSel(x.id); setForm(null); resetTool() }}>
              {approver && <td onClick={(e) => e.stopPropagation()}><input type="checkbox" disabled={!['Draft', 'Review'].includes(x.status)} checked={picked.includes(x.id)} onChange={() => setPicked(picked.includes(x.id) ? picked.filter((p) => p !== x.id) : [...picked, x.id])} aria-label={`Select ${x.name}`} /></td>}
              <td className="muted">{i + 1}</td><td><b>{x.name}</b><div className="muted" style={{ fontSize: 11 }}>{x.id}</div></td>
              <td><span className="badge b-Public" style={{ textTransform: 'capitalize' }}>{x.type}</span></td>
              <td style={{ textAlign: 'right' }}>{n0((x.net_area_m2 || 0) + (x.step_area_m2 || 0))}</td><td>{x.owner_dept}</td><td><Badge v={x.status} /></td></tr>)}</tbody></table></div>
        </Card>
        {approver && <Card title={<div className="panel-title"><span className="step">5</span>Approval &amp; activation</div>}>
          <div className="hint" style={{ marginBottom: 8 }}>{pend.length ? `${pend.length} zone(s) waiting: ${pend.map((p) => p.name).join(', ')}.` : 'No drafts or zones in review in this area.'} Tick them in the register.</div>
          <div className="form">
            <Field label="Approved by" full><input value={`${auth.user.name} (${role})`} readOnly /></Field>
            <Field label="Approval remarks" full><textarea rows={2} value={appr.remarks} onChange={(e) => setAppr({ ...appr, remarks: e.target.value })} placeholder="e.g. Boundaries and owner departments verified" /></Field>
            <Field label="Effective from"><input type="date" value={appr.from} onChange={(e) => setAppr({ ...appr, from: e.target.value })} /></Field>
            <Field label="Effective to"><input type="date" value={appr.to} onChange={(e) => setAppr({ ...appr, to: e.target.value })} /></Field>
          </div>
          <div className="row" style={{ marginTop: 10 }}>
            <button className="primary" disabled={!picked.length} onClick={() => act(() => api.post('/api/zones/confirm', { ids: picked, remarks: appr.remarks, effective_from: appr.from, effective_to: appr.to }), `${picked.length} zone(s) confirmed and activated`).then(() => setPicked([]))}><Icon name="check" />Confirm &amp; activate ({picked.length})</button>
            {pend.length > 0 && <button className="ghost" onClick={() => setPicked(pend.map((p) => p.id))}>Select all waiting</button>}
          </div>
        </Card>}
      </div>
    </div>
  )
}
