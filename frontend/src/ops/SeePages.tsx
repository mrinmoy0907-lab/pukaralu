import { useEffect, useState } from "react";
import { LAYER_GROUPS } from "../lib/colors";
import { useStore } from "../store";
import { ops } from "./api";
import { BandChip, Legend, PageHead, SimNote } from "./common";
import { fmt, useOps, useSid, type OpsLayerKey } from "./store";

const OPS_LAYERS: { key: OpsLayerKey; label: string }[] = [
  { key: "zones", label: "Live zone density (I1)" },
  { key: "people", label: "3D pilgrims coloured by density" },
  { key: "cameras", label: "Cameras (C1)" },
  { key: "cones", label: "Camera view cones" },
  { key: "blind", label: "Blind spots" },
  { key: "alerts", label: "Open alerts & incidents" },
  { key: "vehicles", label: "Response vehicles (GPS, D9)" },
  { key: "roads", label: "Road load v/c (S2)" },
  { key: "lots", label: "Parking fill (S2)" },
];

/** V1 3D twin, layer by layer: switch layers, search anything, click for an info card. */
export function TwinPage() {
  const sid = useSid();
  const { hiddenGroups, set, selected, baseLayers } = useStore();
  const { layers, set: setOps, loadCoverage, coverage } = useOps();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<any[]>([]);
  const [card, setCard] = useState<any>(null);
  useEffect(() => {
    if (!sid || q.trim().length < 2) return setHits([]);
    const id = setTimeout(() => ops.search(sid, q).then((r) => setHits(r.results)), 250);
    return () => clearTimeout(id);
  }, [q, sid]);
  useEffect(() => {
    if (sid && selected) ops.card(sid, selected).then(setCard).catch(() => setCard(null));
    else setCard(null);
  }, [sid, selected]);
  useEffect(() => {
    if ((layers.cones || layers.blind) && !coverage && sid) loadCoverage();
  }, [layers.cones, layers.blind, sid]);

  return (
    <div>
      <PageHead code="V1" title="3D Twin – Layer by Layer" sub="Terrain, river, ghats, roads, buildings, cameras and live layers in one 3D scene. Click anything for its card." />
      <div className="search" style={{ position: "relative" }}>
        <input style={{ width: "100%" }} placeholder="Search ghat, gate, camera, toilet…" value={q} onChange={(e) => setQ(e.target.value)} />
        {hits.length > 0 && (
          <div className="list" style={{ marginTop: 4 }}>
            {hits.slice(0, 8).map((h) => (
              <div
                key={h.fid}
                className="list-item"
                onClick={() => {
                  set({ selected: h.fid, focus: { fid: h.fid, ts: Date.now() } });
                  setHits([]);
                  setQ(h.name);
                }}
              >
                <b>{h.name}</b> <span className="muted small">{h.pk_type}</span>
              </div>
            ))}
          </div>
        )}
      </div>
      {card && (
        <div className="card" style={{ marginTop: 10 }}>
          <div className="card-head">
            <b>{card.name}</b>
            <span className="pill type">{card.pk_type}</span>
          </div>
          <div className="grid2 small">
            {card.area_m2 ? <span>Area: <b>{fmt(card.area_m2)} m²</b></span> : null}
            {card.usable_area_m2 ? <span>Usable: <b>{fmt(card.usable_area_m2)} m²</b></span> : null}
            {card.steps_area_m2 ? <span>Steps: <b>{fmt(card.steps_area_m2)} m²</b></span> : null}
            {card.length_m ? <span>Length / frontage: <b>{fmt(card.length_m)} m</b></span> : null}
            {card.safe_capacity ? <span>Safe capacity: <b>{fmt(card.safe_capacity)}</b> @ {card.safe_density_ppm2} p/m²</span> : null}
            {card.properties?.owner_department && <span>Owner: {card.properties.owner_department}</span>}
            {card.properties?.synthetic && <span className="pill sim">SIM geometry</span>}
          </div>
          {card.live && (
            <div className="row small">
              Now: <BandChip band={card.live.band} text={card.live.density === null ? "not measured" : `${card.live.density.toFixed(2)} p/m²`} />
              {card.live.count !== null && <span>{fmt(card.live.count)} persons</span>}
            </div>
          )}
          {card.cameras?.length > 0 && <div className="small">Cameras: {card.cameras.map((c: any) => `${c.camera_id} (${c.status})`).join(", ")}</div>}
          {card.facilities_nearby?.length > 0 && (
            <div className="small">
              Nearby:{" "}
              {card.facilities_nearby.slice(0, 5).map((f: any) => (
                <span key={f.fid} className="pill inline">
                  {f.name} {f.walk_m} m
                </span>
              ))}
            </div>
          )}
        </div>
      )}
      <h4>Live layers</h4>
      {OPS_LAYERS.map((l) => (
        <label key={l.key} className="check">
          <input type="checkbox" checked={layers[l.key]} onChange={(e) => setOps({ layers: { ...layers, [l.key]: e.target.checked } })} /> {l.label}
        </label>
      ))}
      <Legend />
      <h4>Base & GIS layers</h4>
      {LAYER_GROUPS.map((g) => (
        <label key={g.key} className="check">
          <input type="checkbox" checked={!hiddenGroups[g.key]} onChange={(e) => set({ hiddenGroups: { ...hiddenGroups, [g.key]: !e.target.checked } })} /> {g.label}
        </label>
      ))}
      <label className="check">
        <input type="checkbox" checked={baseLayers.terrain} onChange={(e) => set({ baseLayers: { ...baseLayers, terrain: e.target.checked } })} /> Terrain (DTM)
      </label>
      <label className="check">
        <input type="checkbox" checked={baseLayers.buildings} onChange={(e) => set({ baseLayers: { ...baseLayers, buildings: e.target.checked } })} /> 3D buildings
      </label>
      <label className="check">
        <input type="checkbox" checked={baseLayers.models} onChange={(e) => set({ baseLayers: { ...baseLayers, models: e.target.checked } })} /> 3D models (glTF)
      </label>
      <div className="small muted" style={{ marginTop: 8 }}>
        Drop surveyed DTM, orthophotos, 3D Tiles and glTF models in <code>data/sites/&lt;site&gt;/</code> and use Admin → Data sources → Scan.
      </div>
    </div>
  );
}

/** V2 areas, zones & facilities: zone register, facility gaps by walking distance, plan layouts A/B and publishing. */
export function AreasPage() {
  const sid = useSid();
  const set = useStore((s) => s.set);
  const { act } = useOps();
  const [gaps, setGaps] = useState<any>(null);
  const [layouts, setLayouts] = useState<any[]>([]);
  const [cmp, setCmp] = useState<any>(null);
  const [ab, setAb] = useState<{ a: string; b: string }>({ a: "", b: "" });
  const [name, setName] = useState("");
  const loadL = () => ops.layouts(sid).then((r) => setLayouts(r.layouts));
  useEffect(() => {
    if (!sid) return;
    ops.gaps(sid).then(setGaps);
    loadL();
  }, [sid]);

  return (
    <div>
      <PageHead code="V2" title="Areas, Zones & Facilities" sub="Sectors and zones with owners, usable area and capacity; facility gaps by walking distance; save, compare and publish plan layouts." />
      <SimNote>Geometry of this site is a synthetic layout on the real map until the surveyed GIS is loaded.</SimNote>
      <div className="row wrap">
        <button className="secondary small" onClick={() => set({ tab: "zones" })}>
          Zone register & drawing
        </button>
        <button className="secondary small" onClick={() => set({ tab: "workbench" })}>
          Planning workbench
        </button>
      </div>
      <h4>Facility gaps</h4>
      <div className="small muted">{gaps?.method}</div>
      <table className="tbl">
        <thead>
          <tr>
            <th>Zone</th>
            <th>Facility</th>
            <th>Walk</th>
            <th>Limit</th>
          </tr>
        </thead>
        <tbody>
          {(gaps?.gaps ?? []).map((g: any, i: number) => (
            <tr key={i} className="warn-row">
              <td>{g.zone}</td>
              <td>{g.type.replace("_", " ")}</td>
              <td>{g.walk_m === null ? "none reachable" : `${fmt(g.walk_m)} m`}</td>
              <td>{g.limit_m} m</td>
            </tr>
          ))}
        </tbody>
      </table>
      {gaps && gaps.gaps.length === 0 && <div className="small" style={{ color: "var(--ok)" }}>Every zone is within the walking limits.</div>}

      <h4>Plan layouts</h4>
      <div className="row">
        <input placeholder="Layout name (e.g. Day-1 plan v2)" value={name} onChange={(e) => setName(e.target.value)} />
        <button disabled={name.trim().length < 2} onClick={() => act(ops.saveLayout(sid, { name }), "Layout saved (snapshot of the current plan features)").then(() => (setName(""), loadL()))}>
          Save current
        </button>
      </div>
      <div className="list" style={{ marginTop: 6 }}>
        {layouts.map((l) => (
          <div key={l.key} className="list-item">
            <span>
              <b>{l.name}</b> <span className="muted small">{l.clock} · {l.saved_by}</span>
            </span>
            <span className="row">
              <span className={`pill ${l.status === "published" ? "ok" : ""}`}>{l.status}</span>
              {l.status !== "published" && (
                <button className="secondary small" onClick={() => act(ops.publishLayout(sid, l.key), "Published – the field teams and the app see this layout").then(loadL)}>
                  Publish
                </button>
              )}
            </span>
          </div>
        ))}
      </div>
      {layouts.length >= 2 && (
        <div className="row" style={{ marginTop: 6 }}>
          <select value={ab.a} onChange={(e) => setAb({ ...ab, a: e.target.value })}>
            <option value="">A…</option>
            {layouts.map((l) => (
              <option key={l.key} value={l.key}>
                {l.name}
              </option>
            ))}
          </select>
          <select value={ab.b} onChange={(e) => setAb({ ...ab, b: e.target.value })}>
            <option value="">B…</option>
            {layouts.map((l) => (
              <option key={l.key} value={l.key}>
                {l.name}
              </option>
            ))}
          </select>
          <button className="small" disabled={!ab.a || !ab.b} onClick={() => ops.compareLayouts(sid, ab.a, ab.b).then(setCmp)}>
            Compare
          </button>
        </div>
      )}
      {cmp && (
        <div className="small" style={{ marginTop: 6 }}>
          B vs A: {cmp.added.length} added · {cmp.removed.length} removed · {cmp.changed.length} changed features
        </div>
      )}
      {cmp && (
        <table className="tbl compare" style={{ marginTop: 6 }}>
          <thead>
            <tr>
              <th />
              <th>{cmp.a.name}</th>
              <th>{cmp.b.name}</th>
            </tr>
          </thead>
          <tbody>
            {Object.keys(cmp.a.summary).map((k) => (
              <tr key={k}>
                <td>{k.replace(/_/g, " ")}</td>
                <td>{fmt(cmp.a.summary[k])}</td>
                <td>{fmt(cmp.b.summary[k])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export default function Pages({ tab }: { tab: string }) {
  if (tab === "twin") return <TwinPage />;
  if (tab === "areas") return <AreasPage />;
  return null;
}
