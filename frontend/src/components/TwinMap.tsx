/* Map of the twin (MapLibre GL), the same component as the Nashik twin: base-map swatches, place names, street-name
   overlay, terrain + hillshade, 3D buildings, data-folder layers by folder, coordinates bar and map sizing. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import Icon from "./Icon";
import FolderLayers from "./FolderLayers";
import { inboxLayerData, inboxStyle, inboxTooltip, loadInboxLayers, type FolderMeta } from "./inboxLayers";

const PREF_KEY = "pk_mapprefs1";
type Prefs = { basemap: string; opacity: number | null; terrain: boolean; exaggeration: number; buildings: boolean; labels: boolean; overlay: string; coords: boolean; threeD: boolean; inbox: string[] | null };
const DEFAULT_PREFS: Prefs = { basemap: "auto", opacity: null, terrain: false, exaggeration: 1.5, buildings: false, labels: true, overlay: "none", coords: true, threeD: false, inbox: null };
const BASE_CHOICES: [string, string, string][] = [
  ["esri-imagery", "Ortho imagery", "linear-gradient(135deg,#4d5b3a,#8a7f5c 45%,#5e6d4c)"],
  ["osm", "Street map", "linear-gradient(135deg,#f2efe9,#fff 50%,#e8d6b0)"],
  ["carto", "Light", "linear-gradient(135deg,#f5f5f3,#e3e7ea)"],
  ["carto-dark", "Dark", "linear-gradient(135deg,#1d2430,#2e3846)"],
  ["topo", "Terrain", "linear-gradient(135deg,#dfe8c8,#c9b98f 60%,#f0ead6)"],
  ["none", "Twin only", "repeating-linear-gradient(45deg,#eef2f6 0 6px,#dde3ec 6px 12px)"],
];
export const effectiveBasemap = (p = getMapPrefs()) => (p.basemap === "auto" ? "esri-imagery" : p.basemap);
const effectiveOpacity = (p: Prefs, id: string) => p.opacity ?? (id === "carto-dark" ? 0.6 : 1);
export function flyTo(center: [number, number], zoom?: number) {
  window.dispatchEvent(new CustomEvent("pk-fly", { detail: { center, zoom } }));
}
export function getMapPrefs(): Prefs {
  try {
    return { ...DEFAULT_PREFS, ...JSON.parse(localStorage.getItem(PREF_KEY) || "{}") };
  } catch {
    return { ...DEFAULT_PREFS };
  }
}
export function setMapPrefs(p: Partial<Prefs>) {
  const v = { ...getMapPrefs(), ...p };
  try {
    localStorage.setItem(PREF_KEY, JSON.stringify(v));
  } catch {
    /* private window */
  }
  window.dispatchEvent(new CustomEvent("pk-mapprefs", { detail: v }));
}
function useMapPrefs() {
  const [p, setP] = useState(getMapPrefs);
  useEffect(() => {
    const h = (e: Event) => setP((e as CustomEvent).detail);
    window.addEventListener("pk-mapprefs", h);
    return () => window.removeEventListener("pk-mapprefs", h);
  }, []);
  return p;
}
const getJSON = (u: string) => fetch(u).then((r) => (r.ok ? r.json() : null)).catch(() => null);
let catalogue: Promise<any> | null = null;
const loadCatalogue = () => (catalogue = catalogue || getJSON("/api/opendata"));
const labelCache: Record<number, Promise<any[]>> = {};
const loadLabels = (sid: number) => (labelCache[sid] = labelCache[sid] || getJSON(`/api/labels?site_id=${sid}`).then((x) => x || []));
const bldgCache: Record<number, Promise<any>> = {};
const loadRealBuildings = (sid: number) => (bldgCache[sid] = bldgCache[sid] || getJSON(`/api/opendata/buildings?site_id=${sid}`));
export const resetOpenData = () => {
  catalogue = null;
  for (const k of Object.keys(labelCache)) delete labelCache[Number(k)];
  for (const k of Object.keys(bldgCache)) delete bldgCache[Number(k)];
  setMapPrefs({});
};
const RANK_ZOOM: Record<number, number> = { 1: 13.2, 2: 15.2, 3: 16.6 };
const LABEL_STYLE: Record<string, string> = { water: "lbl-water", landmark: "lbl-landmark", road: "lbl-road", zone: "lbl-zone", transport: "lbl-place", area: "lbl-place", place: "lbl-place" };
const abs = (tiles: string[]) => tiles.map((u) => (u.startsWith("/") ? location.origin + u : u));
// tiles go through the portal cache when the server reaches the provider; otherwise the browser loads them directly
const tileRoute: Record<string, Promise<string[]>> = {};
function resolveTiles(entry: any): Promise<string[] | null> {
  if (!entry?.tiles) return Promise.resolve(null);
  if (!entry.upstream) return Promise.resolve(abs(entry.tiles));
  if (!tileRoute[entry.id]) {
    const probe = abs(entry.tiles)[0].replace("{z}", "3").replace("{x}", "5").replace("{y}", "3");
    tileRoute[entry.id] = fetch(probe).then((r) => (r.ok ? abs(entry.tiles) : [entry.upstream])).catch(() => [entry.upstream]);
  }
  return tileRoute[entry.id];
}

export type MapLayer = {
  id: string;
  type: "fill" | "line" | "circle" | "symbol" | "fill-extrusion" | "heatmap";
  data: any;
  paint?: Record<string, any>;
  layout?: Record<string, any>;
  filter?: any;
  minzoom?: number;
  onClick?: (f: any, ll: maplibregl.LngLat, e: any) => void;
  tooltip?: (p: any, f: any) => string | null;
};
export type Toggle = { key: string; label: string; on: boolean; onChange: () => void; swatch?: string };

export default function TwinMap({
  siteId, center = [81.77, 17.0], zoom = 15, pitch = 0, bearing = 0, layers = [], onClick, fit, className = "", drawing = false, children, onMove, toggles, sizer = true, style,
}: {
  siteId?: number | null; center?: [number, number]; zoom?: number; pitch?: number; bearing?: number; layers?: (MapLayer | null | false)[];
  onClick?: (ll: maplibregl.LngLat, e: any) => void; fit?: [[number, number], [number, number]] | null; className?: string; drawing?: boolean;
  children?: ReactNode; onMove?: (m: maplibregl.Map) => void; toggles?: Toggle[]; sizer?: boolean | "max"; style?: React.CSSProperties;
}) {
  const sz = useMapResize(zoom, style, sizer);
  const ref = useRef<HTMLDivElement>(null);
  const mapRef = useRef<any>(null);
  const [ready, setReady] = useState(false);
  const handlers = useRef<Record<string, { onClick?: MapLayer["onClick"]; tooltip?: MapLayer["tooltip"] }>>({});
  const layerState = useRef<Record<string, any>>({});
  const order = useRef("");
  const popup = useRef<maplibregl.Popup | null>(null);
  const onClickRef = useRef(onClick);
  onClickRef.current = onClick;
  const prefs = useMapPrefs();
  const [cat, setCat] = useState<any>(null);
  const [panel, setPanel] = useState(false);
  const [cursor, setCursor] = useState<[number, number] | null>(null);
  const [centre, setCentre] = useState<number[]>(center);
  useEffect(() => {
    loadCatalogue().then(setCat);
  }, []);
  const real = (layers.filter(Boolean) as MapLayer[]).filter((L) => L.data);
  const layersRef = useRef(real);
  layersRef.current = real;

  // ------------------------------------------------ layers from the data folders (on / off per browser, same on every map)
  const [ibMeta, setIbMeta] = useState<FolderMeta[]>([]);
  useEffect(() => {
    const load = () => loadInboxLayers().then(setIbMeta);
    load();
    window.addEventListener("pk-inbox", load);
    return () => window.removeEventListener("pk-inbox", load);
  }, []);
  // until the user picks, the department boundaries are shown
  const ibOn = (prefs.inbox ?? ibMeta.filter((m) => m.purpose === "boundaries").map((m) => m.id)).filter((id) => ibMeta.some((m) => m.id === id));
  const ibKey = ibOn.join(",");
  useEffect(() => {
    const map = mapRef.current;
    if (!ready) return undefined;
    let stop = false;
    const want = new Set(ibOn);
    for (const L of map.getStyle().layers || []) {
      const m = /^ib-(.+)-[folp]$/.exec(L.id);
      if (m && !want.has(m[1])) {
        map.removeLayer(L.id);
        delete handlers.current[L.id];
      }
    }
    for (const id of Object.keys(map.getStyle().sources || {})) if (id.startsWith("ibsrc-") && !want.has(id.slice(6))) map.removeSource(id);
    for (const m of ibMeta.filter((x) => want.has(x.id)))
      inboxLayerData(m).then((fc) => {
        if (stop || !fc) return;
        const sid = "ibsrc-" + m.id;
        if (!map.getSource(sid)) map.addSource(sid, { type: "geojson", data: fc });
        else map.getSource(sid).setData(fc);
        const before = layersRef.current.find((L) => map.getLayer(L.id))?.id;
        for (const def of inboxStyle(m, sid)) {
          if (!map.getLayer(def.id)) map.addLayer(def as any, before);
          handlers.current[def.id] = { tooltip: inboxTooltip(m) };
        }
      });
    return () => {
      stop = true;
    };
  }, [ready, ibKey, ibMeta]);

  // ------------------------------------------------ the map
  useEffect(() => {
    const map: any = new maplibregl.Map({
      container: ref.current!,
      style: { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#e7ecf1" } }] },
      center, zoom, pitch: pitch || (getMapPrefs().threeD ? 55 : 0), bearing, attributionControl: false, maxPitch: 75,
    });
    const onFly = (e: Event) => {
      const d = (e as CustomEvent).detail;
      map.flyTo({ center: d.center, zoom: d.zoom || map.getZoom(), duration: 1100 });
    };
    window.addEventListener("pk-fly", onFly);
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    map.addControl(new maplibregl.AttributionControl({ compact: true, customAttribution: "Base © OpenStreetMap contributors · APSAC boundary · layout indicative, feeds SIM" }));
    popup.current = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 8, maxWidth: "320px" });
    map.on("load", () => setReady(true));
    map.on("error", (e: any) => console.warn("map error", e?.error?.message || e));
    map.on("click", (e: any) => {
      const ids = Object.keys(handlers.current).filter((id) => map.getLayer(id) && handlers.current[id].onClick);
      if (ids.length) {
        const feats = map.queryRenderedFeatures(e.point, { layers: ids });
        if (feats.length) {
          handlers.current[feats[0].layer.id].onClick!(feats[0], e.lngLat, e);
          return;
        }
      }
      onClickRef.current?.(e.lngLat, e);
    });
    map.on("mousemove", (e: any) => {
      setCursor([e.lngLat.lng, e.lngLat.lat]);
      const ids = Object.keys(handlers.current).filter((id) => map.getLayer(id) && (handlers.current[id].tooltip || handlers.current[id].onClick));
      const feats = ids.length ? map.queryRenderedFeatures(e.point, { layers: ids }) : [];
      map.getCanvas().style.cursor = feats.length ? "pointer" : "";
      const f = feats.find((x: any) => handlers.current[x.layer.id].tooltip);
      if (f) {
        const html = handlers.current[f.layer.id].tooltip!(f.properties, f);
        if (html) {
          popup.current!.setLngLat(e.lngLat).setHTML(html).addTo(map);
          return;
        }
      }
      popup.current!.remove();
    });
    map.on("moveend", () => {
      const c = map.getCenter();
      setCentre([c.lng, c.lat, map.getZoom()]);
      if (map.getTerrain() && map._elevationFreeze && !map.isMoving()) {
        map._elevationFreeze = false;
        map.triggerRepaint();
      }
      onMove?.(map);
    });
    mapRef.current = map;
    const ro = new ResizeObserver(() => map.resize());
    ro.observe(ref.current!);
    return () => {
      window.removeEventListener("pk-fly", onFly);
      ro.disconnect();
      map.remove();
    };
  }, []);

  // ------------------------------------------------ open base map
  const bmId = effectiveBasemap(prefs);
  const bmOpacity = effectiveOpacity(prefs, bmId);
  useEffect(() => {
    const map = mapRef.current;
    if (!ready) return;
    if (map.__bm && map.__bm !== bmId) {
      if (map.getLayer("basemap")) map.removeLayer("basemap");
      if (map.getSource("basemap")) map.removeSource("basemap");
      map.__bm = null;
    }
    const bm = cat?.basemaps?.find((b: any) => b.id === bmId);
    if (bm?.tiles && !map.getSource("basemap") && map.__bmPending !== bmId) {
      map.__bmPending = bmId;
      resolveTiles(bm).then((tiles) => {
        map.__bmPending = null;
        if (!tiles || map.getSource("basemap") || effectiveBasemap() !== bmId) return;
        map.addSource("basemap", { type: "raster", tiles, tileSize: 256, attribution: bm.attribution, maxzoom: bm.max || 19 });
        map.addLayer({ id: "basemap", type: "raster", source: "basemap", paint: { "raster-opacity": effectiveOpacity(getMapPrefs(), bmId) } }, map.getStyle().layers[1]?.id);
        map.__bm = bmId;
      });
    }
    if (map.getLayer("basemap")) map.setPaintProperty("basemap", "raster-opacity", bmOpacity);
  }, [bmId, bmOpacity, ready, cat]);

  // ------------------------------------------------ open terrain + hillshade
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !cat) return;
    const t = cat.terrain;
    if (prefs.terrain) {
      if (!map.getSource("dem")) map.addSource("dem", { type: "raster-dem", tiles: abs(t.tiles), encoding: "terrarium", tileSize: 256, maxzoom: t.max || 15, attribution: t.attribution });
      if (!map.getSource("dem-hs")) map.addSource("dem-hs", { type: "raster-dem", tiles: abs(t.tiles), encoding: "terrarium", tileSize: 256, maxzoom: t.max || 15 });
      if (!map.getLayer("hillshade"))
        map.addLayer({ id: "hillshade", type: "hillshade", source: "dem-hs", paint: { "hillshade-exaggeration": 0.35, "hillshade-shadow-color": "#000" } }, map.getStyle().layers[map.getLayer("basemap") ? 2 : 1]?.id);
      map.setTerrain({ source: "dem", exaggeration: prefs.exaggeration });
    } else if (map.getSource("dem")) {
      map.setTerrain(null);
      if (map.getLayer("hillshade")) map.removeLayer("hillshade");
      for (const id of ["dem", "dem-hs"]) if (map.getSource(id)) map.removeSource(id);
    }
  }, [prefs.terrain, prefs.exaggeration, ready, cat]);

  // ------------------------------------------------ imported open 3D buildings (OSM / Google / Microsoft / Overture)
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !siteId) return;
    if (!prefs.buildings) {
      if (map.getLayer("real-bldg")) map.removeLayer("real-bldg");
      if (map.getSource("real-bldg")) map.removeSource("real-bldg");
      return;
    }
    let stop = false;
    loadRealBuildings(siteId).then((fc) => {
      if (stop || !fc?.features?.length) return;
      if (!map.getSource("real-bldg")) map.addSource("real-bldg", { type: "geojson", data: fc });
      if (!map.getLayer("real-bldg"))
        map.addLayer({ id: "real-bldg", type: "fill-extrusion", source: "real-bldg",
          paint: { "fill-extrusion-color": ["match", ["get", "height_src"], "estimated", "#8e9aaf", "#c9b38f"], "fill-extrusion-height": ["get", "height_m"], "fill-extrusion-opacity": 0.8 } });
      handlers.current["real-bldg"] = { tooltip: (p) => `<b>${p.name || "Building"}</b> ${p.use && p.use !== "yes" ? "· " + p.use : ""}<br>${p.height_m} m (${p.height_src}) · ${p.source}` };
    });
    return () => {
      stop = true;
    };
  }, [prefs.buildings, ready, siteId]);

  // ------------------------------------------------ street-name overlay tiles above the twin
  useEffect(() => {
    const map = mapRef.current;
    if (!ready) return;
    const ov = cat?.overlays?.find((o: any) => o.id === prefs.overlay);
    if (map.__ov && map.__ov !== prefs.overlay) {
      if (map.getLayer("overlay")) map.removeLayer("overlay");
      if (map.getSource("overlay")) map.removeSource("overlay");
      map.__ov = null;
    }
    if (ov && !map.getSource("overlay") && map.__ovPending !== ov.id) {
      map.__ovPending = ov.id;
      resolveTiles(ov).then((tiles) => {
        map.__ovPending = null;
        if (!tiles || map.getSource("overlay") || getMapPrefs().overlay !== ov.id) return;
        map.addSource("overlay", { type: "raster", tiles, tileSize: 256, attribution: ov.attribution, maxzoom: ov.max || 20 });
        map.addLayer({ id: "overlay", type: "raster", source: "overlay" });
        map.__ov = ov.id;
      });
    }
    if (map.getLayer("overlay")) {
      try {
        map.moveLayer("overlay");
      } catch {
        /* not yet there */
      }
    }
  }, [prefs.overlay, ready, cat, layers]);

  // ------------------------------------------------ offline place names (HTML labels: no glyph server needed)
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !prefs.labels || !siteId) return;
    let markers: { m: maplibregl.Marker; l: any }[] = [];
    let stop = false;
    const update = () => {
      const z = map.getZoom();
      for (const { m, l } of markers) m.getElement().style.display = z >= (RANK_ZOOM[l.rank] ?? 16) - (l.kind === "zone" ? 0.6 : 0) ? "" : "none";
    };
    loadLabels(siteId).then((ls) => {
      if (stop) return;
      markers = ls.map((l: any) => {
        const el = document.createElement("div");
        el.className = "maplbl " + (LABEL_STYLE[l.kind] || "lbl-place") + " r" + l.rank;
        el.textContent = (l.kind === "water" ? "≈ " : l.kind === "landmark" ? "◆ " : "") + l.name;
        el.title = `${l.name} (${l.kind}, ${l.lat.toFixed(5)} N ${l.lon.toFixed(5)} E)`;
        return { m: new maplibregl.Marker({ element: el, anchor: "center" }).setLngLat([l.lon, l.lat]).addTo(map), l };
      });
      update();
    });
    map.on("zoomend", update);
    return () => {
      stop = true;
      map.off("zoomend", update);
      markers.forEach(({ m }) => m.remove());
    };
  }, [prefs.labels, ready, siteId]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready) return;
    if (drawing) map.doubleClickZoom.disable();
    else map.doubleClickZoom.enable();
  }, [drawing, ready]);

  // ------------------------------------------------ declarative layer sync
  useEffect(() => {
    const map = mapRef.current;
    if (!ready) return;
    const wanted = new Set<string>();
    for (const L0 of real) {
      const L = adapt3D(L0, prefs.threeD);
      if (map.getLayer(L.id) && map.getLayer(L.id).type !== L.type) {
        map.removeLayer(L.id);
        delete layerState.current[L.id];
      }
      wanted.add(L.id);
      const sid = "src-" + L.id;
      const st = layerState.current[L.id] || {};
      const src = map.getSource(sid);
      if (!src) map.addSource(sid, { type: "geojson", data: L.data });
      else if (st.data !== L.data) src.setData(L.data);
      if (!map.getLayer(L.id)) {
        const def: any = { id: L.id, type: L.type, source: sid, paint: L.paint || {}, layout: L.layout || {} };
        if (L.filter) def.filter = L.filter;
        if (L.minzoom) def.minzoom = L.minzoom;
        map.addLayer(def);
      } else {
        const pj = JSON.stringify(L.paint || {});
        if (st.paint !== pj) for (const [k, v] of Object.entries(L.paint || {})) map.setPaintProperty(L.id, k, v);
        const lj = JSON.stringify(L.layout || {});
        if (st.layout !== lj) for (const [k, v] of Object.entries(L.layout || {})) map.setLayoutProperty(L.id, k, v);
        const fj = JSON.stringify(L.filter || null);
        if (st.filter !== fj) map.setFilter(L.id, L.filter || null);
      }
      layerState.current[L.id] = { data: L.data, paint: JSON.stringify(L.paint || {}), layout: JSON.stringify(L.layout || {}), filter: JSON.stringify(L.filter || null) };
      handlers.current[L.id] = { onClick: L.onClick, tooltip: L.tooltip };
    }
    const o = real.map((L) => L.id).join("|");
    if (o !== order.current) {
      for (const L of real) if (map.getLayer(L.id)) {
        try {
          map.moveLayer(L.id);
        } catch {
          /* ignore */
        }
      }
      order.current = o;
    }
    for (const id of Object.keys(layerState.current))
      if (!wanted.has(id)) {
        if (map.getLayer(id)) map.removeLayer(id);
        if (map.getSource("src-" + id)) map.removeSource("src-" + id);
        delete layerState.current[id];
        delete handlers.current[id];
      }
    if (map.getLayer("overlay")) map.moveLayer("overlay");
  }, [layers, ready, prefs.threeD]);

  const effPitch = pitch || (prefs.threeD ? 55 : 0);
  useEffect(() => {
    const map = mapRef.current;
    if (ready && Math.abs(map.getPitch() - effPitch) > 0.5) map.easeTo({ pitch: effPitch, duration: 600 });
  }, [effPitch, ready]);
  useEffect(() => {
    if (ready && fit) mapRef.current.fitBounds(fit, { padding: 40, duration: 700, maxZoom: 18 });
  }, [ready, fit && JSON.stringify(fit)]);

  const cy = (centre[1] ?? center[1]).toFixed(5);
  const cx = (centre[0] ?? center[0]).toFixed(5);
  const cz = Math.round(centre[2] || zoom);
  return (
    <div ref={sz.boxRef} className={"mapwrap " + className + (sz.max ? " is-max" : "")} style={sz.style}>
      <div ref={ref} style={{ position: "absolute", inset: 0 }} />
      {children}
      {prefs.coords && (
        <div className="mapcoords">
          {cursor ? <span className="mono">{cursor[1].toFixed(5)}° N, {cursor[0].toFixed(5)}° E</span> : <span className="muted">move the pointer for coordinates</span>}
          <a href={`https://www.openstreetmap.org/?mlat=${cy}&mlon=${cx}#map=${cz}/${cy}/${cx}`} target="_blank" rel="noreferrer" title="Open the map centre in OpenStreetMap">OSM ↗</a>
          <a href={`https://www.google.com/maps/@${cy},${cx},${cz}z`} target="_blank" rel="noreferrer" title="Open the map centre in Google Maps (link only)">Google ↗</a>
        </div>
      )}
      {sz.handle}
      <div className="maptools">
        {sz.tools}
        <span className="seg" role="group" aria-label="2D or 3D">
          <button className={!prefs.threeD && !pitch ? "on" : ""} onClick={() => setMapPrefs({ threeD: false })}>2D</button>
          <button className={prefs.threeD || pitch ? "on" : ""} onClick={() => setMapPrefs({ threeD: true })}>3D</button>
        </span>
        <div className="mapprefs">
          <button className="sm" title="Layers and base map" aria-expanded={panel} onClick={() => setPanel(!panel)}>
            <Icon name="layers" />
            Layers
            <Icon name="chevron" size={13} />
          </button>
          {panel && (
            <div className="mapprefs-panel" onClick={(e) => e.stopPropagation()}>
              <div className="row">
                <b style={{ fontSize: 13 }}>Map layers</b>
                <button className="iconbtn right" aria-label="Close" onClick={() => setPanel(false)}>
                  <Icon name="close" size={14} />
                </button>
              </div>
              {toggles && toggles.length > 0 && (
                <>
                  <h4>Operational layers</h4>
                  {toggles.map((tg) => (
                    <label key={tg.key} className="row">
                      <input type="checkbox" checked={!!tg.on} onChange={tg.onChange} />
                      {tg.swatch && <span className="dot" style={{ background: tg.swatch }} />}
                      {tg.label}
                    </label>
                  ))}
                </>
              )}
              {ibMeta.length > 0 && (
                <>
                  <h4>
                    From the data folder <span className="muted" style={{ fontWeight: 400 }}>· {ibOn.length} on</span>
                  </h4>
                  <FolderLayers metas={ibMeta} on={ibOn} />
                  {ibOn.length > 0 && <button className="sm" onClick={() => setMapPrefs({ inbox: [] })}>Hide all folder layers</button>}
                </>
              )}
              <h4>Base map</h4>
              <div className="basegrid">
                {BASE_CHOICES.map(([id, l, bg]) => (
                  <button key={id} className={bmId === id ? "on" : ""} onClick={() => setMapPrefs({ basemap: id, opacity: null })}>
                    <span className="sw" style={{ background: bg }} />
                    {l}
                  </button>
                ))}
              </div>
              <select value={BASE_CHOICES.some(([id]) => id === bmId) ? "" : bmId} onChange={(e) => e.target.value && setMapPrefs({ basemap: e.target.value, opacity: null })} aria-label="More base maps">
                <option value="">More base maps…</option>
                {(cat?.basemaps || []).filter((b: any) => b.tiles && !BASE_CHOICES.some(([id]) => id === b.id)).map((b: any) => (
                  <option key={b.id} value={b.id}>{b.name}</option>
                ))}
              </select>
              {bmId !== "none" && (
                <label>
                  Base map opacity <input type="range" min="0.2" max="1" step="0.05" value={bmOpacity} onChange={(e) => setMapPrefs({ opacity: Number(e.target.value) })} />
                </label>
              )}
              <h4>Reference</h4>
              <label className="switch">Place names (offline)<input type="checkbox" checked={prefs.labels} onChange={() => setMapPrefs({ labels: !prefs.labels })} /></label>
              <label className="switch">
                Street names over the twin
                <input type="checkbox" checked={prefs.overlay !== "none"} onChange={() => setMapPrefs({ overlay: prefs.overlay !== "none" ? "none" : bmId === "carto-dark" ? "labels-dark" : "labels-light" })} />
              </label>
              <label className="switch">Coordinates<input type="checkbox" checked={prefs.coords} onChange={() => setMapPrefs({ coords: !prefs.coords })} /></label>
              <h4>3D</h4>
              <label className="switch">3D buildings (tilted view)<input type="checkbox" checked={prefs.threeD} onChange={() => setMapPrefs({ threeD: !prefs.threeD })} /></label>
              <label className="switch">Terrain + hillshade (SRTM 30 m)<input type="checkbox" checked={prefs.terrain} onChange={() => setMapPrefs({ terrain: !prefs.terrain })} /></label>
              {prefs.terrain && (
                <label>
                  Terrain exaggeration <input type="range" min="1" max="4" step="0.5" value={prefs.exaggeration} onChange={(e) => setMapPrefs({ exaggeration: Number(e.target.value) })} />
                </label>
              )}
              {cat && siteId && cat.loaded?.buildings?.[String(siteId)] && (
                <label className="switch">Imported building layer<input type="checkbox" checked={prefs.buildings} onChange={() => setMapPrefs({ buildings: !prefs.buildings })} /></label>
              )}
              <div className="hint">Base maps and terrain need internet (cached by the portal); place names work offline.</div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// Map size: taller / shorter (buttons or drag the bottom edge), full row, or full screen (Esc to come back).
function useMapResize(zoom: number, style: React.CSSProperties | undefined, sizer: boolean | "max") {
  const boxRef = useRef<HTMLDivElement>(null);
  const key = `pk_maph_${Math.round((zoom || 0) * 10)}`;
  const read = () => {
    try {
      return JSON.parse(localStorage.getItem(key) || "{}");
    } catch {
      return {};
    }
  };
  const [s, setS] = useState<{ h?: number; wide?: boolean }>(read);
  const [max, setMax] = useState(false);
  const save = (v: object) => {
    const n = { ...s, ...v };
    setS(n);
    try {
      localStorage.setItem(key, JSON.stringify(n));
    } catch {
      /* private window */
    }
  };
  const fixed = style?.position === "absolute" || sizer === "max" || !sizer;
  const curH = () => boxRef.current?.getBoundingClientRect().height || 480;
  const setH = (h: number) => save({ h: Math.round(Math.max(220, Math.min(1600, h))) });
  useEffect(() => {
    const t = setTimeout(() => window.dispatchEvent(new Event("resize")), 80);
    return () => clearTimeout(t);
  }, [s.h, s.wide, max]);
  useEffect(() => {
    if (!max) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && setMax(false);
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [max]);
  const drag = (e: React.PointerEvent) => {
    e.preventDefault();
    const y0 = e.clientY;
    const h0 = curH();
    const move = (ev: PointerEvent) => setH(h0 + ev.clientY - y0);
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };
  const st = !fixed && s.h ? { ...style, height: s.h, minHeight: 220 } : style;
  const tools = !sizer ? null : (
    <span className="seg mapsizer" role="group" aria-label="Map size">
      {!fixed && !max && (
        <>
          <button title="Make the map shorter" onClick={() => setH(curH() - 120)}>−</button>
          <button title="Make the map taller" onClick={() => setH(curH() + 120)}>+</button>
          {s.h && <button title="Reset map size" onClick={() => { setS({}); localStorage.removeItem(key); }}>↺</button>}
        </>
      )}
      <button className={max ? "on" : ""} title={max ? "Exit full screen (Esc)" : "Full screen map"} onClick={() => setMax(!max)}>
        <Icon name={max ? "minimize" : "maximize"} size={14} />
      </button>
    </span>
  );
  const handle = fixed || max ? null : <div className="map-hdrag" onPointerDown={drag} title="Drag to make the map taller or shorter"><span /></div>;
  return { boxRef, style: st, tools, handle, max };
}

// 3D: flat building footprints of the twin become extrusions with their surveyed / estimated heights
function adapt3D(L: MapLayer, on: boolean): MapLayer {
  if (!on || L.id !== "bldg" || L.type !== "fill") return L;
  return { ...L, type: "fill-extrusion", paint: { "fill-extrusion-color": ["case", ["==", ["get", "use"], "temple"], "#e0a93b", "#e9e4da"], "fill-extrusion-height": ["coalesce", ["get", "height_m"], 6], "fill-extrusion-opacity": 0.92 } };
}

export function boundsOf(geojson: any): [[number, number], [number, number]] {
  let minx = 180, miny = 90, maxx = -180, maxy = -90;
  const walk = (c: any) => {
    if (typeof c[0] === "number") {
      minx = Math.min(minx, c[0]); maxx = Math.max(maxx, c[0]); miny = Math.min(miny, c[1]); maxy = Math.max(maxy, c[1]);
    } else c.forEach(walk);
  };
  const feats = geojson.type === "FeatureCollection" ? geojson.features : geojson.type === "Feature" ? [geojson] : [{ geometry: geojson }];
  feats.forEach((f: any) => f.geometry && walk(f.geometry.coordinates));
  return [[minx, miny], [maxx, maxy]];
}
