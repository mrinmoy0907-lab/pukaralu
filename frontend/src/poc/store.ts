/** POC state: the scenario results, what-if inputs and the map overlay the POC pages draw on the 2D plan. */
import { create } from "zustand";
import { req } from "../api";
import { useStore } from "../store";
import { poc, type RunBody, type Scn } from "./api";

export type MapLayer = "circulation" | "hotspots" | "buses" | "bottlenecks";

interface PocState {
  sid: number | null;
  overview: any | null;
  circulation: any | null; // baseline-day circulation map (GeoJSON) for the map before any run
  res: Partial<Record<Scn, any>>;
  body: Record<Scn, RunBody>;
  busy: Scn | null;
  error: string | null;
  layers: Record<MapLayer, boolean>;
  hotspotsOf: string | null; // which crowd result the map shows (m0 | m1 | m2:no_action | m2:with_plan)
  buses: any[] | null;
  fitReq: { what: "corridor" | "precinct"; ts: number } | null;
  pick: ((lonlat: [number, number]) => void) | null; // a map click goes here instead of selecting (camera alignment)
  ground: any | null; // camera footprint, placed persons and calibration points for the map
  set: (p: Partial<PocState>) => void;
  load: (sid: number) => Promise<void>;
  run: (sc: Scn) => Promise<void>;
}

export const usePoc = create<PocState>((set, get) => ({
  sid: null,
  overview: null,
  circulation: null,
  res: {},
  body: { m0: { input: {}, whatif: {} }, m1: { input: {}, whatif: {} }, m2: { input: {}, whatif: {} } },
  busy: null,
  error: null,
  layers: { circulation: true, hotspots: true, buses: true, bottlenecks: true },
  hotspotsOf: null,
  buses: null,
  fitReq: null,
  pick: null,
  ground: null,
  set: (p) => set(p as any),
  load: async (sid) => {
    if (get().sid === sid && get().overview) return;
    set({ sid, overview: null, circulation: null, res: {}, error: null, buses: null, hotspotsOf: null });
    try {
      set({ overview: await poc.overview(sid) });
      req<any>("GET", poc.url(sid, "circulation.geojson")).then((c) => get().sid === sid && set({ circulation: c })).catch(() => undefined);
    } catch (e: any) {
      set({ error: e?.message ?? String(e) });
    }
  },
  run: async (sc) => {
    const sid = get().sid;
    if (!sid) return;
    set({ busy: sc, error: null });
    try {
      const r = await poc.run(sid, sc, get().body[sc]);
      set({ res: { ...get().res, [sc]: r }, hotspotsOf: sc === "m2" ? "m2:no_action" : sc });
    } catch (e: any) {
      set({ error: e?.message ?? String(e) });
      useStore.getState().fail(e, `Running ${sc.toUpperCase()}`);
    } finally {
      set({ busy: null });
    }
  },
}));

/** Crowd-simulation result currently selected for the map. */
export function crowdFor(res: Partial<Record<Scn, any>>, key: string | null): any | null {
  if (!key) return null;
  const [sc, variant] = key.split(":");
  const c = res[sc as Scn]?.crowd;
  if (!c) return null;
  return variant ? c[variant] : c;
}
