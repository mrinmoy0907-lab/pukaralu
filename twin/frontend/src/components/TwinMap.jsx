import React, { useEffect, useRef, useState } from 'react'
import maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import Icon from './Icon'
import { getTheme, cssVar } from '../theme'
import { loadInboxLayers, inboxLayerData, inboxStyle, inboxTooltip } from './inboxLayers'
import FolderLayers from './FolderLayers'
import { maps as reportMaps, getMe } from './Report'

// ---- shared open-map settings (basemap / terrain / real buildings) – one choice for every map, remembered per browser
const PREF_KEY = 'pdt_mapprefs3'          // v3: basemap follows the theme (ortho imagery in the light theme, dark streets in control-room)
const DEFAULT_PREFS = { basemap: 'auto', opacity: null, terrain: null, dem: 'auto', images: null, models: true, tiles3d: [], exaggeration: 1.5, buildings: false, labels: true, overlay: 'none', coords: true, threeD: false, inbox: [] }
const BASE_CHOICES = [  // the six most useful, as swatches; the rest are in the list under them
  ['esri-imagery', 'Ortho imagery', 'linear-gradient(135deg,#4d5b3a,#8a7f5c 45%,#5e6d4c)'], ['osm', 'Street map', 'linear-gradient(135deg,#f2efe9,#fff 50%,#e8d6b0)'],
  ['carto', 'Light', 'linear-gradient(135deg,#f5f5f3,#e3e7ea)'], ['carto-dark', 'Dark', 'linear-gradient(135deg,#1d2430,#2e3846)'],
  ['topo', 'Terrain', 'linear-gradient(135deg,#dfe8c8,#c9b98f 60%,#f0ead6)'], ['none', 'Twin only', 'repeating-linear-gradient(45deg,var(--panel-2) 0 6px,var(--line-2) 6px 12px)']]
export const effectiveBasemap = (p = getMapPrefs()) => (p.basemap === 'auto' ? (getTheme() === 'dark' ? 'carto-dark' : 'esri-imagery') : p.basemap)
const effectiveOpacity = (p, id) => p.opacity ?? (id === 'carto-dark' ? 0.6 : 1)
// global camera moves (top-bar search, area selector) reach every mounted map
let mounted = 0
export const mapsMounted = () => mounted > 0
export function flyTo(center, zoom) { window.dispatchEvent(new CustomEvent('pdt-fly', { detail: { center, zoom } })) }
export function getMapPrefs() { try { return { ...DEFAULT_PREFS, ...JSON.parse(localStorage.getItem(PREF_KEY) || '{}') } } catch { return { ...DEFAULT_PREFS } } }
export function setMapPrefs(p) { const v = { ...getMapPrefs(), ...p }; try { localStorage.setItem(PREF_KEY, JSON.stringify(v)) } catch {} window.dispatchEvent(new CustomEvent('pdt-mapprefs', { detail: v })) }
function useMapPrefs() {
  const [p, setP] = useState(getMapPrefs)
  useEffect(() => { const h = (e) => setP(e.detail); window.addEventListener('pdt-mapprefs', h); return () => window.removeEventListener('pdt-mapprefs', h) }, [])
  return p
}
// public endpoints, plain fetch: no token needed (the field view has a different one) and no login redirect on errors
const getJSON = (u) => fetch(u).then((r) => (r.ok ? r.json() : null)).catch(() => null)
let catalogue = null
const loadCatalogue = () => (catalogue = catalogue || getJSON('/api/opendata'))
// department elevation models / orthophotos / 3D models from the data folders (sign-in needed; the field view has none)
const sessionToken = () => { try { return localStorage.getItem('pdt_token') } catch { return null } }
const tok = (u) => { const t = sessionToken(); return t ? u + (u.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(t) : u }
let terrainSrc = null
const loadTerrainSources = () => (terrainSrc = terrainSrc || (sessionToken() ? getJSON(tok('/api/terrain/sources')) : Promise.resolve(null)))
export const resetTerrainSources = () => { terrainSrc = null; window.dispatchEvent(new CustomEvent('pdt-terrain')) }
// which elevation model the map uses: 'auto' = the finest department DEM if there is one, else the global SRTM
export function pickDem(src, choice) {
  const dems = src?.dems || []
  if (choice && choice.startsWith('qm:')) { const q = (src?.tiles3d || []).find((x) => 'qm:' + x.id === choice && x.kind === 'quantized-mesh'); if (q) return { ...q, qm: true, sig: q.root } }
  if (choice && choice !== 'auto') { if (choice === 'srtm') return null; const d = dems.find((x) => x.id === choice); if (d) return d }
  return dems[0] || null
}
// terrain on/off: as the user set it; never set → on when a department DEM exists (it then sits under every map)
export const terrainOn = (prefs, src) => (prefs.terrain == null ? !!(src?.dems || []).length : !!prefs.terrain)
// quantized-mesh terrain services (maplibre-gl-3dtiles-terrain + @here/quantized-mesh-decoder, loaded on first use)
const qmSpec = {}
async function loadQm(svc) {
  const [{ loadQuantizedMeshDataset, registerQuantizedMeshTerrain }, dec] = await Promise.all([import('maplibre-gl-3dtiles-terrain'), import('@here/quantized-mesh-decoder')])
  const ds = await loadQuantizedMeshDataset(location.origin + tok(svc.root), { attribution: svc.attribution || svc.name })
  const raw = ds.tileUrl
  ds.tileUrl = (z, x, y) => tok(raw(z, x, y))              // every tile is signed in through the portal
  const { sourceSpec } = registerQuantizedMeshTerrain(maplibregl, { dataset: ds, decode: dec.default || dec.decode || dec, protocol: 'qm-' + svc.id })
  return sourceSpec
}
let placeLabels = null
const loadLabels = () => (placeLabels = placeLabels || getJSON('/api/labels').then((x) => x || []))
// zoom at which each label rank appears (1 = river, kunds, ghats, key temples; 2 = roads, chowks, hospitals, zones; 3 = minor)
const RANK_ZOOM = { 1: 13.2, 2: 15.2, 3: 16.6 }
const LABEL_STYLE = { water: 'lbl-water', landmark: 'lbl-landmark', road: 'lbl-road', zone: 'lbl-zone', transport: 'lbl-place', area: 'lbl-place', place: 'lbl-place' }
let realBldg = null
const loadRealBuildings = () => (realBldg = realBldg || Promise.all(['AOI-1', 'AOI-2'].map((a) => getJSON(`/api/opendata/buildings?aoi=${a}`)))
  .then((r) => ({ type: 'FeatureCollection', features: r.flatMap((x) => x?.features || []) })))
// tiles are served (and cached) by the portal itself – works behind company proxies and offline once viewed
const abs = (tiles) => tiles.map((u) => (u.startsWith('/') ? location.origin + u : u))
// Tiles go through the portal cache when the server can reach the provider; otherwise the browser loads them directly
// (on company laptops the browser often has the Windows proxy while Python does not).
const tileRoute = {}
function resolveTiles(entry) {
  if (!entry?.tiles) return Promise.resolve(null)
  if (!entry.upstream) return Promise.resolve(abs(entry.tiles))
  if (!tileRoute[entry.id]) {
    const probe = abs(entry.tiles)[0].replace('{z}', '3').replace('{x}', '5').replace('{y}', '3')
    tileRoute[entry.id] = fetch(probe).then((r) => (r.ok ? abs(entry.tiles) : [entry.upstream])).catch(() => [entry.upstream])
  }
  return tileRoute[entry.id]
}
export const resetRealBuildings = () => { realBldg = null; catalogue = null; setMapPrefs({}) }

/**
 * Thin declarative wrapper around MapLibre GL.
 * layers: [{ id, type, data (GeoJSON), paint, layout, filter, onClick(feature, lngLat), tooltip(props) => html }]
 */
export default function TwinMap({ center = [81.7672, 17.0068], zoom = 16, pitch = 0, bearing = 0, layers = [], onClick, basemap,
  fit, flyTo, style, className = '', drawing = false, children, onMove, toggles, sizer = true, tiles3d: only3d }) {
  const sz = useMapResize(zoom, style, sizer)
  const ref = useRef(null)
  const mapRef = useRef(null)
  const [ready, setReady] = useState(false)
  const handlers = useRef({})
  const layerState = useRef({})
  const popup = useRef(null)
  const onClickRef = useRef(onClick)
  const prefs = useMapPrefs()
  const [cat, setCat] = useState(null)
  const [panel, setPanel] = useState(false)
  const [cursor, setCursor] = useState(null)
  const [centre, setCentre] = useState(center)
  useEffect(() => { loadCatalogue().then(setCat) }, [])
  const [tsrc, setTsrc] = useState(null)
  useEffect(() => {
    const go = () => loadTerrainSources().then(setTsrc)
    const again = () => { terrainSrc = null; go() }
    go(); window.addEventListener('pdt-terrain', go); window.addEventListener('pdt-inbox', again)
    return () => { window.removeEventListener('pdt-terrain', go); window.removeEventListener('pdt-inbox', again) }
  }, [])
  const demPick = pickDem(tsrc, prefs.dem)
  const [qmTick, setQmTick] = useState(0)
  const terr = terrainOn(prefs, tsrc)
  onClickRef.current = onClick
  // layers from the data folders (on / off per browser, same choice on every map)
  const [ibMeta, setIbMeta] = useState([])
  useEffect(() => {
    const load = () => loadInboxLayers().then(setIbMeta)
    load(); window.addEventListener('pdt-inbox', load); return () => window.removeEventListener('pdt-inbox', load)
  }, [])
  const ibOn = (prefs.inbox || []).filter((id) => ibMeta.some((m) => m.id === id))
  const ibKey = ibOn.join(',')
  const layersRef = useRef(layers)
  layersRef.current = layers
  useEffect(() => {
    const map = mapRef.current
    if (!ready) return undefined
    let stop = false
    const want = new Set(ibOn)
    // remove layers switched off
    for (const L of map.getStyle().layers || []) {
      const m = /^ib-(.+)-[folp]$/.exec(L.id)
      if (m && !want.has(m[1])) { map.removeLayer(L.id); delete handlers.current[L.id] }
    }
    for (const id of Object.keys(map.getStyle().sources || {})) if (id.startsWith('ibsrc-') && !want.has(id.slice(6))) map.removeSource(id)
    const bbox = () => { const b = map.getBounds(); return [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()] }
    const put = (m, fc) => {
      if (stop || !fc) return
      const sid = 'ibsrc-' + m.id
      if (!map.getSource(sid)) map.addSource(sid, { type: 'geojson', data: fc })
      else map.getSource(sid).setData(fc)
      const before = (layersRef.current || []).find((L) => L && map.getLayer(L.id))?.id
      for (const def of inboxStyle(m, sid)) {
        if (!map.getLayer(def.id)) map.addLayer(def, before)
        handlers.current[def.id] = { tooltip: inboxTooltip(m) }
      }
    }
    const metas = ibMeta.filter((m) => want.has(m.id))
    for (const m of metas) inboxLayerData(m, m.big ? bbox() : null).then((fc) => put(m, fc))
    const big = metas.filter((m) => m.big)
    const onMoveEnd = () => { for (const m of big) inboxLayerData(m, bbox()).then((fc) => put(m, fc)) }
    if (big.length) map.on('moveend', onMoveEnd)
    return () => { stop = true; if (big.length) map.off('moveend', onMoveEnd) }
  }, [ready, ibKey, ibMeta])

  useEffect(() => {
    const map = new maplibregl.Map({
      container: ref.current,
      style: { version: 8, sources: {}, layers: [{ id: 'bg', type: 'background', paint: { 'background-color': cssVar('--map-bg') || '#e7ecf1' } }] },
      center, zoom, pitch: pitch || (getMapPrefs().threeD ? 55 : 0), bearing, attributionControl: false, maxPitch: 75, antialias: true,
    })
    mounted++
    const onFly = (e) => map.flyTo({ center: e.detail.center, zoom: e.detail.zoom || map.getZoom(), duration: 1100 })
    window.addEventListener('pdt-fly', onFly)
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-right')
    map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-left')
    map.addControl(new maplibregl.AttributionControl({ compact: true, customAttribution: 'Base © OpenStreetMap contributors, Overture Maps, Google/Microsoft buildings · zones indicative, feeds SIM' }))
    popup.current = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 8, maxWidth: '320px' })
    map.on('load', () => setReady(true))
    map.on('error', (e) => console.warn('map error', e?.error?.message || e))
    map.on('click', (e) => {
      const ids = Object.keys(handlers.current).filter((id) => map.getLayer(id) && handlers.current[id].onClick)
      if (ids.length) {
        const feats = map.queryRenderedFeatures(e.point, { layers: ids })
        if (feats.length) {
          const f = feats[0]
          handlers.current[f.layer.id].onClick(f, e.lngLat, e)
          return
        }
      }
      onClickRef.current && onClickRef.current(e.lngLat, e)
    })
    map.on('mousemove', (e) => {
      setCursor([e.lngLat.lng, e.lngLat.lat])
      const ids = Object.keys(handlers.current).filter((id) => map.getLayer(id) && (handlers.current[id].tooltip || handlers.current[id].onClick))
      const feats = ids.length ? map.queryRenderedFeatures(e.point, { layers: ids }) : []
      map.getCanvas().style.cursor = feats.length ? 'pointer' : ''
      const f = feats.find((x) => handlers.current[x.layer.id].tooltip)
      if (f) {
        const html = handlers.current[f.layer.id].tooltip(f.properties, f)
        if (html) { popup.current.setLngLat(e.lngLat).setHTML(html).addTo(map); return }
      }
      popup.current.remove()
    })
    map.on('moveend', () => {
      const c = map.getCenter(); setCentre([c.lng, c.lat, map.getZoom()])
      // MapLibre 4.7: an animation interrupted while terrain is on can leave the centre elevation frozen at 0, which puts
      // the camera under the ground at high zoom (blank map). Release it whenever the camera comes to rest.
      if (map.getTerrain() && map._elevationFreeze && !map.isMoving()) { map._elevationFreeze = false; map.triggerRepaint() }
      onMove && onMove(map)
    })
    mapRef.current = map
    const entry = { map, el: ref.current, layers: () => layersRef.current }
    reportMaps.add(entry)
    const ro = new ResizeObserver(() => map.resize())
    ro.observe(ref.current)
    return () => { reportMaps.delete(entry); mounted--; window.removeEventListener('pdt-fly', onFly); ro.disconnect(); map.remove() }
  }, [])

  // open basemap (needs internet) – legacy `basemap` prop forces OSM
  const bmId = basemap ? 'osm' : effectiveBasemap(prefs)
  const bmOpacity = effectiveOpacity(prefs, bmId)
  useEffect(() => {
    const map = mapRef.current
    if (!ready) return
    const cur = map.__bm
    if (cur && cur !== bmId) { if (map.getLayer('basemap')) map.removeLayer('basemap'); if (map.getSource('basemap')) map.removeSource('basemap'); map.__bm = null }
    const bm = cat?.basemaps?.find((b) => b.id === bmId) || (bmId === 'osm' ? { tiles: ['/api/tiles/osm/{z}/{x}/{y}'], max: 19, attribution: '© OpenStreetMap contributors' } : null)
    if (bm?.tiles && !map.getSource('basemap') && map.__bmPending !== bmId) {
      map.__bmPending = bmId
      resolveTiles(bm).then((tiles) => {
        map.__bmPending = null
        if (!tiles || map.getSource('basemap') || (basemap ? 'osm' : effectiveBasemap()) !== bmId) return
        map.addSource('basemap', { type: 'raster', tiles, tileSize: 256, attribution: bm.attribution, maxzoom: bm.max || 19 })
        map.addLayer({ id: 'basemap', type: 'raster', source: 'basemap', paint: { 'raster-opacity': effectiveOpacity(getMapPrefs(), bmId) } }, map.getStyle().layers[1]?.id)
        map.__bm = bmId
      })
    }
    if (map.getLayer('basemap')) map.setPaintProperty('basemap', 'raster-opacity', bmOpacity)
    // when a basemap is on, thin out the twin's own ground so the real map shows through
    for (const id of ['zones-base', 'water']) if (map.getLayer(id)) map.setPaintProperty(id, 'fill-opacity', bm?.tiles ? (id === 'water' ? 0.3 : 0.08) : (id === 'water' ? 0.85 : 0.55))
  }, [bmId, bmOpacity, ready, cat, layers])

  // open terrain (AWS Terrain Tiles, terrarium encoding) – drapes every layer in 3D, plus hillshade
  useEffect(() => {
    const map = mapRef.current
    if (!ready) return
    const srtm = cat?.terrain || { tiles: ['/api/tiles/terrain/{z}/{x}/{y}'], max: 15, attribution: 'Terrain: Mapzen / AWS Open Data' }
    // a department DEM is served by the portal in the same terrarium encoding, filled with SRTM outside its extent
    if (terr && demPick?.qm && !qmSpec[demPick.id]) {      // quantized-mesh terrain (layer.json): resampled to raster-dem in the browser
      let stop = false
      loadQm(demPick).then((spec) => { if (!stop) { qmSpec[demPick.id] = spec; setQmTick((x) => x + 1) } }).catch((e) => console.warn('quantized-mesh terrain', e))
      return () => { stop = true }
    }
    const t = demPick?.qm ? { qm: qmSpec[demPick.id], max: qmSpec[demPick.id].maxzoom, attribution: qmSpec[demPick.id].attribution }
      : demPick ? { tiles: demPick.tiles.map(tok), max: demPick.maxzoom, attribution: `Terrain: ${demPick.name} (department, ${demPick.resolution_m} m) + SRTM` } : srtm
    const key = demPick ? demPick.id + ':' + demPick.sig : 'srtm'
    if (terr && map.__demKey && map.__demKey !== key) {              // another elevation model chosen: swap the sources
      map.setTerrain(null)
      if (map.getLayer('hillshade')) map.removeLayer('hillshade')
      for (const id of ['dem', 'dem-hs']) if (map.getSource(id)) map.removeSource(id)
    }
    if (terr) {
      map.__demKey = key
      if (!map.getSource('dem')) map.addSource('dem', t.qm ? { ...t.qm } : { type: 'raster-dem', tiles: abs(t.tiles), encoding: 'terrarium', tileSize: 256, maxzoom: t.max || 15, attribution: t.attribution })
      if (!map.getSource('dem-hs')) map.addSource('dem-hs', t.qm ? { ...t.qm, attribution: undefined } : { type: 'raster-dem', tiles: abs(t.tiles), encoding: 'terrarium', tileSize: 256, maxzoom: t.max || 15 })
      if (!map.getLayer('hillshade')) map.addLayer({ id: 'hillshade', type: 'hillshade', source: 'dem-hs', paint: { 'hillshade-exaggeration': 0.35, 'hillshade-shadow-color': '#000' } }, map.getStyle().layers[map.getLayer('basemap') ? 2 : 1]?.id)
      map.setTerrain({ source: 'dem', exaggeration: prefs.exaggeration })
      if (!map.isMoving()) { map._elevationFreeze = false; map.triggerRepaint() }
    } else if (map.getSource('dem')) {
      map.setTerrain(null)
      map.__demKey = null
      if (map.getLayer('hillshade')) map.removeLayer('hillshade')
      for (const id of ['dem', 'dem-hs']) if (map.getSource(id)) map.removeSource(id)
    }
  }, [terr, demPick?.id, demPick?.sig, prefs.exaggeration, ready, cat, qmTick])

  // department orthophotos (above the base map, under the twin layers)
  useEffect(() => {
    const map = mapRef.current
    if (!ready) return
    const imgs = tsrc?.images || []
    const on = prefs.images == null ? imgs.map((i) => i.id) : prefs.images
    for (const im of imgs) {
      const lid = 'img-' + im.id
      if (on.includes(im.id)) {
        if (!map.getSource(lid)) map.addSource(lid, { type: 'raster', tiles: abs(im.tiles.map(tok)), tileSize: 256, maxzoom: im.maxzoom, bounds: im.bounds, attribution: `${im.name} (department)` })
        if (!map.getLayer(lid)) {
          // right above the base map (or the background when there is none), under hillshade and every twin layer
          const st = map.getStyle().layers
          let i = st.findIndex((l) => l.id === 'basemap')
          if (i < 0) i = st.findIndex((l) => l.id === 'bg')
          while (st[i + 1] && st[i + 1].id.startsWith('img-')) i++
          map.addLayer({ id: lid, type: 'raster', source: lid, paint: { 'raster-opacity': 1 } }, st[i + 1]?.id)
        }
      } else {
        if (map.getLayer(lid)) map.removeLayer(lid)
        if (map.getSource(lid)) map.removeSource(lid)
      }
    }
  }, [tsrc, prefs.images, ready, bmId])

  // 3D mesh models (three.js, loaded only when there is a model to show)
  const optsRef = useRef({})
  optsRef.current = { token: sessionToken(), terrain: terr, exaggeration: prefs.exaggeration }
  useEffect(() => {
    const map = mapRef.current
    if (!ready) return
    const ms = tsrc?.models || []
    if (map.getLayer('models3d')) map.removeLayer('models3d')
    if (prefs.models && ms.length) {
      import('./models3d').then(({ modelsLayer }) => { if (!map.getLayer('models3d') && mapRef.current === map) map.addLayer(modelsLayer(ms, () => optsRef.current)) })
    }
  }, [tsrc, prefs.models, ready])

  // 3D Tiles services (tileset.json) switched on in the Layers menu
  // only3d: a map that shows just these tilesets (e.g. the preview on Data Sources) – the shared Layers choice is not changed
  const tilesOn = (tsrc?.tiles3d || []).filter((x) => x.kind === '3dtiles' && (only3d || prefs.tiles3d || []).includes(x.id))
  const tilesKey = tilesOn.map((x) => x.id).join(',')
  useEffect(() => {
    const map = mapRef.current
    if (!ready) return
    if (map.getLayer('tiles3d')) map.removeLayer('tiles3d')
    if (tilesOn.length) import('./tiles3d').then(({ tilesLayer }) => { if (!map.getLayer('tiles3d') && mapRef.current === map) map.addLayer(tilesLayer(tilesOn, () => optsRef.current)) })
  }, [tilesKey, ready])

  // allotted area of the signed-in user
  useEffect(() => {
    const map = mapRef.current
    if (!ready) return
    getMe().then((me) => {
      const f = me?.area_feature
      if (!f || me.level === 'admin' || f.properties?.label === 'Whole mela area' || map.getSource('my-area')) return
      map.addSource('my-area', { type: 'geojson', data: f })
      map.addLayer({ id: 'my-area', type: 'line', source: 'my-area', paint: { 'line-color': '#f5a623', 'line-width': 2.5, 'line-dasharray': [4, 2], 'line-opacity': 0.9 } })
      handlers.current['my-area'] = { tooltip: () => `<b>Your allotted area</b><br>${f.properties.label}` }
    })
  }, [ready])

  // real 3D buildings (OSM / Google / Microsoft / Overture, loaded on the Data Sources page)
  useEffect(() => {
    const map = mapRef.current
    if (!ready) return
    if (!prefs.buildings) { if (map.getLayer('real-bldg')) map.removeLayer('real-bldg'); if (map.getSource('real-bldg')) map.removeSource('real-bldg'); return }
    let stop = false
    loadRealBuildings().then((fc) => {
      if (stop || !fc.features.length) return
      if (!map.getSource('real-bldg')) map.addSource('real-bldg', { type: 'geojson', data: fc })
      else if (map.__rb !== fc) map.getSource('real-bldg').setData(fc)
      map.__rb = fc
      if (!map.getLayer('real-bldg')) map.addLayer({ id: 'real-bldg', type: 'fill-extrusion', source: 'real-bldg',
        paint: { 'fill-extrusion-color': ['match', ['get', 'height_src'], 'estimated', '#8e9aaf', '#c9b38f'], 'fill-extrusion-height': ['get', 'height_m'], 'fill-extrusion-opacity': 0.8 } })
      handlers.current['real-bldg'] = { tooltip: (p) => `<b>${p.name || 'Building'}</b> ${p.use && p.use !== 'yes' ? '· ' + p.use : ''}<br>${p.height_m} m (${p.height_src}) · ${p.source}` }
    })
    return () => { stop = true }
  }, [prefs.buildings, ready, layers])

  // label overlay tiles (street / place names) drawn ABOVE all twin layers
  useEffect(() => {
    const map = mapRef.current
    if (!ready) return
    const ov = cat?.overlays?.find((o) => o.id === prefs.overlay)
    if (map.__ov && map.__ov !== prefs.overlay) { if (map.getLayer('overlay')) map.removeLayer('overlay'); if (map.getSource('overlay')) map.removeSource('overlay'); map.__ov = null }
    if (ov && !map.getSource('overlay') && map.__ovPending !== ov.id) {
      map.__ovPending = ov.id
      resolveTiles(ov).then((tiles) => {
        map.__ovPending = null
        if (!tiles || map.getSource('overlay') || getMapPrefs().overlay !== ov.id) return
        map.addSource('overlay', { type: 'raster', tiles, tileSize: 256, attribution: ov.attribution, maxzoom: ov.max || 20 })
        map.addLayer({ id: 'overlay', type: 'raster', source: 'overlay' })
        map.__ov = ov.id
      })
    }
    if (map.getLayer('overlay')) { try { map.moveLayer('overlay') } catch {} }
  }, [prefs.overlay, ready, cat, layers])

  // offline place names (bundled OSM / Overture names + zone names) as HTML labels – no tiles, no glyph server needed
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !prefs.labels) return
    let markers = [], stop = false
    const update = () => {
      const z = map.getZoom()
      for (const { m, l } of markers) m.getElement().style.display = z >= RANK_ZOOM[l.rank] - (l.kind === 'zone' ? 0.6 : 0) ? '' : 'none'
    }
    loadLabels().then((ls) => {
      if (stop) return
      markers = ls.map((l) => {
        const el = document.createElement('div')
        el.className = 'maplbl ' + (LABEL_STYLE[l.kind] || 'lbl-place') + ' r' + l.rank
        el.textContent = (l.kind === 'water' ? '≈ ' : l.kind === 'landmark' ? '◆ ' : '') + l.name
        el.title = `${l.name} (${l.kind}, ${l.lat.toFixed(5)} N ${l.lon.toFixed(5)} E)`
        return { m: new maplibregl.Marker({ element: el, anchor: 'center' }).setLngLat([l.lon, l.lat]).addTo(map), l }
      })
      update()
    })
    map.on('zoomend', update)
    return () => { stop = true; map.off('zoomend', update); markers.forEach(({ m }) => m.remove()) }
  }, [prefs.labels, ready])

  useEffect(() => {
    const map = mapRef.current
    if (!ready) return
    if (drawing) map.doubleClickZoom.disable(); else map.doubleClickZoom.enable()
  }, [drawing, ready])

  // declarative layer sync
  useEffect(() => {
    const map = mapRef.current
    if (!ready) return
    const wanted = new Set()
    let prev = null // eslint-disable-line no-unused-vars
    for (const L0 of layers) {
      if (!L0 || !L0.data) continue
      const L = adapt3D(L0, prefs.threeD)
      if (map.getLayer(L.id) && map.getLayer(L.id).type !== L.type) { map.removeLayer(L.id); delete layerState.current[L.id] }
      wanted.add(L.id)
      const sid = 'src-' + L.id
      const st = layerState.current[L.id] || {}
      const src = map.getSource(sid)
      if (!src) map.addSource(sid, { type: 'geojson', data: L.data })
      else if (st.data !== L.data) src.setData(L.data)
      if (!map.getLayer(L.id)) {
        const def = { id: L.id, type: L.type, source: sid, paint: L.paint || {}, layout: L.layout || {} }
        if (L.filter) def.filter = L.filter
        if (L.minzoom) def.minzoom = L.minzoom
        map.addLayer(def)
      } else {
        const pj = JSON.stringify(L.paint || {})
        if (st.paint !== pj) for (const [k, v] of Object.entries(L.paint || {})) map.setPaintProperty(L.id, k, v)
        const lj = JSON.stringify(L.layout || {})
        if (st.layout !== lj) for (const [k, v] of Object.entries(L.layout || {})) map.setLayoutProperty(L.id, k, v)
        const fj = JSON.stringify(L.filter || null)
        if (st.filter !== fj) map.setFilter(L.id, L.filter || null)
      }
      prev = L.id
      layerState.current[L.id] = { data: L.data, paint: JSON.stringify(L.paint || {}), layout: JSON.stringify(L.layout || {}), filter: JSON.stringify(L.filter || null) }
      handlers.current[L.id] = { onClick: L.onClick, tooltip: L.tooltip }
    }
    const order = layers.filter((L) => L && L.data).map((L) => L.id).join('|')
    if (order !== layerState.order) {
      for (const L of layers) if (L && L.data && map.getLayer(L.id)) { try { map.moveLayer(L.id) } catch {} }
      layerState.order = order
    }
    for (const id of Object.keys(layerState.current)) {
      if (!wanted.has(id)) {
        if (map.getLayer(id)) map.removeLayer(id)
        if (map.getSource('src-' + id)) map.removeSource('src-' + id)
        delete layerState.current[id]
        delete handlers.current[id]
      }
    }
  }, [layers, ready, prefs.threeD])

  const effPitch = pitch || (prefs.threeD ? 55 : 0)
  useEffect(() => {
    const map = mapRef.current
    if (ready && Math.abs(map.getPitch() - effPitch) > 0.5) map.easeTo({ pitch: effPitch, duration: 600 })
  }, [effPitch, ready])

  useEffect(() => {
    if (ready && fit) mapRef.current.fitBounds(fit, { padding: 40, duration: 700, maxZoom: 18 })
  }, [ready, fit && JSON.stringify(fit)])

  useEffect(() => {
    if (ready && flyTo) mapRef.current.flyTo({ center: flyTo.center, zoom: flyTo.zoom || mapRef.current.getZoom(), duration: 900 })
  }, [ready, flyTo && JSON.stringify(flyTo)])

  return (
    <div ref={sz.boxRef} className={'mapwrap ' + className + (sz.max ? ' is-max' : '')} style={sz.style}>
      <div ref={ref} style={{ position: 'absolute', inset: 0 }} />
      {children}
      {prefs.coords && <div className="mapcoords">
        {cursor ? <span className="mono">{cursor[1].toFixed(5)}° N, {cursor[0].toFixed(5)}° E</span> : <span className="muted">move the pointer for coordinates</span>}
        <a href={`https://www.openstreetmap.org/?mlat=${(centre[1] ?? center[1]).toFixed(5)}&mlon=${(centre[0] ?? center[0]).toFixed(5)}#map=${Math.round(centre[2] || zoom)}/${(centre[1] ?? center[1]).toFixed(5)}/${(centre[0] ?? center[0]).toFixed(5)}`} target="_blank" rel="noreferrer" title="Open the map centre in OpenStreetMap">OSM ↗</a>
        <a href={`https://www.google.com/maps/@${(centre[1] ?? center[1]).toFixed(5)},${(centre[0] ?? center[0]).toFixed(5)},${Math.round(centre[2] || zoom)}z`} target="_blank" rel="noreferrer" title="Open the map centre in Google Maps (link only)">Google ↗</a>
      </div>}
      {sz.handle}
      <div className="maptools">
        {sz.tools}
        <span className="seg" role="group" aria-label="2D or 3D">
          <button className={!prefs.threeD && !pitch ? 'on' : ''} onClick={() => setMapPrefs({ threeD: false })}>2D</button>
          <button className={prefs.threeD || pitch ? 'on' : ''} onClick={() => setMapPrefs({ threeD: true })}>3D</button>
        </span>
        <div className="mapprefs">
          <button className="sm" title="Layers and base map" aria-label="Map layers" aria-expanded={panel} onClick={() => setPanel(!panel)}><Icon name="layers" />Layers<Icon name="chevron" size={13} /></button>
          {panel && <div className="mapprefs-panel" onClick={(e) => e.stopPropagation()}>
            <div className="row"><b style={{ fontSize: 13 }}>Map layers</b><button className="iconbtn right" style={{ width: 26, height: 26 }} aria-label="Close" onClick={() => setPanel(false)}><Icon name="close" size={14} /></button></div>
            {toggles?.length > 0 && <><h4>Operational layers</h4>
              {toggles.map((tg) => <label key={tg.key} className="row"><input type="checkbox" checked={!!tg.on} onChange={tg.onChange} />{tg.swatch && <span className="dot" style={{ background: tg.swatch }} />}{tg.label}</label>)}</>}
            {ibMeta.length > 0 && <><h4>From the data folders <span className="muted" style={{ fontWeight: 400 }}>· {ibOn.length} on</span></h4>
              <FolderLayers metas={ibMeta} on={ibOn} />
              {ibOn.length > 0 && <button className="sm" onClick={() => setMapPrefs({ inbox: [] })}>Hide all folder layers</button>}</>}
            <h4>Base map</h4>
            <div className="basegrid">{BASE_CHOICES.map(([id, l, bg]) => <button key={id} className={bmId === id ? 'on' : ''} onClick={() => setMapPrefs({ basemap: id, opacity: null })}><span className="sw" style={{ background: bg }} />{l}</button>)}</div>
            <select value={BASE_CHOICES.some(([id]) => id === bmId) ? '' : bmId} onChange={(e) => e.target.value && setMapPrefs({ basemap: e.target.value, opacity: null })} aria-label="More base maps">
              <option value="">More base maps…</option>
              {(cat?.basemaps || []).filter((b) => b.tiles && !BASE_CHOICES.some(([id]) => id === b.id)).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </select>
            {bmId !== 'none' && <label>Base map opacity <input type="range" min="0.2" max="1" step="0.05" value={bmOpacity} onChange={(e) => setMapPrefs({ opacity: Number(e.target.value) })} /></label>}
            <h4>Reference</h4>
            <label className="switch">Place names (offline)<input type="checkbox" checked={prefs.labels} onChange={() => setMapPrefs({ labels: !prefs.labels })} /></label>
            <label className="switch">Street names over the twin<input type="checkbox" checked={prefs.overlay !== 'none'} onChange={() => setMapPrefs({ overlay: prefs.overlay !== 'none' ? 'none' : (bmId === 'carto-dark' ? 'labels-dark' : 'labels-light') })} /></label>
            <label className="switch">Coordinates<input type="checkbox" checked={prefs.coords} onChange={() => setMapPrefs({ coords: !prefs.coords })} /></label>
            <h4>3D</h4>
            <label className="switch">3D buildings (tilted view)<input type="checkbox" checked={prefs.threeD} onChange={() => setMapPrefs({ threeD: !prefs.threeD })} /></label>
            <label className="switch">Terrain + hillshade<input type="checkbox" checked={terr} onChange={() => setMapPrefs({ terrain: !terr })} /></label>
            <label>Elevation model
              <select value={prefs.dem || 'auto'} onChange={(e) => setMapPrefs({ dem: e.target.value, terrain: true })} aria-label="Elevation model">
                <option value="auto">Automatic – {tsrc?.dems?.length ? `finest department DEM (${tsrc.dems[0].name})` : 'SRTM 30 m (no department DEM yet)'}</option>
                <option value="srtm">SRTM 30 m (global)</option>
                {(tsrc?.dems || []).map((d) => <option key={d.id} value={d.id}>{d.name} · {d.resolution_m} m · {d.min_m}–{d.max_m} m</option>)}
                {(tsrc?.tiles3d || []).filter((x) => x.kind === 'quantized-mesh').map((d) => <option key={d.id} value={'qm:' + d.id}>{d.name} · quantized-mesh terrain</option>)}
              </select>
            </label>
            {terr && <label>Terrain exaggeration <input type="range" min="1" max="4" step="0.5" value={prefs.exaggeration} onChange={(e) => setMapPrefs({ exaggeration: Number(e.target.value) })} /></label>}
            {(tsrc?.images || []).length > 0 && <><h4>Department imagery</h4>
              {tsrc.images.map((im) => { const on = prefs.images == null ? true : prefs.images.includes(im.id); const all = tsrc.images.map((i) => i.id)
                return <label key={im.id} className="switch">{im.name} · {im.resolution_m} m<input type="checkbox" checked={on} onChange={() => { const cur = prefs.images == null ? all : prefs.images; setMapPrefs({ images: on ? cur.filter((x) => x !== im.id) : [...cur, im.id] }) }} /></label> })}</>}
            {(tsrc?.tiles3d || []).some((x) => x.kind === '3dtiles') && <><h4>3D Tiles</h4>
              {tsrc.tiles3d.filter((x) => x.kind === '3dtiles').map((x) => { const on = (prefs.tiles3d || []).includes(x.id)
                return <div key={x.id} className="row t3d-row">
                  <label className="switch" title={x.host}>{x.name}<input type="checkbox" checked={on} onChange={() => setMapPrefs({ tiles3d: on ? prefs.tiles3d.filter((i) => i !== x.id) : [...(prefs.tiles3d || []), x.id] })} /></label>
                  {x.lon != null && <button className="sm ghost" title="Fly to this tileset (the map's own start position stays Pushkaralu)" onClick={() => { if (!on) setMapPrefs({ tiles3d: [...(prefs.tiles3d || []), x.id] }); mapRef.current?.flyTo({ center: [x.lon, x.lat], zoom: Math.max(15, Math.min(18.5, 17.5 - Math.log2(Math.max(x.radius_m || 200, 50) / 200))), pitch: 60, duration: 1500 }) }}>Go</button>}
                </div> })}</>}
            {(tsrc?.models || []).length > 0 && <label className="switch">3D models ({tsrc.models.length})<input type="checkbox" checked={!!prefs.models} onChange={() => setMapPrefs({ models: !prefs.models })} /></label>}
            {cat && Object.keys(cat.loaded?.buildings || {}).length > 0 && <label className="switch">Imported building layer<input type="checkbox" checked={prefs.buildings} onChange={() => setMapPrefs({ buildings: !prefs.buildings })} /></label>}
            <div className="hint">Base maps and the SRTM terrain need internet (cached by the portal); department DEMs, imagery, 3D models and place names work offline.</div>
          </div>}
        </div>
      </div>
    </div>
  )
}

// Map size: every map window can be made taller / shorter (buttons or drag the bottom edge), as wide as the page row,
// or fill the whole screen (Esc to come back). Saved per page in this browser.
function useMapResize(zoom, style, sizer) {
  const boxRef = useRef(null)
  const key = `pdt_maph_${location.pathname}_${Math.round((zoom || 0) * 10)}`
  const read = () => { try { return JSON.parse(localStorage.getItem(key) || '{}') } catch { return {} } }
  const [s, setS] = useState(read)
  const [max, setMax] = useState(false)
  const save = (v) => { const n = { ...s, ...v }; setS(n); try { localStorage.setItem(key, JSON.stringify(n)) } catch {} }
  const fixed = style?.position === 'absolute' || sizer === 'max' || !sizer
  const curH = () => boxRef.current?.getBoundingClientRect().height || 480
  const setH = (h) => save({ h: Math.round(Math.max(220, Math.min(1600, h))) })
  // "full row": the card holding the map spans every column of its page grid
  useEffect(() => {
    let el = boxRef.current
    while (el && el.parentElement && el.parentElement !== document.body) {
      const ps = getComputedStyle(el.parentElement)
      if (ps.display === 'grid' && ps.gridTemplateColumns.split(' ').length > 1) break
      el = el.parentElement
    }
    if (!el || !el.parentElement || el.parentElement === document.body || fixed) return
    el.style.gridColumn = s.wide ? '1 / -1' : ''
    return () => { el.style.gridColumn = '' }
  }, [s.wide, fixed])
  useEffect(() => {
    const t = setTimeout(() => window.dispatchEvent(new Event('resize')), 80)
    return () => clearTimeout(t)
  }, [s.h, s.wide, max])
  useEffect(() => {
    if (!max) return
    const k = (e) => e.key === 'Escape' && setMax(false)
    window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k)
  }, [max])
  const drag = (e) => {
    e.preventDefault(); e.stopPropagation()
    const y0 = e.clientY, h0 = curH()
    const move = (ev) => setH(h0 + ev.clientY - y0)
    const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up) }
    window.addEventListener('pointermove', move); window.addEventListener('pointerup', up)
  }
  const st = !fixed && s.h ? { ...style, height: s.h, minHeight: 220 } : style
  const tools = !sizer ? null : (
    <span className="seg mapsizer" role="group" aria-label="Map size">
      {!fixed && !max && <>
        <button title="Make the map shorter" aria-label="Map shorter" onClick={() => setH(curH() - 120)}>−</button>
        <button title="Make the map taller" aria-label="Map taller" onClick={() => setH(curH() + 120)}>+</button>
        <button className={s.wide ? 'on' : ''} title={s.wide ? 'Back to its column' : 'Stretch across the page'} aria-label="Map full row" onClick={() => save({ wide: !s.wide })}><Icon name="widen" size={14} /></button>
        {(s.h || s.wide) && <button title="Reset map size" aria-label="Reset map size" onClick={() => { setS({}); try { localStorage.removeItem(key) } catch {} }}>↺</button>}
      </>}
      <button className={max ? 'on' : ''} title={max ? 'Exit full screen (Esc)' : 'Full screen map'} aria-label={max ? 'Exit full screen' : 'Full screen map'} onClick={() => setMax(!max)}><Icon name={max ? 'minimize' : 'maximize'} size={14} /></button>
    </span>
  )
  const handle = fixed || max ? null : <div className="map-hdrag" onPointerDown={drag} title="Drag to make the map taller or shorter" role="separator" aria-orientation="horizontal"><span /></div>
  return { boxRef, style: st, tools, handle, max }
}

// 3D mode: the twin's flat building footprints become extrusions with their surveyed / estimated heights
function adapt3D(L, on) {
  if (!on || L.id !== 'bldg' || L.type !== 'fill') return L
  const dark = getTheme() === 'dark'
  return { ...L, type: 'fill-extrusion', paint: { 'fill-extrusion-color': ['case', ['==', ['get', 'use'], 'temple'], '#e0a93b', dark ? '#5a6b84' : '#e9e4da'],
    'fill-extrusion-height': ['coalesce', ['get', 'height_m'], 6], 'fill-extrusion-opacity': dark ? 0.9 : 0.92 } }
}

export function boundsOf(geojson) {
  let minx = 180, miny = 90, maxx = -180, maxy = -90
  const walk = (c) => {
    if (typeof c[0] === 'number') { minx = Math.min(minx, c[0]); maxx = Math.max(maxx, c[0]); miny = Math.min(miny, c[1]); maxy = Math.max(maxy, c[1]) }
    else c.forEach(walk)
  }
  const feats = geojson.type === 'FeatureCollection' ? geojson.features : geojson.type === 'Feature' ? [geojson] : [{ geometry: geojson }]
  feats.forEach((f) => f.geometry && walk(f.geometry.coordinates))
  return [[minx, miny], [maxx, maxy]]
}
