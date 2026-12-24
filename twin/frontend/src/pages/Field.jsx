import React, { useEffect, useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api, auth } from '../api'
import { LiveProvider, useLive, useEvent } from '../store'
import { Badge, Field as F } from '../components/ui'
import { baseLayers, fc, pt } from '../mapstyle'

function FieldLogin({ onDone }) {
  const [teams, setTeams] = useState([])
  const [team, setTeam] = useState('')
  const [otp, setOtp] = useState(null)
  const [code, setCode] = useState('')
  const [consent, setConsent] = useState(false)
  const [err, setErr] = useState(null)
  const params = new URLSearchParams(location.search)
  useEffect(() => { api.get('/api/field/teams').then((t) => { setTeams(t); setTeam(params.get('team') || t[0]?.id || '') }) }, [])
  return (
    <div className="field-app">
      <header><div className="brand"><div className="logo" />Field view</div><span className="muted right">Pushkaralu DT</span></header>
      <main>
        <div className="task-card col">
          <div className="big">Sign in once per shift</div>
          <F label="Team"><select value={team} onChange={(e) => setTeam(e.target.value)}>{teams.map((t) => <option key={t.id} value={t.id}>{t.id} – {t.name} ({t.dept})</option>)}</select></F>
          {!otp ? <button className="primary" onClick={async () => { try { setOtp(await api.post('/api/field/login', { team_id: team })); setErr(null) } catch (e) { setErr(e.message) } }}>Send OTP</button> : <>
            <div className="muted">OTP sent to {otp.otp_sent_to}. <span className="badge b-SIM">SIM SMS</span> code: <b className="mono">{otp.sim_otp}</b></div>
            <F label="OTP"><input inputMode="numeric" value={code} onChange={(e) => setCode(e.target.value)} /></F>
            <label className="row"><input type="checkbox" checked={consent} onChange={() => setConsent(!consent)} /> I consent to share my location during duty hours only.</label>
            <button className="primary" disabled={!consent || !code} onClick={async () => { try { const r = await api.post('/api/field/verify', { team_id: team, otp: code, consent }); auth.setField(r.token, r.team); onDone() } catch (e) { setErr(e.message) } }}>Verify & start shift</button>
          </>}
          {err && <div className="err">{err}</div>}
        </div>
      </main>
    </div>
  )
}

function FieldMain({ onLogout }) {
  const { state, layers: L, toast, toasts } = useLive()
  const team = auth.team
  const [tasks, setTasks] = useState([])
  const [sel, setSel] = useState(null)
  const [note, setNote] = useState('')
  const [report, setReport] = useState(null)
  const [busy, setBusy] = useState(false)
  const [gps, setGps] = useState(false)
  const load = () => api.get('/api/tasks?status=open', { field: true }).then(setTasks).catch(() => {})
  useEffect(() => { load(); const t = setInterval(load, 3000); return () => clearInterval(t) }, [])
  useEvent(['task'], (ev) => { if (ev.task.team_id === team.id) { load(); if (ev.task.status === 'Assigned') { toast('New task: ' + ev.task.title, 'danger'); try { navigator.vibrate && navigator.vibrate(300) } catch {} } } })
  useEffect(() => {
    if (!gps || !navigator.geolocation) return
    const id = navigator.geolocation.watchPosition((p) => api.post('/api/field/position', { lon: p.coords.longitude, lat: p.coords.latitude }, { field: true }).catch(() => {}), () => {}, { enableHighAccuracy: true })
    return () => navigator.geolocation.clearWatch(id)
  }, [gps])
  const t = tasks.find((x) => x.id === sel) || tasks[0]
  const me = state?.teams.find((x) => x.id === team.id)
  const layers = useMemo(() => {
    if (!L) return []
    const out = baseLayers(L, { buildings: true })
    if (t?.route) out.push({ id: 'route', type: 'line', data: { type: 'Feature', geometry: t.route, properties: {} }, paint: { 'line-color': '#00e5ff', 'line-width': 5 } })
    if (t?.search_area) out.push({ id: 'sa', type: 'fill', data: { type: 'Feature', geometry: t.search_area, properties: {} }, paint: { 'fill-color': '#f39c12', 'fill-opacity': 0.2 } })
    if (t) out.push({ id: 'dest', type: 'circle', data: fc([pt(t.location[0], t.location[1])]), paint: { 'circle-radius': 10, 'circle-color': '#e74c3c', 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 } })
    if (me) out.push({ id: 'me', type: 'circle', data: fc([pt(me.lon, me.lat)]), paint: { 'circle-radius': 8, 'circle-color': '#4dabf7', 'circle-stroke-color': '#fff', 'circle-stroke-width': 3 } })
    if (report?.lon) out.push({ id: 'rep', type: 'circle', data: fc([pt(report.lon, report.lat)]), paint: { 'circle-radius': 9, 'circle-color': '#f39c12' } })
    return out
  }, [L, t, me, report])
  const act = async (action, extra = {}) => {
    setBusy(true)
    try {
      const body = { ...extra }
      if (action === 'arrive' && me) { body.lon = me.lon; body.lat = me.lat }
      await api.post(`/api/tasks/${t.id}/${action}`, body, { field: true })
      toast(`Task ${action === 'done' ? 'completed' : action + 'ed'}`, 'ok'); setNote(''); load()
    } catch (e) { toast(e.message, 'danger') } finally { setBusy(false) }
  }
  const photoDone = async (file) => {
    const r = file ? await api.upload(file, true) : { url: '/api/sim/photo.svg?task=' + t.id }
    act('done', { photo: r.url, note })
  }
  return (
    <div className="field-app">
      <header>
        <div className="brand"><div className="logo" /><div>{team.name}<small className="muted">{team.id} · {team.dept}</small></div></div>
        <span className="right" />
        {state && <span className="clock">{state.t.slice(11, 16)}</span>}
        <button className="sm" onClick={onLogout}>End shift</button>
      </header>
      <main>
        <label className="row muted" style={{ fontSize: 12 }}><input type="checkbox" checked={gps} onChange={() => setGps(!gps)} /> Share device GPS (demo positions are synthetic – leave off unless at site)</label>
        {tasks.length === 0 && <div className="task-card"><div className="big">No open tasks</div><div className="muted">Stay available. New tasks appear here automatically.</div></div>}
        {tasks.length > 1 && <div className="row">{tasks.map((x) => <span key={x.id} className={'chip ' + (t?.id === x.id ? 'on' : '')} onClick={() => setSel(x.id)}>{x.id}</span>)}</div>}
        {t && (
          <div className="task-card col">
            <div className="row"><Badge v={t.severity || 'Medium'} /><Badge v={t.status} /><span className="muted right">{t.id}</span></div>
            <div className="big">{t.title}</div>
            <div className="muted">{t.zone_id || ''} · ETA {t.eta_min ?? '—'} min {t.photo_required && '· photo required to close'}</div>
            <TwinMap center={t.location} zoom={17} layers={layers} flyTo={{ center: t.location, zoom: 17 }} style={{ height: 260 }} onClick={(ll) => report && setReport({ ...report, lon: ll.lng, lat: ll.lat })} />
            <div className="task-actions">
              {t.status === 'Assigned' && <button className="primary" disabled={busy} onClick={() => act('accept')}>Accept</button>}
              {t.status === 'Assigned' && <button className="danger" disabled={busy} onClick={() => act('reject')}>Can't take</button>}
              {['Accepted', 'Assigned'].includes(t.status) && <a className="btn" style={{ justifyContent: 'center', padding: 11 }} href={`https://www.openstreetmap.org/directions?engine=fossgis_osrm_foot&route=${me ? `${me.lat},${me.lon}` : ''};${t.location[1]},${t.location[0]}`} target="_blank" rel="noreferrer">Navigate</a>}
              {t.status === 'Accepted' && <button disabled={busy} onClick={() => act('arrive')}>Arrived</button>}
            </div>
            {['Accepted', 'Arrived'].includes(t.status) && <>
              <textarea rows={2} placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
              <div className="task-actions">
                <label className="btn primary" style={{ justifyContent: 'center', padding: 11 }}>Done + photo<input type="file" accept="image/*" capture="environment" style={{ display: 'none' }} onChange={(e) => e.target.files[0] && photoDone(e.target.files[0])} /></label>
                <button disabled={busy} onClick={() => (t.photo_required ? photoDone(null) : act('done', { note }))}>{t.photo_required ? 'Done (demo photo)' : 'Done'}</button>
              </div>
            </>}
          </div>
        )}
        <div className="task-card col">
          {!report ? <button onClick={() => setReport({ title: '', severity: 'Medium' })}>Report incident</button> : <>
            <div className="big">Report incident</div>
            <input placeholder="What happened?" value={report.title} onChange={(e) => setReport({ ...report, title: e.target.value })} />
            <select value={report.severity} onChange={(e) => setReport({ ...report, severity: e.target.value })}><option>Low</option><option>Medium</option><option>High</option></select>
            <div className="muted">{report.lon ? 'pinned' : 'Tap the map above to pin the location (or use my position)'}</div>
            <input type="file" accept="image/*" capture="environment" onChange={async (e) => { const f = e.target.files[0]; if (f) { const r = await api.upload(f, true); setReport((x) => ({ ...x, photo: r.url })) } }} />
            <div className="task-actions">
              <button className="primary" onClick={async () => {
                const loc = report.lon ? report : me ? { lon: me.lon, lat: me.lat } : null
                if (!loc) return toast('Pin a location', 'danger')
                try { const a = await api.post('/api/alerts', { type: 'field_report', title: report.title || 'Field report', severity: report.severity, lon: loc.lon, lat: loc.lat, photo: report.photo }, { field: true }); toast(`Reported as ${a.id}`, 'ok'); setReport(null) } catch (e) { toast(e.message, 'danger') }
              }}>Send report</button>
              <button className="ghost" onClick={() => setReport(null)}>Cancel</button>
            </div>
          </>}
        </div>
      </main>
      <div className="toasts">{toasts.map((x) => <div key={x.id} className={'toast ' + x.kind}>{x.text}</div>)}</div>
    </div>
  )
}

export default function Field() {
  const [tok, setTok] = useState(auth.fieldToken)
  if (!tok || !auth.team) return <FieldLogin onDone={() => setTok(auth.fieldToken)} />
  return (
    <LiveProvider token={tok} field>
      <FieldMain onLogout={async () => { try { await api.post('/api/field/logout', {}, { field: true }) } catch {} auth.clearField(); setTok(null) }} />
    </LiveProvider>
  )
}
