/** Live-operations state: the SIM mela clock, live zones/cameras/alerts, and the ops map layers. */
import { create } from "zustand";
import { useStore } from "../store";
import { ops } from "./api";
export { USER_TYPES, type UserType } from "./users";

export type OpsLayerKey = "zones" | "cameras" | "cones" | "blind" | "vehicles" | "alerts" | "roads" | "lots" | "people";

interface OpsState {
  live: any | null;
  zonesGeo: any | null;
  coverage: any | null;
  traffic: any | null;
  forecast: any | null;
  zoneId: string | null;
  layers: Record<OpsLayerKey, boolean>;
  tick: number;
  error: string | null;
  replayAt: number | null; // when set, the map shows a replay snapshot instead of the live state
  replay: any | null;
  hazard: any | null; // S4 incident hazard polygon + access route for the map
  placeVideo: string | null; // video id waiting for a map click to become a camera
  roadDens: any | null; // road density from a video camera (segments for the map)
  set: (p: Partial<OpsState>) => void;
  refresh: () => Promise<void>;
  loadCoverage: (include?: string) => Promise<void>;
  loadTraffic: () => Promise<void>;
  loadForecast: () => Promise<void>;
  act: <T>(p: Promise<T>, ok?: string) => Promise<T | null>;
}

export const useOps = create<OpsState>((set, get) => ({
  live: null,
  zonesGeo: null,
  coverage: null,
  traffic: null,
  forecast: null,
  zoneId: null,
  layers: { zones: true, cameras: true, cones: false, blind: false, vehicles: true, alerts: true, roads: false, lots: true, people: true },
  tick: 0,
  error: null,
  replayAt: null,
  replay: null,
  hazard: null,
  placeVideo: null,
  roadDens: null,
  set: (p) => set(p as any),
  refresh: async () => {
    const { site, role } = useStore.getState();
    if (!site) return;
    try {
      const live = await ops.state(site.id, role);
      const patch: Partial<OpsState> = { live, tick: get().tick + 1, error: null };
      if (!get().zonesGeo || get().zonesGeo.site_id !== site.id) patch.zonesGeo = { ...(await ops.zonesGeo(site.id)), site_id: site.id };
      set(patch);
    } catch (e) {
      set({ error: String((e as Error).message ?? e) });
    }
  },
  loadCoverage: async (include = "all") => {
    const s = useStore.getState().site;
    if (s) set({ coverage: await ops.coverage(s.id, include) });
  },
  loadTraffic: async () => {
    const s = useStore.getState().site;
    if (s) set({ traffic: await ops.trafficLive(s.id) });
  },
  loadForecast: async () => {
    const s = useStore.getState().site;
    if (s) set({ forecast: await ops.forecast(s.id) });
  },
  act: async (p, ok) => {
    try {
      const r = await p;
      if (ok) useStore.getState().toast("success", ok);
      get().refresh();
      return r;
    } catch (e) {
      useStore.getState().fail(e, "Action failed");
      return null;
    }
  },
}));

/** Site id shortcut for pages (they only render once a site is loaded). */
export function useSid(): number {
  return useStore((s) => s.site?.id ?? 0);
}

export const BAND_COLOR: Record<string, string> = { normal: "#16a34a", crowded: "#f59e0b", critical: "#dc2626", unknown: "#94a3b8" };
export const BAND_LABEL: Record<string, string> = { normal: "Normal", crowded: "Crowded", critical: "Critical", unknown: "Not measured" };
export const SEV_COLOR: Record<string, string> = { low: "#64748b", medium: "#d97706", high: "#dc2626" };

export function fmt(n: number | null | undefined, d = 0): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "–";
  return n.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d });
}
