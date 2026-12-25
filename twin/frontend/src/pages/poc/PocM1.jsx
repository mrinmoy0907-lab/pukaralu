import Icon from '../../components/Icon'
import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import TwinMap, { boundsOf } from '../../components/TwinMap'
import { api, withToken } from '../../api'
import { useAsync, useLive } from '../../store'
import { Badge, Card, Field, Kpi, LineChart, Modal, PageHead, Table, useBusy } from '../../components/ui'
import { FeedViewer } from '../../components/CameraFeed'
import { chevrons, MapLegend, n0, n1, SimTag, tmin, tax, Tornado, useMapSize, Workflow } from './common'

const SAD = { center: [81.7735, 16.9920], zoom: 16.0 }
const ZC = { 'Z-SR': '#e67e22', 'Z-AY': '#9b59b6', 'Z-GW': '#e74c3c' }
const DEPTH = [[1.5, '#9ecae1'], [2.5, '#4292c6'], [3.5, '#2171b5'], [4.5, '#08519c'], [99, '#6a1b9a']]
const depthColor = (dm) => DEPTH.find(([m]) => dm < m)[1]

function Inputs({ inp, onApply, busy, label = 'Apply – re-forecast' }) {
  const [f, setF] = useState(inp)
  useEffect(() => setF(inp), [JSON.stringify(inp)])
  if (!f) return null
  const rel = f.releases || []
  const setRel = (i, k, v) => setF({ ...f, releases: rel.map((r, j) => (j === i ? { ...r, [k]: Number(v) } : r)) })
  return (
    <div>
      <div className="form">
        <Field label="Rainfall over the catchment (mm/h)" x="How hard it is raining upstream. More rain means more water reaches the ghats, sooner."><input type="number" min="0" max="120" value={f.rain_mm_h} onChange={(e) => setF({ ...f, rain_mm_h: Number(e.target.value) })} /></Field>
        <Field label="Rain duration (h)" x="How many hours the rain lasts. Longer rain fills the dam and the river more."><input type="number" min="0.5" max="12" step="0.5" value={f.rain_hours} onChange={(e) => setF({ ...f, rain_hours: Number(e.target.value) })} /></Field>
        <Field label="Polavaram dam storage (%)" x="How full Polavaram dam is. A fuller dam has to release more water downstream to the ghats."><input type="number" min="40" max="100" value={f.dam_pct} onChange={(e) => setF({ ...f, dam_pct: Number(e.target.value) })} /></Field>
        <Field label="Catchment wetness (curve-number shift)" x="How wet the ground already is. Wet ground soaks up less rain, so more runs into the river. 0 = normal, + = wetter, − = drier."><input type="number" min="-15" max="15" value={f.cn_shift} onChange={(e) => setF({ ...f, cn_shift: Number(e.target.value) })} /></Field>
        <Field label="Inflow from upstream – Bhadrachalam (cusecs)" x="The flood already coming down the Godavari into Polavaram dam. This is usually the biggest share of the water at the ghats: rain and releases add to it. A normal Pushkaralu day is about 1–2 lakh cusecs.">
          <input type="number" min="0" max="3000000" step="10000" value={f.upstream_cusecs ?? 600000} onChange={(e) => setF({ ...f, upstream_cusecs: Number(e.target.value) })} />
        </Field>
        {rel.map((r, i) => (
          <Field key={i} label={`Dam release ${i + 1}: from ${tmin(r.t_min)} (cusecs)`} x="Water let out of the dam from this time. It reaches the ghats roughly 1–2 hours later.">
            <input type="number" min="0" max="5000000" step="10000" value={r.cusecs} onChange={(e) => setRel(i, 'cusecs', e.target.value)} />
          </Field>
        ))}
      </div>
      <div className="row" style={{ marginTop: 8, gap: 8 }}>
        <button className="primary" disabled={busy} onClick={() => onApply(f)} data-explain="Runs the flood forecast with these numbers: when each ghat step goes under water, and when the evacuation must start so everyone is out in time." data-explain-do="Forecast running – the map shows which steps flood and when, and the plan below updates.">{label}</button>
        <button className="sm" disabled={busy} onClick={() => setF({ ...f, rain_mm_h: 0, rain_hours: 0.5, dam_pct: 60, cn_shift: 0, upstream_cusecs: 100000, releases: rel.map((r) => ({ ...r, cusecs: 100000 })) })} data-explain="Fills in a normal day: no rain, dam at 60 %, about 1 lakh cusecs from upstream and from the dam. Click Apply to forecast it.">Normal day</button>
        <span className="muted" style={{ fontSize: 12 }}>Polavaram spillway up to 50 lakh cusecs · 1 lakh = 1,00,000 cusecs</span>
      </div>
    </div>
  )
}

/** Live camera feeds on the ghats, holding areas and the routes between – click a camera on the map or a chip. */
function CamFeeds({ cams, sel, setSel, tsec, evacuating }) {
  const [role, setRole] = useState('ghat')
  const [big, setBig] = useState(null)
  if (!cams.length) return null
  const cur = cams.find((c) => c.id === sel) || null
  const list = cams.filter((c) => c.role === role)
  const thumbs = (cur ? [cur] : []).concat(cams.filter((c) => c.role === 'ghat' && c.id !== sel && c.online).sort((a, b) => b.count - a.count)).slice(0, cur ? 1 : 3)
  const src = (c) => (c.video ? withToken(`${c.frame}?t=${tsec || 0}`) : `${c.frame}?t=${tsec || 0}&hl=0`)
  return (
    <Card title={`Camera feeds – ${evacuating ? 'watch the ghats empty' : 'ghats and evacuation routes'}`} right={<span className="seg">{[['ghat', 'Ghats'], ['holding', 'Holding areas'], ['route', 'Routes']].map(([k, l]) => <button key={k} className={role === k ? 'on' : ''} onClick={() => setRole(k)}>{l} ({cams.filter((c) => c.role === k).length})</button>)}</span>}>
      <div className="m1-camchips">{list.map((c) => <button key={c.id} className={`sm${c.id === sel ? ' primary' : ''}`} disabled={!c.online} onClick={() => setSel(c.id === sel ? null : c.id)} title={`${c.zone || ''} · ${c.count} people in view`}>{c.video && '● '}{c.id}<span className="muted" style={{ marginLeft: 4 }}>{c.count}</span></button>)}</div>
      <div className={`m1-feeds${cur ? ' one' : ''}`}>
        {thumbs.map((c) => <figure key={c.id} className="m1-feed">
          <img src={src(c)} alt={`Camera ${c.id}`} title="Click to open this feed large" style={{ cursor: 'zoom-in' }} onClick={() => setBig(c)} onError={(e) => { e.currentTarget.style.visibility = 'hidden' }} />
          <figcaption><b>{c.id}</b> · {c.zone || '—'} · {n0(c.count)} people in view · {c.density} p/m² {c.video ? <Badge v="Low">live video</Badge> : <SimTag />}
            <button className="sm" style={{ marginLeft: 8 }} onClick={() => setBig(c)}>Open feed</button>
            {cur && <button className="sm ghost" style={{ marginLeft: 4 }} onClick={() => setSel(null)}>Close</button>}</figcaption>
        </figure>)}
      </div>
      {big && <FeedViewer cam={big} onClose={() => setBig(null)} />}
      {!cur && <div className="hint">Busiest ghat cameras shown. Click a picture or “Open feed” to watch it large or in its own window; click a camera on the map (white dots) or a chip above to pick another.</div>}
    </Card>
  )
}

export default function PocM1() {
  const { layers: L, toast, state } = useLive()
  const d = useAsync(() => api.get('/api/poc/m1'), [], 10000)
  const [cam, setCam] = useState(null)       // camera whose feed is shown
  const [busy, run] = useBusy()
  const [sens, setSens] = useState(null)
  const x = d.data
  const act = async (fn, ok) => { try { const r = await run(fn); d.setData(r); ok && toast(ok, 'success') } catch (e) { toast(e.message, 'danger') } }
  const fc = x?.forecast, p = x?.plan
  const now = x?.now_rel || 0
  const [vt, setVt] = useState(null)      // map time (null = live)
  const [phase, setPhase] = useState(0)   // river flow animation
  useEffect(() => { const h = setInterval(() => setPhase((q) => (q + 0.08) % 1), 250); return () => clearInterval(h) }, [])
  const tView = vt ?? now
  const [view, setView] = useState('ghats')   // ghats | dam
  const [hov, setHov] = useState(null)        // evacuation option under the pointer {ghat, to}
  const [playing, setPlaying] = useState(false)
  const ms = useMapSize('m1')
  const nav = useNavigate()
  useEffect(() => {
    if (!playing || !fc) return
    const end = Math.max(...fc.t_min)
    const h = setInterval(() => setVt((v) => { const n = (v ?? now) + 15; if (n > end) { setPlaying(false); return end } return n }), 350)
    return () => clearInterval(h)
  }, [playing, !!fc])
  const qAt = (m) => {
    if (!fc) return 0
    const i = Math.max(0, Math.min(fc.t_min.length - 1, Math.round(m / ((fc.t_min[1] - fc.t_min[0]) || 15))))
    return fc.ghats_p50[i]
  }
  const qNow = x?.active ? (vt == null ? (x.stages?.DETECT?.river_cusecs ?? qAt(now)) : qAt(tView)) : 0

  const layers = useMemo(() => {
    if (!x?.active || !L) return []
    const lv = { ...x.levels_geo, features: x.levels_geo.features.map((f) => {
      const t = f.properties.t
      const c = (f.properties.wet && tView <= now) || (t != null && t <= tView) ? '#1f5fbf' : t == null ? '#2ecc71' : t - tView <= 30 ? '#e74c3c' : t - tView <= 60 ? '#e67e22' : '#f1c40f'
      return { ...f, properties: { ...f.properties, c } }
    }) }
    const ghats = { type: 'FeatureCollection', features: L.zones.features.filter((f) => ZC[f.properties.id]) }
    const hold = { type: 'FeatureCollection', features: L.zones.features.filter((f) => f.properties.id.startsWith('HA-S')) }
    const G = x.river_grid
    let grid = null, segs = null, water = null, flowDam = null, dam = null
    if (G) {
      const dt = (G.t[1] - G.t[0]) || 15
      const k = Math.max(0, Math.min(G.t.length - 1, Math.round(tView / dt)))
      grid = { type: 'FeatureCollection', features: G.cells.features.map((f, i) => ({ ...f, properties: { ...f.properties, dep: G.depth[i][k], q: G.q[i][k], c: depthColor(G.depth[i][k]) } })) }
      segs = G.segs && { type: 'FeatureCollection', features: G.segs.features.map((f, i) => ({ ...f, properties: { ...f.properties, dep: G.depth[i][k], q: G.q[i][k], c: depthColor(G.depth[i][k]) } })) }
      water = { type: 'FeatureCollection', features: G.water.map((g) => ({ type: 'Feature', geometry: g, properties: {} })) }
      flowDam = { type: 'FeatureCollection', features: chevrons(G.centreline, { every: view === 'dam' ? 0.018 : 0.006, size: view === 'dam' ? 0.00045 : 0.00013, phase, props: {} }) }
      dam = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: G.dam }, properties: { q: fc.dam_out_cusecs?.[Math.min(fc.dam_out_cusecs.length - 1, k)], st: fc.dam_store_pct?.[Math.min(fc.dam_store_pct.length - 1, k)] } }] }
    }
    const routes = (x.evac_routes || [])
    // chosen way out: solid line on the road with small arrows; not chosen yet: the options as thin dashed lines (numbered)
    const optFeats = routes.flatMap((r) => (r.chosen ? [] : r.options).map((o) => ({ type: 'Feature', geometry: { type: 'LineString', coordinates: o.coords },
      properties: { name: r.name, to_name: o.to_name, rank: o.rank, walk: o.walk_min, fits: o.fits, hl: hov && hov.ghat === r.ghat && hov.to === o.to ? 1 : 0 } })))
    const optLines = { type: 'FeatureCollection', features: optFeats }
    const optLabels = { type: 'FeatureCollection', features: optFeats.map((f) => { const c = f.geometry.coordinates; return { type: 'Feature', geometry: { type: 'Point', coordinates: c[Math.floor(c.length * 0.6)] || c.at(-1) }, properties: f.properties } }) }
    const chosen = routes.filter((r) => r.chosen && r.coords)
    const rLines = { type: 'FeatureCollection', features: chosen.map((r) => ({ type: 'Feature', geometry: { type: 'LineString', coordinates: r.coords }, properties: { ...r, options: null, coords: null, c: r.ok ? '#16a085' : '#e74c3c' } })) }
    const rArrows = { type: 'FeatureCollection', features: chosen.flatMap((r) => chevrons(r.coords, { every: 0.12, size: 0.00007, props: { c: r.ok ? '#16a085' : '#e74c3c' } })) }
    const ghatPts = { type: 'FeatureCollection', features: routes.map((r) => {
      const st = r.people < 50 ? 'clear' : x.approved && now >= (p.evac_start_rel ?? 1e9) ? 'clearing' : r.ok ? 'on plan' : 'short of time'
      return { type: 'Feature', geometry: { type: 'Point', coordinates: r.from_ll }, properties: { ...r, st, c: st === 'clear' ? '#2ecc71' : st === 'clearing' ? '#f39c12' : r.ok ? '#2e86de' : '#e74c3c' } }
    }) }
    return [
      water && { id: 'm1-water', type: 'fill', data: water, paint: { 'fill-color': '#2e86de', 'fill-opacity': 0.25 } },
      // the grid cells fill the whole channel, bank to bank, at every zoom (no centreline ribbon needed)
      false && segs && { id: 'm1-segs', type: 'line', data: segs, paint: { 'line-color': ['get', 'c'], 'line-width': ['interpolate', ['linear'], ['zoom'], 11, 7, 13, 12, 15, 18], 'line-opacity': ['interpolate', ['linear'], ['zoom'], 14.5, 0.95, 15.5, 0] },
        tooltip: (q) => `<b>River cell ${q.id}</b> · ${q.km} km below the dam<br>${Number(q.q).toLocaleString('en-IN')} cusecs · depth ≈ ${q.dep} m<br>${q.to_ghats_km} km to the ghats` },
      grid && { id: 'm1-grid', type: 'fill', data: grid, paint: { 'fill-color': ['get', 'c'], 'fill-opacity': 0.6, 'fill-outline-color': 'rgba(255,255,255,0.35)' },
        tooltip: (q) => `<b>River cell ${q.id}</b> · ${q.km} km below the dam<br>${Number(q.q).toLocaleString('en-IN')} cusecs · depth ≈ ${q.dep} m<br>${q.to_ghats_km} km to the ghats` },
      flowDam && { id: 'm1-flow', type: 'fill', data: flowDam, paint: { 'fill-color': '#ffffff', 'fill-opacity': 0.85 } },
      dam && { id: 'm1-dam', type: 'circle', data: dam, paint: { 'circle-radius': 9, 'circle-color': '#08519c', 'circle-stroke-color': '#fff', 'circle-stroke-width': 3 },
        tooltip: (q) => `<b>Polavaram dam</b><br>outflow ${Number(q.q || 0).toLocaleString('en-IN')} cusecs · storage ${q.st}%` },
      { id: 'm1-hold', type: 'fill', data: hold, paint: { 'fill-color': '#16a085', 'fill-opacity': 0.25 }, tooltip: (q) => `<b>${q.name}</b><br>receives evacuees` },
      { id: 'm1-ghat', type: 'line', data: ghats, paint: { 'line-color': '#111', 'line-width': 1.5, 'line-dasharray': [2, 1] } },
      { id: 'm1-lv', type: 'fill', data: lv, paint: { 'fill-color': ['get', 'c'], 'fill-opacity': 0.75 },
        tooltip: (q) => `<b>${q.label}</b> · RL ${q.rl} m<br>${q.wet ? 'under water already' : q.t == null ? 'stays dry (8 h)' : `under water at ${tmin(q.t)} (earliest ${tmin(q.early)})`}` },
      { id: 'm1-opt', type: 'line', data: optLines, paint: { 'line-color': ['case', ['==', ['get', 'hl'], 1], '#f1c40f', ['get', 'fits'], '#8e9eab', '#e67e22'], 'line-width': ['case', ['==', ['get', 'hl'], 1], 4, 2], 'line-dasharray': [2, 2] },
        tooltip: (q) => `<b>${q.name} → ${q.to_name}</b><br>Option ${q.rank} · ${q.walk} min walk${q.fits ? '' : ' · not enough room'}` },
      { id: 'm1-opt-n', type: 'circle', data: optLabels, paint: { 'circle-radius': 8, 'circle-color': ['case', ['==', ['get', 'hl'], 1], '#f1c40f', '#34495e'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5 },
        tooltip: (q) => `<b>Option ${q.rank}</b>: ${q.name} → ${q.to_name} · ${q.walk} min walk` },
      { id: 'm1-route', type: 'line', data: rLines, paint: { 'line-color': ['get', 'c'], 'line-width': ['interpolate', ['linear'], ['zoom'], 13, 2.5, 17, 5] },
        tooltip: (q) => `<b>${q.name} → ${q.to_name}</b><br>chosen way out` },
      { id: 'm1-route-a', type: 'fill', data: rArrows, paint: { 'fill-color': '#ffffff', 'fill-opacity': 0.95, 'fill-outline-color': ['get', 'c'] } },
      { id: 'm1-cam', type: 'circle', data: { type: 'FeatureCollection', features: (x.cameras || []).map((c) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: c.location }, properties: { ...c, location: null, sel: c.id === cam ? 1 : 0 } })) },
        paint: { 'circle-radius': ['case', ['==', ['get', 'sel'], 1], 8, 5], 'circle-color': ['case', ['==', ['get', 'sel'], 1], '#00e5ff', ['get', 'video'], '#f1c40f', '#ecf0f1'],
          'circle-stroke-color': '#0b1a33', 'circle-stroke-width': 2 },
        onClick: (f) => setCam(f.properties.id),
        tooltip: (q) => `<b>${q.id}</b> · ${q.zone || ''}<br>${q.video ? 'live video' : 'camera'} · ${q.count} people in view<br><i>click to see the feed</i>` },
      { id: 'm1-gpt', type: 'circle', data: ghatPts, paint: { 'circle-radius': 9, 'circle-color': ['get', 'c'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 2.5 },
        tooltip: (q) => `<b>${q.name}</b> → ${q.to_name || 'destination not chosen yet'}<br>${Number(q.people).toLocaleString('en-IN')} people · exit ${q.exit_w} m · clear in ${q.clear_min} min<br>start by ${tmin(q.start_by)} · ${q.st}` },
    ].filter(Boolean)
  }, [x, L, now, tView, phase, view, hov, cam])

  const fit = useMemo(() => {
    if (!x?.active || !L) return null
    if (view === 'dam' && x.river_grid) return boundsOf(x.river_grid.cells)
    return boundsOf({ type: 'FeatureCollection', features: [...x.levels_geo.features, ...L.zones.features.filter((f) => ZC[f.properties.id] || f.properties.id.startsWith('HA-S'))] })
  }, [x?.active, !!L, view])

  if (!x) return <div className="page"><PageHead title="Ghat Flood & 60-min Evacuation" tag="POC" desc="Loading…" /></div>

  if (!x.active) {
    const v = x.validation
    return (
      <div className="page">
        <PageHead title="Ghat Flood & 60-min Evacuation" tag="Gowthami riverfront ghats" actions={<SimTag />} />
        <div className="split-poc">
          <div className="col">
            <Card title="Hydro-met inputs at T−120">
              <Inputs inp={x.defaults} busy={busy} label="Start flood scenario" onApply={(f) => act(() => api.post('/api/poc/m1/start', { inputs: f }), 'Flood scenario started')} />
            </Card>
          </div>
          <div className="col">
            <Card title="Calibration – 23 to 26 July 2026 flood at Godavari Bridge gauge">
            <div className="hint" style={{ padding: '0 12px 6px' }}>The real July 2026 flood, used to check that the model gives the right water level at the ghats.</div>
              <LineChart height={190} xFormat={(h) => `${h} h`} yFormat={(y) => n0(y)} hlines={[{ y: v.kapila_drawing_mark.cusecs, color: '#e74c3c', label: `Gowthami RL ${v.kapila_drawing_mark.rl} m` }]}
                series={[{ name: 'Observed discharge (cusecs)', color: '#2e86de', area: true, points: v.hours.map((h, i) => [h, v.cusecs[i]]) }]} />
              <div className="hint">{v.note}</div>
              <div className="row" style={{ gap: 8, marginTop: 6, flexWrap: 'wrap' }}>{Object.entries(v.levels_under_at_peak).map(([g, ls]) => <span className="chip" key={g}><b>{g}</b>: {ls.length} levels under at the peak</span>)}</div>
            </Card>
          </div>
        </div>
      </div>
    )
  }

  const t = fc.t_min
  const obs = x.observed.filter((o) => o[0] >= 0)
  const topQ = Math.max(...fc.ghats_p90, ...obs.map((o) => o[1]))
  const hl = [fc.blue_line_cusecs, fc.red_line_cusecs].filter((q) => q < topQ * 1.4)
  const series = p?.series || []
  const approved = !!x.approved
  const fa = (x.alerts || []).find((a) => a.rule === 'M1-FLOOD')
  const ack = () => act(() => api.post(`/api/alerts/${fa.id}/ack`).then(() => api.get('/api/poc/m1')), 'Flood alert acknowledged')
  const approve = () => act(() => api.post('/api/poc/m1/approve'), 'Plan approved – departments notified')
  const stop = () => act(() => api.post('/api/poc/m1/stop'), 'Scenario ended')
  const ghPeople = p.ghats.reduce((a, g) => a + g.people, 0)
  const ghClear = p.ghats.filter((g) => g.people < 50).length
  const nAct = p.pause.length + p.switch.length + p.measures.length
  const firstUnder = Math.min(...x.levels_geo.features.map((f) => f.properties.t).filter((q) => q != null && q > now), 1e9)
  const short = p.ghats.filter((g) => !g.ok).map((g) => g.name.replace(' Ghat', ''))
  const acked = !fa || fa.status !== 'Detected'
  const routes = x.evac_routes || []
  const toChoose = routes.filter((r) => !r.chosen && r.people > 0)
  const choose = (ghat, to) => act(() => api.post('/api/poc/m1/route', { ghat, to }), null)
  const toInputs = () => document.getElementById('m1-inputs')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  const wf = [
    { k: 'DETECT', x: 'River gauge, rain and dam readings. Cusecs = how much water flows past each second.', value: `${n0(x.stages.DETECT.river_cusecs)} cusecs`, sub: `rain ${x.inputs.rain_mm_h} mm/h × ${x.inputs.rain_hours} h · dam ${x.inputs.dam_pct}%`, state: 'done', action: { label: 'Change inputs', x: 'Scrolls to the rain and dam numbers so you can try a different situation.', onClick: toInputs } },
    { k: 'CONNECT', x: 'Puts the river forecast together with how many people are on each ghat, from the cameras.', value: `${n0(ghPeople)} on the ghats`, sub: fa ? `flood alert ${fa.status.toLowerCase()} · ${fa.dept}` : 'no alert yet', state: acked ? 'done' : 'now', who: 'ICCC operator',
      action: !acked ? { label: 'Acknowledge flood alert', x: 'Tells the system the control room has seen the flood alert. The plan then unlocks for approval.', do: 'Flood alert acknowledged. Next: approve the evacuation plan.', onClick: ack, disabled: busy } : null },
    { k: 'FORESEE', x: 'When the river will peak and which ghat step goes under water next.', value: `peak ${n0(fc.peak_cusecs)} cusecs at ${tmin(fc.peak_t_min)}`, sub: firstUnder < 1e9 ? `next step under water ${tmin(firstUnder)}` : 'no further step floods', state: 'done',
      action: { label: playing ? 'Pause' : 'Play flood on map', x: 'Plays the coming hours on the map: watch the water rise from the dam down to the ghats, step by step.', onClick: () => { if (!playing) { setView('dam'); setVt(now) } setPlaying(!playing) } } },
    { k: 'AI ENGINE', x: 'The forecast is run 20 times with small changes. P10–P90 is the likely range: low case to bad case.', value: '20-run forecast', sub: `P10 ${n0(Math.max(...fc.ghats_p10))} – P90 ${n0(fc.peak_p90)} cusecs`, state: 'done', action: { label: 'Model cards', x: 'Opens a plain description of the flood model: what it assumes and how it was checked against the July 2026 flood.', onClick: () => nav('/poc/registers') } },
    { k: 'ENABLE', x: 'When the evacuation must start so every ghat is empty before its last way out goes under water.', value: `evacuate ${tmin(p.evac_start_rel)}`, sub: toChoose.length && !approved ? `choose where ${toChoose.length} ghat${toChoose.length > 1 ? 's go' : ' goes'}` : p.all_clear ? 'every ghat clear before the water' : `short of time: ${short.join(', ')}`, state: approved ? 'done' : acked ? 'now' : 'todo', who: 'Commander',
      action: approved ? null : toChoose.length ? { label: 'Choose destinations', x: 'Each ghat needs a holding area to send its pilgrims to. The twin suggests options; you choose.', onClick: () => document.getElementById('m1-dest')?.scrollIntoView({ behavior: 'smooth', block: 'center' }) } : { label: 'Approve evacuation plan', x: 'Approves the plan. Police, Traffic and APSRTC each get their tasks: clear the ghats, stop new arrivals upstream, switch the shuttles.', do: 'Plan approved – departments notified. Watch the ghats empty on the map.', onClick: approve, disabled: busy } },
    { k: 'ACT', x: 'Actions done so far and how many ghats are already clear.', value: `${(x.applied || []).length} / ${nAct} actions done`, sub: `${ghClear} / ${p.ghats.length} ghats clear`, state: approved ? (ghClear === p.ghats.length ? 'done' : 'now') : 'todo', who: 'Police · Traffic · APSRTC',
      action: approved ? (ghClear === p.ghats.length ? { label: 'End scenario', x: 'Ends the flood drill and puts the twin back to normal.', onClick: stop } : { label: 'Open tasks', x: 'Opens the task list to see who has accepted and finished their task.', onClick: () => nav('/alerts') }) : null },
  ]
  const minsTo = (r) => (r == null ? '—' : r - now <= 0 ? 'now' : `in ${Math.round(r - now)} min`)

  return (
    <div className="page">
      <PageHead title="Ghat Flood & 60-min Evacuation" tag={`Scenario clock ${tmin(now)}`} actions={<div className="row" style={{ gap: 8 }}><SimTag />
        <button disabled={busy} onClick={() => act(() => api.post('/api/poc/m1/stop'), 'Scenario ended')} data-explain="Ends the flood drill and puts the twin back to normal.">End scenario</button></div>}
        />
      <div className="kpis">
        <Kpi x="Water flowing past the ghats right now, from the river gauge, and the water level at Gowthami Ghat." label="River at the ghats (gauge)" value={`${n0(x.stages.DETECT.river_cusecs)} cusecs`} sub={`Gowthami RL ${fc.ghats['Z-GW'].stage_p50[Math.min(Math.round(now / 15), t.length - 1)]} m`} />
        <Kpi x="The highest flow expected and when. P90 is the bad case." label="Forecast peak" value={`${n0(fc.peak_cusecs)} cusecs`} sub={`at ${tmin(fc.peak_t_min)} · P90 ${n0(fc.peak_p90)} cusecs`} color={fc.peak_cusecs >= (fc.blue_line_cusecs || Infinity) ? 'var(--critical)' : undefined} />
        <Kpi x="The latest time to start clearing the ghats so everyone is out before the water. T+85 min = 85 minutes after the scenario started." label="Start evacuation" value={p.evac_start_rel == null ? 'Not needed' : tmin(p.evac_start_rel)} sub={p.evac_start_rel == null ? 'no occupied step goes under water' : minsTo(p.evac_start_rel)} color={p.evac_start_rel == null ? 'var(--ok, #2ecc71)' : 'var(--high)'} />
        <Kpi x="Yes if every ghat can be emptied before its last way out floods, if we start on time." label="Everyone out before the water?" value={p.all_clear || p.evac_start_rel == null ? 'Yes' : 'No'} color={p.all_clear || p.evac_start_rel == null ? 'var(--ok, #2ecc71)' : 'var(--critical)'} sub={p.verdict} />
        <Kpi x="Whether the commander has approved the evacuation plan yet." label="Plan" value={approved ? 'Approved' : 'Awaiting approval'} sub={approved ? `by ${x.approved.by || 'commander'}` : 'Commander / Zone in-charge'} />
      </div>
      <Workflow steps={wf} />
      {ms.controls}
      <div className="split-poc" ref={ms.wrapRef} style={ms.split}>
        <div className="col">
          <TwinMap center={SAD.center} zoom={SAD.zoom} fit={fit} pitch={40} layers={layers} style={ms.mapStyle} sizer="max">
            <div className="map-overlay tl legend" style={{ minWidth: 230 }}>
              <b style={{ fontSize: 11 }}>River {n0(qNow)} cusecs · {vt == null ? 'live' : tmin(tView)}</b>
              <input type="range" min={0} max={Math.max(...fc.t_min)} step={15} value={Math.round(tView)} onChange={(e) => setVt(Number(e.target.value))} style={{ width: '100%' }} aria-label="Map time" data-explain="Drag to see the water at any time in the forecast. The map shows which steps are under water then." />
              <div className="row" style={{ justifyContent: 'space-between', fontSize: 11, gap: 6 }}><span>{tmin(0)}</span>
                <button className="sm" data-explain-title={playing ? 'Pause' : 'Play'} data-explain="Plays the forecast forward on the map, 15 minutes at a time." onClick={() => { if (!playing && vt == null) setVt(now); setPlaying(!playing) }}>{playing ? '❚❚' : '▶'}</button>
                {vt != null && <button className="sm" data-explain="Goes back to the water as it is now." onClick={() => { setPlaying(false); setVt(null) }}>Live</button>}<span>{tmin(Math.max(...fc.t_min))}</span></div>
              <span className="seg" style={{ marginTop: 4 }}>{[['ghats', 'Ghats'], ['dam', 'Dam → ghats']].map(([k, l]) => <button key={k} className={view === k ? 'on' : ''} onClick={() => setView(k)} data-explain={k === 'dam' ? 'Zooms out to show the river from Polavaram dam down to the ghats.' : 'Zooms in on the ghats and their steps.'}>{l}</button>)}</span>
            </div>
            <MapLegend id="m1" title="Legend" pos="bl">
              <b style={{ fontSize: 11 }}>River depth (grid)</b>
              <div className="item">{DEPTH.map(([m, c], i) => <span key={c} style={{ display: 'inline-flex', alignItems: 'center', gap: 3, marginRight: 4 }}><span className="sw" style={{ background: c }} />{i === DEPTH.length - 1 ? `>${DEPTH[i - 1][0]}` : `<${m}`}</span>)} m</div>
              <b style={{ fontSize: 11 }}>Ghat steps</b>
              {[['#1f5fbf', 'under water'], ['#e74c3c', '≤ 30 min'], ['#e67e22', '30–60 min'], ['#f1c40f', 'later'], ['#2ecc71', 'stays dry']].map(([c, l]) => <div className="item" key={l}><span className="sw" style={{ background: c }} />{l}</div>)}
              <b style={{ fontSize: 11 }}>Evacuation</b>
              <div className="item"><span className="sw" style={{ background: '#16a085' }} />chosen way out <span className="sw" style={{ background: '#e74c3c', marginLeft: 6 }} />short of time</div>
              <div className="item"><span className="sw" style={{ background: 'repeating-linear-gradient(90deg,#8e9eab 0 5px,transparent 5px 9px)' }} />options to choose (numbered)</div>
              <div className="item"><span className="dot" style={{ background: '#ecf0f1' }} />camera <span className="dot" style={{ background: '#f1c40f', marginLeft: 6 }} />live video <span className="dot" style={{ background: '#00e5ff', marginLeft: 6 }} />shown below</div>
              <div className="item"><span className="dot" style={{ background: '#2e86de' }} />on plan <span className="dot" style={{ background: '#f39c12', marginLeft: 6 }} />clearing <span className="dot" style={{ background: '#2ecc71', marginLeft: 6 }} />clear</div>
            </MapLegend>
          </TwinMap>
          {ms.hHandle}
          <CamFeeds cams={x.cameras || []} sel={cam} setSel={setCam} tsec={state?.tsec} evacuating={!!approved && now >= (p.evac_start_rel ?? 1e9)} />
          <Card title="River at the ghats – forecast with range">
            <div className="hint" style={{ padding: '0 12px 6px' }}>Middle line = most likely. Dashed lines = low and bad case. Blue dots = what the gauge actually measured.</div>
            <LineChart height={220} xFormat={(m) => tax(m)} yFormat={(y) => n0(y)} vline={now}
              hlines={hl.map((q, i) => ({ y: q, color: i ? '#c0392b' : '#2e86de', label: i ? '100-yr red line' : '25-yr blue line' }))}
              series={[{ name: 'P90', color: '#e74c3c', dash: true, points: t.map((m, i) => [m, fc.ghats_p90[i]]) }, { name: 'P50', color: '#e67e22', width: 2.5, points: t.map((m, i) => [m, fc.ghats_p50[i]]) },
                { name: 'P10', color: '#f1c40f', dash: true, points: t.map((m, i) => [m, fc.ghats_p10[i]]) }, { name: 'Gauge (observed)', color: '#2e86de', points: obs }]} />
            <div className="row" style={{ gap: 8, flexWrap: 'wrap', marginTop: 6 }}><span className="chip">Ensemble <b>20 runs</b></span><span className="chip">Dam outflow <b>{n0(fc.dam_out_cusecs[0])}</b> cusecs</span><span className="chip">Storage <b>{fc.dam_store_pct[0]}%</b></span><span className="chip">Polavaram → Godavari Bridge gauge <b>≈ 2.3 h</b></span></div>
          </Card>
          <Card title="Evacuation – people on each ghat (simulated with the plan)">
            <LineChart height={190} xFormat={(m) => tax(m)} vline={now}
              series={[...['Z-SR', 'Z-AY', 'Z-GW'].map((g) => ({ name: L?.zones?.features.find((f) => f.properties.id === g)?.properties.name || g, color: ZC[g], points: series.map((r) => [r.rel, r[g]]) })),
                { name: 'Reached safety', color: '#16a085', dash: true, points: series.map((r) => [r.rel, r.safe]) }]} />
          </Card>
        </div>
        {ms.splitter}
        <div className="col">
          <Card title="Ghats – last way out and clearance" flush>
            <div className="hint" style={{ padding: '0 12px 6px' }}>For each ghat: when its last exit floods, how long it takes to empty, and the latest time to start. Margin = spare minutes; red = not enough time.</div>
            <Table rows={p.ghats} rowKey={(r) => r.zone_id} cols={[{ h: 'Ghat', r: (r) => <b>{r.name}</b> }, { h: 'People', r: (r) => n0(r.people) },
              { h: 'Last way out floods', r: (r) => r.deadline_rel == null ? <span className="muted">stays dry</span> : <>{r.deadline_level}<div className="muted" style={{ fontSize: 11 }}>{tmin(r.deadline_rel)} · {minsTo(r.deadline_rel)}</div></> },
              { h: 'Clear in', r: (r) => `${n1(r.clear_min)} min` }, { h: 'Exit', r: (r) => `${r.exit_w} m` }, { h: 'Start by', r: (r) => tmin(r.latest_start_rel) },
              { h: 'Margin', r: (r) => r.deadline_rel == null ? <Badge v="Low">no flood</Badge> : <Badge v={r.ok ? 'Low' : 'Critical'}>{r.margin_min != null ? `${n1(r.margin_min)} min` : r.ok ? 'ok' : 'short'}</Badge> }]} />
          </Card>
          <Card title="Where each ghat goes – choose the holding area" id="m1-dest" flush>
            <div className="hint" style={{ padding: '0 12px 6px' }}>The twin ranks the holding areas for each ghat by walking time on the roads and the room left there. Pick one per ghat – it is not chosen for you. Point at an option to see its route on the map.</div>
            {routes.map((r) => <div key={r.ghat} className="m1-dest">
              <div className="m1-dest-h"><b>{r.name}</b><span className="muted">{n0(r.people)} people · start by {tmin(r.start_by)}</span>
                {r.chosen ? <Badge v="Low">→ {r.to_name}</Badge> : <Badge v="Medium">choose</Badge>}</div>
              <div className="m1-opts">{r.options.map((o) => {
                const on = r.chosen === o.to
                return <label key={o.to} className={'m1-opt' + (on ? ' on' : '') + (o.fits ? '' : ' warn')} onMouseEnter={() => setHov({ ghat: r.ghat, to: o.to })} onMouseLeave={() => setHov(null)}>
                  <input type="radio" name={`dest-${r.ghat}`} checked={on} disabled={approved || busy} onChange={() => choose(r.ghat, o.to)} />
                  <span className="m1-rank">{o.rank}</span>
                  <span className="m1-ot"><span><b>{o.to_name}</b>{o.label === 'Suggested' && <span className="m1-sug">twin suggests</span>}</span>
                    <span className="muted">{o.why.join(' · ')}</span></span>
                </label>
              })}</div>
            </div>)}
            {!approved && toChoose.length === 0 && routes.length > 0 && <div className="hint" style={{ padding: '6px 12px' }}>All destinations chosen – the plan can be approved.</div>}
          </Card>
          <Card title="Upstream pauses and switches">
            <div className="hint" style={{ padding: '0 12px 6px' }}>Stop sending more people towards the ghats: hold vehicles, pause shuttles, switch routes – in this order.</div>
            <Table rows={[...p.pause.map((q) => ({ ...q, k: q.control })), ...p.switch.map((q, i) => ({ ...q, k: 's' + i })), ...p.measures.map((q, i) => ({ ...q, k: 'm' + i, at_rel: q.at_rel ?? p.evac_start_rel }))].sort((a, b) => a.at_rel - b.at_rel)}
              rowKey={(r) => r.k} cols={[{ h: 'When', r: (r) => <b className="mono">{tmin(r.at_rel)}</b> }, { h: 'Action', r: (r) => r.what }, { h: 'Who', r: (r) => <span className="muted">{r.dept}</span> },
                { h: '', r: (r) => (x.applied?.includes(r.control) ? <Badge v="Low">done</Badge> : approved && r.at_rel <= now ? <Badge v="Medium">due</Badge> : null) }]} />
            <div className="row" style={{ gap: 8, flexWrap: 'wrap', marginTop: 6 }}><span className="chip">Peak at IP <b>{n0(p.cascade_peaks?.IP)}</b></span><span className="chip">OP <b>{p.cascade_peaks?.OP_pct}%</b></span><span className="chip">Boarding queue <b>{n0(p.cascade_peaks?.op_wait)}</b></span><span className="chip">Held on NH <b>{n0(p.cascade_peaks?.nh_hold)}</b> vehicles</span></div>
          </Card>
          <Card title="Change an input live" id="m1-inputs">
            <Inputs inp={x.inputs} busy={busy} onApply={(f) => act(() => api.post('/api/poc/m1/inputs', f), 'Re-forecast with the new inputs')} />
          </Card>
          <Card title="Crowd on the ghats – CCTV" flush>
            <div className="hint" style={{ padding: '0 12px 6px' }}>People counted by cameras on each ghat. “Seen” = share of the ghat the cameras cover.</div>
            <Table rows={x.stages.DETECT.crowd} rowKey={(r) => r.zone} cols={[{ h: 'Ghat', r: (r) => r.zone }, { h: 'p/m²', r: (r) => r.density }, { h: 'People', r: (r) => n0(r.people) }, { h: 'Seen', r: (r) => `${r.coverage}%` }, { h: '', r: (r) => <Badge v={r.status === 'measured' ? 'Low' : 'Critical'}>{r.status}</Badge> }]} />
          </Card>
          <Card title="Tasks" flush>
            <Table rows={x.alerts || []} rowKey={(r) => r.id} empty="No tasks yet" cols={[{ h: 'Task', r: (r) => r.title }, { h: 'Department', r: (r) => r.dept }, { h: 'Status', r: (r) => <Badge v={r.status === 'Closed' || r.status === 'Resolved' ? 'Low' : 'High'}>{r.status}</Badge> }]} />
          </Card>
          <Card title="Sensitivity – latest safe evacuation start (min)" right={<button className="sm" disabled={busy} data-explain="Changes each input up and down by 20% and shows which one moves the evacuation start time the most." onClick={async () => { try { setSens(await run(() => api.get('/api/poc/sensitivity?scenario=m1'))) } catch (e) { toast(e.message, 'danger') } }}>Run sensitivity</button>}>
            {sens ? <Tornado rows={sens.rows} /> : <div className="muted">Each input ±20%</div>}
          </Card>
        </div>
      </div>
    </div>
  )
}
