/** POC evidence: downloads, Assumption Register, synthetic feed register, sensitivity (tornado + action flips),
 * VA accuracy against hand counts (day / night, before / after the low-light fix), camera health, vehicle counts. */
import { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis, Line, LineChart } from "recharts";
import { useStore } from "../store";
import { poc, type Scn } from "./api";
import { Card, Head, K, n0, n1, Tbl } from "./parts";
import { usePoc } from "./store";

export default function PocEvidence() {
  const sid = usePoc((s) => s.sid)!;
  return (
    <div>
      <Head code="REG" title="Registers, sensitivity and evidence" sub="Everything the walkthrough relies on: input assumptions with sources, the synthetic feeds, how sensitive each decision is, and how accurate the camera counts are." />
      <Downloads sid={sid} />
      <Sensitivity sid={sid} />
      <Accuracy sid={sid} />
      <Feeds sid={sid} />
      <Register />
    </div>
  );
}

function Downloads({ sid }: { sid: number }) {
  const files = [
    ["walkthrough.pdf", "Walkthrough note (M0/M1/M2 × six stages)"],
    ["registers.xlsx", "Registers workbook (assumptions, feeds, sensitivity, accuracy)"],
    ["model-card.pdf", "Model card (methods, inputs, limits, calibration)"],
    ["circulation.pdf", "Circulation map (baseline day)"],
    ["circulation.geojson", "Circulation map (GeoJSON)"],
  ];
  return (
    <Card title="Deliverables (generated from the current inputs, SIM-labelled)">
      <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
        {files.map(([f, l]) => (
          <a key={f} className="btn-link" href={poc.url(sid, f)} download>
            ⬇ {l}
          </a>
        ))}
      </div>
    </Card>
  );
}

function Sensitivity({ sid }: { sid: number }) {
  const { overview } = usePoc();
  const [sc, setSc] = useState<Scn>("m1");
  const [kpi, setKpi] = useState<string>("");
  const [res, setRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  async function go() {
    setBusy(true);
    try {
      setRes(await poc.sensitivity(sid, { scenario: sc, kpi: kpi || undefined, limit: 12 }));
    } catch (e) {
      useStore.getState().fail(e, "Sensitivity");
    } finally {
      setBusy(false);
    }
  }
  const rows = useMemo(() => (res?.rows ?? []).filter((r: any) => r.low != null && r.high != null).map((r: any) => ({ ...r, lo: r.low - res.base, hi: r.high - res.base })), [res]);
  return (
    <Card title="Sensitivity – one at a time, ±20 %" sub="Each register value is moved down and up; the KPI and the recommended decision are recomputed. An action flip means the recommendation changes.">
      <div className="row" style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <select value={sc} onChange={(e) => (setSc(e.target.value as Scn), setKpi(""), setRes(null))}>
          <option value="m0">M0 baseline day</option>
          <option value="m1">M1 flood + evacuation</option>
          <option value="m2">M2 junction incident</option>
        </select>
        <select value={kpi} onChange={(e) => setKpi(e.target.value)}>
          <option value="">KPI: {overview?.kpi_default?.[sc]}</option>
          {(res?.kpis_available ?? []).map((k: string) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </select>
        <button onClick={go} disabled={busy}>
          {busy ? "Computing…" : "Run sensitivity"}
        </button>
      </div>
      {res && (
        <>
          <div className="small" style={{ margin: "6px 0" }}>
            {res.kpi} at base: <b>{n1(res.base, 2)}</b>. Bars show the change when the input is 20 % lower (left colour) or higher.
          </div>
          <ResponsiveContainer width="100%" height={Math.max(140, rows.length * 24 + 40)}>
            <BarChart data={rows} layout="vertical" margin={{ left: 10, right: 10 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
              <XAxis type="number" tick={{ fontSize: 10 }} />
              <YAxis type="category" dataKey="path" width={210} tick={{ fontSize: 10 }} />
              <Tooltip formatter={(v: any) => n1(v, 2)} />
              <ReferenceLine x={0} stroke="#111" />
              <Bar dataKey="lo" name="input −20 %" fill="#60a5fa" isAnimationActive={false} />
              <Bar dataKey="hi" name="input +20 %" fill="#f97316" isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
          <Tbl
            rows={res.rows}
            hl={(r) => r.flips?.length > 0}
            cols={[
              { k: "path", l: "Register value" },
              { k: "value", l: "Base", f: (v) => (typeof v === "number" ? n1(v, 2) : String(v)) },
              { k: "low", l: "KPI at −20 %", f: (v) => n1(v, 2) },
              { k: "high", l: "KPI at +20 %", f: (v) => n1(v, 2) },
              { k: "swing", l: "Swing", f: (v) => n1(v, 2) },
              { k: "flips", l: "Action flips", f: (v) => (v?.length ? <b className="warn-text">{v.map((x: any) => (typeof x === "string" ? x : `${x.side}: ${typeof x.decision === "object" ? JSON.stringify(x.decision) : x.decision}`)).join("; ")}</b> : "none") },
              { k: "source", l: "Source" },
            ]}
          />
        </>
      )}
    </Card>
  );
}

function Feeds({ sid }: { sid: number }) {
  const { overview } = usePoc();
  const [key, setKey] = useState<string | null>(null);
  const [rows, setRows] = useState<any[]>([]);
  useEffect(() => {
    if (key) poc.feed(sid, key, 300).then((r) => setRows(r.rows)).catch(() => setRows([]));
  }, [key, sid]);
  const num = rows.length ? Object.keys(rows[0]).filter((k) => typeof rows[0][k] === "number" && !/^(seed|lon|lat|x|y)$/.test(k)) : [];
  const xKey = rows.length ? Object.keys(rows[0]).find((k) => /time|clock|ts|min/.test(k)) ?? Object.keys(rows[0])[0] : "t";
  return (
    <Card title="Synthetic feed register" sub="Every live input of the POC is a seeded synthetic feed with a declared generator, cadence and consumer; swap the generator for the real source to go live.">
      <Tbl
        rows={overview?.feeds ?? []}
        hl={(r) => r.key === key}
        cols={[
          { k: "name", l: "Feed", f: (v, r) => <a href="#" onClick={(e) => (e.preventDefault(), setKey(r.key))}>{v}</a> },
          { k: "unit", l: "Unit" },
          { k: "cadence_min", l: "Every min" },
          { k: "used_by", l: "Used by" },
          { k: "generator", l: "Generator" },
          { k: "seed", l: "Seed" },
          { k: "key", l: "CSV", f: (v) => <a href={`/api/poc/${sid}/feeds/${v}?format=csv`}>⬇</a> },
        ]}
      />
      {key && rows.length > 0 && num.length > 0 && (
        <ResponsiveContainer width="100%" height={150}>
          <LineChart data={rows}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
            <XAxis dataKey={xKey} tick={{ fontSize: 10 }} />
            <YAxis tick={{ fontSize: 10 }} />
            <Tooltip />
            {num.slice(0, 3).map((k, i) => (
              <Line key={k} dataKey={k} stroke={["#1d5fd6", "#e67e22", "#16a34a"][i]} dot={false} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      )}
    </Card>
  );
}

function Register() {
  const { overview } = usePoc();
  const [q, setQ] = useState("");
  const rows = (overview?.assumptions ?? []).filter((a: any) => !q || `${a.path} ${a.justification} ${a.source}`.toLowerCase().includes(q.toLowerCase()));
  const show = (v: any) => (typeof v === "object" ? JSON.stringify(v).slice(0, 80) + (JSON.stringify(v).length > 80 ? "…" : "") : String(v));
  return (
    <Card title={`Assumption Register (${overview?.assumptions?.length ?? 0} values)`} right={<input placeholder="filter…" value={q} onChange={(e) => setQ(e.target.value)} />} sub="Every model input with unit, justification, source and sensitivity class. Issued values replace SIM values on the server without code changes.">
      <Tbl
        rows={rows}
        cols={[
          { k: "path", l: "Input" },
          { k: "value", l: "Value", f: (v) => <span className="mono">{show(v)}</span> },
          { k: "unit", l: "Unit" },
          { k: "justification", l: "Justification" },
          { k: "source", l: "Source" },
          { k: "sens", l: "Sens." },
        ]}
      />
    </Card>
  );
}

// ------------------------------------------------------------------ VA accuracy
function Accuracy({ sid }: { sid: number }) {
  const [videos, setVideos] = useState<any[]>([]);
  const [vid, setVid] = useState<string>("");
  const [meta, setMeta] = useState<any>(null);
  const [ann, setAnn] = useState<any[]>([]);
  const [frame, setFrame] = useState(0);
  const [count, setCount] = useState("");
  const [cond, setCond] = useState<"day" | "night">("day");
  const [evalRes, setEval] = useState<any>(null);
  const [health, setHealth] = useState<any>(null);
  const [veh, setVeh] = useState<any>(null);
  const [report, setReport] = useState<any>(null);
  const [busy, setBusy] = useState("");
  const toast = useStore((s) => s.toast);
  useEffect(() => {
    poc.videos(sid).then((v: any) => setVideos(Array.isArray(v) ? v : v?.videos ?? [])).catch(() => setVideos([]));
    poc.accuracy(sid).then(setReport).catch(() => undefined);
  }, [sid]);
  useEffect(() => {
    setMeta(null);
    setAnn([]);
    setEval(null);
    setHealth(null);
    setVeh(null);
    if (!vid) return;
    poc.video(sid, vid).then(setMeta).catch(() => undefined);
    poc.handcounts(sid, vid).then((r) => setAnn(r.annotations ?? [])).catch(() => undefined);
  }, [vid, sid]);
  const frames: any[] = meta?.series ?? meta?.samples ?? [];
  const cur = frames[frame];
  const wrap = async (k: string, f: () => Promise<void>) => {
    setBusy(k);
    try {
      await f();
    } catch (e) {
      useStore.getState().fail(e, k);
    } finally {
      setBusy("");
    }
  };
  return (
    <Card title="Camera count accuracy (VA vs hand counts)" sub="Upload a clip in Live Cameras, hand-count sampled frames here (day and night), then evaluate: MAE / MAPE / bias before and after the low-light fix.">
      {report?.rows?.length > 0 && (
        <Tbl
          rows={report.rows}
          cols={[
            { k: "camera", l: "Camera" },
            { k: "condition", l: "Light" },
            { k: "pipeline", l: "Pipeline" },
            { k: "n", l: "Frames" },
            { k: "mae", l: "MAE", f: (v) => n1(v, 2) },
            { k: "mape_pct", l: "MAPE %", f: (v) => n1(v) },
            { k: "bias", l: "Bias", f: (v) => n1(v, 2) },
          ]}
        />
      )}
      <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap", marginTop: 6 }}>
        <select value={vid} onChange={(e) => (setVid(e.target.value), setFrame(0))}>
          <option value="">{videos.length ? "Choose a clip…" : "No clips uploaded yet (Live Cameras → upload)"}</option>
          {videos.map((v) => (
            <option key={v.id} value={v.id}>
              {v.name} {v.camera_id ? `· ${v.camera_id}` : ""}
            </option>
          ))}
        </select>
        {vid && (
          <>
            <button className="secondary small" disabled={!!busy} onClick={() => wrap("Camera health", async () => setHealth(await poc.health(sid, vid)))}>
              {busy === "Camera health" ? "Checking…" : "Camera health"}
            </button>
            <button className="secondary small" disabled={!!busy} onClick={() => wrap("Vehicle counts", async () => setVeh(await poc.vehicles(sid, vid)))}>
              {busy === "Vehicle counts" ? "Counting…" : "Vehicles & stalled bus"}
            </button>
          </>
        )}
      </div>
      {vid && frames.length > 0 && (
        <div className="grid2" style={{ marginTop: 8 }}>
          <div>
            <img src={poc.frameUrl(sid, vid, cur?.i ?? frame)} style={{ width: "100%", borderRadius: 6, border: "1px solid var(--line)" }} alt="frame" />
            <input type="range" min={0} max={frames.length - 1} value={frame} onChange={(e) => setFrame(Number(e.target.value))} style={{ width: "100%" }} />
            <div className="small muted">
              frame {cur?.i ?? frame} · t {n1(cur?.t)} s · VA count {cur?.count ?? "–"}
            </div>
          </div>
          <div>
            <div className="row small" style={{ gap: 6, alignItems: "center", flexWrap: "wrap" }}>
              Hand count <input type="number" min={0} style={{ width: 70 }} value={count} onChange={(e) => setCount(e.target.value)} />
              <select value={cond} onChange={(e) => setCond(e.target.value as any)}>
                <option value="day">day</option>
                <option value="night">night</option>
              </select>
              <button
                className="small"
                disabled={count === "" || !!busy}
                onClick={() =>
                  wrap("Hand count", async () => {
                    await poc.addHandcount(sid, vid, { frame: cur?.i ?? frame, count: Number(count), condition: cond });
                    setAnn((await poc.handcounts(sid, vid)).annotations ?? []);
                    setCount("");
                    toast("success", "Hand count saved");
                  })
                }
              >
                Save
              </button>
            </div>
            <Tbl rows={ann} cols={[{ k: "i", l: "Frame" }, { k: "t", l: "t s", f: (v) => n1(v) }, { k: "condition", l: "Light" }, { k: "count", l: "Hand count" }, { k: "by", l: "By" }]} />
            <button disabled={!ann.length || !!busy} onClick={() => wrap("Evaluate", async () => { setEval(await poc.evaluate(sid, vid)); setReport(await poc.accuracy(sid)); })}>
              {busy === "Evaluate" ? "Evaluating…" : "Evaluate accuracy"}
            </button>
          </div>
        </div>
      )}
      {vid && frames.length > 0 && <Alignment sid={sid} vid={vid} frameI={cur?.i ?? frame} />}
      {evalRes && (
        <Tbl rows={evalRes.summary} cols={[{ k: "condition", l: "Light" }, { k: "pipeline", l: "Pipeline" }, { k: "n", l: "Frames" }, { k: "mae", l: "MAE" }, { k: "mape_pct", l: "MAPE %" }, { k: "bias", l: "Bias" }]} />
      )}
      {health && (
        <div className="kpis">
          <K label="Camera status" value={health.status} warn={health.status !== "ok"} />
          <K label="Dark frames" value={`${Math.round(health.share.dark * 100)}%`} />
          <K label="Blurred" value={`${Math.round(health.share.blurred * 100)}%`} />
          <K label="Frozen" value={`${Math.round(health.share.frozen * 100)}%`} />
        </div>
      )}
      {veh && (
        <>
          <ResponsiveContainer width="100%" height={140}>
            <LineChart data={veh.series}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
              <XAxis dataKey="t" tick={{ fontSize: 10 }} />
              <YAxis tick={{ fontSize: 10 }} />
              <Tooltip />
              {veh.classes.map((c: string, i: number) => (
                <Line key={c} dataKey={c} stroke={["#1d5fd6", "#e67e22", "#16a34a", "#9333ea", "#dc2626"][i % 5]} dot={false} isAnimationActive={false} />
              ))}
            </LineChart>
          </ResponsiveContainer>
          <div className="small">{veh.stalled_buses.length ? <b className="warn-text">Stalled bus detected: {veh.stalled_buses.map((s: any) => `from ${n0(s.start_s)} s for ${n0(s.duration_s)} s`).join("; ")}</b> : "No stalled bus in the clip."}</div>
        </>
      )}
    </Card>
  );
}

/** Camera ↔ zone-map alignment: pair ≥ 4 image points with map clicks, solve the homography, then place the frame's
 * detections on the ground and give persons per m² for each zone in view. */
function Alignment({ sid, vid, frameI }: { sid: number; vid: string; frameI: number }) {
  const { set } = usePoc();
  const [pairs, setPairs] = useState<{ img: number[]; lonlat?: number[] }[]>([]);
  const [cal, setCal] = useState<any>(null);
  const [gd, setGd] = useState<any>(null);
  const [on, setOn] = useState(false);
  const waiting = pairs.length > 0 && !pairs[pairs.length - 1].lonlat;
  useEffect(() => {
    // map clicks fill the lon/lat of the last image point while aligning
    set({ pick: on && waiting ? (ll) => setPairs((ps) => ps.map((p, i) => (i === ps.length - 1 ? { ...p, lonlat: ll } : p))) : null });
    set({ ground: { footprint: gd?.footprint_lonlat ?? cal?.footprint_lonlat, persons: gd?.persons_lonlat, points: pairs.filter((p) => p.lonlat).map((p) => p.lonlat!) } });
  }, [on, waiting, pairs, cal, gd]);
  useEffect(() => () => set({ pick: null, ground: null }), []);
  useEffect(() => {
    setPairs([]);
    setCal(null);
    setGd(null);
  }, [vid]);
  const solve = async () => {
    try {
      const r = await poc.calibrate(sid, vid, pairs.filter((p) => p.lonlat) as any);
      setCal(r);
      setOn(false);
      setGd(await poc.ground(sid, vid, frameI));
    } catch (e) {
      useStore.getState().fail(e, "Camera alignment");
    }
  };
  const ground = async () => {
    try {
      setGd(await poc.ground(sid, vid, frameI));
    } catch (e) {
      useStore.getState().fail(e, "Persons per zone");
    }
  };
  return (
    <div className="stage-body" style={{ marginTop: 8 }}>
      <div className="row spread" style={{ alignItems: "center" }}>
        <b className="small">Camera view ↔ zone map, persons per m² per zone</b>
        <div className="row" style={{ gap: 6 }}>
          <button className={`secondary small ${on ? "active" : ""}`} onClick={() => (setOn(!on), !on && (setPairs([]), setCal(null), setGd(null)))}>
            {on ? "Aligning… (click frame, then map)" : "Align camera to map"}
          </button>
          {on && pairs.filter((p) => p.lonlat).length >= 4 && !waiting && (
            <button className="small" onClick={solve}>
              Solve ({pairs.length} points)
            </button>
          )}
          {!on && (
            <button className="secondary small" onClick={ground}>
              Persons per zone (this frame)
            </button>
          )}
        </div>
      </div>
      {on && (
        <div style={{ marginTop: 6 }}>
          <div style={{ position: "relative", lineHeight: 0 }}>
          <img
            src={poc.frameUrl(sid, vid, frameI)}
            alt="frame"
            style={{ width: "100%", borderRadius: 6, cursor: waiting ? "not-allowed" : "crosshair" }}
            onClick={(e) => {
              if (waiting) return;
              const r = (e.target as HTMLImageElement).getBoundingClientRect();
              setPairs([...pairs, { img: [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height] }]);
            }}
          />
          {pairs.map((p, i) => (
            <span key={i} className="cal-dot" style={{ left: `${p.img[0] * 100}%`, top: `${p.img[1] * 100}%` }}>
              {i + 1}
            </span>
          ))}
          </div>
          <div className="small muted">
            {waiting ? `Now click point ${pairs.length} on the map.` : "Click a ground point you can also find on the map (a step corner, a kerb, a pole base). At least 4, spread out."}
          </div>
        </div>
      )}
      {cal && (
        <div className="small">
          Alignment error (RMSE) <b>{n1(cal.rmse_m, 2)} m</b>, worst point {n1(cal.max_err_m, 2)} m. The purple outline on the map is what the camera sees.
        </div>
      )}
      {gd && (
        <Tbl
          rows={gd.zones}
          cols={[{ k: "name", l: "Zone in view" }, { k: "persons", l: "Persons" }, { k: "area_in_view_m2", l: "Area in view m²", f: (v) => n0(v) }, { k: "density", l: "p/m²", f: (v) => <b>{n1(v, 2)}</b> }]}
        />
      )}
      {gd && <div className="small muted">Frame {gd.frame}: {gd.count} persons detected, {gd.outside_zones} outside any zone.</div>}
    </div>
  );
}
