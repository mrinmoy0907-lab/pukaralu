import { useEffect, useRef, useState } from "react";
import { req } from "../api";
import { useStore, type Tab } from "../store";
import { ops } from "./api";
import { PageHead } from "./common";
import { resetOpenData } from "../components/TwinMap";

/* Video analytics (M11), the Pro model link (M8 / M10), the department data folder (M8) and the story builder. */

function usePoll<T>(url: string | null, ms = 3000): [T | null, () => void] {
  const [d, setD] = useState<T | null>(null);
  const load = () => {
    if (url) req<T>("GET", url).then(setD).catch(() => undefined);
  };
  useEffect(() => {
    load();
    if (!url || !ms) return;
    const id = setInterval(load, ms);
    return () => clearInterval(id);
  }, [url]);
  return [d, load];
}

const SRC_CLASS: Record<string, string> = { "Local model": "ok", "Pro model": "real", SIM: "sim" };

function Sources({ list }: { list: string[] }) {
  return (
    <span className="row" style={{ gap: 4 }}>
      {list.map((s) => (
        <span key={s} className={`pill ${SRC_CLASS[s] ?? ""}`}>
          {s}
        </span>
      ))}
    </span>
  );
}

// ------------------------------------------------------------------------------------------ VA overview
export function VaOverview() {
  const site = useStore((s) => s.site);
  const [d] = usePoll<any>("/api/va/overview", 4000);
  const [ev] = usePoll<any>(site ? `/api/va/${site.id}/events` : null, 4000);
  const [src, setSrc] = useState("all");
  const events = (ev?.events ?? []).filter((e: any) => src === "all" || (e.source ?? "SIM").startsWith(src));
  const live = d?.live?.cameras ?? [];
  return (
    <div>
      <PageHead code="M11" title="Video Analytics Overview" sub="Every analytic, and where it comes from now: local model on the live RTSP cameras, the Pro model, or SIM." />
      <div className="kpi-row">
        <div className="kpi"><b>{live.filter((c: any) => c.status === "online").length} / {live.length}</b><span>live cameras online</span></div>
        <div className="kpi"><b>{d?.pro?.mode ?? "-"}</b><span>Pro model link</span></div>
        <div className="kpi"><b>{d?.pro?.alerts ?? 0}</b><span>Pro model alerts</span></div>
        <div className="kpi"><b>{ev?.events?.length ?? 0}</b><span>VA events (twin)</span></div>
      </div>
      <h3>Analytics</h3>
      <table className="tbl">
        <thead>
          <tr><th>Analytic</th><th>Source now</th><th>Events</th><th>Alert</th><th>Department</th></tr>
        </thead>
        <tbody>
          {(d?.catalogue ?? []).map((c: any) => (
            <tr key={c.id} title={c.model}>
              <td>{c.name}{!c.local && <div className="muted small">Pro model task</div>}</td>
              <td><Sources list={c.sources} /></td>
              <td className="mono">{c.events_local + c.events_pro || "-"}</td>
              <td className="small">{c.alert}</td>
              <td className="small">{c.dept}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row spread" style={{ marginTop: 10 }}>
        <h3>Latest events</h3>
        <select value={src} onChange={(e) => setSrc(e.target.value)}>
          <option value="all">All systems</option>
          <option value="Local">Local model (RTSP)</option>
          <option value="Pro">Pro model</option>
          <option value="SIM">SIM</option>
        </select>
      </div>
      <table className="tbl">
        <thead><tr><th>Time</th><th>Event</th><th>Camera</th><th>Source</th></tr></thead>
        <tbody>
          {events.slice(0, 60).map((e: any) => (
            <tr key={e.id}>
              <td className="mono">{e.clock}</td>
              <td>{e.label ?? e.event_type}</td>
              <td>{e.camera_id}</td>
              <td><Sources list={[(e.source ?? "SIM").startsWith("Local") ? "Local model" : (e.source ?? "").startsWith("Pro") ? "Pro model" : "SIM"]} /></td>
            </tr>
          ))}
          {!events.length && <tr><td colSpan={4} className="muted">No events yet.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

// ------------------------------------------------------------------------------------------ live RTSP cameras
export function LiveCameras() {
  const [d, load] = usePoll<any>("/api/va/live", 3000);
  const [tick, setTick] = useState(0);
  const [form, setForm] = useState({ name: "", url: "", camera_id: "", area_m2: "", pedestrian_only: false });
  const { toast } = useStore();
  useEffect(() => {
    const id = setInterval(() => setTick((t) => t + 1), 2000);
    return () => clearInterval(id);
  }, []);
  const add = async () => {
    try {
      await req("POST", "/api/va/live", { ...form, camera_id: form.camera_id || null, area_m2: form.area_m2 ? Number(form.area_m2) : null });
      setForm({ name: "", url: "", camera_id: "", area_m2: "", pedestrian_only: false });
      toast("success", "Camera added; the stream starts in a few seconds");
      load();
    } catch (e) {
      toast("error", String((e as Error).message));
    }
  };
  return (
    <div>
      <PageHead code="M11" title="Live Cameras · Local Model" sub="RTSP streams analysed on this server (YOLOX-S + tracker). Counts replace the SIM count of the linked twin camera; events become alerts."
        right={<button className="secondary small" onClick={() => req("POST", "/api/va/live/restart").then(load)}>Reconnect all</button>} />
      {d?.error && <div className="pill warn">{d.error}</div>}
      <div className="lv-grid">
        {(d?.cameras ?? []).map((c: any) => (
          <div key={c.key} className="lv-tile">
            <div className="row spread">
              <b>{c.name}</b>
              <span className={`pill ${c.status === "online" ? "ok" : "sim"}`}>{c.status}</span>
            </div>
            {c.status === "online" && c.analysed_frames > 0 ? (
              <img src={`/api/va/live/${c.key}/frame.jpg?t=${tick}`} alt={c.name} className="lv-img" />
            ) : (
              <div className="lv-img lv-off">{c.error || "connecting…"}</div>
            )}
            <div className="small row spread">
              <span>twin camera <b>{c.camera_id ?? "new"}</b></span>
              <span>people <b>{c.last?.persons ?? "-"}</b> · vehicles <b>{c.last?.vehicles ?? "-"}</b></span>
            </div>
            <CamLink c={c} onSaved={load} />
          </div>
        ))}
        {!d?.cameras?.length && <div className="muted">No live camera yet. Add one below or put a list in the data folder (live_cameras).</div>}
      </div>
      <h3>Add a live camera</h3>
      <div className="grid2">
        <input placeholder="Name, e.g. Pushkar Ghat entry" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <input placeholder="rtsp://user:password@ip:port/…" value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} />
        <input placeholder="Twin camera to replace (e.g. CAM-05)" value={form.camera_id} onChange={(e) => setForm({ ...form, camera_id: e.target.value })} />
        <input placeholder="Ground seen, m² (optional)" value={form.area_m2} onChange={(e) => setForm({ ...form, area_m2: e.target.value })} />
      </div>
      <label className="small row" style={{ gap: 6, margin: "6px 0" }}>
        <input type="checkbox" checked={form.pedestrian_only} onChange={(e) => setForm({ ...form, pedestrian_only: e.target.checked })} /> pedestrian-only area (vehicles raise an alert)
      </label>
      <button disabled={!form.url || !form.name} onClick={add}>Add camera</button>
      <h3>Events from the live cameras</h3>
      <table className="tbl">
        <tbody>
          {(d?.events ?? []).slice(0, 40).map((e: any, i: number) => (
            <tr key={i}>
              <td className="mono">{new Date(e.real_t * 1000).toLocaleTimeString()}</td>
              <td>{e.label}</td>
              <td>{e.camera}</td>
              <td className="mono">{Math.round(e.confidence * 100)}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Where the feed comes from: stream address (password hidden until "Show"), and every camera setting editable. */
function CamLink({ c, onSaved }: { c: any; onSaved: () => void }) {
  const { toast } = useStore();
  const [full, setFull] = useState<any>(null);
  const [edit, setEdit] = useState<any>(null);
  const reveal = () => req<any>("GET", `/api/va/live/${c.key}/config`).then(setFull).catch((e) => toast("error", e.message));
  const open = () => req<any>("GET", `/api/va/live/${c.key}/config`).then((x) => setEdit({ ...x, camera_id: x.camera_id ?? "", area_m2: x.area_m2 ?? "" })).catch((e) => toast("error", e.message));
  const save = async () => {
    try {
      await req("PUT", `/api/va/live/${c.key}`, {
        name: edit.name, url: edit.url, camera_id: edit.camera_id || null, area_m2: edit.area_m2 === "" ? null : Number(edit.area_m2),
        lon: edit.lon === "" || edit.lon == null ? null : Number(edit.lon), lat: edit.lat === "" || edit.lat == null ? null : Number(edit.lat),
        pedestrian_only: !!edit.pedestrian_only, interval_s: Number(edit.interval_s) || 2, loiter_s: Number(edit.loiter_s) || 180, enabled: !!edit.enabled,
      });
      toast("success", "Saved; the stream reconnects");
      setEdit(null);
      setFull(null);
      onSaved();
    } catch (e) {
      toast("error", (e as Error).message);
    }
  };
  const undo = async () => {
    const r: any = await req("DELETE", `/api/va/live/${c.key}`);
    toast("info", r.result === "reverted" ? "Back to the data-folder file" : "Camera removed");
    setEdit(null);
    onSaved();
  };
  const f = (k: string, ph: string, w?: string) => (
    <label className="small">{ph}<input value={edit[k] ?? ""} style={w ? { width: w } : undefined} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} /></label>
  );
  return (
    <div className="small">
      <div className="row" style={{ gap: 4, flexWrap: "wrap" }}>
        <span className="muted">Feed:</span>
        <code style={{ wordBreak: "break-all" }}>{full ? full.url : c.url}</code>
        <button className="secondary small" onClick={() => (full ? setFull(null) : reveal())}>{full ? "Hide" : "Show link"}</button>
        {full && <button className="secondary small" onClick={() => navigator.clipboard?.writeText(full.url)}>Copy</button>}
        <button className="secondary small" onClick={() => (edit ? setEdit(null) : open())}>{edit ? "Close" : "Edit"}</button>
      </div>
      <div className="muted">{c.origin}{c.enabled === false && " · switched off"}</div>
      {edit && (
        <div className="fld-grid grid2" style={{ marginTop: 6 }}>
          {f("name", "Name")}
          {f("url", "Stream address (rtsp://user:password@ip:port/…)")}
          {f("camera_id", "Twin camera (e.g. CAM-05; empty = use lon / lat)")}
          {f("area_m2", "Ground seen, m²")}
          {f("lon", "Longitude")}
          {f("lat", "Latitude")}
          {f("interval_s", "Seconds between analysed frames")}
          {f("loiter_s", "Loitering after (s)")}
          <label className="small row" style={{ gap: 5 }}><input type="checkbox" checked={!!edit.pedestrian_only} onChange={(e) => setEdit({ ...edit, pedestrian_only: e.target.checked })} /> pedestrian-only area</label>
          <label className="small row" style={{ gap: 5 }}><input type="checkbox" checked={!!edit.enabled} onChange={(e) => setEdit({ ...edit, enabled: e.target.checked })} /> camera on</label>
          <div className="row" style={{ gap: 5 }}>
            <button onClick={save}>Save</button>
            {(c.edited || c.origin === "added in the portal") && (
              <button className="secondary" onClick={() => confirm(c.edited ? "Undo the portal changes and use the data-folder file again?" : `Remove ${c.name}?`) && undo()}>
                {c.edited ? "Undo changes" : "Remove camera"}
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------ Pro model (Metafusion)
export function ProModel() {
  const site = useStore((s) => s.site);
  const { toast } = useStore();
  const [cfg, setCfg] = useState<any>(null);
  const [st, loadSt] = usePoll<any>("/api/promodel/status", 5000);
  const [al] = usePoll<any>("/api/promodel/alerts", 5000);
  const [edit, setEdit] = useState<any>({});
  const [key, setKey] = useState<string | null>(null);
  const [preview, setPreview] = useState<any>(null);
  const file = useRef<HTMLInputElement>(null);
  const loadCfg = () => req<any>("GET", "/api/promodel/config").then((c) => { setCfg(c); setEdit({}); }).catch((e) => toast("error", e.message));
  useEffect(() => { loadCfg(); }, []);
  const v = (k: string) => (k in edit ? edit[k] : cfg?.[k] ?? "");
  const act = async (fn: () => Promise<any>, ok?: (r: any) => string) => {
    try {
      const r = await fn();
      if (ok) toast("success", ok(r));
      loadSt();
      return r;
    } catch (e) {
      toast("error", (e as Error).message);
    }
  };
  const save = () => act(() => req("PUT", "/api/promodel/config", edit), () => "Saved").then(loadCfg);
  const upload = async (f: File) => {
    const fd = new FormData();
    fd.append("file", f);
    await act(() => req("POST", "/api/promodel/docs", fd), (r) => `Attached ${r.name}`);
  };
  if (!cfg) return <div className="muted">Loading…</div>;
  return (
    <div>
      <PageHead code="M8" title="Pro Model · Metafusion Integration" sub="Link to the Pro model video-analytics platform: API address and key, webhook for its alerts, cameras, analytics and the vendor's API document." />
      <div className="kpi-row">
        <div className="kpi"><b>{st?.mode}</b><span>mode</span></div>
        <div className="kpi"><b>{st?.configured ? "set" : "not set"}</b><span>API address</span></div>
        <div className="kpi"><b>{st?.linked ?? 0}</b><span>cameras linked</span></div>
        <div className="kpi"><b>{st?.alerts ?? 0}</b><span>alerts received</span></div>
      </div>
      <h3>1 · API link</h3>
      <div className="grid2 fld-grid">
        <label className="small">API address (IP or host, with port)<input placeholder="https://10.x.x.x:port" value={v("base_url")} onChange={(e) => setEdit({ ...edit, base_url: e.target.value })} /></label>
        <label className="small">API key {cfg.api_key_set && <span className="pill ok inline">set</span>}<input type="password" placeholder={cfg.api_key_set ? "•••••• (leave blank to keep)" : "key from the vendor"} value={edit.api_key ?? ""} onChange={(e) => setEdit({ ...edit, api_key: e.target.value })} /></label>
        <label className="small">Mode<select value={v("enabled")} onChange={(e) => setEdit({ ...edit, enabled: e.target.value })}>
          <option value="off">off</option><option value="dry-run">dry-run (receive alerts, read cameras)</option><option value="live">live (may register)</option></select></label>
        <label className="small">Our address as the platform reaches it<input placeholder="http://<this server>:8000" value={v("public_url")} onChange={(e) => setEdit({ ...edit, public_url: e.target.value })} /></label>
        <label className="small">Webhook security<select value={v("auth_mode")} onChange={(e) => setEdit({ ...edit, auth_mode: e.target.value })}>
          <option value="token">token (service account)</option><option value="ip_allowlist">sender IP allow-list</option></select></label>
        <label className="small">Allowed sender IPs (optional)<input placeholder="10.0.0.5, 10.0.1.0/24" value={v("allowed_ips")} onChange={(e) => setEdit({ ...edit, allowed_ips: e.target.value })} /></label>
        <label className="small">Service account user<input value={v("svc_user")} onChange={(e) => setEdit({ ...edit, svc_user: e.target.value })} /></label>
        <label className="small">Service account password {cfg.svc_password_set && <span className="pill ok inline">set</span>}<input type="password" value={edit.svc_password ?? ""} onChange={(e) => setEdit({ ...edit, svc_password: e.target.value })} /></label>
      </div>
      <div className="row" style={{ gap: 6, margin: "8px 0" }}>
        <button disabled={!Object.keys(edit).length} onClick={save}>Save</button>
        <button className="secondary" onClick={() => act(() => req("POST", "/api/promodel/test"), (r) => r.text)}>Test connection</button>
        <button className="secondary" onClick={() => site && act(() => req("POST", `/api/promodel/cameras/sync?site_id=${site.id}`), (r) => `${r.cameras} cameras read, ${r.linked} linked`)}>Read cameras</button>
      </div>
      <div className="small">
        Webhook URL for the vendor: <code>{cfg.webhook_url}</code> · token URL: <code>{cfg.token_url}</code>{" "}
        {key ? <code>Bearer {key}</code> : <button className="secondary small" onClick={() => req<any>("GET", "/api/promodel/webhook-key").then((r) => setKey(r.webhook_key))}>Show webhook key</button>}
      </div>
      <h3>2 · API document</h3>
      <div className="row" style={{ gap: 6 }}>
        <input ref={file} type="file" style={{ display: "none" }} onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
        <button className="secondary" onClick={() => file.current?.click()}>Attach document (PDF, Word…)</button>
      </div>
      <ul className="kv-list">
        {(st?.docs ?? []).map((d: any) => (
          <li key={d.name}>
            <a href={`/api/promodel/docs/${encodeURIComponent(d.name)}`} target="_blank" rel="noreferrer">{d.name}</a> <span className="muted small">{d.size_kb} kB · {d.added}</span>{" "}
            <button className="secondary small" onClick={() => confirm(`Remove ${d.name}?`) && act(() => req("DELETE", `/api/promodel/docs/${encodeURIComponent(d.name)}`))}>remove</button>
          </li>
        ))}
        {!st?.docs?.length && <li className="muted">No document attached yet.</li>}
      </ul>
      <h3>3 · Analytics to subscribe</h3>
      <div className="task-grid">
        {cfg.task_list.map((t: any) => {
          const on = (v("tasks") as string[]).includes(t.id);
          return (
            <label key={t.id} className="small">
              <input type="checkbox" checked={on} onChange={() => setEdit({ ...edit, tasks: on ? v("tasks").filter((x: string) => x !== t.id) : [...v("tasks"), t.id] })} /> {t.name}
            </label>
          );
        })}
      </div>
      <h3>4 · Cameras</h3>
      <table className="tbl">
        <thead><tr><th>Pro model camera</th><th>Group</th><th>Twin camera</th></tr></thead>
        <tbody>
          {(st?.cameras ?? []).map((c: any) => (
            <tr key={c.id}>
              <td>{c.label ?? c.id}</td>
              <td>{c.group}</td>
              <td><input style={{ width: 110 }} defaultValue={c.twin_camera ?? ""} placeholder="CAM-…" onBlur={(e) => act(() => req("PUT", `/api/promodel/cameras/${encodeURIComponent(c.id)}`, { twin_camera: e.target.value || null }))} /></td>
            </tr>
          ))}
          {!st?.cameras?.length && <tr><td colSpan={3} className="muted">Read the cameras from the platform first ({Object.keys(st?.links ?? {}).length} links kept).</td></tr>}
        </tbody>
      </table>
      <div className="row" style={{ gap: 6, margin: "8px 0" }}>
        <button className="secondary" onClick={() => act(() => req("GET", "/api/promodel/register/preview")).then(setPreview)}>Preview registration</button>
        <button disabled={st?.mode !== "live"} onClick={() => confirm("Register the linked cameras and analytics with the Pro model?") && act(() => req("POST", "/api/promodel/register"), (r) => `Registration: ${r.status}`)}>Register</button>
        <button className="secondary" onClick={() => site && act(() => req("POST", `/api/promodel/test-alert?site_id=${site.id}`), (r) => (r.ok ? "Test alert went through to the twin" : r.error))}>Send a test alert</button>
      </div>
      {preview && <pre className="code-box">{JSON.stringify(preview, null, 1)}</pre>}
      <h3>Alerts received</h3>
      <table className="tbl">
        <thead><tr><th>Time</th><th>Analytic</th><th>Label</th><th>Camera</th><th>Priority</th></tr></thead>
        <tbody>
          {(al?.alerts ?? []).slice(0, 50).map((a: any) => (
            <tr key={a.alert_id}>
              <td className="mono small">{a.received?.slice(11, 19)}</td>
              <td>{a.task}{a.test && <span className="pill inline">test</span>}</td>
              <td>{a.count != null ? `${a.count} people` : a.label}</td>
              <td>{a.twin_camera ?? <span className="muted">not linked</span>}</td>
              <td>{a.priority}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ------------------------------------------------------------------------------------------ data folder
/** Open map data for the twin (same services as the Nashik twin): base maps, OSM names, open buildings, terrain. */
function OpenData() {
  const { site, toast } = useStore();
  const [cat, setCat] = useState<any>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const load = () => fetch("/api/opendata").then((r) => r.json()).then(setCat).catch(() => undefined);
  useEffect(() => {
    load();
  }, []);
  const sid = site?.id;
  const run = async (what: string, url: string, body?: FormData) => {
    setBusy(what);
    try {
      const r = await req<any>("POST", url, body);
      toast("success", `${what}: ${r.count ?? r.tiles ?? "done"}`);
      resetOpenData();
      load();
    } catch (e) {
      toast("error", (e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const done = (k: string) => cat?.loaded?.[k]?.[String(sid)];
  const row = (what: string, k: string, url: string, note: string) => (
    <tr>
      <td><b>{what}</b><div className="muted small">{note}</div></td>
      <td className="small">{done(k) ? `${done(k).count ?? done(k).tiles} · ${done(k).source} · ${done(k).loaded ?? done(k).fetched}` : <span className="muted">not fetched</span>}</td>
      <td style={{ whiteSpace: "nowrap" }}>
        <button className="secondary small" disabled={!!busy || !sid} onClick={() => run(what, `${url}?site_id=${sid}`)}>{busy === what ? "Fetching…" : done(k) ? "Fetch again" : "Fetch"}</button>
        {done(k) && <button className="secondary small" onClick={() => req("DELETE", `/api/opendata/${k}?site_id=${sid}`).then(() => { resetOpenData(); load(); })}>Clear</button>}
      </td>
    </tr>
  );
  return (
    <div className="card" style={{ margin: "10px 0" }}>
      <h3>Open map data</h3>
      <div className="muted small">{cat?.alignment_note}</div>
      <table className="tbl" style={{ marginTop: 6 }}>
        <thead><tr><th>Layer</th><th>Loaded</th><th /></tr></thead>
        <tbody>
          {row("OSM place & road names", "labels", "/api/opendata/names/osm", "OpenStreetMap (Overpass) - kept for offline use, shown as map labels")}
          {row("OSM buildings (3D)", "buildings", "/api/opendata/buildings/osm", "OpenStreetMap footprints; height from tags or estimated")}
          {row("Terrain (SRTM 30 m)", "terrain", "/api/opendata/terrain", "AWS Terrain Tiles cached for the 3D view and hillshade")}
          <tr>
            <td><b>Import buildings</b><div className="muted small">Google Open Buildings CSV, Microsoft GeoJSONL or Overture GeoJSON</div></td>
            <td />
            <td>
              <label className="secondary small" style={{ cursor: "pointer" }}>
                {busy === "Import" ? "Reading…" : "Choose file"}
                <input type="file" hidden accept=".csv,.geojson,.json,.geojsonl,.jsonl" onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (!f || !sid) return;
                  const fd = new FormData();
                  fd.append("file", f);
                  fd.append("site_id", String(sid));
                  run("Import", "/api/opendata/buildings/import", fd);
                }} />
              </label>
            </td>
          </tr>
        </tbody>
      </table>
      <details className="small" style={{ marginTop: 6 }}>
        <summary>Base maps and licences</summary>
        <ul>
          {(cat?.basemaps ?? []).filter((b: any) => b.tiles).map((b: any) => <li key={b.id}><b>{b.name}</b> - {b.licence}</li>)}
          <li><b>{cat?.terrain?.name}</b> - {cat?.terrain?.licence}</li>
          {(cat?.building_sources ?? []).map((b: any) => <li key={b.id}><b>{b.name}</b> ({b.licence}) - {b.how}</li>)}
          {(cat?.not_open ?? []).map((t: string, i: number) => <li key={i} className="muted">{t}</li>)}
        </ul>
      </details>
    </div>
  );
}

export function DataFolder() {
  const [d, load] = usePoll<any>("/api/data-folder", 15000);
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("all");
  const items = (d?.items ?? []).filter((i: any) => filter === "all" || i.status === filter || i.kind === filter);
  return (
    <div>
      <PageHead code="M8" title="Department Data Folder" sub={`Real data is dropped in ${d?.root ?? "the data folder"} and read as it is, every ${d?.watch_s ?? 15} s. Files are never changed.`}
        right={<button className="secondary small" disabled={busy} onClick={() => { setBusy(true); req("POST", "/api/data-folder/scan").then(load).finally(() => setBusy(false)); }}>{busy ? "Reading…" : "Read folders again"}</button>} />
      {d && !d.exists && <div className="pill warn">Folder not found on the server.</div>}
      <div className="kpi-row">
        {Object.entries(d?.counts ?? {}).map(([k, n]) => (
          <div key={k} className="kpi"><b>{n as number}</b><span>{k.replace("_", " ")}</span></div>
        ))}
      </div>
      {!!d?.applied?.length && (
        <div className="small" style={{ margin: "6px 0" }}>
          <b>Used in the twin:</b> {d.applied.map((a: any) => `${a.name} (outline from ${a.file})`).join(" · ")}
        </div>
      )}
      <OpenData />
      <div className="row spread">
        <h3>Files</h3>
        <select value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="all">All</option><option value="error">Not read</option><option value="warning">Warnings</option>
          <option value="layer">Map layers</option><option value="cameras">Camera lists</option><option value="video">Videos</option><option value="va_counts">VA counts</option><option value="document">Documents</option>
        </select>
      </div>
      <table className="tbl">
        <thead><tr><th>File</th><th>What</th><th>Status</th></tr></thead>
        <tbody>
          {items.map((i: any) => (
            <tr key={i.file}>
              <td className="small">{i.kind === "document" ? <a href={`/api/data-folder/files/${i.id}`}>{i.file}</a> : i.file}</td>
              <td className="small">
                {i.kind === "layer" ? `${i.features} ${i.geometry} · ${d.purposes[i.purpose]?.label ?? i.purpose}${i.area_km2 ? ` · ${i.area_km2} km²` : ""}` : i.kind}
                {i.located != null && ` · ${i.located} on the map`}
              </td>
              <td><span className={`pill ${i.status === "ok" ? "ok" : i.status === "error" ? "sim" : "warn"}`}>{i.status}</span>{i.reason && <div className="small muted">{i.reason}</div>}</td>
            </tr>
          ))}
          {!items.length && <tr><td colSpan={3} className="muted">Nothing here yet.</td></tr>}
        </tbody>
      </table>
      <h3>Folders</h3>
      <ul className="kv-list small">
        {Object.entries(d?.folders ?? {}).map(([k, t]) => (
          <li key={k}><code>{k}/</code> {t as string}</li>
        ))}
        <li><code>live_cameras/</code> RTSP camera list (name, url, camera_id or lon/lat) for the local model.</li>
      </ul>
    </div>
  );
}

// ------------------------------------------------------------------------------------------ story builder
interface Step {
  id: string;
  title: string;
  module: string;
  say: string;
  screens: Tab[];
  drill?: { kind: string; body?: Record<string, unknown> } | null;
}

export const SCREEN_LABEL: Partial<Record<Tab, string>> = {
  datafolder: "Data Folder", data: "Data Sources", twin: "3D Twin & Layers", areas: "Areas & Facilities", workbench: "Planning Workbench",
  density: "Crowd Density", integration: "Feeds & Integration", va_overview: "VA Overview", va_live: "Live Cameras (local model)",
  va_pro: "Pro Model", live: "CCTV Video Wall", cameras: "Camera Planning", scenarios: "Crowd Simulation", runs: "Simulation Runs", results: "Results",
  compare: "Compare Scenarios", forecast: "Congestion Forecast", traffic: "Traffic & Parking", emergency: "Evacuation", alerts: "Alerts & SOP",
  field: "Field Tasks", command: "Command & Reports", app: "Pilgrim App", lostfound: "Lost & Found", config: "Configuration", overview: "Overview",
};
const DRILLS: { kind: string; label: string; body?: Record<string, unknown> }[] = [
  { kind: "surge", label: "Crowd surge at a ghat", body: { factor: 3, minutes: 25 } },
  { kind: "level", label: "Footfall: extreme", body: { level: "extreme" } },
  { kind: "river_rise", label: "River level rising" },
  { kind: "camera_offline", label: "A camera goes offline" },
  { kind: "unattended_object", label: "Unattended object (VA)" },
  { kind: "lost_child", label: "Lost child reported" },
  { kind: "sos", label: "SOS from the app" },
  { kind: "medical", label: "Medical emergency" },
  { kind: "reset", label: "Clear all drills" },
];

/** The default demonstration: the proposal's PoC plan, told along the platform's functions. */
export const DEFAULT_STORY: Step[] = [
  { id: "s1", title: "Set-up & data check", module: "M8 · M10", screens: ["datafolder", "data"],
    say: "The platform reads the department data as it is: APSAC study-area boundary, layers, camera lists, videos. Everything else is SIM and labelled so." },
  { id: "s2", title: "3D digital twin and layers", module: "M1", screens: ["twin", "areas"],
    say: "Rajamahendravaram in 3D inside the APSAC boundary: ghats, holding areas, parking, roads, utilities, river - every layer with its source." },
  { id: "s3", title: "Real-time intelligence", module: "M2", screens: ["density", "integration"],
    say: "Live counts from the cameras become crowd density per ghat and holding area; feeds (weather, river, AQI) have health and limits." },
  { id: "s4", title: "Camera & video-analytics integration", module: "M11", screens: ["va_live", "va_overview", "va_pro"],
    say: "Three RTSP cameras run on the local model: people, density, vehicles, loitering, falls, bags, counter flow. The Pro model's alerts come in through the webhook; what neither gives stays SIM." },
  { id: "s5", title: "Crowd simulation with actionable outputs", module: "M3", screens: ["scenarios", "results", "forecast"], drill: { kind: "surge", body: { factor: 3, minutes: 25 } },
    say: "A surge at the main ghat: the forecast shows where density crosses 4 p/m² in the next 15-30 minutes and what to do - hold, divert, open an alternate ghat." },
  { id: "s6", title: "Planning temporary infrastructure", module: "M1 · M6", screens: ["workbench", "compare"],
    say: "Move a barricade, add a holding area or a gate, run again and compare: clearance time, peak density and risk side by side." },
  { id: "s7", title: "Traffic, parking & shuttles", module: "M4", screens: ["traffic"],
    say: "Approach corridors (NH-16, NH-216A, Kovvur bridge), parking fill and shuttle loads; a full parking opens the satellite lot." },
  { id: "s8", title: "Emergency & evacuation", module: "M5", screens: ["emergency"], drill: { kind: "river_rise" },
    say: "River rising: the ghat steps are cleared on several routes, with the evacuation time and the holding areas that take the people." },
  { id: "s9", title: "Alerts, SOPs & field response", module: "M7", screens: ["alerts", "field"],
    say: "Each alert has severity, place and an escalation path L1-L5; the SOP steps go as tasks to Police, Health, Fire, SDRF." },
  { id: "s10", title: "Dashboards, video & reports", module: "M9", screens: ["command", "live"],
    say: "Command view for the Collector, the CCTV wall, and reports as PDF / XLSX / CSV / GIS." },
  { id: "s11", title: "Pilgrim app & help desks", module: "M12", screens: ["app", "lostfound"],
    say: "The pilgrim sees ghat crowd levels, routes, alerts and SOS; lost & found cases are matched." },
  { id: "s12", title: "Administration & security", module: "M10", screens: ["config"],
    say: "Users and roles, rules and thresholds, audit trail; the Pro model and data folder are set up here." },
];
const STORE = "pk_story_v2";

function loadStory(): Step[] {
  try {
    const s = JSON.parse(localStorage.getItem(STORE) || "null");
    return Array.isArray(s) && s.length ? s : DEFAULT_STORY;
  } catch {
    return DEFAULT_STORY;
  }
}

export function Story() {
  const { set, site, toast } = useStore();
  const [steps, setSteps] = useState<Step[]>(loadStory);
  const [cur, setCur] = useState(0);
  const [editing, setEditing] = useState<string | null>(null);
  const [done, setDone] = useState<Record<string, boolean>>(() => JSON.parse(localStorage.getItem(STORE + "_done") || "{}"));
  const imp = useRef<HTMLInputElement>(null);
  const save = (s: Step[]) => {
    setSteps(s);
    localStorage.setItem(STORE, JSON.stringify(s));
  };
  const tick = (id: string) => {
    const d = { ...done, [id]: !done[id] };
    setDone(d);
    localStorage.setItem(STORE + "_done", JSON.stringify(d));
  };
  const go = (i: number, screen?: Tab) => {
    const s = steps[i];
    if (!s) return;
    setCur(i);
    if (s.drill && site && !screen) ops.scenario(site.id, s.drill.kind, s.drill.body ?? {}).then((r: any) => r?.text && toast("info", `Drill: ${r.text}`)).catch(() => undefined);
    set({ tab: screen ?? s.screens[0] ?? "story" });
  };
  const upd = (id: string, p: Partial<Step>) => save(steps.map((s) => (s.id === id ? { ...s, ...p } : s)));
  const move = (i: number, d: number) => {
    const s = [...steps];
    const [x] = s.splice(i, 1);
    s.splice(Math.max(0, Math.min(s.length, i + d)), 0, x);
    save(s);
  };
  const exportStory = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(steps, null, 1)], { type: "application/json" }));
    a.download = "pushkaralu_story.json";
    a.click();
  };
  return (
    <div>
      <PageHead code="" title="Demo Story" sub="The demonstration, step by step: what to say, the screens to open and the drill to start. Edit, reorder or add steps; Play opens the step and starts its drill."
        right={
          <span className="row" style={{ gap: 4 }}>
            <button className="small" onClick={() => go(cur)}>▶ Play step {cur + 1}</button>
            <button className="secondary small" disabled={cur <= 0} onClick={() => go(cur - 1)}>‹</button>
            <button className="secondary small" disabled={cur >= steps.length - 1} onClick={() => go(cur + 1)}>›</button>
          </span>
        } />
      <div className="story-line">
        {steps.map((s, i) => (
          <button key={s.id} className={`story-dot ${done[s.id] ? "done" : ""} ${i === cur ? "cur" : ""}`} onClick={() => setCur(i)} title={s.title}>
            {i + 1}
          </button>
        ))}
      </div>
      {steps.map((s, i) => (
        <div key={s.id} className={`story-step ${i === cur ? "cur" : ""}`} onClick={() => setCur(i)}>
          <div className="row spread">
            <b>
              <span className="story-n">{i + 1}</span> {s.title}
            </b>
            <span className="row" style={{ gap: 3 }}>
              <label className="small"><input type="checkbox" checked={!!done[s.id]} onChange={() => tick(s.id)} /> done</label>
              <button className="secondary small" title="Move up" onClick={() => move(i, -1)}>↑</button>
              <button className="secondary small" title="Move down" onClick={() => move(i, 1)}>↓</button>
              <button className="secondary small" onClick={() => setEditing(editing === s.id ? null : s.id)}>{editing === s.id ? "Close" : "Edit"}</button>
            </span>
          </div>
          {editing === s.id ? (
            <div className="story-edit">
              <input value={s.title} onChange={(e) => upd(s.id, { title: e.target.value })} />
              <textarea rows={3} value={s.say} onChange={(e) => upd(s.id, { say: e.target.value })} />
              <div className="task-grid">
                {(Object.keys(SCREEN_LABEL) as Tab[]).map((k) => (
                  <label key={k} className="small">
                    <input type="checkbox" checked={s.screens.includes(k)} onChange={() => upd(s.id, { screens: s.screens.includes(k) ? s.screens.filter((x) => x !== k) : [...s.screens, k] })} /> {SCREEN_LABEL[k]}
                  </label>
                ))}
              </div>
              <label className="small">Drill when played{" "}
                <select value={s.drill?.kind ?? ""} onChange={(e) => upd(s.id, { drill: e.target.value ? DRILLS.find((d) => d.kind === e.target.value) ?? null : null })}>
                  <option value="">none</option>
                  {DRILLS.map((d) => <option key={d.kind + d.label} value={d.kind}>{d.label}</option>)}
                </select>
              </label>
              <button className="secondary small" onClick={() => confirm("Delete this step?") && save(steps.filter((x) => x.id !== s.id))}>Delete step</button>
            </div>
          ) : (
            <>
              <div className="small" style={{ margin: "4px 0" }}>{s.say}</div>
              <div className="row" style={{ gap: 4, flexWrap: "wrap" }}>
                {s.screens.map((k) => (
                  <button key={k} className="secondary small" onClick={(e) => { e.stopPropagation(); go(i, k); }}>{SCREEN_LABEL[k] ?? k} ↗</button>
                ))}
                {s.drill && <span className="pill warn">drill: {DRILLS.find((d) => d.kind === s.drill!.kind)?.label ?? s.drill.kind}</span>}
              </div>
            </>
          )}
        </div>
      ))}
      <div className="row" style={{ gap: 6, marginTop: 8 }}>
        <button className="secondary" onClick={() => save([...steps, { id: `s${Date.now()}`, title: "New step", module: "", say: "", screens: ["overview"] }])}>+ Add step</button>
        <button className="secondary" onClick={exportStory}>Export</button>
        <input ref={imp} type="file" accept=".json" style={{ display: "none" }} onChange={async (e) => { const f = e.target.files?.[0]; if (f) save(JSON.parse(await f.text())); }} />
        <button className="secondary" onClick={() => imp.current?.click()}>Import</button>
        <button className="secondary" onClick={() => confirm("Back to the proposal's default story?") && save(DEFAULT_STORY)}>Reset</button>
      </div>
    </div>
  );
}

export default function VaPages({ tab }: { tab: Tab }) {
  switch (tab) {
    case "va_overview":
      return <VaOverview />;
    case "va_live":
      return <LiveCameras />;
    case "va_pro":
      return <ProModel />;
    case "datafolder":
      return <DataFolder />;
    default:
      return <Story />;
  }
}
