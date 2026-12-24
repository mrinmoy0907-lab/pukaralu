import React, { useState } from 'react'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Kpi, LineChart, PageHead, Table, Tabs } from '../components/ui'

export default function Forecast() {
  const { toast } = useLive()
  const role = auth.user.role
  const a = useAsync(() => api.get('/api/forecast_admin/accuracy'), [], 10000)
  const all = useAsync(() => api.get('/api/forecast'), [], 10000)
  const [eng, setEng] = useState('model')
  const x = a.data
  const g = x?.gate
  const acc = x?.by_engine?.[eng]
  const rec = acc?.['30']?.recent || []
  const byZone = {}
  rec.forEach((e) => { (byZone[e.zone_id] = byZone[e.zone_id] || []).push(e) })
  const z = byZone['Z-PG'] ? 'Z-PG' : Object.keys(byZone)[0]
  const gate = async (body, msg) => { try { await api.post('/api/forecast_admin/gate', body); toast(msg, 'ok'); a.reload(); all.reload() } catch (e) { toast(e.message, 'danger') } }
  return (
    <div className="page">
      <PageHead title="Crowd forecast service & accuracy" desc="P-07 · +30 / +60 / +90 / +120 min forecast per zone with p10–p90 range and time-to-critical, refreshed every 5 min. Inputs include the day's arrival curve and the ritual calendar; a 2-hour simulation from the live state runs alongside. The ML model (LightGBM quantile, trained on simulation runs) is shown to operators only after it passes the validation gate on trial days; until then operators see a labelled projection along the day's arrival curve and calendar. Both are scored against actuals in parallel. Forecasts are advice only."
        actions={role === 'R8' && <button onClick={async () => { try { const r = await api.post('/api/forecast_admin/retrain', { include_live: true }); toast(`Retrained on ${r.train_rows} rows (${r.live_rows} live)`, 'ok'); a.reload() } catch (e) { toast(e.message, 'danger') } }}>Recalibrate with live data</button>} />
      {g && <Card title="Validation gate" right={g.passed ? <Badge v="Approved">Passed – model live</Badge> : <span className="fallback">Trend projection shown – model in validation</span>}>
        <div className="row" style={{ fontSize: 13 }}>
          <span>Limit: MAE +30 ≤ <b>{g.max_mae}</b> p/m² on ≥ <b>{g.min_samples}</b> samples</span>
          <span>Model: MAE <b>{g.model_mae_30 ?? '—'}</b> (n={g.model_n_30})</span>
          <span>Trend: MAE <b>{g.trend_mae_30 ?? '—'}</b></span>
          <Badge v={g.eligible ? 'OK' : 'Medium'}>{g.eligible ? 'eligible' : 'not yet eligible'}</Badge>
          {g.passed && <span className="muted">approved by {g.approved_by} at {g.passed_at?.slice(11, 16)}</span>}
        </div>
        <div className="muted" style={{ fontSize: 11.5, marginTop: 4 }}>{g.rule}</div>
        {role === 'R8' && <div className="row" style={{ marginTop: 8 }}>
          {!g.passed && <button className="primary" disabled={!g.eligible} onClick={() => gate({ action: 'approve' }, 'Gate passed – operators now see the model')}>Approve model (R8)</button>}
          {!g.passed && !g.eligible && <button className="ghost" onClick={() => { if (confirm('Approve without meeting the limit? This is logged.')) gate({ action: 'approve', force: true }, 'Gate forced open (logged)') }}>Force (demo, logged)</button>}
          {g.passed && <button onClick={() => gate({ action: 'reset' }, 'Gate reset – trend projection shown')}>Reset gate</button>}
        </div>}
      </Card>}
      <Tabs value={eng} onChange={setEng} tabs={[{ id: 'model', label: 'ML model (shadow until gate)' }, { id: 'trend', label: 'Trend projection' }]} />
      {x && acc && <div className="kpis">
        <Kpi label="Engine" value={eng === 'model' ? x.engine.split(' ')[0] : 'Trend'} sub={eng === 'model' ? x.engine : 'linear trend of last 10 min, clipped'} />
        {eng === 'model' && <Kpi label="Training rows" value={x.train_rows.toLocaleString('en-IN')} sub={`${x.train_seconds}s · ${x.trained_at?.slice(11, 16) || ''}`} />}
        {['30', '60', '90', '120'].map((h) => <Kpi key={h} label={`MAE +${h} min`} value={acc[h].mae ?? '—'} sub={`MAPE ${acc[h].mape_pct ?? '—'}% · n=${acc[h].n}`} />)}
      </div>}
      {z ? <Card title={`Forecast (+30) vs actual – ${z}`}><LineChart series={[{ name: 'Forecast +30', color: '#f39c12', points: byZone[z].map((e) => [e.due, e.forecast]), dash: true }, { name: 'Actual', color: '#4dabf7', points: byZone[z].map((e) => [e.due, e.actual]) }]} xFormat={(t) => `t+${Math.round(t / 60)}m`} /></Card>
        : <Card><div className="muted">No scored forecasts yet</div></Card>}
      <Card title="Current forecasts (as operators see them)" flush><Table rows={Object.values(all.data || {})} rowKey={(r) => r.zone_id} cols={[{ h: 'Zone', k: 'zone_id' }, { h: 'Now', k: 'now' },
        ...['30', '60', '90', '120'].map((h) => ({ h: `+${h}`, r: (r) => <>{r.horizons[h].p50} <span className="muted">({r.horizons[h].p10}–{r.horizons[h].p90})</span></> })),
        { h: 'Critical in', r: (r) => r.time_to_critical_min != null ? `${r.time_to_critical_min} min` : '—' }, { h: 'Conf', k: 'confidence' },
        { h: 'Engine', r: (r) => <>{r.fallback ? <span className="fallback">trend</span> : 'model'}{r.low_confidence && <Badge v="LowConf">LC</Badge>}</> }]} /></Card>
    </div>
  )
}
