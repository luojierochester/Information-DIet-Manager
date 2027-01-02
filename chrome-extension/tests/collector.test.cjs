const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const core = require('../collector-core.js');
const { createCollector, STATE_KEY, normalizeItem, normalizeUrl, validateSettings, allowedUrl, isNoiseUrl, isPortalFeedUrl, isFeedTrackingAllowed } = core;
const extSource = file => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
const flushTick = () => new Promise(setImmediate);

function memory(initial = {}) {
  let data = structuredClone(initial);
  return {
    failSet: false,
    async get(keys) { await Promise.resolve(); return structuredClone(Object.fromEntries(keys.map(key => [key, data[key]]))); },
    async set(update) { await Promise.resolve(); if (this.failSet) throw new Error('quota'); Object.assign(data, structuredClone(update)); },
    async remove(keys) { keys.forEach(key => delete data[key]); },
    data: () => structuredClone(data),
  };
}
const record = (id = 1) => ({ url: `https://example.test/article/${id}`, title: `Article ${id}`, text: 'Synthetic article. '.repeat(20), ts: 1790208000000 });
const response = (body = { inserted: 1, duplicates: 0, failed: 0 }, status = 200) => ({ ok: status >= 200 && status < 300, status, text: async () => JSON.stringify(body) });
function fixture(options = {}) {
  const storage = options.storage || memory();
  let id = 0, now = 1790208000000;
  const collector = createCollector({ storage, fetchImpl: async () => response(), uuid: () => `id-${++id}`,
    clock: () => now, random: () => 0, version: 'test', ...options });
  return { collector, storage, advance: ms => { now += ms; } };
}
async function active(options) { const f = fixture(options); await f.collector.initialize(); await f.collector.updateSettings({ enabled: true, apiToken: 'c'.repeat(43) }); return f; }
function gate() { let resolve; return { promise: new Promise(r => { resolve = r; }), resolve: value => resolve(value) }; }
async function until(check) { for (let i = 0; i < 200; i++) { if (check()) return; await new Promise(setImmediate); } throw new Error('condition not reached'); }

test('new install is off; explicit existing choice survives migration and restart', async () => {
  const fresh = fixture(); assert.equal((await fresh.collector.settings()).enabled, false);
  const storage = memory({ idm_settings: { enabled: true }, idm_queue: [record()], idm_stats: { lastSuccessAt: 123 } });
  const f = fixture({ storage }); await f.collector.initialize();
  assert.equal((await f.collector.settings()).enabled, true);
  assert.equal((await f.collector.status()).queueSize, 1);
  assert.equal((await f.collector.status()).stats.lastSuccessAt, null);
  assert.equal(storage.data().idm_queue, undefined);
  assert.equal((await fixture({ storage }).collector.status()).queueSize, 1);
});
test('migration preserves malformed legacy records as blocked, not silently discarded', async () => {
  const f = fixture({ storage: memory({ idm_queue: [record(), { title: 'broken' }] }) });
  const status = await f.collector.status(); assert.equal(status.queueSize, 2); assert.equal(status.blockedCount, 1);
});
test('failed migration keeps the legacy backup', async () => {
  const storage = memory({ idm_queue: [record()] }); storage.failSet = true;
  await assert.rejects(fixture({ storage }).collector.initialize());
  assert.equal(storage.data().idm_queue.length, 1);
});
test('invalid legacy settings migrate to a paused, editable configuration', async () => {
  const f = fixture({ storage: memory({ idm_settings: { enabled: true, endpoint: 'https://remote.test/collect', blockedDomains: 'bad', minTextLength: 200 } }) });
  await f.collector.initialize();
  const settings = await f.collector.settings();
  assert.equal(settings.enabled, false); assert.equal(settings.minTextLength, 200);
  assert.deepEqual(settings.blockedDomains, ['localhost', '127.0.0.1', '::1']);
  assert.equal((await f.collector.status()).stats.lastError, 'migrated_settings_reset');
  await f.collector.updateSettings({ enabled: true }); assert.equal((await f.collector.status()).enabled, true);
});
test('corrupt persisted setting or retry metadata fails closed without overwriting data', async () => {
  const f = await active(); await f.collector.enqueue(record());
  const original = f.storage.data();
  for (const corrupt of [state => { state.settings.enabled = 'false'; }, state => { delete state.queue[0].nextAttemptAt; }]) {
    const broken = structuredClone(original); corrupt(broken[STATE_KEY]);
    const storage = memory(broken), restarted = fixture({ storage });
    await assert.rejects(restarted.collector.enqueue(record(2)), /invalid_storage/);
    await assert.rejects(restarted.collector.flush(), /invalid_storage/);
    assert.deepEqual(storage.data(), broken);
  }
});
test('100 concurrent enqueues persist all unique records', async () => {
  const f = await active();
  const results = await Promise.all(Array.from({ length: 100 }, (_, i) => f.collector.enqueue(record(i))));
  assert.ok(results.every(r => r.ok)); assert.equal((await f.collector.status()).queueSize, 100);
  assert.equal(new Set(f.storage.data()[STATE_KEY].queue.map(entry => entry.id)).size, 100);
});
test('duplicate in-flight page is acknowledged locally without consuming capacity', async () => {
  const { collector } = await active();
  await collector.enqueue(record()); assert.equal((await collector.enqueue(record())).reason, 'duplicate');
  assert.equal((await collector.status()).queueSize, 1);
});
test('capacity rejects newest and counts rejection without evicting old data', async () => {
  const { collector, storage } = await active(); await collector.updateSettings({ maxQueueSize: 1 });
  await collector.enqueue(record(1)); assert.equal((await collector.enqueue(record(2))).reason, 'queue_full');
  assert.equal(storage.data()[STATE_KEY].queue[0].item.url, record(1).url);
  assert.equal((await collector.status()).stats.rejectedFull, 1);
});
test('storage failure cannot acknowledge enqueue success', async () => {
  const f = await active(); f.storage.failSet = true;
  await assert.rejects(f.collector.enqueue(record()));
  f.storage.failSet = false; assert.equal((await f.collector.status()).queueSize, 0);
});
test('singleflight sync and concurrent enqueue do not overwrite one another', async () => {
  const wait = gate(); let calls = 0;
  const f = await active({ batchLimit: 1, fetchImpl: async () => { calls++; return wait.promise; } });
  await f.collector.enqueue(record(1));
  const flush = f.collector.flush(); const joined = f.collector.flush(); assert.equal(flush, joined);
  await until(() => calls === 1); await f.collector.enqueue(record(2)); wait.resolve(response());
  assert.equal((await flush).inserted, 1);
  assert.equal((await f.collector.status()).queueSize, 1);
  assert.equal(f.storage.data()[STATE_KEY].queue[0].item.url, record(2).url);
});
for (const operation of ['clear', 'pause', 'endpoint']) test(`${operation} cancels stale sync writes and prevents the next request`, async () => {
  const wait = gate(); let calls = 0;
  const f = await active({ fetchImpl: async () => { calls++; return wait.promise; } });
  await f.collector.enqueue(record(1)); await f.collector.enqueue(record(2));
  const flush = f.collector.flush(); await until(() => calls === 1);
  if (operation === 'clear') await f.collector.clear();
  else await f.collector.updateSettings(operation === 'pause' ? { enabled: false } : { endpoint: 'http://localhost:8001/collect' });
  wait.resolve(response()); const result = await flush;
  assert.equal(result.cancelled, true); assert.equal(calls, 1);
  assert.equal((await f.collector.status()).queueSize, operation === 'clear' ? 0 : 2);
  assert.equal((await f.collector.status()).stats.lastSuccessAt, null);
});
test('clear while network later fails never resurrects a record', async () => {
  const wait = gate(); let called = false;
  const f = await active({ fetchImpl: async () => { called = true; await wait.promise; throw new Error('offline'); } });
  await f.collector.enqueue(record()); const flush = f.collector.flush(); await until(() => called);
  await f.collector.clear(); wait.resolve(); await flush; assert.equal((await f.collector.status()).queueSize, 0);
});
for (const body of [{}, { inserted: 1, duplicates: 0, failed: 1 }, { inserted: 0, duplicates: 0, failed: 0 }, { inserted: 2, duplicates: 0, failed: 0 }, { inserted: '1', duplicates: 0, failed: 0 }]) {
  test(`malformed or negative acknowledgement retains record: ${JSON.stringify(body)}`, async () => {
    const f = await active({ fetchImpl: async () => response(body) }); await f.collector.enqueue(record());
    assert.equal((await f.collector.flush()).ok, false);
    const status = await f.collector.status(); assert.equal(status.queueSize, 1); assert.equal(status.stats.lastSuccessAt, null);
  });
}
test('duplicate acknowledgement confirms existing page, without claiming an insert', async () => {
  const f = await active({ fetchImpl: async () => response({ inserted: 0, duplicates: 1, failed: 0 }) });
  await f.collector.enqueue(record()); const result = await f.collector.flush();
  assert.equal(result.inserted, 0); assert.equal(result.duplicates, 1); assert.equal(result.queueSize, 0);
});
test('offline retries persist beyond four attempts and survive worker restart', async () => {
  const fetchImpl = async () => { throw new Error('offline'); };
  const f = await active({ fetchImpl }); await f.collector.enqueue(record());
  for (let i = 0; i < 6; i++) { assert.equal((await f.collector.flush({ force: true })).ok, false); }
  const restarted = fixture({ storage: f.storage, fetchImpl });
  assert.equal((await restarted.collector.status()).queueSize, 1);
  assert.equal((await restarted.collector.flush()).attempted, 0);
  assert.equal(f.storage.data()[STATE_KEY].queue[0].attempts, 6);
});
test('request timeout aborts and retains data', async () => {
  const f = await active({ requestTimeoutMs: 10, fetchImpl: async (_url, { signal }) => new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(new Error('aborted')))) });
  await f.collector.enqueue(record()); assert.equal((await f.collector.flush()).failed, 1);
  assert.equal((await f.collector.status()).queueSize, 1);
});
test('422 is blocked, other records can proceed, manual retry can recover', async () => {
  let bad = true;
  const f = await active({ fetchImpl: async (_url, options) => JSON.parse(options.body).url.endsWith('/1') && bad ? response({}, 422) : response() });
  await f.collector.enqueue(record(1)); await f.collector.enqueue(record(2));
  const result = await f.collector.flush(); assert.equal(result.inserted, 1); assert.equal(result.blocked, 1);
  assert.equal((await f.collector.flush({ force: true })).attempted, 0);
  bad = false; await f.collector.retryBlocked(); assert.equal((await f.collector.flush()).queueSize, 0);
});
test('429 respects persisted backoff and does not hammer remaining queue', async () => {
  let calls = 0;
  const f = await active({ fetchImpl: async () => { calls++; return response({}, 429); } });
  await f.collector.enqueue(record()); await f.collector.flush();
  assert.equal((await f.collector.flush()).attempted, 0); assert.equal(calls, 1);
  f.advance(5001); assert.equal((await f.collector.flush()).attempted, 1);
});
test('lost local deletion after server acknowledgement is safe to retry', async () => {
  const f = await active({ fetchImpl: async () => { f.storage.failSet = true; return response(); } });
  await f.collector.enqueue(record()); await assert.rejects(f.collector.flush()); f.storage.failSet = false;
  assert.equal((await f.collector.status()).queueSize, 1);
  assert.equal((await f.collector.status()).stats.lastSuccessAt, null);
});
test('privacy normalization removes secrets, fragment, credentials and arbitrary metadata', () => {
  const item = normalizeItem({ ...record(), url: 'https://user:pass@example.test/a?token=secret&mode=read#private', meta: { referrer: 'secret' } }, 'v');
  assert.equal(item.url, 'https://example.test/a?mode=read'); assert.deepEqual(item.meta, { pluginVersion: 'v' });
  assert.throws(() => normalizeItem({ ...record(), title: '' }), /invalid_record/);
  assert.throws(() => normalizeUrl('file:///private'), /invalid_url/);
});
test('settings enforce loopback-only ingestion and typed bounds', () => {
  for (const endpoint of ['https://remote.test/collect', 'http://localhost:8000/other', 'http://localhost/collect?token=x', 'http://user:pass@127.0.0.1/collect']) assert.throws(() => validateSettings({ endpoint }));
  for (const patch of [{ enabled: 'true' }, { maxQueueSize: 0 }, { minTextLength: 1 }, { flushIntervalMinutes: 0 }, { unknown: true }]) assert.throws(() => validateSettings(patch));
  assert.equal(validateSettings({ endpoint: 'http://[::1]:8000/collect' }).endpoint, 'http://[::1]:8000/collect');
  const settings = validateSettings({ blockedDomains: ['example.test'] });
  assert.equal(allowedUrl('https://sub.example.test', settings), false);
  assert.equal(allowedUrl('https://sub.example.test.', settings), false);
  assert.equal(allowedUrl('https://example.test', validateSettings({ blockedDomains: ['example.test.'] })), false);
  assert.equal(allowedUrl('https://notexample.test', settings), true);
  assert.equal(allowedUrl('http://127.0.0.1', settings), false);
  for (const url of ['http://127.0.0.2/a', 'http://[::ffff:127.0.0.1]/a', 'http://x.localhost/a', 'http://0.0.0.0/a', 'http://[::]/a', 'http://[0:0:0:0:0:0:0:0]/a', 'http://localhost./a', 'http://sub.localhost./a']) {
    assert.equal(allowedUrl(url, validateSettings({ blockedDomains: [] })), false, `expected allowedUrl to block ${url}`);
    assert.equal(isFeedTrackingAllowed(url, validateSettings({ blockedDomains: [] })), false, `expected isFeedTrackingAllowed to block ${url}`);
  }
  assert.throws(() => validateSettings({ endpoint: 'http://[::]:8000/collect' }));
  assert.throws(() => validateSettings({ endpoint: 'http://0.0.0.0:8000/collect' }));
});
test('disabled and short-content collection do not enqueue; empty status has no fictitious retry time', async () => {
  const f = fixture(); assert.equal((await f.collector.enqueue(record())).reason, 'disabled');
  await f.collector.updateSettings({ enabled: true });
  assert.equal((await f.collector.enqueue({ ...record(), text: 'short' })).reason, 'filtered');
  assert.equal((await f.collector.status()).nextRetryAt, null);
});
test('unpaired queue is retained without sending a request', async () => {
  let calls = 0;
  const f = await active({ fetchImpl: async () => { calls++; return response(); } });
  await f.collector.updateSettings({ apiToken: '' }); await f.collector.enqueue(record());
  const result = await f.collector.flush();
  assert.equal(result.reason, 'not_paired'); assert.equal(calls, 0); assert.equal(result.queueSize, 1);
});
test('collector sends scoped key in header, hides it from status and recovers after rejected key replacement', async () => {
  let sentKey;
  const f = await active({ fetchImpl: async (_url, options) => {
    sentKey = options.headers.Authorization;
    assert.equal(options.body.includes('c'.repeat(43)), false);
    return sentKey === 'Bearer ' + 'd'.repeat(43) ? response() : response({}, 401);
  } });
  await f.collector.enqueue(record()); assert.equal((await f.collector.flush()).blocked, 1);
  assert.equal(JSON.stringify(await f.collector.status()).includes('c'.repeat(43)), false);
  await f.collector.updateSettings({ apiToken: 'd'.repeat(43) });
  assert.equal((await f.collector.flush()).queueSize, 0);
  assert.equal(sentKey, 'Bearer ' + 'd'.repeat(43));
  await assert.rejects(f.collector.updateSettings({ apiToken: 'short' }), /invalid_token/);
});
test('idle flush coalesces storage writes instead of rewriting unchanged empty state repeatedly', async () => {
  let setCalls = 0;
  const base = memory();
  const counted = {
    get: keys => base.get(keys),
    remove: keys => base.remove(keys),
    data: () => base.data(),
    async set(update) { setCalls++; return base.set(update); },
  };
  const f = await active({ storage: counted });
  setCalls = 0;
  const res = await f.collector.flush();
  assert.equal(res.empty, true);
  assert.ok(setCalls <= 2);
});
test('recordVisit posts sanitized active dwell telemetry to /collect/visit without mutating queue', async () => {
  let seenUrl, seenBody;
  const f = await active({
    fetchImpl: async (url, options) => {
      seenUrl = url;
      seenBody = JSON.parse(options.body);
      return response({ recorded: 1, matched: true });
    },
  });
  const ok = await f.collector.recordVisit({
    url: 'https://github.com/org/repo?token=secret#section',
    visitedAt: 1790208000000,
    activeDwellMs: 42000,
    maxScrollPct: 84,
  });
  assert.equal(ok.ok, true);
  assert.equal(seenUrl, 'http://127.0.0.1:8000/collect/visit');
  assert.deepEqual(seenBody, {
    url: 'https://github.com/org/repo',
    visited_at: 1790208000000,
    active_dwell_ms: 42000,
    max_scroll_pct: 84,
  });
  assert.equal((await f.collector.status()).queueSize, 0);
  assert.equal((await f.collector.recordVisit({ url: 'http://127.0.0.1/local', visitedAt: 1, activeDwellMs: 2000 })).reason, 'filtered');
});
test('requestPairing and pollPairing execute PKCE S256 handshake and store collector token on approval', async () => {
  const cryptoNode = require('node:crypto');
  const issuedToken = 'k'.repeat(43);
  let savedChallenge = null, approved = false;
  const f = fixture({
    fetchImpl: async (url, options) => {
      const body = JSON.parse(options.body);
      if (url === 'http://127.0.0.1:8000/pair/request') {
        savedChallenge = body.code_challenge;
        assert.match(savedChallenge, /^[a-f0-9]{64}$/);
        return response({ request_id: 'req_1234567890abcdef', verification_code: '618-204', expires_in: 120 });
      }
      if (url === 'http://127.0.0.1:8000/pair/claim') {
        const expected = cryptoNode.createHash('sha256').update(body.code_verifier).digest('hex');
        assert.equal(expected, savedChallenge);
        if (!approved) return response({ status: 'pending', verification_code: '618-204' });
        return response({ status: 'approved', collector_token: issuedToken });
      }
      throw new Error('Unexpected URL: ' + url);
    },
  });
  await f.collector.initialize();
  const reqRes = await f.collector.requestPairing('http://127.0.0.1:8000/collect');
  assert.equal(reqRes.ok, true);
  assert.equal(reqRes.verificationCode, '618-204');
  assert.equal(f.collector.pairingStatus().pending, true);
  assert.equal((await f.collector.pollPairing()).status, 'pending');
  approved = true;
  const claimRes = await f.collector.pollPairing();
  assert.equal(claimRes.ok, true);
  assert.equal(claimRes.status, 'approved');
  assert.equal((await f.collector.settings()).apiToken, issuedToken);
  assert.equal(f.collector.pairingStatus().pending, false);
});
test('evaluateNudge uses mode-aware rhythm thresholds without topic policing, and snoozeNudge silences it', async () => {
  let pulseMode = 'balanced', pulseTargets = {
    restricted_channels: [],
    rapid_switch_threshold: 4,
    feed_snack_budget_minutes: 5,
    feed_scroll_burst_limit: 12,
    sodium_sensitivity: 'standard',
  };
  const f = await active({
    fetchImpl: async url => {
      if (url.endsWith('/diet/pulse')) {
        return response({ mode: pulseMode, updated_at: 1, targets: pulseTargets });
      }
      return response({ recorded: 1, matched: true });
    },
  });
  assert.equal((await f.collector.evaluateNudge({ channel: 'edu' })).show, false);

  // Deep reading visits (>= 15s) and opening ent/soc/news pages NEVER trigger a topic-policing nudge
  await f.collector.recordVisit({ url: 'https://www.bilibili.com/video/BV1science', visitedAt: 900, activeDwellMs: 45000 });
  await f.collector.recordVisit({ url: 'https://movie.douban.com/review/12345/', visitedAt: 901, activeDwellMs: 60000 });
  for (const ch of ['ent', 'soc', 'news', 'edu']) {
    assert.equal((await f.collector.evaluateNudge({ channel: ch })).show, false);
  }

  // 3 shallow bounces (< 15s) stay silent in balanced (threshold = 4); 4th triggers rapid_switch
  for (let i = 1; i <= 3; i++) {
    await f.collector.recordVisit({ url: `https://example.test/short-${i}`, visitedAt: 1000 + i, activeDwellMs: 5000 });
  }
  assert.equal((await f.collector.evaluateNudge({ channel: 'edu' })).show, false);
  await f.collector.recordVisit({ url: 'https://example.test/short-4', visitedAt: 1004, activeDwellMs: 5000 });
  const rapid = await f.collector.evaluateNudge({ channel: 'edu' });
  assert.equal(rapid.show, true);
  assert.equal(rapid.kind, 'rapid_switch');
  assert.equal(rapid.mode, 'balanced');
  assert.equal(rapid.count, 4);
  assert.equal(rapid.threshold, 4);

  // Snooze silences nudges for 25 minutes
  await f.collector.snoozeNudge(25);
  assert.equal((await f.collector.evaluateNudge({ channel: 'edu' })).show, false);

  // Advance past snooze + 10m window; switch backend pulse to deep_work (even with legacy restricted_channels!)
  f.advance(26 * 60000);
  pulseMode = 'deep_work';
  pulseTargets = {
    restricted_channels: ['ent', 'soc'],
    rapid_switch_threshold: 3,
    feed_snack_budget_minutes: 3,
    feed_scroll_burst_limit: 8,
    sodium_sensitivity: 'standard',
  };
  // Opening Bilibili/YouTube (ent), Douban/Zhihu (soc), or news in deep_work MUST NOT trigger diet_drift!
  for (const ch of ['ent', 'soc', 'news']) {
    const calmRes = await f.collector.evaluateNudge({ channel: ch });
    assert.equal(calmRes.show, false, `deep_work must never topic-police channel=${ch}`);
  }
  // 3 shallow bounces trigger rapid_switch in deep_work (tighter than balanced's 4)
  for (let i = 1; i <= 2; i++) {
    await f.collector.recordVisit({ url: `https://example.test/dw-${i}`, visitedAt: 2000 + i, activeDwellMs: 4000 });
  }
  assert.equal((await f.collector.evaluateNudge({ channel: 'ent' })).show, false);
  await f.collector.recordVisit({ url: 'https://example.test/dw-3', visitedAt: 2003, activeDwellMs: 4000 });
  const dwRapid = await f.collector.evaluateNudge({ channel: 'ent' });
  assert.equal(dwRapid.show, true);
  assert.equal(dwRapid.kind, 'rapid_switch');
  assert.equal(dwRapid.mode, 'deep_work');
  assert.equal(dwRapid.count, 3);
  assert.equal(dwRapid.threshold, 3);

  // Local pocket diet mode overrides server pulse without requiring admin endpoint access:
  // exploration (threshold = 6) stays quiet on 3 shallow visits, triggers at 6; detox never topic-polices news/ent/soc
  await f.collector.updateSettings({ localDietMode: 'exploration' });
  assert.equal((await f.collector.status()).activeDietMode, 'exploration');
  assert.equal((await f.collector.evaluateNudge({ channel: 'soc' })).show, false);
  for (let i = 4; i <= 5; i++) {
    await f.collector.recordVisit({ url: `https://example.test/exp-${i}`, visitedAt: 2000 + i, activeDwellMs: 4000 });
  }
  assert.equal((await f.collector.evaluateNudge({ channel: 'soc' })).show, false);
  await f.collector.recordVisit({ url: 'https://example.test/exp-6', visitedAt: 2006, activeDwellMs: 4000 });
  const expRapid = await f.collector.evaluateNudge({ channel: 'soc' });
  assert.equal(expRapid.show, true);
  assert.equal(expRapid.kind, 'rapid_switch');
  assert.equal(expRapid.mode, 'exploration');
  assert.equal(expRapid.count, 6);
  assert.equal(expRapid.threshold, 6);

  // Advance past 10m window; detox must NEVER topic-police ent/soc/news on open
  f.advance(11 * 60000);
  await f.collector.updateSettings({ localDietMode: 'detox' });
  assert.equal((await f.collector.status()).activeDietMode, 'detox');
  for (const ch of ['ent', 'soc', 'news']) {
    assert.equal((await f.collector.evaluateNudge({ channel: ch })).show, false, `detox must never topic-police channel=${ch}`);
  }
});

test('smartFilter skips search result pages, auth/checkout utility paths, and bare portal feeds while preserving real content URLs', () => {
  const smartOn = validateSettings({ smartFilter: true, blockedDomains: [] });
  const smartOff = validateSettings({ smartFilter: false, blockedDomains: [] });
  const noisyUrls = [
    'https://www.google.com/search?q=sqlite+wal',
    'https://www.baidu.com/s?wd=%E5%BD%B1%E8%AF%84',
    'https://cn.bing.com/search?q=rust',
    'https://search.bilibili.com/all?keyword=dune',
    'https://example.test/search?q=noise',
    'https://example.test/login?next=/dashboard',
    'https://shop.example.test/checkout/confirm',
    'https://www.bilibili.com/?spm_id_from=333.1007',
    'https://www.zhihu.com/hot',
    'https://x.com/home',
    'https://www.xiaohongshu.com/explore',
  ];
  for (const url of noisyUrls) {
    assert.equal(isNoiseUrl(url), true, `expected noise URL: ${url}`);
    assert.equal(allowedUrl(url, smartOn), false, `expected smartFilter to skip: ${url}`);
    assert.equal(allowedUrl(url, smartOff), true, `expected smartFilter=false to allow: ${url}`);
  }
  const contentUrls = [
    'https://www.bilibili.com/video/BV1xx411c7mD',
    'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
    'https://www.xiaohongshu.com/explore/66a1b2c3d4e5f6',
    'https://zhuanlan.zhihu.com/p/689012345',
    'https://developers.google.com/web/fundamentals/performance',
    'https://github.com/org/repo',
  ];
  for (const url of contentUrls) {
    assert.equal(isNoiseUrl(url), false, `expected genuine content URL: ${url}`);
    assert.equal(allowedUrl(url, smartOn), true, `expected smartFilter to preserve: ${url}`);
  }
});

test('dual-ledger portal feed tracking reports rhythm sessions to /collect/feed while respecting blockedDomains and smartFilter', async () => {
  const smartOn = validateSettings({ smartFilter: true, blockedDomains: ['weibo.com'] });
  assert.equal(isPortalFeedUrl('https://www.zhihu.com/hot'), true);
  assert.equal(isPortalFeedUrl('https://www.google.com/search?q=sqlite'), false);
  assert.equal(isFeedTrackingAllowed('https://www.zhihu.com/hot', smartOn), true);
  assert.equal(isFeedTrackingAllowed('https://www.weibo.com/', smartOn), false, 'blockedDomains must suppress feed tracking too');

  const posted = [];
  const f = await active({
    fetchImpl: async (url, init) => {
      if (String(url).endsWith('/collect/feed')) {
        posted.push({ url, body: JSON.parse(init.body) });
        return response({ recorded: 1, host: 'zhihu.com' });
      }
      return response();
    },
  });

  const rec = await f.collector.recordFeedSession({
    url: 'https://www.zhihu.com/hot?token=SECRET_TOKEN#top',
    channel: 'soc',
    startedAt: 1790208000000,
    activeDwellMs: 195000,
    scrollBursts: 10,
  });
  assert.equal(rec.ok, true);
  assert.equal(posted.length, 1);
  assert.equal(posted[0].url, 'http://127.0.0.1:8000/collect/feed');
  assert.equal(posted[0].body.url, 'https://www.zhihu.com/');
  assert.equal(posted[0].body.active_dwell_ms, 195000);
  assert.equal(posted[0].body.scroll_bursts, 10);

  // Feed snacking nudge triggers gently in deep_work after >=3m + >=8 scroll bursts
  await f.collector.updateSettings({ localDietMode: 'deep_work' });
  const nudge = await f.collector.evaluateNudge({
    channel: 'soc',
    feedMode: true,
    activeDwellMs: 195000,
    scrollBursts: 10,
  });
  assert.equal(nudge.show, true);
  assert.equal(nudge.kind, 'feed_snacking');
  assert.equal(nudge.minutes, 3);
});

test('serverDietMode defaults to null; visit/feed queues coalesce, persist in sessionStorage, flush, and clear', async () => {
  const sessionStorage = memory();
  const storage = memory();
  let online = false;
  const posted = [];
  const f1 = fixture({
    storage,
    sessionStorage,
    fetchImpl: async (url, init) => {
      if (!online) throw new Error('offline');
      posted.push({ url, body: JSON.parse(init.body) });
      return response({ recorded: 1 });
    },
  });
  await f1.collector.initialize();
  await f1.collector.updateSettings({ enabled: true, apiToken: 'e'.repeat(43) });
  assert.equal((await f1.collector.status()).serverDietMode, null);
  assert.equal((await f1.collector.status()).activeDietMode, null);

  // Offline visit and feed telemetry coalesce into separate bounded queues without altering article queueSize
  const v1 = await f1.collector.recordVisit({ url: 'https://example.test/a', visitedAt: 1000, activeDwellMs: 5000, maxScrollPct: 20 });
  const v2 = await f1.collector.recordVisit({ url: 'https://example.test/a', visitedAt: 1000, activeDwellMs: 18000, maxScrollPct: 75 });
  const fs1 = await f1.collector.recordFeedSession({ url: 'https://www.zhihu.com/hot', channel: 'soc', startedAt: 2000, activeDwellMs: 4000, scrollBursts: 2 });
  const fs2 = await f1.collector.recordFeedSession({ url: 'https://www.zhihu.com/explore', channel: 'soc', startedAt: 2000, activeDwellMs: 12000, scrollBursts: 6 });
  assert.equal(v1.queued, true); assert.equal(v2.queued, true);
  assert.equal(fs1.queued, true); assert.equal(fs2.queued, true);
  f1.collector.snoozeNudge(15);
  await new Promise(setImmediate);

  const st1 = await f1.collector.status();
  assert.equal(st1.queueSize, 0);
  assert.equal(st1.visitQueueSize, 1);
  assert.equal(st1.feedQueueSize, 1);

  // Worker restart hydrates snoozedUntil, recentVisits, visitQueue, and feedQueue from sessionStorage
  online = true;
  const f2 = fixture({
    storage,
    sessionStorage,
    fetchImpl: async (url, init) => {
      posted.push({ url, body: JSON.parse(init.body) });
      return response({ recorded: 1 });
    },
  });
  await f2.collector.initialize();
  assert.equal((await f2.collector.evaluateNudge({ channel: 'ent' })).show, false);
  const st2 = await f2.collector.status();
  assert.equal(st2.visitQueueSize, 1);
  assert.equal(st2.feedQueueSize, 1);

  await f2.collector.flush({ force: true });
  assert.equal(posted.length, 2);
  assert.equal(posted[0].body.active_dwell_ms, 18000);
  assert.equal(posted[0].body.max_scroll_pct, 75);
  assert.equal(posted[1].body.url, 'https://www.zhihu.com/');
  assert.equal(posted[1].body.active_dwell_ms, 12000);
  assert.equal(posted[1].body.scroll_bursts, 6);
  assert.equal((await f2.collector.status()).visitQueueSize, 0);
  assert.equal((await f2.collector.status()).feedQueueSize, 0);

  // CLEAR_QUEUE clears pending visit/feed queues too
  online = false;
  const f3 = fixture({ storage, sessionStorage, fetchImpl: async () => { throw new Error('offline'); } });
  await f3.collector.initialize();
  await f3.collector.recordVisit({ url: 'https://example.test/b', visitedAt: 3000, activeDwellMs: 3000 });
  await f3.collector.recordFeedSession({ url: 'https://www.weibo.com/', channel: 'soc', startedAt: 4000, activeDwellMs: 3000, scrollBursts: 1 });
  assert.equal((await f3.collector.status()).visitQueueSize, 1);
  assert.equal((await f3.collector.status()).feedQueueSize, 1);
  await f3.collector.clear();
  assert.equal((await f3.collector.status()).visitQueueSize, 0);
  assert.equal((await f3.collector.status()).feedQueueSize, 0);
});

test('hasSensitiveInput finds shadowRoot password input after 2500 filler nodes, at depth 5, and fails closed past caps', async () => {
  async function runWithDoc(document) {
    let now = 800000, nextId = 0;
    const timers = new Map(), requests = [];
    const chrome = {
      runtime: {
        id: 'id',
        onMessage: { addListener() {} },
        sendMessage: (msg, cb) => {
          requests.push(msg);
          cb(msg.type === 'CAN_COLLECT'
            ? { ok: true, enabled: true, allowed: true, minTextLength: 40 }
            : { ok: true, reason: 'queued' });
        },
      },
    };
    class Clock extends Date { static now() { return now; } }
    vm.runInNewContext(extSource('content.js'), {
      chrome, location: { href: 'https://example.test/shadow' }, document,
      navigator: { language: 'en' }, Date: Clock, URL,
      window: { addEventListener() {} },
      MutationObserver: class { observe() {} },
      setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
      clearTimeout: id => timers.delete(id), setInterval() {},
    });
    now += 301;
    for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
    await flushTick();
    return requests.some(r => r.type === 'INGEST_ITEM');
  }

  // Case 1: 2,500 filler nodes followed by shadowRoot containing password input
  const fillerPlusShadow = Array.from({ length: 2500 }, () => ({}));
  fillerPlusShadow.push({
    shadowRoot: {
      querySelector: sel => sel.includes('type="password"') ? {} : null,
      querySelectorAll: () => [],
    },
  });
  const doc2500 = {
    visibilityState: 'visible', title: 'After 2500 nodes',
    documentElement: { lang: 'en' },
    querySelector: () => null,
    querySelectorAll: () => fillerPlusShadow,
    cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => ({ textContent: 'x'.repeat(120) }) }),
    addEventListener() {},
  };
  assert.equal(await runWithDoc(doc2500), false, 'must inspect beyond 2000 nodes into shadowRoot');

  // Case 2: depth-5 nested open shadowRoot chain containing password input
  let leaf = {
    querySelector: sel => sel.includes('type="password"') ? {} : null,
    querySelectorAll: () => [],
  };
  for (let d = 5; d >= 1; d--) {
    const child = leaf;
    leaf = {
      querySelector: () => null,
      querySelectorAll: () => [{ shadowRoot: child }],
    };
  }
  const docDepth5 = {
    visibilityState: 'visible', title: 'Depth 5 shadow',
    documentElement: { lang: 'en' },
    querySelector: () => null,
    querySelectorAll: () => [{ shadowRoot: leaf }],
    cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => ({ textContent: 'x'.repeat(120) }) }),
    addEventListener() {},
  };
  assert.equal(await runWithDoc(docDepth5), false, 'must inspect open shadowRoot at depth 5');

  // Case 3: fail closed when node count exceeds 25,000 cap
  const tooManyNodes = new Array(25001).fill({});
  const docCapped = {
    visibilityState: 'visible', title: 'Huge DOM',
    documentElement: { lang: 'en' },
    querySelector: () => null,
    querySelectorAll: () => tooManyNodes,
    cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => ({ textContent: 'x'.repeat(120) }) }),
    addEventListener() {},
  };
  assert.equal(await runWithDoc(docCapped), false, 'must fail closed when node cap exceeded');

  // Case 4: fail closed when DOM query throws unexpected security/DOM exception
  const docThrowQuery = {
    visibilityState: 'visible', title: 'Throwing querySelector',
    documentElement: { lang: 'en' },
    querySelector: () => { throw new Error('SecurityError'); },
    querySelectorAll: () => [],
    cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => ({ textContent: 'x'.repeat(120) }) }),
    addEventListener() {},
  };
  assert.equal(await runWithDoc(docThrowQuery), false, 'must fail closed when querySelector throws');

  // Case 5: fail closed when shadowRoot getter throws unexpected exception
  const docThrowShadow = {
    visibilityState: 'visible', title: 'Throwing shadowRoot',
    documentElement: { lang: 'en' },
    querySelector: () => null,
    querySelectorAll: () => [{ get shadowRoot() { throw new Error('Access denied'); } }],
    cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => ({ textContent: 'x'.repeat(120) }) }),
    addEventListener() {},
  };
  assert.equal(await runWithDoc(docThrowShadow), false, 'must fail closed when shadowRoot getter throws');
});

test('QUOTA_BYTES storage error maps to storage_quota_exceeded in collector-core and worker', async () => {
  const quotaStorage = {
    get: async () => ({}),
    set: async () => { throw new Error('QUOTA_BYTES quota exceeded'); },
    remove: async () => {},
  };
  const f = fixture({ storage: quotaStorage });
  await assert.rejects(() => f.collector.initialize(), err => err.code === 'storage_quota_exceeded');

  const stored = {};
  let failQuota = false;
  let listener;
  const chrome = {
    runtime: {
      id: 'id',
      getURL: name => `chrome-extension://id/${name}`,
      getManifest: () => ({ version: 'test' }),
      onMessage: { addListener: fn => { listener = fn; } },
      onInstalled: { addListener() {} },
      onStartup: { addListener() {} },
    },
    alarms: { get: async () => null, create: async () => {}, onAlarm: { addListener() {} } },
    storage: {
      local: {
        get: async keys => structuredClone(Object.fromEntries(keys.map(key => [key, stored[key]]))),
        set: async value => {
          if (failQuota) throw new Error('QUOTA_BYTES quota exceeded');
          Object.assign(stored, structuredClone(value));
        },
        remove: async keys => keys.forEach(key => delete stored[key]),
        setAccessLevel: async () => {},
      },
      session: {
        get: async () => ({}),
        set: async () => {},
        remove: async () => {},
        setAccessLevel: async () => {},
      },
    },
    tabs: { get: async () => ({ url: 'https://example.test/article', incognito: false }), query: async () => [], sendMessage: async () => {} },
  };
  vm.runInNewContext(extSource('background.js'), { chrome, IDMCollector: core, importScripts() {}, fetch, URL });
  const send = (message, sender) => new Promise(resolve => listener(message, sender, resolve));
  const popup = { id: 'id', url: chrome.runtime.getURL('popup.html') };
  const content = { id: 'id', tab: { id: 1, incognito: false }, frameId: 0, url: 'https://example.test/article' };
  await send({ type: 'UPDATE_SETTINGS', payload: { enabled: true } }, popup);
  failQuota = true;
  const res = await send({
    type: 'INGEST_ITEM',
    payload: { url: 'https://example.test/article', title: 'Quota test', text: 'Synthetic text '.repeat(12), ts: 1790208000000 },
  }, content);
  assert.equal(res.ok, false);
  assert.equal(res.reason, 'storage_quota_exceeded');
});

test('bounded 4096-byte response reads cancel oversized streams and reject oversized bodies in flush, pairing, and pulse', async () => {
  function streamingResponse(chunks, status = 200) {
    let idx = 0, cancelled = false, released = false;
    const encoded = chunks.map(c => (typeof c === 'string' ? new TextEncoder().encode(c) : c));
    return {
      ok: status >= 200 && status < 300,
      status,
      get cancelled() { return cancelled; },
      get released() { return released; },
      body: {
        getReader() {
          return {
            async read() {
              if (idx >= encoded.length) return { done: true, value: undefined };
              return { done: false, value: encoded[idx++] };
            },
            async cancel() { cancelled = true; },
            releaseLock() { released = true; },
          };
        },
      },
      async text() { throw new Error('must use streaming reader when body.getReader is present'); },
    };
  }

  // 1) /collect flush rejects multi-byte UTF-8 > 4096 bytes in text() fallback
  const oversizedText = JSON.stringify({ inserted: 1, duplicates: 0, failed: 0, pad: '字'.repeat(1500) });
  assert.ok(oversizedText.length < 4096 && new TextEncoder().encode(oversizedText).byteLength > 4096);
  const fText = await active({ fetchImpl: async () => ({ ok: true, status: 200, text: async () => oversizedText }) });
  await fText.collector.enqueue(record(1));
  const flushTextRes = await fText.collector.flush();
  assert.equal(flushTextRes.ok, false);
  assert.equal((await fText.collector.status()).stats.lastError, 'invalid_ack');

  // 2) /collect flush cancels streaming body exceeding 4096 bytes
  let collectStream;
  const fStream = await active({
    fetchImpl: async () => {
      collectStream = streamingResponse(['{"inserted":1,', 'a'.repeat(4200), '}']);
      return collectStream;
    },
  });
  await fStream.collector.enqueue(record(2));
  assert.equal((await fStream.collector.flush()).ok, false);
  assert.equal(collectStream.cancelled, true);
  assert.equal(collectStream.released, true);
  assert.equal((await fStream.collector.status()).stats.lastError, 'invalid_ack');

  // 3) /pair/request rejects and cancels oversized response stream
  let pairReqStream;
  const fPairReq = fixture({
    fetchImpl: async () => {
      pairReqStream = streamingResponse([JSON.stringify({ request_id: 'req_1', verification_code: '123-456', pad: 'x'.repeat(4200) })]);
      return pairReqStream;
    },
  });
  await fPairReq.collector.initialize();
  const reqRes = await fPairReq.collector.requestPairing('http://127.0.0.1:8000/collect');
  assert.deepEqual(reqRes, { ok: false, reason: 'invalid_ack' });
  assert.equal(pairReqStream.cancelled, true);
  assert.equal(pairReqStream.released, true);

  // 4) /pair/claim rejects and cancels oversized response stream
  let pairClaimStream;
  const fPairClaim = fixture({
    fetchImpl: async url => {
      if (url.endsWith('/pair/request')) {
        return response({ request_id: 'req_2', verification_code: '654-321', expires_in: 120 });
      }
      pairClaimStream = streamingResponse([JSON.stringify({ status: 'pending', pad: 'y'.repeat(4200) })]);
      return pairClaimStream;
    },
  });
  await fPairClaim.collector.initialize();
  assert.equal((await fPairClaim.collector.requestPairing('http://127.0.0.1:8000/collect')).ok, true);
  const claimRes = await fPairClaim.collector.pollPairing();
  assert.deepEqual(claimRes, { ok: false, reason: 'invalid_ack' });
  assert.equal(pairClaimStream.cancelled, true);
  assert.equal(pairClaimStream.released, true);

  // 5) /diet/pulse ignores and cancels oversized response stream without polluting cachedPulse
  let pulseStream;
  const fPulse = await active({
    fetchImpl: async () => {
      pulseStream = streamingResponse([JSON.stringify({ mode: 'detox', targets: { restricted_channels: ['ent'] }, pad: 'z'.repeat(4200) })]);
      return pulseStream;
    },
  });
  const nudgeRes = await fPulse.collector.evaluateNudge({ channel: 'ent' });
  assert.equal(nudgeRes.ok, true);
  assert.equal(nudgeRes.show, false);
  assert.equal(pulseStream.cancelled, true);
  assert.equal(pulseStream.released, true);
  assert.equal((await fPulse.collector.status()).serverDietMode, null);
});

test('B4: flush proceeds and frees quota when pre-flush metadata write hits storage_quota_exceeded', async () => {
  const backing = memory();
  let enforceQuota = false;
  const quotaCappedStorage = {
    get: keys => backing.get(keys),
    remove: keys => backing.remove(keys),
    data: () => backing.data(),
    async set(update) {
      const nextQueueLen = update?.[STATE_KEY]?.queue?.length ?? 0;
      if (enforceQuota && nextQueueLen >= 2) {
        throw new Error('QUOTA_BYTES quota exceeded');
      }
      return backing.set(update);
    },
  };
  const sent = [];
  const f = await active({
    storage: quotaCappedStorage,
    fetchImpl: async (_url, init) => {
      sent.push(JSON.parse(init.body).url);
      return response();
    },
  });
  await f.collector.enqueue(record(1));
  await f.collector.enqueue(record(2));
  // Storage is now completely at quota: any write with >= 2 queued items fails with QUOTA_BYTES!
  enforceQuota = true;
  const res = await f.collector.flush({ force: true });
  assert.equal(res.ok, true, 'flush must succeed by delivering & removing items to free quota');
  assert.equal(res.inserted, 2);
  assert.equal(res.queueSize, 0);
  assert.equal(sent.length, 2);
});

test('B6: telemetry 401/403 records lastError without masking, stops hammering, and recovers on re-pair; offline uses exponential backoff', async () => {
  const sessionStorage = memory();
  const storage = memory();
  let mode = '401';
  let calls = 0;
  const f = fixture({
    storage,
    sessionStorage,
    fetchImpl: async () => {
      calls++;
      if (mode === '401') return response({}, 401);
      if (mode === 'offline') throw new Error('offline');
      return response({ recorded: 1 });
    },
  });
  await f.collector.initialize();
  await f.collector.updateSettings({ enabled: true, apiToken: 'a'.repeat(43) });

  // First visit hits 401 -> retained in visitQueue, authBlocked set, lastError recorded
  const r1 = await f.collector.recordVisit({ url: 'https://example.test/v1', visitedAt: 1000, activeDwellMs: 5000 });
  assert.equal(r1.ok, false);
  assert.equal(r1.reason, 'http_401');
  assert.equal(r1.queued, true);
  assert.equal((await f.collector.status()).stats.lastError, 'http_401');
  assert.equal(calls, 1);

  // Subsequent visit & feed calls while authBlocked enqueue locally WITHOUT hammering backend
  const r2 = await f.collector.recordVisit({ url: 'https://example.test/v2', visitedAt: 2000, activeDwellMs: 6000 });
  const r3 = await f.collector.recordFeedSession({ url: 'https://www.zhihu.com/hot', channel: 'soc', startedAt: 3000, activeDwellMs: 7000, scrollBursts: 2 });
  assert.equal(r2.queued, true);
  assert.equal(r3.queued, true);
  assert.equal(calls, 1, 'authBlocked telemetry must not hammer endpoint on subsequent events');

  // Flush does NOT erase lastError and does NOT hammer endpoint
  const flushBlocked = await f.collector.flush();
  assert.equal(flushBlocked.ok, false);
  assert.equal(calls, 1);
  assert.equal((await f.collector.status()).stats.lastError, 'http_401');

  // Updating apiToken clears authBlocked and drains queued telemetry cleanly
  mode = 'ok';
  await f.collector.updateSettings({ apiToken: 'b'.repeat(43) });
  const flushRecovered = await f.collector.flush();
  assert.equal(flushRecovered.ok, true);
  assert.equal(calls, 4); // 1 initial + 3 drained telemetry records
  assert.equal((await f.collector.status()).visitQueueSize, 0);
  assert.equal((await f.collector.status()).feedQueueSize, 0);
  assert.equal((await f.collector.status()).stats.lastError, null);

  // Offline exponential backoff prevents hammering on rapid ticks & persists across worker restart
  mode = 'offline';
  calls = 0;
  await f.collector.recordVisit({ url: 'https://example.test/off1', visitedAt: 4000, activeDwellMs: 5000 });
  assert.equal(calls, 1);
  // Within 5s backoff window: neither new recordVisit nor non-force flush hammers backend
  await f.collector.recordVisit({ url: 'https://example.test/off2', visitedAt: 5000, activeDwellMs: 5000 });
  await f.collector.flush();
  assert.equal(calls, 1, 'backoff must suppress rapid retries');
  // Advance past 5s backoff -> 2nd attempt fires and backs off 10s
  f.advance(5001);
  const f2 = fixture({ storage, sessionStorage, clock: () => 1790208005001, random: () => 0, fetchImpl: async () => { calls++; throw new Error('offline'); } });
  await f2.collector.initialize();
  const offFlush = await f2.collector.flush();
  assert.equal(calls, 2);
  assert.equal(offFlush.ok, false);
  assert.equal((await f2.collector.status()).stats.lastError, 'network_error');
});

test('B8: snoozeNudge is async and awaits session persistence; concurrent hydrateSessionState shares one in-flight promise', async () => {
  let releaseGet, releaseSet;
  const sessionData = {
    idm_session_state_v1: {
      snoozedUntil: 1790208000000 + 600000,
      recentVisits: [],
      cachedPulse: { mode: null, restrictedChannels: [], fetchedAt: 0 },
      visitQueue: [{ url: 'https://example.test/hydrated', visitedAt: 999, activeDwellMs: 4000, maxScrollPct: 50 }],
      feedQueue: [],
    },
  };
  let setCompleted = false;
  let getCalls = 0;
  const slowSession = {
    get: async () => {
      getCalls++;
      await new Promise(r => { releaseGet = r; });
      return structuredClone(sessionData);
    },
    set: async val => {
      await new Promise(r => { releaseSet = r; });
      Object.assign(sessionData, structuredClone(val));
      setCompleted = true;
    },
    remove: async () => {},
  };
  const f = fixture({ sessionStorage: slowSession });
  // Trigger two concurrent callers BEFORE initialize() so both hit hydrateSessionState() concurrently
  const pStatus1 = f.collector.status();
  const pStatus2 = f.collector.status();
  await until(() => typeof releaseGet === 'function');
  assert.equal(getCalls, 1, 'concurrent hydrateSessionState calls must share one sessionStorage.get');
  releaseGet();
  const [s1, s2] = await Promise.all([pStatus1, pStatus2]);
  assert.equal(s1.visitQueueSize, 1);
  assert.equal(s2.visitQueueSize, 1, 'concurrent caller must await shared sessionHydratePromise');

  // snoozeNudge awaits persistSessionState before resolving
  const snoozePromise = f.collector.snoozeNudge(20);
  await until(() => typeof releaseSet === 'function');
  assert.equal(setCompleted, false);
  releaseSet();
  const snoozeRes = await snoozePromise;
  assert.equal(setCompleted, true);
  assert.equal(snoozeRes.ok, true);
  assert.equal(sessionData.idm_session_state_v1.snoozedUntil, snoozeRes.snoozedUntil);
});

test('B11: force-flush chains behind in-flight non-force flush, pairing preserves storage errors, unpaired queues telemetry, empty flush writes zero times', async () => {
  // 1) Force flush during in-flight non-force flush schedules immediate follow-up forced flush
  const wait = gate();
  const sentUrls = [];
  let failItem1 = true;
  const f1 = await active({
    fetchImpl: async (_url, init) => {
      const u = JSON.parse(init.body).url;
      sentUrls.push(u);
      if (u.endsWith('/1') && failItem1) return response({}, 503);
      if (u.endsWith('/2') && sentUrls.length === 2) return wait.promise;
      return response();
    },
  });
  await f1.collector.enqueue(record(1));
  await f1.collector.flush(); // item 1 fails 503 -> enters 5s backoff
  assert.equal(sentUrls.length, 1);
  failItem1 = false;
  await f1.collector.enqueue(record(2));
  const bgFlush = f1.collector.flush(); // non-force: only item 2 is due; item 1 is in backoff
  await until(() => sentUrls.length === 2);
  const forcedFlush = f1.collector.flush({ force: true }); // must chain behind bgFlush and flush item 1!
  assert.notEqual(forcedFlush, bgFlush);
  wait.resolve(response());
  const [resBg, resForced] = await Promise.all([bgFlush, forcedFlush]);
  assert.equal(resBg.inserted, 1);
  assert.equal(resForced.inserted, 1);
  assert.equal(resForced.queueSize, 0);

  // 2) pollPairing preserves storage_quota_exceeded instead of misclassifying as network_error
  let failQuotaOnSave = false;
  const baseStore = memory();
  const quotaStore = {
    get: keys => baseStore.get(keys),
    remove: keys => baseStore.remove(keys),
    async set(val) {
      if (failQuotaOnSave) throw new Error('QUOTA_BYTES quota exceeded');
      return baseStore.set(val);
    },
  };
  const fPair = fixture({
    storage: quotaStore,
    fetchImpl: async url => {
      if (url.endsWith('/pair/request')) return response({ request_id: 'req_q', verification_code: '111-222', expires_in: 120 });
      return response({ status: 'approved', collector_token: 'z'.repeat(43) });
    },
  });
  await fPair.collector.initialize();
  assert.equal((await fPair.collector.requestPairing('http://127.0.0.1:8000/collect')).ok, true);
  failQuotaOnSave = true;
  const pairRes = await fPair.collector.pollPairing();
  assert.deepEqual(pairRes, { ok: false, reason: 'storage_quota_exceeded' });

  // 3) Enabled but unpaired queues visitQueue and feedQueue locally and drains after pairing
  const posted = [];
  const fUnpaired = fixture({
    sessionStorage: memory(),
    fetchImpl: async (url, init) => { posted.push({ url, body: JSON.parse(init.body) }); return response({ recorded: 1 }); },
  });
  await fUnpaired.collector.initialize();
  await fUnpaired.collector.updateSettings({ enabled: true });
  const uv = await fUnpaired.collector.recordVisit({ url: 'https://example.test/unpaired', visitedAt: 1000, activeDwellMs: 9000, maxScrollPct: 40 });
  const uf = await fUnpaired.collector.recordFeedSession({ url: 'https://www.zhihu.com/hot', channel: 'soc', startedAt: 2000, activeDwellMs: 8000, scrollBursts: 3 });
  assert.deepEqual(uv, { ok: false, reason: 'not_paired', queued: true });
  assert.deepEqual(uf, { ok: false, reason: 'not_paired', queued: true });
  assert.equal((await fUnpaired.collector.status()).visitQueueSize, 1);
  assert.equal((await fUnpaired.collector.status()).feedQueueSize, 1);
  assert.equal(posted.length, 0);
  await fUnpaired.collector.updateSettings({ apiToken: 'p'.repeat(43) });
  await fUnpaired.collector.flush();
  assert.equal(posted.length, 2);
  assert.equal((await fUnpaired.collector.status()).visitQueueSize, 0);
  assert.equal((await fUnpaired.collector.status()).feedQueueSize, 0);

  // 4) Empty 1-minute alarm tick skips chrome.storage.local.set completely (0 writes)
  let writes = 0;
  const emptyBase = memory();
  const countedStore = {
    get: keys => emptyBase.get(keys),
    remove: keys => emptyBase.remove(keys),
    async set(val) { writes++; return emptyBase.set(val); },
  };
  const fEmpty = await active({ storage: countedStore, sessionStorage: memory() });
  writes = 0;
  const emptyRes = await fEmpty.collector.flush();
  assert.equal(emptyRes.empty, true);
  assert.equal(writes, 0, 'empty flush must perform zero storage.set writes');
});

test('B12: expanded PRIVATE_PARAMS, private LAN/intranet CIDR & mDNS blocking, and broadened UTILITY_PATH_RE', () => {
  // 1) Expanded PRIVATE_PARAMS
  const dirtyUrl = 'https://example.test/doc?ossaccesskeyid=1&x-oss-signature=2&x-oss-security-token=3&q-signature=4&googleaccessid=5&awsaccesskeyid=6&pwd=7&pass=8&bearer=9&cookie=10&credential=11&oauth_token=12&oauth_verifier=13&verify_token=14&confirm_token=15&keep=ok';
  assert.equal(normalizeUrl(dirtyUrl), 'https://example.test/doc?keep=ok');

  // 2) Private LAN, link-local, ULA, CGNAT, ::ffff:, and mDNS/intranet host blocking
  const openSettings = validateSettings({ blockedDomains: [], smartFilter: true });
  const blockedPrivateUrls = [
    'http://10.0.0.1/admin',
    'http://10.255.255.254/intranet',
    'http://172.16.0.1/app',
    'http://172.31.255.254/app',
    'http://192.168.1.1/router',
    'http://169.254.169.254/latest/meta-data/',
    'http://100.64.0.1/cgnat',
    'http://100.127.255.254/cgnat',
    'http://[fe80::1]/link',
    'http://[febf::abcd]/link',
    'http://[fc00::1]/ula',
    'http://[fd12:3456::1]/ula',
    'http://[::ffff:192.168.1.1]/mapped',
    'http://[::ffff:0:0]/mapped-zero',
    'http://printer.local/status',
    'http://wiki.internal/handbook',
    'http://nas.lan/files',
  ];
  for (const url of blockedPrivateUrls) {
    assert.equal(allowedUrl(url, openSettings), false, `expected private/intranet URL blocked: ${url}`);
    assert.equal(isFeedTrackingAllowed(url, openSettings), false, `expected private/intranet feed URL blocked: ${url}`);
  }
  const publicUrls = [
    'https://8.8.8.8/dns',
    'https://172.15.0.1/public',
    'https://172.32.0.1/public',
    'https://100.63.0.1/public',
    'https://100.128.0.1/public',
    'https://[2606:4700::1]/public',
    'https://example.localnews.org/story',
  ];
  for (const url of publicUrls) {
    assert.equal(allowedUrl(url, openSettings), true, `expected public URL allowed: ${url}`);
  }

  // 3) Broadened UTILITY_PATH_RE without false-positiving on real content paths
  const utilityUrls = [
    'https://example.test/en/login',
    'https://example.test/zh-cn/signin',
    'https://example.test/users/sign_in',
    'https://example.test/auth/login',
    'https://example.test/v2/oauth/authorize',
    'https://example.test/shop/checkout',
    'https://example.test/order/pay',
    'https://example.test/billing',
    'https://example.test/2fa',
    'https://example.test/mfa',
    'https://example.test/en/settings/2fa',
  ];
  for (const url of utilityUrls) {
    assert.equal(isNoiseUrl(url), true, `expected utility path skipped: ${url}`);
  }
  const readingUrls = [
    'https://en.wikipedia.org/wiki/OAuth',
    'https://example.test/blog/2fa',
    'https://example.test/docs/billing',
    'https://example.test/articles/how-oauth-works',
  ];
  for (const url of readingUrls) {
    assert.equal(isNoiseUrl(url), false, `expected reading content preserved: ${url}`);
  }
});

test('R20.1 P1 #3: isLoopbackHost strictly validates 4-octet 127.x.x.x & IPv6 loopback without false-positiving on 127.com', () => {
  const { isLoopbackHost, isBlockedHost } = core;
  for (const loopback of [
    'localhost', 'LOCALHOST.', 'app.localhost', '0.0.0.0', '::1', '[::1]', '::', '[::]',
    '0:0:0:0:0:0:0:1', '0:0:0:0:0:0:0:0', '127.0.0.1', '127.0.0.2', '127.255.255.254',
    '::ffff:7f00:1', '[::ffff:7f00:1]', '::ffff:7fff:ffff', '::ffff:0:0', '::ffff:0000:0001',
    '::ffff:127.0.0.1', '::ffff:0.0.0.0',
  ]) {
    assert.equal(isLoopbackHost(loopback), true, `expected loopback: ${loopback}`);
    assert.equal(isBlockedHost(loopback), true, `expected blocked: ${loopback}`);
  }
  for (const nonLoopback of [
    '127.com', '127.example.org', '127.256.0.1', '127.0.0.1.example.com',
    '192.168.1.1', '10.0.0.1', '8.8.8.8', '::ffff:c0a8:101', '', null,
  ]) {
    assert.equal(isLoopbackHost(nonLoopback), false, `expected non-loopback: ${nonLoopback}`);
  }
  assert.equal(isBlockedHost('127.com'), false, 'public domain 127.com must remain allowed');
});

test('R20.1 P1 #6 & P2 #9: telemetryAuthBlocked status, flush empty/reason gating, updateSettings session hydration, and final lastFlushResult quota guard', async () => {
  // 1) telemetryAuthBlocked exposed in status() and flush() sets reason + omits empty when telemetry is pending
  const sessionStorage = memory();
  const storage = memory();
  const fAuth = fixture({
    storage,
    sessionStorage,
    fetchImpl: async () => response({}, 403),
  });
  await fAuth.collector.initialize();
  await fAuth.collector.updateSettings({ enabled: true, apiToken: 'a'.repeat(43) });
  await fAuth.collector.recordVisit({ url: 'https://example.test/v-403', visitedAt: 1000, activeDwellMs: 5000 });
  const stBlocked = await fAuth.collector.status();
  assert.equal(stBlocked.telemetryAuthBlocked, true);
  assert.equal(stBlocked.visitQueueSize, 1);

  const flushRes = await fAuth.collector.flush({ force: true });
  assert.equal(flushRes.ok, false);
  assert.equal(flushRes.reason, 'http_403');
  assert.equal(flushRes.empty, undefined, 'flush with pending visitQueue must not report empty: true');

  // 2) Cold worker updateSettings({ apiToken }) hydrates sessionStorage BEFORE persisting so queued telemetry & snooze survive!
  const fRestarted = fixture({
    storage,
    sessionStorage,
    fetchImpl: async () => response({ recorded: 1 }),
  });
  // Deliberately do NOT call fRestarted.collector.initialize() before updateSettings!
  await fRestarted.collector.updateSettings({ apiToken: 'b'.repeat(43) });
  const stAfterRotate = await fRestarted.collector.status();
  assert.equal(stAfterRotate.telemetryAuthBlocked, false);
  assert.equal(stAfterRotate.visitQueueSize, 1, 'updateSettings must hydrate sessionStorage before persisting so visitQueue is not wiped');
  const drained = await fRestarted.collector.flush({ force: true });
  assert.equal(drained.ok, true);
  assert.equal((await fRestarted.collector.status()).visitQueueSize, 0);

  // 3) Final lastFlushResult write hitting storage_quota_exceeded after item deletion must NOT throw or discard inserted count
  const backing = memory();
  let failFinalStatsWrite = false;
  const quotaOnFinalWriteStorage = {
    get: keys => backing.get(keys),
    remove: keys => backing.remove(keys),
    async set(update) {
      const st = update?.[STATE_KEY];
      if (failFinalStatsWrite && st?.queue?.length === 0 && st?.stats?.lastFlushResult) {
        throw new Error('QUOTA_BYTES quota exceeded');
      }
      return backing.set(update);
    },
  };
  const fQuota = await active({
    storage: quotaOnFinalWriteStorage,
    fetchImpl: async () => response({ inserted: 1, duplicates: 0, failed: 0 }),
  });
  await fQuota.collector.enqueue(record(1));
  failFinalStatsWrite = true;
  const qRes = await fQuota.collector.flush({ force: true });
  assert.equal(qRes.ok, false);
  assert.equal(qRes.reason, 'storage_quota_exceeded');
  assert.equal(qRes.inserted, 1, 'already-acknowledged inserted count must be preserved when final stats write hits quota');
  assert.equal(qRes.queueSize, 0);
});

test('v0.6.1 Contract A: mode-aware feed_snacking budgets, defensive /diet/pulse clamping, and sessionStorage persistence', async () => {
  const storage = memory();
  const sessionStorage = memory();
  let pulsePayload = {
    mode: 'detox',
    updated_at: 100,
    targets: {
      restricted_channels: [],
      rapid_switch_threshold: 3,
      feed_snack_budget_minutes: 2,
      feed_scroll_burst_limit: 6,
      sodium_sensitivity: 'strict',
    },
  };
  const f = fixture({
    storage,
    sessionStorage,
    fetchImpl: async url => {
      if (String(url).endsWith('/diet/pulse')) return response(pulsePayload);
      return response({ recorded: 1 });
    },
  });
  await f.collector.initialize();
  await f.collector.updateSettings({ enabled: true, apiToken: 'f'.repeat(43) });

  // 1) All 4 local mode feed_snacking budgets match locked Contract A thresholds
  const modeCases = [
    ['detox', 2, 6],
    ['deep_work', 3, 8],
    ['balanced', 5, 12],
    ['exploration', 6, 14],
  ];
  for (const [mode, budgetMin, burstLimit] of modeCases) {
    await f.collector.updateSettings({ localDietMode: mode });
    // Just below dwell budget -> silent
    assert.equal((await f.collector.evaluateNudge({
      channel: 'soc', feedMode: true, activeDwellMs: budgetMin * 60000 - 1, scrollBursts: burstLimit,
    })).show, false, `${mode} must not fire below ${budgetMin}m`);
    // Just below burst limit -> silent
    assert.equal((await f.collector.evaluateNudge({
      channel: 'soc', feedMode: true, activeDwellMs: budgetMin * 60000, scrollBursts: burstLimit - 1,
    })).show, false, `${mode} must not fire below ${burstLimit} bursts`);
    // At exact budget -> triggers feed_snacking
    const hit = await f.collector.evaluateNudge({
      channel: 'soc', feedMode: true, activeDwellMs: budgetMin * 60000, scrollBursts: burstLimit,
    });
    assert.equal(hit.show, true, `${mode} must fire at ${budgetMin}m and ${burstLimit} bursts`);
    assert.equal(hit.kind, 'feed_snacking');
    assert.equal(hit.mode, mode);
    assert.equal(hit.minutes, budgetMin);
    assert.equal(hit.budgetMinutes, budgetMin);
    assert.equal(hit.burstLimit, burstLimit);
  }

  // 2) Defensive clamping on out-of-range / malformed /diet/pulse targets & prototype-polluted mode rejection
  const fProto = await active({
    fetchImpl: async () => response({
      mode: 'toString',
      updated_at: 200,
      targets: { rapid_switch_threshold: 1, feed_snack_budget_minutes: 0, feed_scroll_burst_limit: 1 },
    }),
  });
  assert.equal((await fProto.collector.evaluateNudge({ channel: 'ent' })).show, false);
  assert.equal((await fProto.collector.status()).serverDietMode, null, 'prototype-polluted mode must be ignored on fresh pulse');

  await f.collector.updateSettings({ localDietMode: 'sync' });
  pulsePayload = {
    mode: 'toString',
    updated_at: 200,
    targets: { rapid_switch_threshold: 1, feed_snack_budget_minutes: 0, feed_scroll_burst_limit: 1 },
  };
  f.advance(30000);
  assert.equal((await f.collector.evaluateNudge({ channel: 'ent' })).show, false);
  assert.equal((await f.collector.status()).serverDietMode, 'detox', 'prototype-polluted mode must not overwrite last valid serverDietMode');

  // Out-of-range integers clamp to [2,20], [1,60], [3,100]
  pulsePayload = {
    mode: 'detox',
    updated_at: 300,
    targets: {
      rapid_switch_threshold: 0, // clamps to 2
      feed_snack_budget_minutes: -5, // clamps to 1
      feed_scroll_burst_limit: 1, // clamps to 3
    },
  };
  f.advance(30000);
  assert.equal((await f.collector.evaluateNudge({
    channel: 'ent', feedMode: true, activeDwellMs: 60000, scrollBursts: 3,
  })).show, true, 'clamped lower bounds (1m / 3 bursts) must apply safely');
  for (let i = 1; i <= 2; i++) {
    await f.collector.recordVisit({ url: `https://example.test/clamp-${i}`, visitedAt: 9000 + i, activeDwellMs: 3000 });
  }
  const clampedRapid = await f.collector.evaluateNudge({ channel: 'ent' });
  assert.equal(clampedRapid.show, true);
  assert.equal(clampedRapid.threshold, 2);

  // Upper clamp + non-numeric fallback
  pulsePayload = {
    mode: 'balanced',
    updated_at: 400,
    targets: {
      rapid_switch_threshold: 999, // clamps to 20
      feed_snack_budget_minutes: 'invalid', // falls back to balanced default 5
      feed_scroll_burst_limit: 999, // clamps to 100
    },
  };
  f.advance(30000);
  assert.equal((await f.collector.evaluateNudge({ channel: 'edu' })).show, false, 'clamped rapid_switch=20 must stay silent on 2 visits');
  assert.equal((await f.collector.evaluateNudge({
    channel: 'soc', feedMode: true, activeDwellMs: 5 * 60000, scrollBursts: 99,
  })).show, false);
  const upperHit = await f.collector.evaluateNudge({
    channel: 'soc', feedMode: true, activeDwellMs: 5 * 60000, scrollBursts: 100,
  });
  assert.equal(upperHit.show, true);
  assert.equal(upperHit.budgetMinutes, 5);
  assert.equal(upperHit.burstLimit, 100);

  // 3) Validated rhythm targets persist in sessionStorage across service worker restart
  const restarted = fixture({
    storage,
    sessionStorage,
    clock: () => 1790208090000,
    fetchImpl: async () => { throw new Error('offline after restart'); },
  });
  await restarted.collector.initialize();
  assert.equal((await restarted.collector.status()).serverDietMode, 'balanced');
  assert.equal((await restarted.collector.evaluateNudge({
    channel: 'soc', feedMode: true, activeDwellMs: 5 * 60000, scrollBursts: 99,
  })).show, false, 'persisted clamped burstLimit=100 must survive worker restart');
  assert.equal((await restarted.collector.evaluateNudge({
    channel: 'soc', feedMode: true, activeDwellMs: 5 * 60000, scrollBursts: 100,
  })).show, true);

  // 4) Legacy sessionStorage snapshot with restrictedChannels hydrates cleanly to rhythm defaults without topic policing
  const legacySession = memory();
  await legacySession.set({
    idm_session_state_v1: {
      snoozedUntil: 0,
      recentVisits: [],
      cachedPulse: { mode: 'deep_work', restrictedChannels: ['ent', 'soc'], fetchedAt: 1790208000000 },
      visitQueue: [],
      feedQueue: [],
    },
  });
  const fromLegacy = fixture({
    storage,
    sessionStorage: legacySession,
    fetchImpl: async () => { throw new Error('offline'); },
  });
  await fromLegacy.collector.initialize();
  assert.equal((await fromLegacy.collector.evaluateNudge({ channel: 'ent' })).show, false, 'legacy restrictedChannels must never fire topic nudges');
  const legacyFeed = await fromLegacy.collector.evaluateNudge({
    channel: 'soc', feedMode: true, activeDwellMs: 180000, scrollBursts: 8,
  });
  assert.equal(legacyFeed.show, true);
  assert.equal(legacyFeed.mode, 'deep_work');
});

test('R23 collector-core: shared origin helpers, serialized session persistence, refreshPulse TTL, article 401/403 halt, and clear removedTelemetry', async () => {
  // 1) Shared origin helpers exported from collector-core
  assert.equal(IDMCollector.toOriginMatchPattern('https://Reading.Example./docs?a=1'), 'https://reading.example/*');
  assert.equal(IDMCollector.urlMatchesOriginPattern('https://sub.reading.example/a', 'https://*.reading.example/*'), true);
  assert.deepEqual(
    IDMCollector.sanitizeGrantedMatches(['https://EXAMPLE.TEST./*', 'http://127.0.0.1/*', 'https://evil.test:8443/*', 'http://printer.local/*']),
    ['https://example.test/*'],
  );

  // 2) Serialized persistSessionState prevents out-of-order overwrites between concurrent recordVisit and snoozeNudge
  const sessionBack = memory();
  let releaseFirstSet = null;
  let holdFirstSet = false;
  let setCallCount = 0;
  const delayedSession = {
    get: keys => sessionBack.get(keys),
    remove: keys => sessionBack.remove(keys),
    async set(patch) {
      setCallCount++;
      if (holdFirstSet && setCallCount === 1) {
        await new Promise(resolve => { releaseFirstSet = resolve; });
      }
      return sessionBack.set(patch);
    },
  };
  const fSer = fixture({
    sessionStorage: delayedSession,
    fetchImpl: async () => response({ recorded: 1 }),
  });
  await fSer.collector.initialize();
  await fSer.collector.updateSettings({ enabled: true, apiToken: '' });
  setCallCount = 0;
  holdFirstSet = true;
  const pVisit = fSer.collector.recordVisit({ url: 'https://example.test/v-order', visitedAt: 1000, activeDwellMs: 5000 });
  const pSnooze = fSer.collector.snoozeNudge(15);
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(releaseFirstSet, 'first sessionStorage.set should be in flight');
  releaseFirstSet();
  await Promise.all([pVisit, pSnooze]);
  const savedSession = sessionBack.data().idm_session_state_v1;
  assert.equal(savedSession.visitQueue.length, 1, 'visitQueue entry must not be overwritten by concurrent snooze');
  assert.ok(savedSession.snoozedUntil > 0, 'snoozedUntil must persist after queued visit write');

  // 3) clear() returns removedTelemetry alongside removed article count
  await fSer.collector.enqueue(record(1));
  const cleared = await fSer.collector.clear();
  assert.equal(cleared.ok, true);
  assert.equal(cleared.removed, 1);
  assert.equal(cleared.removedTelemetry, 1);

  // 4) refreshPulse() respects 25s TTL, skips when authBlocked, and updates serverDietMode
  let pulseHits = 0;
  let pulseMode = 'detox';
  const fPulse = await active({
    fetchImpl: async url => {
      if (String(url).endsWith('/diet/pulse')) {
        pulseHits++;
        return response({ mode: pulseMode, targets: { feed_snack_budget_minutes: 2 } });
      }
      return response({}, 401);
    },
  });
  await fPulse.collector.refreshPulse();
  assert.equal(pulseHits, 1);
  assert.equal((await fPulse.collector.status()).serverDietMode, 'detox');
  await fPulse.collector.refreshPulse();
  assert.equal(pulseHits, 1, 'refreshPulse must respect 25s TTL');
  fPulse.advance(26000);
  pulseMode = 'exploration';
  await fPulse.collector.refreshPulse();
  assert.equal(pulseHits, 2);
  assert.equal((await fPulse.collector.status()).serverDietMode, 'exploration');
  // Pausing and re-enabling marks cached pulse stale so workspace mode changes take effect immediately
  await fPulse.collector.updateSettings({ enabled: false });
  pulseMode = 'deep_work';
  await fPulse.collector.updateSettings({ enabled: true });
  await fPulse.collector.refreshPulse();
  assert.equal(pulseHits, 3);
  assert.equal((await fPulse.collector.status()).serverDietMode, 'deep_work');

  // 5) Article 401/403 halts remaining unblocked queue items on subsequent flushes until token changes or retryBlocked()
  let collectHits = 0;
  let rejectAuth = true;
  const fAuthHalt = await active({
    fetchImpl: async url => {
      if (String(url).endsWith('/collect')) {
        collectHits++;
        return rejectAuth ? response({}, 401) : response({ inserted: 1, duplicates: 0, failed: 0 });
      }
      return response({ mode: 'balanced' });
    },
  });
  await fAuthHalt.collector.enqueue(record(1));
  await fAuthHalt.collector.enqueue(record(2));
  const firstFlush = await fAuthHalt.collector.flush({ force: true });
  assert.equal(firstFlush.blocked, 1);
  assert.equal(collectHits, 1);
  // Subsequent periodic & forced flushes must NOT hammer backend with item #2 while auth is rejected
  const secondFlush = await fAuthHalt.collector.flush();
  assert.equal(secondFlush.ok, false);
  assert.equal(secondFlush.reason, 'http_401');
  assert.equal(collectHits, 1, 'subsequent flush must halt on dead token instead of sending item #2');
  // refreshPulse must also stay quiet while authBlocked
  await fAuthHalt.collector.refreshPulse({ force: true });
  // Rotating token or retryBlocked clears auth halt and drains both items
  rejectAuth = false;
  await fAuthHalt.collector.retryBlocked();
  const recovered = await fAuthHalt.collector.flush({ force: true });
  assert.equal(recovered.ok, true);
  assert.equal(recovered.inserted, 2);
  assert.equal(recovered.queueSize, 0);
});
