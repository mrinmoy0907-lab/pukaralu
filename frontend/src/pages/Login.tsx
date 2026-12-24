import { useEffect, useMemo, useState } from "react";
import hero from "../assets/login-hero.webp";
import "./login.css";

/** Sign-in page. The artwork (1672 x 941) carries the title, logos and module tiles; the form sits on its card
 *  at fixed positions (in % of the artwork). With PK_AUTH_REQUIRED=1 the server checks the user name and
 *  password; otherwise the demo users below sign in with the demo password. */
export interface SignedIn {
  username: string;
  name: string;
  role: string; // U1..U11
  server: boolean;
}

export const DEMO_PASSWORD = "pushkaralu123";
export const DEMO_USERS: { username: string; name: string; role: string; what: string }[] = [
  { username: "operator", name: "ICCC Operator", role: "U1", what: "Live crowd, cameras, alerts" },
  { username: "supervisor", name: "ICCC Supervisor", role: "U2", what: "Alerts, approvals, SOPs" },
  { username: "commander", name: "Mela Officer / Collector", role: "U4", what: "Command dashboard, reports" },
  { username: "planner", name: "Planner / GIS Analyst", role: "U5", what: "Twin, layers, simulations" },
  { username: "traffic", name: "Traffic & Transport", role: "U7", what: "Roads, parking, shuttles" },
  { username: "field", name: "Police Field Officer", role: "U3", what: "Field tasks" },
  { username: "admin", name: "System Administrator", role: "U10", what: "Data folder, VA, Pro model" },
];
const KEY = "pk_signed_in";

export function signedIn(): SignedIn | null {
  try {
    return JSON.parse(sessionStorage.getItem(KEY) || "null");
  } catch {
    return null;
  }
}

export function signOut() {
  sessionStorage.removeItem(KEY);
  fetch("/api/auth/logout", { method: "POST" }).catch(() => undefined);
  location.reload();
}

const PINS = [[40.3, 34.6], [27.2, 48.4], [39.8, 55.6]];
const User = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"><circle cx="12" cy="8" r="4" /><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6" /></svg>
);
const Lock = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"><rect x="5" y="10" width="14" height="11" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3" /></svg>
);
const Eye = ({ off }: { off: boolean }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" />{off && <path d="M4 4l16 16" />}</svg>
);

export default function Login({ onDone }: { onDone: (u: SignedIn) => void }) {
  const [server, setServer] = useState<boolean | null>(null);
  const [username, setU] = useState("operator");
  const [password, setP] = useState(DEMO_PASSWORD);
  const [show, setShow] = useState(false);
  const [msg, setMsg] = useState<[string, string] | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    fetch("/api/auth/config")
      .then((r) => r.json())
      .then((c) => setServer(!!c.auth_required))
      .catch(() => setMsg(["err", "The server is not reachable. Start it (run.bat) and reload this page."]));
  }, []);
  const diyas = useMemo(() => Array.from({ length: 16 }, (_, i) => ({ l: 44 + ((i * 37) % 20), t: 62 + ((i * 53) % 16), d: 6 + (i % 5) * 1.6, w: (i * 0.73) % 7 })), []);

  const done = (u: SignedIn) => {
    sessionStorage.setItem(KEY, JSON.stringify(u));
    onDone(u);
  };
  const login = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setMsg(null);
    setBusy(true);
    try {
      if (server) {
        const r = await fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username, password }) });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Sign-in failed");
        const j = await r.json();
        const role = j.user.role === "admin" ? "U10" : j.user.role;
        done({ username: j.user.username, name: j.user.full_name || j.user.username, role, server: true });
      } else {
        const d = DEMO_USERS.find((x) => x.username === username.trim().toLowerCase());
        if (!d || password !== DEMO_PASSWORD) throw new Error("Wrong user name or password");
        done({ username: d.username, name: d.name, role: d.role, server: false });
      }
    } catch (err) {
      setMsg(["err", (err as Error).message]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="lp-bg">
      <div className="lp-stage">
        <img className="lp-art" src={hero} alt="Godavari Pushkaralu 2027 - Web GIS and Digital Twin Platform" draggable={false} />
        <div className="lp-sheen" />
        {PINS.map(([x, y], i) => (
          <span key={i} className="lp-abs lp-pin" style={{ left: `${x}%`, top: `${y}%` }} />
        ))}
        {diyas.map((d, i) => (
          <span key={i} className="lp-abs lp-diya" style={{ left: `${d.l}%`, top: `${d.t}%`, animationDuration: `${d.d}s`, animationDelay: `${d.w}s` }} />
        ))}
        <div className="lp-abs lp-card" />
        <form className="lp-form" onSubmit={login}>
          <label className="lp-in" style={{ top: "41.4%" }}>
            <User />
            <input value={username} onChange={(e) => setU(e.target.value)} placeholder="Username" autoComplete="username" aria-label="Username" />
          </label>
          <label className="lp-in" style={{ top: "48.5%", animationDelay: ".15s" }}>
            <Lock />
            <input type={show ? "text" : "password"} value={password} onChange={(e) => setP(e.target.value)} placeholder="Password" autoComplete="current-password" aria-label="Password" />
            <button type="button" className="lp-eye" onClick={() => setShow(!show)} aria-label={show ? "Hide password" : "Show password"}>
              <Eye off={!show} />
            </button>
          </label>
          <button className="lp-btn" disabled={busy || server === null}>
            {busy ? "Signing in…" : "Login"} <span aria-hidden>→</span>
          </button>
          <button type="button" className="lp-forgot" aria-label="Forgot password" onClick={() => setMsg(["info", "Ask the portal administrator to reset your password."])} />
          {msg && <div className={`lp-msg ${msg[0]}`}>{msg[1]}</div>}
          {server === false && (
            <div className="lp-role">
              <span>Demo user</span>
              <select value={username} onChange={(e) => { setU(e.target.value); setP(DEMO_PASSWORD); }} aria-label="Demo user">
                {DEMO_USERS.map((u) => (
                  <option key={u.username} value={u.username}>
                    {u.role} · {u.name} - {u.what}
                  </option>
                ))}
              </select>
            </div>
          )}
        </form>
      </div>
    </div>
  );
}
