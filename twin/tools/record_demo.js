// Records a running portal for the offline demo: every /api answer the screens ask for, plus live state frames.
// Usage (portal running on PDT_URL, default http://127.0.0.1:8000):  node tools/record_demo.js out.json
// Needs Playwright (require('playwright') or playwright-core with a Chromium).
const fs = require('fs')
let pw
try { pw = require('playwright') } catch { pw = require('playwright-core') }
const BASE = process.env.PDT_URL || 'http://127.0.0.1:8000'
const OUT = process.argv[2] || 'demo_record.json'
const USER = process.env.PDT_DEMO_USER || 'admin'
const ROUTES = ['/overview', '/live', '/alerts', '/risk', '/ghat-watch', '/outlook', '/assistant', '/data/library', '/data/videos', '/poc/m0', '/va/overview', '/va/analytics', '/va/pro', '/va/density',
  '/poc/counts', '/poc/demand', '/people-flow', '/missing', '/kovvur', '/traffic', '/routing', '/planning/lanes', '/post/environment',
  '/calendar', '/planning/zones', '/planning/capacity', '/planning/coverage', '/planning/calibration', '/planning/pa', '/planning/suitability',
  '/planning/simulation', '/poc/demo', '/poc/datacheck', '/poc/journeys', '/poc/explainer', '/poc/registers', '/post/replay', '/post/decom', '/post/reuse', '/admin/rules',
  '/admin/feeds', '/admin/video', '/admin/datasources', '/admin/forecast', '/admin/audit', '/admin/users']
const strip = (u) => { const x = new URL(u, BASE); for (const k of ['token', 't', '_']) x.searchParams.delete(k); return x.pathname + x.search }

;(async () => {
  const H = { 'content-type': 'application/json' }
  let a = await fetch(BASE + '/api/auth/login', { method: 'POST', headers: H, body: JSON.stringify({ username: USER, password: process.env.PDT_DEMO_PASS || 'pushkaralu123' }) }).then((r) => r.json())
  if (a.otp_required) a = await fetch(BASE + '/api/auth/otp', { method: 'POST', headers: H, body: JSON.stringify({ username: USER, otp: a.sim_otp }) }).then((r) => r.json())
  const A = { ...H, Authorization: 'Bearer ' + a.token }
  const api = {}
  const frames = []
  const rec = async (method, path, body) => {
    const r = await fetch(BASE + path, { method, headers: A, body: body === undefined ? undefined : JSON.stringify(body) })
    if (!(r.headers.get('content-type') || '').includes('json')) return null
    const j = await r.json(); if (r.ok) api[`${method} ${strip(path)}`] = j; return j
  }
  for (const s of ['m1', 'm2']) await fetch(`${BASE}/api/poc/${s}/stop`, { method: 'POST', headers: A, body: '{}' })

  const b = await pw.chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME, args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] } : {})
  const ctx = await b.newContext({ viewport: { width: 1500, height: 950 } })
  await ctx.addInitScript(([t, u]) => { localStorage.setItem('pdt_token', t); localStorage.setItem('pdt_user', JSON.stringify(u)) }, [a.token, a.user])
  const p = await ctx.newPage()
  p.on('response', async (r) => {
    const u = r.url()
    if (!u.includes('/api/') || u.includes('/api/tiles/')) return
    if (!(r.headers()['content-type'] || '').includes('json') || r.status() >= 400) return
    try { api[`${r.request().method()} ${strip(u)}`] = await r.json() } catch { /* body gone */ }
  })
  p.on('websocket', (ws) => ws.on('framereceived', (f) => { if (typeof f.payload === 'string' && f.payload.startsWith('{"type": "state"')) frames.push(f.payload) }))
  const visit = async (r, ms = 5000) => { await p.goto(BASE + r); await p.waitForTimeout(ms); process.stdout.write('.') }

  for (const r of ROUTES) await visit(r)
  // first alert opened (drawer: forecast, playbook, simulate)
  await visit('/alerts', 3000)
  try { await p.locator('table tbody tr').first().click(); await p.waitForTimeout(4000) } catch { /* no alerts */ }
  // data folders: every layer, so any of them can be switched on in the demo
  const L = await rec('GET', '/api/inbox/layers')
  for (const m of (L?.layers || []).filter((m) => !m.big)) await rec('GET', `/api/inbox/layers/${m.id}`)
  for (const v of (await rec('GET', '/api/inbox/videos'))?.videos || []) await rec('GET', `/api/inbox/videos/${v.id}`)
  // video analytics: every time window
  for (const m of [15, 180, 720]) await rec('GET', `/api/va/analytics?minutes=${m}`)
  // live monitor: a camera alert opened, so its live feeds show
  await visit('/live', 4000)
  try { await p.locator('.aitem', { hasText: 'Weapon' }).first().click(); await p.waitForTimeout(4000) } catch { /* none */ }
  // user & data control console (hierarchy, users, areas, data & map control)
  for (const u of ['/api/org/me', '/api/org/tree', '/api/org/users', '/api/org/access', '/api/poc/alignment', '/api/poc/datacheck']) await rec('GET', u)
  await visit('/start', 2000)
  await visit('/console', 4000)
  // site suitability: the recommendation for every facility type
  for (const f of ['medical_camp', 'holding_area', 'toilet_block', 'tent_city']) await rec('GET', `/api/suitability/recommend?facility=${f}`)
  // M1 and M2 running (the demo opens them running; "End scenario" goes back to the start screen)
  await rec('POST', '/api/poc/m1/start', {})
  await visit('/poc/m1', 9000)
  await rec('GET', '/api/poc/sensitivity?scenario=m1')
  await rec('POST', '/api/poc/m2/start', {})
  await visit('/poc/m2', 9000)
  await rec('GET', '/api/poc/sensitivity?scenario=m2')
  await visit('/overview', 25000)                     // live frames for the loop
  await b.close()
  // the recorded "stop" answers bring a page back to its start screen
  await rec('POST', '/api/poc/m2/stop', {})
  await rec('POST', '/api/poc/m1/stop', {})
  api['POST /api/poc/m1/start'] = api['GET /api/poc/m1']
  const keep = frames.slice(-12)
  fs.writeFileSync(OUT, JSON.stringify({ api, frames: keep, auth: { token: 'demo', user: a.user }, recorded: new Date().toISOString() }))
  console.log(`\n${Object.keys(api).length} answers, ${keep.length} live frames → ${OUT} (${(fs.statSync(OUT).size / 1e6).toFixed(1)} MB)`)
})()
