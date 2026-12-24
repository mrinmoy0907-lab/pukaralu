import Icon from './Icon'
import React, { useState, useEffect } from 'react'
import { exportReport, exportGeoJSON, exportTables, getMe } from './Report'

export const Badge = ({ v, children, title }) => (
  <span className={'badge b-' + String(v || '').split(' ')[0]} title={title}>{children ?? v}</span>
)

export const Card = ({ title, right, children, className = '', style, flush, id }) => (
  <div className={'card ' + (flush ? 'flush ' : '') + className} style={style} id={id}>
    {(title || right) && (
      <div className="card-title">
        {typeof title === 'string' ? <h2>{title}</h2> : title}
        <div className="right">{right}</div>
      </div>
    )}
    {children}
  </div>
)

export const Kpi = ({ label, value, sub, color, x }) => (
  <div className="kpi" data-explain={x} data-explain-info={x ? '' : undefined} data-explain-title={x ? label : undefined}>
    <div className="label">{label}</div>
    <div className="value" style={color ? { color } : null}>{value}</div>
    {sub && <div className="sub">{sub}</div>}
  </div>
)

// header: process / use-case code chip (from the description), title, a SIM tag where data is sample, one-line purpose
export const PageHead = ({ title, actions, tag }) => (
  <div className="page-head">
    <h1>{title}{tag && <span className="ph-tag">{tag}</span>}</h1>
    {actions && <div className="actions">{actions}</div>}
  </div>
)

// Export what the page shows: a report (maps, figures, charts, tables), the map data, or the tables
export function ExportMenu({ label = 'Export' }) {
  const [open, setOpen] = useState(false)
  const [ok, setOk] = useState(true)
  const [msg, setMsg] = useState(null)
  useEffect(() => { getMe().then((m) => setOk(!m?.access || m.access.export !== 'none')) }, [])
  useEffect(() => { const h = () => setOpen(false); if (open) window.addEventListener('click', h); return () => window.removeEventListener('click', h) }, [open])
  if (!ok) return null
  const run = async (f, none) => { setOpen(false); const r = await f(); if (r === false) { setMsg(none); setTimeout(() => setMsg(null), 3000) } }
  return (
    <span className="export-menu" onClick={(e) => e.stopPropagation()}>
      <button onClick={() => setOpen(!open)} aria-haspopup="menu" aria-expanded={open}><Icon name="download" size={14} />{label}</button>
      {open && <div className="menu" role="menu">
        <button onClick={() => run(exportReport)}><Icon name="doc" size={14} />Report – map, figures & tables (print / PDF)</button>
        <button onClick={() => run(exportGeoJSON, 'No map data on this page')}><Icon name="layers" size={14} />Map data (GeoJSON)</button>
        <button onClick={() => run(exportTables, 'No tables on this page')}><Icon name="data" size={14} />Tables (Excel)</button>
      </div>}
      {msg && <span className="export-msg">{msg}</span>}
    </span>
  )
}

export function Tabs({ tabs, value, onChange }) {
  return (
    <div className="tabs">
      {tabs.map((t) => (
        <button key={t.id || t} className={(t.id || t) === value ? 'on' : ''} onClick={() => onChange(t.id || t)} data-explain={t.x} data-explain-quiet={t.x ? '' : undefined}>{t.label || t}</button>
      ))}
    </div>
  )
}

export function Modal({ title, onClose, children, actions }) {
  return (
    <div className="modal-bg" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal">
        <div className="row" style={{ marginBottom: 10 }}>
          <h2 style={{ margin: 0 }}>{title}</h2>
          <button className="ghost right sm" aria-label="Close" onClick={onClose}><Icon name="close" size={14} /></button>
        </div>
        {children}
        {actions && <div className="row" style={{ justifyContent: 'flex-end', marginTop: 12 }}>{actions}</div>}
      </div>
    </div>
  )
}

export const Bar = ({ pct, color }) => (
  <div className="bar"><span style={{ width: Math.max(0, Math.min(100, pct || 0)) + '%', background: color || 'var(--accent-2)' }} /></div>
)

export const Empty = ({ children }) => <div className="empty">{children}</div>

export function Field({ label, children, full, x }) {
  const kid = x && React.isValidElement(children) ? React.cloneElement(children, { 'data-explain': x, 'data-explain-title': label }) : children
  return <label className={'field' + (full ? ' full' : '')}>{label}{kid}</label>
}

/** Minimal responsive SVG line chart. series: [{name, color, points:[[x,y]], dash, area}] */
export function LineChart({ series = [], height = 160, yMax, yMin = 0, hlines = [], xFormat = (x) => x, yFormat = (y) => y, vline }) {
  const [hover, setHover] = useState(null)
  const W = 600, H = height, P = { l: 34, r: 8, t: 8, b: 20 }
  const all = series.flatMap((s) => s.points)
  if (!all.length) return <div className="empty" style={{ height }}>No data yet</div>
  const xs = all.map((p) => p[0])
  const x0 = Math.min(...xs), x1 = Math.max(...xs) || x0 + 1
  const ymax = yMax ?? Math.max(...all.map((p) => p[1]), ...hlines.map((h) => h.y), 0.1) * 1.1
  const sx = (x) => P.l + ((x - x0) / (x1 - x0 || 1)) * (W - P.l - P.r)
  const sy = (y) => H - P.b - ((y - yMin) / (ymax - yMin || 1)) * (H - P.t - P.b)
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => yMin + f * (ymax - yMin))
  const onMove = (e) => {
    const r = e.currentTarget.getBoundingClientRect()
    const x = x0 + ((e.clientX - r.left) / r.width * W - P.l) / (W - P.l - P.r) * (x1 - x0)
    setHover(x)
  }
  return (
    <div style={{ position: 'relative' }}>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} preserveAspectRatio="none" onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
        {ticks.map((t, i) => (
          <g key={i}>
            <line x1={P.l} x2={W - P.r} y1={sy(t)} y2={sy(t)} style={{ stroke: 'var(--chart-grid)' }} strokeWidth="1" />
            <text x={P.l - 4} y={sy(t) + 3} style={{ fill: 'var(--chart-text)' }} fontSize="10" textAnchor="end">{yFormat(Math.round(t * 10) / 10)}</text>
          </g>
        ))}
        {hlines.map((h, i) => (
          <g key={'h' + i}>
            <line x1={P.l} x2={W - P.r} y1={sy(h.y)} y2={sy(h.y)} stroke={h.color} strokeDasharray="4 3" strokeWidth="1" />
            <text x={W - P.r - 2} y={sy(h.y) - 3} fill={h.color} fontSize="9.5" textAnchor="end">{h.label}</text>
          </g>
        ))}
        {vline != null && <line x1={sx(vline)} x2={sx(vline)} y1={P.t} y2={H - P.b} style={{ stroke: 'var(--accent)' }} strokeWidth="1.5" />}
        {series.map((s, i) => {
          const d = s.points.map((p, j) => `${j ? 'L' : 'M'}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join('')
          return (
            <g key={i}>
              {s.area && s.points.length > 1 && <path d={`${d}L${sx(s.points.at(-1)[0])},${sy(yMin)}L${sx(s.points[0][0])},${sy(yMin)}Z`} fill={s.color} opacity="0.12" />}
              <path d={d} fill="none" stroke={s.color} strokeWidth={s.width || 2} strokeDasharray={s.dash ? '5 4' : undefined} vectorEffect="non-scaling-stroke" />
            </g>
          )
        })}
        <text x={P.l} y={H - 5} style={{ fill: 'var(--chart-text)' }} fontSize="10">{xFormat(x0)}</text>
        <text x={W - P.r} y={H - 5} style={{ fill: 'var(--chart-text)' }} fontSize="10" textAnchor="end">{xFormat(x1)}</text>
        {hover != null && <line x1={sx(hover)} x2={sx(hover)} y1={P.t} y2={H - P.b} style={{ stroke: 'var(--chart-text)' }} strokeWidth="1" opacity="0.5" />}
      </svg>
      {hover != null && (
        <div className="map-overlay" style={{ top: 4, left: 40, pointerEvents: 'none' }}>
          <div className="mono">{xFormat(hover)}</div>
          {series.map((s, i) => {
            const p = s.points.reduce((b, q) => (Math.abs(q[0] - hover) < Math.abs(b[0] - hover) ? q : b), s.points[0])
            return <div key={i}><span className="dot" style={{ background: s.color }} /> {s.name}: <b>{yFormat(Math.round(p[1] * 100) / 100)}</b></div>
          })}
        </div>
      )}
      <div className="row" style={{ gap: 12, fontSize: 11.5, color: 'var(--muted)' }}>
        {series.map((s, i) => <span key={i}><span className="dot" style={{ background: s.color }} /> {s.name}</span>)}
      </div>
    </div>
  )
}

export function Table({ cols, rows, onRow, selected, empty = 'No rows', maxHeight, rowKey = (r, i) => r.id ?? i }) {
  return (
    <div className="scroll" style={{ maxHeight }}>
      <table className="t">
        <thead><tr>{cols.map((c) => <th key={c.k || c.h} style={c.w ? { width: c.w } : null}>{c.h}</th>)}</tr></thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={cols.length} className="muted">{empty}</td></tr>}
          {rows.map((r, i) => (
            <tr key={rowKey(r, i)} className={(onRow ? 'click ' : '') + (selected && selected === rowKey(r, i) ? 'sel' : '')} onClick={onRow ? () => onRow(r) : undefined}>
              {cols.map((c) => <td key={c.k || c.h}>{c.r ? c.r(r) : r[c.k]}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function useBusy() {
  const [busy, setBusy] = useState(false)
  const run = async (fn) => { setBusy(true); try { return await fn() } finally { setBusy(false) } }
  return [busy, run]
}
