import React, { useState } from 'react'
import { api, auth, friendly } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Kpi, PageHead, Table } from '../components/ui'

export default function Feeds() {
  const { toast } = useLive()
  const f = useAsync(() => api.get('/api/feeds'), [], 3000)
  const [sel, setSel] = useState(null)
  const d = useAsync(() => sel ? api.get(`/api/feeds/${sel}`) : Promise.resolve(null), [sel], 3000)
  const canToggle = ['R8', 'R2'].includes(auth.user.role)
  const feeds = f.data?.feeds || []
  return (
    <div className="page">
      <PageHead title="Data feed health & quality" tag="SIM feeds" desc="P-06 · Each feed: source, last message, delay, errors, status OK / Stale / Error (stale after 2 × expected interval). Stale feeds mark affected layers 'stale' on all screens and e-mail the admin. Toggle an outage to see it." />
      <div className="kpis">
        <Kpi label="Integration health" value={`${f.data?.integration_health_pct ?? '—'}%`} sub={`target ≥ ${f.data?.target_pct}%`} color={(f.data?.integration_health_pct || 100) < 99 ? 'var(--high)' : 'var(--ok)'} />
        <Kpi label="Feeds OK" value={`${feeds.filter((x) => x.status === 'OK').length}/${feeds.length}`} />
        <Kpi label="Stale / error" value={feeds.filter((x) => x.status !== 'OK').length} color={feeds.some((x) => x.status !== 'OK') ? 'var(--critical)' : undefined} />
      </div>
      <div className="split">
        <Card flush><Table rows={feeds} selected={sel} onRow={(x) => setSel(x.id)} cols={[
          { h: 'Feed', r: (x) => <><b>{x.id}</b> {x.name}<div className="muted" style={{ fontSize: 11 }}>{x.source} · {x.transport}</div></> },
          { h: 'Status', r: (x) => <><Badge v={x.status} /> {x.sim && <Badge v="SIM">SIM</Badge>}</> },
          { h: 'Last message', r: (x) => <span className="mono">{x.last?.slice(11, 19) || '—'}</span> }, { h: 'Expected', r: (x) => `${x.expected_s}s` },
          { h: 'Delay', r: (x) => `${x.delay_s}s` }, { h: 'Msgs', k: 'msgs' }, { h: 'Errors', k: 'errors' },
          { h: '', r: (x) => canToggle && <button className={'sm ' + (x.outage ? 'ok' : 'danger')} onClick={async (e) => { e.stopPropagation(); await api.post(`/api/feeds/${x.id}/outage`, { on: !x.outage }); toast(`${x.id} outage ${x.outage ? 'OFF' : 'ON'}`); f.reload() }}>{x.outage ? 'Restore' : 'Simulate outage'}</button> },
        ]} /></Card>
        {d.data ? <Card title={`${d.data.id} – lineage & history`}>
          <div style={{ fontSize: 13 }}>Lineage: <b>{d.data.source}</b> → {d.data.lineage.map((l) => <Badge key={l} v="Resolved">{l}</Badge>)}</div>
          {d.data.last_error && <div className="err" style={{ fontSize: 12 }}>Last problem at {d.data.last_error.time.slice(11, 19)}: {friendly(d.data.last_error.error)}</div>}
          <h3 style={{ marginTop: 10 }}>Recent messages</h3>
          <Table maxHeight={300} rows={d.data.history} rowKey={(h, i) => i} cols={[{ h: 'Time', r: (h) => <span className="mono">{h.time.slice(11, 19)}</span> }, { h: 'Summary', k: 'summary' }, { h: 'Delay', r: (h) => `${h.delay_s}s` }]} />
          <h3 style={{ marginTop: 10 }}>Status changes</h3>
          {d.data.events.map((e, i) => <div key={i} style={{ fontSize: 12 }}>{e.text}</div>)}
        </Card> : <div className="empty">Select a feed</div>}
      </div>
      <Card title="Agreed camera event format (IF-08)"><pre className="mono" style={{ fontSize: 12, margin: 0, whiteSpace: 'pre-wrap' }}>{`POST /api/ingest/va   (header x-api-key)
{ "camera_id": "CAM-PG-01", "time": "2027-08-31T07:05:00+05:30", "event_type": "crowd" | "fall" | "abandoned_object" | …,
  "count": 312, "density": 2.4, "bbox": [x, y, w, h], "confidence": 0.91, "snapshot_url": "…", "direction_deg": 170 }`}</pre></Card>
    </div>
  )
}
