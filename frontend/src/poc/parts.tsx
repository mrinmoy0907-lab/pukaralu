/** Shared pieces of the POC consoles: site guard, six-stage rail, run bar, what-if editor, crowd-simulation card. */
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useStore } from "../store";
import { poc, type Scn } from "./api";
import { densColor } from "./olPoc";
import { usePoc } from "./store";

export const n0 = (x: any) => (x === null || x === undefined || Number.isNaN(x) ? "–" : Math.round(Number(x)).toLocaleString("en-IN"));
export const n1 = (x: any, d = 1) => (x === null || x === undefined || Number.isNaN(x) ? "–" : Number(x).toFixed(d));
export const pct = (x: any) => (x === null || x === undefined ? "–" : `${Math.round(Number(x) * 100)}%`);
export const clock = (m: number) => {
  const t = ((Math.round(m) % 1440) + 1440) % 1440;
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
};

/** Makes sure the POC corridor site is open; the POC pages only make sense on it. */
export function usePocSite(): { sid: number | null; ok: boolean; error: string | null } {
  const { site, sites, selectSite } = useStore();
  const { load, overview, error, sid } = usePoc();
  const [tried, setTried] = useState(false);
  useEffect(() => {
    if (site) load(site.id);
  }, [site?.id]);
  useEffect(() => {
    // the open site has no POC configuration: switch once to the POC corridor site
    if (error && !tried && site) {
      const target = sites.find((s) => /poc corridor/i.test(s.name) && s.id !== site.id);
      setTried(true);
      if (target) selectSite(target.id);
    }
  }, [error, tried, site?.id]);
  useEffect(() => {
    if (useStore.getState().view !== "2d") useStore.getState().set({ view: "2d" });
  }, []);
  return { sid, ok: !!overview && sid === site?.id, error };
}

export function PocGuard({ children }: { children: ReactNode }) {
  const { ok, error } = usePocSite();
  if (ok) return <>{children}</>;
  return <div className="muted" style={{ padding: 12 }}>{error ? `This site has no POC corridor configuration (${error}). Pick "SIM Nashik POC corridor" in the site selector.` : "Loading the POC corridor…"}</div>;
}

export function Head({ code, title, sub, right }: { code: string; title: string; sub?: string; right?: ReactNode }) {
  return (
    <div className="ops-head">
      <div className="row spread">
        <h2 className="page-title">
          <span className="uc-code">{code}</span> {title}
        </h2>
        {right}
      </div>
      {sub && <div className="muted small">{sub}</div>}
    </div>
  );
}

export function Card({ title, right, children, sub }: { title: ReactNode; right?: ReactNode; children: ReactNode; sub?: ReactNode }) {
  return (
    <div className="card poc-card">
      <div className="card-head">
        <b>{title}</b>
        {right}
      </div>
      {sub && <div className="muted small" style={{ marginBottom: 6 }}>{sub}</div>}
      {children}
    </div>
  );
}

export function K({ label, value, unit, warn, good, title }: { label: string; value: ReactNode; unit?: string; warn?: boolean; good?: boolean; title?: string }) {
  return (
    <div className={`kpi ${warn ? "warn" : ""} ${good ? "good" : ""}`} title={title}>
      <div className="kpi-v">
        {value}
        {unit && <small> {unit}</small>}
      </div>
      <div className="kpi-l">{label}</div>
    </div>
  );
}

const STAGE_HELP: Record<string, string> = {
  DETECT: "What the sensors and feeds see",
  CONNECT: "Feeds fused on one clock and one network",
  FORESEE: "What happens next if nobody acts",
  "AI ENGINE": "Models that turn the forecast into a decision",
  ENABLE: "The recommended plan, with timings and agencies",
  ACT: "Alerts and orders issued into the command workflow",
};

/** Six-stage walkthrough rail (DETECT → CONNECT → FORESEE → AI ENGINE → ENABLE → ACT). */
export function StageRail({ stages }: { stages: any[] | undefined }) {
  const [open, setOpen] = useState<string | null>("DETECT");
  if (!stages?.length) return null;
  const st = stages.find((s) => s.stage === open);
  return (
    <div className="stage-rail">
      <div className="stage-chips">
        {stages.map((s, i) => (
          <button key={s.stage} className={`stage-chip ${open === s.stage ? "active" : ""}`} onClick={() => setOpen(open === s.stage ? null : s.stage)} title={STAGE_HELP[s.stage]}>
            <span className="stage-n">{i + 1}</span>
            {s.stage}
          </button>
        ))}
      </div>
      {st && (
        <div className="stage-body">
          <div>
            <b>{st.stage}</b> <span className="muted">– {st.what}</span>
          </div>
          {st.inputs?.length > 0 && (
            <div className="small" style={{ marginTop: 4 }}>
              <span className="muted">Inputs:</span>{" "}
              {st.inputs.map((x: any, i: number) => (
                <span key={i} className="chip-in">
                  {typeof x === "string" ? x : x.name ?? x.key ?? JSON.stringify(x)}
                </span>
              ))}
            </div>
          )}
          <KV obj={st.result} />
        </div>
      )}
    </div>
  );
}

const label = (k: string) => k.replace(/_/g, " ").replace(/\bpcu h\b/, "pcu·h").replace(/\bmin\b/, "(min)");

/** Generic key/value view for a stage result (nested one level). */
export function KV({ obj }: { obj: any }) {
  if (obj === null || obj === undefined) return null;
  if (typeof obj !== "object") return <div className="small">{String(obj)}</div>;
  if (Array.isArray(obj))
    return (
      <ul className="small kv-list">
        {obj.slice(0, 12).map((x, i) => (
          <li key={i}>{typeof x === "object" ? Object.values(x).filter((v) => typeof v !== "object").join(" · ") : String(x)}</li>
        ))}
      </ul>
    );
  return (
    <table className="tbl kv">
      <tbody>
        {Object.entries(obj).map(([k, v]) => (
          <tr key={k}>
            <td className="muted">{label(k)}</td>
            <td>{fmtVal(v)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function fmtVal(v: any): ReactNode {
  if (v === null || v === undefined) return "–";
  if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString("en-IN") : v.toFixed(2);
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (Array.isArray(v)) return v.map((x) => (typeof x === "object" ? Object.values(x).filter((y) => typeof y !== "object").join(" ") : String(x))).join("; ");
  if (typeof v === "object")
    return Object.entries(v)
      .map(([k, x]) => `${k}: ${typeof x === "number" ? (Number.isInteger(x) ? x.toLocaleString("en-IN") : (x as number).toFixed(2)) : typeof x === "object" ? JSON.stringify(x) : x}`)
      .join(" · ");
  return String(v);
}

/** Run / ACT bar with the crowd-simulation engine choice. */
export function RunBar({ sc, children }: { sc: Scn; children?: ReactNode }) {
  const { run, busy, body, set, res, sid } = usePoc();
  const toast = useStore((s) => s.toast);
  const b = body[sc];
  const r = res[sc];
  const patch = (p: any) => set({ body: { ...usePoc.getState().body, [sc]: { ...b, ...p } } });
  async function act() {
    if (!sid) return;
    try {
      const out = await poc.act(sid, sc, b);
      if (out.raised?.length) {
        toast("success", `Raised ${out.raised.length} alert(s) with timed actions in Alerts & SOP`);
        useStore.getState().set({ tab: "alerts" });
      } else toast("info", out.note ?? "Nothing to raise for this result");
    } catch (e) {
      useStore.getState().fail(e, "ACT");
    }
  }
  return (
    <div className="run-bar">
      {children}
      <div className="row" style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <label className="small">
          <input type="checkbox" checked={b.crowd !== false} onChange={(e) => patch({ crowd: e.target.checked })} /> precinct crowd simulation
        </label>
        <select className="small" value={b.crowd_engine ?? "macro_ctm"} onChange={(e) => patch({ crowd_engine: e.target.value })} disabled={b.crowd === false} title="Crowd-simulation engine">
          <option value="macro_ctm">Macroscopic CTM (fast)</option>
          <option value="jupedsim">JuPedSim agents (if installed)</option>
        </select>
        <button onClick={() => run(sc)} disabled={busy !== null}>
          {busy === sc ? "Running…" : r ? "Re-run" : "Run scenario"}
        </button>
        <button className="secondary" onClick={act} disabled={!r || busy !== null} title="Raise the scenario's alert with its timed actions in the live twin (operator approves as usual)">
          ACT → Alerts & SOP
        </button>
        {r && <span className="pill sim">{r.tag}</span>}
      </div>
    </div>
  );
}

/** What-if editor over the Assumption Register: any numeric register value can be overridden for the next run. */
export function WhatIf({ sc, filter }: { sc: Scn; filter?: RegExp }) {
  const { overview, body, set } = usePoc();
  const wi: Record<string, any> = body[sc].whatif ?? {};
  const rows = useMemo(() => (overview?.assumptions ?? []).filter((a: any) => typeof a.value === "number" && (!filter || filter.test(a.path))), [overview, filter]);
  const [path, setPath] = useState("");
  const cur = rows.find((a: any) => a.path === path);
  const [val, setVal] = useState<string>("");
  const put = (w: Record<string, any>) => set({ body: { ...usePoc.getState().body, [sc]: { ...body[sc], whatif: w } } });
  return (
    <div className="whatif">
      <div className="row" style={{ gap: 6, flexWrap: "wrap", alignItems: "center" }}>
        <span className="small muted">What-if:</span>
        <select value={path} onChange={(e) => (setPath(e.target.value), setVal(String(rows.find((a: any) => a.path === e.target.value)?.value ?? "")))} style={{ maxWidth: 260 }}>
          <option value="">register value…</option>
          {rows.map((a: any) => (
            <option key={a.path} value={a.path}>
              {a.path} ({a.value} {a.unit})
            </option>
          ))}
        </select>
        <input style={{ width: 90 }} value={val} onChange={(e) => setVal(e.target.value)} placeholder={cur ? String(cur.value) : "value"} />
        <button className="secondary small" disabled={!path || val === "" || Number.isNaN(Number(val))} onClick={() => put({ ...wi, [path]: Number(val) })}>
          Set
        </button>
      </div>
      {Object.keys(wi).length > 0 && (
        <div className="chips" style={{ marginTop: 4 }}>
          {Object.entries(wi).map(([k, v]) => (
            <span key={k} className="chip-in">
              {k} = <b>{String(v)}</b>{" "}
              <a href="#" onClick={(e) => (e.preventDefault(), put(Object.fromEntries(Object.entries(wi).filter(([x]) => x !== k))))}>
                ×
              </a>
            </span>
          ))}
        </div>
      )}
      {cur && <div className="small muted">{cur.justification} · source: {cur.source}</div>}
    </div>
  );
}

/** Precinct crowd-simulation result (CTM / JuPedSim) for one scenario. */
export function CrowdCard({ crowd, title, mapKey, children }: { crowd: any; title: string; mapKey?: string; children?: ReactNode }) {
  const { hotspotsOf, set } = usePoc();
  if (!crowd) return null;
  if (crowd.error) return <Card title={title}>{crowd.error}</Card>;
  const s = crowd.summary ?? {};
  const zones = [...(crowd.zones ?? [])].sort((a, b) => b.max_density_ppm2 - a.max_density_ppm2).slice(0, 8);
  return (
    <Card
      title={title}
      right={
        mapKey && (
          <button className={`secondary small ${hotspotsOf === mapKey ? "active" : ""}`} onClick={() => set({ hotspotsOf: mapKey, fitReq: { what: "precinct", ts: Date.now() } })}>
            {hotspotsOf === mapKey ? "On the map" : "Show on map"}
          </button>
        )
      }
      sub={
        <>
          {crowd.engine} · <b>{crowd.label}</b>
          {crowd.at ? ` · peak at ${crowd.at}` : ""} {crowd.purpose ? `· ${crowd.purpose}` : ""}
        </>
      }
    >
      <div className="kpis">
        <K label="Max density" value={n1(s.max_density_ppm2, 2)} unit="p/m²" warn={s.max_density_ppm2 > (s.density_limit_ppm2 ?? 2)} title={`at ${s.max_zone ?? "–"}`} />
        <K label="Peak in precinct" value={n0(s.peak_population_in_site)} unit="persons" />
        <K label="Time above limit" value={n0(s.time_above_threshold_s)} unit="s" warn={s.time_above_threshold_s > 0} />
        <K label="Avg wait at entries" value={n0(s.avg_wait_s)} unit="s" warn={s.avg_wait_s > 120} />
        {s.clearance_time_s != null && <K label="Clearance (sim)" value={n1(s.clearance_time_s / 60)} unit="min" />}
      </div>
      {children}
      <table className="tbl small">
        <thead>
          <tr>
            <th>Zone (densest first)</th>
            <th>Max p/m²</th>
            <th>Mean</th>
            <th>Above limit</th>
          </tr>
        </thead>
        <tbody>
          {zones.map((z: any) => (
            <tr key={z.zone_id}>
              <td>
                <span className="swatch" style={{ background: densColor(z.max_density_ppm2) }} /> {z.name}
              </td>
              <td>{n1(z.max_density_ppm2, 2)}</td>
              <td>{n1(z.mean_density_ppm2, 2)}</td>
              <td>{z.time_above_limit_s ? `${n0(z.time_above_limit_s)} s` : "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {crowd.corridor_flows?.some((c: any) => c.counterflow) && (
        <div className="small warn-text">Counter-flow on: {crowd.corridor_flows.filter((c: any) => c.counterflow).map((c: any) => c.name).join(", ")}</div>
      )}
      {crowd.interventions?.length > 0 && (
        <ul className="small why">
          {crowd.interventions.map((x: string, i: number) => (
            <li key={i}>{x}</li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function DensityLegend() {
  return (
    <div className="small row" style={{ gap: 8, flexWrap: "wrap" }}>
      {[
        [0, "<0.5"],
        [0.5, "0.5–1"],
        [1, "1–2"],
        [2, "2–3"],
        [3, "3–4"],
        [4, "≥4 p/m²"],
      ].map(([d, l]) => (
        <span key={String(l)}>
          <span className="swatch" style={{ background: densColor(Number(d)) }} /> {l}
        </span>
      ))}
    </div>
  );
}

export function Tbl({ cols, rows, hl }: { cols: { k: string; l: string; f?: (v: any, r: any) => ReactNode }[]; rows: any[]; hl?: (r: any) => boolean }) {
  return (
    <div className="tbl-wrap">
      <table className="tbl small">
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c.k}>{c.l}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className={hl?.(r) ? "sel-row" : ""}>
              {cols.map((c) => (
                <td key={c.k}>{c.f ? c.f(r[c.k], r) : fmtVal(r[c.k])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
