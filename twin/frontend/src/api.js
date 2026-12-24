const TOKEN_KEY = 'pdt_token'
const FIELD_KEY = 'pdt_field_token'

export const auth = {
  get token() { try { return localStorage.getItem(TOKEN_KEY) } catch { return null } },
  set(token, user) { try { localStorage.setItem(TOKEN_KEY, token); localStorage.setItem('pdt_user', JSON.stringify(user)) } catch {} },
  get user() { try { return JSON.parse(localStorage.getItem('pdt_user') || 'null') } catch { return null } },
  clear() { try { localStorage.removeItem(TOKEN_KEY); localStorage.removeItem('pdt_user') } catch {} },
  get fieldToken() { try { return localStorage.getItem(FIELD_KEY) } catch { return null } },
  setField(t, team) { try { localStorage.setItem(FIELD_KEY, t); localStorage.setItem('pdt_team', JSON.stringify(team)) } catch {} },
  get team() { try { return JSON.parse(localStorage.getItem('pdt_team') || 'null') } catch { return null } },
  clearField() { try { localStorage.removeItem(FIELD_KEY); localStorage.removeItem('pdt_team') } catch {} },
}

// Messages shown to users never carry file paths, error codes or library names – those stay in the server log.
const TECH = /[A-Za-z]:\\|\\\\|\/(home|usr|tmp|var|opt|Users)\/|\.(py|js|json|onnx|db)\b|errno|winerror|traceback|exception|urlopen|socket|ssl|proxy|pip install|module|keyerror|typeerror|valueerror|attributeerror|nonetype|geos|sqlite|stack|0x[0-9a-f]{4,}/i
export function friendly(msg, status) {
  const m = String(msg || '').trim()
  if (!m || status >= 500 && !/^[A-Z][^{}<>]{0,160}$/.test(m)) return 'Something went wrong. Please try again; if it keeps happening, contact the administrator.'
  if (TECH.test(m) || m.length > 220 || /^[{[]/.test(m)) return 'This could not be completed. Please try again; if it keeps happening, contact the administrator.'
  return m
}

async function request(method, url, body, opts = {}) {
  const token = opts.field ? auth.fieldToken : auth.token
  const headers = {}
  if (token) headers.Authorization = `Bearer ${token}`
  let payload
  if (body instanceof FormData) payload = body
  else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body) }
  let r
  try { r = await fetch(url, { method, headers, body: payload }) } catch { throw new Error('The server is not reachable. Check that it is running and try again.') }
  if (r.status === 401 && !opts.field && !url.startsWith('/api/auth')) {
    auth.clear()
    if (!location.pathname.startsWith('/login')) location.href = '/login'
  }
  const ct = r.headers.get('content-type') || ''
  if (!r.ok) {
    let msg = r.statusText
    try { const j = await r.json(); msg = j.detail || JSON.stringify(j) } catch {}
    throw new Error(friendly(typeof msg === 'string' ? msg : '', r.status))
  }
  if (opts.blob) return r.blob()
  return ct.includes('application/json') ? r.json() : r.text()
}

export const api = {
  get: (u, o) => request('GET', u, undefined, o),
  post: (u, b = {}, o) => request('POST', u, b, o),
  put: (u, b = {}, o) => request('PUT', u, b, o),
  del: (u, o) => request('DELETE', u, undefined, o),
  async download(url, filename, method = 'GET', body) {
    const blob = await request(method, url, body, { blob: true })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = filename
    document.body.appendChild(a); a.click(); a.remove()
    setTimeout(() => URL.revokeObjectURL(a.href), 5000)
  },
  async upload(file, field = false) {
    const fd = new FormData(); fd.append('file', file)
    return request('POST', '/api/upload', fd, { field })
  },
}

export function withToken(url, field = false) {
  const t = field ? auth.fieldToken : auth.token
  return url + (url.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(t || '')
}
