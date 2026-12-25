import React, { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import { useAsync, useLive } from '../../store'
import { Badge, Card, Kpi, PageHead, Table } from '../../components/ui'
import { n0, SimTag } from './common'

const COL = { road: '#f05a14', local: '#4f5b6b', sadhugram: '#f6a96b', train: '#8a96a6', dropoff: '#b9c3cf', Rajamahendravaram: '#f05a14', Kovvur: '#3d4654' }
const CH_NAME = { local: 'Local population', sadhugram: 'Gowthami riverfront', train: 'Train', road: 'Road' }
const L = (x) => (x == null ? '—' : `${(Math.round(x * 100) / 100).toFixed(2)} L`)
const ICON = { arrival: '🚆', op: '🅿', shuttle: '🚌', ip: '🚶', holding: '👥', ghat: '🛕' }
const FIELDS = [
  ['total_l', 'Snanam-seeking pilgrims', 'L', 1],
  ['local_l', 'Local population (walk-in)', 'L', 0.5],
  ['sadhugram_l', 'Gowthami riverfront (Gowthami Ghat)', 'L', 0.5],
  ['train_l', 'Train arrivals', 'L', 0.5],
  ['dropoff_pct', 'Road drop-off / direct walk', '%', 0.5],
  ['rajahmundry_pct', 'Share to Rajamahendravaram ghats', '%', 1],
  ['stay_home_l', 'Stay home (not routed)', 'L', 0.5],
  ['emergency_l', 'Emergency (not routed)', 'L', 0.5],
]

/* ----------------------------------------------------------------------------- access chain */
function AccessChain({ chain, churn, live, onOpen }) {
  return (
    <div className="ac" role="list">
      {chain.map((s, i) => {
        const lv = live?.[s.id]
        return (
          <React.Fragment key={s.id}>
            <button className={`ac-step ${s.id}`} role="listitem" onClick={() => onOpen(s.id)} title={`Open ${s.name} on the live corridor`}>
              <div className="ac-h"><span className="ac-n">{i + 1}</span><span className="ac-i" aria-hidden="true">{ICON[s.id]}</span></div>
              <div className="ac-name">{s.name}</div>
              <div className="ac-where">{s.where}</div>
              {lv && <div className="ac-live"><b>{lv.value}</b><span>{lv.sub}</span>
                {lv.pct != null && <span className="ac-bar"><span style={{ width: `${Math.min(lv.pct, 100)}%`, background: lv.pct >= 85 ? 'var(--critical)' : lv.pct >= 70 ? 'var(--high)' : 'var(--ok)' }} /></span>}</div>}
              <div className="ac-rule">{s.rule}</div>
              <div className="ac-dept">{s.dept}</div>
            </button>
          </React.Fragment>
        )
      })}
    </div>
  )
}

/* ----------------------------------------------------------------------------- footfall flow (sankey) */
function FootfallFlow({ d, hover, setHover }) {
  const W = 920, H = 340, top = 14, nodeW = 16
  const f = d.flow, ch = f.channels, tot = f.total || 1
  const order = ['local', 'sadhugram', 'train', 'road']
  const gapC = 14, k = (H - top * 2 - gapC * 3) / tot
  const xT = 150, xC = 430, xN = 780
  // channel boxes
  let y = top
  const cb = {}
  order.forEach((c) => { const h = Math.max(ch[c].total * k, 2); cb[c] = { y, h }; y += h + gapC })
  // node boxes
  const nN = d.build.Rajamahendravaram.total * k, nT = d.build.Kovvur.total * k
  const nodeGap = H - top * 2 - nN - nT
  const nb = { Rajamahendravaram: { y: top, h: nN }, Kovvur: { y: top + nN + nodeGap, h: nT } }
  // total box
  const tb = { y: top, h: tot * k + gapC * 3 }
  const band = (x0, y0, x1, y1, h) => {
    const m = (x0 + x1) / 2
    return `M${x0},${y0} C${m},${y0} ${m},${y1} ${x1},${y1} L${x1},${y1 + h} C${m},${y1 + h} ${m},${y0 + h} ${x0},${y0 + h} Z`
  }
  const bands = []
  // total -> channels (spread the total box over the same gaps)
  order.forEach((c) => bands.push({ key: `t-${c}`, ch: c, d: band(xT + nodeW, cb[c].y, xC, cb[c].y, cb[c].h), col: COL[c], tip: `${CH_NAME[c]}: ${L(ch[c].total)}` }))
  // channels -> nodes
  const nOff = { Rajamahendravaram: nb.Rajamahendravaram.y, Kovvur: nb.Kovvur.y }
  order.forEach((c) => {
    let cy = cb[c].y
    const outs = c === 'road'
      ? [['Rajamahendravaram', ch.road.rajahmundry, COL.road, 'via parking'], ['Kovvur', ch.road.kovvur, COL.road, 'via parking'], ['Rajamahendravaram', ch.road.dropoff_rajahmundry, COL.dropoff, 'drop-off / walk'], ['Kovvur', ch.road.dropoff_kovvur, COL.dropoff, 'drop-off / walk']]
      : [['Rajamahendravaram', ch[c].rajahmundry, COL[c], ''], ['Kovvur', ch[c].kovvur, COL[c], '']]
    outs.forEach(([n, v, col, how]) => {
      if (!v) return
      const h = v * k
      bands.push({ key: `${c}-${n}-${how}`, ch: c, d: band(xC + nodeW, cy, xN, nOff[n], h), col, tip: `${CH_NAME[c]} → ${n}${how ? ` (${how})` : ''}: ${L(v)}` })
      cy += h; nOff[n] += h
    })
  })
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="sankey" role="img" aria-label="Footfall flow from arrival channel to the ghats">
      {bands.map((b) => <path key={b.key} d={b.d} fill={b.col} opacity={hover && hover !== b.ch ? 0.12 : 0.42} onMouseEnter={() => setHover(b.ch)} onMouseLeave={() => setHover(null)}><title>{b.tip}</title></path>)}
      <rect x={xT} y={tb.y} width={nodeW} height={tb.h} rx="3" fill="var(--text)" />
      <text x={xT - 10} y={tb.y + tb.h / 2 - 8} textAnchor="end" className="sk-l">Snanam-seeking pilgrims</text>
      <text x={xT - 10} y={tb.y + tb.h / 2 + 14} textAnchor="end" className="sk-v">{L(f.total)}</text>
      {order.map((c) => (
        <g key={c} onMouseEnter={() => setHover(c)} onMouseLeave={() => setHover(null)}>
          <rect x={xC} y={cb[c].y} width={nodeW} height={cb[c].h} rx="2" fill={COL[c]} />
          <text x={xC + nodeW + 8} y={cb[c].y + cb[c].h / 2 + (cb[c].h < 18 ? 4 : -2)} className="sk-l">{CH_NAME[c]} <tspan className="sk-v2">{L(ch[c].total)}</tspan></text>
          {cb[c].h >= 18 && <text x={xC + nodeW + 8} y={cb[c].y + cb[c].h / 2 + 13} className="sk-s">{ch[c].path}</text>}
        </g>
      ))}
      {['Rajamahendravaram', 'Kovvur'].map((n) => (
        <g key={n}>
          <rect x={xN} y={nb[n].y} width={nodeW} height={nb[n].h} rx="3" fill={COL[n]} />
          <text x={xN + nodeW + 10} y={nb[n].y + nb[n].h / 2 - 6} className="sk-l">{n} ghats</text>
          <text x={xN + nodeW + 10} y={nb[n].y + nb[n].h / 2 + 16} className="sk-v">{L(d.build[n].total)}</text>
        </g>
      ))}
    </svg>
  )
}

/* ----------------------------------------------------------------------------- ghat demand build-up */
function BuildUp({ build, hover, setHover }) {
  const max = Math.max(build.Rajamahendravaram.total, build.Kovvur.total) * 1.05
  return (
    <div className="bu">
      {['Rajamahendravaram', 'Kovvur'].map((n) => (
        <div key={n} className="bu-row">
          <div className="bu-n">{n}</div>
          <div className="bu-bar">
            {build[n].parts.filter((p) => p.value > 0).map((p) => (
              <span key={p.id} style={{ width: `${(p.value / max) * 100}%`, background: COL[p.id], opacity: hover && hover !== (p.id === 'dropoff' ? 'road' : p.id) ? 0.25 : 1 }}
                title={`${p.label}: ${L(p.value)}`} onMouseEnter={() => setHover(p.id === 'dropoff' ? 'road' : p.id)} onMouseLeave={() => setHover(null)} />
            ))}
            <b className="bu-t">{L(build[n].total)}</b>
          </div>
        </div>
      ))}
      <div className="bu-key">{['road', 'local', 'sadhugram', 'train', 'dropoff'].map((id) => <span key={id}><i style={{ background: COL[id] }} />{build.Rajamahendravaram.parts.find((p) => p.id === id).label}</span>)}</div>
    </div>
  )
}

/* ----------------------------------------------------------------------------- corridors */
function CorridorWheel({ rows, sel, setSel, onPoc }) {
  const SW = 640, SH = 420, cx = SW / 2, c = SH / 2, R0 = 46, R1 = 150
  const vmax = Math.max(...rows.map((r) => r.vehicles))
  const lmax = Math.max(...rows.map((r) => r.per_lane))
  const lcol = (x) => (x / lmax >= 0.85 ? 'var(--critical)' : x / lmax >= 0.6 ? 'var(--high)' : 'var(--ok)')
  return (
    <svg viewBox={`0 0 ${SW} ${SH}`} className="wheel" role="img" aria-label="Road corridors into Rajamahendravaram">
      <circle cx={cx} cy={c} r={R1 + 6} fill="none" stroke="var(--line)" strokeDasharray="3 4" />
      {rows.map((r) => {
        const a = ((r.bearing - 90) * Math.PI) / 180
        const x0 = cx + Math.cos(a) * R0, y0 = c + Math.sin(a) * R0, x1 = cx + Math.cos(a) * R1, y1 = c + Math.sin(a) * R1
        const lx = cx + Math.cos(a) * (R1 + 16), ly = c + Math.sin(a) * (R1 + 16)
        const w = 3 + (r.vehicles / vmax) * 15
        const on = sel === r.id
        const anchor = Math.abs(Math.cos(a)) < 0.3 ? 'middle' : Math.cos(a) > 0 ? 'start' : 'end'
        return (
          <g key={r.id} className="wh-spoke" onMouseEnter={() => setSel(r.id)} onClick={() => (r.poc ? onPoc() : setSel(r.id))} style={{ cursor: 'pointer', opacity: sel && !on ? 0.75 : 1 }}>
            {r.poc && <line x1={x0} y1={y0} x2={x1} y2={y1} stroke="var(--accent)" strokeWidth={w + 8} strokeLinecap="round" opacity=".25" />}
            <line x1={x0} y1={y0} x2={x1} y2={y1} stroke={lcol(r.per_lane)} strokeWidth={w} strokeLinecap="round" />
            {Array.from({ length: r.lanes }).map((_, i) => <circle key={i} cx={x1 - Math.cos(a) * (10 + i * 9)} cy={y1 - Math.sin(a) * (10 + i * 9)} r="2.2" fill="var(--panel)" />)}
            <text x={lx} y={ly - 2} textAnchor={anchor} className="wh-l">{r.entry}{r.poc ? ' · POC' : ''}</text>
            <text x={lx} y={ly + 12} textAnchor={anchor} className="wh-s">{n0(r.vehicles)} veh · {n0(r.per_lane)}/lane</text>
          </g>
        )
      })}
      <circle cx={cx} cy={c} r={R0 - 4} fill="var(--panel-2)" stroke="var(--line)" />
      <text x={cx} y={c - 2} textAnchor="middle" className="wh-c">Rajamahendravaram</text>
      <text x={cx} y={c + 14} textAnchor="middle" className="wh-s">ghats</text>
    </svg>
  )
}

export default function PocDemand() {
  const nav = useNavigate()
  const { toast } = useLive()
  const base = useAsync(() => api.get('/api/poc/demand'), [], 20000)
  const [inp, setInp] = useState(null)
  const [calc, setCalc] = useState(null)
  const [hover, setHover] = useState(null)
  const [sel, setSel] = useState('mumbai')
  const t = useRef()
  const d = calc ? { ...calc, live: base.data?.live || calc.live } : base.data
  useEffect(() => { if (base.data && !inp) setInp(base.data.inputs) }, [base.data, inp])
  const change = (k, v) => {
    const next = { ...inp, [k]: v }
    setInp(next)
    clearTimeout(t.current)
    t.current = setTimeout(async () => {
      try { setCalc(await api.post('/api/poc/demand', { inputs: next })) } catch (e) { toast(e.message, 'danger') }
    }, 250)
  }
  const reset = () => { setInp(d.defaults); setCalc(null) }
  const edited = useMemo(() => d && inp && Object.keys(d.defaults).some((k) => Number(inp[k]) !== d.defaults[k]), [d, inp])
  const openM0 = () => nav('/poc/m0')
  if (!d || !inp) return <div className="page"><PageHead title="Peak-day Demand" tag="Maha Pushkara Snanam" desc="Loading the footfall model…" /></div>
  const ch = d.flow.channels
  const mum = d.corridors.find((c) => c.poc)
  const selRow = d.corridors.find((c) => c.id === sel)
  return (
    <div className="page">
      <PageHead title="Peak-day Demand" tag="Maha Pushkara Snanam · Rajamahendravaram + Kovvur"
        actions={<>{edited && <Badge v="High">what-if</Badge>}{edited && <button className="btn sm" onClick={reset}>Reset to plan</button>}<button className="btn sm primary" onClick={openM0}>Open the live corridor</button><SimTag /></>} />

      <Card title="How pilgrims move – access chain on peak days" right={<span className="muted" style={{ fontSize: 12 }}>live on the NH-16 (Vijayawada) corridor · click a stage to open it</span>}>
        <AccessChain chain={d.chain} churn={d.churn} live={d.live} onOpen={openM0} />
        <div className="ac-churn"><b>High-churn interfaces</b> (orange arrows){Object.values(d.churn).map((c) => <span key={c}>{c}</span>)}</div>
        <div className="ac-path">Arrival → OP → APSRTC shuttle → IP → pedestrian corridor / e-rickshaw → holding areas → ghat → egress</div>
      </Card>

      <div className="kpis">
        <Kpi label="Snanam-seeking pilgrims" value={L(d.flow.total)} sub={`+ ${L(d.flow.not_routed.stay_home + d.flow.not_routed.emergency)} not routed`} />
        <Kpi label="Rajamahendravaram ghat demand" value={L(d.build.Rajamahendravaram.total)} sub={`${d.build.Rajamahendravaram.via_parking_pct}% through parking`} color={COL.Rajamahendravaram} />
        <Kpi label="Kovvur ghat demand" value={L(d.build.Kovvur.total)} sub={`${d.build.Kovvur.via_parking_pct}% through parking`} />
        <Kpi label="Drop-off / direct walk" value={L(ch.road.dropoff)} sub="bypasses parking – needs drop-off bays" color="var(--high)" />
        <Kpi label="Road vehicles to Rajamahendravaram" value={n0(d.corridor_total.vehicles)} sub={`${n0(d.corridor_total.footfall)} pilgrims · ${d.car_share_pct}% cars`} />
      </div>

      <div className="split-poc" style={{ gridTemplateColumns: 'minmax(0, 2.2fr) minmax(260px, 1fr)' }}>
        <div className="col">
          <Card title="Footfall flow – arrival channel to the ghats" right={<span className="muted" style={{ fontSize: 12 }}>lakh pilgrims · hover a channel</span>}>
            <FootfallFlow d={d} hover={hover} setHover={setHover} />
            <div className="nr-box"><b>Not routed to ghats</b> Stay home {L(d.flow.not_routed.stay_home)} · Emergency {L(d.flow.not_routed.emergency)}</div>
          </Card>
          <Card title="Ghat demand build-up by arrival channel">
            <BuildUp build={d.build} hover={hover} setHover={setHover} />
            <div className="bu-stats">
              <div><b style={{ color: COL.Rajamahendravaram }}>{d.build.Rajamahendravaram.via_parking_pct}%</b><span>of Rajamahendravaram load passes through parking ({L(ch.road.rajahmundry)} road + {L(ch.train.rajahmundry)} train)</span></div>
              <div><b>{d.build.Kovvur.via_parking_pct}%</b><span>of Kovvur load via Kovvur outer parking ({L(ch.road.kovvur)} road)</span></div>
              <div><b style={{ color: 'var(--high)' }}>{L(ch.road.dropoff)}</b><span>dropped off / walking direct – managed drop-off bays near the ghats</span></div>
            </div>
          </Card>
        </div>
        <div className="col">
          <Card title="Plan inputs" right={<span className="muted" style={{ fontSize: 12 }}>change to test a what-if</span>}>
            <div className="dm-in">
              {FIELDS.map(([k, label, unit, step]) => (
                <label key={k} className="field"><span>{label}</span>
                  <span className="row" style={{ gap: 6 }}>
                    <input type="number" step={step} min={d.limits[k][0]} max={d.limits[k][1]} value={inp[k]} onChange={(e) => change(k, e.target.value === '' ? '' : Number(e.target.value))} style={{ width: 96 }} aria-label={label} />
                    <span className="muted">{unit}</span>
                    {Number(inp[k]) !== d.defaults[k] && <span className="muted" style={{ fontSize: 11 }}>plan {d.defaults[k]}</span>}
                  </span>
                </label>
              ))}
              <div className="field"><span className="muted" style={{ fontSize: 12 }}>Road (balance)</span><b>{L(ch.road.total)}</b></div>
            </div>
          </Card>
          <Card title="Where the load lands" flush>
            <Table rows={[...['local', 'sadhugram', 'train'].map((c) => ({ id: c, ...ch[c] })), { id: 'road', ...ch.road, total: ch.road.total - ch.road.dropoff, path: 'Outer → inner parking' }, { id: 'dropoff', total: ch.road.dropoff, rajahmundry: ch.road.dropoff_rajahmundry, kovvur: ch.road.dropoff_kovvur, path: 'Drop-off / direct walk' }]}
              rowKey={(r) => r.id} onRow={(r) => setHover(r.id === 'dropoff' ? 'road' : r.id)} cols={[
                { h: 'Channel', r: (r) => <span className="row" style={{ gap: 6 }}><i className="dot" style={{ background: COL[r.id] }} /><span><b>{r.id === 'dropoff' ? 'Road drop-off' : CH_NAME[r.id]}</b><div className="muted" style={{ fontSize: 11 }}>{r.path}</div></span></span> },
                { h: 'Rajamahendravaram', r: (r) => L(r.rajahmundry) }, { h: 'Kovvur', r: (r) => L(r.kovvur) }]} />
          </Card>
        </div>
      </div>

      <div className="split-poc" style={{ gridTemplateColumns: 'minmax(300px, 1fr) minmax(0, 1.6fr)' }}>
        <div className="col">
          <Card title="Road corridors into Rajamahendravaram" right={<span className="muted" style={{ fontSize: 12 }}>width = vehicles · colour = load per lane</span>}>
            <CorridorWheel rows={d.corridors} sel={sel} setSel={setSel} onPoc={openM0} />
            {selRow && <div className="wh-sel">
              <div><b>{selRow.entry}</b> · {selRow.road} · {selRow.lanes} lane{selRow.lanes > 1 ? 's' : ''}/dir · {selRow.width_m} m</div>
              <div>{n0(selRow.footfall)} pilgrims · {n0(selRow.vehicles)} vehicles · <b>{n0(selRow.per_lane)}</b> per lane per direction</div>
              {selRow.poc && <button className="sm primary" style={{ marginTop: 6 }} onClick={openM0}>Open the live corridor</button>}
            </div>}
          </Card>
        </div>
        <div className="col">
          <Card title={`Eight corridors – ${(d.corridor_total.footfall / 1e7).toFixed(2)} Cr pilgrims · ${(d.corridor_total.vehicles / 1e5).toFixed(2)} L vehicles`} flush
            right={<span className="muted" style={{ fontSize: 12 }}>highest load per lane: <b>{d.worst_lane.entry}</b> {n0(d.worst_lane.per_lane)}</span>}>
            <Table rows={d.corridors} rowKey={(r) => r.id} selected={sel} onRow={(r) => setSel(r.id)} maxHeight={460} cols={[
              { h: 'Entry point', r: (r) => <b style={{ color: r.poc ? 'var(--accent)' : undefined }}>{r.entry}{r.poc && <> <Badge v="Low">POC</Badge></>}</b> },
              { h: 'Road', r: (r) => r.road }, { h: 'Lanes/dir', r: (r) => r.lanes }, { h: 'Width m', r: (r) => r.width_m },
              { h: 'Share', r: (r) => `${r.share_pct}%` }, { h: 'Footfall', r: (r) => n0(r.footfall) }, { h: 'Vehicles', r: (r) => n0(r.vehicles) },
              { h: 'Bus/tempo', r: (r) => n0(r.bus) }, { h: 'Car', r: (r) => n0(r.car) }, { h: '2W', r: (r) => n0(r.two_wheeler) }, { h: 'Auto', r: (r) => n0(r.auto) },
              { h: 'Per lane / dir', r: (r) => <span className="row" style={{ gap: 6, minWidth: 110 }}><span className="bar-mini"><span style={{ width: `${(r.per_lane / d.worst_lane.per_lane) * 100}%`, background: r.per_lane / d.worst_lane.per_lane >= 0.85 ? 'var(--critical)' : r.per_lane / d.worst_lane.per_lane >= 0.6 ? 'var(--high)' : 'var(--ok)' }} /></span><b>{n0(r.per_lane)}</b></span> },
            ]} />
          </Card>
          <Card title="POC corridor – NH-16 (Vijayawada) → Gowthami riverfront">
            <div className="kpis">
              <Kpi label="Peak-day pilgrims" value={n0(mum.footfall)} sub={`${mum.share_pct}% share`} />
              <Kpi label="Peak-day vehicles" value={n0(mum.vehicles)} sub={`car ${n0(mum.car)} · 2W ${n0(mum.two_wheeler)} · auto ${n0(mum.auto)} · bus ${n0(mum.bus)}`} />
              <Kpi label="Lanes" value={`${mum.lanes} lanes`} sub={`${mum.road}, ${mum.width_m} m per direction`} />
              <Kpi label="Per lane per direction" value={n0(mum.per_lane)} sub="vehicles on the peak day" />
            </div>
            <div className="row" style={{ marginTop: 10, gap: 8, flexWrap: 'wrap' }}>
              {['NH-16 (Vijayawada) approach', 'Outer Parking', 'Shuttle → Inner Parking', 'Holding areas & Gowthami riverfront', 'Approach corridors', 'Ghats', 'Alternate ghats & egress'].map((z, i) => <span key={z} className="chip">{i + 1} · {z}</span>)}
              <button className="sm primary" onClick={openM0}>Run it live on the corridor</button>
            </div>
          </Card>
        </div>
      </div>
    </div>
  )
}
