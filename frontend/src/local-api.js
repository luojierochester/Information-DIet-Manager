// Keys stay in this page's memory; they are never placed in URLs or browser storage.
const KNOWN_CONFLICT_CODES = new Set(['items_snapshot_expired', 'analysis_snapshot_expired'])
export const DEFAULT_REQUEST_TIMEOUT_MS = 30000

export function defaultTimeoutForRequest(method, pathname) {
  const upper = String(method || 'GET').toUpperCase()
  const path = String(pathname || '')
  if (upper === 'POST' && path === '/nutrition/ollama/test') return 15000
  if (upper === 'POST' && path === '/nutrition/analyze_batch') return 180000
  if (upper === 'POST' && path.startsWith('/nutrition/analyze/')) return 90000
  if (upper === 'POST' && path === '/embeddings/reindex') return 120000
  if (upper === 'GET' && path === '/dashboard/visualization') return 90000
  if (upper === 'POST' && path === '/analyze/run_full') return 120000
  if (upper === 'POST' && path === '/data/restore') return 120000
  return DEFAULT_REQUEST_TIMEOUT_MS
}

function parseRetryAfterSeconds(headerValue) {
  if (typeof headerValue !== 'string' || !headerValue.trim()) return undefined
  const trimmed = headerValue.trim()
  if (/^\d+(?:\.\d+)?$/.test(trimmed)) {
    const sec = Number(trimmed)
    return Number.isFinite(sec) && sec > 0 ? Math.ceil(sec) : undefined
  }
  const targetMs = Date.parse(trimmed)
  if (!Number.isFinite(targetMs)) return undefined
  const delta = Math.ceil((targetMs - Date.now()) / 1000)
  return delta > 0 ? delta : undefined
}

export function localApiBase(value) {
  const url = new URL(value)
  if (!['http:', 'https:'].includes(url.protocol) || !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)
    || url.username || url.password || url.search || url.hash || url.pathname !== '/') throw new Error('INVALID_LOCAL_API')
  return url.origin
}

export function createLocalApi(base, fetchImpl = fetch) {
  const baseURL = localApiBase(base)
  let token = '', generation = 0
  const controllers = new Set()
  function disconnect() {
    token = ''; generation++
    for (const controller of controllers) controller.abort()
    controllers.clear()
  }
  async function health() {
    const url = new URL('/health', baseURL)
    try {
      const response = await fetchImpl(url.href, {
        method: 'GET', signal: AbortSignal.timeout(4000),
        redirect: 'error', credentials: 'omit', cache: 'no-store',
      })
      if (!response.ok) return false
      const payload = await response.json().catch(() => null)
      return payload?.status === 'ok'
    } catch {
      return false
    }
  }
  async function request(method, path, data, options = {}, candidate = token) {
    if (!candidate) throw new Error('NOT_PAIRED')
    if (!path.startsWith('/') || path.startsWith('//')) throw new Error('INVALID_API_PATH')
    const url = new URL(path, baseURL)
    if (url.origin !== baseURL) throw new Error('INVALID_API_PATH')
    const rawTimeout = options.timeoutMs
    let timeoutMs = defaultTimeoutForRequest(method, url.pathname)
    if (rawTimeout !== undefined) {
      if (typeof rawTimeout !== 'number' || !Number.isFinite(rawTimeout) || rawTimeout <= 0) {
        throw new Error('INVALID_TIMEOUT')
      }
      timeoutMs = Math.max(1, Math.round(rawTimeout))
    }
    for (const [key, value] of Object.entries(options.params || {})) {
      if (value !== undefined && value !== null && value !== '') url.searchParams.set(key, String(value))
    }
    const epoch = generation, controller = new AbortController()
    controllers.add(controller)
    const signals = [controller.signal, AbortSignal.timeout(timeoutMs)]
    if (options.signal) signals.push(options.signal)
    try {
      const isFormData = typeof FormData !== 'undefined' && data instanceof FormData
      const body = (isFormData || data instanceof Blob) ? data : data === undefined ? undefined : JSON.stringify(data)
      const setJsonContentType = body !== undefined && !isFormData
      const headers = {}
      const rawHeaders = options.headers
      const entries = rawHeaders instanceof Headers
        ? [...rawHeaders.entries()]
        : Array.isArray(rawHeaders)
          ? rawHeaders.filter(entry => Array.isArray(entry) && entry.length >= 2).map(([k, v]) => [String(k), String(v)])
          : (rawHeaders && typeof rawHeaders === 'object' ? Object.entries(rawHeaders) : [])
      for (const [key, value] of entries) {
        const lower = key.toLowerCase()
        if (lower === 'authorization' || (setJsonContentType && lower === 'content-type')) continue
        if (key === '__proto__' || key === 'constructor' || key === 'prototype') continue
        headers[key] = value
      }
      if (setJsonContentType) headers['Content-Type'] = 'application/json'
      headers.Authorization = 'Bearer ' + candidate
      const response = await fetchImpl(url.href, {
        method, body, signal: AbortSignal.any(signals), redirect: 'error', credentials: 'omit', cache: 'no-store',
        headers,
      })
      if (!response.ok) {
        if (response.status === 401 && epoch === generation) disconnect()
        const error = new Error('HTTP_' + response.status)
        error.status = response.status
        // Only expose known public recovery signals, never arbitrary server text.
        if (response.status === 409) {
          const problem = await response.json().catch(() => null)
          const code = problem?.detail?.code
          if (KNOWN_CONFLICT_CODES.has(code)) error.code = code
        } else if (response.status === 429) {
          const retryAfter = parseRetryAfterSeconds(response.headers?.get?.('retry-after'))
          if (retryAfter !== undefined) error.retryAfterSeconds = retryAfter
        }
        throw error
      }
      const result = options.responseType === 'blob' ? await response.blob() : await response.json()
      if (epoch !== generation) throw new DOMException('Session changed', 'AbortError')
      return { data: result }
    } finally { controllers.delete(controller) }
  }
  async function pair(candidate) {
    disconnect()
    if (!/^[A-Za-z0-9_-]{43,128}$/.test(candidate)) throw new Error('INVALID_KEY')
    const response = await request('GET', '/session', undefined, {}, candidate)
    if (response.data?.role !== 'admin') throw new Error('ADMIN_KEY_REQUIRED')
    token = candidate
  }
  return {
    disconnect,
    health,
    pair,
    async exchangeDesktopBootstrap(bootstrapCode) {
      disconnect()
      if (!/^[A-Za-z0-9_-]{43,128}$/.test(bootstrapCode)) throw new Error('INVALID_BOOTSTRAP')
      const url = new URL('/desktop/exchange', baseURL)
      const epoch = generation
      const controller = new AbortController()
      controllers.add(controller)
      try {
        const response = await fetchImpl(url.href, {
          method: 'POST',
          body: JSON.stringify({ bootstrap_code: bootstrapCode }),
          headers: { 'Content-Type': 'application/json' },
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8000)]),
          redirect: 'error',
          credentials: 'omit',
          cache: 'no-store',
        })
        if (epoch !== generation || controller.signal.aborted) {
          throw new DOMException('Session changed', 'AbortError')
        }
        if (!response.ok) throw new Error('HTTP_' + response.status)
        const payload = await response.json().catch(() => null)
        if (epoch !== generation || controller.signal.aborted) {
          throw new DOMException('Session changed', 'AbortError')
        }
        if (typeof payload?.admin_token !== 'string') throw new Error('INVALID_BOOTSTRAP_RESPONSE')
        await pair(payload.admin_token)
      } finally {
        controllers.delete(controller)
      }
    },
    get: (path, options) => request('GET', path, undefined, options),
    post: (path, data, options) => request('POST', path, data, options),
    delete: (path, options) => request('DELETE', path, undefined, options),
    getModelsStatus: (options) => request('GET', '/models/status', undefined, options),
    getDiagnosticsBundle: (options) => request('GET', '/diagnostics/bundle', undefined, options),
    testOllamaConnection: (data, options) => request('POST', '/nutrition/ollama/test', data, options),
  }
}
