import Icon from './Icon'
import React, { useEffect, useState, useCallback } from 'react'
import { api, auth } from '../api'
import { useEvent, useLive } from '../store'
import { Badge, LineChart, Card, Table, useBusy } from './ui'
import { fmtTime, fmtTimeS } from '../mapstyle'
import { LiveFeed } from './CameraFeed'

const FLOW = ['Detected', 'Assigned', 'Responding', 'Resolved', 'Closed']

export default function AlertDrawer({ id, onClose, onAsk }) {
  const [a, setA] = useState(null)
  const [err, setErr] = useState(null)
  const [msgs, setMsgs] = useState([])
  const [sugg, setSugg] = useState({})
  const [busy, run] = useBusy()
  const [simMin, setSimMin] = useState(30)
  const { toast, layers: L, state } = useLive()
  const user = auth.user || {}

  const load = useCallback(async () => {
    try {
      const d = await api.get(`/api/alerts/${id}`)
      setA(d); setErr(null)
      const refs = [id, d.diversion_id].filter(Boolean)
      const ms = (await Promise.all(refs.map((r) => api.get(`/api/messages?ref=${r}`)))).flat()
      setMsgs(ms)
    } catch (e) { setErr(e.message) }
  }, [id])
  useEffect(() => { load(); const t = setInterval(load, 4000); return () => clearInterval(t) }, [load])
  useEvent(['alert_update', 'task', 'diversion'], (ev) => {
    if ((ev.alert && ev.alert.id === id) || (ev.task && ev.task.alert_id === id) || (ev.diversion && ev.diversion.alert_id === id)) load()
  })

  const act = (fn, okMsg) => run(async () => {
    try { const r = await fn(); if (okMsg) toast(okMsg, 'ok'); await load(); return r } catch (e) { toast(e.message, 'danger') }
  })

  if (err) return <div className="drawer"><div className="dh"><b>{id}</b><button className="right sm" aria-label="Close" onClick={onClose}><Icon name="close" size={14} /></button></div><div className="db err">{err}</div></div>
  if (!a) return <div className="drawer"><div className="db">Loading…</div></div>

  const live = a.zone_live
  const fc = live?.forecast
  const step = FLOW.indexOf(a.status)
  const crowd = a.type === 'crowd'
  const medical = a.type === 'fall' || a.type === 'medical_report'
  const dv = a.diversion
  const t0 = live?.hist?.[0]?.[0]
  const histPts = (live?.hist || []).map(([t, v]) => [t, v])
  const nowT = histPts.at(-1)?.[0]
  const fcPts = fc && nowT != null ? [[nowT, fc.now], ...[30, 60, 90, 120].map((h) => [nowT + h * 60, fc.horizons[h].p50])] : []
  const fcLo = fc && nowT != null ? [[nowT, fc.now], ...[30, 60, 90, 120].map((h) => [nowT + h * 60, fc.horizons[h].p10])] : []
  const fcHi = fc && nowT != null ? [[nowT, fc.now], ...[30, 60, 90, 120].map((h) => [nowT + h * 60, fc.horizons[h].p90])] : []
  const simPts = fc?.simulated?.length && nowT != null ? [[nowT, fc.now], ...fc.simulated] : []
  const simT = (tsec) => { const base = new Date(a.sim_time).getTime() - (nowT - tsec) * 1000; return new Date(base + 19800000).toISOString().slice(11, 16) }

  return (
    <div className="drawer">
      <div className="dh">
        <div className="grow">
          <div className="row" style={{ gap: 6 }}>
            <Badge v={a.severity} /> <Badge v={a.status} /> {a.escalation_level > 0 && <Badge v="Critical">Escalated L{a.escalation_level}</Badge>}
            {a.count > 1 && <Badge v="Medium">×{a.count} merged</Badge>} {a.source === 'SIM' && <Badge v="SIM">SIM</Badge>}
          </div>
          <h2 style={{ margin: '6px 0 2px' }}>{a.title}</h2>
          <div className="muted" style={{ fontSize: 12 }}>
            {a.id} · {fmtTimeS(a.created)} · {a.zone_name || a.zone_id || 'no zone'} · owner <b>{a.owner_dept || '—'}</b> · rule {a.rule_id}
            {a.rules_fired?.length > 1 && <> · also {a.rules_fired.slice(1).join(', ')}</>}
          </div>
          {a.location_method && <div className="muted" style={{ fontSize: 11.5 }}>Located by <b>{a.location_method}</b>{a.error_radius_m != null && <> · ±{a.error_radius_m} m</>}</div>}
        </div>
        <button className="sm" aria-label="Close" onClick={onClose}><Icon name="close" size={14} /></button>
      </div>
      <div className="db">
        <div className="row" style={{ gap: 0 }}>
          {FLOW.map((s, i) => (
            <div key={s} style={{ flex: 1, textAlign: 'center', fontSize: 11.5, padding: '5px 0', borderBottom: `3px solid ${a.status === 'Dismissed' ? '#7f8c8d' : i <= step ? 'var(--accent)' : 'var(--line)'}`, color: i === step ? '#fff' : 'var(--muted)' }}>{s}</div>
          ))}
        </div>

        <div className="row">
          {a.status === 'Detected' && <button className="primary" disabled={busy} onClick={() => act(() => api.post(`/api/alerts/${id}/ack`), 'Acknowledged – escalation stopped')}>Acknowledge</button>}
          {['Detected', 'Assigned', 'Responding'].includes(a.status) && <button disabled={busy} onClick={() => act(() => api.post(`/api/alerts/${id}/assign_all`), 'Tasks created & nearest teams assigned')}>Assign nearest (all tasks)</button>}
          {a.status === 'Resolved' && <button className="ok" onClick={() => act(() => api.post(`/api/alerts/${id}/close`, {}), 'Closed')}>Close</button>}
          {!['Closed', 'Dismissed'].includes(a.status) && (
            <select defaultValue="" onChange={(e) => { if (e.target.value) act(() => api.post(`/api/alerts/${id}/dismiss`, { reason: e.target.value }), 'Dismissed'); e.target.value = '' }}>
              <option value="">Dismiss…</option><option value="false alarm">False alarm</option><option value="duplicate">Duplicate</option><option value="test">Test</option>
            </select>
          )}
          {!['Closed', 'Dismissed'].includes(a.status) && a.status !== 'Resolved' && (
            <button className="ghost" onClick={() => { const r = prompt('Reason to close before zone is normal (logged):'); if (r) act(() => api.post(`/api/alerts/${id}/close`, { reason: r }), 'Closed with reason') }}>Close with reason</button>
          )}
          {onAsk && <button className="ghost" onClick={() => onAsk(a)}>Explain</button>}
        </div>

        {a.feed_cameras?.length > 0 && (
          <Card title={`Live camera feed${a.feed_cameras.length > 1 ? 's' : ''}`} flush>
            <div className="live-feeds">{a.feed_cameras.map((c) => <LiveFeed key={c.id} cam={c} />)}</div>
          </Card>
        )}

        {(a.camera_id || a.snapshot_url) && (
          <div className="proof" title="Picture at the time of the alert">
            <img alt="camera snapshot" src={a.snapshot_url || `/api/cameras/${a.camera_id}/snapshot.svg?t=${a.created_tsec}`} />
            <div className="pc">{a.camera_id} · {fmtTimeS(a.created)} {a.confidence && <>· confidence {a.confidence}</>} {a.water_edge && <Badge v="Critical">water edge +1 severity</Badge>}</div>
          </div>
        )}

        {a.type === 'medical_report' && (
          <Card title={`Reported emergency · ${a.report_source}`} right={a.zone_band && <Badge v={a.zone_band}>zone {a.zone_band}</Badge>}>
            {a.description && <div style={{ fontSize: 13, marginBottom: 6 }}>“{a.description}”{a.reporter && <span className="muted"> – {a.reporter}</span>}</div>}
            <div className="muted" style={{ fontSize: 11.5, marginBottom: 4 }}>Nearest cameras – check the scene before dispatch:</div>
            <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: 6 }}>
              {(a.nearest_cameras || []).map((c) => <div className="proof" key={c.camera_id}><img alt={c.camera_id} src={c.snapshot_url} /><div className="pc">{c.camera_id} · {c.distance_m} m</div></div>)}
            </div>
          </Card>
        )}

        {medical && (
          <Card title="Medical response (UC-08)">
            <div className="row">
              {a.confirmed == null && a.type === 'fall' && <><button className="primary" onClick={() => act(() => api.post(`/api/alerts/${id}/confirm`, { confirm: true }), 'Confirmed – Health desk notified')}>Confirm fall</button>
                <button className="danger" onClick={() => act(() => api.post(`/api/alerts/${id}/confirm`, { confirm: false, reason: 'false alarm' }), 'Marked false alarm')}>False alarm</button></>}
              {a.confirmed && <Badge v="OK">Confirmed</Badge>}
              <button disabled={busy} onClick={() => act(() => api.post(`/api/alerts/${id}/assign_nearest_medical`), 'Nearest medical team & ambulance assigned')}>Assign nearest</button>
              <button disabled={busy || a.corridor?.status === 'Active'} onClick={() => act(() => api.post(`/api/alerts/${id}/corridor`), '3 m corridor activated')}>Activate corridor</button>
              {a.corridor && <Badge v={a.corridor.status === 'Active' ? 'High' : 'Ended'}>Corridor {a.corridor.status} · ETA {a.corridor.eta_min} min</Badge>}
              {a.hospital_prealert ? <Badge v="OK">{a.hospital_prealert.name} pre-alerted {fmtTime(a.hospital_prealert.time)}</Badge>
                : ['R2', 'R4', 'R8'].includes(user.role) && <button disabled={busy} onClick={() => act(() => api.post(`/api/alerts/${id}/prealert_hospital`), 'Nearest hospital pre-alerted')}>Pre-alert hospital</button>}
            </div>
          </Card>
        )}

        {live && (
          <Card title={<h2>Zone now: {live.density} p/m² · {live.cls} {live.low_confidence && <Badge v="LowConf" title="Monitored coverage below the floor – indicative only">low confidence</Badge>}</h2>} right={<span className="muted">trend {live.trend10 > 0 ? '+' : ''}{live.trend10}% /10 min · coverage {live.coverage}%{live.use_pct != null && ` · capacity used ${live.use_pct}%`}</span>}>
            <LineChart height={150} xFormat={simT}
              series={[{ name: 'Density', color: '#4dabf7', points: histPts, area: true },
                ...(fcPts.length ? [{ name: 'Forecast p50', color: '#f39c12', points: fcPts, dash: true }, { name: 'p10', color: '#7d6a3a', points: fcLo, dash: true, width: 1 }, { name: 'p90', color: '#7d6a3a', points: fcHi, dash: true, width: 1 }] : []),
                ...(simPts.length ? [{ name: 'Simulated from now', color: '#9b59b6', points: simPts, dash: true }] : [])]}
              hlines={[{ y: live.bands.high, color: '#e67e22', label: 'High' }, { y: live.bands.critical, color: '#e74c3c', label: 'Critical' }]} />
            {fc && <div className="row" style={{ fontSize: 12.5 }}>
              <span>+30: <b>{fc.horizons[30].p50}</b> ({fc.horizons[30].p10}–{fc.horizons[30].p90})</span>
              <span>+1 h: <b>{fc.horizons[60].p50}</b></span><span>+2 h: <b>{fc.horizons[120].p50}</b> ({fc.horizons[120].p10}–{fc.horizons[120].p90})</span>
              <span className="right">{fc.time_to_critical_min != null ? <Badge v="Critical">Critical in {fc.time_to_critical_min} min (conf {fc.confidence})</Badge> : fc.time_to_high_min != null ? <Badge v="High">High in {fc.time_to_high_min} min</Badge> : <Badge v="OK">No critical in 2 h</Badge>}</span>
            </div>}
            <div className="muted" style={{ fontSize: 11 }}>Forecast: {fc?.fallback ? <span className="fallback">{fc.engine}</span> : fc?.engine} · advice only – diversions need human approval</div>
          </Card>
        )}

        {crowd && (
          <Card title={`Options (simulated ${a.options_sim?.minutes >= 60 ? a.options_sim.minutes / 60 + ' h' : '30 min'} ahead)`} right={<div className="row">
            <select value={simMin} onChange={(e) => setSimMin(Number(e.target.value))} aria-label="What-if horizon"><option value={30}>30 min</option><option value={60}>1 hour</option><option value={120}>2 hours</option></select>
            <button className="sm primary" disabled={busy} onClick={() => act(() => api.post(`/api/alerts/${id}/simulate`, { minutes: simMin }), 'Options simulated')}><Icon name="play" size={14} />Simulate</button></div>}>
            {!a.options_sim && <div className="muted">No options simulated yet</div>}
            {a.options_sim && (
              <Table rowKey={(r) => r.id} rows={a.options_sim.results} cols={[
                { h: 'Option', r: (r) => <><b>{r.id}</b> {r.name} {r.band && <Badge v={r.band === 'Red' ? 'Critical' : 'Moderate'}>{r.band} band</Badge>} {r.needs_r3 && <Badge v="Medium">R3</Badge>}</> },
                { h: 'Peak', r: (r) => <><b>{r.peak_density}</b> <Badge v={r.peak_class} /></> },
                ...(a.options_sim.minutes >= 60 ? [{ h: '1st h / 2nd h peak', r: (r) => `${r.peak_h1} / ${r.peak_h2 ?? '—'}` }] : []),
                { h: 'To normal', r: (r) => (r.time_to_normal_min != null ? `${r.time_to_normal_min} min` : `>${a.options_sim.minutes || 30} min`) },
                { h: '≥High', r: (r) => `${r.minutes_above_high} min` },
                { h: '', r: (r) => r.id !== '0' && !['Closed', 'Dismissed'].includes(a.status) && <button className="sm primary" disabled={busy || (dv && ['Proposed', 'Executed'].includes(dv.status))} onClick={() => act(() => api.post(`/api/alerts/${id}/approve`, { option: r.id }), r.needs_r3 && !['R3', 'R1', 'R8'].includes(user.role) ? 'Sent to R3 for approval' : 'Option approved & executed')}>Approve</button> },
              ]} />
            )}
            {a.options_sim && <div className="muted" style={{ fontSize: 11 }}>{a.options_sim.engine} · made {fmtTimeS(a.options_sim.made)}{a.options_sim.results.find((r) => r.alt_zone) && ` · alt zone peak ${a.options_sim.results.find((r) => r.alt_zone).alt_peak} p/m²`}</div>}
          </Card>
        )}

        {dv && (
          <Card title={`Diversion ${dv.id}`} right={<Badge v={dv.status} />}>
            <div style={{ fontSize: 13 }}>{dv.option_name} · proposed by {dv.proposed_by}{dv.approved_by && <> · approved by <b>{dv.approved_by}</b></>} {dv.override && <Badge v="Critical">EMERGENCY OVERRIDE</Badge>}</div>
            <div className="row" style={{ marginTop: 8 }}>
              {dv.status === 'Proposed' && ['R3', 'R1', 'R8'].includes(user.role) && <button className="primary" onClick={() => act(() => api.post(`/api/diversions/${dv.id}/approve`), 'Diversion approved & executed')}>Approve (R3)</button>}
              {dv.status === 'Proposed' && user.role === 'R2' && <>
                <span className="muted">Waiting for R3 {a.r3_wait_min} min</span>
                <button className="danger" onClick={() => act(() => api.post(`/api/diversions/${dv.id}/override`), 'Emergency override executed (logged)')}>Emergency override</button>
              </>}
              {['Executed', 'Verified'].includes(dv.status) && ['R3', 'R1', 'R8'].includes(user.role) && <button onClick={() => act(() => api.post(`/api/diversions/${dv.id}/end`), 'Diversion ended')}>End diversion</button>}
            </div>
            <div className="timeline" style={{ marginTop: 8 }}>{dv.history.map((h, i) => <div className="ev" key={i}><span className="when">{fmtTimeS(h.time)}</span> {h.text}</div>)}</div>
          </Card>
        )}

        {(crowd || a.type === 'flow_reversal') && a.zone_id && L && (() => {
          const aoi = L.zones.features.find((f) => f.properties.id === a.zone_id)?.properties.aoi
          const zAoi = Object.fromEntries(L.zones.features.map((f) => [f.properties.id, f.properties.aoi]))
          const gates = L.gates.features.map((f) => f.properties).filter((g) => zAoi[g.zone_id] === aoi && g.id !== 'G-T2')
          const can = ['R2', 'R3', 'R8'].includes(user.role)
          return (
            <Card title="Entry gates in this area" right={<button className="sm" onClick={() => act(() => api.post(`/api/holding/${a.zone_id.startsWith('Z-T') ? 'H-K1' : ['Z-VG', 'Z-KB'].includes(a.zone_id) ? 'H-2' : 'H-1'}`, { open: true }), 'Holding area opened')}>Open holding area</button>}>
              <div className="muted" style={{ fontSize: 11.5, marginBottom: 6 }}>Close or regulate the gates feeding {L.zones.features.find((f) => f.properties.id === a.zone_id)?.properties.name || a.zone_id}; people arriving at a closed gate are sent to the nearest open one.</div>
              {gates.map((g) => {
                const st = state?.gates?.[g.id] || g.status
                const feeds = g.zone_id === a.zone_id
                return <div key={g.id} className="row" style={{ marginBottom: 4 }}>
                  <b style={{ width: 44 }}>{g.id}</b><span className="grow" style={{ fontWeight: feeds ? 600 : 400 }}>{g.name}{feeds && <span className="muted" style={{ fontWeight: 400 }}> · feeds this zone</span>}</span>
                  <Badge v={st === 'Closed' ? 'Critical' : st === 'Regulated' ? 'Medium' : 'OK'}>{st}</Badge>
                  {can && ['Open', 'Regulated', 'Closed'].filter((x) => x !== st).map((x) => <button key={x} className={'sm ' + (x === 'Closed' ? 'danger' : '')} onClick={() => act(() => api.post(`/api/gates/${g.id}`, { status: x }), `${g.id} ${x === 'Regulated' ? 'regulated' : x.toLowerCase()}`)}>{x === 'Regulated' ? 'Regulate' : x === 'Closed' ? 'Close' : 'Open'}</button>)}
                </div>
              })}
            </Card>)
        })()}

        <Card title={`Tasks (${a.tasks_detail.length})`}>
          {a.playbook_detail && a.tasks_detail.length === 0 && <div className="muted" style={{ marginBottom: 6 }}>Playbook {a.playbook_detail.name}: {a.playbook_detail.steps.map((s) => s.title).join(' · ')}</div>}
          <Table rows={a.tasks_detail} empty="No tasks yet – approve an option or use Assign nearest" cols={[
            { h: 'Task', r: (t) => <><b>{t.title}</b><div className="muted" style={{ fontSize: 11 }}>{t.id} · {t.dept}{t.photo_required && ' · photo req.'}</div></> },
            { h: 'Team', r: (t) => t.team_id ? <>{t.team_id}<div className="muted" style={{ fontSize: 11 }}>ETA {t.eta_min} min</div></> : (
              <div className="col">
                <button className="sm" onClick={() => act(() => api.post(`/api/tasks/${t.id}/assign`, {}), 'Nearest team assigned')}>Assign nearest</button>
                <button className="sm ghost" onClick={async () => setSugg({ ...sugg, [t.id]: await api.get(`/api/tasks/${t.id}/suggest`) })}>suggest…</button>
                {sugg[t.id] && sugg[t.id].map((s) => <button key={s.id} className="sm" onClick={() => act(() => api.post(`/api/tasks/${t.id}/assign`, { team_id: s.id }), `Assigned ${s.id}`)}>{s.id} · {s.eta_min} min</button>)}
              </div>) },
            { h: 'Status', r: (t) => <><Badge v={t.status} />{t.photo && <a href={t.photo} target="_blank" rel="noreferrer"> </a>}</> },
          ]} />
        </Card>

        {msgs.length > 0 && (
          <Card title={`Messages sent (${msgs.length})`}>
            <Table maxHeight={180} rows={msgs} cols={[{ h: 'Time', r: (m) => fmtTimeS(m.time) }, { h: 'Ch', k: 'channel' }, { h: 'Target', k: 'target' }, { h: 'Text', r: (m) => <span style={{ fontSize: 12 }}>{m.text || <i className="muted">clear</i>} {m.status === 'failed' && <Badge v="Critical">failed → manual</Badge>}</span> }]} />
          </Card>
        )}

        <Card title="History (audit)">
          <div className="timeline">
            {(a.history || []).map((h, i) => <div className="ev" key={i}><span className="when">{fmtTimeS(h.time)}</span> <b>{h.action}</b> – {h.text} <span className="muted">({h.user})</span></div>)}
          </div>
        </Card>
      </div>
    </div>
  )
}
