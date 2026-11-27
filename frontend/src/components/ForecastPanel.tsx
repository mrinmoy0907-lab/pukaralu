import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { fmtNum } from "../lib/replay";
import { useStore } from "../store";
import { TimeChart } from "./Charts";
import { Check, Num, Section, Sel, Txt } from "./ui";

type Grid = Record<string, number[]>; // gate -> persons per hour by hour

export default function ForecastPanel() {
  const { site, features, scenarios, meta, toast, fail, setActiveRun } = useStore();
  const gates = features.filter((f) => f.properties.pk_type === "gate" && f.properties.role !== "exit" && !f.properties.emergency_exit);
  const [name, setName] = useState("Next hours");
  const [start, setStart] = useState(() => new Date().toTimeString().slice(0, 5));
  const [horizon, setHorizon] = useState(2);
  const [engine, setEngine] = useState("macro_ctm");
  const [baseId, setBaseId] = useState<string>("");
  const [bands, setBands] = useState({ low: 0.8, expected: 1.0, high: 1.3 });
  const [useObs, setUseObs] = useState(true);
  const [dwell, setDwell] = useState(1200);
  const [lead, setLead] = useState(15);
  const [grid, setGrid] = useState<Grid>({});
  const [state, setState] = useState<{ used: any[]; skipped: any[] } | null>(null);
  const [list, setList] = useState<any[]>([]);
  const [sel, setSel] = useState<any>(null);
  const [zone, setZone] = useState("");

  useEffect(() => {
    if (!site) return;
    api.forecastState(site.id).then(setState).catch(() => setState(null));
    api.forecasts(site.id).then(setList).catch(() => setList([]));
  }, [site]);
  useEffect(() => {
    setGrid((g) => Object.fromEntries(gates.map((x) => [String(x.id), (g[String(x.id)] ?? []).concat(Array(4).fill(0)).slice(0, 4)])));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [features]);
  // poll running forecasts
  useEffect(() => {
    if (!site || !list.some((f) => f.status === "running")) return;
    const id = setInterval(async () => {
      const l = await api.forecasts(site.id);
      setList(l);
      if (sel && l.find((f) => f.id === sel.id)?.status === "completed") openForecast(sel.id);
    }, 3000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list, site]);

  function fillFromBase() {
    const sc = scenarios.find((x) => String(x.id) === baseId) ?? scenarios.find((x) => x.preset === "normal");
    if (!sc) return toast("error", "Choose a base scenario first.");
    const g: Grid = {};
    for (const x of gates) g[String(x.id)] = [0, 0, 0, 0];
    for (const d of sc.config.demand) if (g[d.gate_id]) g[d.gate_id] = g[d.gate_id].map(() => Math.round(d.rate_per_min * 60));
    setGrid(g);
  }
  async function importCsv(file: File) {
    const text = await file.text();
    const rows = text.trim().split(/\r?\n/).slice(1).map((l) => l.split(","));
    const g: Grid = { ...grid };
    for (const [gid, hour, pph] of rows) if (g[gid] && Number(hour) < 4) g[gid][Number(hour)] = Number(pph);
    setGrid({ ...g });
    toast("success", `Imported ${rows.length} arrival row(s).`);
  }
  async function run() {
    if (!site) return;
    const arrivals = Object.entries(grid).flatMap(([gid, hrs]) => hrs.slice(0, horizon).map((pph, hour) => ({ gate_id: gid, hour, persons_per_hour: pph }))).filter((a) => a.persons_per_hour > 0);
    try {
      const f = await api.createForecast(site.id, {
        name, start_clock: start, horizon_h: horizon, engine, base_scenario_id: baseId ? Number(baseId) : null,
        arrivals, bands, use_observations: useObs, remaining_dwell_s: dwell, lead_time_min: lead,
      });
      toast("info", `Forecast started: ${Object.keys(f.runs).length} band runs.`);
      setList(await api.forecasts(site.id));
      setSel(f);
    } catch (e) {
      fail(e, "Starting forecast");
    }
  }
  async function openForecast(id: number) {
    const f = await api.forecast(id);
    setSel(f);
    if (f.result && !zone) setZone(f.result.zones[0]?.zone_id ?? "");
  }
  const res = sel?.result;
  const bandKeys = res ? Object.keys(res.band_summary) : [];
  const zrow = res?.zones.find((z: any) => z.zone_id === zone);
  const chartSeries = useMemo(() => {
    if (!sel?.series || !zone) return [];
    return bandKeys.map((b: string) => ({ key: b, label: b, values: sel.series[b].zones[zone] ?? [], times: sel.series[b].times }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sel, zone]);

  return (
    <div>
      <h2 className="page-title">Next-hours forecast</h2>
      <p className="muted small">
        Starts from the latest observed counts and an hourly arrival forecast per gate, simulates 1–4 hours for low / expected / high demand, and shows when
        each zone would exceed its limit. A scenario projection, not a statistical prediction.
      </p>
      <Section title="Forecast setup">
        <Txt label="Name" value={name} onChange={setName} />
        <div className="grid2">
          <label className="field">
            <span>Start (clock time)</span>
            <input type="time" value={start} onChange={(e) => setStart(e.target.value)} />
          </label>
          <Sel label="Horizon" value={String(horizon)} options={[1, 2, 3, 4].map((h) => ({ value: String(h), label: `${h} h` }))} onChange={(v) => setHorizon(Number(v))} />
          <Sel label="Base scenario (destinations, holding, controls)" value={baseId} options={scenarios.map((x) => ({ value: String(x.id), label: x.name }))} onChange={setBaseId} allowEmpty="default (normal preset)" />
          <Sel label="Method" value={engine} options={(meta?.engines ?? []).map((e) => ({ value: e.key, label: e.key === "macro_ctm" ? `${e.label} – fast` : `${e.label} – slow for hours` }))} onChange={setEngine} />
          <Num label="Low demand ×" step={0.05} value={bands.low} onChange={(v) => setBands({ ...bands, low: v ?? 0.8 })} />
          <Num label="High demand ×" step={0.05} value={bands.high} onChange={(v) => setBands({ ...bands, high: v ?? 1.3 })} />
          <Num label="People present stay for" unit="s" value={dwell} onChange={(v) => setDwell(v ?? 0)} />
          <Num label="Action lead time" unit="min" value={lead} onChange={(v) => setLead(v ?? 15)} />
        </div>
        <Check label="Start from the latest observed counts" checked={useObs} onChange={setUseObs} />
        {useObs && state && (
          <div className="small">
            {state.used.length ? (
              <>Current state: {state.used.map((u) => `${u.zone_id} ${fmtNum(u.count, 0)} (${u.source})`).join(" · ")}</>
            ) : (
              <span className="warn-text">No observed counts for areas yet – upload them in Feeds & Sensors, or the forecast starts empty.</span>
            )}
            {state.skipped.length > 0 && <div className="muted">Not usable as start state: {state.skipped.map((s) => s.zone_id).join(", ")} (not areas)</div>}
          </div>
        )}
        <div className="small"><b>Arrival forecast</b> (persons per hour)</div>
        <table className="tbl arrivals">
          <thead>
            <tr>
              <th>Gate</th>
              {Array.from({ length: horizon }, (_, h) => (
                <th key={h}>+{h} h</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {gates.map((g) => (
              <tr key={String(g.id)}>
                <td>{g.properties.name ?? g.id}</td>
                {Array.from({ length: horizon }, (_, h) => (
                  <td key={h}>
                    <input
                      className="narrow"
                      type="number"
                      min={0}
                      value={grid[String(g.id)]?.[h] ?? 0}
                      onChange={(e) => setGrid({ ...grid, [String(g.id)]: (grid[String(g.id)] ?? [0, 0, 0, 0]).map((x, i) => (i === h ? Number(e.target.value) : x)) })}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        <div className="row wrap">
          <button className="secondary small" onClick={fillFromBase}>Fill from base scenario rates</button>
          <label className="secondary small filebtn">
            Import CSV (gate_id,hour,persons_per_hour)
            <input type="file" accept=".csv" onChange={(e) => e.target.files?.[0] && importCsv(e.target.files[0])} hidden />
          </label>
        </div>
        <button className="primary" onClick={run}>▶ Run forecast</button>
      </Section>
      <Section title={`Forecasts (${list.length})`}>
        {list.map((f) => (
          <div key={f.id} className={`list-item ${sel?.id === f.id ? "active" : ""}`} onClick={() => openForecast(f.id)}>
            <div>
              <b>{f.name}</b>
              <div className="muted small">
                from {f.params.start_clock} · {f.params.horizon_h} h · {f.params.engine === "macro_ctm" ? "macroscopic" : "agent-based"}
              </div>
            </div>
            <span className={`status ${f.status}`}>{f.status === "running" ? `${Math.round(f.progress * 100)}%` : f.status}</span>
          </div>
        ))}
      </Section>
      {res && (
        <Section title={`Result: ${sel.name}`}>
          <div className="kpis">
            {bandKeys.map((b: string) => (
              <div key={b} className={`kpi ${res.band_summary[b].zones_over_limit ? "warn" : ""}`}>
                <div className="kpi-v">{res.band_summary[b].zones_over_limit}<small> zones over limit</small></div>
                <div className="kpi-l">{b} · peak {fmtNum(res.band_summary[b].peak_population, 0)} people</div>
              </div>
            ))}
          </div>
          {res.actions.map((a: string, i: number) => (
            <div key={i} className="small suggestion">→ {a}</div>
          ))}
          <table className="tbl">
            <thead>
              <tr>
                <th>Zone</th>
                <th>Limit</th>
                {bandKeys.map((b: string) => (
                  <th key={b}>{b}: over limit at</th>
                ))}
                <th>Peak (expected)</th>
              </tr>
            </thead>
            <tbody>
              {res.zones.slice(0, 25).map((z: any) => (
                <tr key={z.zone_id} className={zone === z.zone_id ? "sel" : ""} onClick={() => setZone(z.zone_id)}>
                  <td>{z.name}</td>
                  <td>{z.limit_ppm2}</td>
                  {bandKeys.map((b: string) => (
                    <td key={b} className={z.bands[b]?.first_exceed_clock ? "warn-text" : "muted"}>{z.bands[b]?.first_exceed_clock ?? "—"}</td>
                  ))}
                  <td>{(z.bands.expected ?? z.bands[bandKeys[0]])?.peak_ppm2} p/m²</td>
                </tr>
              ))}
            </tbody>
          </table>
          {zrow && chartSeries.length > 0 && (
            <TimeChart
              title={`Density forecast – ${zrow.name}`}
              unit="p/m²"
              times={chartSeries[0].times}
              series={chartSeries.map((c: any, i: number) => (i === 0 ? { ...c, times: undefined } : c))}
              limit={{ value: zrow.limit_ppm2, label: `limit ${zrow.limit_ppm2}` }}
              clockStart={sel.params.start_clock}
            />
          )}
          <div className="row wrap">
            {Object.entries(sel.runs).map(([b, r]: any) => (
              <button key={b} className="secondary small" onClick={() => setActiveRun(r.id)}>Open {b} run on map</button>
            ))}
            <button className="danger small" onClick={async () => (await api.deleteForecast(sel.id), setSel(null), site && setList(await api.forecasts(site.id)))}>Delete</button>
          </div>
          <div className="muted small">{res.note}</div>
        </Section>
      )}
    </div>
  );
}
