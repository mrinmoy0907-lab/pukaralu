import React, { useMemo, useState } from 'react'
import TwinMap from '../components/TwinMap'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Badge, Card, PageHead, Table } from '../components/ui'
import { AOI, baseLayers } from '../mapstyle'

export default function Decom() {
  const { layers: L, toast } = useLive()
  const [pastOnly, setPastOnly] = useState(true)
  const d = useAsync(() => api.get(`/api/decom?past_only=${pastOnly}`), [pastOnly])
  const role = auth.user.role
  const act = async (fn, msg) => { try { await fn(); toast(msg, 'ok'); d.reload() } catch (e) { toast(e.message, 'danger') } }
  const assets = d.data?.assets || []
  const layers = useMemo(() => L ? [...baseLayers(L), { id: 'ta', type: 'fill', data: { type: 'FeatureCollection', features: assets.filter((a) => a.geometry.type.includes('Polygon')).map((a) => ({ type: 'Feature', geometry: a.geometry, properties: { id: a.id, name: a.name, st: a.restoration || a.status } })) },
    paint: { 'fill-color': ['match', ['get', 'st'], 'Restored', '#2ecc71', 'In progress', '#f1c40f', 'Pending', '#e67e22', 'Removed', '#7f8c8d', '#e74c3c'], 'fill-opacity': 0.55 }, tooltip: (p) => `<b>${p.name}</b><br>${p.st}` },
    { id: 'tap', type: 'circle', data: { type: 'FeatureCollection', features: assets.filter((a) => a.geometry.type === 'Point').map((a) => ({ type: 'Feature', geometry: a.geometry, properties: { name: a.name, st: a.restoration || a.status } })) }, paint: { 'circle-radius': 6, 'circle-color': '#e74c3c' }, tooltip: (p) => `<b>${p.name}</b><br>${p.st}` }] : [], [L, assets])
  const restore = async (a, status) => {
    let photo = null
    if (status === 'Restored') {
      const inp = document.createElement('input'); inp.type = 'file'; inp.accept = 'image/*'
      photo = await new Promise((res) => { inp.onchange = async () => { const f = inp.files[0]; res(f ? (await api.upload(f)).url : '/api/sim/photo.svg?task=restore') }; inp.click(); setTimeout(() => res('/api/sim/photo.svg?task=restore'), 15000) })
    }
    act(() => api.post(`/api/decom/${a.id}/restoration`, { status, photo }), `Restoration ${status}`)
  }
  return (
    <div className="page">
      <PageHead title="Infrastructure decommissioning" desc={`UC-15 · Temporary assets past their valid-to date (today in the twin: ${d.data?.today || '…'}): decide Remove / Reuse / Retain, field teams update restoration with photo, Retain moves the asset to the permanent layer with history.`}
        actions={<label className="row"><input type="checkbox" checked={pastOnly} onChange={() => setPastOnly(!pastOnly)} /> only past valid-to</label>} />
      <div className="split">
        <Card flush><Table maxHeight={560} rows={assets} cols={[
          { h: 'Asset', r: (a) => <><b>{a.name}</b><div className="muted" style={{ fontSize: 11 }}>{a.id} · {a.type} · {a.layer}</div></> },
          { h: 'Valid', r: (a) => <span className={a.past_valid_to ? 'err' : ''}>{a.valid_from} → {a.valid_to}</span> },
          { h: 'Status', r: (a) => <Badge v={a.status} /> },
          { h: 'Decision', r: (a) => ['R7', 'R8'].includes(role) && a.layer !== 'permanent' ? <select value={a.decision || ''} onChange={(e) => e.target.value === 'Retain' ? act(() => api.post(`/api/decom/${a.id}/retain`), 'Moved to permanent layer') : act(() => api.post(`/api/decom/${a.id}/decision`, { decision: e.target.value }), `Decision ${e.target.value} – task created`)}>
            <option value="">—</option><option>Remove</option><option>Reuse</option><option>Retain</option></select> : (a.decision || '—') },
          { h: 'Restoration', r: (a) => a.restoration ? <div className="col"><Badge v={a.restoration === 'Pending' ? 'High' : a.restoration} >{a.restoration}</Badge>
            {a.restoration !== 'Restored' && <div className="row"><button className="sm" onClick={() => restore(a, 'In progress')}>In progress</button><button className="sm ok" onClick={() => restore(a, 'Restored')}>Restored + photo</button></div>}
            {a.restoration_photo && <a href={a.restoration_photo} target="_blank" rel="noreferrer">photo</a>}</div> : '—' },
        ]} /></Card>
        <TwinMap center={AOI['AOI-1'].center} zoom={14.8} layers={layers} style={{ minHeight: 500 }} />
      </div>
    </div>
  )
}
