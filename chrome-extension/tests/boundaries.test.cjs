const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const core = require('../collector-core.js');
const source = file => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
const tick = () => new Promise(setImmediate);

async function worker(opts = {}) {
  let listener, accessLevel, sessionAccessLevel, queryFilter;
  const stored = structuredClone(opts.stored ?? {});
  const sessionStored = structuredClone(opts.sessionStored ?? {});
  let onInstalledListener, onStartupListener, onPermAddedListener, onPermRemovedListener;
  let onTabUpdatedListener, onTabRemovedListener;
  const grantedOrigins = new Set(opts.grantedOrigins ?? [
    'http://127.0.0.1/*',
    'http://localhost/*',
    'http://[::1]/*',
    'https://127.0.0.1/*',
    'https://localhost/*',
    'https://[::1]/*',
    'https://example.test/*',
  ]);
  const registeredScripts = new Map();
  const scriptOps = [];
  const executeCalls = [];
  const alarmCreates = [];
  const notifyCalls = [];
  let tabState = opts.tabState ?? { id: 1, url: 'https://example.test/article', incognito: false };
  const chrome = {
    runtime: {
      id: 'id',
      getURL: name => `chrome-extension://id/${name}`,
      getManifest: () => ({ version: 'test' }),
      onMessage: { addListener: value => { listener = value; } },
      onInstalled: { addListener: fn => { onInstalledListener = fn; } },
      onStartup: { addListener: fn => { onStartupListener = fn; } },
    },
    alarms: {
      get: async () => null,
      create: async (name, info) => { alarmCreates.push({ name, info }); },
      clear: async () => true,
      onAlarm: { addListener() {} },
    },
    permissions: {
      getAll: async () => {
        if (typeof opts.permissionsGetAllImpl === 'function') {
          return opts.permissionsGetAllImpl([...grantedOrigins]);
        }
        return { permissions: ['storage', 'alarms', 'scripting', 'activeTab'], origins: [...grantedOrigins] };
      },
      contains: async ({ origins = [] } = {}) => origins.every(o => grantedOrigins.has(o)),
      onAdded: { addListener: fn => { onPermAddedListener = fn; } },
      onRemoved: { addListener: fn => { onPermRemovedListener = fn; } },
    },
    scripting: {
      getRegisteredContentScripts: async ({ ids } = {}) => {
        const list = [...registeredScripts.values()];
        return Array.isArray(ids) ? structuredClone(list.filter(s => ids.includes(s.id))) : structuredClone(list);
      },
      registerContentScripts: async specs => {
        for (const spec of specs) {
          if (registeredScripts.has(spec.id)) throw new Error(`Duplicate script ID '${spec.id}'`);
          registeredScripts.set(spec.id, structuredClone(spec));
          scriptOps.push({ op: 'register', spec: structuredClone(spec) });
        }
      },
      updateContentScripts: async specs => {
        for (const spec of specs) {
          if (!registeredScripts.has(spec.id)) throw new Error(`Nonexistent script ID '${spec.id}'`);
          registeredScripts.set(spec.id, structuredClone(spec));
          scriptOps.push({ op: 'update', spec: structuredClone(spec) });
        }
      },
      unregisterContentScripts: async ({ ids } = {}) => {
        for (const id of ids || [...registeredScripts.keys()]) {
          registeredScripts.delete(id);
          scriptOps.push({ op: 'unregister', id });
        }
      },
      executeScript: async details => {
        executeCalls.push(structuredClone(details));
        return [{ frameId: 0, result: null }];
      },
    },
    storage: {
      local: {
        get: async keys => structuredClone(Object.fromEntries(keys.map(key => [key, stored[key]]))),
        set: async value => Object.assign(stored, structuredClone(value)), remove: async keys => keys.forEach(key => delete stored[key]),
        setAccessLevel: async value => { accessLevel = value.accessLevel; },
      },
      session: {
        get: async keys => structuredClone(Object.fromEntries(keys.map(key => [key, sessionStored[key]]))),
        set: async value => Object.assign(sessionStored, structuredClone(value)), remove: async keys => keys.forEach(key => delete sessionStored[key]),
        setAccessLevel: async value => { sessionAccessLevel = value.accessLevel; },
      },
    },
    tabs: {
      get: async id => {
        if (typeof opts.tabGetImpl === 'function') return opts.tabGetImpl(id);
        return { ...tabState, id: Number.isInteger(id) ? id : tabState.id };
      },
      query: async filter => {
        queryFilter = filter;
        if (filter?.active) return [{ ...tabState }];
        return Array.isArray(opts.openTabs) ? structuredClone(opts.openTabs) : [];
      },
      sendMessage: async (tabId, payload) => { notifyCalls.push({ tabId, payload }); },
      onUpdated: { addListener: fn => { onTabUpdatedListener = fn; } },
      onRemoved: { addListener: fn => { onTabRemovedListener = fn; } },
    },
  };
  const fetchImpl = opts.fetchImpl || fetch;
  const vmCtx = { chrome, IDMCollector: core, importScripts() {}, fetch: fetchImpl, URL };
  if (opts.DateImpl) vmCtx.Date = opts.DateImpl;
  vm.runInNewContext(source('background.js'), vmCtx);
  const send = (message, sender) => new Promise(resolve => { assert.equal(listener(message, sender, resolve), true); });
  const popup = { id: 'id', url: chrome.runtime.getURL('popup.html') };
  const content = { id: 'id', tab: { id: 1, incognito: false }, frameId: 0, url: 'https://example.test/article' };
  await send({ type: 'GET_STATUS' }, popup);
  return {
    send, popup, content, accessLevel, sessionAccessLevel, stored, sessionStored,
    grantedOrigins, registeredScripts, scriptOps, executeCalls, alarmCreates, notifyCalls,
    getQueryFilter: () => queryFilter,
    setTabUrl: url => { tabState = { ...tabState, url }; },
    setTabState: next => { tabState = { ...tabState, ...next }; },
    fireInstalled: details => onInstalledListener?.(details),
    fireStartup: () => onStartupListener?.(),
    fireTabUpdated: (tabId, changeInfo, tab) => onTabUpdatedListener?.(tabId, changeInfo, tab),
    fireTabRemoved: tabId => onTabRemovedListener?.(tabId),
    firePermAdded: perms => {
      for (const o of perms?.origins || []) grantedOrigins.add(o);
      onPermAddedListener?.(perms);
    },
    firePermRemoved: perms => {
      for (const o of perms?.origins || []) grantedOrigins.delete(o);
      onPermRemovedListener?.(perms);
    },
  };
}
test('worker storage is trusted-only; content gets policy but cannot read/control queue', async () => {
  const w = await worker(); assert.equal(w.accessLevel, 'TRUSTED_CONTEXTS');
  assert.equal(w.sessionAccessLevel, 'TRUSTED_CONTEXTS');
  for (const type of ['GET_STATUS', 'GET_SETTINGS', 'UPDATE_SETTINGS', 'CLEAR_QUEUE', 'FLUSH_NOW', 'RETRY_BLOCKED']) {
    assert.equal((await w.send({ type }, w.content)).reason, 'unauthorized');
  }
  const policy = await w.send({ type: 'CAN_COLLECT' }, w.content);
  assert.deepEqual(Object.keys(policy).sort(), ['allowed', 'enabled', 'feedMode', 'minTextLength', 'ok']);
});
test('worker redacts apiToken in settings responses and scopes notifyContent to HTTP(S) tabs', async () => {
  const w = await worker();
  const secretToken = 's'.repeat(43);
  const updated = await w.send({ type: 'UPDATE_SETTINGS', payload: { apiToken: secretToken } }, w.popup);
  assert.equal(updated.ok, true);
  assert.equal(updated.settings.hasApiToken, true);
  assert.equal('apiToken' in updated.settings, false);
  assert.deepEqual(structuredClone(w.getQueryFilter()), { url: ['http://*/*', 'https://*/*'] });
  const fetched = await w.send({ type: 'GET_SETTINGS' }, w.popup);
  assert.equal(fetched.ok, true);
  assert.equal(fetched.settings.hasApiToken, true);
  assert.equal('apiToken' in fetched.settings, false);
});
test('foreign sender, subframe and incognito cannot ingest', async () => {
  const w = await worker();
  for (const sender of [{ ...w.content, id: 'other' }, { ...w.content, frameId: 2 }, { ...w.content, tab: { incognito: true } }, { ...w.popup, url: 'chrome-extension://id/other.html' }]) {
    assert.equal((await w.send({ type: 'INGEST_ITEM' }, sender)).reason, 'unauthorized');
  }
});
test('worker rejects payload origin spoofing and validates popup settings', async () => {
  const w = await worker();
  assert.equal((await w.send({ type: 'UPDATE_SETTINGS', payload: { endpoint: 'https://remote.test/collect' } }, w.popup)).reason, 'invalid_endpoint');
  assert.equal((await w.send({ type: 'UPDATE_SETTINGS', payload: { enabled: true } }, w.popup)).ok, true);
  assert.equal((await w.send({ type: 'INGEST_ITEM', payload: { url: 'https://other.test/' } }, w.content)).reason, 'invalid_url');
});
test('worker uses current browser tab URL after SPA navigation instead of stale sender URL', async () => {
  const w = await worker();
  await w.send({ type: 'UPDATE_SETTINGS', payload: { enabled: true } }, w.popup);
  const payload = { url: 'https://example.test/spa', title: 'SPA', text: 'Synthetic '.repeat(20), ts: 1790208000000 };
  w.setTabUrl(payload.url);
  assert.equal((await w.send({ type: 'INGEST_ITEM', payload }, w.content)).reason, 'queued');
  assert.equal((await w.send({ type: 'INGEST_ITEM', payload: { ...payload, url: w.content.url } }, w.content)).reason, 'invalid_url');
});

function contentFixture(reply) {
  let now = 100000, nextId = 0, clones = 0, mutation;
  const timers = new Map(), intervals = [], requests = [], listeners = {};
  const location = { href: 'https://example.test/first' };
  const cloned = { querySelectorAll: () => [], querySelector: () => ({ textContent: 'Synthetic article. '.repeat(20) }) };
  const document = { visibilityState: 'visible', title: 'Synthetic title', documentElement: { lang: 'en' },
    querySelector: () => null, cloneNode: () => { clones++; return cloned; }, addEventListener: (name, fn) => { listeners[name] = fn; } };
  const chrome = { runtime: { id: 'id', onMessage: { addListener: fn => { listeners.settings = fn; } },
    sendMessage: (message, callback) => { requests.push(message); reply(message, callback); } } };
  class Clock extends Date { static now() { return now; } }
  vm.runInNewContext(source('content.js'), {
    chrome, location, document, navigator: { language: 'en' }, Date: Clock,
    window: { addEventListener: (name, fn) => { listeners[name] = fn; } },
    MutationObserver: class { constructor(callback) { mutation = callback; } observe() {} },
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id), setInterval: fn => intervals.push(fn),
  });
  return {
    requests, location, clones: () => clones, mutation: () => mutation(), settings: () => listeners.settings({ type: 'COLLECTION_SETTINGS_CHANGED' }),
    poll: () => intervals.forEach(fn => fn()),
    async advance(ms) {
      now += ms;
      for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
      await tick();
    },
  };
}
test('static document is scheduled immediately; disabled policy prevents DOM extraction', async () => {
  const c = contentFixture((_message, callback) => callback({ ok: true, enabled: false, allowed: true, minTextLength: 80 }));
  await c.advance(301);
  assert.equal(c.requests.length, 1); assert.equal(c.requests[0].type, 'CAN_COLLECT'); assert.equal(c.clones(), 0);
});
test('rejected enqueue can retry unchanged text; only acknowledged fingerprint suppresses duplicates', async () => {
  let ingests = 0;
  const c = contentFixture((message, callback) => callback(message.type === 'CAN_COLLECT'
    ? { ok: true, enabled: true, allowed: true, minTextLength: 80 }
    : (++ingests === 1 ? { ok: false, reason: 'queue_full' } : { ok: true, reason: 'queued' })));
  await c.advance(301); assert.equal(ingests, 1);
  await c.advance(5001); assert.equal(ingests, 2);
  c.mutation(); await c.advance(5001); assert.equal(ingests, 2);
});
test('slow policy plus SPA navigation retains pending capture after busy finishes', async () => {
  let initialPolicy, calls = 0, ingests = 0;
  const policy = { ok: true, enabled: true, allowed: true, minTextLength: 80 };
  const c = contentFixture((message, callback) => {
    if (message.type === 'CAN_COLLECT') { if (++calls === 1) initialPolicy = callback; else callback(policy); }
    else { ingests++; callback({ ok: true, reason: 'queued' }); }
  });
  await c.advance(301); c.location.href = 'https://example.test/new-spa'; c.poll(); await c.advance(5001);
  initialPolicy(policy); await tick(); await c.advance(301);
  assert.equal(calls, 2); assert.equal(ingests, 1);
  assert.equal(c.requests.find(message => message.type === 'INGEST_ITEM').payload.url, c.location.href);
});
test('continuous DOM mutations cannot indefinitely postpone initial capture', async () => {
  let calls = 0;
  const c = contentFixture((_message, callback) => { calls++; callback({ ok: true, enabled: false, allowed: true }); });
  for (let i = 0; i < 11; i++) { c.mutation(); await c.advance(500); }
  assert.ok(calls >= 1);
});
test('Readability extraction clones DOM only once, infers domain channels, and suppresses post-ack mutations', async () => {
  let now = 100000, nextId = 0, clones = 0, mutation;
  const timers = new Map(), requests = [];
  const location = { href: 'https://github.com/org/repo#readme' };
  const cloned = {
    querySelectorAll: () => [],
    querySelector: () => ({ textContent: 'Fallback content before Readability mutates DOM. '.repeat(4) }),
  };
  const document = {
    visibilityState: 'visible', title: 'Repo Guide', documentElement: { lang: 'en' },
    querySelector: () => null, cloneNode: () => { clones++; return cloned; }, addEventListener() {},
  };
  class FakeReadability {
    constructor(doc) {
      // Simulate Readability mutating the passed clone before returning empty article text.
      doc.querySelector = () => null;
    }
    parse() { return { title: '', textContent: '' }; }
  }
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
  vm.runInNewContext(source('content.js'), {
    chrome, location, document, navigator: { language: 'en' }, Date: Clock, URL,
    Readability: FakeReadability,
    window: { addEventListener() {} },
    MutationObserver: class { constructor(cb) { mutation = cb; } observe() {} },
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id), setInterval() {},
  });
  now += 301;
  for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
  await tick();
  assert.equal(clones, 1);
  const ingest = requests.find(r => r.type === 'INGEST_ITEM');
  assert.equal(ingest.payload.channel, 'edu');
  assert.ok(ingest.payload.text.includes('Fallback content'));
  const requestsAfterAck = requests.length;
  mutation();
  now += 5001;
  for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
  await tick();
  assert.equal(requests.length, requestsAfterAck);
  assert.equal(clones, 1);
});
test('content script reports active dwell and scroll depth on visibility hide after acknowledgement', async () => {
  let now = 200000, nextId = 0;
  const timers = new Map(), requests = [], docListeners = {}, winListeners = {};
  const location = { href: 'https://arxiv.org/abs/2604.0001' };
  const cloned = { querySelectorAll: () => [], querySelector: () => ({ textContent: 'Deep reading technical article text. '.repeat(5) }) };
  const document = {
    visibilityState: 'visible', title: 'ArXiv Paper',
    documentElement: { lang: 'en', scrollHeight: 2000 },
    querySelector: () => null, cloneNode: () => cloned,
    addEventListener: (name, fn) => { docListeners[name] = fn; },
  };
  const win = {
    innerHeight: 800, scrollY: 700,
    addEventListener: (name, fn) => { winListeners[name] = fn; },
  };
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
  let intervalFn = null;
  vm.runInNewContext(source('content.js'), {
    chrome, location, document, navigator: { language: 'en' }, Date: Clock, URL,
    window: win,
    MutationObserver: class { observe() {} },
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id),
    setInterval: fn => { intervalFn = fn; },
  });
  now += 301;
  for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
  await tick();
  // User scrolls and reads actively in visible window for 31s -> live heartbeat fires
  win.scrollY = 1000;
  winListeners.scroll();
  now += 31000;
  intervalFn();
  await tick();
  const heartbeatVisits = requests.filter(r => r.type === 'RECORD_VISIT');
  assert.equal(heartbeatVisits.length, 1);
  assert.equal(heartbeatVisits[0].payload.activeDwellMs, 31000);
  assert.equal(heartbeatVisits[0].payload.maxScrollPct, 90);
  // Hiding + pagehide with zero further elapsed dwell does not send duplicate telemetry
  document.visibilityState = 'hidden';
  docListeners.visibilitychange();
  winListeners.pagehide();
  await tick();
  assert.equal(requests.filter(r => r.type === 'RECORD_VISIT').length, 1);
});

test('content script distills clean page nutrition tags and author while rejecting SEO boilerplate', async () => {
  let now = 300000, nextId = 0;
  const timers = new Map(), requests = [];
  const location = { href: 'https://douban.com/review/100200/' };
  const metaNodes = [
    { tagName: 'META', getAttribute: k => (k === 'property' ? 'article:tag' : k === 'content' ? 'IMAX声效' : null) },
    { tagName: 'META', getAttribute: k => (k === 'name' ? 'keywords' : k === 'content' ? '豆瓣,首页,官方,丹尼斯·维伦纽瓦,https://bad.com' : null) },
    { tagName: 'META', getAttribute: k => (k === 'name' ? 'author' : k === 'content' ? '林深' : null) },
  ];
  const cloned = {
    querySelectorAll: selector => selector.includes('article:tag') ? metaNodes : [],
    querySelector: () => ({ textContent: '这是一篇关于科幻电影声场与摄影构图的深度影评长文。'.repeat(6) }),
  };
  const document = {
    visibilityState: 'visible',
    title: '《沙丘2》视听语言与沙漠美学影评【原创】',
    documentElement: { lang: 'zh-CN' },
    querySelector: () => null,
    cloneNode: () => cloned,
    addEventListener() {},
  };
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
  vm.runInNewContext(source('content.js'), {
    chrome, location, document, navigator: { language: 'zh-CN' }, Date: Clock, URL,
    window: { addEventListener() {} },
    MutationObserver: class { observe() {} },
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id), setInterval() {},
  });
  now += 301;
  for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
  await tick();
  const ingest = requests.find(r => r.type === 'INGEST_ITEM');
  assert.equal(ingest.payload.author, '林深');
  assert.deepEqual([...ingest.payload.tags], ['IMAX声效', '沙丘2', '丹尼斯·维伦纽瓦', '影评']);
});

test('content script extracts clean synopsis and creator on video watch pages instead of noisy sidebar chrome', async () => {
  let now = 400000, nextId = 0;
  const timers = new Map(), requests = [];
  const location = { href: 'https://www.bilibili.com/video/BV1xx411c7mD/' };
  const domNodes = [
    { tagName: 'DIV', id: 'v_desc', className: 'basic-desc-info', textContent: '本期用实验演示为什么太空望远镜需要中红外波段制冷。' },
    { tagName: 'A', id: '', className: 'up-name', textContent: '深空观测站' },
  ];
  const cloned = {
    querySelectorAll: selector => selector.includes('#v_desc') ? domNodes : [],
    querySelector: () => ({ textContent: '登录 投币 收藏 转发 弹幕列表 接下来播放 03:41 无关推荐流噪音 '.repeat(10) }),
  };
  const document = {
    visibilityState: 'visible',
    title: '【天文科普】韦伯望远镜是如何看穿星际尘埃的？_哔哩哔哩_bilibili',
    documentElement: { lang: 'zh-CN' },
    querySelector: () => null,
    cloneNode: () => cloned,
    addEventListener() {},
  };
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
  vm.runInNewContext(source('content.js'), {
    chrome, location, document, navigator: { language: 'zh-CN' }, Date: Clock, URL,
    window: { addEventListener() {} },
    MutationObserver: class { observe() {} },
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id), setInterval() {},
  });
  now += 301;
  for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
  await tick();
  const ingest = requests.find(r => r.type === 'INGEST_ITEM');
  assert.ok(ingest, 'video watch page with real metadata and synopsis ingests cleanly without boilerplate padding');
  assert.equal(ingest.payload.title, '【天文科普】韦伯望远镜是如何看穿星际尘埃的？');
  assert.equal(ingest.payload.author, '深空观测站');
  assert.equal(ingest.payload.text.includes('无关推荐流噪音'), false);
  assert.equal(ingest.payload.text.includes('视听节目：'), false);
  assert.equal(ingest.payload.text.includes('已过滤侧栏与弹幕杂音'), false);
  assert.equal(ingest.payload.text.includes('中红外波段制冷'), true);
  assert.deepEqual([...ingest.payload.tags], ['天文科普', '天体物理']);
});

test('content script in feedMode never clones or scrapes DOM text and reports foreground rhythm via RECORD_FEED', async () => {
  let now = 500000, nextId = 0, clonedCount = 0;
  let onVisChange = null, onScroll = null;
  const timers = new Map(), requests = [];
  const location = { href: 'https://www.weibo.com/' };
  const win = {
    scrollY: 0,
    innerHeight: 900,
    addEventListener: (ev, fn) => { if (ev === 'scroll') onScroll = fn; },
  };
  const document = {
    visibilityState: 'visible',
    title: '微博 – 随时随地发现新鲜事',
    documentElement: { lang: 'zh-CN', scrollHeight: 5000 },
    querySelector: () => { throw new Error('must not inspect DOM in feedMode'); },
    cloneNode: () => { clonedCount++; throw new Error('must not clone DOM in feedMode'); },
    addEventListener: (ev, fn) => { if (ev === 'visibilitychange') onVisChange = fn; },
  };
  const chrome = {
    runtime: {
      id: 'id',
      onMessage: { addListener() {} },
      sendMessage: (msg, cb) => {
        requests.push(msg);
        cb(msg.type === 'CAN_COLLECT'
          ? { ok: true, enabled: true, allowed: false, feedMode: true, minTextLength: 80 }
          : { ok: true, reason: 'recorded' });
      },
    },
  };
  class Clock extends Date { static now() { return now; } }
  vm.runInNewContext(source('content.js'), {
    chrome, location, document, navigator: { language: 'zh-CN' }, Date: Clock, URL,
    window: win,
    MutationObserver: class { observe() {} },
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id), setInterval() {},
  });
  now += 301;
  for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
  await tick();

  // Simulate 2 vertical scroll bursts + 45s foreground browsing, then hide tab
  win.scrollY = 520; onScroll();
  win.scrollY = 1100; onScroll();
  now += 45000;
  document.visibilityState = 'hidden';
  onVisChange();
  await tick();

  assert.equal(clonedCount, 0);
  assert.equal(requests.some(r => r.type === 'INGEST_ITEM'), false);
  const feedMsg = requests.find(r => r.type === 'RECORD_FEED');
  assert.ok(feedMsg);
  assert.equal(feedMsg.payload.channel, 'soc');
  assert.equal(feedMsg.payload.activeDwellMs, 45000);
  assert.equal(feedMsg.payload.scrollBursts, 2);
});

test('content script skips sensitive inputs inside open Shadow DOM and avoids /watchlater false positive', async () => {
  let now = 600000, nextId = 0;
  const timers = new Map(), requests = [];
  const shadowRoot = {
    querySelector: sel => sel.includes('one-time-code') ? {} : null,
    querySelectorAll: () => [],
  };
  const location = { href: 'https://www.youtube.com/watchlater' };
  const cloned = {
    querySelectorAll: () => [],
    querySelector: () => ({ textContent: 'Regular YouTube playlist text content. '.repeat(6) }),
  };
  const document = {
    visibilityState: 'visible',
    title: 'Watch Later',
    documentElement: { lang: 'en' },
    querySelector: () => null,
    querySelectorAll: () => [{ shadowRoot }],
    cloneNode: () => cloned,
    addEventListener() {},
  };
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
  vm.runInNewContext(source('content.js'), {
    chrome, location, document, navigator: { language: 'en' }, Date: Clock, URL,
    window: { addEventListener() {} },
    MutationObserver: class { observe() {} },
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id), setInterval() {},
  });
  now += 301;
  for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
  await tick();
  assert.equal(requests.some(r => r.type === 'INGEST_ITEM'), false);
});

test('content script uses closed Shadow DOM without innerHTML and sends snooze message cleanly', async () => {
  let now = 700000, nextId = 0, closedRoot = null, innerHtmlTouched = false;
  const timers = new Map(), requests = [];
  function makeEl(tag) {
    const el = {
      tagName: tag.toUpperCase(),
      id: '', className: '', textContent: '', type: '',
      attrs: {}, children: [], listeners: {}, removed: false,
      setAttribute(k, v) { this.attrs[k] = v; },
      appendChild(child) { this.children.push(child); return child; },
      addEventListener(ev, fn) { this.listeners[ev] = fn; },
      remove() { this.removed = true; },
      attachShadow(opts) {
        assert.equal(opts.mode, 'closed');
        closedRoot = {
          children: [],
          appendChild(child) { this.children.push(child); return child; },
        };
        Object.defineProperty(closedRoot, 'innerHTML', {
          set() { innerHtmlTouched = true; throw new Error('innerHTML forbidden'); },
          get() { return ''; },
        });
        return closedRoot;
      },
    };
    Object.defineProperty(el, 'innerHTML', {
      set() { innerHtmlTouched = true; throw new Error('innerHTML forbidden'); },
      get() { return ''; },
    });
    return el;
  }
  const docEl = { lang: 'zh-CN', children: [], appendChild(c) { this.children.push(c); } };
  const location = { href: 'https://www.bilibili.com/video/BV1xx411c7mD/' };
  const domNodes = [
    { tagName: 'DIV', id: 'v_desc', className: 'basic-desc-info', textContent: '深度天文科普视频简介内容足够长以通过最小字数限制校验。'.repeat(2) },
  ];
  const cloned = {
    querySelectorAll: selector => selector.includes('#v_desc') ? domNodes : [],
    querySelector: () => ({ textContent: 'ignored sidebar noise' }),
  };
  const document = {
    visibilityState: 'visible', title: '韦伯望远镜深度天文科普解析',
    documentElement: docEl,
    querySelector: () => null,
    cloneNode: () => cloned,
    createElement: makeEl,
    addEventListener() {},
  };
  const chrome = {
    runtime: {
      id: 'id',
      onMessage: { addListener() {} },
      sendMessage: (msg, cb) => {
        requests.push(msg);
        if (msg.type === 'CAN_COLLECT') cb({ ok: true, enabled: true, allowed: true, minTextLength: 40 });
        else if (msg.type === 'INGEST_ITEM') cb({ ok: true, reason: 'queued' });
        else if (msg.type === 'CHECK_AMBIENT_NUDGE') cb({ ok: true, show: true, kind: 'rapid_switch', mode: 'deep_work', count: 3, threshold: 3 });
        else cb({ ok: true });
      },
    },
  };
  class Clock extends Date { static now() { return now; } }
  vm.runInNewContext(source('content.js'), {
    chrome, location, document, navigator: { language: 'zh-CN' }, Date: Clock, URL,
    HTMLElement: function FakeHTMLElement() {},
    window: { addEventListener() {} },
    MutationObserver: class { observe() {} },
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id), setInterval() {},
  });
  now += 301;
  for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
  await tick(); await tick();
  assert.equal(innerHtmlTouched, false);
  assert.ok(closedRoot);
  const host = docEl.children[0];
  assert.equal(host.id, 'idm-ambient-focus-host');
  assert.equal(host.attrs['data-idm-capsule'], 'rapid_switch');
  assert.equal(host.attrs['data-idm-mode'], 'deep_work');
  const island = closedRoot.children.find(c => c.className === 'island');
  const msgEl = island.children.find(c => c.className === 'msg');
  assert.equal(msgEl.textContent, '近 10 分钟快速切过 3 页，慢下来挑一篇细读吧');
  assert.equal(msgEl.textContent.includes('提醒 ·'), false, 'capsule copy must omit preachy prefix');
  const snoozeBtn = island.children.find(c => c.id === 'idm-nudge-snooze');
  snoozeBtn.listeners.click();
  assert.equal(host.removed, true);
  const snoozeMsg = requests.find(r => r.type === 'SNOOZE_AMBIENT_NUDGE');
  assert.deepEqual(structuredClone(snoozeMsg?.payload), { minutes: 25 });
});

test('content script tears down observers, intervals, and listeners when runtime id disappears', async () => {
  let disconnected = false, intervalCleared = false, removedDoc = false, removedWin = 0;
  let intervalFn = null;
  const chrome = {
    runtime: {
      id: 'id',
      onMessage: { addListener() {}, removeListener() {} },
      sendMessage: (_msg, cb) => cb({ ok: true, enabled: false, allowed: true }),
    },
  };
  const document = {
    visibilityState: 'visible', title: 'T', documentElement: { lang: 'en' },
    querySelector: () => null, cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => null }),
    addEventListener() {},
    removeEventListener() { removedDoc = true; },
  };
  vm.runInNewContext(source('content.js'), {
    chrome, location: { href: 'https://example.test/x' }, document, navigator: { language: 'en' },
    window: { addEventListener() {}, removeEventListener() { removedWin++; } },
    MutationObserver: class { observe() {} disconnect() { disconnected = true; } },
    setTimeout: () => 1, clearTimeout() {},
    setInterval: fn => { intervalFn = fn; return 77; },
    clearInterval: id => { if (id === 77) intervalCleared = true; },
  });
  delete chrome.runtime.id;
  intervalFn();
  assert.equal(disconnected, true);
  assert.equal(intervalCleared, true);
  assert.equal(removedDoc, true);
  assert.ok(removedWin >= 4);
});

test('shadow DOM ambient capsule CSS includes focus-visible, forced-colors, reduced-transparency, and reduced-motion rules', () => {
  const code = source('content.js');
  assert.ok(code.includes('.btn:focus-visible'), 'missing :focus-visible style');
  assert.ok(code.includes('@media (forced-colors: active)'), 'missing forced-colors media query');
  assert.ok(code.includes('@media (prefers-reduced-transparency: reduce)'), 'missing prefers-reduced-transparency media query');
  assert.ok(code.includes('@media (prefers-reduced-motion: reduce)'), 'missing prefers-reduced-motion media query');
});

test('background worker enforces bounded last-5 per-tab URL LRU on RECORD_VISIT and RECORD_FEED', async () => {
  let listener, onRemovedListener;
  const stored = {}, sessionStored = {};
  let tabUrl = 'https://example.test/page-0';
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
        get: async keys => structuredClone(Object.fromEntries(keys.map(k => [k, stored[k]]))),
        set: async val => Object.assign(stored, structuredClone(val)),
        remove: async keys => keys.forEach(k => delete stored[k]),
        setAccessLevel: async () => {},
      },
      session: {
        get: async keys => structuredClone(Object.fromEntries(keys.map(k => [k, sessionStored[k]]))),
        set: async val => Object.assign(sessionStored, structuredClone(val)),
        remove: async keys => keys.forEach(k => delete sessionStored[k]),
        setAccessLevel: async () => {},
      },
    },
    tabs: {
      get: async () => ({ url: tabUrl, incognito: false }),
      query: async () => [],
      sendMessage: async () => {},
      onRemoved: { addListener: fn => { onRemovedListener = fn; } },
    },
  };
  const mockFetch = async () => ({ ok: true, status: 200, text: async () => JSON.stringify({ recorded: 1 }) });
  vm.runInNewContext(source('background.js'), { chrome, IDMCollector: core, importScripts() {}, fetch: mockFetch, URL });
  const send = (message, sender) => new Promise(resolve => listener(message, sender, resolve));
  const popup = { id: 'id', url: chrome.runtime.getURL('popup.html') };
  const content = { id: 'id', tab: { id: 42, incognito: false }, frameId: 0, url: tabUrl };
  await send({ type: 'UPDATE_SETTINGS', payload: { enabled: true, apiToken: 't'.repeat(43) } }, popup);

  // Seed page-0 and feed page into tab 42 LRU
  assert.equal((await send({ type: 'CAN_COLLECT' }, content)).ok, true);
  tabUrl = 'https://www.zhihu.com/hot';
  assert.equal((await send({ type: 'CAN_COLLECT' }, content)).ok, true);

  // Simulate post-navigation pagehide flush while tab.url is about:blank
  tabUrl = 'about:blank';
  const okVisit = await send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://example.test/page-0', visitedAt: 1000, activeDwellMs: 5000, maxScrollPct: 50 },
  }, content);
  assert.equal(okVisit.ok, true, 'recent URL in LRU must be allowed for post-navigation RECORD_VISIT');
  const okFeed = await send({
    type: 'RECORD_FEED',
    payload: { url: 'https://www.zhihu.com/hot', channel: 'soc', startedAt: 2000, activeDwellMs: 5000, scrollBursts: 2 },
  }, content);
  assert.equal(okFeed.ok, true, 'recent feed URL in LRU must be allowed for post-navigation RECORD_FEED');

  // Arbitrary spoofed URL never visited in this tab is denied
  const spoofVisit = await send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://evil.example/spoof', visitedAt: 3000, activeDwellMs: 5000 },
  }, content);
  assert.equal(spoofVisit.reason, 'invalid_url');
  const spoofFeed = await send({
    type: 'RECORD_FEED',
    payload: { url: 'https://www.weibo.com/', channel: 'soc', startedAt: 4000, activeDwellMs: 5000, scrollBursts: 1 },
  }, content);
  assert.equal(spoofFeed.reason, 'invalid_url');

  // Visit 5 more distinct URLs so page-0 and zhihu/hot are evicted from bounded last-5 LRU
  for (let i = 1; i <= 5; i++) {
    tabUrl = `https://example.test/page-${i}`;
    assert.equal((await send({ type: 'CAN_COLLECT' }, content)).ok, true);
  }
  const evictedVisit = await send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://example.test/page-0', visitedAt: 5000, activeDwellMs: 5000 },
  }, content);
  assert.equal(evictedVisit.reason, 'invalid_url', 'evicted URL beyond LRU size 5 must be rejected');
  const evictedFeed = await send({
    type: 'RECORD_FEED',
    payload: { url: 'https://www.zhihu.com/hot', channel: 'soc', startedAt: 6000, activeDwellMs: 5000, scrollBursts: 1 },
  }, content);
  assert.equal(evictedFeed.reason, 'invalid_url', 'evicted feed URL beyond LRU size 5 must be rejected');

  // Closing tab clears its LRU
  onRemovedListener(42);
  tabUrl = 'about:blank';
  const afterClose = await send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://example.test/page-5', visitedAt: 7000, activeDwellMs: 5000 },
  }, content);
  assert.equal(afterClose.reason, 'invalid_url', 'closed tab LRU must be cleared');
});

test('background worker clears tabUrlHistory when disabled and ignores navigations until re-enabled', async () => {
  let listener, onUpdatedListener;
  const stored = {}, sessionStored = {};
  let tabUrl = 'https://example.test/before-disable';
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
        get: async keys => structuredClone(Object.fromEntries(keys.map(k => [k, stored[k]]))),
        set: async val => Object.assign(stored, structuredClone(val)),
        remove: async keys => keys.forEach(k => delete stored[k]),
        setAccessLevel: async () => {},
      },
      session: {
        get: async keys => structuredClone(Object.fromEntries(keys.map(k => [k, sessionStored[k]]))),
        set: async val => Object.assign(sessionStored, structuredClone(val)),
        remove: async keys => keys.forEach(k => delete sessionStored[k]),
        setAccessLevel: async () => {},
      },
    },
    tabs: {
      get: async () => ({ url: tabUrl, incognito: false }),
      query: async () => [],
      sendMessage: async () => {},
      onUpdated: { addListener: fn => { onUpdatedListener = fn; } },
      onRemoved: { addListener() {} },
    },
  };
  const mockFetch = async () => ({ ok: true, status: 200, text: async () => JSON.stringify({ recorded: 1 }) });
  vm.runInNewContext(source('background.js'), { chrome, IDMCollector: core, importScripts() {}, fetch: mockFetch, URL });
  const send = (message, sender) => new Promise(resolve => listener(message, sender, resolve));
  const popup = { id: 'id', url: chrome.runtime.getURL('popup.html') };
  const content = { id: 'id', tab: { id: 7, incognito: false }, frameId: 0, url: tabUrl };

  await send({ type: 'UPDATE_SETTINGS', payload: { enabled: true, apiToken: 't'.repeat(43) } }, popup);
  assert.equal((await send({ type: 'CAN_COLLECT' }, content)).ok, true);

  // Disable collection: in-memory tabUrlHistory must be wiped immediately.
  assert.equal((await send({ type: 'UPDATE_SETTINGS', payload: { enabled: false } }, popup)).ok, true);
  onUpdatedListener(7, { url: 'https://example.test/while-disabled' }, { incognito: false });
  tabUrl = 'https://example.test/while-disabled-msg';
  assert.equal((await send({ type: 'CAN_COLLECT' }, content)).enabled, false);
  const disabledVisit = await send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://example.test/before-disable', visitedAt: 1000, activeDwellMs: 5000 },
  }, content);
  assert.equal(disabledVisit.reason, 'disabled');

  // After re-enabling, neither the pre-disable URL nor URLs seen while disabled may remain in history.
  await send({ type: 'UPDATE_SETTINGS', payload: { enabled: true } }, popup);
  tabUrl = 'about:blank';
  for (const staleUrl of [
    'https://example.test/before-disable',
    'https://example.test/while-disabled',
    'https://example.test/while-disabled-msg',
  ]) {
    const res = await send({
      type: 'RECORD_VISIT',
      payload: { url: staleUrl, visitedAt: 2000, activeDwellMs: 5000 },
    }, content);
    assert.equal(res.reason, 'invalid_url', `URL ${staleUrl} must not survive disabled mode in tabUrlHistory`);
  }
});

test('popup openStudioBtn enforces strict loopback origins and detectActiveTab isolates [::]', async () => {
  const createdUrls = [], openedUrls = [];
  const elements = new Map();
  const makeEl = id => {
    const el = {
      id, value: '', textContent: '', hidden: false, disabled: false, checked: false,
      className: '', placeholder: '', open: false, attrs: {}, listeners: {}, dataset: {}, tabIndex: 0,
      classList: {
        toggle() {},
        contains() { return false; },
      },
      setAttribute(k, v) { this.attrs[k] = v; },
      removeAttribute(k) { delete this.attrs[k]; },
      addEventListener(ev, fn) { this.listeners[ev] = fn; },
    };
    elements.set(id, el);
    return el;
  };
  for (const id of [
    'openStudioBtn', 'toggleBtn', 'toggleSiteBlockBtn', 'smartFilter', 'ambientNudge', 'saveBtn',
    'disconnectBtn', 'pairBtn', 'flushBtn', 'retryBtn', 'clearBtn', 'dietModeBar', 'endpoint',
    'apiToken', 'flushIntervalMinutes', 'minTextLength', 'blockedDomains', 'result', 'pairHint',
    'activeSiteHost', 'activeSiteBadge', 'activeSiteDesc', 'optInBanner', 'statusOrb', 'pairBadge',
    'ackCount', 'queueSize', 'blockedCount', 'lastError', 'queueState', 'dietModeHint', 'settingsDetails',
  ]) makeEl(id);

  let activeTabUrl = 'http://[::]:8000/secret';
  let useTabsCreate = true;
  const chrome = {
    runtime: {
      lastError: null,
      sendMessage(msg, cb) {
        if (msg.type === 'GET_SETTINGS') {
          cb({ ok: true, settings: { ...core.DEFAULT_SETTINGS, endpoint: 'http://127.0.0.1:9100/collect', hasApiToken: false } });
        } else if (msg.type === 'GET_STATUS') {
          cb({
            ok: true, enabled: false, paired: false, queueSize: 0, visitQueueSize: 0, feedQueueSize: 0,
            blockedCount: 0, syncing: false, stats: { acknowledged: 0, lastError: null },
            localDietMode: 'sync', serverDietMode: null,
          });
        } else if (msg.type === 'PAIRING_STATUS') {
          cb({ ok: true, pending: false, verificationCode: null });
        } else cb({ ok: true });
      },
    },
    tabs: {
      query: async () => [{ id: 1, url: activeTabUrl }],
      getCurrent: async () => null,
      get create() {
        return useTabsCreate ? (async opts => { createdUrls.push(opts.url); }) : undefined;
      },
    },
  };
  const window = {
    confirm: () => true,
    open: (url, target, features) => openedUrls.push({ url, target, features }),
    addEventListener() {},
  };
  const document = {
    getElementById: id => elements.get(id) || null,
    querySelectorAll: () => [],
    activeElement: null,
  };
  vm.runInNewContext(source('popup.js'), {
    chrome, window, document, IDMCollector: core, URL, structuredClone,
    setInterval: () => 1, clearInterval() {}, Date,
  });
  await tick(); await tick();

  // IPv6 unspecified address [::] must be treated as loopback/isolated
  assert.equal(elements.get('activeSiteBadge').textContent, '天然隔离');
  assert.equal(elements.get('toggleSiteBlockBtn').hidden, true);
  assert.ok(elements.get('activeSiteHost').textContent.includes('::'));

  const clickStudio = () => elements.get('openStudioBtn').listeners.click();
  elements.get('endpoint').value = 'https://localhost:8443/collect';
  await clickStudio();
  elements.get('endpoint').value = 'http://[::1]:8123/collect';
  await clickStudio();
  for (const untrusted of [
    'https://evil.example/collect',
    'javascript:alert(1)',
    'http://0.0.0.0:8000/collect',
    'http://[::]:8000/collect',
    'http://127.0.0.2:8000/collect',
    'http://user:pass@127.0.0.1:8000/collect',
    'http://127.0.0.1:8000/other',
  ]) {
    elements.get('endpoint').value = untrusted;
    await clickStudio();
  }
  assert.deepEqual(createdUrls, [
    'https://localhost:8443/',
    'http://[::1]:8123/',
    'http://127.0.0.1:9100/',
    'http://127.0.0.1:9100/',
    'http://127.0.0.1:9100/',
    'http://127.0.0.1:9100/',
    'http://127.0.0.1:9100/',
    'http://127.0.0.1:9100/',
    'http://127.0.0.1:9100/',
  ]);

  // Verify window.open fallback also refuses untrusted endpoint and passes noopener,noreferrer
  useTabsCreate = false;
  elements.get('endpoint').value = 'https://attacker.test/collect';
  await clickStudio();
  assert.deepEqual(openedUrls, [{ url: 'http://127.0.0.1:9100/', target: '_blank', features: 'noopener,noreferrer' }]);
});

test('privacy.html and PRIVACY.md stay aligned on storage areas, keys, LRU, smartFilter fallback, tag limits, and CLEAR_QUEUE', () => {
  const html = source('privacy.html');
  const md = source('PRIVACY.md');
  const enSection = md.slice(md.indexOf('## English'), md.indexOf('## 中文说明'));
  const zhSection = md.slice(md.indexOf('## 中文说明'));

  assert.equal(/<script\b/i.test(html), false, 'privacy.html must contain zero script tags');
  assert.equal(/<(?:link[^>]+href|img[^>]+src)=["']https?:/i.test(html), false, 'privacy.html must contain zero external assets');

  const requiredShared = [
    '/collect', '/collect/visit', '/collect/feed', '/diet/pulse', '/pair/request', '/pair/claim',
    'chrome.storage.local', 'chrome.storage.session', 'TRUSTED_CONTEXTS',
    'idm_state_v1', 'idm_session_state_v1', 'idm_pending_pairing_v1', 'idm_pending_grant_intent_v1',
    'idm_tab_url_history_v1',
    'tabUrlHistory', '100', '5', 'smartFilter', 'CLEAR_QUEUE', 'recentVisits', '4', '10', '[::]',
    'cc-number', '*.local',
  ];
  for (const token of requiredShared) {
    assert.ok(html.includes(token), `privacy.html missing ${token}`);
    assert.ok(enSection.includes(token), `PRIVACY.md English missing ${token}`);
    assert.ok(zhSection.includes(token), `PRIVACY.md Chinese missing ${token}`);
  }
  assert.ok(html.includes('撤销权限'), 'privacy.html must mention 撤销权限');
  assert.ok(zhSection.includes('撤销权限'), 'PRIVACY.md Chinese must mention 撤销权限');

  const popupCss = source('popup.css');
  const forcedColorsCss = popupCss.slice(popupCss.indexOf('@media (forced-colors: active)'));
  assert.ok(forcedColorsCss.includes('.perm-row'), 'popup.css forced-colors must style .perm-row');
  assert.ok(
    forcedColorsCss.includes('.site-actions .site-action-btn:last-child'),
    'popup.css forced-colors must match .site-actions .site-action-btn:last-child specificity',
  );
});

test('P1-8: settingsEpoch prevents stale read from resurrecting collectionEnabled, clears alarm, guards isContent tab.id, and filters onUpdated', async () => {
  let listener, onUpdatedListener;
  const stored = {}, sessionStored = {}, alarmOps = [];
  let tabUrl = 'https://example.test/start';
  let holdNextRead = false, releaseHeldRead = null, heldReadStarted = null;
  const chrome = {
    runtime: {
      id: 'id',
      getURL: name => `chrome-extension://id/${name}`,
      getManifest: () => ({ version: 'test' }),
      onMessage: { addListener: fn => { listener = fn; } },
      onInstalled: { addListener() {} },
      onStartup: { addListener() {} },
    },
    alarms: {
      get: async () => null,
      create: async (name, info) => { alarmOps.push({ op: 'create', name, info }); },
      clear: async name => { alarmOps.push({ op: 'clear', name }); return true; },
      onAlarm: { addListener() {} },
    },
    storage: {
      local: {
        get: async keys => {
          const snap = structuredClone(Object.fromEntries(keys.map(k => [k, stored[k]])));
          if (holdNextRead && keys.includes(core.STATE_KEY)) {
            holdNextRead = false;
            if (heldReadStarted) heldReadStarted();
            await new Promise(resolve => { releaseHeldRead = resolve; });
          }
          return snap;
        },
        set: async val => Object.assign(stored, structuredClone(val)),
        remove: async keys => keys.forEach(k => delete stored[k]),
        setAccessLevel: async () => {},
      },
      session: {
        get: async keys => structuredClone(Object.fromEntries(keys.map(k => [k, sessionStored[k]]))),
        set: async val => Object.assign(sessionStored, structuredClone(val)),
        remove: async keys => keys.forEach(k => delete sessionStored[k]),
        setAccessLevel: async () => {},
      },
    },
    tabs: {
      get: async () => ({ url: tabUrl, incognito: false }),
      query: async () => [],
      sendMessage: async () => {},
      onUpdated: { addListener: fn => { onUpdatedListener = fn; } },
      onRemoved: { addListener() {} },
    },
  };
  const mockFetch = async () => ({ ok: true, status: 200, text: async () => JSON.stringify({ recorded: 1 }) });
  vm.runInNewContext(source('background.js'), { chrome, IDMCollector: core, importScripts() {}, fetch: mockFetch, URL });
  const send = (message, sender) => new Promise(resolve => listener(message, sender, resolve));
  const popup = { id: 'id', url: chrome.runtime.getURL('popup.html') };
  const content = { id: 'id', tab: { id: 9, incognito: false }, frameId: 0, url: tabUrl };

  // Invalid sender.tab.id values must be rejected by isContent
  for (const badTab of [{ id: -1, incognito: false }, { id: 1.5, incognito: false }, { id: '9', incognito: false }, { incognito: false }]) {
    assert.equal((await send({ type: 'CAN_COLLECT' }, { ...content, tab: badTab })).reason, 'unauthorized');
  }

  // Initial disabled boot must clear alarm rather than creating one
  await send({ type: 'GET_STATUS' }, popup);
  assert.ok(alarmOps.some(op => op.op === 'clear' && op.name === 'idm_flush_alarm'));
  assert.equal(alarmOps.some(op => op.op === 'create'), false);

  // Enable with a blocked domain -> creates alarm
  alarmOps.length = 0;
  await send({ type: 'UPDATE_SETTINGS', payload: { enabled: true, apiToken: 't'.repeat(43), blockedDomains: ['blocked.example'] } }, popup);
  assert.equal(alarmOps.filter(op => op.op === 'create' && op.name === 'idm_flush_alarm').length, 1);

  // onUpdated ignores non-http(s) URLs and blocked domains even when enabled
  onUpdatedListener(9, { url: 'chrome://settings' }, { incognito: false });
  onUpdatedListener(9, { url: 'file:///tmp/secret.html' }, { incognito: false });
  onUpdatedListener(9, { url: 'https://sub.blocked.example/private' }, { incognito: false });

  // Start a CAN_COLLECT whose collector.settings() read captures enabled:true, then hold it.
  // collector serializes operations, so trigger UPDATE_SETTINGS directly once the read snapshot is captured!
  const readStarted = new Promise(resolve => { heldReadStarted = resolve; });
  holdNextRead = true;
  const staleCanCollect = send({ type: 'CAN_COLLECT' }, content);
  await readStarted;

  // Pause happens via storage mutation? Wait: serial chains updateSettings after load, so pause via
  // a second UPDATE_SETTINGS queued right after releasing? Wait: simulate background.js race directly
  // by making storage.get return the stale snapshot while pause finishes on the same event loop.
  // Even better: release the held read inside a separate macrotask ONLY after UPDATE_SETTINGS cannot wait —
  // collector serializes load() calls, so we verify that holding collector.settings() after load() resolves
  // (via a delayed settings wrapper) cannot resurrect collectionEnabled!
  releaseHeldRead();
  await staleCanCollect;

  // Test true background.js stale-read race using a custom delayed collector.settings()
  let raceListener, raceOnUpdated;
  let storedEnabled = true, releaseSettingsRead = null;
  let settingsReadCount = 0;
  const raceAlarmOps = [];
  const raceChrome = {
    runtime: {
      id: 'id',
      getURL: name => `chrome-extension://id/${name}`,
      getManifest: () => ({ version: 'test' }),
      onMessage: { addListener: fn => { raceListener = fn; } },
      onInstalled: { addListener() {} },
      onStartup: { addListener() {} },
    },
    alarms: {
      get: async () => null,
      create: async (name, info) => { raceAlarmOps.push({ op: 'create', name, info }); },
      clear: async name => { raceAlarmOps.push({ op: 'clear', name }); return true; },
      onAlarm: { addListener() {} },
    },
    storage: {
      local: { setAccessLevel: async () => {} },
      session: { setAccessLevel: async () => {} },
    },
    tabs: {
      get: async () => ({ url: 'https://example.test/race', incognito: false }),
      query: async () => [],
      sendMessage: async () => {},
      onUpdated: { addListener: fn => { raceOnUpdated = fn; } },
      onRemoved: { addListener() {} },
    },
  };
  const raceCollector = {
    initialize: async () => {},
    settings: async () => {
      settingsReadCount++;
      const snap = { ...core.DEFAULT_SETTINGS, enabled: storedEnabled, apiToken: 't'.repeat(43) };
      if (settingsReadCount === 2) {
        await new Promise(resolve => { releaseSettingsRead = resolve; });
      }
      return snap;
    },
    updateSettings: async patch => {
      storedEnabled = patch.enabled;
      return { ...core.DEFAULT_SETTINGS, enabled: storedEnabled, apiToken: 't'.repeat(43) };
    },
    recordVisit: async () => ({ ok: true }),
    recordFeedSession: async () => ({ ok: true }),
    status: async () => ({}),
    flush: async () => ({ ok: true }),
    retryBlocked: async () => {},
    clear: async () => ({ ok: true }),
    pairingStatus: () => ({ pending: false, verificationCode: null }),
    requestPairing: async () => ({ ok: true }),
    pollPairing: async () => ({ ok: true, status: 'pending' }),
    enqueue: async () => ({ ok: true, reason: 'queued' }),
    evaluateNudge: async () => ({ ok: true, show: false }),
    snoozeNudge: () => ({ ok: true, snoozedUntil: 999999 }),
  };
  vm.runInNewContext(source('background.js'), {
    chrome: raceChrome,
    IDMCollector: { ...core, createCollector: () => raceCollector },
    importScripts() {},
    fetch: mockFetch,
    URL,
  });
  const raceSend = (message, sender) => new Promise(resolve => raceListener(message, sender, resolve));
  await raceSend({ type: 'GET_STATUS' }, popup); // settingsReadCount === 1 (initialize -> enabled: true)
  const inFlight = raceSend({ type: 'CAN_COLLECT' }, { id: 'id', tab: { id: 12, incognito: false }, frameId: 0, url: 'https://example.test/race' });
  await tick(); await tick();
  assert.equal(typeof releaseSettingsRead, 'function', 'stale CAN_COLLECT read must be paused before returning');
  raceAlarmOps.length = 0;

  // Pause finishes while stale CAN_COLLECT read is still in flight
  const pauseRes = await raceSend({ type: 'UPDATE_SETTINGS', payload: { enabled: false } }, popup);
  assert.equal(pauseRes.settings.enabled, false);
  assert.ok(raceAlarmOps.some(op => op.op === 'clear' && op.name === 'idm_flush_alarm'));
  assert.equal(raceAlarmOps.some(op => op.op === 'create'), false);

  // Release the stale enabled:true read snapshot -> must NOT resurrect collectionEnabled or store URL
  releaseSettingsRead();
  const staleRes = await inFlight;
  assert.equal(staleRes.enabled, false);
  assert.equal(staleRes.feedMode, false);

  // Verify collectionEnabled remained false: onUpdated ignores URLs until re-enabled
  raceOnUpdated(12, { url: 'https://example.test/should-not-record' }, { incognito: false });
  await raceSend({ type: 'UPDATE_SETTINGS', payload: { enabled: true } }, popup);
  raceChrome.tabs.get = async () => ({ url: 'about:blank', incognito: false });
  for (const staleUrl of ['https://example.test/race', 'https://example.test/should-not-record']) {
    const visitRes = await raceSend({
      type: 'RECORD_VISIT',
      payload: { url: staleUrl, visitedAt: 1000, activeDwellMs: 5000 },
    }, { id: 'id', tab: { id: 12, incognito: false }, frameId: 0, url: 'https://example.test/race' });
    assert.equal(visitRes.reason, 'invalid_url', `${staleUrl} must not be accepted after stale read race`);
  }

  // Also check blocked domain was not cached on the first worker instance
  await send({ type: 'UPDATE_SETTINGS', payload: { enabled: false } }, popup);
  assert.equal(alarmOps.some(op => op.op === 'clear' && op.name === 'idm_flush_alarm'), true);
});

test('P1-10: CHECK_AMBIENT_NUDGE and SNOOZE_AMBIENT_NUDGE enforce enabled, ambientNudge, and URL filter before calling collector', async () => {
  let listener, fetchCalls = 0;
  const stored = {}, sessionStored = {};
  let tabUrl = 'https://example.test/article';
  const chrome = {
    runtime: {
      id: 'id',
      getURL: name => `chrome-extension://id/${name}`,
      getManifest: () => ({ version: 'test' }),
      onMessage: { addListener: fn => { listener = fn; } },
      onInstalled: { addListener() {} },
      onStartup: { addListener() {} },
    },
    alarms: { get: async () => null, create: async () => {}, clear: async () => true, onAlarm: { addListener() {} } },
    storage: {
      local: {
        get: async keys => structuredClone(Object.fromEntries(keys.map(k => [k, stored[k]]))),
        set: async val => Object.assign(stored, structuredClone(val)),
        remove: async keys => keys.forEach(k => delete stored[k]),
        setAccessLevel: async () => {},
      },
      session: {
        get: async keys => structuredClone(Object.fromEntries(keys.map(k => [k, sessionStored[k]]))),
        set: async val => Object.assign(sessionStored, structuredClone(val)),
        remove: async keys => keys.forEach(k => delete sessionStored[k]),
        setAccessLevel: async () => {},
      },
    },
    tabs: {
      get: async () => ({ url: tabUrl, incognito: false }),
      query: async () => [],
      sendMessage: async () => {},
      onUpdated: { addListener() {} },
      onRemoved: { addListener() {} },
    },
  };
  const mockFetch = async () => {
    fetchCalls++;
    return { ok: true, status: 200, text: async () => JSON.stringify({ mode: 'deep_work', targets: { restricted_channels: ['ent'] } }) };
  };
  vm.runInNewContext(source('background.js'), { chrome, IDMCollector: core, importScripts() {}, fetch: mockFetch, URL });
  const send = (message, sender) => new Promise(resolve => listener(message, sender, resolve));
  const popup = { id: 'id', url: chrome.runtime.getURL('popup.html') };
  const content = { id: 'id', tab: { id: 3, incognito: false }, frameId: 0, url: tabUrl };

  // Disabled: both rejected without fetching /diet/pulse
  await send({ type: 'UPDATE_SETTINGS', payload: { enabled: false, ambientNudge: true, apiToken: 't'.repeat(43) } }, popup);
  assert.equal((await send({ type: 'CHECK_AMBIENT_NUDGE', payload: { channel: 'ent' } }, content)).reason, 'disabled');
  assert.equal((await send({ type: 'SNOOZE_AMBIENT_NUDGE', payload: { minutes: 25 } }, content)).reason, 'disabled');
  assert.equal(fetchCalls, 0);

  // ambientNudge disabled: both rejected without fetching /diet/pulse
  await send({ type: 'UPDATE_SETTINGS', payload: { enabled: true, ambientNudge: false, blockedDomains: ['bank.example'] } }, popup);
  assert.equal((await send({ type: 'CHECK_AMBIENT_NUDGE', payload: { channel: 'ent' } }, content)).reason, 'filtered');
  assert.equal((await send({ type: 'SNOOZE_AMBIENT_NUDGE', payload: { minutes: 25 } }, content)).reason, 'filtered');
  assert.equal(fetchCalls, 0);

  // Blocked domain and search noise URL: both rejected without fetching /diet/pulse
  await send({ type: 'UPDATE_SETTINGS', payload: { enabled: true, ambientNudge: true, blockedDomains: ['bank.example'] } }, popup);
  for (const disallowedUrl of ['https://bank.example/account', 'https://www.google.com/search?q=private']) {
    tabUrl = disallowedUrl;
    assert.equal((await send({ type: 'CHECK_AMBIENT_NUDGE', payload: { channel: 'ent' } }, content)).reason, 'filtered');
    assert.equal((await send({ type: 'SNOOZE_AMBIENT_NUDGE', payload: { minutes: 25 } }, content)).reason, 'filtered');
  }
  assert.equal(fetchCalls, 0);

  // Allowed portal feed URL: permitted
  tabUrl = 'https://www.zhihu.com/hot';
  const feedCheck = await send({ type: 'CHECK_AMBIENT_NUDGE', payload: { channel: 'soc', feedMode: true, activeDwellMs: 180000, scrollBursts: 14 } }, content);
  assert.equal(feedCheck.ok, true);
  assert.equal(feedCheck.show, true);
  assert.equal(feedCheck.kind, 'feed_snacking');
  assert.equal(fetchCalls, 1);

  // Allowed article URL: permitted and snooze works
  tabUrl = 'https://example.test/article';
  const snoozeRes = await send({ type: 'SNOOZE_AMBIENT_NUDGE', payload: { minutes: 15 } }, content);
  assert.equal(snoozeRes.ok, true);
  assert.ok(Number.isFinite(snoozeRes.snoozedUntil));
});

test('P1-9: SPA capture flushes previous URL telemetry and resets opposite mode before overwriting state', async () => {
  let now = 900000, nextId = 0, mutation;
  const timers = new Map(), requests = [];
  const location = { href: 'https://example.test/article-1' };
  const cloned = { querySelectorAll: () => [], querySelector: () => ({ textContent: 'Article one content body. '.repeat(8) }) };
  const document = {
    visibilityState: 'visible', title: 'Article One',
    documentElement: { lang: 'en', scrollHeight: 1000 },
    querySelector: () => null, cloneNode: () => cloned, addEventListener() {},
  };
  const win = { innerHeight: 500, scrollY: 0, addEventListener() {} };
  const chrome = {
    runtime: {
      id: 'id',
      onMessage: { addListener() {} },
      sendMessage: (msg, cb) => {
        requests.push(msg);
        if (msg.type === 'CAN_COLLECT') {
          if (location.href.includes('weibo.com')) cb({ ok: true, enabled: true, allowed: false, feedMode: true, minTextLength: 40 });
          else cb({ ok: true, enabled: true, allowed: true, feedMode: false, minTextLength: 40 });
        } else if (msg.type === 'INGEST_ITEM') {
          cb({ ok: true, reason: 'queued' });
        } else {
          cb({ ok: true, show: false });
        }
      },
    },
  };
  class Clock extends Date { static now() { return now; } }
  vm.runInNewContext(source('content.js'), {
    chrome, location, document, navigator: { language: 'en' }, Date: Clock, URL,
    window: win,
    MutationObserver: class { constructor(cb) { mutation = cb; } observe() {} },
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id), setInterval() {},
  });
  const advance = async ms => {
    now += ms;
    for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
    await tick();
  };

  // Initial article ingested and dwelled on for 20s
  await advance(301);
  assert.equal(requests.filter(r => r.type === 'INGEST_ITEM').length, 1);

  // SPA pushState directly to portal feed; MutationObserver fires capture BEFORE poll interval
  now += 20000;
  location.href = 'https://www.weibo.com/';
  mutation();
  await advance(5001);
  // Wait: capture() is rate-limited to 5s after lastAttempt, so advance(5001) runs capture at +25001ms.
  const visits = requests.filter(r => r.type === 'RECORD_VISIT');
  assert.equal(visits.length, 1, 'article dwell must flush before entering feed mode');
  assert.equal(visits[0].payload.url, 'https://example.test/article-1');
  assert.equal(visits[0].payload.activeDwellMs, 25001);

  // Dwell 15s on feed, then SPA pushState back to article; MutationObserver fires capture BEFORE poll interval
  now += 15000;
  location.href = 'https://example.test/article-2';
  mutation();
  await advance(5001);
  const feeds = requests.filter(r => r.type === 'RECORD_FEED');
  assert.equal(feeds.length, 1, 'feed dwell must flush and reset before entering article mode');
  assert.equal(feeds[0].payload.url, 'https://www.weibo.com/');
  assert.equal(feeds[0].payload.activeDwellMs, 20001);
  assert.equal(requests.filter(r => r.type === 'INGEST_ITEM').length, 2);

  // Dwell 12s on article-2 and switch to article-3 -> no stale feed flush, only article-2 visit flush
  now += 12000;
  location.href = 'https://example.test/article-3';
  mutation();
  await advance(5001);
  assert.equal(requests.filter(r => r.type === 'RECORD_FEED').length, 1, 'feed state must stay cleared after switching to article');
  assert.equal(requests.filter(r => r.type === 'RECORD_VISIT').length, 2);
  assert.equal(requests.filter(r => r.type === 'RECORD_VISIT')[1].payload.url, 'https://example.test/article-2');
  assert.equal(requests.filter(r => r.type === 'RECORD_VISIT')[1].payload.activeDwellMs, 17001);
});

test('P1-9: content.js computes fallbackText lazily, guards minTextLength, and caps giant meta keywords', async () => {
  async function runExtractCase({ policy, articleText, metaKeywords, fallbackBody = 'Fallback text content. '.repeat(8) }) {
    let now = 950000, nextId = 0, fallbackReads = 0;
    const timers = new Map(), requests = [];
    const fallbackEl = { get textContent() { fallbackReads++; return fallbackBody; } };
    const metaNodes = metaKeywords ? [{ tagName: 'META', getAttribute: k => (k === 'name' ? 'keywords' : k === 'content' ? metaKeywords : null) }] : [];
    const cloned = {
      querySelectorAll: sel => (sel.includes('article:tag') ? metaNodes : []),
      querySelector: () => fallbackEl,
    };
    class FakeReadability { parse() { return { title: 'Test Article', textContent: articleText }; } }
    const document = {
      visibilityState: 'visible', title: 'Test Article', documentElement: { lang: 'en' },
      querySelector: () => null, cloneNode: () => cloned, addEventListener() {},
    };
    const chrome = {
      runtime: {
        id: 'id',
        onMessage: { addListener() {} },
        sendMessage: (msg, cb) => {
          requests.push(msg);
          cb(msg.type === 'CAN_COLLECT' ? policy : { ok: true, reason: 'queued' });
        },
      },
    };
    class Clock extends Date { static now() { return now; } }
    vm.runInNewContext(source('content.js'), {
      chrome, location: { href: 'https://example.test/extract' }, document, navigator: { language: 'en' },
      Date: Clock, URL, Readability: FakeReadability, window: { addEventListener() {} },
      MutationObserver: class { observe() {} },
      setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
      clearTimeout: id => timers.delete(id), setInterval() {},
    });
    now += 301;
    for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
    await tick();
    return { fallbackReads, ingests: requests.filter(r => r.type === 'INGEST_ITEM') };
  }

  // Long Readability text -> lazy fallbackText getter is never read; giant keywords do not throw RangeError
  const bigKeywords = Array.from({ length: 150000 }, (_, i) => `k${i}`).join(',');
  const good = await runExtractCase({
    policy: { ok: true, enabled: true, allowed: true, minTextLength: 40 },
    articleText: 'Sufficient Readability body text. '.repeat(5),
    metaKeywords: bigKeywords,
  });
  assert.equal(good.fallbackReads, 0, 'fallbackText must not be computed when Readability text meets minTextLength');
  assert.equal(good.ingests.length, 1);

  // Short Readability text -> fallbackText is read lazily
  const short = await runExtractCase({
    policy: { ok: true, enabled: true, allowed: true, minTextLength: 80 },
    articleText: 'Too short.',
    metaKeywords: '',
  });
  assert.equal(short.fallbackReads, 1, 'fallbackText must be read lazily when Readability text is too short');
  assert.equal(short.ingests.length, 1);

  // Missing policy.minTextLength -> defaults to 80 instead of letting undefined bypass guard
  const missingMin = await runExtractCase({
    policy: { ok: true, enabled: true, allowed: true },
    articleText: 'x'.repeat(50),
    fallbackBody: 'y'.repeat(50),
    metaKeywords: '',
  });
  assert.equal(missingMin.ingests.length, 0, 'undefined policy.minTextLength must fall back to safe default 80');
});

test('P2: Dynamic Island capsule uses Object.hasOwn, live-region isolation, aria-hidden orb, >=24px buttons, hover/focus pause, Escape, and pagehide cleanup', async () => {
  let now = 980000, nextId = 0, winListeners = {}, cssText = '';
  const timers = new Map(), requests = [];
  function makeEl(tag) {
    const el = {
      tagName: tag.toUpperCase(),
      id: '', className: '', textContent: '', type: '',
      attrs: {}, children: [], listeners: {}, removed: false,
      setAttribute(k, v) { this.attrs[k] = v; },
      appendChild(child) { this.children.push(child); return child; },
      addEventListener(ev, fn) { this.listeners[ev] = fn; },
      contains(target) { return this.children.includes(target); },
      remove() { this.removed = true; },
      attachShadow() {
        return {
          children: [],
          appendChild(child) {
            if (child.tagName === 'STYLE') cssText = child.textContent;
            this.children.push(child);
            return child;
          },
        };
      },
    };
    return el;
  }
  const docEl = { lang: 'zh-CN', children: [], appendChild(c) { this.children.push(c); } };
  const cloned = { querySelectorAll: () => [], querySelector: () => ({ textContent: 'Long enough body text content. '.repeat(6) }) };
  const document = {
    visibilityState: 'visible', title: 'Focus Capsule Test', documentElement: docEl,
    querySelector: () => null, cloneNode: () => cloned, createElement: makeEl, addEventListener() {},
  };
  const chrome = {
    runtime: {
      id: 'id',
      onMessage: { addListener() {} },
      sendMessage: (msg, cb) => {
        requests.push(msg);
        if (msg.type === 'CAN_COLLECT') cb({ ok: true, enabled: true, allowed: true, minTextLength: 40 });
        else if (msg.type === 'INGEST_ITEM') cb({ ok: true, reason: 'queued' });
        else if (msg.type === 'CHECK_AMBIENT_NUDGE') cb({ ok: true, show: true, kind: 'unexpected_legacy', mode: 'toString' });
        else cb({ ok: true });
      },
    },
  };
  class Clock extends Date { static now() { return now; } }
  const runCapsule = async () => {
    docEl.children.length = 0;
    vm.runInNewContext(source('content.js'), {
      chrome, location: { href: 'https://example.test/capsule' }, document, navigator: { language: 'zh-CN' },
      Date: Clock, URL, HTMLElement: function FakeHTMLElement() {},
      window: { addEventListener: (ev, fn) => { winListeners[ev] = fn; } },
      MutationObserver: class { observe() {} },
      setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
      clearTimeout: id => timers.delete(id), setInterval() {},
    });
    now += 301;
    for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
    await tick(); await tick();
    return docEl.children[0];
  };
  // Capture closed shadow root via attachShadow spy
  const origAttach = makeEl;
  let capturedShadow = null;
  document.createElement = tag => {
    const el = origAttach(tag);
    const baseAttach = el.attachShadow.bind(el);
    el.attachShadow = opts => { capturedShadow = baseAttach(opts); return capturedShadow; };
    return el;
  };
  const advanceTimers = async ms => {
    now += ms;
    for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
    await tick();
  };

  // 1) A11y structure, Object.hasOwn('toString'), hover & focus timer pause, Escape dismiss
  const host1 = await runCapsule();
  const minBtnHeight = Number((cssText.match(/min-height:\s*(\d+)px/) || [])[1] || 0);
  assert.ok(minBtnHeight >= 28, `button min-height must be >= 28px, got ${minBtnHeight}px`);
  const island1 = capturedShadow.children.find(c => c.className === 'island');
  assert.equal(island1.attrs.role, undefined, 'role="status" must not wrap interactive buttons');
  assert.equal(island1.attrs['aria-live'], undefined, 'aria-live must not wrap interactive buttons');
  const orb1 = island1.children.find(c => c.className === 'orb');
  assert.equal(orb1.attrs['aria-hidden'], 'true');
  const msg1 = island1.children.find(c => c.className === 'msg');
  assert.equal(msg1.attrs.role, 'status');
  assert.equal(msg1.attrs['aria-live'], 'polite');
  assert.ok(msg1.textContent.includes('均衡'), 'Object.hasOwn must prevent prototype property leakage');
  assert.equal(msg1.textContent.includes('function'), false);
  assert.equal(host1.attrs['data-idm-mode'], undefined, 'prototype mode must not leak into data-idm-mode attribute');

  island1.listeners.pointerenter();
  await advanceTimers(20000);
  assert.equal(host1.removed, false, 'pointer hover must pause auto-dismiss timer');
  island1.listeners.pointerleave();
  island1.listeners.focusin();
  await advanceTimers(20000);
  assert.equal(host1.removed, false, 'focus inside capsule must pause auto-dismiss timer');
  const snoozeBtn = island1.children.find(c => c.id === 'idm-nudge-snooze');
  island1.listeners.focusout({ relatedTarget: snoozeBtn });
  await advanceTimers(20000);
  assert.equal(host1.removed, false, 'focus moving within capsule must keep auto-dismiss paused');
  island1.listeners.keydown({ key: 'Escape', stopPropagation() {} });
  assert.equal(host1.removed, true, 'Escape key must dismiss capsule');

  // 2) pagehide removes capsule cleanly
  const host2 = await runCapsule();
  assert.equal(host2.removed, false);
  winListeners.pagehide();
  assert.equal(host2.removed, true, 'pagehide must remove capsule cleanly');
});

test('A1: popup.js uses inline two-step confirmation without window.confirm, auto-resets after 5s, cancels on Escape, and handles pairing_superseded + LAN isolation', async () => {
  assert.equal(source('popup.js').includes('window.confirm'), false, 'popup.js must never call window.confirm');
  let now = 1000, nextId = 0, confirmCalled = false;
  const timers = new Map(), sentMessages = [], elements = new Map();
  const makeEl = id => {
    const classes = new Set();
    const el = {
      id, value: '', textContent: id === 'clearBtn' ? '清空队列' : id === 'disconnectBtn' ? '断开配对' : '',
      hidden: false, disabled: false, checked: false, className: '', placeholder: '', open: false,
      attrs: {}, listeners: {}, dataset: {}, tabIndex: 0,
      classList: {
        toggle(cls, force) {
          if (force === undefined) { if (classes.has(cls)) classes.delete(cls); else classes.add(cls); }
          else if (force) classes.add(cls);
          else classes.delete(cls);
        },
        contains(cls) { return classes.has(cls); },
      },
      setAttribute(k, v) { this.attrs[k] = v; },
      removeAttribute(k) { delete this.attrs[k]; },
      addEventListener(ev, fn) { this.listeners[ev] = fn; },
    };
    elements.set(id, el);
    return el;
  };
  for (const id of [
    'openStudioBtn', 'toggleBtn', 'toggleSiteBlockBtn', 'smartFilter', 'ambientNudge', 'saveBtn',
    'disconnectBtn', 'pairBtn', 'flushBtn', 'retryBtn', 'clearBtn', 'dietModeBar', 'endpoint',
    'apiToken', 'flushIntervalMinutes', 'minTextLength', 'blockedDomains', 'result', 'pairHint',
    'activeSiteHost', 'activeSiteBadge', 'activeSiteDesc', 'optInBanner', 'statusOrb', 'pairBadge',
    'ackCount', 'queueSize', 'blockedCount', 'lastError', 'queueState', 'dietModeHint', 'settingsDetails',
  ]) makeEl(id);

  let paired = true;
  const chrome = {
    runtime: {
      lastError: null,
      sendMessage(msg, cb) {
        sentMessages.push(msg);
        if (msg.type === 'GET_SETTINGS') {
          cb({ ok: true, settings: { ...core.DEFAULT_SETTINGS, hasApiToken: paired } });
        } else if (msg.type === 'GET_STATUS') {
          cb({
            ok: true, enabled: true, paired, queueSize: 2, visitQueueSize: 0, feedQueueSize: 0,
            blockedCount: 0, syncing: false, stats: { acknowledged: 1, lastError: 'pairing_superseded' },
            localDietMode: 'sync', serverDietMode: null,
          });
        } else if (msg.type === 'PAIRING_STATUS') {
          cb({ ok: true, pending: false, verificationCode: null });
        } else if (msg.type === 'CLEAR_QUEUE') {
          cb({ ok: true, removed: 2 });
        } else if (msg.type === 'UPDATE_SETTINGS') {
          if (msg.payload?.apiToken === '') paired = false;
          cb({ ok: true, settings: { ...core.DEFAULT_SETTINGS, hasApiToken: paired } });
        } else cb({ ok: true });
      },
    },
    tabs: {
      query: async () => [{ id: 1, url: 'http://192.168.1.10/dashboard' }],
      getCurrent: async () => null,
    },
  };
  vm.runInNewContext(source('popup.js'), {
    chrome,
    window: { confirm: () => { confirmCalled = true; return true; }, addEventListener() {} },
    document: { getElementById: id => elements.get(id) || null, querySelectorAll: () => [], activeElement: null },
    IDMCollector: core, URL, structuredClone, Date,
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id),
    setInterval: () => 1, clearInterval() {},
  });
  await tick(); await tick();

  // Private LAN host isolated in active site card & pairing_superseded explained in Chinese
  assert.equal(elements.get('activeSiteBadge').textContent, '天然隔离');
  assert.equal(elements.get('toggleSiteBlockBtn').hidden, true);
  assert.ok(elements.get('lastError').textContent.includes('旧配对请求已失效'));

  // 1) clearBtn: first click arms without executing; 5s timeout resets
  const clearBtn = elements.get('clearBtn');
  clearBtn.listeners.click();
  assert.equal(confirmCalled, false);
  assert.equal(clearBtn.textContent, '再次点击确认清空');
  assert.equal(clearBtn.classList.contains('is-confirming'), true);
  assert.ok(elements.get('result').textContent.includes('5 秒后自动取消'));
  assert.equal(sentMessages.some(m => m.type === 'CLEAR_QUEUE'), false);

  now += 5001;
  for (const [id, t] of [...timers]) if (t.due <= now) { timers.delete(id); t.fn(); }
  assert.equal(clearBtn.textContent, '清空队列');
  assert.equal(clearBtn.classList.contains('is-confirming'), false);

  // 2) clearBtn: arm + second click executes immediately
  clearBtn.listeners.click();
  assert.equal(clearBtn.textContent, '再次点击确认清空');
  await clearBtn.listeners.click();
  assert.equal(sentMessages.filter(m => m.type === 'CLEAR_QUEUE').length, 1);
  assert.equal(clearBtn.textContent, '清空队列');

  // 3) disconnectBtn: first click arms; Escape cancels; arm + second click disconnects
  const disconnectBtn = elements.get('disconnectBtn');
  disconnectBtn.listeners.click();
  assert.equal(disconnectBtn.textContent, '再次点击确认断开');
  assert.equal(sentMessages.some(m => m.type === 'UPDATE_SETTINGS'), false);
  disconnectBtn.listeners.keydown({ key: 'Escape', preventDefault() {} });
  assert.equal(disconnectBtn.textContent, '断开配对');
  disconnectBtn.listeners.click();
  await disconnectBtn.listeners.click();
  assert.equal(sentMessages.some(m => m.type === 'UPDATE_SETTINGS' && m.payload?.apiToken === ''), true);
  assert.equal(confirmCalled, false);
});

test('A2 & B9: focus/activity/media-playing dwell guard stops phantom background time, supports monotonic performance.now, and discards >60s sleep gaps', async () => {
  let monoNow = 10; // deliberately near 0 to verify performance.now() zero-epoch safety
  let wallNow = 1790208000000, nextId = 0;
  let focused = true, mediaPlaying = false;
  let intervalFn = null;
  const timers = new Map(), requests = [], winListeners = {}, docListeners = {};
  const location = { href: 'https://example.test/deep-article' };
  const cloned = { querySelectorAll: () => [], querySelector: () => ({ textContent: 'Long form essay body content. '.repeat(8) }) };
  const document = {
    visibilityState: 'visible', title: 'Deep Essay',
    documentElement: { lang: 'en', scrollHeight: 1600 },
    hasFocus: () => focused,
    querySelector: () => null,
    querySelectorAll: sel => sel === 'video, audio'
      ? (mediaPlaying ? [{ paused: false, ended: false, readyState: 4 }] : [{ paused: true, ended: false, readyState: 4 }])
      : [],
    cloneNode: () => cloned,
    addEventListener: (ev, fn) => { docListeners[ev] = fn; },
  };
  const win = {
    innerHeight: 800, scrollY: 0,
    addEventListener: (ev, fn) => { winListeners[ev] = fn; },
  };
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
  class Clock extends Date { static now() { return wallNow; } }
  vm.runInNewContext(source('content.js'), {
    chrome, location, document, navigator: { language: 'en' }, Date: Clock, URL,
    performance: { now: () => monoNow },
    window: win,
    MutationObserver: class { observe() {} },
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: monoNow + delay }); return id; },
    clearTimeout: id => timers.delete(id),
    setInterval: fn => { intervalFn = fn; return 1; },
  });

  // Initial capture succeeds promptly even when performance.now() starts near 0
  monoNow += 301; wallNow += 301;
  for (const [id, t] of [...timers]) if (t.due <= monoNow) { timers.delete(id); t.fn(); }
  await tick();
  assert.equal(requests.filter(r => r.type === 'INGEST_ITEM').length, 1);

  // 1) Read actively for 15s, then Cmd+Tab away (window blur, visibilityState stays visible!)
  monoNow += 15000; wallNow += 15000;
  focused = false;
  winListeners.blur();
  await tick();
  const afterBlur = requests.filter(r => r.type === 'RECORD_VISIT');
  assert.equal(afterBlur.length, 1);
  assert.equal(afterBlur[0].payload.activeDwellMs, 15000);

  // 2) Stay unfocused for 2 minutes with polls running -> ZERO phantom dwell added!
  for (let i = 0; i < 6; i++) {
    monoNow += 20000; wallNow += 20000;
    intervalFn();
  }
  assert.equal(requests.filter(r => r.type === 'RECORD_VISIT').length, 1, 'unfocused tab must not accumulate phantom dwell');

  // 3) Start playing video while unfocused -> genuine media dwell counts!
  mediaPlaying = true;
  intervalFn(); // resumes visibleSince because media is playing
  monoNow += 35000; wallNow += 35000;
  intervalFn(); // banks +35s and triggers 30s heartbeat
  await tick();
  const afterMedia = requests.filter(r => r.type === 'RECORD_VISIT');
  assert.equal(afterMedia.length, 2);
  assert.equal(afterMedia[1].payload.activeDwellMs, 50000);
  mediaPlaying = false;
  intervalFn(); // pauses immediately when media pauses

  // 4) Refocus window, then simulate OS sleep/hibernate jump (> 60000ms) -> gap DISCARDED (not +60000ms!)
  focused = true;
  winListeners.focus();
  monoNow += 180000; wallNow += 180000; // 3-minute laptop sleep gap
  intervalFn();
  await tick();
  assert.equal(requests.filter(r => r.type === 'RECORD_VISIT').length, 2, 'sleep gap > 60s must be discarded instead of adding +60s');

  // 5) Clicking into an embedded iframe fires window.blur while document.hasFocus() remains true -> must NOT pause or flush!
  winListeners.pointerdown(); // marks fresh activity
  monoNow += 10000; wallNow += 10000;
  focused = true;
  winListeners.blur();
  await tick();
  assert.equal(requests.filter(r => r.type === 'RECORD_VISIT').length, 2, 'iframe blur with document.hasFocus() === true must not flush early');

  // 6) Focused idle timeout: 190s more (200s total since pointerdown) with no user input stops accumulating at 180s (3 min) cap
  for (let i = 0; i < 19; i++) {
    monoNow += 10000; wallNow += 10000;
    intervalFn();
  }
  await tick();
  const afterIdle = requests.filter(r => r.type === 'RECORD_VISIT');
  const latestDwell = afterIdle[afterIdle.length - 1].payload.activeDwellMs;
  assert.equal(latestDwell, 50000 + 180000, 'idle focused tab must stop accumulating at 180s (3 min) idle timeout');
});

test('B1, B2, B3, B7, B8: SW session tabUrlHistory survives restart, closed-tab tabs.get error falls back safely, cold onUpdated awaits init, notifyContent times out, SNOOZE awaits persistence', async () => {
  const stored = {}, sessionStored = {};
  let snoozePersisted = false;

  function bootWorker({ tabGetImpl, sendMessageImpl, delayLocalGet = false, withTimers = false }) {
    let listener, onUpdated, onRemoved, releaseLocalGet;
    let initDelayedOnce = false;
    const initGate = new Promise(r => { releaseLocalGet = r; });
    const chrome = {
      runtime: {
        id: 'id',
        getURL: name => `chrome-extension://id/${name}`,
        getManifest: () => ({ version: 'test' }),
        onMessage: { addListener: fn => { listener = fn; } },
        onInstalled: { addListener() {} },
        onStartup: { addListener() {} },
      },
      alarms: { get: async () => null, create: async () => {}, clear: async () => true, onAlarm: { addListener() {} } },
      storage: {
        local: {
          get: async keys => {
            if (delayLocalGet && !initDelayedOnce) {
              initDelayedOnce = true;
              await initGate;
            }
            return structuredClone(Object.fromEntries(keys.map(k => [k, stored[k]])));
          },
          set: async val => Object.assign(stored, structuredClone(val)),
          remove: async keys => keys.forEach(k => delete stored[k]),
          setAccessLevel: async () => {},
        },
        session: {
          get: async keys => structuredClone(Object.fromEntries(keys.map(k => [k, sessionStored[k]]))),
          set: async val => {
            Object.assign(sessionStored, structuredClone(val));
            if (val.idm_session_state_v1?.snoozedUntil > 0) snoozePersisted = true;
          },
          remove: async keys => keys.forEach(k => delete sessionStored[k]),
          setAccessLevel: async () => {},
        },
      },
      tabs: {
        get: tabGetImpl,
        query: async () => [{ id: 99 }],
        sendMessage: sendMessageImpl || (async () => {}),
        onUpdated: { addListener: fn => { onUpdated = fn; } },
        onRemoved: { addListener: fn => { onRemoved = fn; } },
      },
    };
    const mockFetch = async () => ({ ok: true, status: 200, text: async () => JSON.stringify({ recorded: 1 }) });
    const ctx = { chrome, IDMCollector: core, importScripts() {}, fetch: mockFetch, URL };
    if (withTimers) {
      ctx.setTimeout = (fn, ms) => setTimeout(fn, Math.min(ms, 20));
      ctx.clearTimeout = clearTimeout;
    }
    vm.runInNewContext(source('background.js'), ctx);
    const send = (message, sender) => new Promise(resolve => listener(message, sender, resolve));
    const popup = { id: 'id', url: chrome.runtime.getURL('popup.html') };
    return { send, popup, getOnUpdated: () => onUpdated, getOnRemoved: () => onRemoved, releaseInit: () => releaseLocalGet() };
  }

  // Boot 1: enable & record URL in tab 10; verify notifyContent timeout does NOT hang UPDATE_SETTINGS (B7)
  const w1 = bootWorker({
    tabGetImpl: async () => ({ url: 'https://example.test/persisted-article', incognito: false }),
    sendMessageImpl: () => new Promise(() => {}), // hangs forever (simulates DevTools breakpoint / alert)
    withTimers: true,
  });
  const updRes = await w1.send({ type: 'UPDATE_SETTINGS', payload: { enabled: true, apiToken: 't'.repeat(43) } }, w1.popup);
  assert.equal(updRes.ok, true, 'UPDATE_SETTINGS must not hang when a tab sendMessage stalls');

  const sender10 = { id: 'id', tab: { id: 10, incognito: false, url: 'https://example.test/persisted-article' }, frameId: 0, url: 'https://example.test/persisted-article' };
  assert.equal((await w1.send({ type: 'CAN_COLLECT' }, sender10)).ok, true);
  await tick();
  assert.ok(Array.isArray(sessionStored.idm_tab_url_history_v1), 'tabUrlHistory must persist in chrome.storage.session');

  // Verify SNOOZE_AMBIENT_NUDGE awaits async persistence (B8)
  snoozePersisted = false;
  const snoozeRes = await w1.send({ type: 'SNOOZE_AMBIENT_NUDGE', payload: { minutes: 25 } }, sender10);
  assert.equal(snoozeRes.ok, true);
  assert.equal(snoozePersisted, true, 'SNOOZE_AMBIENT_NUDGE must await persistSessionState before responding');

  // Boot 2 (simulated 30s MV3 SW restart): tab navigated to about:blank; hydrated tabUrlHistory still allows RECORD_VISIT (B1)
  const w2 = bootWorker({
    tabGetImpl: async () => ({ url: 'about:blank', incognito: false }),
  });
  const postRestartVisit = await w2.send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://example.test/persisted-article', visitedAt: 1000, activeDwellMs: 8000 },
  }, sender10);
  assert.equal(postRestartVisit.ok, true, 'hydrated session tabUrlHistory must allow post-restart RECORD_VISIT');

  // B2: Real tab close throws "No tab with id" in chrome.tabs.get -> RECORD_VISIT succeeds for closed tab URL & rejects spoofed URL
  const wClosed = bootWorker({
    tabGetImpl: async () => { throw new Error('No tab with id: 77'); },
  });
  const closedSender = { id: 'id', tab: { id: 77, incognito: false, url: 'https://example.test/closed-tab' }, frameId: 0, url: 'https://example.test/closed-tab' };
  const closedVisit = await wClosed.send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://example.test/closed-tab', visitedAt: 2000, activeDwellMs: 9000 },
  }, closedSender);
  assert.equal(closedVisit.ok, true, 'closed tab RECORD_VISIT must succeed via sender.tab.url fallback');
  const closedSpoof = await wClosed.send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://evil.example/spoof', visitedAt: 3000, activeDwellMs: 9000 },
  }, closedSender);
  assert.equal(closedSpoof.reason, 'invalid_url', 'closed tab fallback must still reject spoofed URLs');
  const closedIngest = await wClosed.send({
    type: 'INGEST_ITEM',
    payload: { url: 'https://example.test/closed-tab', title: 'T', text: 'x'.repeat(100), ts: 1000 },
  }, closedSender);
  assert.equal(closedIngest.reason, 'filtered', 'closed tab must reject non-telemetry INGEST_ITEM');

  // B3: Cold SW wake-up on chrome.tabs.onUpdated awaits initialize() and remembers URL!
  const wCold = bootWorker({
    tabGetImpl: async () => ({ url: 'about:blank', incognito: false }),
    delayLocalGet: true,
  });
  wCold.getOnUpdated()(55, { url: 'https://example.test/cold-nav' }, { incognito: false });
  wCold.releaseInit();
  await tick(); await tick(); await tick();
  const coldVisit = await wCold.send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://example.test/cold-nav', visitedAt: 4000, activeDwellMs: 7000 },
  }, { id: 'id', tab: { id: 55, incognito: false }, frameId: 0, url: 'https://example.test/cold-nav' });
  assert.equal(coldVisit.ok, true, 'cold SW onUpdated must await initialize() and preserve navigated URL');

  // B1: Disabling collection wipes persisted idm_tab_url_history_v1 immediately
  await wCold.send({ type: 'UPDATE_SETTINGS', payload: { enabled: false } }, wCold.popup);
  assert.equal(sessionStored.idm_tab_url_history_v1, undefined, 'disabling collection must clear persisted tabUrlHistory');
});

test('B5, B10, B12, A5: constructable CSSStyleSheet, non-HTML guard, #hash stability, stale nudge race, freeze flush, mediaPage no-clone, payment/closed-shadow sensitivity, and Linux CJK fonts', async () => {
  // A5: Verify Linux CJK font fallbacks in popup.css, privacy.html, and content.js
  for (const file of ['popup.css', 'privacy.html', 'content.js']) {
    const code = source(file);
    assert.ok(code.includes('Noto Sans CJK SC'), `${file} must include Noto Sans CJK SC font fallback`);
    assert.ok(code.includes('Source Han Sans SC'), `${file} must include Source Han Sans SC font fallback`);
  }

  // B5: Constructable CSSStyleSheet used when supported (zero <style> tags) & SVG/XML document safely skipped
  {
    let now = 100000, nextId = 0, styleTagCreated = false, adoptedSheets = null;
    const timers = new Map();
    const docEl = { lang: 'zh-CN', children: [], appendChild(c) { this.children.push(c); } };
    class FakeCSSStyleSheet {
      constructor() { this.text = ''; }
      replaceSync(css) { this.text = css; }
    }
    const document = {
      contentType: 'text/html',
      visibilityState: 'visible', title: 'CSP Strict Page', documentElement: docEl,
      querySelector: () => null,
      cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => ({ textContent: 'Article text '.repeat(12) }) }),
      createElement(tag) {
        if (tag === 'style') styleTagCreated = true;
        return {
          tagName: tag.toUpperCase(), id: '', className: '', textContent: '', attrs: {}, children: [], listeners: {},
          setAttribute(k, v) { this.attrs[k] = v; }, appendChild(c) { this.children.push(c); return c; },
          addEventListener(ev, fn) { this.listeners[ev] = fn; }, remove() {},
          attachShadow() {
            const sr = { adoptedStyleSheets: [], children: [], appendChild(c) { this.children.push(c); return c; } };
            return new Proxy(sr, {
              set(target, prop, value) {
                target[prop] = value;
                if (prop === 'adoptedStyleSheets') adoptedSheets = value;
                return true;
              },
            });
          },
        };
      },
      addEventListener() {},
    };
    const chrome = {
      runtime: {
        id: 'id', onMessage: { addListener() {} },
        sendMessage: (msg, cb) => {
          if (msg.type === 'CAN_COLLECT') cb({ ok: true, enabled: true, allowed: true, minTextLength: 40 });
          else if (msg.type === 'INGEST_ITEM') cb({ ok: true, reason: 'queued' });
          else if (msg.type === 'CHECK_AMBIENT_NUDGE') cb({ ok: true, show: true, kind: 'rapid_switch', mode: 'deep_work', count: 3 });
          else cb({ ok: true });
        },
      },
    };
    class Clock extends Date { static now() { return now; } }
    vm.runInNewContext(source('content.js'), {
      chrome, location: { href: 'https://example.test/strict-csp' }, document, navigator: { language: 'zh-CN' },
      Date: Clock, URL, HTMLElement: function FakeHTMLElement() {}, CSSStyleSheet: FakeCSSStyleSheet,
      window: { addEventListener() {} }, MutationObserver: class { observe() {} },
      setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
      clearTimeout: id => timers.delete(id), setInterval() {},
    });
    now += 301;
    for (const [id, t] of [...timers]) if (t.due <= now) { timers.delete(id); t.fn(); }
    await tick(); await tick();
    assert.equal(styleTagCreated, false, 'constructable CSSStyleSheet must avoid injecting <style>');
    assert.equal(adoptedSheets?.length, 1);
    assert.ok(adoptedSheets[0].text.includes('Noto Sans CJK SC'));

    // Non-HTML SVG document must not throw or attach shadow host
    const svgDocEl = { lang: 'en', children: [], appendChild(c) { this.children.push(c); } };
    const svgDoc = {
      contentType: 'image/svg+xml', visibilityState: 'visible', title: 'SVG Graphic', documentElement: svgDocEl,
      querySelector: () => null,
      cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => ({ textContent: 'SVG description text '.repeat(10) }) }),
      createElement: () => ({ /* no attachShadow on XML/SVG element */ }),
      addEventListener() {},
    };
    const svgTimers = new Map();
    vm.runInNewContext(source('content.js'), {
      chrome, location: { href: 'https://example.test/diagram.svg' }, document: svgDoc, navigator: { language: 'en' },
      Date: Clock, URL, HTMLElement: function FakeHTMLElement() {},
      window: { addEventListener() {} }, MutationObserver: class { observe() {} },
      setTimeout: (fn, delay) => { const id = ++nextId; svgTimers.set(id, { fn, due: now + delay }); return id; },
      clearTimeout: id => svgTimers.delete(id), setInterval() {},
    });
    now += 301;
    for (const [id, t] of [...svgTimers]) if (t.due <= now) { svgTimers.delete(id); t.fn(); }
    await tick(); await tick();
    assert.equal(svgDocEl.children.length, 0, 'non-HTML SVG document must not attach shadow capsule');
  }

  // B10: #hash jump during capture does not abort/double-ingest; stale nudge after SPA nav does not render; freeze flushes dwell
  {
    let now = 200000, nextId = 0, nudgeCallback = null, intervalFn = null;
    const timers = new Map(), requests = [], docListeners = {};
    const location = { href: 'https://example.test/doc#top' };
    const docEl = { lang: 'en', children: [], appendChild(c) { this.children.push(c); } };
    const document = {
      visibilityState: 'visible', title: 'Doc with Anchors', documentElement: docEl,
      querySelector: () => null,
      cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => ({ textContent: 'Detailed architecture documentation text. '.repeat(6) }) }),
      createElement: tag => ({
        tagName: tag.toUpperCase(), id: '', className: '', textContent: '', attrs: {}, children: [], listeners: {},
        setAttribute(k, v) { this.attrs[k] = v; }, appendChild(c) { this.children.push(c); return c; },
        addEventListener(ev, fn) { this.listeners[ev] = fn; }, remove() {},
        attachShadow: () => ({ children: [], appendChild(c) { this.children.push(c); return c; } }),
      }),
      addEventListener: (ev, fn) => { docListeners[ev] = fn; },
    };
    const chrome = {
      runtime: {
        id: 'id', onMessage: { addListener() {} },
        sendMessage: (msg, cb) => {
          requests.push(msg);
          if (msg.type === 'CAN_COLLECT') {
            // Simulate in-page #hash anchor jump while CAN_COLLECT is in flight!
            location.href = 'https://example.test/doc#section-2';
            cb({ ok: true, enabled: true, allowed: true, minTextLength: 40 });
          } else if (msg.type === 'INGEST_ITEM') {
            cb({ ok: true, reason: 'queued' });
          } else if (msg.type === 'CHECK_AMBIENT_NUDGE') {
            nudgeCallback = cb;
          } else cb({ ok: true });
        },
      },
    };
    class Clock extends Date { static now() { return now; } }
    vm.runInNewContext(source('content.js'), {
      chrome, location, document, navigator: { language: 'en' }, Date: Clock, URL,
      HTMLElement: function FakeHTMLElement() {},
      window: { addEventListener() {} }, MutationObserver: class { observe() {} },
      setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
      clearTimeout: id => timers.delete(id), setInterval: fn => { intervalFn = fn; return 1; },
    });
    now += 301;
    for (const [id, t] of [...timers]) if (t.due <= now) { timers.delete(id); t.fn(); }
    await tick();
    assert.equal(requests.filter(r => r.type === 'INGEST_ITEM').length, 1, 'in-page #hash jump must not abort ingestion');
    // Another #hash jump during poll must not abort dwell or trigger double ingest
    location.href = 'https://example.test/doc#section-3';
    now += 12000;
    intervalFn();
    docListeners.freeze();
    await tick();
    assert.equal(requests.filter(r => r.type === 'INGEST_ITEM').length, 1, '#hash jump must not trigger double ingestion');
    const frozenVisits = requests.filter(r => r.type === 'RECORD_VISIT');
    assert.equal(frozenVisits.length, 1, 'Page Lifecycle freeze event must flush dwell');
    assert.equal(frozenVisits[0].payload.activeDwellMs, 12000);
    // Navigate to a different path before stale CHECK_AMBIENT_NUDGE resolves -> must NOT render capsule
    location.href = 'https://example.test/other-page';
    nudgeCallback({ ok: true, show: true, kind: 'rapid_switch', mode: 'deep_work', count: 3 });
    await tick();
    assert.equal(docEl.children.length, 0, 'stale CHECK_AMBIENT_NUDGE after navigation must not render capsule');
  }

  // B12: mediaPage skips document.cloneNode(true), strips editable text, detects cc-number & closed shadow roots safely around SVG elements
  {
    let now = 300000, nextId = 0, cloneCalls = 0;
    const timers = new Map(), requests = [];
    const descNode = {
      tagName: 'DIV', id: 'v_desc', className: 'basic-desc-info',
      textContent: '真实物理实验科普视频简介，包含红外波段望远镜原理解析。',
      closest: () => null,
      querySelector: () => null,
    };
    const upNode = { tagName: 'A', id: '', className: 'up-name', textContent: '深空科普', closest: () => null, querySelector: () => null };
    class FakeHTMLElement {}
    const htmlEl = new FakeHTMLElement();
    const svgEl = { tagName: 'svg' }; // NOT an instance of FakeHTMLElement
    const document = {
      visibilityState: 'visible',
      title: '【天文】深空望远镜红外原理_哔哩哔哩_bilibili',
      documentElement: { lang: 'zh-CN' },
      querySelector: () => null,
      querySelectorAll: sel => {
        if (sel === '*') return [htmlEl, svgEl];
        if (sel.includes('#v_desc')) return [descNode, upNode];
        return [];
      },
      cloneNode: () => { cloneCalls++; throw new Error('mediaPage must not clone full document'); },
      addEventListener() {},
    };
    const chrome = {
      runtime: {
        id: 'id', onMessage: { addListener() {} },
        sendMessage: (msg, cb) => {
          requests.push(msg);
          cb(msg.type === 'CAN_COLLECT'
            ? { ok: true, enabled: true, allowed: true, minTextLength: 40 }
            : { ok: true, reason: 'queued' });
        },
      },
      dom: {
        openOrClosedShadowRoot(el) {
          if (!(el instanceof FakeHTMLElement)) throw new TypeError('not HTMLElement');
          return null;
        },
      },
    };
    class Clock extends Date { static now() { return now; } }
    vm.runInNewContext(source('content.js'), {
      chrome, location: { href: 'https://www.bilibili.com/video/BV1xx411c7mD/' }, document,
      navigator: { language: 'zh-CN' }, Date: Clock, URL, HTMLElement: FakeHTMLElement,
      window: { addEventListener() {} }, MutationObserver: class { observe() {} },
      setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
      clearTimeout: id => timers.delete(id), setInterval() {},
    });
    now += 301;
    for (const [id, t] of [...timers]) if (t.due <= now) { timers.delete(id); t.fn(); }
    await tick();
    assert.equal(cloneCalls, 0, 'mediaPage must skip document.cloneNode(true)');
    assert.equal(requests.filter(r => r.type === 'INGEST_ITEM').length, 1, 'SVG element must not trigger openOrClosedShadowRoot TypeError');

    // Closed shadow root containing cc-number payment input must block collection
    const payRequests = [];
    const payTimers = new Map();
    const closedShadowEl = new FakeHTMLElement();
    const payDoc = {
      visibilityState: 'visible', title: 'Checkout', documentElement: { lang: 'en' },
      querySelector: () => null,
      querySelectorAll: sel => sel === '*' ? [closedShadowEl] : [],
      cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => ({ textContent: 'x'.repeat(120) }) }),
      addEventListener() {},
    };
    const payChrome = {
      runtime: {
        id: 'id', onMessage: { addListener() {} },
        sendMessage: (msg, cb) => {
          payRequests.push(msg);
          cb(msg.type === 'CAN_COLLECT'
            ? { ok: true, enabled: true, allowed: true, minTextLength: 40 }
            : { ok: true, reason: 'queued' });
        },
      },
      dom: {
        openOrClosedShadowRoot: el => el === closedShadowEl
          ? { querySelector: sel => sel.includes('cc-number') ? {} : null, querySelectorAll: () => [] }
          : null,
      },
    };
    vm.runInNewContext(source('content.js'), {
      chrome: payChrome, location: { href: 'https://example.test/pay-form' }, document: payDoc,
      navigator: { language: 'en' }, Date: Clock, URL, HTMLElement: FakeHTMLElement,
      window: { addEventListener() {} }, MutationObserver: class { observe() {} },
      setTimeout: (fn, delay) => { const id = ++nextId; payTimers.set(id, { fn, due: now + delay }); return id; },
      clearTimeout: id => payTimers.delete(id), setInterval() {},
    });
    now += 301;
    for (const [id, t] of [...payTimers]) if (t.due <= now) { payTimers.delete(id); t.fn(); }
    await tick();
    assert.equal(payRequests.some(r => r.type === 'INGEST_ITEM'), false, 'closed shadow root with cc-number must skip collection');
  }
});

test('R20.1 P1 #1 & #2: wakeup onUpdated awaits tabHistoryHydrated, hydrateTabHistory persists pruned/closed tabs, and isBlockedTabUrl blocks private/LAN hosts', async () => {
  const stored = {
    [core.STATE_KEY]: {
      version: 1,
      settings: { ...core.DEFAULT_SETTINGS, enabled: true, apiToken: 't'.repeat(43), blockedDomains: [] },
      queue: [],
      stats: { accepted: 0, acknowledged: 0, existingPages: 0, rejectedFull: 0, rejectedInvalid: 0, lastSuccessAt: null, lastError: null },
    },
  };
  const sessionStored = {
    idm_tab_url_history_v1: [
      [10, ['https://example.test/persisted-1']],
      [11, ['https://example.test/closed-before-hydrate']],
      [12, ['http://192.168.1.1/router', 'http://printer.local/status', 'https://127.com/public-article']],
    ],
  };

  let listener, onUpdated, onRemoved, releaseSessionGet;
  let delayedOnce = false;
  const sessionWrites = [];
  const sessionGate = new Promise(r => { releaseSessionGet = r; });

  const chrome = {
    runtime: {
      id: 'id',
      getURL: name => `chrome-extension://id/${name}`,
      getManifest: () => ({ version: 'test' }),
      onMessage: { addListener: fn => { listener = fn; } },
      onInstalled: { addListener() {} },
      onStartup: { addListener() {} },
    },
    alarms: { get: async () => null, create: async () => {}, clear: async () => true, onAlarm: { addListener() {} } },
    storage: {
      local: {
        get: async keys => structuredClone(Object.fromEntries(keys.map(k => [k, stored[k]]))),
        set: async val => Object.assign(stored, structuredClone(val)),
        remove: async keys => keys.forEach(k => delete stored[k]),
        setAccessLevel: async () => {},
      },
      session: {
        get: async keys => {
          if (keys.includes('idm_tab_url_history_v1') && !delayedOnce) {
            delayedOnce = true;
            await sessionGate;
          }
          return structuredClone(Object.fromEntries(keys.map(k => [k, sessionStored[k]])));
        },
        set: async val => {
          if (Object.hasOwn(val, 'idm_tab_url_history_v1')) sessionWrites.push(structuredClone(val.idm_tab_url_history_v1));
          Object.assign(sessionStored, structuredClone(val));
        },
        remove: async keys => {
          if (keys.includes('idm_tab_url_history_v1')) sessionWrites.push(null);
          keys.forEach(k => delete sessionStored[k]);
        },
        setAccessLevel: async () => {},
      },
    },
    tabs: {
      get: async () => ({ url: 'about:blank', incognito: false }),
      query: async () => [],
      sendMessage: async () => {},
      onUpdated: { addListener: fn => { onUpdated = fn; } },
      onRemoved: { addListener: fn => { onRemoved = fn; } },
    },
  };
  const mockFetch = async () => ({ ok: true, status: 200, text: async () => JSON.stringify({ recorded: 1 }) });
  vm.runInNewContext(source('background.js'), { chrome, IDMCollector: core, importScripts() {}, fetch: mockFetch, URL });
  const send = (message, sender) => new Promise(resolve => listener(message, sender, resolve));

  // Let initialize() progress past ensureAlarm() (collectionEnabled === true) and pause on hydrateTabHistory() session.get!
  await tick(); await tick(); await tick(); await tick();
  // Fire early navigation + tab close BEFORE hydration completes!
  onUpdated(20, { url: 'https://example.test/early-nav' }, { incognito: false });
  onUpdated(21, { url: 'http://10.0.0.5/intranet' }, { incognito: false });
  onUpdated(22, { url: 'http://100.64.0.1/cgnat' }, { incognito: false });
  onUpdated(23, { url: 'http://wiki.internal/doc' }, { incognito: false });
  onUpdated(24, { url: 'http://[fe80::1]/link' }, { incognito: false });
  onRemoved(11);
  await tick();
  assert.equal(sessionWrites.length, 0, 'pre-hydration onUpdated/onRemoved must never overwrite chrome.storage.session');

  // Release session.get -> hydrateTabHistory merges & immediately persists pruned/closed tabs, then onUpdated appends tab 20
  releaseSessionGet();
  await tick(); await tick(); await tick(); await tick();

  const finalHistory = new Map(sessionStored.idm_tab_url_history_v1 || []);
  assert.deepEqual(finalHistory.get(10), ['https://example.test/persisted-1'], 'existing tab 10 must survive wakeup race');
  assert.equal(finalHistory.has(11), false, 'tab 11 closed before hydration must be purged from session storage');
  assert.deepEqual(finalHistory.get(12), ['https://127.com/public-article'], 'private/mDNS URLs pruned while public 127.com preserved');
  assert.deepEqual(finalHistory.get(20), ['https://example.test/early-nav'], 'early navigation must be merged after hydration');
  for (const blockedTabId of [21, 22, 23, 24]) {
    assert.equal(finalHistory.has(blockedTabId), false, `private/LAN tab ${blockedTabId} must never persist in session storage`);
  }

  // Verify persisted tab 10 and early tab 20 are accepted for post-nav RECORD_VISIT while closed tab 11 is rejected
  const ok10 = await send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://example.test/persisted-1', visitedAt: 1000, activeDwellMs: 5000 },
  }, { id: 'id', tab: { id: 10, incognito: false }, frameId: 0, url: 'https://example.test/persisted-1' });
  assert.equal(ok10.ok, true);
  const ok20 = await send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://example.test/early-nav', visitedAt: 1001, activeDwellMs: 5000 },
  }, { id: 'id', tab: { id: 20, incognito: false }, frameId: 0, url: 'https://example.test/early-nav' });
  assert.equal(ok20.ok, true);
  const bad11 = await send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://example.test/closed-before-hydrate', visitedAt: 1002, activeDwellMs: 5000 },
  }, { id: 'id', tab: { id: 11, incognito: false }, frameId: 0, url: 'https://example.test/closed-before-hydrate' });
  assert.equal(bad11.reason, 'invalid_url');
});

test('R20.1 P1 #3, #6 & P2 #8: popup allows 127.com, guards isPrivate on toggleSiteBlockBtn, surfaces telemetryAuthBlocked & flush error reason, clears #result on 5s confirm timeout, and resets confirms on unrelated actions', async () => {
  let now = 5000, nextId = 0;
  const timers = new Map(), sentMessages = [], elements = new Map();
  const makeEl = id => {
    const classes = new Set();
    const el = {
      id, value: '', textContent: id === 'clearBtn' ? '清空队列' : id === 'disconnectBtn' ? '断开配对' : '',
      hidden: false, disabled: false, checked: false, className: '', placeholder: '', open: false,
      attrs: {}, listeners: {}, dataset: {}, tabIndex: 0,
      classList: {
        toggle(cls, force) {
          if (force === undefined) { if (classes.has(cls)) classes.delete(cls); else classes.add(cls); }
          else if (force) classes.add(cls);
          else classes.delete(cls);
        },
        contains(cls) { return classes.has(cls); },
      },
      setAttribute(k, v) { this.attrs[k] = v; },
      removeAttribute(k) { delete this.attrs[k]; },
      addEventListener(ev, fn) { this.listeners[ev] = fn; },
    };
    elements.set(id, el);
    return el;
  };
  for (const id of [
    'openStudioBtn', 'toggleBtn', 'toggleSiteBlockBtn', 'smartFilter', 'ambientNudge', 'saveBtn',
    'disconnectBtn', 'pairBtn', 'flushBtn', 'retryBtn', 'clearBtn', 'dietModeBar', 'endpoint',
    'apiToken', 'flushIntervalMinutes', 'minTextLength', 'blockedDomains', 'result', 'pairHint',
    'activeSiteHost', 'activeSiteBadge', 'activeSiteDesc', 'optInBanner', 'statusOrb', 'pairBadge',
    'ackCount', 'queueSize', 'blockedCount', 'lastError', 'queueState', 'dietModeHint', 'settingsDetails',
  ]) makeEl(id);

  let activeTabUrl = 'https://127.com/blog/post';
  let telemetryAuthBlocked = true;
  let flushResponse = { ok: false, reason: 'http_401', inserted: 0, duplicates: 0, failed: 0, attempted: 0, queueSize: 0 };
  const chrome = {
    runtime: {
      lastError: null,
      sendMessage(msg, cb) {
        sentMessages.push(msg);
        if (msg.type === 'GET_SETTINGS') {
          cb({ ok: true, settings: { ...core.DEFAULT_SETTINGS, enabled: true, hasApiToken: true } });
        } else if (msg.type === 'GET_STATUS') {
          cb({
            ok: true, enabled: true, paired: true, queueSize: 0, visitQueueSize: 2, feedQueueSize: 0,
            telemetryAuthBlocked, blockedCount: 0, syncing: false,
            stats: { acknowledged: 1, lastError: telemetryAuthBlocked ? 'http_401' : null },
            localDietMode: 'sync', serverDietMode: null,
          });
        } else if (msg.type === 'PAIRING_STATUS') {
          cb({ ok: true, pending: false, verificationCode: null });
        } else if (msg.type === 'FLUSH_NOW') {
          cb(flushResponse);
        } else if (msg.type === 'UPDATE_SETTINGS') {
          cb({ ok: true, settings: { ...core.DEFAULT_SETTINGS, ...msg.payload, hasApiToken: true } });
        } else if (msg.type === 'CLEAR_QUEUE') {
          cb({ ok: true, removed: 0 });
        } else cb({ ok: true });
      },
    },
    tabs: {
      query: async () => [{ id: 1, url: activeTabUrl }],
      getCurrent: async () => null,
    },
  };
  vm.runInNewContext(source('popup.js'), {
    chrome,
    window: { addEventListener() {} },
    document: { getElementById: id => elements.get(id) || null, querySelectorAll: () => [], activeElement: null },
    IDMCollector: core, URL, structuredClone, Date,
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id),
    setInterval: () => 1, clearInterval() {},
  });
  await tick(); await tick();

  // 1) Public domain 127.com is NOT misclassified as loopback
  assert.equal(elements.get('activeSiteHost').textContent, '127.com');
  assert.equal(elements.get('activeSiteBadge').textContent, '● 正常收录食材');
  assert.equal(elements.get('toggleSiteBlockBtn').hidden, false);

  // 2) telemetryAuthBlocked surfaces actionable guidance in #queueState
  assert.equal(elements.get('queueState').textContent, '采集密钥已被工作台拒绝，请重新配对或点击「重试异常」');

  // 3) FLUSH_NOW with !res.ok && res.reason shows reasons[res.reason], not "本次入库 0 篇... 待同步 0 条"
  await elements.get('flushBtn').listeners.click();
  assert.equal(elements.get('result').textContent, '采集密钥无效，请重新配对；记录仍保留');

  // 4) 5s inline-confirm auto-reset clears #result when still showing the confirm prompt
  const clearBtn = elements.get('clearBtn');
  clearBtn.listeners.click();
  assert.ok(elements.get('result').textContent.includes('再次点击「清空队列」'));
  now += 5001;
  for (const [id, t] of [...timers]) if (t.due <= now) { timers.delete(id); t.fn(); }
  assert.equal(clearBtn.textContent, '清空队列');
  assert.equal(elements.get('result').textContent, '', '5s confirm auto-reset must clear stale confirm prompt in #result');

  // 5) Clicking an unrelated action resets armed confirm state cleanly
  clearBtn.listeners.click();
  assert.equal(clearBtn.dataset.confirming, 'true');
  await elements.get('toggleBtn').listeners.click();
  assert.equal(clearBtn.dataset.confirming, undefined, 'unrelated action must disarm pending confirm');
  assert.equal(clearBtn.textContent, '清空队列');

  // 6) Second click on armed destructive button still executes CLEAR_QUEUE
  clearBtn.listeners.click();
  await clearBtn.listeners.click();
  assert.equal(sentMessages.filter(m => m.type === 'CLEAR_QUEUE').length, 1);

  // 7) Private LAN active tab cannot be added via toggleSiteBlockBtn even if invoked directly
  activeTabUrl = 'http://192.168.1.50/admin';
  telemetryAuthBlocked = false;
  await elements.get('toggleBtn').listeners.click(); // triggers refresh -> detectActiveTab picks up LAN host
  assert.equal(elements.get('activeSiteBadge').textContent, '天然隔离');
  assert.equal(elements.get('toggleSiteBlockBtn').hidden, true);
  const updatesBefore = sentMessages.filter(m => m.type === 'UPDATE_SETTINGS').length;
  await elements.get('toggleSiteBlockBtn').listeners.click();
  assert.equal(sentMessages.filter(m => m.type === 'UPDATE_SETTINGS').length, updatesBefore, 'toggleSiteBlockBtn must guard activeTabInfo.isPrivate');
});

test('v0.6.0 Stage B #1: sanitizeGrantedMatches drops loopback & private origins while keeping public domains including 127.com', async () => {
  const w = await worker({
    grantedOrigins: [
      'http://127.0.0.1/*',
      'https://127.0.0.1/*',
      'http://localhost/*',
      'https://localhost/*',
      'http://sub.localhost/*',
      'http://[::1]/*',
      'https://[::1]/*',
      'http://0.0.0.0/*',
      'https://0.0.0.0/*',
      'http://192.168.1.10/*',
      'http://printer.local/*',
      'https://127.com/*',
      'https://example.test/*',
    ],
  });
  const state = await w.send({ type: 'GET_PERMISSION_STATE', payload: { url: 'https://127.com/blog' } }, w.popup);
  assert.equal(state.ok, true);
  assert.deepEqual(structuredClone(state.grantedOrigins), ['https://127.com/*', 'https://example.test/*']);
  assert.equal(state.activeTabGranted, true);
  assert.equal(state.activeTabExactGrant, true);
  assert.equal(state.hasAllSitesPermission, false);
  const reg = w.registeredScripts.get('idm-collector-content');
  assert.ok(reg, 'dynamic content script must register for sanitized non-loopback origins');
  assert.deepEqual(structuredClone(reg.matches), ['https://127.com/*', 'https://example.test/*']);
});

test('v0.6.0 Stage B #2: onInstalled (install/update) and onStartup re-register surviving origins with persistAcrossSessions, allFrames:false, and all 10 LOOPBACK_EXCLUDES', async () => {
  const w = await worker({
    grantedOrigins: [
      'http://127.0.0.1/*',
      'http://localhost/*',
      'http://[::1]/*',
      'https://example.test/*',
      'https://docs.python.org/*',
    ],
  });
  const expectedExcludes = [
    'http://localhost/*', 'https://localhost/*',
    'http://*.localhost/*', 'https://*.localhost/*',
    'http://127.0.0.1/*', 'https://127.0.0.1/*',
    'http://[::1]/*', 'https://[::1]/*',
    'http://0.0.0.0/*', 'https://0.0.0.0/*',
  ];
  // Simulate extension upgrade wiping previous registration, then firing install + update + startup concurrently
  w.registeredScripts.clear();
  w.scriptOps.length = 0;
  w.fireInstalled({ reason: 'install' });
  w.fireInstalled({ reason: 'update' });
  w.fireStartup();
  await tick(); await tick(); await tick(); await tick();

  const reg = w.registeredScripts.get('idm-collector-content');
  assert.ok(reg, 'surviving granted origins must be re-registered on install/update/startup');
  assert.equal(reg.id, 'idm-collector-content');
  assert.deepEqual(reg.matches, ['https://docs.python.org/*', 'https://example.test/*']);
  assert.deepEqual(reg.excludeMatches, expectedExcludes);
  assert.deepEqual(reg.js, ['readability.js', 'content.js']);
  assert.equal(reg.runAt, 'document_idle');
  assert.equal(reg.allFrames, false);
  assert.equal(reg.persistAcrossSessions, true);
  assert.equal(w.scriptOps.filter(o => o.op === 'register').length, 1, 'serialized sync must register once without duplicate ID race');
  assert.ok(w.scriptOps.filter(o => o.op === 'update').length >= 1, 'subsequent syncs update idempotently');
});

test('v0.6.0 Stage B #3: permissions.onRemoved shrinks/unregisters dynamic scripts and evicts revoked-origin URLs from tabUrlHistory so stale RECORD_VISIT and RECORD_FEED return invalid_url', async () => {
  const mockFetch = async () => ({ ok: true, status: 200, text: async () => JSON.stringify({ recorded: 1 }) });
  const w = await worker({
    grantedOrigins: [
      'http://127.0.0.1/*',
      'https://example.test/*',
      'https://www.zhihu.com/*',
    ],
    fetchImpl: mockFetch,
  });
  await w.send({ type: 'UPDATE_SETTINGS', payload: { enabled: true, apiToken: 't'.repeat(43) } }, w.popup);

  // Seed tabUrlHistory with both example.test and zhihu.com URLs
  w.setTabUrl('https://example.test/article-1');
  assert.equal((await w.send({ type: 'CAN_COLLECT' }, w.content)).allowed, true);
  w.setTabUrl('https://www.zhihu.com/hot');
  const zhihuSender = { ...w.content, tab: { id: 2, incognito: false }, url: 'https://www.zhihu.com/hot' };
  assert.equal((await w.send({ type: 'CAN_COLLECT' }, zhihuSender)).feedMode, true);

  // Revoke https://example.test/* while keeping https://www.zhihu.com/*
  w.firePermRemoved({ origins: ['https://example.test/*'] });
  await tick(); await tick(); await tick(); await tick();

  const shrunk = w.registeredScripts.get('idm-collector-content');
  assert.deepEqual(shrunk?.matches, ['https://www.zhihu.com/*'], 'dynamic registration must shrink to remaining origin');

  // Stale RECORD_VISIT for revoked origin fails closed with invalid_url even while navigated away
  w.setTabUrl('about:blank');
  const revokedVisit = await w.send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://example.test/article-1', visitedAt: 1000, activeDwellMs: 8000 },
  }, w.content);
  assert.equal(revokedVisit.reason, 'invalid_url', 'revoked-origin RECORD_VISIT must fail closed with invalid_url');

  // Remaining granted origin still succeeds for post-navigation RECORD_FEED
  const stillAllowedFeed = await w.send({
    type: 'RECORD_FEED',
    payload: { url: 'https://www.zhihu.com/hot', channel: 'soc', startedAt: 2000, activeDwellMs: 8000, scrollBursts: 2 },
  }, zhihuSender);
  assert.equal(stillAllowedFeed.ok, true, 'non-revoked origin RECORD_FEED must remain valid');

  // Revoke the final external origin -> script must be completely unregistered and RECORD_FEED fails closed
  w.firePermRemoved({ origins: ['https://www.zhihu.com/*'] });
  await tick(); await tick(); await tick(); await tick();
  assert.equal(w.registeredScripts.has('idm-collector-content'), false, 'zero granted origins must unregister dynamic content script');

  const revokedFeed = await w.send({
    type: 'RECORD_FEED',
    payload: { url: 'https://www.zhihu.com/hot', channel: 'soc', startedAt: 3000, activeDwellMs: 9000, scrollBursts: 3 },
  }, zhihuSender);
  assert.equal(revokedFeed.reason, 'invalid_url', 'revoked-origin RECORD_FEED must fail closed with invalid_url');

  // Verify persisted session tabUrlHistory has zero revoked URLs remaining
  const persisted = w.sessionStored.idm_tab_url_history_v1 || [];
  assert.equal(persisted.length, 0, 'revoked origins must be purged from persisted session tabUrlHistory');
});

test('v0.6.0 Stage B #4: SYNC_PERMISSIONS executeScript never fires for loopback, private LAN, incognito, chrome://, or ungranted tabs', async () => {
  const w = await worker({
    grantedOrigins: [
      'http://127.0.0.1/*',
      'http://localhost/*',
      'https://granted.example/*',
    ],
  });

  const forbiddenTabs = [
    { id: 10, url: 'http://127.0.0.1:8000/', incognito: false },
    { id: 11, url: 'http://localhost:5173/dashboard', incognito: false },
    { id: 12, url: 'http://[::1]:8000/', incognito: false },
    { id: 13, url: 'http://192.168.1.1/admin', incognito: false },
    { id: 14, url: 'https://granted.example/secret', incognito: true },
    { id: 15, url: 'chrome://extensions/', incognito: false },
    { id: 16, url: 'https://ungranted.example/article', incognito: false },
  ];
  for (const tab of forbiddenTabs) {
    w.setTabState(tab);
    const res = await w.send({ type: 'SYNC_PERMISSIONS', payload: { injectActiveTab: true, tabId: tab.id, url: tab.url } }, w.popup);
    assert.equal(res.ok, true);
    assert.equal(res.injected, false, `executeScript must NOT fire for ${tab.url} (incognito=${tab.incognito})`);
  }
  assert.equal(w.executeCalls.length, 0);

  // Content message cannot trigger SYNC_PERMISSIONS or GET_PERMISSION_STATE
  assert.equal((await w.send({ type: 'SYNC_PERMISSIONS', payload: { injectActiveTab: true } }, w.content)).reason, 'unauthorized');
  assert.equal((await w.send({ type: 'GET_PERMISSION_STATE' }, w.content)).reason, 'unauthorized');

  // Granted non-loopback non-incognito tab injects once with allFrames: false and ['readability.js', 'content.js']
  w.setTabState({ id: 17, url: 'https://granted.example/essay', incognito: false });
  const okRes = await w.send({ type: 'SYNC_PERMISSIONS', payload: { injectActiveTab: true, tabId: 17, url: 'https://granted.example/essay' } }, w.popup);
  assert.equal(okRes.ok, true);
  assert.equal(okRes.injected, true);
  assert.equal(w.executeCalls.length, 1);
  assert.deepEqual(w.executeCalls[0], {
    target: { tabId: 17, allFrames: false },
    files: ['readability.js', 'content.js'],
  });
});

test('v0.6.0 Stage B #5: content.js __idmCollectorMounted prevents double-injection and resets on teardown', async () => {
  let observerCount = 0, intervalCount = 0, msgListenerCount = 0, intervalFn = null;
  const requests = [];
  const chrome = {
    runtime: {
      id: 'id',
      onMessage: { addListener() { msgListenerCount++; }, removeListener() {} },
      sendMessage: (msg, cb) => { requests.push(msg); cb({ ok: true, enabled: false, allowed: true }); },
    },
  };
  const document = {
    visibilityState: 'visible', title: 'Guard Test', documentElement: { lang: 'en' },
    querySelector: () => null, cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => null }),
    addEventListener() {}, removeEventListener() {},
  };
  const sandbox = vm.createContext({
    chrome, location: { href: 'https://example.test/double' }, document, navigator: { language: 'en' },
    window: { addEventListener() {}, removeEventListener() {} },
    MutationObserver: class { constructor() { observerCount++; } observe() {} disconnect() {} },
    setTimeout: () => 1, clearTimeout() {},
    setInterval: fn => { intervalCount++; intervalFn = fn; return intervalCount; },
    clearInterval() {},
  });
  const code = source('content.js');
  vm.runInContext(code, sandbox);
  vm.runInContext(code, sandbox);

  assert.equal(sandbox.__idmCollectorMounted, true);
  assert.equal(observerCount, 1, 'second injection must not mount a duplicate MutationObserver');
  assert.equal(intervalCount, 1, 'second injection must not mount a duplicate poll interval');
  assert.equal(msgListenerCount, 1, 'second injection must not add a duplicate runtime message listener');

  // Context invalidation triggers teardown() and clears __idmCollectorMounted
  delete chrome.runtime.id;
  intervalFn();
  assert.equal(sandbox.__idmCollectorMounted, false, 'teardown must reset __idmCollectorMounted');
});

test('v0.6.0 Stage B popup UX: two-button consent, denial handling, zero-grant toggle truth, activeSiteCard grant/revoke, and wildcard summary', async () => {
  const sentMessages = [], permissionCalls = [], removedCalls = [], elements = new Map();
  const makeEl = id => {
    const classes = new Set();
    const el = {
      id, value: '', textContent: '', hidden: false, disabled: false, checked: false,
      className: '', placeholder: '', open: false, attrs: {}, listeners: {}, dataset: {}, tabIndex: 0,
      focused: false,
      focus() { this.focused = true; },
      classList: {
        toggle(cls, force) {
          if (force === undefined) { if (classes.has(cls)) classes.delete(cls); else classes.add(cls); }
          else if (force) classes.add(cls);
          else classes.delete(cls);
        },
        contains(cls) { return classes.has(cls); },
      },
      setAttribute(k, v) { this.attrs[k] = v; },
      removeAttribute(k) { delete this.attrs[k]; },
      addEventListener(ev, fn) { this.listeners[ev] = fn; },
    };
    elements.set(id, el);
    return el;
  };
  for (const id of [
    'openStudioBtn', 'toggleBtn', 'toggleSiteBlockBtn', 'grantCurrentSiteBtn', 'grantAllSitesBtn',
    'grantSiteBtn', 'revokeSiteBtn', 'managePermsBtn', 'revokeAllPermsBtn', 'optInScopeNote',
    'permScopeSummary', 'smartFilter', 'ambientNudge', 'saveBtn', 'disconnectBtn', 'pairBtn',
    'flushBtn', 'retryBtn', 'clearBtn', 'dietModeBar', 'endpoint', 'apiToken',
    'flushIntervalMinutes', 'minTextLength', 'blockedDomains', 'result', 'pairHint',
    'activeSiteHost', 'activeSiteBadge', 'activeSiteDesc', 'optInBanner', 'statusOrb', 'pairBadge',
    'ackCount', 'queueSize', 'blockedCount', 'lastError', 'queueState', 'dietModeHint', 'settingsDetails',
  ]) makeEl(id);

  let enabled = false;
  let nextGrantResult = false;
  let grantedOrigins = ['http://127.0.0.1/*'];
  const activeTab = { id: 33, url: 'https://reading.example/essay' };

  const chrome = {
    runtime: {
      id: 'ext-id',
      lastError: null,
      sendMessage(msg, cb) {
        sentMessages.push(msg);
        if (msg.type === 'GET_SETTINGS') {
          cb({ ok: true, settings: { ...core.DEFAULT_SETTINGS, enabled, hasApiToken: false } });
        } else if (msg.type === 'GET_STATUS') {
          cb({
            ok: true, enabled, paired: false, queueSize: 0, visitQueueSize: 0, feedQueueSize: 0,
            blockedCount: 0, syncing: false, stats: { acknowledged: 0, lastError: null },
            localDietMode: 'sync', serverDietMode: null,
          });
        } else if (msg.type === 'UPDATE_SETTINGS') {
          if (typeof msg.payload?.enabled === 'boolean') enabled = msg.payload.enabled;
          cb({ ok: true, settings: { ...core.DEFAULT_SETTINGS, enabled, hasApiToken: false } });
        } else if (msg.type === 'SYNC_PERMISSIONS') {
          cb({ ok: true, grantedOrigins: grantedOrigins.filter(o => !o.includes('127.0.0.1')), injected: true });
        } else if (msg.type === 'PAIRING_STATUS') {
          cb({ ok: true, pending: false, verificationCode: null });
        } else cb({ ok: true });
      },
    },
    permissions: {
      getAll(cb) { cb({ origins: [...grantedOrigins] }); },
      request(opts, cb) {
        permissionCalls.push(structuredClone(opts));
        if (nextGrantResult) {
          for (const o of opts.origins || []) {
            if (!grantedOrigins.includes(o)) grantedOrigins.push(o);
          }
        }
        cb(nextGrantResult);
      },
      remove(opts, cb) {
        removedCalls.push(structuredClone(opts));
        grantedOrigins = grantedOrigins.filter(o => !(opts.origins || []).includes(o));
        cb(true);
      },
    },
    tabs: {
      query: async () => [activeTab],
      getCurrent: async () => null,
      create: async () => {},
    },
  };
  vm.runInNewContext(source('popup.js'), {
    chrome,
    window: { addEventListener() {} },
    document: { getElementById: id => elements.get(id) || null, querySelectorAll: () => [], activeElement: null },
    IDMCollector: core, URL, structuredClone, Date,
    setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  });
  await tick(); await tick(); await tick();

  // Initial zero-grant state
  assert.equal(elements.get('optInBanner').hidden, false);
  assert.equal(elements.get('activeSiteBadge').textContent, '尚未授权此站');
  assert.equal(elements.get('grantSiteBtn').hidden, false);
  assert.equal(elements.get('revokeSiteBtn').hidden, true);
  assert.equal(elements.get('permScopeSummary').textContent, '尚未授权');
  assert.equal(elements.get('grantCurrentSiteBtn').disabled, false);
  assert.equal(elements.get('grantAllSitesBtn').disabled, false);

  // Clicking toggleBtn with zero grants keeps optInBanner visible and never enables/claims normal recording
  await elements.get('toggleBtn').listeners.click();
  assert.equal(enabled, false);
  assert.equal(elements.get('optInBanner').hidden, false);
  assert.equal(elements.get('activeSiteBadge').textContent, '尚未授权此站');

  // Denial on single-site grant stays disabled with calm feedback
  nextGrantResult = false;
  await elements.get('grantCurrentSiteBtn').listeners.click();
  assert.deepEqual(permissionCalls[0], { origins: ['https://reading.example/*'] });
  assert.equal(enabled, false);
  assert.ok(elements.get('result').textContent.includes('未授予网站访问权限'));

  // Approval on single-site grant enables collection, invokes SYNC_PERMISSIONS, hides banner, shows revokeSiteBtn
  nextGrantResult = true;
  await elements.get('grantCurrentSiteBtn').listeners.click();
  assert.equal(enabled, true);
  assert.equal(elements.get('optInBanner').hidden, true);
  assert.equal(elements.get('activeSiteBadge').textContent, '● 正常收录食材');
  assert.equal(elements.get('revokeSiteBtn').hidden, false);
  assert.equal(elements.get('permScopeSummary').textContent, '已授权 1 个站点');
  assert.ok(sentMessages.some(m => m.type === 'SYNC_PERMISSIONS' && m.payload?.injectActiveTab === true && m.payload?.tabId === 33));

  // Per-site revoke calls chrome.permissions.remove and returns to ungranted state
  await elements.get('revokeSiteBtn').listeners.click();
  assert.deepEqual(removedCalls[0], { origins: ['https://reading.example/*'] });
  assert.equal(elements.get('activeSiteBadge').textContent, '尚未授权此站');
  assert.equal(elements.get('optInBanner').hidden, false);

  // Wildcard all-sites grant hides per-site revoke button and shows all-sites summary
  nextGrantResult = true;
  await elements.get('grantAllSitesBtn').listeners.click();
  assert.deepEqual(permissionCalls[permissionCalls.length - 1], { origins: ['http://*/*', 'https://*/*'] });
  assert.equal(elements.get('revokeSiteBtn').hidden, true, 'wildcard grant must not offer broken per-site remove');
  assert.equal(elements.get('permScopeSummary').textContent, '已授权全部 HTTP(S) 网页');
});

test('F3 P0-1: toolbar-popup close intent fulfillment in permissions.onAdded (in-memory, SW restart, expiry, SYNC_PERMISSIONS clear, and synchronous popup ordering)', async () => {
  // 1) Popup sends PREPARE_GRANT_INTENT synchronously BEFORE calling chrome.permissions.request (zero await)
  {
    const order = [], elements = new Map();
    const makeEl = id => {
      const classes = new Set();
      const el = {
        id, value: '', textContent: '', hidden: false, disabled: false, checked: false,
        className: '', placeholder: '', open: false, attrs: {}, listeners: {}, dataset: {}, tabIndex: 0,
        focus() {},
        classList: {
          toggle(cls, force) {
            if (force === undefined) { if (classes.has(cls)) classes.delete(cls); else classes.add(cls); }
            else if (force) classes.add(cls);
            else classes.delete(cls);
          },
          contains(cls) { return classes.has(cls); },
        },
        setAttribute(k, v) { this.attrs[k] = v; },
        removeAttribute(k) { delete this.attrs[k]; },
        addEventListener(ev, fn) { this.listeners[ev] = fn; },
      };
      elements.set(id, el);
      return el;
    };
    for (const id of [
      'openStudioBtn', 'toggleBtn', 'toggleSiteBlockBtn', 'grantCurrentSiteBtn', 'grantAllSitesBtn',
      'grantSiteBtn', 'revokeSiteBtn', 'managePermsBtn', 'revokeAllPermsBtn', 'optInScopeNote',
      'permScopeSummary', 'smartFilter', 'ambientNudge', 'saveBtn', 'disconnectBtn', 'pairBtn',
      'flushBtn', 'retryBtn', 'clearBtn', 'dietModeBar', 'endpoint', 'apiToken',
      'flushIntervalMinutes', 'minTextLength', 'blockedDomains', 'result', 'pairHint',
      'activeSiteHost', 'activeSiteBadge', 'activeSiteDesc', 'optInBanner', 'statusOrb', 'pairBadge',
      'ackCount', 'queueSize', 'blockedCount', 'lastError', 'queueState', 'dietModeHint', 'settingsDetails',
    ]) makeEl(id);

    let intentPayload = null;
    const chrome = {
      runtime: {
        id: 'ext-id',
        lastError: null,
        sendMessage(msg, cb) {
          if (msg.type === 'PREPARE_GRANT_INTENT') {
            order.push('PREPARE_GRANT_INTENT');
            intentPayload = structuredClone(msg.payload);
            chrome.runtime.lastError = { message: 'simulated harmless error' };
            cb?.();
            chrome.runtime.lastError = null;
            return;
          }
          if (msg.type === 'GET_SETTINGS') cb({ ok: true, settings: { ...core.DEFAULT_SETTINGS, enabled: false, hasApiToken: false } });
          else if (msg.type === 'GET_STATUS') cb({
            ok: true, enabled: false, paired: false, queueSize: 0, visitQueueSize: 0, feedQueueSize: 0,
            blockedCount: 0, syncing: false, stats: { acknowledged: 0, lastError: null },
            localDietMode: 'sync', serverDietMode: null,
          });
          else if (msg.type === 'PAIRING_STATUS') cb({ ok: true, pending: false, verificationCode: null });
          else cb({ ok: true });
        },
      },
      permissions: {
        getAll(cb) { cb({ origins: ['http://127.0.0.1/*'] }); },
        request(opts, _cb) {
          order.push('permissions.request:' + opts.origins.join(','));
          // Simulate Windows Chrome destroying toolbar popup -> callback never fires!
        },
      },
      tabs: { query: async () => [{ id: 88, url: 'https://reading.example/article' }], getCurrent: async () => null },
    };
    vm.runInNewContext(source('popup.js'), {
      chrome,
      window: { addEventListener() {} },
      document: { getElementById: id => elements.get(id) || null, querySelectorAll: () => [], activeElement: null },
      IDMCollector: core, URL, structuredClone, Date,
      setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
    });
    await tick(); await tick(); await tick();

    // Invoke synchronously and assert both calls happened BEFORE any microtask yield!
    elements.get('grantCurrentSiteBtn').listeners.click();
    assert.deepEqual(order, ['PREPARE_GRANT_INTENT', 'permissions.request:https://reading.example/*']);
    assert.deepEqual(intentPayload, {
      origins: ['https://reading.example/*'],
      tabId: 88,
      enableIfPaused: true,
    });
  }

  // 2) Background fulfills in-memory intent on permissions.onAdded even if popup closed and never sent UPDATE_SETTINGS/SYNC_PERMISSIONS
  {
    let now = 500000;
    class Clock extends Date { static now() { return now; } }
    const w = await worker({
      grantedOrigins: ['http://127.0.0.1/*'],
      tabState: { id: 88, url: 'https://reading.example/article', incognito: false },
      openTabs: [{ id: 88, url: 'https://reading.example/article' }],
      DateImpl: Clock,
    });
    // Content script cannot call PREPARE_GRANT_INTENT
    assert.equal((await w.send({ type: 'PREPARE_GRANT_INTENT', payload: { origins: ['https://reading.example/*'] } }, w.content)).reason, 'unauthorized');
    // Invalid payloads rejected
    assert.equal((await w.send({ type: 'PREPARE_GRANT_INTENT', payload: { origins: [] } }, w.popup)).reason, 'invalid_message');
    assert.equal((await w.send({ type: 'PREPARE_GRANT_INTENT', payload: { origins: ['http://127.0.0.1/*'] } }, w.popup)).reason, 'invalid_url');
    assert.equal((await w.send({ type: 'PREPARE_GRANT_INTENT', payload: { origins: ['https://reading.example/*'], tabId: -1 } }, w.popup)).reason, 'invalid_message');
    assert.equal((await w.send({ type: 'PREPARE_GRANT_INTENT', payload: { origins: ['https://reading.example/*'], enableIfPaused: 'yes' } }, w.popup)).reason, 'invalid_message');

    // Popup stores intent synchronously before toolbar popup closes
    const prep = await w.send({
      type: 'PREPARE_GRANT_INTENT',
      payload: { origins: ['https://reading.example/*'], tabId: 88, enableIfPaused: true },
    }, w.popup);
    assert.equal(prep.ok, true);
    assert.equal(w.sessionStored.idm_pending_grant_intent_v1?.tabId, 88);
    assert.equal(w.sessionStored.idm_pending_grant_intent_v1?.expiresAt, now + 60000);
    assert.equal((await w.send({ type: 'GET_STATUS' }, w.popup)).enabled, false);

    // Chrome native permission prompt approves -> permissions.onAdded fires while popup is GONE
    w.firePermAdded({ origins: ['https://reading.example/*'] });
    await tick(); await tick(); await tick(); await tick(); await tick();

    assert.equal(w.sessionStored.idm_pending_grant_intent_v1, undefined, 'consumed intent must be cleared from session storage');
    assert.equal((await w.send({ type: 'GET_STATUS' }, w.popup)).enabled, true, 'permissions.onAdded must auto-enable when intent.enableIfPaused is true');
    assert.ok(w.alarmCreates.some(a => a.name === 'idm_flush_alarm'), 'permissions.onAdded must ensure flush alarm');
    assert.deepEqual(w.registeredScripts.get('idm-collector-content')?.matches, ['https://reading.example/*']);
    assert.equal(w.executeCalls.length, 1, 'permissions.onAdded must inject saved tabId');
    assert.deepEqual(w.executeCalls[0], { target: { tabId: 88, allFrames: false }, files: ['readability.js', 'content.js'] });
    assert.ok(w.notifyCalls.some(c => c.tabId === 88 && c.payload?.type === 'COLLECTION_SETTINGS_CHANGED'));

    // Second onAdded must NOT double-consume or re-inject
    w.firePermAdded({ origins: ['https://reading.example/*'] });
    await tick(); await tick(); await tick();
    assert.equal(w.executeCalls.length, 1, 'intent must not be double-consumed');
  }

  // 3) Simulated SW restart loads intent from chrome.storage.session, handles *://*/* expansion, ignores expired intents, and clears on SYNC_PERMISSIONS
  {
    let now = 600000;
    class Clock extends Date { static now() { return now; } }
    const wRestart = await worker({
      grantedOrigins: ['http://127.0.0.1/*'],
      sessionStored: {
        idm_pending_grant_intent_v1: {
          origins: ['http://*/*', 'https://*/*'],
          tabId: 77,
          enableIfPaused: true,
          expiresAt: now + 30000,
        },
      },
      tabState: { id: 77, url: 'https://essay.example/longread', incognito: false },
      openTabs: [{ id: 77, url: 'https://essay.example/longread' }],
      DateImpl: Clock,
    });
    wRestart.firePermAdded({ origins: ['*://*/*'] });
    await tick(); await tick(); await tick(); await tick(); await tick();
    assert.equal((await wRestart.send({ type: 'GET_STATUS' }, wRestart.popup)).enabled, true, 'restarted SW must load session intent and enable');
    assert.equal(wRestart.executeCalls.length, 1);
    assert.equal(wRestart.executeCalls[0].target.tabId, 77);
    assert.equal(wRestart.sessionStored.idm_pending_grant_intent_v1, undefined);

    // Expired intent must be cleared and NOT auto-enable or inject
    const wExpired = await worker({
      grantedOrigins: ['http://127.0.0.1/*'],
      sessionStored: {
        idm_pending_grant_intent_v1: {
          origins: ['https://reading.example/*'],
          tabId: 91,
          enableIfPaused: true,
          expiresAt: now - 1,
        },
      },
      tabState: { id: 91, url: 'https://reading.example/p', incognito: false },
      DateImpl: Clock,
    });
    wExpired.firePermAdded({ origins: ['https://reading.example/*'] });
    await tick(); await tick(); await tick(); await tick();
    assert.equal((await wExpired.send({ type: 'GET_STATUS' }, wExpired.popup)).enabled, false, 'expired intent must not auto-enable');
    assert.equal(wExpired.executeCalls.length, 0, 'expired intent must not inject');
    assert.equal(wExpired.sessionStored.idm_pending_grant_intent_v1, undefined, 'expired intent must be removed from session storage');

    // SYNC_PERMISSIONS clears pending intent cleanly so a later onAdded does not re-enable/re-inject
    const wSync = await worker({
      grantedOrigins: ['http://127.0.0.1/*'],
      tabState: { id: 92, url: 'https://reading.example/p2', incognito: false },
      DateImpl: Clock,
    });
    await wSync.send({
      type: 'PREPARE_GRANT_INTENT',
      payload: { origins: ['https://reading.example/*'], tabId: 92, enableIfPaused: true },
    }, wSync.popup);
    assert.ok(wSync.sessionStored.idm_pending_grant_intent_v1);
    await wSync.send({ type: 'SYNC_PERMISSIONS', payload: { url: 'https://reading.example/p2' } }, wSync.popup);
    assert.equal(wSync.sessionStored.idm_pending_grant_intent_v1, undefined, 'SYNC_PERMISSIONS must clear pending intent');
    wSync.firePermAdded({ origins: ['https://reading.example/*'] });
    await tick(); await tick(); await tick();
    assert.equal((await wSync.send({ type: 'GET_STATUS' }, wSync.popup)).enabled, false);
    assert.equal(wSync.executeCalls.length, 0);
  }
});

test('F3 P1-1: content.js missing document.documentElement or init exception calls teardown and un-wedges __idmCollectorMounted', async () => {
  let removedMsgListeners = 0, removedDocListeners = 0, removedWinListeners = 0, observerAttempts = 0;
  let throwOnObserve = true;
  const chrome = {
    runtime: {
      id: 'id',
      onMessage: { addListener() {}, removeListener() { removedMsgListeners++; } },
      sendMessage: (_msg, cb) => cb({ ok: true, enabled: false, allowed: true }),
    },
  };
  const doc = {
    visibilityState: 'visible', title: 'Early Fail', documentElement: null,
    querySelector: () => null, cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => null }),
    addEventListener() {}, removeEventListener() { removedDocListeners++; },
  };
  const sandbox = vm.createContext({
    chrome, location: { href: 'https://example.test/early' }, document: doc, navigator: { language: 'en' },
    window: { addEventListener() {}, removeEventListener() { removedWinListeners++; } },
    MutationObserver: class {
      observe() {
        observerAttempts++;
        if (throwOnObserve) throw new Error('DOM not ready');
      }
      disconnect() {}
    },
    setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  });
  const code = source('content.js');

  // 1) Missing document.documentElement un-wedges __idmCollectorMounted immediately
  vm.runInContext(code, sandbox);
  assert.equal(sandbox.__idmCollectorMounted, false, 'missing documentElement must reset __idmCollectorMounted');
  assert.equal(observerAttempts, 0);

  // 2) Exception thrown during initialization (e.g., MutationObserver.observe) calls teardown and resets __idmCollectorMounted
  doc.documentElement = { lang: 'en' };
  vm.runInContext(code, sandbox);
  assert.equal(observerAttempts, 1);
  assert.equal(sandbox.__idmCollectorMounted, false, 'init exception must tear down and reset __idmCollectorMounted');
  assert.ok(removedMsgListeners >= 1 && removedDocListeners >= 1 && removedWinListeners >= 1);

  // 3) Retry succeeds cleanly once DOM is ready
  throwOnObserve = false;
  vm.runInContext(code, sandbox);
  assert.equal(observerAttempts, 2);
  assert.equal(sandbox.__idmCollectorMounted, true, 'subsequent injection must succeed after earlier init failure');
});

test('F3 P1-2: sanitizeGrantedMatches and sanitizeGrantedOrigins reject ports/userinfo, canonicalize hostnames, and expand *://*/* and <all_urls>', async () => {
  const dirtyOrigins = [
    'https://example.test:8443/*',
    'http://example.test:80/*',
    'https://user@example.test/*',
    'https://user:pass@example.test/*',
    'HTTPS://EXAMPLE.TEST./*',
    'https://example.test/*',
    'https://*.Sub.Example.Test./*',
    'https://[2001:DB8::1]/*',
    'http://LOCALHOST./*',
    'http://*.LOCALHOST/*',
    'http://[::1]/*',
    'http://192.168.1.5/*',
    'http://printer.local/*',
  ];
  const expectedClean = [
    'https://*.sub.example.test/*',
    'https://[2001:db8::1]/*',
    'https://example.test/*',
  ];

  // Background sanitizeGrantedMatches
  const w = await worker({ grantedOrigins: dirtyOrigins });
  const state = await w.send({ type: 'GET_PERMISSION_STATE', payload: { url: 'https://example.test/read' } }, w.popup);
  assert.deepEqual(structuredClone(state.grantedOrigins), expectedClean);
  assert.deepEqual(structuredClone(w.registeredScripts.get('idm-collector-content')?.matches), expectedClean);
  assert.equal(state.activeTabGranted, true);

  // Background expansion of *://*/* and <all_urls>
  for (const wildcard of ['*://*/*', '<all_urls>']) {
    const wAll = await worker({ grantedOrigins: [wildcard] });
    const stAll = await wAll.send({ type: 'GET_PERMISSION_STATE', payload: { url: 'https://any.example/' } }, wAll.popup);
    assert.deepEqual(structuredClone(stAll.grantedOrigins), ['http://*/*', 'https://*/*']);
    assert.equal(stAll.hasAllSitesPermission, true);
    assert.deepEqual(structuredClone(wAll.registeredScripts.get('idm-collector-content')?.matches), ['http://*/*', 'https://*/*']);
  }

  // Popup sanitizeGrantedOrigins parity
  const elements = new Map();
  const makeEl = id => {
    const el = {
      id, value: '', textContent: '', hidden: false, disabled: false, checked: false,
      className: '', placeholder: '', open: false, attrs: {}, listeners: {}, dataset: {}, tabIndex: 0,
      focus() {}, classList: { toggle() {}, contains: () => false },
      setAttribute() {}, removeAttribute() {}, addEventListener(ev, fn) { this.listeners[ev] = fn; },
    };
    elements.set(id, el);
    return el;
  };
  for (const id of [
    'openStudioBtn', 'toggleBtn', 'toggleSiteBlockBtn', 'grantCurrentSiteBtn', 'grantAllSitesBtn',
    'grantSiteBtn', 'revokeSiteBtn', 'managePermsBtn', 'revokeAllPermsBtn', 'optInScopeNote',
    'permScopeSummary', 'smartFilter', 'ambientNudge', 'saveBtn', 'disconnectBtn', 'pairBtn',
    'flushBtn', 'retryBtn', 'clearBtn', 'dietModeBar', 'endpoint', 'apiToken',
    'flushIntervalMinutes', 'minTextLength', 'blockedDomains', 'result', 'pairHint',
    'activeSiteHost', 'activeSiteBadge', 'activeSiteDesc', 'optInBanner', 'statusOrb', 'pairBadge',
    'ackCount', 'queueSize', 'blockedCount', 'lastError', 'queueState', 'dietModeHint', 'settingsDetails',
  ]) makeEl(id);

  let popupOrigins = [...dirtyOrigins];
  const chrome = {
    runtime: {
      id: 'ext-id', lastError: null,
      sendMessage(msg, cb) {
        if (msg.type === 'GET_SETTINGS') cb({ ok: true, settings: { ...core.DEFAULT_SETTINGS, enabled: true, hasApiToken: false } });
        else if (msg.type === 'GET_STATUS') cb({
          ok: true, enabled: true, paired: false, queueSize: 0, visitQueueSize: 0, feedQueueSize: 0,
          blockedCount: 0, syncing: false, stats: { acknowledged: 0, lastError: null },
          localDietMode: 'sync', serverDietMode: null,
        });
        else if (msg.type === 'PAIRING_STATUS') cb({ ok: true, pending: false, verificationCode: null });
        else cb({ ok: true });
      },
    },
    permissions: { getAll(cb) { cb({ origins: [...popupOrigins] }); } },
    tabs: { query: async () => [{ id: 1, url: 'https://example.test/read' }], getCurrent: async () => null },
  };
  vm.runInNewContext(source('popup.js'), {
    chrome, window: { addEventListener() {} },
    document: { getElementById: id => elements.get(id) || null, querySelectorAll: () => [], activeElement: null },
    IDMCollector: core, URL, structuredClone, Date,
    setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  });
  await tick(); await tick(); await tick();
  assert.equal(elements.get('permScopeSummary').textContent, '已授权 3 个站点', 'ports/userinfo/loopback dropped and uppercase deduplicated to 3 clean entries');
  assert.equal(elements.get('activeSiteBadge').textContent, '● 正常收录食材');
});

test('F3 P1-3 & P2-2: popup handles SYNC_PERMISSIONS injected:false/error, removeOrigins false/partial, paused-with-all-sites optInScopeNote, and partial wildcard summary', async () => {
  const elements = new Map();
  const makeEl = id => {
    const classes = new Set();
    const el = {
      id, value: '', textContent: id === 'revokeAllPermsBtn' ? '撤销全部' : '',
      hidden: false, disabled: false, checked: false, className: '', placeholder: '', open: false,
      attrs: {}, listeners: {}, dataset: {}, tabIndex: 0, focus() {},
      classList: {
        toggle(cls, force) {
          if (force === undefined) { if (classes.has(cls)) classes.delete(cls); else classes.add(cls); }
          else if (force) classes.add(cls);
          else classes.delete(cls);
        },
        contains(cls) { return classes.has(cls); },
      },
      setAttribute(k, v) { this.attrs[k] = v; },
      removeAttribute(k) { delete this.attrs[k]; },
      addEventListener(ev, fn) { this.listeners[ev] = fn; },
    };
    elements.set(id, el);
    return el;
  };
  for (const id of [
    'openStudioBtn', 'toggleBtn', 'toggleSiteBlockBtn', 'grantCurrentSiteBtn', 'grantAllSitesBtn',
    'grantSiteBtn', 'revokeSiteBtn', 'managePermsBtn', 'revokeAllPermsBtn', 'optInScopeNote',
    'permScopeSummary', 'smartFilter', 'ambientNudge', 'saveBtn', 'disconnectBtn', 'pairBtn',
    'flushBtn', 'retryBtn', 'clearBtn', 'dietModeBar', 'endpoint', 'apiToken',
    'flushIntervalMinutes', 'minTextLength', 'blockedDomains', 'result', 'pairHint',
    'activeSiteHost', 'activeSiteBadge', 'activeSiteDesc', 'optInBanner', 'statusOrb', 'pairBadge',
    'ackCount', 'queueSize', 'blockedCount', 'lastError', 'queueState', 'dietModeHint', 'settingsDetails',
  ]) makeEl(id);

  let enabled = false;
  let grantedOrigins = ['http://127.0.0.1/*'];
  let activeTab = { id: 44, url: 'https://reading.example/doc' };
  let syncResponse = { ok: true, grantedOrigins: ['https://reading.example/*'], injected: false };
  let removeResult = false;
  let updateCalls = [];

  const chrome = {
    runtime: {
      id: 'ext-id', lastError: null,
      sendMessage(msg, cb) {
        if (msg.type === 'PREPARE_GRANT_INTENT') { cb?.({ ok: true }); return; }
        if (msg.type === 'GET_SETTINGS') cb({ ok: true, settings: { ...core.DEFAULT_SETTINGS, enabled, hasApiToken: false } });
        else if (msg.type === 'GET_STATUS') cb({
          ok: true, enabled, paired: false, queueSize: 0, visitQueueSize: 0, feedQueueSize: 0,
          blockedCount: 0, syncing: false, stats: { acknowledged: 0, lastError: null },
          localDietMode: 'sync', serverDietMode: null,
        });
        else if (msg.type === 'UPDATE_SETTINGS') {
          updateCalls.push(structuredClone(msg.payload));
          if (typeof msg.payload?.enabled === 'boolean') enabled = msg.payload.enabled;
          cb({ ok: true, settings: { ...core.DEFAULT_SETTINGS, enabled, hasApiToken: false } });
        } else if (msg.type === 'SYNC_PERMISSIONS') {
          cb(structuredClone(syncResponse));
        } else if (msg.type === 'PAIRING_STATUS') {
          cb({ ok: true, pending: false, verificationCode: null });
        } else cb({ ok: true });
      },
    },
    permissions: {
      getAll(cb) { cb({ origins: [...grantedOrigins] }); },
      request(opts, cb) {
        for (const o of opts.origins || []) {
          if (!grantedOrigins.includes(o)) grantedOrigins.push(o);
        }
        cb(true);
      },
      remove(opts, cb) {
        if (removeResult) {
          grantedOrigins = grantedOrigins.filter(o => !(opts.origins || []).includes(o));
        }
        cb(removeResult);
      },
    },
    tabs: { query: async () => [activeTab], getCurrent: async () => null },
  };
  let intervalFn = null;
  vm.runInNewContext(source('popup.js'), {
    chrome, window: { addEventListener() {} },
    document: { getElementById: id => elements.get(id) || null, querySelectorAll: () => [], activeElement: null },
    IDMCollector: core, URL, structuredClone, Date,
    setTimeout: () => 1, clearTimeout() {},
    setInterval: fn => { intervalFn = fn; return 1; }, clearInterval() {},
  });
  await tick(); await tick(); await tick();

  // 1) P1-3: SYNC_PERMISSIONS injected === false shows truthful reload-fallback copy
  await elements.get('grantCurrentSiteBtn').listeners.click();
  assert.ok(elements.get('result').textContent.includes('刷新页面后即可生效'), 'injected:false must show truthful fallback copy');
  assert.equal(enabled, true);

  // 2) P1-3: SYNC_PERMISSIONS { ok: false } throws and displays error (never claims success)
  grantedOrigins = ['http://127.0.0.1/*'];
  enabled = false;
  intervalFn();
  await tick(); await tick(); await tick();
  syncResponse = { ok: false, reason: 'storage_error' };
  await elements.get('grantCurrentSiteBtn').listeners.click();
  assert.equal(elements.get('result').textContent, '本地存储或扩展操作失败，请重试');

  // 3) P1-3: revokeAllPermsBtn with removeOrigins === false does NOT disable collection and points to chrome://extensions/
  grantedOrigins = ['https://reading.example/*'];
  enabled = true;
  removeResult = false;
  syncResponse = { ok: true, grantedOrigins: ['https://reading.example/*'] };
  intervalFn();
  await tick(); await tick(); await tick();
  const updatesBefore = updateCalls.length;
  elements.get('revokeAllPermsBtn').listeners.click(); // arm
  await elements.get('revokeAllPermsBtn').listeners.click(); // confirm
  assert.equal(updateCalls.length, updatesBefore, 'failed removeOrigins must NOT call update({ enabled: false })');
  assert.equal(enabled, true);
  assert.ok(elements.get('result').textContent.includes('chrome://extensions/'));

  // 4) P1-3: revokeAllPermsBtn with removeOrigins === true & empty remaining origins disables collection
  removeResult = true;
  syncResponse = { ok: true, grantedOrigins: [] };
  elements.get('revokeAllPermsBtn').listeners.click(); // arm
  await elements.get('revokeAllPermsBtn').listeners.click(); // confirm
  assert.equal(enabled, false);
  assert.ok(elements.get('result').textContent.includes('已撤销全部外部网站访问权限'));

  // 5) P2-2: paused with hasAllSitesPermission shows accurate resume copy on both grantable and non-grantable tabs
  grantedOrigins = ['*://*/*'];
  enabled = false;
  activeTab = { id: 45, url: 'chrome://extensions/' };
  intervalFn();
  await tick(); await tick(); await tick();
  assert.equal(elements.get('optInScopeNote').textContent, '已授权全部 HTTP(S) 网页，点击右上角「开启」即可恢复记录。');
  assert.equal(elements.get('permScopeSummary').textContent, '已授权全部 HTTP(S) 网页');
  assert.equal(elements.get('grantAllSitesBtn').disabled, true);

  activeTab = { id: 46, url: 'https://reading.example/doc' };
  intervalFn();
  await tick(); await tick(); await tick();
  assert.equal(elements.get('optInScopeNote').textContent, '已授权全部 HTTP(S) 网页，点击右上角「开启」即可恢复记录。');

  // 6) P2-2: partial scheme wildcards combined with exact site counts display accurately
  grantedOrigins = ['https://*/*', 'http://legacy.example/*'];
  intervalFn();
  await tick(); await tick(); await tick();
  assert.equal(elements.get('permScopeSummary').textContent, '已授权全部 HTTPS 网页 + 1 个站点');

  grantedOrigins = ['http://*/*', 'https://a.example/*', 'https://b.example/*'];
  intervalFn();
  await tick(); await tick(); await tick();
  assert.equal(elements.get('permScopeSummary').textContent, '已授权全部 HTTP 网页 + 2 个站点');
});

test('F3 P2-3: async tabs.onUpdated races across permission revocation, SYNC_PERMISSIONS, tab close, and settings pause never re-populate tabUrlHistory', async () => {
  const pendingResolvers = [];
  let interceptGetAll = false;
  const mockFetch = async () => ({ ok: true, status: 200, text: async () => JSON.stringify({ recorded: 1 }) });
  const w = await worker({
    grantedOrigins: ['http://127.0.0.1/*', 'https://example.test/*', 'https://other.test/*'],
    fetchImpl: mockFetch,
    permissionsGetAllImpl: currentOrigins => {
      if (!interceptGetAll) return { origins: currentOrigins };
      const snapshot = [...currentOrigins];
      return new Promise(resolve => {
        pendingResolvers.push(() => resolve({ origins: snapshot }));
      });
    },
  });
  await w.send({ type: 'UPDATE_SETTINGS', payload: { enabled: true, apiToken: 't'.repeat(43) } }, w.popup);
  w.setTabUrl('about:blank');

  // Race 1: permissions.onRemoved fires while tabs.onUpdated is awaiting isUrlPermissionGranted()
  interceptGetAll = true;
  w.fireTabUpdated(60, { url: 'https://example.test/revoked-race' }, { incognito: false });
  assert.equal(pendingResolvers.length, 1);
  interceptGetAll = false;
  w.firePermRemoved({ origins: ['https://example.test/*'] });
  await tick(); await tick(); await tick();
  // Resolve stale pre-revocation getAll snapshot -> must NOT re-populate tabUrlHistory!
  pendingResolvers.shift()();
  await tick(); await tick(); await tick();
  const afterRevokeRace = await w.send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://example.test/revoked-race', visitedAt: 1000, activeDwellMs: 5000 },
  }, { id: 'id', tab: { id: 60, incognito: false }, frameId: 0, url: 'https://example.test/revoked-race' });
  assert.equal(afterRevokeRace.reason, 'invalid_url');
  assert.equal((w.sessionStored.idm_tab_url_history_v1 || []).some(([id]) => id === 60), false);

  // Race 2: tabs.onRemoved fires while tabs.onUpdated is awaiting isUrlPermissionGranted()
  interceptGetAll = true;
  w.fireTabUpdated(61, { url: 'https://other.test/closed-race' }, { incognito: false });
  assert.equal(pendingResolvers.length, 1);
  interceptGetAll = false;
  w.fireTabRemoved(61);
  await tick(); await tick();
  pendingResolvers.shift()();
  await tick(); await tick(); await tick();
  const afterCloseRace = await w.send({
    type: 'RECORD_VISIT',
    payload: { url: 'https://other.test/closed-race', visitedAt: 2000, activeDwellMs: 5000 },
  }, { id: 'id', tab: { id: 61, incognito: false }, frameId: 0, url: 'https://other.test/closed-race' });
  assert.equal(afterCloseRace.reason, 'invalid_url', 'closed tab must never be re-populated by stale async onUpdated');
  assert.equal((w.sessionStored.idm_tab_url_history_v1 || []).some(([id]) => id === 61), false);

  // Race 3: SYNC_PERMISSIONS bumps permissionEpoch while tabs.onUpdated is pending
  interceptGetAll = true;
  w.fireTabUpdated(62, { url: 'https://other.test/sync-race' }, { incognito: false });
  assert.equal(pendingResolvers.length, 1);
  interceptGetAll = false;
  await w.send({ type: 'SYNC_PERMISSIONS', payload: { url: 'https://other.test/sync-race' } }, w.popup);
  pendingResolvers.shift()();
  await tick(); await tick(); await tick();
  assert.equal((w.sessionStored.idm_tab_url_history_v1 || []).some(([id]) => id === 62), false, 'SYNC_PERMISSIONS must invalidate in-flight onUpdated');

  // Race 4: UPDATE_SETTINGS (pause + re-enable) bumps settingsEpoch while tabs.onUpdated is pending
  interceptGetAll = true;
  w.fireTabUpdated(63, { url: 'https://other.test/pause-race' }, { incognito: false });
  assert.equal(pendingResolvers.length, 1);
  interceptGetAll = false;
  await w.send({ type: 'UPDATE_SETTINGS', payload: { enabled: false } }, w.popup);
  await w.send({ type: 'UPDATE_SETTINGS', payload: { enabled: true } }, w.popup);
  pendingResolvers.shift()();
  await tick(); await tick(); await tick();
  assert.equal((w.sessionStored.idm_tab_url_history_v1 || []).some(([id]) => id === 63), false, 'pause/re-enable must invalidate pre-pause in-flight onUpdated');
});

test('v0.6.1 Contract A: content.js feed pre-gate allows detox 2m/6-burst capsule with calm copy, and popup uses unified mode pills', async () => {
  // 1) Popup HTML/JS mode pill parity & plain-language rhythm copy
  const html = source('popup.html');
  const popupJs = source('popup.js');
  for (const label of ['>跟随<', '>均衡<', '>深读<', '>漫游<', '>清淡<']) {
    assert.ok(html.includes(label), `popup.html must include unified mode pill ${label}`);
  }
  assert.equal(html.includes('>低钠<'), false, 'popup.html must use unified 清淡 pill instead of 低钠');
  assert.equal(html.includes('偏离食谱'), false, 'popup.html must not contain topic-policing copy');
  assert.equal(html.includes('本机回环接口'), false, 'popup.html must use plain-language local service label');
  assert.equal(popupJs.includes('入库确认契约'), false, 'popup.js must use plain-language ack error copy');
  assert.equal(popupJs.includes('innerHTML'), false, 'popup.js must never use innerHTML');
  assert.equal(source('content.js').includes('innerHTML'), false, 'content.js must never use innerHTML');

  // 2) content.js feedMode pre-gate triggers CHECK_AMBIENT_NUDGE at 2m / 6 bursts (detox budget < old 3m/8 floor)
  let now = 500000, nextId = 0, intervalFn = null, closedRoot = null;
  const timers = new Map(), requests = [], winListeners = {};
  const location = { href: 'https://www.zhihu.com/hot' };
  const docEl = { lang: 'zh-CN', children: [], appendChild(c) { this.children.push(c); } };
  function makeEl(tag) {
    return {
      tagName: tag.toUpperCase(), id: '', className: '', textContent: '', attrs: {}, children: [], listeners: {},
      setAttribute(k, v) { this.attrs[k] = v; },
      appendChild(c) { this.children.push(c); return c; },
      addEventListener(ev, fn) { this.listeners[ev] = fn; },
      contains() { return false; },
      remove() { this.removed = true; },
      attachShadow(opts) {
        assert.equal(opts.mode, 'closed');
        closedRoot = { children: [], appendChild(c) { this.children.push(c); return c; } };
        return closedRoot;
      },
    };
  }
  const document = {
    visibilityState: 'visible', title: '知乎热榜', documentElement: docEl,
    hasFocus: () => true,
    querySelector: () => null,
    querySelectorAll: () => [],
    cloneNode: () => { throw new Error('feedMode must never clone DOM'); },
    createElement: makeEl,
    addEventListener() {},
  };
  const win = {
    innerHeight: 800, scrollY: 0,
    addEventListener: (ev, fn) => { winListeners[ev] = fn; },
  };
  const chrome = {
    runtime: {
      id: 'id',
      onMessage: { addListener() {} },
      sendMessage: (msg, cb) => {
        requests.push(msg);
        if (msg.type === 'CAN_COLLECT') cb({ ok: true, enabled: true, allowed: false, feedMode: true, minTextLength: 80 });
        else if (msg.type === 'CHECK_AMBIENT_NUDGE') {
          const hit = msg.payload?.feedMode && msg.payload.activeDwellMs >= 120000 && msg.payload.scrollBursts >= 6;
          cb(hit
            ? { ok: true, show: true, kind: 'feed_snacking', mode: 'detox', minutes: 2, bursts: msg.payload.scrollBursts }
            : { ok: true, show: false });
        } else cb({ ok: true });
      },
    },
  };
  class Clock extends Date { static now() { return now; } }
  vm.runInNewContext(source('content.js'), {
    chrome, location, document, navigator: { language: 'zh-CN' }, Date: Clock,
    performance: { now: () => now },
    URL, HTMLElement: function FakeHTMLElement() {},
    window: win,
    MutationObserver: class { observe() {} },
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id),
    setInterval: fn => { intervalFn = fn; return 1; },
  });
  now += 301;
  for (const [id, t] of [...timers]) if (t.due <= now) { timers.delete(id); t.fn(); }
  await tick(); await tick();

  // Simulate 120s foreground feed dwell + 6 scroll bursts (detox budget: 2m / 6 bursts)
  for (let step = 1; step <= 6; step++) {
    now += 20000;
    win.scrollY = step * 500;
    winListeners.scroll();
    intervalFn();
    await tick();
  }
  await tick();
  assert.ok(requests.some(r => r.type === 'CHECK_AMBIENT_NUDGE' && r.payload?.feedMode === true), 'detox feed check must not be masked by old 3m/8 floor');
  assert.equal(docEl.children.length, 1);
  const host = docEl.children[0];
  assert.equal(host.attrs['data-idm-capsule'], 'feed_snacking');
  assert.equal(host.attrs['data-idm-mode'], 'detox');
  const island = closedRoot.children.find(c => c.className === 'island');
  const msgEl = island.children.find(c => c.className === 'msg');
  assert.equal(msgEl.textContent, '已在信息流刷了 2 分钟，要不要换篇想读的长文？');
  assert.equal(msgEl.textContent.includes('提醒 ·'), false);
});

test('R23 Apple-Craft typography floor (>=12px), 404px popup framing, sticky #result, and copy invariants', () => {
  const popupCss = source('popup.css');
  const popupHtml = source('popup.html');
  const privacyHtml = source('privacy.html');
  const contentJs = source('content.js');

  // 1) Zero font-size declarations below 12px across popup.css, privacy.html, and content.js capsule
  for (const [name, text] of [['popup.css', popupCss], ['privacy.html', privacyHtml], ['content.js', contentJs]]) {
    for (const match of text.matchAll(/font-size:\s*([0-9.]+)px/g)) {
      const px = Number(match[1]);
      assert.ok(px >= 12, `${name} must enforce >=12px hard floor, found ${px}px`);
    }
  }
  assert.ok(popupCss.includes('width: 404px;'), 'popup.css must widen body cleanly to 404px');
  assert.ok(popupCss.includes('overflow-x: hidden;'), 'popup.css must prevent horizontal scrollbar overflow');
  assert.ok(popupCss.includes('scrollbar-gutter: stable;'), 'popup.css must stabilize scrollbar gutter');
  assert.ok(/\.result\s*\{[^}]*position:\s*sticky;/s.test(popupCss), 'popup.css must pin #result as sticky bottom bar');

  // 2) #result sits after </details> inside .wrap; #openStudioBtn starts disabled until settings load
  assert.ok(
    popupHtml.indexOf('</details>') < popupHtml.indexOf('id="result"'),
    'popup.html must place sticky #result after </details> so settings actions show visible feedback',
  );
  assert.match(popupHtml, /id="openStudioBtn"[^>]*disabled/, 'openStudioBtn must start disabled until settingsLoaded');
  assert.equal(popupHtml.includes('一键握手'), false, 'popup.html must prune handshake jargon');
  assert.equal(popupHtml.includes('撤销此站授权'), false, 'popup.html must tighten 撤销此站授权 -> 撤销授权');
  assert.ok(popupHtml.includes('>撤销授权<'), 'popup.html must label site revoke cleanly as 撤销授权');
});

test('R23 popup reliability: GET_SETTINGS recovery, checkbox revert, pairing UX, radiogroup keys, CLEAR_GRANT_INTENT, and error guards', async () => {
  const elements = new Map();
  const modeButtons = [];
  const makeEl = (id, extra = {}) => {
    const classes = new Set();
    const el = {
      id, value: '', textContent: '', hidden: false, disabled: false, checked: false,
      className: '', placeholder: '', open: false, attrs: {}, listeners: {}, dataset: {}, tabIndex: 0,
      focused: false,
      focus() { doc.activeElement = this; this.focused = true; },
      click() { return this.listeners.click?.(); },
      classList: {
        toggle(cls, force) {
          if (force === undefined) { if (classes.has(cls)) classes.delete(cls); else classes.add(cls); }
          else if (force) classes.add(cls);
          else classes.delete(cls);
        },
        contains(cls) { return classes.has(cls); },
      },
      setAttribute(k, v) { this.attrs[k] = v; },
      removeAttribute(k) { delete this.attrs[k]; },
      addEventListener(ev, fn) { this.listeners[ev] = fn; },
      ...extra,
    };
    if (id) elements.set(id, el);
    return el;
  };
  for (const id of [
    'openStudioBtn', 'toggleBtn', 'toggleSiteBlockBtn', 'grantCurrentSiteBtn', 'grantAllSitesBtn',
    'grantSiteBtn', 'revokeSiteBtn', 'managePermsBtn', 'revokeAllPermsBtn', 'optInScopeNote',
    'permScopeSummary', 'smartFilter', 'ambientNudge', 'saveBtn', 'disconnectBtn', 'pairBtn',
    'flushBtn', 'retryBtn', 'clearBtn', 'dietModeBar', 'endpoint', 'apiToken',
    'flushIntervalMinutes', 'minTextLength', 'blockedDomains', 'result', 'pairHint',
    'activeSiteHost', 'activeSiteBadge', 'activeSiteDesc', 'optInBanner', 'statusOrb', 'pairBadge',
    'ackCount', 'queueSize', 'blockedCount', 'lastError', 'queueState', 'dietModeHint', 'settingsDetails',
  ]) makeEl(id);
  elements.get('pairBtn').textContent = '配对本机工作台';
  elements.get('saveBtn').textContent = '保存配置';
  elements.get('flushBtn').textContent = '立即同步';
  elements.get('retryBtn').textContent = '重试异常';
  elements.get('clearBtn').textContent = '清空队列';
  for (const [mode, label] of [['sync', '跟随'], ['balanced', '均衡'], ['deep_work', '深读'], ['exploration', '漫游'], ['detox', '清淡']]) {
    modeButtons.push(makeEl('', { textContent: label, dataset: { mode } }));
  }

  let settingsFails = true;
  let settingsCalls = 0;
  let updateShouldFail = false;
  let updateCalls = [];
  let clearGrantCalls = 0;
  let pairingPending = false;
  let pairingCode = '444-555';
  let releasePairReq = null;
  let tabsCreateShouldFail = false;
  let intervalFn = null;
  let current = { ...core.DEFAULT_SETTINGS, enabled: true, hasApiToken: false, smartFilter: true, ambientNudge: true, localDietMode: 'sync' };

  const doc = {
    activeElement: null,
    getElementById: id => elements.get(id) || null,
    querySelectorAll: sel => (sel === '#dietModeBar .mode-pill' ? modeButtons : []),
  };
  const chrome = {
    runtime: {
      id: 'ext-r23', lastError: null,
      sendMessage(msg, cb) {
        if (msg.type === 'GET_SETTINGS') {
          settingsCalls++;
          if (settingsFails) cb({ ok: false, reason: 'storage_error' });
          else cb({ ok: true, settings: { ...current } });
        } else if (msg.type === 'GET_STATUS') {
          cb({
            ok: true, enabled: current.enabled, paired: current.hasApiToken, queueSize: 0,
            visitQueueSize: 0, feedQueueSize: 0, blockedCount: 0, syncing: false,
            stats: { acknowledged: 0, lastError: null },
            localDietMode: current.localDietMode, serverDietMode: 'balanced',
          });
        } else if (msg.type === 'UPDATE_SETTINGS') {
          updateCalls.push(msg.payload);
          if (updateShouldFail) { cb({ ok: false, reason: 'storage_quota_exceeded' }); return; }
          if (msg.payload.endpoint && !msg.payload.endpoint.endsWith('/collect')) {
            cb({ ok: false, reason: 'invalid_endpoint' }); return;
          }
          current = { ...current, ...msg.payload };
          cb({ ok: true, settings: { ...current } });
        } else if (msg.type === 'CLEAR_GRANT_INTENT') {
          clearGrantCalls++;
          cb({ ok: true });
        } else if (msg.type === 'REQUEST_PAIRING') {
          releasePairReq = () => {
            pairingPending = true;
            cb({ ok: true, status: 'pending', verificationCode: pairingCode });
          };
        } else if (msg.type === 'PAIRING_STATUS') {
          cb({ ok: true, pending: pairingPending, verificationCode: pairingPending ? pairingCode : null });
        } else if (msg.type === 'POLL_PAIRING') {
          cb({ ok: true, status: 'pending', verificationCode: pairingCode });
        } else if (msg.type === 'FLUSH_NOW') {
          cb({ ok: true, attempted: 0, inserted: 0, duplicates: 0, failed: 0, queueSize: 0, empty: true });
        } else if (msg.type === 'CLEAR_QUEUE') {
          cb({ ok: true, removed: 0, removedTelemetry: 3 });
        } else {
          cb({ ok: true });
        }
      },
    },
    permissions: {
      getAll(cb) { cb({ origins: [] }); },
      request(_opts, cb) { cb(false); },
    },
    tabs: {
      query: async () => [{ id: 12, url: 'https://reading.example/article' }],
      getCurrent: async () => null,
      create: async () => {
        if (tabsCreateShouldFail) throw new Error('tab create failed');
      },
    },
  };

  vm.runInNewContext(source('popup.js'), {
    chrome, window: { addEventListener() {}, open() {} }, document: doc,
    IDMCollector: core, URL, structuredClone, Date,
    setTimeout: () => 1, clearTimeout() {},
    setInterval: fn => { intervalFn = fn; return 1; }, clearInterval() {},
  });
  await tick(); await tick(); await tick();

  // 1) Initial GET_SETTINGS failure keeps controls disabled, then 2s poll auto-recovers
  assert.equal(elements.get('openStudioBtn').disabled, true, 'openStudioBtn must stay disabled when initial GET_SETTINGS fails');
  assert.equal(elements.get('saveBtn').disabled, true);
  settingsFails = false;
  intervalFn();
  await tick(); await tick(); await tick(); await tick();
  assert.ok(settingsCalls >= 2, 'poll tick must retry GET_SETTINGS when !settingsLoaded');
  assert.equal(elements.get('openStudioBtn').disabled, false, 'controls must unfreeze once GET_SETTINGS recovers');
  assert.equal(elements.get('saveBtn').disabled, false);

  // 2) chrome.tabs.create rejection surfaces friendly error instead of unhandled rejection
  tabsCreateShouldFail = true;
  await elements.get('openStudioBtn').listeners.click();
  assert.ok(elements.get('result').textContent.includes('无法打开本地工作台'));
  await elements.get('managePermsBtn').listeners.click();
  assert.ok(elements.get('result').textContent.includes('无法打开扩展管理页'));
  tabsCreateShouldFail = false;

  // 3) Checkbox reverts visual .checked when UPDATE_SETTINGS fails
  updateShouldFail = true;
  elements.get('smartFilter').checked = false;
  await elements.get('smartFilter').listeners.change();
  assert.equal(elements.get('smartFilter').checked, true, 'smartFilter checkbox must revert on UPDATE_SETTINGS failure');
  elements.get('ambientNudge').checked = false;
  await elements.get('ambientNudge').listeners.change();
  assert.equal(elements.get('ambientNudge').checked, true, 'ambientNudge checkbox must revert on UPDATE_SETTINGS failure');
  updateShouldFail = false;

  // 4) Clicking already-active mode pill is a no-op; ArrowDown moves to next pill
  const beforeModeUpdates = updateCalls.length;
  await modeButtons[0].listeners.click(); // already 'sync'
  assert.equal(updateCalls.length, beforeModeUpdates, 'clicking already-active mode pill must not send UPDATE_SETTINGS');
  doc.activeElement = modeButtons[0];
  elements.get('dietModeBar').listeners.keydown({ key: 'ArrowDown', preventDefault() {} });
  await tick(); await tick(); await tick();
  assert.equal(current.localDietMode, 'balanced', 'ArrowDown must advance radiogroup to balanced');

  // 5) Permission Deny sends CLEAR_GRANT_INTENT
  const denyPromise = elements.get('grantCurrentSiteBtn').listeners.click();
  await denyPromise;
  assert.equal(clearGrantCalls, 1, 'denying origin permission must clear pending grant intent');

  // 6) Pairing UX: loading label during REQUEST_PAIRING, manual collapse preserved on poll, invalid save keeps pairing alive, expiry clears #pairHint
  const pairClick = elements.get('pairBtn').listeners.click();
  await tick();
  assert.equal(elements.get('pairBtn').textContent, '正在发起配对…');
  releasePairReq();
  await pairClick;
  assert.equal(elements.get('pairBtn').textContent, '配对本机工作台');
  assert.ok(elements.get('pairHint').textContent.includes('444-555'));

  // Manual collapse of settingsDetails must NOT be overridden on next 2s poll tick
  elements.get('settingsDetails').open = false;
  intervalFn();
  await tick(); await tick(); await tick();
  assert.equal(elements.get('settingsDetails').open, false, 'manual collapse must not be forced open on every poll');

  // Invalid endpoint save must NOT invalidate active pairing poll
  elements.get('endpoint').value = 'http://127.0.0.1:8000/bad';
  await elements.get('saveBtn').listeners.click();
  assert.ok(elements.get('pairHint').textContent.includes('444-555'), 'invalid save must not clear active pairing hint');

  // When pairing expires, poll clears #pairHint and surfaces expiry message
  pairingPending = false;
  intervalFn();
  await tick(); await tick(); await tick();
  assert.equal(elements.get('pairHint').textContent, '', 'expired pairing must clear stale verification code');
  assert.ok(elements.get('result').textContent.includes('过期'));

  // 7) Calm empty flush copy & telemetry-only clear count copy
  await elements.get('flushBtn').listeners.click();
  assert.equal(elements.get('result').textContent, '暂无待同步记录。');
  elements.get('clearBtn').listeners.click();
  await elements.get('clearBtn').listeners.click();
  assert.equal(elements.get('result').textContent, '已清空 3 条待同步节律记录。');
});

test('R23 worker: CLEAR_GRANT_INTENT, onRemoved intent clear, onAdded quota/epoch guards, error?.code safety, and GET_STATUS pulse sync', async () => {
  let onAddedCb, onRemovedCb, onMsgCb;
  let pulseFetches = 0;
  let failStorageSet = false;
  let currentGranted = [];
  const registered = new Map();
  const injectedTabs = [];
  const stored = {
    [core.STATE_KEY]: {
      version: 1,
      settings: { ...core.DEFAULT_SETTINGS, enabled: false, apiToken: 'a'.repeat(43), ambientNudge: false, localDietMode: 'sync' },
      queue: [],
      stats: { accepted: 0, acknowledged: 0, existingPages: 0, rejectedFull: 0, rejectedInvalid: 0, lastSuccessAt: null, lastError: null },
    },
  };
  const sessionStored = {};
  const chrome = {
    runtime: {
      id: 'ext-r23-w',
      getURL: name => `chrome-extension://ext-r23-w/${name}`,
      getManifest: () => ({ version: '0.6.0' }),
      onMessage: { addListener: fn => { onMsgCb = fn; } },
      onInstalled: { addListener() {} },
      onStartup: { addListener() {} },
    },
    alarms: { get: async () => null, create: async () => {}, clear: async () => true, onAlarm: { addListener() {} } },
    storage: {
      local: {
        setAccessLevel: async () => {},
        get: async keys => Object.fromEntries((Array.isArray(keys) ? keys : [keys]).filter(k => k in stored).map(k => [k, structuredClone(stored[k])])),
        set: async patch => {
          if (failStorageSet) throw Object.assign(new Error('QUOTA_BYTES quota exceeded'), { name: 'QuotaExceededError' });
          Object.assign(stored, structuredClone(patch));
        },
        remove: async keys => { for (const k of keys) delete stored[k]; },
      },
      session: {
        setAccessLevel: async () => {},
        get: async keys => Object.fromEntries((Array.isArray(keys) ? keys : [keys]).filter(k => k in sessionStored).map(k => [k, structuredClone(sessionStored[k])])),
        set: async patch => { Object.assign(sessionStored, structuredClone(patch)); },
        remove: async keys => { for (const k of keys) delete sessionStored[k]; },
      },
    },
    permissions: {
      getAll: async () => ({ origins: [...currentGranted] }),
      onAdded: { addListener: fn => { onAddedCb = fn; } },
      onRemoved: { addListener: fn => { onRemovedCb = fn; } },
    },
    scripting: {
      getRegisteredContentScripts: async () => [...registered.values()],
      registerContentScripts: async specs => { for (const s of specs) registered.set(s.id, structuredClone(s)); },
      updateContentScripts: async specs => { for (const s of specs) registered.set(s.id, structuredClone(s)); },
      unregisterContentScripts: async ({ ids }) => { for (const id of ids) registered.delete(id); },
      executeScript: async ({ target }) => { injectedTabs.push(target.tabId); return []; },
    },
    tabs: {
      get: async id => ({ id, url: 'https://reading.example/doc', incognito: false }),
      query: async () => [],
      sendMessage: async () => {},
      onUpdated: { addListener() {} },
      onRemoved: { addListener() {} },
    },
  };
  const fetchImpl = async url => {
    if (String(url).endsWith('/diet/pulse')) {
      pulseFetches++;
      return {
        ok: true, status: 200,
        text: async () => JSON.stringify({ mode: 'deep_work', targets: { rapid_switch_threshold: 3 } }),
      };
    }
    return { ok: true, status: 200, text: async () => '{}' };
  };
  vm.runInNewContext(source('background.js'), {
    chrome, fetch: fetchImpl, importScripts() {}, IDMCollector: core, URL, structuredClone, Date,
    AbortController, TextEncoder, TextDecoder, setTimeout, clearTimeout,
  });
  const popup = { id: 'ext-r23-w', url: 'chrome-extension://ext-r23-w/popup.html' };
  const send = (message, sender = popup) => new Promise(resolve => onMsgCb(message, sender, resolve));
  await tick(); await tick();

  // 1) GET_STATUS triggers non-blocking refreshPulse even when ambientNudge=false & paused
  await send({ type: 'GET_STATUS' });
  await tick(); await tick(); await tick();
  assert.equal(pulseFetches, 1, 'GET_STATUS must trigger background /diet/pulse refresh for paired sync users');
  const st2 = await send({ type: 'GET_STATUS' });
  assert.equal(st2.serverDietMode, 'deep_work', 'subsequent GET_STATUS must reflect synced serverDietMode');
  assert.equal(pulseFetches, 1, '25s TTL must prevent hammering /diet/pulse on consecutive GET_STATUS polls');

  // 2) CLEAR_GRANT_INTENT prevents external permissions.onAdded from auto-enabling or injecting
  await send({ type: 'PREPARE_GRANT_INTENT', payload: { origins: ['https://reading.example/*'], tabId: 42, enableIfPaused: true } });
  await send({ type: 'CLEAR_GRANT_INTENT' });
  currentGranted = ['https://reading.example/*'];
  onAddedCb({ origins: ['https://reading.example/*'] });
  await tick(); await tick(); await tick();
  assert.equal((await send({ type: 'GET_STATUS' })).enabled, false, 'cleared grant intent must not auto-enable collection');
  assert.deepEqual(injectedTabs, [], 'cleared grant intent must not inject tab');

  // 3) permissions.onRemoved also clears any pending grant intent
  await send({ type: 'PREPARE_GRANT_INTENT', payload: { origins: ['https://reading.example/*'], tabId: 42, enableIfPaused: true } });
  currentGranted = [];
  onRemovedCb({ origins: ['https://reading.example/*'] });
  await tick(); await tick(); await tick();
  assert.equal(sessionStored.idm_pending_grant_intent_v1, undefined, 'permissions.onRemoved must clear pending grant intent');

  // 4) handlePermissionsAdded still syncs dynamic content scripts even if updateSettings({ enabled: true }) hits quota error
  await send({ type: 'PREPARE_GRANT_INTENT', payload: { origins: ['https://reading.example/*'], tabId: 42, enableIfPaused: true } });
  currentGranted = ['https://reading.example/*'];
  failStorageSet = true;
  onAddedCb({ origins: ['https://reading.example/*'] });
  await tick(); await tick(); await tick(); await tick();
  failStorageSet = false;
  assert.deepEqual(structuredClone(registered.get('idm-collector-content')?.matches), ['https://reading.example/*'], 'dynamic content script must still register when auto-enable storage write fails');

  // 5) Non-Error rejection in storage.get must not crash on error?.code
  const origGet = chrome.storage.local.get;
  chrome.storage.local.get = async () => { throw null; };
  const errRes = await send({ type: 'GET_SETTINGS' });
  chrome.storage.local.get = origGet;
  assert.deepEqual(structuredClone(errRes), { ok: false, reason: 'storage_error' }, 'null rejection must safely resolve storage_error via error?.code');
});

test('R23 content.js: SPA navigation clears stale ambient capsule, teardown cancels retry timer, and MutationObserver disconnects while settled', async () => {
  let now = 700000, nextId = 0, intervalFn = null, onMsgCb = null, runtimeAlive = true;
  let observeCalls = 0, disconnectCalls = 0, releaseCanCollect = null;
  const timers = new Map(), winListeners = {};
  const location = { href: 'https://example.test/article-1' };
  const docEl = { lang: 'zh-CN', children: [], appendChild(c) { this.children.push(c); } };
  const makeEl = tag => ({
    tagName: tag.toUpperCase(), id: '', className: '', textContent: '', attrs: {}, children: [], listeners: {},
    removed: false,
    setAttribute(k, v) { this.attrs[k] = v; },
    appendChild(c) { this.children.push(c); return c; },
    addEventListener(ev, fn) { this.listeners[ev] = fn; },
    contains() { return false; },
    remove() { this.removed = true; },
    attachShadow() { return { children: [], appendChild(c) { this.children.push(c); return c; } }; },
  });
  const document = {
    visibilityState: 'visible', title: 'Deep Article One', documentElement: docEl,
    hasFocus: () => true,
    querySelector: () => null,
    querySelectorAll: () => [],
    cloneNode: () => ({ querySelectorAll: () => [], querySelector: () => ({ textContent: 'Detailed reading content '.repeat(12) }) }),
    createElement: makeEl,
    addEventListener() {}, removeEventListener() {},
  };
  const chrome = {
    runtime: {
      get id() { return runtimeAlive ? 'ext-r23-c' : undefined; },
      onMessage: { addListener: fn => { onMsgCb = fn; }, removeListener() {} },
      sendMessage: (msg, cb) => {
        if (msg.type === 'CAN_COLLECT') {
          if (releaseCanCollect === 'hold') {
            releaseCanCollect = () => cb(null);
            return;
          }
          cb({ ok: true, enabled: true, allowed: true, feedMode: false, minTextLength: 40 });
        } else if (msg.type === 'INGEST_ITEM') {
          cb({ ok: true, reason: 'queued' });
        } else if (msg.type === 'CHECK_AMBIENT_NUDGE') {
          cb({ ok: true, show: true, kind: 'rapid_switch', mode: 'balanced', count: 4 });
        } else cb({ ok: true });
      },
    },
  };
  class Clock extends Date { static now() { return now; } }
  vm.runInNewContext(source('content.js'), {
    chrome, location, document, navigator: { language: 'zh-CN' }, Date: Clock,
    performance: { now: () => now }, URL, HTMLElement: function FakeHTMLElement() {},
    window: { innerHeight: 800, scrollY: 0, addEventListener: (ev, fn) => { winListeners[ev] = fn; }, removeEventListener() {} },
    MutationObserver: class {
      observe() { observeCalls++; }
      disconnect() { disconnectCalls++; }
    },
    setTimeout: (fn, delay) => { const id = ++nextId; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout: id => timers.delete(id),
    setInterval: fn => { intervalFn = fn; return 1; },
    clearInterval() {},
  });

  // Initial mount observes DOM; once article-1 is acknowledged, observer disconnects and capsule mounts
  assert.equal(observeCalls, 1);
  now += 301;
  for (const [id, t] of [...timers]) if (t.due <= now) { timers.delete(id); t.fn(); }
  await tick(); await tick(); await tick();
  assert.equal(disconnectCalls, 1, 'idle MutationObserver must disconnect once URL is settled');
  assert.equal(docEl.children.length, 1);
  const firstCapsule = docEl.children[0];
  assert.equal(firstCapsule.removed, false);

  // SPA pushState navigation detected by pollIntervalId removes stale capsule AND re-observes DOM
  location.href = 'https://example.test/article-2';
  now += 1000;
  intervalFn();
  await tick();
  assert.equal(firstCapsule.removed, true, 'SPA pushState navigation must immediately remove stale ambient capsule');
  assert.equal(observeCalls, 2, 'SPA URL change must re-attach MutationObserver');

  // Settle article-2, then verify popstate also removes stale capsule
  now += 301;
  for (const [id, t] of [...timers]) if (t.due <= now) { timers.delete(id); t.fn(); }
  await tick(); await tick(); await tick();
  const secondCapsule = docEl.children[1];
  assert.equal(secondCapsule.removed, false);
  assert.equal(disconnectCalls, 2);

  location.href = 'https://example.test/article-3';
  releaseCanCollect = 'hold';
  winListeners.popstate();
  await tick();
  assert.equal(secondCapsule.removed, true, 'SPA popstate navigation must remove stale ambient capsule');
  assert.equal(observeCalls, 3);

  // Teardown mid-flight during capture() must NOT schedule a retry timer in finally
  now += 301;
  for (const [id, t] of [...timers]) if (t.due <= now) { timers.delete(id); t.fn(); }
  await tick();
  timers.clear();
  runtimeAlive = false;
  onMsgCb({ type: 'COLLECTION_SETTINGS_CHANGED' }); // triggers teardown() while capture() is in-flight
  releaseCanCollect();
  await tick(); await tick();
  assert.equal(timers.size, 0, 'capture() finally must not schedule retry timer after teardown()');
});
