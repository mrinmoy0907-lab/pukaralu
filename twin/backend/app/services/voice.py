"""UC-18 (proposed) AI voice avatar.

Listen → Understand → Act → Show → Reply. Speech-to-text runs on-prem (optional open-source Whisper via
faster-whisper) or in the browser; this module does language detection (Telugu / Hindi / English), intent
and place extraction against the zone gazetteer (P-01 / D-08), runs the same twin services the operator UI
uses, returns map actions (fly, layer, panel) and a reply in the user's language with the data time and the
SIM label. Read and analyse only: state-changing requests (assign task, gate hold) are returned as drafts
that need operator confirmation. If place or intent is unclear it asks back instead of guessing.
No identity or face queries. No external AI API.
"""
import re

from .. import db
from ..geo import to_ll
from . import routing, capacity

DEV = re.compile(r"[ऀ-ॿ]")
TEL = re.compile(r"[\u0C00-\u0C7F]")
HI_MARK = ["दिखाओ", "दिखाइए", " है", "हैं", "करो", "कौन", "में", "सबसे", "नज़दीक", "नजदीक", "कितनी", "कल", "और", "का ", "की ", "के "]

GAZETTEER = {
    "Z-PG": ["pushkar ghat", "pushkarghat", "pushkar", "పుష్కర్ ఘాట్", "పుష్కర ఘాట్", "पुष्कर घाट"], "Z-MK": ["markandeya ghat", "markandeya", "మార్కండేయ", "मार्कंडेय"],
    "Z-PD": ["padmavathi", "పద్మావతి", "पद्मावती"], "Z-LR": ["lanchila", "లంచిల"],
    "Z-KT": ["kotilingala", "kotilingeswara", "కోటిలింగాల", "कोटिलिंगाल"], "Z-VG": ["venugopala", "వేణుగోపాల"], "Z-KB": ["kalabhairava", "కాలభైరవ"],
    "Z-PE": ["entry plaza", "pushkar entry", "ప్రవేశ", "प्रवेश"], "Z-MT": ["markandeya temple", "మార్కండేయ ఆలయం"], "Z-KO": ["kotagummam", "కోటగుమ్మం"],
    "Z-MR": ["main road", "innespeta", "మెయిన్ రోడ్", "ఇన్నీసుపేట"], "Z-NB": ["north riverfront", "ఉత్తర తీరం"], "Z-GK": ["goshpada", "kovvur", "గోష్పాద", "కొవ్వూరు", "गोष्पाद"],
    "Z-GQ": ["darshan queue", "queue", "దర్శనం క్యూ", "క్యూ", "दर्शन कतार"], "Z-GD": ["gopadhala", "గోపాదాల", "कोव्वूर घाट"],
    "Z-SR": ["saraswathi", "saraswati", "సరస్వతి"], "Z-AY": ["ayyappa", "అయ్యప్ప"], "Z-GW": ["gowthami", "gautami", "గౌతమి"],
}
NAMES = {"en": {}, "hi": {"Z-PG": "पुष्कर घाट", "Z-MK": "मार्कंडेय घाट", "Z-VG": "वेणुगोपाल स्वामी घाट", "Z-GK": "गोष्पाद क्षेत्रम", "Z-GD": "गोपादाल पुष्कर घाट",
                          "Z-PD": "पद्मावती घाट", "Z-KT": "कोटिलिंगाल घाट", "Z-KO": "कोटगुम्मम", "Z-MR": "मेन रोड सेक्टर", "Z-MT": "मार्कंडेय मंदिर मार्ग",
                          "Z-SR": "सरस्वती घाट", "Z-GW": "गौतमी घाट"},
         "te": {"Z-PG": "పుష్కర్ ఘాట్", "Z-MK": "మార్కండేయ ఘాట్", "Z-VG": "వేణుగోపాల స్వామి ఘాట్", "Z-GK": "గోష్పాద క్షేత్రం", "Z-GD": "గోపాదాల పుష్కర ఘాట్",
                "Z-PD": "పద్మావతి ఘాట్", "Z-KT": "కోటిలింగాల ఘాట్", "Z-KO": "కోటగుమ్మం", "Z-MR": "మెయిన్ రోడ్ సెక్టార్", "Z-MT": "మార్కండేయ ఆలయ మార్గం",
                "Z-SR": "సరస్వతి ఘాట్", "Z-AY": "అయ్యప్ప ఘాట్", "Z-GW": "గౌతమి ఘాట్"}}
CLS = {"hi": {"Normal": "सामान्य", "Moderate": "मध्यम", "High": "अधिक", "Critical": "गंभीर"},
       "te": {"Normal": "సాధారణం", "Moderate": "మధ్యస్థం", "High": "ఎక్కువ", "Critical": "తీవ్రం"}}
INTENTS = [
    ("heatmap", ["హీట్ మ్యాప్", "హీట్‌మ్యాప్", "రద్దీ మ్యాప్", "heat map", "heatmap", "हीट मॅप", "हीट मैप", "हीटमैप", "हीटमॅप", "गर्दीचा नकाशा", "भीड़ का नक्शा"]),
    ("red_zones", ["రెడ్ బ్యాండ్", "రెడ్ జోన్", "ఎరుపు", "red band", "red zone", "critical zone", "रेड बँड", "रेड बैंड", "लाल", "रेड झोन", "रेड ज़ोन"]),
    ("nearest", ["దగ్గరలోని", "దగ్గర", "సమీప", "nearest", "closest", "जवळच", "नज़दीक", "नजदीक", "सबसे पास"]),
    ("compare", ["పోల్చు", "పోలిక", "compare", "तुलना"]),
    ("alerts", ["అలర్ట్", "హెచ్చరిక", "alert", "अलर्ट", "सूचना", "इशारा"]),
    ("crowd", ["ఎంత రద్దీ", "రద్దీ", "జనం", "how crowded", "crowd", "density", "किती गर्दी", "गर्दी", "भीड़", "भीड", "कितनी भीड़"]),
    ("draft", ["గేట్ మూసి", "గేట్ హోల్డ్", "పని అప్పగించు", "gate hold", "close gate", "assign", "गेट बंद", "गेट होल्ड", "काम सोपवा", "टास्क"]),
    ("identity", ["ఎవరు", "ముఖం", "who is", "identify", "face", "कौन है", "कोण आहे", "चेहरा", "चेहरे"]),
]
T = {
    "heatmap": {"en": "Showing the crowd heat map of {place}: {d} people per m², {cls}. Data time {t}, simulated data.",
                "hi": "{place} का हीट मैप दिखा रहे हैं: {d} व्यक्ति प्रति वर्ग मीटर, स्थिति {cls}। डेटा समय {t}, सिम्युलेटेड डेटा।",
                "te": "{place} రద్దీ హీట్ మ్యాప్ చూపిస్తున్నాం: చదరపు మీటరుకు {d} మంది, స్థితి {cls}. డేటా సమయం {t}, సిమ్యులేటెడ్ డేటా."},
    "crowd": {"en": "{place} has about {c} people, {d} per m² ({cls}), trend {tr}% in 10 minutes. Data time {t}, simulated data.",
              "hi": "{place} में लगभग {c} लोग हैं, {d} प्रति वर्ग मीटर ({cls}), 10 मिनट में बदलाव {tr}%। डेटा समय {t}, सिम्युलेटेड डेटा।",
              "te": "{place} వద్ద సుమారు {c} మంది ఉన్నారు, చదరపు మీటరుకు {d} ({cls}), 10 నిమిషాల్లో మార్పు {tr}%. డేటా సమయం {t}, సిమ్యులేటెడ్ డేటా."},
    "red_none": {"en": "No zone is in the Red band right now. Data time {t}, simulated data.",
                 "hi": "इस समय कोई भी ज़ोन रेड बैंड में नहीं है। डेटा समय {t}, सिम्युलेटेड डेटा।",
                 "te": "ప్రస్తుతం ఏ జోన్ రెడ్ బ్యాండ్‌లో లేదు. డేటా సమయం {t}, సిమ్యులేటెడ్ డేటా."},
    "red": {"en": "Zones in the Red band now: {list}. Data time {t}, simulated data.",
            "hi": "इस समय रेड बैंड में ज़ोन: {list}। डेटा समय {t}, सिम्युलेटेड डेटा।",
            "te": "ప్రస్తుతం రెడ్ బ్యాండ్‌లో ఉన్న జోన్లు: {list}. డేటా సమయం {t}, సిమ్యులేటెడ్ డేటా."},
    "nearest": {"en": "The nearest {kind} to {place} is {name}, about {eta} minutes away. Data time {t}, simulated data.",
                "hi": "{place} के सबसे नज़दीक {kind} {name} है, लगभग {eta} मिनट दूर। डेटा समय {t}, सिम्युलेटेड डेटा।",
                "te": "{place} కి దగ్గరలోని {kind} {name}, సుమారు {eta} నిమిషాల దూరంలో. డేటా సమయం {t}, సిమ్యులేటెడ్ డేటా."},
    "compare": {"en": "Expected peak in AOI-1: today ({d1}) about {p1} people, tomorrow ({d2}) about {p2} people – {diff}% change. Sample footfall, simulated.",
                "hi": "AOI-1 में अपेक्षित अधिकतम भीड़: आज ({d1}) लगभग {p1}, कल ({d2}) लगभग {p2} – {diff}% बदलाव। नमूना आंकड़े, सिम्युलेटेड।",
                "te": "AOI-1 లో అంచనా గరిష్ఠ రద్దీ: ఈరోజు ({d1}) సుమారు {p1}, రేపు ({d2}) సుమారు {p2} – {diff}% మార్పు. నమూనా సంఖ్యలు, సిమ్యులేటెడ్."},
    "alerts": {"en": "{n} open alerts; most severe: {top}. Data time {t}.",
               "hi": "{n} खुले अलर्ट; सबसे गंभीर: {top}। डेटा समय {t}।",
               "te": "{n} అలర్ట్‌లు తెరిచి ఉన్నాయి; అత్యంత తీవ్రమైనది: {top}. డేటా సమయం {t}."},
    "draft": {"en": "I have drafted that action for {place}. An operator must confirm it before anything changes.",
              "hi": "{place} के लिए यह कार्रवाई ड्राफ्ट की गई है। कुछ भी बदलने से पहले ऑपरेटर की पुष्टि आवश्यक है।",
              "te": "{place} కోసం ఈ చర్యను డ్రాఫ్ట్‌గా సిద్ధం చేశాం. ఏదైనా మార్చే ముందు ఆపరేటర్ నిర్ధారణ అవసరం."},
    "identity": {"en": "I can't identify people or answer face queries. I can show crowd, alerts and routes.",
                 "hi": "मैं लोगों की पहचान या चेहरे से जुड़े सवालों का उत्तर नहीं दे सकता। मैं भीड़, अलर्ट और रास्ते दिखा सकता हूँ।",
                 "te": "వ్యక్తుల గుర్తింపు లేదా ముఖాలకు సంబంధించిన ప్రశ్నలకు నేను సమాధానం ఇవ్వలేను. రద్దీ, అలర్ట్‌లు, మార్గాలు చూపించగలను."},
    "ask_place": {"en": "Which ghat or zone do you mean? For example Pushkar Ghat, Markandeya Ghat or Gopadhala Ghat.",
                  "hi": "आप किस घाट या ज़ोन की बात कर रहे हैं? जैसे रामकुंड, लक्ष्मण कुंड या कुशावर्त।",
                  "te": "మీరు ఏ ఘాట్ లేదా జోన్ గురించి అడుగుతున్నారు? ఉదా. పుష్కర్ ఘాట్, సరస్వతి ఘాట్ లేదా గోపాదాల ఘాట్."},
    "ask_intent": {"en": "Sorry, I did not understand. You can say: show me the heat map of Pushkar Ghat ghat.",
                   "hi": "माफ़ कीजिए, समझ नहीं आया। आप कह सकते हैं: रामकुंड घाट का हीट मैप दिखाओ।",
                   "te": "క్షమించండి, అర్థం కాలేదు. మీరు ఇలా అడగవచ్చు: పుష్కర్ ఘాట్ హీట్ మ్యాప్ చూపించు."},
}
KIND = {"ambulance": {"en": "ambulance", "hi": "एम्बुलेंस", "te": "అంబులెన్స్"}, "Medical": {"en": "medical team", "hi": "मेडिकल टीम", "te": "వైద్య బృందం"},
        "QRT": {"en": "QRT", "hi": "क्यूआरटी", "te": "క్యూఆర్‌టీ"}, "Police": {"en": "police team", "hi": "पुलिस टीम", "te": "పోలీసు బృందం"}}


def detect_lang(text, hint=None):
    if hint == "mr":                       # older clients
        hint = "te"
    if hint in ("en", "hi", "te"):
        return hint
    if TEL.search(text):
        return "te"
    return "hi" if DEV.search(text) else "en"


def find_place(text):
    tl = text.lower()
    for zid, names in GAZETTEER.items():
        for n in sorted(names, key=len, reverse=True):
            if n in tl:
                return zid
    return None


def find_intent(text):
    tl = text.lower()
    for intent, keys in INTENTS:
        if any(k in tl for k in keys):
            return intent
    return None


def _pname(world, zid, lang):
    return NAMES.get(lang, {}).get(zid) or world.d["zones"][zid]["name"]


def command(world, text, user, lang_hint=None):
    lang = detect_lang(text, lang_hint)
    intent = find_intent(text)
    zid = find_place(text)
    t = world.iso()[11:16]
    actions, draft, data = [], None, {}
    cls = (lambda c: CLS.get(lang, {}).get(c, c))
    if intent == "identity":
        reply = T["identity"][lang]
    elif intent is None and zid:
        intent = "crowd"
    if intent in ("heatmap", "crowd", "nearest", "draft") and not zid:
        reply, intent_out = T["ask_place"][lang], "clarify"
        return _done(world, user, text, lang, intent_out, None, reply, actions, None, {}, clarify=True)
    if intent == "heatmap":
        st = world.zone_state[zid]
        c = world.zone_geom[zid].centroid
        actions = [{"type": "fly", "zone_id": zid, "center": list(to_ll(c.x, c.y)), "zoom": 17.6},
                   {"type": "layer", "layer": "heat", "on": True}, {"type": "panel", "zone_id": zid}]
        data = {"density": round(st["smoothed"], 2), "class": st["cls"], "coverage": st["coverage"], "low_confidence": st.get("low_conf")}
        reply = T["heatmap"][lang].format(place=_pname(world, zid, lang), d=round(st["smoothed"], 2), cls=cls(st["cls"]), t=t)
    elif intent == "crowd":
        st = world.zone_state[zid]
        c = world.zone_geom[zid].centroid
        actions = [{"type": "fly", "zone_id": zid, "center": list(to_ll(c.x, c.y)), "zoom": 17.2}, {"type": "panel", "zone_id": zid}]
        data = {"density": round(st["smoothed"], 2), "count": st["count"], "class": st["cls"], "trend10": round(st["trend10"])}
        reply = T["crowd"][lang].format(place=_pname(world, zid, lang), c=st["count"], d=round(st["smoothed"], 2), cls=cls(st["cls"]),
                                        tr=f"{st['trend10']:+.0f}", t=t)
    elif intent == "red_zones":
        red = [z for z, st in world.zone_state.items() if st.get("risk_color") == "Red" or st["cls"] == "Critical"]
        actions = [{"type": "highlight", "zones": red}, {"type": "layer", "layer": "zones", "on": True}]
        data = {"zones": red}
        reply = (T["red"][lang].format(list=", ".join(_pname(world, z, lang) for z in red), t=t) if red else T["red_none"][lang].format(t=t))
    elif intent == "nearest":
        kind = "ambulance" if re.search(r"ambulance|रुग्णवाहिका|एम्बुलेंस|एंबुलेंस|108", text.lower()) else \
            "QRT" if "qrt" in text.lower() else "Police" if re.search(r"police|पोलीस|पुलिस", text.lower()) else "Medical"
        x, y = world.zone_center(zid)
        r = routing.nearest_resources(world, (x, y), kind, limit=1, avoid_red=(kind == "ambulance"))
        if r:
            actions = [{"type": "fly", "zone_id": zid, "center": list(to_ll(x, y)), "zoom": 16.8},
                       {"type": "route", "geometry": r[0].get("route"), "resource": r[0]["id"]}]
            data = {k: v for k, v in r[0].items() if k not in ("route", "x", "y")}
            reply = T["nearest"][lang].format(kind=KIND[kind][lang], place=_pname(world, zid, lang), name=r[0]["id"], eta=r[0]["eta_min"], t=t)
        else:
            reply = T["ask_intent"][lang]
    elif intent == "compare":
        today = world.settings.get("day_profile", "shahi_snan")
        tomorrow = "parvani" if any(e.get("name", "").startswith("Parvani") for e in world.d["calendar"].values()) else "normal"
        p1 = sum(r["expected_peak"] for r in capacity.calculate(world, day=today) if r["aoi"] == "AOI-1")
        p2 = sum(r["expected_peak"] for r in capacity.calculate(world, day=tomorrow) if r["aoi"] == "AOI-1")
        data = {"today": {"profile": today, "expected_peak": p1}, "tomorrow": {"profile": tomorrow, "expected_peak": p2}}
        reply = T["compare"][lang].format(d1=today.replace("_", " "), d2=tomorrow, p1=f"{p1:,}", p2=f"{p2:,}", diff=f"{(p2 - p1) / max(p1, 1) * 100:+.0f}")
        actions = [{"type": "navigate", "to": "/planning/capacity"}]
    elif intent == "alerts":
        from ..engine import ops
        al = sorted([a for a in world.d["alerts"].values() if a["status"] in ops.OPEN_STATES],
                    key=lambda a: -["Low", "Medium", "High", "Critical"].index(a["severity"]))
        data = {"open": len(al)}
        reply = T["alerts"][lang].format(n=len(al), top=al[0]["title"] if al else "—", t=t)
        actions = [{"type": "navigate", "to": "/alerts"}]
    elif intent == "draft":
        draft = {"kind": "task", "zone_id": zid, "text": text, "needs_confirmation": True, "endpoint": "/api/tasks",
                 "body": {"zone_id": zid, "title": f"Voice request: {text}"[:120], "dept": "Police", "team_type": "Police",
                          "source": "voice avatar (confirmed)", "assign": False}}
        reply = T["draft"][lang].format(place=_pname(world, zid, lang))
    elif intent != "identity":
        return _done(world, user, text, lang, "clarify", zid, T["ask_intent"][lang], [], None, {}, clarify=True)
    return _done(world, user, text, lang, intent, zid, reply, actions, draft, data)


def _done(world, user, text, lang, intent, zid, reply, actions, draft, data, clarify=False):
    db.write_qa(world.tsec, user["id"], f"[voice:{lang}] {text}", reply, [{"intent": intent, "zone": zid, "actions": actions}],
                1.0 if not clarify else 0.0, "voice avatar (on-prem intent + gazetteer)")
    return {"lang": lang, "intent": intent, "zone_id": zid, "reply": reply, "actions": actions, "draft": draft, "data": data,
            "clarify": clarify, "data_time": world.iso(), "sim": True}


# --------------------------------------------------------------------------- on-prem speech-to-text (optional)
_whisper = {"model": None, "error": None}


def stt_available():
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


def transcribe(audio_bytes, lang_hint=None):
    from ..config import WHISPER_MODEL
    import io
    from faster_whisper import WhisperModel
    if _whisper["model"] is None:
        _whisper["model"] = WhisperModel(WHISPER_MODEL, device="auto", compute_type="int8")
    segs, info = _whisper["model"].transcribe(io.BytesIO(audio_bytes), language=lang_hint if lang_hint in ("en", "hi", "te") else None)
    text = " ".join(s.text for s in segs).strip()
    return {"text": text, "lang": info.language, "engine": f"faster-whisper ({WHISPER_MODEL}, on-prem)"}
