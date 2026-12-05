import { useEffect, useState } from "react";
import { useStore } from "../store";
import { PilgrimApp } from "./PilgrimApp";
import { VideoWall } from "./WatchPages";

/** Full-screen routes outside the console: #/wall (ICCC video wall) and #/app (pilgrim phone app). */
export default function Standalone({ route }: { route: "wall" | "app" }) {
  const init = useStore((s) => s.init);
  const site = useStore((s) => s.site);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    init().then(() => setReady(true));
  }, [init]);
  if (!ready || !site) return <div className="loading">Loading…</div>;
  return route === "wall" ? <VideoWall /> : <PilgrimApp />;
}
