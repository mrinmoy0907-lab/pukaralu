import Icon from './Icon'
import React, { useEffect, useRef, useState } from 'react'
import { useNavigate, useLocation } from 'react-router-dom'
import { api, auth } from '../api'
import { useLive } from '../store'
import { sendMapActions } from '../mapstyle'

// UC-18 voice avatar: Telugu / Hindi / English, speech in → map action + spoken reply.
// Speech-to-text: on-prem faster-whisper when the server has it, else the browser engine, else typing.
const LANGS = [{ code: '', label: 'Auto' }, { code: 'te', label: 'తెలుగు', bcp: 'te-IN' }, { code: 'hi', label: 'हिंदी', bcp: 'hi-IN' }, { code: 'en', label: 'English', bcp: 'en-IN' }]
const BCP = { te: 'te-IN', hi: 'hi-IN', en: 'en-IN' }
const ROLES = ['R1', 'R2', 'R3', 'R8']

function speak(text, lang) {
  try {
    const s = window.speechSynthesis
    if (!s) return
    s.cancel()
    const u = new SpeechSynthesisUtterance(text)
    u.lang = BCP[lang] || 'en-IN'
    const v = s.getVoices().find((x) => x.lang === u.lang) || s.getVoices().find((x) => x.lang.startsWith(lang))
    if (v) u.voice = v
    s.speak(u)
  } catch {}
}

export default function VoiceAvatar() {
  const { toast } = useLive()
  const nav = useNavigate()
  const loc = useLocation()
  const [open, setOpen] = useState(false)
  const [lang, setLang] = useState('')
  const [text, setText] = useState('')
  const [state, setState] = useState('idle') // idle | listening | thinking | speaking
  const [log, setLog] = useState([])
  const [meta, setMeta] = useState(null)
  const [mute, setMute] = useState(false)
  const rec = useRef(null)
  const media = useRef(null)
  const role = auth.user?.role

  useEffect(() => { if (open && !meta) api.get('/api/voice/meta').then(setMeta).catch(() => setMeta({ examples: [] })) }, [open, meta])

  if (!ROLES.includes(role)) return null
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition

  const run = async (q, extra = {}) => {
    if (!q.trim()) return
    setState('thinking')
    setLog((l) => [...l.slice(-12), { who: 'you', text: q }])
    try {
      const r = await api.post('/api/voice/command', { text: q, lang: lang || undefined, ...extra })
      setLog((l) => [...l, { who: 'avatar', text: r.reply, r }])
      if (!mute) { setState('speaking'); speak(r.reply, r.lang); setTimeout(() => setState('idle'), Math.min(9000, 600 + r.reply.length * 55)) } else setState('idle')
      const mapActs = (r.actions || []).filter((a) => ['fly', 'layer', 'panel', 'highlight', 'route'].includes(a.type))
      const navAct = (r.actions || []).find((a) => a.type === 'navigate')
      if (navAct) nav(navAct.to)
      else if (mapActs.length) { if (!loc.pathname.startsWith('/live')) nav('/live'); setTimeout(() => sendMapActions(mapActs), 50) }
    } catch (e) { setState('idle'); toast(e.message, 'danger') }
    setText('')
  }

  const listen = async () => {
    if (state === 'listening') { rec.current?.stop?.(); media.current?.stop?.(); return }
    if (meta?.server_stt) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
        const mr = new MediaRecorder(stream)
        const chunks = []
        mr.ondataavailable = (e) => chunks.push(e.data)
        mr.onstop = async () => {
          stream.getTracks().forEach((t) => t.stop())
          setState('thinking')
          const fd = new FormData(); fd.append('file', new Blob(chunks, { type: 'audio/webm' }), 'q.webm'); if (lang) fd.append('lang', lang)
          try {
            const r = await fetch('/api/voice/stt', { method: 'POST', body: fd, headers: { Authorization: `Bearer ${auth.token}` } }).then((x) => x.json())
            if (r.text) run(r.text); else setState('idle')
          } catch { setState('idle') }
        }
        media.current = mr; mr.start(); setState('listening')
        setTimeout(() => mr.state === 'recording' && mr.stop(), 7000)
        return
      } catch { /* fall through to browser engine */ }
    }
    if (!SR) { toast('Speech recognition not available in this browser – type the command instead', 'info'); return }
    const r = new SR()
    r.lang = BCP[lang] || 'te-IN'
    r.interimResults = true
    r.onresult = (e) => {
      const t = Array.from(e.results).map((x) => x[0].transcript).join('')
      setText(t)
      if (e.results[e.results.length - 1].isFinal) run(t)
    }
    r.onerror = () => setState('idle')
    r.onend = () => setState((s) => (s === 'listening' ? 'idle' : s))
    rec.current = r; r.start(); setState('listening')
  }

  return (
    <>
      <button className={'sm voice-btn ' + (open ? 'primary' : '')} title="Voice avatar (UC-18) – Telugu / Hindi / English" aria-label="Open voice avatar" onClick={() => setOpen(!open)}><Icon name="mic" /></button>
      {open && (
        <div className="voice-panel" role="dialog" aria-label="Voice avatar">
          <div className="row" style={{ marginBottom: 8 }}>
            <div className={'voice-orb ' + state} aria-hidden="true">{state === 'thinking' ? '…' : <Icon name="mic" size={20} />}</div>
            <div className="grow"><b>Voice avatar</b></div>
            <button className="sm ghost" onClick={() => setOpen(false)} aria-label="Close"><Icon name="close" size={14} /></button>
          </div>
          <div className="row" style={{ marginBottom: 6 }}>
            {LANGS.map((l) => <button key={l.code} className={'sm ' + (lang === l.code ? 'primary' : '')} onClick={() => setLang(l.code)}>{l.label}</button>)}
            <label className="row right" style={{ fontSize: 12 }}><input type="checkbox" checked={!mute} onChange={() => setMute(!mute)} />speak</label>
          </div>
          <div className="voice-log scroll">
            {log.length === 0 && <div className="muted" style={{ fontSize: 12 }}>Tap and speak, or type. Try:</div>}
            {log.length === 0 && (meta?.examples || []).map((x) => <button key={x} className="sm ghost chip" onClick={() => run(x)}>{x}</button>)}
            {log.map((m, i) => (
              <div key={i} className={'vmsg ' + m.who}>
                <div>{m.text}</div>
                {m.r?.draft && (
                  <div className="row" style={{ marginTop: 4 }}>
                    <span className="badge b-Draft">Draft – not sent</span>
                    <button className="sm primary" onClick={async () => {
                      try { await api.post(m.r.draft.endpoint, m.r.draft.body || {}); toast('Confirmed and sent', 'ok') } catch (e) { toast(e.message, 'danger') }
                    }}>Confirm</button>
                  </div>
                )}
                {m.r && <div className="muted" style={{ fontSize: 10.5 }}>{m.r.intent} · {m.r.lang} · data {m.r.data_time?.slice(11, 16)}{m.r.sim ? ' · SIM' : ''}</div>}
              </div>
            ))}
          </div>
          <form className="row" onSubmit={(e) => { e.preventDefault(); run(text) }}>
            <button type="button" className={'sm ' + (state === 'listening' ? 'danger' : 'primary')} onClick={listen} aria-label="Speak">{state === 'listening' ? '■' : <Icon name="mic" size={14} />}</button>
            <input className="grow" value={text} onChange={(e) => setText(e.target.value)} placeholder="रामकुंड घाटाचा हीट मॅप दाखवा…" aria-label="Voice command text" />
            <button className="sm" disabled={state === 'thinking'}>Send</button>
          </form>
          <div className="muted" style={{ fontSize: 10.5, marginTop: 4 }}>Speech: {meta?.server_stt ? 'on-prem Whisper (server)' : SR ? 'browser engine' : 'typing only'} · voice: browser speech synthesis</div>
        </div>
      )}
    </>
  )
}
