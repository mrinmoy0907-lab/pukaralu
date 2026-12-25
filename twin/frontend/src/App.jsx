import React, { useState, useEffect, useMemo, lazy, Suspense } from 'react'
import { Routes, Route, NavLink, Navigate, useNavigate, useLocation } from 'react-router-dom'
import { api, auth } from './api'
import { LiveProvider, useLive } from './store'
import { t, getLang, setLang } from './i18n'
import SimControl, { DayJump } from './components/SimControl'
import VoiceAvatar from './components/VoiceAvatar'
import Icon, { Logo } from './components/Icon'
import { ExportMenu } from './components/ui'
import { flyTo, mapsMounted } from './components/TwinMap'
import { AOI, sendMapActions } from './mapstyle'
import { getTheme, setTheme, getAccent, setAccent, ACCENTS } from './theme'
import Login from './pages/Login'
import Field from './pages/Field'
const Console = lazy(() => import('./pages/Console'))
const Start = lazy(() => import('./pages/Console').then((m) => ({ default: m.Start })))

const P = {
  Overview: lazy(() => import('./pages/Overview')), CamDensity: lazy(() => import('./pages/CamDensity')),
  Live: lazy(() => import('./pages/LiveMonitor')), Alerts: lazy(() => import('./pages/Alerts')), Risk: lazy(() => import('./pages/Risk')),
  Missing: lazy(() => import('./pages/Missing')), Kovvur: lazy(() => import('./pages/Kovvur')), Calendar: lazy(() => import('./pages/Calendar')),
  Traffic: lazy(() => import('./pages/Traffic')), Routing: lazy(() => import('./pages/Routing')), AssistantPage: lazy(() => import('./pages/AssistantPage')),
  Zones: lazy(() => import('./pages/Zones')), Capacity: lazy(() => import('./pages/Capacity')), Coverage: lazy(() => import('./pages/Coverage')),
  PA: lazy(() => import('./pages/PA')), Suitability: lazy(() => import('./pages/Suitability')), Simulation: lazy(() => import('./pages/Simulation')),
  Replay: lazy(() => import('./pages/Replay')), Decom: lazy(() => import('./pages/Decom')), Reuse: lazy(() => import('./pages/Reuse')),
  Env: lazy(() => import('./pages/Environment')), Rules: lazy(() => import('./pages/Rules')), Feeds: lazy(() => import('./pages/Feeds')), Video: lazy(() => import('./pages/Video')), Outlook: lazy(() => import('./pages/Outlook')), PeopleFlow: lazy(() => import('./pages/PeopleFlow')), GhatWatch: lazy(() => import('./pages/GhatWatch')), Lanes: lazy(() => import('./pages/Lanes')),
  PocM0: lazy(() => import('./pages/poc/PocM0')), PocM1: lazy(() => import('./pages/poc/PocM1')), PocM2: lazy(() => import('./pages/poc/PocM2')),
  PocReg: lazy(() => import('./pages/poc/PocRegisters')), PocCounts: lazy(() => import('./pages/poc/PocCounts')), PocDoc: lazy(() => import('./pages/poc/PocExplainer')), PocJourney: lazy(() => import('./pages/poc/PocJourney')), PocDemand: lazy(() => import('./pages/poc/PocDemand')),
  DataFolders: lazy(() => import('./pages/DataFolders')), CctvVideos: lazy(() => import('./pages/DataFolders').then((m) => ({ default: m.CctvVideos }))),
  VaAnalytics: lazy(() => import('./pages/VaAnalytics')), ProModel: lazy(() => import('./pages/ProModel')), VaOverview: lazy(() => import('./pages/VaOverview')),
  PocDemo: lazy(() => import('./pages/poc/PocDemo')), PocDataCheck: lazy(() => import('./pages/poc/PocDataCheck')),
  Forecast: lazy(() => import('./pages/Forecast')), Calibration: lazy(() => import('./pages/Calibration')), DataSources: lazy(() => import('./pages/DataSources')), Audit: lazy(() => import('./pages/Audit')), Users: lazy(() => import('./pages/Users')),
}

const OPS = ['R1', 'R2', 'R3', 'R4', 'R8']
const NAV = [
  { group: 'Command Centre', ico: 'live', items: [
    { to: '/overview', label: 'Overview', ico: 'globe', roles: ['R1', 'R2', 'R3', 'R4', 'R6', 'R7', 'R8'], el: P.Overview, x: 'Opens the command-centre overview: live pilgrim count, crowd density from cameras, alerts, traffic and river level on one screen.' },
    { to: '/live', label: 'Live Monitor', ico: 'live', roles: OPS, el: P.Live, x: 'Opens the detailed live map of the ghats: heat map from camera counts, gates, teams, alerts and camera views.' },
    { to: '/alerts', label: 'Alerts & Tasks', ico: 'alert', roles: OPS, el: P.Alerts, count: true, x: 'Opens every open alert and task. You can acknowledge, assign a team and close them here.' },
    { to: '/risk', label: 'Risk Dashboard', ico: 'risk', roles: ['R1', 'R3', 'R2', 'R8'], el: P.Risk, x: 'Shows which zones are most at risk right now and why.' },
    { to: '/ghat-watch', label: 'Ghat Watch', ico: 'forecast', roles: ['R1', 'R2', 'R3', 'R4', 'R8'], el: P.GhatWatch, x: 'One ghat: last hour and next 30 minutes of density and capacity.' },
    { to: '/outlook', label: 'Next 2 Hours', ico: 'forecast', roles: ['R1', 'R2', 'R3', 'R8'], el: P.Outlook, x: 'Shows where crowds are expected to build up in the next two hours.' },
    { to: '/assistant', label: 'AI Assistant', ico: 'assistant', roles: ['R1', 'R2', 'R3', 'R6', 'R8'], el: P.AssistantPage, x: 'Ask a question in plain words (English, Hindi or Telugu) and get an answer from the live twin.' },
  ] },
  { group: 'Video Analytics', ico: 'camera', items: [
    { to: '/va/overview', label: 'VA Overview', ico: 'globe', roles: ['R1', 'R2', 'R3', 'R4', 'R7', 'R8'], el: P.VaOverview, x: 'All camera analytics from every system.' },
    { to: '/va/analytics', label: 'Local Models', ico: 'target', roles: ['R1', 'R2', 'R3', 'R4', 'R7', 'R8'], el: P.VaAnalytics, x: 'On-premise video analytics models.' },
    { to: '/va/pro', label: 'Pro Model', ico: 'camera', roles: ['R8', 'R2', 'R1', 'R3'], el: P.ProModel, x: 'Pro model cameras, alerts and set-up.' },
    { to: '/data/videos', label: 'CCTV Videos', ico: 'camera', roles: ['R1', 'R2', 'R3', 'R4', 'R7', 'R8'], el: P.CctvVideos, x: 'Plays the CCTV clips from the videos folder at their camera on the map, and counts the people in them.' },
    { to: '/va/density', label: 'Camera → Density', ico: 'camera', roles: ['R1', 'R2', 'R3', 'R4', 'R7', 'R8'], el: P.CamDensity, x: 'Shows how each camera’s people count becomes crowd density on the map.' },
    { to: '/poc/counts', label: 'Count Check', ico: 'check', roles: ['R1', 'R2', 'R3', 'R7', 'R8'], el: P.PocCounts, x: 'Compares camera counts with hand counts, day and night, so you know how far to trust them.' },
    { to: '/admin/video', label: 'Video Feeds', ico: 'camera', roles: ['R8', 'R7', 'R2', 'R1'], el: P.Video, x: 'Add or check live camera feeds that the video analytics reads.' },
  ] },
  { group: 'Data', ico: 'data', items: [
    { to: '/data/library', label: 'Data Folders', ico: 'data', roles: ['R1', 'R2', 'R3', 'R4', 'R6', 'R7', 'R8'], el: P.DataFolders, x: 'Shows everything kept in the data folders on the server – map layers, camera lists, videos, tables – and whether each file was read.' },
  ] },
  { group: 'Crowd Management', ico: 'users', items: [
    { to: '/poc/m0', label: 'Baseline Snanam Day', ico: 'live', roles: ['R1', 'R2', 'R3', 'R4', 'R7', 'R8'], el: P.PocM0, x: 'Runs the normal Snanam day along the NH-16 (Vijayawada) → parking → shuttle → ghats chain and shows where it will choke first.' },
    { to: '/poc/demand', label: 'Peak-day Demand', ico: 'users', roles: ['R1', 'R2', 'R3', 'R4', 'R7', 'R8'], el: P.PocDemand, x: 'Shows how 2.25 crore pilgrims reach the ghats on a peak day, by arrival channel and road corridor.' },
    { to: '/people-flow', label: 'People Flow', ico: 'users', roles: ['R1', 'R2', 'R3', 'R7', 'R8'], el: P.PeopleFlow, x: 'Shows people walking through the gates and lanes, and where they bunch up.' },
    { to: '/missing', label: 'Missing Persons', ico: 'missing', roles: ['R2', 'R6', 'R1', 'R3', 'R8'], el: P.Missing, x: 'Register and track lost-and-found cases.' },
    { to: '/kovvur', label: 'Kovvur', ico: 'temple', roles: ['R1', 'R2', 'R3', 'R8'], el: P.Kovvur, x: 'Live view of the Kovvur / Gopadhala Ghat area.' },
  ] },
  { group: 'Traffic & Shuttle', ico: 'traffic', items: [
    { to: '/poc/m2', label: 'Shuttle Incident', ico: 'traffic', roles: ['R1', 'R2', 'R3', 'R4', 'R7', 'R8'], el: P.PocM2, x: 'Step-by-step: a bus breaks down on the shuttle route – see how far the queue grows and apply the fix.' },
    { to: '/traffic', label: 'Traffic & Parking', ico: 'traffic', roles: OPS, el: P.Traffic, x: 'Road load, parking occupancy and diversions.' },
    { to: '/routing', label: 'Routing', ico: 'route', roles: ['R1', 'R2', 'R3', 'R4', 'R6', 'R7', 'R8'], el: P.Routing, x: 'Find the safest walking or vehicle route between two points.' },
    { to: '/planning/lanes', label: 'Approach Lanes', ico: 'route', roles: ['R7', 'R3', 'R8'], el: P.Lanes, x: 'Plan the approach lanes to the ghats.' },
  ] },
  { group: 'Flood & Evacuation', ico: 'water', items: [
    { to: '/poc/m1', label: 'Ghat Flood & Evacuation', ico: 'water', roles: ['R1', 'R2', 'R3', 'R4', 'R7', 'R8'], el: P.PocM1, x: 'Follows a dam release down the river to the ghats and builds the evacuation plan, step by step.' },
    { to: '/post/environment', label: 'Environment', ico: 'env', roles: ['R7', 'R1', 'R3', 'R4', 'R8'], el: P.Env, x: 'River, water quality, waste and weather.' },
  ] },
  { group: 'Planning', ico: 'zones', items: [
    { to: '/calendar', label: 'Calendar & Processions', ico: 'calendar', roles: ['R1', 'R2', 'R3', 'R8'], el: P.Calendar, x: 'Snanam dates, procession times and routes.' },
    { to: '/planning/zones', label: 'Zones', ico: 'zones', roles: ['R7', 'R3', 'R8'], el: P.Zones, x: 'Draw and edit zones, holding areas and gates.' },
    { to: '/planning/capacity', label: 'Capacity', ico: 'capacity', roles: ['R7', 'R3', 'R1', 'R8'], el: P.Capacity, x: 'How many people each zone can hold safely.' },
    { to: '/planning/coverage', label: 'Camera Coverage', ico: 'camera', roles: ['R7', 'R3', 'R8'], el: P.Coverage, x: 'Which areas the cameras can and cannot see.' },
    { to: '/planning/calibration', label: 'Camera Calibration', ico: 'target', roles: ['R7', 'R8', 'R2'], el: P.Calibration, x: 'Match each camera view to the ground on the map so counts land in the right place.' },
    { to: '/planning/pa', label: 'PA Audibility', ico: 'pa', roles: ['R7', 'R3', 'R8'], el: P.PA, x: 'Where public-address announcements can be heard.' },
    { to: '/planning/suitability', label: 'Site Suitability', ico: 'site', roles: ['R7', 'R3', 'R1', 'R8'], el: P.Suitability, x: 'Find good sites for facilities.' },
    { to: '/planning/simulation', label: 'Crowd Simulation', ico: 'sim', roles: ['R7', 'R3', 'R2', 'R1', 'R8'], el: P.Simulation, x: 'Test a crowd plan before the day.' },
  ] },
  { group: 'Guides & Models', ico: 'doc', items: [
    { to: '/poc/demo', label: 'Demo Run Sheet', ico: 'play', roles: ['R1', 'R2', 'R3', 'R4', 'R6', 'R7', 'R8'], el: P.PocDemo, x: 'Demo steps in order, with the screen for each step and for the standard questions.' },
    { to: '/poc/datacheck', label: 'Set-up & Data Check', ico: 'checkcircle', roles: ['R1', 'R2', 'R3', 'R4', 'R7', 'R8'], el: P.PocDataCheck, x: 'Which data is issued and which is simulated; screen and connection checks.' },
    { to: '/poc/journeys', label: 'User Journeys', ico: 'doc', roles: ['R1', 'R2', 'R3', 'R4', 'R6', 'R7', 'R8'], el: P.PocJourney, x: 'Click-by-click guide to the baseline day, ghat flood and shuttle incident, and what each department sees.' },
    { to: '/poc/explainer', label: 'POC Explainer', ico: 'doc', roles: ['R1', 'R2', 'R3', 'R4', 'R6', 'R7', 'R8'], el: P.PocDoc, x: 'Plain-language explanation of how the POC works.' },
    { to: '/poc/registers', label: 'Registers & Models', ico: 'data', roles: ['R1', 'R2', 'R3', 'R7', 'R8'], el: P.PocReg, x: 'Every assumption and model used, with its source.' },
  ] },
  { group: 'Post-Pushkaralu', ico: 'replay', items: [
    { to: '/post/replay', label: 'Replay & Debrief', ico: 'replay', roles: ['R1', 'R3', 'R7', 'R8', 'R2'], el: P.Replay, x: 'Replay any past hour and export a debrief.' },
    { to: '/post/decom', label: 'Decommissioning', ico: 'decom', roles: ['R7', 'R3', 'R1', 'R8', 'R4'], el: P.Decom, x: 'Track removal of temporary structures.' },
    { to: '/post/reuse', label: 'Reuse Package', ico: 'pkg', roles: ['R7', 'R1', 'R3', 'R8'], el: P.Reuse, x: 'Package the twin for the next Mela.' },
  ] },
  { group: 'Administration', ico: 'rules', items: [
    { to: '/admin/rules', label: 'Alert Rules', ico: 'rules', roles: ['R8', 'R3', 'R1'], el: P.Rules, x: 'Set when an alert is raised and who gets it.' },
    { to: '/admin/feeds', label: 'Data Feeds', ico: 'feeds', roles: ['R8', 'R2', 'R1'], el: P.Feeds, x: 'Health of every incoming feed.' },
    { to: '/admin/datasources', label: 'Data Sources', ico: 'data', roles: ['R8', 'R7', 'R1'], el: P.DataSources, x: 'Where each map layer and data set comes from.' },
    { to: '/admin/forecast', label: 'Forecast Accuracy', ico: 'forecast', roles: ['R8', 'R1', 'R2'], el: P.Forecast, x: 'How close past forecasts were to what happened.' },
    { to: '/admin/audit', label: 'Audit & Messages', ico: 'audit', roles: ['R8', 'R1', 'R2'], el: P.Audit, x: 'Who did what, and every message sent.' },
    { to: '/admin/users', label: 'Users & Settings', ico: 'users', roles: ['R8', 'R1'], el: P.Users, x: 'Users, roles and system settings.' },
  ] },
]

// The same screens arranged by the Pushkaralu period they serve (CXO view): Pre-Pushkaralu → During Pushkaralu → Post-Pushkaralu,
// each split into the departments' use cases. Paths missing from NAV are skipped; screens not placed here go to "Other".
const PERIODS = [
  { period: 'Pre-Pushkaralu', note: 'Plan & prepare', ico: 'calendar', groups: [
    { kind: 'dept', group: 'Pushkaralu Admin & Town Planning', dept: 'Ground, capacity and facility plan', ico: 'zones', paths: ['/planning/zones', '/planning/capacity', '/planning/suitability', '/poc/demand'] },
    { kind: 'dept', group: 'Police', dept: 'Crowd plan, cameras, rehearsal', ico: 'users', paths: ['/planning/simulation', '/planning/coverage', '/planning/calibration', '/poc/counts', '/calendar'] },
    { kind: 'dept', group: 'Traffic Police & APSRTC', dept: 'Approach lanes, parking, shuttle plan', ico: 'traffic', paths: ['/planning/lanes', '/routing'] },
    { kind: 'dept', group: 'Disaster Management Cell', dept: 'PA coverage, flood readiness', ico: 'water', paths: ['/planning/pa', '/post/environment'] },
    { kind: 'func', group: 'Data & system set-up', dept: 'ICCC admin', ico: 'data', paths: ['/data/library', '/data/videos', '/admin/datasources', '/va/pro', '/admin/video', '/admin/feeds', '/admin/rules', '/admin/users'] },
  ] },
  { period: 'During Pushkaralu', note: 'Operate live', ico: 'live', groups: [
    { kind: 'dept', group: 'Police & Zone in-charge', dept: 'Baseline snan day, crowd, ghats', ico: 'users', paths: ['/poc/m0', '/va/density', '/ghat-watch', '/people-flow', '/missing', '/kovvur'] },
    { kind: 'dept', group: 'Traffic Police & APSRTC', dept: 'Shuttle incident, roads, parking', ico: 'traffic', paths: ['/poc/m2', '/traffic', '/routing'] },
    { kind: 'dept', group: 'Disaster Management & Irrigation', dept: 'Ghat flood & evacuation', ico: 'water', paths: ['/poc/m1', '/post/environment'] },
    { kind: 'dept', group: 'Health & Temple Trust', dept: 'Medical response, Kovvur queue', ico: 'temple', paths: ['/alerts', '/kovvur'] },
    { kind: 'func', group: 'Command centre', dept: 'ICCC operators · Commander', ico: 'live', paths: ['/overview', '/live', '/alerts', '/risk', '/ghat-watch', '/outlook', '/assistant'] },
  ] },
  { period: 'Video Analytics', note: 'Simulated · Local · Pro', ico: 'camera', groups: [
    { kind: 'func', group: 'Video analytics', dept: 'ICCC · Police IT', ico: 'camera', paths: ['/va/overview', '/va/analytics', '/va/pro', '/va/sample', '/data/videos', '/va/density', '/poc/counts', '/admin/video'] },
  ] },
  { period: 'Post-Pushkaralu', note: 'Review & hand over', ico: 'replay', groups: [
    { kind: 'dept', group: 'Pushkaralu Admin & PWD', dept: 'Wind-up, decommissioning, reuse', ico: 'pkg', paths: ['/post/decom', '/post/reuse'] },
    { kind: 'dept', group: 'Police & all departments', dept: 'Debrief of incidents and response', ico: 'replay', paths: ['/post/replay'] },
    { kind: 'func', group: 'Accuracy & audit', dept: 'ICCC admin', ico: 'audit', paths: ['/admin/forecast', '/admin/audit'] },
  ] },
  { period: 'Guides', note: 'How it works', ico: 'doc', groups: [
    { kind: 'func', group: 'Guides & models', dept: 'Everyone', ico: 'doc', paths: ['/poc/demo', '/poc/datacheck', '/poc/journeys', '/poc/explainer', '/poc/registers'] },
  ] },
]

function periodNav() {
  const byPath = Object.fromEntries(NAV.flatMap((g) => g.items).map((it) => [it.to, it]))
  const used = new Set()
  const out = PERIODS.map((p) => ({ ...p, groups: p.groups.map((g) => {
    const items = g.paths.map((x) => byPath[x]).filter(Boolean)
    items.forEach((it) => used.add(it.to))
    return { group: `${p.period} · ${g.group}`, label: g.group, dept: g.dept, ico: g.ico, kind: g.kind, items }
  }) }))
  const rest = NAV.flatMap((g) => g.items).filter((it) => !used.has(it.to))
  if (rest.length) out.push({ period: 'Other', note: '', ico: 'menu', groups: [{ group: 'Other · Other screens', label: 'Other screens', ico: 'menu', items: rest }] })
  return out
}

const HOME = { R1: '/overview', R2: '/overview', R3: '/overview', R4: '/alerts', R6: '/missing', R7: '/planning/zones', R8: '/overview' }

function useSearchIndex(L) {
  const [labels, setLabels] = useState([])
  useEffect(() => { fetch('/api/labels').then((r) => (r.ok ? r.json() : [])).then(setLabels).catch(() => {}) }, [])
  return useMemo(() => {
    const out = labels.filter((l) => l.kind !== 'zone').map((l) => ({ name: l.name, kind: l.kind === 'road' ? 'Road' : l.kind === 'water' ? 'Water' : 'Place', aoi: l.aoi, center: [l.lon, l.lat], zoom: l.kind === 'road' ? 16.5 : 17.5 }))
    const centroid = (g) => { const c = (g.type === 'Polygon' ? g.coordinates[0] : g.type === 'MultiPolygon' ? g.coordinates[0][0] : [g.coordinates]); const n = c.length; return [c.reduce((s, p) => s + p[0], 0) / n, c.reduce((s, p) => s + p[1], 0) / n] }
    for (const f of L?.zones?.features || []) out.push({ name: `${f.properties.name}`, sub: f.properties.id, kind: 'Zone', aoi: f.properties.aoi, center: centroid(f.geometry), zoom: 17.2 })
    for (const f of L?.cameras?.features || []) if (!f.properties.planned) out.push({ name: f.properties.id, sub: f.properties.name, kind: 'Camera', center: f.geometry.coordinates, zoom: 18.5 })
    for (const f of L?.gates?.features || []) out.push({ name: `${f.properties.id} ${f.properties.name}`, kind: 'Gate', center: f.geometry.coordinates, zoom: 18.5 })
    return out
  }, [labels, L])
}

function GlobalSearch() {
  const { layers: L } = useLive()
  const idx = useSearchIndex(L)
  const nav = useNavigate()
  const loc = useLocation()
  const [q, setQ] = useState('')
  const [k, setK] = useState(0)
  const hits = q.length < 2 ? [] : idx.filter((x) => (x.name + ' ' + (x.sub || '')).toLowerCase().includes(q.toLowerCase())).slice(0, 12)
  const go = (h) => {
    if (!mapsMounted()) nav('/live')
    setTimeout(() => { flyTo(h.center, h.zoom); sendMapActions([{ type: 'fly', center: h.center, zoom: h.zoom }]) }, mapsMounted() ? 0 : 400)
    setQ('')
  }
  return (
    <div className="top-search hide-sm" role="search">
      <Icon name="search" />
      <input value={q} placeholder="Search locations, zones, cameras…" aria-label="Search locations, zones, cameras" onChange={(e) => { setQ(e.target.value); setK(0) }}
        onKeyDown={(e) => { if (e.key === 'ArrowDown') setK(Math.min(k + 1, hits.length - 1)); if (e.key === 'ArrowUp') setK(Math.max(k - 1, 0)); if (e.key === 'Enter' && hits[k]) go(hits[k]); if (e.key === 'Escape') setQ('') }} />
      {hits.length > 0 && <div className="search-results">{hits.map((h, i) => <button key={i} className={i === k ? 'on' : ''} onMouseDown={() => go(h)}><span><b>{h.name}</b>{h.sub && <small className="muted"> · {h.sub}</small>}</span><span className="kind">{h.kind}</span></button>)}</div>}
    </div>
  )
}

function UserMenu({ user, fs, setFs, sound, setSound, onLang }) {
  const [open, setOpen] = useState(false)
  const [theme, setT] = useState(getTheme())
  const [accent, setA] = useState(getAccent())
  const nav = useNavigate()
  const { toast } = useLive()
  const initials = user.name.split(' ').map((w) => w[0]).join('').slice(0, 2).toUpperCase()
  useEffect(() => { const h = () => setOpen(false); if (open) window.addEventListener('click', h); return () => window.removeEventListener('click', h) }, [open])
  return (
    <div className="usermenu" onClick={(e) => e.stopPropagation()}>
      <button onClick={() => setOpen(!open)} aria-haspopup="menu" aria-expanded={open} data-explain="Opens your menu: theme and colours, text size, language, guide tips and sign out.">
        <span className="avatar">{initials}</span>
        <span className="who hide-sm"><b>{user.name}</b><small className="muted">{user.level_name ? `${user.level_name} · ` : ''}{user.role_name}</small></span>
        <Icon name="chevron" size={14} />
      </button>
      {open && <div className="menu" role="menu">
        <div className="hd">Display</div>
        <div className="row" style={{ padding: '2px 9px 6px', justifyContent: 'space-between' }}><span style={{ fontSize: 13 }}>Theme</span>
          <span className="seg">{[['dark', 'Night', 'moon'], ['light', 'Day', 'sun']].map(([k2, l, ic]) => <button key={k2} className={theme === k2 ? 'on' : ''} onClick={() => { setTheme(k2); setT(k2) }}
            data-explain={k2 === 'dark' ? 'Switches to the dark command-centre colours – best for the video wall and night shift.' : 'Switches to light colours – best for desk work in daylight.'}><Icon name={ic} size={13} /> {l}</button>)}</span></div>
        <div className="row" style={{ padding: '2px 9px 8px', justifyContent: 'space-between' }}><span style={{ fontSize: 13 }}>Colour</span>
          <span className="row" style={{ gap: 6 }}>{ACCENTS.map(([k2, l, c]) => <button key={k2} className={'swatch' + (accent === k2 ? ' on' : '')} style={{ background: c }} aria-label={l} aria-pressed={accent === k2}
            data-explain={`Changes buttons, highlights and the selected menu item to ${l}.`} onClick={() => { setAccent(k2); setA(k2) }} />)}</span></div>
        <div className="row" style={{ padding: '2px 9px 6px', justifyContent: 'space-between' }}><span style={{ fontSize: 13 }}>Text size</span>
          <span className="seg" role="group" aria-label="Text size">{[['', 'A'], ['lg', 'A+'], ['xl', 'A++']].map(([k2, l]) => <button key={k2} className={fs === k2 ? 'on' : ''} aria-pressed={fs === k2} onClick={() => setFs(k2)}>{l}</button>)}</span></div>
        <div className="row" style={{ padding: '2px 9px 6px', justifyContent: 'space-between' }}><span style={{ fontSize: 13 }}>Language</span>
          <select value={getLang()} onChange={(e) => { setLang(e.target.value); onLang() }} aria-label="Language"><option value="en">English</option><option value="hi">हिंदी</option><option value="te">తెలుగు</option></select></div>
        <button onClick={() => setSound(!sound)}><Icon name={sound ? 'bell' : 'belloff'} />Alert sound {sound ? 'on' : 'off'}</button>
        <div className="sep" />
        {['admin', 'supervisor'].includes(user.level) && <button onClick={() => nav('/console')}><Icon name="users" />User & Data Control</button>}
        <button onClick={() => window.open('/field', '_blank')}><Icon name="phone" />Field view (phone)</button>
        {user.role === 'R8' && <button onClick={async () => { if (!confirm('Reset the twin to its starting state? All alerts, cases and edits are cleared (about 1 minute).')) return; toast('Resetting the twin – about a minute…', 'info', 60000); try { await api.post('/api/sim/reset'); location.reload() } catch (e) { toast(e.message, 'danger') } }}><Icon name="refresh" />Reset twin (demo)</button>}
        <div className="sep" />
        <button onClick={() => { auth.clear(); nav('/login') }}><Icon name="logout" />{t('Sign out')}</button>
      </div>}
    </div>
  )
}

const lsGet = (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v) } catch { return d } }
const lsSet = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)) } catch {} }

function SideNav({ menu, setMenu, mini, setMini, allowed, openCount }) {
  const loc = useLocation()
  const [mode, setModeS] = useState(() => lsGet('pdt_navmode2', 'period'))    // 'period' (default, CXO view) | 'type'
  const setMode = (m) => { setModeS(m); lsSet('pdt_navmode2', m) }
  const periods = useMemo(() => periodNav().map((p) => ({ ...p, groups: p.groups.map((g) => ({ ...g, items: g.items.filter(allowed) })).filter((g) => g.items.length) })).filter((p) => p.groups.length), [allowed])
  const groups = mode === 'period' ? periods.flatMap((p) => p.groups.map((g, i) => ({ ...g, head: i === 0 ? p : null,
    sub: (i === 0 || p.groups[i - 1].kind !== g.kind) && !['Guides', 'Video Analytics'].includes(p.period) ? (g.kind === 'dept' ? 'Department use cases' : 'Portal functions') : null })))
    : NAV.map((g) => ({ ...g, items: g.items.filter(allowed) })).filter((g) => g.items.length)
  const here = groups.find((g) => g.items.some((it) => loc.pathname.startsWith(it.to)))?.group
  const [open, setOpen] = useState(() => lsGet('pdt_navgroups', { 'Command Centre': true, 'During Pushkaralu · Command centre': true, 'During Pushkaralu · Police & Zone in-charge': true }))
  useEffect(() => { if (here && !open[here]) setOpen((o) => ({ ...o, [here]: true })) }, [here])
  const flip = (g) => { const v = { ...open, [g]: !open[g] }; setOpen(v); lsSet('pdt_navgroups', v) }
  const [q, setQ] = useState('')
  const nav = useNavigate()
  const hits = useMemo(() => {
    const k = q.trim().toLowerCase()
    if (!k) return null
    const where = {}
    for (const p of PERIODS) for (const g of p.groups) for (const x of g.paths) where[x] ||= `${p.period} › ${g.group}`
    const words = k.split(/\s+/)
    return NAV.flatMap((g) => g.items.filter(allowed).map((it) => ({ ...it, where: where[it.to] || g.group, hay: `${it.label} ${g.group} ${where[it.to] || ''} ${it.x || ''}`.toLowerCase() })))
      .filter((it) => words.every((w) => it.hay.includes(w)))
      .sort((a, b) => (b.label.toLowerCase().includes(k) ? 1 : 0) - (a.label.toLowerCase().includes(k) ? 1 : 0))
  }, [q, allowed])
  return (
    <nav className={'sidebar ' + (menu ? 'open ' : '') + (mini ? 'mini' : '')} aria-label="Main">
      <button className="nav-collapse" onClick={() => setMini(!mini)} aria-label={mini ? 'Expand menu' : 'Collapse menu'}
        data-explain={mini ? 'Opens the side menu to full width with names.' : 'Shrinks the side menu to icons only, to give the map more room.'}>
        <Icon name="menu" size={16} />{!mini && <span>Collapse menu</span>}
      </button>
      {!mini && <div className="nav-mode seg" role="group" aria-label="Arrange the menu"
        data-explain="Arrange the menu by type of function, or by the Pushkaralu period it serves – Pre-Pushkaralu, During Pushkaralu, Post-Pushkaralu – with each department's use cases inside.">
        <button className={mode === 'period' ? 'on' : ''} onClick={() => setMode('period')}>By period</button>
        <button className={mode === 'type' ? 'on' : ''} onClick={() => setMode('type')}>By function</button>
      </div>}
      {!mini && <div className="nav-search"><Icon name="search" size={14} />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a function…" aria-label="Find a function in the menu"
          onKeyDown={(e) => { if (e.key === 'Enter' && hits?.length) { nav(hits[0].to); setQ(''); setMenu(false) } if (e.key === 'Escape') setQ('') }} />
        {q && <button className="iconbtn" aria-label="Clear" onClick={() => setQ('')}><Icon name="close" size={12} /></button>}</div>}
      {hits && <div className="nav-hits">
        {hits.length === 0 && <div className="muted" style={{ padding: '6px 10px', fontSize: 12 }}>No function matches “{q}”</div>}
        {hits.map((it) => <NavLink key={it.to} to={it.to} onClick={() => { setQ(''); setMenu(false) }} aria-label={it.label}>
          <span className="ico" aria-hidden="true"><Icon name={it.ico} /></span><span className="lbl">{t(it.label)}<small>{it.where}</small></span></NavLink>)}
      </div>}
      {!hits && groups.map((g) => {
        const isOpen = mini || open[g.group]
        const active = g.group === here
        return (
          <div key={g.group} className={'nav-group' + (active ? ' here' : '')}>
            {g.head && !mini && <div className="nav-period"><Icon name={g.head.ico} size={14} /><b>{t(g.head.period)}</b><small>{g.head.note}</small></div>}
            {g.sub && !mini && <div className="nav-sub">{g.sub}</div>}
            {mini ? <div className="nav-sep" title={g.group} /> : (
              <button className="nav-gh" onClick={() => flip(g.group)} aria-expanded={!!isOpen}
                data-explain={`${isOpen ? 'Hides' : 'Shows'} the ${g.label || g.group} screens${g.dept ? ` – used by ${g.dept}` : ''}.`} data-explain-quiet="">
                <Icon name={g.ico} size={15} /><span className="nav-gt">{t(g.label || g.group)}{g.dept && <small>{g.dept}</small>}</span><span className={'chev' + (isOpen ? ' on' : '')}><Icon name="chevron" size={13} /></span>
              </button>
            )}
            {isOpen && g.items.map((it) => (
              <NavLink key={it.to} to={it.to} onClick={() => setMenu(false)} data-explain={it.x} data-explain-title={it.label} aria-label={it.label}>
                <span className="ico" aria-hidden="true"><Icon name={it.ico} /></span>{!mini && <span className="lbl">{t(it.label)}</span>}
                {it.count && openCount > 0 && <span className="count">{openCount}</span>}
              </NavLink>
            ))}
          </div>
        )
      })}
      {!mini && <div className="nav-foot"><Logo size={44} /><small>DIVINE · SAFE · SMART</small></div>}
    </nav>
  )
}

// Home › period › department › screen – the path shown above every screen
function Crumbs() {
  const loc = useLocation()
  const nav = useNavigate()
  const it = NAV.flatMap((g) => g.items).find((x) => x.to === loc.pathname)
  if (!it) return null
  let per = null, grp = null
  for (const p of PERIODS) { const g = p.groups.find((g) => g.paths.includes(it.to)); if (g) { per = p; grp = g; break } }
  return <nav className="crumbs" aria-label="Breadcrumb">
    <a href="/" onClick={(e) => { e.preventDefault(); nav('/') }}>Home</a>
    {per && <><span className="sep">›</span><span>{per.period}</span></>}
    {grp && <><span className="sep">›</span><span>{grp.group}</span></>}
    <span className="sep">›</span><b>{it.label}</b>
    <span className="crumbs-x"><ExportMenu label="Export report" /></span>
  </nav>
}

function LiveClock({ t0 }) {
  // sim clock from the server, ticking every second between updates
  const [now, setNow] = useState(Date.now())
  useEffect(() => { const i = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(i) }, [])
  const base = useMemo(() => ({ iso: t0, at: Date.now() }), [t0])
  const [open, setOpen] = useState(false)
  if (!t0) return null
  const d = new Date(new Date(base.iso.slice(0, 19)).getTime() + Math.min(now - base.at, 60000))
  const p = (n) => String(n).padStart(2, '0')
  return <span className="tb-clockwrap">
    <button className="tb-pill tb-clock" title="Change the twin time (jump to snan / aarti)" aria-expanded={open} onClick={() => setOpen(!open)} data-explain="Twin clock (Mela time, IST). Click it to move the simulation to a snan or aarti time. All screens and forecasts use this time."><Icon name="calendar" size={15} />{d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })}, <b>{p(d.getHours())}:{p(d.getMinutes())}:{p(d.getSeconds())}</b><Icon name="chevron" size={13} /></button>
    {open && <div className="tb-clockpop" onClick={(e) => e.stopPropagation()}>
      <div className="row"><b>Change twin time (SIM)</b><button className="iconbtn right" style={{ width: 26, height: 26 }} aria-label="Close" onClick={() => setOpen(false)}><Icon name="close" size={14} /></button></div>
      <DayJump />
      <div className="row" style={{ marginTop: 8, gap: 6 }}>
        <button className="sm" onClick={() => api.post('/api/sim/control', { action: 'ff', minutes: 15 }).catch(() => {})}>+15 min</button>
        <button className="sm" onClick={() => api.post('/api/sim/control', { action: 'ff', minutes: 60 }).catch(() => {})}>+60 min</button>
      </div>
    </div>}
  </span>
}

function Shell() {
  const { state, connected, toasts, soundOn, meta } = useLive()
  const [menu, setMenu] = useState(false)
  const [mini, setMiniS] = useState(() => lsGet('pdt_navmin', false))
  const setMini = (v) => { setMiniS(v); lsSet('pdt_navmin', v); setTimeout(() => window.dispatchEvent(new Event('resize')), 220) }
  const [lang, force] = useState(0)
  const [themeKey, setThemeKey] = useState(getTheme())
  const [sound, setSoundState] = useState(true)
  const [aoi, setAoi] = useState(() => { try { return localStorage.getItem('pdt_aoi') || 'AOI-1' } catch { return 'AOI-1' } })
  const [fs, setFs] = useState(() => { try { return localStorage.getItem('pdt_fs') || '' } catch { return '' } })
  useEffect(() => { document.documentElement.dataset.fs = fs; try { localStorage.setItem('pdt_fs', fs) } catch {} }, [fs])
  useEffect(() => { document.documentElement.lang = getLang() })
  useEffect(() => { const h = (e) => setThemeKey(e.detail); window.addEventListener('pdt-theme', h); return () => window.removeEventListener('pdt-theme', h) }, [])
  const setSound = (v) => { soundOn.current = v; setSoundState(v) }
  const nav = useNavigate()
  const user = auth.user || { role: '', name: '' }  // signed out mid-render: the page is already going to /login
  const allowed = (it) => user.role === 'R8' || it.roles.includes(user.role)
  const feedsBad = state ? Object.values(state.feeds).filter((s) => s !== 'OK').length : 0
  const openCount = state ? state.open_alerts.length : 0
  const pickAoi = (a) => { setAoi(a); try { localStorage.setItem('pdt_aoi', a) } catch {} ; flyTo(AOI[a].center, AOI[a].zoom) }
  return (
    <div className={'app' + (mini ? ' nav-min' : '')}>
      <a className="skip-link" href="#main">Skip to main content</a>
      <header className="topbar">
        <div className="brand">
          <button className="hamb iconbtn" style={{ color: 'inherit' }} aria-label="Menu" onClick={() => setMenu(!menu)}><Icon name="menu" /></button>
          <Logo size={34} />
          {!mini && <div className="hide-sm" title="Rajamahendravaram – Kovvur · Pushkaralu Authority"><b>Rajamahendravaram</b><small>Kovvur · Pushkaralu Authority</small></div>}
        </div>
        <div className="tb-title hide-sm"><b>Pushkaralu 2027</b><small>Digital Twin Command Center</small></div>
        <span className={'tb-pill tb-live' + (connected ? '' : ' off')} data-explain={connected ? 'The twin is receiving live data. All feeds in this POC are simulated (SIM) in the agreed formats.' : 'Connection lost – reconnecting. Numbers on screen may be a few seconds old.'}>
          <span className="dot" /><span className="tb-txt">{connected ? 'Live Operations' : 'Reconnecting…'}</span><span className="sim">SIM</span></span>
        {state && <LiveClock t0={state.t} />}
        <label className="top-aoi hide-sm" data-explain="Moves the map to the chosen area: Pushkar Ghat ghats, Kovvur or the POC corridor."><Icon name="pin" /><select value={aoi} onChange={(e) => pickAoi(e.target.value)} aria-label="Area of interest">
          <option value="AOI-1">Pushkar Ghat / Godavari Ghats</option><option value="AOI-2">Kovvur / Gopadhala Ghat</option><option value="POC">POC corridor · NH-16 (Vijayawada) → Gowthami riverfront</option></select></label>
        <div className="spacer" />
        <GlobalSearch />
        {state?.drill && <span className="pill" style={{ background: 'var(--r-bg)', color: 'var(--r-fg)' }}>DRILL MODE</span>}
        {state && <button className="iconbtn hide-sm" data-explain={feedsBad ? `${feedsBad} data feed(s) have a problem. Click to see which.` : `All data feeds are healthy (${state.integration_health}%). Click to see each feed.`} onClick={() => nav('/admin/feeds')} style={{ color: feedsBad ? 'var(--high)' : 'var(--ok)' }}><Icon name="feeds" /></button>}
        <button className="iconbtn" aria-label={`${openCount} open alerts`} onClick={() => nav('/alerts')} data-explain={`Opens Alerts & Tasks – ${openCount} open now.`}><Icon name="bell" />{openCount > 0 && <span className="count">{openCount}</span>}</button>
        <SimControl />
        <VoiceAvatar />
        <UserMenu user={user} fs={fs} setFs={setFs} sound={sound} setSound={setSound} onLang={() => force((x) => x + 1)} />
      </header>
      <SideNav menu={menu} setMenu={setMenu} mini={mini} setMini={setMini} allowed={allowed} openCount={openCount} />
      <main className="main" id="main" tabIndex={-1} key={themeKey + lang}>
        <Crumbs />
        <Suspense fallback={<div className="page muted">Loading…</div>}>
          <Routes>
            {NAV.flatMap((g) => g.items).filter(allowed).map((it) => <Route key={it.to} path={it.to} element={<it.el />} />)}
            <Route path="*" element={<Navigate to={HOME[user.role] || '/overview'} replace />} />
          </Routes>
        </Suspense>
        <footer className="footer" role="contentinfo">
          <span>© 2026 Rajamahendravaram – Kovvur Pushkaralu Authority</span>
          <span>Pushkaralu Digital Twin portal · v1.0 (POC)</span>
          {state && <span>Data updated {state.t.slice(11, 19)} IST</span>}
          <span>Feeds labelled SIM are simulated</span>
          {state && <span>Weather: {state.weather_source || 'SIM'}</span>}
          <span className="right">Best viewed in Chrome / Edge, 1366 × 768 or higher</span>
        </footer>
      </main>
      <div className="toasts">{toasts.map((x) => <div key={x.id} className={'toast ' + x.kind}>{x.text}</div>)}</div>
    </div>
  )
}

const fmtDate = (iso) => { const d = new Date(iso.slice(0, 10) + 'T00:00:00'); return d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }) }

export default function App() {
  const loc = useLocation()
  if (loc.pathname.startsWith('/field')) return <Field />
  if (loc.pathname.startsWith('/login') || !auth.token || !auth.user) return <Login />
  const mgr = ['admin', 'supervisor'].includes(auth.user.level)
  if (mgr && (loc.pathname.startsWith('/start') || loc.pathname.startsWith('/console'))) {
    return <LiveProvider token={auth.token}><Suspense fallback={<div className="page muted">Loading…</div>}>{loc.pathname.startsWith('/start') ? <Start /> : <Console />}</Suspense></LiveProvider>
  }
  return <LiveProvider token={auth.token}><Shell /></LiveProvider>
}
