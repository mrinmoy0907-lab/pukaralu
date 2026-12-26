// Pro model face recognition (FRS): person records, watchlists, past-alert search, detections on the map and evidence.
// Biometric data – shown only to the roles the server allows; every view and change is audited on the server.
import React, { useMemo, useState } from 'react'
import { api, auth, withToken } from '../api'
import TwinMap, { boundsOf } from '../components/TwinMap'
import Icon from '../components/Icon'
import { AOI, fc, pt } from '../mapstyle'
import { useAsync, useLive } from '../store'
import { Badge, Card, Field, Kpi, Modal, Table, useBusy } from '../components/ui'

const MANAGE = ['R8', 'R2', 'R6']
const STATUS = { registered: 'Registered', watching: 'Being watched', found: 'Found', closed: 'Closed' }
const STATUS_B = { registered: 'Draft', watching: 'Active', found: 'OK', closed: 'Low' }
const PSTAT_B = { new: 'High', acknowledged: 'Medium', confirmed: 'OK', 'false match': 'Low', closed: 'Low' }
// any ISO time (UTC or with offset) → 'YYYY-MM-DD HH:MM:SS' in IST
const ist = (s) => {
  if (!s) return '—'
  const d = new Date(s)
  if (isNaN(d)) return String(s).replace('T', ' ').slice(0, 19)
  return new Date(d.getTime() + 330 * 60000).toISOString().replace('T', ' ').slice(0, 19)
}
const ago = (s) => { if (!s) return ''; const d = (Date.now() - new Date(s).getTime()) / 1000; return d < 90 ? `${Math.round(d)} s ago` : d < 5400 ? `${Math.round(d / 60)} min ago` : d < 172800 ? `${Math.round(d / 3600)} h ago` : `${Math.round(d / 86400)} days ago` }
const pct = (v) => (v == null ? '—' : `${Math.round(v * 100)}%`)
const localInput = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
const toIso = (v) => (v ? new Date(v).toISOString() : null)

function Face({ pid, v, size = 44 }) {
  const [bad, setBad] = useState(false)
  if (bad) return <div className="frs-face ph" style={{ width: size, height: size }}><Icon name="users" size={size / 2.4} /></div>
  return <img className="frs-face" style={{ width: size, height: size }} src={withToken(`/api/frs/persons/${pid}/face.jpg`) + `&v=${encodeURIComponent(v || '')}`} alt="Registered photo" onError={() => setBad(true)} />
}

function NewPerson({ cats, onClose, onDone }) {
  const { toast } = useLive()
  const [f, setF] = useState({ name: '', category: cats[0], reference: '', notes: '' })
  const [file, setFile] = useState(null)
  const [busy, run] = useBusy()
  const prev = useMemo(() => (file ? URL.createObjectURL(file) : null), [file])
  const save = () => run(async () => {
    const fd = new FormData()
    Object.entries(f).forEach(([k, v]) => fd.append(k, v))
    fd.append('file', file)
    try { const p = await api.post('/api/frs/persons', fd); toast(`${p.person_name} registered (${p.person_id})`, 'ok'); onDone(p) } catch (e) { toast(e.message, 'danger') }
  })
  return (
    <Modal title="Register a person" onClose={onClose} actions={<><button className="ghost" onClick={onClose}>Cancel</button><button className="primary" disabled={busy || !f.name || !file} onClick={save}>Register</button></>}>
      <div className="frs-new">
        <label className="frs-drop">
          {prev ? <img src={prev} alt="Face photo" /> : <span><Icon name="camera" size={22} /><br />Face photo<br /><small>JPEG / PNG, face clearly visible</small></span>}
          <input type="file" accept="image/jpeg,image/png" onChange={(e) => setFile(e.target.files[0] || null)} />
        </label>
        <div className="form" style={{ flex: 1 }}>
          <Field label="Name or case label" full><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="e.g. Ravi Kumar / Unknown child, Pushkar Ghat" /></Field>
          <Field label="Category"><select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>{cats.map((c) => <option key={c}>{c}</option>)}</select></Field>
          <Field label="Reference (case / complaint no.)"><input value={f.reference} onChange={(e) => setF({ ...f, reference: e.target.value })} placeholder="e.g. MP-0042" /></Field>
          <Field label="Notes (description, last seen …)" full><input value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></Field>
        </div>
      </div>
      <p className="muted" style={{ fontSize: 12 }}>The photo is kept on the portal server only (re-encoded, location and camera details removed) and sent to the Pro model only when monitoring or a search is started. Every view is recorded in the audit log.</p>
    </Modal>
  )
}

function Watch({ p, cams, mode, can, reload }) {
  const { toast } = useLive()
  const [busy, run] = useBusy()
  const [w, setW] = useState({ cameras: [], end: localInput(new Date(Date.now() + 3 * 86400000)), confidence: 0.6 })
  const [s, setS] = useState({ start: localInput(new Date(Date.now() - 86400000)), end: localInput(new Date()), confidence: 0.5 })
  const [req, setReq] = useState(null)
  const [res, setRes] = useState(null)
  const act = (p.watchlists || []).filter((x) => x.status === 'active' || x.status === 'dry-run')
  const body = { cameras: w.cameras, end: toIso(w.end), confidence: Number(w.confidence) }
  const start = () => run(async () => { try { const r = await api.post(`/api/frs/persons/${p.person_id}/watch`, body); toast(r.status === 'dry-run' ? 'Dry run: request prepared, not sent' : `Monitoring started (watchlist ${r.watchlist_id})`, r.status === 'dry-run' ? 'warn' : 'ok'); reload() } catch (e) { toast(e.message, 'danger') } })
  const stop = (id) => run(async () => { if (!confirm('Stop monitoring this person?')) return; try { const r = await api.del(`/api/frs/watchlists/${id}`); toast(r.message, 'ok'); reload() } catch (e) { toast(e.message, 'danger') } })
  const preview = () => run(async () => { try { setReq((await api.post(`/api/frs/persons/${p.person_id}/watch/preview`, body)).request) } catch (e) { toast(e.message, 'danger') } })
  const search = () => run(async () => {
    try { const r = await api.post(`/api/frs/persons/${p.person_id}/search`, { start: toIso(s.start), end: toIso(s.end), confidence: Number(s.confidence), cameras: w.cameras }); setRes(r); if (r.sent) { toast(`${r.count} matches found (${r.new} new)`, 'ok'); reload() } } catch (e) { toast(e.message, 'danger') }
  })
  const closed = ['found', 'closed'].includes(p.registration_status)
  return (
    <div className="grid g2">
      <Card title="Real-time monitoring (watchlist)" right={act.length ? <Badge v="Active">{act[0].status === 'dry-run' ? 'dry run' : 'watching'}</Badge> : <Badge v="Draft">not watched</Badge>}>
        {act.map((x) => <div key={x.watchlist_id} className="frs-wl">
          <div><b>{x.status === 'dry-run' ? 'Dry-run watchlist' : 'Watchlist'}</b> <span className="mono" style={{ fontSize: 11 }}>{x.watchlist_id}</span>
            <div className="muted" style={{ fontSize: 12 }}>until {ist(x.end_date)} · {x.cameras.length ? `${x.cameras.length} cameras` : 'all Pro model cameras'} · min. match {pct(x.confidence)}{x.status_note ? ' · ' + x.status_note : ''}</div></div>
          {can && <button className="sm ghost" disabled={busy} onClick={() => stop(x.watchlist_id)}>Stop</button>}
        </div>)}
        {can && !act.length && !closed && <>
          <Field label="Cameras">
            <select multiple value={w.cameras} onChange={(e) => setW({ ...w, cameras: [...e.target.selectedOptions].map((o) => o.value) })} style={{ minHeight: 84 }} aria-label="Cameras to watch">
              {cams.map((c) => <option key={c.mf_id} value={c.mf_id}>{c.name}{c.location ? ' · ' + c.location : ''}</option>)}
            </select>
          </Field>
          <div className="muted" style={{ fontSize: 11.5, margin: '-4px 0 8px' }}>{w.cameras.length ? `${w.cameras.length} chosen` : 'none chosen = every Pro model camera'} (Ctrl-click for several)</div>
          <div className="form">
            <Field label="Watch until"><input type="datetime-local" value={w.end} onChange={(e) => setW({ ...w, end: e.target.value })} /></Field>
            <Field label={`Minimum match score · ${pct(w.confidence)}`}><input type="range" min="0.3" max="0.95" step="0.05" value={w.confidence} onChange={(e) => setW({ ...w, confidence: e.target.value })} /></Field>
          </div>
          <div className="row" style={{ marginTop: 8 }}>
            <button className="primary" disabled={busy} onClick={start}><Icon name="live" />{mode === 'live' ? 'Start monitoring' : 'Prepare (dry run)'}</button>
            <button className="ghost" disabled={busy} onClick={preview}>Show request</button>
          </div>
        </>}
        {closed && <div className="muted">This record is {STATUS[p.registration_status].toLowerCase()} – monitoring is off. Reopen it to watch again.</div>}
        {req && <details open className="frs-req"><summary>Request to the Pro model (photo and sign-in hidden)</summary><pre>{JSON.stringify(req, null, 1)}</pre></details>}
      </Card>
      <Card title="Search past camera footage">
        <div className="form">
          <Field label="From"><input type="datetime-local" value={s.start} onChange={(e) => setS({ ...s, start: e.target.value })} /></Field>
          <Field label="To"><input type="datetime-local" value={s.end} onChange={(e) => setS({ ...s, end: e.target.value })} /></Field>
          <Field label={`Minimum match score · ${pct(s.confidence)}`}><input type="range" min="0.3" max="0.95" step="0.05" value={s.confidence} onChange={(e) => setS({ ...s, confidence: e.target.value })} /></Field>
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <button disabled={busy || !can} onClick={search}><Icon name="search" />Search</button>
          <span className="muted" style={{ fontSize: 12 }}>{w.cameras.length ? `${w.cameras.length} cameras chosen on the left` : 'all Pro model cameras'}</span>
        </div>
        {res && !res.sent && <div className="warnbox" style={{ marginTop: 8 }}>{res.message}</div>}
        {res?.sent && <div className="okbox" style={{ marginTop: 8 }}>{res.count} matches found, {res.new} new – listed under Sightings.</div>}
      </Card>
    </div>
  )
}

function Overlay({ coords }) {
  const shapes = (coords || []).filter((s) => s?.length >= 2)
  if (!shapes.length) return null
  return <svg className="ev-ov" viewBox="0 0 1 1" preserveAspectRatio="none">
    {shapes.map((s, i) => <polygon key={i} points={s.map((q) => `${q.x},${q.y}`).join(' ')} fill="rgba(231,76,60,.12)" stroke="#e74c3c" strokeWidth="0.006" />)}
  </svg>
}

function Sighting({ id, persons, onClose, reload }) {
  const { toast } = useLive()
  const e = useAsync(() => api.get(`/api/frs/events/${id}`), [id])
  const [note, setNote] = useState('')
  const [to, setTo] = useState('')
  const [busy, run] = useBusy()
  const [pic, setPic] = useState(null)
  const r = e.data
  if (!r) return <Card title="Sighting"><div className="muted">Loading…</div></Card>
  const pics = r.evidence.filter((k) => k !== 'video')
  const cur = pic && pics.includes(pic) ? pic : pics.includes('frame') ? 'frame' : pics[0]
  const act = (action, extra = {}) => run(async () => { try { await api.post(`/api/frs/events/${id}/action`, { action, note: note || undefined, ...extra }); setNote(''); e.reload(); reload(); toast('Saved', 'ok') } catch (x) { toast(x.message, 'danger') } })
  return (
    <Card title={<span className="row" style={{ gap: 8 }}><Badge v={PSTAT_B[r.processing_status] || 'Draft'}>{r.processing_status}</Badge>{r.person_name || 'Not linked to a person'}</span>} right={<button className="sm ghost" onClick={onClose} aria-label="Close"><Icon name="close" size={13} /></button>}>
      <div className="frs-cmp">
        <figure>{r.person_id ? <Face pid={r.person_id} size={120} /> : <div className="frs-face ph" style={{ width: 120, height: 120 }}>?</div>}<figcaption>Registered photo</figcaption></figure>
        <figure>{r.evidence.includes('image') || r.evidence.includes('blob')
          ? <img className="frs-crop" src={withToken(`/api/frs/events/${id}/evidence/${r.evidence.includes('image') ? 'image' : 'blob'}`)} alt="Face seen by the camera" onError={(x) => { x.currentTarget.style.visibility = 'hidden' }} />
          : <div className="frs-face ph" style={{ width: 120, height: 120 }}><Icon name="camera" size={30} /></div>}<figcaption>Face seen by the camera</figcaption></figure>
        <div className="frs-score">
          <span>Match score</span><b>{pct(r.event_score)}</b>
          <div className="ev-bar"><i style={{ width: `${Math.round((r.event_score || 0) * 100)}%`, background: (r.event_score || 0) >= 0.8 ? '#2ecc71' : (r.event_score || 0) >= 0.6 ? '#f1c40f' : '#e67e22' }} /></div>
          <small className="muted">face detected with {pct(r.detection_confidence)} confidence</small>
        </div>
      </div>
      {pics.length > 0 && <>
        <div className="seg" style={{ margin: '10px 0 6px' }}>{pics.map((k) => <button key={k} className={cur === k ? 'on' : ''} onClick={() => setPic(k)}>{{ frame: 'Full frame', image: 'Face crop', blob: 'Region of interest' }[k]}</button>)}</div>
        <div className="ev-frame" style={{ aspectRatio: '16 / 9' }}><img src={withToken(`/api/frs/events/${id}/evidence/${cur}`)} alt="Evidence" onError={(x) => { x.currentTarget.style.opacity = 0.15 }} />{cur === 'frame' && <Overlay coords={r.object_coords} />}</div>
      </>}
      {!pics.length && <div className="muted" style={{ fontSize: 12.5, margin: '8px 0' }}>The Pro model sent no picture with this sighting.</div>}
      {r.evidence.includes('video') && <a className="sm" href={withToken(`/api/frs/events/${id}/evidence/video`)} target="_blank" rel="noreferrer">Open the evidence clip</a>}
      <div className="ev-facts frs-facts" style={{ marginTop: 10 }}>
        <div><span>When</span><b>{ist(r.ts_ist)} IST</b><small>{ago(r.event_timestamp)}</small></div>
        <div><span>Camera</span><b>{r.camera_name || r.camera_id}</b><small>{r.location || ''}</small></div>
        <div><span>Place</span><b>{r.lat != null ? `${r.lat.toFixed(5)}, ${r.lon.toFixed(5)}` : 'not placed'}</b><small>{r.place_method}</small></div>
        <div><span>How it came in</span><b>{{ webhook: 'Live alert', search: 'Footage search', simulated: 'Simulated (training)' }[r.source] || r.source}</b><small>{r.task_label || r.event_type}{r.priority ? ' · ' + r.priority : ''}</small></div>
        {r.twin_alert_id && <div><span>Twin alert</span><b>{r.twin_alert_id}</b><small>Alerts & Tasks</small></div>}
      </div>
      {r.attributes && <div className="ev-chips">{Object.entries(r.attributes).map(([k, v]) => <span key={k}>{k.replace(/([a-z])([A-Z])/g, '$1 $2')}: <b>{typeof v === 'number' && v <= 1 ? pct(v) : String(v)}</b></span>)}</div>}
      <div className="row" style={{ gap: 6, marginTop: 10, flexWrap: 'wrap' }}>
        <input style={{ flex: 1, minWidth: 160 }} value={note} onChange={(x) => setNote(x.target.value)} placeholder="Note (e.g. field team sent, person met at …)" />
        <button className="sm" disabled={busy} onClick={() => act('acknowledge')}>Acknowledge</button>
        <button className="sm primary" disabled={busy || !r.person_id} onClick={() => act('confirm')}>Confirm – it is the person</button>
        <button className="sm ghost" disabled={busy} onClick={() => act('false_match')}>Not the person</button>
        <button className="sm ghost" disabled={busy} onClick={() => act('close')}>Close</button>
      </div>
      {!r.person_id && persons.length > 0 && <div className="row" style={{ gap: 6, marginTop: 8 }}>
        <select value={to} onChange={(x) => setTo(x.target.value)} aria-label="Link to person"><option value="">Link this sighting to…</option>{persons.map((p) => <option key={p.person_id} value={p.person_id}>{p.person_name} ({p.person_id})</option>)}</select>
        <button className="sm" disabled={!to || busy} onClick={() => act('assign', { person_id: to })}>Link</button>
      </div>}
      {r.history?.length > 0 && <><h4 style={{ margin: '12px 0 4px', fontSize: 13 }}>Operator actions</h4>
        <div className="frs-hist">{r.history.map((h) => <div key={h.id}><span className="mono">{ist(h.ts)}</span> <b>{h.user}</b> {h.action.replace('_', ' ')}{h.note ? ` – ${h.note}` : ''}</div>)}</div></>}
    </Card>
  )
}

function Sightings({ rows, persons, sel, setSel, reload, showPerson = true }) {
  const placed = rows.filter((r) => r.lon != null)
  const track = [...placed].sort((a, b) => (a.event_timestamp < b.event_timestamp ? -1 : 1))
  const layers = useMemo(() => [
    ...(track.length > 1 ? [{ id: 'frs-track', type: 'line', data: fc([{ type: 'Feature', geometry: { type: 'LineString', coordinates: track.map((r) => [r.lon, r.lat]) }, properties: {} }]), paint: { 'line-color': '#e74c3c', 'line-width': 2, 'line-dasharray': [2, 1.5] } }] : []),
    { id: 'frs-pts', type: 'circle', data: fc(placed.map((r, i) => pt(r.lon, r.lat, { id: r.alert_id, n: i, on: r.alert_id === sel, t: ist(r.ts_ist).slice(11), cam: r.camera_name || r.camera_id, score: pct(r.event_score), who: r.person_name || 'not linked' }))),
      paint: { 'circle-radius': ['case', ['get', 'on'], 10, 7], 'circle-color': '#e74c3c', 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 },
      onClick: (x) => setSel(x.properties.id), tooltip: (p) => `<b>${p.who}</b><br>${p.cam}<br>${p.t} · match ${p.score}` },
  ], [rows, sel])
  const centre = placed[0] ? [placed[0].lon, placed[0].lat] : AOI['AOI-1'].center
  return (
    <div className="split-even">
      <Card title={`Sightings (${rows.length})`} flush>
        <Table rows={rows} rowKey={(r) => r.alert_id} onRow={(r) => setSel(r.alert_id)} selected={sel} maxHeight={420} empty="No sightings yet" cols={[
          { h: 'When (IST)', r: (r) => <><span className="mono" style={{ fontSize: 12 }}>{ist(r.ts_ist).slice(5)}</span><div className="muted" style={{ fontSize: 11 }}>{ago(r.event_timestamp)}</div></> },
          ...(showPerson ? [{ h: 'Person', r: (r) => r.person_name || <span className="muted">not linked{r.label && r.label !== 'UnEnrolled' ? ` (${r.label})` : ''}</span> }] : []),
          { h: 'Camera', r: (r) => <>{r.camera_name || r.camera_id}<div className="muted" style={{ fontSize: 11 }}>{r.lon == null ? 'not placed' : r.location || ''}</div></> },
          { h: 'Match', r: (r) => <b>{pct(r.event_score)}</b> },
          { h: 'Source', r: (r) => <span style={{ fontSize: 12 }}>{{ webhook: 'live', search: 'search', simulated: 'simulated' }[r.source] || r.source}</span> },
          { h: 'Status', r: (r) => <Badge v={PSTAT_B[r.processing_status] || 'Draft'}>{r.processing_status}</Badge> }]} />
      </Card>
      {sel ? <Sighting id={sel} persons={persons} onClose={() => setSel(null)} reload={reload} />
        : <TwinMap center={centre} zoom={15.5} layers={layers} fit={placed.length > 1 ? boundsOf(fc(placed.map((r) => pt(r.lon, r.lat)))) : undefined} style={{ minHeight: 440 }} />}
    </div>
  )
}

export default function Persons() {
  const { toast } = useLive()
  const role = auth.user.role
  const can = MANAGE.includes(role)
  const st = useAsync(() => api.get('/api/frs/status'), [], 6000)
  const ps = useAsync(() => api.get('/api/frs/persons'), [], 6000)
  const cams = useAsync(() => api.get('/api/metafusion/procams'), [], 30000).data || []
  const [pid, setPid] = useState(null)
  const [view, setView] = useState('persons')
  const [adding, setAdding] = useState(false)
  const [sel, setSel] = useState(null)
  const [busy, run] = useBusy()
  const p = useAsync(() => (pid ? api.get(`/api/frs/persons/${pid}`) : Promise.resolve(null)), [pid], 6000)
  const un = useAsync(() => (view === 'unlinked' ? api.get('/api/frs/events?unmatched=true&limit=200') : Promise.resolve([])), [view], 8000)
  const s = st.data
  const persons = ps.data || []
  const reload = () => { ps.reload(); p.reload(); st.reload(); un.reload() }
  const setStatus = (status) => run(async () => { const fd = new FormData(); fd.append('status', status); try { await api.post(`/api/frs/persons/${pid}`, fd); toast(`Marked ${STATUS[status].toLowerCase()}`, 'ok'); reload() } catch (e) { toast(e.message, 'danger') } })
  const remove = () => run(async () => { if (!confirm('Delete this person, the photo and all sightings? The audit record is kept.')) return; try { await api.del(`/api/frs/persons/${pid}`); setPid(null); reload(); toast('Deleted', 'ok') } catch (e) { toast(e.message, 'danger') } })
  const simulate = () => run(async () => { try { const r = await api.post('/api/frs/simulate', { person_id: pid }); setSel(r.alertId || r.person?.alert_id); reload(); toast('Simulated sighting received through the webhook processor', 'ok') } catch (e) { toast(e.message, 'danger') } })
  if (st.error?.message?.includes('not allowed') || ps.error?.message?.includes('not allowed')) return <div className="warnbox">Face-recognition records are shown only to the control room, help desk, leadership and administrators.</div>
  const cur = p.data
  return (
    <div className="col">
      {s && <div className="kpis">
        <Kpi label="Connection" value={s.mode === 'live' ? 'Live' : s.mode === 'dry-run' ? 'Dry run' : 'Off'} color={s.mode === 'live' ? 'var(--ok)' : 'var(--high)'} sub={s.mode === 'live' ? 'requests go to the Pro model' : 'requests are prepared, not sent'} />
        <Kpi label="Persons" value={s.persons} sub={`${s.watchlists_active} being watched`} />
        <Kpi label="Sightings 24 h" value={s.detections_24h} sub={`${s.to_review} to review`} color={s.to_review ? 'var(--high)' : undefined} />
        <Kpi label="Last live alert" value={s.last_webhook ? ago(s.last_webhook) : '—'} sub={`kept ${s.retention_days} days`} />
      </div>}
      <div className="row" style={{ gap: 8 }}>
        <div className="seg">
          <button className={view === 'persons' ? 'on' : ''} onClick={() => setView('persons')}>Persons</button>
          <button className={view === 'unlinked' ? 'on' : ''} onClick={() => { setView('unlinked'); setSel(null) }}>Face matches not linked</button>
          <button className={view === 'about' ? 'on' : ''} onClick={() => setView('about')}>Attributes & data handling</button>
        </div>
        {can && view === 'persons' && <button className="primary right" onClick={() => setAdding(true)}><Icon name="plus" />Register person</button>}
      </div>

      {view === 'persons' && <div className="frs-main">
        <Card title="Registered persons" flush>
          <Table rows={persons} rowKey={(r) => r.person_id} onRow={(r) => { setPid(r.person_id); setSel(null) }} selected={pid} maxHeight={640} empty={can ? 'No one registered yet – click Register person' : 'No one registered yet'} cols={[
            { h: '', r: (r) => <Face pid={r.person_id} v={r.updated} size={38} /> },
            { h: 'Person', r: (r) => <><b>{r.person_name}</b><div className="muted" style={{ fontSize: 11 }}>{r.category}{r.reference ? ' · ' + r.reference : ''}</div></> },
            { h: 'Status', r: (r) => <Badge v={STATUS_B[r.registration_status] || 'Draft'}>{r.watch?.status === 'dry-run' ? 'Dry run' : STATUS[r.registration_status] || r.registration_status}</Badge> },
            { h: 'Seen', r: (r) => r.detections ? <><b>{r.detections}×</b><div className="muted" style={{ fontSize: 11 }}>{ago(r.last_seen)}</div></> : <span className="muted">—</span> }]} />
        </Card>
        <div className="col">
          {!cur && <Card><div className="muted">Choose a person on the left{can ? ', or register one' : ''}.</div></Card>}
          {cur && <>
            <Card>
              <div className="frs-head">
                <Face pid={cur.person_id} v={cur.updated} size={96} />
                <div style={{ flex: 1 }}>
                  <h2 style={{ margin: '0 0 4px' }}>{cur.person_name}</h2>
                  <div className="row" style={{ gap: 6 }}><Badge v={STATUS_B[cur.registration_status]}>{STATUS[cur.registration_status]}</Badge><span className="muted">{cur.category}{cur.reference ? ' · ' + cur.reference : ''} · {cur.person_id}</span></div>
                  {cur.notes && <div style={{ marginTop: 6, fontSize: 13 }}>{cur.notes}</div>}
                  <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>Registered {ist(cur.created)} IST by {cur.created_by} · seen {cur.detections}× {cur.last_seen ? '· last ' + ago(cur.last_seen) : ''}</div>
                </div>
                {can && <div className="col" style={{ gap: 6 }}>
                  {cur.registration_status !== 'found' && <button className="sm primary" disabled={busy} onClick={() => setStatus('found')}>Mark found</button>}
                  {['found', 'closed'].includes(cur.registration_status) ? <button className="sm" disabled={busy} onClick={() => setStatus('registered')}>Reopen</button>
                    : <button className="sm ghost" disabled={busy} onClick={() => setStatus('closed')}>Close case</button>}
                  {s?.mode !== 'live' && ['R8', 'R2'].includes(role) && <button className="sm ghost" disabled={busy} onClick={simulate} title="Training: a sample sighting through the same webhook processor">Simulate sighting</button>}
                  {role === 'R8' && <button className="sm ghost" disabled={busy} onClick={remove}>Delete</button>}
                </div>}
              </div>
            </Card>
            <Watch p={cur} cams={cams} mode={s?.mode} can={can} reload={reload} />
            <Sightings rows={cur.events || []} persons={persons} sel={sel} setSel={setSel} reload={reload} showPerson={false} />
          </>}
        </div>
      </div>}

      {view === 'unlinked' && <>
        <div className="muted" style={{ fontSize: 12.5 }}>Face-recognition alerts the Pro model sent for faces that are not registered here, or that could not be tied to a watchlist. Open one to link it to a person.</div>
        <Sightings rows={un.data || []} persons={persons} sel={sel} setSel={setSel} reload={reload} />
      </>}

      {view === 'about' && s && <div className="grid g2">
        <Card title="What the Pro model sends for each sighting">
          <table className="calc"><tbody>
            {[['Person', 'name or "UnEnrolled" (label / objectLabel)'], ['Match score', 'score / eventScore, 0–1'], ['Detection confidence', 'objectAttributes'], ['Event', 'alert id, event type, priority, time (UTC, shown in IST)'],
              ['Camera', 'camera id, name, address (masked)'], ['Place', 'linked twin camera (surveyed), else the alert\'s lat / lng, else the Pro model camera'],
              ['Face box', 'objectCoords, 0–1 of the frame'], ['Analytic', 'task id / name'], ['Evidence', 'face crop, full frame, region of interest, clip – fetched by the portal with the API key']].map(([a, b]) => <tr key={a}><td>{a}</td><td>{b}</td></tr>)}
          </tbody></table>
        </Card>
        <Card title="Needs confirmation from the Pro model team">
          <p className="muted" style={{ fontSize: 12.5, marginTop: 0 }}>The API document does not define these. They are not shown or assumed until the Pro model confirms the analytics, fields and licence.</p>
          <ul className="frs-un">{s.unconfirmed_attributes.map((a) => <li key={a}>{a}</li>)}</ul>
          <h4 style={{ fontSize: 13, margin: '12px 0 4px' }}>Data handling</h4>
          <ul style={{ fontSize: 12.5, paddingLeft: 18, margin: 0 }}>
            <li>Only the control room, help desk, leadership and administrators can open these records; every view of a photo or evidence is in the audit log.</li>
            <li>Sightings and evidence links are deleted after {s.retention_days} days; the original Pro model message is kept with them for traceability.</li>
            <li>The same alert is never stored twice (alert id). Times are stored in UTC.</li>
            <li>Live alerts arrive at <span className="mono">{s.push_url}</span> with the Pro model service sign-in.</li>
          </ul>
        </Card>
      </div>}

      {adding && <NewPerson cats={s?.categories || ['Missing person']} onClose={() => setAdding(false)} onDone={(x) => { setAdding(false); setPid(x.person_id); reload() }} />}
    </div>
  )
}
