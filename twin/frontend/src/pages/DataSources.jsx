import Icon from '../components/Icon'
import React, { useState } from 'react'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Field, Kpi, PageHead, Table, Tabs, useBusy } from '../components/ui'
import TwinMap, { resetRealBuildings, resetTerrainSources, setMapPrefs } from '../components/TwinMap'

function OpenData() {
  const { toast } = useLive()
  const od = useAsync(() => api.get('/api/opendata'), [])
  const [busy, run] = useBusy()
  const [aoi, setAoi] = useState('AOI-1')
  const can = ['R7', 'R8'].includes(auth.user.role)
  const d = od.data
  if (!d) return <div className="muted">Loading…</div>
  const go = (fn, msg) => run(async () => { try { const r = await fn(); toast(msg(r), 'ok'); od.reload(); resetRealBuildings() } catch (e) { toast(e.message, 'danger') } })
  const lb = d.loaded.buildings, lt = d.loaded.terrain
  return (
    <div className="col">
      <Card><div className="sample" style={{ fontSize: 12.5 }}>{d.alignment_note}</div></Card>
      <div className="row">{['AOI-1', 'AOI-2'].map((a) => <button key={a} className={'sm ' + (aoi === a ? 'primary' : '')} onClick={() => setAoi(a)}>{a === 'AOI-1' ? 'AOI-1 Pushkar Ghat' : 'AOI-2 Kovvur'}</button>)}</div>
      <div className="grid g2">
        <Card title="Real 3D buildings" right={lb[aoi] ? <Badge v="Public">{lb[aoi].count} loaded</Badge> : <Badge v="SIM">synthetic only</Badge>}>
          {lb[aoi] && <div className="muted" style={{ fontSize: 12 }}>{lb[aoi].source} · {lb[aoi].with_height} with real height, rest estimated · {lb[aoi].loaded}</div>}
          {can ? <div className="row" style={{ margin: '8px 0' }}>
            <button className="primary" disabled={busy} onClick={() => go(() => api.post('/api/opendata/buildings/osm', { aoi }), (r) => `${r.count} OSM buildings loaded (${r.with_height} with height tags)`)}><Icon name="download" size={14} />Fetch OpenStreetMap buildings</button>
            <label className="btn sm" style={{ cursor: 'pointer' }}><Icon name="upload" size={14} />Import file…<input type="file" hidden accept=".geojson,.json,.geojsonl,.jsonl,.csv" onChange={(e) => { const f = e.target.files[0]; if (!f) return
              const fd = new FormData(); fd.append('file', f); fd.append('aoi', aoi); go(() => api.post('/api/opendata/buildings/import', fd), (r) => `${r.count} buildings imported from ${r.source}`); e.target.value = '' }} /></label>
            {lb[aoi] && <button className="sm ghost" onClick={() => go(() => api.del(`/api/opendata/buildings/${aoi}`), () => 'Cleared')}>Clear</button>}
            <button className="sm" onClick={() => { setMapPrefs({ buildings: true }); toast('Real buildings switched on for all maps – tilt a map to see 3D', 'ok') }}>Show on maps</button>
          </div> : <div className="muted">R7 / R8 load data.</div>}
          <Table rows={d.building_sources} cols={[{ h: 'Source', r: (r) => <b>{r.name}</b> }, { h: 'Licence', k: 'licence' }, { h: 'How', r: (r) => <span style={{ fontSize: 11.5 }}>{r.how}</span> }]} />
        </Card>
        <Card title="Terrain (DEM)" right={lt[aoi] ? <Badge v="Public">loaded</Badge> : <Badge v="SIM">synthetic DTM</Badge>}>
          <div style={{ fontSize: 12.5 }}>{d.terrain.name} · {d.terrain.licence}</div>
          {lt[aoi] && <div className="muted" style={{ fontSize: 12 }}>{lt[aoi].tiles} tiles · zoom {lt[aoi].zoom} · {lt[aoi].fetched} – used for slope in Site Suitability (UC-01)</div>}
          {can && <div className="row" style={{ margin: '8px 0' }}>
            <button className="primary" disabled={busy} onClick={() => go(() => api.post('/api/opendata/terrain', { aoi }), (r) => `Terrain loaded: ${r.min_m}–${r.max_m} m above MSL`)}><Icon name="download" size={14} />Fetch terrain for analysis</button>
            {lt[aoi] && <button className="sm ghost" onClick={() => go(() => api.del(`/api/opendata/terrain/${aoi}`), () => 'Back to synthetic DTM')}>Use synthetic</button>}
            <button className="sm" onClick={() => { setMapPrefs({ terrain: true }); toast('3D terrain on for all maps', 'ok') }}>Show 3D terrain on maps</button>
          </div>}
        </Card>
      </div>
      <Card title="Base maps (map ▸ button)" flush><Table rows={d.basemaps.filter((b) => b.tiles)} cols={[{ h: 'Base map', r: (b) => <b>{b.name}</b> }, { h: 'Attribution', k: 'attribution' }, { h: 'Licence / terms', k: 'licence' },
        { h: '', r: (b) => <button className="sm" onClick={() => { setMapPrefs({ basemap: b.id }); toast(`${b.name} set as base map`, 'ok') }}>Use</button> }]} /></Card>
      <Card title="Not open – display only with a licence"><ul style={{ margin: 0, paddingLeft: 18, fontSize: 12.5 }}>{d.not_open.map((n) => <li key={n}>{n}</li>)}</ul></Card>
    </div>
  )
}

// ---------------------------------------------------------------- 3D tile services (3D Tiles tileset.json, quantized-mesh layer.json)
function Tiles3D() {
  const { toast } = useLive()
  const can = ['R7', 'R8'].includes(auth.user.role)
  const l = useAsync(() => api.get('/api/tiles3d'), [], 8000)
  const [f, setF] = useState({ name: '', url: '', height_offset_m: 0 })
  const [busy, run] = useBusy()
  const rows = l.data || []
  const [view, setView] = useState(null)
  const cur = rows.find((r) => r.id === view) || null
  const add = () => run(async () => {
    try { const r = await api.post('/api/tiles3d', { ...f, height_offset_m: Number(f.height_offset_m) || 0 }); toast(`${r.name} added – switch it on in any map's Layers menu`, 'ok'); setF({ name: '', url: '', height_offset_m: 0 }); l.reload(); resetTerrainSources(); setView(r.id) } catch (e) { toast(e.message, 'danger') }
  })
  const del = (r) => run(async () => { if (!confirm(`Remove ${r.name}?`)) return; try { await api.del(`/api/tiles3d/${r.id}`); l.reload(); resetTerrainSources(); if (view === r.id) setView(null) } catch (e) { toast(e.message, 'danger') } })
  return (
    <div className="split-even">
    <div className="col">
      <Card title="3D tile services" flush right={<span className="muted" style={{ fontSize: 12 }}>shown as options in every map's Layers menu (3D Tiles / Elevation model) – off until switched on</span>}>
        <Table rows={rows} rowKey={(r) => r.id} onRow={(r) => setView(r.id)} selected={cur?.id} empty="No 3D tile service yet" cols={[
          { h: 'Service', r: (r) => <><b>{r.name}</b><div className="muted" style={{ fontSize: 11 }}>{r.host}{r.rel ? ' · ' + r.rel : ''}</div></> },
          { h: 'Kind', r: (r) => <Badge v={r.kind === '3dtiles' ? 'Active' : 'Medium'}>{r.kind === '3dtiles' ? `3D Tiles ${r.version || ''}` : 'Quantized-mesh terrain'}</Badge> },
          { h: 'Where', r: (r) => r.error ? <span style={{ fontSize: 12 }}>{r.error}</span> : r.lat != null ? <span className="mono" style={{ fontSize: 12 }}>{r.lat.toFixed(4)}, {r.lon.toFixed(4)}</span> : r.georeferenced === false ? 'local coordinates' : '…' },
          { h: '', r: (r) => <div className="row" style={{ gap: 4 }}><button className="sm" onClick={(e) => { e.stopPropagation(); setView(r.id) }}>Preview</button>{can && !r.local && <button className="sm ghost" onClick={(e) => { e.stopPropagation(); del(r) }}>Remove</button>}</div> }]} />
      </Card>
      {can && <Card title="Add a 3D tile service">
        <div className="form">
          <Field label="Name"><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. Pushkar Ghat photogrammetry" /></Field>
          <Field label="Address of tileset.json or layer.json"><input value={f.url} onChange={(e) => setF({ ...f, url: e.target.value })} placeholder="https://…/tileset.json" /></Field>
          <Field label="Height correction (m)"><input type="number" value={f.height_offset_m} onChange={(e) => setF({ ...f, height_offset_m: e.target.value })} /></Field>
        </div>
        <div className="row" style={{ marginTop: 8 }}><button className="primary" disabled={busy || !f.name || !f.url} onClick={add}>Check & add</button></div>
        <p className="muted" style={{ fontSize: 12, marginTop: 8 }}>3D Tiles 1.0 / 1.1 (b3dm, i3dm, pnts, glTF; Draco and KTX2 compressed) and quantized-mesh terrain. A folder with <code>tileset.json</code> or <code>layer.json</code> inside <code>models_3d</code> of the data folder is added by itself. Tiles are fetched and cached by the portal.</p>
      </Card>}
    </div>
    <Card title={cur ? `Preview · ${cur.name}` : 'Preview'} flush>
      {cur?.kind === '3dtiles' && cur.lon != null
        ? <TwinMap key={cur.id} center={[cur.lon, cur.lat]} zoom={Math.max(15, Math.min(18.5, 17.5 - Math.log2(Math.max(cur.radius_m || 200, 50) / 200)))} pitch={60} tiles3d={[cur.id]} layers={[]} style={{ minHeight: 560 }} />
        : <div className="muted" style={{ padding: 16 }}>{cur ? (cur.kind === '3dtiles' ? 'This tileset has no position on the globe to preview.' : 'Quantized-mesh terrain: choose it under Layers → Elevation model on any map.') : 'Click Preview to see a service here. Only this preview shows it – the other maps keep Pushkaralu and show it only when switched on in their Layers menu.'}</div>}
    </Card>
    </div>
  )
}

const ROUTE_BADGE = { Department: 'OK', Public: 'Public', Survey: 'Medium', Synthetic: 'SIM' }
const routeBadge = (r) => ROUTE_BADGE[Object.keys(ROUTE_BADGE).find((k) => r.startsWith(k))] || 'Draft'

export default function DataSources() {
  const c = useAsync(() => api.get('/api/datasets'), [], 30000)
  const [tab, setTab] = useState('ds')
  const [q, setQ] = useState('')
  const d = c.data
  if (!d) return <div className="page muted">Loading…</div>
  const rows = d.datasets.filter((r) => !q || JSON.stringify(r).toLowerCase().includes(q.toLowerCase()))
  return (
    <div className="page">
      <PageHead title="Data sources & sourcing plan" tag="v2.3"
        desc={`Every dataset follows the same order: ${d.order.join(' → ')}. ${d.swap_rule}`} />
      <div className="kpis">
        <Kpi label="Datasets" value={d.datasets.length} sub="D-01 … D-23" />
        {Object.entries(d.route_counts).map(([k, v]) => <Kpi key={k} label={k} value={v} />)}
      </div>
      <Tabs value={tab} onChange={setTab} tabs={[{ id: 'ds', label: 'Datasets' }, { id: 'rs', label: 'Real vs simulated' }, { id: 'uc', label: 'Use cases & waves' }, { id: 'open', label: 'Open map data (load)' }, { id: 't3d', label: '3D tile services' }]} />
      {tab === 'open' && <OpenData />}
      {tab === 't3d' && <Tiles3D />}
      {tab === 'ds' && <Card flush title={<input placeholder="Filter…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter datasets" />}>
        <Table rows={rows} rowKey={(r) => r.id} cols={[
          { h: 'ID', r: (r) => <b>{r.id}</b> }, { h: 'Data', k: 'data' },
          { h: 'Route', r: (r) => <Badge v={routeBadge(r.route)}>{r.route}</Badge> },
          { h: 'Department', r: (r) => <span style={{ fontSize: 12 }}>{r.department}</span> },
          { h: 'Public', r: (r) => <span style={{ fontSize: 12 }}>{r.public}</span> },
          { h: 'Survey', r: (r) => <span style={{ fontSize: 12 }}>{r.survey}</span> },
          { h: 'Synthetic', r: (r) => <span style={{ fontSize: 12 }}>{r.synthetic}</span> },
          { h: 'In this build', r: (r) => <span style={{ fontSize: 12 }}>{r.in_build}{r.status_now && <div><Badge v={r.status_now.startsWith('Public') ? 'Public' : 'SIM'}>{r.status_now}</Badge></div>}</span> }]} />
      </Card>}
      {tab === 'rs' && <Card flush><Table rows={d.real_vs_sim} rowKey={(r) => r.area} cols={[{ h: 'Area', r: (r) => <b>{r.area}</b> }, { h: 'Real (at go-live)', k: 'real' },
        { h: 'Simulated in PoC', r: (r) => <><Badge v="SIM">SIM</Badge> {r.simulated}</> }, { h: 'Use cases', k: 'use_cases' }]} /></Card>}
      {tab === 'uc' && <div className="grid g2">
        <Card title="Use cases by wave" flush><Table rows={d.use_cases} rowKey={(r) => r.id} cols={[{ h: 'UC', r: (r) => <b>{r.id}</b> }, { h: 'Name', k: 'name' },
          { h: 'Wave', r: (r) => <span className="wave" style={{ marginLeft: 0 }}>{r.wave}</span> }, { h: 'Week', k: 'week' }]} /></Card>
        <Card title="Shared processes by wave"><Table rows={Object.entries(d.shared_processes).map(([w, ps]) => ({ id: w, w, ps }))}
          cols={[{ h: 'Wave', r: (r) => <b>{r.w}</b> }, { h: 'Processes', r: (r) => r.ps.join(' · ') }]} />
          <ul style={{ fontSize: 12.5 }}>{d.notes.map((n) => <li key={n} className="muted">{n}</li>)}</ul></Card>
      </div>}
    </div>
  )
}
