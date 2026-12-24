import React, { useMemo } from 'react'
import TwinMap from '../components/TwinMap'
import { api } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Bar, Card, Kpi, PageHead, Table } from '../components/ui'
import { AOI, baseLayers, zonesLive, zoneFill, pt } from '../mapstyle'

export default function Kovvur() {
  const { layers: L, state, toast } = useLive()
  const d = useAsync(() => api.get('/api/kovvur'), [], 4000)
  const x = d.data
  const layers = useMemo(() => {
    if (!L || !x) return []
    const segs = { type: 'FeatureCollection', features: x.segments.map((s) => ({ type: 'Feature', geometry: s.geometry, properties: { id: s.id, pct: s.pct, count: s.count, cap: s.capacity, wait: s.wait_min } })) }
    const cor = { type: 'FeatureCollection', features: x.corridors.map((c) => ({ type: 'Feature', geometry: c.geometry, properties: { id: c.id, name: c.name, status: c.status } })) }
    return [...baseLayers(L, { threeD: true }),
      { id: 'tz', type: 'fill', data: zonesLive(L, state), paint: zoneFill(0.18) },
      { id: 'cor', type: 'line', data: cor, paint: { 'line-color': ['match', ['get', 'status'], 'Blocked', '#e74c3c', '#00e5ff'], 'line-width': 5, 'line-dasharray': [1, 1] }, tooltip: (p) => `<b>${p.id}</b> ${p.name}<br>${p.status}` },
      { id: 'q', type: 'line', data: segs, paint: { 'line-color': ['interpolate', ['linear'], ['get', 'pct'], 0, '#2ecc71', 70, '#f1c40f', 90, '#e67e22', 100, '#e67e22', 101, '#e74c3c'], 'line-width': ['interpolate', ['linear'], ['get', 'pct'], 0, 3, 110, 11], 'line-opacity': 0.95 },
        tooltip: (p) => `<b>${p.id}</b><br>${p.count}/${p.cap} (${p.pct}%)<br>wait ${p.wait} min` },
      ...(x.holding_geometry ? [{ id: 'ht1', type: 'fill', data: { type: 'Feature', geometry: x.holding_geometry, properties: { pct: x.metrics?.holding?.pct || 0 } },
        paint: { 'fill-color': ['interpolate', ['linear'], ['get', 'pct'], 0, '#9b59b6', 70, '#e67e22', 90, '#e74c3c'], 'fill-opacity': x.metrics?.holding?.open ? 0.5 : 0.15, 'fill-outline-color': '#9b59b6' },
        tooltip: () => `<b>Holding lane H-K1</b><br>${x.metrics?.holding?.open ? 'OPEN' : 'closed'} · ${x.metrics?.holding?.occ}/${x.metrics?.holding?.cap} (${x.metrics?.holding?.pct}%)` }] : []),
      ...(x.entry_geometry ? [{ id: 'entry', type: 'circle', data: { type: 'Feature', geometry: x.entry_geometry, properties: {} },
        paint: { 'circle-radius': 8 + Math.min(14, (x.metrics?.outside || 0) / 40), 'circle-color': x.metrics?.outside ? '#e74c3c' : x.entry_gate === 'Regulated' ? '#f1c40f' : '#2ecc71', 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 },
        tooltip: () => `<b>G-T2 queue entry</b><br>${x.entry_gate === 'Regulated' ? 'metered to the darshan rate' : 'open'}${x.metrics?.outside ? `<br><b>${x.metrics.outside} waiting outside</b>` : ''}` }] : [])]
  }, [L, x, state])
  const m = x?.metrics || {}
  const ADV = { High: 'var(--critical)', Medium: 'var(--high)', Low: 'var(--ok)' }
  const act = async (fn, msg) => { try { await fn(); toast(msg, 'ok'); d.reload() } catch (e) { toast(e.message, 'danger') } }
  return (
    <div className="page">
      <PageHead title="Kovvur & Gopadhala Ghat operating twin"
        desc="UC-09 · Arrivals counted at entry G-T2, darshan rate at the temple exit, lanes fill from the temple end. When the lanes are full newcomers go to holding lane H-K1 or bunch up outside the entry. Alerts: lanes full predicted within 10 min (Q-02) and queue backed up to the entry for 3 min (Q-01). Corridor status drives routing. Layout is schematic (SIM) until the Temple Trust plan is shared." tag="schematic layout" />
      {x && <div className="kpis">
        <Kpi label="People in queue lanes" value={x.queue_total.toLocaleString('en-IN')} sub={`${m.fill_pct ?? '—'}% of ${m.capacity?.toLocaleString('en-IN') ?? '—'}`} />
        <Kpi label="Arriving vs darshan" value={`${m.arrivals_pm ?? '—'} / ${m.darshan_pm ?? '—'}`} sub="people per minute (entry G-T2 / temple)" color={m.arrivals_pm > m.darshan_pm * 1.1 ? 'var(--high)' : undefined} />
        <Kpi label="Wait for a new arrival" value={`${m.wait_new_min ?? x.avg_wait_min} min`} sub={m.time_to_clear_min ? `queue clears in ≈${m.time_to_clear_min} min` : 'Little\'s law: people ahead ÷ darshan rate'} />
        <Kpi label="Lanes full in" value={m.time_to_full_min == null ? 'not filling' : m.time_to_full_min < 1 ? 'FULL' : `${Math.round(m.time_to_full_min)} min`} color={m.time_to_full_min != null && m.time_to_full_min <= 10 ? 'var(--critical)' : undefined} />
        <Kpi label="Waiting outside entry" value={(m.outside || 0).toLocaleString('en-IN')} color={m.outside ? 'var(--critical)' : undefined} sub={x.entry_gate === 'Regulated' ? 'entry G-T2 metered' : 'entry G-T2 open'} />
        <Kpi label="Holding lane H-K1" value={m.holding?.open ? `${m.holding.occ.toLocaleString('en-IN')} / ${m.holding.cap.toLocaleString('en-IN')}` : 'closed'} sub={m.holding?.open ? `${m.holding.pct}% full${m.holding_full_min ? ` · full in ≈${m.holding_full_min} min` : ''}` : x.stale ? 'queue feed STALE' : 'queue feed OK'} />
      </div>}
      <div className="split">
        <TwinMap center={AOI['AOI-2'].center} zoom={17.3} pitch={58} bearing={-20} layers={layers} style={{ minHeight: 500 }}>
          <div className="map-overlay bl legend"><b style={{ fontSize: 11 }}>Queue segment % of capacity</b>
            {[['< 70%', '#2ecc71'], ['70–90%', '#f1c40f'], ['90–100% (packed)', '#e67e22'], ['> 100% backed up outside entry', '#e74c3c'], ['Holding lane H-K1', '#9b59b6']].map(([n, c]) => <div className="item" key={n}><span className="sw" style={{ background: c }} />{n}</div>)}</div>
        </TwinMap>
        <div className="col">
          {x?.overflow_alerts.map((a) => <div key={a.id} className="aitem sev-High"><div className="title">{a.title}</div><div className="meta"><Badge v={a.status} />{a.id}</div></div>)}
          <Card title="Recommended now">
            {(m.advice || []).map((a, i) => <div key={i} style={{ display: 'grid', gridTemplateColumns: '14px 1fr', alignItems: 'start', marginBottom: 6 }}>
              <span style={{ width: 8, height: 8, borderRadius: 4, background: ADV[a.level], marginTop: 7 }} /><span>{a.text}</span></div>)}
            <div className="row" style={{ marginTop: 8 }}>
              <button className={x?.holding_open ? '' : 'primary'} onClick={() => act(() => api.post('/api/holding/H-K1', { open: !x.holding_open }), x?.holding_open ? 'Holding lane closed (people inside still enter first)' : 'Holding lane H-K1 opened')}>{x?.holding_open ? 'Close holding lane H-K1' : 'Open holding lane H-K1'}</button>
              <button className={x?.entry_gate === 'Regulated' ? '' : 'primary'} onClick={() => act(() => api.post('/api/gates/G-T2', { status: x.entry_gate === 'Regulated' ? 'Open' : 'Regulated' }), x?.entry_gate === 'Regulated' ? 'Entry metering lifted' : `Entry G-T2 metered to ${m.darshan_pm}/min`)}>{x?.entry_gate === 'Regulated' ? 'Lift entry metering' : 'Meter entry G-T2'}</button>
            </div>
            <div className="hint" style={{ marginTop: 6 }}>Metering admits people no faster than darshan, so the lanes stop growing; people held back wait in H-K1 (if open) or outside the entry. H-K1 feeds back into the lanes first as room appears.</div>
          </Card>
          <Card title="Queue segments" flush>
            <Table rows={x?.segments || []} cols={[{ h: 'Seg', k: 'id' }, { h: 'Count / cap', r: (s) => `${s.count} / ${s.capacity}` },
              { h: '%', r: (s) => <div style={{ width: 90 }}><Bar pct={s.pct} color={s.pct > 100 ? 'var(--critical)' : s.pct > 90 ? 'var(--high)' : s.pct > 70 ? 'var(--moderate)' : 'var(--ok)'} /><small>{s.pct}%</small></div> },
              { h: 'Wait', r: (s) => `${s.wait_min} min` }]} />
          </Card>
          <Card title="Emergency corridors">
            {x?.corridors.map((c) => (
              <div className="row" key={c.id} style={{ marginBottom: 4 }}><b>{c.id}</b><span className="grow">{c.name}</span><Badge v={c.status} />
                <button className="sm" onClick={() => act(() => api.post(`/api/corridors/${c.id}`, { status: c.status === 'Blocked' ? 'Clear' : 'Blocked' }), `${c.id} updated – routing ${c.status === 'Blocked' ? 'restored' : 'avoids it'}`)}>{c.status === 'Blocked' ? 'Set Clear' : 'Set Blocked'}</button></div>
            ))}
          </Card>
        </div>
      </div>
      <Card title="Darshan slots (temple trust feed, SIM)" flush>
        <Table rows={x?.slots || []} cols={[{ h: 'Hour', r: (s) => `${String(s.hour).padStart(2, '0')}:00` }, { h: 'Capacity', k: 'capacity' }, { h: 'Booked', k: 'booked' }, { h: 'Actual entries', k: 'entries' },
          { h: 'Use', r: (s) => <div style={{ width: 120 }}><Bar pct={(s.entries / s.capacity) * 100} /></div> }]} maxHeight={240} />
      </Card>
    </div>
  )
}
