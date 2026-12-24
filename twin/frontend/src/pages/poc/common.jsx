import React, { useEffect, useRef, useState } from 'react'
import { Badge } from '../../components/ui'

export const STAGES = ['DETECT', 'CONNECT', 'FORESEE', 'AI ENGINE', 'ENABLE', 'ACT']

export const n0 = (x) => (x == null ? '—' : Math.round(x).toLocaleString('en-IN'))
export const n1 = (x) => (x == null ? '—' : (Math.round(x * 10) / 10).toLocaleString('en-IN'))
export const tmin = (m) => (m == null ? '—' : `T${m >= 0 ? '+' : '−'}${Math.abs(Math.round(m))} min`)
// short form for chart axes (the axis says the unit)
export const tax = (m) => (m == null ? '—' : `T${m >= 0 ? '+' : '−'}${Math.abs(Math.round(m))}m`)

/** Six-stage walkthrough: stepper + the selected stage's detail (render prop). */
export function SixStages({ stages, render }) {
  const [k, setK] = useState('DETECT')
  if (!stages) return null
  const s = stages[k] || {}
  return (
    <div className="six">
      <div className="six-steps" role="tablist">
        {STAGES.map((id, i) => (
          <button key={id} role="tab" aria-selected={k === id} className={k === id ? 'on' : ''} onClick={() => setK(id)}>
            <span className="six-n">{i + 1}</span><span className="six-l">{id}</span>
          </button>
        ))}
      </div>
      <div className="six-body">
        <div style={{ fontWeight: 600, marginBottom: 8 }}>{s.summary}</div>
        {render && render(k, s)}
      </div>
    </div>
  )
}

/** Chevron polygons along a line (flow direction arrows on the map). */
export function chevrons(coords, { every = 0.12, size = 0.0016, props = {}, phase = 0.5 } = {}) {
  const out = []
  if (!coords || coords.length < 2) return out
  const seg = []
  let L = 0
  for (let i = 1; i < coords.length; i++) {
    const [x0, y0] = coords[i - 1], [x1, y1] = coords[i]
    const d = Math.hypot(x1 - x0, (y1 - y0))
    seg.push({ x0, y0, x1, y1, d, s: L })
    L += d
  }
  const step = Math.max(L * every, 1e-6)
  for (let at = step * (phase % 1); at < L; at += step) {
    const g = seg.find((q) => at >= q.s && at <= q.s + q.d) || seg.at(-1)
    const f = (at - g.s) / (g.d || 1)
    const x = g.x0 + (g.x1 - g.x0) * f, y = g.y0 + (g.y1 - g.y0) * f
    const ux = (g.x1 - g.x0) / (g.d || 1), uy = (g.y1 - g.y0) / (g.d || 1)
    const px = -uy, py = ux
    const s = size
    out.push({ type: 'Feature', properties: props, geometry: { type: 'Polygon', coordinates: [[
      [x + ux * s, y + uy * s], [x - ux * s * 0.6 + px * s * 0.8, y - uy * s * 0.6 + py * s * 0.8], [x - ux * s * 0.2, y - uy * s * 0.2],
      [x - ux * s * 0.6 - px * s * 0.8, y - uy * s * 0.6 - py * s * 0.8], [x + ux * s, y + uy * s]]] } })
  }
  return out
}

/** Operator process rail: DETECT → CONNECT → FORESEE → AI ENGINE → ENABLE → ACT.
 *  Each step shows its live figure and, where the operator has something to do, the button for it.
 *  state: 'done' | 'now' | 'todo'. The 'now' step is the next thing to do. */
export function Workflow({ steps = [], who }) {
  const now = steps.find((s) => s.state === 'now')
  return (
    <div className="wf-wrap">
      {now && <div className="wf-next"><span className="wf-pulse" /><span className="muted">Next</span><b>{now.action?.label || now.label}</b>{now.who && <span className="chip">{now.who}</span>}
        {now.action && <button className="primary sm" disabled={now.action.disabled} onClick={now.action.onClick} data-explain={now.action.x} data-explain-do={now.action.do}>{now.action.label}</button>}</div>}
      <div className="wf" role="list">
        {steps.map((s, i) => (
          <div key={s.k} role="listitem" className={`wf-step ${s.state}`} data-explain={s.x} data-explain-info={s.x ? '' : undefined} data-explain-title={s.x ? s.k : undefined}>
            <div className="wf-h"><span className="wf-n">{s.state === 'done' ? '✓' : i + 1}</span><span>{s.k}</span></div>
            <div className="wf-v">{s.value}</div>
            {s.sub && <div className="wf-s">{s.sub}</div>}
            {s.action && <button className={`sm ${s.state === 'now' ? 'primary' : ''}`} disabled={s.action.disabled} onClick={s.action.onClick} data-explain={s.action.x} data-explain-do={s.action.do}>{s.action.label}</button>}
            {i < steps.length - 1 && <span className="wf-arrow" aria-hidden="true" />}
          </div>
        ))}
      </div>
    </div>
  )
}

/** Map legend that folds away to a small button (state remembered per legend). */
export function MapLegend({ id, title, pos = 'tl', style, children }) {
  const key = `pdt_legend_${id}`
  const [open, setOpen] = useState(() => { try { return localStorage.getItem(key) !== '0' } catch { return true } })
  const flip = () => { setOpen(!open); try { localStorage.setItem(key, open ? '0' : '1') } catch { /* ignore */ } }
  return (
    <div className={`map-overlay ${pos} legend${open ? '' : ' folded'}`} style={open ? style : undefined}>
      <button className="legend-tog" onClick={flip} aria-expanded={open} title={open ? 'Hide legend' : 'Show legend'}>
        <b>{title}</b><span aria-hidden="true">{open ? '–' : '+'}</span>
      </button>
      {open && children}
    </div>
  )
}

export const SimTag = () => <Badge v="Medium" title="All feeds in the POC are simulated">SIM</Badge>

export function Spark({ values = [], color = 'var(--accent)', height = 28, width = 120, max }) {
  if (!values.length) return null
  const m = max ?? Math.max(...values, 1)
  const d = values.map((v, i) => `${i ? 'L' : 'M'}${(i / Math.max(values.length - 1, 1) * width).toFixed(1)},${(height - (v / m) * (height - 2) - 1).toFixed(1)}`).join('')
  return <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true"><path d={d} fill="none" stroke={color} strokeWidth="1.6" /></svg>
}

/** Horizontal tornado chart for one-at-a-time sensitivity (±20 %). */
export function Tornado({ rows = [], unit = 'min' }) {
  if (!rows.length) return <div className="empty">No sensitivity yet</div>
  const m = Math.max(...rows.flatMap((r) => [Math.abs(r.low), Math.abs(r.high)]), 1)
  return (
    <div className="tornado">
      {rows.map((r) => (
        <div className="tr-row" key={r.input}>
          <div className="tr-l">{r.input}</div>
          <div className="tr-bar">
            <div className="tr-axis" />
            {[['low', '−20%', '#3498db'], ['high', '+20%', '#e67e22']].map(([k, l, c]) => {
              const v = r[k]
              const w = Math.abs(v) / m * 50
              return <div key={k} title={`${l}: ${v > 0 ? '+' : ''}${v} ${unit}`} style={{ position: 'absolute', top: k === 'low' ? 2 : 11, height: 8, background: c, borderRadius: 2, width: `${w}%`, left: v >= 0 ? '50%' : `${50 - w}%` }} />
            })}
          </div>
          <div className="tr-v mono">{r.swing} {unit}</div>
        </div>
      ))}
      <div className="row hint" style={{ gap: 14 }}><span><span className="dot" style={{ background: '#3498db' }} /> input −20%</span><span><span className="dot" style={{ background: '#e67e22' }} /> input +20%</span></div>
    </div>
  )
}


/** Map size the user can change: width (share of the two-column split) and height, with sliders, drag handles and
 *  "full width". Remembered per page. Returns the grid style for the split, the map style and the controls. */
export function useMapSize(key, def = { w: 55, h: 520 }) {
  const read = () => { try { return { ...def, ...JSON.parse(localStorage.getItem(`pdt_mapsize_${key}`) || '{}') } } catch { return def } }
  const [sz, setSz] = useState(read)
  const set = (v) => { const n = { ...sz, ...v }; setSz(n); try { localStorage.setItem(`pdt_mapsize_${key}`, JSON.stringify(n)) } catch {} }
  const full = sz.w >= 96
  const split = full ? { gridTemplateColumns: 'minmax(0,1fr)' } : { gridTemplateColumns: `minmax(0, ${sz.w}fr) 10px minmax(0, ${100 - sz.w}fr)`, columnGap: 0 }
  const wrapRef = useRef(null)
  const drag = (axis) => (e) => {
    e.preventDefault()
    const box = wrapRef.current?.getBoundingClientRect()
    const y0 = e.clientY, h0 = sz.h
    const move = (ev) => {
      if (axis === 'x' && box) set({ w: Math.max(35, Math.min(80, ((ev.clientX - box.left) / box.width) * 100)) })
      if (axis === 'y') set({ h: Math.max(320, Math.min(1400, h0 + ev.clientY - y0)) })
    }
    const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up) }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }
  useEffect(() => { const t = setTimeout(() => window.dispatchEvent(new Event('resize')), 60); return () => clearTimeout(t) }, [sz.w, sz.h])
  const controls = (
    <div className="mapsize" role="group" aria-label="Map size">
      <span className="muted">Map size</span>
      <label>Width <input type="range" min={35} max={100} value={Math.round(sz.w)} onChange={(e) => set({ w: Number(e.target.value) })} aria-label="Map width" /></label>
      <label>Height <input type="range" min={320} max={1400} step={20} value={sz.h} onChange={(e) => set({ h: Number(e.target.value) })} aria-label="Map height" /></label>
      <button className="sm" onClick={() => set(full ? { w: def.w } : { w: 100, h: Math.max(sz.h, Math.round(window.innerHeight * 0.78)) })}>{full ? 'Side by side' : 'Full width'}</button>
      <button className="sm ghost" onClick={() => set(def)}>Reset</button>
    </div>
  )
  const splitter = full ? null : <div className="split-drag" onPointerDown={drag('x')} title="Drag to make the map wider or narrower" role="separator" aria-orientation="vertical" />
  const hHandle = <div className="h-drag" onPointerDown={drag('y')} title="Drag to make the map taller or shorter" role="separator" aria-orientation="horizontal"><span /></div>
  return { wrapRef, split, mapStyle: { height: sz.h, minHeight: 320 }, controls, splitter, hHandle, full }
}
