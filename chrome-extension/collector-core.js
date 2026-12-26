/* Shared by the Manifest V3 worker and isolated Node behavior tests. */
globalThis.IDMCollector = (() => {
  'use strict';
  const STATE_KEY = 'idm_state_v1';
  const PENDING_PAIRING_KEY = 'idm_pending_pairing_v1';
  const SESSION_STATE_KEY = 'idm_session_state_v1';
  const MAX_VISIT_QUEUE = 100;
  const MAX_FEED_QUEUE = 100;
  const MAX_RESPONSE_BYTES = 4096;
  const LEGACY_KEYS = ['idm_queue', 'idm_settings', 'idm_stats'];
  const DEFAULT_SETTINGS = Object.freeze({
    enabled: false, endpoint: 'http://127.0.0.1:8000/collect',
    apiToken: '',
    flushIntervalMinutes: 1, maxQueueSize: 300, minTextLength: 80,
    ambientNudge: true,
    smartFilter: true,
    localDietMode: 'sync',
    blockedDomains: ['localhost', '127.0.0.1', '::1'],
  });
  const VALID_LOCAL_MODES = new Set(['sync', 'balanced', 'deep_work', 'exploration', 'detox']);
  const SEARCH_HOST_RE = /^(www\.)?(google\.[a-z.]+|bing\.com|baidu\.com|duckduckgo\.com|sogou\.com|so\.com|yandex\.[a-z.]+)$|^(cn\.bing\.com|m\.baidu\.com|wap\.baidu\.com|search\.yahoo\.com|search\.bilibili\.com|s\.weibo\.com|s\.taobao\.com|search\.jd\.com|scholar\.google\.[a-z.]+)$/i;
  const PORTAL_FEED_HOSTS = new Set([
    'bilibili.com', 'www.bilibili.com', 'youtube.com', 'www.youtube.com',
    'zhihu.com', 'www.zhihu.com', 'weibo.com', 'www.weibo.com',
    'x.com', 'twitter.com', 'xiaohongshu.com', 'www.xiaohongshu.com',
    'douyin.com', 'www.douyin.com', 'taobao.com', 'www.taobao.com', 'jd.com', 'www.jd.com',
  ]);
  const UTILITY_PATH_RE = /^\/(login|signin|sign-in|signup|sign-up|logout|oauth|authorize|sso|cas|cart|checkout|pay|payment|passport|account\/login)(\/|$)/i;

  function isPortalFeedUrl(value) {
    try {
      const url = new URL(value);
      const host = url.hostname.toLowerCase().replace(/\.$/, '');
      const path = url.pathname || '/';
      return PORTAL_FEED_HOSTS.has(host) && (path === '/' || /^\/(home|explore|hot|feed)\/?$/i.test(path));
    } catch {
      return false;
    }
  }

  function isNoiseUrl(value) {
    try {
      const url = new URL(value);
      const host = url.hostname.toLowerCase().replace(/\.$/, '');
      const path = url.pathname || '/';
      if (UTILITY_PATH_RE.test(path)) return true;
      if (SEARCH_HOST_RE.test(host)) {
        if (path === '/' || /^\/(search|s|web|results|scholar)(\/|$)/i.test(path)
          || url.searchParams.has('q') || url.searchParams.has('wd')
          || url.searchParams.has('word') || url.searchParams.has('keyword')) {
          return true;
        }
      }
      if (/^\/search(\/|$)/i.test(path) && (url.searchParams.has('q') || url.searchParams.has('wd') || url.searchParams.has('keyword') || url.searchParams.has('query'))) {
        return true;
      }
      if (isPortalFeedUrl(value)) {
        return true;
      }
      return false;
    } catch {
      return false;
    }
  }
  const LOCAL_MODE_RESTRICTED = Object.freeze({
    balanced: [],
    deep_work: ['ent', 'soc'],
    exploration: [],
    detox: ['ent', 'soc', 'news'],
  });
  const PRIVATE_PARAMS = /^(access_token|refresh_token|id_token|token|auth_token|code|auth|authorization|password|passwd|api_key|apikey|key|session|sessionid|session_id|sid|phpsessid|jsessionid|csrf_token|xsrf_token|client_secret|secret|jwt|sig|signature|x-amz-signature|x-amz-credential|x-amz-security-token|x-goog-signature|state|nonce|reset_token|invite_token|magic_token|access_key|otp|email)$/i;
  const clone = value => structuredClone(value);
  const stripInvalidChars = value => value
    .replace(/\0/g, '')
    .replace(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g, '');
  const text = value => typeof value === 'string' ? stripInvalidChars(value).replace(/\s+/g, ' ').trim() : '';
  const sliceChars = (value, max) => Array.from(value).slice(0, max).join('');
  function failure(code) { const error = new Error(code); error.code = code; return error; }
  function endpoint(value) {
    let url;
    try { url = new URL(value); } catch { throw failure('invalid_endpoint'); }
    if (!['http:', 'https:'].includes(url.protocol) || !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)
      || url.username || url.password || url.search || url.hash || url.pathname !== '/collect') throw failure('invalid_endpoint');
    return url.href;
  }
  function normalizeUrl(value) {
    let url;
    try { url = new URL(value); } catch { throw failure('invalid_url'); }
    if (!['http:', 'https:'].includes(url.protocol)) throw failure('invalid_url');
    url.hash = ''; url.username = ''; url.password = '';
    for (const key of [...url.searchParams.keys()]) if (PRIVATE_PARAMS.test(key)) url.searchParams.delete(key);
    if (url.href.length > 2048) throw failure('invalid_url');
    return url.href;
  }
  function validateSettings(patch, current = DEFAULT_SETTINGS) {
    if (!patch || typeof patch !== 'object' || Array.isArray(patch)) throw failure('invalid_settings');
    const result = { ...clone(current) };
    for (const key of Object.keys(patch)) {
      if (!Object.hasOwn(DEFAULT_SETTINGS, key)) throw failure('invalid_settings');
      result[key] = clone(patch[key]);
    }
    if (typeof result.enabled !== 'boolean' || typeof result.ambientNudge !== 'boolean' || typeof result.smartFilter !== 'boolean') {
      throw failure('invalid_settings');
    }
    if (typeof result.localDietMode !== 'string' || !VALID_LOCAL_MODES.has(result.localDietMode)) {
      throw failure('invalid_settings');
    }
    result.endpoint = endpoint(result.endpoint);
    if (typeof result.apiToken !== 'string' || (result.apiToken && !/^[A-Za-z0-9_-]{43,128}$/.test(result.apiToken))) throw failure('invalid_token');
    for (const [key, min, max] of [['flushIntervalMinutes', 1, 30], ['maxQueueSize', 1, 1000], ['minTextLength', 20, 500]]) {
      if (!Number.isInteger(result[key]) || result[key] < min || result[key] > max) throw failure('invalid_settings');
    }
    if (!Array.isArray(result.blockedDomains) || result.blockedDomains.length > 100) throw failure('invalid_settings');
    result.blockedDomains = [...new Set(result.blockedDomains.map(domain => {
      if (typeof domain !== 'string') throw failure('invalid_settings');
      const clean = domain.trim().toLowerCase().replace(/^\./, '').replace(/\.$/, '');
      if (!clean || clean.length > 253 || !/^[a-z0-9.:-]+$/.test(clean)) throw failure('invalid_settings');
      return clean;
    }))];
    return result;
  }
  function allowedUrl(value, settings) {
    try {
      const url = new URL(normalizeUrl(value));
      const host = url.hostname.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
      if (['localhost', '0.0.0.0', '::1', '::'].includes(host) || host.endsWith('.localhost')
        || /^127\./.test(host) || /^::ffff:7f[0-9a-f]{2}:/.test(host)) return false;
      if (settings.blockedDomains.some(domain => host === domain || host.endsWith('.' + domain))) return false;
      if (settings.smartFilter !== false && isNoiseUrl(url.href)) return false;
      return true;
    } catch { return false; }
  }
  function isFeedTrackingAllowed(value, settings) {
    try {
      const url = new URL(normalizeUrl(value));
      const host = url.hostname.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
      if (['localhost', '0.0.0.0', '::1', '::'].includes(host) || host.endsWith('.localhost')
        || /^127\./.test(host) || /^::ffff:7f[0-9a-f]{2}:/.test(host)) return false;
      if (settings.blockedDomains.some(domain => host === domain || host.endsWith('.' + domain))) return false;
      return settings.smartFilter !== false && isPortalFeedUrl(url.href);
    } catch { return false; }
  }
  function normalizeItem(raw, version = 'unknown') {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) throw failure('invalid_record');
    const url = normalizeUrl(raw.url), title = sliceChars(text(raw.title), 300), body = sliceChars(text(raw.text), 1000);
    if (!title || !Number.isSafeInteger(raw.ts) || raw.ts < 0 || raw.ts > 253402300799999) throw failure('invalid_record');
    const bounded = (value, size) => sliceChars(text(value), size) || null;
    return {
      url, title, text: body, ts: raw.ts, source: 'plugin', lang: bounded(raw.lang, 16),
      channel: bounded(raw.channel, 32) || 'web', author: bounded(raw.author, 120),
      tags: Array.isArray(raw.tags) ? raw.tags.filter(value => typeof value === 'string').slice(0, 10).map(value => sliceChars(text(value), 40)) : [],
      // Do not copy arbitrary page-provided metadata, referrer or credentials.
      meta: { pluginVersion: version },
    };
  }
  function fingerprint(item) { return JSON.stringify([item.url, item.title, item.text, Math.floor(item.ts / 60000)]); }
  function acknowledgement(data) {
    return data && ['inserted', 'duplicates', 'failed'].every(key => Number.isInteger(data[key]) && data[key] >= 0)
      && data.failed === 0 && data.inserted + data.duplicates === 1;
  }
  function toBase64Url(bytes) {
    let bin = '';
    for (const b of bytes) bin += String.fromCharCode(b);
    return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  async function sha256Hex(input) {
    const encoded = new TextEncoder().encode(input);
    const digest = await crypto.subtle.digest('SHA-256', encoded);
    return [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, '0')).join('');
  }
  async function readBoundedText(res, maxBytes = MAX_RESPONSE_BYTES) {
    if (res?.body && typeof res.body.getReader === 'function') {
      const reader = res.body.getReader();
      const chunks = [];
      let total = 0;
      try {
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          if (!value) continue;
          const bytes = value instanceof Uint8Array ? value : new Uint8Array(value);
          total += bytes.byteLength;
          if (total > maxBytes) {
            await reader.cancel().catch(() => {});
            throw failure('invalid_ack');
          }
          chunks.push(bytes);
        }
      } finally {
        reader.releaseLock?.();
      }
      const merged = new Uint8Array(total);
      let offset = 0;
      for (const chunk of chunks) { merged.set(chunk, offset); offset += chunk.byteLength; }
      return new TextDecoder().decode(merged);
    }
    const raw = await res.text();
    if (new TextEncoder().encode(raw).byteLength > maxBytes) throw failure('invalid_ack');
    return raw;
  }
  function createCollector({ storage, sessionStorage = null, fetchImpl, clock = Date.now, uuid = () => crypto.randomUUID(),
    random = Math.random, requestTimeoutMs = 10000, batchLimit = 20, batchBudgetMs = 20000, version = 'unknown' }) {
    let serial = Promise.resolve(), flight = null, flightGeneration = -1, generation = 0, controller = null;
    let pendingPairing = null, pairingEpoch = 0, pairingPollFlight = null;
    let recentVisits = [], snoozedUntil = 0, cachedPulse = { mode: null, restrictedChannels: [], fetchedAt: 0 };
    let visitQueue = [], feedQueue = [];
    let sessionHydrated = false, sessionMutatedSnooze = false, sessionMutatedPulse = false;
    function isQuotaError(error) {
      if (error?.name === 'QuotaExceededError') return true;
      const msg = String(error?.message || error || '');
      return /QUOTA_BYTES|QuotaExceededError|quota exceeded|storage quota/i.test(msg);
    }
    async function storageSet(payload) {
      try {
        await storage.set(payload);
      } catch (error) {
        if (isQuotaError(error)) throw failure('storage_quota_exceeded');
        throw error;
      }
    }
    function isTransientError(reason) {
      return reason === 'network_error' || reason === 'http_401' || reason === 'http_403'
        || reason === 'http_408' || reason === 'http_429' || /^http_5\d\d$/.test(reason || '');
    }
    async function persistSessionState() {
      if (!sessionStorage?.set) return;
      try {
        await sessionStorage.set({
          [SESSION_STATE_KEY]: clone({ snoozedUntil, recentVisits, cachedPulse, visitQueue, feedQueue }),
        });
      } catch { /* session storage unavailable or restricted */ }
    }
    async function hydrateSessionState() {
      if (sessionHydrated) return;
      sessionHydrated = true;
      if (!sessionStorage?.get) return;
      try {
        const stored = await sessionStorage.get([SESSION_STATE_KEY]);
        const entry = stored?.[SESSION_STATE_KEY];
        if (!entry || typeof entry !== 'object') return;
        if (!sessionMutatedSnooze && Number.isFinite(entry.snoozedUntil) && entry.snoozedUntil >= 0) {
          snoozedUntil = entry.snoozedUntil;
        }
        if (Array.isArray(entry.recentVisits)) {
          const validVisits = entry.recentVisits.filter(v => v && Number.isSafeInteger(v.visitedAt)
            && Number.isFinite(v.at) && Number.isFinite(v.dwellMs) && v.dwellMs >= 0);
          const merged = [...validVisits, ...recentVisits];
          const dedup = new Map();
          for (const v of merged) dedup.set(v.visitedAt, v);
          recentVisits = [...dedup.values()].sort((a, b) => a.at - b.at).slice(-30);
        }
        if (!sessionMutatedPulse && entry.cachedPulse && typeof entry.cachedPulse === 'object') {
          const mode = typeof entry.cachedPulse.mode === 'string' && entry.cachedPulse.mode.trim()
            ? entry.cachedPulse.mode : null;
          const restrictedChannels = Array.isArray(entry.cachedPulse.restrictedChannels)
            ? entry.cachedPulse.restrictedChannels.filter(ch => typeof ch === 'string') : [];
          const fetchedAt = Number.isFinite(entry.cachedPulse.fetchedAt) && entry.cachedPulse.fetchedAt >= 0
            ? entry.cachedPulse.fetchedAt : 0;
          cachedPulse = { mode, restrictedChannels, fetchedAt };
        }
        if (Array.isArray(entry.visitQueue)) {
          const existing = [...visitQueue];
          visitQueue = [];
          for (const v of entry.visitQueue) {
            if (v && typeof v.url === 'string' && Number.isSafeInteger(v.visitedAt)
              && Number.isSafeInteger(v.activeDwellMs) && v.activeDwellMs >= 1) {
              coalesceVisit(v);
            }
          }
          for (const v of existing) coalesceVisit(v);
        }
        if (Array.isArray(entry.feedQueue)) {
          const existing = [...feedQueue];
          feedQueue = [];
          for (const f of entry.feedQueue) {
            if (f && typeof f.url === 'string' && Number.isSafeInteger(f.startedAt)
              && Number.isSafeInteger(f.activeDwellMs) && f.activeDwellMs >= 1) {
              coalesceFeed(f);
            }
          }
          for (const f of existing) coalesceFeed(f);
        }
      } catch { /* ignore unavailable session storage */ }
    }
    function coalesceVisit(entry) {
      const key = JSON.stringify([entry.url, entry.visitedAt]);
      const idx = visitQueue.findIndex(v => JSON.stringify([v.url, v.visitedAt]) === key);
      const scroll = Number.isSafeInteger(entry.maxScrollPct)
        ? Math.max(0, Math.min(100, entry.maxScrollPct))
        : null;
      const dwell = Number.isSafeInteger(entry.activeDwellMs) ? Math.max(1, Math.min(86400000, entry.activeDwellMs)) : 1;
      if (idx >= 0) {
        const prev = visitQueue[idx];
        prev.activeDwellMs = Math.max(prev.activeDwellMs, dwell);
        prev.maxScrollPct = prev.maxScrollPct == null ? scroll
          : (scroll == null ? prev.maxScrollPct : Math.max(prev.maxScrollPct, scroll));
      } else {
        visitQueue.push({ url: entry.url, visitedAt: entry.visitedAt, activeDwellMs: dwell, maxScrollPct: scroll });
        if (visitQueue.length > MAX_VISIT_QUEUE) visitQueue = visitQueue.slice(-MAX_VISIT_QUEUE);
      }
    }
    function removeVisit(url, visitedAt, ackedDwellMs) {
      const idx = visitQueue.findIndex(v => v.url === url && v.visitedAt === visitedAt);
      if (idx >= 0 && visitQueue[idx].activeDwellMs <= ackedDwellMs) visitQueue.splice(idx, 1);
    }
    function coalesceFeed(entry) {
      const key = JSON.stringify([entry.url, entry.startedAt]);
      const idx = feedQueue.findIndex(f => JSON.stringify([f.url, f.startedAt]) === key);
      const dwell = Number.isSafeInteger(entry.activeDwellMs) ? Math.max(1, Math.min(86400000, entry.activeDwellMs)) : 1;
      const bursts = Number.isSafeInteger(entry.scrollBursts) ? Math.max(0, Math.min(10000, entry.scrollBursts)) : 0;
      if (idx >= 0) {
        const prev = feedQueue[idx];
        prev.activeDwellMs = Math.max(prev.activeDwellMs, dwell);
        prev.scrollBursts = Math.max(prev.scrollBursts, bursts);
        prev.channel = entry.channel || prev.channel;
      } else {
        feedQueue.push({ url: entry.url, channel: entry.channel || 'soc', startedAt: entry.startedAt,
          activeDwellMs: dwell, scrollBursts: bursts });
        if (feedQueue.length > MAX_FEED_QUEUE) feedQueue = feedQueue.slice(-MAX_FEED_QUEUE);
      }
    }
    function removeFeed(url, startedAt, ackedDwellMs, ackedBursts) {
      const idx = feedQueue.findIndex(f => f.url === url && f.startedAt === startedAt);
      if (idx >= 0 && feedQueue[idx].activeDwellMs <= ackedDwellMs && feedQueue[idx].scrollBursts <= ackedBursts) {
        feedQueue.splice(idx, 1);
      }
    }
    async function persistPendingPairing(value) {
      pendingPairing = value;
      if (!sessionStorage) return;
      try {
        if (value) await sessionStorage.set({ [PENDING_PAIRING_KEY]: clone(value) });
        else if (sessionStorage.remove) await sessionStorage.remove([PENDING_PAIRING_KEY]);
      } catch { /* session storage unavailable or restricted */ }
    }
    async function hydratePendingPairing() {
      if (pendingPairing || !sessionStorage?.get) return;
      try {
        const stored = await sessionStorage.get([PENDING_PAIRING_KEY]);
        const entry = stored?.[PENDING_PAIRING_KEY];
        if (entry && typeof entry.requestId === 'string' && typeof entry.codeVerifier === 'string'
          && typeof entry.verificationCode === 'string' && typeof entry.baseUrl === 'string'
          && typeof entry.collectHref === 'string' && Number.isFinite(entry.expiresAt)) {
          if (clock() <= entry.expiresAt) pendingPairing = entry;
          else await persistPendingPairing(null);
        }
      } catch { /* ignore unavailable session storage */ }
    }
    function exclusive(task) {
      const result = serial.then(task);
      serial = result.catch(() => {});
      return result;
    }
    async function load() {
      const stored = await storage.get([STATE_KEY, ...LEGACY_KEYS]);
      if (stored[STATE_KEY]) {
        const state = stored[STATE_KEY];
        if (state.version !== 1 || !Array.isArray(state.queue) || !state.settings || !state.stats
          || state.queue.some(entry => !entry || typeof entry.id !== 'string' || !entry.id)
          || new Set(state.queue.map(entry => entry.id)).size !== state.queue.length) throw failure('invalid_storage');
        try { state.settings = validateSettings(state.settings); } catch { throw failure('invalid_storage'); }
        const counter = value => Number.isSafeInteger(value) && value >= 0;
        if (['accepted', 'acknowledged', 'existingPages', 'rejectedFull', 'rejectedInvalid'].some(key => !counter(state.stats[key]))
          || state.queue.some(entry => !counter(entry.attempts) || !counter(entry.nextAttemptAt) || !counter(entry.createdAt)
            || !(entry.blocked === null || typeof entry.blocked === 'string')
            || !(entry.error === null || typeof entry.error === 'string')
            || !(entry.fp === null || typeof entry.fp === 'string'))) throw failure('invalid_storage');
        return state;
      }
      const legacy = stored.idm_settings || {};
      let settings = { ...clone(DEFAULT_SETTINGS) };
      // Preserve valid old choices; invalid values fall back safely and require a fresh opt-in.
      let settingsError = null;
      if (!legacy || typeof legacy !== 'object' || Array.isArray(legacy)) settingsError = 'migrated_settings_reset';
      else for (const key of Object.keys(DEFAULT_SETTINGS)) if (Object.hasOwn(legacy, key)) {
        try { settings = validateSettings({ [key]: legacy[key] }, settings); } catch { settingsError = 'migrated_settings_reset'; }
      }
      if (settingsError) settings.enabled = false;
      const state = { version: 1, settings, queue: [], stats: { ...stored.idm_stats,
        accepted: 0, acknowledged: 0, existingPages: 0, rejectedFull: 0, rejectedInvalid: 0,
        lastSuccessAt: null, lastError: settingsError } };
      if (stored.idm_queue != null && !Array.isArray(stored.idm_queue)) throw failure('invalid_storage');
      for (const old of stored.idm_queue || []) {
        let item, blocked = null;
        try { item = normalizeItem(old, version); } catch { item = old; blocked = 'invalid_record'; }
        state.queue.push({ id: uuid(), item, fp: blocked ? null : fingerprint(item), createdAt: clock(),
          attempts: Number.isSafeInteger(old?._retry) ? Math.max(0, old._retry) : 0, nextAttemptAt: 0, blocked, error: blocked });
      }
      await storageSet({ [STATE_KEY]: state });
      // Migration must be durable before removing old keys. A removal failure leaves a safe duplicate backup.
      if (storage.remove) await storage.remove(LEGACY_KEYS);
      return state;
    }
    function mutate(action) {
      return exclusive(async () => { const state = await load(); const result = action(state); await storageSet({ [STATE_KEY]: state }); return clone(result); });
    }
    function mutateIf(action) {
      return exclusive(async () => {
        const state = await load();
        const outcome = action(state);
        if (outcome.persist) await storageSet({ [STATE_KEY]: state });
        return clone(outcome.value);
      });
    }
    function cancel() { generation++; controller?.abort(); }
    async function settings() { return exclusive(async () => clone((await load()).settings)); }
    async function updateSettings(patch) {
      return exclusive(async () => {
        const state = await load();
        const next = validateSettings(patch, state.settings);
        const endpointOrTokenChanged = next.apiToken !== state.settings.apiToken || next.endpoint !== state.settings.endpoint;
        let clearEpoch = pairingEpoch;
        if (endpointOrTokenChanged) {
          clearEpoch = ++pairingEpoch;
          pendingPairing = null;
          cachedPulse = { mode: null, restrictedChannels: [], fetchedAt: 0 };
          sessionMutatedPulse = true;
          for (const entry of state.queue) if (['http_401', 'http_403'].includes(entry.blocked)) {
            entry.blocked = null; entry.error = null; entry.nextAttemptAt = 0;
          }
        }
        cancel(); state.settings = next;
        if (['invalid_settings', 'migrated_settings_reset'].includes(state.stats.lastError)) state.stats.lastError = null;
        await storageSet({ [STATE_KEY]: state });
        if (endpointOrTokenChanged) {
          await persistSessionState();
          if (pairingEpoch === clearEpoch) {
            await persistPendingPairing(null);
          }
        }
        return clone(next);
      });
    }
    async function enqueue(raw) {
      return mutate(state => {
        if (!state.settings.enabled) return { ok: false, reason: 'disabled' };
        let item;
        try { item = normalizeItem(raw, version); } catch { state.stats.rejectedInvalid++; return { ok: false, reason: 'invalid_record' }; }
        if (!allowedUrl(item.url, state.settings) || item.text.length < state.settings.minTextLength) return { ok: false, reason: 'filtered' };
        const fp = fingerprint(item);
        if (state.queue.some(entry => entry.fp === fp)) return { ok: true, reason: 'duplicate' };
        if (state.queue.length >= state.settings.maxQueueSize) {
          state.stats.rejectedFull++; state.stats.lastError = 'queue_full';
          return { ok: false, reason: 'queue_full' };
        }
        state.queue.push({ id: uuid(), fp, item, attempts: 0, nextAttemptAt: 0, blocked: null, error: null, createdAt: clock() });
        state.stats.accepted++;
        return { ok: true, reason: 'queued', size: state.queue.length };
      });
    }
    async function clear() {
      await hydrateSessionState();
      const result = await mutate(state => {
        cancel();
        const removed = state.queue.length;
        state.queue = [];
        state.stats.lastError = null;
        return { ok: true, removed };
      });
      visitQueue = [];
      feedQueue = [];
      await persistSessionState();
      return result;
    }
    async function retryBlocked() {
      return mutate(state => { cancel(); for (const item of state.queue) { item.blocked = null; item.nextAttemptAt = 0; } return { ok: true }; });
    }
    async function status() {
      await hydrateSessionState();
      return exclusive(async () => {
        const state = await load();
        const localMode = state.settings.localDietMode || 'sync';
        return clone({ enabled: state.settings.enabled, endpoint: state.settings.endpoint, queueSize: state.queue.length,
          visitQueueSize: visitQueue.length,
          feedQueueSize: feedQueue.length,
          paired: Boolean(state.settings.apiToken),
          smartFilter: state.settings.smartFilter !== false,
          localDietMode: localMode,
          serverDietMode: cachedPulse.mode,
          activeDietMode: localMode !== 'sync' ? localMode : cachedPulse.mode,
          blockedCount: state.queue.filter(item => item.blocked).length,
          retryCount: state.queue.filter(item => !item.blocked && item.attempts > 0).length,
          nextRetryAt: state.queue.some(item => !item.blocked)
            ? Math.min(...state.queue.filter(item => !item.blocked).map(item => item.nextAttemptAt)) : null,
          syncing: Boolean(flight), stats: state.stats });
      });
    }
    async function drainTelemetryQueues(epoch, currentSettings, startedAt) {
      let dirty = false;
      let visitTarget, feedTarget;
      try {
        const vp = new URL(endpoint(currentSettings.endpoint));
        vp.pathname = '/collect/visit';
        visitTarget = vp.href;
        const fp = new URL(endpoint(currentSettings.endpoint));
        fp.pathname = '/collect/feed';
        feedTarget = fp.href;
      } catch { return; }
      let attemptedVisits = 0;
      while (visitQueue.length > 0 && attemptedVisits < batchLimit && clock() - startedAt < batchBudgetMs && epoch === generation) {
        const entry = { ...visitQueue[0] };
        attemptedVisits++;
        const res = await postTelemetry(visitTarget, currentSettings.apiToken, {
          url: entry.url, visited_at: entry.visitedAt, active_dwell_ms: entry.activeDwellMs, max_scroll_pct: entry.maxScrollPct,
        });
        if (epoch !== generation) break;
        if (res.ok || !isTransientError(res.reason)) {
          removeVisit(entry.url, entry.visitedAt, entry.activeDwellMs);
          dirty = true;
        } else {
          break;
        }
      }
      let attemptedFeeds = 0;
      while (feedQueue.length > 0 && attemptedFeeds < batchLimit && clock() - startedAt < batchBudgetMs && epoch === generation) {
        const entry = { ...feedQueue[0] };
        attemptedFeeds++;
        const res = await postTelemetry(feedTarget, currentSettings.apiToken, {
          url: entry.url, channel: entry.channel, started_at: entry.startedAt,
          active_dwell_ms: entry.activeDwellMs, scroll_bursts: entry.scrollBursts,
        });
        if (epoch !== generation) break;
        if (res.ok || !isTransientError(res.reason)) {
          removeFeed(entry.url, entry.startedAt, entry.activeDwellMs, entry.scrollBursts);
          dirty = true;
        } else {
          break;
        }
      }
      if (dirty) await persistSessionState();
    }
    async function performFlush(force) {
      await hydrateSessionState();
      const startedAt = clock(), epoch = generation, attempted = new Set();
      const result = { ok: true, inserted: 0, duplicates: 0, failed: 0, attempted: 0, cancelled: false };
      let markedFlushAt = false, articleHalted = false;
      while (result.attempted < batchLimit && clock() - startedAt < batchBudgetMs) {
        const candidate = await mutateIf(state => {
          let persist = false;
          if (!markedFlushAt) { state.stats.lastFlushAt = startedAt; markedFlushAt = true; persist = true; }
          if (epoch !== generation || !state.settings.enabled || !state.settings.apiToken) return { persist, value: null };
          endpoint(state.settings.endpoint);
          const entry = state.queue.find(item => !item.blocked && (force || item.nextAttemptAt <= clock()) && !attempted.has(item.id));
          if (!entry) return { persist, value: null };
          entry.attempts++;
          const delay = Math.min(3600000, 5000 * 2 ** Math.min(entry.attempts - 1, 10));
          entry.nextAttemptAt = clock() + delay + Math.floor(random() * delay * 0.2);
          return { persist: true, value: { entry, endpoint: state.settings.endpoint, apiToken: state.settings.apiToken } };
        });
        if (!candidate || epoch !== generation) break;
        attempted.add(candidate.entry.id); result.attempted++;
        let ack = null, error = null, permanent = false;
        const requestController = new AbortController();
        controller = requestController;
        const timer = setTimeout(() => requestController.abort(), requestTimeoutMs);
        try {
          const item = normalizeItem(candidate.entry.item, version);
          const response = await fetchImpl(candidate.endpoint, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + candidate.apiToken },
            body: JSON.stringify(item), redirect: 'error', credentials: 'omit', signal: controller.signal });
          if (!response.ok) {
            error = `http_${response.status}`;
            permanent = response.status >= 400 && response.status < 500 && ![408, 429].includes(response.status);
          } else {
            const body = await readBoundedText(response, MAX_RESPONSE_BYTES);
            try { ack = JSON.parse(body); } catch { throw failure('invalid_ack'); }
            if (!acknowledgement(ack)) throw failure('invalid_ack');
          }
        } catch (caught) {
          error = ['invalid_record', 'invalid_url', 'invalid_ack'].includes(caught.code) ? caught.code : 'network_error';
          permanent = error === 'invalid_record' || error === 'invalid_url';
        } finally { clearTimeout(timer); controller = null; }
        if (epoch !== generation) { result.cancelled = true; break; }
        await mutate(state => {
          if (epoch !== generation) { result.cancelled = true; return null; }
          const index = state.queue.findIndex(entry => entry.id === candidate.entry.id);
          if (index < 0) return null;
          if (!error && acknowledgement(ack)) {
            state.queue.splice(index, 1);
            result.inserted += ack.inserted; result.duplicates += ack.duplicates;
            state.stats.acknowledged++; state.stats.existingPages += ack.duplicates;
            state.stats.lastSuccessAt = clock();
          } else {
            state.queue[index].error = error; state.queue[index].blocked = permanent ? error : null;
            state.stats.lastError = error; result.failed++;
          }
          return null;
        });
        // A connection outage, auth failure, timeout, or invalid acknowledgement should not hammer the entire queue.
        if (error === 'network_error' || error === 'http_429' || error === 'http_401' || error === 'http_403'
          || error === 'http_408' || error === 'invalid_ack' || (error && /^http_5\d\d$/.test(error))) {
          articleHalted = true;
          break;
        }
      }
      if (!articleHalted && epoch === generation && (visitQueue.length > 0 || feedQueue.length > 0)) {
        const latestState = await exclusive(load);
        if (epoch === generation && latestState.settings.enabled && latestState.settings.apiToken) {
          await drainTelemetryQueues(epoch, latestState.settings, startedAt);
        }
      }
      return mutate(state => {
        result.cancelled ||= epoch !== generation;
        result.queueSize = state.queue.length;
        result.blocked = state.queue.filter(item => item.blocked).length;
        result.ok = result.failed === 0 && !result.cancelled && result.blocked === 0 && state.settings.enabled && Boolean(state.settings.apiToken);
        if (!state.settings.enabled) result.reason = 'disabled';
        else if (!state.settings.apiToken) result.reason = 'not_paired';
        if (result.attempted === 0 && state.queue.length === 0) result.empty = true;
        if (!state.queue.length && !result.failed && !result.cancelled) state.stats.lastError = null;
        state.stats.lastFlushResult = result;
        return result;
      });
    }
    function flush({ force = false } = {}) {
      if (flight && flightGeneration === generation) return flight;
      const myGen = generation;
      const previous = flight;
      const run = (previous ? previous.catch(() => {}) : Promise.resolve()).then(() => {
        if (generation !== myGen) {
          return { ok: false, inserted: 0, duplicates: 0, failed: 0, attempted: 0, cancelled: true };
        }
        return performFlush(force);
      });
      flightGeneration = myGen;
      let wrapped;
      wrapped = run.finally(() => {
        if (flight === wrapped) {
          flight = null;
          flightGeneration = -1;
        }
      });
      flight = wrapped;
      return wrapped;
    }
    async function postTelemetry(targetUrl, apiToken, payload) {
      const ac = new AbortController();
      const timer = setTimeout(() => ac.abort(), requestTimeoutMs);
      try {
        const res = await fetchImpl(targetUrl, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + apiToken },
          body: JSON.stringify(payload),
          redirect: 'error',
          credentials: 'omit',
          signal: ac.signal,
        });
        return { ok: res.ok, reason: res.ok ? 'recorded' : `http_${res.status}` };
      } catch {
        return { ok: false, reason: 'network_error' };
      } finally {
        clearTimeout(timer);
      }
    }
    async function recordVisit(raw) {
      await hydrateSessionState();
      const state = await exclusive(load);
      if (!state.settings.enabled) return { ok: false, reason: 'disabled' };
      if (!state.settings.apiToken) return { ok: false, reason: 'not_paired' };
      let url, targetUrl;
      try {
        url = normalizeUrl(raw?.url);
        const parsed = new URL(endpoint(state.settings.endpoint));
        parsed.pathname = '/collect/visit';
        targetUrl = parsed.href;
      } catch {
        return { ok: false, reason: 'invalid_url' };
      }
      if (!allowedUrl(url, state.settings)) return { ok: false, reason: 'filtered' };
      const visitedAt = raw?.visitedAt, activeDwellMs = raw?.activeDwellMs;
      if (!Number.isSafeInteger(visitedAt) || visitedAt < 0 || visitedAt > 253402300799999) return { ok: false, reason: 'invalid_record' };
      if (!Number.isSafeInteger(activeDwellMs) || activeDwellMs < 1 || activeDwellMs > 86400000) return { ok: false, reason: 'invalid_record' };
      const scroll = raw?.maxScrollPct == null ? null : (Number.isSafeInteger(raw.maxScrollPct) ? Math.max(0, Math.min(100, raw.maxScrollPct)) : null);
      const now = clock();
      recentVisits = recentVisits.filter(v => now - v.at <= 600000 && v.visitedAt !== visitedAt);
      recentVisits.push({ visitedAt, at: now, dwellMs: activeDwellMs });
      if (recentVisits.length > 30) recentVisits = recentVisits.slice(-30);
      const myGen = generation;
      const outcome = await postTelemetry(targetUrl, state.settings.apiToken, {
        url, visited_at: visitedAt, active_dwell_ms: activeDwellMs, max_scroll_pct: scroll,
      });
      if (myGen !== generation) {
        return outcome.ok ? outcome : { ...outcome, queued: false, cancelled: true };
      }
      if (outcome.ok) {
        removeVisit(url, visitedAt, activeDwellMs);
      } else if (isTransientError(outcome.reason)) {
        coalesceVisit({ url, visitedAt, activeDwellMs, maxScrollPct: scroll });
      }
      await persistSessionState();
      return outcome.ok ? outcome : { ...outcome, queued: isTransientError(outcome.reason) };
    }
    async function recordFeedSession(raw) {
      await hydrateSessionState();
      const state = await exclusive(load);
      if (!state.settings.enabled) return { ok: false, reason: 'disabled' };
      if (!state.settings.apiToken) return { ok: false, reason: 'not_paired' };
      let url, originUrl, targetUrl;
      try {
        url = normalizeUrl(raw?.url);
        originUrl = new URL(url).origin + '/';
        const parsed = new URL(endpoint(state.settings.endpoint));
        parsed.pathname = '/collect/feed';
        targetUrl = parsed.href;
      } catch {
        return { ok: false, reason: 'invalid_url' };
      }
      if (!isFeedTrackingAllowed(url, state.settings)) return { ok: false, reason: 'filtered' };
      const startedAt = raw?.startedAt, activeDwellMs = raw?.activeDwellMs;
      if (!Number.isSafeInteger(startedAt) || startedAt < 0 || startedAt > 253402300799999) return { ok: false, reason: 'invalid_record' };
      if (!Number.isSafeInteger(activeDwellMs) || activeDwellMs < 1 || activeDwellMs > 86400000) return { ok: false, reason: 'invalid_record' };
      const scrollBursts = Number.isSafeInteger(raw?.scrollBursts) ? Math.max(0, Math.min(10000, raw.scrollBursts)) : 0;
      const channel = typeof raw?.channel === 'string' && raw.channel.trim() ? raw.channel.trim().toLowerCase().slice(0, 32) : 'soc';
      const myGen = generation;
      const outcome = await postTelemetry(targetUrl, state.settings.apiToken, {
        url: originUrl, channel, started_at: startedAt, active_dwell_ms: activeDwellMs, scroll_bursts: scrollBursts,
      });
      if (myGen !== generation) {
        return outcome.ok ? outcome : { ...outcome, queued: false, cancelled: true };
      }
      if (outcome.ok) {
        removeFeed(originUrl, startedAt, activeDwellMs, scrollBursts);
        await persistSessionState();
      } else if (isTransientError(outcome.reason)) {
        coalesceFeed({ url: originUrl, channel, startedAt, activeDwellMs, scrollBursts });
        await persistSessionState();
      }
      return outcome.ok ? outcome : { ...outcome, queued: isTransientError(outcome.reason) };
    }
    function pairingStatus() {
      if (!pendingPairing || clock() > pendingPairing.expiresAt) {
        if (pendingPairing) void persistPendingPairing(null);
        return { pending: false, verificationCode: null };
      }
      return { pending: true, verificationCode: pendingPairing.verificationCode };
    }
    async function requestPairing(customEndpoint) {
      const state = await exclusive(load);
      let collectHref, baseUrl;
      try {
        collectHref = endpoint(customEndpoint || state.settings.endpoint);
        baseUrl = new URL(collectHref).origin;
      } catch {
        return { ok: false, reason: 'invalid_endpoint' };
      }
      const myEpoch = ++pairingEpoch;
      const bytes = new Uint8Array(32);
      crypto.getRandomValues(bytes);
      const codeVerifier = toBase64Url(bytes);
      const codeChallenge = await sha256Hex(codeVerifier);
      const ac = new AbortController();
      const timer = setTimeout(() => ac.abort(), requestTimeoutMs);
      try {
        const res = await fetchImpl(baseUrl + '/pair/request', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ client_name: 'IDM Chrome Extension', code_challenge: codeChallenge }),
          redirect: 'error',
          credentials: 'omit',
          signal: ac.signal,
        });
        if (!res.ok) return { ok: false, reason: `http_${res.status}` };
        let raw;
        try { raw = await readBoundedText(res, MAX_RESPONSE_BYTES); }
        catch (err) {
          if (err?.code === 'invalid_ack') return { ok: false, reason: 'invalid_ack' };
          throw err;
        }
        let data = null;
        try { data = JSON.parse(raw); } catch { data = null; }
        if (!data || typeof data.request_id !== 'string' || typeof data.verification_code !== 'string') {
          return { ok: false, reason: 'invalid_ack' };
        }
        if (myEpoch !== pairingEpoch) return { ok: false, reason: 'pairing_superseded' };
        const ttlMs = (Number.isInteger(data.expires_in) && data.expires_in > 0 && data.expires_in <= 3600 ? data.expires_in : 120) * 1000;
        await persistPendingPairing({
          requestId: data.request_id,
          codeVerifier,
          verificationCode: data.verification_code,
          baseUrl,
          collectHref,
          expiresAt: clock() + ttlMs,
        });
        return { ok: true, status: 'pending', verificationCode: data.verification_code };
      } catch {
        return { ok: false, reason: 'network_error' };
      } finally {
        clearTimeout(timer);
      }
    }
    async function pollPairingOnce() {
      const myEpoch = pairingEpoch;
      await hydratePendingPairing();
      if (myEpoch !== pairingEpoch) {
        return { ok: false, reason: 'pairing_superseded' };
      }
      if (!pendingPairing || clock() > pendingPairing.expiresAt) {
        await persistPendingPairing(null);
        return { ok: false, reason: 'pairing_expired' };
      }
      const current = { ...pendingPairing };
      const ac = new AbortController();
      const timer = setTimeout(() => ac.abort(), requestTimeoutMs);
      try {
        const res = await fetchImpl(current.baseUrl + '/pair/claim', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ request_id: current.requestId, code_verifier: current.codeVerifier }),
          redirect: 'error',
          credentials: 'omit',
          signal: ac.signal,
        });
        if (myEpoch !== pairingEpoch || pendingPairing?.requestId !== current.requestId) {
          return { ok: false, reason: 'pairing_superseded' };
        }
        if (!res.ok) {
          const transient = res.status === 408 || res.status === 429 || res.status >= 500;
          if (!transient) await persistPendingPairing(null);
          return { ok: false, reason: `http_${res.status}` };
        }
        let raw;
        try { raw = await readBoundedText(res, MAX_RESPONSE_BYTES); }
        catch (err) {
          if (myEpoch !== pairingEpoch || pendingPairing?.requestId !== current.requestId) {
            return { ok: false, reason: 'pairing_superseded' };
          }
          if (err?.code === 'invalid_ack') return { ok: false, reason: 'invalid_ack' };
          throw err;
        }
        let data = null;
        try { data = JSON.parse(raw); } catch { data = null; }
        if (myEpoch !== pairingEpoch || pendingPairing?.requestId !== current.requestId) {
          return { ok: false, reason: 'pairing_superseded' };
        }
        if (!data || typeof data.status !== 'string') return { ok: false, reason: 'invalid_ack' };
        if (data.status === 'pending') {
          return { ok: true, status: 'pending', verificationCode: current.verificationCode };
        }
        if (myEpoch !== pairingEpoch) {
          return { ok: false, reason: 'pairing_superseded' };
        }
        await persistPendingPairing(null);
        if (myEpoch !== pairingEpoch) {
          return { ok: false, reason: 'pairing_superseded' };
        }
        if (data.status === 'approved' && typeof data.collector_token === 'string' && /^[A-Za-z0-9_-]{43,128}$/.test(data.collector_token)) {
          const settings = await updateSettings({ endpoint: current.collectHref, apiToken: data.collector_token });
          return { ok: true, status: 'approved', settings };
        }
        return { ok: false, reason: data.status === 'rejected' ? 'pairing_rejected' : 'pairing_expired' };
      } catch {
        return { ok: false, reason: 'network_error' };
      } finally {
        clearTimeout(timer);
      }
    }
    function pollPairing() {
      if (pairingPollFlight) return pairingPollFlight;
      pairingPollFlight = pollPairingOnce().finally(() => { pairingPollFlight = null; });
      return pairingPollFlight;
    }
    async function evaluateNudge(raw) {
      await hydrateSessionState();
      const state = await exclusive(load);
      const now = clock();
      if (!state.settings.enabled || !state.settings.ambientNudge || now < snoozedUntil) {
        return { ok: true, show: false };
      }
      const channel = typeof raw?.channel === 'string' ? raw.channel.trim().toLowerCase() : 'web';
      if (state.settings.apiToken && now - cachedPulse.fetchedAt > 25000) {
        try {
          const baseOrigin = new URL(state.settings.endpoint).origin;
          const ac = new AbortController();
          const t = setTimeout(() => ac.abort(), Math.min(2500, requestTimeoutMs));
          try {
            const res = await fetchImpl(baseOrigin + '/diet/pulse', {
              method: 'GET',
              headers: { 'Authorization': 'Bearer ' + state.settings.apiToken },
              redirect: 'error',
              credentials: 'omit',
              signal: ac.signal,
            });
            if (res.ok) {
              const txt = await readBoundedText(res, MAX_RESPONSE_BYTES).catch(() => null);
              let pulse = null;
              if (txt !== null) {
                try { pulse = JSON.parse(txt); } catch { pulse = null; }
              }
              if (pulse && typeof pulse.mode === 'string') {
                cachedPulse = {
                  mode: pulse.mode,
                  restrictedChannels: Array.isArray(pulse.targets?.restricted_channels) ? pulse.targets.restricted_channels : [],
                  fetchedAt: now,
                };
                sessionMutatedPulse = true;
                await persistSessionState();
              }
            }
          } finally {
            clearTimeout(t);
          }
        } catch { /* Offline or unreachable local service: skip diet pulse silently */ }
      }
      const localMode = state.settings.localDietMode || 'sync';
      const effectiveMode = localMode !== 'sync' ? localMode : cachedPulse.mode;
      const effectiveRestricted = localMode !== 'sync'
        ? (LOCAL_MODE_RESTRICTED[effectiveMode] || [])
        : cachedPulse.restrictedChannels;
      if (raw?.feedMode === true) {
        const dwellMs = Number(raw?.activeDwellMs || 0);
        const bursts = Number(raw?.scrollBursts || 0);
        if (dwellMs >= 180000 && bursts >= 8 && (effectiveRestricted.includes(channel) || bursts >= 14)) {
          return {
            ok: true,
            show: true,
            kind: 'feed_snacking',
            mode: effectiveMode,
            minutes: Math.max(3, Math.round(dwellMs / 60000)),
            bursts,
          };
        }
        return { ok: true, show: false };
      }
      if (effectiveRestricted.includes(channel)) {
        return { ok: true, show: true, kind: 'diet_drift', mode: effectiveMode, channel };
      }
      recentVisits = recentVisits.filter(v => now - v.at <= 600000);
      const shallowCount = recentVisits.filter(v => v.dwellMs > 0 && v.dwellMs < 15000).length;
      if (shallowCount >= 4) {
        return { ok: true, show: true, kind: 'rapid_switch', count: shallowCount };
      }
      return { ok: true, show: false };
    }
    function snoozeNudge(minutes = 25) {
      const mins = Math.max(1, Math.min(180, Number(minutes) || 25));
      snoozedUntil = clock() + mins * 60000;
      sessionMutatedSnooze = true;
      void persistSessionState();
      return { ok: true, snoozedUntil };
    }
    return {
      initialize: async () => { await exclusive(load); await hydratePendingPairing(); await hydrateSessionState(); },
      settings, updateSettings, enqueue, clear, retryBlocked, status, flush, recordVisit, recordFeedSession,
      pairingStatus, requestPairing, pollPairing, evaluateNudge, snoozeNudge,
    };
  }
  return { STATE_KEY, DEFAULT_SETTINGS, normalizeUrl, normalizeItem, validateSettings, allowedUrl, isNoiseUrl, isPortalFeedUrl, isFeedTrackingAllowed, acknowledgement, createCollector };
})();
if (typeof module !== 'undefined' && module.exports) module.exports = globalThis.IDMCollector;
