/**
 * Live-operations layer for the Cesium 3D view: zones coloured by density band (I1), cameras with
 * view cones and blind spots (C1/C2), open alerts, response vehicles (D9), road load and parking (S2),
 * the S4 hazard and access route, and 3D pilgrim figures coloured by their zone's density band.
 *
 * Every value drawn here comes from the SIM live state unless real feeds are connected.
 */
import * as Cesium from "cesium";
import { sampleHeight } from "../lib/terrain";
import type { Terrain } from "../types";
import { BAND_COLOR, SEV_COLOR, type OpsLayerKey } from "./store";

export interface OpsView {
  live: any | null;
  zonesGeo: any | null;
  coverage: any | null;
  traffic: any | null;
  layers: Record<OpsLayerKey, boolean>;
  replayZones: Record<string, { d: number | null; c: number | null; b: string }> | null;
  hazard: any | null;
  zoneId: string | null;
  roadDens?: any | null; // road density carried from a video camera (segments)
}

const col = (c: string, a = 1) => Cesium.Color.fromCssColorString(c).withAlpha(a);

function rings(g: any): [number, number][][] {
  if (!g) return [];
  if (g.type === "Polygon") return [g.coordinates[0]];
  if (g.type === "MultiPolygon") return g.coordinates.map((p: any) => p[0]);
  return [];
}

function zoneState(v: OpsView, zid: string): { band: string; density: number | null; count: number | null } {
  if (v.replayZones) {
    const z = v.replayZones[zid];
    return z ? { band: z.b, density: z.d, count: z.c } : { band: "unknown", density: null, count: null };
  }
  const z = v.live?.zones?.find((x: any) => x.zone_id === zid);
  return z ? { band: z.band, density: z.density, count: z.count } : { band: "unknown", density: null, count: null };
}

function vcColor(vc: number): string {
  return vc >= 1 ? "#b91c1c" : vc >= 0.85 ? "#ef4444" : vc >= 0.6 ? "#f59e0b" : "#16a34a";
}

/** Rebuild the (small) ops entities: zones, cameras, alerts, vehicles, roads, lots, hazard. */
export function renderOps(ds: Cesium.CustomDataSource, v: OpsView, terrain: Terrain | null): void {
  ds.entities.removeAll();
  const L = v.layers;
  const h = (lon: number, lat: number) => sampleHeight(terrain, lon, lat);

  if (L.zones && v.zonesGeo) {
    for (const f of v.zonesGeo.features) {
      const zid = String(f.id);
      const st = zoneState(v, zid);
      const sector = f.properties.level === "sector";
      for (const r of rings(f.geometry)) {
        const base = Math.min(...r.map(([x, y]) => h(x, y)));
        ds.entities.add({
          id: `z:${zid}:${Math.random().toString(36).slice(2, 7)}`,
          name: f.properties.name,
          polygon: sector
            ? undefined
            : {
                hierarchy: Cesium.Cartesian3.fromDegreesArray(r.flat()),
                height: base + 0.25,
                material: col(BAND_COLOR[st.band] ?? BAND_COLOR.unknown, st.band === "unknown" ? 0.12 : 0.38),
                outline: false,
              },
          polyline: {
            positions: Cesium.Cartesian3.fromDegreesArrayHeights(r.flatMap(([x, y]) => [x, y, h(x, y) + 0.5])),
            width: zid === v.zoneId ? 4 : sector ? 2 : 1.5,
            material: sector ? new Cesium.PolylineDashMaterialProperty({ color: col("#1e3a8a", 0.8) }) : col(BAND_COLOR[st.band] ?? BAND_COLOR.unknown, 0.95),
          },
        });
      }
      if (!sector && st.density !== null) {
        const r0 = rings(f.geometry)[0];
        const cx = r0.reduce((a, p) => a + p[0], 0) / r0.length;
        const cy = r0.reduce((a, p) => a + p[1], 0) / r0.length;
        ds.entities.add({
          id: `z:${zid}:label`,
          position: Cesium.Cartesian3.fromDegrees(cx, cy, h(cx, cy) + 6),
          label: {
            text: `${st.density.toFixed(1)} p/m²`,
            font: "600 12px Inter, sans-serif",
            fillColor: Cesium.Color.WHITE,
            showBackground: true,
            backgroundColor: col(BAND_COLOR[st.band] ?? BAND_COLOR.unknown, 0.9),
            disableDepthTestDistance: Number.POSITIVE_INFINITY,
            distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 900),
          },
        });
      }
    }
  }

  if (v.coverage && (L.cones || L.blind)) {
    if (L.cones)
      for (const c of v.coverage.cameras) {
        for (const r of rings(c.visible)) {
          ds.entities.add({
            polygon: {
              hierarchy: Cesium.Cartesian3.fromDegreesArray(r.flat()),
              height: Math.min(...r.map(([x, y]) => h(x, y))) + 0.4,
              material: col(c.stage === "proposed" ? "#a855f7" : c.live_status === "offline" ? "#64748b" : "#0ea5e9", 0.22),
            },
          });
        }
      }
    if (L.blind)
      for (const b of v.coverage.blind_spots) {
        for (const r of rings(b.geometry)) {
          ds.entities.add({
            polygon: {
              hierarchy: Cesium.Cartesian3.fromDegreesArray(r.flat()),
              height: Math.min(...r.map(([x, y]) => h(x, y))) + 0.35,
              material: new Cesium.StripeMaterialProperty({ evenColor: col("#dc2626", 0.28), oddColor: col("#ffffff", 0.0), repeat: 14 }),
            },
          });
        }
      }
  }

  if (L.cameras && v.live) {
    const pos: Record<string, any> = {};
    for (const c of v.coverage?.cameras ?? []) pos[c.camera_id] = c;
    for (const c of v.live.cameras) {
      const p = pos[c.camera_id];
      if (!p) continue;
      const off = c.status !== "online";
      ds.entities.add({
        id: `c:${p.fid}`,
        position: Cesium.Cartesian3.fromDegrees(p.lon, p.lat, h(p.lon, p.lat) + (p.height_m ?? 8)),
        point: { pixelSize: 9, color: col(off ? "#64748b" : p.stage === "proposed" ? "#a855f7" : "#0284c7"), outlineColor: Cesium.Color.WHITE, outlineWidth: 2, disableDepthTestDistance: Number.POSITIVE_INFINITY },
        label: {
          text: `${c.camera_id}${off ? " ✕" : c.person_count !== null ? ` · ${c.person_count}` : ""}`,
          font: "11px Inter, sans-serif",
          pixelOffset: new Cesium.Cartesian2(0, -16),
          fillColor: Cesium.Color.WHITE,
          showBackground: true,
          backgroundColor: col(off ? "#475569" : "#0b1f4b", 0.8),
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
          distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 900),
        },
      });
    }
  }

  if (L.roads && v.traffic?.roads) {
    for (const r of v.traffic.roads) {
      const lines = r.geometry?.type === "MultiLineString" ? r.geometry.coordinates : r.geometry ? [r.geometry.coordinates] : [];
      for (const ln of lines)
        ds.entities.add({
          polyline: {
            positions: Cesium.Cartesian3.fromDegreesArrayHeights(ln.flatMap(([x, y]: number[]) => [x, y, h(x, y) + 1])),
            width: 7,
            material: new Cesium.PolylineOutlineMaterialProperty({ color: col(vcColor(r.vc), 0.9), outlineColor: Cesium.Color.WHITE, outlineWidth: 1 }),
          },
        });
    }
  }

  if (L.lots && v.live?.traffic?.lots && v.zonesGeo) {
    for (const lot of v.live.traffic.lots) {
      const f = v.zonesGeo.features.find((x: any) => String(x.id) === lot.lot_id);
      const r = f && rings(f.geometry)[0];
      if (!r) continue;
      const cx = r.reduce((a: number, p: number[]) => a + p[0], 0) / r.length;
      const cy = r.reduce((a: number, p: number[]) => a + p[1], 0) / r.length;
      ds.entities.add({
        position: Cesium.Cartesian3.fromDegrees(cx, cy, h(cx, cy) + 10),
        label: {
          text: `P ${Math.round(lot.pct)} %${lot.satellite && lot.opens?.startsWith("closed") ? " (closed)" : ""}`,
          font: "600 12px Inter, sans-serif",
          fillColor: Cesium.Color.WHITE,
          showBackground: true,
          backgroundColor: col(lot.pct >= 90 ? "#b91c1c" : lot.pct >= 70 ? "#d97706" : "#1d4ed8", 0.9),
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        },
      });
    }
  }

  if (L.vehicles && v.live?.vehicles) {
    for (const r of v.live.vehicles) {
      if (r.lon === null || r.lon === undefined) continue;
      const kind = String(r.entity_id).split("-")[0];
      ds.entities.add({
        position: Cesium.Cartesian3.fromDegrees(r.lon, r.lat, h(r.lon, r.lat) + 2),
        point: { pixelSize: 8, color: col(kind === "AMB" || kind === "MED" ? "#e11d48" : kind === "SDRF" ? "#ea580c" : kind === "VOL" ? "#65a30d" : "#1e40af"), outlineColor: Cesium.Color.WHITE, outlineWidth: 2, disableDepthTestDistance: Number.POSITIVE_INFINITY },
        label: { text: r.entity_id, font: "10px Inter, sans-serif", pixelOffset: new Cesium.Cartesian2(0, 12), fillColor: Cesium.Color.BLACK, outlineColor: Cesium.Color.WHITE, outlineWidth: 3, style: Cesium.LabelStyle.FILL_AND_OUTLINE, disableDepthTestDistance: Number.POSITIVE_INFINITY, distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 700) },
      });
    }
  }

  if (L.alerts && v.live?.open_alerts) {
    for (const a of v.live.open_alerts) {
      if (!a.location) continue;
      const { lon, lat } = a.location;
      ds.entities.add({
        id: `a:${a.id}`,
        position: Cesium.Cartesian3.fromDegrees(lon, lat, h(lon, lat) + 14),
        billboard: { image: alertPin(SEV_COLOR[a.severity] ?? "#d97706"), verticalOrigin: Cesium.VerticalOrigin.BOTTOM, disableDepthTestDistance: Number.POSITIVE_INFINITY, scale: 0.9 },
        label: { text: a.title, font: "11px Inter, sans-serif", pixelOffset: new Cesium.Cartesian2(0, -42), fillColor: Cesium.Color.WHITE, showBackground: true, backgroundColor: col(SEV_COLOR[a.severity] ?? "#d97706", 0.9), disableDepthTestDistance: Number.POSITIVE_INFINITY, distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 1200) },
      });
    }
  }

  if (v.hazard?.hazard) {
    for (const r of rings(v.hazard.hazard))
      ds.entities.add({ polygon: { hierarchy: Cesium.Cartesian3.fromDegreesArray(r.flat()), height: Math.min(...r.map(([x, y]) => h(x, y))) + 0.6, material: new Cesium.StripeMaterialProperty({ evenColor: col("#dc2626", 0.5), oddColor: col("#fbbf24", 0.35), repeat: 10 }) } });
    if (v.hazard.route)
      ds.entities.add({
        polyline: {
          positions: Cesium.Cartesian3.fromDegreesArrayHeights(v.hazard.route.coordinates.flatMap(([x, y]: number[]) => [x, y, h(x, y) + 1.5])),
          width: 8,
          material: new Cesium.PolylineArrowMaterialProperty(col("#e11d48")),
        },
      });
  }

  // road density from a video camera: 50 m segments coloured by band, width ~ road width; bottlenecks marked
  if (v.roadDens?.segments) {
    for (const s of v.roadDens.segments) {
      ds.entities.add({
        id: `rd:${s.dist_m}:${s.side}:${Math.random().toString(36).slice(2, 6)}`,
        name: `${s.name}: ${s.density.toFixed(2)} p/m² (${s.low.toFixed(2)}–${s.high.toFixed(2)}) at ${Math.round(s.dist_m)} m ${s.side}`,
        polyline: {
          positions: Cesium.Cartesian3.fromDegreesArrayHeights(s.coords.flatMap(([x, y]: number[]) => [x, y, h(x, y) + 2])),
          width: Math.min(14, 4 + s.width_m * 0.6),
          material: s.queue ? new Cesium.PolylineDashMaterialProperty({ color: col(BAND_COLOR[s.band] ?? "#94a3b8", 0.95), dashLength: 12 }) : col(BAND_COLOR[s.band] ?? "#94a3b8", 0.9),
        },
      });
      if (s.bottleneck) {
        const [x, y] = s.coords[Math.floor(s.coords.length / 2)];
        ds.entities.add({
          position: Cesium.Cartesian3.fromDegrees(x, y, h(x, y) + 6),
          point: { pixelSize: 11, color: col("#7f1d1d"), outlineColor: Cesium.Color.WHITE, outlineWidth: 2, disableDepthTestDistance: Number.POSITIVE_INFINITY },
          label: { text: "bottleneck", font: "11px Inter, sans-serif", pixelOffset: new Cesium.Cartesian2(0, -16), fillColor: Cesium.Color.WHITE, showBackground: true, backgroundColor: col("#7f1d1d", 0.9), disableDepthTestDistance: Number.POSITIVE_INFINITY, distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 4000) },
        });
      }
    }
  }
}

const pinCache: Record<string, string> = {};
function alertPin(color: string): string {
  if (pinCache[color]) return pinCache[color];
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="30" height="40" viewBox="0 0 30 40"><path d="M15 39C15 39 2 23 2 14a13 13 0 1 1 26 0c0 9-13 25-13 25z" fill="${color}" stroke="white" stroke-width="2"/><text x="15" y="20" font-size="16" font-weight="700" text-anchor="middle" fill="white" font-family="sans-serif">!</text></svg>`;
  pinCache[color] = `data:image/svg+xml;base64,${btoa(svg)}`;
  return pinCache[color];
}

// ------------------------------------------------------------------ 3D pilgrims
const MAX_FIGURES = 480;
const MODEL_URI = "/models/pilgrim.glb";

function mulberry(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function inRing(x: number, y: number, r: [number, number][]): boolean {
  let inside = false;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
    const [xi, yi] = r[i];
    const [xj, yj] = r[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/**
 * Keeps one walking pilgrim figure per N persons in each measured area, coloured by the zone's band.
 * Up close the animated glTF figure shows; beyond ~450 m a dot is drawn instead (cheaper and readable).
 */
export class PilgrimLayer {
  private ds: Cesium.CustomDataSource;
  private zones = new Map<string, { pts: [number, number, number][]; ents: Cesium.Entity[]; band: string }>();
  constructor(ds: Cesium.CustomDataSource) {
    this.ds = ds;
  }

  clear() {
    this.ds.entities.removeAll();
    this.zones.clear();
  }

  update(v: OpsView, terrain: Terrain | null) {
    if (!v.layers.people || !v.zonesGeo) return this.clear();
    const areas = v.zonesGeo.features.filter((f: any) => f.properties.level === "area");
    const counts = areas.map((f: any) => Math.max(0, zoneState(v, String(f.id)).count ?? 0));
    const total = counts.reduce((a: number, b: number) => a + b, 0);
    const per = Math.max(20, Math.ceil(total / MAX_FIGURES)); // persons per figure
    areas.forEach((f: any, i: number) => {
      const zid = String(f.id);
      const st = zoneState(v, zid);
      const want = st.count === null ? 0 : Math.min(160, Math.round(counts[i] / per));
      let z = this.zones.get(zid);
      if (!z) {
        z = { pts: this.samplePoints(f, terrain), ents: [], band: st.band };
        this.zones.set(zid, z);
      }
      const color = Cesium.Color.fromCssColorString(BAND_COLOR[st.band] ?? BAND_COLOR.unknown);
      while (z.ents.length < Math.min(want, z.pts.length)) {
        const [x, y, hh] = z.pts[z.ents.length];
        const heading = Cesium.Math.toRadians(((x * 1e6 + y * 1e6) % 360) | 0);
        const position = Cesium.Cartesian3.fromDegrees(x, y, hh);
        z.ents.push(
          this.ds.entities.add({
            position,
            orientation: Cesium.Transforms.headingPitchRollQuaternion(position, new Cesium.HeadingPitchRoll(heading, 0, 0)) as any,
            model: {
              uri: MODEL_URI,
              scale: 1,
              minimumPixelSize: 0,
              runAnimations: true,
              color,
              colorBlendMode: Cesium.ColorBlendMode.MIX,
              colorBlendAmount: 0.65,
              distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 450),
            },
            point: { pixelSize: 4, color, distanceDisplayCondition: new Cesium.DistanceDisplayCondition(450, 6000) },
          }),
        );
      }
      while (z.ents.length > want) this.ds.entities.remove(z.ents.pop()!);
      if (z.band !== st.band) {
        z.band = st.band;
        for (const e of z.ents) {
          e.model!.color = new Cesium.ConstantProperty(color);
          e.point!.color = new Cesium.ConstantProperty(color);
        }
      }
    });
  }

  private samplePoints(f: any, terrain: Terrain | null): [number, number, number][] {
    const r = rings(f.geometry)[0] as [number, number][];
    if (!r) return [];
    const xs = r.map((p) => p[0]);
    const ys = r.map((p) => p[1]);
    const [w, e, s, n] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    let seed = 0;
    for (const ch of String(f.id)) seed = (seed * 31 + ch.charCodeAt(0)) | 0;
    const rnd = mulberry(seed);
    const out: [number, number, number][] = [];
    for (let k = 0; k < 4000 && out.length < 160; k++) {
      const x = w + rnd() * (e - w);
      const y = s + rnd() * (n - s);
      if (inRing(x, y, r)) out.push([x, y, sampleHeight(terrain, x, y)]);
    }
    return out;
  }
}
