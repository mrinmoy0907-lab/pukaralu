import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, withToken } from '../api'
import { useAsync, useLive } from '../store'
import TwinMap, { boundsOf, getMapPrefs, setMapPrefs } from '../components/TwinMap'
import { refreshInbox } from '../components/inboxLayers'
import { Badge, Card, Empty, Kpi, PageHead, Table, useBusy } from '../components/ui'
import Icon from '../components/Icon'

const FOLDER_UI = {
  map_layers: ['Map layers', 'layers', 'KML · KMZ · Shapefile · GeoJSON · GeoPackage'],
  cameras: ['Camera lists', 'camera', 'Excel / CSV with name + latitude / longitude'],
  videos: ['CCTV videos', 'play', 'MP4 · AVI · MKV · MOV … (file or sub-folder = camera)'],
  va_counts: ['VA people counts', 'users', 'CSV: camera, time, count'],
  tables: ['Other tables', 'data', 'Excel / CSV'],
  documents: ['Documents', 'doc', 'PDF · Word · images'],
}
const ST = { ready: ['Low', 'Ready'], check: ['Medium', 'Check'], error: ['Critical', 'Problem'], 'not used': ['Medium', 'Not used'] }
const KIND = { layer: 'Map layer', table: 'Table', video: 'Video', document: 'Document', other: 'Other' }
const size = (b) => (b > 1 << 30 ? `${(b / (1 << 30)).toFixed(1)} GB` : b > 1 << 20 ? `${(b / (1 << 20)).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`)
const n0 = (v) => Number(v || 0).toLocaleString('en-IN')
const useOnLayers = () => {
  const [on, setOn] = useState(() => getMapPrefs().inbox || [])
  useEffect(() => { const h = (e) => setOn(e.detail.inbox || []); window.addEventListener('pdt-mapprefs', h); return () => window.removeEventListener('pdt-mapprefs', h) }, [])
  const flip = (id, v) => { const s = new Set(getMapPrefs().inbox || []); (v ?? !s.has(id)) ? s.add(id) : s.delete(id); setMapPrefs({ inbox: [...s] }) }
  return [on, flip]
}

function FolderTree({ s }) {
  const sub = s.purposes.map((p) => p.id)
  return (
    <pre className="ib-tree">{`${s.root.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || 'pushkaralu_data'}/
  map_layers/
${sub.map((p, i) => `    ${p}/${' '.repeat(Math.max(1, 16 - p.length))}${s.purposes[i].help}`).join('\n')}
  cameras/            camera lists (Excel / CSV) with latitude / longitude
  videos/             CCTV clips – name or sub-folder = camera
  va_counts/          people counts from the VA vendor (CSV)
  tables/             any other Excel / CSV
  documents/          PDF, Word, images`}</pre>
  )
}

export default function DataFolders() {
  const { toast } = useLive()
  const d = useAsync(() => api.get('/api/inbox'), [], 15000)
  const L = useAsync(() => api.get('/api/inbox/layers'), [d.data?.scanned_at])
  const [busy, run] = useBusy()
  const [folder, setFolder] = useState(null)
  const [q, setQ] = useState('')
  const [sel, setSel] = useState(null)
  const [on, flip] = useOnLayers()
  const s = d.data
  const metas = L.data?.layers || []
  const byId = useMemo(() => Object.fromEntries(metas.map((m) => [m.id, m])), [metas])

  const rescan = async () => {
    try {
      const r = await run(() => api.post('/api/inbox/scan'))
      d.setData(r); refreshInbox()
      toast(`Folders read: ${r.totals.files} files${r.started_counting ? ` · counting people in ${r.started_counting} new video${r.started_counting > 1 ? 's' : ''}` : ''}`, 'success')
    } catch (e) { toast(e.message, 'danger') }
  }
  useEffect(() => { if (s?.status === 'scanning') { const h = setTimeout(() => d.reload?.(), 3000); return () => clearTimeout(h) } return undefined }, [s?.status, s?.progress])

  if (!s) return <div className="page"><PageHead title="Data Folders" /></div>
  const items = s.items.filter((i) => (!folder || i.folder === folder) && (!q || i.path.toLowerCase().includes(q.toLowerCase())))
  const item = s.items.find((i) => i.id === sel)
  const lay = item?.layer ? byId[item.layer] : null
  const tableLayers = item?.table ? metas.filter((m) => m.path === item.path) : []
  const fit = lay?.bbox ? [[lay.bbox[0], lay.bbox[1]], [lay.bbox[2], lay.bbox[3]]] : tableLayers[0]?.bbox ? [[tableLayers[0].bbox[0], tableLayers[0].bbox[1]], [tableLayers[0].bbox[2], tableLayers[0].bbox[3]]] : null
  const pick = (i) => {
    setSel(i.id)
    if (i.layer) flip(i.layer, true)
    if (i.table) for (const m of metas.filter((m) => m.path === i.path)) flip(m.id, true)
  }
  const t = s.totals

  return (
    <div className="page">
      <PageHead title="Data Folders" desc="Put files in the folders on the server – the portal reads them by itself and uses them on every map and screen."
        actions={<button className="primary" disabled={busy || s.status === 'scanning'} onClick={rescan}
          data-explain="Reads all the data folders again. New or changed files are picked up; unchanged files are taken from the last read, so it is quick."
          data-explain-do="Reading the folders… new layers appear in every map's Layers menu, new videos are matched to their cameras.">
          <Icon name="refresh" /> {s.status === 'scanning' ? 'Reading…' : 'Read folders again'}</button>} />

      <div className="ib-status">
        <span className={`ib-dot ${s.status}`} />
        {s.status === 'scanning' ? <span>Reading the folders… <span className="muted">{s.progress}</span></span>
          : s.status === 'error' ? <span style={{ color: 'var(--critical)' }}>{s.error}</span>
            : <span>Last read {s.scanned_at ? new Date(s.scanned_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : '—'} · {n0(t.files)} files
              {s.auto_arranged && <span className="chip" style={{ marginLeft: 8 }} data-explain="The folder is used as the department keeps it. Every file was sorted by what it is: videos, camera lists, map layers (the use guessed from folder and file names), counts, tables and documents. Nothing is written into it.">sorted automatically</span>}</span>}
        <span className="muted" style={{ marginLeft: 'auto' }} data-explain="The folder on the server where the data is kept. Copy files into its sub-folders." data-explain-info="" data-explain-title="Data folder">
          <Icon name="data" size={14} /> <span className="mono">{s.root}</span></span>
      </div>

      <div className="kpis">
        <Kpi label="Map layers" value={n0(t.layers)} sub="in every map's Layers menu" x="Map layers read from map_layers, camera lists and tables. Switch them on in the Layers menu of any map." />
        <Kpi label="Cameras with location" value={n0(t.cameras)} sub="from the camera lists" x="Cameras found in the camera lists with a latitude / longitude." />
        <Kpi label="CCTV videos" value={n0(t.videos)} sub={`${n0(t.videos_located)} placed on the map`} x="Video clips in the videos folder, and how many were matched to a camera location." />
        <Kpi label="Cameras with VA counts" value={n0(t.va_cameras)} sub="drive crowd density" x="Cameras in the VA counts files. Their counts are fed into the crowd density, the same way as live video analytics." />
        <Kpi label="Need attention" value={n0(t.problems)} color={t.problems ? 'var(--high)' : undefined} sub={t.problems ? 'see the reason in the list' : 'all files read'} x="Files that could not be read or are in the wrong folder. The list says why and what to do." />
      </div>

      <div className="ib-folders">
        {s.folders.map((f) => {
          const [label, ico, types] = FOLDER_UI[f.id] || [f.id, 'data', '']
          return (
            <button key={f.id} className={`ib-folder ${folder === f.id ? 'on' : ''}`} onClick={() => setFolder(folder === f.id ? null : f.id)}
              data-explain={f.help} data-explain-title={`${f.id}/`} data-explain-quiet="">
              <span className="ib-fi"><Icon name={ico} /></span>
              <span className="ib-ft"><b>{label}</b>{!s.auto_arranged && <span className="mono">{f.id}/</span>}<span className="muted">{types}</span></span>
              <span className="ib-fn"><b>{f.files}</b>{f.problems > 0 && <Badge v="Medium">{f.problems} to check</Badge>}</span>
            </button>
          )
        })}
      </div>

      <div className="split-poc">
        <div className="col">
          <Card title={folder ? `${FOLDER_UI[folder]?.[0] || folder}` : 'All files'} flush
            right={<input placeholder="Find a file" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 180 }} data-explain="Type part of a file or folder name to filter the list." />}>
            {items.length === 0 ? <Empty>{s.items.length ? 'No file matches.' : 'The folders are empty. Copy files into them (see "How to add data") and click "Read folders again".'}</Empty>
              : <Table rows={items} rowKey={(r) => r.id} selected={sel} onRow={pick} maxHeight={520} cols={[
                { h: '', r: (r) => (r.layer ? <input type="checkbox" checked={on.includes(r.layer)} onClick={(e) => e.stopPropagation()} onChange={() => flip(r.layer)} aria-label="Show on map"
                  data-explain="Shows this layer on every map in the portal (Overview, Live Monitor, M0, M1, M2 …). Untick to hide it." /> : null) },
                { h: 'File', r: (r) => <><b style={{ wordBreak: 'break-word' }}>{r.file}</b><div className="muted" style={{ fontSize: 11 }}>{r.path.split('/').slice(0, -1).join(' / ')}</div>
                  {r.reason && <div style={{ fontSize: 12, color: r.status === 'ready' ? 'var(--muted)' : 'var(--high)' }}>{r.reason}</div>}
                  {r.used_in?.length > 0 && <div className="ib-used">In the twin: {r.used_in.join(' · ')}</div>}</> },
                { h: 'What', r: (r) => <span>{r.purpose_label || KIND[r.kind]}<div className="muted" style={{ fontSize: 11 }}>{
                  r.kind === 'layer' && r.n != null ? `${n0(r.n)} features` : r.kind === 'table' ? `${n0(r.n)} rows${r.points ? ` · ${n0(r.points)} on map` : ''}${r.cameras ? ` · ${r.cameras} cameras` : ''}`
                    : r.kind === 'video' ? (r.located ? r.camera || 'placed' : 'location not found') : size(r.size)}</div></span> },
                { h: 'Status', r: (r) => <Badge v={ST[r.status]?.[0] || 'Low'}>{ST[r.status]?.[1] || r.status}</Badge> },
              ]} />}
          </Card>
          <TwinUse twin={s.twin} />
          <Card title="How to add data">
            <div className="hint" style={{ marginBottom: 6 }}>Copy files into these folders on the server and click <b>Read folders again</b> – or just wait: the portal checks the folders every few seconds and updates every map by itself. Files are never changed.</div>
            {s.auto_arranged && <div className="hint" style={{ marginBottom: 6 }}>This data folder keeps the department's own layout – no need to rearrange it. Each file is sorted by type: videos (camera = sub-folder or file name), Excel / CSV with camera names and coordinates (camera lists), SHP / KML / KMZ / GeoJSON (map layers, grouped by what their folder and file names say), VA count CSVs, other tables and documents. The list above shows how each file was understood.</div>}
            <FolderTree s={s} />
            <div className="hint">Any coordinate system is fine – the portal converts it. A shapefile needs its .dbf, .shx and .prj next to it. CCTV videos are matched to the camera list by name and people in them are counted automatically.</div>
          </Card>
        </div>
        <div className="col">
          <TwinMap center={[81.7672, 17.0068]} zoom={13} fit={fit} style={{ minHeight: 460 }} />
          {item ? <ItemDetail item={item} lay={lay} tableLayers={tableLayers} on={on} flip={flip} /> :
            <Card title="No file selected"><div className="muted">—</div></Card>}
        </div>
      </div>
    </div>
  )
}

const ROLE = { op: 'Outer Parking', ip: 'Inner Parking', shuttle_main: 'Shuttle route', shuttle_alt: 'Alternate shuttle route', nh_approach: 'NH approach',
  walk_in: 'Walking route in', walk_out: 'Walking route out', fob: 'FOB', bridge_in: 'River crossing (in)', bridge_out: 'River crossing (out)' }

/** What the twin took from the map-layer folders: corridor (M0 / M1 / M2), zone outlines, parking, draft zones. */
function TwinUse({ twin }) {
  const nav = useNavigate()
  if (!twin) return null
  const rows = [
    ...twin.corridor.map((r) => ({ k: 'c' + r.role, what: `M0 corridor – ${ROLE[r.role] || 'Junction ' + r.role.toUpperCase()}`, name: r.feature, file: r.file })),
    ...twin.zones.map((r) => ({ k: 'z' + r.id, what: 'Zone outline replaced', name: r.name, file: r.file })),
    ...twin.parking.map((r) => ({ k: 'p' + r.id, what: 'Parking lot outline', name: r.name, file: r.file })),
    ...twin.drafts.map((r) => ({ k: 'd' + r.id, what: r.status === 'Draft' || r.status === 'Review' ? 'New zone – waiting for confirmation' : 'New zone', name: r.name, file: r.file, draft: true })),
  ]
  return <Card title="Used in the twin" right={twin.drafts.length > 0 && <button className="sm" onClick={() => nav('/planning/zones')} data-explain="Opens Zone Management, where the zone in-charge confirms new zones from the data folders.">Confirm new zones</button>}>
    <div className="hint" style={{ marginBottom: 6 }}>Map layers are matched to the twin by the name of each shape (e.g. “Outer Parking”, “APSRTC shuttle route”, “Holding Area S1”). A matched shape replaces the twin's outline everywhere – M0, M1, M2, capacity and cameras. Remove the file and the original comes back.</div>
    {rows.length ? <Table rows={rows} rowKey={(r) => r.k} cols={[{ h: 'Used for', r: (r) => <b>{r.what}</b> }, { h: 'Shape', r: (r) => r.name }, { h: 'File', r: (r) => <span className="muted" style={{ fontSize: 11, wordBreak: 'break-word' }}>{r.file}</span> }]} />
      : <div className="muted">No matches</div>}
    {twin.skipped?.length > 0 && <div style={{ marginTop: 8, fontSize: 12 }}>{twin.skipped.map((r, i) => <div key={i} style={{ color: 'var(--high)' }}>{r.feature}: {r.why}</div>)}</div>}
    {twin.at && <div className="muted" style={{ fontSize: 11, marginTop: 6 }}>Last applied at twin time {new Date(twin.at).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}</div>}
  </Card>
}

function ItemDetail({ item, lay, tableLayers, on, flip }) {
  const nav = useNavigate()
  if (item.kind === 'layer' && lay) return <LayerDetail lay={lay} on={on} flip={flip} />
  if (item.kind === 'table' && item.table) return <TableDetail item={item} layers={tableLayers} on={on} flip={flip} />
  if (item.kind === 'video') return <Card title={item.file}><div>{item.located ? `Camera: ${item.camera || 'placed on the map'}` : 'Camera location not found yet.'}</div>
    <button className="primary sm" style={{ marginTop: 8 }} onClick={() => nav('/data/videos')} data-explain="Opens the CCTV video page to play this clip and count the people in it.">Open in CCTV Videos</button></Card>
  return (
    <Card title={item.file}>
      {item.reason && <div style={{ color: item.status === 'ready' ? undefined : 'var(--high)' }}>{item.reason}</div>}
      <div className="muted" style={{ fontSize: 12 }}>{size(item.size)} · changed {item.modified ? new Date(item.modified).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : '—'}</div>
      <a className="btn sm" style={{ marginTop: 8, display: 'inline-flex' }} href={withToken(`/api/inbox/files/${item.id}`)} target="_blank" rel="noreferrer" data-explain="Downloads the original file.">
        <Icon name="download" /> Download</a>
    </Card>
  )
}

function LayerDetail({ lay, on, flip }) {
  const fc = useAsync(() => api.get(`/api/inbox/layers/${lay.id}`), [lay.id])
  const feats = fc.data?.features || []
  const cols = lay.columns.filter((c) => c !== 'description').slice(0, 5)
  return (
    <Card title={lay.name} flush right={<label className="row" style={{ gap: 6, fontSize: 12 }}><input type="checkbox" checked={on.includes(lay.id)} onChange={() => flip(lay.id)} />on every map</label>}>
      <div className="row" style={{ gap: 6, flexWrap: 'wrap', padding: '8px 12px' }}>
        <span className="chip"><span className="dot" style={{ background: lay.color }} />{lay.purpose_label}</span>
        <span className="chip"><b>{n0(lay.n)}</b> {lay.geom === 'point' ? 'points' : lay.geom === 'line' ? 'lines' : lay.geom === 'polygon' ? 'areas' : 'features'}</span>
        {lay.dataset && <span className="chip" data-explain="This layer now replaces the placeholder data for this item in Data Sources." data-explain-info="">Used for {lay.dataset}</span>}
        {lay.note && <span className="chip">{lay.note}</span>}
        {lay.big && <span className="chip">large layer – maps load the part in view</span>}
      </div>
      <Table rows={feats.slice(0, 300)} rowKey={(r) => r.properties._i} maxHeight={300} empty="Loading…" cols={[
        { h: 'Name', r: (r) => <b>{r.properties.name || `#${r.properties._i + 1}`}</b> },
        ...cols.filter((c) => c !== 'name').map((c) => ({ h: c, r: (r) => <span style={{ fontSize: 12 }}>{String(r.properties[c] ?? '')}</span> }))]} />
      {feats.length > 300 && <div className="hint" style={{ padding: '4px 12px' }}>First 300 of {n0(feats.length)} shown.</div>}
    </Card>
  )
}

function TableDetail({ item, layers, on, flip }) {
  const [sheet, setSheet] = useState(null)
  const [q, setQ] = useState('')
  const t = useAsync(() => api.get(`/api/inbox/tables/${item.table}?limit=300${sheet ? `&sheet=${encodeURIComponent(sheet)}` : ''}${q ? `&q=${encodeURIComponent(q)}` : ''}`), [item.table, sheet, q])
  const x = t.data
  const sheets = x?.meta?.sheets || []
  const cur = sheets.find((s) => s.sheet === (x?.sheet || sheet))
  return (
    <Card title={item.file} flush right={<input placeholder="Search rows" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 150 }} />}>
      <div className="row" style={{ gap: 6, flexWrap: 'wrap', padding: '8px 12px' }}>
        {sheets.length > 1 && <span className="seg">{sheets.map((s) => <button key={s.sheet} className={(x?.sheet || sheet) === s.sheet ? 'on' : ''} onClick={() => setSheet(s.sheet)}>{s.sheet}</button>)}</span>}
        {cur && <span className="chip">{n0(cur.n)} rows</span>}
        {cur?.coord_cols ? <span className="chip" data-explain-info="" data-explain="The columns the portal found the location in.">location from <b>{cur.coord_cols}</b></span> : <span className="chip">no location columns</span>}
        {layers.map((m) => <label key={m.id} className="row chip" style={{ gap: 4 }}><input type="checkbox" checked={on.includes(m.id)} onChange={() => flip(m.id)} />on every map</label>)}
      </div>
      <Table rows={x?.rows || []} rowKey={(r, i) => i} maxHeight={340} empty={t.data ? 'No rows' : 'Loading…'}
        cols={(x?.columns || []).slice(0, 8).map((c) => ({ h: c, r: (r) => <span style={{ fontSize: 12 }}>{String(r[c] ?? '')}</span> }))} />
      {x && x.total > (x.rows || []).length && <div className="hint" style={{ padding: '4px 12px' }}>First {x.rows.length} of {n0(x.total)} rows shown – search to find others.</div>}
    </Card>
  )
}

// ------------------------------------------------------------------------------------------------- CCTV videos
export function CctvVideos() {
  const { toast } = useLive()
  const nav = useNavigate()
  const V = useAsync(() => api.get('/api/inbox/videos'), [], 8000)
  const C = useAsync(() => api.get('/api/inbox/cameras'), [])
  const [busy, run] = useBusy()
  const [sel, setSel] = useState(null)
  const [vid, setVid] = useState(null)
  const [fallback, setFallback] = useState(false)
  const [placing, setPlacing] = useState(false)
  const [q, setQ] = useState('')
  const vids = V.data?.videos || []
  const cams = C.data?.cameras || []
  const groups = useMemo(() => {
    const g = {}
    for (const v of vids) (g[v.camera_name || v.camera_label] = g[v.camera_name || v.camera_label] || []).push(v)
    return Object.entries(g).map(([name, list]) => ({ name, list, located: list[0].located, counting: list.some((v) => v.counting), feed: list.find((v) => v.feed)?.feed }))
      .filter((g) => !q || g.name.toLowerCase().includes(q.toLowerCase())).sort((a, b) => (b.counting - a.counting) || a.name.localeCompare(b.name))
  }, [vids, q])
  const grp = groups.find((g) => g.name === sel) || null
  const v = vids.find((x) => x.id === vid) || grp?.list[0] || null
  useEffect(() => { setFallback(!!v && !v.web) }, [v?.id])

  const toggleCount = async (x) => {
    try { await run(() => api.post(`/api/inbox/videos/${x.id}/count`, { on: !x.counting })); V.reload?.(); toast(x.counting ? 'Stopped counting this video' : 'Counting people – the density appears on the maps within a minute', 'success') } catch (e) { toast(e.message, 'danger') }
  }
  const placeAt = async (body) => {
    try { await run(() => api.post(`/api/inbox/videos/${v.id}/place`, body)); setPlacing(false); V.reload?.(); C.reload?.(); toast('Camera placed', 'success') } catch (e) { toast(e.message, 'danger') }
  }
  const layers = useMemo(() => {
    const pts = { type: 'FeatureCollection', features: cams.map((c) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [c.lon, c.lat] },
      properties: { id: c.id, name: c.name, n: c.videos.length, c: c.videos.some((id) => vids.find((x) => x.id === id)?.counting) ? '#e91e63' : c.videos.length ? '#2ecc71' : '#95a5a6', sel: c.name === sel ? 1 : 0 } })) }
    const extra = { type: 'FeatureCollection', features: groups.filter((g) => g.located && !cams.some((c) => c.name === g.name)).map((g) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [g.list[0].lon, g.list[0].lat] },
      properties: { name: g.name, n: g.list.length, c: g.counting ? '#e91e63' : '#2ecc71', sel: g.name === sel ? 1 : 0 } })) }
    pts.features.push(...extra.features)
    return [{ id: 'cv-cams', type: 'circle', data: pts, paint: { 'circle-radius': ['case', ['==', ['get', 'sel'], 1], 10, ['>', ['get', 'n'], 0], 7, 4], 'circle-color': ['get', 'c'], 'circle-stroke-color': ['case', ['==', ['get', 'sel'], 1], '#fff', '#111'], 'circle-stroke-width': ['case', ['==', ['get', 'sel'], 1], 3, 1] },
      onClick: placing ? undefined : (f) => { if (f.properties.n > 0) { setSel(f.properties.name); setVid(null) } },
      tooltip: (p) => `<b>${p.name}</b><br>${p.n ? `${p.n} video${p.n > 1 ? 's' : ''} – click to play` : 'no video yet'}` }]
  }, [cams, vids, groups, sel, placing])
  const fit = useMemo(() => (cams.length ? boundsOf({ type: 'FeatureCollection', features: cams.map((c) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [c.lon, c.lat] } })) }) : null), [cams.length])
  const fly = v?.located ? { center: [v.lon, v.lat], zoom: 16 } : null
  const t = { clips: vids.length, cams: groups.length, located: groups.filter((g) => g.located).length, counting: vids.filter((x) => x.counting).length }

  return (
    <div className="page">
      <PageHead title="CCTV Videos" desc="Clips from the videos folder, placed at their camera. Counting people in a clip feeds the crowd density on every map."
        actions={<button onClick={() => nav('/va/density')} data-explain="Opens Camera → Density: how each camera's people count becomes density on the map.">Camera → Density</button>} />
      <div className="kpis">
        <Kpi label="Video clips" value={t.clips} x="Video files in the videos folder." />
        <Kpi label="Cameras with clips" value={t.cams} sub={`${t.located} placed on the map`} x="Cameras the clips belong to (from the file or sub-folder name), and how many were found in the camera list." />
        <Kpi label="Counting people now" value={t.counting} sub={`first ${V.data?.auto ?? 4} start by themselves`} color={t.counting ? 'var(--accent)' : undefined}
          x="Clips being analysed: people are counted in each frame and turned into density at the camera's place. A few start automatically; switch on others with Count people." />
      </div>
      {!vids.length && V.data && <Card><Empty>No videos yet. Copy CCTV clips into the <b className="mono">videos/</b> folder and the camera list (Excel with latitude / longitude) into <b className="mono">cameras/</b>, then click "Read folders again" on Data Folders.</Empty></Card>}
      {vids.length > 0 && <div className="split-poc">
        <div className="col">
          <Card title="Cameras" flush right={<input placeholder="Find camera" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 150 }} />}>
            <Table rows={groups} rowKey={(r) => r.name} selected={sel} onRow={(r) => { setSel(r.name); setVid(null) }} maxHeight={560} cols={[
              { h: 'Camera', r: (r) => <><b>{r.name}</b><div className="muted" style={{ fontSize: 11 }}>{r.list.length} clip{r.list.length > 1 ? 's' : ''}</div></> },
              { h: 'Place', r: (r) => (r.located ? <Badge v="Low">on map</Badge> : <Badge v="Medium">not found</Badge>) },
              { h: 'People', r: (r) => (r.counting ? <span><b>{r.feed?.count ?? '…'}</b>{r.feed?.density != null && <span className="muted"> · {r.feed.density} /m²</span>}</span> : <span className="muted">—</span>) },
            ]} />
          </Card>
        </div>
        <div className="col">
          {v ? <Card title={grp?.name || v.camera_label} right={<span className="row" style={{ gap: 6 }}>
            <button className={v.counting ? 'on' : 'primary'} disabled={busy || !v.located} onClick={() => toggleCount(v)}
              data-explain={v.counting ? 'Stops counting people in this clip. The camera goes back to no data.' : 'Counts people in every frame of this clip and turns the count into density at the camera (people ÷ ground it sees). The density shows on every map.'}
              data-explain-do={v.counting ? 'Counting stopped.' : 'Counting started – the count and density appear here and on the maps within a minute.'}>{v.counting ? 'Stop counting' : 'Count people'}</button>
          </span>}>
            {fallback ? <img className="cv-player" src={withToken(`/api/inbox/videos/${v.id}/live`)} alt={`Video ${v.file}`} />
              : <video key={v.id} className="cv-player" controls autoPlay muted poster={withToken(`/api/inbox/videos/${v.id}/thumb.jpg`)} src={withToken(`/api/inbox/videos/${v.id}/file`)} onError={() => setFallback(true)} />}
            <div className="row" style={{ gap: 6, flexWrap: 'wrap', marginTop: 6, fontSize: 12 }}>
              {v.start && <span className="chip">{new Date(v.start).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}{v.end ? ` – ${new Date(v.end).toLocaleTimeString('en-IN', { timeStyle: 'short' })}` : ''}</span>}
              {v.probe?.width > 0 && <span className="chip">{v.probe.width}×{v.probe.height}{v.probe.seconds ? ` · ${Math.round(v.probe.seconds / 60)} min` : ''}</span>}
              {fallback && <span className="chip" data-explain-info="" data-explain="The browser cannot play this video format directly, so the portal shows it frame by frame.">frame-by-frame view</span>}
              {v.feed?.status && v.counting && <span className="chip">counting: {v.feed.status}{v.feed.count != null ? ` · ${v.feed.count} people` : ''}</span>}
              {v.feed?.warning && <span className="chip" style={{ color: 'var(--high)' }}>{v.feed.warning}</span>}
            </div>
            {grp && grp.list.length > 1 && <div className="cv-clips">{grp.list.map((x) => <button key={x.id} className={x.id === v.id ? 'on' : ''} onClick={() => setVid(x.id)} data-explain-quiet="" data-explain={`Plays ${x.file}`}>
              <img src={withToken(`/api/inbox/videos/${x.id}/thumb.jpg`)} alt="" loading="lazy" /><span>{x.start ? new Date(x.start).toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' }) : x.file}</span></button>)}</div>}
            <div className="cv-place">
              {v.located ? <span className="muted">Placed at {v.lat.toFixed(5)}, {v.lon.toFixed(5)}{v.camera_name ? ` · from the camera list (${Math.round((v.match || 1) * 100)}% name match)` : ''}</span>
                : <span style={{ color: 'var(--high)' }}>This camera is not in the camera list.</span>}
              <select value="" onChange={(e) => e.target.value && placeAt({ camera: e.target.value })} aria-label="Choose camera" data-explain="Choose the right camera from the camera list if the name match is wrong or missing.">
                <option value="">Choose from camera list…</option>{cams.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
              <button className={placing ? 'on' : ''} onClick={() => setPlacing(!placing)} data-explain="Then click on the map where this camera is.">{placing ? 'Click the map…' : 'Place on map'}</button>
            </div>
          </Card> : <Card title="No camera selected"><div className="muted">—</div></Card>}
          <TwinMap center={[81.7672, 17.0068]} zoom={12.5} fit={fit} flyTo={fly} layers={layers} style={{ minHeight: 400 }} onClick={placing && v ? (ll) => placeAt({ lon: ll.lng, lat: ll.lat }) : undefined}>
            <div className="map-overlay bl legend"><div className="item"><span className="dot" style={{ background: '#e91e63' }} />counting people</div><div className="item"><span className="dot" style={{ background: '#2ecc71' }} />has videos</div><div className="item"><span className="dot" style={{ background: '#95a5a6' }} />in camera list, no video</div></div>
          </TwinMap>
        </div>
      </div>}
    </div>
  )
}
