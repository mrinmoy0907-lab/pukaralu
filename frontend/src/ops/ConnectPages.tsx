import { useEffect, useMemo, useState } from "react";
import { FeedsPage } from "../components/Pages";
import { useStore } from "../store";
import { ops } from "./api";
import { BandChip, DensityChart, Legend, PageHead, SimNote, StatusChip, ZoneSelect } from "./common";
import { BAND_COLOR, fmt, useOps, useSid } from "./store";

// ======================================================================== I1
/** I1 VA crowd density: density = sum of VA counts / sum of counted ground areas of the zone's cameras. */
export function DensityPage() {
  const sid = useSid();
  const { live, zoneId, set, tick, replay, replayAt } = useOps();
  const [detail, setDetail] = useState<any>(null);
  const [level, setLevel] = useState<"area" | "sector">("area");
  const zones: any[] = useMemo(() => (live?.zones ?? []).filter((z: any) => z.level === level), [live, level]);
  const order = { critical: 0, crowded: 1, normal: 2, unknown: 3 } as Record<string, number>;
  const sorted = [...zones].sort((a, b) => order[a.band] - order[b.band] || (b.density ?? -1) - (a.density ?? -1));
  const zid = zoneId ?? sorted[0]?.zone_id ?? null;

  useEffect(() => {
    if (!sid || !zid) return;
    ops.zone(sid, zid).then(setDetail).catch(() => setDetail(null));
  }, [sid, zid, Math.floor(tick / 3)]);

  async function loadReplay() {
    set({ replay: await ops.replay(sid, undefined, undefined, 300) });
  }
  const snaps: any[] = replay?.snapshots ?? [];
  const counts = { normal: 0, crowded: 0, critical: 0, unknown: 0 } as Record<string, number>;
  for (const z of zones) counts[z.band] = (counts[z.band] ?? 0) + 1;

  return (
    <div>
      <PageHead code="I1" title="VA Crowd Density" sub="Zone density from video-analytics head counts over each camera's counted ground area. Updates every 30 s VA cycle." />
      <SimNote>No VA engine is connected: head counts are generated from the SIM crowd model. A real VA engine posts the same records to the D4 webhook.</SimNote>
      <div className="row spread" style={{ margin: "8px 0" }}>
        <div className="seg">
          <button className={level === "area" ? "active" : ""} onClick={() => setLevel("area")}>
            Areas
          </button>
          <button className={level === "sector" ? "active" : ""} onClick={() => setLevel("sector")}>
            Sectors
          </button>
        </div>
        <Legend />
      </div>
      <div className="kpis">
        <div className="kpi" style={{ borderColor: BAND_COLOR.critical }}>
          <div className="kpi-v">{counts.critical}</div>
          <div className="kpi-l">Critical</div>
        </div>
        <div className="kpi" style={{ borderColor: BAND_COLOR.crowded }}>
          <div className="kpi-v">{counts.crowded}</div>
          <div className="kpi-l">Crowded</div>
        </div>
        <div className="kpi">
          <div className="kpi-v">{fmt(live?.in_site)}</div>
          <div className="kpi-l">Persons in site (model)</div>
        </div>
      </div>
      <table className="tbl">
        <thead>
          <tr>
            <th>Zone</th>
            <th>p/m²</th>
            <th>Count</th>
            <th>% cap.</th>
            <th>Band</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((z) => (
            <tr key={z.zone_id} className={z.zone_id === zid ? "sel-row" : ""} onClick={() => set({ zoneId: z.zone_id })} style={{ cursor: "pointer" }}>
              <td>
                {z.name}
                {!z.measured && <div className="muted small">no camera covers this zone</div>}
              </td>
              <td>{z.density === null ? "–" : z.density.toFixed(2)}</td>
              <td>{fmt(z.count)}</td>
              <td>{z.pct_capacity === null ? "–" : `${fmt(z.pct_capacity)} %`}</td>
              <td>
                <BandChip band={z.band} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {detail && (
        <div className="card" style={{ marginTop: 10 }}>
          <div className="card-head">
            <b>{detail.zone.name}</b>
            <BandChip band={detail.zone.band} />
          </div>
          <div className="grid2 small">
            <span>Density: <b>{detail.zone.density?.toFixed(2) ?? "–"} p/m²</b></span>
            <span>Count: <b>{fmt(detail.zone.count)}</b></span>
            <span>Safe capacity: <b>{fmt(detail.zone.safe_capacity)}</b></span>
            <span>Camera coverage: <b>{fmt(detail.zone.coverage_pct)} %</b></span>
            <span>Crowded ≥ {detail.zone.limits?.crowded} · Critical ≥ {detail.zone.limits?.critical}</span>
            <span>Sector: {detail.zone.sector ?? "–"}</span>
          </div>
          <div className="small muted">Last 60 min (VA) and the 30-min forecast (S3)</div>
          <DensityChart series={detail.series.slice(-120)} path={detail.forecast?.path} limits={detail.zone.limits} />
          <div className="small">
            <b>Cameras behind this count</b>
          </div>
          <table className="tbl">
            <thead>
              <tr>
                <th>Camera</th>
                <th>Status</th>
                <th>Count</th>
                <th>Counted area</th>
              </tr>
            </thead>
            <tbody>
              {detail.cameras.map((c: any) => (
                <tr key={c.camera_id}>
                  <td>{c.camera_id}</td>
                  <td>
                    <StatusChip s={c.status} />
                  </td>
                  <td>{fmt(c.person_count)}</td>
                  <td>{fmt(c.counted_area_m2)} m²</td>
                </tr>
              ))}
            </tbody>
          </table>
          {detail.alternates?.length > 0 && (
            <div className="small">
              Alternatives:{" "}
              {detail.alternates.map((a: any) => (
                <span key={a.zone_id} className="pill inline">
                  {a.name}: {fmt(a.spare)} spare · {a.walk_min} min walk
                </span>
              ))}
            </div>
          )}
          <div className="row">
            <button className="secondary small" onClick={() => useStore.getState().set({ tab: "live" })}>
              Open cameras (C2)
            </button>
            <button className="secondary small" onClick={() => useStore.getState().set({ tab: "forecast" })}>
              Prediction (S3)
            </button>
          </div>
        </div>
      )}

      <div className="card" style={{ marginTop: 10 }}>
        <div className="card-head">
          <b>Replay (today)</b>
          <button className="secondary small" onClick={loadReplay}>
            {replay ? "Refresh" : "Load"}
          </button>
        </div>
        {snaps.length > 0 ? (
          <>
            <input
              type="range"
              min={0}
              max={snaps.length - 1}
              value={replayAt === null ? snaps.length - 1 : Math.min(replayAt, snaps.length - 1)}
              onChange={(e) => set({ replayAt: Number(e.target.value) })}
              style={{ width: "100%" }}
            />
            <div className="row spread small">
              <span>
                Map shows <b>{replayAt === null ? "LIVE" : snaps[replayAt]?.clock}</b>
              </span>
              {replayAt !== null && (
                <button className="small" onClick={() => set({ replayAt: null })}>
                  Back to live
                </button>
              )}
            </div>
          </>
        ) : (
          <div className="muted small">Load the 5-minute snapshots of today to scrub the density map back in time.</div>
        )}
      </div>
    </div>
  );
}

// ======================================================================== I2
export function LostFoundPage() {
  const sid = useSid();
  const role = useStore((s) => s.role);
  const { tick, act } = useOps();
  const [cases, setCases] = useState<any[]>([]);
  const [events, setEvents] = useState<any[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const [form, setForm] = useState({ kind: "person", name: "", age: "", gender: "", description: "", contact: "", zone_id: "" });
  const [photo, setPhoto] = useState<File | null>(null);

  useEffect(() => {
    if (!sid) return;
    ops.cases(sid).then((r) => setCases(r.cases));
    ops.vaEvents(sid).then((r) => setEvents(r.events));
  }, [sid, tick]);
  const c = cases.find((x) => x.id === sel) ?? null;
  const live = useOps((s) => s.live);

  async function create() {
    const z = live?.zones?.find((x: any) => x.zone_id === form.zone_id);
    const body: any = { ...form, age: form.age ? Number(form.age) : null };
    if (z) body.last_seen_zone = z.zone_id;
    const r = await act(ops.newCase(sid, role, body), "Case opened – VA search started (SIM)");
    if (r && photo) await act(ops.casePhoto(sid, r.id, photo));
    if (r) {
      setSel(r.id);
      setForm({ ...form, name: "", age: "", description: "", contact: "" });
      setPhoto(null);
    }
  }
  const doCase = (action: string, body: any = {}) => c && act(ops.caseAction(sid, c.id, action, role, body)).then(() => ops.cases(sid).then((r) => setCases(r.cases)));

  return (
    <div>
      <PageHead code="I2" title="Lost Person & Unattended Object" sub="Help desk opens a case; VA face search returns sightings; operator confirms, field team finds; photo deleted on close." />
      <SimNote>The VA search is simulated: a hidden walk of the person produces sightings on cameras that can see them, plus low-confidence decoys.</SimNote>
      <div className="card">
        <b>New case</b>
        <div className="grid2">
          <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
            <option value="person">Missing person</option>
            <option value="object">Lost object</option>
          </select>
          <input placeholder="Name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <input placeholder="Age" value={form.age} onChange={(e) => setForm({ ...form, age: e.target.value })} />
          <select value={form.gender} onChange={(e) => setForm({ ...form, gender: e.target.value })}>
            <option value="">Gender</option>
            <option value="F">Female</option>
            <option value="M">Male</option>
            <option value="X">Other</option>
          </select>
          <ZoneSelect value={form.zone_id} onChange={(v) => setForm({ ...form, zone_id: v })} allowEmpty="Last seen zone…" />
          <input placeholder="Reporter contact" value={form.contact} onChange={(e) => setForm({ ...form, contact: e.target.value })} />
        </div>
        <textarea rows={2} placeholder="Description (clothes, language…)" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        <label className="small">
          Photo (optional, deleted when the case closes) <input type="file" accept="image/*" onChange={(e) => setPhoto(e.target.files?.[0] ?? null)} />
        </label>
        <button onClick={create} disabled={!form.name && !form.description}>
          Open case & start search
        </button>
      </div>

      <h4>Cases</h4>
      <div className="list">
        {cases.map((x) => (
          <div key={x.id} className={`list-item ${x.id === sel ? "active" : ""}`} onClick={() => setSel(x.id)}>
            <span>
              <b>{x.id}</b> {x.name || x.description?.slice(0, 30)} <span className="muted small">{x.clock} · {x.source}</span>
            </span>
            <span className="row">
              {x.matches?.length > 0 && <span className="pill inline">{x.matches.length} sightings</span>}
              <StatusChip s={x.status} />
            </span>
          </div>
        ))}
        {cases.length === 0 && <div className="muted small">No cases.</div>}
      </div>

      {c && (
        <div className="card" style={{ marginTop: 10 }}>
          <div className="card-head">
            <b>
              {c.id} · {c.name}
            </b>
            <StatusChip s={c.status} />
          </div>
          <div className="small">{c.description}</div>
          <div className="small muted">
            Last seen {c.last_seen?.clock ?? "–"} {c.photo ? "· photo on file" : ""}
            {c.time_to_find_min ? ` · found after ${c.time_to_find_min} min` : ""}
          </div>
          <div className="match-grid">
            {[...(c.matches ?? [])].reverse().slice(0, 12).map((m: any) => (
              <div key={m.id} className={`match ${m.status}`}>
                <img src={ops.snapshotUrl(sid, m.snapshot ?? `snapshot/${m.id}.svg`)} alt={m.id} />
                <div className="small">
                  <b>{m.camera_id}</b> {m.clock} · {(m.confidence * 100).toFixed(0)} %
                </div>
                {m.status === "new" && !["found", "closed"].includes(c.status) && (
                  <div className="row">
                    <button className="small" onClick={() => doCase("confirm", { match_id: m.id })}>
                      Confirm
                    </button>
                    <button className="secondary small" onClick={() => doCase("reject", { match_id: m.id })}>
                      Reject
                    </button>
                  </div>
                )}
                {m.status !== "new" && <StatusChip s={m.status} />}
              </div>
            ))}
          </div>
          <div className="row wrap">
            <button className="small" disabled={c.status !== "confirmed" && c.status !== "matched"} onClick={() => doCase("assign")}>
              Assign field team
            </button>
            <button className="small" disabled={["found", "closed"].includes(c.status)} onClick={() => doCase("found")}>
              Mark found
            </button>
            <button className="secondary small" disabled={c.status === "closed"} onClick={() => doCase("close")}>
              Close & delete photo
            </button>
          </div>
          <details className="small">
            <summary>Audit log</summary>
            {c.log?.map((l: any, i: number) => (
              <div key={i}>
                {l.clock} · {l.role} · {l.text}
              </div>
            ))}
          </details>
        </div>
      )}

      <h4>VA events (unattended objects, face matches)</h4>
      <div className="row">
        <button className="secondary small" onClick={() => act(ops.scenario(sid, "unattended_object"), "SIM unattended object injected")}>
          Inject unattended object (SIM)
        </button>
      </div>
      <div className="list">
        {[...events].reverse().slice(0, 10).map((e) => (
          <div key={e.id} className="list-item">
            <span>
              <b>{e.event_type}</b> {e.camera_id} <span className="muted small">{e.clock}</span>
            </span>
          </div>
        ))}
        {events.length === 0 && <div className="muted small">No VA events yet.</div>}
      </div>
    </div>
  );
}

// ======================================================================== I3
const EMPTY_SRC = {
  key: "",
  name: "",
  protocol: "http_push",
  endpoint: "",
  topic: "",
  interval_s: 60,
  type: "value",
  unit: "",
  root_path: "",
  mapping: { entity_id: "id", value: "value", timestamp: "ts", lat: "lat", lon: "lon" } as Record<string, string>,
  widget: true,
  as_layer: false,
  limit_above: null as number | null,
  limit_below: null as number | null,
};

export function IntegrationPage() {
  const sid = useSid();
  const { tick, act, live } = useOps();
  const [data, setData] = useState<any>(null);
  const [src, setSrc] = useState({ ...EMPTY_SRC });
  const [sample, setSample] = useState('{"id": "GAUGE-1", "value": 15.2, "ts": "2026-12-05T06:00:00"}');
  const [test, setTest] = useState<any>(null);
  const [made, setMade] = useState<any>(null);
  useEffect(() => {
    if (sid) ops.sources(sid).then(setData);
  }, [sid, Math.floor(tick / 5)]);
  const env = live?.env;

  async function runTest() {
    try {
      setTest(await ops.testSource(sid, cleaned(), JSON.parse(sample)));
    } catch (e) {
      setTest({ issues: [String(e)] });
    }
  }
  function cleaned() {
    const s: any = { ...src };
    for (const k of ["endpoint", "topic", "unit", "root_path"]) if (!s[k]) s[k] = null;
    s.mapping = Object.fromEntries(Object.entries(src.mapping).filter(([, v]) => v));
    return s;
  }
  async function add() {
    const r = await act(ops.addSource(sid, cleaned()), "Source added");
    if (r) {
      setMade(r);
      ops.sources(sid).then(setData);
    }
  }

  return (
    <div>
      <PageHead code="I3" title="ICCC & Department Feeds" sub="Connect any department feed (REST pull, HTTP push, MQTT, WebSocket), map its fields to the common schema, watch its health." />
      <SimNote>Built-in sources (VA, VMS, weather, AQI, river gauge, GPS, traffic, app) are simulators until real endpoints are configured.</SimNote>
      {env && (
        <div className="kpis">
          <div className="kpi">
            <div className="kpi-v">
              {env.weather?.temperature_c}° <small>{env.weather?.rain_mm_h} mm/h</small>
            </div>
            <div className="kpi-l">Weather (D8)</div>
          </div>
          <div className={`kpi ${env.aqi?.aqi > 150 ? "warn" : ""}`}>
            <div className="kpi-v">{env.aqi?.aqi}</div>
            <div className="kpi-l">AQI (D8)</div>
          </div>
          <div className={`kpi ${env.river?.level_m > 15.5 ? "warn" : ""}`}>
            <div className="kpi-v">
              {env.river?.level_m?.toFixed(2)} <small>m</small>
            </div>
            <div className="kpi-l">River level (D8)</div>
          </div>
        </div>
      )}
      <table className="tbl">
        <thead>
          <tr>
            <th>Source</th>
            <th>Protocol</th>
            <th>Msgs</th>
            <th>Health</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {(data?.sources ?? []).map((s: any) => (
            <tr key={s.key} title={s.note ?? ""}>
              <td>
                <b>{s.code ?? "custom"}</b> {s.name}
                {s.last_error && <div className="small" style={{ color: "var(--danger)" }}>{s.last_error}</div>}
                {s.latest?.length > 0 && (
                  <div className="small muted">
                    latest: {s.latest.slice(0, 2).map((r: any) => `${r.entity_id}=${r.value ?? ""}`).join(", ")}
                  </div>
                )}
              </td>
              <td>{s.protocol}</td>
              <td>{fmt(s.messages)}</td>
              <td>
                <StatusChip s={s.status} />
              </td>
              <td>
                {s.custom && (
                  <button className="danger small" onClick={() => act(ops.deleteSource(sid, s.key), "Source removed").then(() => ops.sources(sid).then(setData))}>
                    ✕
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row" style={{ marginTop: 6 }}>
        <button className="secondary small" onClick={() => act(ops.scenario(sid, "source_outage", { key: "weather", minutes: 10 }), "Weather feed silenced for 10 min (SIM)")}>
          Simulate feed outage
        </button>
        <button className="secondary small" onClick={() => act(ops.scenario(sid, "river_rise"), "River rising (SIM)")}>
          Simulate river rise
        </button>
      </div>

      <div className="card" style={{ marginTop: 10 }}>
        <b>Add a source</b>
        <div className="grid2">
          <input placeholder="key (a-z0-9_)" value={src.key} onChange={(e) => setSrc({ ...src, key: e.target.value })} />
          <input placeholder="Name" value={src.name} onChange={(e) => setSrc({ ...src, name: e.target.value })} />
          <select value={src.protocol} onChange={(e) => setSrc({ ...src, protocol: e.target.value })}>
            <option value="http_push">HTTP push (webhook)</option>
            <option value="rest_pull">REST pull</option>
            <option value="mqtt">MQTT</option>
            <option value="websocket">WebSocket</option>
          </select>
          <input placeholder="type (e.g. river_level)" value={src.type} onChange={(e) => setSrc({ ...src, type: e.target.value })} />
          {src.protocol !== "http_push" && (
            <input placeholder={src.protocol === "mqtt" ? "mqtt://host:1883" : "https://…"} value={src.endpoint} onChange={(e) => setSrc({ ...src, endpoint: e.target.value })} />
          )}
          {src.protocol === "mqtt" && <input placeholder="topic" value={src.topic} onChange={(e) => setSrc({ ...src, topic: e.target.value })} />}
          <input placeholder="unit" value={src.unit} onChange={(e) => setSrc({ ...src, unit: e.target.value })} />
          <input placeholder="root path (list in payload)" value={src.root_path} onChange={(e) => setSrc({ ...src, root_path: e.target.value })} />
          <input type="number" placeholder="alert above" value={src.limit_above ?? ""} onChange={(e) => setSrc({ ...src, limit_above: e.target.value === "" ? null : Number(e.target.value) })} />
          <input type="number" placeholder="alert below" value={src.limit_below ?? ""} onChange={(e) => setSrc({ ...src, limit_below: e.target.value === "" ? null : Number(e.target.value) })} />
        </div>
        <div className="small muted">Field mapping (dotted path in the payload → common field)</div>
        <div className="grid2">
          {Object.keys(EMPTY_SRC.mapping).map((k) => (
            <label key={k} className="field">
              <span>{k}</span>
              <input value={src.mapping[k] ?? ""} onChange={(e) => setSrc({ ...src, mapping: { ...src.mapping, [k]: e.target.value } })} />
            </label>
          ))}
        </div>
        <div className="small muted">Sample payload</div>
        <textarea className="code" rows={3} value={sample} onChange={(e) => setSample(e.target.value)} />
        <div className="row">
          <button className="secondary small" onClick={runTest}>
            Test mapping
          </button>
          <button className="small" onClick={add} disabled={!src.key || !src.name}>
            Save source
          </button>
        </div>
        {test && (
          <div className="small">
            {test.issues?.length ? <div style={{ color: "var(--danger)" }}>{test.issues.join("; ")}</div> : <div style={{ color: "var(--ok)" }}>Mapping OK</div>}
            {test.records?.slice(0, 3).map((r: any, i: number) => (
              <code key={i} style={{ display: "block" }}>
                {JSON.stringify(r)}
              </code>
            ))}
          </div>
        )}
        {made?.token && (
          <div className="small">
            Webhook: <code>POST /api/ingest/{sid}/{made.key}</code> with header <code>X-Source-Token: {made.token}</code>
          </div>
        )}
      </div>
      <details className="card" style={{ marginTop: 10 }}>
        <summary>
          <b>Manual / CSV observed counts</b> <span className="muted small">(for calibration and forecasts without a live feed)</span>
        </summary>
        <FeedsPage />
      </details>
    </div>
  );
}

export default function Pages({ tab }: { tab: string }) {
  if (tab === "density") return <DensityPage />;
  if (tab === "lostfound") return <LostFoundPage />;
  if (tab === "integration") return <IntegrationPage />;
  return null;
}
