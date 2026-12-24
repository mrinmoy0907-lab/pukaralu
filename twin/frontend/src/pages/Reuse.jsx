import React, { useState } from 'react'
import { api, auth } from '../api'
import { useAsync, useLive } from '../store'
import { Card, PageHead, Table } from '../components/ui'

export default function Reuse() {
  const { toast } = useLive()
  const items = useAsync(() => api.get('/api/reuse/items'), [])
  const pk = useAsync(() => api.get('/api/reuse/packages'), [])
  const scen = useAsync(() => api.get('/api/crowdsim/scenarios'), [])
  const [sel, setSel] = useState(null)
  const [event, setEvent] = useState('Pushkaralu 2027 PoC')
  const role = auth.user.role
  const chosen = sel || (items.data || []).map((i) => i.item)
  const build = async () => { try { await api.download('/api/reuse/build', 'pushkaralu_reuse_package.zip', 'POST', { items: chosen, event }); toast('Package built and downloaded', 'ok'); pk.reload() } catch (e) { toast(e.message, 'danger') } }
  const imp = async (e) => {
    const f = e.target.files[0]; if (!f) return
    if (!confirm('Import resets the database to the package contents (clean environment). Continue?')) return
    const fd = new FormData(); fd.append('file', f)
    try {
      const r = await fetch('/api/reuse/import', { method: 'POST', body: fd, headers: { Authorization: 'Bearer ' + auth.token } })
      const j = await r.json(); if (!r.ok) throw new Error(j.detail)
      toast(`Imported ${Object.keys(j.imported).length} items into a clean environment`, 'ok')
    } catch (er) { toast(er.message, 'danger') }
  }
  return (
    <div className="page">
      <PageHead title="Future-event planning & reuse" desc="UC-16 · Package maps, camera settings, rules, playbooks, thresholds and tested scenarios with a catalogue (GeoJSON / JSON, EPSG:4326) so the next event starts from proven data; re-import into a clean environment; copy scenarios to a new event."
        actions={<><input value={event} onChange={(e) => setEvent(e.target.value)} /><button className="primary" onClick={build}>Build package ({chosen.length})</button></>} />
      <div className="grid g2">
        <Card title="Items to package" flush><Table rows={items.data || []} rowKey={(i) => i.item} cols={[
          { h: '', r: (i) => <input type="checkbox" checked={chosen.includes(i.item)} onChange={() => setSel(chosen.includes(i.item) ? chosen.filter((x) => x !== i.item) : [...chosen, i.item])} /> },
          { h: 'Item', r: (i) => <b>{i.item}</b> }, { h: 'Description', k: 'description' }, { h: 'Records', k: 'records' }]} /></Card>
        <div className="col">
          <Card title="Packages built" flush><Table rows={pk.data || []} cols={[{ h: 'Package', k: 'id' }, { h: 'Time', r: (p) => p.time.slice(0, 16).replace('T', ' ') }, { h: 'By', k: 'by' }, { h: 'Items', r: (p) => p.catalogue.items.length }, { h: 'Size', r: (p) => `${Math.round(p.bytes / 1024)} KB` }]} empty="None yet" /></Card>
          <Card title="Copy scenario to new event">
            {(scen.data || []).map((s) => <div className="row" key={s.id} style={{ marginBottom: 4 }}><span className="grow">{s.name} <span className="muted">({s.event})</span></span>
              <button className="sm" onClick={async () => { const ev = prompt('New event name', 'Pushkaralu 2039'); if (ev) { try { await api.post(`/api/crowdsim/scenarios/${s.id}/copy`, { event: ev }); toast('Copied', 'ok'); scen.reload() } catch (e) { toast(e.message, 'danger') } } }}>Copy →</button></div>)}
          </Card>
          {role === 'R8' && <Card title="Re-import into a clean environment"><input type="file" accept=".zip" onChange={imp} /></Card>}
        </div>
      </div>
    </div>
  )
}
