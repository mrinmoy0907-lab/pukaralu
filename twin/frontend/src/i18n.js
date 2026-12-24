const dict = {
  hi: {
    'Live Monitor': 'लाइव मॉनिटर', 'Alerts & Tasks': 'अलर्ट और कार्य', 'Risk Dashboard': 'जोखिम डैशबोर्ड', 'Missing Persons': 'खोया-पाया',
    'Kovvur': 'कोव्वूर', 'Calendar & Processions': 'पर्व व शोभायात्रा', 'Traffic & Parking': 'यातायात व पार्किंग', 'Routing': 'मार्ग',
    'AI Assistant': 'एआई सहायक', 'Operations': 'संचालन', 'Planning': 'योजना', 'Post-Pushkaralu': 'मेला पश्चात', 'Admin': 'प्रशासन',
    'Zones': 'ज़ोन', 'Capacity': 'क्षमता', 'Camera Coverage': 'कैमरा कवरेज', 'PA Audibility': 'पीए श्रव्यता', 'Site Suitability': 'स्थल उपयुक्तता',
    'Crowd Simulation': 'भीड़ अनुकरण', 'Replay & Debrief': 'रीप्ले व समीक्षा', 'Decommissioning': 'हटाना', 'Reuse Package': 'पुन: उपयोग',
    'Environment': 'पर्यावरण', 'Alert Rules': 'अलर्ट नियम', 'Data Feeds': 'डेटा फीड', 'Forecast Accuracy': 'पूर्वानुमान सटीकता',
    'Audit & Messages': 'ऑडिट व संदेश', 'Users & Settings': 'उपयोगकर्ता व सेटिंग', 'Sign out': 'साइन आउट',
  },
  te: {
    'Live Monitor': 'లైవ్ మానిటర్', 'Alerts & Tasks': 'అలర్ట్‌లు & పనులు', 'Risk Dashboard': 'రిస్క్ డాష్‌బోర్డ్', 'Missing Persons': 'తప్పిపోయిన వారు',
    'Kovvur': 'కొవ్వూరు', 'Calendar & Processions': 'పర్వదినాలు & ఊరేగింపులు', 'Traffic & Parking': 'ట్రాఫిక్ & పార్కింగ్', 'Routing': 'మార్గాలు',
    'AI Assistant': 'ఏఐ సహాయకుడు', 'Operations': 'కార్యకలాపాలు', 'Planning': 'ప్రణాళిక', 'Post-Pushkaralu': 'పుష్కరాల తర్వాత', 'Admin': 'నిర్వహణ',
    'Zones': 'జోన్లు', 'Capacity': 'సామర్థ్యం', 'Camera Coverage': 'కెమెరా కవరేజ్', 'Crowd Simulation': 'జన సమూహ అనుకరణ', 'Sign out': 'సైన్ అవుట్',
  },

}
let lang = (() => { try { return localStorage.getItem('pdt_lang') || 'en' } catch { return 'en' } })()
export const getLang = () => lang
export const setLang = (l) => { lang = l; try { localStorage.setItem('pdt_lang', l) } catch {} }
export const t = (s) => (dict[lang] && dict[lang][s]) || s
