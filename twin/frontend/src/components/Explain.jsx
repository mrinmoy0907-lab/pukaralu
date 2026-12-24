import React, { useEffect, useRef, useState } from 'react'

/** Plain-language pop-ups for every control.
 *  Hover / focus a control → a card says, in simple words, what will happen if you click it.
 *  Click it → a short card confirms what is happening now.
 *  Text comes from data-explain (and optional data-explain-title / data-explain-do); any control that only has a
 *  title attribute gets the same card. Can be switched off in the user menu ("Guide tips"). */
const KEY = 'pdt_guide'
export const guideOn = () => { try { return localStorage.getItem(KEY) === '1' } catch { return false } }
export const setGuide = (v) => { try { localStorage.setItem(KEY, v ? '1' : '0') } catch {} window.dispatchEvent(new CustomEvent('pdt-guide', { detail: v })) }

const pick = (el) => el?.closest?.('[data-explain], button[title], a[title], [role="button"][title], select[title], label[title]')

function place(rect, w = 300, h = 110) {
  const vw = window.innerWidth, vh = window.innerHeight
  let left = Math.min(Math.max(8, rect.left + rect.width / 2 - w / 2), vw - w - 8)
  let top = rect.bottom + 10
  let up = false
  if (top + h > vh - 8) { top = rect.top - h - 10; up = true }
  // side bar items: open to the right
  if (rect.left < 240 && rect.width < 260 && rect.right < 300) { left = rect.right + 12; top = Math.max(8, Math.min(rect.top - 8, vh - h - 8)); up = null }
  return { left, top, up }
}

export default function ExplainLayer() {
  const [on, setOn] = useState(guideOn())
  const [hov, setHov] = useState(null)
  const [did, setDid] = useState(null)
  const timer = useRef()
  const doneT = useRef()
  useEffect(() => { const h = (e) => setOn(!!e.detail); window.addEventListener('pdt-guide', h); return () => window.removeEventListener('pdt-guide', h) }, [])
  useEffect(() => {
    if (!on) { setHov(null); setDid(null); return undefined }
    const read = (el) => {
      if (el.hasAttribute('title') && !el.dataset.explain) { el.dataset.explain = el.getAttribute('title'); el.removeAttribute('title') }
      const text = el.dataset.explain
      if (!text) return null
      const title = el.dataset.explainTitle || (el.getAttribute('aria-label') || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 48)
      const tag = el.tagName
      const field = (tag === 'INPUT' && !/checkbox|radio/.test(el.type)) || tag === 'SELECT'
      const mode = el.dataset.explainInfo != null ? 'info' : field ? 'field' : 'click'
      return { text, title, rect: el.getBoundingClientRect(), doText: el.dataset.explainDo, mode }
    }
    const over = (e) => {
      const el = pick(e.target)
      clearTimeout(timer.current)
      if (!el) { setHov(null); return }
      const info = read(el)
      if (!info) return
      timer.current = setTimeout(() => setHov(info), 380)
    }
    const out = (e) => { const el = pick(e.target); if (el && el.contains(e.relatedTarget)) return; clearTimeout(timer.current); setHov(null) }
    const click = (e) => {
      const el = pick(e.target)
      if (!el) return
      const info = read(el)
      if (!info || info.mode !== 'click' || el.dataset.explainQuiet != null) return
      clearTimeout(timer.current); setHov(null)
      clearTimeout(doneT.current)
      setDid({ ...info, text: info.doText || info.text })
      doneT.current = setTimeout(() => setDid(null), 4200)
    }
    const key = (e) => { if (e.key === 'Escape') { setHov(null); setDid(null) } }
    document.addEventListener('mouseover', over)
    document.addEventListener('mouseout', out)
    document.addEventListener('focusin', over)
    document.addEventListener('focusout', out)
    document.addEventListener('click', click, true)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('mouseover', over); document.removeEventListener('mouseout', out)
      document.removeEventListener('focusin', over); document.removeEventListener('focusout', out)
      document.removeEventListener('click', click, true); document.removeEventListener('keydown', key)
    }
  }, [on])
  if (!on) return null
  return (
    <>
      {hov && (() => { const p = place(hov.rect); return (
        <div className={`xp ${p.up === null ? 'side' : p.up ? 'up' : ''}`} style={{ left: p.left, top: p.top }} role="tooltip">
          <div className="xp-h"><span className="xp-i">i</span>{hov.mode === 'info' ? <>What this shows{hov.title ? <> · <b>{hov.title}</b></> : null}</> : hov.mode === 'field' ? <>If you change <b>{hov.title || 'this'}</b></> : hov.title ? <>If you click <b>{hov.title}</b></> : 'What this does'}</div>
          <div className="xp-t">{hov.text}</div>
        </div>) })()}
      {did && (
        <div className="xp-done" role="status" aria-live="polite">
          <span className="xp-pulse" />
          <div><div className="xp-h">Now happening{did.title ? ` · ${did.title}` : ''}</div><div className="xp-t">{did.text}</div></div>
          <button className="iconbtn" aria-label="Close" onClick={() => setDid(null)}>×</button>
        </div>
      )}
    </>
  )
}
