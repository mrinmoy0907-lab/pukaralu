import React, { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import TwinMap, { boundsOf } from '../../components/TwinMap'
import { api } from '../../api'
import { useAsync, useLive } from '../../store'
import { Badge, Card, LineChart, PageHead, Table, useBusy } from '../../components/ui'
import { MapLegend, n0, SimTag, tmin, tax, Tornado } from './common'

const ARM_C = { S: '#e74c3c', N: '#2e86de', E: '#e67e22', W: '#9b59b6' }
const J1 = { center: [81.7900, 16.9900], zoom: 14.2 }
const R = 6371000
const SIGNAL_ONLY = ['P2', 'P3']
const dist = ([a, b], [c, d]) => { const k = Math.PI / 180; return R * Math.hypot((c - a) * k * Math.cos(((b + d) / 2) * k), (d - b) * k) }
/** Part of a lon/lat line between chainages s0 and s1 (metres from its start). */
function cut(coords, s0, s1) {
  const out = []
  let acc = 0
  for (let i = 1; i < coords.length; i++) {
    const p = coords[i - 1], q = coords[i], L = dist(p, q)
    const a = Math.max(s0, acc), b = Math.min(s1, acc + L)
    if (b > a && L > 0) {
      const at = (s) => [p[0] + (q[0] - p[0]) * ((s - acc) / L), p[1] + (q[1] - p[1]) * ((s - acc) / L)]
      if (!out.length) out.push(at(a))
      out.push(at(b))
    }
    acc += L
  }
  return out
}

/** Junction schematic: four arms, lanes, blocked lanes, queue length on each arm. */
function Junction({ row, arms, inc, link, label = 'J1' }) {
  const S = 340, c = S / 2, lw = 9
  const scale = (m) => Math.min(c - 30, (m / Math.max(link, 400)) * (c - 30))
  const dirs = { S: [0, 1], N: [0, -1], E: [1, 0], W: [-1, 0] }
  return (
    <svg viewBox={`0 0 ${S} ${S}`} width="100%" style={{ maxHeight: 340 }} role="img" aria-label="Incident site schematic">
      <rect x="0" y="0" width={S} height={S} fill="var(--panel-2)" rx="10" />
      {Object.entries(arms).map(([a, spec]) => {
        const [dx, dy] = dirs[a]
        const n = spec.lanes
        const w = n * lw * 2 + 6
        const horiz = dx !== 0
        const x = horiz ? (dx > 0 ? c + 22 : 0) : c - w / 2
        const y = horiz ? c - w / 2 : (dy > 0 ? c + 22 : 0)
        const len = c - 22
        const q = row ? row[a + '_m'] : 0
        const ql = scale(q)
        const lost = row && a === inc.arm ? row.lanes_lost : 0
        // approach lanes are on the right-hand half of each road (driving on the left: approach is left of centre line, seen from the junction)
        const ax = horiz ? (dx > 0 ? c + 22 : len - ql) : c - w / 2 + 3
        const ay = horiz ? c + 3 : (dy > 0 ? c + 22 : len - ql)
        return (
          <g key={a}>
            <rect x={x} y={y} width={horiz ? len : w} height={horiz ? w : len} fill="#5d6d7e" />
            <line x1={horiz ? x : c} y1={horiz ? c : y} x2={horiz ? x + len : c} y2={horiz ? c : y + len} stroke="#f7dc6f" strokeWidth="1.5" strokeDasharray="6 5" />
            {ql > 1 && <rect x={horiz ? ax : ax} y={horiz ? ay : ay} width={horiz ? ql : n * lw - 2} height={horiz ? n * lw - 2 : ql} fill={ARM_C[a]} opacity="0.75" />}
            {lost > 0 && Array.from({ length: lost }).map((_, i) => {
              const bx = horiz ? (dx > 0 ? c + 26 : len - 34) : c - w / 2 + 3 + i * lw
              const by = horiz ? c + 3 + i * lw : (dy > 0 ? c + 26 : len - 34)
              return <g key={i}><rect x={bx} y={by} width={horiz ? 28 : lw - 1} height={horiz ? lw - 1 : 28} fill="#f1c40f" stroke="#111" /><text x={bx + (horiz ? 14 : 4)} y={by + (horiz ? 7 : 16)} fontSize="7" textAnchor="middle">✕</text></g>
            })}
            <text x={horiz ? (dx > 0 ? S - 6 : 6) : c + w / 2 + 4} y={horiz ? c - w / 2 - 5 : (dy > 0 ? S - 8 : 14)} fontSize="11" fontWeight="600" fill="var(--text)" textAnchor={horiz ? (dx > 0 ? 'end' : 'start') : 'start'}>
              {a} · {n0(q)} m
            </text>
          </g>
        )
      })}
      <rect x={c - 22} y={c - 22} width="44" height="44" fill="#4a5662" />
      <text x={c} y={c + 4} fontSize="12" fill="#fff" textAnchor="middle" fontWeight="700">{label}</text>
    </svg>
  )
}

const GUIDE = [
  ['1', 'What happened', 'Pick the incident type and where it is'],
  ['2', 'If we do nothing', 'See how far the bus queue will grow'],
  ['3', 'Apply the plan', 'One click orders the recommended steps'],
  ['4', 'Track & close', 'Watch the road clear, then close'],
]

/** Four-step guide strip shown on top of the M2 screen. */
function Steps({ at }) {
  return (
    <div className="m2-steps" role="list">
      {GUIDE.map(([n, t, s], i) => (
        <div key={n} role="listitem" className={`m2-step ${i < at ? 'done' : i === at ? 'now' : 'todo'}`} data-explain={s} data-explain-title={`Step ${n} · ${t}`}>
          <span className="m2-n">{i < at ? '✓' : n}</span>
          <div><b>{t}</b><div className="muted">{s}</div></div>
        </div>
      ))}
    </div>
  )
}

const fmtM = (v) => (v == null ? '—' : v >= 1000 ? `${(v / 1000).toFixed(1)} km` : `${Math.round(v)} m`)

export default function PocM2() {
  const { toast } = useLive()
  const d = useAsync(() => api.get('/api/poc/m2'), [], 10000)
  const lay = useAsync(() => api.get('/api/poc/layout'), [])
  const bus = useAsync(() => api.get('/api/poc/buses'), [], 10000)
  const [busy, run] = useBusy()
  const [typ, setTyp] = useState('breakdown')
  const [sens, setSens] = useState(null)
  const [at, setAt] = useState(null)
  const [adv, setAdv] = useState(false)
  const [pick, setPick] = useState(null)   // {lon, lat, source, bus, site}
  const [hoverD, setHoverD] = useState(null)
  const nav = useNavigate()
  const x = d.data
  const act = async (fn, ok) => { try { const r = await run(fn); d.setData(r); ok && toast(ok, 'success') } catch (e) { toast(e.message, 'danger') } }
  const m = x?.model
  const now = x?.now_rel || 0
  const tShow = at ?? Math.max(0, Math.round(now))
  const row = m ? m.series.reduce((b, r) => (Math.abs(r.t - tShow) < Math.abs(b.t - tShow) ? r : b), m.series[0]) : null
  const site = x?.active ? x.inc.site : pick?.site
  const signal = x?.active ? x.inc.signal !== false : true

  const choose = async (lon, lat, source = 'map', busId = null) => {
    try { const st = await api.get(`/api/poc/m2/site?lon=${lon}&lat=${lat}`); setPick({ lon, lat, source, bus: busId, site: st }) } catch (e) { toast(e.message, 'warning') }
  }
  const fromGps = () => {
    const rows = (bus.data?.buses || []).filter((r) => r[2] === 1 && r[4] === 0)
    if (!rows.length) { toast('No shuttle on the main route right now', 'warning'); return }
    const r = rows[Math.floor(Math.random() * rows.length)]
    choose(r[0], r[1], 'AVL', r[5])
  }

  const layers = useMemo(() => {
    if (!lay.data) return []
    const f = lay.data.features
    const main = f.find((q) => q.properties.role === 'shuttle_main')
    const dets = x?.active ? x.detours || [] : []
    const lines = { type: 'FeatureCollection', features: f.filter((q) => ['nh_approach', 'shuttle_main', ...(dets.length ? [] : ['shuttle_alt'])].includes(q.properties.role)) }
    const pts = { type: 'FeatureCollection', features: f.filter((q) => /^j\d/.test(q.properties.role)).map((q) => ({ ...q, properties: { ...q.properties, c: q.properties.role === site?.junction && x?.active ? '#e74c3c' : q.properties.role === 'j4' && m?.j4_extra_pcu_h ? '#e67e22' : '#fff' } })) }
    const polys = { type: 'FeatureCollection', features: f.filter((q) => ['op', 'ip'].includes(q.properties.role)) }
    const buses = bus.data ? { type: 'FeatureCollection', features: bus.data.buses.filter((r) => r[4] === 0 && [1, 4, 6].includes(r[2])).map((r) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [r[0], r[1]] },
      properties: { id: r[5], s: r[2], load: Math.round(r[3]), c: r[2] === 6 ? '#e74c3c' : r[2] === 1 ? '#2e86de' : '#16a085' } })) } : null
    let queue = null, tail = null
    if (x?.active && main && site && row) {
      const q = cut(main.geometry.coordinates, Math.max(0, site.s_m - row.S_m), site.s_m)
      if (q.length > 1) queue = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'LineString', coordinates: q }, properties: { m: Math.round(row.S_m) } }] }
      if (q.length > 1) tail = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: q[0] }, properties: { m: Math.round(row.S_m) } }] }
    }
    const chosen = x?.detour
    const detFC = dets.length ? { type: 'FeatureCollection', features: dets.map((d) => ({ type: 'Feature', geometry: d.geometry,
      properties: { id: d.id, label: d.label, c: d.color, on: chosen === d.id ? 1 : 0, hl: hoverD === d.id ? 1 : 0, dim: chosen && chosen !== d.id ? 1 : 0, km: (d.length_m / 1000).toFixed(1), xm: d.extra_min, suits: d.suits } })) } : null
    const detPts = dets.length ? { type: 'FeatureCollection', features: dets.flatMap((d) => (chosen && chosen !== d.id ? [] : [
      { type: 'Feature', geometry: { type: 'Point', coordinates: [d.divert.lon, d.divert.lat] }, properties: { k: 'Leave the NH here', name: d.divert.name, t: 'D', c: '#2ecc71' } },
      { type: 'Feature', geometry: { type: 'Point', coordinates: [d.rejoin.lon, d.rejoin.lat] }, properties: { k: 'Back on the NH here', name: d.rejoin.name, t: 'R', c: '#c084fc' } }])) } : null
    const mk = site ? { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [site.lon, site.lat] }, properties: { name: site.name } }] } : null
    return [
      { id: 'm2-poly', type: 'fill', data: polys, paint: { 'fill-color': '#2e86de', 'fill-opacity': 0.25 }, tooltip: (p) => `<b>${p.name}</b><br>${/OP|Outer/i.test(p.name) ? 'Pilgrims park here and board the shuttle' : 'Shuttle drops pilgrims here'}` },
      { id: 'm2-lines', type: 'line', data: lines, paint: { 'line-color': ['match', ['get', 'role'], 'shuttle_alt', '#85c1e9', 'nh_approach', '#7f8c8d', '#2e86de'], 'line-width': 4 },
        tooltip: (p) => `<b>${p.name}</b><br>${p.role === 'shuttle_alt' ? 'Alternate route – buses can be sent this way' : p.role === 'shuttle_main' ? (x?.active ? 'Main shuttle route' : 'Click to mark an incident here') : 'Highway approach'}` },
      detFC && { id: 'm2-det', type: 'line', data: detFC, filter: ['!=', ['get', 'on'], 1], paint: { 'line-color': ['get', 'c'], 'line-width': ['case', ['==', ['get', 'hl'], 1], 7, 4.5],
        'line-opacity': ['case', ['==', ['get', 'dim'], 1], 0.3, 0.95], 'line-dasharray': [2, 1.2] },
        onClick: (q) => setHoverD(q.properties.id),
        tooltip: (p) => `<b>Detour ${p.label}</b> · ${p.km} km · +${p.xm} min<br>${p.suits}` },
      detFC && { id: 'm2-det-on', type: 'line', data: detFC, filter: ['==', ['get', 'on'], 1], paint: { 'line-color': ['get', 'c'], 'line-width': 7, 'line-opacity': 0.95 },
        tooltip: (p) => `<b>Detour ${p.label}</b> · ${p.km} km · +${p.xm} min<br>${p.suits}${p.on ? '<br><b>Traffic is diverted this way</b>' : ''}` },
      detPts && { id: 'm2-detpt', type: 'circle', data: detPts, paint: { 'circle-radius': 8, 'circle-color': ['get', 'c'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 2.5 },
        tooltip: (p) => `<b>${p.k}</b><br>${p.name}` },
      queue && { id: 'm2-queue', type: 'line', data: queue, paint: { 'line-color': '#e74c3c', 'line-width': ['interpolate', ['linear'], ['zoom'], 11, 5, 16, 12], 'line-opacity': 0.85 }, tooltip: (p) => `<b>Buses stuck behind the incident</b><br>${Number(p.m).toLocaleString('en-IN')} m of queue` },
      tail && { id: 'm2-tail', type: 'circle', data: tail, paint: { 'circle-radius': 8, 'circle-color': '#fff', 'circle-stroke-color': '#e74c3c', 'circle-stroke-width': 4 },
        tooltip: (p) => `<b>Back of the queue</b><br>${Number(p.m).toLocaleString('en-IN')} m behind the incident` },
      buses && { id: 'm2-bus', type: 'circle', data: buses, paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 2.5, 15, 5], 'circle-color': ['get', 'c'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 0.8 },
        onClick: x?.active ? undefined : (q) => choose(q.geometry.coordinates[0], q.geometry.coordinates[1], 'AVL', q.properties.id),
        tooltip: (p) => `<b>${p.id}</b> · APSRTC shuttle<br>${p.load} pilgrims on board${x?.active ? '' : '<br><i>Click: this bus has broken down</i>'}` },
      { id: 'm2-j', type: 'circle', data: pts, paint: { 'circle-radius': 7, 'circle-color': ['get', 'c'], 'circle-stroke-color': '#111', 'circle-stroke-width': 2 }, tooltip: (p) => `<b>${p.name}</b><br>Junction on the shuttle route` },
      mk && { id: 'm2-site', type: 'circle', data: mk, paint: { 'circle-radius': 11, 'circle-color': '#f1c40f', 'circle-stroke-color': '#c0392b', 'circle-stroke-width': 4 }, tooltip: (p) => `<b>Incident here</b><br>${p.name}` },
    ].filter(Boolean)
  }, [lay.data, bus.data, x?.active, m?.j4_extra_pcu_h, site?.lon, site?.lat, row?.S_m, x?.detours, x?.detour, hoverD])

  const fit = useMemo(() => (lay.data ? boundsOf({ type: 'FeatureCollection', features: lay.data.features.filter((q) => ['op', 'ip', 'shuttle_main'].includes(q.properties.role)) }) : null), [!!lay.data])
  const siteFly = useMemo(() => (site ? { center: [site.lon, site.lat], zoom: 14.2 } : null), [site?.lon, site?.lat])

  if (!x) return <div className="page"><PageHead title="Shuttle Incident" tag="APSRTC shuttle · Outer parking → Inner parking" /></div>

  /* ---------- Step 1: what happened ---------- */
  if (!x.active) {
    const startBody = { type: typ, arm: 'S', ...(pick ? { lon: pick.lon, lat: pick.lat, source: pick.source, bus: pick.bus } : {}) }
    return (
      <div className="page">
        <PageHead title="Shuttle Incident" tag="APSRTC shuttle · Outer parking → Inner parking" actions={<SimTag />} />
        <Steps at={0} />
        <div className="split-poc">
          <div className="col">
            <Card title="1 · What happened?">
              <div className="m2-choice">
                {[['breakdown', 'Bus breakdown', 'Blocks 1 of 3 lanes · cleared in about 25 min'], ['accident', 'Accident', 'Blocks 2 of 3 lanes · cleared in about 45 min']].map(([k, l, s]) => (
                  <button key={k} className={`m2-opt ${typ === k ? 'on' : ''}`} onClick={() => setTyp(k)} data-explain={`Marks the incident as a ${l.toLowerCase()}. ${s}.`}>
                    <b>{l}</b><span>{s}</span>
                  </button>
                ))}
              </div>
              <div className="m2-q">Where is it?</div>
              <div className="row" style={{ gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <button onClick={fromGps} disabled={busy} data-explain="Takes the live GPS position of a shuttle on the route and uses it as the incident spot.">Use a shuttle's GPS</button>
                <span className="muted" style={{ fontSize: 12 }}>or click the blue route / a bus on the map</span>
              </div>
              <div className="m2-site">
                <span className="dot" style={{ background: '#f1c40f', border: '2px solid #c0392b' }} />
                <div><b>{pick ? pick.site.name : 'Pathardi Phata junction (J1)'}</b>
                  <div className="muted" style={{ fontSize: 12 }}>{pick ? `${(pick.site.s_m / 1000).toFixed(2)} km from Outer parking · ${pick.site.signal ? 'signal junction' : 'open road'} · ${pick.source === 'AVL' ? `GPS of ${pick.bus}` : 'marked on map'}` : 'Default spot – busiest junction on the route'}</div></div>
                {pick && <button className="sm" onClick={() => setPick(null)} data-explain="Goes back to the default spot (J1).">Reset</button>}
              </div>
              <button className="primary m2-big" disabled={busy} onClick={() => act(() => api.post('/api/poc/m2/start', startBody), 'Incident started – the twin now predicts the queue')}
                data-explain="Starts the incident in the twin. It blocks the lanes and immediately predicts how long the bus queue will grow." data-explain-do="The lanes are now blocked in the twin. Next you will see how far the queue grows if nobody acts.">
                Start incident →
              </button>
            </Card>
            <Card title="How this works">
              <ol className="m2-how">
                <li>You tell the twin <b>what</b> happened and <b>where</b>.</li>
                <li>It predicts the <b>bus queue</b> and whether it reaches the Outer parking gate.</li>
                <li>It picks the <b>smallest set of actions</b> that stops that – you order them in one click.</li>
                <li>Police, APSRTC and 108 get their tasks; you watch the road clear and close.</li>
              </ol>
            </Card>
          </div>
          <div className="col">
            <TwinMap center={J1.center} zoom={J1.zoom} fit={fit} flyTo={siteFly} layers={layers} style={{ minHeight: 540 }} onClick={(ll) => choose(ll.lng, ll.lat, 'map')}>
              <MapLegend id="m2a" title="Shuttle route" pos="bl"><div className="item"><span className="dot" style={{ background: '#2e86de' }} />bus going to Inner parking <span className="dot" style={{ background: '#16a085', marginLeft: 6 }} />returning</div><div className="item"><span className="dot" style={{ background: '#f1c40f', border: '2px solid #c0392b' }} />incident spot</div></MapLegend>
            </TwinMap>
          </div>
        </div>
      </div>
    )
  }

  /* ---------- Steps 2–4 ---------- */
  const arms = signal ? x.arms : Object.fromEntries(Object.entries(x.arms).filter(([a]) => a === 'S' || a === 'N'))
  const sName = site?.name || 'J1'
  const rec = x.recommend || { steps: [], now: {}, after: {} }
  const recIds = new Set(rec.steps.map((q) => q.id))
  const alerts = x.stages?.ACT?.alerts || []
  const ia = alerts.find((q) => q.rule === 'M2-INCIDENT')
  const acked = !ia || ia.status !== 'Detected'
  const nOn = Object.keys(x.active_steps).length
  const recovered = m.recovered_min != null && now >= m.recovered_min
  const stage = !acked ? 1 : rec.steps.length ? 2 : 3
  const reachTxt = (r) => (r.spill_op != null ? `reaches the Outer parking gate ${tmin(r.spill_op)}` : r.spill_j0 != null ? `reaches J0 ${tmin(r.spill_j0)}` : 'stays on the road – no spill-back')
  const normTxt = (r) => (r.recovered != null ? tmin(r.recovered) : 'after 4 h+')
  const ack = () => act(() => api.post(`/api/alerts/${ia.id}/ack`).then(() => api.get('/api/poc/m2')), 'Incident acknowledged')
  const applyRec = () => act(() => api.post('/api/poc/m2/recommended'), `Ordered ${rec.steps.map((q) => q.id).join(', ')} – departments notified`)
  const closeInc = () => act(() => api.post('/api/poc/m2/stop'), 'Incident closed – lanes reopened')
  const bad = rec.now.spill_op != null
  const short = site?.junction ? site.junction.toUpperCase() : '✕'
  const ordered = x.effects.filter((e) => e.applied)

  return (
    <div className="page">
      <PageHead title="Shuttle Incident" tag={`${x.inc.type === 'accident' ? 'Accident' : 'Bus breakdown'} · ${sName} · ${tmin(now)}`}
        actions={<div className="row" style={{ gap: 8 }}><SimTag /><button className={adv ? 'on' : ''} onClick={() => setAdv(!adv)} data-explain="Shows the full detail: lane-by-lane junction view, every playbook step and its effect, timeline and sensitivity.">{adv ? 'Simple view' : 'Advanced'}</button>
          <button disabled={busy} onClick={closeInc} data-explain="Ends the incident: lanes reopen, tasks close and the twin goes back to normal traffic.">Close incident</button></div>} />
      <Steps at={stage} />

      <div className="m2-hero">
        {/* Step 2 – impact */}
        <div className={`m2-card ${stage === 1 ? 'now' : ''}`}>
          <div className="m2-k">{nOn ? "Queue expected now" : "If we do nothing"}</div>
          <div className={`m2-big-v ${bad ? 'crit' : rec.now.spill_j0 != null ? 'high' : ''}`}>{fmtM(rec.now.peak_m ?? m.peak_queue_m.S)}</div>
          <div>bus queue · {reachTxt(rec.now)}</div>
          <div className="muted" style={{ fontSize: 12 }}>{x.inc.lanes} of 3 lanes blocked · road normal {normTxt(rec.now)} · {n0(x.stages.CONNECT.shuttle?.held_j1)} buses held</div>
          {!acked && <button className="primary" onClick={ack} disabled={busy} data-explain="Tells the system the control room has seen the incident. The clock for the response starts and the plan unlocks." data-explain-do="Incident acknowledged. Now apply the recommended plan.">I've seen it – acknowledge</button>}
        </div>
        {/* Step 3 – plan */}
        <div className={`m2-card ${stage === 2 ? 'now' : ''}`}>
          <div className="m2-k">Recommended plan</div>
          {rec.steps.length ? <>
            <div className="m2-plan">{rec.steps.map((q) => <div key={q.id} className="m2-act" data-explain={q.action} data-explain-title={`${q.id} · ${q.dept}`}><b>{q.id}</b><span>{q.action}</span><span className="chip">{q.dept}</span></div>)}</div>
            {(x.detours || []).length > 0 && !x.detour && <div className="muted" style={{ fontSize: 12 }}>Re-routing: choose a detour below.</div>}
            <div className="m2-after">With plan: queue <b>{fmtM(rec.after.peak_m)}</b> · {reachTxt(rec.after)} · normal <b>{normTxt(rec.after)}</b></div>
            <button className="primary" disabled={busy || !acked} onClick={applyRec} data-explain={`Orders ${rec.steps.map((q) => q.id).join(' + ')} in one go. Each department gets its task on the phone and the twin re-predicts the queue.`}
              data-explain-do="Steps ordered. Police, APSRTC and 108 are notified – watch the red queue on the map shrink.">{acked ? 'Apply recommended plan' : 'Acknowledge first'}</button>
          </> : <div style={{ margin: '6px 0' }}><b>{nOn ? `${nOn} step${nOn > 1 ? 's' : ''} ordered` : 'No action needed'}</b><div className="muted" style={{ fontSize: 12 }}>{nOn ? ordered.map((e) => `${e.id} ${e.dept}`).join(' · ') : 'The queue clears on its own.'}</div></div>}
        </div>
        {/* Step 4 – track */}
        <div className={`m2-card ${stage === 3 ? 'now' : ''}`}>
          <div className="m2-k">Track & close</div>
          <div className={`m2-big-v ${recovered ? 'ok' : ''}`}>{recovered ? 'Clear' : fmtM(row?.S_m)}</div>
          <div>{recovered ? 'Road back to normal' : `queue now · back to normal ${m.recovered_min != null ? tmin(m.recovered_min) : 'after 4 h+'}`}</div>
          <div className="muted" style={{ fontSize: 12 }}>{alerts.filter((a) => a.status === 'Closed' || a.status === 'Resolved').length} of {alerts.length} tasks done</div>
          <div className="row" style={{ gap: 6 }}>
            <button className={recovered ? 'primary' : ''} onClick={closeInc} disabled={busy} data-explain="Ends the incident: lanes reopen, tasks close and the twin goes back to normal traffic.">Close incident</button>
            <button className="sm" onClick={() => nav('/alerts')} data-explain="Opens the task list to see who has accepted and finished their task.">Tasks</button>
          </div>
        </div>
      </div>

      {(x.detours || []).length > 0 && (
        <Card title="Re-route traffic round the incident" className="m2-detours"
          right={<span className="muted" style={{ fontSize: 12 }}>Found on the road network · road closed {x.inc.type === 'accident' ? 'at the accident' : 'at the breakdown'} · you choose</span>}>
          <div className="hint" style={{ marginBottom: 8 }}>Traffic leaves the NH at the green point, goes round on the roads shown and comes back to its normal route at the purple point, so buses and pilgrims reach Inner parking as usual. Pick the detour that suits the traffic; the queue, bus times and tasks update.</div>
          <div className="m2-dgrid">
            {x.detours.map((d) => {
              const on = x.detour === d.id
              return (
                <div key={d.id} className={`m2-dopt ${on ? 'on' : ''}`} style={{ '--dc': d.color }} onMouseEnter={() => setHoverD(d.id)} onMouseLeave={() => setHoverD(null)}>
                  <div className="m2-dh"><span className="m2-dl">{d.label}</span><b>Detour {d.label}</b>{d.best && !x.detour && <Badge v="Low">quickest</Badge>}{on && <Badge v="Medium">in use</Badge>}</div>
                  <div className="m2-dn"><b>{(d.length_m / 1000).toFixed(1)} km</b> <span className="muted">instead of {(d.normal_m / 1000).toFixed(1)} km</span> · <b>+{d.extra_min} min</b></div>
                  <div style={{ fontSize: 12.5 }}>Leave the NH <b>{fmtM(d.divert.before_m)}</b> before the incident ({d.divert.name}) · back on it <b>{fmtM(d.rejoin.after_m)}</b> after ({d.rejoin.name})</div>
                  <div className="muted" style={{ fontSize: 12 }}>{d.roads} · narrowest: {d.narrowest}</div>
                  <div style={{ fontSize: 12 }}><span className="chip">{d.suits}</span> {d.share > 0 ? <span className="chip">takes {Math.round(d.share * 100)}% of shuttles</span> : <span className="chip">no shuttles – cars only</span>}</div>
                  <button className={on ? '' : 'primary'} disabled={busy || on || !acked}
                    onClick={() => act(() => api.post('/api/poc/m2/detour', { id: d.id }), `Detour ${d.label} in use – Traffic Police and APSRTC notified`)}
                    data-explain={`Diverts traffic on detour ${d.label}: barricades and marshals at both points (Traffic Police)${d.share > 0 ? `, ${Math.round(d.share * 100)}% of shuttles sent this way (APSRTC)` : ''}.`}>
                    {on ? 'Traffic diverted this way' : acked ? (x.detour ? 'Switch to this detour' : 'Divert traffic this way') : 'Acknowledge first'}</button>
                </div>
              )
            })}
          </div>
        </Card>
      )}

      <div className="split-poc">
        <div className="col">
          <TwinMap center={J1.center} zoom={J1.zoom} flyTo={siteFly} layers={layers} style={{ minHeight: 460 }}>
            <MapLegend id="m2b" title={sName} pos="bl">
              <div className="item"><span className="sw" style={{ background: '#e74c3c', height: 6 }} />buses stuck: {fmtM(row?.S_m)} at {tmin(tShow)}</div>
              <div className="item"><span className="sw" style={{ background: '#2e86de' }} />Shuttle route</div>{(x.detours || []).length ? <>
                {x.detours.map((d) => <div key={d.id} className="item"><span className="sw" style={{ background: d.color }} />Detour {d.label} · +{d.extra_min} min{x.detour === d.id ? ' (in use)' : ''}</div>)}
                <div className="item"><span className="dot" style={{ background: '#2ecc71' }} />leave the NH <span className="dot" style={{ background: '#c084fc', marginLeft: 6 }} />back on the NH</div></>
                : <div className="item"><span className="sw" style={{ background: '#85c1e9' }} />Alternate route J3 – J4 {m.j4_extra_pcu_h ? `(+${n0(m.j4_extra_pcu_h)} pcu/h at J4)` : ''}</div>}</MapLegend>
          </TwinMap>
        </div>
        <div className="col">
          <Card title="Bus queue over time" right={<span className="row" style={{ gap: 6 }}><input type="range" min="-10" max="180" step="1" value={tShow} onChange={(e) => setAt(Number(e.target.value))} style={{ width: 130 }} aria-label="Time" data-explain="Drag to see the queue at any minute – the red line on the map follows." /><b className="mono">{tmin(tShow)}</b>{at != null && <button className="sm" onClick={() => setAt(null)}>now</button>}</span>}>
            <LineChart height={220} xFormat={(t) => tax(t)} yFormat={(v) => fmtM(v)} vline={now}
              hlines={x.op_link_m ? [{ y: x.link_s_m, color: '#e67e22', label: 'reaches J0' }, { y: x.link_s_m + x.op_link_m, color: '#e74c3c', label: 'reaches Outer parking gate' }] : [{ y: x.link_s_m, color: '#e74c3c', label: 'reaches Outer parking gate' }]}
              series={[{ name: 'Towards Inner parking', color: ARM_C.S, points: m.series.map((r) => [r.t, r.S_m]) }]} />
          </Card>
          <Card title="Tasks sent" flush>
            <Table rows={alerts} rowKey={(r) => r.id} empty="No tasks yet – apply the plan" cols={[{ h: 'Task', r: (r) => r.title }, { h: 'Who', r: (r) => r.dept }, { h: 'Status', r: (r) => <Badge v={r.status === 'Closed' || r.status === 'Resolved' ? 'Low' : 'High'}>{r.status}</Badge> }]} />
          </Card>
        </div>
      </div>

      {adv && <>
        <div className="split-poc">
          <div className="col">
            <Card title={`${signal ? 'Junction' : 'Road'} – lanes and queues`}>
              <Junction row={row} arms={arms} inc={x.inc} link={x.link_s_m} label={short} />
              <div className="row" style={{ gap: 10, flexWrap: 'wrap', fontSize: 12 }}>
                {Object.entries(arms).map(([a, s]) => <span key={a}><span className="dot" style={{ background: ARM_C[a] }} /><b>{a}</b> {s.name}: v/c {row?.[a + '_vc']} · delay {row?.[a + '_delay']} min</span>)}
              </div>
            </Card>
            <Card title="Sensitivity – time to recover (min)" right={<button className="sm" disabled={busy} data-explain="Changes each input ±20% and shows which one moves the recovery time most." onClick={async () => { try { setSens(await run(() => api.get('/api/poc/sensitivity?scenario=m2'))) } catch (e) { toast(e.message, 'danger') } }}>Run sensitivity</button>}>
              {sens ? <Tornado rows={sens.rows} /> : <div className="muted">Each input ±20%</div>}
            </Card>
          </div>
          <div className="col">
            <Card title="All playbook steps – pick your own" flush>
              <Table rows={x.effects} rowKey={(r) => r.id} cols={[
                { h: '', r: (r) => (!signal && SIGNAL_ONLY.includes(r.id) ? <Badge v="Low">n/a</Badge> : <input type="checkbox" aria-label={`Step ${r.id}`} data-explain={`${r.applied ? 'Withdraws' : 'Orders'} step ${r.id}: ${r.action}`} checked={r.applied} disabled={busy} onChange={() => act(() => api.post('/api/poc/m2/intervention', { id: r.id, on: !r.applied }), r.applied ? `${r.id} withdrawn` : `${r.id} ordered – ${r.dept} notified`)} />) },
                { h: 'Step', r: (r) => <><b>{r.id}</b> {recIds.has(r.id) && <Badge v="Medium">recommended</Badge>} <span className="muted">T+{r.minute} min</span><div style={{ fontSize: 12 }}>{r.action}</div><div className="muted" style={{ fontSize: 11 }}>{r.dept}</div></> },
                { h: 'Queue with / without', r: (r) => <><b>{n0(r.peak_S_with)}</b> / {n0(r.peak_S_without)} m</> },
                { h: 'Normal with / without', r: (r) => <>{r.recovered_with != null ? tmin(r.recovered_with) : '>4 h'} / {r.recovered_without != null ? tmin(r.recovered_without) : '>4 h'}</> }]} />
            </Card>
            <Card title="Model" right={<button className="sm" onClick={() => nav('/poc/registers')} data-explain="Opens the model cards: what the queue model assumes and how it was checked.">Model cards</button>}>
              <div className="muted" style={{ fontSize: 12 }}>Queue model · {x.effects.length} what-if runs per refresh · all figures simulated</div>
            </Card>
          </div>
        </div>
      </>}
    </div>
  )
}
