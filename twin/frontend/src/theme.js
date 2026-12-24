// Themes: dark "Command centre" (default, video wall / night shift) and light "Day";
// plus an accent colour (blue, saffron, teal, violet). Remembered per browser.
const KEY = 'pdt_theme'
const AKEY = 'pdt_accent'
export const ACCENTS = [
  ['blue', 'Ganga blue', '#2f8cff'],
  ['saffron', 'Saffron', '#f39c12'],
  ['teal', 'Teal', '#14b8a6'],
  ['violet', 'Violet', '#8b5cf6'],
]
export function getTheme() {
  try { return localStorage.getItem(KEY) || 'dark' } catch { return 'dark' }
}
export function getAccent() {
  try { return localStorage.getItem(AKEY) || 'blue' } catch { return 'blue' }
}
export function applyTheme(t = getTheme(), a = getAccent()) {
  document.documentElement.dataset.theme = t
  document.documentElement.dataset.accent = a
}
export function setTheme(t) {
  try { localStorage.setItem(KEY, t) } catch {}
  applyTheme(t)
  window.dispatchEvent(new CustomEvent('pdt-theme', { detail: t }))
}
export function setAccent(a) {
  try { localStorage.setItem(AKEY, a) } catch {}
  applyTheme(getTheme(), a)
  window.dispatchEvent(new CustomEvent('pdt-theme', { detail: getTheme() + ':' + a }))
}
export const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim()
