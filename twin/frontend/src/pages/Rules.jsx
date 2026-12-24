import React, { useEffect, useState } from 'react'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Field, PageHead, Table } from '../components/ui'

const METRICS = ['density', 'local_density', 'flow_reversal', 'flow_conflict', 'queue_pct', 'queue_full_min', 'speed_ratio', 'parking_pct', 'holding_pct', 'river_level']
const EVENTS = ['fall', 'women_safety', 'loitering', 'abandoned_object', 'watchlist_match', 'vehicle_intrusion', 'field_report']
const OWNERS = ['zone', 'Police', 'Health', 'Municipal', 'Traffic', 'Mela Admin', 'Temple Trust']
const ZT = ['ghat', 'plaza', 'sector', 'temple', 'queue', 'holding']

export default function Rules() {
  const { toast } = useLive()
  const isAdmin = auth.user.role === 'R8'
  const rules = useAsync(() => api.get('/api/rules'), [])
  const pbs = useAsync(() => api.get('/api/playbooks'), [])
  const settings = useAsync(() => api.get('/api/settings'), [])
  const [sel, setSel] = useState(null)
  const [r, setR] = useState(null)
  const [summary, setSummary] = useState('')
  const [bands, setBands] = useState(null)
  useEffect(() => { if (sel) setR(JSON.parse(JSON.stringify((rules.data || []).find((x) => x.id === sel)))) }, [sel, rules.data])
  useEffect(() => { if (r) api.post('/api/rules/preview', r).then((x) => setSummary(x.summary)).catch(() => {}) }, [r && JSON.stringify(r)])
  useEffect(() => { if (settings.data) setBands(settings.data.density_bands) }, [settings.data])
  const set = (k, v) => setR({ ...r, [k]: v })
  const save = async () => { try { const x = await api.put(`/api/rules/${r.id}`, r); toast(`${x.id} v${x.version} saved & activated (live at next refresh)`, 'ok'); rules.reload() } catch (e) { toast(e.message, 'danger') } }
  return (
    <div className="page">
      <PageHead title="Threshold & alert rule settings" desc="P-02 · Rule types: threshold, rise, event, schedule. Minimum duration and repeat suppression avoid flicker. Save & activate goes live at next refresh without code change; previous version kept; every change audited (who, when, before, after)." />
      <div className="split-l">
        <Card title="Rules" flush><Table maxHeight={640} rows={rules.data || []} selected={sel} onRow={(x) => setSel(x.id)} cols={[
          { h: 'Rule', r: (x) => <><b>{x.id}</b> {x.name}<div className="muted" style={{ fontSize: 11 }}>{x.type} · v{x.version}{x.draft ? ' · draft pending' : ''}</div></> },
          { h: 'Sev', r: (x) => <Badge v={x.severity} /> }, { h: '', r: (x) => x.active ? <Badge v="OK">on</Badge> : <Badge v="Stale">off</Badge> }]} /></Card>
        <div className="col">
          {r && <Card title={`${r.id} – ${r.name}`} right={<span className="muted">v{r.version} · by {r.updated_by}</span>}>
            <div className="card" style={{ background: '#13233a', marginBottom: 10 }}>{summary}</div>
            <div className="form">
              <Field label="Name"><input value={r.name} onChange={(e) => set('name', e.target.value)} disabled={!isAdmin} /></Field>
              <Field label="Type"><select value={r.type} onChange={(e) => set('type', e.target.value)} disabled={!isAdmin}>{['threshold', 'rise', 'event', 'schedule'].map((x) => <option key={x}>{x}</option>)}</select></Field>
              {r.type !== 'event' && r.type !== 'schedule' && <Field label="Metric"><select value={r.metric} onChange={(e) => set('metric', e.target.value)} disabled={!isAdmin}>{METRICS.map((x) => <option key={x}>{x}</option>)}</select></Field>}
              {r.type === 'event' && <Field label="Camera event type"><select value={r.event_type} onChange={(e) => set('event_type', e.target.value)} disabled={!isAdmin}>{EVENTS.map((x) => <option key={x}>{x}</option>)}</select></Field>}
              {r.type === 'threshold' && <><Field label="Operator"><select value={r.op} onChange={(e) => set('op', e.target.value)} disabled={!isAdmin}>{['>=', '>', '<=', '<'].map((x) => <option key={x}>{x}</option>)}</select></Field>
                <Field label="Value (number or band:moderate/high/critical)"><input value={r.value} onChange={(e) => set('value', isNaN(Number(e.target.value)) ? e.target.value : Number(e.target.value))} disabled={!isAdmin} /></Field></>}
              {r.type === 'rise' && <><Field label="Rise ≥ %"><input type="number" value={r.rise_pct} onChange={(e) => set('rise_pct', Number(e.target.value))} disabled={!isAdmin} /></Field>
                <Field label="Within (min)"><input type="number" value={r.window_min} onChange={(e) => set('window_min', Number(e.target.value))} disabled={!isAdmin} /></Field>
                <Field label="Only when value ≥"><input type="number" step="0.1" value={r.min_value} onChange={(e) => set('min_value', Number(e.target.value))} disabled={!isAdmin} /></Field></>}
              {r.type === 'schedule' && <Field label="Hours before event"><input type="number" value={r.offset_hours} onChange={(e) => set('offset_hours', Number(e.target.value))} disabled={!isAdmin} /></Field>}
              <Field label="Lasting at least (min)"><input type="number" value={r.min_duration_min} onChange={(e) => set('min_duration_min', Number(e.target.value))} disabled={!isAdmin} /></Field>
              <Field label="Severity tier"><select value={r.severity} onChange={(e) => set('severity', e.target.value)} disabled={!isAdmin}>{['Low', 'Medium', 'High', 'Critical'].map((x) => <option key={x}>{x}</option>)}</select></Field>
              <Field label="Owner department"><select value={r.owner} onChange={(e) => set('owner', e.target.value)} disabled={!isAdmin}>{OWNERS.map((x) => <option key={x}>{x}</option>)}</select></Field>
              <Field label="Playbook"><select value={r.playbook} onChange={(e) => set('playbook', e.target.value)} disabled={!isAdmin}>{(pbs.data || []).map((p) => <option key={p.id} value={p.id}>{p.id} {p.name}</option>)}</select></Field>
              <Field label="Mode"><select value={r.mode} onChange={(e) => set('mode', e.target.value)} disabled={!isAdmin}><option value="all">All</option><option value="peak">Peak</option><option value="nonpeak">Non-peak</option></select></Field>
              <Field label="Active"><select value={r.active ? '1' : '0'} onChange={(e) => set('active', e.target.value === '1')} disabled={!isAdmin}><option value="1">Active</option><option value="0">Off</option></select></Field>
              {['threshold', 'rise'].includes(r.type) && ['density', 'flow_conflict'].includes(r.metric) && <Field label="Applies to zone types" full><div className="row">{ZT.map((z) => <span key={z} className={'chip ' + ((r.scope?.zone_types || []).includes(z) ? 'on' : '')} onClick={() => isAdmin && set('scope', { ...r.scope, zone_types: (r.scope?.zone_types || []).includes(z) ? r.scope.zone_types.filter((x) => x !== z) : [...(r.scope?.zone_types || []), z] })}>{z}</span>)}</div></Field>}
            </div>
            {isAdmin && <div className="row" style={{ marginTop: 10 }}><button className="primary" onClick={save}>Save & activate</button>
              {r.history?.length > 0 && <button onClick={async () => { await api.post(`/api/rules/${r.id}/rollback`); toast('Rolled back to previous version', 'ok'); rules.reload() }}>Rollback to v{r.history.at(-1).version}</button>}
              {r.draft && <button className="ok" onClick={async () => { await api.post(`/api/rules/${r.id}/approve_draft`); toast('Draft from capacity planning approved', 'ok'); rules.reload() }}>Approve draft ({Object.keys(r.draft.zone_capacity || {}).length} zone limits)</button>}</div>}
            {r.draft && <div className="muted" style={{ marginTop: 6, fontSize: 12 }}>Draft by {r.draft.by} at {r.draft.time?.slice(11, 16)}: {r.draft.note}</div>}
            {r.history?.length > 0 && <><h3 style={{ marginTop: 10 }}>Version history</h3>{r.history.slice().reverse().map((h, i) => <div key={i} style={{ fontSize: 12 }}>v{h.version} · {h.updated_by} · {h.updated || 'seed'}</div>)}</>}
          </Card>}
          {bands && <Card title="Density bands per zone type (p/m²)" right={<span className="sample">SAMPLE – GPMA / Police to set</span>}>
            <Table rows={Object.entries(bands).map(([k, v]) => ({ id: k, ...v }))} cols={[{ h: 'Zone type', k: 'id' },
              ...['moderate', 'high', 'critical'].map((b) => ({ h: b, r: (row) => <input type="number" step="0.1" style={{ width: 80 }} disabled={!isAdmin} value={row[b]} onChange={(e) => setBands({ ...bands, [row.id]: { ...bands[row.id], [b]: Number(e.target.value) } })} /> }))]} />
            {isAdmin && <button className="primary" style={{ marginTop: 8 }} onClick={async () => { await api.put('/api/settings', { density_bands: bands }); toast('Bands saved & active', 'ok') }}>Save bands</button>}
          </Card>}
          {!r && <div className="empty">Select a rule to view or edit it.</div>}
        </div>
      </div>
    </div>
  )
}
