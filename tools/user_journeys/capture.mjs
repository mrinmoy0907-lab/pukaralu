// Captures the screenshots for docs/user-journeys.pdf by driving the real application.
//
//   1. start the API (port 8000) and the Vite dev server (port 5173) on a fresh database
//   2. node tools/user_journeys/capture.mjs        (from the repository root; needs `npx playwright install chromium`)
//   3. node tools/user_journeys/build_pdf.mjs
//
// The journeys use the bundled SIM DATA sites. Every screenshot shows simulated data.
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const require = createRequire(join(dirname(fileURLToPath(import.meta.url)), "../../frontend/package.json"));
const { chromium } = require("playwright");
// use a preinstalled Chromium when the frontend's Playwright has no matching browser download (PK_CHROMIUM overrides)
const { existsSync } = await import("node:fs");
const executablePath = process.env.PK_CHROMIUM || (existsSync("/opt/pw-browsers/chromium") ? "/opt/pw-browsers/chromium" : undefined);

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const UI = process.env.PK_UI ?? "http://127.0.0.1:5173";
const API = process.env.PK_API ?? "http://127.0.0.1:8000";
const OUT = join(ROOT, "docs", "journeys");
mkdirSync(join(OUT, "img"), { recursive: true });

const api = async (method, path, body) => {
  const r = await fetch(API + path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${await r.text()}`);
  return r.status === 204 ? null : r.json();
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ------------------------------------------------------------------ prepare data and runs
const sites = await api("GET", "/api/sites");
const real = sites.find((s) => s.name.startsWith("SIM DATA layout on real map"));
const offshore = sites.find((s) => s.name.startsWith("SYNTHETIC demonstration"));
const scen = await api("GET", `/api/sites/${real.id}/scenarios`);
const byPreset = Object.fromEntries(scen.map((s) => [s.preset, s]));
const want = [
  ["normal", "jupedsim"],
  ["peak_bathing", "jupedsim"],
  ["holding_overcrowded", "macro_ctm"],
  ["blocked_corridor", "macro_ctm"],
  ["evacuation", "macro_ctm"],
];
const runs = {};
const existing = await api("GET", `/api/runs?site_id=${real.id}`);
for (const [preset, engine] of want) {
  const done = existing.find((r) => r.scenario_id === byPreset[preset].id && r.engine === engine && r.status === "completed");
  runs[preset] = done ?? (await api("POST", `/api/scenarios/${byPreset[preset].id}/runs`, { engine }));
}
console.log("waiting for simulations ...");
for (;;) {
  const st = await Promise.all(Object.values(runs).map((r) => api("GET", `/api/runs/${r.id}`)));
  if (st.every((r) => ["completed", "failed", "cancelled"].includes(r.status))) {
    st.forEach((r) => r.status !== "completed" && console.warn("run not completed:", r.name, r.error));
    break;
  }
  await sleep(5000);
}

// make the script re-runnable: remove the zone drawn by a previous capture
for (const f of (await api("GET", `/api/sites/${real.id}/features`)).features)
  if (f.properties.name === "Main Ghat Sector") await api("DELETE", `/api/sites/${real.id}/features/${encodeURIComponent(f.id)}`);
const feats = (await api("GET", `/api/sites/${real.id}/features`)).features;
const bbox = (fid) => {
  const f = feats.find((x) => x.id === fid);
  const c = JSON.stringify(f.geometry.coordinates).match(/-?\d+\.?\d*/g).map(Number);
  let w = 999, s = 999, e = -999, n = -999;
  for (let i = 0; i < c.length; i += 2) {
    w = Math.min(w, c[i]); e = Math.max(e, c[i]); s = Math.min(s, c[i + 1]); n = Math.max(n, c[i + 1]);
  }
  return { w, s, e, n };
};

// ------------------------------------------------------------------ browser helpers
const browser = await chromium.launch({ executablePath, args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
const page = await browser.newPage({ viewport: { width: 1600, height: 900 } });
page.on("pageerror", (e) => console.warn("pageerror", e.message));
page.setDefaultTimeout(60000);
const journeys = [];
const save = () => writeFileSync(join(OUT, "journeys.json"), JSON.stringify({ generated: new Date().toISOString(), journeys }, null, 1));
let cur = null;
let n = 0;

async function goto(q, wait = 3500) {
  // "load", not "networkidle": map tiles may be retried forever when offline
  await page.goto(`${UI}/?${q}`, { waitUntil: "load", timeout: 120000 });
  await page.waitForSelector(".navrail", { timeout: 60000 });
  if (q.includes("run=")) await page.waitForSelector(".kpis", { timeout: 180000 });
  await page.waitForTimeout(wait);
}
async function shot(title, caption, focus) {
  n += 1;
  const file = `${cur.id}_${cur.steps.length + 1}.jpg`;
  await page.waitForTimeout(800);
  await page.screenshot({ path: join(OUT, "img", file), type: "jpeg", quality: 78, timeout: 180000 });
  const step = { title, caption, img: `img/${file}` };
  // close-up of the panel where the action happens (readable in print)
  if (focus) {
    const el = page.locator(focus).first();
    if (await el.count()) {
      const d = file.replace(".jpg", "_d.jpg");
      await el.screenshot({ path: join(OUT, "img", d), type: "jpeg", quality: 85, timeout: 60000 });
      step.detail = `img/${d}`;
    }
  }
  cur.steps.push(step);
  console.log(`  ${cur.id} step ${cur.steps.length}: ${title}`);
}
function journey(id, title, roles, goal) {
  save();
  cur = { id, title, roles, goal, steps: [] };
  journeys.push(cur);
  console.log(id, title);
}
async function mapClick(lon, lat, dbl = false) {
  const px = await page.evaluate(([x, y]) => window.__pkToPixel(x, y), [lon, lat]);
  const box = await page.locator(".plan-map").boundingBox();
  if (dbl) await page.mouse.dblclick(box.x + px[0], box.y + px[1]);
  else await page.mouse.click(box.x + px[0], box.y + px[1]);
  await page.waitForTimeout(300);
}
async function setTime(t) {
  await page.waitForSelector(".scrub input", { timeout: 120000 }); // the timeline renders after the KPIs
  await page.evaluate((tt) => {
    const r = document.querySelector(".scrub input");
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    set.call(r, String(tt));
    r.dispatchEvent(new Event("input", { bubbles: true }));
  }, t);
  await page.waitForTimeout(2500);
}
const btn = (name) => page.getByRole("button", { name, exact: false }).first();
const openSection = async (title) => {
  const s = page.locator(`details.section:has(> summary:has-text("${title}"))`).first();
  // force: software WebGL can starve animation frames, which Playwright's stability check waits for
  if ((await s.getAttribute("open")) === null) await s.locator("summary").click({ force: true });
  await s.scrollIntoViewIfNeeded({ timeout: 5000 }).catch(() => {});
};

const S = real.id;
const M_LAT = 1 / 110540;
const M_LON = 1 / (111320 * Math.cos((real.origin[1] * Math.PI) / 180));
const [olon, olat] = real.origin;

// ================================================================== AMNEX use cases (V1 ... A3)
// PK_SKIP_AMNEX=1 re-captures only the planning journeys and keeps the AMNEX ones from journeys.json
const O = (p) => `/api/ops/${S}${p}`;
if (process.env.PK_SKIP_AMNEX) {
  const prev = JSON.parse(readFileSync(join(OUT, "journeys.json"), "utf8")).journeys;
  journeys.push(...prev.filter((j) => !j.id.startsWith("P-") && j.id !== "OVERVIEW"));
} else {
// Live operations on the SIM world: the clock is paused and stepped so every screenshot is reproducible.
const clock = (action, seconds) => api("POST", O("/clock"), { action, ...(seconds ? { seconds } : {}) });
const drill = (kind, body = {}) => api("POST", O(`/scenario/${kind}`), body);
const opsGo = (role, tab, view = "3d", wait = 5000, extra = "") => goto(`site=${S}&role=${role}&tab=${tab}&view=${view}${extra}`, wait);
const sheetTo = async (text) => {
  const el = page.locator(".sheet").getByText(text, { exact: false }).first();
  if (await el.count()) await el.scrollIntoViewIfNeeded({ timeout: 5000 }).catch(() => {});
  await page.waitForTimeout(500);
};
const sheetTop = () => page.evaluate(() => document.querySelector(".sheet")?.scrollTo(0, 0));

await clock("pause");
await drill("reset");
await drill("level", { level: "peak" });
// run the SIM morning to 06:45 (crowd builds up from 04:30)
{
  const st = await api("GET", O("/state"));
  const target = 6.75 * 3600;
  if (st.t < target) await clock("step", Math.round(target - st.t));
}

journey("V1", "3D Digital Twin, layer by layer", ["U1", "U4", "U5"], "A geospatially enabled 3D twin of the event area, with configurable layers, 2D/3D views and object-level navigation.");
await opsGo("U1", "twin", "3d", 9000);
await shot("Open the 3D twin", "The operator's twin opens in 3D: terrain, river, ghats, roads and live layers (zone density, cameras, alerts) in one scene; SIM figures show where the crowd is.", ".sheet");
await page.locator(".sheet input").first().fill("Main Ghat bathing");
await page.waitForTimeout(1500);
await page.locator(".sheet .list-item").first().click().catch(() => {});
await page.waitForTimeout(4500);
await shot("Search and info card", "Search flies to the ghat and opens its card: area, usable area, steps, safe capacity, live density band and count, cameras and nearby facilities with walking distance.", ".sheet .card");
await page.locator(".seg button", { hasText: "2D" }).click();
await page.waitForTimeout(3500);
await shot("Same layers in 2D", "2D / 3D toggle keeps the same layers and selection; base maps, DTM, 3D buildings and glTF models are switched in the panel.", ".sheet");

journey("V2", "Area, zones & facilities", ["U5", "U1", "U4"], "Zone register with safe capacities, facility gaps by walking distance, and plan layouts that can be compared and published.");
await opsGo("U5", "areas", "2d", 5000);
await shot("Zone register", "Each zone shows gross and usable area (water, stalls and barricades removed) and the safe capacity at the configured density.", ".sheet");
await sheetTo("gap");
await shot("Facility gaps", "Facility gaps: zones where the walk to the nearest toilet, drinking water, medical post or help desk exceeds the norm.", ".sheet");
await sheetTo("ompare");
await shot("Layouts A/B and publish", "The planner saves the current layout, compares two layouts (added / removed / changed features) and publishes the approved one to the field teams and the app.", ".sheet");

journey("C1", "Camera planning & coverage", ["U5", "U11"], "Plan camera positions from the twin so every ghat and choke point is seen; find blind spots before installation.");
await opsGo("U5", "cameras", "2d", 7000);
await shot("Coverage and blind spots", "Viewshed of each camera on the DTM; covered share per zone and blind spots in red.", ".sheet");
await btn("Propose cameras for uncovered areas").click().catch(() => {});
await page.waitForTimeout(5000);
await shot("Propose cameras", "Proposed cameras for uncovered areas are added as 'planned' and the coverage is recomputed; the register exports as CSV / GeoJSON for the Camera SI.", ".sheet");

journey("C2", "Live camera overlay", ["U1", "U11"], "See camera feeds on the twin with VA counts, raise incidents from a camera and report camera faults to the SI.");
await opsGo("U1", "live", "3d", 7000);
await shot("Camera tiles with VA count", "Each tile shows the (SIM) camera frame, VA head-count and density band; clicking a tile flies the twin to the camera.", ".sheet");
await drill("camera_offline");
await clock("step", 60);
await page.waitForTimeout(4000);
await shot("Camera goes offline", "An offline camera is flagged; the operator reports the fault to the Camera SI (U11) with one click, which creates a ticket.", ".sheet");
await api("PUT", O("/wall"), { tiles: ["CAM-05", "CAM-06", "CAM-07", "CAM-01"] });
await page.goto(`${UI}/?site=${S}#/wall`, { waitUntil: "load" });
await page.waitForTimeout(6000);
await shot("Video wall", "#/wall: the ICCC video wall with the cameras the operator sent to it (main ghat and plaza).");

journey("I1", "VA crowd density", ["U1", "U2"], "Turn VA counts into density bands per area and sector, on the map and on charts, with replay of the day.");
await opsGo("U1", "density", "3d", 9000);
await shot("Density on the twin", "Zone colours and 3D pilgrim figures follow the density bands (comfortable / crowded / critical); the panel lists zones by density.", ".sheet");
await drill("surge", { zone_id: "bath_main", factor: 3, minutes: 25 });
await clock("step", 900);
await page.waitForTimeout(5000);
await shot("Surge turns critical", "A SIM surge at the main ghat drives density over the critical limit; the zone turns red and an alert is raised.", ".sheet");
await page.locator(".seg button", { hasText: "2D" }).click();
await page.waitForTimeout(3500);
await sheetTo("Replay");
await btn("Load").click().catch(() => {});
await page.waitForTimeout(2500);
await shot("2D map and replay", "The same bands in 2D; Replay loads today's snapshots so the operator can scrub back through the morning.", ".sheet");

journey("I2", "Lost person & unattended object", ["U8", "U1", "U3"], "Register missing persons, match them against VA sightings and close the case when found.");
await opsGo("U8", "lostfound", "2d", 5000);
await page.locator(".sheet input[placeholder=Name]").fill("Lakshmi (SIM)");
await page.locator(".sheet input[placeholder=Age]").fill("7");
await page.locator(".sheet textarea").first().fill("Girl, yellow frock, speaks Telugu");
await page.locator(".sheet select").nth(2).selectOption({ index: 1 }).catch(() => {});
await shot("Open a case", "The help desk opens a case with description, last-seen zone and an optional photo (deleted when the case closes).", ".sheet");
await btn("Open case & start search").click();
await clock("step", 600);
await page.waitForTimeout(5000);
await shot("Matches and actions", "SIM VA sightings near the last-seen zone are offered as matches; the desk confirms, assigns a field officer and marks the person found.", ".sheet");

journey("I3", "ICCC & department feeds", ["U10", "U1"], "Connect department feeds (VA, VMS, weather, river level, parking) and watch their health.");
await opsGo("U10", "integration", "2d", 5000);
await shot("Feed register and health", "Every source with its last update, freshness limit and status; webhook URL for push feeds.", ".sheet");
await drill("source_outage", { key: "weather", minutes: 30 });
await clock("step", 1200); // stale after 3 missed 5-min updates
await page.waitForTimeout(4000);
await shot("Feed outage", "A feed that stops sending is marked stale and raises a 'feed limit' alert so the ICCC knows the data on screen is old.", ".sheet");
await page.locator("details.card > summary", { hasText: "Manual / CSV" }).click({ force: true });
await sheetTo("Manual / CSV");
await shot("Manual and CSV counts", "Where no feed exists, counts can be typed in or uploaded as CSV; they are labelled with their source.", ".sheet");

journey("S1", "Crowd simulation (planning)", ["U5", "U2"], "Simulate crowd movement for planned scenarios (normal day, peak snan, closures, evacuation) before the event.");
await goto(`site=${S}&role=U5&tab=scenarios&view=3d`, 5000);
await shot("Scenario presets", "Presets generated from the site's own zones, gates and corridors; every arrival, route and restriction is editable.", ".sheet");
await goto(`site=${S}&run=${runs.peak_bathing.id}&tab=results&view=3d&t=1000`, 8000);
await setTime(1000);
await shot("Agent-based result", "JuPedSim agents and the density heatmap for the peak-snan scenario; KPIs and bottlenecks in the panel.", ".kpis");

journey("S2", "Traffic & parking", ["U7", "U4"], "Compare two traffic and parking plans for the day and apply the better one.");
await opsGo("U7", "traffic", "2d", 6000);
await shot("Live traffic and parking", "Road links and parking lots with SIM load; the panel shows lot occupancy and queues.", ".sheet");
await btn("Compare A vs B").click();
await page.waitForSelector("text=Running…", { state: "detached", timeout: 180000 }).catch(() => {});
await page.waitForTimeout(3000);
await sheetTo("A (current) vs B");
await shot("Plan A vs plan B", "Plan B opens the satellite lots earlier: vehicles turned away, peak queue and walk distance compared; 'Apply plan B live' makes it the live plan.", ".sheet");

journey("S3", "Congestion forecast (15–30 min)", ["U1", "U2"], "Forecast density per zone for the next 15–30 minutes and warn before a zone turns critical.");
await opsGo("U2", "forecast", "3d", 7000);
await shot("Forecast per zone", "Each zone's density now and in 15 and 30 minutes with a confidence band; zones forecast to turn critical are listed first.", ".sheet");
await sheetTo("chart");
await shot("Forecast chart", "History, nowcast and forecast with the comfortable / crowded / critical limits; a SIM planning run can be shown alongside.", ".sheet");

journey("S4", "Evacuation & emergency", ["U2", "U4", "U6"], "Simulate an evacuation from the live crowd and get exits, clearance time and the emergency access route.");
await opsGo("U2", "emergency", "3d", 5000);
await page.locator(".sheet select").first().selectOption("bath_main").catch(() => {});
await page.locator(".sheet select").nth(1).selectOption("stampede").catch(() => {});
await shot("Configure the incident", "Incident zone, type and hazard radius; the crowd is taken from the live counts (I1).", ".sheet");
await btn("Simulate evacuation").click();
for (let i = 0; i < 90; i++) {
  if ((await page.locator(".sheet .card .chip, .sheet .card .status").allInnerTexts()).some((t) => /completed|failed/i.test(t))) break;
  if (await page.getByText("completed", { exact: false }).count()) break;
  await page.waitForTimeout(2000);
}
await page.waitForTimeout(2000);
await shot("Clearance and access route", "The run reports affected zones, closed corridors and the access route for ambulances / fire; 'Open results' shows clearance time per exit.", ".sheet");

journey("A1", "Alerts, recommended actions & SOP", ["U1", "U2", "U3", "U6"], "A rule raises the alert with SOP actions; the operator sends it, the supervisor approves, field teams acknowledge and close.");
await opsGo("U1", "alerts", "3d", 6000);
await page.locator(".sheet .list-item").first().click();
await page.waitForTimeout(1500);
await shot("Alert with SOP actions", "The operator (U1) sees the alert, the rule and the SOP's recommended actions by agency; actions can be ticked off or added.", ".sheet");
await btn("Send").click().catch(() => {});
await page.waitForTimeout(2500);
await shot("Sent for approval", "Critical alerts need supervisor approval: the alert waits as 'pending approval' with an audit log entry.", ".sheet");
{
  for (const a of (await api("GET", O("/alerts?status=open"))).alerts)
    if (a.status === "pending_approval") await api("POST", O(`/alerts/${a.id}/approve?role=U2`));
}
await opsGo("U2", "alerts", "3d", 6000);
await page.locator(".seg button", { hasText: "active" }).click().catch(() => {});
await page.waitForTimeout(1500);
await page.locator(".sheet .list-item", { hasText: "Active" }).first().click().catch(() => {});
await page.waitForTimeout(1500);
await shot("Approved, tasks out", "The supervisor (U2) approves; tasks go to police, medical and other agencies with an acknowledge timer, and an advisory goes to the app.", ".sheet");
await opsGo("U3", "field", "2d", 5000);
await shot("Field officer tasks", "The field officer (U3) sees the task with location, acknowledges it and marks it done; un-acknowledged tasks escalate.", ".sheet");

journey("A2", "Command dashboard & reports", ["U4", "U2"], "One screen for the Mela Officer: footfall, hot zones, open alerts by agency, response times and the daily report.");
await opsGo("U4", "command", "3d", 7000);
await shot("Command dashboard", "Footfall, snan completed, hot zones, open alerts, response times by agency and alerts per hour.", ".sheet");
await sheetTo("eport");
await shot("Daily report", "Daily situation report as PDF / CSV, generated from the same live data.", ".sheet");

journey("A3", "Pilgrim mobile app", ["U9", "U8"], "Tell pilgrims in their language which ghats are comfortable, push advisories, and take SOS and missing-person reports.");
await opsGo("U9", "app", "2d", 6000);
await shot("App preview in the console", "Ghat status in plain words, advisories from approved alerts, nearby facilities, SOS and missing-person report.", ".phone");
const phone = await browser.newPage({ viewport: { width: 400, height: 820 } });
await phone.goto(`${UI}/?site=${S}#/app`, { waitUntil: "load" });
await phone.waitForTimeout(4000);
await phone.locator("header select").selectOption("te").catch(() => {});
await phone.waitForTimeout(1500);
{
  const file = `${cur.id}_${cur.steps.length + 1}.jpg`;
  await phone.screenshot({ path: join(OUT, "img", file), type: "jpeg", quality: 82 });
  cur.steps.push({ title: "Phone app in Telugu", caption: "#/app on a phone, switched to Telugu: the app's own labels are translated (draft, needs native-speaker review); advisory texts are shown as the ICCC wrote them.", img: `img/${file}`, portrait: true });
  n += 1;
}
await phone.close();
await drill("reset");
await clock("pause");

}

// ------------------------------------------------------------------ P-01
journey("P-01", "Zone and walkable-area setup", ["U5", "U3"], "Define operational zones and calculate usable crowd area (excluding water, stalls and barricades).");
await goto(`site=${S}&tab=zones&view=2d`);
await page.locator(".map-toolbar button", { hasText: "Layers" }).click();
await shot("Turn on layers", "U5 opens Layers: operational layers (zones, walkable areas, obstructions, barricades, gates) and base layers (real map, ortho imagery, 3D buildings, DTM).", '.layers-menu');
await page.keyboard.press("Escape");
await page.mouse.click(900, 600);
await btn("Draw Zone").click();
const z = [
  // inside Police Sector 1 (x -15..60 m), drawn as its child zone
  [olon - 12 * M_LON, olat - 80 * M_LAT],
  [olon + 54 * M_LON, olat - 80 * M_LAT],
  [olon + 54 * M_LON, olat + 30 * M_LAT],
  [olon - 12 * M_LON, olat + 30 * M_LAT],
];
await mapClick(...z[0]);
await mapClick(...z[1]);
await mapClick(...z[2]);
await shot("Draw zone boundary", "U5 clicks Draw Zone and traces the boundary on the map; snapping to corridors and the river edge is on, overlaps are prevented.", '.snapping');
await mapClick(...z[3], true);
await page.getByLabel("Zone name *", { exact: true }).fill("Main Ghat Sector");
await page.getByLabel("Owner department *", { exact: true }).selectOption("Mela Administration");
await page.getByLabel("Parent zone", { exact: true }).selectOption({ label: "Sector 1 - Ghat front" });
await page.getByLabel("Type", { exact: true }).selectOption("ghat");
await page.getByLabel("Valid from", { exact: true }).fill("2026-10-10T00:00");
await page.getByLabel("Valid to", { exact: true }).fill("2026-10-31T23:59");
await page.getByLabel("Description", { exact: true }).fill("Main ghat sector used for routine bathing and rituals (SIM DATA example).");
await shot("Fill zone properties", "U5 fills name, parent zone, type, owner department, validity dates and description.", '.side-panel');
await page.locator(".side-panel").getByRole("button", { name: "Save" }).click();
await page.waitForSelector(".area-card", { timeout: 30000 });
await shot("Recalculate walkable area", "Net walkable area = gross area − water − obstructions (stalls) − barricades + DTM step surface; topology is checked.", '.area-card');
// U3 reviews: changing the user type opens its home screen, so reopen the zone register as U3
await goto(`site=${S}&role=U3&tab=zones&view=2d`);
await page.waitForSelector(".register-table", { timeout: 60000 });
for (const name of ["Main Ghat Sector", "Holding Area West", "Holding Area East", "Ghat front plaza"]) {
  await page.locator(".register-table tr", { hasText: name }).first().locator("input[type=checkbox]").check();
}
await page.getByLabel("Approved by *", { exact: true }).fill("Zone in-charge (U3)");
await page.getByLabel("Approval remarks", { exact: true }).fill("Zone boundaries and owner departments verified.");
await page.getByLabel("Effective from", { exact: true }).fill("2026-10-10");
await page.getByLabel("Effective to", { exact: true }).fill("2026-10-31");
await shot("Review and confirm", "U3 reviews the zone register and owner departments, sets the effective period and clicks Confirm & Activate.", '.approval');
await btn("Confirm & Activate").click();
await page.waitForTimeout(2500);
await shot("Zones active", "The selected zones are active; the approval record (approver, remarks, period) is stored with each zone.", '.register-table');

// ------------------------------------------------------------------ P-02
journey("P-02", "Load surveyed GIS, DTM and 3D models", ["U5", "U4"], "Copy surveyed vectors, DTM/DEM, 3D Tiles, glTF models and orthophotos into data/sites/<site>/ and load them.");
await goto(`site=${offshore.id}&tab=data&view=2d`);
await shot("Data folder", "Each site has a folder under data/sites with vector/, dem/, terrain/, tiles3d/, models/, imagery/ and an optional site.json manifest.", '.sheet details.section');
await btn("Scan data folder").click();
await page.waitForTimeout(4000);
await shot("Scan data folder", "Scan data folder (or restart, or scan_data_windows.bat) imports new and changed files; unchanged files are skipped.", '.sheet details.section');
await openSection("Site & data provenance");
await page.locator("details.section:has(> summary:has-text(\"Site & data provenance\"))").scrollIntoViewIfNeeded({ timeout: 5000 }).catch(() => {});
await shot("Provenance and licences", "Every dataset is recorded with licence, attribution, synthetic/surveyed flags, source CRS and SHA-256.", 'details.section:has(> summary:has-text("Site & data provenance"))');
await goto(`site=${offshore.id}&tab=overview&view=3d`, 6000);
await page.locator(".map-toolbar button", { hasText: "Layers" }).click();
await shot("Verify in 3D", "The DTM drives the 3D terrain; Layers toggles ortho imagery, 3D buildings, 3D Tiles, glTF models and terrain.", '.layers-menu');

// ------------------------------------------------------------------ P-03
journey("P-03", "Corridors, gates and network check", ["U5"], "Draw pedestrian corridors and gates and verify that the walkable network is connected.");
await goto(`site=${S}&tab=workbench&view=2d`);
await btn("More").click();
await shot("Choose a feature type", "Planning Workbench: Select, Draw Zone, Draw Obstruction, Add Gate, Edit, Delete; More… lists corridors, holding areas, ghats, barricades and all other types.", '.more-menu');
await page.locator(".more-menu button", { hasText: "Pedestrian corridor" }).click();
const h = bbox("hold_e");
await mapClick(h.e + 2 * M_LON, (h.s + h.n) / 2);
await mapClick(h.e + 60 * M_LON, (h.s + h.n) / 2, true);
await page.getByLabel("Name *", { exact: true }).fill("New link to east road");
await page.getByLabel("Width", { exact: true }).fill("5");
await shot("Draw corridor and set attributes", "A corridor centre-line is drawn; width, direction (one-way), surface (stairs/ramps) and emergency-only are set as attributes.", '.side-panel');
await page.locator(".side-panel").getByRole("button", { name: "Discard" }).click();
await page.getByLabel("Pedestrian network (nodes/links)", { exact: true }).check();
await page.waitForTimeout(2500);
await shot("Show the pedestrian network", "The network derived from corridors, gates and areas is shown with node/link statistics and connectivity warnings.", 'details.section:has(> summary:has-text("Simulation overlays"))');
await page.locator(".search input").fill("Temple street");
await page.locator(".search-results button").first().click();
await page.waitForTimeout(1500);
await shot("Inspect and edit", "Search finds a feature and flies to it; the inspector shows capacity (1.22 p/(m·s) × width) and editable attributes.", '.inspector');

// ------------------------------------------------------------------ P-04
journey("P-04", "Alternative routes and diversions", ["U5"], "Compare alternative routes between gates and areas, with closures and route bottleneck capacities.");
await goto(`site=${S}&tab=workbench&view=2d`);
await page.getByLabel("From", { exact: true }).selectOption("g_bus");
await page.getByLabel("To", { exact: true }).selectOption("bath_main");
await btn("Find routes").click();
await page.waitForTimeout(2000);
await shot("Compare routes", "Yen's k-shortest routes from the bus terminal to the bathing area: length, free-flow time and bottleneck capacity.", 'details.section:has(> summary:has-text("Route explorer"))');
await page.locator(".multicheck label", { hasText: "Temple street" }).locator("input").check();
await btn("Find routes").click();
await page.waitForTimeout(2000);
await shot("Route with a closure", "With Temple street treated as closed, the alternatives use the holding-area approaches.", 'details.section:has(> summary:has-text("Route explorer"))');

// ------------------------------------------------------------------ P-05
journey("P-05", "Holding-area capacity", ["U5", "U2"], "Estimate holding-area occupancy, time to reach the limit and alternatives.");
await goto(`site=${S}&run=${runs.holding_overcrowded.id}&tab=results&view=2d&t=1000`, 5000);
await setTime(1000);
await shot("Overcrowded holding area", "Macroscopic run of the overcrowded-holding preset: density on the map, KPIs and time series.", '.kpis');
await openSection("Holding-area capacity");
await shot("Capacity, time to limit, suggestions", "Usable area excludes obstructions; limit = min(operational capacity, density limit × usable area); suggestions name alternative holding areas.", 'details.section:has(> summary:has-text("Holding-area capacity"))');

// ------------------------------------------------------------------ P-06
journey("P-06", "Scenario setup", ["U5"], "Create a scenario from a preset and edit arrivals, destinations, behaviour and circulation plan.");
await goto(`site=${S}&tab=scenarios&view=3d`, 5000);
await shot("Scenario list and presets", "Ten presets are generated from the site's own features; every value is editable.", 'details.section:has(> summary:has-text("Scenarios"))');
await page.locator(".sheet select").first().selectOption("peak_bathing");
await page.waitForTimeout(1000);
await shot("Edit parameters", "Duration, time step, method, arrivals by gate, entry restrictions, destinations, holding stops, corridors and gates, diversion, evacuation.", 'details.section:has(> summary:has-text("Arrivals & entry control"))');
await btn("Validate").click({ force: true });
await page.waitForTimeout(2500);
await page.locator(".sheet .alert").first().scrollIntoViewIfNeeded({ timeout: 5000 }).catch(() => {});
await shot("Validate", "The server validates the scenario against the network (unknown gates, unreachable destinations, limits) before saving or running.", '.sheet .alert');

// ------------------------------------------------------------------ P-07
journey("P-07", "Run and monitor a simulation", ["U5"], "Run agent-based or macroscopic simulations in the background and follow their progress.");
await goto(`site=${S}&tab=scenarios&view=3d`, 4000);
await page.locator(".list-item", { hasText: "Normal crowd movement" }).first().getByRole("button", { name: "Run" }).click();
await page.waitForTimeout(2500);
await shot("Progress", "Runs execute in worker processes; progress is streamed to the browser (server-sent events). Runs can be cancelled.", '.sheet .list');
await page.waitForTimeout(25000);
await page.reload({ waitUntil: "load" });
await page.waitForSelector(".navrail");
await page.locator(".nav-item", { hasText: "Simulation Runs" }).click();
await page.waitForTimeout(2000);
await shot("Completed runs", "Each run records method, engine version, seed, data snapshot and thresholds; Reproduce re-runs it exactly.", '.sheet .list');

// ------------------------------------------------------------------ P-08
journey("P-08", "Density, queues and bottlenecks", ["U2"], "Replay agents and the density heatmap; inspect zone densities, queues and bottlenecks.");
await goto(`site=${S}&run=${runs.peak_bathing.id}&tab=results&view=3d`, 8000);
await setTime(1000);
await shot("Replay in 3D", "Agent-based peak-arrival run at t = 16 min 40 s: agents, density heatmap and bottleneck markers over the real map.");
await openSection("Bottlenecks");
await shot("Bottlenecks", "Bottlenecks = locations above the configured limit for at least the minimum duration; unresolved ones are flagged.", 'details.section:has(> summary:has-text("Bottlenecks"))');
await page.locator(".seg button", { hasText: "2D" }).click();
await page.waitForTimeout(3000);
await shot("2D density map", "The same frame in the 2D planning map.");

// ------------------------------------------------------------------ P-09
journey("P-09", "Blocked corridor and route failure", ["U5", "U2"], "Block a corridor (or let a route fail mid-run) and re-run with re-routing.");
await goto(`site=${S}&tab=scenarios&view=2d`, 4000);
await page.locator(".list-item", { hasText: "Blocked pedestrian corridor" }).click();
await openSection("Corridors & gates (circulation plan)");
await shot("Disable a corridor", "Corridors can be closed, narrowed or made one-way per scenario; gates can be closed or change role.", 'details.section:has(> summary:has-text("Corridors & gates"))');
await goto(`site=${S}&run=${runs.blocked_corridor.id}&tab=results&view=3d`, 7000);
await setTime(900);
await shot("Re-routed flows", "Macroscopic result with the corridor closed: computed corridor flows show the re-routed pedestrians.", '.kpis');

// ------------------------------------------------------------------ P-10
journey("P-10", "Emergency evacuation", ["U2", "U4"], "Simulate an evacuation with chosen exits, closures and routing strategy; read clearance times.");
await goto(`site=${S}&tab=scenarios&view=3d`, 4000);
await page.locator(".list-item", { hasText: "Emergency evacuation" }).click();
await openSection("Emergency evacuation");
await shot("Configure evacuation", "Trigger time, affected zones, exits and assembly points, routing (nearest / capacity-aware CCRP / assigned), closures and capacity reductions.", 'details.section:has(> summary:has-text("Emergency evacuation"))');
await goto(`site=${S}&run=${runs.evacuation.id}&tab=results&view=3d`, 7000);
await setTime(300);
await shot("Evacuation flows", "Macroscopic evacuation at t = 5 min: corridor flows, bottlenecks and clearance KPIs.", '.kpis');
await openSection("Evacuation");
await shot("Clearance by zone", "Total and per-zone clearance, unreachable evacuees and the CCRP planning estimate. A short clearance time alone does not make a route safe.", 'details.section:has(> summary:has-text("Evacuation"))');

// ------------------------------------------------------------------ P-11
journey("P-11", "Compare baseline and alternative", ["U2"], "Compare two runs with computed metrics and synchronised 3D views.");
await goto(`site=${S}&tab=runs&view=3d`, 4000);
const done = (name) => page.locator(".list-item.col", { hasText: name }).filter({ hasText: "Agent-based" }).filter({ has: page.getByRole("button", { name: "Baseline" }) }).first();
await done("Normal crowd movement").getByRole("button", { name: "Baseline" }).click();
await done("Peak bathing").getByRole("button", { name: "Alternative" }).click();
await page.locator(".nav-item", { hasText: "Compare" }).click();
await page.waitForSelector(".tbl.compare", { timeout: 120000 });
await shot("Metric differences", "Differences are computed from the two runs (clearance, densities, time above limit, waiting, throughput, exit use, bottlenecks).", '.tbl.compare');
await btn("Synchronised 3D side-by-side").click();
await page.waitForTimeout(8000);
await setTime(1000);
await shot("Synchronised 3D", "Two 3D viewers on a shared timeline with synchronised cameras.");

// ------------------------------------------------------------------ P-12
journey("P-12", "Reports, SOP and drill package", ["U2", "U4"], "Download PDF/CSV/GeoJSON outputs and record review and approval.");
await goto(`site=${S}&tab=reports&view=3d`, 4000);
await shot("Reports and exports", "PDF report, CSV, density and bottleneck GeoJSON per run; comparison report; circulation layouts as GeoJSON.", 'details.section:has(> summary:has-text("Simulation reports"))');
const pdfPath = join(OUT, "img", "report.pdf");
writeFileSync(pdfPath, Buffer.from(await (await fetch(`${API}/api/runs/${runs.evacuation.id}/report.pdf`)).arrayBuffer()));
try {
  execFileSync("pdftoppm", ["-r", "70", "-jpeg", "-f", "1", "-l", "3", pdfPath, join(OUT, "img", "report_p")]);
  for (const [i, t, c] of [
    [1, "PDF report – inputs and provenance", "Scenario description, map/data versions, engine and seed, data licences and input assumptions."],
    [3, "PDF report – maps", "Density map and route/bottleneck map computed from the run."],
  ]) {
    const f = `img/report_p-${i}.jpg`;
    cur.steps.push({ title: t, caption: c, img: f, portrait: true });
  }
} catch {
  console.warn("pdftoppm not available - report page images skipped");
}
await goto(`site=${S}&run=${runs.evacuation.id}&tab=results&view=3d`, 5000);
await openSection("Review & approval");
await page.getByLabel("Prepared by", { exact: true }).fill("Planner (U5)");
await page.getByLabel("Reviewed by", { exact: true }).fill("Crowd safety officer (U2)");
await shot("Review and approval record", "Review status, reviewer and approver are stored with the run and printed in the report's approval block.", 'details.section:has(> summary:has-text("Review & approval"))');

// ------------------------------------------------------------------ P-13
journey("P-13", "Observed and forecast counts", ["U5"], "Upload manual or counter counts and compare them with simulated values.");
await goto(`site=${S}&tab=integration&view=3d`, 4000);
await page.locator("details.card > summary", { hasText: "Manual / CSV" }).click({ force: true });
await page.locator(".sheet input[type=file]").setInputFiles(join(ROOT, "data", "examples", "observations_example.csv"));
await btn("Upload").click();
await page.waitForTimeout(2500);
await shot("Upload counts", "Counts are stored as observed or forecast with their source; no live feeds are connected in this release.", 'details.section:has(> summary:has-text("Records"))');
await goto(`site=${S}&run=${runs.normal.id}&tab=results&view=3d`, 6000);
await page.getByLabel("Zone", { exact: true }).selectOption("hold_w");
await page.locator(".chart-title", { hasText: "Count – Holding Area West" }).scrollIntoViewIfNeeded({ timeout: 5000 }).catch(() => {});
await shot("Compare with simulation", "Observed/forecast values appear as separate markers on the simulated zone count (example values).", '.chart:has(.chart-title:has-text("Count"))');

// ------------------------------------------------------------------ P-14
journey("P-14", "Density thresholds approval", ["U4", "U2"], "Configure density limits and record approval by the competent authority.");
await goto(`site=${S}&tab=admin&view=3d`, 4000);
await openSection("Density thresholds (configurable)");
await shot("Thresholds and approval status", "Colour breaks and limits per zone type; the default profile is literature-indicative and marked NOT APPROVED.", 'details.section:has(> summary:has-text("Density thresholds"))');

// ------------------------------------------------------------------ cover screens
journey("OVERVIEW", "Application overview", [], "");
await goto(`site=${S}&tab=overview&view=3d`, 6000);
await shot("Overview", "Overview: site KPIs, latest result and quick start.");
await goto(`site=${S}&tab=usecases&view=2d`, 4000);
await shot("Use cases", "Use-case catalogue: each entry opens the screen where it is carried out.");

save();
await browser.close();
console.log(`captured ${n} screenshots`);
