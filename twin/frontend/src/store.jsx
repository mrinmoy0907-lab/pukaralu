import React, { createContext, useContext, useEffect, useRef, useState, useCallback } from 'react'
import { api, auth } from './api'
import { refreshInbox } from './components/inboxLayers'

const Live = createContext(null)

export function LiveProvider({ children, token, field = false }) {
  const [state, setState] = useState(null)
  const [layers, setLayers] = useState(null)
  const [meta, setMeta] = useState(null)
  const [connected, setConnected] = useState(false)
  const [toasts, setToasts] = useState([])
  const listeners = useRef(new Set())
  const soundOn = useRef(true)
  const hist = useRef([])

  const toast = useCallback((text, kind = 'info', ttl = 5000) => {
    const id = Math.random().toString(36).slice(2)
    setToasts((t) => [...t.slice(-4), { id, text, kind }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), ttl)
  }, [])

  useEffect(() => {
    if (!token) return
    let ws, stop = false, retry
    const connect = () => {
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      ws = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(token)}`)
      ws.onopen = () => setConnected(true)
      ws.onclose = () => { setConnected(false); if (!stop) retry = setTimeout(connect, 2000) }
      ws.onmessage = (m) => {
        const s = JSON.parse(m.data)
        setState(s)
        // compact trend sample for the overview charts (last ~2 h of ticks)
        try {
          const zs = Object.values(s.zones || {})
          const cov = zs.filter((z) => z.cov > 0 && !z.st)
          const roads = Object.values(s.roads || {})
          hist.current.push({ t: s.t, tsec: s.tsec, people: zs.reduce((a, z) => a + (z.c || 0), 0),
            dens: cov.length ? cov.reduce((a, z) => a + z.d, 0) / cov.length : 0, peak: cov.reduce((a, z) => Math.max(a, z.d), 0),
            alerts: (s.open_alerts || []).length, road: roads.length ? roads.reduce((a, r) => a + r, 0) / roads.length : 1,
            river: s.river_level, queue: s.queue_total || 0, temp: s.weather?.temp_c })
          if (hist.current.length > 1440) hist.current.splice(0, hist.current.length - 1440)
        } catch { /* ignore */ }
        for (const ev of s.events || []) {
          listeners.current.forEach((fn) => fn(ev))
          if (ev.type === 'data_folders') {          // files added / changed / removed in the data folders: every map refreshes
            refreshInbox()
            if (ev.changed) { api.get('/api/layers', { field }).then(setLayers).catch(() => {}); if (!field) toast(ev.text, 'info') }
          }
          if (!field && ev.type === 'alert_new') {
            const a = ev.alert
            toast(`${a.severity}: ${a.title}`, a.severity === 'Critical' || a.severity === 'High' ? 'danger' : 'info')
            if (ev.sound && soundOn.current) beep(a.severity === 'Critical' ? 880 : 660)
          }
        }
      }
    }
    connect()
    return () => { stop = true; clearTimeout(retry); ws && ws.close() }
  }, [token, field, toast])

  useEffect(() => {
    if (!token) return
    api.get('/api/layers', { field }).then(setLayers).catch(() => {})
    api.get('/api/meta').then(setMeta).catch(() => {})
  }, [token, field])

  const reloadLayers = useCallback(() => api.get('/api/layers', { field }).then(setLayers), [field])
  const subscribe = useCallback((fn) => { listeners.current.add(fn); return () => listeners.current.delete(fn) }, [])

  return (
    <Live.Provider value={{ state, layers, meta, connected, subscribe, toast, toasts, reloadLayers, soundOn, hist: hist.current }}>
      {children}
    </Live.Provider>
  )
}

export const useLive = () => useContext(Live)

export function useEvent(types, fn) {
  const { subscribe } = useLive()
  const ref = useRef(fn)
  ref.current = fn
  useEffect(() => subscribe((ev) => { if (!types || types.includes(ev.type)) ref.current(ev) }), [subscribe, types && types.join(',')])
}

let actx
function beep(freq) {
  try {
    actx = actx || new (window.AudioContext || window.webkitAudioContext)()
    const o = actx.createOscillator(), g = actx.createGain()
    o.frequency.value = freq; o.connect(g); g.connect(actx.destination)
    g.gain.setValueAtTime(0.08, actx.currentTime); g.gain.exponentialRampToValueAtTime(0.0001, actx.currentTime + 0.35)
    o.start(); o.stop(actx.currentTime + 0.36)
  } catch {}
}

export function useAsync(fn, deps = [], interval = 0) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(true)
  const run = useCallback(async () => {
    try { setLoading(true); const d = await fn(); setData(d); setError(null) } catch (e) { setError(e.message) } finally { setLoading(false) }
  }, deps)
  useEffect(() => {
    run()
    if (interval) { const id = setInterval(run, interval); return () => clearInterval(id) }
  }, [run, interval])
  return { data, error, loading, reload: run, setData }
}
