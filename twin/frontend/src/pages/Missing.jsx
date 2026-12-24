import React, { useMemo, useState } from 'react'
import { useLocation } from 'react-router-dom'
import TwinMap from '../components/TwinMap'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Field, PageHead, Table, useBusy } from '../components/ui'
import { AOI, baseLayers, fc, pt, fmtTimeS } from '../mapstyle'

const FLOW = ['Open', 'Searching', 'Match', 'Located', 'Reunited', 'Closed']

export default function Missing() {
  const { layers: L, toast } = useLive()
  const loc = useLocation()
  const prefill = loc.state?.prefill
  const role = auth.user.role
  const list = useAsync(() => api.get('/api/missing'), [], 5000)
  const [sel, setSel] = useState(null)
  const [form, setForm] = useState(prefill ? { name: '', age: '', clothing: prefill.description || '', last_seen_place: prefill.last_seen_place, minutes_ago: 10,
    last_seen_lon: prefill.last_seen_lon, last_seen_lat: prefill.last_seen_lat, help_desk: 'HD-1' } : null)
  const [busy, run] = useBusy()
  const c = useMemo(() => (list.data || []).find((x) => x.id === sel), [list.data, sel])

  const act = (fn, msg) => run(async () => { try { await fn(); msg && toast(msg, 'ok'); await list.reload() } catch (e) { toast(e.message, 'danger') } })
  const create = () => act(async () => {
    const r = await api.post('/api/missing', { ...form, age: Number(form.age) || null, minutes_ago: Number(form.minutes_ago) || 15 })
    setSel(r.id); setForm(null)
  }, 'Case created')

  const layers = useMemo(() => {
    if (!L) return []
    const out = [...baseLayers(L)]
    if (form?.last_seen_lon) out.push({ id: 'ls-new', type: 'circle', data: fc([pt(form.last_seen_lon, form.last_seen_lat)]), paint: { 'circle-radius': 9, 'circle-color': '#ff4d6d', 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 } })
    if (c) {
      if (c.walk_area) out.push({ id: 'wa', type: 'fill', data: { type: 'Feature', geometry: c.walk_area, properties: {} }, paint: { 'fill-color': '#00b894', 'fill-opacity': 0.1, 'fill-outline-color': '#00b894' }, tooltip: () => `Walk-time area: ${c.walk_area_min} min from last seen` })
      if (c.search_area) out.push({ id: 'sa', type: 'fill', data: { type: 'Feature', geometry: c.search_area, properties: {} }, paint: { 'fill-color': '#f39c12', 'fill-opacity': 0.18, 'fill-outline-color': '#f39c12' } })
      const searched = new Set(c.searched_cameras || [])
      out.push({ id: 'scams', type: 'circle', data: { ...L.cameras, features: L.cameras.features.filter((f) => searched.has(f.properties.id)) }, paint: { 'circle-radius': 4, 'circle-color': '#4dabf7' } })
      out.push({ id: 'next', type: 'circle', data: fc((c.next_cameras || []).map((n) => pt(n.location[0], n.location[1], n))), paint: { 'circle-radius': 7, 'circle-color': 'transparent', 'circle-stroke-color': '#00e5ff', 'circle-stroke-width': 2 },
        tooltip: (p) => `Next likely camera <b>${p.camera_id}</b><br>${p.walk_min} min walk ahead` })
      if (c.trail) out.push({ id: 'trail', type: 'line', data: { type: 'Feature', geometry: c.trail, properties: {} }, paint: { 'line-color': '#ff4d6d', 'line-width': 3, 'line-dasharray': [2, 1] } })
      out.push({ id: 'sight', type: 'circle', data: fc(c.sightings.map((s, i) => pt(s.location[0], s.location[1], { ...s, n: i + 1 }))), paint: { 'circle-radius': 8, 'circle-color': '#ff4d6d', 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 },
        tooltip: (p) => `Sighting ${p.n}: <b>${p.camera_id}</b> at ${p.time.slice(11, 19)}` })
      out.push({ id: 'ls', type: 'circle', data: fc([pt(c.last_seen[0], c.last_seen[1])]), paint: { 'circle-radius': 7, 'circle-color': '#fff', 'circle-stroke-color': '#ff4d6d', 'circle-stroke-width': 3 }, tooltip: () => 'Last seen' })
    }
    return out
  }, [L, c, form])

  return (
    <div className="page">
      <PageHead title="Missing child / lost pilgrim" tag="SIM search results"
        desc="UC-07 · Help desk opens a case → camera search inside the walk-time area from the last-seen point (60 min window, extendable by 15 min; cameras ranked by walking time, VA partner simulated) → operator confirms or rejects matches → trail & walk-time search area → nearest QRT alerted → located → reunited. Matches are suggestions only; photos visible to R2/R6 only and deleted on close."
        actions={['R6', 'R2', 'R8'].includes(role) && <button className="primary" onClick={() => { setSel(null); setForm({ name: '', age: '', clothing: '', last_seen_place: '', minutes_ago: 15, help_desk: 'HD-1' }) }}>+ New case</button>} />
      <div className="split-l">
        <div className="col">
          {form && (
            <Card title="New case">
              <div className="form">
                <Field label="Name"><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
                <Field label="Age"><input value={form.age} onChange={(e) => setForm({ ...form, age: e.target.value })} inputMode="numeric" /></Field>
                <Field label="Clothing / description" full><input value={form.clothing} onChange={(e) => setForm({ ...form, clothing: e.target.value })} placeholder="e.g. yellow frock, red shirt" /></Field>
                <Field label="Last seen place"><input value={form.last_seen_place} onChange={(e) => setForm({ ...form, last_seen_place: e.target.value })} /></Field>
                <Field label="Minutes ago"><input value={form.minutes_ago} onChange={(e) => setForm({ ...form, minutes_ago: e.target.value })} /></Field>
                <Field label="Language"><input value={form.language || ''} onChange={(e) => setForm({ ...form, language: e.target.value })} placeholder="Telugu / Hindi…" /></Field>
                <Field label="Help desk"><select value={form.help_desk} onChange={(e) => setForm({ ...form, help_desk: e.target.value })}><option>HD-1</option><option>HD-2</option><option>HD-T1</option></select></Field>
                <Field label="Photo (optional)" full><input type="file" accept="image/*" onChange={async (e) => { const f = e.target.files[0]; if (f) { const r = await api.upload(f); setForm((x) => ({ ...x, photo: r.url })) } }} /></Field>
              </div>
              <div className="muted" style={{ margin: '8px 0' }}>{form.last_seen_lon ? `${form.last_seen_lon.toFixed(5)}, ${form.last_seen_lat.toFixed(5)}` : 'Click the map to pin the last-seen point'}</div>
              <div className="row"><button className="primary" disabled={busy || !form.last_seen_lon} onClick={create}>Create case</button><button className="ghost" onClick={() => setForm(null)}>Cancel</button></div>
            </Card>
          )}
          <Card title="Cases" flush>
            <Table maxHeight={260} rows={list.data || []} selected={sel} onRow={(x) => { setSel(x.id); setForm(null) }} cols={[
              { h: 'Case', r: (x) => <><b>{x.id}</b> {x.name}<div className="muted" style={{ fontSize: 11 }}>{x.age ? x.age + ' y · ' : ''}{x.clothing}</div></> },
              { h: 'Status', r: (x) => <Badge v={x.status} /> }, { h: 'Opened', r: (x) => fmtTimeS(x.created) },
            ]} empty="No cases" />
          </Card>
          {c && (
            <Card title={`${c.id} · ${c.name}`} right={<Badge v={c.status} />}>
              <div className="row" style={{ gap: 0, marginBottom: 8 }}>{FLOW.map((s, i) => <div key={s} style={{ flex: 1, fontSize: 10.5, textAlign: 'center', borderBottom: `3px solid ${i <= FLOW.indexOf(c.status) ? 'var(--accent)' : 'var(--line)'}` }}>{s}</div>)}</div>
              <div style={{ fontSize: 12.5 }}>{c.age} y · {c.gender || ''} {c.clothing} · last seen <b>{c.last_seen_place}</b> at {fmtTimeS(c.last_seen_time)} · desk {c.help_desk}</div>
              <div className="muted" style={{ fontSize: 12 }}>Search: walk-time area {c.walk_area_min ?? '—'} min · window {c.window_min} min · {c.searched_cameras?.length || 0} cameras {c.photo ? '· photo on file' : c.photo_deleted ? '· photo deleted' : ''}</div>
              {['R6', 'R2', 'R8'].includes(role) && !['Closed'].includes(c.status) && (
                <div className="row" style={{ marginTop: 8 }}>
                  <button className="primary" disabled={busy} onClick={() => act(() => api.post(`/api/missing/${c.id}/search`), 'Search sent to VA (simulated)')}>Search cameras</button>
                  <button disabled={busy} onClick={() => act(() => api.post(`/api/missing/${c.id}/extend`), 'Time window extended +15 min; all help desks alerted')}>Extend window +15 min</button>
                  <button disabled={busy} onClick={() => act(() => api.post(`/api/missing/${c.id}/alert_team`, {}), 'Nearest QRT alerted with photo & search area')}>Alert nearest QRT</button>
                  <button disabled={busy} onClick={() => act(() => api.post(`/api/missing/${c.id}/status`, { status: 'Located', desk: c.help_desk }), 'Marked located')}>Mark located</button>
                  <button className="ok" disabled={busy} onClick={() => act(() => api.post(`/api/missing/${c.id}/status`, { status: 'Reunited', desk: c.help_desk }), 'Reunited – case closed, photo deleted')}>Reunited (after ID check)</button>
                </div>
              )}
              <div className="timeline" style={{ marginTop: 10 }}>{c.history.slice(-8).map((h, i) => <div className="ev" key={i}><span className="when">{fmtTimeS(h.time)}</span> {h.text}</div>)}</div>
            </Card>
          )}
        </div>
        <div className="col">
          <TwinMap center={AOI['AOI-1'].center} zoom={16} layers={layers} style={{ height: 420 }} onClick={(ll) => form && setForm({ ...form, last_seen_lon: ll.lng, last_seen_lat: ll.lat })} />
          {c && (
            <Card title={`Camera search results (${c.matches.length})`} right={<span className="muted">confirm only what you can see – suggestions are not sightings</span>}>
              {c.matches.length === 0 && <div className="muted">No results yet – click Search cameras.</div>}
              <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: 8 }}>
                {c.matches.map((m) => (
                  <div className="proof" key={m.id} style={{ borderColor: m.status === 'Confirmed' ? 'var(--ok)' : m.status === 'Rejected' ? '#5b2b2b' : 'var(--line)', opacity: m.status === 'Rejected' ? 0.5 : 1 }}>
                    <img alt={m.camera_id} src={m.frame_url} />
                    <div className="pc">
                      <div className="row"><b>{m.camera_id}</b><span className="muted">{m.time.slice(11, 19)}</span><Badge v={m.confidence >= 0.7 ? 'OK' : 'Medium'}>{m.confidence}</Badge></div>
                      {m.status === 'Suggested' && ['R2', 'R6', 'R8'].includes(role) ? (
                        <div className="row" style={{ marginTop: 4 }}>
                          <button className="sm ok" onClick={() => act(() => api.post(`/api/missing/${c.id}/review`, { match_id: m.id, decision: 'confirm' }), 'Sighting confirmed')}>Confirm</button>
                          <button className="sm danger" onClick={() => act(() => api.post(`/api/missing/${c.id}/review`, { match_id: m.id, decision: 'reject' }))}>Reject</button>
                        </div>
                      ) : <Badge v={m.status === 'Confirmed' ? 'OK' : 'Stale'}>{m.status}</Badge>}
                    </div>
                  </div>
                ))}
              </div>
              {c.search_cameras_ranked?.length > 0 && <div className="muted" style={{ marginTop: 8, fontSize: 12 }}>Cameras searched, nearest walk first: {c.search_cameras_ranked.slice(0, 12).map((n) => `${n.camera_id} (${n.walk_min}′)`).join(', ')}{c.search_cameras_ranked.length > 12 && ` … +${c.search_cameras_ranked.length - 12}`}</div>}
              {c.next_cameras?.length > 0 && <div className="muted" style={{ marginTop: 8, fontSize: 12 }}>Next likely cameras (3–4 min walk ahead): {c.next_cameras.map((n) => `${n.camera_id} (${n.walk_min}′)`).join(', ')}</div>}
            </Card>
          )}
        </div>
      </div>
    </div>
  )
}
