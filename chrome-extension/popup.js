'use strict';
const $ = id => document.getElementById(id);
const reasons = {
  invalid_token: '密钥格式不正确，请复制完整的采集密钥', not_paired: '请先配对本机采集密钥，现有队列仍保留',
  http_401: '采集密钥无效，请重新配对；记录仍保留', http_403: '权限或来源被拒绝，请检查采集密钥和本地服务配置',
  disabled: '采集与同步已暂停', filtered: '页面被净菜规则或域名名单跳过', queue_full: '队列已满，新增记录被拒收',
  invalid_record: '记录格式不合格', invalid_url: '页面地址不合格', invalid_ack: '本机服务返回异常，记录已安全保留',
  invalid_settings: '配置不合格，请检查数值和域名', invalid_endpoint: '仅允许本机 HTTP/HTTPS 地址，路径须为 /collect',
  invalid_storage: '本地队列格式异常，未覆盖已有数据', storage_error: '本地存储或扩展操作失败，请重试',
  storage_quota_exceeded: '扩展本地存储空间已满，请先「立即同步」或「清空队列」后重试',
  unauthorized: '此页面无权执行该操作', network_error: '连接失败或超时，记录保留并等待重试',
  migrated_settings_reset: '旧配置部分无效，已暂停并恢复默认值；请检查配置再开启',
  pairing_rejected: '本机已拒绝本次配对请求', pairing_expired: '配对请求已过期，请重新点击一键配对',
  pairing_superseded: '已发起新的配对或连接配置变更，旧配对请求已失效',
};
const MODE_HINTS = {
  sync: '跟随本地工作台联动',
  balanced: '均衡 · 日常节奏，4 次快切或连刷 5 分钟轻提醒',
  deep_work: '深读 · 保护专注，3 次快切或连刷 3 分钟轻提醒',
  exploration: '漫游 · 宽松涉猎，6 次快切或连刷 6 分钟轻提醒',
  detox: '清淡 · 减少刷流，3 次快切或连刷 2 分钟轻提醒',
};
const SERVER_MODE_LABELS = {
  balanced: '均衡',
  deep_work: '深读',
  exploration: '漫游',
  detox: '清淡',
};
const ALL_WEB_ORIGINS = ['http://*/*', 'https://*/*'];
function explain(reason) {
  return reasons[reason] || (/^http_\d+$/.test(reason || '') ? '服务返回 HTTP ' + reason.slice(5) : reason || '未知错误');
}
function request(type, payload) {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage({ type, payload }, response => {
      if (chrome.runtime.lastError) reject(new Error('无法连接扩展后台，请重新打开弹窗'));
      else if (!response) reject(new Error('扩展没有返回结果'));
      else resolve(response);
    });
  });
}

function toOriginMatchPattern(rawUrl) {
  if (typeof rawUrl !== 'string') return null;
  try {
    const parsed = new URL(rawUrl);
    if (!['http:', 'https:'].includes(parsed.protocol)) return null;
    const host = parsed.hostname.toLowerCase().replace(/\.$/, '');
    if (!host) return null;
    return `${parsed.protocol}//${host}/*`;
  } catch {
    return null;
  }
}

function urlMatchesOriginPattern(rawUrl, pattern) {
  if (typeof rawUrl !== 'string' || typeof pattern !== 'string') return false;
  try {
    const parsed = new URL(rawUrl);
    if (!['http:', 'https:'].includes(parsed.protocol)) return false;
    const scheme = parsed.protocol.slice(0, -1).toLowerCase();
    const host = parsed.hostname.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
    if (!host) return false;
    const lowerPat = pattern.toLowerCase();
    if (lowerPat === '<all_urls>' || lowerPat === '*://*/*') return true;
    if (lowerPat === 'http://*/*') return scheme === 'http';
    if (lowerPat === 'https://*/*') return scheme === 'https';
    const m = pattern.match(/^(https?):\/\/(\*\.[^/\s:*@]+|\[[^\]]+\]|[^/\s:*@]+)\/\*$/i);
    if (!m) return false;
    if (m[1].toLowerCase() !== scheme) return false;
    const patHost = m[2].toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
    if (patHost.startsWith('*.')) {
      const base = patHost.slice(2);
      return Boolean(base) && (host === base || host.endsWith('.' + base));
    }
    return host === patHost;
  } catch {
    return false;
  }
}

function isBlockedHostName(rawHost) {
  if (typeof rawHost !== 'string') return true;
  const host = rawHost.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
  if (!host) return true;
  if (typeof IDMCollector.isLoopbackHost === 'function' && IDMCollector.isLoopbackHost(host)) return true;
  if (typeof IDMCollector.isBlockedHost === 'function' && IDMCollector.isBlockedHost(host)) return true;
  return ['localhost', '0.0.0.0', '::1', '::'].includes(host)
    || host.endsWith('.localhost')
    || /^127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(host)
    || /^::ffff:7f[0-9a-f]{2}:/i.test(host)
    || /^::ffff:0:/i.test(host);
}

function sanitizeGrantedOrigins(origins = []) {
  const unique = new Set();
  for (const origin of origins || []) {
    if (typeof origin !== 'string') continue;
    const lower = origin.toLowerCase();
    if (lower === '*://*/*' || lower === '<all_urls>') {
      unique.add('http://*/*');
      unique.add('https://*/*');
      continue;
    }
    if (lower === 'http://*/*' || lower === 'https://*/*') {
      unique.add(lower);
      continue;
    }
    const m = origin.match(/^(https?):\/\/(\*\.[^/\s:*@]+|\[[^\]]+\]|[^/\s:*@]+)\/\*$/i);
    if (!m) continue;
    const scheme = m[1].toLowerCase();
    const rawHost = m[2];
    const isWildcardSub = rawHost.startsWith('*.');
    const hostPart = isWildcardSub ? rawHost.slice(2) : rawHost;
    try {
      const parsed = new URL(`${scheme}://${hostPart}/`);
      if (parsed.port || parsed.username || parsed.password) continue;
      const isBracketedV6 = parsed.hostname.startsWith('[') && parsed.hostname.endsWith(']');
      const bareHost = parsed.hostname.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
      if (!bareHost || bareHost.startsWith('.') || bareHost.includes('..')) continue;
      if (isWildcardSub && isBracketedV6) continue;
      if (isBlockedHostName(bareHost)) continue;
      const canonicalHost = isWildcardSub ? `*.${bareHost}` : (isBracketedV6 ? `[${bareHost}]` : bareHost);
      unique.add(`${scheme}://${canonicalHost}/*`);
    } catch { /* ignore invalid origin */ }
  }
  return [...unique].sort();
}

function requestOriginsGesture(origins) {
  if (typeof chrome.permissions?.request !== 'function' || !Array.isArray(origins) || origins.length === 0) {
    return Promise.resolve(false);
  }
  return new Promise(resolve => {
    try {
      let settled = false;
      const finish = granted => {
        if (settled) return;
        settled = true;
        resolve(Boolean(granted) && !chrome.runtime?.lastError);
      };
      const maybe = chrome.permissions.request({ origins }, finish);
      if (maybe && typeof maybe.then === 'function') {
        maybe.then(finish, () => finish(false));
      }
    } catch {
      resolve(false);
    }
  });
}

function removeOrigins(origins) {
  if (typeof chrome.permissions?.remove !== 'function' || !Array.isArray(origins) || origins.length === 0) {
    return Promise.resolve(false);
  }
  return new Promise(resolve => {
    try {
      let settled = false;
      const finish = removed => {
        if (settled) return;
        settled = true;
        resolve(Boolean(removed) && !chrome.runtime?.lastError);
      };
      const maybe = chrome.permissions.remove({ origins }, finish);
      if (maybe && typeof maybe.then === 'function') {
        maybe.then(finish, () => finish(false));
      }
    } catch {
      resolve(false);
    }
  });
}

let enabled = false;
let settingsLoaded = false;
let hasApiToken = false;
let lastServerDietMode = null;
let pairingPollBusy = false;
let pairingEpoch = 0;
let refreshInFlight = null;
let refreshPending = false;
let attentionTimer = null;
let currentSettings = structuredClone(IDMCollector.DEFAULT_SETTINGS);
let activeTabInfo = { tabId: null, url: '', host: '', originPattern: null, isHttp: false, isLoopback: false, isPrivate: false };
let permissionState = {
  apiAvailable: false,
  grantedOrigins: [],
  hasAllSitesPermission: false,
  activeTabGranted: false,
  activeTabExactGrant: false,
  activeTabCoveredByWildcard: false,
};
const operations = new Set();
const CONFIRM_RESET_MS = 5000;
const confirmStates = new Map();

function resetConfirm(btnId, { clearResult = false } = {}) {
  const state = confirmStates.get(btnId);
  if (!state) return;
  if (state.timer !== null && typeof clearTimeout === 'function') clearTimeout(state.timer);
  confirmStates.delete(btnId);
  const btn = $(btnId);
  if (btn) {
    btn.textContent = state.defaultLabel;
    btn.classList.toggle('is-confirming', false);
    if (btn.dataset) delete btn.dataset.confirming;
  }
  if (clearResult && state.promptText && $('result')?.textContent === state.promptText) {
    $('result').textContent = '';
  }
}

function resetAllConfirms(exceptId = null, options = {}) {
  for (const btnId of [...confirmStates.keys()]) {
    if (btnId !== exceptId) resetConfirm(btnId, options);
  }
}

function armOrConfirm(btn, { defaultLabel, confirmLabel, promptText }) {
  if (!btn) return false;
  if (btn.dataset?.confirming === 'true') {
    resetConfirm(btn.id);
    return true;
  }
  resetAllConfirms(btn.id);
  if (btn.dataset) btn.dataset.confirming = 'true';
  btn.classList.toggle('is-confirming', true);
  btn.textContent = confirmLabel;
  $('result').textContent = promptText;
  const timer = typeof setTimeout === 'function'
    ? setTimeout(() => resetConfirm(btn.id, { clearResult: true }), CONFIRM_RESET_MS)
    : null;
  confirmStates.set(btn.id, { timer, defaultLabel, promptText });
  return false;
}

function isActiveTabGrantable() {
  return Boolean(
    activeTabInfo.isHttp
    && !activeTabInfo.isLoopback
    && !activeTabInfo.isPrivate
    && activeTabInfo.originPattern,
  );
}

function hasAnySiteGrant() {
  return !permissionState.apiAvailable || permissionState.grantedOrigins.length > 0;
}

function pulseOptInBanner() {
  const banner = $('optInBanner');
  if (!banner) return;
  banner.classList?.toggle?.('is-attention', true);
  if (attentionTimer !== null && typeof clearTimeout === 'function') clearTimeout(attentionTimer);
  if (typeof setTimeout === 'function') {
    attentionTimer = setTimeout(() => {
      banner.classList?.toggle?.('is-attention', false);
      attentionTimer = null;
    }, 1600);
  }
}

function updateButtons() {
  const busySettings = operations.has('settings');
  const readySettings = settingsLoaded && !busySettings;
  for (const id of [
    'toggleBtn', 'pairBtn', 'smartFilter', 'ambientNudge', 'toggleSiteBlockBtn', 'disconnectBtn', 'saveBtn',
    'apiToken', 'endpoint', 'flushIntervalMinutes', 'minTextLength', 'blockedDomains',
    'grantSiteBtn', 'revokeSiteBtn', 'managePermsBtn', 'revokeAllPermsBtn',
  ]) {
    if ($(id)) $(id).disabled = !readySettings;
  }
  if ($('grantCurrentSiteBtn')) {
    $('grantCurrentSiteBtn').disabled = !readySettings || !isActiveTabGrantable() || permissionState.activeTabGranted;
  }
  if ($('grantAllSitesBtn')) {
    $('grantAllSitesBtn').disabled = !readySettings || permissionState.hasAllSitesPermission;
  }
  for (const btn of document.querySelectorAll('#dietModeBar .mode-pill')) {
    btn.disabled = !readySettings;
  }
  for (const id of ['flushBtn', 'retryBtn']) $(id).disabled = operations.has('sync');
  $('clearBtn').disabled = operations.has('clear');
}

const formatTime = value => Number.isFinite(value) && value > 0
  ? new Date(value).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
  : '';

function setTextWithTitle(el, text) {
  if (!el) return;
  const value = String(text ?? '');
  el.textContent = value;
  if (value.trim()) el.setAttribute('title', value);
  else el.removeAttribute('title');
}

function findMatchingBlockedRule(host, blockedDomains) {
  if (!host || !Array.isArray(blockedDomains)) return null;
  return blockedDomains.find(domain => host === domain || host.endsWith('.' + domain)) || null;
}

async function detectActiveTab() {
  if (!chrome.tabs?.query) return;
  try {
    const [activeTabs, selfTab] = await Promise.all([
      chrome.tabs.query({ active: true, currentWindow: true }),
      typeof chrome.tabs.getCurrent === 'function' ? chrome.tabs.getCurrent().catch(() => null) : null,
    ]);
    let candidate = activeTabs?.[0] || null;
    // In a real toolbar popup getCurrent() is undefined, so restricted active tabs never fall back.
    // Only when popup.html is opened directly as a browser tab (e.g. automated checks) do we inspect the latest HTTP(S) tab.
    if (selfTab && candidate?.id === selfTab.id) {
      const allWindowTabs = await chrome.tabs.query({ currentWindow: true });
      const httpTab = [...(allWindowTabs || [])].reverse().find(t => t.id !== selfTab.id && /^https?:\/\//i.test(t.url || ''));
      if (httpTab) candidate = httpTab;
    }
    if (!candidate?.url) {
      activeTabInfo = { tabId: null, url: '', host: '', originPattern: null, isHttp: false, isLoopback: false, isPrivate: false };
      return;
    }
    const parsed = new URL(candidate.url);
    const isHttp = ['http:', 'https:'].includes(parsed.protocol);
    const host = parsed.hostname.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
    const loopback = isHttp && typeof IDMCollector.isLoopbackHost === 'function' && IDMCollector.isLoopbackHost(host);
    const blockedPrivate = isHttp && !loopback && typeof IDMCollector.isBlockedHost === 'function' && IDMCollector.isBlockedHost(host);
    activeTabInfo = {
      tabId: Number.isInteger(candidate.id) && candidate.id >= 0 ? candidate.id : null,
      url: candidate.url,
      host: host || parsed.protocol.replace(':', ''),
      originPattern: isHttp && !loopback && !blockedPrivate ? toOriginMatchPattern(candidate.url) : null,
      isHttp,
      isLoopback: loopback,
      isPrivate: blockedPrivate,
    };
  } catch {
    activeTabInfo = { tabId: null, url: '', host: '', originPattern: null, isHttp: false, isLoopback: false, isPrivate: false };
  }
}

async function detectPermissionState() {
  if (typeof chrome.permissions?.getAll === 'function') {
    try {
      const res = await new Promise(resolve => {
        let settled = false;
        const finish = val => {
          if (settled) return;
          settled = true;
          resolve(val || { origins: [] });
        };
        const maybe = chrome.permissions.getAll(finish);
        if (maybe && typeof maybe.then === 'function') maybe.then(finish, () => finish({ origins: [] }));
      });
      const grantedOrigins = sanitizeGrantedOrigins(res?.origins || []);
      const hasHttpWildcard = grantedOrigins.includes('http://*/*');
      const hasHttpsWildcard = grantedOrigins.includes('https://*/*');
      const hasAllSitesPermission = hasHttpWildcard && hasHttpsWildcard;
      const grantable = isActiveTabGrantable();
      const activeTabGranted = grantable && grantedOrigins.some(p => urlMatchesOriginPattern(activeTabInfo.url, p));
      const activeTabCoveredByWildcard = grantable && (
        (activeTabInfo.originPattern.startsWith('http://') && hasHttpWildcard)
        || (activeTabInfo.originPattern.startsWith('https://') && hasHttpsWildcard)
      );
      const activeTabExactGrant = grantable && grantedOrigins.includes(activeTabInfo.originPattern);
      permissionState = {
        apiAvailable: true,
        grantedOrigins,
        hasAllSitesPermission,
        activeTabGranted,
        activeTabExactGrant,
        activeTabCoveredByWildcard,
      };
      return;
    } catch { /* fall through to worker check */ }
  }
  try {
    const res = await request('GET_PERMISSION_STATE', { url: activeTabInfo.url || null });
    if (res?.ok && res.permissionApiAvailable) {
      permissionState = {
        apiAvailable: true,
        grantedOrigins: Array.isArray(res.grantedOrigins) ? res.grantedOrigins : [],
        hasAllSitesPermission: Boolean(res.hasAllSitesPermission),
        activeTabGranted: Boolean(res.activeTabGranted),
        activeTabExactGrant: Boolean(res.activeTabExactGrant),
        activeTabCoveredByWildcard: Boolean(res.activeTabCoveredByWildcard),
      };
      return;
    }
  } catch { /* ignore unavailable background permission query */ }
  permissionState = {
    apiAvailable: false,
    grantedOrigins: [],
    hasAllSitesPermission: false,
    activeTabGranted: true,
    activeTabExactGrant: false,
    activeTabCoveredByWildcard: false,
  };
}

function renderPermissionUI() {
  const optInBanner = $('optInBanner');
  if (optInBanner) {
    optInBanner.hidden = enabled && hasAnySiteGrant();
  }
  const noteEl = $('optInScopeNote');
  if (noteEl) {
    if (permissionState.hasAllSitesPermission && !enabled) {
      noteEl.textContent = '已授权全部 HTTP(S) 网页，点击右上角「开启」即可恢复记录。';
    } else if (!isActiveTabGrantable()) {
      noteEl.textContent = '打开想记录的网页即可按站授权，或点击右侧授权所有网页。';
    } else if (permissionState.activeTabGranted) {
      noteEl.textContent = '当前网站已授权，点击右上角「开启」即可记录，或扩展至所有网页。';
    } else {
      noteEl.textContent = '仅在你允许的网站记录阅读时长与文章摘要，绝不拦截网页，数据只留在你的电脑本地。';
    }
  }
  const summaryEl = $('permScopeSummary');
  if (summaryEl) {
    const origins = permissionState.grantedOrigins;
    const hasHttpsWildcard = origins.includes('https://*/*');
    const hasHttpWildcard = origins.includes('http://*/*');
    const exactCount = origins.filter(o => o !== 'http://*/*' && o !== 'https://*/*').length;
    if (!permissionState.apiAvailable) {
      summaryEl.textContent = '由浏览器扩展设置管理';
    } else if (origins.length === 0) {
      summaryEl.textContent = '尚未授权';
    } else if (permissionState.hasAllSitesPermission) {
      summaryEl.textContent = '已授权全部 HTTP(S) 网页';
    } else if (hasHttpsWildcard) {
      summaryEl.textContent = exactCount > 0
        ? `已授权全部 HTTPS 网页 + ${exactCount} 个站点`
        : '已授权全部 HTTPS 网页';
    } else if (hasHttpWildcard) {
      summaryEl.textContent = exactCount > 0
        ? `已授权全部 HTTP 网页 + ${exactCount} 个站点`
        : '已授权全部 HTTP 网页';
    } else {
      summaryEl.textContent = `已授权 ${exactCount} 个站点`;
    }
  }
  const revokeAllBtn = $('revokeAllPermsBtn');
  if (revokeAllBtn) {
    const canRevokeAny = permissionState.apiAvailable && permissionState.grantedOrigins.length > 0;
    revokeAllBtn.hidden = !canRevokeAny;
    if (!canRevokeAny) resetConfirm('revokeAllPermsBtn', { clearResult: true });
  }
}

function renderActiveSiteCard() {
  const hostEl = $('activeSiteHost');
  const badgeEl = $('activeSiteBadge');
  const descEl = $('activeSiteDesc');
  const actionBtn = $('toggleSiteBlockBtn');
  const grantBtn = $('grantSiteBtn');
  const revokeBtn = $('revokeSiteBtn');
  if (!hostEl || !badgeEl || !descEl || !actionBtn) return;

  if (grantBtn) grantBtn.hidden = true;
  if (revokeBtn) revokeBtn.hidden = true;

  if (!activeTabInfo.url || !activeTabInfo.isHttp || activeTabInfo.isLoopback || activeTabInfo.isPrivate) {
    setTextWithTitle(
      hostEl,
      activeTabInfo.isLoopback
        ? `${activeTabInfo.host}（本机地址）`
        : activeTabInfo.isPrivate
          ? `${activeTabInfo.host}（内网隔离）`
          : '浏览器系统页 / 新标签页',
    );
    badgeEl.className = 'site-badge is-muted';
    badgeEl.textContent = '天然隔离';
    setTextWithTitle(descEl, activeTabInfo.isPrivate ? '局域网与内网地址默认隔离，绝不采集' : '本机服务与浏览器内部页面绝不采集');
    actionBtn.hidden = true;
    return;
  }

  setTextWithTitle(hostEl, activeTabInfo.host);
  const matchedBlock = findMatchingBlockedRule(activeTabInfo.host, currentSettings.blockedDomains);
  if (matchedBlock) {
    actionBtn.hidden = false;
    badgeEl.className = 'site-badge is-blocked';
    badgeEl.textContent = '不记录此站';
    setTextWithTitle(
      descEl,
      matchedBlock === activeTabInfo.host
        ? '已列入不记录名单，浏览不留痕'
        : `继承父域名 ${matchedBlock} 免记录规则`,
    );
    actionBtn.textContent = '恢复记录';
    actionBtn.className = 'site-action-btn is-restore';
    return;
  }

  if (permissionState.apiAvailable && !permissionState.activeTabGranted) {
    actionBtn.hidden = true;
    if (grantBtn) grantBtn.hidden = false;
    badgeEl.className = 'site-badge is-muted';
    badgeEl.textContent = '尚未授权此站';
    setTextWithTitle(descEl, '仅在你允许的网站记录阅读时长与文章摘要，点击右侧即可按需开启');
    return;
  }

  actionBtn.hidden = false;
  actionBtn.textContent = '不记录此站';
  actionBtn.className = 'site-action-btn';
  if (revokeBtn) {
    revokeBtn.hidden = !(permissionState.apiAvailable && permissionState.activeTabExactGrant && !permissionState.activeTabCoveredByWildcard);
  }

  if (currentSettings.smartFilter !== false && IDMCollector.isNoiseUrl(activeTabInfo.url)) {
    if (typeof IDMCollector.isPortalFeedUrl === 'function' && IDMCollector.isPortalFeedUrl(activeTabInfo.url)) {
      badgeEl.className = 'site-badge is-noise';
      badgeEl.textContent = '瀑布流仅计节律';
      setTextWithTitle(descEl, '仅记录停留节律，不抓取刷流正文入归档');
      return;
    }
    badgeEl.className = 'site-badge is-noise';
    badgeEl.textContent = '净菜自动跳过';
    setTextWithTitle(descEl, '搜索结果、登录结算或工具页自动免录');
    return;
  }

  if (!enabled) {
    badgeEl.className = 'site-badge is-muted';
    badgeEl.textContent = '当前已暂停';
    setTextWithTitle(descEl, '点击右上角「开启」后正常收录本页食材');
    return;
  }

  badgeEl.className = 'site-badge is-recording';
  badgeEl.textContent = '● 正常收录食材';
  setTextWithTitle(descEl, '自动提纯标题、摘要、标签与阅读深度');
}

function renderDietModeBar(localMode, serverMode) {
  const mode = localMode || 'sync';
  const buttons = [...document.querySelectorAll('#dietModeBar .mode-pill')];
  let foundActive = false;
  for (const btn of buttons) {
    const active = btn.dataset.mode === mode;
    if (active) foundActive = true;
    btn.classList.toggle('is-active', active);
    btn.setAttribute('aria-checked', String(active));
    btn.tabIndex = active ? 0 : -1;
  }
  if (!foundActive && buttons[0]) buttons[0].tabIndex = 0;
  if (mode === 'sync') {
    const label = serverMode ? SERVER_MODE_LABELS[serverMode] : null;
    setTextWithTitle($('dietModeHint'), label ? `跟随工作台 · ${label}` : '跟随工作台 · 暂未同步');
  } else {
    setTextWithTitle($('dietModeHint'), MODE_HINTS[mode] || MODE_HINTS.sync);
  }
}

function renderTokenState() {
  const tokenInput = $('apiToken');
  if (tokenInput) {
    tokenInput.placeholder = hasApiToken
      ? '已配对（留空保持不变）'
      : '点击上方一键配对，或粘贴采集密钥';
  }
  if ($('disconnectBtn')) {
    $('disconnectBtn').hidden = !hasApiToken;
    if (!hasApiToken) resetConfirm('disconnectBtn', { clearResult: true });
  }
}

async function doRefresh() {
  const [status] = await Promise.all([request('GET_STATUS'), detectActiveTab()]);
  if (!status.ok) throw new Error(explain(status.reason));
  await detectPermissionState();
  enabled = status.enabled;
  hasApiToken = Boolean(status.paired);
  lastServerDietMode = status.serverDietMode || null;

  const granted = hasAnySiteGrant();
  renderPermissionUI();

  const orb = $('statusOrb');
  orb.className = !enabled ? 'orb' : ((status.paired && granted) ? 'orb is-live' : 'orb is-unpaired');

  const toggle = $('toggleBtn');
  toggle.textContent = enabled ? '暂停' : '开启';
  toggle.classList.toggle('is-active', enabled);

  const pairBadge = $('pairBadge');
  pairBadge.textContent = status.paired ? '● 已连接本机' : '待配对（本地暂存）';
  pairBadge.classList.toggle('is-paired', Boolean(status.paired));
  renderTokenState();

  updateButtons();
  $('ackCount').textContent = status.stats.acknowledged || 0;
  $('queueSize').textContent = status.queueSize;
  $('blockedCount').textContent = status.blockedCount;
  $('blockedCount').classList.toggle('is-alert', status.blockedCount > 0);

  const telemetryPending = (status.visitQueueSize || 0) + (status.feedQueueSize || 0);
  $('lastError').textContent = status.stats.lastError ? '提示：' + explain(status.stats.lastError) : '';
  $('queueState').textContent = !enabled
    ? (status.queueSize > 0 ? `已暂停采集；队列中保留 ${status.queueSize} 条待同步。` : '')
    : !granted ? '尚未授予任何网页访问权限；请在上方授权当前站点或所有网页。'
    : !status.paired ? '待配对（本地暂存）：已采集记录暂存在扩展本地队列中。'
    : status.syncing ? '正在与本机工作台同步入库…'
    : status.telemetryAuthBlocked ? '采集凭证已被工作台拒绝，请重新配对或点击「重试异常」'
    : status.queueSize === 0 ? (telemetryPending > 0 ? `另有 ${telemetryPending} 条节律遥测等待下次同步。` : '')
    : status.blockedCount === status.queueSize ? '存在异常记录，请检查本机服务后点击「重试异常」。'
    : status.nextRetryAt > Date.now() ? `下次自动重试：${formatTime(status.nextRetryAt)}`
    : '';

  renderDietModeBar(status.localDietMode || currentSettings.localDietMode, lastServerDietMode);
  renderActiveSiteCard();
}

function refresh({ force = false } = {}) {
  if (refreshInFlight) {
    if (force) refreshPending = true;
    return refreshInFlight;
  }
  const run = async () => {
    try {
      await doRefresh();
    } finally {
      if (refreshPending) {
        refreshPending = false;
        await doRefresh();
      }
    }
  };
  refreshInFlight = run().finally(() => { refreshInFlight = null; });
  return refreshInFlight;
}

function populate(settings) {
  currentSettings = structuredClone(settings);
  hasApiToken = Boolean(settings.hasApiToken);
  for (const key of ['endpoint', 'flushIntervalMinutes', 'minTextLength']) {
    if ($(key) && settings[key] !== undefined) $(key).value = settings[key];
  }
  if ($('apiToken')) $('apiToken').value = '';
  renderTokenState();
  if ($('smartFilter')) $('smartFilter').checked = settings.smartFilter !== false;
  if ($('ambientNudge')) $('ambientNudge').checked = settings.ambientNudge !== false;
  $('blockedDomains').value = (settings.blockedDomains || []).join('\n');
  renderDietModeBar(settings.localDietMode, lastServerDietMode);
  renderActiveSiteCard();
}

async function action(task, group = 'settings') {
  if (operations.has(group)) return;
  resetAllConfirms(null, { clearResult: true });
  operations.add(group);
  updateButtons();
  try { await task(); } catch (error) { $('result').textContent = error.message; }
  finally {
    operations.delete(group);
    updateButtons();
    await refresh({ force: true }).catch(error => { $('result').textContent = error.message; });
  }
}

async function update(patch) {
  const response = await request('UPDATE_SETTINGS', patch);
  if (!response.ok) throw new Error(explain(response.reason));
  populate(response.settings);
  return response.settings;
}

function handleOriginGrantClick(origins, { successMessage, enableIfPaused = true }) {
  if (!settingsLoaded || operations.has('settings')) return;
  const targetTabId = activeTabInfo.tabId;
  const targetUrl = activeTabInfo.url || null;
  const wasGrantable = isActiveTabGrantable();
  const targetHost = activeTabInfo.host;
  // Fire-and-forget grant intent synchronously BEFORE calling requestOriginsGesture (zero await
  // before gesture) so background.js can fulfill enable + active-tab injection in permissions.onAdded
  // even when Chrome closes the toolbar popup upon showing the native permission prompt.
  try {
    chrome.runtime.sendMessage(
      { type: 'PREPARE_GRANT_INTENT', payload: { origins, tabId: targetTabId, enableIfPaused } },
      () => { void chrome.runtime?.lastError; },
    );
  } catch { /* ignore */ }
  // Invoke chrome.permissions.request synchronously inside the user-gesture click handler.
  const grantPromise = requestOriginsGesture(origins);
  return action(async () => {
    const granted = await grantPromise;
    if (!granted) {
      $('result').textContent = '未授予网站访问权限，当前不会读取任何网页。随时想开启时，再点击授权即可。';
      return;
    }
    if (enableIfPaused && !enabled) {
      await update({ enabled: true });
    }
    const syncRes = await request('SYNC_PERMISSIONS', { injectActiveTab: true, tabId: targetTabId, url: targetUrl });
    if (!syncRes?.ok) throw new Error(explain(syncRes?.reason));
    if (wasGrantable && syncRes.injected === false) {
      const scopeLabel = origins.length === 1 && targetHost ? targetHost : '所选网站';
      $('result').textContent = `已授权 ${scopeLabel}，如当前页受浏览器限制或未自动注入，刷新页面后即可生效。`;
    } else {
      $('result').textContent = successMessage;
    }
  });
}

function resolveStudioOrigin(...candidates) {
  for (const raw of candidates) {
    const value = typeof raw === 'string' ? raw.trim() : '';
    if (!value) continue;
    try {
      const validated = IDMCollector.validateSettings({ endpoint: value }).endpoint;
      return new URL(validated).origin + '/';
    } catch { /* ignore invalid or non-loopback endpoint candidate */ }
  }
  return 'http://127.0.0.1:8000/';
}

$('openStudioBtn').addEventListener('click', async () => {
  resetAllConfirms(null, { clearResult: true });
  const studioOrigin = resolveStudioOrigin($('endpoint').value, currentSettings.endpoint);
  if (chrome.tabs?.create) await chrome.tabs.create({ url: studioOrigin });
  else window.open(studioOrigin, '_blank', 'noopener');
});

$('grantCurrentSiteBtn')?.addEventListener('click', () => {
  if (!isActiveTabGrantable()) return;
  const host = activeTabInfo.host;
  return handleOriginGrantClick([activeTabInfo.originPattern], {
    successMessage: `已授权 ${host} 并开启记录，当前页面无需刷新即可生效。`,
  });
});

$('grantAllSitesBtn')?.addEventListener('click', () => handleOriginGrantClick(ALL_WEB_ORIGINS, {
  successMessage: '已授权所有 HTTP(S) 网页并开启记录，数据只留在你的电脑本地。',
}));

$('grantSiteBtn')?.addEventListener('click', () => {
  if (!isActiveTabGrantable()) return;
  const host = activeTabInfo.host;
  return handleOriginGrantClick([activeTabInfo.originPattern], {
    successMessage: `已授权 ${host}，当前页面无需刷新即可开始记录阅读时长与摘要。`,
  });
});

$('revokeSiteBtn')?.addEventListener('click', () => {
  if (!settingsLoaded || !isActiveTabGrantable() || !permissionState.activeTabExactGrant || permissionState.activeTabCoveredByWildcard) {
    return;
  }
  const host = activeTabInfo.host;
  const originPattern = activeTabInfo.originPattern;
  return action(async () => {
    const removed = await removeOrigins([originPattern]);
    const syncRes = await request('SYNC_PERMISSIONS', { url: activeTabInfo.url || null });
    $('result').textContent = removed && syncRes?.ok
      ? `已撤销 ${host} 的网站访问权限，后续浏览该站不再留痕。`
      : '未能撤销该站点权限，可在 chrome://extensions/ 扩展管理页中调整。';
  });
});

$('managePermsBtn')?.addEventListener('click', async () => {
  resetAllConfirms(null, { clearResult: true });
  const extId = chrome.runtime?.id;
  if (!extId || !chrome.tabs?.create) return;
  await chrome.tabs.create({ url: `chrome://extensions/?id=${extId}` });
});

$('revokeAllPermsBtn')?.addEventListener('click', () => {
  if (operations.has('settings') || !settingsLoaded || permissionState.grantedOrigins.length === 0) return;
  const confirmed = armOrConfirm($('revokeAllPermsBtn'), {
    defaultLabel: '撤销全部',
    confirmLabel: '再次点击确认撤销',
    promptText: '再次点击「撤销全部」将收回所有外部网页访问权限并暂停收录；5 秒后自动取消。',
  });
  if (!confirmed) return;
  const toRemove = [...permissionState.grantedOrigins];
  return action(async () => {
    const removed = await removeOrigins(toRemove);
    const syncRes = await request('SYNC_PERMISSIONS', { url: activeTabInfo.url || null });
    const remaining = Array.isArray(syncRes?.grantedOrigins) ? syncRes.grantedOrigins : null;
    if (removed === true && syncRes?.ok && remaining && remaining.length === 0) {
      if (enabled) await update({ enabled: false });
      $('result').textContent = '已撤销全部外部网站访问权限，当前不会读取任何网页。';
    } else {
      $('result').textContent = '未能完全撤销网站访问权限，请前往 chrome://extensions/ 管理或移除扩展的站点访问权限。';
    }
  });
});
$('revokeAllPermsBtn')?.addEventListener('keydown', event => {
  if (event?.key === 'Escape' && $('revokeAllPermsBtn').dataset?.confirming === 'true') {
    event.preventDefault?.();
    resetConfirm('revokeAllPermsBtn');
    $('result').textContent = '已取消撤销权限。';
  }
});

$('toggleBtn').addEventListener('click', () => action(async () => {
  const nextEnabled = !enabled;
  if (nextEnabled && !hasAnySiteGrant()) {
    pulseOptInBanner();
    $('result').textContent = '请先在上方选择「仅授权当前站点」或「授权所有网页」，授予访问权限后再开启记录。';
    const focusTarget = ($('grantCurrentSiteBtn') && !$('grantCurrentSiteBtn').disabled)
      ? $('grantCurrentSiteBtn')
      : $('grantAllSitesBtn');
    focusTarget?.focus?.();
    return;
  }
  await update({ enabled: nextEnabled });
  $('result').textContent = nextEnabled ? '已开启。已授权站点的页面将按净菜规则收录。' : '已暂停采集与同步，队列保留。';
}));

$('toggleSiteBlockBtn').addEventListener('click', () => {
  if (!settingsLoaded) return;
  return action(async () => {
    if (!activeTabInfo.isHttp || activeTabInfo.isLoopback || activeTabInfo.isPrivate || !activeTabInfo.host) return;
    const host = activeTabInfo.host;
    const matched = findMatchingBlockedRule(host, currentSettings.blockedDomains);
    let nextBlocked;
    if (matched) {
      nextBlocked = currentSettings.blockedDomains.filter(d => d !== matched && d !== host);
      await update({ blockedDomains: nextBlocked });
      $('result').textContent = `已恢复记录 ${matched}。`;
    } else {
      nextBlocked = [...new Set([...currentSettings.blockedDomains, host])];
      await update({ blockedDomains: nextBlocked });
      $('result').textContent = `已将 ${host} 加入不记录名单。`;
    }
  });
});

const dietModeButtons = [...document.querySelectorAll('#dietModeBar .mode-pill')];
for (const btn of dietModeButtons) {
  btn.addEventListener('click', () => action(async () => {
    const mode = btn.dataset.mode || 'sync';
    await update({ localDietMode: mode });
    $('result').textContent = mode === 'sync'
      ? '已切换为跟随本地工作台食谱。'
      : `随身食谱已切换为「${btn.textContent}」。`;
  }));
}

$('dietModeBar').addEventListener('keydown', event => {
  const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
  if (!keys.includes(event.key) || !dietModeButtons.length) return;
  const currentIdx = Math.max(0, dietModeButtons.indexOf(document.activeElement));
  let nextIdx = currentIdx;
  if (event.key === 'ArrowRight') nextIdx = (currentIdx + 1) % dietModeButtons.length;
  else if (event.key === 'ArrowLeft') nextIdx = (currentIdx - 1 + dietModeButtons.length) % dietModeButtons.length;
  else if (event.key === 'Home') nextIdx = 0;
  else if (event.key === 'End') nextIdx = dietModeButtons.length - 1;
  event.preventDefault();
  const target = dietModeButtons[nextIdx];
  for (const btn of dietModeButtons) btn.tabIndex = btn === target ? 0 : -1;
  target.focus();
  if (!target.disabled) target.click();
});

$('smartFilter').addEventListener('change', () => action(async () => {
  const on = Boolean($('smartFilter').checked);
  await update({ smartFilter: on });
  $('result').textContent = on ? '已开启净菜过滤（自动跳过搜索页与纯首页）。' : '已关闭净菜过滤。';
}));

$('ambientNudge').addEventListener('change', () => action(async () => {
  const on = Boolean($('ambientNudge').checked);
  await update({ ambientNudge: on });
  $('result').textContent = on ? '已开启网页端饮食节律轻提醒。' : '已关闭网页端饮食节律轻提醒。';
}));

$('saveBtn').addEventListener('click', () => action(async () => {
  const nextEndpoint = $('endpoint').value.trim();
  const tokenInput = $('apiToken').value.trim();
  if (nextEndpoint !== currentSettings.endpoint || Boolean(tokenInput)) {
    pairingEpoch++;
  }
  const patch = {
    endpoint: nextEndpoint,
    flushIntervalMinutes: Number($('flushIntervalMinutes').value),
    minTextLength: Number($('minTextLength').value),
    smartFilter: Boolean($('smartFilter').checked),
    ambientNudge: Boolean($('ambientNudge').checked),
    blockedDomains: $('blockedDomains').value.split(/\r?\n/).map(value => value.trim()).filter(Boolean),
  };
  if (tokenInput) patch.apiToken = tokenInput;
  await update(patch);
  $('result').textContent = '配置已保存。';
}));

$('disconnectBtn').addEventListener('click', () => {
  if (operations.has('settings') || !settingsLoaded) return;
  const confirmed = armOrConfirm($('disconnectBtn'), {
    defaultLabel: '断开配对',
    confirmLabel: '再次点击确认断开',
    promptText: '再次点击「断开配对」将清除本地采集密钥（待同步队列保留）；5 秒后自动取消。',
  });
  if (!confirmed) return;
  return action(async () => {
    pairingEpoch++;
    await update({ apiToken: '' });
    $('pairHint').textContent = '';
    $('result').textContent = '已断开本机配对，采集密钥已清除；待同步队列保留。';
  });
});
$('disconnectBtn').addEventListener('keydown', event => {
  if (event?.key === 'Escape' && $('disconnectBtn').dataset?.confirming === 'true') {
    event.preventDefault?.();
    resetConfirm('disconnectBtn');
    $('result').textContent = '已取消断开配对。';
  }
});

$('pairBtn').addEventListener('click', () => action(async () => {
  pairingEpoch++;
  const res = await request('REQUEST_PAIRING', { endpoint: $('endpoint').value.trim() });
  if (!res.ok) throw new Error(explain(res.reason));
  $('pairHint').textContent = '请在网页工作台点击允许配对 · 校验码：' + res.verificationCode;
  $('result').textContent = '配对请求已发出（校验码 ' + res.verificationCode + '），等待本机确认…';
}));

async function checkPendingPairing() {
  if (pairingPollBusy) return;
  pairingPollBusy = true;
  const epoch = pairingEpoch;
  try {
    const st = await request('PAIRING_STATUS').catch(() => null);
    if (epoch !== pairingEpoch || !st?.ok || !st.pending) return;
    if ($('settingsDetails')) $('settingsDetails').open = true;
    $('pairHint').textContent = '等待本机确认配对 · 校验码：' + st.verificationCode;
    const claim = await request('POLL_PAIRING').catch(() => null);
    if (epoch !== pairingEpoch || !claim) return;
    if (claim.ok && claim.status === 'approved') {
      settingsLoaded = true;
      populate(claim.settings);
      updateButtons();
      $('pairHint').textContent = '已完成本机一键握手配对！';
      $('result').textContent = '配对成功，采集密钥已自动写入受限存储。';
      await refresh({ force: true });
    } else if (!claim.ok && !['network_error', 'http_408', 'http_429'].includes(claim.reason) && !/^http_5\d\d$/.test(claim.reason || '')) {
      $('pairHint').textContent = '';
      $('result').textContent = explain(claim.reason);
    }
  } finally {
    pairingPollBusy = false;
  }
}

for (const [id, type] of [['flushBtn', 'FLUSH_NOW'], ['retryBtn', 'RETRY_BLOCKED']]) {
  $(id).addEventListener('click', () => action(async () => {
    $('result').textContent = '正在等待服务确认…';
    const response = await request(type);
    if (!response.ok && response.reason) { $('result').textContent = explain(response.reason); return; }
    if (!Number.isInteger(response.attempted)) throw new Error(explain(response.reason));
    $('result').textContent = response.cancelled
      ? '同步已中断，请查看当前待同步队列。'
      : `本次入库 ${response.inserted} 篇，已存在 ${response.duplicates} 篇，失败 ${response.failed} 篇；待同步 ${response.queueSize} 条。`;
  }, 'sync'));
}

$('clearBtn').addEventListener('click', () => {
  if (operations.has('clear')) return;
  const confirmed = armOrConfirm($('clearBtn'), {
    defaultLabel: '清空队列',
    confirmLabel: '再次点击确认清空',
    promptText: '再次点击「清空队列」将永久删除待同步队列（不会删除工作台已入库记录）；5 秒后自动取消。',
  });
  if (!confirmed) return;
  return action(async () => {
    const response = await request('CLEAR_QUEUE');
    if (!response.ok) throw new Error(explain(response.reason));
    $('result').textContent = '已清空 ' + response.removed + ' 条待同步记录。';
  }, 'clear');
});
$('clearBtn').addEventListener('keydown', event => {
  if (event?.key === 'Escape' && $('clearBtn').dataset?.confirming === 'true') {
    event.preventDefault?.();
    resetConfirm('clearBtn');
    $('result').textContent = '已取消清空队列。';
  }
});

(async () => {
  checkPendingPairing().catch(() => {});
  try {
    const response = await request('GET_SETTINGS');
    if (!response.ok) throw new Error(explain(response.reason));
    settingsLoaded = true;
    populate(response.settings);
    await refresh();
  } catch (error) {
    $('result').textContent = error.message;
  }
})();

const pollTimerId = setInterval(() => {
  checkPendingPairing().catch(() => {});
  if (!refreshInFlight) refresh().catch(error => { $('result').textContent = error.message; });
}, 2000);
window.addEventListener('pagehide', () => {
  clearInterval(pollTimerId);
  if (attentionTimer !== null && typeof clearTimeout === 'function') clearTimeout(attentionTimer);
  resetAllConfirms();
});
