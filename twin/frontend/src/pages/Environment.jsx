import Icon from '../components/Icon'
import React, { useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api } from '../api'
import { useAsync, useLive } from '../store'
import { Card, LineChart, PageHead, Table } from '../components/ui'
import { AOI, baseLayers } from '../mapstyle'

const COLORS = ['#4dabf7', '#f39c12', '#2ecc71', '#e74c3c', '#9b59b6', '#00d2d3']

export default function Environment() {
  const { layers: L } = useLive()
  const [theme, setTheme] = useState('water_quality')
  const [metric, setMetric] = useState(null)
  const [sel, setSel] = useState([])
  const [aoi, setAoi] = useState('AOI-1')
  const d = useAsync(() => api.get(`/api/env?theme=${theme}${metric ? `&metric=${metric}` : ''}`), [theme, metric])
  const x = d.data
  const byId = Object.fromEntries((x?.zones || []).map((z) => [z.zone_id, z]))
  const vals = (x?.zones || []).map((z) => z.mean)
  const lo = Math.min(...vals, 0), hi = Math.max(...vals, 1)
  const layers = useMemo(() => L && x ? [...baseLayers(L), { id: 'env', type: 'fill', data: { ...L.zones, features: L.zones.features.filter((f) => byId[f.properties.id]).map((f) => ({ ...f, properties: { ...f.properties, v: byId[f.properties.id].mean } })) },
    paint: { 'fill-color': ['interpolate', ['linear'], ['get', 'v'], lo, '#1a9850', (lo + hi) / 2, '#fee08b', hi, '#d73027'], 'fill-opacity': 0.65 }, onClick: (f) => setSel((s) => s.includes(f.properties.id) ? s.filter((y) => y !== f.properties.id) : [...s.slice(-4), f.properties.id]),
    tooltip: (p) => `<b>${p.name}</b><br>${x.metric}: ${p.v}` }] : [], [L, x])
  const series = sel.filter((z) => byId[z]).map((z, i) => ({ name: byId[z].name, color: COLORS[i % COLORS.length], points: byId[z].series.map(([dt, v]) => [new Date(dt).getTime(), v]) }))
  return (
    <div className="page">
      <PageHead title="Environmental & utilisation analysis" tag="sample data"
        desc="UC-17 · Water quality, sanitation, waste and resource use by zone: thematic map (zonal mean), trend per zone and comparison; export CSV or PDF report. Click zones to compare."
        actions={<><button onClick={() => api.download(`/api/env/export?theme=${theme}&fmt=csv`, `pushkaralu_${theme}.csv`)}><Icon name="download" size={14} />CSV</button><button className="primary" onClick={() => api.download(`/api/env/export?theme=${theme}&fmt=pdf`, `pushkaralu_${theme}.pdf`)}><Icon name="download" size={14} />PDF report</button></>} />
      <div className="row">
        {(x?.themes || ['water_quality', 'sanitation', 'waste', 'resource_use']).map((t) => <button key={t} className={theme === t ? 'primary' : ''} onClick={() => { setTheme(t); setMetric(null) }}>{t.replace('_', ' ')}</button>)}
        <select value={x?.metric || ''} onChange={(e) => setMetric(e.target.value)}>{(x?.metrics || []).map((m) => <option key={m}>{m}</option>)}</select>
        {['AOI-1', 'AOI-2'].map((a) => <button key={a} className={'sm ' + (aoi === a ? 'primary' : '')} onClick={() => setAoi(a)}>{a}</button>)}
        {x && <span className="muted">{x.dates[0]} → {x.dates[1]}</span>}
      </div>
      <div className="split">
        <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom - 0.5} flyTo={AOI[aoi]} layers={layers} style={{ minHeight: 420 }}>
          <div className="map-overlay bl legend"><b style={{ fontSize: 11 }}>{x?.metric}</b><div className="item"><span className="sw" style={{ background: '#1a9850' }} />{lo.toFixed(1)}</div><div className="item"><span className="sw" style={{ background: '#d73027' }} />{hi.toFixed(1)}</div></div>
        </TwinMap>
        <Card title="Zones" flush><Table maxHeight={420} rows={x?.zones || []} rowKey={(z) => z.zone_id} onRow={(z) => setSel((s) => s.includes(z.zone_id) ? s.filter((y) => y !== z.zone_id) : [...s.slice(-4), z.zone_id])} cols={[
          { h: 'Zone', r: (z) => <>{sel.includes(z.zone_id) && '● '}{z.name}</> }, { h: 'Mean', k: 'mean' }, { h: 'Max', k: 'max' }, { h: 'Trend', r: (z) => <span style={{ color: z.trend_pct > 5 ? 'var(--critical)' : z.trend_pct < -5 ? 'var(--ok)' : undefined }}>{z.trend}</span> }]} /></Card>
      </div>
      <Card title={sel.length ? 'Trend comparison' : 'Trend comparison – click zones on the map or table'}>
        {series.length > 0 && <LineChart height={200} series={series} xFormat={(t) => new Date(t).toISOString().slice(5, 10)} />}
      </Card>
    </div>
  )
}
