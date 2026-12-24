import React, { useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import Assistant from '../components/Assistant'
import { api } from '../api'
import { useAsync, useLive } from '../store'
import { Card, PageHead } from '../components/ui'
import { AOI, baseLayers } from '../mapstyle'

export default function AssistantPage() {
  const { layers: L, meta } = useLive()
  const [hl, setHl] = useState(null)
  const [fly, setFly] = useState(null)
  const scenes = useAsync(() => api.get('/api/assistant/scenes?limit=30'), [], 15000)
  const layers = useMemo(() => {
    if (!L) return []
    const set = new Set(hl?.cameras || [])
    return [...baseLayers(L),
      { id: 'hz', type: 'fill', data: L.zones, filter: ['in', ['get', 'id'], ['literal', hl?.zones || []]], paint: { 'fill-color': '#00e5ff', 'fill-opacity': 0.2 } },
      { id: 'cams', type: 'circle', data: L.cameras, paint: { 'circle-radius': ['case', ['in', ['get', 'id'], ['literal', [...set]]], 9, 3], 'circle-color': ['case', ['in', ['get', 'id'], ['literal', [...set]]], '#00e5ff', '#8a9bb5'] }, tooltip: (p) => `<b>${p.id}</b>` }]
  }, [L, hl])
  return (
    <div className="page" style={{ height: '100%' }}>
      <PageHead title="Camera-integrated AI assistant"
        desc={`Orchestrator: ${meta?.llm?.available ? `open-weight LLM via Ollama (${meta.llm.model}) with tool calls` : 'deterministic tool router (start Ollama with an open-weight model to enable the LLM)'}. Scene descriptions of priority cameras (crowd, clothing of people in view, groups standing together) are indexed every 30 s. Clothing search is a description match only – never identifies people · never controls cameras · confidence < 0.6 → "cannot determine" · all Q&A logged.`} />
      <div className="split" style={{ flex: 1, minHeight: 520 }}>
        <Card style={{ display: 'flex', flexDirection: 'column', minHeight: 520 }}>
          <Assistant onHighlight={(h) => { setHl(h); const c = L?.cameras.features.find((f) => f.properties.id === h.cameras?.[0]); c && setFly({ center: c.geometry.coordinates, zoom: 17.5, k: Date.now() }) }} />
        </Card>
        <div className="col">
          <TwinMap center={AOI['AOI-1'].center} zoom={15.8} layers={layers} flyTo={fly} style={{ height: 300 }} />
          <Card title="Latest scene descriptions (index)" style={{ flex: 1, overflow: 'auto', maxHeight: 360 }}>
            {(scenes.data || []).map((s, i) => <div key={i} style={{ fontSize: 12, marginBottom: 6 }}><b>{s.camera_id}</b> <span className="muted mono">{s.time.slice(11, 19)}</span> – {s.text}</div>)}
          </Card>
        </div>
      </div>
    </div>
  )
}
