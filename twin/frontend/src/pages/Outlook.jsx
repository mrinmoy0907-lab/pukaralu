import React, { useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Kpi, LineChart, PageHead, Table } from '../components/ui'
import { AOI, baseLayers, CLS_COLOR } from '../mapstyle'
import { DayJump } from '../components/SimControl'

const COLORS = ['#e74c3c', '#e67e22', '#9b59b6', '#3498db', '#16a085']
const mins = (m) => (m == null ? '—' : m === 0 ? 'now' : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}`)

export default function Outlook() {
  const { layers: L, state } = useLive()
  const [aoi, setAoi] = useState('AOI-1')
  const d = useAsync(() => api.get(`/api/outlook?aoi=${aoi}`), [aoi], 30000)
  const x = d.data
  const rows = x?.zones || []
  // offsets are relative to when the outlook was made (not the browser's clock)
  const clock = (offMin) => { const base = x?.made || state?.t; if (!base || offMin == null) return ''; return new Date(new Date(base).getTime() + offMin * 60000 + 19800000).toISOString().slice(11, 16) }
  const worst = rows.filter((r) => ['High', 'Critical'].includes(r.sim_peak_cls) || (r.time_to_high_min != null))
  const crit = rows.filter((r) => r.sim_peak_cls === 'Critical' || r.time_to_critical_min != null)

  const layers = useMemo(() => {
    if (!L || !x) return []
    const by = Object.fromEntries(rows.map((r) => [r.zone_id, r]))
    const z = { type: 'FeatureCollection', features: L.zones.features.filter((f) => by[f.properties.id]).map((f) => ({ ...f, properties: { ...f.properties, pk: by[f.properties.id].sim_peak, pc: by[f.properties.id].sim_peak_cls || 'Normal', pt: by[f.properties.id].sim_peak_in_min } })) }
    return [...baseLayers(L), { id: 'opk', type: 'fill', data: z, paint: { 'fill-color': ['match', ['get', 'pc'], 'Moderate', CLS_COLOR.Moderate, 'High', CLS_COLOR.High, 'Critical', CLS_COLOR.Critical, CLS_COLOR.Normal], 'fill-opacity': 0.45 },
      tooltip: (p) => `<b>${p.name}</b><br>peak in the next 2 h: <b>${p.pk} p/m² (${p.pc})</b> in ${p.pt} min` },
      { id: 'opkl', type: 'line', data: z, paint: { 'line-color': '#334', 'line-width': 0.8 } }]
  }, [L, x])

  const top = rows.slice(0, 5)
  const now = state?.tsec || 0
  const series = top.map((r, i) => ({ name: r.name, color: COLORS[i], dash: true, points: [[now, r.now], ...[30, 60, 90, 120].filter((h) => r.simulated?.[h] != null).map((h) => [now + h * 60, r.simulated[h]])] }))
  const q = x?.queue
  return (
    <div className="page">
      <PageHead title="Next 2 hours" tag="forecast + simulation"
        desc="P-07 / UC-05 · For every zone: the forecast (+30 min to +2 h, with range) and a simulation of the next 2 hours started from the live densities with today's gates, diversions, holding areas and the ritual calendar. Where the two agree, act early; where they differ, watch the zone. Advice only – actions still need approval."
        actions={<div className="seg">{['AOI-1', 'AOI-2'].map((a) => <button key={a} className={aoi === a ? 'on' : ''} onClick={() => setAoi(a)}>{a === 'AOI-1' ? 'Pushkar Ghat' : 'Kovvur'}</button>)}</div>} />
      <div className="card" style={{ padding: '8px 12px', marginBottom: 10 }}><DayJump compact /></div>
      <div className="kpis">
        <Kpi label="Zones reaching High / Critical in 2 h" value={worst.length} color={worst.length ? 'var(--high)' : undefined} sub={`${rows.length} zones`} />
        <Kpi label="Of those Critical" value={crit.length} color={crit.length ? 'var(--critical)' : undefined} sub="forecast or simulation" />
        <Kpi label="Worst zone" value={rows[0]?.name || '—'} sub={rows[0] ? `${rows[0].sim_peak} p/m² at ${clock(rows[0].sim_peak_in_min)}` : ''} />
        <Kpi label="Calendar events ahead" value={(x?.calendar || []).filter((e) => e.in_min >= 0).length} sub={(x?.calendar || []).filter((e) => e.in_min >= 0).map((e) => `${clock(e.in_min)} ${e.name.split('—')[0]}`).join(' · ') || 'none in 3 h'} />
        {q && <Kpi label="Darshan queue – next 2 h" value={q.peak_outside ? `${q.peak_outside} outside` : q.lanes_full_in_min ? `full in ${mins(q.lanes_full_in_min)}` : 'OK'} color={q.peak_outside ? 'var(--critical)' : undefined}
          sub={`longest wait ≈${q.peak_wait_min} min at ${clock(q.peak_wait_in_min)} · ${q.assumes}`} />}
      </div>
      <div className="split">
        <div className="col">
          <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom} flyTo={{ ...AOI[aoi] }} layers={layers} style={{ minHeight: 380 }}>
            <div className="map-overlay bl legend"><b style={{ fontSize: 11 }}>Peak in the next 2 h</b>
              {Object.entries(CLS_COLOR).map(([k, c]) => <div className="item" key={k}><span className="sw" style={{ background: c }} />{k}</div>)}</div>
          </TwinMap>
          <Card title="Zones – forecast vs simulation" flush>
            <Table rows={rows} rowKey={(r) => r.zone_id} cols={[
              { h: 'Zone', r: (r) => <><b>{r.name}</b>{r.events?.length > 0 && <div><Badge v="Medium">calendar</Badge> <span className="muted" style={{ fontSize: 11 }}>{r.events.map((e) => `${e.name.split('—')[0]} ${e.in_min >= 0 ? 'in ' + e.in_min + ' min' : 'now'}`).join(', ')}</span></div>}</> },
              { h: 'Now', r: (r) => <>{r.now} <Badge v={r.cls} /></> },
              { h: 'Forecast +1 h / +2 h', r: (r) => <>{r.forecast?.[60] ?? '—'} / <b>{r.forecast?.[120] ?? '—'}</b> <span className="muted" style={{ fontSize: 11 }}>({r.forecast_range_120?.[0]}–{r.forecast_range_120?.[1]})</span></> },
              { h: 'Simulated +1 h / +2 h', r: (r) => <>{r.simulated?.[60] ?? '—'} / <b>{r.simulated?.[120] ?? '—'}</b></> },
              { h: '2 h peak', r: (r) => <><b style={{ color: r.sim_peak_cls !== 'Normal' ? CLS_COLOR[r.sim_peak_cls] : undefined }}>{r.sim_peak}</b> at {clock(r.sim_peak_in_min)}</> },
              { h: 'High in', r: (r) => <>{mins(r.time_to_high_min)} <span className="muted">/ {mins(r.sim_time_to_high_min)}</span></> },
              { h: 'Critical in', r: (r) => <b style={{ color: r.time_to_critical_min != null || r.sim_time_to_critical_min != null ? 'var(--critical)' : undefined }}>{mins(r.time_to_critical_min)} <span className="muted" style={{ fontWeight: 400 }}>/ {mins(r.sim_time_to_critical_min)}</span></b> }]} />
            <div className="hint" style={{ padding: '6px 12px' }}>"High in" / "Critical in": forecast / simulation. {rows[0]?.engine}</div>
          </Card>
        </div>
        <div className="col">
          <Card title="Top 5 zones – simulated next 2 h (p/m²)">
            {series.length > 0 && <LineChart height={220} series={series} xFormat={(t) => clock(Math.round((t - now) / 60))} />}
          </Card>
          {q && <Card title="Darshan queue – next 2 h">
            <LineChart height={170} xFormat={(t) => clock(t)} series={[
              { name: 'Wait for a new arrival (min)', color: '#e67e22', points: q.points.map((p) => [p.min, p.wait_min]) },
              { name: 'Arrivals / min', color: '#3498db', dash: true, points: q.points.map((p) => [p.min, p.arrivals_pm]) }]} />
            <div className="hint">Planned arrival curve × darshan slot bookings, with today's settings ({q.assumes}). Lanes full {q.lanes_full_in_min != null ? `in ${mins(q.lanes_full_in_min)}` : 'not expected'}{q.peak_outside ? ` · up to ${q.peak_outside} people outside the entry at ${clock(q.peak_outside_in_min)}` : ''}.</div>
          </Card>}
          <Card title="How to read this">
            <div className="hint">The <b>forecast</b> learns from history (simulation runs until trial data exists) and gives a range; the <b>simulation</b> plays the crowd model forward from what the cameras see now, including procession times and any diversion already in place. To compare actions over 1–2 h for a zone in alert, open the alert and choose <b>Simulate ▸ 2 hours</b>.</div>
          </Card>
        </div>
      </div>
    </div>
  )
}
