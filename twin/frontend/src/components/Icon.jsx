import React from 'react'

// One consistent 24-px line icon set (stroke icons in the style of Lucide, ISC licence) – replaces emoji pictographs.
const P = {
  live: <><circle cx="12" cy="12" r="2" /><path d="M16.2 7.8a6 6 0 0 1 0 8.4M7.8 16.2a6 6 0 0 1 0-8.4M19 5a10 10 0 0 1 0 14M5 19A10 10 0 0 1 5 5" /></>,
  alert: <><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" /><path d="M12 9v4M12 17h.01" /></>,
  risk: <><path d="M3 3v18h18" /><path d="M7 16v-3M11 16V9M15 16v-5M19 16V6" /></>,
  missing: <><circle cx="10" cy="8" r="4" /><path d="M2 21a8 8 0 0 1 11-7.5" /><circle cx="17.5" cy="17.5" r="3" /><path d="m21 21-1.4-1.4" /></>,
  temple: <><path d="M12 2 9 7h6l-3-5zM6 11h12M7 7h10l1 4H6l1-4zM5 21V11M19 21V11M9.5 21v-5a2.5 2.5 0 0 1 5 0v5M3 21h18" /></>,
  calendar: <><rect x="3" y="4" width="18" height="18" rx="2" /><path d="M16 2v4M8 2v4M3 10h18" /></>,
  traffic: <><path d="M5 17h14M6 17V9l2-4h8l2 4v8" /><circle cx="8" cy="17" r="2" /><circle cx="16" cy="17" r="2" /><path d="M6 11h12" /></>,
  route: <><circle cx="6" cy="19" r="3" /><circle cx="18" cy="5" r="3" /><path d="M9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15" /></>,
  assistant: <><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z" /><path d="M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9L19 15z" /></>,
  zones: <><path d="M12 2 3 8.5 6.5 20h11L21 8.5 12 2z" /></>,
  capacity: <><path d="M12 3v18M5 7h14M7 7l-4 8a4 4 0 0 0 8 0L7 7zM17 7l-4 8a4 4 0 0 0 8 0l-4-8zM8 21h8" /></>,
  camera: <><path d="M23 7l-7 5 7 5V7z" /><rect x="1" y="5" width="15" height="14" rx="2" /></>,
  target: <><circle cx="12" cy="12" r="10" /><circle cx="12" cy="12" r="6" /><circle cx="12" cy="12" r="2" /></>,
  pa: <><path d="M3 11v2a1 1 0 0 0 1 1h3l5 4V6L7 10H4a1 1 0 0 0-1 1z" /><path d="M16 9a3 3 0 0 1 0 6M19 6a7 7 0 0 1 0 12" /></>,
  site: <><path d="M3 20 12 4l9 16H3z" /><path d="M12 4v16M9 20l3-5 3 5" /></>,
  sim: <><rect x="4" y="4" width="16" height="16" rx="2" /><rect x="9" y="9" width="6" height="6" /><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3" /></>,
  replay: <><path d="M3 12a9 9 0 1 0 3-6.7L3 8" /><path d="M3 3v5h5M12 7v5l3 3" /></>,
  decom: <><path d="M7 19H4.8a1.8 1.8 0 0 1-1.6-2.7L6.5 11M11 19h8.2a1.8 1.8 0 0 0 1.6-2.7l-1.3-2.2M14 16l-3 3 3 3M8.3 13.6 6.5 11 3.9 12.6M9.3 5.7l1-1.7a1.8 1.8 0 0 1 3.1 0L17.6 11M15 10.5l2.6 1.5 1.6-2.6" /></>,
  pkg: <><path d="M21 8 12 3 3 8v8l9 5 9-5V8z" /><path d="M3 8l9 5 9-5M12 13v8M7.5 5.5l9 5" /></>,
  water: <><path d="M2 13c2 0 2-2 4-2s2 2 4 2 2-2 4-2 2 2 4 2 2-2 4-2" /><path d="M2 19c2 0 2-2 4-2s2 2 4 2 2-2 4-2 2 2 4 2 2-2 4-2" /><path d="M12 3v5M9.5 6 12 8.5 14.5 6" /></>,
  doc: <><path d="M6 2h9l5 5v15H6z" /><path d="M14 2v6h6M9 13h8M9 17h6" /></>,
  env: <><path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.5 19 2c1 2 2 4.2 2 8 0 5.5-4.8 10-10 10z" /><path d="M2 21c0-3 1.9-5.4 5.2-6" /></>,
  rules: <><path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6" /></>,
  feeds: <><path d="M4.9 19.1C1 15.2 1 8.8 4.9 4.9M7.8 16.2a6 6 0 0 1 0-8.4M16.2 7.8a6 6 0 0 1 0 8.4M19.1 4.9C23 8.8 23 15.1 19.1 19" /><circle cx="12" cy="12" r="2" /></>,
  forecast: <><path d="M22 7l-8.5 8.5-5-5L2 17" /><path d="M16 7h6v6" /></>,
  audit: <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M16 13H8M16 17H8M10 9H8" /></>,
  users: <><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><path d="M23 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8" /></>,
  data: <><ellipse cx="12" cy="5" rx="9" ry="3" /><path d="M21 12c0 1.7-4 3-9 3s-9-1.3-9-3" /><path d="M3 5v14c0 1.7 4 3 9 3s9-1.3 9-3V5" /></>,
  phone: <><rect x="5" y="2" width="14" height="20" rx="2" /><path d="M12 18h.01" /></>,
  api: <><path d="m16 18 6-6-6-6M8 6l-6 6 6 6" /></>,
  layers: <><path d="m12 2 10 5-10 5L2 7l10-5z" /><path d="m2 17 10 5 10-5M2 12l10 5 10-5" /></>,
  mic: <><rect x="9" y="2" width="6" height="12" rx="3" /><path d="M19 10v1a7 7 0 0 1-14 0v-1M12 19v3" /></>,
  bell: <><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" /><path d="M13.7 21a2 2 0 0 1-3.4 0" /></>,
  belloff: <><path d="M13.7 21a2 2 0 0 1-3.4 0M18.6 13A17.9 17.9 0 0 1 18 8M6.3 6.3A5.9 5.9 0 0 0 6 8c0 7-3 9-3 9h14M18 8a6 6 0 0 0-9.3-5M1 1l22 22" /></>,
  search: <><circle cx="11" cy="11" r="7" /><path d="m21 21-4.3-4.3" /></>,
  menu: <><path d="M3 6h18M3 12h18M3 18h18" /></>,
  chevron: <><path d="m6 9 6 6 6-6" /></>,
  close: <><path d="M18 6 6 18M6 6l12 12" /></>,
  plus: <><path d="M12 5v14M5 12h14" /></>,
  pencil: <><path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z" /></>,
  trash: <><path d="M3 6h18M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6M10 11v6M14 11v6M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" /></>,
  pointer: <><path d="M3 3l7.1 17 2.5-7.4L20 10 3 3z" /><path d="m13 13 6 6" /></>,
  gate: <><path d="M4 21V5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v16M2 21h20M9 21V9h6v12" /></>,
  obstruction: <><rect x="3" y="3" width="18" height="18" rx="2" strokeDasharray="3 3" /><path d="M8 8h8v8H8z" /></>,
  polygon: <><path d="M12 2 3 8.5 6.5 20h11L21 8.5 12 2z" /><circle cx="12" cy="2.5" r="1.2" /><circle cx="3.3" cy="8.6" r="1.2" /><circle cx="20.7" cy="8.6" r="1.2" /></>,
  check: <><path d="M20 6 9 17l-5-5" /></>,
  checkcircle: <><path d="M22 11.1V12a10 10 0 1 1-5.9-9.1" /><path d="M22 4 12 14l-3-3" /></>,
  refresh: <><path d="M21 12a9 9 0 0 1-15 6.7L3 16M3 12a9 9 0 0 1 15-6.7L21 8" /><path d="M21 3v5h-5M3 21v-5h5" /></>,
  user: <><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></>,
  logout: <><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" /></>,
  sun: <><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></>,
  moon: <><path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8z" /></>,
  ruler: <><path d="M21.3 15.3 8.7 2.7a1 1 0 0 0-1.4 0L2.7 7.3a1 1 0 0 0 0 1.4l12.6 12.6a1 1 0 0 0 1.4 0l4.6-4.6a1 1 0 0 0 0-1.4z" /><path d="m7.5 10.5 2-2M10.5 13.5l2-2M13.5 16.5l2-2" /></>,
  pin: <><path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0z" /><circle cx="12" cy="10" r="3" /></>,
  globe: <><circle cx="12" cy="12" r="10" /><path d="M2 12h20M12 2a15 15 0 0 1 0 20M12 2a15 15 0 0 0 0 20" /></>,
  play: <><path d="m6 3 14 9-14 9V3z" /></>,
  pause: <><rect x="6" y="4" width="4" height="16" /><rect x="14" y="4" width="4" height="16" /></>,
  text: <><path d="M4 7V4h16v3M9 20h6M12 4v16" /></>,
  ambulance: <><path d="M10 17h4V5H2v12h3M20 17h2v-3.3a1 1 0 0 0-.3-.7L18 9h-4v8M6 9h4M8 7v4" /><circle cx="7.5" cy="17.5" r="2.5" /><circle cx="17.5" cy="17.5" r="2.5" /></>,
  hospital: <><path d="M12 6v4M14 8h-4M14 18h4V7l-6-5-6 5v11h4M18 22V11l2-1v12M6 22V11l-2-1v12M10 22v-4h4v4M2 22h20" /></>,
  shield: <><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /></>,
  download: <><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3" /></>,
  upload: <><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12" /></>,
  maximize: <><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" /></>,
  minimize: <><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5" /></>,
  widen: <><path d="M3 12h18M7 8l-4 4 4 4M17 8l4 4-4 4" /></>,
  ext: <><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" /></>,
  scenario: <><path d="M4 4h16v12H4zM8 20h8M12 16v4" /><path d="m10 8 4 2-4 2V8z" /></>,
}

export default function Icon({ name, size = 16, title, style, className = '' }) {
  return (
    <svg className={'i ' + className} viewBox="0 0 24 24" width={size} height={size} style={style} aria-hidden={title ? undefined : 'true'} role={title ? 'img' : undefined}>
      {title && <title>{title}</title>}
      {P[name] || P.zones}
    </svg>
  )
}

export function Logo({ size = 30 }) {
  // stylised temple shikhara over river waves – the Pushkaralu Twin mark
  return (
    <svg className="logo" viewBox="0 0 32 32" width={size} height={size} aria-hidden="true">
      <path d="M16 2 L19 8 L13 8 Z" fill="currentColor" />
      <path d="M11.5 9h9l2 9h-13z" fill="currentColor" opacity=".9" />
      <rect x="8" y="18" width="16" height="4" rx="1" fill="currentColor" />
      <path d="M3 26c2.5-2 5-2 7.5 0s5 2 7.5 0 5-2 7.5 0 3 1.5 3.5 1.2" stroke="#7fb6ff" strokeWidth="2" fill="none" strokeLinecap="round" />
    </svg>
  )
}
