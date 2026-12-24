import Icon from '../components/Icon'
import React, { useEffect, useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Field, PageHead, Table, useBusy } from '../components/ui'
import { AOI, baseLayers, fc, pt } from '../mapstyle'

// UC-01 – like the flood screen: the twin first recommends sites for the facility (planning rules + AHP, adjusted to the
// live river level and crowd); the planner can then change which components count, their weights and the value of each class.
const fmtUp = (up) => (up == null ? 'above' : `≤ ${up}`)

function ClassTable({ comp, rows, onChange }) {
  const set = (i, j, v) => onChange(rows.map((r, k) => (k === i ? (j === 0 ? [v === '' ? '' : Number(v), r[1]] : [r[0], Number(v)]) : r)))
  return (
    <table className="t suit-cls">
      <thead><tr><th>Class ({comp.unit})</th><th>Value 0–100</th><th /></tr></thead>
      <tbody>
        {rows.map((r, i) => {
          const last = i === rows.length - 1
          return <tr key={i}>
            <td>{last ? <span className="muted">above {rows[i - 1]?.[0] ?? 0}</span>
              : <span className="row" style={{ gap: 4 }}>≤<input type="number" value={r[0]} style={{ width: 80 }} onChange={(e) => set(i, 0, e.target.value)} aria-label="Upper bound" /></span>}</td>
            <td><span className="row" style={{ gap: 6 }}><input type="range" min="0" max="100" step="5" value={r[1]} onChange={(e) => set(i, 1, e.target.value)} aria-label="Class value" /><b style={{ width: 28 }}>{r[1]}</b></span></td>
            <td>{!last && rows.length > 2 && <button className="sm ghost" title="Remove this class" onClick={() => onChange(rows.filter((_, k) => k !== i))}>×</button>}</td>
          </tr>
        })}
      </tbody>
      <tfoot><tr><td colSpan={3}><button className="sm" onClick={() => {
        const f = rows.filter((r) => r[0] != null && r[0] !== ''), lastB = f.length ? Number(f[f.length - 1][0]) : 0
        onChange([...f, [Math.round(lastB * 1.5 || 10), rows[rows.length - 1][1]], rows[rows.length - 1]])
      }}>+ Add class</button></td></tr></tfoot>
    </table>
  )
}

export default function Suitability() {
  const { layers: L, toast } = useLive()
  const P = useAsync(() => api.get('/api/suitability/presets'), []).data
  const [fac, setFac] = useState('medical_camp')
  const [rec, setRec] = useState(null)              // recommendation (components, weights, reasons)
  const [aiRes, setAiRes] = useState(null)          // sites from the recommendation
  const [myRes, setMyRes] = useState(null)          // sites from the planner's own inputs
  const [show, setShow] = useState('ai')
  const [edit, setEdit] = useState(false)
  const [on, setOn] = useState([])                  // chosen components
  const [wts, setWts] = useState({})
  const [cls, setCls] = useState({})
  const [open, setOpen] = useState(null)            // component whose classes are being edited
  const [excl, setExcl] = useState(['river_buffer', 'heritage', 'private'])
  const [n, setN] = useState(5)
  const [minArea, setMinArea] = useState(2000)
  const [pick, setPick] = useState([])
  const [busy, run] = useBusy()
  const res = show === 'mine' && myRes ? myRes : aiRes

  // 1. recommendation + its sites, every time the facility changes
  const fromRec = (r) => {
    setOn(r.components.filter((c) => c.chosen).map((c) => c.key))
    setWts(Object.fromEntries(r.components.map((c) => [c.key, c.weight || 10])))
    setCls(Object.fromEntries(Object.entries(P?.components || {}).map(([k, c]) => [k, c.classes])))
  }
  useEffect(() => {
    if (!P) return
    let stop = false
    setAiRes(null); setMyRes(null); setShow('ai'); setEdit(false)
    run(async () => {
      try {
        const r = await api.get(`/api/suitability/recommend?facility=${fac}`)
        if (stop) return
        setRec(r); fromRec(r)
        const s = await api.post('/api/suitability/run', { facility: fac, n_sites: n, min_area: minArea, exclusions: excl })
        if (!stop) { setAiRes(s); setPick(s.sites.map((x) => x.rank)) }
      } catch (e) { toast(e.message, 'danger') }
    })
    return () => { stop = true }
  }, [fac, !!P])

  const total = on.reduce((a, k) => a + Number(wts[k] || 0), 0)
  const runMine = () => run(async () => {
    try {
      const weights = Object.fromEntries(on.map((k) => [k, Number(wts[k] || 0)]))
      const classes = Object.fromEntries(on.map((k) => [k, cls[k]]))
      const s = await api.post('/api/suitability/run', { facility: fac, components: on, weights, classes, exclusions: excl, n_sites: n, min_area: minArea })
      setMyRes(s); setShow('mine'); setPick(s.sites.map((x) => x.rank))
    } catch (e) { toast(e.message, 'danger') }
  })

  // how many of the planner's sites are also recommended (within 150 m)
  const overlap = useMemo(() => {
    if (!aiRes || !myRes) return null
    const near = (a, b) => Math.hypot(a.x - b.x, a.y - b.y) < 150
    return myRes.sites.filter((m) => aiRes.sites.some((a) => near(a, m))).length
  }, [aiRes, myRes])

  const layers = useMemo(() => {
    if (!L) return []
    const out = [...baseLayers(L)]
    if (res) {
      out.push({ id: 'suit', type: 'fill', data: res.map, paint: { 'fill-color': ['match', ['get', 'class'], 'High', '#2ecc71', 'Medium', '#f1c40f', '#e67e22'], 'fill-opacity': 0.35 }, tooltip: (p) => `Suitability: <b>${p.class}</b>` })
      out.push({ id: 'excl', type: 'fill', data: res.exclusions, paint: { 'fill-color': '#8e44ad', 'fill-opacity': 0.18 }, tooltip: (p) => `Excluded: ${p.exclusion}` })
      if (show === 'mine' && aiRes) out.push({ id: 'aisites', type: 'line', data: fc(aiRes.sites.map((s) => ({ type: 'Feature', geometry: s.geometry, properties: { rank: s.rank } }))), paint: { 'line-color': '#ffffff', 'line-width': 2, 'line-dasharray': [2, 2] }, tooltip: (p) => `Recommended site #${p.rank}` })
      out.push({ id: 'sites', type: 'fill', data: fc(res.sites.map((s) => ({ type: 'Feature', geometry: s.geometry, properties: { rank: s.rank, score: s.score } }))), paint: { 'fill-color': '#00e5ff', 'fill-opacity': 0.5, 'fill-outline-color': '#fff' } })
      out.push({ id: 'sitep', type: 'circle', data: fc(res.sites.map((s) => pt(s.lon, s.lat, { rank: s.rank, score: s.score }))), paint: { 'circle-radius': 10, 'circle-color': '#0b1424', 'circle-stroke-color': '#00e5ff', 'circle-stroke-width': 2 }, tooltip: (p) => `Site #${p.rank} · score ${p.score}` })
    }
    return out
  }, [L, res, show, aiRes])
  const fit = useMemo(() => {
    if (!res?.sites?.length) return null
    const xs = [...res.sites.map((s) => s.lon), AOI['AOI-1'].center[0]], ys = [...res.sites.map((s) => s.lat), AOI['AOI-1'].center[1]]
    return [[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]]
  }, [res])
  const C = P?.components || {}
  const shownW = res?.weights_pct || {}

  return (
    <div className="page">
      <PageHead title="Site suitability of temporary infrastructure" tag={show === 'mine' && myRes ? 'your inputs' : 'AI recommendation'}
        desc="UC-01 · The AI engine first recommends sites for the chosen facility from its planning rules (AHP weights, adjusted to the live river level and crowd). Then change the inputs: choose the components, their weights and the value of each class, and compare your sites with the recommended ones. Every 20 m cell is scored; exclusions are removed; the best areas of the minimum size are picked with spacing."
        actions={<label className="row" style={{ gap: 6 }}>Facility <select value={fac} onChange={(e) => setFac(e.target.value)}>{P && Object.entries(P.facilities || {}).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>} />

      <div className="suit-steps">
        <div className={'suit-step' + (!edit ? ' on' : '')}><b>1</b><div><div className="t">AI recommendation</div><div className="muted">{aiRes ? `${aiRes.sites.length} sites · ${Object.keys(aiRes.weights_pct).length} components` : busy ? 'working…' : '—'}</div></div></div>
        <div className={'suit-step' + (edit ? ' on' : '')}><b>2</b><div><div className="t">Change inputs</div><div className="muted">components · weights · class values</div></div></div>
        <div className={'suit-step' + (myRes ? ' on' : '')}><b>3</b><div><div className="t">Compare & publish</div><div className="muted">{overlap != null ? `${overlap} of ${myRes.sites.length} of your sites also recommended` : 'run your inputs to compare'}</div></div></div>
      </div>

      <div className="split-l">
        <div className="col">
          {!edit && rec && <Card title="Why these components – AI recommendation" right={<Badge v="Low">CR {rec.consistency_ratio}</Badge>}>
            {rec.context.map((c, i) => <div key={i} className="hint" style={{ marginBottom: 6 }}>{c}</div>)}
            <table className="t">
              <thead><tr><th>Component</th><th>Weight</th><th>Why</th></tr></thead>
              <tbody>{rec.components.map((c) => <tr key={c.key} className={c.chosen ? '' : 'muted'}>
                <td>{c.label}</td>
                <td style={{ minWidth: 90 }}>{c.chosen ? <span className="suit-bar"><span style={{ width: `${c.weight}%` }} /><b>{c.weight}%</b></span> : <span className="muted">not used</span>}</td>
                <td style={{ fontSize: 12 }}>{c.reason}</td></tr>)}</tbody>
            </table>
            <details style={{ marginTop: 8, fontSize: 12 }}><summary>How the weights are worked out</summary><div className="muted" style={{ marginTop: 4 }}>{rec.method} λmax {rec.lambda_max}.</div></details>
            <div className="row" style={{ marginTop: 10 }}><button className="primary" onClick={() => setEdit(true)}><Icon name="pencil" size={14} />Change inputs</button></div>
          </Card>}

          {edit && <Card title="Your inputs" right={<button className="sm ghost" onClick={() => rec && fromRec(rec)} title="Put back the recommended components, weights and classes">Reset to recommendation</button>}>
            <h3>Components and weights <span className={Math.round(total) === 100 ? 'muted' : 'sample'}>(sum {total} – scaled to 100 %)</span></h3>
            {Object.entries(C).map(([k, c]) => {
              const sel = on.includes(k)
              return <div key={k} className={'suit-comp' + (sel ? '' : ' off')}>
                <div className="row" style={{ gap: 6 }}>
                  <label className="row grow" style={{ gap: 6, fontSize: 12.5 }} title={c.what}><input type="checkbox" checked={sel} onChange={() => setOn(sel ? on.filter((x) => x !== k) : [...on, k])} />{c.label}</label>
                  <button className="sm ghost" disabled={!sel} onClick={() => setOpen(open === k ? null : k)} title="Edit the value of each class">{open === k ? 'Hide classes' : 'Classes'}</button>
                </div>
                {sel && <div className="row" style={{ gap: 6 }}><input type="range" min="0" max="60" className="grow" value={wts[k] || 0} onChange={(e) => setWts({ ...wts, [k]: Number(e.target.value) })} aria-label={`${c.label} weight`} />
                  <b style={{ width: 34, textAlign: 'right' }}>{total ? Math.round((wts[k] || 0) / total * 100) : 0}%</b></div>}
                {sel && open === k && <><div className="muted" style={{ fontSize: 11.5, margin: '2px 0 4px' }}>{c.what}</div>
                  <ClassTable comp={c} rows={cls[k] || c.classes} onChange={(rows) => setCls({ ...cls, [k]: rows })} /></>}
              </div>
            })}
            <h3 style={{ marginTop: 10 }}>Exclusions</h3>
            {P && Object.entries(P.exclusions).map(([k, l]) => <label key={k} className="row" style={{ fontSize: 13 }}><input type="checkbox" checked={excl.includes(k)} onChange={() => setExcl(excl.includes(k) ? excl.filter((x) => x !== k) : [...excl, k])} />{l}</label>)}
            <div className="form" style={{ marginTop: 10 }}>
              <Field label="Number of sites"><input type="number" value={n} onChange={(e) => setN(Number(e.target.value))} /></Field>
              <Field label="Minimum area m²"><input type="number" value={minArea} onChange={(e) => setMinArea(Number(e.target.value))} /></Field>
            </div>
            <div className="row" style={{ marginTop: 10 }}>
              <button className="primary" disabled={busy || !on.length || !total} onClick={runMine}>{busy ? 'Running…' : <><Icon name="play" size={14} />Run my analysis</>}</button>
              <button onClick={() => setEdit(false)}>Back to recommendation</button>
            </div>
            {!on.length && <div className="warnbox" style={{ marginTop: 8 }}>Choose at least one component.</div>}
          </Card>}
        </div>

        <div className="col">
          <div className="row" style={{ gap: 8 }}>
            <span className="seg">
              <button className={show === 'ai' ? 'on' : ''} onClick={() => setShow('ai')}>Recommended sites</button>
              <button className={show === 'mine' ? 'on' : ''} disabled={!myRes} onClick={() => setShow('mine')}>My sites</button>
            </span>
            {show === 'mine' && aiRes && <span className="muted" style={{ fontSize: 12 }}>dashed white = recommended sites</span>}
            {res && <span className="muted right" style={{ fontSize: 12 }}>{res.cells.toLocaleString('en-IN')} cells, {res.eligible_cells.toLocaleString('en-IN')} eligible · {res.seconds} s · terrain: {res.terrain_source}</span>}
          </div>
          <TwinMap center={AOI['AOI-1'].center} zoom={14.9} layers={layers} fit={fit} style={{ height: 460 }}>
            <div className="map-overlay bl legend">{[['High', '#2ecc71'], ['Medium', '#f1c40f'], ['Low', '#e67e22'], ['Excluded', '#8e44ad'], ['Top sites', '#00e5ff']].map(([k, c]) => <div className="item" key={k}><span className="sw" style={{ background: c }} />{k}</div>)}</div>
          </TwinMap>
          {busy && !res && <div className="hint">Working out the recommendation and scoring every 20 m cell – a few seconds.</div>}
          {res && !res.sites.length && <div className="warnbox">No site meets the minimum area outside the exclusions. Lower the minimum area, untick an exclusion or change the components, then run again.</div>}
          {res && res.sites.length > 0 && <Card title={`${show === 'mine' && myRes ? 'Your' : 'Recommended'} sites (${res.sites.length}) – cyan on the map`} flush
            right={['R7', 'R8'].includes(auth.user.role) && <button className="sm" onClick={async () => { try { const r = await api.post('/api/suitability/publish', { run_id: res.run_id, ranks: pick }); toast(`Published ${r.published.length} site(s) as Planned`, 'ok') } catch (e) { toast(e.message, 'danger') } }}>Publish {pick.length} as Planned</button>}>
            <Table rows={res.sites} rowKey={(s) => s.rank} cols={[
              { k: 'pick', h: '', r: (s) => <input type="checkbox" checked={pick.includes(s.rank)} onChange={() => setPick(pick.includes(s.rank) ? pick.filter((x) => x !== s.rank) : [...pick, s.rank])} /> },
              { h: '#', k: 'rank' }, { h: 'Score', r: (s) => <b>{s.score}</b> }, { h: 'Area', r: (s) => `${s.area_m2} m²` },
              ...Object.keys(shownW).map((k) => ({ k: `c_${k}`, h: <span title={`${C[k]?.label} – weight ${shownW[k]} %`}>{(C[k]?.label || k).split(' (')[0]}</span>,
                r: (s) => <span title={`value ${s.breakdown[k]} / 100`}>{s.raw?.[k] != null ? `${s.raw[k].toLocaleString('en-IN')} ` : ''}<span className="muted" style={{ fontSize: 11 }}>{(res.units?.[k] || '').split(' ')[0]} · {s.breakdown[k]}</span></span> })),
            ]} /></Card>}
        </div>
      </div>
    </div>
  )
}
