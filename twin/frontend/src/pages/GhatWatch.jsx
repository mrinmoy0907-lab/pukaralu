import React, { useMemo, useState } from 'react'
import { api } from '../api'
import TwinMap from '../components/TwinMap'
import { useAsync, useLive } from '../store'
import { AOI, baseLayers, zonesLive, zoneFill, fc, pt, CLS_COLOR } from '../mapstyle'
import { Badge, Card, Kpi, LineChart, PageHead, Table } from '../components/ui'

const C_PAST = '#2f80ed', C_P50 = '#f39c12', C_RANGE = '#f5c26b', C_SIM = '#9b59b6'
const CLS_COL = { Normal: 'var(--ok)', Moderate: '#f1c40f', High: '#e67e22', Critical: 'var(--critical)' }
const BADGE = { Normal: 'OK', Moderate: 'Medium', High: 'High', Critical: 'Critical' }
const METRICS = [['density', 'Density'], ['pct', 'Capacity %'], ['people', 'People']]
const n_ = (n) => (n == null ? '—' : Number(n).toLocaleString('en-IN'))
const hhmm = (t) => (t ? String(t).slice(11, 16) : '')
const SYS_N = { sim: 'Simulated', local: 'Local models', pro: 'Pro model' }
const ring = (g) => (g.type === 'Polygon' ? g.coordinates[0] : g.type === 'MultiPolygon' ? g.coordinates.flatMap((p) => p[0]) : [])
const fmtMin = (m) => (m == null ? '—' : m === 0 ? 'now' : `${m} min`)

export default function GhatWatch() {
  const list = useAsync(() => api.get('/api/ghat-watch'), []).data || []
  const [zid, setZid] = useState('Z-PG')
  const [past, setPast] = useState(60)
  const [ahead, setAhead] = useState(30)
  const [metric, setMetric] = useState('density')
  const { layers: L, state } = useLive()
  const d = useAsync(() => api.get(`/api/ghat-watch/${zid}?past=${past}&ahead=${ahead}`), [zid, past, ahead], 6000).data

  const view = useMemo(() => {
    if (!d) return null
    const area = d.area_m2, cap = d.capacity
    const conv = (rho) => (metric === 'density' ? rho : metric === 'people' ? Math.round(rho * area) : Math.round((1000 * rho * area) / cap) / 10)
    const pastY = (h) => (metric === 'density' ? h.density : metric === 'people' ? h.people : h.pct)
    const series = [
      { name: `Last ${past} min (cameras)`, color: C_PAST, area: true, points: [...d.past.map((h) => [h.min, pastY(h)]), [0, conv(d.current.density)]] },
      { name: 'Next · estimate', color: C_P50, width: 2.5, points: d.ahead.map((r) => [r.min, conv(r.p50)]) },
      { name: 'Next · high case', color: C_RANGE, dash: true, width: 1.2, points: d.ahead.map((r) => [r.min, conv(r.p90)]) },
      { name: 'Next · low case', color: C_RANGE, dash: true, width: 1.2, points: d.ahead.map((r) => [r.min, conv(r.p10)]) },
    ]
    const sim = d.ahead.filter((r) => r.sim != null)
    if (sim.length > 1) series.push({ name: 'Next · simulated', color: C_SIM, dash: true, points: sim.map((r) => [r.min, conv(r.sim)]) })
    const b = d.bands
    const hl = metric === 'density' ? [{ y: b.moderate, label: 'Moderate', color: '#f1c40f' }, { y: b.high, label: 'High', color: '#e67e22' }, { y: b.critical, label: 'Critical', color: '#e74c3c' }]
      : metric === 'pct' ? [{ y: 100, label: 'Full (safe capacity)', color: '#e74c3c' }] : [{ y: cap, label: 'Safe capacity', color: '#e74c3c' }]
    const maxY = Math.max(...series.flatMap((s) => s.points.map((p) => p[1])))
    return { series, hl: hl.filter((h) => h.y <= maxY * 1.5), conv }
  }, [d, metric, past])

  const zf = useMemo(() => L?.zones?.features?.find((f) => f.properties.id === zid), [L, zid])
  const fly = useMemo(() => {
    const pts = zf ? ring(zf.geometry) : []
    if (!pts.length) return AOI[d?.aoi || 'AOI-1']
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1])
    const span = Math.max(Math.max(...xs) - Math.min(...xs), (Math.max(...ys) - Math.min(...ys)) * 1.05)
    return { center: [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2], zoom: Math.max(15.2, Math.min(18.3, Math.log2(0.0055 / Math.max(span, 1e-5)) + 15.3)) }
  }, [zf, d?.aoi])
  const mapLayers = useMemo(() => {
    if (!L) return []
    const zs = zonesLive(L, state)
    const out = [...baseLayers(L, { zoneOutline: false }),
      { id: 'gw-z', type: 'fill', data: zs, paint: { ...zoneFill(0.18) }, onClick: (f) => f.properties.id && f.properties.type !== 'holding' && setZid(f.properties.id),
        tooltip: (p) => `<b>${p.name}</b><br>${p.d ?? '—'} people / m² · ${p.cls || ''}` }]
    if (zf) {
      const cls = state?.zones?.[zid]?.cls || d?.current?.cls
      out.push({ id: 'gw-sel', type: 'fill', data: fc([zf]), paint: { 'fill-color': CLS_COLOR[cls] || '#2f80ed', 'fill-opacity': 0.45 } })
      out.push({ id: 'gw-sel-l', type: 'line', data: fc([zf]), paint: { 'line-color': '#ffffff', 'line-width': 3 } })
    }
    const cams = (d?.cameras || []).filter((c) => c.lon != null)
    if (cams.length) out.push({ id: 'gw-cam', type: 'circle', data: fc(cams.map((c) => pt(c.lon, c.lat, c))),
      paint: { 'circle-radius': 7, 'circle-color': ['case', ['get', 'live'], '#00b8d9', '#7f8c8d'], 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 },
      tooltip: (p) => `<b>${p.name}</b><br>${p.live ? `${n_(p.count)} people · ${p.density} / m² · ${SYS_N[p.system] || ''}` : 'no recent count'}` })
    return out
  }, [L, state, d, zf, zid])

  const unit = metric === 'density' ? 'people / m²' : metric === 'pct' ? '% of capacity' : 'people'
  const yFmt = (y) => (metric === 'pct' ? `${Math.round(y)}%` : metric === 'people' ? (y >= 1000 ? `${Math.round(y / 100) / 10}k` : Math.round(y)) : y)
  const aois = [...new Set(list.map((z) => z.aoi))]

  return (
    <div className="page">
      <PageHead title="Ghat Watch" tag={d ? d.name : ''}
        actions={<>
          <select value={zid} onChange={(e) => setZid(e.target.value)} aria-label="Ghat">
            {aois.map((a) => <optgroup key={a} label={a === 'AOI-1' ? 'Pushkar Ghat / Godavari' : 'Kovvur'}>
              {list.filter((z) => z.aoi === a).sort((x, y) => (x.type === 'ghat' ? 0 : 1) - (y.type === 'ghat' ? 0 : 1) || x.name.localeCompare(y.name))
                .map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
            </optgroup>)}
          </select>
          <span className="seg" title="Look back">{[30, 60, 120].map((m) => <button key={m} className={past === m ? 'on' : ''} onClick={() => setPast(m)}>−{m} min</button>)}</span>
          <span className="seg" title="Look ahead">{[15, 30, 60].map((m) => <button key={m} className={ahead === m ? 'on' : ''} onClick={() => setAhead(m)}>+{m} min</button>)}</span>
        </>} />
      {d && <>
        <div className="kpis">
          <Kpi label="Density now" value={`${d.current.density}`} sub={<>people / m² · <b style={{ color: CLS_COL[d.current.cls] }}>{d.current.cls}</b></>} color={CLS_COL[d.current.cls]} />
          <Kpi label="Capacity used now" value={`${Math.round(d.current.pct)} %`} sub={`${n_(d.current.people)} of ${n_(d.capacity)} people`} color={d.current.pct >= 100 ? 'var(--critical)' : d.current.pct >= 90 ? '#e67e22' : undefined} />
          <Kpi label={`Change in last ${past} min`} value={`${d.change_past?.people >= 0 ? '+' : ''}${n_(d.change_past?.people)}`} sub={`${d.change_past?.density >= 0 ? '+' : ''}${d.change_past?.density} people / m²`} />
          <Kpi label={`In ${ahead} min (estimate)`} value={`${d.end.p50}`} sub={<>people / m² · {d.end.p10}–{d.end.p90} · <b style={{ color: CLS_COL[d.end.cls] }}>{d.end.cls}</b></>} color={CLS_COL[d.end.cls]} />
          <Kpi label={`Capacity in ${ahead} min`} value={`${Math.round(d.end.pct)} %`} sub={`${n_(d.end.people)} people · high case ${Math.round(d.peak.pct)} %`} color={d.end.pct >= 100 ? 'var(--critical)' : d.end.pct >= 90 ? '#e67e22' : undefined} />
          <Kpi label="Reaches High / Critical" value={d.time_to_high_min == null && d.time_to_critical_min == null ? 'Not expected' : `${fmtMin(d.time_to_high_min)} / ${fmtMin(d.time_to_critical_min)}`} sub={`within the next ${ahead} min`} color={d.time_to_critical_min != null ? 'var(--critical)' : d.time_to_high_min != null ? '#e67e22' : undefined} />
        </div>
        <div className="split" style={{ gridTemplateColumns: 'minmax(0, 2fr) minmax(0, 3fr)', marginBottom: 12, alignItems: 'stretch' }}>
        <Card title="Map" flush right={<span className="muted" style={{ fontSize: 12 }}>{(d.cameras || []).filter((c) => c.live).length} / {(d.cameras || []).length} cameras live</span>}>
          <TwinMap center={fly.center} zoom={fly.zoom} flyTo={fly} layers={mapLayers} style={{ minHeight: 360, height: '100%' }}>
            <div className="map-overlay bl legend">
              {['Normal', 'Moderate', 'High', 'Critical'].map((k) => <div className="item" key={k}><span className="sw" style={{ background: CLS_COLOR[k] }} />{k}</div>)}
              <div className="item"><span className="sw" style={{ background: '#00b8d9', borderRadius: 6 }} />Camera</div>
            </div>
          </TwinMap>
        </Card>
        <Card title={`${d.name} · last ${past} min → next ${ahead} min`} right={<span className="seg">{METRICS.map(([k, l]) => <button key={k} className={metric === k ? 'on' : ''} onClick={() => setMetric(k)}>{l}</button>)}</span>}>
          <LineChart height={280} vline={0} series={view.series} hlines={view.hl} yFormat={yFmt}
            xFormat={(m) => { const [h, mi] = d.now.slice(11, 16).split(':').map(Number); const t = (((h * 60 + mi + Math.round(m)) % 1440) + 1440) % 1440; return `${String(Math.floor(t / 60)).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}` }} />
          <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>{unit} · capacity {n_(d.capacity)} people · {n_(d.area_m2)} m²{d.current.low_confidence ? ' · low camera coverage' : ''}</div>
        </Card>
        </div>
        <div className="split" style={{ gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', marginTop: 12 }}>
          <Card title={`Next ${ahead} min · every 5 min`} flush>
            <Table rows={d.ahead} rowKey={(r) => r.min} cols={[
              { h: 'Time', k: 't', r: (r) => <span className="mono">{hhmm(r.time)}{r.min ? <span className="muted"> +{r.min}</span> : <span className="muted"> now</span>}</span> },
              { h: 'Density', k: 'd', r: (r) => <><b>{r.p50}</b><span className="muted"> {r.p10}–{r.p90}</span></> },
              { h: 'People', k: 'p', r: (r) => n_(r.people) },
              { h: 'Capacity', k: 'c', r: (r) => <b style={{ color: r.pct >= 100 ? 'var(--critical)' : r.pct >= 90 ? '#e67e22' : undefined }}>{Math.round(r.pct)} %</b> },
              { h: 'Status', k: 's', r: (r) => <Badge v={BADGE[r.cls]}>{r.cls}</Badge> }]} />
          </Card>
          <Card title={`Last ${past} min · every 5 min`} flush>
            <Table rows={d.past.filter((h, i, a) => i === a.length - 1 || Math.round(h.min) % 5 === 0 && Math.round(h.min) !== Math.round(a[i + 1]?.min)).slice(-13).reverse()} rowKey={(r) => r.time} empty="Collecting" cols={[
              { h: 'Time', k: 't', r: (r) => <span className="mono">{hhmm(r.time)}<span className="muted"> {Math.min(-1, Math.round(r.min))}</span></span> },
              { h: 'Density', k: 'd', r: (r) => <b>{r.density}</b> },
              { h: 'People', k: 'p', r: (r) => n_(r.people) },
              { h: 'Capacity', k: 'c', r: (r) => <b style={{ color: r.pct >= 100 ? 'var(--critical)' : r.pct >= 90 ? '#e67e22' : undefined }}>{Math.round(r.pct)} %</b> },
              { h: 'Status', k: 's', r: (r) => <Badge v={BADGE[r.cls] || 'OK'}>{r.cls}</Badge> }]} />
          </Card>
        </div>
      </>}
    </div>
  )
}
