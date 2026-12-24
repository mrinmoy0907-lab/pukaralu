import React, { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import { useAsync, useLive } from '../../store'
import { Badge, Card, Kpi, PageHead, Table } from '../../components/ui'
import Icon from '../../components/Icon'

const SRC = { Original: 'OK', 'Original + SIM': 'Medium', 'Open data': 'Low', SIM: 'High' }

// Demo step 1: does the demo run on the issued data, and are screen and connections fine?
export default function PocDataCheck() {
  const nav = useNavigate()
  const { connected } = useLive()
  const q = useAsync(() => api.get('/api/poc/datacheck'), [], 15000)
  const [tiles, setTiles] = useState(null)
  const [scr, setScr] = useState({ w: window.innerWidth, h: window.innerHeight })
  useEffect(() => {
    const t0 = performance.now()
    fetch('/api/tiles/osm/14/11618/7379').then((r) => setTiles(r.ok ? Math.round(performance.now() - t0) : false)).catch(() => setTiles(false))
    const h = () => setScr({ w: window.innerWidth, h: window.innerHeight })
    window.addEventListener('resize', h); return () => window.removeEventListener('resize', h)
  }, [])
  const d = q.data
  const client = [
    { what: 'Live connection to the twin', ok: connected, note: connected ? 'receiving live updates' : 'reconnecting…' },
    { what: 'Base map tiles', ok: tiles !== false, note: tiles == null ? 'checking…' : tiles === false ? 'not reachable – the twin layers still show' : `reachable (${tiles} ms)` },
    { what: 'Screen', ok: scr.w >= 1366, note: `${scr.w} × ${scr.h}${scr.w < 1366 ? ' – 1366 × 768 or larger is best for the demo' : ''} · ${navigator.userAgent.includes('Edg') ? 'Edge' : navigator.userAgent.includes('Chrome') ? 'Chrome' : 'browser'}` },
  ]
  const checks = [...(d?.checks || []), ...client]
  return (
    <div className="page">
      <PageHead title="Set-up & Data Check" actions={<><button onClick={() => q.reload()}><Icon name="refresh" size={14} />Check again</button><button onClick={() => nav('/data/library')}><Icon name="data" size={14} />Data folders</button></>} />
      {!d ? <div className="muted">Checking…</div> : <>
        <div className="kpis">
          <Kpi label="Checks passed" value={`${checks.filter((c) => c.ok).length} / ${checks.length}`} color={checks.every((c) => c.ok) ? 'var(--ok)' : 'var(--high)'} />
          <Kpi label="Running on issued / open data" value={`${d.original_share}%`} sub="of the items below" />
          <Kpi label="From issued files" value={d.rows.filter((r) => r.source.startsWith('Original')).length} sub="items" color="var(--ok)" />
          <Kpi label="Still simulated" value={d.rows.filter((r) => r.source === 'SIM').length} sub="items – replaced when the file arrives" color="var(--high)" />
        </div>
        <div className="grid" style={{ gridTemplateColumns: 'minmax(0, 3fr) minmax(320px, 2fr)', gap: 14 }}>
          <Card title="What the twin runs on – issued data first, simulated only where nothing was issued" flush>
            <Table rows={d.rows} rowKey={(r) => r.item} cols={[
              { h: 'Item', k: 'i', r: (r) => <b>{r.item}</b> },
              { h: 'Source', k: 's', r: (r) => <Badge v={SRC[r.source]}>{r.source}</Badge> },
              { h: 'From issued files', k: 'n', r: (r) => (r.total > 1 ? `${r.original} of ${r.total}` : r.original ? 'yes' : '—') },
              { h: 'Details', k: 'f', r: (r) => <span style={{ fontSize: 12 }}>{r.from || '—'}</span> }]} />
          </Card>
          <Card title="Screen & connectivity" flush>
            <Table rows={checks} rowKey={(r) => r.what} cols={[
              { h: '', k: 'o', r: (r) => <span style={{ color: r.ok ? 'var(--ok)' : 'var(--critical)', fontWeight: 700 }}>{r.ok ? '✓' : '✕'}</span> },
              { h: 'Check', k: 'w', r: (r) => <b>{r.what}</b> },
              { h: 'Result', k: 'n', r: (r) => <span style={{ fontSize: 12 }}>{r.note}</span> }]} />
          </Card>
        </div>
      </>}
    </div>
  )
}
