import { lazy, Suspense } from "react";
import type { Tab } from "../store";

const Act = lazy(() => import("./ActPages"));
const Connect = lazy(() => import("./ConnectPages"));
const Watch = lazy(() => import("./WatchPages"));
const Predict = lazy(() => import("./PredictPages"));
const See = lazy(() => import("./SeePages"));
const App = lazy(() => import("./PilgrimApp"));
const Poc = lazy(() => import("../poc/PocPages"));

/** The live-operations pages (14 AMNEX use cases), loaded on demand. */
export function ActPagesLazy({ tab }: { tab: Tab }) {
  return <Suspense fallback={<div className="muted">Loading…</div>}>{pick(tab)}</Suspense>;
}

function pick(tab: Tab) {
  switch (tab) {
    case "twin":
    case "areas":
      return <See tab={tab} />;
    case "cameras":
    case "live":
      return <Watch tab={tab} />;
    case "density":
    case "lostfound":
    case "integration":
      return <Connect tab={tab} />;
    case "traffic":
    case "forecast":
    case "emergency":
      return <Predict tab={tab} />;
    case "alerts":
    case "field":
    case "command":
    case "config":
      return <Act tab={tab} />;
    case "poc":
    case "poc_m0":
    case "poc_m1":
    case "poc_m2":
    case "poc_reg":
      return <Poc tab={tab} />;
    case "app":
      return <App tab={tab} />;
    default:
      return null;
  }
}
