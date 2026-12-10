/** Client for the corridor POC API (/api/poc). Every value it returns is SIMULATED unless the server says otherwise ("tag"). */
import { req } from "../api";

const p = (sid: number, s = "") => `/api/poc/${sid}${s}`;

export type Scn = "m0" | "m1" | "m2";

export interface RunBody {
  input?: Record<string, unknown>;
  whatif?: Record<string, unknown>;
  crowd?: boolean;
  crowd_engine?: "macro_ctm" | "jupedsim";
  use_live?: boolean;
}

export const poc = {
  overview: (sid: number) => req<any>("GET", p(sid)),
  layers: (sid: number) => req<any>("GET", p(sid, "/layers")),
  run: (sid: number, sc: Scn, body: RunBody = {}) => req<any>("POST", p(sid, `/run/${sc}`), body),
  sensitivity: (sid: number, body: Record<string, unknown>) => req<any>("POST", p(sid, "/sensitivity"), body),
  buses: (sid: number, clock: string) => req<any>("GET", p(sid, `/buses?clock=${encodeURIComponent(clock)}`)),
  feeds: (sid: number) => req<any[]>("GET", p(sid, "/feeds")),
  feed: (sid: number, key: string, limit = 200) => req<any>("GET", p(sid, `/feeds/${key}?limit=${limit}`)),
  act: (sid: number, sc: Scn, body: RunBody = {}) => req<any>("POST", p(sid, "/act"), { scenario: sc, ...body }),
  url: (sid: number, file: string) => p(sid, `/${file}`),
  // VA accuracy (hand counts on uploaded clips)
  videos: (sid: number) => req<any[]>("GET", `/api/ops/${sid}/videos`),
  video: (sid: number, vid: string) => req<any>("GET", `/api/ops/${sid}/videos/${vid}`),
  frameUrl: (sid: number, vid: string, i: number) => `/api/ops/${sid}/videos/${vid}/frames/${i}.jpg`,
  handcounts: (sid: number, vid: string) => req<any>("GET", `/api/ops/${sid}/videos/${vid}/handcounts`),
  addHandcount: (sid: number, vid: string, body: { frame: number; count: number; condition?: string | null; by?: string }) =>
    req<any>("POST", `/api/ops/${sid}/videos/${vid}/handcounts`, body),
  evaluate: (sid: number, vid: string) => req<any>("POST", `/api/ops/${sid}/videos/${vid}/accuracy`),
  accuracy: (sid: number) => req<any>("GET", `/api/ops/${sid}/accuracy`),
  health: (sid: number, vid: string) => req<any>("POST", `/api/ops/${sid}/videos/${vid}/health`),
  calibrate: (sid: number, vid: string, points: { img: number[]; lonlat: number[] }[]) => req<any>("POST", `/api/ops/${sid}/videos/${vid}/calibration`, { points }),
  ground: (sid: number, vid: string, frame: number) => req<any>("GET", `/api/ops/${sid}/videos/${vid}/ground?frame=${frame}`),
  vehicles: (sid: number, vid: string) => req<any>("POST", `/api/ops/${sid}/videos/${vid}/vehicles`),
};
