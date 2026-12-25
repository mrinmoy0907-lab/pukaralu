import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Card, PageHead } from '../../components/ui'
import Icon from '../../components/Icon'

// Demo run sheet: the order of the live demonstration, with the screens for each step and for the standard questions.
const STEPS = [
  { n: 1, t: 'Set-up & data check', d: 'The demo runs on the issued data; screen and connections are fine.',
    go: [['/poc/datacheck', 'Set-up & Data Check'], ['/data/library', 'Data folders']] },
  { n: 2, t: 'Platform, AI & baseline day', d: 'Baseline snan-day view, architecture, models, training and how false alarms are kept down.',
    go: [['/poc/m0', 'Baseline Snanam Day'], ['/poc/explainer', 'POC Explainer'], ['/va/analytics', 'Video Analytics models'], ['/admin/rules', 'Alert rules']] },
  { n: 3, t: 'Synthetic data & assumptions', d: 'Synthetic data register – sources, logic, ranges and key assumptions.',
    go: [['/poc/registers', 'Registers & Models'], ['/poc/datacheck', 'Issued vs simulated']] },
  { n: 4, t: 'Ghat flood & 60-minute evacuation', d: 'Flood forecast, then evacuation on several routes within 60 minutes.',
    go: [['/poc/m1', 'Ghat Flood & Evacuation']] },
  { n: 5, t: 'Bus breakdown at a busy junction', d: 'Queue and spill-back forecast, traffic-police actions, alternate route, upstream holding and phased release.',
    go: [['/poc/m2', 'Shuttle Incident']] },
  { n: 6, t: 'Views, alerts & audit', d: 'Role-based views, alert routing and the audit trail across both scenarios.',
    go: [['/alerts', 'Alerts & Tasks'], ['/admin/audit', 'Audit & Messages'], ['/console', 'Users & roles']] },
  { n: 7, t: 'Committee Q&A', d: 'Standard questions below, then panel clarifications.', go: [['/assistant', 'AI Assistant']] },
]
const QS = [
  { q: 'Q1', t: 'Cascade reasoning live – change one input and the recommendations change',
    how: 'Ghat flood: change the dam release (or rain) in Inputs – the forecast, the last safe evacuation start and the route options update. Shuttle incident: change the breakdown duration or lanes blocked – queue, spill-back and the holding / release plan update.',
    go: [['/poc/m1', 'Open Ghat Flood'], ['/poc/m2', 'Open Shuttle Incident']] },
  { q: 'Q2', t: 'What the model got wrong on the issued footage, and the fix',
    how: 'Count Check: run the model on sample frames (day and night), type the hand counts, then apply the fix and run again – error per camera before and after. The camera-view tab shows how each view lines up with its zone.',
    go: [['/poc/counts', 'Open Count Check']] },
  { q: 'Q3', t: 'Which assumption changes the action most, and how sensitive it is',
    how: 'Ghat flood / Shuttle incident: Run sensitivity – each input is moved ±20% and the chart ranks which one shifts the recommended time the most.',
    go: [['/poc/m1', 'Flood sensitivity'], ['/poc/m2', 'Incident sensitivity'], ['/poc/registers', 'Assumptions']] },
]

export default function PocDemo() {
  const nav = useNavigate()
  const [done, setDone] = useState(() => { try { return JSON.parse(localStorage.getItem('pdt_demo_done') || '{}') } catch { return {} } })
  const tick = (k) => { const v = { ...done, [k]: !done[k] }; setDone(v); try { localStorage.setItem('pdt_demo_done', JSON.stringify(v)) } catch {} }
  return (
    <div className="page">
      <PageHead title="Demo run sheet" actions={<button onClick={() => { setDone({}); try { localStorage.removeItem('pdt_demo_done') } catch {} }}><Icon name="refresh" size={14} />Clear ticks</button>} />
      <div className="demo-line">{STEPS.map((s) => <button key={s.n} className={'demo-dot' + (done[s.n] ? ' done' : '')} onClick={() => document.getElementById('st-' + s.n)?.scrollIntoView({ behavior: 'smooth' })}><span>{s.n}</span><b>{s.t}</b></button>)}</div>
      <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(330px, 1fr))', gap: 12 }}>
        {STEPS.map((s) => (
          <Card key={s.n} id={'st-' + s.n} title={<span className="row" style={{ gap: 8 }}><span className="demo-n">{s.n}</span>{s.t}</span>}
            right={<label className="row" style={{ gap: 4, fontSize: 12 }}><input type="checkbox" checked={!!done[s.n]} onChange={() => tick(s.n)} />done</label>}>
            <p style={{ margin: '0 0 8px' }}>{s.d}</p>
            <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>{s.go.map(([p, l]) => <button key={p + l} className="sm" onClick={() => nav(p)}>{l} <Icon name="ext" size={12} /></button>)}</div>
          </Card>
        ))}
      </div>
      <Card title="Standard questions – where to show the answer">
        {QS.map((q) => (
          <div key={q.q} className="demo-q">
            <span className="demo-qn">{q.q}</span>
            <div className="grow"><b>{q.t}</b><div className="muted" style={{ fontSize: 13, margin: '3px 0 6px' }}>{q.how}</div>
              <div className="row" style={{ gap: 6 }}>{q.go.map(([p, l]) => <button key={l} className="sm" onClick={() => nav(p)}>{l} <Icon name="ext" size={12} /></button>)}</div></div>
          </div>
        ))}
      </Card>
    </div>
  )
}
