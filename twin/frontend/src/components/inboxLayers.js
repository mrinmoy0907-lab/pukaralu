// Map layers read from the data folders (pushkaralu_data/map_layers, camera lists, tables) – shared by every map.
import { auth } from '../api'

// quiet fetch: maps also show on screens without an operator sign-in (field view) – no redirect, just no folder layers
const get = (u) => (auth.token ? fetch(u, { headers: { Authorization: `Bearer ${auth.token}` } }).then((r) => (r.ok ? r.json() : null)).catch(() => null) : Promise.resolve(null))

let meta = null
const data = {}
export function loadInboxLayers(force = false) {
  if (force) { meta = null; for (const k of Object.keys(data)) delete data[k] }
  meta = meta || get('/api/inbox/layers').then((r) => {
    if (r?.status === 'scanning') setTimeout(refreshInbox, 6000)      // folders still being read at start-up
    return r?.layers || []
  })
  return meta
}
export function inboxLayerData(m, bbox) {
  if (m.big && bbox) return get(`/api/inbox/layers/${m.id}?bbox=${bbox.map((v) => v.toFixed(5)).join(',')}`)
  data[m.id] = data[m.id] || get(`/api/inbox/layers/${m.id}`).then((r) => { if (!r) delete data[m.id]; return r })
  return data[m.id]
}
export const refreshInbox = () => { loadInboxLayers(true); window.dispatchEvent(new CustomEvent('pdt-inbox')) }

const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
export function inboxTooltip(m) {
  return (p) => {
    const keys = Object.keys(p).filter((k) => !k.startsWith('_') && k !== 'name' && p[k] !== '' && p[k] != null).slice(0, 5)
    return `<b>${esc(p.name || m.name)}</b><br><span style="opacity:.75">${esc(m.purpose_label)} · ${esc(m.name)}</span>` +
      keys.map((k) => `<br>${esc(k)}: <b>${esc(String(p[k]).slice(0, 80))}</b>`).join('')
  }
}

const IS = (types) => ['match', ['geometry-type'], types, true, false]
/** MapLibre layer definitions for one folder layer (fill + outline, lines, points). */
export function inboxStyle(m, sid) {
  const col = m.kml_colours ? ['coalesce', ['get', '_c'], m.color] : m.color
  const outline = m.purpose === 'boundaries'
  return [
    { id: `ib-${m.id}-f`, type: 'fill', source: sid, filter: IS(['Polygon', 'MultiPolygon']), paint: { 'fill-color': col, 'fill-opacity': outline ? 0.02 : m.purpose === 'buildings' ? 0.55 : 0.28 } },
    { id: `ib-${m.id}-o`, type: 'line', source: sid, filter: IS(['Polygon', 'MultiPolygon']), paint: { 'line-color': col, 'line-width': outline ? 2.5 : 1.2, ...(outline ? { 'line-dasharray': [3, 2] } : {}) } },
    { id: `ib-${m.id}-l`, type: 'line', source: sid, filter: IS(['LineString', 'MultiLineString']), paint: { 'line-color': col, 'line-width': ['interpolate', ['linear'], ['zoom'], 11, 1.5, 17, 4] } },
    { id: `ib-${m.id}-p`, type: 'circle', source: sid, filter: IS(['Point', 'MultiPoint']), paint: { 'circle-color': col, 'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 3, 17, 7], 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.2 } },
  ]
}
