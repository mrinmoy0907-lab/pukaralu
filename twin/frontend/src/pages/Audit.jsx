import React, { useState } from 'react'
import { api } from '../api'
import { useAsync } from '../store'
import { Badge, Card, PageHead, Table, Tabs } from '../components/ui'

export default function Audit() {
  const [tab, setTab] = useState('audit')
  const [ch, setCh] = useState('')
  const au = useAsync(() => tab === 'audit' ? api.get('/api/audit?limit=400') : Promise.resolve(null), [tab], 8000)
  const ms = useAsync(() => tab === 'msg' ? api.get('/api/messages?limit=400' + (ch ? `&channel=${ch}` : '')) : Promise.resolve(null), [tab, ch], 5000)
  const qa = useAsync(() => tab === 'qa' ? api.get('/api/assistant/log') : Promise.resolve(null), [tab], 8000)
  return (
    <div className="page">
      <PageHead title="Audit log, messages & AI log" desc="Every action is logged with user, role, time, before and after. Messages to VMS / PA / app / SMS / e-mail / push go through the outbox (test endpoints in the PoC). All AI questions, tool calls and answers are logged." />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: 'audit', label: 'Audit log' }, { id: 'msg', label: 'Message outbox' }, { id: 'qa', label: 'AI assistant log' }]} />
      {tab === 'audit' && <Card flush><Table maxHeight={640} rows={au.data || []} cols={[{ h: 'Time', r: (r) => <span className="mono">{r.real_ts?.slice(11, 19)}</span> }, { h: 'User', r: (r) => <>{r.user} <span className="muted">{r.role}</span></> },
        { h: 'Action', r: (r) => <b>{r.action}</b> }, { h: 'Entity', r: (r) => `${r.entity} ${r.ref || ''}` }, { h: 'Before → After', r: (r) => <span className="mono" style={{ fontSize: 11 }}>{(r.before || '').slice(0, 80)} → {(r.after || '').slice(0, 120)}</span> }]} /></Card>}
      {tab === 'msg' && <><div className="row">{['', 'VMS', 'PA', 'app', 'SMS', 'email', 'push'].map((c) => <span key={c} className={'chip ' + (ch === c ? 'on' : '')} onClick={() => setCh(c)}>{c || 'all'}</span>)}</div>
        <Card flush><Table maxHeight={620} rows={ms.data || []} cols={[{ h: 'Time', r: (m) => <span className="mono">{m.time?.slice(11, 19)}</span> }, { h: 'Channel', r: (m) => <Badge v="Resolved">{m.channel}</Badge> },
          { h: 'Target', k: 'target' }, { h: 'Text', r: (m) => m.text || <i className="muted">cleared</i> }, { h: 'Ref', k: 'ref' }, { h: 'Status', r: (m) => <Badge v={m.status === 'sent' ? 'OK' : 'Critical'}>{m.status}</Badge> }]} /></Card></>}
      {tab === 'qa' && <Card flush><Table maxHeight={640} rows={qa.data || []} cols={[{ h: 'Time', r: (r) => <span className="mono">{r.real_ts?.slice(11, 19)}</span> }, { h: 'User', k: 'user' }, { h: 'Question', k: 'question' },
        { h: 'Answer', r: (r) => <span style={{ fontSize: 12 }}>{r.answer}</span> }, { h: 'Conf', k: 'confidence' }, { h: 'Engine', r: (r) => <span className="muted" style={{ fontSize: 11 }}>{r.engine}</span> }]} /></Card>}
    </div>
  )
}
