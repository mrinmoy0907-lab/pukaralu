import { useEffect, useMemo, useRef, useState } from "react";
import { basemapFor, BASEMAPS } from "../lib/basemaps";
import { LAYER_GROUPS } from "../lib/colors";
import { ops } from "../ops/api";
import { useOps } from "../ops/store";
import { ROLES, useStore, type Tab } from "../store";
import Icon from "./Icon";
import { signOut } from "../pages/Login";
import { Check } from "./ui";

type NavItem = { key: Tab; label: string; icon: string };
type NavGroup = { group: string; icon: string; who?: string; kind?: "dept" | "func"; items: Tab[] };

/** Every screen once, with its name and icon. */
export const SCREENS = Object.fromEntries(
  ([
    ["story", "Demo Story", "usecases"], ["overview", "Overview", "overview"], ["density", "Crowd Density", "density"],
    ["alerts", "Alerts & SOP", "bell"], ["field", "Field Tasks", "check"], ["command", "Command & Reports", "reports"],
    ["live", "CCTV Video Wall", "video"], ["va_overview", "VA Overview", "camera"], ["va_live", "Live Cameras", "video"],
    ["va_pro", "Pro Model", "feeds"], ["cameras", "Camera Planning", "camera"], ["twin", "3D Twin & Layers", "layers"],
    ["areas", "Ghats, Areas & Facilities", "zones"], ["workbench", "Planning Workbench", "workbench"], ["scenarios", "Crowd Simulation", "scenarios"],
    ["runs", "Simulation Runs", "runs"], ["results", "Simulation Results", "results"], ["forecast", "Congestion Forecast", "forecast"],
    ["compare", "Scenario Comparison", "compare"], ["traffic", "Traffic & Parking", "car"], ["emergency", "Emergency & Evacuation", "exit"],
    ["app", "Pilgrim App", "phone"], ["lostfound", "Lost & Found", "person"], ["datafolder", "Data Folder", "data"],
    ["integration", "Feeds & Integration", "feeds"], ["data", "Data Sources", "data"], ["config", "Configuration", "admin"],
    ["usecases", "Platform Modules", "usecases"], ["admin", "About & Limits", "usecases"],
  ] as [Tab, string, string][]).map(([key, label, icon]) => [key, { key, label, icon }]),
) as Record<Tab, NavItem>;

/** By function: what the screen does. */
export const NAV_FUNC: NavGroup[] = [
  { group: "Command Centre", icon: "overview", items: ["overview", "density", "alerts", "field", "command", "live"] },
  { group: "Video Analytics", icon: "camera", items: ["va_overview", "va_live", "va_pro", "cameras"] },
  { group: "Crowd Management", icon: "density", items: ["scenarios", "runs", "results", "forecast", "compare"] },
  { group: "Traffic & Parking", icon: "car", items: ["traffic"] },
  { group: "Emergency & Evacuation", icon: "exit", items: ["emergency"] },
  { group: "3D Twin & Planning", icon: "layers", items: ["twin", "areas", "workbench"] },
  { group: "Pilgrim Services", icon: "phone", items: ["app", "lostfound"] },
  { group: "Data & Integration", icon: "data", items: ["datafolder", "integration", "data"] },
  { group: "Administration", icon: "admin", items: ["config", "admin"] },
  { group: "Guides", icon: "usecases", items: ["story", "usecases"] },
];

/** By Pushkaralu phase: before, during and after the event, with each department's screens inside. */
export const NAV_PERIOD: { period: string; note: string; icon: string; groups: NavGroup[] }[] = [
  { period: "Pre-Pushkaralu", note: "Plan & prepare", icon: "calc", groups: [
    { kind: "dept", group: "GPMA & Town Planning", who: "Ghats, holding areas, facilities", icon: "zones", items: ["twin", "areas", "workbench"] },
    { kind: "dept", group: "Police", who: "Crowd plan, cameras, rehearsal", icon: "person", items: ["scenarios", "runs", "results", "compare", "cameras"] },
    { kind: "dept", group: "Traffic Police & APSRTC", who: "Corridors, parking, shuttles", icon: "car", items: ["traffic", "forecast"] },
    { kind: "dept", group: "Disaster Management & SDRF", who: "River, evacuation readiness", icon: "exit", items: ["emergency"] },
    { kind: "func", group: "Data & system set-up", who: "ICCC administrator", icon: "data", items: ["datafolder", "data", "integration", "va_live", "va_pro", "config"] },
  ] },
  { period: "During Pushkaralu", note: "Operate live", icon: "overview", groups: [
    { kind: "dept", group: "Police & Ghat in-charge", who: "Crowd, ghats, field response", icon: "person", items: ["density", "forecast", "alerts", "field"] },
    { kind: "dept", group: "Traffic Police & APSRTC", who: "Roads, parking, shuttles", icon: "car", items: ["traffic"] },
    { kind: "dept", group: "Disaster Management & Irrigation", who: "River level, evacuation", icon: "exit", items: ["emergency", "alerts"] },
    { kind: "dept", group: "Help desks & Pilgrims", who: "Lost & found, pilgrim app", icon: "phone", items: ["lostfound", "app"] },
    { kind: "func", group: "Command centre", who: "ICCC operators · Commander", icon: "overview", items: ["overview", "density", "alerts", "command", "live"] },
  ] },
  { period: "Video Analytics", note: "Local · Pro · Simulated", icon: "camera", groups: [
    { kind: "func", group: "Video analytics", who: "ICCC · Police IT", icon: "camera", items: ["va_overview", "va_live", "va_pro", "live", "cameras"] },
  ] },
  { period: "Post-Pushkaralu", note: "Review & hand over", icon: "reports", groups: [
    { kind: "func", group: "Debrief & reports", who: "All departments", icon: "reports", items: ["command", "results", "compare"] },
    { kind: "func", group: "Accuracy & audit", who: "ICCC administrator", icon: "check", items: ["forecast", "admin"] },
  ] },
  { period: "Guides", note: "How it works", icon: "usecases", groups: [
    { kind: "func", group: "Guides", who: "Everyone", icon: "usecases", items: ["story", "usecases"] },
  ] },
];
export const NAV: NavItem[] = Object.values(SCREENS);

function lsGet<T>(k: string, d: T): T {
  try {
    const v = localStorage.getItem(k);
    return v ? (JSON.parse(v) as T) : d;
  } catch {
    return d;
  }
}

type Grp = NavGroup & { id: string; head: { period: string; note: string; icon: string } | null; sub: string | null };

export function NavRail({ collapsed }: { collapsed: boolean }) {
  const { tab, set, runs } = useStore();
  const live = useOps((s) => s.live);
  const running = runs.filter((r) => r.status === "running" || r.status === "queued").length;
  const badge: Partial<Record<Tab, number>> = { runs: running, alerts: live?.alerts?.open ?? 0, field: live?.tasks_open ?? 0, lostfound: live?.cases_open ?? 0 };
  const [mode, setModeS] = useState<"period" | "type">(() => lsGet("pk_navmode", "period"));
  const setMode = (m: "period" | "type") => {
    setModeS(m);
    localStorage.setItem("pk_navmode", JSON.stringify(m));
  };
  const groups: Grp[] = useMemo(() => {
    if (mode === "type") return NAV_FUNC.map((g) => ({ ...g, id: g.group, head: null, sub: null }));
    return NAV_PERIOD.flatMap((p) =>
      p.groups.map((g, i) => ({
        ...g,
        id: `${p.period} · ${g.group}`,
        head: i === 0 ? p : null,
        sub: p.groups.length > 1 && (i === 0 || p.groups[i - 1].kind !== g.kind) ? (g.kind === "dept" ? "Department use cases" : "Portal functions") : null,
      })),
    );
  }, [mode]);
  const here = groups.find((g) => g.items.includes(tab))?.id;
  const [open, setOpen] = useState<Record<string, boolean>>(() =>
    lsGet("pk_navopen", { "Command Centre": true, "During Pushkaralu · Command centre": true, "Guides · Guides": true, Guides: true }),
  );
  useEffect(() => {
    if (here && !open[here]) setOpen((o) => ({ ...o, [here]: true }));
  }, [here]);
  const flip = (id: string) => {
    const v = { ...open, [id]: !open[id] };
    setOpen(v);
    localStorage.setItem("pk_navopen", JSON.stringify(v));
  };
  const [q, setQ] = useState("");
  const hits = useMemo(() => {
    const k = q.trim().toLowerCase();
    if (!k) return null;
    return NAV.filter((n) => `${n.label} ${NAV_FUNC.find((g) => g.items.includes(n.key))?.group ?? ""}`.toLowerCase().includes(k));
  }, [q]);
  const item = (n: NavItem, key: string) => (
    <button key={key} className={`nav-item ${tab === n.key ? "active" : ""}`} onClick={() => set({ tab: n.key })} title={n.label}>
      <Icon name={n.icon} />
      {!collapsed && <span>{n.label}</span>}
      {(badge[n.key] ?? 0) > 0 && <span className={`nav-badge ${n.key === "alerts" && live?.alerts?.high ? "hot" : ""}`}>{badge[n.key]}</span>}
    </button>
  );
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
      {!collapsed && (
        <>
          <div className="nav-mode">
            <button className={mode === "period" ? "on" : ""} onClick={() => setMode("period")}>By event phase</button>
            <button className={mode === "type" ? "on" : ""} onClick={() => setMode("type")}>By function</button>
          </div>
          <div className="nav-search">
            <Icon name="search" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Find a function…"
              aria-label="Find a function"
              onKeyDown={(e) => {
                if (e.key === "Enter" && hits?.length) {
                  set({ tab: hits[0].key });
                  setQ("");
                }
                if (e.key === "Escape") setQ("");
              }}
            />
          </div>
        </>
      )}
      {hits
        ? hits.map((n) => item(n, n.key))
        : groups.map((g) => {
            const isOpen = collapsed || open[g.id];
            return (
              <div key={g.id} className={`nav-grp ${g.id === here ? "here" : ""}`}>
                {g.head && !collapsed && (
                  <div className="nav-period">
                    <Icon name={g.head.icon} />
                    <b>{g.head.period}</b>
                    <small>{g.head.note}</small>
                  </div>
                )}
                {g.sub && !collapsed && <div className="nav-sub">{g.sub}</div>}
                {!collapsed && (
                  <button className="nav-gh" onClick={() => flip(g.id)} aria-expanded={!!isOpen}>
                    <Icon name={g.icon} />
                    <span className="nav-gt">
                      {g.group}
                      {g.who && <small>{g.who}</small>}
                    </span>
                    <span className={`chev ${isOpen ? "on" : ""}`}>›</span>
                  </button>
                )}
                {isOpen && g.items.map((k) => item(SCREENS[k], `${g.id}-${k}`))}
              </div>
            );
          })}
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
          <Icon name="person" /> {user?.name ?? role}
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
