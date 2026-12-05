import { useEffect, useState } from "react";
import { useStore } from "../store";
import { ops } from "./api";
import { PageHead, SimNote } from "./common";
import { BAND_COLOR, useSid } from "./store";

type Lang = "en" | "te" | "hi";
/** UI strings. Telugu / Hindi are draft translations: have them reviewed by native speakers before release. */
const T: Record<string, Record<Lang, string>> = {
  ghats: { en: "Ghats now", te: "ఇప్పుడు ఘాట్లు", hi: "अभी घाट" },
  normal: { en: "Comfortable", te: "సౌకర్యంగా ఉంది", hi: "आरामदायक" },
  crowded: { en: "Busy", te: "రద్దీగా ఉంది", hi: "भीड़ है" },
  critical: { en: "Very crowded – avoid", te: "చాలా రద్దీ – వెళ్లవద్దు", hi: "बहुत भीड़ – न जाएँ" },
  unknown: { en: "No data", te: "సమాచారం లేదు", hi: "जानकारी नहीं" },
  advisories: { en: "Advisories", te: "సూచనలు", hi: "सूचनाएँ" },
  facilities: { en: "Nearby facilities", te: "దగ్గరలోని సౌకర్యాలు", hi: "पास की सुविधाएँ" },
  sos: { en: "SOS – I need help", te: "SOS – నాకు సహాయం కావాలి", hi: "SOS – मुझे मदद चाहिए" },
  missing: { en: "Report a missing person", te: "తప్పిపోయిన వ్యక్తిని నివేదించండి", hi: "लापता व्यक्ति की सूचना दें" },
  name: { en: "Name", te: "పేరు", hi: "नाम" },
  desc: { en: "Description (clothes, age)", te: "వివరణ (దుస్తులు, వయస్సు)", hi: "विवरण (कपड़े, उम्र)" },
  send: { en: "Send", te: "పంపండి", hi: "भेजें" },
  river: { en: "River level", te: "నది నీటి మట్టం", hi: "नदी का जलस्तर" },
  sim: { en: "Demo data (simulated)", te: "డెమో సమాచారం (అనుకరణ)", hi: "डेमो डेटा (सिम्युलेटेड)" },
};

/** The pilgrim's phone app (route #/app). Real deployment: a native / PWA app on the same /api/app endpoints. */
export function PilgrimApp({ embedded }: { embedded?: boolean }) {
  const site = useStore((s) => s.site);
  const [lang, setLang] = useState<Lang>("en");
  const [home, setHome] = useState<any>(null);
  const [pos, setPos] = useState<{ lon: number; lat: number } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [miss, setMiss] = useState({ open: false, name: "", description: "" });
  const t = (k: string) => T[k]?.[lang] ?? k;

  useEffect(() => {
    if (!embedded && navigator.geolocation)
      navigator.geolocation.getCurrentPosition(
        (p) => setPos({ lon: p.coords.longitude, lat: p.coords.latitude }),
        () => setPos(null),
        { timeout: 4000 },
      );
  }, []);
  useEffect(() => {
    if (!site) return;
    const load = () => ops.appHome(site.id, pos?.lon, pos?.lat).then(setHome).catch(() => undefined);
    load();
    const id = setInterval(load, 10000);
    return () => clearInterval(id);
  }, [site?.id, pos?.lon]);

  async function sos() {
    if (!site) return;
    // outside the site the demo uses the main ghat so the alert lands on the map
    const p = pos ?? home?.ghats?.[0]?.location ?? null;
    if (!p) return;
    const r = await ops.appSos(site.id, { lon: p.lon, lat: p.lat, kind: "help" });
    setMsg(r.message);
  }
  async function missing() {
    if (!site) return;
    const p = pos ?? home?.ghats?.[0]?.location ?? {};
    const r = await ops.appMissing(site.id, { name: miss.name, description: miss.description, lon: p.lon, lat: p.lat });
    setMsg(`Case ${r.case} registered. Go to the nearest help desk.`);
    setMiss({ open: false, name: "", description: "" });
  }

  return (
    <div className={`pilgrim ${embedded ? "embedded" : ""}`}>
      <header>
        <b>Pushkaralu</b>
        <select value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
          <option value="en">English</option>
          <option value="te">తెలుగు</option>
          <option value="hi">हिन्दी</option>
        </select>
      </header>
      {home?.sim && <div className="p-sim">{t("sim")}</div>}
      <button className="p-sos" onClick={sos}>
        {t("sos")}
      </button>
      {msg && <div className="p-msg">{msg}</div>}
      {home?.advisories?.length > 0 && (
        <section>
          <h3>{t("advisories")}</h3>
          {home.advisories.map((a: any) => (
            <div key={a.id} className="p-adv">
              {a.text}
            </div>
          ))}
        </section>
      )}
      <section>
        <h3>{t("ghats")}</h3>
        {(home?.ghats ?? []).map((g: any) => (
          <div key={g.zone_id} className="p-ghat">
            <i style={{ background: BAND_COLOR[g.band] ?? BAND_COLOR.unknown }} />
            <span>
              <b>{g.name}</b>
              <div>
                {t(g.band)}
                {g.distance_m ? ` · ${Math.round(g.distance_m)} m` : ""}
              </div>
            </span>
          </div>
        ))}
      </section>
      <section>
        <h3>{t("facilities")}</h3>
        {(home?.facilities ?? []).slice(0, 6).map((f: any, i: number) => (
          <div key={i} className="p-fac">
            {f.name}
            {f.distance_m ? ` · ${Math.round(f.distance_m)} m` : ""}
          </div>
        ))}
      </section>
      {home?.env?.river && (
        <div className="p-fac">
          {t("river")}: {home.env.river.level_m?.toFixed(2)} m
        </div>
      )}
      <section>
        {!miss.open ? (
          <button className="p-btn" onClick={() => setMiss({ ...miss, open: true })}>
            {t("missing")}
          </button>
        ) : (
          <div className="p-form">
            <input placeholder={t("name")} value={miss.name} onChange={(e) => setMiss({ ...miss, name: e.target.value })} />
            <textarea placeholder={t("desc")} value={miss.description} onChange={(e) => setMiss({ ...miss, description: e.target.value })} />
            <button className="p-btn" disabled={!miss.name && !miss.description} onClick={missing}>
              {t("send")}
            </button>
          </div>
        )}
      </section>
    </div>
  );
}

/** A3 inside the console: phone preview, what the app sends, and what the operator sees. */
export function AppPreviewPage() {
  const sid = useSid();
  return (
    <div>
      <PageHead
        code="A3"
        title="Pilgrim Mobile App"
        sub="Ghat status in plain words, geofenced advisories from approved alerts, SOS with location, missing-person reports – in English, Telugu and Hindi."
        right={
          <a className="small" href="#/app" target="_blank" rel="noreferrer">
            Open as phone app ↗
          </a>
        }
      />
      <SimNote>Demo web app. SOS and missing-person reports create real alerts / cases in this console. Telugu and Hindi strings need native-speaker review.</SimNote>
      <div className="phone">
        <PilgrimApp embedded />
      </div>
      <div className="small muted">
        API for the production app: <code>GET /api/app/{sid}/home?lon&amp;lat</code>, <code>POST /api/app/{sid}/sos</code>, <code>POST /api/app/{sid}/missing</code>
      </div>
    </div>
  );
}

export default function Pages({ tab }: { tab: string }) {
  if (tab === "app") return <AppPreviewPage />;
  return null;
}
