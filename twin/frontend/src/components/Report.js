// Export what a page shows – its maps (as pictures and as GeoJSON), key figures, charts and tables – as a report.
// Every TwinMap registers itself here; the Export button in the page header collects from the page that is open.
export const maps = new Set()

let me = null
export const getMe = () => (me = me || (() => {
  try {
    const t = localStorage.getItem('pdt_token')
    return t ? fetch('/api/org/me', { headers: { Authorization: 'Bearer ' + t } }).then((r) => (r.ok ? r.json() : null)).catch(() => null) : Promise.resolve(null)
  } catch { return Promise.resolve(null) }
})())

const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
const slug = (s) => String(s || 'report').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60) || 'report'
const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length)

function pageRoot() {
  return document.querySelector('.modal .page') || document.querySelector('#main .page') || document.querySelector('.console-main') || document.querySelector('#main') || document.body
}
const pageTitle = (root) => root.querySelector('.page-head h1')?.childNodes[0]?.textContent?.trim() || document.querySelector('.crumbs b')?.textContent || document.querySelector('.console-tabs .on')?.textContent || document.title
const cardTitle = (el) => el.closest('.card')?.querySelector(':scope > .card-title')?.innerText?.split('\n')[0]?.trim() || ''

// map picture: read the canvas right after a frame is drawn (MapLibre clears it afterwards)
export function snapshot(map) {
  return new Promise((resolve) => {
    let done = false
    const fin = (v) => { if (!done) { done = true; resolve(v) } }
    map.once('render', () => { try { fin(map.getCanvas().toDataURL('image/png')) } catch { fin(null) } })
    map.triggerRepaint()
    setTimeout(() => fin(null), 2500)
  })
}

function mapLayers(entry) {
  const out = []
  for (const L of entry.layers() || []) {
    if (!L || !L.data || typeof L.data !== 'object') continue
    const feats = L.data.type === 'FeatureCollection' ? L.data.features : L.data.type === 'Feature' ? [L.data] : []
    if (!feats?.length) continue
    out.push({ id: L.id, name: L.name || L.id, type: L.type, features: feats })
  }
  // the same data is often drawn twice (fill + outline): keep one copy
  const seen = new Set()
  return out.filter((l) => { const k = l.features; if (seen.has(k)) return false; seen.add(k); return true })
}

function geojsonOf(root) {
  const features = []
  for (const e of maps) {
    if (!root.contains(e.el) || !visible(e.el)) continue
    for (const l of mapLayers(e)) for (const f of l.features) features.push({ ...f, properties: { ...(f.properties || {}), _layer: l.name } })
  }
  return { type: 'FeatureCollection', name: pageTitle(root), features }
}

function cleanTable(t) {
  const c = t.cloneNode(true)
  c.querySelectorAll('select').forEach((s, i) => { const o = t.querySelectorAll('select')[i]; s.replaceWith(document.createTextNode(o?.selectedOptions?.[0]?.text || '')) })
  c.querySelectorAll('input').forEach((s, i) => { const o = t.querySelectorAll('input')[i]; s.replaceWith(document.createTextNode(o?.type === 'checkbox' ? (o.checked ? '✓' : '') : o?.value || '')) })
  c.querySelectorAll('button, svg, img, .actions').forEach((b) => b.remove())
  c.removeAttribute('style')
  c.querySelectorAll('[style]').forEach((x) => x.removeAttribute('style'))
  c.querySelectorAll('[class]').forEach((x) => x.removeAttribute('class'))
  return c
}

function tablesOf(root) {
  return [...root.querySelectorAll('table')].filter((t) => visible(t) && !t.closest('.maplibregl-map') && t.rows.length > 1)
    .map((t) => ({ title: cardTitle(t), html: cleanTable(t).outerHTML, table: cleanTable(t) }))
}

function kpisOf(root) {
  return [...root.querySelectorAll('.kpi')].filter(visible).map((k) => ({ label: k.querySelector('.label')?.innerText || '', value: k.querySelector('.value')?.innerText || '', sub: k.querySelector('.sub')?.innerText || '' }))
}

function chartsOf(root) {
  return [...root.querySelectorAll('.card svg')].filter((s) => visible(s) && s.getBoundingClientRect().width > 220 && s.getBoundingClientRect().height > 90 && !s.closest('button') && !s.closest('.maplibregl-map'))
    .map((s) => { const c = s.cloneNode(true); c.setAttribute('width', s.getBoundingClientRect().width); c.setAttribute('height', s.getBoundingClientRect().height); return { title: cardTitle(s), svg: new XMLSerializer().serializeToString(c) } })
}

function download(name, text, type) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([text], { type }))
  a.download = name
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(a.href), 5000)
}

export function exportGeoJSON() {
  const root = pageRoot()
  const g = geojsonOf(root)
  if (!g.features.length) return false
  download(`${slug(pageTitle(root))}.geojson`, JSON.stringify(g), 'application/geo+json')
  return true
}

export function exportTables() {
  const root = pageRoot()
  const ts = tablesOf(root)
  if (!ts.length) return false
  const html = `<html><head><meta charset="utf-8"></head><body>${ts.map((t) => `<h3>${esc(t.title)}</h3>${t.html}`).join('<br>')}</body></html>`
  download(`${slug(pageTitle(root))}.xls`, html, 'application/vnd.ms-excel')
  return true
}

export async function exportReport() {
  const root = pageRoot()
  const title = pageTitle(root)
  const user = (() => { try { return JSON.parse(localStorage.getItem('pdt_user') || 'null') } catch { return null } })()
  const who = await getMe()
  const clock = document.querySelector('.clock-btn, .tb-clock, .liveclock')?.innerText?.replace(/\s+/g, ' ').trim()
  const cr = document.querySelector('.crumbs')?.cloneNode(true)
  cr?.querySelector('.crumbs-x')?.remove()
  const crumbs = cr?.textContent?.replace(/\s*›\s*/g, ' › ').trim()
  const mapParts = []
  for (const e of maps) {
    if (!root.contains(e.el) || !visible(e.el)) continue
    const img = await snapshot(e.map)
    const c = e.map.getCenter()
    const ls = mapLayers(e)
    mapParts.push({ title: cardTitle(e.el), img, centre: `${c.lat.toFixed(5)}, ${c.lng.toFixed(5)} · zoom ${e.map.getZoom().toFixed(1)}`, layers: ls.map((l) => `${l.name} (${l.features.length})`) })
  }
  const kpis = kpisOf(root), charts = chartsOf(root), tables = tablesOf(root)
  const geo = geojsonOf(root)
  const stamp = new Date().toLocaleString('en-IN')
  const html = `<!doctype html><html><head><meta charset="utf-8"><title>${esc(title)} – report</title><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{font:13px/1.45 "Segoe UI",system-ui,sans-serif;color:#1b2533;margin:0;background:#eef2f7}
.sheet{max-width:1050px;margin:16px auto;background:#fff;padding:26px 30px;box-shadow:0 2px 10px rgba(0,0,0,.08)}
.hd{display:flex;justify-content:space-between;gap:16px;border-bottom:3px solid #1463c4;padding-bottom:10px;margin-bottom:14px}
.hd h1{margin:0;font-size:22px}.hd small{color:#5a6a80;display:block}
h2{font-size:15px;margin:18px 0 8px;color:#0d2b4e;border-left:4px solid #1463c4;padding-left:8px}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:8px}
.kpi{border:1px solid #dde3eb;border-radius:6px;padding:8px 10px}.kpi b{display:block;font-size:20px}.kpi span{color:#5a6a80;font-size:11.5px}
.map img{width:100%;border:1px solid #dde3eb;border-radius:4px}.map small{color:#5a6a80}
table{border-collapse:collapse;width:100%;font-size:11.5px;margin-bottom:6px}th,td{border:1px solid #cfd8e3;padding:4px 6px;text-align:left;vertical-align:top}
th{background:#1f3a5f;color:#fff}tr:nth-child(even) td{background:#f3f6fa}
.chart svg{max-width:100%;height:auto}.chart{border:1px solid #dde3eb;border-radius:6px;padding:6px;margin-bottom:8px}
.ft{margin-top:20px;border-top:1px solid #dde3eb;padding-top:8px;color:#5a6a80;font-size:11px;display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
.bar{position:sticky;top:0;background:#0d2b4e;padding:8px;display:flex;gap:8px;justify-content:center;z-index:2}
.bar button{font:inherit;padding:6px 14px;border-radius:6px;border:0;background:#2f8cff;color:#fff;cursor:pointer}.bar button.g{background:#3c5677}
@media print{.bar{display:none}body{background:#fff}.sheet{box-shadow:none;margin:0;max-width:none;padding:0}.map,.chart,table{break-inside:avoid}}
</style></head><body>
<div class="bar"><button onclick="print()">Print / Save as PDF</button><button class="g" onclick="dl('html')">Download report (HTML)</button>${geo.features.length ? '<button class="g" onclick="dl(\'geo\')">Download map data (GeoJSON)</button>' : ''}</div>
<div class="sheet">
<div class="hd"><div><h1>${esc(title)}</h1><small>${esc(crumbs || '')}</small></div>
<div style="text-align:right"><b>Rajamahendravaram – Kovvur Pushkaralu Authority</b><small>Pushkaralu Digital Twin · report</small><small>Prepared ${esc(stamp)}${clock ? ' · twin time ' + esc(clock) : ''}</small>
<small>By ${esc(user?.name || '')}${who?.level_name ? ' · ' + esc(who.level_name) : ''}${who?.area_label ? ' · area: ' + esc(who.area_label) : ''}</small></div></div>
${kpis.length ? `<h2>Key figures</h2><div class="kpis">${kpis.map((k) => `<div class="kpi"><span>${esc(k.label)}</span><b>${esc(k.value)}</b><span>${esc(k.sub)}</span></div>`).join('')}</div>` : ''}
${mapParts.map((m, i) => `<h2>Map${mapParts.length > 1 ? ' ' + (i + 1) : ''}${m.title ? ' – ' + esc(m.title) : ''}</h2><div class="map">${m.img ? `<img src="${m.img}" alt="map">` : '<p><i>Map picture not available (base map tiles from an outside server). The map data is in the GeoJSON download.</i></p>'}
<small>Centre ${esc(m.centre)}${m.layers.length ? ' · layers: ' + esc(m.layers.join(', ')) : ''}</small></div>`).join('')}
${charts.map((c) => `<h2>${esc(c.title || 'Chart')}</h2><div class="chart">${c.svg}</div>`).join('')}
${tables.map((t) => `<h2>${esc(t.title || 'Table')}</h2>${t.html}`).join('')}
<div class="ft"><span>Values marked SIM are simulated for the POC.</span><span>Map: © OpenStreetMap contributors and the other listed sources · CRS EPSG:4326</span><span>${esc(location.host)}</span></div>
</div>
<script>
const GEO=${JSON.stringify(geo).replace(/</g, '\\u003c')};
function dl(k){const a=document.createElement('a');const html='<!doctype html>'+document.documentElement.outerHTML;
a.href=URL.createObjectURL(new Blob([k==='geo'?JSON.stringify(GEO):html],{type:k==='geo'?'application/geo+json':'text/html'}));
a.download=${JSON.stringify(slug(title))}+(k==='geo'?'.geojson':'-report.html');document.body.appendChild(a);a.click();a.remove()}
</script></body></html>`
  const w = window.open('', '_blank')
  if (!w) { download(`${slug(title)}-report.html`, html, 'text/html'); return }
  w.document.open(); w.document.write(html); w.document.close()
}
