/* Real unpacked extension + real FastAPI, synthetic pages and a temporary profile/DB only.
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
const profile = path.join(temp, 'profile');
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
let context, backend, backendLog = '', stubMode = 'invalid', stubRequests = 0;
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
  const options = { channel: 'chromium', headless: true, args: [
    `--disable-extensions-except=${extension}`, `--load-extension=${extension}`,
    '--host-resolver-rules=MAP fixture.test 127.0.0.1,MAP video.bilibili.com 127.0.0.1,MAP www.weibo.com 127.0.0.1', '--no-proxy-server',
  ] };
  context = await chromium.launchPersistentContext(profile, options);
  const worker = context.serviceWorkers()[0] || await context.waitForEvent('serviceworker');
  const extensionId = new URL(worker.url()).host;
  const popupUrl = `chrome-extension://${extensionId}/popup.html`;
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
  assert.ok(restingHeightDisabled <= 600, `Expected collapsed popup height <= 600px when disabled, got ${restingHeightDisabled}px`);
  assert.ok(restingHeightDisabled <= 540, `Expected collapsed popup height <= 540px when disabled, got ${restingHeightDisabled}px`);
  assert.equal(await popup.locator('#optInBanner').isVisible(), true, 'First-run opt-in disclosure banner must be visible before enabling');
  assert.equal(await popup.locator('#privacyLink').getAttribute('href'), 'privacy.html', '#privacyLink must open local privacy.html');
  const privacyPage = await context.newPage();
  const privacyErrors = [];
  privacyPage.on('pageerror', err => privacyErrors.push(err.message));
  await privacyPage.goto(`chrome-extension://${extensionId}/privacy.html`);
  const privacyCheck = await privacyPage.evaluate(() => {
    const text = document.body.innerText;
    const endpoints = ['/collect', '/collect/visit', '/collect/feed', '/diet/pulse', '/pair/request', '/pair/claim'];
    const externalRefs = [...document.querySelectorAll('script, link[href^="http"], img[src^="http"]')].length;
    return { missing: endpoints.filter(ep => !text.includes(ep)), externalRefs };
  });
  assert.deepEqual(privacyCheck.missing, [], 'privacy.html must disclose all 6 endpoints');
  assert.equal(privacyCheck.externalRefs, 0, 'privacy.html must have zero scripts or external assets');
  assert.deepEqual(privacyErrors, []);
  await privacyPage.close();
  await popup.bringToFront();
  pass('privacy.html opens cleanly with all 6 endpoints and zero scripts or external assets');
  let page = await context.newPage(); await page.goto(`http://fixture.test:${pagePort}/first?token=SECRET_QUERY&topic=tests`);
  await delay(1800); assert.equal((await status()).queueSize, 0);
  pass(`fresh install stays disabled on a static page with compact ${restingHeightDisabled}px opt-in disclosure banner`);
  await settings(api + '/collect');
  const redacted = await message('GET_SETTINGS');
  assert.equal(redacted.settings.hasApiToken, true);
  assert.equal('apiToken' in redacted.settings, false, 'GET_SETTINGS must not expose raw apiToken');
  await popup.locator('#toggleBtn').click();
  await until(async () => (await status()).enabled, 'enabled');
  await popup.locator('#settingsDetails').evaluate(el => { el.open = false; });
  const restingHeightEnabled = await popup.evaluate(() => Math.ceil(document.querySelector('.wrap').getBoundingClientRect().height));
  assert.ok(restingHeightEnabled <= 540, `Expected collapsed popup height <= 540px when enabled, got ${restingHeightEnabled}px`);
  assert.equal(await popup.locator('#optInBanner').isHidden(), true, 'Opt-in banner hides once enabled');
  await page.bringToFront();
  await until(async () => (await status()).queueSize === 1, 'initial page collection');
  pass('explicit enable collects an already loaded static page');
  await flush(); assert.equal((await status()).queueSize, 0);
  let rows = await (await fetch(api + '/items', { headers: authHeaders })).json(); assert.equal(rows.total, 1);
  const saved = rows.items[0];
  assert.equal(saved.url.includes('SECRET_QUERY'), false); assert.equal(saved.url.includes('topic=tests'), true);
  assert.equal(saved.text.includes('PRIVATE_'), false); assert.deepEqual(Object.keys(saved.meta), ['pluginVersion']);
  assert.equal(saved.author, 'Synthetic Reviewer');
  assert.deepEqual(saved.tags, ['WAL模式', '架构设计', '存储引擎', 'SQLite']);
  pass('real API confirms saved record with distilled nutrition tags and author; form/editor text, token and referrer are absent');

  // Smart Ingredient Gate automatically skips search result noise pages
  await page.bringToFront();
  await page.goto(`http://fixture.test:${pagePort}/search?q=noise`);
  await delay(1600);
  assert.equal((await status()).queueSize, 0);
  await popup.bringToFront();
  await until(async () => (await popup.locator('#activeSiteBadge').textContent()) === '净菜自动跳过', 'popup identifies noise URL');
  pass('smartFilter skips search result noise pages and surfaces live ingredient badge in popup');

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
  pass('dual-ledger portal feed tracks foreground rhythm in /collect/feed without polluting saved /items');
  await page.bringToFront();
  await page.goto(`http://fixture.test:${pagePort}/first?topic=tests`);
  await page.bringToFront();
  await page.evaluate(() => { history.pushState({}, '', '/spa'); document.title = 'Synthetic SPA route'; });
  await until(async () => (await status()).queueSize === 1, 'SPA route collection');
  await flush(); rows = await (await fetch(api + '/items', { headers: authHeaders })).json(); assert.equal(rows.total, 2);
  pass('page-world SPA navigation is collected without reloading');
  await settings(api + '/collect', 'fixture.test'); await page.bringToFront(); await page.goto(`http://fixture.test:${pagePort}/blocked`);
  await delay(1800); assert.equal((await status()).queueSize, 0);
  pass('domain exclusion blocks fresh page collection');
  await settings(api + '/collect'); await page.bringToFront(); await page.goto(`http://fixture.test:${pagePort}/password`);
  await page.evaluate(() => { const input = document.createElement('input'); input.type = 'password'; document.body.appendChild(input); });
  await delay(1800); assert.equal((await status()).queueSize, 0);
  pass('password page is skipped');

  // Offline endpoint uses an ephemeral port whose probe has just been closed.
  const offlineProbe = http.createServer(); const offlinePort = await listen(offlineProbe); await close(offlineProbe);
  await settings(`http://127.0.0.1:${offlinePort}/collect`);
  await page.bringToFront(); await page.goto(`http://fixture.test:${pagePort}/offline`);
  await until(async () => (await status()).queueSize === 1, 'offline queued'); await flush();
  assert.equal((await status()).queueSize, 1); assert.equal((await status()).stats.lastError, 'network_error');
  await context.close(); context = await chromium.launchPersistentContext(profile, options);
  popup = await context.newPage(); await popup.goto(popupUrl);
  assert.equal((await status()).queueSize, 1); assert.equal((await status()).enabled, true);
  await settings(api + '/collect'); await flush();
  assert.equal((await status()).queueSize, 0); rows = await (await fetch(api + '/items', { headers: authHeaders })).json(); assert.equal(rows.total, 3);
  pass('offline data and opt-in survive browser/worker restart, then reach real API');

  await settings(`http://127.0.0.1:${stubPort}/collect`);
  page = await context.newPage(); await page.goto(`http://fixture.test:${pagePort}/bad-ack`);
  await until(async () => (await status()).queueSize === 1, 'bad ack page queued'); await flush();
  assert.equal((await status()).queueSize, 1); assert.equal((await status()).stats.lastError, 'invalid_ack');
  pass('HTTP 200 with invalid acknowledgement keeps the record');
  stubMode = 'reject'; await flush(); assert.equal((await status()).blockedCount, 1);
  stubMode = 'ok'; await popup.locator('#retryBtn').click();
  await until(async () => (await status()).queueSize === 0, 'manual retry recovers');
  pass('422 quarantines a record; explicit retry can recover');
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
  pass('popup pause stays usable during request and inline two-step clear removes only pending queue');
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
  pass('extension popup 1-click PKCE handshake pairs write-only collector key without exposing raw token');

  // Verify closed Shadow-DOM Dynamic Island Ambient Focus Capsule on Diet Mode drift
  assert.equal((await fetch(api + '/diet/mode', {
    method: 'POST',
    headers: { ...authHeaders, 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode: 'deep_work' }),
  })).status, 200);
  await popup.bringToFront();
  await popup.locator('#toggleBtn').click();
  await until(async () => (await status()).enabled, 're-enabled after PKCE pairing');
  await page.bringToFront();
  await page.goto(`http://video.bilibili.com:${pagePort}/distraction`);
  await page.locator('#idm-ambient-focus-host').waitFor({ state: 'attached', timeout: 10000 });
  const capsuleInfo = await page.evaluate(() => {
    const host = document.querySelector('#idm-ambient-focus-host');
    return { attr: host?.getAttribute('data-idm-capsule'), shadowRootIsNull: host?.shadowRoot === null };
  });
  assert.equal(capsuleInfo.attr, 'diet_drift', 'Dynamic Island capsule reports diet_drift attribute');
  assert.equal(capsuleInfo.shadowRootIsNull, true, 'Dynamic Island capsule uses closed Shadow DOM');
  pass('closed Shadow-DOM Dynamic Island diet capsule attaches cleanly on recipe drift');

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
  pass('popup 1-click site block/restore, pocket recipe switcher, and keyboard radiogroup persist cleanly');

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
  pass('delayed GET_SETTINGS keeps toggleSiteBlockBtn and settings controls disabled until loaded');

  await popup.bringToFront();
  await popup.locator('#settingsDetails').evaluate(el => { el.open = false; });
  await popup.mouse.move(0, 0);
  await delay(250);
  await popup.screenshot({ path: path.join(artifacts, 'popup.png'), fullPage: true });
  assert.deepEqual(errors, []);
  fs.writeFileSync(path.join(artifacts, 'verification.json'), JSON.stringify({ browser: context.browser()?.version(), checks, temporaryData: true }, null, 2));
  console.log(JSON.stringify({ passed: checks.length, artifacts, temp }, null, 2));
}
run().catch(error => { console.error(error); console.error(backendLog.slice(-3000)); process.exitCode = 1; }).finally(async () => {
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
