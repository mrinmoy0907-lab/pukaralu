import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import TwinMap, { boundsOf } from '../components/TwinMap'
import Icon from '../components/Icon'
import { useAsync, useLive } from '../store'
import { api, withToken } from '../api'
import { Badge, Card, PageHead, Table, useBusy } from '../components/ui'
import { MapLegend, SimTag } from './poc/common'
import { AOI, baseLayers, heatData, heatPaint, fc, CLS_COLOR } from '../mapstyle'

const nIN = (x) => (x == null ? '—' : Math.round(x).toLocaleString('en-IN'))

/** VA → density: how a camera's people count becomes the density shown on every screen. */
export default function CamDensity() {
  const { state, layers: L, reloadLayers, toast } = useLive()
  const nav = useNavigate()
  const [sel, setSel] = useState(null)
  const [q, setQ] = useState('')
  const [src, setSrc] = useState('all')
  const [fly, setFly] = useState(null)
  const [busy, run] = useBusy()
  const V = useAsync(() => api.get('/api/inbox/videos').catch(() => ({ videos: [] })), [], 8000)
  const zname = useMemo(() => Object.fromEntries((L?.zones?.features || []).map((f) => [f.properties.id, f.properties.name])), [L])
  const camGeo = useMemo(() => Object.fromEntries((L?.cameras?.features || []).map((f) => [f.properties.id, f.geometry.coordinates])), [L])
  const zoneName = (z) => (z ? zname[z] || z : 'City – outside the twin zones')
  // cameras from the videos folder are added while the portal runs: fetch the map layers again so their view shows
  const liveIds = Object.entries(state?.cams || {}).filter(([, c]) => c.src).map(([id]) => id).sort().join(',')
  useEffect(() => { if (liveIds && L && liveIds.split(',').some((id) => !camGeo[id])) reloadLayers() }, [liveIds, !!L])
  const nLive = liveIds ? liveIds.split(',').length : 0

  const rows = useMemo(() => Object.entries(state?.cams || {}).map(([id, c]) => ({ id, ...c, zone: zoneName(c.z) }))
    .filter((r) => (src === 'all' || (src === 'video' ? r.src : !r.src)) && (!q || (r.id + ' ' + (r.nm || '') + ' ' + r.zone).toLowerCase().includes(q.toLowerCase())))
    .sort((a, b) => (!!b.src - !!a.src) || (b.ok - a.ok) || b.d - a.d), [state?.cams, zname, q, src])
  const zones = useMemo(() => {
    if (!state) return []
    const by = {}
    for (const [id, c] of Object.entries(state.cams || {})) { (by[c.z] ||= []).push({ id, ...c }) }
    return Object.entries(by).filter(([z]) => state.zones[z]).map(([z, cams]) => ({ id: z, name: zname[z] || z, cams, ...state.zones[z] }))
      .sort((a, b) => b.d - a.d)
  }, [state, zname])

  const layers = useMemo(() => {
    if (!L || !state) return []
    const out = baseLayers(L, { network: false })
    if (L.monitored) {
      const mon = fc(L.monitored.features.map((f) => { const c = state.cams?.[f.properties.id]; return { ...f, properties: { ...f.properties, cls: c?.ok ? c.c : 'Off', d: c?.d, n: c?.n, a: c?.a, sel: f.properties.id === sel } } }))
      out.push({ id: 'cd-mon', type: 'fill', data: mon, paint: { 'fill-color': ['match', ['get', 'cls'], 'Normal', CLS_COLOR.Normal, 'Moderate', CLS_COLOR.Moderate, 'High', CLS_COLOR.High, 'Critical', CLS_COLOR.Critical, '#7f8c8d'], 'fill-opacity': ['case', ['get', 'sel'], 0.55, 0.22] },
        onClick: (f) => setSel(f.properties.id),
        tooltip: (p) => `<b>Ground seen by ${p.id}</b><br>${nIN(p.n)} people ÷ ${nIN(p.a)} m² = <b>${p.d ?? '—'} p/m²</b>` })
      out.push({ id: 'cd-monl', type: 'line', data: mon, paint: { 'line-color': ['case', ['get', 'sel'], '#ffffff', 'rgba(255,255,255,0.35)'], 'line-width': ['case', ['get', 'sel'], 2.5, 0.8] } })
    }
    out.push({ id: 'cd-heat', type: 'heatmap', data: heatData(state.heat), paint: { ...heatPaint, 'heatmap-opacity': 0.7 } })
    const known = new Set(L.cameras.features.map((f) => f.properties.id))
    const cams = fc([...L.cameras.features.filter((f) => state.cams?.[f.properties.id]).map((f) => { const c = state.cams[f.properties.id]; return { ...f, properties: { id: f.properties.id, nm: c.nm || f.properties.id, n: c.n, d: c.d, cls: c.ok ? (c.c || 'Normal') : 'Off', sel: f.properties.id === sel, live: c.src ? 1 : 0 } } }),
      ...Object.entries(state.cams || {}).filter(([id, c]) => c.ll && !known.has(id)).map(([id, c]) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: c.ll }, properties: { id, nm: c.nm || id, n: c.n, d: c.d, cls: c.ok ? (c.c || 'Normal') : 'Off', sel: id === sel, live: 1 } }))])
    out.push({ id: 'cd-cams', type: 'circle', data: cams, paint: { 'circle-radius': ['case', ['get', 'sel'], 10, ['interpolate', ['linear'], ['get', 'n'], 0, 4, 1500, 11]], 'circle-color': ['match', ['get', 'cls'], 'Normal', CLS_COLOR.Normal, 'Moderate', CLS_COLOR.Moderate, 'High', CLS_COLOR.High, 'Critical', CLS_COLOR.Critical, '#7f8c8d'], 'circle-stroke-color': ['case', ['get', 'sel'], '#ffffff', ['==', ['get', 'live'], 1], '#e91e63', '#06132a'], 'circle-stroke-width': ['case', ['get', 'sel'], 3, ['==', ['get', 'live'], 1], 3, 1.5] },
      onClick: (f) => setSel(f.properties.id), tooltip: (p) => `<b>${p.nm}</b>${p.live ? ' · <span style="color:#e91e63">your video</span>' : ''}<br>${nIN(p.n)} people · ${p.d} p/m²<br>click for the calculation` })
    return out
  }, [L, state, sel])

  if (!state) return <div className="page muted">Connecting…</div>
  const ok = Object.values(state.cams || {}).filter((c) => c.ok)
  const counted = ok.reduce((a, c) => a + c.n, 0)
  const area = ok.reduce((a, c) => a + c.a, 0)
  const s = sel && state.cams?.[sel]
  const zs = s && state.zones[s.z]
  const pick = (id) => { setSel(id); const g = camGeo[id] || state.cams?.[id]?.ll; if (g) setFly({ center: g, zoom: 18, k: Date.now() }) }
  const vids = V.data?.videos || []
  const vGroups = Object.values(vids.reduce((g, v) => { const k = v.camera_name || v.camera_label; (g[k] ||= { name: k, list: [] }).list.push(v); return g }, {}))
    .map((g) => ({ ...g, on: g.list.find((v) => v.counting), located: g.list[0].located }))
    .sort((a, b) => (!!b.on - !!a.on) || a.name.localeCompare(b.name))
  const startCount = async (v) => {
    try { await run(() => api.post(`/api/inbox/videos/${v.id}/count`, { on: true })); V.reload(); toast('Counting people – the camera appears here within a minute', 'success') } catch (e) { toast(e.message, 'danger') }
  }
  const steps = [
    ['camera', 'Camera counts people', `${nIN(counted)} people counted by ${ok.length} cameras${nLive ? ` (${nLive} from your videos)` : ''}`, 'Video analytics counts the people in each camera view every few seconds.'],
    ['ruler', 'Divide by ground it sees', `${nIN(area)} m² of ground seen`, 'Each camera’s view is drawn on the map from its height, tilt and lens, so we know how many m² it covers.'],
    ['target', 'Density per camera', `${(counted / Math.max(area, 1)).toFixed(2)} p/m² on average`, 'People ÷ m² = people per square metre for that view.'],
    ['layers', 'Spread over the map', `${(state.heat || []).length.toLocaleString('en-IN')} grid cells coloured`, 'That density fills the 7 m grid cells under the view. Where two cameras overlap, the two values are averaged.'],
    ['zones', 'Zone density', `${zones.length} zones updated`, 'Each zone’s density = the average over the ground its cameras see. This sets the zone colour, the alerts, the corridor ghats and holding areas, and the Overview.'],
  ]
  return (
    <div className="page">
      <PageHead title="Camera → Density" desc="Every density on this portal starts here: people counted by a camera ÷ the ground that camera sees. Click a camera to see its numbers."
        actions={<><button className="btn sm" onClick={() => nav('/poc/counts')} data-explain="Opens Count Check: camera counts compared with hand counts, day and night.">Check accuracy</button><SimTag /></>} />
      <div className="vaflow" role="list">
        {steps.map(([ic, h, v, why], i) => (
          <div key={h} className="vaflow-step" role="listitem" data-explain={why} data-explain-title={h}>
            <span className="vaflow-n">{i + 1}</span><Icon name={ic} size={20} />
            <b>{h}</b><span>{v}</span>
          </div>
        ))}
      </div>
      <div className="split-poc">
        <div className="col">
          <Card flush>
            <TwinMap center={AOI['AOI-1'].center} zoom={16.4} layers={layers} flyTo={fly} style={{ height: 520 }}>
              <MapLegend id="cd" title="Density from cameras">
                <div className="legend">
                  {[['Normal', 'Low'], ['Moderate', 'Moderate'], ['High', 'High'], ['Critical', 'Critical']].map(([c, l]) => <div className="item" key={c}><span className="sw" style={{ background: CLS_COLOR[c] }} />{l}</div>)}
                  <div className="item"><span className="sw" style={{ background: '#7f8c8d' }} />Camera not reporting</div>
                  <div className="muted">Shaded area = ground a camera sees</div>
                </div>
              </MapLegend>
            </TwinMap>
          </Card>
          <Card title="Zones – density built from cameras" flush>
            <Table rows={zones} rowKey={(r) => r.id} maxHeight={320} onRow={(r) => r.cams[0] && pick(r.cams[0].id)} cols={[
              { h: 'Zone', r: (r) => <b>{r.name}</b> },
              { h: 'Cameras', r: (r) => `${r.cams.filter((c) => c.ok).length} of ${r.cams.length}` },
              { h: 'Ground seen', r: (r) => `${r.cov}%` },
              { h: 'Density', r: (r) => <b style={{ color: CLS_COLOR[r.cls] }}>{r.d} p/m²</b> },
              { h: 'People', r: (r) => nIN(r.c) },
              { h: 'Status', r: (r) => <Badge v={r.cls}>{r.cls}</Badge> }]} />
          </Card>
        </div>
        <div className="col">
          {s ? (
            <Card title={`${s.nm || sel} · ${zoneName(s.z)}`} right={<button className="iconbtn" aria-label="Close" onClick={() => setSel(null)}><Icon name="close" size={14} /></button>}>
              {s.src === 'video' ? <img className="cd-img" alt={`Camera ${s.nm || sel}`} src={withToken(`/api/video/frame/${sel}.jpg?t=${state.tsec}`)} onError={(e) => { e.currentTarget.style.visibility = 'hidden' }} />
                : <img className="cd-img" alt={`Camera ${sel}`} src={`/api/cameras/${sel}/snapshot.svg?t=${state.tsec}`} />}
              {s.src && <div className="hint" style={{ marginBottom: 6 }}>{s.src === 'video' ? 'Real video from the videos folder – boxes are the people counted in this frame.' : 'Counts from the VA counts file.'}</div>}
              {s.ok ? (
                <div className="cd-calc">
                  <div><span>People counted</span><b>{nIN(s.n)}</b></div>
                  <div className="op">÷</div>
                  <div><span>Ground seen</span><b>{nIN(s.a)} m²</b></div>
                  <div className="op">=</div>
                  <div className="res"><span>Density</span><b style={{ color: CLS_COLOR[s.c] }}>{s.d} p/m²</b></div>
                </div>
              ) : <div className="hint">This camera is not reporting{s.src === 'video' ? ' yet – the first count comes within a minute of starting' : ''}. The zone falls back to its other cameras and the estimate.</div>}
              {s.src && !s.inz && <div className="hint" style={{ marginTop: 10 }}>This camera is in the city, outside the twin's ghat zones: its density shows on the maps at the camera, but is not averaged into a zone.</div>}
              {zs && (!s.src || s.inz) && <div className="hint" style={{ marginTop: 10 }}>Zone <b>{zname[s.z] || s.z}</b>: {zs.d} p/m² ({zs.cls}) · ≈ {nIN(zs.c)} people · cameras see {zs.cov}% of it. This camera is one of the views averaged into that number.</div>}
            </Card>
          ) : <Card><div className="hint">Click a camera on the map or in the list to see its people count, the ground it sees and the density it gives.</div></Card>}
          {vGroups.length > 0 && <Card title={`Your CCTV videos (${vGroups.length} cameras)`} flush right={<button className="sm" onClick={() => nav('/data/videos')} data-explain="Opens CCTV Videos to play the clips and fix a camera's place.">All videos</button>}>
            <Table rows={vGroups} rowKey={(r) => r.name} maxHeight={260} selected={vGroups.find((g) => g.on?.feed?.camera_id === sel)?.name}
              onRow={(r) => r.on?.feed?.camera_id && pick(r.on.feed.camera_id)} cols={[
              { h: 'Camera', r: (r) => <><b>{r.name}</b><div className="muted" style={{ fontSize: 11 }}>{r.list.length} clip{r.list.length > 1 ? 's' : ''}</div></> },
              { h: 'People ÷ ground = density', r: (r) => {
                const c = r.on?.feed?.camera_id && state.cams?.[r.on.feed.camera_id]
                if (c) return c.ok ? <span>{nIN(c.n)} ÷ {nIN(c.a)} m² = <b style={{ color: CLS_COLOR[c.c] || undefined }}>{c.d} p/m²</b></span> : <span className="muted">starting…</span>
                if (r.on) return <span className="muted">starting…</span>
                if (!r.located) return <span className="muted">place it on CCTV Videos first</span>
                return <button className="sm primary" disabled={busy} onClick={(e) => { e.stopPropagation(); startCount(r.list[0]) }}
                  data-explain="Counts people in this camera's video and turns it into density here and on every map." data-explain-do="Counting started – the numbers appear in this row within a minute.">Count people</button>
              } }]} />
          </Card>}
          <Card title={`Cameras (${rows.length})`} flush right={<span className="row" style={{ gap: 6 }}>{nLive > 0 && <span className="seg">{[['all', 'All'], ['video', `Your videos (${nLive})`], ['sim', 'Simulated']].map(([k, l]) => <button key={k} className={src === k ? 'on' : ''} onClick={() => setSrc(k)}>{l}</button>)}</span>}<input placeholder="Find camera or zone" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 170 }} aria-label="Find camera or zone" /></span>}>
            <Table rows={rows} rowKey={(r) => r.id} selected={sel} maxHeight={560} onRow={(r) => pick(r.id)} cols={[
              { h: 'Camera', r: (r) => (r.src ? <><b>{r.nm || r.id}</b> <Badge v="Medium">{r.src === 'video' ? 'your video' : 'VA file'}</Badge></> : <b className="mono">{r.id}</b>) },
              { h: 'Zone', r: (r) => r.zone },
              { h: 'People', r: (r) => (r.ok ? nIN(r.n) : '—') },
              { h: 'Ground m²', r: (r) => nIN(r.a) },
              { h: 'Density', r: (r) => (r.ok ? <b style={{ color: CLS_COLOR[r.c] }}>{r.d}</b> : <Badge v="Stale">off</Badge>) }]} />
          </Card>
        </div>
      </div>
    </div>
  )
}
