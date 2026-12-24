// Offline demo: the portal runs from one HTML file with no server. Every server answer was recorded from a real run
// (window.__DEMO__ = { api: {"GET /api/x?y": body, …}, frames: [live state, …], auth: {token, user} }) and is replayed
// here: fetch() and the live WebSocket are answered from the recording. Changes made in the demo are not saved.
const D = window.__DEMO__ || { api: {}, frames: [], auth: null }
const API = D.api || {}
const strip = (u) => {
  try { const x = new URL(u, 'http://demo'); x.searchParams.delete('token'); x.searchParams.delete('t'); x.searchParams.delete('_'); return x.pathname + (x.search || '') } catch { return u }
}
const pathOnly = (u) => strip(u).split('?')[0]
// path-only index (latest recording of each path) for requests whose query differs from the recorded one
const byPath = {}
for (const k of Object.keys(API)) { const [m, u] = k.split(' '); byPath[m + ' ' + pathOnly(u)] = API[k] }

// a recorded start / stop answer becomes what the page reads next (so a scenario can be started and ended in the demo)
const override = {}
const clone = (o) => JSON.parse(JSON.stringify(o))
function find(method, url) {
  const u = strip(url)
  if (method === 'GET' && override[pathOnly(u)]) return override[pathOnly(u)]
  return API[`${method} ${u}`] ?? byPath[`${method} ${pathOnly(u)}`] ??
    (method !== 'GET' ? null : undefined)
}

// M1: choosing where each ghat evacuates to, and approving, work in the demo (kept in the browser only)
function m1Action(rel, body) {
  const base = '/api/poc/m1'
  const v = clone(override[base] || byPath['GET ' + base] || {})
  if (!v.active) return null
  if (rel.endsWith('/route')) {
    for (const g of v.evac_routes || []) {
      if (g.ghat !== body.ghat) continue
      const o = (g.options || []).find((q) => q.to === body.to)
      Object.assign(g, o ? { chosen: o.to, to: o.to, to_name: o.to_name, coords: o.coords, to_ll: o.coords.at(-1) } : { chosen: null, to: null, to_name: null, coords: null, to_ll: null })
    }
  } else if (rel.endsWith('/approve')) {
    const left = (v.evac_routes || []).filter((g) => !g.chosen && g.people > 0).map((g) => g.name)
    if (left.length) return { error: 'Choose where pilgrims go from: ' + left.join(', ') }
    v.approved = { by: 'Demo user', at_rel: v.now_rel, routes: Object.fromEntries(v.evac_routes.map((g) => [g.ghat, g.chosen])) }
  } else return null
  override[base] = v
  return v
}

const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
const realFetch = window.fetch.bind(window)
window.fetch = async (input, init = {}) => {
  const url = typeof input === 'string' ? input : input.url
  const method = (init.method || (typeof input !== 'string' && input.method) || 'GET').toUpperCase()
  const apiAt = url.indexOf('/api/')
  if (apiAt < 0) return realFetch(input, init)
  const rel = url.slice(apiAt)
  if (/^\/api\/tiles\//.test(rel)) return new Response('', { status: 404 })              // the map falls back to the public tile servers
  if (rel.startsWith('/api/auth/login') || rel.startsWith('/api/auth/otp')) return json({ token: D.auth?.token || 'demo', user: D.auth?.user })
  if (method === 'POST' && rel.startsWith('/api/poc/m1/')) {
    let body = {}
    try { body = JSON.parse(init.body || '{}') } catch { /* form data */ }
    const r = m1Action(rel, body)
    if (r?.error) return json({ detail: r.error }, 400)
    if (r) return json(r)
  }
  const hit = find(method, rel)
  if (hit !== undefined && hit !== null) {
    if (method !== 'GET') {
      const page = pathOnly(rel).replace(/\/[a-z_-]+$/, '')
      if (hit && typeof hit === 'object' && 'active' in hit && byPath['GET ' + page] !== undefined) override[page] = hit
    }
    return json(hit)
  }
  if (method === 'GET') return json({ detail: 'Not available in the offline demo' }, 404)
  // an action that was not recorded: answer with the page's own data again so the screen stays as it is
  const view = byPath[`GET ${pathOnly(rel).replace(/\/(start|stop|approve|act|route|inputs|scan|ack|confirm)$/, '')}`]
  demoNote()
  return json(view ?? { ok: true, demo: true })
}

let noted = 0
function demoNote() {
  if (Date.now() - noted < 8000) return
  noted = Date.now()
  window.dispatchEvent(new CustomEvent('pdt-demo-note'))
}

// live updates: the recorded states are played in a loop, one every 2 s
class DemoSocket {
  constructor() {
    this.readyState = 0
    this.i = 0
    setTimeout(() => { this.readyState = 1; this.onopen && this.onopen({}); this.push(); this.h = setInterval(() => this.push(), 2000) }, 50)
  }
  push() {
    const f = D.frames || []
    if (!f.length || !this.onmessage) return
    this.onmessage({ data: typeof f[this.i % f.length] === 'string' ? f[this.i % f.length] : JSON.stringify(f[this.i % f.length]) })
    this.i++
  }
  send() {}
  close() { clearInterval(this.h); this.readyState = 3 }
}
window.WebSocket = DemoSocket

// signed in straight away as the recorded user
try {
  if (D.auth && !localStorage.getItem('pdt_token')) { localStorage.setItem('pdt_token', D.auth.token); localStorage.setItem('pdt_user', JSON.stringify(D.auth.user)) }
} catch { /* private window */ }
export const DEMO = true
