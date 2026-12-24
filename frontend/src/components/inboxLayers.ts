// Map layers read from the department data folder (D:\pushkaralu\map_layers, camera lists, tables) - shared by every map.
import { req } from "../api";

export type FolderMeta = { id: string; name: string; rel?: string; purpose: string; purpose_label: string; colour: string; color: string; features?: number };

let meta: Promise<FolderMeta[]> | null = null;
const data: Record<string, Promise<any>> = {};
export function loadInboxLayers(force = false): Promise<FolderMeta[]> {
  if (force) {
    meta = null;
    for (const k of Object.keys(data)) delete data[k];
  }
  meta = meta || req<any[]>("GET", "/api/data-folder/layers").then((r) => (r || []).map((m) => ({ ...m, color: m.colour }))).catch(() => []);
  return meta;
}
export function inboxLayerData(m: FolderMeta) {
  data[m.id] = data[m.id] || req<any>("GET", `/api/data-folder/layers/${m.id}.geojson`).catch(() => {
    delete data[m.id];
    return null;
  });
  return data[m.id];
}
export const refreshInbox = () => {
  loadInboxLayers(true);
  window.dispatchEvent(new CustomEvent("pk-inbox"));
};

const esc = (s: unknown) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
export function inboxTooltip(m: FolderMeta) {
  return (p: any) => {
    const keys = Object.keys(p).filter((k) => !k.startsWith("_") && k !== "name" && p[k] !== "" && p[k] != null).slice(0, 5);
    return `<b>${esc(p.name || p.Name || m.name)}</b><br><span style="opacity:.75">${esc(m.purpose_label)} · ${esc(m.name)}</span>` +
      keys.map((k) => `<br>${esc(k)}: <b>${esc(String(p[k]).slice(0, 80))}</b>`).join("");
  };
}

const IS = (types: string[]) => ["match", ["geometry-type"], types, true, false];
/** MapLibre layer definitions for one folder layer (fill + outline, lines, points). */
export function inboxStyle(m: FolderMeta, sid: string) {
  const col = m.color;
  const outline = m.purpose === "boundaries";
  return [
    { id: `ib-${m.id}-f`, type: "fill", source: sid, filter: IS(["Polygon", "MultiPolygon"]), paint: { "fill-color": col, "fill-opacity": outline ? 0.02 : m.purpose === "buildings" ? 0.55 : 0.28 } },
    { id: `ib-${m.id}-o`, type: "line", source: sid, filter: IS(["Polygon", "MultiPolygon"]), paint: { "line-color": col, "line-width": outline ? 2.5 : 1.2, ...(outline ? { "line-dasharray": [3, 2] } : {}) } },
    { id: `ib-${m.id}-l`, type: "line", source: sid, filter: IS(["LineString", "MultiLineString"]), paint: { "line-color": col, "line-width": ["interpolate", ["linear"], ["zoom"], 11, 1.5, 17, 4] } },
    { id: `ib-${m.id}-p`, type: "circle", source: sid, filter: IS(["Point", "MultiPoint"]), paint: { "circle-color": col, "circle-radius": ["interpolate", ["linear"], ["zoom"], 11, 3, 17, 7], "circle-stroke-color": "#fff", "circle-stroke-width": 1.2 } },
  ];
}
