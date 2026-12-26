import React, { useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import AlertDrawer from '../components/AlertDrawer'
import { AlertCard } from './ProModel'
import { api, auth } from '../api'
import { useAsync, useEvent, useLive } from '../store'
import { Badge, Card, Field, PageHead, Table, Tabs } from '../components/ui'
import { AOI, baseLayers, fc, pt, SEV_COLOR, fmtTimeS } from '../mapstyle'

const TYPES = ['crowd', 'fall', 'medical_report', 'women_safety', 'loitering', 'abandoned_object', 'watchlist_match', 'vehicle_intrusion', 'field_report', 'queue_pct', 'speed_ratio', 'parking_pct', 'holding_pct', 'river_level', 'schedule', 'traffic']
const SYS_NAME = { pro: 'Pro model', local: 'Local model', sim: 'Simulated', system: 'System' }
const DEPTS = ['Police', 'Health', 'Municipal', 'Traffic', 'Mela Admin', 'Temple Trust']

export default function Alerts() {
  const { layers: L, toast } = useLive()
  const user = auth.user
  const [tab, setTab] = useState('alerts')
  const [f, setF] = useState({ status: 'open', type: '', severity: '', dept: user.role === 'R4' ? user.dept : '', since_min: '' })
  const [sel, setSel] = useState(null)
  const [rep, setRep] = useState(null)
  const canReport = ['R2', 'R4', 'R6', 'R8'].includes(user.role)
  const submitReport = async () => {
    try {
      const a = await api.post('/api/medical/report', rep)
      toast(`${a.id}: reported emergency located in ${a.zone_id || 'Pushkaralu area'} – Health desk notified`, 'ok'); setRep(null); setSel(a.id); alerts.reload()
    } catch (e) { toast(e.message, 'danger') }
  }
  const [cs, setCs] = useState(() => { try { return JSON.parse(localStorage.getItem('pdt_alert_sys')) || { system: 'pro', inc: true } } catch { return { system: 'pro', inc: true } } })
  const setSys = (v) => { const n = { ...cs, ...v }; setCs(n); try { localStorage.setItem('pdt_alert_sys', JSON.stringify(n)) } catch {} }
  const sq = `system=${cs.system}&include_system=${cs.inc}`
  const q = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString() + '&' + sq
  const alerts = useAsync(() => api.get('/api/alerts?' + q), [q], 5000)
  const tasks = useAsync(() => api.get('/api/tasks?status=' + (f.status === 'open' ? 'open' : '') + '&' + sq), [f.status, sq], 5000)
  const showPro = cs.system === 'pro' || cs.system === 'all'
  const mfa = useAsync(() => (showPro ? api.get('/api/metafusion/alerts?limit=100') : Promise.resolve([])), [showPro], 8000)
  const unl = (mfa.data || []).filter((x) => !x.twin_alert_id)
  const [mSel, setMSel] = useState(null)
  const mRaw = useAsync(() => (mSel && ['R8', 'R7', 'R1', 'R3'].includes(user.role) ? api.get(`/api/metafusion/alerts/${mSel.alert_id}/raw`).catch(() => null) : Promise.resolve(null)), [mSel?.alert_id]).data
  const fa = useAsync(() => api.get('/api/false_alarms'), [], 15000)
  useEvent(['alert_new', 'alert_update'], () => alerts.reload())
  const rows = alerts.data || []
  const pins = useMemo(() => fc(rows.filter((a) => a.location).map((a) => pt(a.location[0], a.location[1], a))), [rows])
  const layers = useMemo(() => L ? [...baseLayers(L, { buildings: true }), { id: 'pins', type: 'circle', data: pins,
    paint: { 'circle-radius': 7, 'circle-color': ['match', ['get', 'severity'], 'Critical', SEV_COLOR.Critical, 'High', SEV_COLOR.High, 'Medium', SEV_COLOR.Medium, SEV_COLOR.Low], 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5 },
    onClick: (x) => setSel(x.properties.id), tooltip: (p) => `<b>${p.title}</b><br>${p.severity} · ${p.status}` },
    ...(rep?.lon ? [{ id: 'rep', type: 'circle', data: fc([pt(rep.lon, rep.lat)]), paint: { 'circle-radius': 10, 'circle-color': '#ff2d55', 'circle-stroke-color': '#fff', 'circle-stroke-width': 3 } }] : [])] : [], [L, pins, rep])

  return (
    <div className="page">
      <PageHead title="Alerts & Tasks" desc="UC-12 camera alerts on the map: located on the ground (VA foot point through the P-09 homography, with an error radius), de-duplicated (60 s per camera) and routed to the owner department. R4 officers see their department's alerts and tasks. Emergencies reported by helpline, field staff or the Pushkaralu app SOS (API) enter the same flow."
        actions={canReport && <button className="danger" onClick={() => { setTab('alerts'); setRep(rep ? null : { source: 'Helpline (108/112)', description: '', reporter: '', severity: 'High' }) }}>Report medical emergency</button>} />
      {rep && <Card title="Reported medical emergency (UC-08 SOP 2)">
        <div className="form">
          <Field label="Source"><select value={rep.source} onChange={(e) => setRep({ ...rep, source: e.target.value })}><option>Helpline (108/112)</option><option>Field staff</option><option>Help desk</option><option>Police wireless</option></select></Field>
          <Field label="Severity"><select value={rep.severity} onChange={(e) => setRep({ ...rep, severity: e.target.value })}><option>Critical</option><option>High</option><option>Medium</option></select></Field>
          <Field label="Caller / reporter"><input value={rep.reporter} onChange={(e) => setRep({ ...rep, reporter: e.target.value })} /></Field>
          <Field label="Description" full><input value={rep.description} onChange={(e) => setRep({ ...rep, description: e.target.value })} placeholder="e.g. elderly man collapsed near steps" /></Field>
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <span className="muted">{rep.lon ? `${rep.lon.toFixed(5)}, ${rep.lat.toFixed(5)}` : 'Click the map to place the reported location'}</span>
          <button className="danger" disabled={!rep.lon} onClick={submitReport}>Create alert</button><button className="ghost" onClick={() => setRep(null)}>Cancel</button>
          <span className="muted right" style={{ fontSize: 11 }}>Pushkaralu app SOS arrives via <code>POST /api/app/sos</code> (API only)</span>
        </div>
      </Card>}
      <div className="row sys-pick">
        <label className="row" style={{ gap: 6 }}>Camera alerts from
          <select value={cs.system} onChange={(e) => setSys({ system: e.target.value })} aria-label="Camera system">
            <option value="pro">Pro model cameras</option><option value="local">Local models (live video)</option><option value="sim">Simulated cameras</option><option value="all">All camera systems</option>
          </select></label>
        <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={cs.inc} onChange={(e) => setSys({ inc: e.target.checked })} />Show system-wide alerts & tasks (river, traffic, schedule, reports)</label>
      </div>
      <Tabs value={tab} onChange={setTab} tabs={[{ id: 'alerts', label: `Alerts (${rows.length})` }, { id: 'tasks', label: `Tasks (${(tasks.data || []).length})` }, { id: 'fa', label: 'False alarms per camera' }]} />
      {tab === 'alerts' && <>
        <div className="row">
          <select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="open">Open</option><option value="all">All</option>{['Detected', 'Assigned', 'Responding', 'Resolved', 'Closed', 'Dismissed'].map((s) => <option key={s}>{s}</option>)}</select>
          <select value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })}><option value="">All types</option>{TYPES.map((s) => <option key={s}>{s}</option>)}</select>
          <select value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value })}><option value="">All severities</option>{['Critical', 'High', 'Medium', 'Low'].map((s) => <option key={s}>{s}</option>)}</select>
          <select value={f.dept} disabled={user.role === 'R4'} onChange={(e) => setF({ ...f, dept: e.target.value })}><option value="">All departments</option>{DEPTS.map((s) => <option key={s}>{s}</option>)}</select>
          <select value={f.since_min} onChange={(e) => setF({ ...f, since_min: e.target.value })}><option value="">Any time</option><option value="30">Last 30 min</option><option value="60">Last 1 h</option><option value="240">Last 4 h</option></select>
        </div>
        <div className="split">
          <Card flush><Table maxHeight={560} rows={rows} empty={`No open alerts from ${({ pro: 'Pro model cameras', local: 'the local models', sim: 'simulated cameras', all: 'any camera system' })[cs.system]}${cs.inc ? ' or the system' : ''} – choose another camera system above`} onRow={(a) => setSel(a.id)} selected={sel} cols={[
            { h: 'Time', r: (a) => <span className="mono">{fmtTimeS(a.created)}</span> },
            { h: 'Alert', r: (a) => <><b>{a.title}</b><div className="muted" style={{ fontSize: 11 }}>{a.id} · {a.type}{a.count > 1 ? ` · ×${a.count} merged` : ''}{a.restricted ? ' · restricted' : ''}</div></> },
            { h: 'Source', r: (a) => <span className={`sys-tag ${a.system}`}>{SYS_NAME[a.system] || a.system}</span> }, { h: 'Severity', r: (a) => <Badge v={a.severity} /> }, { h: 'Status', r: (a) => <Badge v={a.status} /> }, { h: 'Dept', k: 'owner_dept' },
            { h: 'Age', r: (a) => `${a.age_min} min` },
          ]} /></Card>
          {mSel ? <AlertCard sel={mSel} raw={mRaw} onClose={() => setMSel(null)} /> : <TwinMap center={AOI['AOI-1'].center} zoom={15.3} layers={layers} style={{ minHeight: 520 }} onClick={(ll) => rep && setRep({ ...rep, lon: ll.lng, lat: ll.lat })} />}
        </div>
        {showPro && unl.length > 0 && <Card title={`Pro model alerts from cameras not linked to the twin (${unl.length})`} flush
          right={<span className="muted" style={{ fontSize: 12 }}>link these cameras on Pro Model → Cameras to raise twin alerts and tasks</span>}>
          <Table maxHeight={300} rows={unl} rowKey={(x) => x.alert_id} onRow={(x) => setMSel(x)} selected={mSel?.alert_id} cols={[
            { h: 'Time (IST)', r: (x) => <span className="mono">{(x.ts_ist || '').replace('T', ' ').slice(0, 19)}</span> },
            { h: 'Alert', r: (x) => <><b>{x.mf_event_type}</b><div className="muted" style={{ fontSize: 11 }}>{x.mf_camera_id}{x.crowd_estimate != null ? ` · ${x.crowd_estimate}${x.threshold ? ' / ' + x.threshold : ''} people` : ''}</div></> },
            { h: 'Priority', k: 'priority' }, { h: 'Severity', r: (x) => <Badge v={x.severity} /> },
            { h: 'Source', r: () => <span className="sys-tag pro">Pro model</span> }]} /></Card>}
      </>}
      {tab === 'tasks' && (
        <Card flush><Table maxHeight={620} rows={tasks.data || []} cols={[
          { h: 'Task', r: (t) => <><b>{t.title}</b><div className="muted" style={{ fontSize: 11 }}>{t.id} · {t.alert_id || t.case_id || t.source || ''}</div></> },
          { h: 'Source', r: (a) => <span className={`sys-tag ${a.system}`}>{SYS_NAME[a.system] || a.system}</span> }, { h: 'Dept', k: 'dept' }, { h: 'Team', r: (t) => t.team_id || '—' }, { h: 'ETA', r: (t) => t.eta_min != null ? `${t.eta_min} min` : '—' },
          { h: 'Status', r: (t) => <Badge v={t.status} /> },
          { h: '', r: (t) => t.status === 'Pending' && <button className="sm" onClick={async () => { try { await api.post(`/api/tasks/${t.id}/assign`, {}); tasks.reload(); toast('Assigned nearest team', 'ok') } catch (e) { toast(e.message, 'danger') } }}>Assign nearest</button> },
        ]} /></Card>
      )}
      {tab === 'fa' && <Card title="False alarms reported to the CV partner (per camera)"><Table rows={fa.data || []} rowKey={(r) => r.camera_id} cols={[{ h: 'Camera', k: 'camera_id' }, { h: 'False alarms', k: 'count' }]} empty="No false alarms dismissed yet" /></Card>}
      {sel && <AlertDrawer id={sel} onClose={() => setSel(null)} />}
    </div>
  )
}
