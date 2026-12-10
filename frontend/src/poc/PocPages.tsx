/** Corridor Digital Twin POC: overview, M0 baseline Snan day, M1 flood + evacuation, M2 junction incident.
 * Every value comes from the POC API and is SIMULATED (tag "SIM") unless issued values were loaded on the server. */
import { useEffect, useMemo, useState } from "react";
import { Area, Bar, BarChart, CartesianGrid, ComposedChart, Legend as RLegend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useStore, type Tab } from "../store";
import { poc } from "./api";
import { Card, clock, CrowdCard, DensityLegend, Head, K, n0, n1, pct, PocGuard, RunBar, StageRail, Tbl, WhatIf } from "./parts";
import { usePoc } from "./store";
import PocEvidence from "./PocEvidence";

const C = ["#1d5fd6", "#e67e22", "#16a34a", "#9333ea", "#dc2626", "#0891b2", "#a16207"];

export default function PocPages({ tab }: { tab: Tab }) {
  return (
    <PocGuard>
      {tab === "poc" ? <Overview /> : tab === "poc_m0" ? <M0 /> : tab === "poc_m1" ? <M1 /> : tab === "poc_m2" ? <M2 /> : <PocEvidence />}
    </PocGuard>
  );
}

function MapLayers() {
  const { layers, set } = usePoc();
  return (
    <div className="row small" style={{ gap: 10, flexWrap: "wrap", alignItems: "center", marginTop: 8 }}>
      <button className="secondary small" onClick={() => set({ fitReq: { what: "corridor", ts: Date.now() } })}>Zoom: corridor</button>
      <button className="secondary small" onClick={() => set({ fitReq: { what: "precinct", ts: Date.now() } })}>Zoom: ghat precinct</button>
      <span className="muted">Map:</span>
      {(["circulation", "hotspots", "bottlenecks", "buses"] as const).map((k) => (
        <label key={k}>
          <input type="checkbox" checked={layers[k]} onChange={(e) => set({ layers: { ...layers, [k]: e.target.checked } })} /> {k}
        </label>
      ))}
    </div>
  );
}

// ======================================================================== overview
const CHAIN = [
  { id: "nh", label: "Arrival", sub: "NH approach · ANPR / VMS" },
  { id: "op", label: "Outer Parking", sub: "OP · vehicles park" },
  { id: "shuttle", label: "MSRTC shuttle", sub: "only mode OP → IP on peak days" },
  { id: "ip", label: "Inner Parking", sub: "pedestrian zone begins" },
  { id: "hold", label: "Holding areas", sub: "batch release" },
  { id: "ghat", label: "Ghats", sub: "queue · bath · egress" },
];

/** Layered access chain (OP → shuttle → IP → walk → holding → ghat) with the side channels. */
export function ChainDiagram({ counts }: { counts?: any[] }) {
  const val = (id: string) => {
    if (!counts) return null;
    const pick = counts.filter((c) => (id === "hold" ? c.id.startsWith("hold") : id === "ghat" ? c.id.startsWith("ghat") : c.id === id));
    if (!pick.length) return null;
    const persons = pick.reduce((a, c) => a + (c.persons ?? 0), 0);
    const veh = pick.reduce((a, c) => a + (c.vehicles ?? 0), 0);
    const fill = Math.max(...pick.map((c) => c.fill ?? 0));
    return { persons, veh, fill };
  };
  return (
    <div>
      <div className="chain">
        {CHAIN.map((n, i) => {
          const v = val(n.id);
          const hot = v && v.fill >= 0.9 ? "hot" : v && v.fill >= 0.7 ? "warm" : "";
          return (
            <div key={n.id} className="chain-step">
              <div className={`chain-node ${hot}`}>
                <b>{n.label}</b>
                <span className="small muted">{n.sub}</span>
                {v && (
                  <span className="small">
                    {v.veh ? `${n0(v.veh)} veh · ` : ""}
                    {v.persons ? `${n0(v.persons)} p · ` : ""}
                    {pct(v.fill)}
                  </span>
                )}
              </div>
              {i < CHAIN.length - 1 && <span className="chain-arrow">→</span>}
            </div>
          );
        })}
      </div>
      <div className="chain-side small">
        <span>🚆 Rail → designated holding (peak days)</span>
        <span>🚶 Local walk-in → holding</span>
        <span>🛕 Sadhugram → its own ghat (direct)</span>
        <span>🚗 Drop-off at IP → walk</span>
        <span>🛺 E-rickshaw / golf cart in IP (elderly, differently-abled)</span>
      </div>
    </div>
  );
}

function Regional({ reg }: { reg: any }) {
  if (!reg) return null;
  const ch = Object.entries(reg.channels ?? {}).map(([k, v]) => ({ k, v: v as number }));
  return (
    <Card title="Regional footfall → corridors (SIM)" sub="Snan-day pilgrims split by arrival channel, ghat node and approach corridor; vehicles per lane per direction by corridor.">
      <div className="kpis">
        <K label="Snan-day pilgrims" value={n0(reg.snan_pilgrims)} />
        <K label="Not routed (stay / emergency)" value={n0(reg.not_routed)} />
        {(reg.nodes ?? []).map((nd: any) => (
          <K key={nd.node} label={`${nd.node} node · ${pct(nd.share_through_parking)} via parking`} value={n0(nd.total)} />
        ))}
      </div>
      <ResponsiveContainer width="100%" height={120}>
        <BarChart data={ch} layout="vertical" margin={{ left: 20 }}>
          <XAxis type="number" tick={{ fontSize: 10 }} />
          <YAxis type="category" dataKey="k" tick={{ fontSize: 10 }} width={80} />
          <Tooltip formatter={(v: any) => n0(v)} />
          <Bar dataKey="v" name="pilgrims" fill="#1d5fd6" isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
      <Tbl
        rows={reg.corridors ?? []}
        hl={(r) => r.poc}
        cols={[
          { k: "name", l: "Corridor" },
          { k: "road", l: "Road" },
          { k: "lanes", l: "Lanes" },
          { k: "width_m", l: "Width m" },
          { k: "share", l: "Share", f: (v) => pct(v) },
          { k: "pilgrims", l: "Pilgrims", f: (v) => n0(v) },
          { k: "vehicles", l: "Vehicles", f: (v) => n0(v) },
          { k: "bus", l: "Bus", f: (v) => n0(v) },
          { k: "car", l: "Car", f: (v) => n0(v) },
          { k: "two_wheeler", l: "2W", f: (v) => n0(v) },
          { k: "auto", l: "Auto", f: (v) => n0(v) },
          { k: "vehicles_per_lane_dir", l: "Veh/lane/dir", f: (v, r) => <b className={r.name === reg.max_load_per_lane ? "warn-text" : ""}>{n0(v)}</b> },
        ]}
      />
      {reg.rules?.length > 0 && (
        <ul className="small why">
          {reg.rules.map((x: string, i: number) => (
            <li key={i}>{x}</li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Overview() {
  const { overview } = usePoc();
  const set = useStore((s) => s.set);
  const sc = [
    { tab: "poc_m0" as Tab, code: "M0", t: "Baseline Snan day", d: "One clock for the whole chain NH → OP → shuttle → IP → holding → ghat: counts per node, time per leg, time to capacity, whether supply keeps pace; precinct crowd simulation at the peak hour." },
    { tab: "poc_m1" as Tab, code: "M1", t: "Flood + evacuation", d: "Rain + dam releases routed to the ghats; flood lines and stage-wise inundation per ghat level; latest safe evacuation trigger, phased corridors, crowd pressure, cascade back up the chain to regional spillover." },
    { tab: "poc_m2" as Tab, code: "M2", t: "Junction incident", d: "Stalled bus / accident at J1: queues and spillback by lane group, clearance ensemble, playbook (retime, close, divert, VMS, hold at OP, tow), alternate routes, and the IP surge after release." },
  ];
  return (
    <div>
      <Head code="POC" title="Corridor Digital Twin – proof of concept" sub="Mumbai NH approach to the ghats (SIM corridor). Three scenarios walked through the six stages; every input is in the Assumption Register." />
      <div className="sim-note">
        <b>SIM</b> All inputs are declared simulated values{overview?.overrides?.length ? ` + ${overview.overrides.length} issued override file(s) on the server` : ""}. Outputs are labelled SIM.
      </div>
      <div className="poc-scn">
        {sc.map((s) => (
          <button key={s.code} className="poc-scn-card" onClick={() => set({ tab: s.tab })}>
            <span className="uc-code">{s.code}</span> <b>{s.t}</b>
            <span className="small muted">{s.d}</span>
          </button>
        ))}
      </div>
      <Card title="Layered access chain" sub="No private vehicles or taxis OP → IP; inside IP only pedestrians, e-rickshaws / golf carts, emergency and authorised vehicles.">
        <ChainDiagram />
      </Card>
      <Card title="Six stages each scenario is walked through">
        <div className="stage-chips">
          {(overview?.stages ?? []).map((s: string, i: number) => (
            <span key={s} className="stage-chip">
              <span className="stage-n">{i + 1}</span>
              {s}
            </span>
          ))}
        </div>
      </Card>
      <Regional reg={overview?.regional} />
      <MapLayers />
    </div>
  );
}

// ======================================================================== M0
function M0() {
  const { res, body, set } = usePoc();
  const r = res.m0;
  const b = body.m0;
  const nowMin = Number(b.input?.now_min ?? overviewDefault("m0", "now_min") ?? 540);
  const [busClock, setBusClock] = useState("09:00");
  const sid = usePoc((s) => s.sid);
  useEffect(() => {
    if (!sid) return;
    poc.buses(sid, busClock).then((x) => set({ buses: x.buses })).catch(() => undefined);
  }, [sid, busClock]);
  const series = useMemo(
    () =>
      (r?.series ?? [])
        .filter((_: any, i: number) => i % 1 === 0)
        .map((s: any) => ({
          t: s.clock,
          op: Math.round(s.op_fill * 100),
          hold: Math.round(Math.max(...Object.values(s.holding_fill ?? { a: 0 }).map(Number)) * 100),
          ghat: Math.round(Math.max(...Object.values(s.ghat_fill ?? { a: 0 }).map(Number)) * 100),
          board: s.board_queue,
          er: s.erickshaw_queue,
          walk: s.walk_min,
          ...Object.fromEntries(Object.entries(s.channels_ph ?? {}).map(([k, v]) => [`ch_${k}`, v])),
          seats: s.seats_ph,
          demand: s.board_demand_ph,
        })),
    [r],
  );
  return (
    <div>
      <Head code="M0" title="Baseline Snan day – the whole chain on one clock" sub="Q1 how many at each node · Q2 how long each leg · Q3 time to capacity · Q4 is supply keeping pace." />
      <RunBar sc="m0">
        <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <label className="small">
            "Now" for Q1–Q4{" "}
            <input type="time" value={clock(nowMin)} step={600} onChange={(e) => {
              const [h, m] = e.target.value.split(":").map(Number);
              set({ body: { ...body, m0: { ...b, input: { ...b.input, now_min: h * 60 + m } } } });
            }} />
          </label>
        </div>
        <WhatIf sc="m0" filter={/^(demand|op|shuttle|ip|holding|ghats|regional)\./} />
      </RunBar>
      <ChainDiagram counts={r?.answers?.q1_counts} />
      {!r && <div className="empty">Run the scenario to see the day.</div>}
      {r && (
        <>
          <StageRail stages={r.stages} />
          <div className="kpis">
            <K label="OP fill peak" value={pct(r.kpis.op_fill_peak)} warn={r.kpis.op_fill_peak >= 0.9} />
            <K label="Holding fill peak" value={pct(r.kpis.holding_fill_peak)} warn={r.kpis.holding_fill_peak >= 0.9} />
            <K label="Ghat fill peak" value={pct(r.kpis.ghat_fill_peak)} warn={r.kpis.ghat_fill_peak >= 0.9} />
            <K label="Boarding queue peak" value={n0(r.kpis.board_queue_peak)} unit="persons" />
            <K label="NH queue peak" value={n0(r.kpis.nh_queue_peak)} unit="veh" warn={r.kpis.nh_queue_peak > 0} />
            <K label="Walk IP → holding" value={n1(r.kpis.walk_min_peak)} unit="min" />
          </div>
          <Card title={`Bottlenecks (decision: ${r.decision})`}>
            <Tbl
              rows={r.bottlenecks}
              hl={(x) => x.rank === 1}
              cols={[
                { k: "rank", l: "#" },
                { k: "name", l: "Node" },
                { k: "peak_ratio", l: "Peak load", f: (v) => <b className={v >= 0.9 ? "warn-text" : ""}>{pct(v)}</b> },
                { k: "peak_at", l: "At" },
                { k: "capacity", l: "Capacity" },
                { k: "time_to_capacity_min", l: "Full in", f: (v) => (v == null ? "–" : `${n0(v)} min`) },
              ]}
            />
          </Card>
          <Card title="Load through the day (%)">
            <ResponsiveContainer width="100%" height={180}>
              <LineChart data={series}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
                <XAxis dataKey="t" tick={{ fontSize: 10 }} interval={11} />
                <YAxis tick={{ fontSize: 10 }} domain={[0, 110]} />
                <Tooltip />
                <RLegend wrapperStyle={{ fontSize: 11 }} />
                <ReferenceLine y={90} stroke="#dc2626" strokeDasharray="4 4" />
                <ReferenceLine x={clock(nowMin)} stroke="#111" />
                <Line dataKey="op" name="Outer Parking" stroke={C[1]} dot={false} isAnimationActive={false} />
                <Line dataKey="hold" name="Holding (max)" stroke={C[3]} dot={false} isAnimationActive={false} />
                <Line dataKey="ghat" name="Ghat (max)" stroke={C[2]} dot={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </Card>
          <Card title="Arrivals by channel (persons/h) – slides' layered access">
            <ResponsiveContainer width="100%" height={180}>
              <ComposedChart data={series}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
                <XAxis dataKey="t" tick={{ fontSize: 10 }} interval={11} />
                <YAxis tick={{ fontSize: 10 }} />
                <Tooltip />
                <RLegend wrapperStyle={{ fontSize: 11 }} />
                {["road", "dropoff", "train", "local_walk", "sadhugram"].map((k, i) => (
                  <Area key={k} dataKey={`ch_${k}`} name={k} stackId="1" stroke={C[i]} fill={C[i]} fillOpacity={0.35} isAnimationActive={false} />
                ))}
              </ComposedChart>
            </ResponsiveContainer>
          </Card>
          <Card title="Shuttle supply vs boarding demand (persons/h) and queues">
            <ResponsiveContainer width="100%" height={180}>
              <ComposedChart data={series}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
                <XAxis dataKey="t" tick={{ fontSize: 10 }} interval={11} />
                <YAxis yAxisId="a" tick={{ fontSize: 10 }} />
                <YAxis yAxisId="b" orientation="right" tick={{ fontSize: 10 }} />
                <Tooltip />
                <RLegend wrapperStyle={{ fontSize: 11 }} />
                <Line yAxisId="a" dataKey="seats" name="seats/h" stroke={C[0]} dot={false} isAnimationActive={false} />
                <Line yAxisId="a" dataKey="demand" name="boarding demand/h" stroke={C[1]} dot={false} isAnimationActive={false} />
                <Area yAxisId="b" dataKey="board" name="boarding queue" stroke={C[4]} fill={C[4]} fillOpacity={0.15} isAnimationActive={false} />
                <Area yAxisId="b" dataKey="er" name="e-rickshaw queue" stroke={C[3]} fill={C[3]} fillOpacity={0.15} isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </Card>
          <div className="grid2">
            <Card title={`Q2 · time per leg at ${r.answers.now.clock}`}>
              <Tbl rows={r.answers.q2_legs} cols={[{ k: "leg", l: "Leg" }, { k: "min", l: "min", f: (v) => n1(v) }, { k: "queue", l: "Queue" }]} />
            </Card>
            <Card title="Q3 · time to capacity">
              <Tbl rows={r.answers.q3_time_to_capacity} cols={[{ k: "name", l: "Node" }, { k: "fill_now", l: "Now", f: (v) => pct(v) }, { k: "minutes", l: "Full in", f: (v) => (v == null ? "not today" : `${n0(v)} min`) }, { k: "at", l: "At" }]} />
            </Card>
          </div>
          <Card title="Q4 · is supply keeping pace?">
            <Tbl rows={r.answers.q4_keeping_pace} cols={[{ k: "interface", l: "Interface" }, { k: "supply_ph", l: "Supply/h", f: (v) => n0(v) }, { k: "demand_ph", l: "Demand/h", f: (v) => n0(v) }, { k: "ratio", l: "Ratio", f: (v) => n1(v, 2) }, { k: "ok", l: "OK", f: (v) => (v ? "✔" : <b className="warn-text">✖</b>) }]} />
          </Card>
          <Card title="Shuttles on the map" right={<input type="time" value={busClock} step={600} onChange={(e) => setBusClock(e.target.value)} />}>
            <div className="small muted">Bus positions on the OP → IP route at the chosen time (dark = carrying pilgrims).</div>
          </Card>
          <CrowdCard crowd={r.crowd} title="Precinct crowd simulation – peak hour (IP → holding → ghats)" mapKey="m0" />
          <DensityLegend />
          <Regional reg={r.regional} />
        </>
      )}
      <MapLayers />
    </div>
  );
}

function overviewDefault(sc: "m0" | "m1" | "m2", k: string) {
  return usePoc.getState().overview?.defaults?.[sc]?.[k];
}

// ======================================================================== M1
function M1() {
  const { res, body, set, overview } = usePoc();
  const r = res.m1;
  const b = body.m1;
  const d = overview?.defaults?.m1 ?? {};
  const inp = { ...d, ...(b.input ?? {}) };
  const setIn = (p: any) => set({ body: { ...usePoc.getState().body, m1: { ...b, input: { ...(b.input ?? {}), ...p } } } });
  const t0 = Number(inp.t0_clock_min ?? 420);
  const fc = r?.forecast;
  const lines = fc?.flood_lines ?? {};
  const series = useMemo(() => (fc?.series ?? []).map((s: any) => ({ ...s, t: clock(t0 + s.min) })), [fc]);
  const [sel, setSel] = useState<number | null>(null);
  const peakIdx = useMemo(() => series.reduce((bi: number, s: any, i: number) => (s.q > (series[bi]?.q ?? -1) ? i : bi), 0), [series]);
  const stIdx = Math.min(sel ?? peakIdx, Math.max(series.length - 1, 0));
  return (
    <div>
      <Head code="M1" title="Flood forecast → evacuation of the ghats" sub="Rain + dam releases routed to the ghats; flood lines; stage-wise inundation per ghat level; latest safe trigger; phased exits; cascade to the shuttles, OP and the NH." />
      <RunBar sc="m1">
        <div className="row" style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }} >
          <label className="small">Rain <input type="number" style={{ width: 60 }} value={inp.rain_mm} onChange={(e) => setIn({ rain_mm: Number(e.target.value) })} /> mm</label>
          <label className="small">over <input type="number" style={{ width: 45 }} value={inp.rain_h} onChange={(e) => setIn({ rain_h: Number(e.target.value) })} /> h</label>
          <label className="small">Forecast start <input type="time" value={clock(t0)} step={600} onChange={(e) => { const [h, m] = e.target.value.split(":").map(Number); setIn({ t0_clock_min: h * 60 + m }); }} /></label>
          <label className="small">
            <input type="checkbox" checked={!!b.use_live} onChange={(e) => set({ body: { ...usePoc.getState().body, m1: { ...b, use_live: e.target.checked } } })} /> use live ghat counts
          </label>
        </div>
        <Releases value={inp.releases ?? []} onChange={(v) => setIn({ releases: v })} />
        <div className="row small" style={{ gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          <span className="muted">Exit gates:</span>
          {(overview?.exits ?? []).map((e: any) => {
            const g = (inp.gates ?? {})[e.id] ?? 1;
            return (
              <label key={e.id} className="chip-in" title={`${e.width_m} m wide · serves ${[].concat(e.serves ?? []).join(", ")}`}>
                {e.name}{" "}
                <select value={g} onChange={(x) => setIn({ gates: { ...(inp.gates ?? {}), [e.id]: Number(x.target.value) } })}>
                  <option value={1}>open</option>
                  <option value={0.5}>metered 50%</option>
                  <option value={0}>closed</option>
                </select>
              </label>
            );
          })}
          <label className="chip-in" title="Leave empty for the latest safe trigger the model finds">
            Trigger at T+ <input type="number" style={{ width: 50 }} value={inp.trigger_min ?? ""} placeholder="auto" onChange={(x) => setIn({ trigger_min: x.target.value === "" ? null : Number(x.target.value) })} /> min
          </label>
        </div>
        <WhatIf sc="m1" filter={/^(flood|evacuation|ghats)\./} />
      </RunBar>
      {!r && <div className="empty">Run the scenario to see the forecast and the plan.</div>}
      {r && (
        <>
          <StageRail stages={r.stages} />
          <div className="kpis">
            <K label="Peak flow at ghats" value={n0(fc.q_peak)} unit={`m³/s (${n0(fc.q_peak_cusec)} cusec)`} warn />
            <K label="P90 peak" value={n0(fc.q_peak_p90)} unit="m³/s" />
            <K label="Latest safe trigger" value={r.kpis.latest_safe_trigger_min == null ? "now" : clock(t0 + r.kpis.latest_safe_trigger_min)} unit={`T+${n0(r.kpis.latest_safe_trigger_min)} min`} warn />
            <K label="First water (P10)" value={r.first_water_p10_min == null ? "–" : clock(t0 + r.first_water_p10_min)} />
            <K label="P90 clearance" value={n1(r.kpis.clear_p90_min)} unit="min" />
            <K label="All out before water" value={r.decision.all_out ? "yes" : "NO"} warn={!r.decision.all_out} good={r.decision.all_out} />
          </div>
          <Card title="Hydrograph at the ghats with flood lines" sub={`${fc.method} · ${fc.members}-member ensemble · dam peaks: ${Object.entries(fc.per_dam_peak ?? {}).map(([k, v]) => `${k} ${n0(v)}`).join(", ")} m³/s`}>
            <ResponsiveContainer width="100%" height={220}>
              <ComposedChart data={series}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
                <XAxis dataKey="t" tick={{ fontSize: 10 }} interval={5} />
                <YAxis yAxisId="q" tick={{ fontSize: 10 }} />
                <YAxis yAxisId="r" orientation="right" tick={{ fontSize: 10 }} reversed />
                <Tooltip />
                <RLegend wrapperStyle={{ fontSize: 11 }} />
                <Bar yAxisId="r" dataKey="rain_mm_h" name="rain mm/h" fill="#93c5fd" isAnimationActive={false} />
                <Line yAxisId="q" dataKey="q" name="flow at ghats m³/s" stroke={C[0]} strokeWidth={2} dot={false} isAnimationActive={false} />
                <Line yAxisId="q" dataKey="dam_at_gauge" name="dam release routed" stroke={C[1]} dot={false} isAnimationActive={false} />
                <Line yAxisId="q" dataKey="release" name="release at dam" stroke={C[6]} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
                {Object.entries(lines).map(([k, x]: any) => (
                  <ReferenceLine key={k} yAxisId="q" y={x.cumec} stroke={k.startsWith("blue") ? "#2563eb" : "#dc2626"} strokeDasharray={k.includes("breach") ? "2 4" : "6 3"} label={{ value: x.label, fontSize: 10, position: "insideTopLeft" }} />
                ))}
                {series[stIdx] && <ReferenceLine yAxisId="q" x={series[stIdx].t} stroke="#111" />}
              </ComposedChart>
            </ResponsiveContainer>
            <Tbl
              rows={Object.entries(lines).map(([k, x]: any) => ({ k, ...x }))}
              cols={[{ k: "label", l: "Flood line" }, { k: "cumec", l: "m³/s", f: (v) => n0(v) }, { k: "cusec", l: "cusec", f: (_, r) => n0(r.cumec * 35.3147) }, { k: "crossed_at_min", l: "Crossed at", f: (v) => (v == null ? "not crossed" : `${clock(t0 + v)} (T+${n0(v)})`) }]}
            />
          </Card>
          <Card title="Stage-wise inundation per ghat" sub="Flow at which each level goes under (inverse rating), and when the forecast reaches it (P10 / P50 / P90).">
            <input type="range" min={0} max={Math.max(series.length - 1, 0)} value={stIdx} onChange={(e) => setSel(Number(e.target.value))} style={{ width: "100%" }} />
            <div className="small">
              {series[stIdx]?.t} · flow {n0(series[stIdx]?.q)} m³/s ({n0((series[stIdx]?.q ?? 0) * 35.3147)} cusec)
            </div>
            <div className="grid2">
              {(fc.sequence ?? []).map((g: any) => (
                <GhatSection key={g.ghat} g={g} stage={series[stIdx]?.[`stage_${g.ghat}`]} elements={fc.elements.filter((e: any) => e.ghat === g.ghat)} t0={t0} />
              ))}
            </div>
          </Card>
          <Card title={`Evacuation plan – trigger ${clock(t0 + r.plan.trigger_min)} (T+${n0(r.plan.trigger_min)} min)`} sub="Deadline = first water (P10) − safety margin; clearance from exit capacity (specific flow × width) with a P90 band.">
            <Tbl
              rows={r.plan.rows}
              hl={(x) => !x.ok}
              cols={[
                { k: "element", l: "Level", f: (_, x) => `${x.ghat} · ${x.level}` },
                { k: "rl", l: "RL m" },
                { k: "persons", l: "Persons", f: (v) => n0(v) },
                { k: "water_p10_min", l: "Water P10", f: (v) => (v == null ? "dry" : clock(t0 + v)) },
                { k: "deadline_min", l: "Out by", f: (v) => (v == null ? "–" : clock(t0 + v)) },
                { k: "clear_p90_min", l: "Clear P90", f: (v) => (v == null ? "–" : clock(t0 + v)) },
                { k: "margin_min", l: "Margin", f: (v) => (v == null ? "–" : `${n1(v)} min`) },
                { k: "ok", l: "OK", f: (v) => (v ? "✔" : <b className="warn-text">✖</b>) },
              ]}
            />
            <div className="small" style={{ marginTop: 6 }}>
              <b>Exit pressure</b> (ρ·Var(v), crowd-crush indicator):
            </div>
            <Tbl rows={r.plan.pressure} hl={(x) => x.risk} cols={[{ k: "name", l: "Exit" }, { k: "width_m", l: "Width m" }, { k: "peak_queue", l: "Peak queue", f: (v) => n0(v) }, { k: "density", l: "p/m²", f: (v) => n1(v, 2) }, { k: "pressure", l: "Pressure", f: (v) => n1(v, 4) }, { k: "risk", l: "Risk", f: (v) => (v ? <b className="warn-text">yes</b> : "no") }]} />
            <div className="small" style={{ marginTop: 6 }}>
              <b>Corridor phasing</b> (10-min steps):
            </div>
            <Tbl
              rows={r.plan.phases.slice(0, 8)}
              cols={[{ k: "from_min", l: "From", f: (v) => clock(t0 + r.plan.trigger_min + v) }, { k: "corridors", l: "Corridor use", f: (v) => Object.entries(v).map(([c, u]) => `${c}: ${u}`).join(" · ") }]}
            />
          </Card>
          <Card title="Cascade: ghat closure → IP → shuttles → OP → NH → regional" sub="The chain is re-run with the plan's controls (stop releases, halt inbound shuttles, hold at OP, VMS diversion).">
            <Tbl rows={r.cascade.actions} cols={[{ k: "clock", l: "At" }, { k: "action", l: "Action" }, { k: "agency", l: "Agency" }, { k: "why", l: "Why" }]} />
            <CascadeChart r={r} />
          </Card>
          <Card title="Calibration on an observed event (SIM)" sub={`NSE ${n1(r.calibration.nse, 3)} · peak error ${n1(r.calibration.peak_error_pct)}% · timing error ${n0(r.calibration.timing_error_min)} min`}>
            <ResponsiveContainer width="100%" height={150}>
              <LineChart data={r.calibration.series}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
                <XAxis dataKey="min" tick={{ fontSize: 10 }} />
                <YAxis tick={{ fontSize: 10 }} />
                <Tooltip />
                <RLegend wrapperStyle={{ fontSize: 11 }} />
                <Line dataKey="obs" name="observed" stroke="#111" dot={false} isAnimationActive={false} />
                <Line dataKey="model" name="model" stroke={C[0]} dot={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </Card>
          {r.crowd && (
            <CrowdCard crowd={r.crowd} title="Precinct evacuation – crowd simulation check" mapKey="m1">
              {r.crowd.compare && (
                <div className={`sim-note ${r.crowd.compare.margin_after_crowd_sim_min < 0 ? "warn" : ""}`}>
                  Simulated clearance <b>{n1(r.crowd.compare.simulated_clearance_min)} min</b> vs analytic P90 {n1(r.crowd.compare.analytic_p90_min_from_trigger)} min → margin {n1(r.crowd.compare.margin_after_crowd_sim_min)} min. <b>{r.crowd.compare.advice}</b>
                </div>
              )}
            </CrowdCard>
          )}
          <DensityLegend />
        </>
      )}
      <MapLayers />
    </div>
  );
}

function Releases({ value, onChange }: { value: any[]; onChange: (v: any[]) => void }) {
  return (
    <div className="row small" style={{ gap: 6, flexWrap: "wrap", alignItems: "center" }}>
      <span className="muted">Dam releases:</span>
      {value.map((x, i) => (
        <span key={i} className="chip-in">
          T+<input type="number" style={{ width: 50 }} value={x.at_min} onChange={(e) => onChange(value.map((y, j) => (j === i ? { ...y, at_min: Number(e.target.value) } : y)))} /> min{" "}
          <input type="number" style={{ width: 65 }} value={x.cumec} onChange={(e) => onChange(value.map((y, j) => (j === i ? { ...y, cumec: Number(e.target.value) } : y)))} /> m³/s{" "}
          <select value={x.dam ?? ""} onChange={(e) => onChange(value.map((y, j) => (j === i ? { ...y, dam: e.target.value || undefined } : y)))}>
            <option value="">main dam</option>
            <option value="dam_up2">upstream dam 2</option>
          </select>
          <a href="#" onClick={(e) => (e.preventDefault(), onChange(value.filter((_, j) => j !== i)))}>×</a>
        </span>
      ))}
      <button className="secondary small" onClick={() => onChange([...value, { at_min: 60, cumec: 500 }])}>
        + release
      </button>
    </div>
  );
}

/** Ghat cross-section: levels (RL) as steps with the water stage at the selected time. */
function GhatSection({ g, stage, elements, t0 }: { g: any; stage: number | undefined; elements: any[]; t0: number }) {
  const seq = g.sequence ?? [];
  if (!seq.length) return null;
  const lo = seq[0].rl - 1.5;
  const hi = seq[seq.length - 1].rl + 1.5;
  const H = 170;
  const W = 300;
  const y = (rl: number) => H - ((rl - lo) / (hi - lo)) * H;
  const step = W / (seq.length + 1);
  const ws = stage ?? lo;
  return (
    <div>
      <b className="small">{g.name}</b>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" style={{ background: "#f8fafc", border: "1px solid var(--line)", borderRadius: 6 }}>
        <rect x={0} y={y(ws)} width={W} height={H - y(ws)} fill="rgba(37,99,235,0.35)" />
        <polygon
          fill="#d6c7a1"
          stroke="#8b7355"
          points={[`0,${H}`, `0,${y(lo + 0.5)}`, ...seq.flatMap((e: any, i: number) => [`${step * (i + 0.5)},${y(i === 0 ? lo + 0.5 : seq[i - 1].rl)}`, `${step * (i + 0.5)},${y(e.rl)}`]), `${W},${y(seq[seq.length - 1].rl)}`, `${W},${H}`].join(" ")}
        />
        {seq.map((e: any, i: number) => {
          const under = ws >= e.rl;
          return (
            <text key={e.key} x={step * (i + 0.5) + 3} y={y(e.rl) - 3} fontSize={9} fill={under ? "#b91c1c" : "#334155"} fontWeight={under ? 700 : 400}>
              {e.element.split(" ")[0]} {e.rl}
            </text>
          );
        })}
        <text x={W - 4} y={Math.max(y(ws) - 3, 10)} fontSize={10} textAnchor="end" fill="#1d4ed8">
          water {n1(ws, 2)} m
        </text>
      </svg>
      <Tbl
        rows={seq.map((e: any) => ({ ...e, ...(elements.find((x) => x.key === e.key) ?? {}) }))}
        cols={[
          { k: "element", l: "Level" },
          { k: "rl", l: "RL" },
          { k: "q_cumec", l: "Under at m³/s", f: (v) => n0(v) },
          { k: "q_cusec", l: "cusec", f: (v) => n0(v) },
          { k: "t_p10_min", l: "P10", f: (v) => (v == null ? "–" : clock(t0 + v)) },
          { k: "t_p50_min", l: "P50", f: (v) => (v == null ? "–" : clock(t0 + v)) },
          { k: "p_flood", l: "P(flood)", f: (v) => pct(v) },
          { k: "depth_peak_m", l: "Depth m", f: (v) => n1(v, 2) },
        ]}
      />
    </div>
  );
}

function CascadeChart({ r }: { r: any }) {
  const rows = (r.cascade.with_plan ?? []).map((w: any, i: number) => {
    const b = r.cascade.baseline?.[i] ?? {};
    return { t: w.clock, op: Math.round(w.op_fill * 100), op_b: Math.round((b.op_fill ?? 0) * 100), nh: w.nh_queue_km, nh_b: b.nh_queue_km, hold: w.holding, hold_b: b.holding };
  });
  return (
    <ResponsiveContainer width="100%" height={190}>
      <ComposedChart data={rows}>
        <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
        <XAxis dataKey="t" tick={{ fontSize: 10 }} interval={7} />
        <YAxis yAxisId="a" tick={{ fontSize: 10 }} />
        <YAxis yAxisId="b" orientation="right" tick={{ fontSize: 10 }} />
        <Tooltip />
        <RLegend wrapperStyle={{ fontSize: 11 }} />
        <Line yAxisId="a" dataKey="op" name="OP fill % (plan)" stroke={C[1]} dot={false} isAnimationActive={false} />
        <Line yAxisId="a" dataKey="op_b" name="OP fill % (no plan)" stroke={C[1]} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
        <Line yAxisId="b" dataKey="nh" name="NH queue km (plan)" stroke={C[4]} dot={false} isAnimationActive={false} />
        <Line yAxisId="b" dataKey="nh_b" name="NH queue km (no plan)" stroke={C[4]} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}

// ======================================================================== M2
function M2() {
  const { res, body, set, overview, hotspotsOf } = usePoc();
  const r = res.m2;
  const b = body.m2;
  const d = overview?.defaults?.m2 ?? {};
  const inp = { ...d, ...(b.input ?? {}) };
  const setIn = (p: any) => set({ body: { ...usePoc.getState().body, m2: { ...b, input: { ...(b.input ?? {}), ...p } } } });
  const arms: any[] = overview?.junction?.arms ?? [];
  const pb = r?.playbook;
  const t0 = Number(r?.input?.start_clock_min ?? inp.start_clock_min ?? 600);
  const q = useMemo(() => {
    if (!pb) return [];
    const a = pb.no_action.series;
    const w = pb.with_plan.series;
    const n = Math.max(a.length, w.length);
    const arm = r.input.arm;
    const out = [];
    for (let i = 0; i < n; i += 2) out.push({ t: clock(t0 + (a[i] ?? w[i]).min), none: a[i]?.length_m?.[arm], plan: w[i]?.length_m?.[arm], held: w[i]?.held_at_op });
    return out;
  }, [pb]);
  const link = arms.find((a) => a.id === r?.input?.arm)?.link_m;
  return (
    <div>
      <Head code="M2" title="Junction incident at J1 – queues, playbook, rerouting" sub="Stalled bus or accident on an approach: lane-group queueing at 10 s, clearance ensemble, playbook steps and the effect back on the shuttle chain and the IP." />
      <RunBar sc="m2">
        <div className="row" style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <label className="small">Arm <select value={inp.arm} onChange={(e) => setIn({ arm: e.target.value })}>{arms.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
          <label className="small">Lanes blocked <input type="number" min={1} max={3} style={{ width: 45 }} value={inp.lanes_blocked} onChange={(e) => setIn({ lanes_blocked: Number(e.target.value) })} /></label>
          <label className="small">Kind <select value={inp.kind} onChange={(e) => setIn({ kind: e.target.value })}><option value="breakdown">stalled bus / breakdown</option><option value="accident">accident</option></select></label>
          <label className="small">Where <select value={inp.location} onChange={(e) => setIn({ location: e.target.value })}><option value="approach">on the approach</option><option value="exit">on the exit side</option></select></label>
          <label className="small">At <input type="time" step={600} value={clock(Number(inp.start_clock_min ?? 600))} onChange={(e) => { const [h, m] = e.target.value.split(":").map(Number); setIn({ start_clock_min: h * 60 + m }); }} /></label>
          <label className="small">Alternate <select value={inp.alt ?? ""} onChange={(e) => setIn({ alt: e.target.value || null })}><option value="">best (auto)</option>{(overview?.alternates ?? []).map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
        </div>
        <div className="row small" style={{ gap: 8, flexWrap: "wrap" }}>
          <span className="muted">Playbook:</span>
          {(overview?.playbook ?? []).map((p: any) => {
            const acts: string[] | null = inp.actions;
            const on = !acts || acts.includes(p.id);
            return (
              <label key={p.id} title={`${p.agency} · +${p.delay_min} min · ${p.effect}`}>
                <input type="checkbox" checked={on} onChange={(e) => {
                  const all = (overview?.playbook ?? []).map((x: any) => x.id);
                  const cur = acts ?? all;
                  setIn({ actions: e.target.checked ? [...cur, p.id] : cur.filter((x: string) => x !== p.id) });
                }} /> {p.label.split(";")[0]}
              </label>
            );
          })}
        </div>
        <WhatIf sc="m2" filter={/^(junction|release)\./} />
      </RunBar>
      {!r && <div className="empty">Run the scenario to see the incident.</div>}
      {r && (
        <>
          <StageRail stages={r.stages} />
          <div className="kpis">
            <K label="Max queue, no action" value={n0(r.kpis.max_queue_m)} unit="m" warn={link && r.kpis.max_queue_m >= link} />
            <K label="Max queue, with plan" value={n0(r.kpis.plan_max_queue_m)} unit="m" good />
            <K label="Delay, no action" value={n0(r.kpis.delay_pcu_h)} unit="pcu·h" />
            <K label="Delay, with plan" value={n0(r.kpis.plan_delay_pcu_h)} unit="pcu·h" good />
            <K label="P(spill to J2), no action" value={pct(pb.ensemble_no_action.p_spill_upstream)} warn={pb.ensemble_no_action.p_spill_upstream > 0.1} />
            <K label="P(spill to OP exit), no action" value={pct(pb.ensemble_no_action.p_spill_op_exit)} warn={pb.ensemble_no_action.p_spill_op_exit > 0.1} />
          </div>
          <Card title={`Queue on arm ${r.input.arm} (m)`} sub={`Incident clears at P50 ${n0(pb.ensemble_no_action.clearance_min.p50)} min (P10 ${n0(pb.ensemble_no_action.clearance_min.p10)} – P90 ${n0(pb.ensemble_no_action.clearance_min.p90)}), ${pb.ensemble_no_action.n}-member Monte-Carlo.`}>
            <ResponsiveContainer width="100%" height={200}>
              <ComposedChart data={q}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
                <XAxis dataKey="t" tick={{ fontSize: 10 }} interval={11} />
                <YAxis tick={{ fontSize: 10 }} />
                <Tooltip />
                <RLegend wrapperStyle={{ fontSize: 11 }} />
                {link && <ReferenceLine y={link} stroke="#dc2626" strokeDasharray="5 3" label={{ value: "upstream junction", fontSize: 10, position: "insideTopLeft" }} />}
                <Area dataKey="none" name="no action" stroke={C[4]} fill={C[4]} fillOpacity={0.15} isAnimationActive={false} />
                <Line dataKey="plan" name="with plan" stroke={C[2]} strokeWidth={2} dot={false} isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </Card>
          <Card title="Playbook – cumulative effect of each step">
            <Tbl
              rows={pb.steps}
              cols={[
                { k: "start_min", l: "T+", f: (v) => `${n0(v)} min` },
                { k: "label", l: "Step" },
                { k: "agency", l: "Agency" },
                { k: "max_queue_m", l: "Max queue m", f: (v) => n0(v) },
                { k: "delay_pcu_h", l: "Delay pcu·h", f: (v) => n0(v) },
                { k: "gain_pcu_h", l: "Gain", f: (v) => n0(v) },
                { k: "spill_upstream_min", l: "Spill J2", f: (v) => (v == null ? "no" : `T+${n0(v)}`) },
              ]}
            />
            <div className="small muted">
              Signal timing before: cycle {n0(pb.no_action.base_cycle_s)} s, greens {Object.entries(pb.no_action.base_greens).map(([k, v]) => `${k} ${n0(v)} s`).join(" · ")}.
            </div>
          </Card>
          <Card title="Alternate routes (BPR)">
            <Tbl rows={pb.alternates} cols={[{ k: "name", l: "Route" }, { k: "extra_km", l: "+km" }, { k: "vc_before", l: "v/c before", f: (v) => n1(v, 2) }, { k: "vc_after", l: "v/c after", f: (v) => n1(v, 2) }, { k: "extra_min", l: "+min", f: (v) => n1(v) }, { k: "junctions_after", l: "Junctions after", f: (v) => (v ? Object.entries(v).map(([k, x]) => `${k} ${n1(x, 2)}`).join(" ") : "–") }]} />
          </Card>
          <Card title="Knock-on on the shuttle chain" sub="Buses held at J1 → boarding queue at OP → NH queue, with and without the plan.">
            <div className="kpis">
              <K label="Extra boarding queue, no action" value={n0(r.chain_effect.no_action.max_extra_board_queue)} />
              <K label="… with plan" value={n0(r.chain_effect.with_plan.max_extra_board_queue)} good />
              <K label="Buses held, no action" value={n0(r.chain_effect.no_action.max_buses_held)} />
              <K label="… with plan" value={n0(r.chain_effect.with_plan.max_buses_held)} />
            </div>
            <ResponsiveContainer width="100%" height={160}>
              <LineChart data={r.chain_effect.no_action.series.map((s: any, i: number) => ({ t: s.clock, none: s.board_queue, plan: r.chain_effect.with_plan.series[i]?.board_queue, base: s.board_queue_base }))}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
                <XAxis dataKey="t" tick={{ fontSize: 10 }} interval={7} />
                <YAxis tick={{ fontSize: 10 }} />
                <Tooltip />
                <RLegend wrapperStyle={{ fontSize: 11 }} />
                <Line dataKey="base" name="normal day" stroke="#94a3b8" dot={false} isAnimationActive={false} />
                <Line dataKey="none" name="no action" stroke={C[4]} dot={false} isAnimationActive={false} />
                <Line dataKey="plan" name="with plan" stroke={C[2]} dot={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </Card>
          {r.crowd && (
            <>
              <div className="seg" style={{ margin: "6px 0" }}>
                <button className={hotspotsOf === "m2:no_action" ? "active" : ""} onClick={() => set({ hotspotsOf: "m2:no_action" })}>IP surge – no action</button>
                <button className={hotspotsOf === "m2:with_plan" ? "active" : ""} onClick={() => set({ hotspotsOf: "m2:with_plan" })}>IP surge – phased release</button>
              </div>
              <CrowdCard crowd={r.crowd.no_action} title={`IP surge, no action: ${r.crowd.no_action?.surge?.buses_released ?? "–"} buses over ${r.crowd.no_action?.surge?.release_over_min ?? "–"} min`} mapKey="m2:no_action" />
              <CrowdCard crowd={r.crowd.with_plan} title={`IP surge, phased release over ${r.crowd.with_plan?.surge?.release_over_min ?? "–"} min`} mapKey="m2:with_plan" />
              <DensityLegend />
            </>
          )}
        </>
      )}
      <MapLayers />
    </div>
  );
}
