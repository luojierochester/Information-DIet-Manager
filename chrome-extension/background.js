/* Manifest V3 worker: persist state before acknowledging any queue mutation. */
importScripts('collector-core.js');

const collector = IDMCollector.createCollector({
  storage: chrome.storage.local,
  sessionStorage: chrome.storage.session,
  fetchImpl: fetch,
  version: chrome.runtime.getManifest().version,
});
const ALARM_NAME = 'idm_flush_alarm';
const MAX_TAB_URL_HISTORY = 5;
const MAX_TRACKED_TABS = 200;
const tabUrlHistory = new Map();
let collectionEnabled = false;
let ready;

function syncCollectionEnabled(enabled) {
  collectionEnabled = Boolean(enabled);
  if (!collectionEnabled) tabUrlHistory.clear();
}

function rememberTabUrl(tabId, rawUrl) {
  if (!collectionEnabled || !Number.isInteger(tabId) || !rawUrl) return;
  let norm;
  try {
    norm = IDMCollector.normalizeUrl(rawUrl);
  } catch {
    return;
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

function isAllowedTabUrl(tabId, currentTabUrl, normalizedPayloadUrl) {
  if (currentTabUrl) {
    try {
      if (IDMCollector.normalizeUrl(currentTabUrl) === normalizedPayloadUrl) return true;
    } catch { /* non-HTTP tab URL such as about:blank */ }
  }
  const list = tabUrlHistory.get(tabId);
  return Boolean(list && list.includes(normalizedPayloadUrl));
}

async function ensureAlarm() {
  const settings = await collector.settings();
  syncCollectionEnabled(settings.enabled);
  const period = Number.isInteger(settings.flushIntervalMinutes) && settings.flushIntervalMinutes >= 1
    ? Math.min(30, settings.flushIntervalMinutes) : 1;
  const alarm = await chrome.alarms.get(ALARM_NAME);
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
  return sender.id === chrome.runtime.id && sender.tab && !sender.tab.incognito
    && sender.frameId === 0 && /^https?:\/\//.test(sender.url || '');
}
async function notifyContent() {
  const tabs = await chrome.tabs.query({ url: ['http://*/*', 'https://*/*'] });
  await Promise.allSettled(tabs.map(tab => chrome.tabs.sendMessage(tab.id, { type: 'COLLECTION_SETTINGS_CHANGED' })));
}
async function handleMessage(message, sender) {
  if (!message || typeof message.type !== 'string') return { ok: false, reason: 'invalid_message' };
  const contentMessage = ['CAN_COLLECT', 'INGEST_ITEM', 'RECORD_VISIT', 'RECORD_FEED', 'CHECK_AMBIENT_NUDGE', 'SNOOZE_AMBIENT_NUDGE'].includes(message.type);
  if (contentMessage ? !isContent(sender) : !isPopup(sender)) return { ok: false, reason: 'unauthorized' };
  await initialize();
  if (contentMessage) {
    // sender.url can remain the original document URL after history.pushState.
    // Query the browser's current top-level tab URL and re-verify incognito state.
    const tab = await chrome.tabs.get(sender.tab.id);
    if (!tab || tab.incognito) return { ok: false, reason: 'filtered' };
    const settings = await collector.settings();
    syncCollectionEnabled(settings.enabled);
    if (tab.url && settings.enabled) rememberTabUrl(sender.tab.id, tab.url);
    if (message.type === 'RECORD_VISIT' || message.type === 'RECORD_FEED') {
      let payloadUrl;
      try {
        payloadUrl = IDMCollector.normalizeUrl(message.payload?.url);
      } catch {
        return { ok: false, reason: 'invalid_url' };
      }
      if (!settings.enabled) return { ok: false, reason: 'disabled' };
      if (!isAllowedTabUrl(sender.tab.id, tab.url, payloadUrl)) {
        return { ok: false, reason: 'invalid_url' };
      }
      if (message.type === 'RECORD_VISIT') {
        return collector.recordVisit({ ...message.payload, url: payloadUrl });
      }
      return collector.recordFeedSession({ ...message.payload, url: payloadUrl });
    }
    if (!tab.url) return { ok: false, reason: 'filtered' };
    if (message.type === 'CHECK_AMBIENT_NUDGE') {
      return collector.evaluateNudge(message.payload);
    }
    if (message.type === 'SNOOZE_AMBIENT_NUDGE') {
      return collector.snoozeNudge(message.payload?.minutes);
    }
    const currentUrl = tab.url;
    const allowed = IDMCollector.allowedUrl(currentUrl, settings);
    const feedMode = Boolean(settings.enabled && !allowed && IDMCollector.isFeedTrackingAllowed(currentUrl, settings));
    if (message.type === 'CAN_COLLECT') return { ok: true, enabled: settings.enabled, allowed, feedMode, minTextLength: settings.minTextLength };
    if (!settings.enabled || !allowed) return { ok: false, reason: settings.enabled ? 'filtered' : 'disabled' };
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
      syncCollectionEnabled(settings.enabled);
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
      const res = await collector.pollPairing();
      if (res.ok && res.status === 'approved') {
        syncCollectionEnabled(res.settings?.enabled);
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
  if (collectionEnabled && tab && !tab.incognito && changeInfo?.url) rememberTabUrl(tabId, changeInfo.url);
});
chrome.tabs?.onRemoved?.addListener?.(tabId => {
  tabUrlHistory.delete(tabId);
});
chrome.runtime.onInstalled.addListener(() => { initialize().catch(() => {}); });
chrome.runtime.onStartup.addListener(() => { initialize().catch(() => {}); });
chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm.name === ALARM_NAME) initialize().then(() => collector.flush()).catch(() => {});
});
initialize().catch(() => {});
