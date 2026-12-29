/* Manifest V3 worker: persist state before acknowledging any queue mutation. */
importScripts('collector-core.js');

const collector = IDMCollector.createCollector({
  storage: chrome.storage.local,
  sessionStorage: chrome.storage.session,
  fetchImpl: fetch,
  version: chrome.runtime.getManifest().version,
});
const ALARM_NAME = 'idm_flush_alarm';
const TAB_HISTORY_KEY = 'idm_tab_url_history_v1';
const PENDING_GRANT_INTENT_KEY = 'idm_pending_grant_intent_v1';
const GRANT_INTENT_TTL_MS = 60000;
const MAX_TAB_URL_HISTORY = 5;
const MAX_TRACKED_TABS = 100;
const NOTIFY_TAB_TIMEOUT_MS = 1500;
const DYNAMIC_SCRIPT_ID = 'idm-collector-content';
const LOOPBACK_EXCLUDES = Object.freeze([
  'http://localhost/*',
  'https://localhost/*',
  'http://*.localhost/*',
  'https://*.localhost/*',
  'http://127.0.0.1/*',
  'https://127.0.0.1/*',
  'http://[::1]/*',
  'https://[::1]/*',
  'http://0.0.0.0/*',
  'https://0.0.0.0/*',
]);
const tabUrlHistory = new Map();
const removedBeforeHydrate = new Set();
const tabClosedGen = new Map();
let tabHistoryHydrated = false;
let tabHistoryWriteChain = Promise.resolve();
let scriptSyncChain = Promise.resolve([]);
let permAddedChain = Promise.resolve();
let collectionEnabled = false;
let blockedDomainSet = [];
let settingsEpoch = 0;
let permissionEpoch = 0;
let pendingGrantIntent = null;
let ready;

function isLoopbackHostName(rawHost) {
  if (typeof rawHost !== 'string') return true;
  const host = rawHost.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
  if (!host) return true;
  if (typeof IDMCollector.isLoopbackHost === 'function' && IDMCollector.isLoopbackHost(host)) return true;
  return ['localhost', '0.0.0.0', '::1', '::'].includes(host)
    || host.endsWith('.localhost')
    || /^127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(host)
    || /^::ffff:7f[0-9a-f]{2}:/i.test(host)
    || /^::ffff:0:/i.test(host);
}

function isBlockedHostName(rawHost) {
  if (isLoopbackHostName(rawHost)) return true;
  const host = rawHost.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
  return typeof IDMCollector.isBlockedHost === 'function' && IDMCollector.isBlockedHost(host);
}

function isLoopbackOriginPattern(pattern) {
  if (typeof pattern !== 'string') return true;
  try {
    const normalized = pattern.replace(/^(https?:\/\/)\*\./i, '$1').replace(/\/\*$/, '/');
    const parsed = new URL(normalized);
    return isLoopbackHostName(parsed.hostname);
  } catch {
    return true;
  }
}

function isBlockedOriginPattern(pattern) {
  if (typeof pattern !== 'string') return true;
  if (isLoopbackOriginPattern(pattern)) return true;
  try {
    const normalized = pattern.replace(/^(https?:\/\/)\*\./i, '$1').replace(/\/\*$/, '/');
    const parsed = new URL(normalized);
    return isBlockedHostName(parsed.hostname);
  } catch {
    return true;
  }
}

function sanitizeGrantedMatches(origins = []) {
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

function originPatternsOverlap(intentOrigins, addedOrigins) {
  const sanitizedAdded = sanitizeGrantedMatches(addedOrigins);
  if (sanitizedAdded.length === 0 || !Array.isArray(intentOrigins) || intentOrigins.length === 0) return false;
  for (const added of sanitizedAdded) {
    if (intentOrigins.includes(added)) return true;
    if (added === 'http://*/*' && intentOrigins.some(io => io.startsWith('http://'))) return true;
    if (added === 'https://*/*' && intentOrigins.some(io => io.startsWith('https://'))) return true;
  }
  for (const io of intentOrigins) {
    if (io === 'http://*/*' && sanitizedAdded.some(a => a.startsWith('http://'))) return true;
    if (io === 'https://*/*' && sanitizedAdded.some(a => a.startsWith('https://'))) return true;
  }
  return false;
}

function normalizeStoredGrantIntent(raw) {
  if (!raw || typeof raw !== 'object' || !Array.isArray(raw.origins)) return null;
  if (!Number.isFinite(raw.expiresAt)) return null;
  const origins = sanitizeGrantedMatches(raw.origins);
  if (origins.length === 0) return null;
  const tabId = Number.isInteger(raw.tabId) && raw.tabId >= 0 ? raw.tabId : null;
  return {
    origins,
    tabId,
    enableIfPaused: Boolean(raw.enableIfPaused),
    expiresAt: raw.expiresAt,
  };
}

async function savePendingGrantIntent(intent) {
  pendingGrantIntent = intent;
  const session = chrome.storage?.session;
  if (typeof session?.set === 'function') {
    try {
      await session.set({ [PENDING_GRANT_INTENT_KEY]: intent });
    } catch { /* ignore unavailable session storage */ }
  }
}

async function clearPendingGrantIntent() {
  pendingGrantIntent = null;
  const session = chrome.storage?.session;
  if (typeof session?.remove === 'function') {
    try {
      await session.remove([PENDING_GRANT_INTENT_KEY]);
    } catch { /* ignore unavailable session storage */ }
  } else if (typeof session?.set === 'function') {
    try {
      await session.set({ [PENDING_GRANT_INTENT_KEY]: null });
    } catch { /* ignore unavailable session storage */ }
  }
}

async function loadPendingGrantIntent() {
  let candidate = pendingGrantIntent;
  if (!candidate && typeof chrome.storage?.session?.get === 'function') {
    try {
      const stored = await chrome.storage.session.get([PENDING_GRANT_INTENT_KEY]);
      candidate = normalizeStoredGrantIntent(stored?.[PENDING_GRANT_INTENT_KEY]);
      if (candidate) pendingGrantIntent = candidate;
    } catch { /* ignore unavailable session storage */ }
  }
  if (!candidate) return null;
  if (candidate.expiresAt <= Date.now()) {
    await clearPendingGrantIntent();
    return null;
  }
  return candidate;
}

function isUrlCoveredByMatches(rawUrl, matches) {
  return Array.isArray(matches) && matches.some(pattern => urlMatchesOriginPattern(rawUrl, pattern));
}

async function getGrantedMatches() {
  if (typeof chrome.permissions?.getAll !== 'function') return null;
  const { origins = [] } = (await chrome.permissions.getAll()) || {};
  return sanitizeGrantedMatches(origins);
}

async function isUrlPermissionGranted(rawUrl) {
  if (typeof chrome.permissions?.getAll !== 'function') return true;
  try {
    const matches = await getGrantedMatches();
    return isUrlCoveredByMatches(rawUrl, matches);
  } catch {
    return false;
  }
}

async function getPermissionState(rawUrl = null) {
  if (typeof chrome.permissions?.getAll !== 'function') {
    return {
      permissionApiAvailable: false,
      grantedOrigins: [],
      hasAllSitesPermission: false,
      activeTabGranted: false,
      activeTabExactGrant: false,
      activeTabCoveredByWildcard: false,
      activeTabPattern: null,
    };
  }
  const grantedOrigins = await getGrantedMatches();
  const hasHttpWildcard = grantedOrigins.includes('http://*/*');
  const hasHttpsWildcard = grantedOrigins.includes('https://*/*');
  const hasAllSitesPermission = hasHttpWildcard && hasHttpsWildcard;
  const activeTabPattern = rawUrl ? toOriginMatchPattern(rawUrl) : null;
  const grantable = Boolean(activeTabPattern && !isBlockedOriginPattern(activeTabPattern));
  const activeTabGranted = grantable && isUrlCoveredByMatches(rawUrl, grantedOrigins);
  const activeTabCoveredByWildcard = grantable && (
    (activeTabPattern.startsWith('http://') && hasHttpWildcard)
    || (activeTabPattern.startsWith('https://') && hasHttpsWildcard)
  );
  const activeTabExactGrant = grantable && grantedOrigins.includes(activeTabPattern);
  return {
    permissionApiAvailable: true,
    grantedOrigins,
    hasAllSitesPermission,
    activeTabGranted,
    activeTabExactGrant,
    activeTabCoveredByWildcard,
    activeTabPattern: grantable ? activeTabPattern : null,
  };
}

async function doSyncContentScriptRegistration() {
  if (typeof chrome.permissions?.getAll !== 'function'
    || typeof chrome.scripting?.registerContentScripts !== 'function'
    || typeof chrome.scripting?.getRegisteredContentScripts !== 'function') {
    return [];
  }
  const matches = await getGrantedMatches();
  const existing = (await chrome.scripting.getRegisteredContentScripts({ ids: [DYNAMIC_SCRIPT_ID] })) || [];

  if (matches.length === 0) {
    if (existing.length > 0 && typeof chrome.scripting.unregisterContentScripts === 'function') {
      await chrome.scripting.unregisterContentScripts({ ids: [DYNAMIC_SCRIPT_ID] });
    }
    return [];
  }

  const spec = {
    id: DYNAMIC_SCRIPT_ID,
    matches,
    excludeMatches: [...LOOPBACK_EXCLUDES],
    js: ['readability.js', 'content.js'],
    runAt: 'document_idle',
    allFrames: false,
    persistAcrossSessions: true,
  };

  if (existing.length > 0 && typeof chrome.scripting.updateContentScripts === 'function') {
    await chrome.scripting.updateContentScripts([spec]);
  } else {
    await chrome.scripting.registerContentScripts([spec]);
  }
  return matches;
}

function syncContentScriptRegistration() {
  const next = scriptSyncChain.catch(() => []).then(() => doSyncContentScriptRegistration());
  scriptSyncChain = next.catch(() => []);
  return next;
}

async function injectTabIfAllowed(tabId, grantedMatches) {
  if (typeof chrome.scripting?.executeScript !== 'function' || !Array.isArray(grantedMatches) || grantedMatches.length === 0) {
    return false;
  }
  let tab = null;
  try {
    if (Number.isInteger(tabId) && tabId >= 0) {
      tab = await chrome.tabs.get(tabId);
    } else if (typeof chrome.tabs?.query === 'function') {
      const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
      tab = tabs?.[0] || null;
    }
  } catch {
    return false;
  }
  if (!tab || !Number.isInteger(tab.id) || tab.id < 0 || tab.incognito) return false;
  if (typeof tab.url !== 'string' || !/^https?:\/\//i.test(tab.url)) return false;
  const pattern = toOriginMatchPattern(tab.url);
  if (!pattern || isBlockedOriginPattern(pattern)) return false;
  if (!isUrlCoveredByMatches(tab.url, grantedMatches)) return false;
  try {
    await chrome.scripting.executeScript({
      target: { tabId: tab.id, allFrames: false },
      files: ['readability.js', 'content.js'],
    });
    return true;
  } catch {
    return false;
  }
}

function evictRevokedTabHistory(removedOrigins = [], remainingMatches = null) {
  if (tabUrlHistory.size === 0) return false;
  let pruned = false;
  for (const [tabId, urls] of [...tabUrlHistory.entries()]) {
    const kept = urls.filter(url => {
      const stillCovered = Array.isArray(remainingMatches) ? isUrlCoveredByMatches(url, remainingMatches) : null;
      if (stillCovered === false) return false;
      if (stillCovered === null && removedOrigins.some(pat => urlMatchesOriginPattern(url, pat))) return false;
      return true;
    });
    if (kept.length !== urls.length) {
      pruned = true;
      if (kept.length > 0) tabUrlHistory.set(tabId, kept);
      else tabUrlHistory.delete(tabId);
    }
  }
  if (pruned && tabHistoryHydrated) persistTabHistory();
  return pruned;
}

function clearFlushAlarm() {
  if (typeof chrome.alarms?.clear === 'function') {
    Promise.resolve(chrome.alarms.clear(ALARM_NAME)).catch(() => {});
  }
}

function serializeTabHistory() {
  const entries = [];
  for (const [tabId, urls] of tabUrlHistory.entries()) {
    entries.push([tabId, urls.slice(-MAX_TAB_URL_HISTORY)]);
  }
  return entries.slice(-MAX_TRACKED_TABS);
}

function persistTabHistory() {
  const session = chrome.storage?.session;
  if (!session) return Promise.resolve();
  tabHistoryWriteChain = tabHistoryWriteChain.then(async () => {
    if (!collectionEnabled || tabUrlHistory.size === 0) {
      if (typeof session.remove === 'function') {
        await session.remove([TAB_HISTORY_KEY]);
      } else if (typeof session.set === 'function') {
        await session.set({ [TAB_HISTORY_KEY]: [] });
      }
      return;
    }
    if (typeof session.set === 'function') {
      await session.set({ [TAB_HISTORY_KEY]: serializeTabHistory() });
    }
  }).catch(() => {});
  return tabHistoryWriteChain;
}

async function hydrateTabHistory() {
  const session = chrome.storage?.session;
  const epoch = settingsEpoch;
  if (!collectionEnabled) {
    tabUrlHistory.clear();
    tabHistoryHydrated = true;
    removedBeforeHydrate.clear();
    await persistTabHistory();
    return;
  }
  if (typeof session?.get !== 'function') {
    tabHistoryHydrated = true;
    removedBeforeHydrate.clear();
    return;
  }
  let needsPersist = false;
  try {
    const stored = await session.get([TAB_HISTORY_KEY]);
    if (epoch !== settingsEpoch || !collectionEnabled) {
      tabHistoryHydrated = true;
      removedBeforeHydrate.clear();
      return;
    }
    const rawEntries = stored?.[TAB_HISTORY_KEY];
    const existing = [...tabUrlHistory.entries()];
    if (existing.length > 0) needsPersist = true;
    if (Array.isArray(rawEntries) || existing.length > 0) {
      tabUrlHistory.clear();
      const applyEntry = (tabId, urls, fromStorage) => {
        if (!Number.isInteger(tabId) || tabId < 0 || !Array.isArray(urls)) {
          if (fromStorage) needsPersist = true;
          return;
        }
        if (removedBeforeHydrate.has(tabId)) {
          if (fromStorage) needsPersist = true;
          return;
        }
        for (const rawUrl of urls) {
          if (typeof rawUrl !== 'string' || !/^https?:\/\//i.test(rawUrl)) {
            if (fromStorage) needsPersist = true;
            continue;
          }
          let norm;
          try { norm = IDMCollector.normalizeUrl(rawUrl); } catch {
            if (fromStorage) needsPersist = true;
            continue;
          }
          if (isBlockedTabUrl(norm)) {
            if (fromStorage) needsPersist = true;
            continue;
          }
          const list = (tabUrlHistory.get(tabId) || []).filter(url => url !== norm);
          list.push(norm);
          if (list.length > MAX_TAB_URL_HISTORY) list.splice(0, list.length - MAX_TAB_URL_HISTORY);
          tabUrlHistory.delete(tabId);
          tabUrlHistory.set(tabId, list);
          if (tabUrlHistory.size > MAX_TRACKED_TABS) {
            const oldestKey = tabUrlHistory.keys().next().value;
            tabUrlHistory.delete(oldestKey);
          }
        }
      };
      if (Array.isArray(rawEntries)) {
        for (const item of rawEntries) {
          if (Array.isArray(item) && item.length === 2) applyEntry(item[0], item[1], true);
          else needsPersist = true;
        }
      }
      for (const [tabId, urls] of existing) applyEntry(tabId, urls, false);
    }
  } catch { /* ignore unavailable session storage */ }
  tabHistoryHydrated = true;
  removedBeforeHydrate.clear();
  if (needsPersist && epoch === settingsEpoch && collectionEnabled) {
    await persistTabHistory();
  }
}

function isBlockedTabUrl(rawUrl) {
  try {
    const host = new URL(rawUrl).hostname.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
    if (typeof IDMCollector.isBlockedHost === 'function' && IDMCollector.isBlockedHost(host)) return true;
    return blockedDomainSet.some(domain => host === domain || host.endsWith('.' + domain));
  } catch {
    return true;
  }
}

function syncCollectionEnabled(enabled, blockedDomains) {
  collectionEnabled = Boolean(enabled);
  if (Array.isArray(blockedDomains)) blockedDomainSet = blockedDomains;
  if (!collectionEnabled) {
    tabUrlHistory.clear();
    if (tabHistoryHydrated) persistTabHistory();
    clearFlushAlarm();
  } else if (tabUrlHistory.size > 0) {
    let pruned = false;
    for (const [tabId, urls] of [...tabUrlHistory.entries()]) {
      const kept = urls.filter(url => !isBlockedTabUrl(url));
      if (kept.length !== urls.length) {
        pruned = true;
        if (kept.length > 0) tabUrlHistory.set(tabId, kept);
        else tabUrlHistory.delete(tabId);
      }
    }
    if (pruned && tabHistoryHydrated) persistTabHistory();
  }
}

function rememberTabUrl(tabId, rawUrl) {
  if (!collectionEnabled || !Number.isInteger(tabId) || tabId < 0 || typeof rawUrl !== 'string' || !/^https?:\/\//i.test(rawUrl)) return;
  let norm;
  try {
    norm = IDMCollector.normalizeUrl(rawUrl);
  } catch {
    return;
  }
  if (isBlockedTabUrl(norm)) return;
  const prev = tabUrlHistory.get(tabId);
  if (prev && prev[prev.length - 1] === norm) return;
  const list = (prev || []).filter(url => url !== norm);
  list.push(norm);
  if (list.length > MAX_TAB_URL_HISTORY) list.splice(0, list.length - MAX_TAB_URL_HISTORY);
  tabUrlHistory.delete(tabId);
  tabUrlHistory.set(tabId, list);
  if (tabUrlHistory.size > MAX_TRACKED_TABS) {
    const oldestKey = tabUrlHistory.keys().next().value;
    tabUrlHistory.delete(oldestKey);
  }
  if (tabHistoryHydrated) persistTabHistory();
}

function isAllowedTabUrl(tabId, currentTabUrl, normalizedPayloadUrl) {
  if (currentTabUrl) {
    try {
      if (IDMCollector.normalizeUrl(currentTabUrl) === normalizedPayloadUrl) return true;
    } catch { /* non-HTTP tab URL such as about:blank */ }
  }
  const list = tabUrlHistory.get(tabId);
  return Boolean(list && list.includes(normalizedPayloadUrl));
}

function matchesClosedTabSender(sender, normalizedPayloadUrl) {
  for (const candidate of [sender.tab?.url, sender.url]) {
    if (typeof candidate !== 'string' || !/^https?:\/\//i.test(candidate)) continue;
    try {
      if (IDMCollector.normalizeUrl(candidate) === normalizedPayloadUrl) return true;
    } catch { /* ignore invalid candidate */ }
  }
  return false;
}

async function ensureAlarm() {
  const epoch = settingsEpoch;
  const settings = await collector.settings();
  if (epoch !== settingsEpoch) return;
  syncCollectionEnabled(settings.enabled, settings.blockedDomains);
  if (!settings.enabled) {
    if (typeof chrome.alarms?.clear === 'function') {
      await Promise.resolve(chrome.alarms.clear(ALARM_NAME)).catch(() => {});
    }
    return;
  }
  const period = Number.isInteger(settings.flushIntervalMinutes) && settings.flushIntervalMinutes >= 1
    ? Math.min(30, settings.flushIntervalMinutes) : 1;
  const alarm = await chrome.alarms.get(ALARM_NAME);
  if (epoch !== settingsEpoch) return;
  if (!alarm || alarm.periodInMinutes !== period) await chrome.alarms.create(ALARM_NAME, { periodInMinutes: period });
}
function initialize() {
  if (!ready) ready = (async () => {
    await chrome.storage.local.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' });
    if (chrome.storage.session?.setAccessLevel) {
      await chrome.storage.session.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' });
    }
    await collector.initialize();
    await ensureAlarm();
    await hydrateTabHistory();
    await syncContentScriptRegistration().catch(() => []);
  })().catch(error => { ready = null; throw error; });
  return ready;
}
function redactSettings(settings) {
  if (!settings || typeof settings !== 'object') return settings;
  const { apiToken, ...rest } = settings;
  return { ...rest, hasApiToken: Boolean(apiToken) };
}
function isPopup(sender) {
  return sender.id === chrome.runtime.id && sender.url === chrome.runtime.getURL('popup.html');
}
function isContent(sender) {
  return Boolean(sender && sender.id === chrome.runtime.id && sender.tab
    && Number.isInteger(sender.tab.id) && sender.tab.id >= 0 && !sender.tab.incognito
    && sender.frameId === 0 && /^https?:\/\//.test(sender.url || ''));
}
function sendMessageWithTimeout(tabId, payload, timeoutMs = NOTIFY_TAB_TIMEOUT_MS) {
  if (typeof setTimeout !== 'function') {
    return Promise.resolve().then(() => chrome.tabs.sendMessage(tabId, payload)).catch(() => {});
  }
  return new Promise(resolve => {
    let settled = false;
    let timer = null;
    const finish = () => {
      if (settled) return;
      settled = true;
      if (timer !== null) clearTimeout(timer);
      resolve();
    };
    timer = setTimeout(finish, timeoutMs);
    try {
      Promise.resolve(chrome.tabs.sendMessage(tabId, payload)).then(finish, finish);
    } catch {
      finish();
    }
  });
}
async function notifyContent() {
  const tabs = await chrome.tabs.query({ url: ['http://*/*', 'https://*/*'] });
  await Promise.allSettled((tabs || []).map(tab => sendMessageWithTimeout(tab.id, { type: 'COLLECTION_SETTINGS_CHANGED' })));
}
async function handleMessage(message, sender) {
  if (!message || typeof message.type !== 'string') return { ok: false, reason: 'invalid_message' };
  const contentMessage = ['CAN_COLLECT', 'INGEST_ITEM', 'RECORD_VISIT', 'RECORD_FEED', 'CHECK_AMBIENT_NUDGE', 'SNOOZE_AMBIENT_NUDGE'].includes(message.type);
  if (contentMessage ? !isContent(sender) : !isPopup(sender)) return { ok: false, reason: 'unauthorized' };
  await initialize();
  if (contentMessage) {
    // sender.url can remain the original document URL after history.pushState.
    // Query the browser's current top-level tab URL and re-verify incognito state.
    let tab = null;
    let tabClosed = false;
    try {
      tab = await chrome.tabs.get(sender.tab.id);
    } catch {
      tabClosed = true;
    }
    if (tabClosed) {
      if (sender.tab.incognito || (message.type !== 'RECORD_VISIT' && message.type !== 'RECORD_FEED')) {
        return { ok: false, reason: 'filtered' };
      }
    } else if (!tab || tab.incognito) {
      return { ok: false, reason: 'filtered' };
    }
    const epoch = settingsEpoch;
    const permEpoch = permissionEpoch;
    const closeGen = tabClosedGen.get(sender.tab.id) || 0;
    const settings = await collector.settings();
    if (epoch === settingsEpoch) {
      syncCollectionEnabled(settings.enabled, settings.blockedDomains);
    }
    const isEnabled = settings.enabled && (epoch === settingsEpoch || collectionEnabled);
    if (!tabClosed && tab.url && isEnabled && epoch === settingsEpoch) {
      if (await isUrlPermissionGranted(tab.url)
        && epoch === settingsEpoch
        && permEpoch === permissionEpoch
        && (tabClosedGen.get(sender.tab.id) || 0) === closeGen) {
        rememberTabUrl(sender.tab.id, tab.url);
      }
    }
    if (message.type === 'RECORD_VISIT' || message.type === 'RECORD_FEED') {
      let payloadUrl;
      try {
        payloadUrl = IDMCollector.normalizeUrl(message.payload?.url);
      } catch {
        return { ok: false, reason: 'invalid_url' };
      }
      if (!isEnabled) return { ok: false, reason: 'disabled' };
      if (!(await isUrlPermissionGranted(payloadUrl))) {
        return { ok: false, reason: 'invalid_url' };
      }
      const urlAllowed = tabClosed
        ? (isAllowedTabUrl(sender.tab.id, null, payloadUrl) || matchesClosedTabSender(sender, payloadUrl))
        : isAllowedTabUrl(sender.tab.id, tab.url, payloadUrl);
      if (!urlAllowed) {
        return { ok: false, reason: 'invalid_url' };
      }
      if (message.type === 'RECORD_VISIT') {
        return collector.recordVisit({ ...message.payload, url: payloadUrl });
      }
      return collector.recordFeedSession({ ...message.payload, url: payloadUrl });
    }
    if (!tab.url) return { ok: false, reason: 'filtered' };
    const currentUrl = tab.url;
    const permitted = await isUrlPermissionGranted(currentUrl);
    const allowed = permitted && IDMCollector.allowedUrl(currentUrl, settings);
    const feedMode = Boolean(isEnabled && permitted && !allowed && IDMCollector.isFeedTrackingAllowed(currentUrl, settings));
    if (message.type === 'CHECK_AMBIENT_NUDGE') {
      if (!isEnabled) return { ok: false, reason: 'disabled' };
      if (!settings.ambientNudge || (!allowed && !feedMode)) return { ok: false, reason: 'filtered' };
      return collector.evaluateNudge(message.payload);
    }
    if (message.type === 'SNOOZE_AMBIENT_NUDGE') {
      if (!isEnabled) return { ok: false, reason: 'disabled' };
      if (!settings.ambientNudge || (!allowed && !feedMode)) return { ok: false, reason: 'filtered' };
      return await collector.snoozeNudge(message.payload?.minutes);
    }
    if (message.type === 'CAN_COLLECT') return { ok: true, enabled: isEnabled, allowed, feedMode, minTextLength: settings.minTextLength };
    if (!isEnabled || !allowed) return { ok: false, reason: isEnabled ? 'filtered' : 'disabled' };
    // Reject stale/spoofed payloads; a content script cannot label text with another URL.
    try {
      if (IDMCollector.normalizeUrl(message.payload?.url) !== IDMCollector.normalizeUrl(currentUrl)) return { ok: false, reason: 'invalid_url' };
    } catch { return { ok: false, reason: 'invalid_url' }; }
    return collector.enqueue({ ...message.payload, url: currentUrl });
  }
  switch (message.type) {
    case 'GET_STATUS': return { ok: true, ...await collector.status() };
    case 'GET_SETTINGS': return { ok: true, settings: redactSettings(await collector.settings()) };
    case 'GET_PERMISSION_STATE': return { ok: true, ...await getPermissionState(message.payload?.url || null) };
    case 'PREPARE_GRANT_INTENT': {
      const rawOrigins = message.payload?.origins;
      if (!Array.isArray(rawOrigins) || rawOrigins.length === 0 || !rawOrigins.every(o => typeof o === 'string')) {
        return { ok: false, reason: 'invalid_message' };
      }
      const origins = sanitizeGrantedMatches(rawOrigins);
      if (origins.length === 0) return { ok: false, reason: 'invalid_url' };
      const rawTabId = message.payload?.tabId;
      if (rawTabId !== undefined && rawTabId !== null && (!Number.isInteger(rawTabId) || rawTabId < 0)) {
        return { ok: false, reason: 'invalid_message' };
      }
      const rawEnable = message.payload?.enableIfPaused;
      if (rawEnable !== undefined && typeof rawEnable !== 'boolean') {
        return { ok: false, reason: 'invalid_message' };
      }
      await savePendingGrantIntent({
        origins,
        tabId: Number.isInteger(rawTabId) ? rawTabId : null,
        enableIfPaused: rawEnable !== undefined ? rawEnable : true,
        expiresAt: Date.now() + GRANT_INTENT_TTL_MS,
      });
      return { ok: true };
    }
    case 'SYNC_PERMISSIONS': {
      permissionEpoch++;
      await clearPendingGrantIntent();
      const grantedOrigins = await syncContentScriptRegistration();
      evictRevokedTabHistory([], grantedOrigins);
      await tabHistoryWriteChain;
      let injected = false;
      if (message.payload?.injectActiveTab) {
        injected = await injectTabIfAllowed(message.payload?.tabId, grantedOrigins);
      }
      if (collectionEnabled) await notifyContent();
      const state = await getPermissionState(message.payload?.url || null);
      return { ok: true, ...state, grantedOrigins, injected };
    }
    case 'UPDATE_SETTINGS': {
      const settings = await collector.updateSettings(message.payload);
      settingsEpoch++;
      syncCollectionEnabled(settings.enabled, settings.blockedDomains);
      await tabHistoryWriteChain;
      await ensureAlarm();
      await notifyContent();
      return { ok: true, settings: redactSettings(settings) };
    }
    case 'FLUSH_NOW': return collector.flush({ force: true });
    case 'RETRY_BLOCKED': await collector.retryBlocked(); return collector.flush({ force: true });
    case 'CLEAR_QUEUE': return collector.clear();
    case 'PAIRING_STATUS': return { ok: true, ...collector.pairingStatus() };
    case 'REQUEST_PAIRING': return collector.requestPairing(message.payload?.endpoint);
    case 'POLL_PAIRING': {
      const epoch = settingsEpoch;
      const res = await collector.pollPairing();
      if (res.ok && res.status === 'approved') {
        if (epoch === settingsEpoch) {
          settingsEpoch++;
          syncCollectionEnabled(res.settings?.enabled, res.settings?.blockedDomains);
        }
        await ensureAlarm();
        await notifyContent();
        return { ...res, settings: redactSettings(res.settings) };
      }
      return res;
    }
    default: return { ok: false, reason: 'invalid_message' };
  }
}
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  handleMessage(message, sender).then(sendResponse).catch(error => {
    const reason = ['invalid_settings', 'invalid_endpoint', 'invalid_storage', 'invalid_token', 'storage_quota_exceeded'].includes(error.code) ? error.code : 'storage_error';
    sendResponse({ ok: false, reason });
  });
  return true;
});
async function handlePermissionsAdded(added) {
  await initialize();
  const intent = await loadPendingGrantIntent();
  const addedOrigins = Array.isArray(added?.origins) ? added.origins : [];
  if (intent && originPatternsOverlap(intent.origins, addedOrigins)) {
    await clearPendingGrantIntent();
    if (intent.enableIfPaused && !collectionEnabled) {
      const updated = await collector.updateSettings({ enabled: true });
      settingsEpoch++;
      syncCollectionEnabled(updated.enabled, updated.blockedDomains);
      await tabHistoryWriteChain;
      await ensureAlarm();
    }
    const granted = await syncContentScriptRegistration();
    if (Number.isInteger(intent.tabId)) {
      await injectTabIfAllowed(intent.tabId, granted);
    }
    await notifyContent();
    return;
  }
  await syncContentScriptRegistration();
  if (collectionEnabled) await notifyContent();
}
chrome.tabs?.onUpdated?.addListener?.((tabId, changeInfo, tab) => {
  if (!tab || tab.incognito || typeof changeInfo?.url !== 'string' || !/^https?:\/\//i.test(changeInfo.url)) return;
  const url = changeInfo.url;
  const settingsBefore = settingsEpoch;
  const permBefore = permissionEpoch;
  const closeGenBefore = tabClosedGen.get(tabId) || 0;
  if (collectionEnabled && tabHistoryHydrated) {
    isUrlPermissionGranted(url).then(permitted => {
      if (permitted && collectionEnabled
        && settingsBefore === settingsEpoch
        && permBefore === permissionEpoch
        && (tabClosedGen.get(tabId) || 0) === closeGenBefore) {
        rememberTabUrl(tabId, url);
      }
    }).catch(() => {});
    return;
  }
  initialize().then(async () => {
    if (settingsBefore !== settingsEpoch || permBefore !== permissionEpoch || (tabClosedGen.get(tabId) || 0) !== closeGenBefore) return;
    if (!collectionEnabled || tab.incognito) return;
    const permitted = await isUrlPermissionGranted(url);
    if (permitted && collectionEnabled
      && settingsBefore === settingsEpoch
      && permBefore === permissionEpoch
      && (tabClosedGen.get(tabId) || 0) === closeGenBefore) {
      rememberTabUrl(tabId, url);
    }
  }).catch(() => {});
});
chrome.tabs?.onRemoved?.addListener?.(tabId => {
  if (Number.isInteger(tabId)) {
    const nextGen = (tabClosedGen.get(tabId) || 0) + 1;
    tabClosedGen.delete(tabId);
    tabClosedGen.set(tabId, nextGen);
    if (tabClosedGen.size > MAX_TRACKED_TABS * 5) {
      const oldest = tabClosedGen.keys().next().value;
      tabClosedGen.delete(oldest);
    }
  }
  if (!tabHistoryHydrated && Number.isInteger(tabId)) removedBeforeHydrate.add(tabId);
  if (tabUrlHistory.delete(tabId) && tabHistoryHydrated) persistTabHistory();
  initialize().then(() => {
    if (tabUrlHistory.delete(tabId)) persistTabHistory();
  }).catch(() => {});
});
chrome.permissions?.onAdded?.addListener?.(added => {
  permAddedChain = permAddedChain.catch(() => {}).then(() => handlePermissionsAdded(added)).catch(() => {});
});
chrome.permissions?.onRemoved?.addListener?.(removed => {
  permissionEpoch++;
  const removedOrigins = Array.isArray(removed?.origins) ? removed.origins : [];
  evictRevokedTabHistory(removedOrigins, null);
  initialize()
    .then(() => syncContentScriptRegistration())
    .then(remainingMatches => {
      evictRevokedTabHistory(removedOrigins, remainingMatches);
      return persistTabHistory();
    })
    .then(() => notifyContent())
    .catch(() => {});
});
chrome.runtime.onInstalled.addListener(() => {
  initialize().then(() => syncContentScriptRegistration()).catch(() => {});
});
chrome.runtime.onStartup.addListener(() => {
  initialize().then(() => syncContentScriptRegistration()).catch(() => {});
});
chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm.name === ALARM_NAME) initialize().then(() => collector.flush()).catch(() => {});
});
initialize().catch(() => {});
