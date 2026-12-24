import React, { useMemo, useState } from 'react'
import TwinMap, { boundsOf } from '../../components/TwinMap'
import { api } from '../../api'
import { useAsync, useLive } from '../../store'
import { Badge, Bar, Card, Kpi, LineChart, PageHead, Table, Tabs } from '../../components/ui'
import { AOI, CLS_COLOR } from '../../mapstyle'
import { chevrons, MapLegend, n0, n1, SimTag, Spark, Workflow } from './common'
import { useNavigate } from 'react-router-dom'
import AlertDrawer from '../../components/AlertDrawer'
import { DayJump } from '../../components/SimControl'

const BUS = { 0: ['Boarding at OP', '#f1c40f'], 1: ['To IP', '#2e86de'], 2: ['At IP', '#8e44ad'], 3: ['At IP', '#8e44ad'], 4: ['Back to OP', '#16a085'], 5: ['At OP', '#f1c40f'], 6: ['Held at incident', '#e74c3c'] }
const pctColor = (p) => (p >= 100 ? CLS_COLOR.Critical : p >= 85 ? CLS_COLOR.High : p >= 70 ? CLS_COLOR.Moderate : CLS_COLOR.Normal)
const ROLE_NAME = { nh_approach: 'NH-16 (Vijayawada) approach', shuttle_main: 'APSRTC shuttle route (via J1)', shuttle_alt: 'Alternate shuttle route (J3 – J4)', walk_in: 'Pedestrian corridor IP → Gowthami riverfront', walk_out: 'Egress corridor Gowthami riverfront → IP' }
const LV = { Act: 'Critical', Watch: 'Medium', Normal: 'Low' }
const PALETTE = ['#e74c3c', '#e67e22', '#9b59b6', '#3498db', '#16a085', '#2ecc71']

export default function PocM0() {
  const { layers: L, toast, state } = useLive()
  const camOf = (id) => {
    const z = state?.zones?.[id]; const cs = Object.values(state?.cams || {}).filter((c) => c.z === id)
    if (!z && !cs.length) return null
    return { d: z?.d, n: cs.filter((c) => c.ok).length, t: cs.length, cnt: cs.reduce((a, c) => a + (c.ok ? c.n : 0), 0) }
  }
  const d = useAsync(() => api.get('/api/poc/m0'), [], 15000)
  const b = useAsync(() => api.get('/api/poc/buses'), [], 10000)
  const [sel, setSel] = useState('OP')
  const [tab, setTab] = useState('status')
  const [focus, setFocus] = useState(null)
  const [task, setTask] = useState(null)
  const nav = useNavigate()
  const sendTask = async (r) => {
    try { const t = await api.post('/api/poc/m0/act', { id: r.id }); toast(`Task sent to ${t.dept}`, 'success'); d.reload(); setTask(t.id) } catch (e) { toast(e.message, 'danger') }
  }
  const x = d.data
  const a = x?.answers
  const q1 = a?.q1
  const proj = x?.projection

  const layers = useMemo(() => {
    if (!x) return []
    const feats = x.layout.features
    const role = (r) => feats.find((f) => f.properties.role === r)
    const lines = ['nh_approach', 'shuttle_alt', 'shuttle_main', 'walk_in', 'walk_out'].map(role).filter(Boolean)
    const colorOf = { nh_approach: '#7f8c8d', shuttle_main: '#2e86de', shuttle_alt: '#85c1e9', walk_in: '#e67e22', walk_out: '#16a085' }
    const lineFc = { type: 'FeatureCollection', features: lines.map((f) => ({ ...f, properties: { ...f.properties, c: colorOf[f.properties.role], nm: ROLE_NAME[f.properties.role] } })) }
    const arrows = { type: 'FeatureCollection', features: lines.flatMap((f) => chevrons(f.geometry.coordinates, { every: f.properties.role.startsWith('walk') ? 0.2 : 0.08, size: f.properties.role.startsWith('walk') ? 0.00045 : 0.0016, props: { c: colorOf[f.properties.role] } })) }
    const polys = { type: 'FeatureCollection', features: ['op', 'ip'].map(role).filter(Boolean).map((f) => {
      const p = f.properties.role === 'op' ? q1?.op?.pct : Math.min(100, (q1?.ip?.pilgrims || 0) / 1500)
      return { ...f, properties: { ...f.properties, c: pctColor(p || 0), pct: p, id: f.properties.role === 'op' ? 'OP' : 'IP' } }
    }) }
    const pts = { type: 'FeatureCollection', features: feats.filter((f) => f.geometry.type === 'Point') }
    const zoneIds = new Set([...Object.keys(q1?.ghats || {}), ...Object.keys(q1?.holding || {})])
    const zones = L ? { type: 'FeatureCollection', features: L.zones.features.filter((f) => zoneIds.has(f.properties.id)).map((f) => {
      const id = f.properties.id
      const v = q1.ghats[id] || q1.holding[id]
      const cm = camOf(id)
      return { ...f, properties: { ...f.properties, pct: v.pct, people: v.people, cap: v.capacity, c: pctColor(v.pct), cam: cm ? `Cameras ${cm.n}/${cm.t} live · ${n0(cm.cnt)} people seen · ${cm.d != null ? cm.d.toFixed(2) : '–'} p/m² measured` : 'No camera covers this area' } }
    }) } : null
    // buses on the road at their GPS position; buses standing at the OP / IP bays spread over the bay area around the stop
    const atStop = (r, i) => { if ([1, 4, 6].includes(r[2])) return [r[0], r[1]]; const a = i * 2.39996, d = 0.00012 * Math.sqrt(i % 400); return [r[0] + d * Math.cos(a) * 1.15, r[1] + d * Math.sin(a)] }
    const buses = b.data ? { type: 'FeatureCollection', features: b.data.buses.map((r, i) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: atStop(r, i) }, properties: { s: r[2], load: r[3], c: BUS[r[2]][1] } })) } : null
    const dens = Object.fromEntries([...(q1?.walk || []), ...(q1?.egress || [])].map((c) => [c.id, c]))
    const cells = { type: 'FeatureCollection', features: feats.filter((f) => f.properties.role === 'cell').map((f) => {
      const c = dens[f.properties.id] || {}
      const dn = c.density || 0
      return { ...f, properties: { ...f.properties, dn, people: c.people, c: dn >= 3 ? CLS_COLOR.Critical : dn >= 2 ? CLS_COLOR.High : dn >= 1.2 ? CLS_COLOR.Moderate : CLS_COLOR.Normal } }
    }) }
    const click = (f) => { const id = f.properties.id || f.properties.role; setSel(id); setFocus(id) }
    const hl = focus && locate(focus)
    return [
      { id: 'poc-poly', type: 'fill', data: polys, paint: { 'fill-color': ['get', 'c'], 'fill-opacity': 0.45 }, onClick: click, tooltip: (p) => `<b>${p.name}</b><br>${p.id === 'OP' ? `${p.pct}% full` : 'Inner Parking'} · click for trend & forecast` },
      { id: 'poc-polyl', type: 'line', data: polys, paint: { 'line-color': '#222', 'line-width': 1 } },
      { id: 'poc-lines', type: 'line', data: lineFc, paint: { 'line-color': ['get', 'c'], 'line-width': ['interpolate', ['linear'], ['zoom'], 11, 2.5, 16, 6], 'line-opacity': 0.85 }, tooltip: (p) => `<b>${p.nm}</b>` },
      { id: 'poc-cells', type: 'line', data: cells, paint: { 'line-color': ['get', 'c'], 'line-width': ['interpolate', ['linear'], ['zoom'], 12, 5, 16, 12], 'line-opacity': 0.9 }, onClick: click,
        tooltip: (p) => `<b>${p.id} · ${p.name}</b><br>${n0(p.people)} people · ${p.dn} p/m² · ${p.width_m} m wide` },
      { id: 'poc-arrows', type: 'fill', data: arrows, paint: { 'fill-color': ['get', 'c'], 'fill-opacity': 0.95, 'fill-outline-color': '#fff' } },
      zones && { id: 'poc-zones', type: 'fill', data: zones, paint: { 'fill-color': ['get', 'c'], 'fill-opacity': 0.55 }, onClick: click,
        tooltip: (p) => `<b>${p.name}</b><br>${n0(p.people)} people · ${p.pct}% of safe capacity (${n0(p.cap)})<br><span style="opacity:.8">📷 ${p.cam}</span><br>click for trend & forecast` },
      buses && { id: 'poc-bus', type: 'circle', data: buses, paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 2, 15, 4.5], 'circle-color': ['get', 'c'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 0.6 },
        tooltip: (p) => `<b>APSRTC shuttle</b> · ${BUS[p.s][0]}<br>${Math.round(p.load)} on board` },
      { id: 'poc-pts', type: 'circle', data: pts, paint: { 'circle-radius': 6, 'circle-color': '#fff', 'circle-stroke-color': '#c0392b', 'circle-stroke-width': 2.5 }, tooltip: (p) => `<b>${p.name}</b>` },
      hl && { id: 'poc-hl', type: hl.geometry.type === 'Point' ? 'circle' : 'line', data: { type: 'FeatureCollection', features: [hl] },
        paint: hl.geometry.type === 'Point' ? { 'circle-radius': 14, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': '#f1c40f', 'circle-stroke-width': 4 }
          : { 'line-color': '#f1c40f', 'line-width': ['interpolate', ['linear'], ['zoom'], 12, 4, 16, 9], 'line-opacity': 0.95 } },
    ].filter(Boolean)
  }, [x, L, b.data, focus])

  /** Map feature for a row id: OP / IP / shuttle boarding, walking cells, holding areas and ghats, NH link. */
  function locate(id) {
    if (!x) return null
    const feats = x.layout.features
    const byRole = (r) => feats.find((f) => f.properties.role === r)
    if (id === 'OP' || id === 'SHUTTLE') return byRole('op')
    if (id === 'IP') return byRole('ip')
    if (id === 'NH') return byRole('nh_approach')
    const cell = feats.find((f) => f.properties.role === 'cell' && f.properties.id === id)
    if (cell) return cell
    if (feats.some((f) => f.properties.role === id)) return byRole(id)
    return L?.zones?.features.find((f) => f.properties.id === id) || null
  }
  const go = (id) => { setSel(id); setFocus(id) }

  const fit = useMemo(() => {
    if (!x) return null
    const f = focus && locate(focus)
    if (f) {
      if (f.geometry.type === 'Point') { const [lo, la] = f.geometry.coordinates; return [[lo - 0.004, la - 0.003], [lo + 0.004, la + 0.003]] }
      // keep the roads and walkways around the place in view, so the flow into and out of it stays visible
      const [[x0, y0], [x1, y1]] = boundsOf({ type: 'FeatureCollection', features: [f] })
      const px = Math.max((x1 - x0) * 0.8, 0.005), py = Math.max((y1 - y0) * 0.8, 0.004)
      return [[x0 - px, y0 - py], [x1 + px, y1 + py]]
    }
    return boundsOf({ type: 'FeatureCollection', features: x.layout.features.filter((f) => !['gangapur', 'river', 'cell'].includes(f.properties.role)) })
  }, [!!x, focus, !!L])

  if (!x) return <div className="page"><PageHead title="M0 · Baseline Snanam Day" tag="POC" desc="Loading the corridor model…" /></div>

  const hist = x.trend || []
  const selName = sel === 'OP' ? 'Outer Parking' : sel === 'IP' ? 'Inner Parking' : (proj?.fill || []).find((r) => r.id === sel)?.name || L?.zones?.features.find((f) => f.properties.id === sel)?.properties.name || sel
  const projKey = sel === 'IP' ? null : sel
  const fillRow = (proj?.fill || []).find((r) => r.id === sel)
  const walkMin = a.q2.legs.find((l) => l.leg.startsWith('Walk'))?.minutes
  const ghTot = Object.values(q1.ghats).reduce((s, g) => s + g.people, 0)
  const hoTot = Object.values(q1.holding).reduce((s, g) => s + g.people, 0)

  const bn = a.bottlenecks || []
  const nLv = (l) => bn.filter((r) => r.level === l).length
  const todo = bn.find((r) => r.level !== 'Normal' && !r.task)
  const open = bn.filter((r) => r.task)
  const nx = (a.q3 || [])[0]
  const wf = [
    { k: 'DETECT', x: 'Cameras, parking counts and shuttle GPS are read every 30 seconds. Any road, gate or walkway that is getting too full is flagged here.', value: `${nLv('Act')} act · ${nLv('Watch')} watch`, sub: bn[0] ? `highest load: ${bn[0].name} ${Math.round(bn[0].score * 100)}%` : '', state: 'done',
      action: { label: 'Bottlenecks', x: 'Opens the list of crowded spots, worst first, and zooms the map to the worst one.', onClick: () => { setTab('bottle'); bn[0] && go(bn[0].id) } } },
    { k: 'CONNECT', x: 'Links every stage of the pilgrim journey – highway, Outer parking, shuttle, Inner parking, walk to the ghat – so a jam in one place shows its effect on the next.', value: `${Math.round(a.q2.total_min)} min NH → ghat`, sub: `OP ${q1.op.pct}% · IP ${n0(q1.ip.pilgrims)} · ${n0(q1.op.pilgrims_waiting)} waiting to board`, state: 'done' },
    { k: 'FORESEE', x: 'Looks 3 hours ahead and tells you which place will fill up first and when.', value: nx ? `${nx.name}` : 'nothing fills in 3 h', sub: nx ? (nx.min_to_100 != null ? `full in ${nx.min_to_100} min` : nx.min_to_90 != null ? `90% in ${nx.min_to_90} min` : `peak ${nx.peak_pct}%`) : '', state: 'done',
      action: nx ? { label: 'Show on map', x: 'Zooms the map to the place that will fill up first.', onClick: () => go(nx.id) } : null },
    { k: 'AI ENGINE', x: 'The model that moves vehicles and pilgrims along the corridor and predicts the next 3 hours. It re-runs every 30 seconds.', value: 'Corridor chain model', sub: 'updates every 30 s · 3-h projection', state: 'done', action: { label: 'Model cards', x: 'Opens a plain description of the model: what it assumes and how it was checked.', onClick: () => nav('/poc/registers') } },
    { k: 'ENABLE', x: 'The next thing to do, and which department should do it.', value: todo ? todo.name : 'No action pending', sub: todo ? todo.action : 'every bottleneck within limits or tasked', state: todo ? 'now' : 'done', who: todo?.dept,
      action: todo ? { label: `Send task to ${todo.dept}`, x: todo ? `Sends a task to ${todo.dept}: ${todo.action}. They get it on their phone and must accept it.` : '', do: 'Task sent. The department sees it on their phone; its status shows under ACT.', onClick: () => { go(todo.id); sendTask(todo) } } : null },
    { k: 'ACT', x: 'Tasks that have been sent and whether the department has accepted or finished them.', value: `${open.length} task${open.length === 1 ? '' : 's'} open`, sub: open.map((r) => `${r.task.id} ${r.task.status}`).slice(0, 2).join(' · ') || 'none', state: !todo && open.length ? 'now' : open.length ? 'done' : 'todo',
      action: open.length ? { label: 'Open task', x: 'Shows the task, who has it and its status.', onClick: () => setTask(open[0].task.id) } : null },
  ]
  return (
    <div className="page">
      <PageHead title="M0 · Baseline Snanam Day" tag="NH-16 (Vijayawada) → Gowthami riverfront" actions={<>{focus && <button className="btn sm" onClick={() => setFocus(null)} data-explain="Zooms the map back out to the whole route, from the highway to the ghats.">Whole corridor</button>}<SimTag /></>} />
      <div className="card" style={{ padding: '8px 12px', marginBottom: 10 }}><DayJump compact /></div>
      <div className="kpis">
        <Kpi x="Everyone now somewhere between the highway and the ghats – in vehicles, parking, shuttles or walking." label="Pilgrims in the chain" value={n0(q1.in_system)} sub={`${n0(q1.nh.vehicles)} vehicles on the NH link`} />
        <Kpi x="How full the Outer parking is. Above 85% the next vehicles should be held or sent to another lot." label="Outer Parking" value={`${q1.op.pct}%`} color={pctColor(q1.op.pct)} sub={`${n0(q1.op.total)} vehicles · ${n0(q1.op.ecs)} / ${n0(q1.op.capacity_ecs)} ECS`} />
        <Kpi x="APSRTC buses now running between Outer and Inner parking, and how many pilgrims are on board." label="Shuttles on the road" value={n0(q1.shuttle.to_ip + q1.shuttle.to_op)} sub={`${n0(q1.shuttle.pilgrims_on_board)} on board · ${q1.shuttle.held_j1} held at incident`} />
        <Kpi x="Pilgrims dropped at Inner parking, and those waiting for a bus back." label="Inner Parking" value={n0(q1.ip.pilgrims)} sub={`${n0(q1.ip.waiting_return)} waiting to return`} />
        <Kpi x="People waiting in holding areas before they are let on to the ghats, and how full each area is." label="Holding areas" value={n0(hoTot)} sub={Object.entries(q1.holding).map(([k, v]) => `${k} ${v.pct}%`).join(' · ')} />
        <Kpi x="People on the ghats now. The density figures are people per square metre, measured by the cameras." label="On the ghats" value={n0(ghTot)} sub={Object.values(q1.ghats).map((g) => `${g.density} p/m²`).join(' · ')} />
        <Kpi x="How long a pilgrim takes from the highway to the ghat right now, including parking, waiting for a bus and walking." label="NH → ghat, door to door" value={a.q2.stopped ? 'Held' : `${Math.round(a.q2.total_min)} min`} color={a.q2.stopped ? 'var(--high)' : undefined}
          sub={a.q2.stopped ? `holding releases stopped (${a.q2.stopped}) · ${Math.round(a.q2.total_min)} min without the hold` : `walking ${Math.round(walkMin)} min`} />
      </div>
      <Workflow steps={wf} />
      <div className="split-poc">
        <div className="col">
          <TwinMap center={AOI.POC.center} zoom={AOI.POC.zoom} fit={fit} layers={layers} style={{ minHeight: 560 }}>
            <MapLegend id="m0" title="Circulation" pos="tl">
              {[['#7f8c8d', 'NH approach'], ['#2e86de', 'Shuttle OP → IP (via J1)'], ['#85c1e9', 'Alternate shuttle route'], ['#e67e22', 'Walking in (IP → ghats)'], ['#16a085', 'Walking out']].map(([c, l]) => <div className="item" key={l}><span className="sw" style={{ background: c }} />{l}</div>)}
              <div className="item"><span className="dot" style={{ background: '#2e86de' }} />bus to IP <span className="dot" style={{ background: '#16a085', marginLeft: 6 }} />back <span className="dot" style={{ background: '#e74c3c', marginLeft: 6 }} />held</div>
              <div className="item"><span className="dot" style={{ background: '#f1c40f' }} />boarding at OP <span className="dot" style={{ background: '#8e44ad', marginLeft: 6 }} />at IP</div>
              <div className="item"><span className="sw" style={{ background: CLS_COLOR.High, height: 6 }} />walking cell (density)</div>
              <div className="item hint">Fill: <span className="dot" style={{ background: CLS_COLOR.Normal }} />&lt;70% <span className="dot" style={{ background: CLS_COLOR.Moderate }} />70–85 <span className="dot" style={{ background: CLS_COLOR.High }} />85–100 <span className="dot" style={{ background: CLS_COLOR.Critical }} />full</div>
            </MapLegend>
          </TwinMap>
          <Card title={`${selName} – last hours and next 3 h`}>
            {projKey && proj ? <LineChart height={190} yFormat={(v) => `${v}%`} hlines={[{ y: 85, color: '#e67e22', label: 'alert' }, { y: 100, color: '#e74c3c', label: 'full' }]}
              xFormat={(m) => (m <= 0 ? `${m} min` : `+${m} min`)} vline={0}
              series={[
                { name: 'Observed', color: '#2e86de', points: sel === 'OP' ? hist.slice(-120).map((h, i, arr) => [-(arr.length - 1 - i) * 0.5, h.op_pct]) : [] },
                { name: 'Forecast (corridor model)', color: '#e67e22', dash: true, points: [[0, fillRow?.now_pct ?? 0], ...proj.series.map((r) => [r.min, r[projKey]]).filter((p) => p[1] != null)] }]} />
              : <LineChart height={190} xFormat={(m) => `${m} min`} series={[{ name: 'Pilgrims at IP', color: '#8e44ad', points: hist.slice(-120).map((h, i, arr) => [-(arr.length - 1 - i) * 0.5, h.ip]) }]} />}
            {fillRow && <div className="hint">Now {fillRow.now_pct}% · peak in 3 h {fillRow.peak_pct}% · 90% {fillRow.min_to_90 != null ? `in ${fillRow.min_to_90} min` : 'not reached'} · full {fillRow.min_to_100 != null ? `in ${fillRow.min_to_100} min` : 'not reached'}</div>}
          </Card>
        </div>
        <div className="col">
          <Tabs value={tab} onChange={setTab} tabs={[{ id: 'status', label: 'Live status', x: 'Numbers for every stage right now: vehicles, buses, pilgrims and camera density.' }, { id: 'bottle', label: 'Bottlenecks', x: 'Crowded spots ranked worst first, with the action to take and a button to send it.' }, { id: 'fill', label: 'Time to fill', x: 'For each place, when it will reach 90% and 100% in the next 3 hours.' }, { id: 'routes', label: 'Walking routes', x: 'Each stretch of the walking route: how many people are on it and how crowded it is.' }]} />
          {tab === 'status' && <>
            <Card title="Vehicles and pilgrims by node" flush>
            <div className="hint" style={{ padding: '0 12px 6px' }}>Click a row to see it on the map and its 3-hour forecast. Camera density = people counted ÷ ground the cameras see.</div>
              <Table selected={focus} rowKey={(r) => r.id} onRow={(r) => go(r.id)} rows={[
                { id: 'NH', k: 'NH-16 (Vijayawada) link', v: `${n0(q1.nh.vehicles)} vehicles`, s: q1.nh.queue_km ? `${q1.nh.queue_km} km queue` : 'flowing' },
                { id: 'OP', k: 'Outer Parking', v: `${n0(q1.op.total)} vehicles (${q1.op.pct}%)`, s: Object.entries(q1.op.vehicles).map(([t, n]) => `${t} ${n0(n)}`).join(' · ') },
                { id: 'SHUTTLE', k: 'Shuttle boarding queue at OP', v: `${n0(q1.op.pilgrims_waiting)} pilgrims`, s: `${q1.shuttle.loading_op} buses loading` },
                { id: 'IP', k: 'Inner Parking', v: `${n0(q1.ip.pilgrims)} pilgrims`, s: `${q1.ip.buses} buses at IP` },
                ...Object.entries(q1.holding).map(([id, h]) => ({ id, k: L?.zones?.features.find((f) => f.properties.id === id)?.properties.name || id, v: `${n0(h.people)} pilgrims`, s: `${h.pct}% of ${n0(h.capacity)}`, cam: camOf(id) })),
                ...Object.entries(q1.ghats).map(([id, g]) => ({ id, k: L?.zones?.features.find((f) => f.properties.id === id)?.properties.name || id, v: `${n0(g.people)} pilgrims`, s: `${g.density} p/m² · ${g.pct}% of safe`, cam: camOf(id) })),
              ]} cols={[{ h: 'Node', r: (r) => <b>{r.k}</b> }, { h: 'Now', r: (r) => r.v }, { h: '', r: (r) => <span className="muted">{r.s}</span> },
                { h: 'Camera density', r: (r) => (r.cam ? <span data-explain={`Measured by ${r.cam.n} of ${r.cam.t} cameras: people counted ÷ ground each camera sees, averaged over the area.`}><b>{r.cam.d != null ? r.cam.d.toFixed(2) : '–'}</b> <span className="muted">p/m² · {r.cam.n}/{r.cam.t} cams</span></span> : <span className="muted">—</span>) }]} />
            </Card>
            <Card title="Travel time and queues">
              <Table rows={a.q2.legs} rowKey={(r) => r.leg} cols={[{ h: 'Leg', r: (r) => r.leg }, { h: 'Minutes', r: (r) => <b>{n1(r.minutes)}</b> }, { h: '', r: (r) => <span className="muted">{r.note}</span> }]} />
              <div className="row" style={{ gap: 8, marginTop: 8, flexWrap: 'wrap' }}>{a.q2.queues.map((q) => <span key={q.where} className="chip"><b>{q.where}</b>: {q.size}{q.wait_min ? ` · ${q.wait_min} min` : ''}</span>)}</div>
            </Card>
            <Card title="Next to fill" flush>
              <Table rows={a.q3.slice(0, 6)} rowKey={(r) => r.id} selected={focus} onRow={(r) => go(r.id)} cols={[{ h: 'Zone / route', r: (r) => r.name }, { h: 'Now', r: (r) => `${r.now_pct}%` }, { h: 'Peak (3 h)', r: (r) => <b style={{ color: pctColor(r.peak_pct) }}>{r.peak_pct}%</b> },
                { h: '90% in', r: (r) => (r.min_to_90 != null ? `${r.min_to_90} min` : '—') }, { h: 'Full in', r: (r) => (r.min_to_100 != null ? <b style={{ color: 'var(--critical)' }}>{r.min_to_100} min</b> : '—') }]} />
            </Card>
            <Card title="Service capacity vs demand" flush>
              <Table rows={a.q4} rowKey={(r) => r.service} cols={[{ h: 'Service', r: (r) => r.service }, { h: 'Can carry / h', r: (r) => n0(r.supply_ph) }, { h: 'Needed / h', r: (r) => n0(r.demand_ph) },
                { h: '', r: (r) => <><Bar pct={Math.min(100, r.demand_ph / Math.max(r.supply_ph, 1) * 100)} color={r.ok ? CLS_COLOR.Normal : CLS_COLOR.Critical} /></> }, { h: 'Keeping pace', r: (r) => (r.ok ? <Badge v="Low">yes</Badge> : <Badge v="Critical">no – {r.dept}</Badge>) }]} />
            </Card>
            <Card title="Actions by department">
              {a.q5.length ? a.q5.map((r) => <div key={r.id || r.alert} className="row" style={{ gap: 8, padding: '4px 0', borderBottom: '1px solid var(--line)' }}><Badge v="High">{r.dept}</Badge><span>{r.alert}</span><span className="muted right">{r.status}</span></div>)
                : <div className="muted">None open</div>}
            </Card>
          </>}
          {tab === 'bottle' && <Card title="Bottlenecks – ranked" flush right={<span className="row" style={{ gap: 6, fontSize: 12 }}>{['Act', 'Watch', 'Normal'].map((l) => <Badge key={l} v={LV[l]}>{l} {a.bottlenecks.filter((r) => r.level === l).length}</Badge>)}</span>}>
            <Table rows={a.bottlenecks} rowKey={(r) => r.id} selected={focus} onRow={(r) => go(r.id)} cols={[{ h: '#', r: (r) => r.rank },
              { h: 'Where', r: (r) => <><b>{r.name}</b><div className="muted" style={{ fontSize: 11 }}>{r.kind} · {r.capacity}</div></> },
              { h: <span title="Now against safe capacity; the higher of now and the 3-hour peak counts">Load</span>, r: (r) => <div style={{ minWidth: 92 }}><Bar pct={Math.min(100, r.score * 100)} color={pctColor(r.score * 100)} /><div style={{ fontSize: 11 }}>{r.now} · <b>{Math.round(r.score * 100)}%</b></div></div> },
              { h: 'Full in', r: (r) => (r.full_in_min != null ? <b style={{ color: 'var(--critical)' }}>{Math.round(r.full_in_min)} min</b> : r.to90_min != null ? <span>90% in {Math.round(r.to90_min)} min</span> : <span className="muted">not in 3 h</span>) },
              { h: 'Action', r: (r) => <><Badge v={LV[r.level]}>{r.level}</Badge><div style={{ fontSize: 12, marginTop: 3, maxWidth: 260 }}>{r.action}</div></> },
              { h: 'Department', r: (r) => <div style={{ minWidth: 120 }} onClick={(e) => e.stopPropagation()}>
                  <div className="muted" style={{ fontSize: 12 }}>{r.dept}</div>
                  {r.task ? <button className="sm" onClick={() => setTask(r.task.id)} data-explain="Shows the task already sent for this spot and its status.">Task {r.task.id} · {r.task.status}</button>
                    : r.level !== 'Normal' ? <button className="sm primary" onClick={() => sendTask(r)} data-explain={`Sends “${r.action}” to ${r.dept}. They get it on their phone and must accept it.`} data-explain-do="Task sent – its status now shows in this row.">Send task</button> : null}
                </div> }]} />
          </Card>}
          {tab === 'fill' && <Card title="Time to fill – next 3 hours" flush>
            <Table rows={proj?.fill || []} rowKey={(r) => r.id} selected={focus} onRow={(r) => go(r.id)} cols={[{ h: 'Zone / route', r: (r) => r.name }, { h: 'Now', r: (r) => `${r.now_pct}%` },
              { h: 'Next 3 h', r: (r) => <Spark values={(proj.series || []).map((s) => s[r.id] || 0)} color={pctColor(r.peak_pct)} max={Math.max(100, r.peak_pct)} /> },
              { h: '90% in', r: (r) => (r.min_to_90 != null ? `${r.min_to_90} min` : '—') }, { h: 'Full in', r: (r) => (r.min_to_100 != null ? `${r.min_to_100} min` : '—') }]} />
          </Card>}
          {tab === 'routes' && <Card title="Walking route – safe capacity per cell" flush>
            <Table rows={[...q1.walk, ...q1.egress]} rowKey={(r) => r.id} selected={focus} onRow={(r) => go(r.id)} cols={[{ h: 'Cell', r: (r) => <><b>{r.id}</b> {r.name}</> }, { h: 'Width × length', r: (r) => `${r.width_m} × ${r.length_m} m` },
              { h: 'People', r: (r) => n0(r.people) }, { h: 'p/m²', r: (r) => <b style={{ color: r.density >= 3 ? CLS_COLOR.Critical : r.density >= 2 ? CLS_COLOR.High : undefined }}>{r.density}</b> },
              { h: 'Speed', r: (r) => (r.speed_ms != null ? `${r.speed_ms} m/s` : '—') }, { h: 'Flow / capacity', r: (r) => (r.flow_ppm != null ? `${n0(r.flow_ppm)} / ${n0(r.capacity_ppm)} per min` : `cap ${n0(r.capacity_ppm)}/min`) }]} />
          </Card>}
        </div>
      </div>
      {task && <AlertDrawer id={task} onClose={() => setTask(null)} />}
    </div>
  )
}
