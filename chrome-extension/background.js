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
const MAX_TAB_URL_HISTORY = 5;
const MAX_TRACKED_TABS = 100;
const NOTIFY_TAB_TIMEOUT_MS = 1500;
const tabUrlHistory = new Map();
const removedBeforeHydrate = new Set();
let tabHistoryHydrated = false;
let tabHistoryWriteChain = Promise.resolve();
let collectionEnabled = false;
let blockedDomainSet = [];
let settingsEpoch = 0;
let ready;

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
    const settings = await collector.settings();
    if (epoch === settingsEpoch) {
      syncCollectionEnabled(settings.enabled, settings.blockedDomains);
    }
    const isEnabled = settings.enabled && (epoch === settingsEpoch || collectionEnabled);
    if (!tabClosed && tab.url && isEnabled && epoch === settingsEpoch) rememberTabUrl(sender.tab.id, tab.url);
    if (message.type === 'RECORD_VISIT' || message.type === 'RECORD_FEED') {
      let payloadUrl;
      try {
        payloadUrl = IDMCollector.normalizeUrl(message.payload?.url);
      } catch {
        return { ok: false, reason: 'invalid_url' };
      }
      if (!isEnabled) return { ok: false, reason: 'disabled' };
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
    const allowed = IDMCollector.allowedUrl(currentUrl, settings);
    const feedMode = Boolean(isEnabled && !allowed && IDMCollector.isFeedTrackingAllowed(currentUrl, settings));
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
chrome.tabs?.onUpdated?.addListener?.((tabId, changeInfo, tab) => {
  if (!tab || tab.incognito || typeof changeInfo?.url !== 'string' || !/^https?:\/\//i.test(changeInfo.url)) return;
  const url = changeInfo.url;
  if (collectionEnabled && tabHistoryHydrated) {
    rememberTabUrl(tabId, url);
    return;
  }
  const epochBefore = settingsEpoch;
  initialize().then(() => {
    if (epochBefore === settingsEpoch && collectionEnabled && !tab.incognito) {
      rememberTabUrl(tabId, url);
    }
  }).catch(() => {});
});
chrome.tabs?.onRemoved?.addListener?.(tabId => {
  if (!tabHistoryHydrated && Number.isInteger(tabId)) removedBeforeHydrate.add(tabId);
  if (tabUrlHistory.delete(tabId) && tabHistoryHydrated) persistTabHistory();
  initialize().then(() => {
    if (tabUrlHistory.delete(tabId)) persistTabHistory();
  }).catch(() => {});
});
chrome.runtime.onInstalled.addListener(() => { initialize().catch(() => {}); });
chrome.runtime.onStartup.addListener(() => { initialize().catch(() => {}); });
chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm.name === ALARM_NAME) initialize().then(() => collector.flush()).catch(() => {});
});
initialize().catch(() => {});
