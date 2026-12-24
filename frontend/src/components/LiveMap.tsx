/* The twin on the shared map component: site layout, live crowd state, cameras, traffic, alerts and simulation runs. */
import { useMemo } from "react";
import TwinMap, { boundsOf, type MapLayer, type Toggle } from "./TwinMap";
import { LAYER_GROUPS, TYPE_STYLE, densityColour } from "../lib/colors";
import { denseFrame, frameIndex, processionState } from "../lib/replay";
import { BAND_COLOR, SEV_COLOR, useOps, type OpsLayerKey } from "../ops/store";
import { useStore } from "../store";

const fc = (features: any[]) => ({ type: "FeatureCollection", features });
const esc = (s: unknown) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
const nice = (t: string) => t.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
const POLY = ["Polygon", "MultiPolygon"];
const LINE = ["LineString", "MultiLineString"];
const vcColor = (vc: number) => (vc >= 1 ? "#b91c1c" : vc >= 0.85 ? "#ef4444" : vc >= 0.6 ? "#f59e0b" : "#16a34a");
const POINT_COL: Record<string, string> = { gate: "#16a34a", hospital: "#dc2626", first_aid: "#ef4444", control_point: "#1e293b", speaker: "#f59e0b", assembly_point: "#16a34a", toilet: "#0ea5e9", water_point: "#0284c7" };
const OPS_TOGGLES: [OpsLayerKey, string, string][] = [
  ["zones", "Crowd density by zone", "#f59e0b"], ["cameras", "Cameras", "#0284c7"], ["cones", "Camera view cones", "#7dd3fc"],
  ["blind", "Blind spots", "#ef4444"], ["roads", "Road traffic (V/C)", "#16a34a"], ["vehicles", "Ambulances & patrols", "#1e40af"], ["alerts", "Open alerts", "#d97706"],
];

export default function LiveMap({ runId }: { runId: string | null }) {
  const { site, features, selected, set, hiddenGroups, time, overlays, routeResult } = useStore();
  const runData = useStore((s) => (runId ? s.runData[runId] : undefined));
  const profiles = useStore((s) => s.profiles);
  const o = useOps();
  const bands = (runData?.run.threshold_profile?.density_bands as number[]) ?? profiles[0]?.values.density_bands ?? [0.5, 1, 2, 3, 4, 5];

  const hiddenTypes = useMemo(() => new Set(LAYER_GROUPS.filter((g) => hiddenGroups[g.key]).flatMap((g) => g.types)), [hiddenGroups]);
  const site_fc = useMemo(() => fc(features.filter((f) => !hiddenTypes.has(String(f.properties.pk_type)))), [features, hiddenTypes]);
  const fit = useMemo(() => {
    const fs = features.filter((f) => !["river", "terrain_extent", "road"].includes(String(f.properties.pk_type)));
    return fs.length ? boundsOf(fc(fs)) : null;
  }, [site?.id, features.length > 0]);

  const layers: (MapLayer | null)[] = [];
  const pick = (f: any) => set({ selected: String(f.properties.fid ?? f.id ?? f.properties.id) });
  const featTip = (p: any) => `<b>${esc(p.name || nice(p.pk_type || "feature"))}</b><br><span style="opacity:.75">${esc(nice(p.pk_type || ""))}</span>` +
    (p.capacity ? `<br>capacity <b>${Number(p.capacity).toLocaleString("en-IN")}</b>` : "") + (p.width_m ? `<br>width <b>${p.width_m} m</b>` : "");
  const withFid = useMemo(() => fc(site_fc.features.map((f: any) => ({ ...f, properties: { ...f.properties, fid: String(f.id), _sel: String(f.id) === selected ? 1 : 0,
    _fill: TYPE_STYLE[f.properties.pk_type]?.fill ?? "rgba(200,200,200,0.5)", _line: TYPE_STYLE[f.properties.pk_type]?.stroke ?? "#888" } }))), [site_fc, selected]);
  const isT = (types: string[]) => ["in", ["get", "pk_type"], ["literal", types]];

  // ------------------------------------------------ site layout
  layers.push({ id: "water", type: "fill", data: withFid, filter: ["all", isT(["river", "bathing_area"]), ["in", ["geometry-type"], ["literal", POLY]]],
    paint: { "fill-color": ["match", ["get", "pk_type"], "river", "#3b82c4", "#60a5fa"], "fill-opacity": 0.35 }, tooltip: featTip });
  layers.push({ id: "zones-base", type: "fill", data: withFid,
    filter: ["all", ["!", isT(["river", "bathing_area", "building", "temple", "wall", "obstacle", "zone", "terrain_extent", "corridor", "emergency_corridor", "road"])], ["in", ["geometry-type"], ["literal", POLY]]],
    paint: { "fill-color": ["get", "_fill"], "fill-opacity": ["case", ["==", ["get", "_sel"], 1], 0.75, 0.5] }, onClick: pick, tooltip: featTip });
  layers.push({ id: "zones-line", type: "line", data: withFid, filter: ["all", ["!", isT(["river", "terrain_extent"])], ["in", ["geometry-type"], ["literal", POLY]]],
    paint: { "line-color": ["case", ["==", ["get", "_sel"], 1], "#facc15", ["get", "_line"]], "line-width": ["case", ["==", ["get", "_sel"], 1], 3, 1.1] } });
  layers.push({ id: "corridors", type: "line", data: withFid, filter: ["all", isT(["corridor", "emergency_corridor", "road", "queue_lane"]), ["in", ["geometry-type"], ["literal", LINE]]],
    paint: { "line-color": ["match", ["get", "pk_type"], "emergency_corridor", "#ef4444", "road", "#94a3b8", "#f8fafc"], "line-opacity": ["case", ["==", ["get", "enabled"], false], 0.35, 0.95],
      "line-width": ["interpolate", ["exponential", 2], ["zoom"], 14, ["*", ["coalesce", ["get", "width_m"], 4], 0.15], 19, ["*", ["coalesce", ["get", "width_m"], 4], 4]] },
    layout: { "line-cap": "round", "line-join": "round" }, onClick: pick, tooltip: featTip });
  layers.push({ id: "bldg", type: "fill", data: withFid, filter: ["all", isT(["building", "temple", "obstacle", "wall"]), ["in", ["geometry-type"], ["literal", POLY]]],
    paint: { "fill-color": ["match", ["get", "pk_type"], "temple", "#e0a93b", "wall", "#475569", "#cbd5e1"], "fill-opacity": 0.9, "fill-outline-color": "#64748b" }, onClick: pick, tooltip: featTip });
  layers.push({ id: "barriers", type: "line", data: withFid, filter: ["all", isT(["wall", "barricade"]), ["in", ["geometry-type"], ["literal", LINE]]],
    paint: { "line-color": ["match", ["get", "pk_type"], "barricade", "#dc2626", "#334155"], "line-width": 3 } });

  // ------------------------------------------------ simulation run: density cells, agents, processions, routes
  if (runData && overlays.density) {
    const g = runData.grid;
    const dense = denseFrame(g, g.frames[frameIndex(g.times, time)]);
    const gd = g.grid;
    const dlon = (gd.east - gd.west) / gd.nx;
    const dlat = (gd.north - gd.south) / gd.ny;
    const cells: any[] = [];
    for (let i = 0; i < dense.length; i++) {
      const v = dense[i];
      if (v < 0.05) continue;
      const x0 = gd.west + (i % gd.nx) * dlon;
      const y0 = gd.south + Math.floor(i / gd.nx) * dlat;
      cells.push({ type: "Feature", properties: { v: Math.round(v * 100) / 100, c: densityColour(v, bands) }, geometry: { type: "Polygon", coordinates: [[[x0, y0], [x0 + dlon, y0], [x0 + dlon, y0 + dlat], [x0, y0 + dlat], [x0, y0]]] } });
    }
    layers.push({ id: "sim-density", type: "fill", data: fc(cells), paint: { "fill-color": ["get", "c"], "fill-opacity": 0.68 }, tooltip: (p) => `Simulated density <b>${p.v} p/m²</b>` });
  }
  if (runData && overlays.agents && runData.agents) {
    const fr = runData.agents[frameIndex(runData.agents.map((a) => a.t), time)];
    if (fr) {
      const pts = [];
      for (let i = 0; i < fr.ids.length; i++) pts.push({ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [fr.lon[i], fr.lat[i]] } });
      layers.push({ id: "sim-agents", type: "circle", data: fc(pts), paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 15, 1.2, 19, 3], "circle-color": "#ff6f00" } });
    }
  }
  if (runData?.processions) {
    const ps = processionState(runData.processions, time);
    layers.push({ id: "sim-closed", type: "line", data: fc(features.filter((f) => ps.closedCorridors.has(String(f.id)))), paint: { "line-color": "#dc2626", "line-width": 5, "line-dasharray": [2, 1.2] } });
    layers.push({ id: "sim-proc", type: "fill", data: fc(ps.columns.filter((c) => c.geom).map((c) => ({ type: "Feature", properties: { name: c.name, phase: c.phase }, geometry: c.geom }))),
      paint: { "fill-color": "#f97316", "fill-opacity": 0.75, "fill-outline-color": "#9a3412" }, tooltip: (p) => `<b>${esc(p.name)}</b><br>${esc(p.phase)}` });
  }
  if (runData && overlays.bottlenecks)
    layers.push({ id: "sim-bottlenecks", type: "circle", data: fc(runData.analysis.bottlenecks.slice(0, 20).map((b: any, i: number) => ({ type: "Feature", properties: { n: `B${i + 1}`, ...b }, geometry: { type: "Point", coordinates: [b.lon, b.lat] } }))),
      paint: { "circle-radius": 10, "circle-color": "rgba(255,0,0,0.25)", "circle-stroke-color": "#dc2626", "circle-stroke-width": 2 }, tooltip: (p) => `<b>Bottleneck ${p.n}</b>` });
  if (overlays.routes && routeResult?.routes)
    layers.push({ id: "routes", type: "line", data: fc(routeResult.routes.map((r: any, i: number) => ({ type: "Feature", properties: { i }, geometry: r.geometry }))),
      paint: { "line-color": ["match", ["get", "i"], 0, "#22c55e", 1, "#d946ef", 2, "#eab308", "#06b6d4"], "line-width": 5 } });

  // ------------------------------------------------ live operations (SIM unless a feed is connected)
  const L = o.layers;
  const replayZones = o.replayAt !== null && o.replay?.snapshots?.[o.replayAt] ? o.replay.snapshots[o.replayAt].zones : null;
  if (L.zones && o.zonesGeo?.features) {
    const live: Record<string, any> = {};
    for (const z of o.live?.zones ?? []) live[z.zone_id] = z;
    const zf = o.zonesGeo.features.map((f: any) => {
      const r = replayZones?.[f.id];
      const z = r ? { band: r.b, density: r.d, count: r.c } : live[f.id] ?? {};
      const band = z.band ?? "unknown";
      return { ...f, properties: { ...f.properties, zid: String(f.id), band, density: z.density ?? null, count: z.count ?? null, c: BAND_COLOR[band] ?? BAND_COLOR.unknown, sel: String(f.id) === o.zoneId ? 1 : 0 } };
    });
    const tip = (p: any) => `<b>${esc(p.name)}</b><br>${p.density !== null && p.density !== "null" ? `density <b>${Number(p.density).toFixed(2)} p/m²</b> · ` : ""}${esc(p.band)}` + (p.count && p.count !== "null" ? `<br>people <b>${Number(p.count).toLocaleString("en-IN")}</b>` : "");
    layers.push({ id: "ops-zones", type: "fill", data: fc(zf), filter: ["!=", ["get", "level"], "sector"],
      paint: { "fill-color": ["get", "c"], "fill-opacity": ["case", ["==", ["get", "band"], "unknown"], 0.08, 0.32] }, tooltip: tip, onClick: (f) => useOps.getState().set({ zoneId: String(f.properties.zid) }) });
    layers.push({ id: "ops-zones-line", type: "line", data: fc(zf), paint: { "line-color": ["case", ["==", ["get", "level"], "sector"], "#1e3a8a", ["get", "c"]],
      "line-width": ["case", ["==", ["get", "sel"], 1], 4, ["==", ["get", "level"], "sector"], 2, 1.5], "line-dasharray": ["case", ["==", ["get", "level"], "sector"], ["literal", [4, 3]], ["literal", [1, 0]]] } });
  }
  if (o.coverage && L.cones)
    layers.push({ id: "ops-cones", type: "fill", data: fc(o.coverage.cameras.filter((c: any) => c.visible).map((c: any) => ({ type: "Feature", properties: { stage: c.stage }, geometry: c.visible }))),
      paint: { "fill-color": ["match", ["get", "stage"], "proposed", "#a855f7", "#0ea5e9"], "fill-opacity": 0.2 } });
  if (o.coverage && L.blind)
    layers.push({ id: "ops-blind", type: "fill", data: fc(o.coverage.blind_spots.map((b: any) => ({ type: "Feature", properties: {}, geometry: b.geometry }))), paint: { "fill-color": "#dc2626", "fill-opacity": 0.18 }, tooltip: () => "<b>Blind spot</b><br>no camera sees this ground" });
  if (L.roads && o.traffic?.roads)
    layers.push({ id: "ops-roads", type: "line", data: fc(o.traffic.roads.map((r: any) => ({ type: "Feature", properties: { name: r.name, vc: r.vc, c: vcColor(r.vc) }, geometry: r.geometry }))),
      paint: { "line-color": ["get", "c"], "line-width": 6, "line-opacity": 0.9 }, layout: { "line-cap": "round" }, tooltip: (p) => `<b>${esc(p.name || "Road")}</b><br>volume / capacity <b>${Number(p.vc).toFixed(2)}</b>` });
  if (o.roadDens?.segments)
    layers.push({ id: "ops-roaddens", type: "line", data: fc(o.roadDens.segments.map((s: any) => ({ type: "Feature", properties: { c: BAND_COLOR[s.band] ?? BAND_COLOR.unknown, w: Math.min(12, 3 + s.width_m * 0.5) }, geometry: { type: "LineString", coordinates: s.coords } }))),
      paint: { "line-color": ["get", "c"], "line-width": ["get", "w"] } });
  const pts = useMemo(() => fc(withFid.features.filter((f: any) => f.geometry?.type === "Point" && f.properties.pk_type !== "camera")
    .map((f: any) => ({ ...f, properties: { ...f.properties, _pc: f.properties.enabled === false ? "#94a3b8" : f.properties.pk_type === "gate" ? (f.properties.emergency_exit ? "#ea580c" : f.properties.role === "exit" ? "#dc2626" : "#16a34a") : POINT_COL[f.properties.pk_type] ?? "#475569" } }))), [withFid]);
  layers.push({ id: "points", type: "circle", data: pts, paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 14, 3, 18, 7], "circle-color": ["get", "_pc"], "circle-stroke-color": ["case", ["==", ["get", "_sel"], 1], "#facc15", "#fff"], "circle-stroke-width": 1.6 }, onClick: pick, tooltip: featTip });
  if (L.cameras && o.coverage) {
    const live: Record<string, any> = {};
    for (const c of o.live?.cameras ?? []) live[c.camera_id] = c;
    layers.push({ id: "ops-cameras", type: "circle", data: fc(o.coverage.cameras.map((c: any) => ({ type: "Feature", properties: { id: c.camera_id, stage: c.stage, st: live[c.camera_id]?.status ?? "unknown", n: live[c.camera_id]?.count ?? null }, geometry: { type: "Point", coordinates: [c.lon, c.lat] } }))),
      paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 14, 3.5, 18, 7], "circle-color": ["case", ["!=", ["get", "st"], "online"], "#64748b", ["==", ["get", "stage"], "proposed"], "#a855f7", "#0284c7"], "circle-stroke-color": "#fff", "circle-stroke-width": 2 },
      tooltip: (p) => `<b>${esc(p.id)}</b> · ${esc(p.st)}${p.n !== null && p.n !== "null" ? `<br>people in view <b>${p.n}</b>` : ""}` });
  }
  if (L.vehicles && o.live?.vehicles)
    layers.push({ id: "ops-vehicles", type: "circle", data: fc(o.live.vehicles.filter((r: any) => r.lon != null).map((r: any) => ({ type: "Feature", properties: { id: r.entity_id, amb: /^(AMB|MED)/.test(String(r.entity_id)) ? 1 : 0 }, geometry: { type: "Point", coordinates: [r.lon, r.lat] } }))),
      paint: { "circle-radius": 5, "circle-color": ["case", ["==", ["get", "amb"], 1], "#e11d48", "#1e40af"], "circle-stroke-color": "#fff", "circle-stroke-width": 2 }, tooltip: (p) => `<b>${esc(p.id)}</b>` });
  if (o.hazard?.hazard) layers.push({ id: "ops-hazard", type: "fill", data: fc([{ type: "Feature", properties: {}, geometry: o.hazard.hazard }]), paint: { "fill-color": "#dc2626", "fill-opacity": 0.35 } });
  if (o.hazard?.route) layers.push({ id: "ops-access", type: "line", data: fc([{ type: "Feature", properties: {}, geometry: o.hazard.route }]), paint: { "line-color": "#e11d48", "line-width": 5, "line-dasharray": [2, 1.2] } });
  if (L.alerts && o.live?.open_alerts)
    layers.push({ id: "ops-alerts", type: "circle", data: fc(o.live.open_alerts.filter((a: any) => a.location).map((a: any) => ({ type: "Feature", properties: { t: a.title || a.message || a.type, sev: a.severity, c: SEV_COLOR[a.severity] ?? "#d97706" }, geometry: { type: "Point", coordinates: [a.location.lon, a.location.lat] } }))),
      paint: { "circle-radius": 9, "circle-color": ["get", "c"], "circle-stroke-color": "#fff", "circle-stroke-width": 2.5 }, tooltip: (p) => `<b>${esc(p.t)}</b><br>severity ${esc(p.sev)}`, onClick: () => set({ tab: "alerts" }) });

  const toggles: Toggle[] = [
    ...OPS_TOGGLES.map(([k, label, swatch]) => ({ key: k, label, swatch, on: L[k], onChange: () => useOps.getState().set({ layers: { ...L, [k]: !L[k] } }) })),
    ...LAYER_GROUPS.filter((g) => g.key !== "zones").map((g) => ({ key: "g-" + g.key, label: g.label, swatch: TYPE_STYLE[g.types[0]]?.stroke, on: !hiddenGroups[g.key], onChange: () => set({ hiddenGroups: { ...hiddenGroups, [g.key]: !hiddenGroups[g.key] } }) })),
    ...(runData ? [
      { key: "s-d", label: "Simulated density", swatch: "#f97316", on: overlays.density, onChange: () => set({ overlays: { ...overlays, density: !overlays.density } }) },
      { key: "s-a", label: "Simulated pilgrims", swatch: "#ff6f00", on: overlays.agents, onChange: () => set({ overlays: { ...overlays, agents: !overlays.agents } }) },
      { key: "s-b", label: "Bottlenecks", swatch: "#dc2626", on: overlays.bottlenecks, onChange: () => set({ overlays: { ...overlays, bottlenecks: !overlays.bottlenecks } }) },
    ] : []),
  ];
  const c = fit ? ([(fit[0][0] + fit[1][0]) / 2, (fit[0][1] + fit[1][1]) / 2] as [number, number]) : undefined;
  return (
    <TwinMap key={site?.id ?? 0} siteId={site?.id} center={c} zoom={16} layers={layers} fit={fit} toggles={toggles} sizer="max" style={{ position: "absolute", inset: 0 }}
      onClick={() => set({ selected: null })} />
  );
}
