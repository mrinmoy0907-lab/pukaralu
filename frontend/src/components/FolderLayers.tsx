// Layers from the data folder, grouped folder by folder (closed until opened), with a tick for a whole folder.
import { useState } from "react";
import Icon from "./Icon";
import { getMapPrefs, setMapPrefs } from "./TwinMap";
import type { FolderMeta } from "./inboxLayers";

export function folderOf(m: FolderMeta) {
  const parts = (m.rel || "").split("/").slice(0, -1);
  const sub = parts[0] === "map_layers" ? parts.slice(2) : parts.slice(1);
  return [m.purpose_label || "Other", ...sub].join(" / ");
}
export function groupLayers(metas: FolderMeta[]) {
  const g = new Map<string, FolderMeta[]>();
  for (const m of metas) {
    const k = folderOf(m);
    if (!g.has(k)) g.set(k, []);
    g.get(k)!.push(m);
  }
  return [...g.entries()].sort((a, b) => a[0].localeCompare(b[0]));
}
const OPEN_KEY = "pk_ibopen";
const readOpen = (): string[] => {
  try {
    return JSON.parse(localStorage.getItem(OPEN_KEY) || "[]");
  } catch {
    return [];
  }
};

export default function FolderLayers({ metas, on }: { metas: FolderMeta[]; on: string[] }) {
  const [open, setOpenS] = useState(() => new Set(readOpen()));
  const setOpen = (k: string) => {
    const s = new Set(open);
    if (s.has(k)) s.delete(k);
    else s.add(k);
    setOpenS(s);
    localStorage.setItem(OPEN_KEY, JSON.stringify([...s]));
  };
  const setIds = (ids: string[], val: boolean) => {
    const cur = new Set(getMapPrefs().inbox ?? on);
    ids.forEach((id) => (val ? cur.add(id) : cur.delete(id)));
    setMapPrefs({ inbox: [...cur] });
  };
  return (
    <div className="fl-list">
      {groupLayers(metas).map(([k, ms]) => {
        const n = ms.filter((m) => on.includes(m.id)).length;
        const isOpen = open.has(k);
        return (
          <div key={k} className={"fl-folder" + (isOpen ? " open" : "")}>
            <div className="fl-head">
              <input type="checkbox" aria-label={`Show every layer in ${k}`} checked={n === ms.length}
                ref={(el) => { if (el) el.indeterminate = n > 0 && n < ms.length; }} onChange={() => setIds(ms.map((m) => m.id), n < ms.length)} />
              <button type="button" className="fl-name" aria-expanded={isOpen} onClick={() => setOpen(k)}>
                <Icon name="chevron" size={12} />
                <span className="fl-ic">📁</span>
                <span className="fl-t">{k}</span>
                <span className="muted fl-n">{n ? `${n}/` : ""}{ms.length}</span>
              </button>
            </div>
            {isOpen && ms.map((m) => (
              <label key={m.id} className="row fl-item" title={`${m.rel ?? m.name} · ${Number(m.features || 0).toLocaleString("en-IN")} features`}>
                <input type="checkbox" checked={on.includes(m.id)} onChange={() => setIds([m.id], !on.includes(m.id))} />
                <span className="dot" style={{ background: m.color }} />
                <span>{m.name}</span>
              </label>
            ))}
          </div>
        );
      })}
    </div>
  );
}
