/* Deterministic CWS 1280x800 24-bit RGB screenshots, README showcase refresh & multi-viewport QA capture.
 *
 * Safety invariants:
 * - Uses ONLY an isolated temporary SQLite database seeded by scripts/seed_demo_showcase.py.
 * - Uses ephemeral randomBytes tokens and an isolated temporary Chromium extension profile.
 * - Never touches the user's personal database, credentials, or browser profile.
 * - Deletes all temporary directories on exit.
 *
 * Usage:
 *   node scripts/capture_showcase_and_store_screenshots.cjs
 */
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { spawn, execFileSync } = require('node:child_process');
const { randomBytes } = require('node:crypto');
const { chromium } = require('../chrome-extension/node_modules/playwright');

const ROOT = path.resolve(__dirname, '..');
const EXTENSION_DIR = path.join(ROOT, 'chrome-extension');
const STORE_ASSETS_DIR = path.join(EXTENSION_DIR, 'store-assets');
const DOCS_ASSETS_DIR = path.join(ROOT, 'docs', 'assets');
const QA_DIR = path.join(ROOT, 'output', 'playwright', 'round4');
const PNG_TO_RGB_SCRIPT = path.join(ROOT, 'scripts', 'png_to_rgb.py');
const PYTHON_BIN = process.env.IDM_TEST_PYTHON || (
  fs.existsSync(path.join(ROOT, '.venv', 'Scripts', 'python.exe'))
    ? path.join(ROOT, '.venv', 'Scripts', 'python.exe')
    : 'python'
);

const DARK_BG = '#0b0c0e';
const LIGHT_BG = '#f6f5f2';

const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

async function until(check, label, timeout = 20000) {
  const start = Date.now();
  while (Date.now() - start < timeout) {
    if (await check()) return;
    await delay(100);
  }
  throw new Error('Timed out: ' + label);
}

async function listen(server) {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  return server.address().port;
}

async function closeServer(server) {
  if (!server) return;
  if (typeof server.closeAllConnections === 'function') server.closeAllConnections();
  await new Promise(resolve => server.close(resolve));
}

function removeDirWithRetry(targetDir, attempts = 8) {
  for (let i = 0; i < attempts; i++) {
    try {
      fs.rmSync(targetDir, { recursive: true, force: true });
      return;
    } catch (err) {
      if (i === attempts - 1) {
        console.warn(`Warning: failed to remove temp dir ${targetDir}: ${err.message}`);
        return;
      }
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 180);
    }
  }
}

function flattenToRgb(filePath, bgHex, expectSize = null) {
  const args = [PNG_TO_RGB_SCRIPT, filePath, '--in-place', '--bg', bgHex];
  if (expectSize) args.push('--expect-size', expectSize);
  const raw = execFileSync(PYTHON_BIN, args, {
    cwd: ROOT,
    env: { ...process.env, PYTHONUTF8: '1' },
    encoding: 'utf8',
  });
  return JSON.parse(raw.trim());
}

function seedDemoDb(demoDbPath) {
  const py = [
    'import json, pathlib, sys',
    'from scripts.seed_demo_showcase import seed_isolated_demo_database',
    'res = seed_isolated_demo_database(pathlib.Path(sys.argv[1]), force_reset=True)',
    'print(json.dumps(res, ensure_ascii=False))',
  ].join('\n');
  const raw = execFileSync(PYTHON_BIN, ['-c', py, demoDbPath], {
    cwd: ROOT,
    env: { ...process.env, PYTHONUTF8: '1' },
    encoding: 'utf8',
  });
  return JSON.parse(raw.trim());
}

async function killProcess(proc) {
  if (!proc || proc.exitCode !== null) return;
  await new Promise(resolve => {
    const timer = setTimeout(() => {
      try { proc.kill('SIGKILL'); } catch {}
      resolve();
    }, 3000);
    proc.once('exit', () => {
      clearTimeout(timer);
      resolve();
    });
    try { proc.kill(); } catch {
      clearTimeout(timer);
      resolve();
    }
  });
}

async function connectAndRunAnalysis(page, apiUrl, adminKey) {
  await page.goto(apiUrl + '/', { waitUntil: 'domcontentloaded' });
  await page.locator('.tech-header h1').waitFor({ state: 'visible', timeout: 20000 });
  await page.evaluate(() => document.fonts.ready);

  await page.getByTestId('settings-toggle').click();
  await page.locator('.settings-panel').waitFor({ state: 'visible' });
  await page.getByTestId('pref-tab-connection').click();
  await page.getByTestId('admin-key').fill(adminKey);
  await page.getByTestId('connect').click();
  await until(async () => (await page.getByTestId('saved-total').textContent())?.trim() === '26', 'demo 26 items loaded');
  await page.getByTestId('pref-close').click();
  await page.locator('.settings-panel').waitFor({ state: 'hidden' });

  await page.getByTestId('run-analysis').click();
  await page.getByTestId('diet-narrative-receipt').waitFor({ state: 'visible', timeout: 25000 });
  await until(async () => {
    const txt = (await page.getByTestId('constellation-badge').textContent()) || '';
    return /\d+/.test(txt);
  }, 'constellation chart ready');
  await waitForChartsReady(page, 1400);
}

async function waitForChartsReady(page, settleMs = 1000) {
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  });
  await delay(settleMs);
  await page.mouse.move(0, 0);
  await delay(120);
}

async function setTheme(page, targetLight) {
  const isCurrentlyLight = await page.locator('.dashboard-container.light-mode').count() === 1;
  if (isCurrentlyLight === targetLight) return;

  await page.getByTestId('settings-toggle').click();
  await page.locator('.settings-panel').waitFor({ state: 'visible' });
  await page.getByTestId('pref-tab-appearance').click();
  await page.getByTestId('theme-toggle').click();
  await until(async () => (await page.locator('.dashboard-container.light-mode').count() === 1) === targetLight, `theme -> ${targetLight ? 'light' : 'dark'}`);
  await page.getByTestId('pref-close').click();
  await page.locator('.settings-panel').waitFor({ state: 'hidden' });
  await waitForChartsReady(page, 900);
}

async function measureOverflow(page, label) {
  return await page.evaluate(tag => {
    const doc = document.documentElement;
    const scrollWidth = doc.scrollWidth;
    const clientWidth = doc.clientWidth;
    const offenders = [];
    if (scrollWidth > clientWidth) {
      for (const el of document.querySelectorAll('*')) {
        const rect = el.getBoundingClientRect();
        if (rect.width > 0 && rect.right > clientWidth + 1) {
          offenders.push({
            tag: el.tagName.toLowerCase(),
            cls: typeof el.className === 'string' ? el.className.slice(0, 80) : '',
            testId: el.getAttribute('data-testid') || '',
            right: Math.round(rect.right),
            width: Math.round(rect.width),
          });
          if (offenders.length >= 12) break;
        }
      }
    }
    return {
      label: tag,
      scrollWidth,
      clientWidth,
      scrollHeight: doc.scrollHeight,
      hasHorizontalOverflow: scrollWidth > clientWidth,
      offenders,
    };
  }, label);
}

function buildExtensionStageHtml(popupDataUrl, iconDataUrl) {
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    width: 1280px;
    height: 800px;
    overflow: hidden;
    background: #0b0c0e;
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI Variable Display", "Segoe UI", "PingFang SC", "Microsoft YaHei UI", sans-serif;
    color: #ededef;
    -webkit-font-smoothing: antialiased;
  }
  .stage {
    position: relative;
    width: 1280px;
    height: 800px;
    display: grid;
    grid-template-columns: 1.06fr 0.94fr;
    align-items: center;
    padding: 0 88px 0 92px;
    gap: 56px;
    background:
      radial-gradient(ellipse 62% 54% at 74% 48%, rgba(255, 255, 255, 0.042), transparent 68%),
      radial-gradient(ellipse 56% 42% at 22% 18%, rgba(255, 255, 255, 0.025), transparent 64%),
      #0b0c0e;
  }
  .grid-overlay {
    position: absolute;
    inset: 0;
    background-image:
      linear-gradient(rgba(255, 255, 255, 0.018) 1px, transparent 1px),
      linear-gradient(90deg, rgba(255, 255, 255, 0.018) 1px, transparent 1px);
    background-size: 64px 64px;
    mask-image: radial-gradient(ellipse 72% 68% at 54% 50%, rgba(0, 0, 0, 0.7), transparent 95%);
    pointer-events: none;
  }
  .copy-col {
    position: relative;
    z-index: 2;
    display: flex;
    flex-direction: column;
    gap: 22px;
    max-width: 520px;
  }
  .brand-row {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .brand-icon {
    width: 34px;
    height: 34px;
    display: block;
    opacity: 0.94;
  }
  .eyebrow {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-size: 12.5px;
    font-weight: 500;
    letter-spacing: 0.01em;
    color: #949aa4;
  }
  .dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: #57b88c;
  }
  h1 {
    font-size: 50px;
    font-weight: 660;
    line-height: 1.12;
    letter-spacing: -0.03em;
    color: #ededef;
  }
  h1 .accent {
    color: #ededef;
  }
  .subtitle {
    font-size: 16.5px;
    line-height: 1.65;
    color: #949aa4;
    max-width: 470px;
  }
  .feature-list {
    display: flex;
    flex-direction: column;
    margin-top: 6px;
    border-top: 1px solid rgba(255, 255, 255, 0.075);
  }
  .feature-item {
    display: flex;
    align-items: flex-start;
    gap: 14px;
    padding: 16px 0;
    border-bottom: 1px solid rgba(255, 255, 255, 0.075);
  }
  .feat-badge {
    flex-shrink: 0;
    width: 24px;
    height: 24px;
    display: grid;
    place-items: center;
    margin-top: 1px;
    color: #b8bdc7;
  }
  .feat-title {
    font-size: 14px;
    font-weight: 580;
    color: #ededef;
    margin-bottom: 3px;
    letter-spacing: -0.01em;
  }
  .feat-desc {
    font-size: 12.8px;
    color: #949aa4;
    line-height: 1.5;
  }
  .meta-strip {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-top: 4px;
    font-size: 12px;
    color: #6d7480;
    letter-spacing: 0.01em;
  }
  .meta-sep {
    color: #464c56;
  }
  .popup-col {
    position: relative;
    z-index: 2;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .popup-aura {
    position: absolute;
    width: 460px;
    height: 460px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(255, 255, 255, 0.055), transparent 68%);
    filter: blur(28px);
    z-index: 0;
  }
  .popup-holder {
    position: relative;
    z-index: 1;
    border-radius: 14px;
    overflow: hidden;
    border: 1px solid rgba(255, 255, 255, 0.12);
    box-shadow:
      0 36px 84px -22px rgba(0, 0, 0, 0.88),
      0 1px 0 0 rgba(255, 255, 255, 0.08) inset;
    background: #0f1115;
    line-height: 0;
  }
  .popup-holder img {
    display: block;
    width: 404px;
    height: auto;
  }
</style>
</head>
<body>
  <div class="stage">
    <div class="grid-overlay"></div>
    <section class="copy-col">
      <div class="brand-row">
        <img class="brand-icon" src="${iconDataUrl}" alt="" />
        <span class="eyebrow"><span class="dot"></span>Chrome MV3 · 100% Local-Only</span>
      </div>
      <h1>随身信息<span class="accent">饮食表</span></h1>
      <p class="subtitle">默认关闭、经用户显式开启后才运行。仅向本机回环工作台同步提纯后的文章摘录与真实阅读节律。</p>
      <div class="feature-list">
        <div class="feature-item">
          <div class="feat-badge">
            <svg width="15" height="15" viewBox="0 0 16 16" fill="none"><path d="M8 2l5 2.1v3.7c0 3-2 5.2-5 6.2-3-1-5-3.2-5-6.2V4.1L8 2z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M5.7 8.1l1.5 1.5 3.1-3.1" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </div>
          <div>
            <div class="feat-title">纯本机回环 · 零数据上云</div>
            <div class="feat-desc">CSP 强制限定 127.0.0.1 / localhost，跳过无痕窗口、密码页与敏感查询参数。</div>
          </div>
        </div>
        <div class="feature-item">
          <div class="feat-badge">
            <svg width="15" height="15" viewBox="0 0 16 16" fill="none"><circle cx="8" cy="8" r="5.5" stroke="currentColor" stroke-width="1.4"/><path d="M8 4.8v3.4l2.2 1.3" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </div>
          <div>
            <div class="feat-title">净菜提纯与双账本节律</div>
            <div class="feat-desc">Readability 剔除表单噪音；瀑布流信息流仅计停留时长与滚动脉冲，绝不抓取正文。</div>
          </div>
        </div>
        <div class="feature-item">
          <div class="feat-badge">
            <svg width="15" height="15" viewBox="0 0 16 16" fill="none"><circle cx="4.5" cy="8" r="1.8" stroke="currentColor" stroke-width="1.4"/><circle cx="11.5" cy="4.5" r="1.8" stroke="currentColor" stroke-width="1.4"/><circle cx="11.5" cy="11.5" r="1.8" stroke="currentColor" stroke-width="1.4"/><path d="M6.2 7.2l3.6-1.9M6.2 8.8l3.6 1.9" stroke="currentColor" stroke-width="1.3"/></svg>
          </div>
          <div>
            <div class="feat-title">四档食谱联动与一键免录</div>
            <div class="feat-desc">与工作台实时同步均衡、深读、漫游与清淡，支持当前站点一键排除。</div>
          </div>
        </div>
      </div>
      <div class="meta-strip">
        <span>Opt-in Only</span>
        <span class="meta-sep">·</span>
        <span>PKCE S256 Pairing</span>
        <span class="meta-sep">·</span>
        <span>Zero Remote Code</span>
      </div>
    </section>
    <section class="popup-col">
      <div class="popup-aura"></div>
      <div class="popup-holder">
        <img src="${popupDataUrl}" alt="Information Diet Manager extension popup" />
      </div>
    </section>
  </div>
</body>
</html>`;
}

async function captureExtensionPopupPng(apiUrl, collectorKey, tempRoot) {
  const profileDir = path.join(tempRoot, 'ext-profile');
  fs.mkdirSync(profileDir, { recursive: true });
  const stagedExtDir = path.join(tempRoot, 'ext-staged-v060');
  fs.cpSync(EXTENSION_DIR, stagedExtDir, {
    recursive: true,
    filter: src => {
      const rel = path.relative(EXTENSION_DIR, src);
      if (!rel) return true;
      const head = rel.split(path.sep)[0];
      return head !== 'node_modules' && head !== 'tests' && head !== 'store-assets';
    },
  });
  const stagedManifestPath = path.join(stagedExtDir, 'manifest.json');
  const stagedManifest = JSON.parse(fs.readFileSync(stagedManifestPath, 'utf8'));
  const hostPerms = Array.isArray(stagedManifest.host_permissions) ? stagedManifest.host_permissions.slice() : [];
  if (!hostPerms.includes('http://reading.example/*')) hostPerms.push('http://reading.example/*');
  stagedManifest.host_permissions = hostPerms;
  fs.writeFileSync(stagedManifestPath, JSON.stringify(stagedManifest, null, 2), 'utf8');

  const articleServer = http.createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end(`<!doctype html><html lang="zh-CN"><head>
      <title>Local-First SQLite Sidecar Architecture Guide</title>
      <meta property="article:tag" content="SQLite">
      <meta name="keywords" content="本地优先,存储架构,并发读写">
      <meta name="author" content="Synthetic Demo Author">
    </head><body><main style="min-height: 2200px">
      <h1>Local-First SQLite Sidecar Architecture</h1>
      <p>${'Keeping personal reading archives in plain SQLite files alongside disposable full-text and vector sidecars ensures durability and zero cloud lock-in. '.repeat(26)}</p>
    </main></body></html>`);
  });
  const articlePort = await listen(articleServer);
  let extCtx;
  try {
    extCtx = await chromium.launchPersistentContext(profileDir, {
      channel: 'chromium',
      headless: true,
      colorScheme: 'dark',
      deviceScaleFactor: 2,
      args: [
        `--disable-extensions-except=${stagedExtDir}`,
        `--load-extension=${stagedExtDir}`,
        '--host-resolver-rules=MAP reading.example 127.0.0.1',
        '--no-proxy-server',
        '--hide-scrollbars',
      ],
    });
    const worker = extCtx.serviceWorkers()[0] || await extCtx.waitForEvent('serviceworker');
    const extId = new URL(worker.url()).host;
    const popupUrl = `chrome-extension://${extId}/popup.html`;

    const popup = await extCtx.newPage();
    await popup.setViewportSize({ width: 404, height: 560 });
    await popup.goto(popupUrl);
    await popup.evaluate(() => document.fonts.ready);

    // Ensure v0.6.0 dynamic content script is registered for the synthetic reading.example origin
    await until(async () => {
      const state = await popup.evaluate(() => chrome.runtime.sendMessage({ type: 'GET_PERMISSION_STATE' }));
      return Array.isArray(state?.grantedOrigins) && state.grantedOrigins.includes('http://reading.example/*');
    }, 'v0.6.0 synthetic origin permission');

    // Pair with synthetic collector key & configure endpoint
    await popup.locator('#settingsDetails').evaluate(el => { el.open = true; });
    await popup.locator('#endpoint').fill(apiUrl + '/collect');
    await popup.locator('#apiToken').fill(collectorKey);
    await popup.locator('#saveBtn').click();
    await popup.waitForFunction(() => document.querySelector('#result').textContent === '配置已保存。' && !document.querySelector('#saveBtn').disabled);

    // Enable collection & visit synthetic article so popup shows real active host & acked count
    await popup.locator('#toggleBtn').click();
    await until(async () => (await popup.locator('#toggleBtn').textContent())?.trim() === '暂停' || (await popup.evaluate(() => chrome.runtime.sendMessage({ type: 'GET_STATUS' }))).enabled, 'ext enabled');

    const articlePage = await extCtx.newPage();
    await articlePage.goto(`http://reading.example:${articlePort}/local-first-sqlite-guide`);
    await articlePage.bringToFront();
    await until(async () => {
      const st = await popup.evaluate(() => chrome.runtime.sendMessage({ type: 'GET_STATUS' }));
      return st.queueSize >= 1 || st.stats?.accepted >= 1;
    }, 'synthetic article collected');

    await popup.bringToFront();
    await popup.locator('#flushBtn').click();
    await until(async () => {
      const st = await popup.evaluate(() => chrome.runtime.sendMessage({ type: 'GET_STATUS' }));
      return st.queueSize === 0 && (st.stats?.accepted >= 1 || Number((document.querySelector('#ackCount') || {}).textContent || 0) >= 0);
    }, 'synthetic article flushed');
    await until(async () => Number(await popup.locator('#ackCount').textContent()) >= 1, 'ackCount >= 1');

    // Keep advanced settings collapsed, reset focus/hover & wait for chevron rotation to settle at 0 deg
    await popup.locator('#settingsDetails').evaluate(el => { el.open = false; });
    await until(async () => (await popup.locator('#activeSiteHost').textContent())?.trim() === 'reading.example', 'active site host displayed');
    await popup.evaluate(() => {
      document.activeElement?.blur?.();
      const resEl = document.querySelector('#result');
      if (resEl) resEl.textContent = '';
    });
    await popup.mouse.move(0, 0);
    await delay(400);

    const wrap = popup.locator('.wrap');
    const popupBuffer = await wrap.screenshot({ type: 'png' });
    return popupBuffer;
  } finally {
    if (extCtx) await extCtx.close();
    await closeServer(articleServer);
  }
}

async function run() {
  fs.mkdirSync(STORE_ASSETS_DIR, { recursive: true });
  fs.mkdirSync(DOCS_ASSETS_DIR, { recursive: true });
  fs.mkdirSync(QA_DIR, { recursive: true });

  const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'idm-r4-capture-'));
  const demoDbPath = path.join(tempRoot, 'idm_demo_capture.sqlite3');
  const adminKey = randomBytes(32).toString('base64url');
  const collectorKey = randomBytes(32).toString('base64url');

  const probe = http.createServer();
  const apiPort = await listen(probe);
  await closeServer(probe);
  const apiUrl = `http://127.0.0.1:${apiPort}`;

  let backend = null;
  let backendLog = '';
  let browser = null;
  const manifest = { generated: [], qa: [], overflow: [] };

  try {
    const seedRes = seedDemoDb(demoDbPath);
    console.log('SEEDED', JSON.stringify(seedRes));

    backend = spawn(PYTHON_BIN, ['-m', 'uvicorn', 'src.backend_api.app:app', '--host', '127.0.0.1', '--port', String(apiPort)], {
      cwd: ROOT,
      windowsHide: true,
      env: {
        ...process.env,
        IDM_DB_PATH: demoDbPath,
        IDM_ADMIN_TOKEN: adminKey,
        IDM_COLLECTOR_TOKEN: collectorKey,
        IDM_SERVE_FRONTEND: '1',
        IDM_DEMO_MODE: '1',
        IDM_FRONTEND_ORIGINS: `${apiUrl},http://localhost:${apiPort}`,
        HF_HUB_OFFLINE: '1',
        TRANSFORMERS_OFFLINE: '1',
        PYTHONUTF8: '1',
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    backend.stdout.on('data', d => { backendLog += d; });
    backend.stderr.on('data', d => { backendLog += d; });
    backend.on('error', err => { backendLog += err.message; });

    await until(async () => {
      try { return (await fetch(apiUrl + '/health')).ok; } catch { return false; }
    }, 'FastAPI demo backend ready');

    // Step 1: Capture real extension popup while demo backend is running (zero personal profile!)
    console.log('CAPTURING real extension popup...');
    const popupPng = await captureExtensionPopupPng(apiUrl, collectorKey, tempRoot);

    // Re-seed clean 26-item DB so the extra popup fixture article doesn't alter showcase metrics
    await killProcess(backend);
    backend = null;
    backendLog = '';
    const reseedRes = seedDemoDb(demoDbPath);
    console.log('RESEEDED', JSON.stringify(reseedRes));

    backend = spawn(PYTHON_BIN, ['-m', 'uvicorn', 'src.backend_api.app:app', '--host', '127.0.0.1', '--port', String(apiPort)], {
      cwd: ROOT,
      windowsHide: true,
      env: {
        ...process.env,
        IDM_DB_PATH: demoDbPath,
        IDM_ADMIN_TOKEN: adminKey,
        IDM_COLLECTOR_TOKEN: collectorKey,
        IDM_SERVE_FRONTEND: '1',
        IDM_DEMO_MODE: '1',
        IDM_FRONTEND_ORIGINS: `${apiUrl},http://localhost:${apiPort}`,
        HF_HUB_OFFLINE: '1',
        TRANSFORMERS_OFFLINE: '1',
        PYTHONUTF8: '1',
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    backend.stdout.on('data', d => { backendLog += d; });
    backend.stderr.on('data', d => { backendLog += d; });
    await until(async () => {
      try { return (await fetch(apiUrl + '/health')).ok; } catch { return false; }
    }, 'FastAPI demo backend restarted cleanly');

    // Step 2: Launch headless Chromium (no scrollbars for crisp CWS & README showcases)
    browser = await chromium.launch({
      channel: 'chromium',
      headless: true,
      args: ['--hide-scrollbars'],
    });

    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 });
    const page = await ctx.newPage();
    const pageErrors = [];
    page.on('pageerror', err => pageErrors.push(err.message));

    await connectAndRunAnalysis(page, apiUrl, adminKey);

    // 1. CWS screenshot-1 & README showcase-observatory-dark (Dark Workbench Hero 1280x800)
    await page.evaluate(() => window.scrollTo(0, 0));
    await waitForChartsReady(page, 600);
    const shot1 = path.join(STORE_ASSETS_DIR, 'screenshot-1-workbench-dark-1280x800.png');
    await page.screenshot({ path: shot1, fullPage: false });
    manifest.generated.push(flattenToRgb(shot1, DARK_BG, '1280x800'));

    const docObservatory = path.join(DOCS_ASSETS_DIR, 'showcase-observatory-dark.png');
    await page.screenshot({ path: docObservatory, fullPage: false });
    manifest.generated.push(flattenToRgb(docObservatory, DARK_BG, '1280x800'));

    // Also capture Preferences Appearance tab dark (symmetric 呼吸/静态) for QA
    await page.getByTestId('settings-toggle').click();
    await page.locator('.settings-panel').waitFor({ state: 'visible' });
    await page.getByTestId('pref-tab-appearance').click();
    await waitForChartsReady(page, 400);
    const qaPrefs = path.join(QA_DIR, 'demo-prefs-dark.png');
    await page.screenshot({ path: qaPrefs, fullPage: false });
    manifest.qa.push(qaPrefs);
    await page.getByTestId('pref-close').click();
    await page.locator('.settings-panel').waitFor({ state: 'hidden' });

    // 2. CWS screenshot-2 & README showcase-receipt-light (Light Workbench 1280x800)
    await setTheme(page, true);
    await page.evaluate(() => window.scrollTo(0, 0));
    await waitForChartsReady(page, 650);
    const shot2 = path.join(STORE_ASSETS_DIR, 'screenshot-2-workbench-light-1280x800.png');
    await page.screenshot({ path: shot2, fullPage: false });
    manifest.generated.push(flattenToRgb(shot2, LIGHT_BG, '1280x800'));

    // Scroll light view to frame Diet Narrative Receipt + Top Bento Row cleanly below the sticky 52px topbar
    await page.getByTestId('diet-narrative-receipt').evaluate(el => {
      const top = el.getBoundingClientRect().top + window.scrollY - 68;
      window.scrollTo(0, Math.max(0, top));
    });
    await waitForChartsReady(page, 700);
    const docReceiptLight = path.join(DOCS_ASSETS_DIR, 'showcase-receipt-light.png');
    await page.screenshot({ path: docReceiptLight, fullPage: false });
    manifest.generated.push(flattenToRgb(docReceiptLight, LIGHT_BG, '1280x800'));

    // 3. README showcase-constellation-light (Light Topic Focus + Cross-Domain Bridges 1280x800)
    const learningChip = page.locator('[data-testid="topic-pill-matrix"] .topic-chip-btn', { hasText: '学习' }).first();
    if (await learningChip.count() > 0) {
      await learningChip.click();
    } else {
      await page.locator('[data-testid="topic-pill-matrix"] .topic-chip-btn').first().click();
    }
    await waitForChartsReady(page, 900);
    await page.locator('.dashboard-grid').evaluate(el => {
      const top = el.getBoundingClientRect().top + window.scrollY - 68;
      window.scrollTo(0, Math.max(0, top));
    });
    await waitForChartsReady(page, 650);
    const docConstellation = path.join(DOCS_ASSETS_DIR, 'showcase-constellation-light.png');
    await page.screenshot({ path: docConstellation, fullPage: false });
    manifest.generated.push(flattenToRgb(docConstellation, LIGHT_BG, '1280x800'));
    // Reset category filter back to global
    const resetChip = page.locator('.reset-cat-chip').first();
    if (await resetChip.count() > 0) await resetChip.click();
    await delay(250);

    // 4. Switch back to dark mode for Nutrition Drawer, Digestion Gallery & Spotlight Curtain
    await setTheme(page, false);
    await page.evaluate(() => window.scrollTo(0, 0));
    await waitForChartsReady(page, 500);

    // CWS screenshot-3: Records drawer with FDA × Apple Nutrition Facts Card expanded
    await page.getByTestId('records-toggle').click();
    await page.locator('[data-testid="record-row"]').first().waitFor({ state: 'visible', timeout: 10000 });
    await delay(450);

    // Prefer opening a seeded whole-food card (e.g. SQLite WAL or Dune 2 or Webb Telescope)
    const nutriTriggers = page.getByTestId('nutrition-trigger');
    const nutriCount = await nutriTriggers.count();
    assert.ok(nutriCount > 0, 'Expected seeded nutrition cards in demo showcase');
    await nutriTriggers.first().evaluate(el => el.scrollIntoView({ block: 'center', behavior: 'instant' }));
    await nutriTriggers.first().click();
    await page.getByTestId('nutrition-facts-card').waitFor({ state: 'visible', timeout: 6000 });
    await page.getByTestId('nutrition-facts-card').evaluate(el => {
      const card = el.closest('[data-testid="record-row"]') || el;
      card.scrollIntoView({ block: 'center', behavior: 'instant' });
    });
    await waitForChartsReady(page, 450);
    const shot3 = path.join(STORE_ASSETS_DIR, 'screenshot-3-nutrition-drawer-1280x800.png');
    await page.screenshot({ path: shot3, fullPage: false });
    manifest.generated.push(flattenToRgb(shot3, DARK_BG, '1280x800'));

    // README showcase-digestion-gallery: Wide 2-column gallery mode
    const galleryBtn = page.getByTestId('drawer-gallery-toggle');
    if (await galleryBtn.count() > 0) {
      await galleryBtn.click();
      await delay(450);
      await page.locator('.drawer-panel').evaluate(el => {
        const scroller = el.querySelector('.drawer-scroll-body') || el;
        scroller.scrollTop = 0;
      });
      await waitForChartsReady(page, 450);
    }
    const docGallery = path.join(DOCS_ASSETS_DIR, 'showcase-digestion-gallery.png');
    await page.screenshot({ path: docGallery, fullPage: false });
    manifest.generated.push(flattenToRgb(docGallery, DARK_BG, '1280x800'));

    await page.getByTestId('drawer-close').click();
    await page.locator('.drawer-panel').waitFor({ state: 'hidden' });
    await delay(300);

    // 5. CWS screenshot-4 & README showcase-curtain-search (Landscape 1280x800 Spotlight Hybrid Search)
    await page.getByTestId('spotlight-toggle').click();
    await page.getByTestId('spotlight-modal').waitFor({ state: 'visible' });
    await page.getByTestId('records-query').fill('SQLite');
    await page.getByTestId('search-mode').selectOption('hybrid');
    await page.getByTestId('apply-filter').click();
    await page.getByTestId('ranked-search-results').waitFor({ state: 'visible', timeout: 10000 });
    await until(async () => await page.locator('[data-testid="ranked-search-results"] li a, [data-testid="ranked-search-results"] li div.arrow-row-link').count() >= 1, 'hybrid search hits');
    await waitForChartsReady(page, 500);
    const shot4 = path.join(STORE_ASSETS_DIR, 'screenshot-4-spotlight-search-1280x800.png');
    await page.screenshot({ path: shot4, fullPage: false });
    manifest.generated.push(flattenToRgb(shot4, DARK_BG, '1280x800'));

    const docCurtain = path.join(DOCS_ASSETS_DIR, 'showcase-curtain-search.png');
    await page.screenshot({ path: docCurtain, fullPage: false });
    manifest.generated.push(flattenToRgb(docCurtain, DARK_BG, '1280x800'));

    await page.keyboard.press('Escape');
    await page.getByTestId('spotlight-modal').waitFor({ state: 'hidden' });

    assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join('; ')}`);

    // 6. CWS screenshot-5: Full-bleed 1280x800 obsidian Liquid Glass stage containing REAL captured popup
    const iconBytes = fs.readFileSync(path.join(STORE_ASSETS_DIR, 'store-icon-128.png'));
    const stagePage = await ctx.newPage();
    await stagePage.setViewportSize({ width: 1280, height: 800 });
    await stagePage.setContent(
      buildExtensionStageHtml(
        'data:image/png;base64,' + popupPng.toString('base64'),
        'data:image/png;base64,' + iconBytes.toString('base64'),
      ),
      { waitUntil: 'load' },
    );
    await stagePage.evaluate(async () => {
      await document.fonts.ready;
      await Promise.all([...document.images].map(img => img.complete ? null : new Promise(r => { img.onload = r; img.onerror = r; })));
    });
    await delay(250);
    const shot5 = path.join(STORE_ASSETS_DIR, 'screenshot-5-extension-popup-1280x800.png');
    await stagePage.screenshot({ path: shot5, fullPage: false });
    manifest.generated.push(flattenToRgb(shot5, DARK_BG, '1280x800'));
    await stagePage.close();
    await ctx.close();

    // Step 3: Extra uncommitted multi-viewport & accessibility QA captures (strictly under output/playwright/round4/)
    await browser.close();
    // Relaunch with default scrollbars for authentic overflow measurement
    browser = await chromium.launch({ channel: 'chromium', headless: true });

    const qaConfigs = [
      { name: 'demo-1440x900', width: 1440, height: 900, themes: ['dark', 'light'] },
      { name: 'demo-1280x720', width: 1280, height: 720, themes: ['dark', 'light'] },
      { name: 'demo-390x844', width: 390, height: 844, themes: ['dark', 'light'] },
    ];

    for (const cfg of qaConfigs) {
      const qCtx = await browser.newContext({ viewport: { width: cfg.width, height: cfg.height }, deviceScaleFactor: 1 });
      const qPage = await qCtx.newPage();
      await connectAndRunAnalysis(qPage, apiUrl, adminKey);
      for (const theme of cfg.themes) {
        await setTheme(qPage, theme === 'light');
        await qPage.evaluate(() => window.scrollTo(0, 0));
        await waitForChartsReady(qPage, 550);
        const ov = await measureOverflow(qPage, `${cfg.name}-${theme}`);
        manifest.overflow.push(ov);
        const outPath = path.join(QA_DIR, `${cfg.name}-${theme}.png`);
        await qPage.screenshot({ path: outPath, fullPage: true });
        manifest.qa.push(outPath);
      }
      await qCtx.close();
    }

    // forcedColors: 'active' (1280x720)
    const fcCtx = await browser.newContext({
      viewport: { width: 1280, height: 720 },
      forcedColors: 'active',
    });
    const fcPage = await fcCtx.newPage();
    await connectAndRunAnalysis(fcPage, apiUrl, adminKey);
    const fcPath = path.join(QA_DIR, 'demo-forced-colors.png');
    await fcPage.screenshot({ path: fcPath, fullPage: true });
    manifest.qa.push(fcPath);
    await fcCtx.close();

    // reducedTransparency: 'reduce' (1280x720) via CDP Emulation.setEmulatedMedia
    const rtCtx = await browser.newContext({ viewport: { width: 1280, height: 720 } });
    const rtPage = await rtCtx.newPage();
    const cdp = await rtCtx.newCDPSession(rtPage);
    await cdp.send('Emulation.setEmulatedMedia', {
      features: [{ name: 'prefers-reduced-transparency', value: 'reduce' }],
    });
    await connectAndRunAnalysis(rtPage, apiUrl, adminKey);
    const rtMatches = await rtPage.evaluate(() => window.matchMedia('(prefers-reduced-transparency: reduce)').matches);
    const rtPath = path.join(QA_DIR, 'demo-reduced-transparency.png');
    await rtPage.screenshot({ path: rtPath, fullPage: true });
    manifest.qa.push(rtPath);
    manifest.reducedTransparencyEmulated = rtMatches;
    await rtCtx.close();

    fs.writeFileSync(path.join(QA_DIR, 'overflow-report.json'), JSON.stringify(manifest, null, 2));
    console.log('SUMMARY', JSON.stringify({
      generatedCount: manifest.generated.length,
      qaCount: manifest.qa.length,
      reducedTransparencyEmulated: manifest.reducedTransparencyEmulated,
      overflow: manifest.overflow,
    }, null, 2));
  } finally {
    if (browser) await browser.close();
    await killProcess(backend);
    removeDirWithRetry(tempRoot);
  }
}

run().catch(err => {
  console.error(err);
  process.exitCode = 1;
});
