import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useStore } from "../store";
import { ops } from "./api";
import { BandChip, download, PageHead, SevChip, SimNote, StatusChip, ZoneSelect } from "./common";
import { BAND_COLOR, fmt, useOps, useSid } from "./store";

const APPROVERS = ["U2", "U4"];

// ======================================================================== A1
export function AlertsPage() {
  const sid = useSid();
  const role = useStore((s) => s.role);
  const { tick, act } = useOps();
  const [filter, setFilter] = useState("open");
  const [alerts, setAlerts] = useState<any[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const [newInc, setNewInc] = useState({ title: "", zone_id: "", severity: "medium" });
  const load = () => ops.alerts(sid, filter === "all" ? undefined : filter).then((r) => setAlerts(r.alerts));
  useEffect(() => {
    if (sid) load();
  }, [sid, tick, filter]);
  const a = alerts.find((x) => x.id === sel) ?? null;
  const doA = (action: string, body: any = {}) => a && act(ops.alertAction(sid, a.id, action, role, body)).then(load);

  return (
    <div>
      <PageHead code="A1" title="Alerts, Recommended Actions & SOP" sub="Rule raises the alert with the SOP's actions; operator edits and sends; supervisor approves; tasks go to each agency with an acknowledge timer." />
      <div className="row spread">
        <div className="seg">
          {["open", "pending_approval", "active", "closed", "all"].map((f) => (
            <button key={f} className={filter === f ? "active" : ""} onClick={() => setFilter(f)}>
              {f.replace("_", " ")}
            </button>
          ))}
        </div>
      </div>
      <div className="list" style={{ marginTop: 8 }}>
        {alerts.map((x) => (
          <div key={x.id} className={`list-item ${x.id === sel ? "active" : ""}`} onClick={() => setSel(x.id)}>
            <span>
              <SevChip sev={x.severity} /> <b>{x.title}</b>
              <div className="muted small">
                {x.id} · {x.clock} · {x.source}
              </div>
            </span>
            <StatusChip s={x.status} />
          </div>
        ))}
        {alerts.length === 0 && <div className="muted small">No alerts in this view.</div>}
      </div>

      {a && (
        <div className="card" style={{ marginTop: 10 }}>
          <div className="card-head">
            <b>{a.title}</b>
            <StatusChip s={a.status} />
          </div>
          <div className="small muted">
            {a.id} · rule {a.type} · raised {a.clock} {a.approval_needed ? "· needs supervisor approval" : ""} · ack within {Math.round(a.ack_timeout_s / 60)} min
          </div>
          {a.details && Object.keys(a.details).length > 0 && (
            <div className="small">
              {Object.entries(a.details)
                .filter(([, v]) => typeof v !== "object")
                .slice(0, 6)
                .map(([k, v]) => (
                  <span key={k} className="pill inline">
                    {k}: {String(v)}
                  </span>
                ))}
            </div>
          )}
          <b className="small">Recommended actions (SOP)</b>
          {a.recommended.map((r: any) => (
            <label key={r.code} className="check small">
              <input
                type="checkbox"
                checked={!!r.selected}
                disabled={a.status !== "new"}
                onChange={(e) => {
                  const sel2 = a.recommended.filter((x: any) => (x.code === r.code ? e.target.checked : x.selected)).map((x: any) => x.code);
                  doA("edit", { selected: sel2 });
                }}
              />
              <span>
                {r.label} <span className="muted">→ {r.agency} ({r.role})</span>
              </span>
            </label>
          ))}
          {a.status === "new" && (
            <button
              className="secondary small"
              onClick={() => {
                const label = prompt("Additional action:");
                if (label) doA("edit", { selected: a.recommended.filter((x: any) => x.selected).map((x: any) => x.code), add: [{ label, agency: "Police" }] });
              }}
            >
              + add action
            </button>
          )}
          <div className="row wrap">
            {a.status === "new" && <button onClick={() => doA("send")}>{a.approval_needed && !APPROVERS.includes(role) ? "Send for approval" : "Send to agencies"}</button>}
            {a.status === "pending_approval" && (
              <>
                <button disabled={!APPROVERS.includes(role)} onClick={() => doA("approve")} title={APPROVERS.includes(role) ? "" : "Switch role to U2 or U4 to approve"}>
                  Approve
                </button>
                <button className="secondary" disabled={!APPROVERS.includes(role)} onClick={() => doA("reject", { reason: prompt("Reason?") ?? "" })}>
                  Reject
                </button>
              </>
            )}
            {["new", "pending_approval"].includes(a.status) && (
              <button className="secondary" onClick={() => doA("dismiss", { reason: "false alarm" })}>
                Dismiss
              </button>
            )}
            {!["closed", "dismissed"].includes(a.status) && (
              <button className="secondary" onClick={() => doA("close")}>
                Close
              </button>
            )}
          </div>
          {a.tasks_detail?.length > 0 && (
            <>
              <b className="small">Tasks</b>
              <table className="tbl">
                <tbody>
                  {a.tasks_detail.map((t: any) => (
                    <tr key={t.id} className={t.status === "escalated" ? "warn-row" : ""}>
                      <td>{t.label}</td>
                      <td>{t.agency}</td>
                      <td>
                        <StatusChip s={t.status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          {a.effects?.length > 0 && <div className="small">Active effects: {a.effects.map((e: any) => e.effect ?? e).join(", ")}</div>}
          <details className="small">
            <summary>Audit log ({a.log.length})</summary>
            {a.log.map((l: any, i: number) => (
              <div key={i}>
                {l.clock} · <b>{l.role}</b> · {l.text}
              </div>
            ))}
          </details>
        </div>
      )}

      <div className="card" style={{ marginTop: 10 }}>
        <b>Raise an incident manually</b>
        <input placeholder="What happened?" value={newInc.title} onChange={(e) => setNewInc({ ...newInc, title: e.target.value })} />
        <div className="row wrap">
          <ZoneSelect value={newInc.zone_id} onChange={(v) => setNewInc({ ...newInc, zone_id: v })} allowEmpty="Zone…" />
          <select value={newInc.severity} onChange={(e) => setNewInc({ ...newInc, severity: e.target.value })}>
            <option>low</option>
            <option>medium</option>
            <option>high</option>
          </select>
          <button
            disabled={newInc.title.length < 3}
            onClick={() =>
              act(ops.newAlert(sid, role, { ...newInc, zone_id: newInc.zone_id || null }), "Incident raised").then((r: any) => {
                if (r) setSel(r.id);
                setNewInc({ ...newInc, title: "" });
                load();
              })
            }
          >
            Raise
          </button>
        </div>
      </div>
    </div>
  );
}

// ======================================================================== field view (U3 / U6 / U11 / U5 / U7 / U8)
export function FieldPage() {
  const sid = useSid();
  const role = useStore((s) => s.role);
  const { tick, act, live, set } = useOps();
  const [tasks, setTasks] = useState<any[]>([]);
  const load = () => ops.tasks(sid, role).then((r) => setTasks(r.tasks));
  useEffect(() => {
    if (sid) load();
  }, [sid, tick, role]);
  const open = tasks.filter((t) => !["done", "cancelled"].includes(t.status));
  return (
    <div>
      <PageHead code="A1" title="Field Tasks" sub={`Tasks for the acting user type (${role}). Acknowledge within the timer or the task escalates to the ICCC supervisor.`} />
      <label className="check small">
        <input type="checkbox" checked={!!live?.sim_field} onChange={(e) => act(ops.clock(sid, { action: "sim_field", sim_field: e.target.checked }))} /> Simulate other field teams (SIM acknowledges and completes their tasks)
      </label>
      <div className="list" style={{ marginTop: 8 }}>
        {open.map((t) => (
          <div key={t.id} className="list-item col">
            <div className="row spread">
              <b>{t.label}</b>
              <StatusChip s={t.status} />
            </div>
            <div className="small muted">
              {t.id} · {t.agency} · alert {t.alert_id} · {t.clock ?? ""}
            </div>
            <div className="row">
              {t.status === "sent" || t.status === "escalated" ? (
                <button className="small" onClick={() => act(ops.taskAction(sid, t.id, "ack", role)).then(load)}>
                  Acknowledge
                </button>
              ) : null}
              {t.status !== "done" && (
                <button className="small" onClick={() => act(ops.taskAction(sid, t.id, "done", role, { note: prompt("Note (optional)") ?? "" })).then(load)}>
                  Done
                </button>
              )}
              {t.location && (
                <button className="secondary small" onClick={() => set({ zoneId: useOps.getState().zoneId })}>
                  📍 {t.location.lat?.toFixed(5)}, {t.location.lon?.toFixed(5)}
                </button>
              )}
            </div>
          </div>
        ))}
        {open.length === 0 && <div className="muted small">No open tasks for {role}.</div>}
      </div>
      <h4>Done</h4>
      <div className="small">
        {tasks
          .filter((t) => t.status === "done")
          .slice(-8)
          .map((t) => (
            <div key={t.id}>
              ✓ {t.label} <span className="muted">({t.agency})</span>
            </div>
          ))}
      </div>
    </div>
  );
}

// ======================================================================== A2
export function CommandPage() {
  const sid = useSid();
  const role = useStore((s) => s.role);
  const tick = useOps((s) => s.tick);
  const [d, setD] = useState<any>(null);
  useEffect(() => {
    if (sid) ops.dashboard(sid, role).then(setD);
  }, [sid, role, Math.floor(tick / 3)]);
  if (!d) return <div className="muted">Loading…</div>;
  return (
    <div>
      <PageHead code="A2" title="Command Dashboard & Reports" sub="Footfall, ghat status, alerts and tasks per agency, parking and environment at a glance; daily reports." />
      <SimNote>{d.footfall.note}</SimNote>
      <div className="kpis">
        <div className="kpi">
          <div className="kpi-v">{fmt(d.footfall.in_measured_zones)}</div>
          <div className="kpi-l">Persons in measured zones</div>
        </div>
        <div className="kpi">
          <div className="kpi-v">{fmt(d.footfall.arrived_today)}</div>
          <div className="kpi-l">Arrived today</div>
        </div>
        <div className="kpi">
          <div className="kpi-v">{fmt(d.footfall.snan_completed)}</div>
          <div className="kpi-l">Snan completed</div>
        </div>
        <div className={`kpi ${d.alerts.high ? "warn" : ""}`}>
          <div className="kpi-v">
            {d.alerts.open} <small>{d.alerts.high} high</small>
          </div>
          <div className="kpi-l">Open alerts</div>
        </div>
        <div className={`kpi ${d.tasks.escalated ? "warn" : ""}`}>
          <div className="kpi-v">
            {d.tasks.open} <small>{d.tasks.escalated} escalated</small>
          </div>
          <div className="kpi-l">Open tasks</div>
        </div>
        <div className="kpi">
          <div className="kpi-v">{d.median_alert_close_min ?? "–"} <small>min</small></div>
          <div className="kpi-l">Median alert close</div>
        </div>
      </div>
      <h4>Ghats</h4>
      <table className="tbl">
        <tbody>
          {d.ghats.map((g: any) => (
            <tr key={g.zone_id}>
              <td>{g.name}</td>
              <td>{g.density?.toFixed(2) ?? "–"} p/m²</td>
              <td>{g.pct_capacity === null ? "–" : `${fmt(g.pct_capacity)} %`}</td>
              <td>
                <BandChip band={g.band} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4>Alerts per hour</h4>
      <ResponsiveContainer width="100%" height={120}>
        <BarChart data={d.alerts.per_hour} margin={{ top: 4, right: 6, bottom: 0, left: -24 }}>
          <CartesianGrid stroke="#eef1f5" />
          <XAxis dataKey="hour" tick={{ fontSize: 10 }} />
          <YAxis tick={{ fontSize: 10 }} allowDecimals={false} />
          <Tooltip />
          <Bar dataKey="alerts" fill={BAND_COLOR.crowded} />
        </BarChart>
      </ResponsiveContainer>
      {d.tasks.by_agency?.length > 0 && (
        <>
          <h4>Tasks by agency</h4>
          <table className="tbl">
            <thead>
              <tr>
                <th>Agency</th>
                <th>Open</th>
                <th>Done</th>
                <th>Escalated</th>
              </tr>
            </thead>
            <tbody>
              {d.tasks.by_agency.map((r: any) => (
                <tr key={r.agency}>
                  <td>{r.agency}</td>
                  <td>{r.open}</td>
                  <td>{r.done}</td>
                  <td>{r.escalated}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      <h4>Parking</h4>
      <table className="tbl">
        <tbody>
          {d.parking.map((p: any) => (
            <tr key={p.lot_id} className={p.pct >= 90 ? "warn-row" : ""}>
              <td>{p.name}</td>
              <td>{fmt(p.pct)} %</td>
              <td className="small muted">{p.satellite ? p.opens : p.full_at ? `full at ${p.full_at}` : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="small" style={{ margin: "8px 0" }}>
        Weather {d.env.weather?.temperature_c}°C · AQI {d.env.aqi?.aqi} · River {d.env.river?.level_m?.toFixed(2)} m · Feeds healthy {d.sources_ok_pct} % · Lost & found open {d.cases_open}
      </div>
      <h4>Daily report ({role} view)</h4>
      <div className="row wrap">
        {["pdf", "xlsx", "csv", "geojson"].map((f) => (
          <button key={f} className="secondary small" onClick={() => download(ops.reportUrl(sid, f, role))}>
            {f.toUpperCase()}
          </button>
        ))}
      </div>
      <div className="small muted">Replay of the day: I1 Density page → Replay. Simulation reports: Predict → Results.</div>
    </div>
  );
}

// ======================================================================== D12 configuration
export function ConfigPage() {
  const sid = useSid();
  const { act } = useOps();
  const [name, setName] = useState("thresholds");
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (sid) ops.config(sid, name).then((r) => setText(JSON.stringify(r, null, 2)));
  }, [sid, name]);
  async function save() {
    try {
      const body = JSON.parse(text);
      setErr(null);
      await act(ops.putConfig(sid, name, body), `${name} saved – applied from the next VA cycle`);
    } catch (e) {
      setErr(String(e));
    }
  }
  return (
    <div>
      <PageHead code="D12" title="Configuration" sub="Thresholds per zone kind, SOP rules (alert → actions → agency), event calendar (D6), historical profile (D7), traffic inputs." />
      <div className="seg" style={{ margin: "6px 0" }}>
        {["thresholds", "rules", "calendar", "history", "traffic"].map((n) => (
          <button key={n} className={name === n ? "active" : ""} onClick={() => setName(n)}>
            {n}
          </button>
        ))}
      </div>
      {name === "thresholds" && (
        <SimNote>Default thresholds are literature-indicative and NOT approved. The Mela authority must set and approve the values before operational use.</SimNote>
      )}
      <textarea className="code" rows={28} value={text} onChange={(e) => setText(e.target.value)} />
      {err && <div className="small" style={{ color: "var(--danger)" }}>{err}</div>}
      <div className="row">
        <button onClick={save}>Save</button>
        <button className="secondary" onClick={() => act(ops.resetConfig(sid, name), "Reset to defaults").then(() => ops.config(sid, name).then((r) => setText(JSON.stringify(r, null, 2))))}>
          Reset to defaults
        </button>
      </div>
    </div>
  );
}

export default function Pages({ tab }: { tab: string }) {
  if (tab === "alerts") return <AlertsPage />;
  if (tab === "field") return <FieldPage />;
  if (tab === "command") return <CommandPage />;
  if (tab === "config") return <ConfigPage />;
  return null;
}
