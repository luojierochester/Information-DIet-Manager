/* Real unpacked extension + real FastAPI, synthetic pages and a temporary profile/DB only.
 * 2-Phase Stage B (v0.6.0) E2E (zero production bypasses!):
 *   Phase A: Unmodified chrome-extension/ — verifies zero manifest errors, compact <=540px two-button
 *            consent popup, zero injection on ungranted pages, and real loopback PKCE pairing before any
 *            external website grant.
 *   Phase B: Temp os.tmpdir() copy with synthetic test origins pre-granted in manifest host_permissions
 *            ONLY (keeping content_scripts ABSENT so background.js chrome.scripting.registerContentScripts
 *            runs live in Chromium) — exercises all capture/dwell/feed/SPA/block/password/restart/422/
 *            Dynamic-Island/popup scenarios end-to-end.
 * Run: npm ci; npx playwright install chromium; set IDM_TEST_PYTHON; npm run test:e2e
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { spawn } = require('node:child_process');
const { randomBytes } = require('node:crypto');
const { chromium } = require('playwright');

const extension = path.resolve(__dirname, '..');
const root = path.resolve(extension, '..');
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'idm-extension-e2e-'));
const profileA = path.join(temp, 'profile-phase-a');
const profileB = path.join(temp, 'profile-phase-b');
const phaseBExtension = path.join(temp, 'ext-phase-b');
const artifacts = path.join(root, 'output', 'playwright', 'round2');
fs.mkdirSync(artifacts, { recursive: true });
const checks = [];
const adminKey = randomBytes(32).toString('base64url'), collectorKey = randomBytes(32).toString('base64url');
const authHeaders = { Authorization: 'Bearer ' + adminKey };
const pass = name => { checks.push(name); console.log('PASS ' + name); };
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(check, label, timeout = 15000) {
  const start = Date.now();
  while (Date.now() - start < timeout) { if (await check()) return; await delay(100); }
  throw new Error('Timed out: ' + label);
}
async function listen(server) { await new Promise(resolve => server.listen(0, '127.0.0.1', resolve)); return server.address().port; }
async function close(server) {
  if (!server || !server.listening) return;
  server.closeAllConnections?.();
  await new Promise(resolve => server.close(() => resolve()));
}
function resolvePython() {
  return process.env.IDM_TEST_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
}
async function stopProcess(proc, timeoutMs = 5000) {
  if (!proc || proc.exitCode !== null || proc.signalCode !== null) return;
  await new Promise(resolve => {
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      clearTimeout(killTimer);
      clearTimeout(giveUpTimer);
      resolve();
    };
    proc.once('exit', finish);
    proc.once('close', finish);
    try { proc.kill('SIGTERM'); } catch { finish(); return; }
    const killTimer = setTimeout(() => {
      try {
        if (proc.exitCode === null && proc.signalCode === null) proc.kill('SIGKILL');
      } catch { /* ignore */ }
    }, timeoutMs);
    const giveUpTimer = setTimeout(finish, timeoutMs + 2000);
  });
}

function buildPhaseBExtensionCopy() {
  const skip = new Set(['node_modules', 'tests', 'store-assets', 'package.json', 'package-lock.json']);
  fs.cpSync(extension, phaseBExtension, {
    recursive: true,
    filter: src => {
      const rel = path.relative(extension, src);
      if (!rel) return true;
      const top = rel.split(path.sep)[0];
      return !skip.has(top);
    },
  });
  const manifestPath = path.join(phaseBExtension, 'manifest.json');
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  assert.equal('content_scripts' in manifest, false, 'Production manifest.json must NOT contain static content_scripts');
  manifest.host_permissions = [
    ...(manifest.host_permissions || []),
    'http://fixture.test/*',
    'http://video.bilibili.com/*',
    'http://www.weibo.com/*',
  ];
  fs.writeFileSync(manifestPath, JSON.stringify(manifest, null, 2));
}

let contextA, context, backend, backendLog = '', stubMode = 'invalid', stubRequests = 0;
const pageServer = http.createServer((_request, response) => {
  response.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
  response.end(`<!doctype html><html lang="en"><head>
    <title>《架构设计》SQLite reading fixture</title>
    <meta property="article:tag" content="WAL模式">
    <meta name="keywords" content="首页,官网,存储引擎">
    <meta name="author" content="Synthetic Reviewer">
  </head><body>
    <main style="min-height: 2800px"><h1>Synthetic reading fixture</h1><form><textarea>PRIVATE_FORM_SENTINEL</textarea></form>
    <div contenteditable="true">PRIVATE_EDITOR_SENTINEL</div>
    <p>${'This synthetic article tests reliable local collection and contains no personal data. '.repeat(30)}</p></main></body></html>`);
});
const stub = http.createServer((request, response) => {
  request.resume(); stubRequests++;
  if (stubMode === 'hold') return; // Deliberately unresolved: pause must abort the request.
  response.writeHead(stubMode === 'reject' ? 422 : 200, { 'Content-Type': 'application/json' });
  response.end(JSON.stringify(stubMode === 'ok' ? { inserted: 1, duplicates: 0, failed: 0 } : {}));
});

async function runPhaseA(api, pagePort) {
  const optionsA = {
    channel: 'chromium',
    headless: true,
    args: [
      `--disable-extensions-except=${extension}`,
      `--load-extension=${extension}`,
      '--host-resolver-rules=MAP fixture.test 127.0.0.1',
      '--no-proxy-server',
    ],
  };
  contextA = await chromium.launchPersistentContext(profileA, optionsA);
  const workerA = contextA.serviceWorkers()[0] || await contextA.waitForEvent('serviceworker');
  const extIdA = new URL(workerA.url()).host;

  // Verify zero manifest/runtime/install warnings via chrome://extensions
  const extPage = await contextA.newPage();
  await extPage.goto('chrome://extensions/');
  await delay(400);
  const extInfo = await extPage.evaluate(async id => {
    if (typeof chrome !== 'undefined' && chrome.developerPrivate?.getExtensionsInfo) {
      const list = await new Promise(resolve => chrome.developerPrivate.getExtensionsInfo({}, resolve));
      return (list || []).find(item => item.id === id) || null;
    }
    return null;
  }, extIdA);
  if (extInfo) {
    assert.deepEqual(extInfo.manifestErrors || [], [], 'Unmodified v0.6.0 manifest must have zero manifestErrors');
    assert.deepEqual(extInfo.runtimeErrors || [], [], 'Unmodified v0.6.0 extension must have zero runtimeErrors');
    assert.deepEqual(extInfo.installWarnings || [], [], 'Unmodified v0.6.0 extension must have zero installWarnings');
  }
  await extPage.close();

  const swAudit = await workerA.evaluate(async () => ({
    manifest: chrome.runtime.getManifest(),
    registered: await chrome.scripting.getRegisteredContentScripts(),
    perms: await chrome.permissions.getAll(),
  }));
  assert.equal(swAudit.manifest.version, '0.6.0');
  assert.equal('content_scripts' in swAudit.manifest, false);
  assert.deepEqual(swAudit.registered, [], 'Zero external grants -> zero registered dynamic content scripts');
  pass('Phase A: unmodified v0.6.0 loads with zero manifest warnings and zero dynamic script registrations');

  const popupUrlA = `chrome-extension://${extIdA}/popup.html`;
  const popupA = await contextA.newPage();
  const errorsA = [];
  popupA.on('pageerror', err => errorsA.push(err.message));
  await popupA.goto(popupUrlA);
  const msgA = (type, payload) => popupA.evaluate(({ type, payload }) => chrome.runtime.sendMessage({ type, payload }), { type, payload });

  assert.equal((await msgA('GET_STATUS')).enabled, false);
  const restingHeightA = await popupA.evaluate(() => Math.ceil(document.querySelector('.wrap').getBoundingClientRect().height));
  assert.ok(restingHeightA <= 540, `Phase A collapsed popup height must be <= 540px, got ${restingHeightA}px`);
  assert.equal(await popupA.locator('#optInBanner').isVisible(), true, 'Consent banner must be visible on fresh v0.6.0 install');
  assert.equal(await popupA.locator('#grantCurrentSiteBtn').textContent(), '仅授权当前站点');
  assert.equal(await popupA.locator('#grantAllSitesBtn').textContent(), '授权所有网页');
  assert.equal(await popupA.locator('#grantAllSitesBtn').isEnabled(), true);
  assert.equal(await popupA.locator('#privacyLink').getAttribute('href'), 'privacy.html');

  // Verify privacy.html discloses all 6 endpoints and v0.6.0 optional_host_permissions without scripts/external assets
  const privacyPage = await contextA.newPage();
  const privacyErrors = [];
  privacyPage.on('pageerror', err => privacyErrors.push(err.message));
  await privacyPage.goto(`chrome-extension://${extIdA}/privacy.html`);
  const privacyCheck = await privacyPage.evaluate(() => {
    const text = document.body.innerText;
    const endpoints = ['/collect', '/collect/visit', '/collect/feed', '/diet/pulse', '/pair/request', '/pair/claim'];
    const externalRefs = [...document.querySelectorAll('script, link[href^="http"], img[src^="http"]')].length;
    return {
      missing: endpoints.filter(ep => !text.includes(ep)),
      hasVersion: text.includes('0.6.0'),
      hasOptionalPerms: text.includes('optional_host_permissions'),
      externalRefs,
    };
  });
  assert.deepEqual(privacyCheck.missing, [], 'privacy.html must disclose all 6 endpoints');
  assert.equal(privacyCheck.hasVersion, true, 'privacy.html must reflect v0.6.0');
  assert.equal(privacyCheck.hasOptionalPerms, true, 'privacy.html must disclose optional_host_permissions');
  assert.equal(privacyCheck.externalRefs, 0, 'privacy.html must have zero scripts or external assets');
  assert.deepEqual(privacyErrors, []);
  await privacyPage.close();
  pass(`Phase A: compact ${restingHeightA}px two-button consent popup and v0.6.0 privacy.html verified`);

  // Clicking toggleBtn before granting any website keeps enabled: false and #optInBanner visible
  await popupA.bringToFront();
  await popupA.locator('#toggleBtn').click();
  await delay(200);
  assert.equal((await msgA('GET_STATUS')).enabled, false, 'toggleBtn must not claim enabled with zero granted sites');
  assert.equal(await popupA.locator('#optInBanner').isVisible(), true);
  assert.ok((await popupA.locator('#result').textContent()).includes('仅授权当前站点'));

  // Visiting an ungranted external page produces zero content script injection and zero queue entries
  const ungrantedPage = await contextA.newPage();
  await ungrantedPage.goto(`http://fixture.test:${pagePort}/ungranted`);
  await delay(1400);
  const mountedOnUngranted = await ungrantedPage.evaluate(() => Boolean(window.__idmCollectorMounted));
  assert.equal(mountedOnUngranted, false, 'Ungranted page must receive zero content script injection');
  assert.equal((await msgA('GET_STATUS')).queueSize, 0);
  await ungrantedPage.close();
  pass('Phase A: zero injection on ungranted pages and truthful toggle guard before authorization');

  // Real loopback PKCE 1-click pairing works BEFORE any external site permission is granted!
  await popupA.bringToFront();
  await popupA.locator('#settingsDetails').evaluate(el => { el.open = true; });
  assert.equal(await popupA.locator('#permScopeSummary').textContent(), '尚未授权');
  await popupA.locator('#endpoint').fill(api + '/collect');
  await popupA.locator('#saveBtn').click();
  await popupA.waitForFunction(() => document.querySelector('#result').textContent === '配置已保存。' && !document.querySelector('#saveBtn').disabled);
  await popupA.locator('#pairBtn').click();
  await until(async () => (await popupA.locator('#pairHint').textContent()).includes('校验码：'), 'Phase A loopback PKCE initiated');
  const pendingA = (await (await fetch(api + '/pair/pending', { headers: authHeaders })).json()).pending;
  assert.equal(pendingA.length, 1);
  assert.ok((await popupA.locator('#pairHint').textContent()).includes(pendingA[0].verification_code));
  assert.equal((await fetch(`${api}/pair/approve/${pendingA[0].request_id}`, {
    method: 'POST', headers: { ...authHeaders, 'X-IDM-Confirm': 'approve-pairing' },
  })).status, 200);
  await until(async () => (await msgA('GET_STATUS')).paired && await popupA.locator('#disconnectBtn').isVisible(), 'Phase A loopback PKCE approved');
  const settingsAfterA = await msgA('GET_SETTINGS');
  assert.equal(settingsAfterA.settings.hasApiToken, true);
  assert.equal('apiToken' in settingsAfterA.settings, false);
  assert.deepEqual(errorsA, []);
  await contextA.close();
  contextA = null;
  pass('Phase A: real loopback PKCE 1-click pairing succeeds before any external website grant');
}

async function runPhaseB(api, pagePort, stubPort) {
  buildPhaseBExtensionCopy();
  const options = {
    channel: 'chromium',
    headless: true,
    args: [
      `--disable-extensions-except=${phaseBExtension}`,
      `--load-extension=${phaseBExtension}`,
      '--host-resolver-rules=MAP fixture.test 127.0.0.1,MAP video.bilibili.com 127.0.0.1,MAP www.weibo.com 127.0.0.1',
      '--no-proxy-server',
    ],
  };
  context = await chromium.launchPersistentContext(profileB, options);
  const worker = context.serviceWorkers()[0] || await context.waitForEvent('serviceworker');
  const extensionId = new URL(worker.url()).host;
  const popupUrl = `chrome-extension://${extensionId}/popup.html`;

  // Verify real dynamic chrome.scripting.registerContentScripts registered cleanly (no static content_scripts!)
  await until(async () => {
    const scripts = await worker.evaluate(() => chrome.scripting.getRegisteredContentScripts({ ids: ['idm-collector-content'] }));
    return scripts.length === 1;
  }, 'Phase B dynamic content script registered');
  const [dynSpec] = await worker.evaluate(() => chrome.scripting.getRegisteredContentScripts({ ids: ['idm-collector-content'] }));
  assert.deepEqual(
    [...dynSpec.matches].sort(),
    ['http://fixture.test/*', 'http://video.bilibili.com/*', 'http://www.weibo.com/*'],
    'Dynamic registration must include only sanitized non-loopback granted test origins',
  );
  assert.deepEqual(dynSpec.js, ['readability.js', 'content.js']);
  assert.equal(dynSpec.allFrames, false);
  assert.equal(dynSpec.persistAcrossSessions, true);
  assert.equal(dynSpec.excludeMatches.length, 10, 'All 10 loopback excludeMatches must be registered');
  pass('Phase B: background.js dynamically registers idm-collector-content with 10 loopback excludes and zero static content_scripts');

  let popup = await context.newPage(); await popup.goto(popupUrl);
  const errors = [];
  popup.on('pageerror', error => errors.push(error.message));
  const message = (type, payload) => popup.evaluate(({ type, payload }) => chrome.runtime.sendMessage({ type, payload }), { type, payload });
  const status = () => message('GET_STATUS');
  async function openSettings() {
    await popup.bringToFront();
    await popup.locator('#settingsDetails').evaluate(el => { el.open = true; });
  }
  async function settings(endpoint, blocked = '') {
    await openSettings(); await popup.locator('#endpoint').fill(endpoint);
    await popup.locator('#apiToken').fill(collectorKey);
    await popup.locator('#blockedDomains').fill(blocked); await popup.locator('#saveBtn').click();
    await popup.waitForFunction(() => document.querySelector('#result').textContent === '配置已保存。' && !document.querySelector('#saveBtn').disabled);
  }
  async function flush() {
    await popup.bringToFront(); await popup.locator('#flushBtn').click();
    await popup.waitForFunction(() => !document.querySelector('#flushBtn').disabled && !document.querySelector('#result').textContent.includes('正在等待'));
  }

  assert.equal((await status()).enabled, false);
  const restingHeightDisabled = await popup.evaluate(() => Math.ceil(document.querySelector('.wrap').getBoundingClientRect().height));
  assert.ok(restingHeightDisabled <= 540, `Expected collapsed popup height <= 540px when disabled, got ${restingHeightDisabled}px`);
  assert.equal(await popup.locator('#optInBanner').isVisible(), true);

  let page = await context.newPage(); await page.goto(`http://fixture.test:${pagePort}/first?token=SECRET_QUERY&topic=tests`);
  await delay(1800); assert.equal((await status()).queueSize, 0);
  pass(`Phase B: fresh install stays disabled on a static page with compact ${restingHeightDisabled}px opt-in banner`);

  await settings(api + '/collect');
  assert.equal(await popup.locator('#permScopeSummary').textContent(), '已授权 3 个站点');
  const redacted = await message('GET_SETTINGS');
  assert.equal(redacted.settings.hasApiToken, true);
  assert.equal('apiToken' in redacted.settings, false, 'GET_SETTINGS must not expose raw apiToken');
  await popup.locator('#toggleBtn').click();
  await until(async () => (await status()).enabled, 'enabled');
  await popup.locator('#settingsDetails').evaluate(el => { el.open = false; });
  const restingHeightEnabled = await popup.evaluate(() => Math.ceil(document.querySelector('.wrap').getBoundingClientRect().height));
  assert.ok(restingHeightEnabled <= 540, `Expected collapsed popup height <= 540px when enabled, got ${restingHeightEnabled}px`);
  assert.equal(await popup.locator('#optInBanner').isHidden(), true, 'Opt-in banner hides once enabled with grants');
  await page.bringToFront();
  await until(async () => (await status()).queueSize === 1, 'initial page collection');
  pass('Phase B: explicit enable collects an already loaded static page via dynamic content script');

  await flush(); assert.equal((await status()).queueSize, 0);
  let rows = await (await fetch(api + '/items', { headers: authHeaders })).json(); assert.equal(rows.total, 1);
  const saved = rows.items[0];
  assert.equal(saved.url.includes('SECRET_QUERY'), false); assert.equal(saved.url.includes('topic=tests'), true);
  assert.equal(saved.text.includes('PRIVATE_'), false); assert.deepEqual(Object.keys(saved.meta), ['pluginVersion']);
  assert.equal(saved.meta.pluginVersion, '0.6.0');
  assert.equal(saved.author, 'Synthetic Reviewer');
  assert.deepEqual(saved.tags, ['WAL模式', '架构设计', '存储引擎', 'SQLite']);
  pass('Phase B: real API confirms saved v0.6.0 record with distilled nutrition tags and author; form/editor text, token and referrer absent');

  // Smart Ingredient Gate automatically skips search result noise pages
  await page.bringToFront();
  await page.goto(`http://fixture.test:${pagePort}/search?q=noise`);
  await delay(1600);
  assert.equal((await status()).queueSize, 0);
  await popup.bringToFront();
  await until(async () => (await popup.locator('#activeSiteBadge').textContent()) === '净菜自动跳过', 'popup identifies noise URL');
  pass('Phase B: smartFilter skips search result noise pages and surfaces live ingredient badge in popup');

  // Dual-Ledger Portal Feed Snacking tracks rhythm on /collect/feed without scraping DOM into /items
  await page.bringToFront();
  await page.goto(`http://www.weibo.com:${pagePort}/`);
  await delay(1400);
  await page.evaluate(() => { window.scrollTo(0, 620); });
  await delay(200);
  await page.evaluate(() => { window.scrollTo(0, 1280); });
  await delay(400);
  assert.equal((await status()).queueSize, 0, 'Portal feed never enters article ingest queue');
  await popup.bringToFront();
  await until(async () => (await popup.locator('#activeSiteBadge').textContent()) === '瀑布流仅计节律', 'popup identifies portal feed dual-ledger mode');
  await page.bringToFront();
  await page.goto('about:blank');
  await until(async () => {
    const m = await (await fetch(api + '/dashboard/metabolism?days=7', { headers: authHeaders })).json();
    return m?.feed_snacking?.session_count >= 1 && m.feed_snacking.top_hosts?.some(h => h.host === 'weibo.com');
  }, 'Portal feed snacking session recorded in /dashboard/metabolism');
  assert.equal((await (await fetch(api + '/items', { headers: authHeaders })).json()).total, 1, 'Portal feed leaves saved /items count untouched');
  pass('Phase B: dual-ledger portal feed tracks foreground rhythm in /collect/feed without polluting saved /items');

  await page.bringToFront();
  await page.goto(`http://fixture.test:${pagePort}/first?topic=tests`);
  await page.bringToFront();
  await page.evaluate(() => { history.pushState({}, '', '/spa'); document.title = 'Synthetic SPA route'; });
  await until(async () => (await status()).queueSize === 1, 'SPA route collection');
  await flush(); rows = await (await fetch(api + '/items', { headers: authHeaders })).json(); assert.equal(rows.total, 2);
  pass('Phase B: page-world SPA navigation is collected without reloading');

  await settings(api + '/collect', 'fixture.test'); await page.bringToFront(); await page.goto(`http://fixture.test:${pagePort}/blocked`);
  await delay(1800); assert.equal((await status()).queueSize, 0);
  pass('Phase B: domain exclusion blocks fresh page collection');

  await settings(api + '/collect'); await page.bringToFront(); await page.goto(`http://fixture.test:${pagePort}/password`);
  await page.evaluate(() => { const input = document.createElement('input'); input.type = 'password'; document.body.appendChild(input); });
  await delay(1800); assert.equal((await status()).queueSize, 0);
  pass('Phase B: password page is skipped');

  // Offline endpoint uses an ephemeral port whose probe has just been closed.
  const offlineProbe = http.createServer(); const offlinePort = await listen(offlineProbe); await close(offlineProbe);
  await settings(`http://127.0.0.1:${offlinePort}/collect`);
  await page.bringToFront(); await page.goto(`http://fixture.test:${pagePort}/offline`);
  await until(async () => (await status()).queueSize === 1, 'offline queued'); await flush();
  assert.equal((await status()).queueSize, 1); assert.equal((await status()).stats.lastError, 'network_error');
  await context.close(); context = await chromium.launchPersistentContext(profileB, options);
  const workerAfterRestart = context.serviceWorkers()[0] || await context.waitForEvent('serviceworker');
  await until(async () => {
    const scripts = await workerAfterRestart.evaluate(() => chrome.scripting.getRegisteredContentScripts({ ids: ['idm-collector-content'] }));
    return scripts.length === 1;
  }, 'Dynamic content script reconciled after Chromium restart');
  const persistedScripts = await workerAfterRestart.evaluate(() => chrome.scripting.getRegisteredContentScripts({ ids: ['idm-collector-content'] }));
  assert.equal(persistedScripts.length, 1, 'Dynamic content script must survive/reconcile across full Chromium restart');
  assert.equal(persistedScripts[0].persistAcrossSessions, true);
  popup = await context.newPage(); await popup.goto(popupUrl);
  assert.equal((await status()).queueSize, 1); assert.equal((await status()).enabled, true);
  await settings(api + '/collect'); await flush();
  assert.equal((await status()).queueSize, 0); rows = await (await fetch(api + '/items', { headers: authHeaders })).json(); assert.equal(rows.total, 3);
  pass('Phase B: offline data, opt-in, and dynamic script registration survive browser/worker restart, then reach real API');

  await settings(`http://127.0.0.1:${stubPort}/collect`);
  page = await context.newPage(); await page.goto(`http://fixture.test:${pagePort}/bad-ack`);
  await until(async () => (await status()).queueSize === 1, 'bad ack page queued'); await flush();
  assert.equal((await status()).queueSize, 1); assert.equal((await status()).stats.lastError, 'invalid_ack');
  pass('Phase B: HTTP 200 with invalid acknowledgement keeps the record');

  stubMode = 'reject'; await flush(); assert.equal((await status()).blockedCount, 1);
  stubMode = 'ok'; await popup.locator('#retryBtn').click();
  await until(async () => (await status()).queueSize === 0, 'manual retry recovers');
  pass('Phase B: 422 quarantines a record; explicit retry can recover');

  stubMode = 'hold';
  await page.bringToFront(); await page.goto(`http://fixture.test:${pagePort}/pause-in-flight`);
  await until(async () => (await status()).queueSize === 1, 'in-flight page queued');
  const before = stubRequests; await popup.bringToFront(); await popup.locator('#flushBtn').click();
  await until(() => stubRequests > before, 'request reached holding server');
  assert.equal(await popup.locator('#toggleBtn').isEnabled(), true);
  await popup.locator('#toggleBtn').click(); await until(async () => !(await status()).enabled, 'pause during sync');
  await until(async () => !(await status()).syncing, 'in-flight sync cancelled');
  assert.equal((await status()).queueSize, 1);
  await popup.locator('#clearBtn').click();
  await until(async () => (await popup.locator('#clearBtn').textContent()) === '再次点击确认清空', 'clearBtn armed for inline confirmation');
  assert.equal((await status()).queueSize, 1, 'first click on clearBtn must not clear queue immediately');
  await popup.locator('#clearBtn').click();
  await until(async () => (await status()).queueSize === 0, 'clear queue');
  pass('Phase B: popup pause stays usable during request and inline two-step clear removes only pending queue');

  await openSettings();
  await popup.locator('#disconnectBtn').click();
  await until(async () => (await popup.locator('#disconnectBtn').textContent()) === '再次点击确认断开', 'disconnectBtn armed for inline confirmation');
  assert.equal((await status()).paired, true, 'first click on disconnectBtn must not disconnect immediately');
  await popup.locator('#disconnectBtn').click();
  await until(async () => !(await status()).paired, 'disconnected before 1-click handshake');
  await popup.locator('#endpoint').fill(api + '/collect');
  await popup.locator('#saveBtn').click();
  await popup.waitForFunction(() => document.querySelector('#result').textContent === '配置已保存。' && !document.querySelector('#saveBtn').disabled);
  await popup.locator('#pairBtn').click();
  await until(async () => (await popup.locator('#pairHint').textContent()).includes('校验码：'), '1-click PKCE pairing initiated');
  const pendingList = (await (await fetch(api + '/pair/pending', { headers: authHeaders })).json()).pending;
  assert.equal(pendingList.length, 1);
  assert.ok((await popup.locator('#pairHint').textContent()).includes(pendingList[0].verification_code));
  // Reopening popup while pairing is pending displays verification code immediately (no 2s blank delay)
  const freshPairPopup = await context.newPage();
  const reopenStart = Date.now();
  await freshPairPopup.goto(popupUrl);
  await freshPairPopup.waitForFunction(
    code => (document.querySelector('#pairHint')?.textContent || '').includes(code),
    pendingList[0].verification_code,
    { timeout: 1500 },
  );
  const reopenElapsedMs = Date.now() - reopenStart;
  assert.ok(reopenElapsedMs < 1500, `Expected immediate pending pairing display, got ${reopenElapsedMs}ms`);
  await freshPairPopup.close();
  await popup.bringToFront();
  assert.equal((await fetch(`${api}/pair/approve/${pendingList[0].request_id}`, {
    method: 'POST', headers: { ...authHeaders, 'X-IDM-Confirm': 'approve-pairing' },
  })).status, 200);
  await until(async () => (await status()).paired && await popup.locator('#apiToken').inputValue() === ''
    && (await popup.locator('#apiToken').getAttribute('placeholder') || '').includes('已配对')
    && await popup.locator('#disconnectBtn').isVisible(), '1-click PKCE pairing auto-receives write-only collector key');
  const afterPairSettings = await message('GET_SETTINGS');
  assert.equal(afterPairSettings.settings.hasApiToken, true);
  assert.equal('apiToken' in afterPairSettings.settings, false);
  pass('Phase B: extension popup 1-click PKCE handshake pairs write-only collector key without exposing raw token');

  // Verify Founding Principle: opening Bilibili content in deep_work NEVER fires topic-bias nudge,
  // while real rapid <15s bouncing DOES attach the closed Shadow-DOM Dynamic Island rapid_switch capsule.
  assert.equal((await fetch(api + '/diet/mode', {
    method: 'POST',
    headers: { ...authHeaders, 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode: 'deep_work' }),
  })).status, 200);
  await popup.bringToFront();
  await popup.locator('#toggleBtn').click();
  await until(async () => (await status()).enabled, 're-enabled after PKCE pairing');
  const queueBeforeBili = (await status()).queueSize;
  await page.bringToFront();
  await page.goto(`http://video.bilibili.com:${pagePort}/documentary`);
  await until(async () => (await status()).queueSize > queueBeforeBili, 'Bilibili documentary ingested in deep_work');
  await delay(600);
  assert.equal(
    await page.locator('#idm-ambient-focus-host').count(),
    0,
    'Opening a Bilibili content page in deep_work must NEVER trigger a topic-bias capsule',
  );
  // Keep >=1.2s active dwell (<15s) per page to trigger mode-calibrated rapid_switch (deep_work threshold = 3)
  await delay(700);
  let capsuleAttached = false;
  for (const slug of ['bounce-1', 'bounce-2', 'bounce-3', 'bounce-4']) {
    const prevQ = (await status()).queueSize;
    await page.bringToFront();
    await page.goto(`http://video.bilibili.com:${pagePort}/${slug}`);
    await until(
      async () => (await status()).queueSize > prevQ || (await page.locator('#idm-ambient-focus-host').count()) > 0,
      `rapid bounce ${slug} processed`,
    );
    await delay(400);
    if ((await page.locator('#idm-ambient-focus-host').count()) > 0) {
      capsuleAttached = true;
      break;
    }
    await delay(900);
  }
  assert.equal(capsuleAttached, true, 'Rapid <15s bouncing in deep_work must attach closed Shadow-DOM capsule');
  const capsuleInfo = await page.evaluate(() => {
    const host = document.querySelector('#idm-ambient-focus-host');
    return {
      attr: host?.getAttribute('data-idm-capsule'),
      mode: host?.getAttribute('data-idm-mode'),
      shadowRootIsNull: host?.shadowRoot === null,
    };
  });
  assert.equal(capsuleInfo.attr, 'rapid_switch', 'Dynamic Island capsule reports rapid_switch attribute');
  assert.equal(capsuleInfo.mode, 'deep_work', 'Dynamic Island capsule records active deep_work mode');
  assert.equal(capsuleInfo.shadowRootIsNull, true, 'Dynamic Island capsule uses closed Shadow DOM');
  pass('Phase B: Bilibili content in deep_work triggers zero topic-policing nudge; rapid <15s bouncing attaches closed Shadow-DOM rapid_switch capsule');

  // Verify 1-click site block/restore and pocket diet mode switcher in popup
  await popup.bringToFront();
  await until(async () => (await popup.locator('#activeSiteHost').textContent()) === 'video.bilibili.com', 'popup shows active tab host');
  await popup.locator('#toggleSiteBlockBtn').click();
  await until(async () => (await popup.locator('#activeSiteBadge').textContent()) === '不记录此站', '1-click site block applied');
  await openSettings();
  assert.ok((await popup.locator('#blockedDomains').inputValue()).includes('video.bilibili.com'));
  await popup.locator('#toggleSiteBlockBtn').click();
  await until(async () => (await popup.locator('#activeSiteBadge').textContent()) === '● 正常收录食材', '1-click site restore applied');
  await popup.locator('#dietModeBar [data-mode="deep_work"]').click();
  await popup.waitForFunction(() => {
    const activeBtn = document.querySelector('#dietModeBar [data-mode="deep_work"]');
    const syncBtn = document.querySelector('#dietModeBar [data-mode="sync"]');
    return activeBtn && !activeBtn.disabled && activeBtn.classList.contains('is-active') && !syncBtn.classList.contains('is-active');
  });
  assert.equal((await status()).localDietMode, 'deep_work');
  // Verify keyboard ArrowRight roving tabindex on radiogroup
  await popup.locator('#dietModeBar [data-mode="deep_work"]').focus();
  await popup.keyboard.press('ArrowRight');
  await until(async () => (await status()).localDietMode === 'exploration', 'keyboard ArrowRight switches diet mode');
  pass('Phase B: popup 1-click site block/restore, pocket recipe switcher, and keyboard radiogroup persist cleanly');

  // Verify delayed GET_SETTINGS keeps toggleSiteBlockBtn and settings controls disabled until loaded
  const delayedPopup = await context.newPage();
  await delayedPopup.addInitScript(() => {
    const origSend = chrome.runtime.sendMessage.bind(chrome.runtime);
    chrome.runtime.sendMessage = (msg, cb) => {
      if (msg?.type === 'GET_SETTINGS') {
        window.__releaseSettings = () => origSend(msg, cb);
        return;
      }
      return origSend(msg, cb);
    };
  });
  await delayedPopup.goto(popupUrl);
  await delayedPopup.waitForFunction(() => Boolean(window.__releaseSettings) && document.querySelector('#activeSiteHost')?.textContent === 'video.bilibili.com');
  assert.equal(await delayedPopup.locator('#toggleSiteBlockBtn').isDisabled(), true, 'toggleSiteBlockBtn must stay disabled while GET_SETTINGS is pending');
  assert.equal(await delayedPopup.locator('#smartFilter').isDisabled(), true, 'smartFilter must stay disabled while GET_SETTINGS is pending');
  assert.equal(await delayedPopup.locator('#ambientNudge').isDisabled(), true, 'ambientNudge must stay disabled while GET_SETTINGS is pending');
  assert.equal(await delayedPopup.locator('#pairBtn').isDisabled(), true, 'pairBtn must stay disabled while GET_SETTINGS is pending');
  assert.equal(await delayedPopup.locator('#dietModeBar [data-mode="deep_work"]').isDisabled(), true, 'mode pills must stay disabled while GET_SETTINGS is pending');
  for (const sel of ['#apiToken', '#endpoint', '#flushIntervalMinutes', '#minTextLength', '#blockedDomains']) {
    assert.equal(await delayedPopup.locator(sel).isDisabled(), true, `${sel} must stay disabled while GET_SETTINGS is pending`);
  }
  await delayedPopup.evaluate(() => window.__releaseSettings());
  await delayedPopup.waitForFunction(() => !document.querySelector('#toggleSiteBlockBtn').disabled);
  for (const sel of ['#apiToken', '#endpoint', '#flushIntervalMinutes', '#minTextLength', '#blockedDomains']) {
    assert.equal(await delayedPopup.locator(sel).isDisabled(), false, `${sel} must enable after GET_SETTINGS resolves`);
  }
  await delayedPopup.close();
  pass('Phase B: delayed GET_SETTINGS keeps toggleSiteBlockBtn and settings controls disabled until loaded');

  await popup.bringToFront();
  await popup.locator('#settingsDetails').evaluate(el => { el.open = false; });
  await popup.mouse.move(0, 0);
  await delay(250);
  await popup.screenshot({ path: path.join(artifacts, 'popup.png'), fullPage: true });
  assert.deepEqual(errors, []);
  fs.writeFileSync(path.join(artifacts, 'verification.json'), JSON.stringify({ browser: context.browser()?.version(), checks, temporaryData: true }, null, 2));
  console.log(JSON.stringify({ passed: checks.length, artifacts, temp }, null, 2));
}

async function run() {
  const pagePort = await listen(pageServer), stubPort = await listen(stub);
  const portProbe = http.createServer(); const apiPort = await listen(portProbe); await close(portProbe);
  const api = `http://127.0.0.1:${apiPort}`;
  backend = spawn(resolvePython(), ['-m', 'uvicorn', 'src.backend_api.app:app', '--host', '127.0.0.1', '--port', String(apiPort)], {
    cwd: root, windowsHide: true, env: { ...process.env, IDM_DB_PATH: path.join(temp, 'synthetic.sqlite3'), IDM_ADMIN_TOKEN: adminKey, IDM_COLLECTOR_TOKEN: collectorKey, HF_HUB_OFFLINE: '1', TRANSFORMERS_OFFLINE: '1', PYTHONUTF8: '1' },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  backend.stdout.on('data', data => { backendLog += data; }); backend.stderr.on('data', data => { backendLog += data; });
  backend.on('error', error => { backendLog += error.message; });
  await until(async () => { try { return (await fetch(api + '/health')).ok; } catch { return false; } }, 'API ready');
  assert.equal((await fetch(api + '/items')).status, 401);

  await runPhaseA(api, pagePort);
  await runPhaseB(api, pagePort, stubPort);
}
run().catch(error => { console.error(error); console.error(backendLog.slice(-3000)); process.exitCode = 1; }).finally(async () => {
  if (contextA) {
    try { await contextA.close(); } catch (err) { console.error('Teardown contextA.close failed:', err); }
  }
  if (context) {
    try { await context.close(); } catch (err) { console.error('Teardown context.close failed:', err); }
  }
  if (backend) {
    try { await stopProcess(backend); } catch (err) { console.error('Teardown backend stop failed:', err); }
  }
  try { await close(pageServer); } catch (err) { console.error('Teardown pageServer.close failed:', err); }
  try { await close(stub); } catch (err) { console.error('Teardown stub.close failed:', err); }
  try { fs.rmSync(temp, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch (err) { console.error('Teardown temp cleanup failed:', err); }
});
