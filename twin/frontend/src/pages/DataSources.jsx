import Icon from '../components/Icon'
import React, { useState } from 'react'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Kpi, PageHead, Table, Tabs, useBusy } from '../components/ui'
import { resetRealBuildings, setMapPrefs } from '../components/TwinMap'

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
      <Tabs value={tab} onChange={setTab} tabs={[{ id: 'ds', label: 'Datasets' }, { id: 'rs', label: 'Real vs simulated' }, { id: 'uc', label: 'Use cases & waves' }, { id: 'open', label: 'Open map data (load)' }]} />
      {tab === 'open' && <OpenData />}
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
