import React, { useState } from 'react'
import { api, withToken } from '../../api'
import TwinMap from '../../components/TwinMap'
import { AOI } from '../../mapstyle'
import Icon from '../../components/Icon'
import { useAsync, useLive } from '../../store'
import { Badge, Card, Kpi, PageHead, Table, useBusy } from '../../components/ui'
import { n0, SimTag } from './common'

const err = (v) => (v == null ? <Badge v="Critical">not measured</Badge> : <span style={{ color: Math.abs(v) > 10 ? 'var(--critical)' : Math.abs(v) > 5 ? 'var(--high)' : undefined, fontWeight: 600 }}>{v > 0 ? '+' : ''}{v}%</span>)

function PocCountsSim() {
  const { toast } = useLive()
  const d = useAsync(() => api.get('/api/poc/counts'), [], 20000)
  const [busy, run] = useBusy()
  const [edit, setEdit] = useState({})
  const x = d.data
  const save = async (cid) => {
    try { const r = await run(() => api.post('/api/poc/counts', { camera_id: cid, hand: Number(edit[cid]) })); d.setData(r); setEdit({ ...edit, [cid]: undefined }); toast('Hand count saved', 'success') } catch (e) { toast(e.message, 'danger') }
  }
  return (
    <div className="col">
      <h2 className="sec-h">Simulated count check – ghat & holding-area cameras <SimTag /></h2>
      {!x ? <div className="hint">Loading…</div> : <>
        <div className="kpis">
          <Kpi label="Day – before fix" value={`${x.mape.day_before}%`} sub="mean absolute error" color="var(--high)" />
          <Kpi label="Day – after fix" value={`${x.mape.day_after}%`} sub="mean absolute error" />
          <Kpi label="Night – before fix" value={`${x.mape.night_before}%`} sub="mean absolute error" color="var(--critical)" />
          <Kpi label="Night – after fix" value={`${x.mape.night_after}%`} sub="mean absolute error" />
          <Kpi label="Cameras not measured" value={x.not_measured.length} sub={x.not_measured.join(', ') || 'all reporting'} color={x.not_measured.length ? 'var(--critical)' : undefined} />
        </div>
        <div className="split-poc">
          <div className="col">
            <Card title="Per camera – model vs hand count" flush>
              <Table rows={x.rows} rowKey={(r) => r.camera_id} maxHeight={560} cols={[
                { h: 'Camera', r: (r) => <><b className="mono">{r.camera_id}</b><div className="muted" style={{ fontSize: 11 }}>{r.zone}</div></> },
                { h: 'p/m²', r: (r) => r.density },
                { h: 'Hand count', r: (r) => <span className="row" style={{ gap: 4 }}><input type="number" min="0" style={{ width: 74 }} aria-label={`Hand count ${r.camera_id}`} value={edit[r.camera_id] ?? r.hand} onChange={(e) => setEdit({ ...edit, [r.camera_id]: e.target.value })} />
                  {edit[r.camera_id] != null && <button className="sm" disabled={busy} onClick={() => save(r.camera_id)}>Save</button>}<span className="muted" style={{ fontSize: 10.5 }}>{r.hand_source}</span></span> },
                { h: 'Day before / after', r: (r) => <>{n0(r.day_before)} {err(r.day_before_err)} → {n0(r.day_after)} {err(r.day_after_err)}</> },
                { h: 'Night before / after', r: (r) => <>{n0(r.night_before)} {err(r.night_before_err)} → {n0(r.night_after)} {err(r.night_after_err)}</> },
                { h: 'View on map', r: (r) => `${r.view_on_map_pct}%` }]} />
            </Card>
          </div>
          <div className="col">
            <Card title="Detector error and correction" flush>
              <Table rows={x.error_model} rowKey={(r) => r.what} cols={[{ h: 'Problem', r: (r) => <b>{r.what}</b> }, { h: 'Before', r: (r) => r.before }, { h: 'Fix', r: (r) => <span style={{ fontSize: 12 }}>{r.fix}</span> }, { h: 'After', r: (r) => r.after }]} />
            </Card>
            <Card title="People per m² per zone" flush>
              <Table rows={Object.entries(x.zones).map(([id, z]) => ({ id, ...z }))} rowKey={(r) => r.id} cols={[{ h: 'Zone', r: (r) => r.zone }, { h: 'Hand / truth', r: (r) => r.density }, { h: 'Twin estimate', r: (r) => <b>{r.estimate}</b> }, { h: 'Seen by cameras', r: (r) => `${r.coverage_pct}%` }]} />
            </Card>
          </div>
        </div>
      </>}
    </div>
  )
}


// ----------------------------------------------------------------- count check on the issued footage (sample frames)
function Footage() {
  const { toast } = useLive()
  const d = useAsync(() => api.get('/api/poc/footage'), [], 3000)
  const [busy, run] = useBusy()
  const [edit, setEdit] = useState({})
  const [show, setShow] = useState({})
  const x = d.data
  if (!x) return <div className="muted">Loading…</div>
  const st = x.status || {}
  const running = st.status === 'running'
  const go = async (stage) => { try { d.setData(await run(() => api.post('/api/poc/footage/run', { stage }))); toast(stage === 'before' ? 'Counting the sample frames…' : 'Applying the fix and counting again…', 'info') } catch (e) { toast(e.message, 'danger') } }
  const save = async (fid) => { try { d.setData(await run(() => api.post('/api/poc/footage/hand', { frame_id: fid, hand: Number(edit[fid]) }))); setEdit({ ...edit, [fid]: undefined }); toast('Hand count saved', 'success') } catch (e) { toast(e.message, 'danger') } }
  const hasBefore = x.frames.some((f) => f.before != null)
  const hasAfter = x.frames.some((f) => f.after != null)
  return (
    <Card title="Issued footage – model count vs hand count on sample frames" right={<div className="row" style={{ gap: 6 }}>
      <button className="primary" disabled={busy || running || !x.clips} onClick={() => go('before')}><Icon name="play" size={13} />1 · Run the model</button>
      <button className="primary" disabled={busy || running || !hasBefore} onClick={() => go('after')}><Icon name="check" size={13} />2 · Apply the fix & run again</button></div>}>
      {!x.clips && <div className="muted">No CCTV footage yet · simulated check shown (SIM)</div>}
      {running && <div className="row" style={{ gap: 8, marginBottom: 8 }}><b>{st.stage === 'after' ? 'Fix applied – counting again' : 'Counting'}… {st.progress}%</b><div className="grow"><div className="bar"><span style={{ width: `${st.progress}%` }} /></div></div></div>}
      {st.status === 'error' && <div style={{ color: 'var(--critical)' }}>{st.error}</div>}
      {x.clips > 0 && !hasBefore && !running && <div className="muted">{x.clips} clip(s) found. Step 1 takes {4} frames from each clip (day, and night – a darkened copy marked SIM when the clip has no night) and counts people with the detector as delivered.</div>}
      {hasBefore && <>
        <div className="kpis" style={{ marginBottom: 10 }}>
          <Kpi label="Day – before fix" value={x.mape.day_before != null ? `${x.mape.day_before}%` : '—'} sub="mean error vs hand count" color="var(--high)" />
          <Kpi label="Day – after fix" value={x.mape.day_after != null ? `${x.mape.day_after}%` : '—'} sub={hasAfter ? 'mean error vs hand count' : 'run step 2'} />
          <Kpi label="Night – before fix" value={x.mape.night_before != null ? `${x.mape.night_before}%` : '—'} sub="mean error vs hand count" color="var(--critical)" />
          <Kpi label="Night – after fix" value={x.mape.night_after != null ? `${x.mape.night_after}%` : '—'} sub={hasAfter ? 'mean error vs hand count' : 'run step 2'} />
          <Kpi label="Frames counted by hand" value={`${x.frames.filter((f) => f.hand_source === 'hand count').length} / ${x.frames.length}`} sub="the rest use a reference count (SIM)" />
        </div>
        <Table rows={x.cameras} rowKey={(r) => r.camera_id} cols={[
          { h: 'Camera', k: 'c', r: (r) => <><b>{r.camera}</b><div className="muted mono" style={{ fontSize: 11 }}>{r.camera_id}</div></> },
          { h: 'Frames', k: 'f', r: (r) => `${r.frames} (${r.hand_counted} by hand)` },
          { h: 'Day error before → after', k: 'd', r: (r) => <>{err(r.day_before)} → {err(r.day_after)}</> },
          { h: 'Night error before → after', k: 'n', r: (r) => <>{err(r.night_before)} → {err(r.night_after)}</> }]} />
        <h3 style={{ margin: '12px 0 6px' }}>Sample frames</h3>
        <div className="fr-grid">{x.frames.map((f) => {
          const v = show[f.id] || (f.after != null ? 'after' : 'before')
          return <figure key={f.id + v + (f.after ?? '') + (f.before ?? '')} className="fr-card">
            <img src={withToken(`/api/poc/footage/frame/${f.id}.jpg?v=${v}&_=${st.ran_at?.[v] || ''}`)} alt={`frame ${f.id}`} loading="lazy" />
            <figcaption>
              <div className="row" style={{ gap: 6 }}><b>{f.camera}</b><Badge v={f.night ? 'High' : 'OK'}>{f.night ? 'Night' : 'Day'}</Badge>{f.night_sim && <Badge v="Medium">SIM night</Badge>}
                <span className="right seg"><button className={v === 'before' ? 'on' : ''} onClick={() => setShow({ ...show, [f.id]: 'before' })}>Before</button><button disabled={f.after == null} className={v === 'after' ? 'on' : ''} onClick={() => setShow({ ...show, [f.id]: 'after' })}>After</button></span></div>
              <div className="row" style={{ gap: 10, fontSize: 12.5 }}>
                <span>Model <b>{f.before ?? '—'}</b> {err(f.before_err)}</span><span>→ fixed <b>{f.after ?? '—'}</b> {f.after != null && err(f.after_err)}</span>
                <span className="right">Hand <input type="number" min="0" style={{ width: 60 }} value={edit[f.id] ?? f.hand} onChange={(e) => setEdit({ ...edit, [f.id]: e.target.value })} aria-label="Hand count" />
                  {edit[f.id] != null && <button className="sm" onClick={() => save(f.id)}>Save</button>}</span></div>
              <small className="muted">{f.hand_source}{f.k && f.k !== 1 ? ` · camera correction ×${f.k}` : ''}</small>
            </figcaption>
          </figure>
        })}</div>
        <h3 style={{ margin: '12px 0 6px' }}>What went wrong and the fix</h3>
        <Table rows={x.fix} rowKey={(r) => r.what} cols={[{ h: 'Problem seen', k: 'w', r: (r) => <b>{r.what}</b> }, { h: 'Fix (step 2)', k: 'f', r: (r) => r.fix }]} />
      </>}
    </Card>
  )
}

// ----------------------------------------------------------------- camera view vs zone map, people per m² per zone
const FIT = { good: '#2ecc71', 'partly off': '#f39c12', 'off the zone': '#e74c3c' }
function Alignment() {
  const a = useAsync(() => api.get('/api/poc/alignment'), [], 30000).data
  const z = useAsync(() => api.get('/api/zones'), []).data
  const [aoi, setAoi] = useState('AOI-1')
  if (!a) return <div className="muted">Loading…</div>
  const zf = { type: 'FeatureCollection', features: (z || []).map((q) => ({ type: 'Feature', geometry: q.geometry, properties: { name: q.name } })) }
  const fp = { ...a.footprints, features: a.footprints.features.map((f) => ({ ...f, properties: { ...f.properties, col: f.properties.inside >= 80 ? FIT.good : f.properties.inside >= 50 ? FIT['partly off'] : FIT['off the zone'] } })) }
  const s = a.summary
  const worst = [...a.cameras].sort((p, q) => p.inside_pct - q.inside_pct)
  return (
    <>
      <div className="kpis">
        <Kpi label="Cameras checked" value={s.cameras} sub="ground view drawn from height, tilt, lens" />
        <Kpi label="View inside its zone" value={`${s.mean_inside}%`} sub="average share of each view" />
        <Kpi label="Good fit (≥ 80%)" value={s.good} color="var(--ok)" />
        <Kpi label="Partly off (50–80%)" value={s.partly} color="var(--high)" />
        <Kpi label="Off the zone (< 50%)" value={s.off} sub={`${s.mismatch} see mostly another zone`} color="var(--critical)" />
      </div>
      <div className="grid" style={{ gridTemplateColumns: 'minmax(0, 3fr) minmax(320px, 2fr)', gap: 14 }}>
        <Card title="Camera views on the zone map" flush right={<span className="seg">{['AOI-1', 'AOI-2'].map((k) => <button key={k} className={aoi === k ? 'on' : ''} onClick={() => setAoi(k)}>{k === 'AOI-1' ? 'Pushkar Ghat' : 'Kovvur'}</button>)}</span>}>
          <div className="area-legend"><span><i style={{ background: FIT.good }} />view ≥ 80% inside its zone</span><span><i style={{ background: FIT['partly off'] }} />50–80%</span><span><i style={{ background: FIT['off the zone'] }} />under 50%</span><span><i style={{ background: '#1f78d1' }} />zone outlines</span></div>
          <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom} flyTo={AOI[aoi]} style={{ minHeight: 560 }} layers={[
            { id: 'al-z', name: 'Zones', type: 'line', data: zf, paint: { 'line-color': '#1f78d1', 'line-width': 1.6 } },
            { id: 'al-f', name: 'Camera views', type: 'fill', data: fp, paint: { 'fill-color': ['get', 'col'], 'fill-opacity': 0.45 }, tooltip: (p) => `<b>${p.id}</b><br>${p.inside}% of the view inside ${p.zone}` },
            { id: 'al-fl', type: 'line', data: fp, paint: { 'line-color': ['get', 'col'], 'line-width': 1 } }]} />
        </Card>
        <Card title="People per m² per zone" flush>
          <Table rows={a.zones} rowKey={(r) => r.zone_id} maxHeight={600} cols={[
            { h: 'Zone', k: 'z', r: (r) => <><b>{r.zone}</b><div className="muted" style={{ fontSize: 11 }}>{r.type}</div></> },
            { h: 'p/m²', k: 'd', r: (r) => <b>{r.density}</b> },
            { h: 'People', k: 'p', r: (r) => n0(r.people) },
            { h: 'Seen', k: 's', r: (r) => `${r.seen_pct}%` },
            { h: 'Cameras', k: 'c', r: (r) => r.cameras },
            { h: 'View fit', k: 'f', r: (r) => (r.fit_pct == null ? '—' : `${r.fit_pct}%`) }]} />
        </Card>
      </div>
      <Card title="Per camera – how the view lines up with its zone (worst first)" flush>
        <Table rows={worst} rowKey={(r) => r.camera_id} maxHeight={420} cols={[
          { h: 'Camera', k: 'c', r: (r) => <><b>{r.name}</b><div className="muted mono" style={{ fontSize: 11 }}>{r.camera_id}{r.source === 'video' ? ' · video' : ' · SIM'}</div></> },
          { h: 'Assigned zone', k: 'z', r: (r) => r.zone || '—' },
          { h: 'View inside zone', k: 'i', r: (r) => <b style={{ color: FIT[r.fit] }}>{r.inside_pct}%</b> },
          { h: 'Zone ground seen', k: 's', r: (r) => `${r.zone_seen_pct}%` },
          { h: 'Ground seen', k: 'g', r: (r) => `${n0(r.view_m2)} m²` },
          { h: 'Mostly sees', k: 'b', r: (r) => (r.matches ? '✓ same zone' : <span style={{ color: 'var(--high)' }}>{r.best_zone}</span>) },
          { h: 'Fit', k: 'f', r: (r) => <Badge v={r.fit === 'good' ? 'OK' : r.fit === 'partly off' ? 'High' : 'Critical'}>{r.fit}</Badge> }]} />
      </Card>
    </>
  )
}

export default function PocCounts() {
  const [tab, setTab] = useState('footage')
  return (
    <div className="page">
      <PageHead title="Count Check" actions={<span className="seg">{[['footage', 'Model vs hand count'], ['align', 'Camera view vs zone map']].map(([k, l]) => <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}</button>)}</span>} />
      {tab === 'footage' ? <><Footage /><PocCountsSim /></> : <Alignment />}
    </div>
  )
}
