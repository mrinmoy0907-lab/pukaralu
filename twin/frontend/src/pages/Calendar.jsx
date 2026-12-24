import Icon from '../components/Icon'
import React, { useMemo, useState } from 'react'
import TwinMap, { boundsOf } from '../components/TwinMap'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Field, PageHead, Table, Bar } from '../components/ui'
import { AOI, baseLayers, fc, pt, fmtTime } from '../mapstyle'

export default function Calendar() {
  const { layers: L, state, toast } = useLive()
  const cal = useAsync(() => api.get('/api/calendar'), [], 4000)
  const [test, setTest] = useState(null)
  const [form, setForm] = useState(null)
  const [aoi, setAoi] = useState('AOI-1')
  const role = auth.user.role
  const act = async (fn, msg) => { try { const r = await fn(); msg && toast(msg, 'ok'); cal.reload(); return r } catch (e) { toast(e.message, 'danger') } }
  const procs = cal.data?.processions || []
  const layers = useMemo(() => {
    if (!L) return []
    return [...baseLayers(L),
      { id: 'closed', type: 'line', data: L.network, filter: ['in', ['get', 'id'], ['literal', state?.closures || []]], paint: { 'line-color': '#ff4d6d', 'line-width': 5 } },
      { id: 'routes', type: 'line', data: L.procession_routes, paint: { 'line-color': '#d7aefb', 'line-width': 3, 'line-dasharray': [2, 1] }, tooltip: (p) => `<b>${p.name}</b>` },
      { id: 'procs', type: 'circle', data: fc(procs.map((p) => pt(p.lon, p.lat, p))), paint: { 'circle-radius': 9, 'circle-color': '#9b59b6', 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 },
        tooltip: (p) => `<b>${p.akhara}</b><br>${p.status} · ${p.pct}% · ETA ${p.eta_min} min` }]
  }, [L, procs, state?.closures])
  return (
    <div className="page">
      <PageHead title="Ritual calendar & Sobha Yatra procession intelligence" tag="sample calendar"
        desc="UC-10 · Schedule rule SC-01: at T − 3 h route closures, officer notifications and VMS messages start automatically; officers confirm in the portal; processions tracked with ETA (simulated lead-vehicle GPS); zone in-charge releases restrictions."
        actions={['R3', 'R1', 'R8'].includes(role) && <button className="primary" onClick={() => setForm({ name: '', aoi: 'AOI-1', start: state?.t?.slice(0, 16), impact: 'High', route_id: 'PR-1', t_minus_hours: 3 })}>+ Add event</button>} />
      {form && <Card title="New calendar event"><div className="form">
        <Field label="Name"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
        <Field label="Start (IST)"><input type="datetime-local" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} /></Field>
        <Field label="AOI"><select value={form.aoi} onChange={(e) => setForm({ ...form, aoi: e.target.value, route_id: e.target.value === 'AOI-1' ? 'PR-1' : 'PR-2' })}><option>AOI-1</option><option>AOI-2</option></select></Field>
        <Field label="Procession route"><select value={form.route_id || ''} onChange={(e) => setForm({ ...form, route_id: e.target.value || null })}><option value="">None</option><option>PR-1</option><option>PR-2</option></select></Field>
        <Field label="Impact"><select value={form.impact} onChange={(e) => setForm({ ...form, impact: e.target.value })}><option>High</option><option>Medium</option><option>Low</option></select></Field>
        <Field label="T-minus hours"><input value={form.t_minus_hours} onChange={(e) => setForm({ ...form, t_minus_hours: e.target.value })} /></Field>
      </div><div className="row" style={{ marginTop: 8 }}><button className="primary" onClick={() => act(() => api.post('/api/calendar', { ...form, start: form.start.length === 16 ? form.start + ':00+05:30' : form.start }), 'Event added').then(() => setForm(null))}>Save</button><button className="ghost" onClick={() => setForm(null)}>Cancel</button></div></Card>}
      <Card flush><Table rows={cal.data?.events || []} cols={[
        { h: 'Event', r: (e) => <><b>{e.name}</b><div className="muted" style={{ fontSize: 11 }}>{e.id} · {e.aoi} · route {e.route_id || '—'}</div></> },
        { h: 'Starts', r: (e) => <span className="mono">{e.start.slice(5, 16).replace('T', ' ')}</span> },
        { h: 'Trigger (T−' + 3 + 'h)', r: (e) => <span className="mono">{e.trigger_at.slice(5, 16).replace('T', ' ')}</span> },
        { h: 'Impact', r: (e) => <Badge v={e.impact} /> }, { h: 'Status', r: (e) => <Badge v={e.status.split(' ')[0]}>{e.status}</Badge> },
        { h: 'Confirmed', r: (e) => (e.confirmations || []).map((c) => c.user).join(', ') || '—' },
        { h: 'Actions', r: (e) => <div className="row">
          <button className="sm" onClick={async () => setTest({ e, r: await api.post(`/api/calendar/${e.id}/test`) })}>Test trigger</button>
          {e.status === 'Scheduled' && ['R3', 'R1', 'R8'].includes(role) && <button className="sm" onClick={() => act(() => api.post(`/api/calendar/${e.id}/trigger`), 'Restrictions activated')}>Trigger now</button>}
          {e.status === 'Restrictions active' && <button className="sm ok" onClick={() => act(() => api.post(`/api/calendar/${e.id}/confirm`), 'Confirmation recorded')}>Confirm</button>}
          {e.status === 'Restrictions active' && ['R3', 'R1', 'R8'].includes(role) && <button className="sm" onClick={() => act(() => api.post(`/api/calendar/${e.id}/release`), 'Restrictions released')}>Release</button>}
        </div> },
      ]} /></Card>
      {test && <Card title={`Test trigger – ${test.e.name}`} right={<button className="sm" aria-label="Close" onClick={() => setTest(null)}><Icon name="close" size={14} /></button>}>
        <div className="muted">Simulated on screen only – no closures or messages were sent.</div>
        <ul>{test.r.actions.map((a, i) => <li key={i}><Badge v="Medium">{a.type}</Badge> {a.text}</li>)}</ul></Card>}
      <div className="split">
        <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom - 0.6} flyTo={AOI[aoi]} layers={layers} style={{ minHeight: 420 }}>
          <div className="map-overlay tl row">{['AOI-1', 'AOI-2'].map((a) => <button key={a} className={'sm ' + (aoi === a ? 'primary' : '')} onClick={() => setAoi(a)}>{a}</button>)}</div>
          <div className="map-overlay bl legend"><div className="item"><span className="sw" style={{ background: '#ff4d6d' }} />Closed segments ({cal.data?.closures || 0})</div><div className="item"><span className="sw" style={{ background: '#9b59b6' }} />Sobha Yatra (lead vehicle)</div></div>
        </TwinMap>
        <Card title={`Processions (${procs.length})`}>
          {procs.length === 0 && <div className="muted">No processions running</div>}
          {procs.map((p) => (
            <div key={p.id} style={{ marginBottom: 10 }}>
              <div className="row"><b>{p.akhara}</b><Badge v={p.status === 'Moving' ? 'Medium' : 'OK'}>{p.status}</Badge><span className="right mono">ETA {p.eta_min} min</span></div>
              <Bar pct={p.pct} color="#9b59b6" /><small className="muted">{p.pct}% · {p.remaining_m} m remaining · {p.recent_speed} m/s</small>
            </div>
          ))}
        </Card>
      </div>
    </div>
  )
}
