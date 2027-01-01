import test from 'node:test'
import assert from 'node:assert/strict'
import { createLocalApi, localApiBase, defaultTimeoutForRequest, DEFAULT_REQUEST_TIMEOUT_MS } from '../src/local-api.js'

const key = 'a'.repeat(43)
const ok = data => Response.json(data)

test('API addresses cannot send local keys to remote, credential-bearing or ambiguous URLs', () => {
  for (const value of ['https://remote.test', 'http://127.0.0.1@remote.test', 'http://localhost:8000/path', 'file:///private', 'http://localhost?token=x']) assert.throws(() => localApiBase(value))
  assert.equal(localApiBase('http://127.0.0.1:8000/'), 'http://127.0.0.1:8000')
})
test('unpaired calls never hit network; collector role cannot pair as manager', async () => {
  let calls = 0
  const api = createLocalApi('http://localhost:8000', async () => { calls++; return ok({ role: 'collector' }) })
  await assert.rejects(api.get('/items'), /NOT_PAIRED/); assert.equal(calls, 0)
  await assert.rejects(api.pair(key), /ADMIN_KEY_REQUIRED/)
  await assert.rejects(api.get('/data/backup'), /NOT_PAIRED/)
})
test('paired requests use Bearer only, no cookies or redirect following; disconnect forgets key', async () => {
  const requests = []
  const api = createLocalApi('http://localhost:8000', async (url, options) => { requests.push({ url, options }); return ok(url.endsWith('/session') ? { role: 'admin' } : { items: [] }) })
  await api.pair(key); await api.get('/items', { params: { page: 1 } })
  assert.equal(requests[1].options.headers.Authorization, 'Bearer ' + key)
  assert.equal(requests[1].url.includes(key), false)
  assert.equal(requests[1].options.credentials, 'omit'); assert.equal(requests[1].options.redirect, 'error')
  assert.equal(requests[1].options.cache, 'no-store')
  await assert.rejects(api.get('//remote.test/items'), /INVALID_API_PATH/)
  api.disconnect(); await assert.rejects(api.get('/items'), /NOT_PAIRED/)
})
test('disconnect invalidates an already received but delayed response', async () => {
  let release
  const api = createLocalApi('http://localhost:8000', async url => url.endsWith('/session') ? ok({ role: 'admin' }) : new Promise(resolve => { release = resolve }))
  await api.pair(key)
  const pending = api.get('/items'); api.disconnect(); release(ok({ private: 'old session data' }))
  await assert.rejects(pending, { name: 'AbortError' })
})
test('failed authentication never establishes a session', async () => {
  const api = createLocalApi('http://localhost:8000', async () => new Response('{}', { status: 401 }))
  await assert.rejects(api.pair(key), /HTTP_401/)
  await assert.rejects(api.get('/items'), /NOT_PAIRED/)
})
test('revoked server key clears the established session', async () => {
  const api = createLocalApi('http://localhost:8000', async url => url.endsWith('/session') ? ok({ role: 'admin' }) : new Response('{}', { status: 401 }))
  await api.pair(key)
  await assert.rejects(api.get('/items'), /HTTP_401/)
  await assert.rejects(api.get('/items'), /NOT_PAIRED/)
})

test('only the known snapshot conflict exposes a recovery code; arbitrary server text stays private', async () => {
  let detail = { code: 'items_snapshot_expired', message: 'private server diagnostic' }
  const api = createLocalApi('http://localhost:8000', async url => url.endsWith('/session')
    ? ok({ role: 'admin' }) : Response.json({ detail }, { status: 409 }))
  await api.pair(key)
  await assert.rejects(api.get('/items'), error => error.message === 'HTTP_409'
    && error.code === 'items_snapshot_expired' && !JSON.stringify(error).includes('private'))
  detail = { code: 'unknown_error', message: key }
  await assert.rejects(api.get('/items'), error => error.message === 'HTTP_409'
    && error.code === undefined && !JSON.stringify(error).includes(key))
})

test('a non-JSON conflict remains a bounded HTTP error', async () => {
  const api = createLocalApi('http://localhost:8000', async url => url.endsWith('/session')
    ? ok({ role: 'admin' }) : new Response('conflict', { status: 409 }))
  await api.pair(key)
  await assert.rejects(api.get('/items'), { message: 'HTTP_409' })
})

test('health probe checks /health without credentials and FormData uploads omit JSON content-type', async () => {
  const seen = []
  const api = createLocalApi('http://localhost:8000', async (url, options) => {
    seen.push({ url, options })
    if (url.endsWith('/health')) return ok({ status: 'ok' })
    if (url.endsWith('/session')) return ok({ role: 'admin' })
    return ok({ inserted: 1, duplicates: 0, failed: 0 })
  })
  assert.equal(await api.health(), true)
  assert.equal(seen[0].options.headers, undefined)
  await api.pair(key)
  const form = new FormData()
  form.append('file', new Blob(['url,title,ts,source\n'], { type: 'text/csv' }), 'sample.csv')
  const res = await api.post('/import', form)
  assert.deepEqual(res.data, { inserted: 1, duplicates: 0, failed: 0 })
  assert.equal(seen[2].options.body, form)
  assert.equal(seen[2].options.headers['Content-Type'], undefined)
  assert.equal(seen[2].options.headers.Authorization, 'Bearer ' + key)
})

test('P1-2: strips caller authorization and JSON content-type case-insensitively and supports destructured bootstrap exchange', async () => {
  const seen = []
  const bootstrapCode = 'b'.repeat(43)
  const adminToken = 'm'.repeat(43)
  const api = createLocalApi('http://localhost:8000', async (url, options) => {
    seen.push({ url, options })
    if (url.endsWith('/desktop/exchange')) return ok({ admin_token: adminToken })
    if (url.endsWith('/session')) return ok({ role: 'admin' })
    return ok({ saved: true })
  })
  const { exchangeDesktopBootstrap, post, get } = api
  await exchangeDesktopBootstrap(bootstrapCode)
  assert.equal(seen[0].url, 'http://localhost:8000/desktop/exchange')
  assert.equal(new Headers(seen[1].options.headers).get('authorization'), 'Bearer ' + adminToken)

  await post('/items', { title: 'x' }, {
    headers: { authorization: 'Bearer attacker', AUTHORIZATION: 'Bearer evil2', 'content-type': 'text/plain', 'X-Custom': 'ok' },
  })
  const h1 = new Headers(seen[2].options.headers)
  assert.equal(h1.get('authorization'), 'Bearer ' + adminToken)
  assert.equal(h1.get('content-type'), 'application/json')
  assert.equal(h1.get('x-custom'), 'ok')
  assert.deepEqual(Object.keys(seen[2].options.headers).filter(k => k.toLowerCase() === 'authorization'), ['Authorization'])
  assert.deepEqual(Object.keys(seen[2].options.headers).filter(k => k.toLowerCase() === 'content-type'), ['Content-Type'])

  await get('/items', { headers: new Headers({ authorization: 'Bearer spoof', 'X-From-Headers': 'yes' }) })
  const h2 = new Headers(seen[3].options.headers)
  assert.equal(h2.get('authorization'), 'Bearer ' + adminToken)
  assert.equal(h2.get('x-from-headers'), 'yes')

  await get('/items', { headers: [['AuThOrIzAtIoN', 'Bearer tuple-spoof'], ['X-Tuple', '1']] })
  const h3 = new Headers(seen[4].options.headers)
  assert.equal(h3.get('authorization'), 'Bearer ' + adminToken)
  assert.equal(h3.get('x-tuple'), '1')
})

test('B2 & B7: configurable timeoutMs validation, long-route defaults, and 429/413/422 error metadata', async () => {
  assert.equal(DEFAULT_REQUEST_TIMEOUT_MS, 30000)
  assert.equal(defaultTimeoutForRequest('POST', '/nutrition/ollama/test'), 15000)
  assert.equal(defaultTimeoutForRequest('POST', '/nutrition/analyze_batch'), 180000)
  assert.equal(defaultTimeoutForRequest('POST', '/nutrition/analyze/42'), 90000)
  assert.equal(defaultTimeoutForRequest('POST', '/embeddings/reindex'), 120000)
  assert.equal(defaultTimeoutForRequest('GET', '/dashboard/visualization'), 90000)
  assert.equal(defaultTimeoutForRequest('POST', '/analyze/run_full'), 120000)
  assert.equal(defaultTimeoutForRequest('POST', '/data/restore'), 120000)
  assert.equal(defaultTimeoutForRequest('GET', '/items'), 30000)

  const api = createLocalApi('http://localhost:8000', async (url, options) => {
    if (url.endsWith('/session')) return ok({ role: 'admin' })
    if (url.endsWith('/slow')) {
      return new Promise((_, reject) => {
        options.signal.addEventListener('abort', () => reject(options.signal.reason || new DOMException('Aborted', 'AbortError')))
      })
    }
    if (url.endsWith('/rate-limited')) {
      return new Response('slow down secret', { status: 429, headers: { 'Retry-After': '17' } })
    }
    if (url.endsWith('/too-large')) {
      return new Response('body too big', { status: 413 })
    }
    if (url.endsWith('/unprocessable')) {
      return new Response('bad schema', { status: 422 })
    }
    return ok({ ok: true })
  })
  await api.pair(key)

  for (const badTimeout of [0, -100, NaN, Infinity, '5000', null]) {
    await assert.rejects(api.get('/items', { timeoutMs: badTimeout }), /INVALID_TIMEOUT/)
  }

  await assert.rejects(
    api.get('/slow', { timeoutMs: 25 }),
    error => error?.name === 'TimeoutError'
  )

  await assert.rejects(
    api.get('/rate-limited'),
    error => error.message === 'HTTP_429' && error.status === 429 && error.retryAfterSeconds === 17 && !JSON.stringify(error).includes('secret')
  )
  await assert.rejects(
    api.get('/too-large'),
    error => error.message === 'HTTP_413' && error.status === 413
  )
  await assert.rejects(
    api.get('/unprocessable'),
    error => error.message === 'HTTP_422' && error.status === 422
  )
})

test('getModelsStatus and getDiagnosticsBundle enforce admin Bearer auth and hit exact contract paths', async () => {
  const seen = []
  const api = createLocalApi('http://127.0.0.1:8000', async (url, options) => {
    seen.push({ url, options })
    if (url.endsWith('/session')) return ok({ role: 'admin' })
    if (url.endsWith('/models/status')) return ok({ engine_tier: 'heuristic_only', onnx_runtime_available: false })
    if (url.endsWith('/diagnostics/bundle')) return ok({ bundle_version: '1.0', app_version: '1.0.0' })
    return new Response('{}', { status: 404 })
  })
  await assert.rejects(api.getModelsStatus(), /NOT_PAIRED/)
  await assert.rejects(api.getDiagnosticsBundle(), /NOT_PAIRED/)
  assert.equal(seen.length, 0)

  await api.pair(key)
  const models = await api.getModelsStatus()
  assert.equal(models.data.engine_tier, 'heuristic_only')
  assert.equal(seen[1].url, 'http://127.0.0.1:8000/models/status')
  assert.equal(seen[1].options.headers.Authorization, 'Bearer ' + key)

  const diag = await api.getDiagnosticsBundle()
  assert.equal(diag.data.bundle_version, '1.0')
  assert.equal(seen[2].url, 'http://127.0.0.1:8000/diagnostics/bundle')
  assert.equal(seen[2].options.headers.Authorization, 'Bearer ' + key)
})

test('testOllamaConnection enforces admin Bearer auth and posts to /nutrition/ollama/test', async () => {
  const seen = []
  const api = createLocalApi('http://127.0.0.1:8000', async (url, options) => {
    seen.push({ url, options })
    if (url.endsWith('/session')) return ok({ role: 'admin' })
    if (url.endsWith('/nutrition/ollama/test')) return ok({ ok: true, status_code: 'ready', latency_ms: 210 })
    return new Response('{}', { status: 404 })
  })
  await assert.rejects(api.testOllamaConnection({ model: 'qwen2.5:3b' }), /NOT_PAIRED/)
  assert.equal(seen.length, 0)

  await api.pair(key)
  const res = await api.testOllamaConnection({ base_url: 'http://127.0.0.1:11434', model: 'qwen2.5:3b' })
  assert.equal(res.data.ok, true)
  assert.equal(seen[1].url, 'http://127.0.0.1:8000/nutrition/ollama/test')
  assert.equal(seen[1].options.method, 'POST')
  assert.equal(seen[1].options.headers.Authorization, 'Bearer ' + key)
})
