import React, { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useLive } from '../store'
import { Badge } from './ui'

const EXAMPLES = ['How crowded is Pushkar Ghat Gate 2 now?', 'Any weapon seen in the last hour?', 'Is there a traffic jam? Vehicles per minute',
  'Any woman in danger or being harassed?', 'Anyone loitering near Pushkar Ghat?', 'Forecast for the next 2 hours', 'Where are 4-5 people together for more than 15 minutes?',
  'Find a person in a black shirt and blue jeans', 'Find a child wearing a yellow frock', 'Will Markandeya Ghat reach critical? forecast',
  'Summarise the last 30 minutes', 'Nearest ambulance to Venugopala Swamy Ghat', 'SOP for abandoned object', 'What does CAM-PG-02 show?']

export default function Assistant({ initial, onHighlight, compact }) {
  const [hist, setHist] = useState([])
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const { toast } = useLive()
  const nav = useNavigate()
  const end = useRef(null)
  const sentInitial = useRef(null)

  const ask = async (question, context) => {
    if (!question.trim()) return
    setBusy(true)
    setHist((h) => [...h, { q: question }])
    try {
      const r = await api.post('/api/assistant/ask', { question, context })
      setHist((h) => [...h.slice(0, -1), { q: question, r }])
      onHighlight && onHighlight(r.highlights)
    } catch (e) {
      setHist((h) => [...h.slice(0, -1), { q: question, err: e.message }])
    } finally { setBusy(false); setQ('') }
  }
  useEffect(() => {
    if (initial && sentInitial.current !== initial.key) { sentInitial.current = initial.key; ask(initial.question, initial.context) }
  }, [initial])
  useEffect(() => { end.current && end.current.scrollIntoView({ block: 'end' }) }, [hist])

  const confirmDraft = async (d) => {
    try {
      if (d.kind === 'alert') { const a = await api.post('/api/alerts', { ...d.data, type: 'crowd' }); toast(`Alert ${a.id} created after confirmation`, 'ok') }
      if (d.kind === 'case') { nav('/missing', { state: { prefill: d.data } }) }
    } catch (e) { toast(e.message, 'danger') }
  }

  return (
    <div className="col" style={{ height: '100%', minHeight: 0 }}>
      <div className="chat scroll grow" style={{ minHeight: 120 }}>
        {hist.length === 0 && (
          <div className="muted" style={{ fontSize: 13 }}>
            Ask what cameras show and what the twin knows. Answers always show proof. The assistant never identifies people, never controls cameras and never creates alerts without your confirmation.
            <div className="row" style={{ marginTop: 8 }}>{EXAMPLES.slice(0, compact ? 4 : 9).map((e) => <span key={e} className="chip" onClick={() => ask(e)}>{e}</span>)}</div>
          </div>
        )}
        {hist.map((m, i) => (
          <React.Fragment key={i}>
            <div className="msg q">{m.q}</div>
            {!m.r && !m.err && <div className="msg a muted">Thinking… (tools running)</div>}
            {m.err && <div className="msg a err">{m.err}</div>}
            {m.r && (
              <div className="msg a">
                <div>{m.r.answer}</div>
                <div className="row" style={{ marginTop: 6, fontSize: 11.5 }}>
                  <Badge v={m.r.confidence >= 0.6 ? 'OK' : 'Critical'}>confidence {m.r.confidence}</Badge>
                  <span className="muted">{m.r.engine} · {m.r.seconds}s · tools: {m.r.tools.map((t) => t.tool).join(', ') || '—'}</span>
                </div>
                {m.r.proofs.length > 0 && (
                  <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: 6, marginTop: 8 }}>
                    {m.r.proofs.map((p, j) => (
                      <div className="proof" key={j}>
                        {p.type === 'frame' && <img alt={p.title} src={p.frame_url} />}
                        <div className="pc">
                          <b>{p.title}</b>
                          {p.type === 'frame' && <div className="muted">{p.time?.slice(11, 19)} {p.similarity != null && `· sim ${p.similarity}`} {p.count != null && `· ≈${p.count} ppl`}</div>}
                          {p.type === 'frame' && p.description && <div style={{ fontSize: 11 }}>{p.description}</div>}
                          {p.type === 'data' && <pre className="mono" style={{ fontSize: 10.5, whiteSpace: 'pre-wrap', margin: 0, maxHeight: 140, overflow: 'auto' }}>{JSON.stringify(p.data, null, 1)}</pre>}
                          {p.type === 'sop' && <div style={{ fontSize: 11 }}>{p.text}</div>}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
                <div className="row" style={{ marginTop: 6 }}>
                  {(m.r.highlights.cameras.length > 0 || m.r.highlights.zones.length > 0) && onHighlight && <button className="sm" onClick={() => onHighlight(m.r.highlights)}>Show on map</button>}
                  {m.r.draft && <button className="sm primary" onClick={() => confirmDraft(m.r.draft)}>{m.r.draft.label} (confirm)</button>}
                </div>
              </div>
            )}
          </React.Fragment>
        ))}
        <div ref={end} />
      </div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); ask(q) }}>
        <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about a ghat, gate, camera, person description, SOP…" disabled={busy} />
        <button className="primary" disabled={busy || !q.trim()}>Ask</button>
      </form>
    </div>
  )
}
