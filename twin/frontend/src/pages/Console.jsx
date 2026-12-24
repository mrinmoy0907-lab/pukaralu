import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import Icon, { Logo } from '../components/Icon'
import TwinMap from '../components/TwinMap'
import { Badge, Card, ExportMenu, Field, Kpi, Modal, Table } from '../components/ui'
import { AOI } from '../mapstyle'

const LV_COLOR = { admin: '#8e5bd0', supervisor: '#1f78d1', planner: '#2e9d5b', operator: '#e0731c' }
const LV_ICON = { admin: 'shield', supervisor: 'users', planner: 'zones', operator: 'live' }
const BRANCH = ['#1f78d1', '#2e9d5b', '#e0731c', '#c2185b', '#00897b', '#6d4c41', '#5e35b1']
const isManager = (u) => ['admin', 'supervisor'].includes(u?.level)

// ---------------------------------------------------------------- after sign-in: choose where to go
export function Start() {
  const nav = useNavigate()
  const u = auth.user
  const go = (p) => { try { localStorage.setItem('pdt_start', p) } catch {} ; nav(p) }
  return (
    <div className="start-bg">
      <div className="start-box">
        <div className="row" style={{ gap: 12, marginBottom: 6 }}><Logo size={44} /><div><b style={{ fontSize: 20 }}>Rajamahendravaram – Kovvur Pushkaralu 2027</b><div className="muted">Signed in as {u?.name} · {u?.level_name || u?.role_name}</div></div></div>
        <h2 style={{ margin: '18px 0 12px' }}>Where do you want to go?</h2>
        <div className="start-cards">
          <button className="start-card" onClick={() => go('/console')}>
            <span className="sc-ico" style={{ background: '#1f78d1' }}><Icon name="users" size={30} /></span>
            <b>User & Data Control</b>
            <ul><li>Create users and switch them on / off</li><li>Team hierarchy – {u?.level === 'admin' ? 'supervisors, planners, operators' : 'your planners and operators'}</li><li>Allot an area to every planner and operator</li><li>Data & map control – who sees and edits which layers</li></ul>
            <span className="sc-go">Open <Icon name="chevron" size={14} /></span>
          </button>
          <button className="start-card" onClick={() => go('/')}>
            <span className="sc-ico" style={{ background: '#2e9d5b' }}><Icon name="live" size={30} /></span>
            <b>Web Dashboard</b>
            <ul><li>Live monitor, alerts and the 2-hour outlook</li><li>Crowd, traffic, flood and video analytics</li><li>Planning tools and reports</li><li>Everything for the mela periods</li></ul>
            <span className="sc-go">Open <Icon name="chevron" size={14} /></span>
          </button>
        </div>
        <button className="ghost" style={{ marginTop: 14 }} onClick={() => { auth.clear(); nav('/login'); location.reload() }}><Icon name="logout" />Sign out</button>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- the console
export default function Console() {
  const nav = useNavigate()
  const { toasts } = useLive()
  const me = auth.user
  const [tab, setTab] = useState('tree')
  const [areaFor, setAreaFor] = useState(null)
  const users = useAsync(() => api.get('/api/org/users'), [])
  const tree = useAsync(() => api.get('/api/org/tree'), [])
  const reload = () => { users.reload(); tree.reload() }
  if (!isManager(me)) return <div className="page">Only the administrator and supervisors can open this.</div>
  const U = users.data?.users || []
  const TABS = [['tree', 'Team hierarchy', 'users'], ['users', 'Users – create & control', 'user'], ['area', 'Area allotment', 'polygon'], ['data', 'Data & map control', 'layers']]
  return (
    <div className="console">
      <header className="console-top">
        <Logo size={32} />
        <div><b>User & Data Control</b><small>Rajamahendravaram – Kovvur Pushkaralu Authority</small></div>
        <div className="spacer" />
        <span className="muted hide-sm">{me.name} · {me.level_name}</span>
        <ExportMenu />
        <button className="primary" onClick={() => nav('/')}><Icon name="live" size={14} />Open web dashboard</button>
        <button className="ghost" onClick={() => { auth.clear(); nav('/login'); location.reload() }}><Icon name="logout" size={14} />Sign out</button>
      </header>
      <nav className="console-tabs">{TABS.map(([k, l, ic]) => <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}><Icon name={ic} size={15} />{l}</button>)}</nav>
      <main className="console-main page">
        <div className="grid g4">
          {['admin', 'supervisor', 'planner', 'operator'].map((lv) => <Kpi key={lv} label={users.data?.levels?.[lv] + 's'} value={U.filter((u) => u.level === lv).length} sub={`${U.filter((u) => u.level === lv && !u.active).length} switched off`} color={LV_COLOR[lv]} />)}
        </div>
        {tab === 'tree' && <Hierarchy tree={tree.data} onArea={(id) => { setAreaFor(id); setTab('area') }} />}
        {tab === 'users' && <UsersTab data={users.data} reload={reload} onArea={(id) => { setAreaFor(id); setTab('area') }} />}
        {tab === 'area' && <AreaTab data={users.data} tree={tree.data} reload={reload} sel={areaFor} setSel={setAreaFor} />}
        {tab === 'data' && <AccessTab />}
      </main>
      <div className="toasts">{toasts.map((x) => <div key={x.id} className={'toast ' + x.kind}>{x.text}</div>)}</div>
    </div>
  )
}

// ---------------------------------------------------------------- hierarchy (org chart + areas map)
function Person({ n, onArea, small }) {
  return (
    <div className={'org-card' + (n.active ? '' : ' off')} style={{ borderTopColor: LV_COLOR[n.level] }}>
      <div className="row" style={{ gap: 6 }}><Icon name={LV_ICON[n.level]} size={15} /><b>{n.name}</b></div>
      <small className="muted">{n.id} · {n.level_name}{n.dept ? ` · ${n.dept}` : ''}</small>
      {!small && <small><Icon name="pin" size={11} /> {n.area_label}</small>}
      {small && <small className="muted"><Icon name="pin" size={11} /> {n.area_label}</small>}
      {!n.active && <Badge v="Critical">switched off</Badge>}
      {n.level !== 'admin' && onArea && <button className="sm ghost" onClick={() => onArea(n.id)}>Area</button>}
    </div>
  )
}

function Hierarchy({ tree, onArea }) {
  if (!tree) return <div className="muted">Loading…</div>
  const root = tree.roots[0]
  const sups = root?.level === 'admin' ? root.team : tree.roots
  const branchOf = {}
  sups.forEach((s, i) => { branchOf[s.id] = BRANCH[i % BRANCH.length]; (s.team || []).forEach((m) => { branchOf[m.id] = BRANCH[i % BRANCH.length] }) })
  const feats = (tree.areas?.features || []).map((f) => ({ ...f, properties: { ...f.properties, color: branchOf[f.properties.user] || '#888' } }))
  const sl = feats.filter((f) => f.properties.level === 'supervisor' && f.properties.label !== 'Whole mela area')
  const ml = feats.filter((f) => f.properties.level !== 'supervisor')
  return (
    <div className="grid" style={{ gridTemplateColumns: 'minmax(0, 3fr) minmax(320px, 2fr)', gap: 14 }}>
      <Card title="Team hierarchy" right={<span className="muted">Admin → Supervisors → Planners / Operators</span>}>
        {root?.level === 'admin' && <div className="org-root"><Person n={root} /></div>}
        <div className="org-row">
          {sups.map((s) => (
            <div key={s.id} className="org-col" style={{ '--br': branchOf[s.id] }}>
              <Person n={s} onArea={onArea} />
              <div className="org-team">
                {(s.team || []).length === 0 && <small className="muted">No team yet</small>}
                {(s.team || []).map((m) => <Person key={m.id} n={m} onArea={onArea} small />)}
              </div>
            </div>
          ))}
        </div>
      </Card>
      <Card title="Allotted areas" flush>
        <TwinMap center={[81.7690, 17.0030]} zoom={14.7} style={{ minHeight: 560 }}
          layers={[
            { id: 'sup-a', type: 'fill', data: { type: 'FeatureCollection', features: sl }, paint: { 'fill-color': ['get', 'color'], 'fill-opacity': 0.08 } },
            { id: 'sup-l', type: 'line', data: { type: 'FeatureCollection', features: sl }, paint: { 'line-color': ['get', 'color'], 'line-width': 3, 'line-dasharray': [3, 2] } },
            { id: 'mem-a', type: 'fill', data: { type: 'FeatureCollection', features: ml }, paint: { 'fill-color': ['get', 'color'], 'fill-opacity': 0.25 }, tooltip: (p) => `<b>${p.name}</b><br>${p.label}` },
            { id: 'mem-l', type: 'line', data: { type: 'FeatureCollection', features: ml }, paint: { 'line-color': ['get', 'color'], 'line-width': 1.5 } },
          ]} />
      </Card>
    </div>
  )
}

// ---------------------------------------------------------------- users: create & control
function UsersTab({ data, reload, onArea }) {
  const { toast } = useLive()
  const me = auth.user
  const [q, setQ] = useState('')
  const [lv, setLv] = useState('')
  const [edit, setEdit] = useState(null)
  const [pw, setPw] = useState(null)
  if (!data) return <div className="muted">Loading…</div>
  const rows = data.users.filter((u) => (!lv || u.level === lv) && (!q || `${u.id} ${u.name} ${u.dept || ''} ${u.area_label}`.toLowerCase().includes(q.toLowerCase())))
  const act = async (f, msg) => { try { await f(); toast(msg, 'ok'); reload() } catch (e) { toast(e.message, 'danger') } }
  return (
    <Card title="Users" right={<div className="row" style={{ gap: 6 }}>
      <input placeholder="Search name, area…" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 200 }} />
      <select value={lv} onChange={(e) => setLv(e.target.value)}><option value="">All levels</option>{Object.entries(data.levels).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
      <button className="primary" onClick={() => setEdit({ new: true, id: '', name: '', level: me.level === 'admin' ? 'supervisor' : 'planner', reports_to: me.level === 'admin' ? 'admin' : me.id, dept: '', password: '', area: { zones: [] }, active: true })}><Icon name="plus" size={14} />New user</button>
    </div>} flush>
      <Table rows={rows} cols={[
        { h: 'User', k: 'u', r: (u) => <><b>{u.name}</b><div className="muted" style={{ fontSize: 11.5 }}>{u.id}</div></> },
        { h: 'Level', k: 'lv', r: (u) => <span className="lv-chip" style={{ background: LV_COLOR[u.level] }}>{u.level_name}</span> },
        { h: 'Reports to', k: 'rt', r: (u) => u.reports_to_name || '—' },
        { h: 'Team', k: 'tm', r: (u) => (u.team_size ? u.team_size : '—') },
        { h: 'Role / dept', k: 'rd', r: (u) => <>{u.role_name}{u.dept ? <div className="muted" style={{ fontSize: 11.5 }}>{u.dept}</div> : null}</> },
        { h: 'Allotted area', k: 'ar', r: (u) => u.area_label },
        { h: 'Status', k: 'st', r: (u) => (u.active ? <Badge v="OK">Active</Badge> : <Badge v="Critical">Switched off</Badge>) },
        { h: '', k: 'ac', r: (u) => u.can_edit && <div className="row" style={{ gap: 4, flexWrap: 'nowrap' }}>
          <button className="sm" onClick={() => setEdit({ ...u, new: false, password: '' })}><Icon name="pencil" size={12} />Edit</button>
          {u.level !== 'admin' && <button className="sm" onClick={() => onArea(u.id)}><Icon name="polygon" size={12} />Area</button>}
          <button className="sm" onClick={() => setPw({ id: u.id, name: u.name, password: '' })}>Password</button>
          {u.id !== me.id && <button className={'sm ' + (u.active ? 'danger' : 'ok')} onClick={() => act(() => api.post(`/api/org/users/${u.id}/active`, { active: !u.active }), u.active ? `${u.name} switched off` : `${u.name} switched on`)}>{u.active ? 'Switch off' : 'Switch on'}</button>}
        </div> },
      ]} />
      {edit && <UserForm data={data} u={edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); reload() }} />}
      {pw && <Modal title={`New password – ${pw.name}`} onClose={() => setPw(null)} actions={<><button onClick={() => setPw(null)}>Cancel</button><button className="primary" onClick={() => act(() => api.post(`/api/org/users/${pw.id}/password`, { password: pw.password }), 'Password changed').then(() => setPw(null))}>Save</button></>}>
        <Field label="New password (6+ characters)"><input type="password" value={pw.password} onChange={(e) => setPw({ ...pw, password: e.target.value })} autoFocus /></Field>
      </Modal>}
    </Card>
  )
}

function UserForm({ data, u, onClose, onSaved }) {
  const { toast } = useLive()
  const me = auth.user
  const [f, setF] = useState(u)
  const parentLv = data.parent_level[f.level]
  const bosses = data.users.filter((x) => x.level === parentLv)
  const boss = data.users.find((x) => x.id === f.reports_to)
  const zones = data.zones.filter((z) => !boss || boss.level === 'admin' || (boss.area?.zones || []).includes(z.id))
  const levels = Object.entries(data.levels).filter(([k]) => (me.level === 'admin' ? k !== 'admin' || f.level === 'admin' : ['planner', 'operator'].includes(k)))
  const setLevel = (lv) => { const pl = data.parent_level[lv]; const b = data.users.find((x) => x.level === pl && (me.level === 'admin' || x.id === me.id)); setF({ ...f, level: lv, reports_to: b?.id || '', area: { zones: [] } }) }
  const togZone = (id) => { const zs = new Set(f.area?.zones || []); zs.has(id) ? zs.delete(id) : zs.add(id); setF({ ...f, area: { ...(f.area || {}), zones: [...zs] } }) }
  const save = async () => { try { await api.post('/api/org/users', f); toast(f.new ? 'User created' : 'User saved', 'ok'); onSaved() } catch (e) { toast(e.message, 'danger') } }
  return (
    <Modal title={f.new ? 'New user' : `Edit – ${u.name}`} onClose={onClose} actions={<><button onClick={onClose}>Cancel</button><button className="primary" disabled={!f.id || !f.name || (f.level !== 'admin' && !f.reports_to)} onClick={save}>{f.new ? 'Create user' : 'Save'}</button></>}>
      <div className="form">
        <Field label="Username"><input value={f.id} disabled={!f.new} onChange={(e) => setF({ ...f, id: e.target.value.trim() })} /></Field>
        <Field label="Full name"><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Level"><select value={f.level} disabled={!f.new && f.level === 'admin'} onChange={(e) => setLevel(e.target.value)}>{levels.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        {f.level !== 'admin' && <Field label="Reports to"><select value={f.reports_to || ''} onChange={(e) => setF({ ...f, reports_to: e.target.value, area: { zones: [] } })}>
          <option value="" disabled>Choose…</option>{bosses.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>}
        <Field label="Portal role"><select value={f.role || ''} onChange={(e) => setF({ ...f, role: e.target.value })}><option value="">Default for the level</option>{Object.entries(data.roles).map(([k, v]) => <option key={k} value={k}>{k} · {v}</option>)}</select></Field>
        <Field label="Department"><select value={f.dept || ''} onChange={(e) => setF({ ...f, dept: e.target.value || null })}><option value="">—</option>{['Police', 'Health', 'Municipal', 'Traffic', 'Mela Admin', 'Temple Trust'].map((d) => <option key={d}>{d}</option>)}</select></Field>
        <Field label={f.new ? 'Password' : 'Password (blank = keep)'}><input type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} placeholder={f.new ? 'pushkaralu123 if blank' : ''} /></Field>
        <Field label="Two-step sign-in (OTP)"><select value={f.two_factor ? '1' : '0'} onChange={(e) => setF({ ...f, two_factor: e.target.value === '1' })}><option value="0">No</option><option value="1">Yes</option></select></Field>
      </div>
      {f.level !== 'admin' && <>
        <h3 style={{ margin: '12px 0 6px' }}>Allotted area <span className="muted" style={{ fontWeight: 400, fontSize: 12 }}>– zones inside {boss ? boss.name + '’s' : 'the manager’s'} area · draw an outline on the Area allotment tab</span></h3>
        <div className="zone-pick">{zones.map((z) => <label key={z.id} className={(f.area?.zones || []).includes(z.id) ? 'on' : ''}><input type="checkbox" checked={(f.area?.zones || []).includes(z.id)} onChange={() => togZone(z.id)} />{z.name}<small>{z.aoi}</small></label>)}</div>
        <div className="row" style={{ marginTop: 6, gap: 6 }}><button className="sm" onClick={() => setF({ ...f, area: { ...(f.area || {}), zones: zones.map((z) => z.id) } })}>All</button><button className="sm" onClick={() => setF({ ...f, area: { ...(f.area || {}), zones: [] } })}>None</button></div>
      </>}
    </Modal>
  )
}

// ---------------------------------------------------------------- area allotment on the map
function AreaTab({ data, tree, reload, sel, setSel }) {
  const { toast } = useLive()
  const zonesQ = useAsync(() => api.get('/api/zones'), [])
  const [zs, setZs] = useState([])
  const [poly, setPoly] = useState(null)
  const [draw, setDraw] = useState(null)
  const U = (data?.users || []).filter((u) => u.level !== 'admin' && u.can_edit)
  const u = U.find((x) => x.id === sel) || null
  const boss = u && data.users.find((x) => x.id === u.reports_to)
  useEffect(() => { setZs(u?.area?.zones || []); setPoly(u?.area?.polygon || null); setDraw(null) }, [sel, data])
  const Z = zonesQ.data || []
  const bossZ = new Set(boss && boss.level !== 'admin' ? boss.area?.zones || [] : Z.map((z) => z.id))
  const others = useMemo(() => (tree?.areas?.features || []).filter((f) => f.properties.user !== sel && u && f.properties.level === u.level && data.users.find((x) => x.id === f.properties.user)?.reports_to === u.reports_to), [tree, sel, u, data])
  const fc = (fs) => ({ type: 'FeatureCollection', features: fs })
  const zf = Z.map((z) => ({ type: 'Feature', geometry: z.geometry, properties: { id: z.id, name: z.name, st: zs.includes(z.id) ? 'mine' : bossZ.has(z.id) ? 'free' : 'out' } }))
  const click = (ll) => { if (draw) setDraw([...draw, [ll.lng, ll.lat]]) }
  const layers = [
    { id: 'z-fill', type: 'fill', data: fc(zf), paint: { 'fill-color': ['match', ['get', 'st'], 'mine', '#f5a623', 'free', '#1f78d1', '#888'], 'fill-opacity': ['match', ['get', 'st'], 'mine', 0.55, 'free', 0.15, 0.05] },
      tooltip: (p) => `<b>${p.name}</b><br>${p.st === 'mine' ? 'In this area – click to remove' : p.st === 'free' ? 'Click to add' : 'Outside the manager’s area'}`,
      onClick: draw ? undefined : (f) => { if (!u || f.properties.st === 'out') return; const id = f.properties.id; setZs(zs.includes(id) ? zs.filter((x) => x !== id) : [...zs, id]) } },
    { id: 'z-line', type: 'line', data: fc(zf), paint: { 'line-color': ['match', ['get', 'st'], 'mine', '#f5a623', 'free', '#1f78d1', '#888'], 'line-width': ['match', ['get', 'st'], 'mine', 2.5, 1] } },
    { id: 'oth', type: 'line', data: fc(others), paint: { 'line-color': '#e74c3c', 'line-width': 1.5, 'line-dasharray': [2, 2] } },
    poly && { id: 'poly', type: 'fill', data: poly, paint: { 'fill-color': '#8e5bd0', 'fill-opacity': 0.3 } },
    poly && { id: 'poly-l', type: 'line', data: poly, paint: { 'line-color': '#8e5bd0', 'line-width': 2.5 } },
    draw?.length > 0 && { id: 'dl', type: 'line', data: { type: 'Feature', geometry: { type: 'LineString', coordinates: draw.length > 2 ? [...draw, draw[0]] : draw }, properties: {} }, paint: { 'line-color': '#00b8d9', 'line-width': 2.5, 'line-dasharray': [2, 1] } },
    draw?.length > 0 && { id: 'dp', type: 'circle', data: fc(draw.map((c) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: c }, properties: {} }))), paint: { 'circle-radius': 5, 'circle-color': '#fff', 'circle-stroke-color': '#00b8d9', 'circle-stroke-width': 2 } },
  ].filter(Boolean)
  const save = async () => { try { await api.put(`/api/org/users/${u.id}/area`, { zones: zs, polygon: poly }); toast(`Area saved for ${u.name}`, 'ok'); reload() } catch (e) { toast(e.message, 'danger') } }
  const aoi = u && Z.find((z) => zs.includes(z.id))?.aoi
  return (
    <div className="grid" style={{ gridTemplateColumns: 'minmax(260px, 1fr) minmax(0, 3fr)', gap: 14 }}>
      <Card title="Choose a person" flush>
        <div className="area-list">{U.map((x) => <button key={x.id} className={x.id === sel ? 'on' : ''} onClick={() => setSel(x.id)}>
          <span className="lv-dot" style={{ background: LV_COLOR[x.level] }} /><span><b>{x.name}</b><small>{x.level_name} · {x.area_label}</small></span></button>)}</div>
      </Card>
      <Card title={u ? `Area of ${u.name}` : 'Area allotment'} right={u && <div className="row" style={{ gap: 6 }}>
        {!draw ? <button onClick={() => setDraw([])}><Icon name="polygon" size={14} />Draw outline</button>
          : <><button className="primary" disabled={draw.length < 3} onClick={() => { setPoly({ type: 'Feature', geometry: { type: 'Polygon', coordinates: [[...draw, draw[0]]] }, properties: {} }); setDraw(null) }}>Finish outline</button><button onClick={() => setDraw(null)}>Cancel</button></>}
        {poly && !draw && <button onClick={() => setPoly(null)}><Icon name="trash" size={14} />Remove outline</button>}
        <button className="primary" onClick={save}><Icon name="check" size={14} />Save area</button></div>} flush>
        {!u && <div className="muted" style={{ padding: 12 }}>No user selected</div>}
        {u && <div className="area-legend">
          <span><i style={{ background: '#f5a623' }} />In {u.name.split(' ')[0]}’s area ({zs.length} zones{poly ? ' + outline' : ''})</span>
          <span><i style={{ background: '#1f78d1' }} />Can be added (inside {boss?.name || 'manager'}’s area)</span>
          <span><i style={{ background: '#888' }} />Outside</span>
          <span><i style={{ background: '#e74c3c' }} />Areas of others in the same team</span>
          {draw && <b>Click on the map to add corners ({draw.length}); then Finish outline.</b>}
        </div>}
        <TwinMap center={AOI[aoi || 'AOI-1'].center} zoom={aoi === 'AOI-2' ? 15.5 : 14.6} flyTo={aoi ? { ...AOI[aoi], zoom: aoi === 'AOI-2' ? 15.5 : 14.6 } : undefined} layers={layers} onClick={click} drawing={!!draw} style={{ minHeight: 560 }} />
      </Card>
    </div>
  )
}

// ---------------------------------------------------------------- data & map control
function AccessTab() {
  const { toast } = useLive()
  const q = useAsync(() => api.get('/api/org/access'), [])
  const [m, setM] = useState(null)
  useEffect(() => { if (q.data) setM(Object.fromEntries(q.data.rows.map((r) => [r.key, { ...r.levels }]))) }, [q.data])
  if (!q.data || !m) return <div className="muted">Loading…</div>
  const LV = ['supervisor', 'planner', 'operator']
  const save = async () => { try { await api.put('/api/org/access', { levels: m }); toast('Data & map control saved – active now', 'ok'); q.reload() } catch (e) { toast(e.message, 'danger') } }
  return (
    <Card title="Data & map control" right={q.data.editable ? <button className="primary" onClick={save}><Icon name="check" size={14} />Save</button> : <span className="muted">Set by the administrator</span>} flush>
      <Table rows={q.data.rows} rowKey={(r) => r.key} cols={[
        { h: 'Data / map content', k: 'l', r: (r) => <><b>{r.label}</b><div className="muted" style={{ fontSize: 11.5 }}>{r.what}</div></> },
        { h: 'Type', k: 't', r: (r) => r.kind },
        { h: 'Administrator', k: 'admin', r: () => <span className="muted">Full</span> },
        ...LV.map((lv) => ({ h: q.data.levels[lv], k: lv, r: (r) => (
          <select value={m[r.key]?.[lv] || 'none'} disabled={!q.data.editable} onChange={(e) => setM({ ...m, [r.key]: { ...m[r.key], [lv]: e.target.value } })}
            className={'acc-' + (m[r.key]?.[lv] || 'none')}>
            {!r.view_only && <option value="edit">Can change</option>}<option value="view">Can see</option><option value="none">Hidden</option>
          </select>) })),
      ]} />
    </Card>
  )
}
