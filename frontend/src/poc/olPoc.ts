/** POC overlay for the 2D plan: circulation map (chain nodes coloured by peak load), crowd-simulation hotspots
 * and bottlenecks, and shuttle positions. All SIM. */
import OlFeature from "ol/Feature";
import GeoJSON from "ol/format/GeoJSON";
import { Point } from "ol/geom";
import { fromLonLat } from "ol/proj";
import { Circle as CircleStyle, Fill, Stroke, Style, Text } from "ol/style";
import type { MapLayer } from "./store";

const fmt = new GeoJSON({ dataProjection: "EPSG:4326", featureProjection: "EPSG:3857" });
const rgba = (c: string, a: number) => {
  const n = parseInt((c || "#7f8c8d").slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
};

/** Pedestrian density colour (p/m²), LoS-like bands. */
export function densColor(d: number): string {
  return d >= 4 ? "#7f1d1d" : d >= 3 ? "#dc2626" : d >= 2 ? "#f97316" : d >= 1 ? "#facc15" : d >= 0.5 ? "#a3e635" : "#22c55e";
}

export interface PocView {
  circulation: any | null;
  crowd: any | null;
  buses: any[] | null;
  layers: Record<MapLayer, boolean>;
  ground?: { footprint?: number[][]; persons?: number[][]; points?: number[][] } | null;
}

export function olPocFeatures(v: PocView): OlFeature[] {
  const out: OlFeature[] = [];
  if (v.layers.circulation && v.circulation)
    for (const g of v.circulation.features ?? []) {
      const p = g.properties ?? {};
      const c = p.colour ?? "#64748b";
      const t = g.geometry?.type;
      const f = fmt.readFeature(g) as OlFeature;
      const label = p.label ? `${p.label}${p.peak_ratio != null ? ` · ${Math.round(p.peak_ratio * 100)}%` : ""}` : "";
      const text = label ? new Text({ text: label, font: "600 11px Inter", fill: new Fill({ color: "#fff" }), backgroundFill: new Fill({ color: rgba(c, 0.9) }), padding: [1, 4, 1, 4], overflow: true }) : undefined;
      f.setStyle(
        t === "Polygon" || t === "MultiPolygon"
          ? new Style({ fill: new Fill({ color: rgba(c, 0.28) }), stroke: new Stroke({ color: c, width: 2 }), text })
          : t === "LineString" || t === "MultiLineString"
            ? new Style({ stroke: new Stroke({ color: c, width: p.node === "alt" ? 3 : 5, lineDash: p.node === "alt" ? [10, 8] : undefined }), text: text && new Text({ ...{ text: label, font: "600 11px Inter", placement: "line", fill: new Fill({ color: "#111827" }), stroke: new Stroke({ color: "#fff", width: 3 }) } }) })
            : new Style({ image: new CircleStyle({ radius: 3, fill: new Fill({ color: c }) }) }),
      );
      out.push(f);
    }
  const cr = v.crowd;
  if (cr && v.layers.hotspots)
    for (const h of cr.hotspots ?? []) {
      const [lon, lat, d] = h;
      if (d < 0.5) continue;
      const f = new OlFeature(new Point(fromLonLat([lon, lat])));
      f.setStyle(new Style({ image: new CircleStyle({ radius: 4, fill: new Fill({ color: rgba(densColor(d), 0.75) }) }) }));
      out.push(f);
    }
  if (cr && v.layers.bottlenecks)
    for (const b of cr.bottlenecks ?? []) {
      if (b.lon == null) continue;
      const f = new OlFeature(new Point(fromLonLat([b.lon, b.lat])));
      f.setStyle(
        new Style({
          image: new CircleStyle({ radius: 10, fill: new Fill({ color: "rgba(220,38,38,0.25)" }), stroke: new Stroke({ color: "#dc2626", width: 2 }) }),
          text: new Text({ text: `${b.near}: ${Number(b.max_density_ppm2).toFixed(1)} p/m²`, offsetY: -18, font: "600 11px Inter", fill: new Fill({ color: "#fff" }), backgroundFill: new Fill({ color: "#dc2626" }), padding: [1, 4, 1, 4] }),
        }),
      );
      out.push(f);
    }
  if (v.buses && v.layers.buses)
    for (const b of v.buses) {
      const f = new OlFeature(new Point(fromLonLat([b.lon, b.lat])));
      const loaded = (b.load ?? b.persons ?? 0) > 0;
      f.setStyle(new Style({ image: new CircleStyle({ radius: 5, fill: new Fill({ color: loaded ? "#2563eb" : "#93c5fd" }), stroke: new Stroke({ color: "#fff", width: 1.5 }) }) }));
      out.push(f);
    }
  const g = v.ground;
  if (g?.footprint?.length) {
    const f = fmt.readFeature({ type: "Feature", geometry: { type: "Polygon", coordinates: [[...g.footprint, g.footprint[0]]] }, properties: {} }) as OlFeature;
    f.setStyle(new Style({ fill: new Fill({ color: "rgba(147,51,234,0.12)" }), stroke: new Stroke({ color: "#9333ea", width: 2, lineDash: [6, 4] }) }));
    out.push(f);
  }
  for (const p of g?.persons ?? []) {
    const f = new OlFeature(new Point(fromLonLat(p as [number, number])));
    f.setStyle(new Style({ image: new CircleStyle({ radius: 2.5, fill: new Fill({ color: "#9333ea" }) }) }));
    out.push(f);
  }
  (g?.points ?? []).forEach((p, i) => {
    const f = new OlFeature(new Point(fromLonLat(p as [number, number])));
    f.setStyle(new Style({ image: new CircleStyle({ radius: 7, fill: new Fill({ color: "#9333ea" }), stroke: new Stroke({ color: "#fff", width: 2 }) }), text: new Text({ text: String(i + 1), font: "700 10px Inter", fill: new Fill({ color: "#fff" }) }) }));
    out.push(f);
  });
  return out;
}
