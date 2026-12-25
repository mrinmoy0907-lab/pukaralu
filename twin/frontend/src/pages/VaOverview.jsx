import React, { useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, Kpi, LineChart, PageHead, Table } from '../components/ui'
import { AOI, baseLayers, zonesLive, zoneFill, fc, pt } from '../mapstyle'

export const SYS = [['sim', 'Simulated', '#9b59b6'], ['local', 'Local models', '#2f80ed'], ['pro', 'Pro model', '#f39c12']]
const SYS_NAME = Object.fromEntries(SYS.map(([k, n]) => [k, n]))
const SYS_COL = Object.fromEntries(SYS.map(([k, , c]) => [k, c]))
const WIN = [[15, '15 min'], [60, '1 h'], [180, '3 h'], [720, '12 h']]
const ALERT_TYPES = new Set(['weapon', 'women_safety', 'violence', 'fire_smoke', 'intrusion', 'watchlist_match', 'overcrowd'])
const fmt = (n) => (n == null ? '—' : Number(n).toLocaleString('en-IN'))
const hhmm = (t) => (t ? String(t).slice(11, 16) : '')

function SysBar({ by, total, only }) {
  if (!total) return <div className="sysbar" />
  return <div className="sysbar">{SYS.filter(([k]) => !only || k === only).map(([k, , c]) => (by[k] ? <i key={k} style={{ width: `${(100 * by[k]) / total}%`, background: c }} title={`${SYS_NAME[k]}: ${fmt(by[k])}`} /> : null))}</div>
}

export default function VaOverview() {
  const { layers: L, state } = useLive()
  const [min, setMin] = useState(60)
  const [sys, setSys] = useState('all')
  const [an, setAn] = useState('all')
  const [aoi, setAoi] = useState('AOI-1')
  const d = useAsync(() => api.get(`/api/va/overview?minutes=${min}&system=${sys}&analytic=${an}`), [min, sys, an], 5000).data
  const tiles = d?.tiles || []
  const one = sys !== 'all'
  const shownSys = SYS.filter(([k]) => !one || k === sys)
  const sysCards = (d?.systems || SYS.map(([id, name]) => ({ id, name }))).filter((s) => !one || s.id === sys)
  const shownTiles = an === 'all' ? tiles : tiles.filter((t) => t.id === an)
  const tileVal = (t) => (one ? t.by_system?.[sys] || 0 : t.total)

  const layers = useMemo(() => {
    if (!L || !d) return []
    const out = [...baseLayers(L), { id: 'vaz', type: 'fill', data: zonesLive(L, state), paint: zoneFill(0.12) }]
    const cams = d.cameras || []
    if (cams.length) out.push({ id: 'vacam', type: 'circle', data: fc(cams.map((c) => pt(c.lon, c.lat, c))),
      paint: { 'circle-radius': ['interpolate', ['linear'], ['get', 'count'], 0, 5, 200, 11, 1500, 20], 'circle-color': ['match', ['get', 'system'], 'pro', SYS_COL.pro, 'local', SYS_COL.local, SYS_COL.sim],
        'circle-opacity': 0.75, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5 },
      tooltip: (p) => `<b>${p.name}</b><br>${SYS_NAME[p.system]} · ${fmt(p.count)} people · ${p.density}/m²` })
    const ev = (d.events || []).filter((e) => e.lon != null && !['crowd', 'vehicle_count'].includes(e.type))
    if (ev.length) out.push({ id: 'vaev', type: 'circle', data: fc(ev.map((e) => pt(e.lon, e.lat, { ...e, alert: ALERT_TYPES.has(e.type) }))),
      paint: { 'circle-radius': ['case', ['get', 'alert'], 7, 5], 'circle-color': ['match', ['get', 'system'], 'pro', SYS_COL.pro, 'local', SYS_COL.local, SYS_COL.sim],
        'circle-stroke-color': ['case', ['get', 'alert'], '#e74c3c', '#111'], 'circle-stroke-width': 2, 'circle-translate': [8, -8] },
      tooltip: (p) => `<b>${p.name}</b>${p.label ? ' · ' + p.label : ''}<br>${SYS_NAME[p.system]} · ${p.camera_name || p.camera_id || ''}<br>${hhmm(p.time)}` })
    const veh = d.vehicles || []
    if (veh.length) out.push({ id: 'vaveh', type: 'circle', data: fc(veh.filter((v) => v.location).map((v) => pt(v.location[0], v.location[1], v))),
      paint: { 'circle-radius': 6, 'circle-color': '#fff', 'circle-stroke-width': 3, 'circle-stroke-color': ['match', ['get', 'system'], 'pro', SYS_COL.pro, 'local', SYS_COL.local, SYS_COL.sim] },
      tooltip: (p) => `<b>${p.name}</b><br>${SYS_NAME[p.system]} · ${p.per_min} vehicles / min` })
    return out
  }, [L, state, d])

  const trend = useMemo(() => {
    const t = d?.trend || []
    return SYS.filter(([k]) => sys === 'all' || sys === k).map(([k, n, c]) => ({ name: n, color: c, area: true, points: t.map((b, i) => [i, b[k]]) }))
  }, [d, sys])

  return (
    <div className="page">
      <PageHead title="VA Overview" tag={one ? SYS_NAME[sys] : 'all camera analytics'}
        actions={<>
          <select value={sys} onChange={(e) => setSys(e.target.value)} aria-label="System">
            <option value="all">All systems</option>{SYS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}
          </select>
          <select value={an} onChange={(e) => setAn(e.target.value)} aria-label="Analytic">
            <option value="all">All analytics</option>{tiles.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
          <span className="seg">{WIN.map(([m, l]) => <button key={m} className={min === m ? 'on' : ''} onClick={() => setMin(m)}>{l}</button>)}</span>
        </>} />
      <div className="hint" style={{ margin: '0 0 8px' }}>People counted inside the cameras' views. The Overview's pilgrim count is larger: it spreads each zone's measured density over the whole zone, including ground no camera sees.</div>
      <div className="sys-cards" style={one ? { gridTemplateColumns: 'minmax(0, 1fr)' } : undefined}>
        {sysCards.map((s) => (
          <button key={s.id} className={'sys-card' + (sys === s.id ? ' on' : '')} style={{ '--c': SYS_COL[s.id] }} onClick={() => setSys(sys === s.id ? 'all' : s.id)}>
            <div className="sc-head"><span className="dot" style={{ background: SYS_COL[s.id] }} />{s.name}</div>
            <div className="sc-row">
              <div><b>{fmt(s.people)}</b><small>people in view</small></div>
              <div><b>{fmt(s.cameras)}</b><small>cameras</small></div>
              <div><b>{fmt(s.vehicles_pm)}</b><small>vehicles / min</small></div>
              <div><b>{fmt(s.events)}</b><small>events</small></div>
            </div>
          </button>
        ))}
      </div>
      <div className="va-tiles">
        {shownTiles.map((t) => (
          <button key={t.id} className={'va-tile' + (an === t.id ? ' on' : '') + (tileVal(t) && ALERT_TYPES.has(t.id) ? ' hot' : '')} onClick={() => setAn(an === t.id ? 'all' : t.id)}>
            <span className="vt-name">{t.name}</span>
            <b>{fmt(tileVal(t))}</b><small>{t.unit}</small>
            <SysBar by={t.by_system} total={tileVal(t)} only={one ? sys : null} />
          </button>
        ))}
      </div>
      <div className="split" style={{ gridTemplateColumns: 'minmax(0, 3fr) minmax(320px, 2fr)' }}>
        <Card title="Map" flush right={<span className="seg">{['AOI-1', 'AOI-2'].map((k) => <button key={k} className={aoi === k ? 'on' : ''} onClick={() => setAoi(k)}>{k === 'AOI-1' ? 'Pushkar Ghat' : 'Kovvur'}</button>)}</span>}>
          <TwinMap center={AOI[aoi].center} zoom={AOI[aoi].zoom} flyTo={AOI[aoi]} layers={layers} style={{ minHeight: 470 }}>
            <div className="map-overlay bl legend">
              {shownSys.map(([k, n, c]) => <div className="item" key={k}><span className="sw" style={{ background: c, borderRadius: 6 }} />{n}</div>)}
              <div className="item"><span className="sw" style={{ background: 'transparent', border: '2px solid #e74c3c', borderRadius: 6 }} />Alert</div>
            </div>
          </TwinMap>
        </Card>
        <div className="col">
          <Card title={`${one ? 'Events · ' + SYS_NAME[sys] : 'Events by system'}${an !== 'all' ? ' · ' + (tiles.find((t) => t.id === an)?.name || '') : ''} · last ${WIN.find(([m]) => m === min)[1]}`}>
            <LineChart series={trend} height={170} xFormat={(i) => hhmm(d?.trend?.[Math.round(i)]?.t)} />
          </Card>
          <Card title="Vehicle count" flush>
            <Table rows={(d?.vehicles || []).slice(0, 8)} rowKey={(r) => r.camera_id} empty="No vehicle counts" cols={[
              { h: 'Camera', k: 'n', r: (r) => r.name },
              ...(one ? [] : [{ h: 'System', k: 's', r: (r) => <span><span className="dot" style={{ background: SYS_COL[r.system] }} /> {SYS_NAME[r.system]}</span> }]),
              { h: '/ min', k: 'v', r: (r) => <b>{r.per_min}</b> }]} />
          </Card>
        </div>
      </div>
      <Card title={`Detections (${(d?.events || []).length})`} flush>
        <Table rows={d?.events || []} maxHeight={420} rowKey={(r, i) => `${r.time}-${r.camera_id}-${i}`} empty="No detections in this window" cols={[
          { h: 'Time', k: 't', r: (r) => <span className="mono">{hhmm(r.time)}</span> },
          { h: 'Analytic', k: 'a', r: (r) => <><b>{r.name}</b>{r.label && <span className="muted"> · {r.label}</span>}</> },
          ...(one ? [] : [{ h: 'System', k: 's', r: (r) => <span><span className="dot" style={{ background: SYS_COL[r.system] }} /> {SYS_NAME[r.system]}</span> }]),
          { h: 'Camera', k: 'c', r: (r) => r.camera_name || r.camera_id || '—' },
          { h: 'Zone', k: 'z', r: (r) => r.zone_id || '—' },
          { h: 'Conf.', k: 'f', r: (r) => (r.confidence != null ? Math.round(r.confidence * 100) + ' %' : '—') },
          { h: 'Alert', k: 'l', r: (r) => (r.alert_id ? <Badge v="High">{r.alert_id}</Badge> : r.note ? <span className="muted">{r.note}</span> : '—') }]} />
      </Card>
    </div>
  )
}
