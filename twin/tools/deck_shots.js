const { chromium } = require(process.env.PW || 'playwright-core')
const B = 'http://127.0.0.1:8000'
const H = { 'content-type': 'application/json' }
async function login(u) {
  let r = await fetch(B + '/api/auth/login', { method: 'POST', headers: H, body: JSON.stringify({ username: u, password: 'pushkaralu123' }) }).then((x) => x.json())
  if (r.otp_required) r = await fetch(B + '/api/auth/otp', { method: 'POST', headers: H, body: JSON.stringify({ username: u, otp: r.sim_otp }) }).then((x) => x.json())
  return r
}
const W = (ms) => new Promise((r) => setTimeout(r, ms))
;(async () => {
  const r = await login('admin')
  const A = { ...H, Authorization: 'Bearer ' + r.token }
  await fetch(B + '/api/poc/m1/stop', { method: 'POST', headers: A, body: '{}' }).catch(() => {})
  await fetch(B + '/api/poc/m2/stop', { method: 'POST', headers: A, body: '{}' }).catch(() => {})
  const b = await chromium.launch({ executablePath: process.env.PW_CHROME || '/opt/pw-browsers/chromium_headless_shell-1243/chrome-headless-shell-linux64/chrome-headless-shell', args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] })
  const ctx = await b.newContext({ viewport: { width: 1520, height: 950 }, deviceScaleFactor: 1.5 })
  await ctx.addInitScript(([t, u]) => { localStorage.setItem('pdt_token', t); localStorage.setItem('pdt_user', JSON.stringify(u)) }, [r.token, r.user])
  await ctx.addInitScript(() => { try { localStorage.setItem('pdt_navmin', 'true') } catch (e) {} ; document.addEventListener('DOMContentLoaded', () => { const st = document.createElement('style'); st.textContent = '.toasts,.toast-stack,.toast{display:none!important}'; document.head.appendChild(st) }) })
  const p = await ctx.newPage(); p.on('pageerror', (e) => console.log('PAGEERROR', e.message))
  const shot = async (n, opt = {}) => { await p.mouse.move(1515, 945); await p.screenshot({ path: (process.env.OUT || 'deck') + '/' + n + '.png', ...opt }); console.log('shot', n) }
  const go = async (path, ms = 7000) => { await p.goto(B + path); await W(ms) }
  const step = async (n, f) => { try { await f() } catch (e) { console.log('FAIL', n, e.message.split('\n')[0]) } }
  const top = () => p.evaluate(() => { document.querySelectorAll('*').forEach((el) => { if (el.scrollTop) el.scrollTop = 0 }); window.scrollTo(0, 0) })
  const into = async (sel) => { await p.locator(sel).first().scrollIntoViewIfNeeded(); await W(800) }

  await step('overview', async () => { await go('/overview', 9000); await shot('01_overview') })
  await step('data', async () => { await go('/data/library', 5000); await shot('02_data') })
  await step('m0', async () => {
    await go('/poc/m0', 9000); await shot('10_m0_status')
    await p.getByRole('tab', { name: 'Bottlenecks' }).or(p.getByText('Bottlenecks', { exact: true })).first().click(); await W(2000); await shot('11_m0_bottle')
    await p.getByText('Time to fill', { exact: true }).first().click(); await W(1500); await shot('12_m0_fill')
    await p.getByText('Walking routes', { exact: true }).first().click(); await W(1500); await shot('13_m0_routes')
    await p.getByText('Bottlenecks', { exact: true }).first().click(); await W(1500)
    const send = p.locator('button.primary.sm', { hasText: /Send/ })
    if (await send.count()) { await send.first().click(); await W(2500); await shot('14_m0_sent') }
  })
  await step('m1', async () => {
    await go('/poc/m1', 6000); await shot('20_m1_start')
    await p.getByRole('button', { name: 'Start flood scenario' }).click(); await W(12000); await top(); await W(500); await shot('21_m1_detect')
    await shot('22_m1_six', { clip: { x: 0, y: 0, width: 1520, height: 720 } })
    const ack = p.getByRole('button', { name: 'Acknowledge flood alert' })
    if (await ack.count()) { await ack.first().click(); await W(4000) }
    await top(); await W(400)
    const play = p.locator('button[data-explain^="Plays the forecast"]'); await play.click(); await W(9000); await play.click(); await W(800); await shot('23_m1_flood')
    await p.locator('button[data-explain="Goes back to the water as it is now."]').click(); await W(1500)
    await into('#m1-dest'); await shot('24_m1_dest')
    const g = await p.locator('#m1-dest .m1-dest').count()
    for (let i = 0; i < g; i++) { await p.locator('#m1-dest .m1-dest').nth(i).locator('input[type=radio]').first().click(); await W(2000) }
    await into('#m1-dest'); await shot('25_m1_chosen')
    await top(); await W(800); await shot('26_m1_routes_map')
    await p.getByRole('button', { name: 'Approve evacuation plan' }).first().click(); await W(15000); await top(); await W(500); await shot('27_m1_approved')
    await go('/alerts', 6000); await shot('28_m1_tasks')
  })
  await step('field', async () => {
    const ph = await ctx.browser().newContext({ viewport: { width: 390, height: 800 }, deviceScaleFactor: 2, isMobile: true })
    const q = await ph.newPage(); await q.goto(B + '/field'); await W(3000)
    await q.getByRole('button', { name: 'Send OTP' }).click(); await W(1500)
    const code = await q.locator('b.mono').innerText(); await q.locator('input[inputmode=numeric]').fill(code)
    await q.locator('input[type=checkbox]').check(); await q.locator('button.primary').last().click(); await W(6000)
    await q.screenshot({ path: (process.env.OUT || 'deck') + '/29_field.png' }); console.log('shot field'); await ph.close()
  })
  await step('m1stop', async () => { await fetch(B + '/api/poc/m1/stop', { method: 'POST', headers: A, body: '{}' }) })
  await step('m2', async () => {
    await go('/poc/m2', 7000); await shot('30_m2_start')
    await p.getByRole('button', { name: 'Accident' }).click(); await W(500)
    await p.getByRole('button', { name: "Use a shuttle's GPS" }).click(); await W(3000); await shot('31_m2_gps')
    await p.getByRole('button', { name: /Start incident/ }).click(); await W(10000); await shot('32_m2_impact')
    await p.getByRole('button', { name: /acknowledge/ }).first().click(); await W(4000); await shot('33_m2_plan')
    await p.getByRole('button', { name: 'Apply recommended plan' }).click(); await W(10000); await shot('34_m2_applied')
    await p.locator('button[data-explain^="Shows the full detail"]').click(); await W(3000); await shot('35_m2_detail')
    await p.evaluate(() => window.scrollTo(0, 99999)); await W(1000); await shot('36_m2_detail2')
  })
  await step('m2stop', async () => { await fetch(B + '/api/poc/m2/stop', { method: 'POST', headers: A, body: '{}' }) })
  await step('cam', async () => { await go('/va/density', 8000); await shot('40_cam') })
  await step('counts', async () => { await go('/poc/counts', 6000); await shot('41_counts') })
  await step('reg', async () => { await go('/poc/registers', 5000); await shot('42_reg') })
  await step('video', async () => { await go('/data/videos', 6000); await shot('43_video') })
  await b.close()
})()
