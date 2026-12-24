import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import "cesium/Build/Cesium/Widgets/widgets.css";
import "ol/ol.css";
import "./styles.css";
import App from "./App";
import Standalone from "./ops/Standalone";
import Login, { signedIn, type SignedIn } from "./pages/Login";
import { ROLES, useStore } from "./store";

// Cesium loads workers and assets from here (copied by scripts/copy-cesium.mjs).
(window as unknown as { CESIUM_BASE_URL: string }).CESIUM_BASE_URL = "/cesium";

function enter(u: SignedIn) {
  const r = ROLES.find((x) => x.key === u.role);
  useStore.setState({ role: u.role, user: u, ...(r ? { tab: r.home } : {}) } as any);
}

function Gate() {
  const [u, setU] = useState<SignedIn | null>(() => {
    const s = signedIn();
    if (s) enter(s);
    return s;
  });
  if (!u)
    return (
      <Login
        onDone={(x) => {
          enter(x);
          setU(x);
        }}
      />
    );
  return <App />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {location.hash.startsWith("#/wall") ? <Standalone route="wall" /> : location.hash.startsWith("#/app") ? <Standalone route="app" /> : <Gate />}
  </StrictMode>,
);
