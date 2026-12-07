/** Live-operations layer for the 2D OpenLayers map (same content as the 3D layer, without the figures). */
import type OlFeature from "ol/Feature";
import GeoJSON from "ol/format/GeoJSON";
import { Circle as CircleStyle, Fill, Stroke, Style, Text } from "ol/style";
import { BAND_COLOR, SEV_COLOR } from "./store";
import type { OpsView } from "./cesiumOps";

const fmt = new GeoJSON({ dataProjection: "EPSG:4326", featureProjection: "EPSG:3857" });
const hex = (c: string, a: number) => {
  const n = parseInt(c.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
};
const vcColor = (vc: number) => (vc >= 1 ? "#b91c1c" : vc >= 0.85 ? "#ef4444" : vc >= 0.6 ? "#f59e0b" : "#16a34a");

function add(out: OlFeature[], geometry: any, style: Style | Style[], id?: string) {
  if (!geometry) return;
  const f = fmt.readFeature({ type: "Feature", geometry, properties: {} }) as OlFeature;
  if (id) f.setId(id);
  f.setStyle(style);
  out.push(f);
}

export function olOpsFeatures(v: OpsView): OlFeature[] {
  const out: OlFeature[] = [];
  const L = v.layers;
  const zs = (zid: string) => {
    if (v.replayZones) {
      const z = v.replayZones[zid];
      return z ? { band: z.b, density: z.d } : { band: "unknown", density: null };
    }
    const z = v.live?.zones?.find((x: any) => x.zone_id === zid);
    return z ? { band: z.band, density: z.density } : { band: "unknown", density: null };
  };
  if (L.zones && v.zonesGeo)
    for (const f of v.zonesGeo.features) {
      const sector = f.properties.level === "sector";
      const st = zs(String(f.id));
      const c = BAND_COLOR[st.band] ?? BAND_COLOR.unknown;
      add(
        out,
        f.geometry,
        sector
          ? new Style({ stroke: new Stroke({ color: "rgba(30,58,138,0.8)", width: 2, lineDash: [8, 6] }), text: new Text({ text: f.properties.name, font: "600 11px Inter", fill: new Fill({ color: "#1e3a8a" }), overflow: true }) })
          : new Style({
              fill: new Fill({ color: hex(c, st.band === "unknown" ? 0.1 : 0.35) }),
              stroke: new Stroke({ color: c, width: String(f.id) === v.zoneId ? 4 : 1.5 }),
              text: st.density !== null ? new Text({ text: `${st.density.toFixed(1)} p/m²`, font: "600 11px Inter", fill: new Fill({ color: "#fff" }), backgroundFill: new Fill({ color: c }), padding: [1, 3, 1, 3] }) : undefined,
            }),
        `z:${f.id}`,
      );
    }
  if (v.coverage && L.cones)
    for (const c of v.coverage.cameras)
      add(out, c.visible, new Style({ fill: new Fill({ color: c.stage === "proposed" ? "rgba(168,85,247,0.22)" : "rgba(14,165,233,0.2)" }), stroke: new Stroke({ color: "rgba(2,132,199,0.5)", width: 1 }) }));
  if (v.coverage && L.blind)
    for (const b of v.coverage.blind_spots) add(out, b.geometry, new Style({ fill: new Fill({ color: "rgba(220,38,38,0.18)" }), stroke: new Stroke({ color: "rgba(220,38,38,0.6)", width: 1, lineDash: [4, 4] }) }));
  if (L.roads && v.traffic?.roads)
    for (const r of v.traffic.roads) add(out, r.geometry, [new Style({ stroke: new Stroke({ color: "#fff", width: 9 }) }), new Style({ stroke: new Stroke({ color: vcColor(r.vc), width: 6 }) })]);
  if (L.cameras && v.coverage && v.live) {
    const live: Record<string, any> = {};
    for (const c of v.live.cameras) live[c.camera_id] = c;
    for (const c of v.coverage.cameras) {
      const l = live[c.camera_id];
      const off = l?.status !== "online";
      add(
        out,
        { type: "Point", coordinates: [c.lon, c.lat] },
        new Style({
          image: new CircleStyle({ radius: 6, fill: new Fill({ color: off ? "#64748b" : c.stage === "proposed" ? "#a855f7" : "#0284c7" }), stroke: new Stroke({ color: "#fff", width: 2 }) }),
          text: new Text({ text: c.camera_id, offsetY: -13, font: "10px Inter", fill: new Fill({ color: "#0b1f4b" }), stroke: new Stroke({ color: "#fff", width: 3 }) }),
        }),
        `c:${c.fid}`,
      );
    }
  }
  if (L.vehicles && v.live?.vehicles)
    for (const r of v.live.vehicles)
      if (r.lon !== null && r.lon !== undefined)
        add(out, { type: "Point", coordinates: [r.lon, r.lat] }, new Style({ image: new CircleStyle({ radius: 5, fill: new Fill({ color: String(r.entity_id).startsWith("AMB") || String(r.entity_id).startsWith("MED") ? "#e11d48" : "#1e40af" }), stroke: new Stroke({ color: "#fff", width: 2 }) }), text: new Text({ text: r.entity_id, offsetY: 12, font: "9px Inter", stroke: new Stroke({ color: "#fff", width: 3 }) }) }));
  if (L.alerts && v.live?.open_alerts)
    for (const a of v.live.open_alerts)
      if (a.location)
        add(
          out,
          { type: "Point", coordinates: [a.location.lon, a.location.lat] },
          new Style({ image: new CircleStyle({ radius: 9, fill: new Fill({ color: SEV_COLOR[a.severity] ?? "#d97706" }), stroke: new Stroke({ color: "#fff", width: 2 }) }), text: new Text({ text: "!", font: "700 12px Inter", fill: new Fill({ color: "#fff" }) }) }),
          `a:${a.id}`,
        );
  if (v.hazard?.hazard) add(out, v.hazard.hazard, new Style({ fill: new Fill({ color: "rgba(220,38,38,0.35)" }), stroke: new Stroke({ color: "#dc2626", width: 2 }) }));
  if (v.hazard?.route) add(out, v.hazard.route, new Style({ stroke: new Stroke({ color: "#e11d48", width: 5, lineDash: [10, 6] }) }));
  // road density from a video camera
  if (v.roadDens?.segments)
    for (const s of v.roadDens.segments) {
      const c = BAND_COLOR[s.band] ?? BAND_COLOR.unknown;
      const styles = [new Style({ stroke: new Stroke({ color: hex(c, 0.9), width: Math.min(12, 3 + s.width_m * 0.5), lineDash: s.queue ? [8, 6] : undefined }) })];
      add(out, { type: "LineString", coordinates: s.coords }, styles);
      if (s.bottleneck) {
        const mid = s.coords[Math.floor(s.coords.length / 2)];
        add(out, { type: "Point", coordinates: mid }, new Style({ image: new CircleStyle({ radius: 7, fill: new Fill({ color: "#7f1d1d" }), stroke: new Stroke({ color: "#fff", width: 2 }) }), text: new Text({ text: "bottleneck", offsetY: -14, font: "11px Inter, sans-serif", fill: new Fill({ color: "#7f1d1d" }), stroke: new Stroke({ color: "#fff", width: 3 }) }) }));
      }
    }
  return out;
}
