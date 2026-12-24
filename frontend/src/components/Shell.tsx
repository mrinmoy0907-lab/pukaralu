import { useEffect, useMemo, useRef, useState } from "react";
import { basemapFor, BASEMAPS } from "../lib/basemaps";
import { LAYER_GROUPS } from "../lib/colors";
import { ops } from "../ops/api";
import { useOps } from "../ops/store";
import { ROLES, useStore, type Tab } from "../store";
import Icon from "./Icon";
import { signOut } from "../pages/Login";
import { Check } from "./ui";

/** Menu in the order the platform is used (plan -> operate -> analyse -> review), every screen tagged with the
 *  proposal module it delivers (M1-M12). */
export const NAV: { key: Tab; label: string; icon: string; group?: string; code?: string }[] = [
  { key: "story", label: "Story & Demo Run", icon: "usecases", group: "Start", code: "PoC" },
  { key: "overview", label: "Overview", icon: "overview", code: "M9" },
  { key: "density", label: "Crowd Density", icon: "density", group: "Command Centre", code: "M2" },
  { key: "alerts", label: "Alerts & SOP", icon: "bell", code: "M7" },
  { key: "field", label: "Field Tasks", icon: "check", code: "M7" },
  { key: "command", label: "Command & Reports", icon: "reports", code: "M9" },
  { key: "live", label: "CCTV Video Wall", icon: "video", code: "M9" },
  { key: "va_overview", label: "VA Overview", icon: "camera", group: "Video Analytics", code: "M11" },
  { key: "va_live", label: "Live Cameras · Local", icon: "video", code: "M11" },
  { key: "va_pro", label: "Pro Model", icon: "feeds", code: "M8" },
  { key: "cameras", label: "Camera Planning", icon: "camera", code: "M11" },
  { key: "twin", label: "3D Twin & Layers", icon: "layers", group: "Plan & Simulate", code: "M1" },
  { key: "areas", label: "Areas & Facilities", icon: "zones", code: "M1" },
  { key: "workbench", label: "Planning Workbench", icon: "workbench", code: "M1" },
  { key: "scenarios", label: "Crowd Simulation", icon: "scenarios", code: "M3" },
  { key: "runs", label: "Simulation Runs", icon: "runs", code: "M3" },
  { key: "results", label: "Results", icon: "results", code: "M3" },
  { key: "forecast", label: "Congestion Forecast", icon: "forecast", code: "M3" },
  { key: "compare", label: "Scenario Compare & Risk", icon: "compare", code: "M6" },
  { key: "traffic", label: "Traffic & Parking", icon: "car", code: "M4" },
  { key: "emergency", label: "Emergency & Evacuation", icon: "exit", code: "M5" },
  { key: "app", label: "Pilgrim App", icon: "phone", group: "Pilgrim Services", code: "M12" },
  { key: "lostfound", label: "Lost & Found", icon: "person", code: "M12" },
  { key: "datafolder", label: "Data Folder", icon: "data", group: "Data & Integration", code: "M8" },
  { key: "integration", label: "Feeds & Integration", icon: "feeds", code: "M8" },
  { key: "data", label: "Data Sources", icon: "data", code: "M8" },
  { key: "config", label: "Configuration", icon: "admin", group: "Administration", code: "M10" },
  { key: "usecases", label: "Modules M1-M12", icon: "usecases" },
  { key: "admin", label: "About & Limits", icon: "usecases" },
];

export function NavRail({ collapsed }: { collapsed: boolean }) {
  const { tab, set, runs } = useStore();
  const live = useOps((s) => s.live);
  const running = runs.filter((r) => r.status === "running" || r.status === "queued").length;
  const badge: Partial<Record<Tab, number>> = {
    runs: running,
    alerts: live?.alerts?.open ?? 0,
    field: live?.tasks_open ?? 0,
    lostfound: live?.cases_open ?? 0,
  };
  return (
    <nav className={`navrail ${collapsed ? "collapsed" : ""}`}>
      <div className="brand">
        <span className="brand-logo">
          <Icon name="temple" size={22} />
        </span>
        {!collapsed && (
          <span className="brand-name">
            Godavari Pushkaralu 2027
            <small>Web GIS &amp; Digital Twin</small>
          </span>
        )}
      </div>
      {NAV.map((n) => (
        <div key={n.key}>
          {n.group && !collapsed && <div className="nav-group">{n.group}</div>}
          <button className={`nav-item ${tab === n.key ? "active" : ""}`} onClick={() => set({ tab: n.key })} title={n.code ? `${n.code} ${n.label}` : n.label}>
            <Icon name={n.icon} />
            {!collapsed && <span>{n.label}</span>}
            {!collapsed && n.code && <span className="nav-code">{n.code}</span>}
            {(badge[n.key] ?? 0) > 0 && <span className={`nav-badge ${n.key === "alerts" && live?.alerts?.high ? "hot" : ""}`}>{badge[n.key]}</span>}
          </button>
        </div>
      ))}
    </nav>
  );
}

const SCENARIOS: { kind: string; label: string; body?: Record<string, unknown> }[] = [
  { kind: "surge", label: "Crowd surge at a ghat", body: { factor: 3, minutes: 25 } },
  { kind: "level", label: "Footfall: extreme", body: { level: "extreme" } },
  { kind: "level", label: "Footfall: normal", body: { level: "normal" } },
  { kind: "river_rise", label: "River level rising" },
  { kind: "river_normal", label: "River back to normal" },
  { kind: "camera_offline", label: "A camera goes offline" },
  { kind: "camera_online", label: "Cameras back online" },
  { kind: "unattended_object", label: "Unattended object (VA)" },
  { kind: "lost_child", label: "Lost child reported" },
  { kind: "sos", label: "SOS from the app" },
  { kind: "medical", label: "Medical emergency" },
  { kind: "source_outage", label: "Weather feed outage", body: { key: "weather", minutes: 10 } },
  { kind: "reset", label: "Clear all drill scenarios" },
];

/** SIM mela clock: play / pause / speed, and scenario injection for drills and demos. */
export function OpsClock() {
  const site = useStore((s) => s.site);
  const { live, act, zoneId } = useOps();
  const [open, setOpen] = useState(false);
  if (!site || !live) return null;
  const sid = site.id;
  const inject = (sc: (typeof SCENARIOS)[number]) => {
    setOpen(false);
    if (sc.kind === "reset" && !confirm("Clear all active drill scenarios (surge, river, outages)?")) return;
    act(ops.scenario(sid, sc.kind, { zone_id: zoneId ?? undefined, ...(sc.body ?? {}) })).then((r: any) => r?.text && useStore.getState().toast("info", r.text));
  };
  return (
    <div className="ops-clock">
      <span className="pill sim" title={live.sim_note}>
        SIM
      </span>
      <b className="mono">{live.clock}</b>
      <button className="icon-btn" title={live.running ? "Pause" : "Play"} onClick={() => act(ops.clock(sid, { action: live.running ? "pause" : "play" }))}>
        {live.running ? "❚❚" : "▶"}
      </button>
      <select value={live.speed} onChange={(e) => act(ops.clock(sid, { action: "speed", speed: Number(e.target.value) }))} title="Clock speed">
        {[1, 5, 20, 60, 120].map((x) => (
          <option key={x} value={x}>
            {x}×
          </option>
        ))}
      </select>
      <button className="icon-btn" title="Jump 15 minutes" onClick={() => act(ops.clock(sid, { action: "step", seconds: 900 }))}>
        +15m
      </button>
      <div className="dd-wrap">
        <button className="secondary small" onClick={() => setOpen(!open)} title="Inject a drill scenario">
          Drill ▾
        </button>
        {open && (
          <div className="dropdown">
            {SCENARIOS.map((sc) => (
              <button key={sc.label} onClick={() => inject(sc)}>
                {sc.label}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

export function Bell() {
  const live = useOps((s) => s.live);
  const set = useStore((s) => s.set);
  const [open, setOpen] = useState(false);
  const [seen, setSeen] = useState<string | null>(null);
  const notes: any[] = live?.notifications ?? [];
  const last = notes[notes.length - 1]?.id ?? null;
  const unread = seen === last ? 0 : notes.filter((n) => !seen || n.id > seen).length;
  return (
    <div className="dd-wrap">
      <button className="icon-btn bell" onClick={() => (setOpen(!open), setSeen(last))} title="Notifications">
        <Icon name="bell" />
        {unread > 0 && <span className="nav-badge hot">{Math.min(unread, 99)}</span>}
      </button>
      {open && (
        <div className="dropdown notes">
          {[...notes].reverse().map((n) => (
            <button
              key={n.id}
              onClick={() => {
                setOpen(false);
                set({ tab: n.kind === "case" ? "lostfound" : n.kind === "task" ? "field" : n.kind === "layout" ? "areas" : "alerts" });
              }}
            >
              <span className={`sev-dot s-${n.severity}`} /> <span className="muted small">{n.clock?.slice(0, 5)}</span> {n.text}
            </button>
          ))}
          {notes.length === 0 && <div className="muted small" style={{ padding: 8 }}>No notifications.</div>}
        </div>
      )}
    </div>
  );
}

export function TopBar({ onMenu }: { onMenu: () => void }) {
  const { sites, site, selectSite, basemap, role, user } = useStore();
  const bm = basemapFor(basemap);
  return (
    <header className="topbar">
      <button className="icon-btn" onClick={onMenu} aria-label="menu">
        <Icon name="menu" />
      </button>
      <label className="site-select">
        <Icon name="pin" />
        <select value={site?.id ?? ""} onChange={(e) => selectSite(Number(e.target.value))} title="Site / area of interest">
          {sites.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
      </label>
      <div className="topbar-right">
        {site?.is_synthetic ? (
          <span className="pill sim" title="Simulation features are synthetic (not surveyed)">
            SIM <em>Simulated data</em>
          </span>
        ) : (
          <span className="pill real">Imported data</span>
        )}
        {bm.real && <span className="pill map">Real map base</span>}
        <OpsClock />
        <Bell />
        <span className="user-chip" title={ROLES.find((r) => r.key === role)?.label}>
          <Icon name="person" /> {user?.name ?? role} <span className="nav-code">{role}</span>
          <button className="secondary small" onClick={signOut}>Sign out</button>
        </span>
      </div>
    </header>
  );
}

const TOOLS: { key: string; label: string; icon: string; pk?: string }[] = [
  { key: "select", label: "Select", icon: "select" },
  { key: "zone", label: "Draw Zone", icon: "polygon", pk: "zone" },
  { key: "obstacle", label: "Draw Obstruction", icon: "obstruction", pk: "obstacle" },
  { key: "gate", label: "Add Gate", icon: "gate", pk: "gate" },
  { key: "edit", label: "Edit", icon: "edit" },
  { key: "delete", label: "Delete", icon: "trash" },
];

export function MapToolbar({ onDelete }: { onDelete: () => void }) {
  const { view, set, features, drawType, editMode, selected, meta, site } = useStore();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<"" | "layers" | "more" | "search">("");
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const h = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen("");
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, []);
  const hits = useMemo(() => {
    const s = q.trim().toLowerCase();
    if (!s) return [];
    return features.filter((f) => `${f.properties.name ?? ""} ${f.id} ${f.properties.pk_type}`.toLowerCase().includes(s)).slice(0, 12);
  }, [q, features]);
  const activeTool = drawType ? TOOLS.find((t) => t.pk === drawType)?.key ?? "more" : editMode ? "edit" : "select";

  function tool(k: string) {
    if (k === "select") set({ drawType: null, editMode: false });
    else if (k === "edit") set({ drawType: null, editMode: !editMode, view: "2d" });
    else if (k === "delete") onDelete();
    else {
      const t = TOOLS.find((x) => x.key === k);
      set({ drawType: t?.pk ?? null, editMode: false, view: "2d", pendingGeometry: null });
    }
  }

  return (
    <div className="map-toolbar" ref={ref}>
      <div className="seg">
        <button className={view === "2d" ? "active" : ""} onClick={() => set({ view: "2d" })}>
          2D
        </button>
        <button className={view === "3d" ? "active" : ""} onClick={() => set({ view: "3d", drawType: null, editMode: false })}>
          3D
        </button>
      </div>
      <div className="search">
        <Icon name="search" />
        <input placeholder="Search locations, zones…" value={q} onChange={(e) => (setQ(e.target.value), setOpen("search"))} onFocus={() => setOpen("search")} />
        {open === "search" && hits.length > 0 && (
          <div className="dropdown search-results">
            {hits.map((f) => (
              <button
                key={String(f.id)}
                onClick={() => {
                  set({ selected: String(f.id), focus: { fid: String(f.id), ts: Date.now() } });
                  setOpen("");
                  setQ(f.properties.name ?? String(f.id));
                }}
              >
                <b>{f.properties.name ?? f.id}</b> <span className="muted small">{meta?.feature_types[f.properties.pk_type]?.label}</span>
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="tools">
        {TOOLS.map((t) => (
          <button
            key={t.key}
            className={`tool ${activeTool === t.key ? "active" : ""}`}
            onClick={() => tool(t.key)}
            disabled={(t.key === "delete" || t.key === "edit") && !selected}
            title={t.label}
          >
            <Icon name={t.icon} />
            <span>{t.label}</span>
          </button>
        ))}
        <div className="dd-wrap">
          <button className={`tool ${activeTool === "more" ? "active" : ""}`} onClick={() => setOpen(open === "more" ? "" : "more")} title="Other feature types">
            <Icon name="more" />
            <span>More</span>
          </button>
          {open === "more" && meta && (
            <div className="dropdown more-menu">
              {Object.entries(meta.feature_types).map(([k, ft]) => (
                <button key={k} onClick={() => (set({ drawType: k, editMode: false, view: "2d", pendingGeometry: null }), setOpen(""))}>
                  {ft.label} <span className="muted small">{ft.geom}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
      <div className="dd-wrap right">
        <button className="tool" onClick={() => setOpen(open === "layers" ? "" : "layers")}>
          <Icon name="layers" />
          <span>Layers</span>
        </button>
        {open === "layers" && <LayersMenu onClose={() => setOpen("")} />}
      </div>
      <button className="tool" title="Zoom to site" onClick={() => site && features[0] && set({ focus: { fid: String(features.find((f) => f.properties.pk_type === "plaza" || f.properties.pk_type === "ghat")?.id ?? features[0].id), ts: Date.now() } })}>
        <Icon name="locate" />
      </button>
    </div>
  );
}

export function LayersMenu({ onClose }: { onClose: () => void }) {
  const { hiddenGroups, set, basemap, baseLayers, overlays, site, terrain } = useStore();
  const a = site?.assets ?? {};
  return (
    <div className="dropdown layers-menu">
      <div className="dd-head">
        <b>Map Layers</b>
        <button className="icon-btn" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      <div className="dd-sub">Operational layers</div>
      {LAYER_GROUPS.map((g) => (
        <Check key={g.key} label={g.label} checked={!hiddenGroups[g.key]} onChange={(v) => set({ hiddenGroups: { ...hiddenGroups, [g.key]: !v } })} />
      ))}
      <div className="dd-sub">Simulation overlays</div>
      <Check label="Animated agents" checked={overlays.agents} onChange={(v) => set({ overlays: { ...overlays, agents: v } })} />
      <Check label="Density heatmap" checked={overlays.density} onChange={(v) => set({ overlays: { ...overlays, density: v } })} />
      <Check label="Corridor flows (macroscopic)" checked={overlays.flows} onChange={(v) => set({ overlays: { ...overlays, flows: v } })} />
      <Check label="Bottleneck markers" checked={overlays.bottlenecks} onChange={(v) => set({ overlays: { ...overlays, bottlenecks: v } })} />
      <div className="dd-sub">Base layers</div>
      {BASEMAPS.map((b) => (
        <label key={b.key} className="check">
          <input type="radio" name="basemap" checked={basemap === b.key} onChange={() => set({ basemap: b.key })} /> {b.label}
        </label>
      ))}
      <Check label={`Ortho imagery (${a.imagery?.length ?? 0})`} checked={baseLayers.imagery} onChange={(v) => set({ baseLayers: { ...baseLayers, imagery: v } })} />
      <Check label="3D buildings (extruded footprints)" checked={baseLayers.buildings} onChange={(v) => set({ baseLayers: { ...baseLayers, buildings: v } })} />
      <Check label={`3D Tiles (${(a.tilesets?.length ?? 0) + (site?.tileset_url ? 1 : 0)})`} checked={baseLayers.tiles3d} onChange={(v) => set({ baseLayers: { ...baseLayers, tiles3d: v } })} />
      <Check label={`3D models (${a.models?.length ?? 0})`} checked={baseLayers.models} onChange={(v) => set({ baseLayers: { ...baseLayers, models: v } })} />
      <Check
        label={`LiDAR / DTM terrain ${a.terrain_url ? "(quantized mesh)" : terrain ? "(DEM)" : "(none loaded)"}`}
        checked={baseLayers.terrain}
        onChange={(v) => set({ baseLayers: { ...baseLayers, terrain: v } })}
      />
    </div>
  );
}

export function SnappingCard() {
  const { snapping, set, drawType, editMode } = useStore();
  if (!drawType && !editMode) return null;
  const s = (k: keyof typeof snapping) => (v: boolean) => set({ snapping: { ...snapping, [k]: v } });
  return (
    <div className="float-card snapping">
      <b>Snapping & Validation</b>
      <Toggle label="Snap to corridors / roads" on={snapping.roads} onChange={s("roads")} />
      <Toggle label="Snap to river edge" on={snapping.river} onChange={s("river")} />
      <Toggle label="Prevent overlap" on={snapping.preventOverlap} onChange={s("preventOverlap")} />
      <Toggle label="Show topology errors" on={snapping.showTopology} onChange={s("showTopology")} />
    </div>
  );
}

function Toggle({ label, on, onChange }: { label: string; on: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="toggle">
      <span>{label}</span>
      <input type="checkbox" checked={on} onChange={(e) => onChange(e.target.checked)} />
      <i />
    </label>
  );
}
