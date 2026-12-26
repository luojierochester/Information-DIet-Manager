const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const core = require('../collector-core.js');
const source = file => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
const tick = () => new Promise(setImmediate);

async function worker() {
  let listener, accessLevel, sessionAccessLevel, queryFilter, stored = {}, sessionStored = {};
  const chrome = {
    runtime: { id: 'id', getURL: name => `chrome-extension://id/${name}`, getManifest: () => ({ version: 'test' }),
      onMessage: { addListener: value => { listener = value; } }, onInstalled: { addListener() {} }, onStartup: { addListener() {} } },
    alarms: { get: async () => null, create: async () => {}, onAlarm: { addListener() {} } },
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
    tabs: { get: async () => ({ url: 'https://example.test/article', incognito: false }), query: async filter => { queryFilter = filter; return []; }, sendMessage: async () => {} },
  };
  vm.runInNewContext(source('background.js'), { chrome, IDMCollector: core, importScripts() {}, fetch, URL });
  const send = (message, sender) => new Promise(resolve => { assert.equal(listener(message, sender, resolve), true); });
  const popup = { id: 'id', url: chrome.runtime.getURL('popup.html') };
  const content = { id: 'id', tab: { id: 1, incognito: false }, frameId: 0, url: 'https://example.test/article' };
  await send({ type: 'GET_STATUS' }, popup);
  return { send, popup, content, accessLevel, sessionAccessLevel, getQueryFilter: () => queryFilter, setTabUrl: url => { chrome.tabs.get = async () => ({ url, incognito: false }); } };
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
        else if (msg.type === 'CHECK_AMBIENT_NUDGE') cb({ ok: true, show: true, kind: 'diet_drift', mode: 'deep_work' });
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
  assert.equal(host.attrs['data-idm-capsule'], 'diet_drift');
  const island = closedRoot.children.find(c => c.className === 'island');
  const msgEl = island.children.find(c => c.className === 'msg');
  assert.ok(msgEl.textContent.includes('原切深读食谱'));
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

  // Verify window.open fallback also refuses untrusted endpoint
  useTabsCreate = false;
  elements.get('endpoint').value = 'https://attacker.test/collect';
  await clickStudio();
  assert.deepEqual(openedUrls, [{ url: 'http://127.0.0.1:9100/', target: '_blank', features: 'noopener' }]);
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
    'idm_state_v1', 'idm_session_state_v1', 'idm_pending_pairing_v1',
    'tabUrlHistory', '200', '5', 'smartFilter', 'CLEAR_QUEUE', 'recentVisits', '4', '10', '[::]',
  ];
  for (const token of requiredShared) {
    assert.ok(html.includes(token), `privacy.html missing ${token}`);
    assert.ok(enSection.includes(token), `PRIVACY.md English missing ${token}`);
    assert.ok(zhSection.includes(token), `PRIVACY.md Chinese missing ${token}`);
  }
});
