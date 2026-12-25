import React, { useState } from 'react'
import { api } from '../../api'
import { useAsync, useLive } from '../../store'
import { Badge, Card, PageHead, Table, Tabs, useBusy } from '../../components/ui'
import { SimTag, Tornado } from './common'

const SRC = { brief: 'Issued data', assumed: 'Assumed – justified' }

export default function PocRegisters() {
  const { toast } = useLive()
  const d = useAsync(() => api.get('/api/poc/registers'), [])
  const [tab, setTab] = useState('assume')
  const [grp, setGrp] = useState('All')
  const [sens, setSens] = useState({})
  const [busy, run] = useBusy()
  const x = d.data
  const groups = x ? ['All', ...new Set(x.assumptions.map((a) => a.group))] : []
  const rows = x ? x.assumptions.filter((a) => grp === 'All' || a.group === grp) : []
  const runSens = async (s) => { try { const r = await run(() => api.get(`/api/poc/sensitivity?scenario=${s}`)); setSens((o) => ({ ...o, [s]: r })) } catch (e) { toast(e.message, 'danger') } }
  return (
    <div className="page">
      <PageHead title="Registers & Models" tag="POC" actions={<SimTag />} />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: 'assume', label: 'Assumption Register' }, { id: 'synth', label: 'Synthetic Data Register' }, { id: 'models', label: 'Model cards' }, { id: 'sens', label: 'Sensitivity' }]} />
      {!x ? <div className="hint">Loading…</div> : <>
        {tab === 'assume' && <Card title={`Assumption Register – ${rows.length} items`} right={<select value={grp} onChange={(e) => setGrp(e.target.value)} aria-label="Group">{groups.map((g) => <option key={g}>{g}</option>)}</select>} flush>
          <Table rows={rows} rowKey={(r) => r.id} cols={[{ h: 'ID', r: (r) => <b className="mono">{r.id}</b> }, { h: 'Group', r: (r) => r.group }, { h: 'Item', r: (r) => r.item },
            { h: 'Value', r: (r) => <b>{typeof r.value === 'number' ? r.value.toLocaleString('en-IN') : r.value}</b> }, { h: 'Unit', r: (r) => <span className="muted">{r.unit}</span> },
            { h: 'Justification', r: (r) => <span style={{ fontSize: 12 }}>{r.basis}</span> }, { h: 'Source', r: (r) => <Badge v={r.source === 'brief' ? 'Low' : 'Medium'}>{SRC[r.source] || r.source}</Badge> },
            { h: '', r: (r) => (r.sensitive ? <Badge v="High" title="Tested in the sensitivity analysis">sensitive</Badge> : null) }]} />
        </Card>}
        {tab === 'synth' && <Card title="Synthetic Data Register – every simulated feed" flush>
          <Table rows={x.synthetic} rowKey={(r) => r.feed} cols={[{ h: 'Feed', r: (r) => <><b>{r.feed}</b> <SimTag /></> }, { h: 'Fields', r: (r) => <span className="mono" style={{ fontSize: 11 }}>{r.fields}</span> },
            { h: 'Generation logic', r: (r) => <span style={{ fontSize: 12 }}>{r.logic}</span> }, { h: 'Range', r: (r) => r.range }, { h: 'Seed / repeatability', r: (r) => <span style={{ fontSize: 12 }}>{r.seed}</span> },
            { h: 'Anchored to issued data', r: (r) => <span style={{ fontSize: 12 }}>{r.anchor}</span> }]} />
        </Card>}
        {tab === 'models' && <div className="grid g2">{x.models.map((m) => (
          <Card key={m.id} title={<>{m.id} · {m.name}</>}>
            {[['Technique', m.technique], ['Inputs', m.inputs], ['Outputs', m.outputs], ['Training / calibration', m.training], ['Validation', m.validation], ['Limits', m.limits]].map(([k, v]) => (
              <div key={k} style={{ marginBottom: 6 }}><div className="muted" style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: 0.4 }}>{k}</div><div style={{ fontSize: 13 }}>{v}</div></div>
            ))}
          </Card>
        ))}</div>}
        {tab === 'sens' && <div className="grid g2">
          {['m1', 'm2'].map((sc) => (
            <Card key={sc} title={sc === 'm1' ? 'Ghat flood – latest safe evacuation start (min)' : 'Shuttle incident – time for the incident site to recover (min)'} right={<button className="sm" disabled={busy} onClick={() => runSens(sc)}>Run</button>}>
              {sens[sc] ? <Tornado rows={sens[sc].rows} /> : <div className="muted">Each input ±20%, one at a time</div>}
            </Card>
          ))}
        </div>}
      </>}
    </div>
  )
}
