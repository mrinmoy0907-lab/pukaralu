import React, { useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Bar, Card, Kpi, LineChart, PageHead, Table } from '../components/ui'
import { AOI, baseLayers, RISK_COLOR, riskExpr } from '../mapstyle'

export default function Risk() {
  const { layers: L, toast, state } = useLive()
  const [sel, setSel] = useState('Z-PG')
  const [aoi, setAoi] = useState('AOI-1')
  const r = useAsync(() => api.get('/api/risk'), [], 6000)
  const z = useAsync(() => api.get(`/api/risk/${sel}`), [sel], 6000)
  const scores = useMemo(() => Object.fromEntries((r.data?.zones || []).map((x) => [x.zone_id, x])), [r.data])
  const layers = useMemo(() => {
    if (!L) return []
    const data = { ...L.zones, features: L.zones.features.map((f) => ({ ...f, properties: { ...f.properties, score: scores[f.properties.id]?.score || 0, color: scores[f.properties.id]?.color || 'Green' } })) }
    return [...baseLayers(L, { threeD: true }),
      { id: 'risk', type: 'fill-extrusion', data, paint: { 'fill-extrusion-color': riskExpr('color'), 'fill-extrusion-height': ['*', ['get', 'score'], 1.2], 'fill-extrusion-opacity': 0.75 },
        onClick: (f) => setSel(f.properties.id), tooltip: (p) => `<b>${p.name}</b><br>risk ${p.score} (${p.color})` }]
  }, [L, scores])
  const k = r.data?.kpi
  const d = z.data
  return (
    <div className="page">
      <PageHead title="Commissioner's Zone Risk Dashboard" desc="UC-11 · Risk = Σ weight × factor score (density, trend, traffic, weather, river, incidents, facility load). Weights set in Users & Settings (equal until GPMA sets them). Click a zone for reasons and actions." />
      {k && <div className="kpis">
        <Kpi label="People in AOIs" value={k.people_in_aoi.toLocaleString('en-IN')} />
        <Kpi label="Red / Orange / Amber" value={`${k.red_zones} / ${k.orange_zones} / ${k.amber_zones}`} color={k.red_zones ? 'var(--critical)' : undefined} />
        <Kpi label="Open alerts" value={k.open_alerts} sub={`${k.critical_alerts} critical`} />
        <Kpi label="Teams deployed" value={`${k.teams_busy}/${k.teams_total}`} />
        <Kpi label="River level" value={`${k.river_level.toFixed(2)} m`} sub={`${k.weather.temp_c}°C · rain ${k.weather.rain_mmh} mm/h`} />
        <Kpi label="Integration health" value={`${k.integration_health}%`} sub="target ≥ 99%" />
      </div>}
      <div className="split">
        <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom - 0.4} pitch={50} layers={layers} flyTo={{ ...AOI[aoi] }} style={{ minHeight: 480 }}>
          <div className="map-overlay tl row">{['AOI-1', 'AOI-2'].map((a) => <button key={a} className={'sm ' + (aoi === a ? 'primary' : '')} onClick={() => setAoi(a)}>{a}</button>)}</div>
          <div className="map-overlay bl legend">{Object.entries(RISK_COLOR).map(([n, c]) => <div className="item" key={n}><span className="sw" style={{ background: c }} />{n} {{ Red: '75–100', Orange: '60–74', Amber: '40–59', Green: '0–39' }[n]}</div>)}</div>
        </TwinMap>
        {d && <Card title={d.name} right={<><Badge v={d.color} /> <b style={{ fontSize: 20 }}>{d.score}</b></>}>
          <h3>Why (factor contribution)</h3>
          {d.factors.map((f) => (
            <div key={f.factor} style={{ marginBottom: 6 }}>
              <div className="row" style={{ fontSize: 12.5 }}><span style={{ textTransform: 'capitalize' }}>{f.factor}</span><span className="muted">score {f.score} × {f.weight_pct}%</span><b className="right">{f.contribution}</b></div>
              <Bar pct={f.score} color={f.score >= 75 ? 'var(--critical)' : f.score >= 40 ? 'var(--accent)' : 'var(--ok)'} />
            </div>
          ))}
          <h3 style={{ marginTop: 10 }}>Suggested action</h3>
          <div className="row"><span>{d.suggested_action}</span><button className="primary right" onClick={async () => { try { const t = await api.post(`/api/risk/${sel}/assign`); toast(`Task ${t.id} → ${t.dept}${t.team_id ? ' / ' + t.team_id : ''}`, 'ok'); z.reload() } catch (e) { toast(e.message, 'danger') } }}>Assign to owner dept</button></div>
          <h3 style={{ marginTop: 10 }}>Trend (last hour)</h3>
          <LineChart height={110} series={[{ name: 'Risk', color: '#f39c12', points: d.trend.map((x) => [x[0], x[1]]) }, { name: 'Density×20', color: '#4dabf7', points: d.trend.map((x) => [x[0], x[2] * 20]) }]} yMax={100} xFormat={(t) => state ? new Date(new Date(state.t).getTime() - (state.tsec - t) * 1000 + 19800000).toISOString().slice(11, 16) : t} />
          <h3>Who is acting</h3>
          {d.actions.length + d.tasks.length === 0 && <div className="muted">No open alerts or tasks in this zone.</div>}
          {d.actions.map((a) => <div key={a.id} style={{ fontSize: 12.5 }}><Badge v={a.severity} /> {a.title} – <Badge v={a.status} /></div>)}
          {d.tasks.map((t) => <div key={t.id} style={{ fontSize: 12.5 }}>‍{t.title} – {t.team_id || 'unassigned'} <Badge v={t.status} /></div>)}
        </Card>}
      </div>
      <Card flush><Table rows={r.data?.zones || []} rowKey={(x) => x.zone_id} selected={sel} onRow={(x) => setSel(x.zone_id)} cols={[
        { h: 'Zone', r: (x) => <><b>{x.name}</b> <span className="muted">{x.aoi}</span>{x.low_confidence && <> <Badge v="LowConf" title="Camera coverage below the 50 % floor">low confidence {x.coverage}%</Badge></>}</> }, { h: 'Risk', r: (x) => <div style={{ width: 160 }}><div className="row"><b>{x.score}</b><Badge v={x.color} /></div><Bar pct={x.score} color={RISK_COLOR[x.color]} /></div> },
        { h: 'Density', r: (x) => <>{x.density} <Badge v={x.cls} /></> }, { h: 'Trend', r: (x) => `${x.trend10 > 0 ? '+' : ''}${x.trend10}%` },
        { h: 'Alerts', k: 'open_alerts' }, { h: 'Tasks', k: 'open_tasks' }, { h: 'Owner', k: 'owner_dept' },
      ]} /></Card>
    </div>
  )
}
