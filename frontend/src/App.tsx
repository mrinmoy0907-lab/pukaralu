import { lazy, Suspense, useEffect, useState } from "react";
import { api } from "./api";
import AboutPanel from "./components/AboutPanel";
import ComparePanel from "./components/ComparePanel";
import DataPanel from "./components/DataPanel";
import ErrorBoundary from "./components/ErrorBoundary";
import Icon from "./components/Icon";
import LayersPanel from "./components/LayersPanel";
import { OverviewPage, ReportsPage, UseCasesPage } from "./components/Pages";
import { ActPagesLazy } from "./ops/lazy";
import ResultsPanel from "./components/ResultsPanel";
import RunsPanel from "./components/RunsPanel";
import ScenarioPanel from "./components/ScenarioPanel";
import { MapToolbar, NavRail, SnappingCard, TopBar } from "./components/Shell";
import Timeline from "./components/Timeline";
import { RightPanel, ZoneRegister, ZonesGuide } from "./components/Zones";
import { useOps } from "./ops/store";
import { featureById, useStore } from "./store";

const CesiumView = lazy(() => import("./components/CesiumView"));
const PlanMap = lazy(() => import("./components/PlanMap"));
const LiveMap = lazy(() => import("./components/LiveMap"));
/** screens that edit the layout keep the drawing map; every other screen shows the twin map */
const EDIT_TABS = new Set(["workbench", "areas", "zones"]);

function Page() {
  const tab = useStore((s) => s.tab);
  switch (tab) {
    case "overview":
      return <OverviewPage />;
    case "usecases":
      return <UseCasesPage />;
    case "workbench":
      return <LayersPanel />;
    case "zones":
      return <ZonesGuide />;
    case "scenarios":
      return <ScenarioPanel />;
    case "runs":
      return <RunsPanel />;
    case "results":
      return <ResultsPanel />;
    case "compare":
      return <ComparePanel />;
    case "data":
      return <DataPanel />;
    case "reports":
      return <ReportsPage />;
    case "admin":
      return <AboutPanel />;
    default:
      return <ActPagesLazy tab={tab} />;
  }
}

/** Poll the live SIM state every 2 s while a site is open. */
function useOpsPolling() {
  const sid = useStore((s) => s.site?.id);
  const role = useStore((s) => s.role);
  useEffect(() => {
    if (!sid) return;
    useOps.setState({ zonesGeo: null, coverage: null, traffic: null, forecast: null, replay: null, replayAt: null, hazard: null, zoneId: null });
    const { refresh, loadCoverage, loadTraffic } = useOps.getState();
    refresh();
    loadCoverage().catch(() => undefined);
    loadTraffic().catch(() => undefined);
    let n = 0;
    const id = setInterval(() => {
      refresh();
      if (++n % 15 === 0) loadTraffic().catch(() => undefined);
    }, 2000);
    return () => clearInterval(id);
  }, [sid, role]);
  // camera / layout edits change the coverage
  const features = useStore((s) => s.features);
  useEffect(() => {
    if (sid && useOps.getState().coverage) useOps.getState().loadCoverage().catch(() => undefined);
  }, [features]);
}

export default function App() {
  const { init, tab, view, activeRun, compare, toasts, selected, features, site, set, reloadFeatures, fail } = useStore();
  const [navCollapsed, setNavCollapsed] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(true);
  useEffect(() => {
    init();
  }, [init]);
  useOpsPolling();

  const split = view === "split" && compare.a && compare.b;
  const editing = EDIT_TABS.has(tab);
  const timelineRuns = split ? [compare.a!, compare.b!] : activeRun ? [activeRun] : [];

  async function onDelete() {
    const f = featureById(features, selected);
    if (!f || !site || !confirm(`Delete ${f.properties.name ?? f.id}?`)) return;
    try {
      await api.deleteFeature(site.id, String(f.id));
      set({ selected: null, areaCalc: null });
      await reloadFeatures();
    } catch (e) {
      fail(e, "Deleting feature");
    }
  }

  return (
    <div className="app">
      <NavRail collapsed={navCollapsed} />
      <div className="main-col">
        <TopBar onMenu={() => setNavCollapsed(!navCollapsed)} />
        <div className="workspace">
          {sheetOpen && (
            <section className={`sheet ${["story", "va_overview", "va_live", "va_pro", "datafolder"].includes(tab) ? "wide" : ""}`}>
              <Page />
            </section>
          )}
          <button className="sheet-toggle" onClick={() => setSheetOpen(!sheetOpen)} title={sheetOpen ? "Hide panel" : "Show panel"}>
            {sheetOpen ? "‹" : "›"}
          </button>
          <div className="map-area">
            {!split && editing && <MapToolbar onDelete={onDelete} />}
            <SnappingCard />
            <div className="views">
              <ErrorBoundary label="The map" key={editing ? view : "twin"}>
                <Suspense fallback={<div className="loading">Loading map…</div>}>
                  {split ? (
                    <div className="split">
                      <CesiumView key="a" runId={compare.a} syncId="a" title="Baseline" />
                      <CesiumView key="b" runId={compare.b} syncId="b" title="Alternative" />
                    </div>
                  ) : !editing ? (
                    <LiveMap runId={activeRun} />
                  ) : view === "2d" ? (
                    <PlanMap runId={activeRun} />
                  ) : (
                    <CesiumView key="main" runId={activeRun} />
                  )}
                </Suspense>
              </ErrorBoundary>
              {!split && <RightPanel />}
            </div>
            {tab === "zones" && !split && <ZoneRegister />}
            {split && (
              <button className="exit-split" onClick={() => set({ view: "3d" })}>
                <Icon name="close" /> Exit comparison view
              </button>
            )}
            <Timeline runIds={timelineRuns} />
          </div>
        </div>
      </div>
      <div className="toasts">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`}>
            {t.text}
            {t.details?.map((d, i) => (
              <div key={i} className="small">
                {d}
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
