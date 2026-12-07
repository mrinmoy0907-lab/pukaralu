/** Client for the live-operations API (/api/ops, /api/app). Every live value it returns is SIMULATED in this PoC. */
import { req } from "../api";

const o = (sid: number, p: string) => `/api/ops/${sid}${p}`;
const qs = (q: Record<string, string | number | undefined | null>) => {
  const s = Object.entries(q).filter(([, v]) => v !== undefined && v !== null && v !== "").map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&");
  return s ? `?${s}` : "";
};

export const ops = {
  userTypes: () => req<any>("GET", "/api/ops/user-types"),
  state: (sid: number, role: string) => req<any>("GET", o(sid, `/state${qs({ role })}`)),
  clock: (sid: number, body: Record<string, unknown>) => req<any>("POST", o(sid, "/clock"), body),
  scenario: (sid: number, kind: string, body: Record<string, unknown> = {}) => req<any>("POST", o(sid, `/scenario/${kind}`), body),
  reload: (sid: number) => req<any>("POST", o(sid, "/reload")),
  zone: (sid: number, zid: string) => req<any>("GET", o(sid, `/zones/${zid}`)),
  zonesGeo: (sid: number) => req<any>("GET", o(sid, "/zones-geo")),
  // C1 / C2
  coverage: (sid: number, include = "all") => req<any>("GET", o(sid, `/coverage${qs({ include })}`)),
  nearest: (sid: number, lon: number, lat: number, limit = 6) => req<any>("GET", o(sid, `/cameras/nearest${qs({ lon, lat, limit })}`)),
  frameUrl: (sid: number, cam: string, tick: number) => o(sid, `/cameras/${cam}/frame.svg?k=${tick}`),
  snapshotUrl: (sid: number, ref: string) => o(sid, `/${ref.startsWith("snapshot/") ? ref : `snapshot/${ref}.svg`}`),
  autoPlace: (sid: number) => req<any>("POST", o(sid, "/cameras/auto-place")),
  wall: (sid: number) => req<any>("GET", o(sid, "/wall")),
  setWall: (sid: number, tiles: (string | null)[]) => req<any>("PUT", o(sid, "/wall"), { tiles }),
  // your own video as a camera feed (VA on the clip) and the road density it implies
  videos: (sid: number) => req<any>("GET", o(sid, "/videos")),
  video: (sid: number, vid: string) => req<any>("GET", o(sid, `/videos/${vid}`)),
  uploadVideo: (sid: number, file: File, name: string, sampleFps = 2) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("name", name);
    fd.append("sample_fps", String(sampleFps));
    return req<any>("POST", o(sid, "/videos"), fd);
  },
  deleteVideo: (sid: number, vid: string) => req<any>("DELETE", o(sid, `/videos/${vid}`)),
  videoFrameUrl: (sid: number, vid: string, idx: number) => o(sid, `/videos/${vid}/frames/${String(idx)}.jpg`),
  videoSourceUrl: (sid: number, vid: string) => o(sid, `/videos/${vid}/source`),
  placeVideoCamera: (sid: number, vid: string, body: Record<string, unknown>) => req<any>("POST", o(sid, `/videos/${vid}/camera`), body),
  roadDensity: (sid: number, q: Record<string, string | number | undefined>) => req<any>("GET", o(sid, `/road-density${qs(q)}`)),
  // A1
  alerts: (sid: number, status?: string, role?: string) => req<any>("GET", o(sid, `/alerts${qs({ status, role })}`)),
  newAlert: (sid: number, role: string, body: Record<string, unknown>) => req<any>("POST", o(sid, `/alerts${qs({ role })}`), body),
  alertAction: (sid: number, aid: string, action: string, role: string, body: Record<string, unknown> = {}) =>
    req<any>("POST", o(sid, `/alerts/${aid}/${action}${qs({ role })}`), body),
  tasks: (sid: number, role?: string, agency?: string) => req<any>("GET", o(sid, `/tasks${qs({ role, agency })}`)),
  taskAction: (sid: number, tid: string, action: string, role: string, body: Record<string, unknown> = {}) =>
    req<any>("POST", o(sid, `/tasks/${tid}/${action}${qs({ role })}`), body),
  // D12 configuration
  config: (sid: number, name: string) => req<any>("GET", o(sid, `/config/${name}`)),
  putConfig: (sid: number, name: string, body: unknown) => req<any>("PUT", o(sid, `/config/${name}`), body),
  resetConfig: (sid: number, name: string) => req<any>("POST", o(sid, `/config/reset/${name}`)),
  // I2
  cases: (sid: number) => req<any>("GET", o(sid, "/cases")),
  newCase: (sid: number, role: string, body: Record<string, unknown>) => req<any>("POST", o(sid, `/cases${qs({ role })}`), body),
  casePhoto: (sid: number, cid: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<any>("POST", o(sid, `/cases/${cid}/photo`), fd);
  },
  caseAction: (sid: number, cid: string, action: string, role: string, body: Record<string, unknown> = {}) =>
    req<any>("POST", o(sid, `/cases/${cid}/${action}${qs({ role })}`), body),
  vaEvents: (sid: number) => req<any>("GET", o(sid, "/va-events")),
  // I3
  sources: (sid: number) => req<any>("GET", o(sid, "/sources")),
  testSource: (sid: number, source: unknown, sample: unknown) => req<any>("POST", o(sid, "/sources/test"), { source, sample }),
  addSource: (sid: number, source: unknown) => req<any>("POST", o(sid, "/sources"), source),
  deleteSource: (sid: number, key: string) => req<any>("DELETE", o(sid, `/sources/${key}`)),
  // S3
  forecast: (sid: number) => req<any>("GET", o(sid, "/forecast")),
  zoneForecast: (sid: number, zid: string) => req<any>("GET", o(sid, `/forecast/${zid}`)),
  detailedForecast: (sid: number, body: Record<string, unknown>) => req<any>("POST", o(sid, "/forecast/detailed"), body),
  // S2
  trafficRun: (sid: number, body: Record<string, unknown>) => req<any>("POST", o(sid, "/traffic/run"), body),
  trafficLive: (sid: number) => req<any>("GET", o(sid, "/traffic/live")),
  trafficPlan: (sid: number, plan: unknown) => req<any>("POST", o(sid, "/traffic/plan"), plan),
  // S4
  emergency: (sid: number, body: Record<string, unknown>) => req<any>("POST", o(sid, "/emergency"), body),
  sops: (sid: number) => req<any>("GET", o(sid, "/sops")),
  saveSop: (sid: number, body: Record<string, unknown>) => req<any>("POST", o(sid, "/sops"), body),
  // A2
  dashboard: (sid: number, role: string) => req<any>("GET", o(sid, `/dashboard${qs({ role })}`)),
  replay: (sid: number, frm?: string, to?: string, step_s = 300) => req<any>("GET", o(sid, `/replay${qs({ frm, to, step_s })}`)),
  reportUrl: (sid: number, fmt: string, role: string) => o(sid, `/reports/daily.${fmt}${qs({ role })}`),
  // V1 / V2
  search: (sid: number, q: string) => req<any>("GET", o(sid, `/search${qs({ q })}`)),
  card: (sid: number, fid: string) => req<any>("GET", o(sid, `/card/${fid}`)),
  gaps: (sid: number) => req<any>("GET", o(sid, "/facilities/gaps")),
  layouts: (sid: number) => req<any>("GET", o(sid, "/layouts")),
  saveLayout: (sid: number, body: Record<string, unknown>) => req<any>("POST", o(sid, "/layouts"), body),
  compareLayouts: (sid: number, a: string, b: string) => req<any>("GET", o(sid, `/layouts/compare${qs({ a, b })}`)),
  publishLayout: (sid: number, key: string) => req<any>("POST", o(sid, `/layouts/${key}/publish`)),
  // A3
  appHome: (sid: number, lon?: number, lat?: number) => req<any>("GET", `/api/app/${sid}/home${qs({ lon, lat })}`),
  appSos: (sid: number, body: Record<string, unknown>) => req<any>("POST", `/api/app/${sid}/sos`, body),
  appMissing: (sid: number, body: Record<string, unknown>) => req<any>("POST", `/api/app/${sid}/missing`, body),
};
