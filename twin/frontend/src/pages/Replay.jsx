import Icon from '../components/Icon'
import React, { useEffect, useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, PageHead, Table } from '../components/ui'
import { AOI, baseLayers, CLS_COLOR, fmtTime } from '../mapstyle'

export default function Replay() {
  const { layers: L, toast } = useLive()
  const rg = useAsync(() => api.get('/api/replay/range'), [])
  const [area, setArea] = useState('AOI-1')
  const [data, setData] = useState(null)
  const [i, setI] = useState(0)
  const [play, setPlay] = useState(false)
  const [alert, setAlert] = useState(null)
  const [step, setStep] = useState(60)
  const r = rg.data
  const load = async () => {
    if (!r) return
    try { const d = await api.get(`/api/replay/frames?t0=${r.t0}&t1=${r.t1}&step=${step}&area=${area}`); setData(d); setI(0) } catch (e) { toast(e.message, 'danger') }
  }
  useEffect(() => { load() }, [r, area, step])
  useEffect(() => { if (!play || !data) return; const id = setInterval(() => setI((x) => (x + 1) % data.frames.length), 250); return () => clearInterval(id) }, [play, data])
  const dept = useAsync(() => r ? api.get(`/api/replay/departments?t0=${r.t0}&t1=${r.t1}`) : Promise.resolve([]), [r])
  const peaks = useAsync(() => r ? api.get(`/api/replay/peaks?t0=${r.t0}&t1=${r.t1}`) : Promise.resolve([]), [r])
  const frame = data?.frames[i]
  const layers = useMemo(() => {
    if (!L || !frame) return []
    const zd = { ...L.zones, features: L.zones.features.filter((f) => frame.zones[f.properties.id]).map((f) => ({ ...f, properties: { ...f.properties, ...frame.zones[f.properties.id] } })) }
    return [...baseLayers(L), { id: 'rz', type: 'fill', data: zd, paint: { 'fill-color': ['match', ['get', 'cls'], 'Normal', CLS_COLOR.Normal, 'Moderate', CLS_COLOR.Moderate, 'High', CLS_COLOR.High, 'Critical', CLS_COLOR.Critical, '#7f8c8d'], 'fill-opacity': 0.5 },
      tooltip: (p) => `<b>${p.name}</b><br>${p.d} p/m² · ${p.cls}<br>risk ${p.r}` }]
  }, [L, frame])
  const t0 = data?.frames[0]?.tsec, t1 = data?.frames.at(-1)?.tsec
  const jump = async (inc) => {
    const idx = data.frames.findIndex((f) => f.tsec >= inc.tsec)
    setI(Math.max(0, idx)); setPlay(false)
    try { setAlert(await api.get(`/api/replay/alert/${inc.ref}`)) } catch {}
  }
  return (
    <div className="page">
      <PageHead title="Event replay & debrief" desc="UC-14 · Time-aware replay of zone density, class and risk with incident marks; department response statistics (median acknowledge / resolve, % within SLA); export the debrief PDF."
        actions={r && <button className="primary" onClick={() => api.download(`/api/replay/report.pdf?t0=${r.t0}&t1=${r.t1}&area=${area}`, 'pushkaralu_debrief.pdf')}><Icon name="download" size={14} />Export PDF</button>} />
      <div className="row">
        {['AOI-1', 'AOI-2', 'ALL'].map((a) => <button key={a} className={area === a ? 'primary' : ''} onClick={() => setArea(a)}>{a}</button>)}
        <select value={step} onChange={(e) => setStep(Number(e.target.value))}><option value={30}>30 s frames</option><option value={60}>1 min frames</option><option value={300}>5 min frames</option></select>
        <button onClick={load}>↻ Reload to now</button>
      </div>
      <div className="split">
        <TwinMap center={AOI[area === 'AOI-2' ? 'AOI-2' : 'AOI-1'].center} zoom={area === 'AOI-2' ? 16.8 : 15.6} flyTo={AOI[area === 'AOI-2' ? 'AOI-2' : 'AOI-1']} layers={layers} style={{ minHeight: 440 }}>
          {frame && <div className="map-overlay tl mono" style={{ fontSize: 16 }}>{frame.time.slice(11, 19)}</div>}
        </TwinMap>
        <Card title="Incidents in period">
          <div className="scroll" style={{ maxHeight: 400 }}>
            {(data?.incidents || []).map((x, k) => <div key={k} className="aitem" style={{ marginBottom: 4 }} onClick={() => jump(x)}><div className="title" style={{ fontSize: 12.5 }}>{x.text}</div><div className="meta"><span className="mono">{x.time.slice(11, 19)}</span>{x.ref}</div></div>)}
          </div>
        </Card>
      </div>
      {data && data.frames.length > 0 && <Card>
        <div className="row"><button className="sm" onClick={() => setPlay(!play)}>{play ? <><Icon name="pause" size={14} />Pause</> : <><Icon name="play" size={14} />Play</>}</button>
          <div className="grow" style={{ position: 'relative', height: 30 }}>
            <input type="range" min="0" max={data.frames.length - 1} value={i} onChange={(e) => setI(Number(e.target.value))} style={{ width: '100%' }} />
            {data.incidents.map((x, k) => <span key={k} title={x.text} onClick={() => jump(x)} style={{ position: 'absolute', top: 20, left: `${((x.tsec - t0) / Math.max(t1 - t0, 1)) * 100}%`, width: 4, height: 10, background: 'var(--critical)', cursor: 'pointer', borderRadius: 2 }} />)}
          </div>
          <span className="mono">{frame?.time.slice(11, 16)}</span></div>
        <div className="muted" style={{ fontSize: 11.5 }}>● incidents</div>
      </Card>}
      {alert && <Card title={`History – ${alert.alert.id}: ${alert.alert.title}`} right={<button className="sm" aria-label="Close" onClick={() => setAlert(null)}><Icon name="close" size={14} /></button>}>
        <div className="timeline">{alert.history.map((h, k) => <div className="ev" key={k}><span className="when">{h.time.slice(11, 19)}</span> <b>{h.action}</b> – {h.text} <span className="muted">({h.user})</span></div>)}</div></Card>}
      <div className="grid g2">
        <Card title="Department response" flush><Table rows={dept.data || []} rowKey={(d) => d.dept} cols={[{ h: 'Department', k: 'dept' }, { h: 'Alerts', k: 'alerts' }, { h: 'Closed', k: 'closed' },
          { h: 'Median ack', r: (d) => d.median_ack_min != null ? `${d.median_ack_min} min` : '—' }, { h: 'Median resolve', r: (d) => d.median_resolve_min != null ? `${d.median_resolve_min} min` : '—' },
          { h: '% in SLA', r: (d) => d.pct_within_sla != null ? `${d.pct_within_sla}%` : '—' }]} /></Card>
        <Card title="Peaks & bottlenecks" flush><Table maxHeight={300} rows={peaks.data || []} rowKey={(p) => p.zone_id} cols={[{ h: 'Zone', k: 'name' }, { h: 'Peak', r: (p) => <><b>{p.peak_density}</b> <Badge v={p.class} /></> }, { h: 'At', r: (p) => fmtTime(p.at) }, { h: 'Min High+', k: 'minutes_high' }]} /></Card>
      </div>
    </div>
  )
}
