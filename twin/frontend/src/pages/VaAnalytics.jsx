import React, { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Icon from '../components/Icon'
import VaModels from '../components/VaModels'
import { api } from '../api'
import { useAsync } from '../store'
import { Kpi, PageHead } from '../components/ui'

// Video analytics in one place: what was detected in the chosen window, the models behind each analytic,
// the detection log and vehicle counts – with links to the camera screens.
const KPIS = [['weapon', 'Weapons', 'var(--critical)'], ['women_safety', 'Woman in distress', 'var(--critical)'], ['loitering', 'Loitering', 'var(--high)'],
  ['abandoned_object', 'Abandoned objects', 'var(--high)'], ['fall', 'Person falls', 'var(--high)'], ['traffic_jam', 'Traffic jams', 'var(--high)']]

export default function VaAnalytics() {
  const [min, setMin] = useState(60)
  const nav = useNavigate()
  const d = useAsync(() => api.get(`/api/va/analytics?minutes=${min}`), [min], 5000).data
  const by = d?.by_type || {}
  const veh = (d?.vehicles || []).reduce((a, r) => a + (r.per_min || 0), 0)
  const religious = (d?.events || []).filter((e) => e.note).length
  return (
    <div className="page">
      <PageHead title="Local Models" tag="on-premise analytics"
        actions={<>
          <span className="seg">{[15, 60, 180, 720].map((m) => <button key={m} className={min === m ? 'on' : ''} onClick={() => setMin(m)}>{m < 60 ? `${m} min` : `${m / 60} h`}</button>)}</span>
          <button onClick={() => nav('/data/videos')}><Icon name="camera" size={14} />CCTV videos</button>
          <button onClick={() => nav('/va/density')}><Icon name="users" size={14} />Camera → density</button>
          <button onClick={() => nav('/admin/video')}><Icon name="feeds" size={14} />Video feeds</button>
        </>} />
      <div className="kpis">
        {KPIS.map(([k, l, c]) => <Kpi key={k} label={l} value={by[k] || 0} color={by[k] ? c : undefined} sub={`last ${min < 60 ? `${min} min` : `${min / 60} h`}`} />)}
        <Kpi label="Vehicles / min (road cameras)" value={veh} sub={`${(d?.vehicles || []).length} cameras`} />
        <Kpi label="Religious items (not weapons)" value={religious} sub="trishul, gada … logged only" />
      </div>
      <VaModels minutes={min} />
    </div>
  )
}
