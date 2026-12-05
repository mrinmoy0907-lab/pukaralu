import { useEffect, useState } from "react";
import { api } from "../api";
import ForecastPanel from "../components/ForecastPanel";
import { useStore } from "../store";
import { ops } from "./api";
import { BandChip, DensityChart, PageHead, SimNote, StatusChip, ZoneSelect } from "./common";
import { fmt, useOps, useSid } from "./store";

// ======================================================================== S3
/** S3 congestion forecast 15-30 min, with "Why" and the accuracy tracker. The next-hours simulation forecast sits below. */
export function LiveForecastPage() {
  const sid = useSid();
  const { forecast, loadForecast, tick, zoneId, set } = useOps();
  const [z, setZ] = useState<any>(null);
  const [showSim, setShowSim] = useState(false);
  useEffect(() => {
    if (sid) loadForecast();
  }, [sid, Math.floor(tick / 4)]);
  const rows: any[] = forecast?.zones ?? [];
  const zid = zoneId && rows.some((r) => r.zone_id === zoneId) ? zoneId : rows[0]?.zone_id;
  useEffect(() => {
    if (sid && zid) ops.zoneForecast(sid, zid).then(setZ);
  }, [sid, zid, Math.floor(tick / 4)]);
  const acc = forecast?.accuracy?.horizons ?? {};
  const f = z?.forecast;

  return (
    <div>
      <PageHead code="S3" title="Congestion Forecast (15–30 min)" sub="Which zone will cross its limit, when, and why – from the live VA trend, the event calendar and the historical profile." />
      <SimNote>{forecast?.method}. Calendar and history are SIM until the Endowments calendar (D6) and past-mela counts (D7) are loaded.</SimNote>
      <table className="tbl">
        <thead>
          <tr>
            <th>Zone</th>
            <th>Now</th>
            <th>+15</th>
            <th>+30</th>
            <th>Critical in</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.zone_id} className={r.zone_id === zid ? "sel-row" : ""} onClick={() => set({ zoneId: r.zone_id })} style={{ cursor: "pointer" }}>
              <td>{r.name}</td>
              <td>
                <BandChip band={r.band_now} text={r.now?.toFixed(2)} />
              </td>
              <td>{r.f15?.value?.toFixed(2)}</td>
              <td>
                <BandChip band={r.band_30} text={r.f30?.value?.toFixed(2)} />
              </td>
              <td>{r.minutes_to_critical === null ? "–" : r.minutes_to_critical === 0 ? "now" : `${r.minutes_to_critical} min`}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {f && (
        <div className="card" style={{ marginTop: 10 }}>
          <div className="card-head">
            <b>{f.name}</b>
            <span className="small muted">trend {f.trend_per_10min > 0 ? "+" : ""}{f.trend_per_10min} p/m² per 10 min</span>
          </div>
          <DensityChart series={(z.actual ?? []).slice(-90)} path={f.path} limits={z.zone?.limits} />
          <div className="grid2 small">
            <span>
              +15 min: <b>{f.horizons["15"]?.value?.toFixed(2)}</b> ({f.horizons["15"]?.low?.toFixed(2)}–{f.horizons["15"]?.high?.toFixed(2)})
            </span>
            <span>
              +30 min: <b>{f.horizons["30"]?.value?.toFixed(2)}</b> ({f.horizons["30"]?.low?.toFixed(2)}–{f.horizons["30"]?.high?.toFixed(2)})
            </span>
            <span>Crowded in: {f.minutes_to_crowded ?? "–"} min (worst case {f.minutes_to_crowded_upper ?? "–"})</span>
            <span>Critical in: {f.minutes_to_critical ?? "–"} min (worst case {f.minutes_to_critical_upper ?? "–"})</span>
            {f.nowcast && (
              <span>
                SIM nowcast: +15 {f.nowcast["15"]?.toFixed(2)} · +30 {f.nowcast["30"]?.toFixed(2)}
              </span>
            )}
          </div>
          <b className="small">Why</b>
          <ul className="small why">
            <li>{f.why.recent_trend}</li>
            <li>{f.why.inflow}</li>
            <li>{f.why.history}</li>
            {f.why.events?.map((e: any, i: number) => (
              <li key={i}>
                Event: {e.name} {e.start}–{e.end} (x{e.crowd_factor})
              </li>
            ))}
            <li>{f.why.weights}</li>
          </ul>
          {z.alternates?.length > 0 && (
            <div className="small">
              Recommended alternates:{" "}
              {z.alternates.map((a: any) => (
                <span key={a.zone_id} className="pill inline">
                  {a.name} ({fmt(a.spare)} spare, {a.walk_min} min)
                </span>
              ))}
            </div>
          )}
        </div>
      )}
      <h4>Accuracy (forecast vs. what VA measured when the time came)</h4>
      <table className="tbl">
        <thead>
          <tr>
            <th>Horizon</th>
            <th>Checks</th>
            <th>MAE (p/m²)</th>
            <th>MAPE</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(acc).map(([h, a]: [string, any]) => (
            <tr key={h}>
              <td>+{h} min</td>
              <td>{a.n}</td>
              <td>{a.mae_ppm2 ?? "–"}</td>
              <td>{a.mape_pct === null || a.mape_pct === undefined ? "–" : `${a.mape_pct} %`}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="small muted">{forecast?.accuracy?.note}</div>
      <h4>Event calendar (D6)</h4>
      <div className="small">
        {(forecast?.events ?? []).map((e: any) => (
          <div key={e.id}>
            {e.start}–{e.end} · <b>{e.name}</b> · x{e.crowd_factor}
          </div>
        ))}
      </div>
      <div className="card" style={{ marginTop: 10 }}>
        <div className="card-head">
          <b>Next hours – simulation forecast (S1)</b>
          <button className="secondary small" onClick={() => setShowSim(!showSim)}>
            {showSim ? "Hide" : "Open"}
          </button>
        </div>
        <div className="small muted">Runs the crowd model for the next hours from the live counts (or entered observations) with arrival scenarios.</div>
        {showSim && <ForecastPanel />}
      </div>
    </div>
  );
}

// ======================================================================== S2
const KPI_LABEL: Record<string, string> = {
  mean_trip_min: "Mean trip (min)",
  delay_vehicle_h: "Delay (vehicle-h)",
  max_queue_pcu: "Max queue (PCU)",
  overflow_pcu: "Turned away (PCU)",
  jammed_roads: "Jammed roads",
  vehicles_parked: "Vehicles parked",
};

export function TrafficPage() {
  const sid = useSid();
  const { traffic, loadTraffic, tick, set, layers, act } = useOps();
  const [planB, setPlanB] = useState<any>({ open_lots_from: { p2_sat: 4.5, p3_sat: 5 }, closed_roads: [] });
  const [res, setRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (sid) loadTraffic();
    set({ layers: { ...useOps.getState().layers, roads: true, lots: true } });
  }, [sid, Math.floor(tick / 3)]);
  const roads: any[] = traffic?.roads ?? [];
  const lots: any[] = traffic?.lots ?? [];
  const sats = lots.filter((l) => l.satellite);

  async function run() {
    setBusy(true);
    try {
      setRes(await ops.trafficRun(sid, { plan_a: traffic?.plan ?? {}, plan_b: planB }));
    } catch (e) {
      useStore.getState().fail(e, "Traffic run");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <PageHead code="S2" title="Traffic & Parking" sub="Road load (v/c), queues and parking fill from the inflow per approach road; compare plan A (current) with plan B." />
      <SimNote>Mesoscopic point-queue model with BPR travel times (not SUMO). Vehicle inflow is a SIM profile until traffic counts (D10) are connected.</SimNote>
      <div className="kpis">
        <div className="kpi">
          <div className="kpi-v">{fmt(traffic?.kpis?.vehicles_parked)}</div>
          <div className="kpi-l">Vehicles parked</div>
        </div>
        <div className={`kpi ${traffic?.kpis?.jammed_roads ? "warn" : ""}`}>
          <div className="kpi-v">{traffic?.kpis?.jammed_roads ?? "–"}</div>
          <div className="kpi-l">Jammed roads</div>
        </div>
        <div className={`kpi ${traffic?.kpis?.overflow_pcu > 100 ? "warn" : ""}`}>
          <div className="kpi-v">{fmt(traffic?.kpis?.overflow_pcu)}</div>
          <div className="kpi-l">Turned away (PCU)</div>
        </div>
      </div>
      <label className="check small">
        <input type="checkbox" checked={layers.roads} onChange={(e) => set({ layers: { ...layers, roads: e.target.checked } })} /> show road load on the map
      </label>
      <h4>Parking now</h4>
      <table className="tbl">
        <tbody>
          {lots.map((l) => (
            <tr key={l.lot_id} className={l.pct >= 90 ? "warn-row" : ""}>
              <td>{l.name}</td>
              <td>
                <div className="bar">
                  <i style={{ width: `${Math.min(100, l.pct)}%`, background: l.pct >= 90 ? "#dc2626" : l.pct >= 70 ? "#f59e0b" : "#16a34a" }} />
                </div>
              </td>
              <td>{fmt(l.pct)} %</td>
              <td className="small muted">{l.satellite ? l.opens : l.full_at ? `full ${l.full_at}` : `${fmt(l.capacity)} bays`}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4>Roads now</h4>
      <table className="tbl">
        <tbody>
          {roads.map((r) => (
            <tr key={r.road_id} className={r.vc >= 1 ? "warn-row" : ""}>
              <td>{r.name}</td>
              <td>v/c {r.vc}</td>
              <td>{r.speed} km/h</td>
              <td>{r.queue ? `${fmt(r.queue)} PCU queue` : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="card" style={{ marginTop: 10 }}>
        <b>Plan B</b>
        {sats.map((l) => {
          const v = planB.open_lots_from?.[l.lot_id];
          return (
            <div key={l.lot_id} className="row small">
              <label className="check">
                <input
                  type="checkbox"
                  checked={v !== undefined}
                  onChange={(e) => {
                    const o = { ...(planB.open_lots_from ?? {}) };
                    if (e.target.checked) o[l.lot_id] = 5;
                    else delete o[l.lot_id];
                    setPlanB({ ...planB, open_lots_from: o });
                  }}
                />
                Open {l.name} from
              </label>
              <input
                type="number"
                step={0.5}
                min={0}
                max={23.5}
                style={{ width: 64 }}
                value={v ?? ""}
                disabled={v === undefined}
                onChange={(e) => setPlanB({ ...planB, open_lots_from: { ...planB.open_lots_from, [l.lot_id]: Number(e.target.value) } })}
              />
              h
            </div>
          );
        })}
        <div className="small muted">Close roads in plan B:</div>
        <div className="row wrap small">
          {roads.map((r) => (
            <label key={r.road_id} className="check">
              <input
                type="checkbox"
                checked={(planB.closed_roads ?? []).includes(r.road_id)}
                onChange={(e) =>
                  setPlanB({ ...planB, closed_roads: e.target.checked ? [...(planB.closed_roads ?? []), r.road_id] : (planB.closed_roads ?? []).filter((x: string) => x !== r.road_id) })
                }
              />
              {r.name}
            </label>
          ))}
        </div>
        <div className="row">
          <button onClick={run} disabled={busy}>
            {busy ? "Running…" : "Compare A vs B (04:00–13:00)"}
          </button>
          <button className="secondary" onClick={() => act(ops.trafficPlan(sid, { plan: planB }), "Plan B is now the live traffic plan")}>
            Apply plan B live
          </button>
        </div>
      </div>
      {res?.compare && (
        <div className="card" style={{ marginTop: 10 }}>
          <b>A (current) vs B</b>
          <table className="tbl compare">
            <thead>
              <tr>
                <th>KPI</th>
                <th>A</th>
                <th>B</th>
              </tr>
            </thead>
            <tbody>
              {res.compare.kpis.map((k: any) => (
                <tr key={k.kpi} className={k.kpi === "vehicles_parked" ? (k.b > k.a ? "better" : k.b < k.a ? "worse" : "") : k.b < k.a ? "better" : k.b > k.a ? "worse" : ""}>
                  <td>{KPI_LABEL[k.kpi] ?? k.kpi}</td>
                  <td>{fmt(k.a, 1)}</td>
                  <td>{fmt(k.b, 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <table className="tbl">
            <thead>
              <tr>
                <th>Lot</th>
                <th>A full at</th>
                <th>B full at</th>
              </tr>
            </thead>
            <tbody>
              {res.compare.lots.map((l: any) => (
                <tr key={l.lot_id}>
                  <td>{l.name}</td>
                  <td>{l.a_full_at ?? `${fmt(l.a_peak_pct)} % peak`}</td>
                  <td>{l.b_full_at ?? `${fmt(l.b_peak_pct)} % peak`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ======================================================================== S4
export function EmergencyPage() {
  const sid = useSid();
  const role = useStore((s) => s.role);
  const { setActiveRun, reloadRuns } = useStore();
  const { set, act } = useOps();
  const [form, setForm] = useState({ zone_id: "", incident_type: "flooding", crowd_source: "live", hazard_radius_m: 40, duration_s: 1200, engine: "macro_ctm" });
  const [res, setRes] = useState<any>(null);
  const [run, setRun] = useState<any>(null);
  const [sops, setSops] = useState<any[]>([]);
  useEffect(() => {
    if (sid) ops.sops(sid).then((r) => setSops(r.sops));
  }, [sid]);
  useEffect(() => {
    if (!res?.run_id || run?.status === "completed" || run?.status === "failed") return;
    const id = setInterval(async () => {
      const r = await api.run(res.run_id);
      setRun(r);
      if (r.status === "completed" || r.status === "failed") reloadRuns();
    }, 1500);
    return () => clearInterval(id);
  }, [res?.run_id, run?.status]);

  async function start() {
    const r = await act(ops.emergency(sid, { ...form }), "Evacuation simulation started");
    if (r) {
      setRes(r);
      setRun(null);
      set({ hazard: { hazard: r.hazard, route: r.access_route?.geometry ?? null } });
    }
  }

  return (
    <div>
      <PageHead code="S4" title="Evacuation & Emergency" sub="Incident at a zone: evacuate the live crowd (or the planning crowd) with the hazard area closed; emergency access route; save as the zone's SOP." />
      <div className="card">
        <div className="grid2">
          <label className="field">
            <span>Incident zone</span>
            <ZoneSelect value={form.zone_id} onChange={(v) => setForm({ ...form, zone_id: v })} allowEmpty="Choose…" />
          </label>
          <label className="field">
            <span>Type</span>
            <select value={form.incident_type} onChange={(e) => setForm({ ...form, incident_type: e.target.value })}>
              {["flooding", "fire", "stampede", "structural", "other"].map((t) => (
                <option key={t}>{t}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Crowd</span>
            <select value={form.crowd_source} onChange={(e) => setForm({ ...form, crowd_source: e.target.value })}>
              <option value="live">Live counts (I1)</option>
              <option value="scenario">Planning preset</option>
            </select>
          </label>
          <label className="field">
            <span>Hazard radius (m)</span>
            <input type="number" value={form.hazard_radius_m} onChange={(e) => setForm({ ...form, hazard_radius_m: Number(e.target.value) })} />
          </label>
          <label className="field">
            <span>Engine</span>
            <select value={form.engine} onChange={(e) => setForm({ ...form, engine: e.target.value })}>
              <option value="macro_ctm">Macroscopic (fast)</option>
              <option value="jupedsim">Agent-based JuPedSim</option>
            </select>
          </label>
          <label className="field">
            <span>Simulated time (s)</span>
            <input type="number" step={300} value={form.duration_s} onChange={(e) => setForm({ ...form, duration_s: Number(e.target.value) })} />
          </label>
        </div>
        <button disabled={!form.zone_id} onClick={start}>
          Simulate evacuation
        </button>
      </div>
      {res && (
        <div className="card" style={{ marginTop: 10 }}>
          <div className="card-head">
            <b>Run {res.run_id.slice(0, 8)}</b>
            <StatusChip s={run?.status ?? "queued"} />
          </div>
          <div className="small">Affected zones: {res.affected_zones.join(", ")}</div>
          {res.closed_corridors.length > 0 && <div className="small">Corridors closed by the hazard: {res.closed_corridors.join(", ")}</div>}
          {res.access_route ? (
            <div className="small">
              Emergency access from <b>{res.access_route.from}</b>: {fmt(res.access_route.length_m)} m, ≈{res.access_route.eta_min_ambulance} min (shown on the map)
            </div>
          ) : (
            <div className="small muted">No hospital / first-aid point to route from.</div>
          )}
          {run?.status === "completed" && (
            <div className="row">
              <button onClick={() => setActiveRun(res.run_id)}>Open results (clearance time, exits)</button>
              <button
                className="secondary"
                onClick={() =>
                  act(ops.saveSop(sid, { zone_id: form.zone_id, incident_type: form.incident_type, run_id: res.run_id, access_route: res.access_route, closed_corridors: res.closed_corridors }), "Saved as the zone's evacuation SOP").then(() =>
                    ops.sops(sid).then((r) => setSops(r.sops)),
                  )
                }
              >
                Save as SOP ({role})
              </button>
            </div>
          )}
        </div>
      )}
      <h4>Saved evacuation SOPs</h4>
      <div className="list">
        {sops.map((s) => (
          <div key={s.key} className="list-item">
            <span>
              <b>{s.zone_id}</b> · {s.incident_type} <span className="muted small">v{s.version} · {s.clock} · {s.saved_by}</span>
            </span>
            <button className="secondary small" onClick={() => setActiveRun(s.run_id)}>
              Results
            </button>
          </div>
        ))}
        {sops.length === 0 && <div className="muted small">None yet.</div>}
      </div>
    </div>
  );
}

export default function Pages({ tab }: { tab: string }) {
  if (tab === "traffic") return <TrafficPage />;
  if (tab === "forecast") return <LiveForecastPage />;
  if (tab === "emergency") return <EmergencyPage />;
  return null;
}
