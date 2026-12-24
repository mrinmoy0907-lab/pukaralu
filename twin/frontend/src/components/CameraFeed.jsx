import React, { useEffect, useState } from 'react'
import Icon from './Icon'
import { withToken } from '../api'
import { Modal } from './ui'

// Live picture of a camera, refreshed every 2 s. Real video feeds give the latest annotated frame; others the
// simulated view (SIM). Used by the flood screen and by the alert panel.
const n0 = (x) => Math.round(x || 0).toLocaleString('en-IN')
export const feedUrl = (cam, k) => (cam.video ? withToken(`${cam.frame}?_=${k}`) : `${cam.frame}?hl=0&_=${k}`)

function useTick(ms = 2000) {
  const [k, setK] = useState(Date.now())
  useEffect(() => { const h = setInterval(() => setK(Date.now()), ms); return () => clearInterval(h) }, [ms])
  return k
}

export function popOutFeed(cam) {
  const w = window.open('', `feed-${cam.id}`, 'width=980,height=640')
  if (!w) return
  const base = cam.video ? withToken(cam.frame) : `${cam.frame}?hl=0`
  w.document.title = `${cam.id} – ${cam.zone || ''}`
  w.document.body.style.cssText = 'margin:0;background:#000;display:flex;flex-direction:column;height:100vh;font:13px system-ui;color:#ddd'
  w.document.body.innerHTML = `<div style="padding:6px 10px;background:#1b2533">${cam.id} · ${cam.zone || ''} · refreshed every 2 s</div><img id="f" style="flex:1;min-height:0;object-fit:contain;width:100%">`
  const img = w.document.getElementById('f')
  const sep = base.includes('?') ? '&' : '?'
  const tick = () => { if (!w.closed) img.src = `${base.startsWith('http') ? '' : location.origin}${base}${sep}_=${Date.now()}` }
  tick()
  const h = setInterval(() => { if (w.closed) clearInterval(h); else tick() }, 2000)
}

export function FeedViewer({ cam, onClose }) {
  const k = useTick()
  return (
    <Modal title={`${cam.id} · ${cam.zone || '—'}`} onClose={onClose}
      actions={<><button onClick={() => popOutFeed(cam)}><Icon name="ext" size={13} />Open in new window</button><button className="primary" onClick={onClose}>Close</button></>}>
      <img className="feed-big" src={feedUrl(cam, k)} alt={`Camera ${cam.id}`} />
      <div className="muted" style={{ marginTop: 6, fontSize: 12 }}>{n0(cam.count)} people in view · {cam.density} p/m² · {cam.video ? 'live video' : 'simulated view (SIM)'} · {cam.location?.map((v) => v.toFixed(5)).join(', ')}</div>
    </Modal>
  )
}

// small live tile with buttons to enlarge or pop out
export function LiveFeed({ cam }) {
  const k = useTick()
  const [big, setBig] = useState(false)
  return (
    <figure className="live-feed">
      <img src={feedUrl(cam, k)} alt={`Camera ${cam.id}`} style={{ cursor: 'zoom-in' }} onClick={() => setBig(true)} onError={(e) => { e.currentTarget.style.opacity = 0.3 }} />
      <figcaption>
        <span className="dot live" /> <b>{cam.id}</b>{cam.own ? ' · alert camera' : cam.distance_m != null ? ` · ${cam.distance_m} m away` : ''}
        <span className="muted"> · {cam.zone || '—'} · {n0(cam.count)} in view · {cam.video ? 'live video' : 'SIM view'}{cam.online === false ? ' · OFFLINE' : ''}</span>
        <span className="right row" style={{ gap: 4 }}>
          <button className="sm" onClick={() => setBig(true)}>Enlarge</button>
          <button className="sm" title="Open in its own window" onClick={() => popOutFeed(cam)}><Icon name="ext" size={13} /></button>
        </span>
      </figcaption>
      {big && <FeedViewer cam={cam} onClose={() => setBig(false)} />}
    </figure>
  )
}
