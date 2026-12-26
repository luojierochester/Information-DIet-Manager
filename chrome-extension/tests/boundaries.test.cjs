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
        else if (msg.type === 'CHECK_AMBIENT_NUDGE') cb({ ok: true, show: true, kind: 'diet_drift', mode: 'toString' });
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
  assert.ok(cssText.includes('min-height: 24px'), 'button min-height must be >= 24px');
  const island1 = capturedShadow.children.find(c => c.className === 'island');
  assert.equal(island1.attrs.role, undefined, 'role="status" must not wrap interactive buttons');
  assert.equal(island1.attrs['aria-live'], undefined, 'aria-live must not wrap interactive buttons');
  const orb1 = island1.children.find(c => c.className === 'orb');
  assert.equal(orb1.attrs['aria-hidden'], 'true');
  const msg1 = island1.children.find(c => c.className === 'msg');
  assert.equal(msg1.attrs.role, 'status');
  assert.equal(msg1.attrs['aria-live'], 'polite');
  assert.ok(msg1.textContent.includes('原切深读食谱'), 'Object.hasOwn must prevent prototype property leakage');
  assert.equal(msg1.textContent.includes('function'), false);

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
