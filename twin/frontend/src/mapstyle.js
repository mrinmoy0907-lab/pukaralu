// Shared map layer definitions and colour scales
export const CLS_COLOR = { Normal: '#2ecc71', Moderate: '#f1c40f', High: '#e67e22', Critical: '#e74c3c' }
export const SEV_COLOR = { Low: '#2ecc71', Medium: '#f1c40f', High: '#e67e22', Critical: '#e74c3c' }
export const RISK_COLOR = { Green: '#2ecc71', Amber: '#f1c40f', Orange: '#e67e22', Red: '#e74c3c' }
// band-harmonisation table: one set of colours on every screen
export const BAND = [
  { level: 'Normal', colour: 'Green', hex: '#2ecc71', density: '< 2.0', capacity: '< 70 %', risk: '0–39' },
  { level: 'Moderate', colour: 'Amber', hex: '#f1c40f', density: '2.0 – 3.0', capacity: '70–90 %', risk: '40–59' },
  { level: 'High', colour: 'Orange', hex: '#e67e22', density: '3.0 – 4.0', capacity: '90–100 %', risk: '60–74' },
  { level: 'Critical', colour: 'Red', hex: '#e74c3c', density: '≥ 4.0', capacity: '> 100 %', risk: '75–100' },
]
export const riskExpr = (key = 'color') => ['match', ['get', key], 'Red', '#e74c3c', 'Orange', '#e67e22', 'Amber', '#f1c40f', '#2ecc71']

// voice-avatar → map action bus (survives navigation to the Live Monitor)
export function sendMapActions(actions) {
  try { sessionStorage.setItem('pdt_voice_actions', JSON.stringify({ t: Date.now(), actions })) } catch {}
  window.dispatchEvent(new CustomEvent('pdt-map-actions', { detail: actions }))
}
export function takePendingActions() {
  try {
    const v = JSON.parse(sessionStorage.getItem('pdt_voice_actions') || 'null')
    sessionStorage.removeItem('pdt_voice_actions')
    return v && Date.now() - v.t < 15000 ? v.actions : null
  } catch { return null }
}
export const AOI = {
  'AOI-1': { center: [81.7685, 17.0040], zoom: 15.4 },
  'AOI-2': { center: [81.7380, 17.0160], zoom: 17.1 },
  POC: { center: [81.7860, 16.9920], zoom: 13.4 },
}
export const fc = (features) => ({ type: 'FeatureCollection', features })
export const pt = (lon, lat, props = {}) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [lon, lat] }, properties: props })

// twin base colours per theme: the light theme sits on ortho imagery, the dark one on a dark street map
const PAL = {
  light: { water: '#2f6db5', waterOp: 0.85, ground: '#dfe6ee', groundOp: 0.5, steps: '#d9b77a', stepsOp: 0.6, road: '#b9c3cf', lane: '#cfd6df',
    zoneLine: '#ffffff', bldg: '#cdd3db', bldgOp: 0.75, temple: '#e0a93b', bldg3d: '#ece7dd' },
  dark: { water: '#1d4f7a', waterOp: 0.85, ground: '#1a2a40', groundOp: 0.55, steps: '#8d7b62', stepsOp: 0.55, road: '#3c4f6b', lane: '#2a3a52',
    zoneLine: '#4b6a96', bldg: '#3b4a60', bldgOp: 0.9, temple: '#b58a34', bldg3d: '#55657d' },
}
export const pal = () => PAL[document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light']

export function baseLayers(L, { threeD = false, network = true, buildings = true, steps = true, zones = true, zoneOutline } = {}) {
  if (!L) return []
  const c = pal()
  const out = [
    { id: 'water', type: 'fill', data: L.water, paint: { 'fill-color': c.water, 'fill-opacity': c.waterOp } },
  ]
  if (zones) out.push({ id: 'zones-base', type: 'fill', data: L.walkable, paint: { 'fill-color': c.ground, 'fill-opacity': c.groundOp } })
  if (steps) out.push({ id: 'steps', type: 'fill', data: L.steps, paint: { 'fill-color': c.steps, 'fill-opacity': c.stepsOp } })
  if (network) out.push(
    { id: 'net', type: 'line', data: L.network, paint: { 'line-color': ['case', ['get', 'vehicle'], c.road, c.lane], 'line-opacity': 0.85, 'line-width': ['interpolate', ['linear'], ['zoom'], 14, ['case', ['get', 'vehicle'], 1.2, 0.5], 18, ['case', ['get', 'vehicle'], 6, 2.5]] } },
  )
  if (zones) out.push({ id: 'zones-line', type: 'line', data: L.zones, paint: { 'line-color': zoneOutline || c.zoneLine, 'line-width': 1.2, 'line-dasharray': [2, 1] } })
  if (buildings) out.push(threeD
    ? { id: 'bldg3d', type: 'fill-extrusion', data: L.buildings, paint: { 'fill-extrusion-color': ['case', ['==', ['get', 'use'], 'temple'], c.temple, c.bldg3d], 'fill-extrusion-height': ['get', 'height_m'], 'fill-extrusion-opacity': 0.92 },
      tooltip: (p) => p.name ? `<b>${p.name}</b><br>${p.height_m} m` : null }
    : { id: 'bldg', type: 'fill', data: L.buildings, paint: { 'fill-color': ['case', ['==', ['get', 'use'], 'temple'], c.temple, c.bldg], 'fill-opacity': c.bldgOp },
      tooltip: (p) => p.name ? `<b>${p.name}</b>` : null })
  return out
}

export function zonesLive(L, state, key = 'cls') {
  if (!L || !state) return L ? L.zones : null
  return fc(L.zones.features.map((f) => {
    const z = state.zones[f.properties.id] || {}
    return { ...f, properties: { ...f.properties, d: z.d, cls: z.st ? 'Stale' : z.cls, cov: z.cov, tr: z.tr, rc: z.rc, r: z.r, c: z.c, lc: !!z.lc, use: z.use,
      ed: z.est?.density, ep: z.est?.people, em: z.est?.measured_pct, ec: z.est?.confidence, eo: !!z.est?.only_estimated } }
  }))
}

export const zoneFill = (opacity = 0.28) => ({
  'fill-color': ['match', ['get', 'cls'], 'Normal', CLS_COLOR.Normal, 'Moderate', CLS_COLOR.Moderate, 'High', CLS_COLOR.High, 'Critical', CLS_COLOR.Critical, '#7f8c8d'],
  'fill-opacity': opacity,
})

export const heatPaint = {
  'heatmap-weight': ['interpolate', ['linear'], ['get', 'v'], 0, 0, 0.5, 0.2, 1.5, 0.45, 3, 0.75, 4.5, 1],
  'heatmap-intensity': ['interpolate', ['linear'], ['zoom'], 14, 1.2, 16, 1.6, 18, 2.4],
  'heatmap-radius': ['interpolate', ['exponential', 2], ['zoom'], 14, 4, 16, 11, 18, 36],
  'heatmap-color': ['interpolate', ['linear'], ['heatmap-density'], 0, 'rgba(0,0,0,0)', 0.15, 'rgba(44,123,182,0.5)', 0.35, '#2ecc71', 0.55, '#f1c40f', 0.75, '#e67e22', 0.95, '#e74c3c'],
  'heatmap-opacity': 0.82,
}

// whole-area estimate (cells no camera sees): same colours, fainter, so measured and estimated stay distinguishable
export const heatPaintEst = { ...heatPaint, 'heatmap-opacity': 0.38 }

export function heatEstData(heat) {
  return fc((heat || []).map(([lon, lat, v, c]) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [lon, lat] }, properties: { v, c } })))
}

export function heatData(heat) {
  return fc((heat || []).map(([lon, lat, v]) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [lon, lat] }, properties: { v } })))
}

export const fmtTime = (iso) => (iso ? iso.slice(11, 16) : '—')
export const fmtTimeS = (iso) => (iso ? iso.slice(11, 19) : '—')
