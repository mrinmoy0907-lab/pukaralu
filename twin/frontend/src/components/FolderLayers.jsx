// Layers from the data folders, grouped folder by folder (closed until opened), with a tick for a whole folder.
import React, { useState } from 'react'
import { getMapPrefs, setMapPrefs } from './TwinMap'
import Icon from './Icon'

/** Folder of a layer: the purpose folder (Parking, Holding areas …) plus any sub-folders under it. */
export function folderOf(m) {
  // bundled department data is listed as built-in/<the same layout>: group it with the data-folder files of the same kind
  const parts = (m.path || '').replace(/^built-in\//, '').split('/').slice(0, -1)
  const sub = parts[0] === 'map_layers' ? parts.slice(2) : parts.slice(1)
  return [m.group || m.purpose_label || 'Other', ...sub].join(' / ')
}

export function groupLayers(metas) {
  const g = new Map()
  for (const m of metas) { const k = folderOf(m); if (!g.has(k)) g.set(k, []); g.get(k).push(m) }
  return [...g.entries()].sort((a, b) => a[0].localeCompare(b[0]))
}

const OPEN_KEY = 'pdt_ibopen'
const readOpen = () => { try { return JSON.parse(localStorage.getItem(OPEN_KEY) || '[]') } catch { return [] } }

export default function FolderLayers({ metas, on, rowClass = 'row', compact = false }) {
  const [open, setOpenS] = useState(() => new Set(readOpen()))
  const setOpen = (k) => { const s = new Set(open); s.has(k) ? s.delete(k) : s.add(k); setOpenS(s); try { localStorage.setItem(OPEN_KEY, JSON.stringify([...s])) } catch { /* private window */ } }
  const setIds = (ids, val) => { const cur = new Set(getMapPrefs().inbox || []); ids.forEach((id) => (val ? cur.add(id) : cur.delete(id))); setMapPrefs({ inbox: [...cur] }) }
  return <div className={'fl-list' + (compact ? ' compact' : '')}>
    {groupLayers(metas).map(([k, ms]) => {
      const n = ms.filter((m) => on.includes(m.id)).length
      const isOpen = open.has(k)
      return <div key={k} className={'fl-folder' + (isOpen ? ' open' : '')}>
        <div className="fl-head">
          <input type="checkbox" aria-label={`Show every layer in ${k}`} checked={n === ms.length} ref={(el) => { if (el) el.indeterminate = n > 0 && n < ms.length }}
            onChange={() => setIds(ms.map((m) => m.id), n < ms.length)} />
          <button type="button" className="fl-name" aria-expanded={isOpen} onClick={() => setOpen(k)}>
            <Icon name="chevron" size={12} /><span className="fl-ic">📁</span><span className="fl-t">{k}</span><span className="muted fl-n">{n ? `${n}/` : ''}{ms.length}</span>
          </button>
        </div>
        {isOpen && ms.map((m) => <label key={m.id} className={rowClass + ' fl-item'} title={`${m.path} · ${Number(m.n || 0).toLocaleString('en-IN')} features`}>
          <input type="checkbox" checked={on.includes(m.id)} onChange={() => setIds([m.id], !on.includes(m.id))} />
          <span className="dot" style={{ background: m.color }} /><span>{m.name}</span>
        </label>)}
      </div>
    })}
  </div>
}
