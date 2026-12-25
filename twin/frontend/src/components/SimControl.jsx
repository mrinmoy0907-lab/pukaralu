import Icon from './Icon'
import React, { useState } from 'react'
import { api, auth } from '../api'
import { useLive } from '../store'
import { Modal } from './ui'

const SCENARIOS = [
  { kind: 'surge', label: 'Crowd surge at Pushkar Ghat (UC-06)', params: { zone_id: 'Z-PG', intensity: 2.6 } },
  { kind: 'surge', label: 'Crowd surge at Kovvur temple', params: { zone_id: 'Z-GK', intensity: 2.4 } },
  { kind: 'bottleneck', label: 'Counter-flow at Pushkar Ghat entry (CR-03)', params: { zone_id: 'Z-PE' } },
  { kind: 'fall', label: 'Person fall at water edge (UC-08)', params: {} },
  { kind: 'abandoned_object', label: 'Abandoned object', params: {} },
  { kind: 'women_safety', label: 'Woman hailing / isolation', params: {} },
  { kind: 'watchlist_match', label: 'Watch-list match (restricted)', params: {} },
  { kind: 'vehicle_intrusion', label: 'Vehicle in pedestrian zone', params: {} },
  { kind: 'queue_overflow', label: 'Darshan queue overflow (UC-09)', params: {} },
  { kind: 'queue_normal', label: 'Darshan arrivals back to normal', params: {} },
  { kind: 'traffic_jam', label: 'Congestion on Innespeta Road (UC-13)', params: {} },
  { kind: 'clear_traffic', label: 'Clear congestion', params: {} },
  { kind: 'camera_offline', label: 'CAM-PG-01 offline', params: { camera_id: 'CAM-PG-01', offline: true } },
  { kind: 'camera_offline', label: 'CAM-PG-01 back online', params: { camera_id: 'CAM-PG-01', offline: false } },
  { kind: 'feed_outage', label: 'VA crowd feed outage (P-06)', params: { feed_id: 'VA-CROWD', on: true } },
  { kind: 'feed_outage', label: 'VA crowd feed restored', params: { feed_id: 'VA-CROWD', on: false } },
  { kind: 'river_rise', label: 'River level rising', params: {} },
  { kind: 'river_normal', label: 'River normalising', params: {} },
  { kind: 'rain', label: 'Heavy rain', params: {} },
  { kind: 'rain_stop', label: 'Rain stops', params: {} },
  { kind: 'end_surge', label: 'End all surges', params: {} },
]

// a typical Pushkaralu day at the ghats – the twin can jump its clock to any of these (mirrors the backend DAY_SCHEDULE)
export const DAY_SCHEDULE = [
  { hour: 3.5, label: '03:30', name: 'Brahma muhurta', what: 'Sobha Yatra processions start on Maha Pushkara Snanam days; ghats fill from the holding areas' },
  { hour: 6, label: '06:00', name: 'Peak snan & morning aarti', what: 'Highest bathing load of the day; holding releases and shuttles at their limit' },
  { hour: 9, label: '09:00', name: 'Late-morning snan', what: 'Second wave of bathers; return flow to parking starts' },
  { hour: 13, label: '13:00', name: 'Midday lull', what: 'Lowest crowd; return shuttles busy' },
  { hour: 16.5, label: '16:30', name: 'Evening arrivals', what: 'Pilgrims move to the ghats for the aarti' },
  { hour: 18.5, label: '18:30', name: 'Godavari Maha-aarti', what: 'Evening aarti at Pushkar Ghat and the ghats: second crowd peak' },
  { hour: 21, label: '21:00', name: 'Dispersal after aarti', what: 'Ghats empty; heavy outbound walking and shuttle demand' },
]

/** "Jump to time of day": moves the twin's clock forward to the next occurrence of a mela-day moment. */
export function DayJump({ compact }) {
  const { state, toast } = useLive()
  const [busy, setBusy] = useState(null)
  const canControl = ['R2', 'R3', 'R7', 'R8'].includes(auth.user?.role)
  if (!canControl) return null
  const t = state?.t ? new Date(state.t) : null
  const hNow = t ? Number(state.t.slice(11, 13)) + Number(state.t.slice(14, 16)) / 60 : null
  const go = async (e) => {
    setBusy(e.hour)
    toast(`Moving the twin clock to ${e.label} – ${e.name}… (runs 10 min of the model; can take up to a minute)`, 'info')
    try { await api.post('/api/sim/control', { action: 'jump', hour: e.hour }); toast(`Twin clock moved to ${e.label} – ${e.name}`, 'ok') } catch (err) { toast(err.message, 'danger') }
    setBusy(null)
  }
  return (
    <div className={compact ? 'row wrap' : ''} style={{ gap: 6 }} data-explain="Moves the twin's clock forward to that time of the mela day (today or tomorrow) and runs 10 minutes so every number is current. Use it to see the peaks: 06:00 snan and 18:30 aarti.">
      <div className="row wrap" style={{ gap: 6 }}>
        {compact && <span className="muted" style={{ fontSize: 12 }}>Time of day</span>}
        {DAY_SCHEDULE.map((e) => {
          const near = hNow != null && Math.abs(((hNow - e.hour + 36) % 24) - 12) > 11.6
          return <button key={e.hour} className={`sm${near ? ' primary' : ''}`} disabled={busy != null} title={`${e.name}: ${e.what}`} onClick={() => go(e)}>
            {busy === e.hour ? '…' : e.label}{!compact && <span className="muted" style={{ marginLeft: 4 }}>{e.name}</span>}</button>
        })}
      </div>
    </div>
  )
}

export default function SimControl() {
  const { state, toast } = useLive()
  const [open, setOpen] = useState(false)
  const role = auth.user?.role
  const canControl = ['R2', 'R3', 'R7', 'R8'].includes(role)
  if (!state) return null
  const ctl = async (body) => { try { await api.post('/api/sim/control', body) } catch (e) { toast(e.message, 'danger') } }
  const inject = async (s) => {
    try { const r = await api.post('/api/sim/inject', { kind: s.kind, params: s.params }); toast(r.message, 'ok') } catch (e) { toast(e.message, 'danger') }
  }
  return (
    <div className="sim-panel">
      {canControl && <>
        <button className="sm" title={state.running ? 'Pause simulation' : 'Resume'} onClick={() => ctl({ action: state.running ? 'pause' : 'resume' })}><Icon name={state.running ? 'pause' : 'play'} /></button>
        <button className="sm" onClick={() => setOpen(true)} title="Scenarios"><Icon name="scenario" /><span className="tb-txt">Scenarios</span></button>
      </>}
      {open && (
        <Modal title="Simulation – speed and scenarios (SIM)" onClose={() => setOpen(false)}>
          <div className="row" style={{ marginBottom: 10 }}>
            <label className="row">Mode
              <select value={state.mode} onChange={(e) => ctl({ action: 'settings', mode: e.target.value })}><option value="peak">Peak</option><option value="non-peak">Non-peak</option></select>
            </label>
            <label className="row">Day profile
              <select value={state.profile} onChange={(e) => ctl({ action: 'settings', day_profile: e.target.value })}><option value="shahi_snan">Maha Pushkara Snanam</option><option value="parvani">Parvani</option><option value="normal">Normal day</option></select>
            </label>
<label className="row">Speed
              <select value={state.tick_seconds} title="Real seconds per 30-s VA cycle" onChange={(e) => ctl({ action: 'speed', value: e.target.value })}>
                <option value={4}>1× (4 s/tick)</option><option value={2}>2×</option><option value={1}>4×</option><option value={0.5}>8×</option><option value={0.25}>16×</option>
              </select></label>
            <button className="sm" onClick={() => ctl({ action: 'ff', minutes: 15 })}>+15 min</button>
            <button className="sm" onClick={() => ctl({ action: 'ff', minutes: 60 })}>+60 min</button>
          </div>
          <div style={{ marginBottom: 10 }}><DayJump /></div>
          <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(250px, 1fr))', gap: 6 }}>
            {SCENARIOS.map((s, i) => <button key={i} style={{ justifyContent: 'flex-start' }} onClick={() => inject(s)}>{s.label}</button>)}
          </div>
        </Modal>
      )}
    </div>
  )
}
