import Icon from '../components/Icon'
import React, { useEffect, useState } from 'react'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Card, Field, PageHead, Table } from '../components/ui'

export default function Users() {
  const { toast } = useLive()
  const isAdmin = auth.user.role === 'R8'
  const users = useAsync(() => api.get('/api/users'), [])
  const st = useAsync(() => api.get('/api/settings'), [])
  const [s, setS] = useState(null)
  const [nu, setNu] = useState({ id: '', name: '', role: 'R4', dept: 'Health', password: '' })
  useEffect(() => { if (st.data) setS(JSON.parse(JSON.stringify(st.data))) }, [st.data])
  const save = async (patch) => { try { await api.put('/api/settings', patch); toast('Settings saved – active now', 'ok'); st.reload() } catch (e) { toast(e.message, 'danger') } }
  const totalW = s ? Object.values(s.risk_weights).reduce((a, b) => a + Number(b), 0) : 1
  return (
    <div className="page">
      <PageHead title="Users, roles & settings" desc="Role-based access R1–R8; two-factor (OTP) for leadership and admin. Settings below are the admin-changeable values from the FRS (safety values marked as samples until GPMA sets them)." />
      <div className="grid g2">
        <Card title="Users" flush>
          <Table rows={users.data || []} cols={[{ h: 'User', r: (u) => <><b>{u.id}</b> {u.name}</> }, { h: 'Role', r: (u) => `${u.role} ${u.role_name}` }, { h: 'Dept', r: (u) => u.dept || '—' }, { h: '2FA', r: (u) => (u.two_factor ? 'Yes' : '—') }]} />
          {isAdmin && <div className="form" style={{ padding: 12 }}>
            <Field label="Username"><input value={nu.id} onChange={(e) => setNu({ ...nu, id: e.target.value })} /></Field>
            <Field label="Name"><input value={nu.name} onChange={(e) => setNu({ ...nu, name: e.target.value })} /></Field>
            <Field label="Role"><select value={nu.role} onChange={(e) => setNu({ ...nu, role: e.target.value })}>{['R1', 'R2', 'R3', 'R4', 'R6', 'R7', 'R8'].map((r) => <option key={r}>{r}</option>)}</select></Field>
            <Field label="Department"><select value={nu.dept} onChange={(e) => setNu({ ...nu, dept: e.target.value })}>{['Police', 'Health', 'Municipal', 'Traffic', 'Mela Admin', 'Temple Trust'].map((r) => <option key={r}>{r}</option>)}</select></Field>
            <Field label="Password"><input type="password" value={nu.password} onChange={(e) => setNu({ ...nu, password: e.target.value })} /></Field>
            <div className="row"><button className="primary" disabled={!nu.id} onClick={async () => { try { await api.post('/api/users', nu); toast('User saved', 'ok'); users.reload() } catch (e) { toast(e.message, 'danger') } }}>Add / update user</button></div>
          </div>}
        </Card>
        {s && <div className="col">
          <Card title="Zone risk weights (UC-11)" right={<span className="muted">sum normalised to 100%</span>}>
            {Object.entries(s.risk_weights).map(([k, v]) => <div className="row" key={k}><span style={{ width: 90, textTransform: 'capitalize' }}>{k}</span><input type="range" min="0" max="1" step="0.01" className="grow" value={v} disabled={!isAdmin} onChange={(e) => setS({ ...s, risk_weights: { ...s.risk_weights, [k]: Number(e.target.value) } })} /><b style={{ width: 50 }}>{Math.round((v / totalW) * 100)}%</b></div>)}
            <div className="form" style={{ marginTop: 6 }}><Field label="Red from"><input type="number" value={s.risk_bands.red} disabled={!isAdmin} onChange={(e) => setS({ ...s, risk_bands: { ...s.risk_bands, red: Number(e.target.value) } })} /></Field>
              <Field label="Amber from"><input type="number" value={s.risk_bands.amber} disabled={!isAdmin} onChange={(e) => setS({ ...s, risk_bands: { ...s.risk_bands, amber: Number(e.target.value) } })} /></Field></div>
            {isAdmin && <button className="primary" style={{ marginTop: 8 }} onClick={() => save({ risk_weights: s.risk_weights, risk_bands: s.risk_bands })}>Save weights</button>}
          </Card>
          <Card title="Operations settings">
            <div className="form">
              <Field label="Auto-close hold (min at Normal)"><input type="number" value={s.autoclose_hold_min} disabled={!isAdmin} onChange={(e) => setS({ ...s, autoclose_hold_min: Number(e.target.value) })} /></Field>
              <Field label="Merge duplicate events (s)"><input type="number" value={s.dedup_seconds} disabled={!isAdmin} onChange={(e) => setS({ ...s, dedup_seconds: Number(e.target.value) })} /></Field>
              <Field label="Stale after × expected interval"><input type="number" value={s.stale_factor} disabled={!isAdmin} onChange={(e) => setS({ ...s, stale_factor: Number(e.target.value) })} /></Field>
              <Field label="Route closure before ritual (h)"><input type="number" value={s.route_closure_hours} disabled={!isAdmin} onChange={(e) => setS({ ...s, route_closure_hours: Number(e.target.value) })} /></Field>
              <Field label="AI min confidence"><input type="number" step="0.05" value={s.ai.min_confidence} disabled={!isAdmin} onChange={(e) => setS({ ...s, ai: { ...s.ai, min_confidence: Number(e.target.value) } })} /></Field>
              <Field label="AI max cameras / question"><input type="number" value={s.ai.max_cameras} disabled={!isAdmin} onChange={(e) => setS({ ...s, ai: { ...s.ai, max_cameras: Number(e.target.value) } })} /></Field>
              <Field label="Simulated field teams auto-respond"><select value={s.auto_field ? '1' : '0'} disabled={!isAdmin} onChange={(e) => setS({ ...s, auto_field: e.target.value === '1' })}><option value="1">Yes (demo)</option><option value="0">No – phones only</option></select></Field>
              <Field label="Random VA events"><select value={s.random_events === false ? '0' : '1'} disabled={!isAdmin} onChange={(e) => setS({ ...s, random_events: e.target.value === '1' })}><option value="1">On</option><option value="0">Off</option></select></Field>
            </div>
            <h3 style={{ marginTop: 10 }}>Escalation (acknowledge / resolve minutes)</h3>
            <Table rows={Object.entries(s.escalation).map(([k, v]) => ({ id: k, ...v }))} cols={[{ h: 'Severity', k: 'id' }, { h: 'Ack', r: (r) => <input type="number" style={{ width: 70 }} disabled={!isAdmin} value={r.ack} onChange={(e) => setS({ ...s, escalation: { ...s.escalation, [r.id]: { ...r, ack: Number(e.target.value) } } })} /> },
              { h: 'Resolve', r: (r) => <input type="number" style={{ width: 70 }} disabled={!isAdmin} value={r.resolve} onChange={(e) => setS({ ...s, escalation: { ...s.escalation, [r.id]: { ...r, resolve: Number(e.target.value) } } })} /> }]} />
            {isAdmin && <button className="primary" style={{ marginTop: 8 }} onClick={() => save({ autoclose_hold_min: s.autoclose_hold_min, dedup_seconds: s.dedup_seconds, stale_factor: s.stale_factor, route_closure_hours: s.route_closure_hours, ai: s.ai, auto_field: s.auto_field, random_events: s.random_events, escalation: s.escalation })}>Save settings</button>}
            {isAdmin && <button className="danger" style={{ marginTop: 8, marginLeft: 8 }} onClick={async () => { if (confirm('Reset the whole twin to the seeded synthetic dataset? All alerts, cases and history are deleted.')) { await api.post('/api/sim/reset'); toast('Twin reset', 'ok'); setTimeout(() => location.reload(), 800) } }}>Reset demo data</button>}
          </Card>
        </div>}
      </div>
    </div>
  )
}
