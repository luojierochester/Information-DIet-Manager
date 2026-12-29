# RFC: `v0.6.0` Stage B — Migration to `optional_host_permissions` & Dynamic Content Scripts

- **Status:** Implemented in `v0.6.0` (verified on Playwright Chromium 151.0.7922.34 with zero manifest/runtime/install warnings)
- **Target Version:** `0.6.0` (migrated from `v0.5.0` Stage A static `content_scripts`)
- **Scope:** `chrome-extension/` runtime, CWS & portable packagers, offline inventory generator, unit/E2E verification
- **Founding Principle Alignment:** *"Manage the information you take in every day just like you manage your diet."* Zero install-time overreach; explicit user consent before touching any site; loopback-only transmission; calm, non-punitive wording.

---

## 1. Decision Summary: Stage A (`v0.5.0`, legacy) vs Stage B (`v0.6.0`, implemented)

`v0.5.0` intentionally shipped **Stage A** (legacy static `host_permissions` + static `content_scripts`) alongside bilingual `_locales/{zh_CN,en}/messages.json` and the Apple App Privacy Label opt-in banner so existing headless Playwright E2E checks continued to pass without native-dialog mocking.

**Stage B (`v0.6.0`, implemented)** replaces install-time `"http://*/*"` / `"https://*/*"` host access with runtime `optional_host_permissions` and dynamic `chrome.scripting.registerContentScripts`, granting the user a true two-choice consent moment (**current site only** vs **all websites**) and drastically reducing Chrome Web Store (CWS) install friction and review latency.

| Dimension | Stage A (`v0.5.0`, legacy) | Stage B (`v0.6.0`, implemented) |
|---|---|---|
| Install-time permission warning | *"Read and change all your data on all websites"* | None for non-loopback sites (only loopback companion origins declared upfront) |
| CWS review latency & scrutiny | **Extended / slower** (broad `<all_urls>` / `http(s)://*/*` static host permissions trigger manual Trust & Safety review) | **Shorter / lower friction** (least-privilege `optional_host_permissions` + explicit runtime gesture) |
| Per-site opt-in support | Blocklist-only (`blockedDomains` after global grant) | Native Chrome allowlist (single-origin grant or all-sites grant) **plus** `blockedDomains` & `smartFilter` |
| Headless Playwright E2E | Direct (`extension.e2e.cjs` passes unmodified) | `chrome.permissions.request()` opens a native browser prompt that DOM selectors cannot click; requires either a test-only seam or a manual headed release gate (Section 5.4) |
| `v0.5.0` → `v0.6.0` upgrade path | N/A | Seamless; Chrome does not disable the extension when moving hosts to `optional_host_permissions`, and `onInstalled` re-checks `chrome.permissions.getAll()` |
| Background delivery & SPA tracking | Static `document_idle` injection | `chrome.scripting.registerContentScripts` with `persistAcrossSessions: true` (no persistent SW wake needed) + one-shot `executeScript` for the already-open active tab |
| `activeTab` sufficiency | Not declared | Insufficient alone (ephemeral — expires on navigation/reload); paired with `chrome.permissions.request({ origins: [origin] })` for durable per-site tracking |

---

## 2. Exact `manifest.json` Diff (`v0.5.0` → `v0.6.0`)

Localization (`default_locale`, `__MSG_extName__`, `__MSG_extDescription__`), `incognito: "not_allowed"`, `minimum_chrome_version: "120"`, icons, popup, and loopback-only CSP (`connect-src`) stay unchanged.

```diff
   "manifest_version": 3,
   "default_locale": "zh_CN",
   "name": "__MSG_extName__",
-  "version": "0.5.0",
+  "version": "0.6.0",
   "minimum_chrome_version": "120",
   "incognito": "not_allowed",
   "description": "__MSG_extDescription__",
   "permissions": [
     "storage",
-    "alarms"
+    "alarms",
+    "scripting",
+    "activeTab"
   ],
   "host_permissions": [
-    "http://*/*",
-    "https://*/*"
+    "http://127.0.0.1/*",
+    "http://localhost/*",
+    "http://[::1]/*",
+    "https://127.0.0.1/*",
+    "https://localhost/*",
+    "https://[::1]/*"
   ],
+  "optional_host_permissions": [
+    "http://*/*",
+    "https://*/*"
+  ],
   "content_security_policy": {
     "extension_pages": "script-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; connect-src http://127.0.0.1:* http://localhost:* http://[::1]:* https://127.0.0.1:* https://localhost:* https://[::1]:*;"
   },
   "background": {
     "service_worker": "background.js"
   },
   "action": {
     "default_icon": { ... },
     "default_title": "__MSG_extName__",
     "default_popup": "popup.html"
-  },
-  "content_scripts": [
-    {
-      "matches": ["http://*/*", "https://*/*"],
-      "exclude_matches": [
-        "http://localhost/*",
-        "https://localhost/*",
-        "http://*.localhost/*",
-        "https://*.localhost/*",
-        "http://127.0.0.1/*",
-        "https://127.0.0.1/*",
-        "http://[::1]/*",
-        "https://[::1]/*",
-        "http://0.0.0.0/*",
-        "https://0.0.0.0/*"
-      ],
-      "js": ["readability.js", "content.js"],
-      "run_at": "document_idle"
-    }
-  ]
+  }
 }
```

> **Empirical Chromium verification (`v0.6.0`):** Verified live in Playwright Chromium `151.0.7922.34` that all 6 loopback `host_permissions` patterns — including `"http://[::1]/*"` and `"https://[::1]/*"` — load with zero `manifestErrors`, zero `runtimeErrors`, and zero `installWarnings`, and `chrome.scripting.registerContentScripts` accepts all 10 `excludeMatches` cleanly. Chrome match patterns omit port numbers, so `http://127.0.0.1/*` matches every loopback port (e.g. `:8000`).

---

## 3. Dynamic `chrome.scripting.registerContentScripts` Lifecycle

### 3.1 Loopback Exclusions & Double-Injection Guard

Define a single immutable constant in `background.js` matching `REQUIRED_LOOPBACK_EXCLUDES` in `scripts/build_extension_cws.py`:

```js
const DYNAMIC_SCRIPT_ID = 'idm-collector-content';
const LOOPBACK_EXCLUDES = [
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
];
```

Filter out any loopback origin before registering `matches` (defense-in-depth alongside `excludeMatches` and `collector-core.js` `allowedUrl` / `isFeedTrackingAllowed`, which additionally block `^127\.` and `^::ffff:7f[0-9a-f]{2}:`):

```js
function isLoopbackOriginPattern(pattern) {
  try {
    const parsed = new URL(pattern.replace(/\/\*$/, '/'));
    const host = parsed.hostname.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
    return ['localhost', '0.0.0.0', '::1'].includes(host)
      || host.endsWith('.localhost')
      || /^127\./.test(host)
      || /^::ffff:7f[0-9a-f]{2}:/.test(host);
  } catch {
    return false;
  }
}

function sanitizeGrantedMatches(origins = []) {
  const unique = new Set();
  for (const origin of origins) {
    if (origin === 'http://*/*' || origin === 'https://*/*') {
      unique.add(origin);
      continue;
    }
    if (/^https?:\/\/[^/]+\/\*$/.test(origin) && !isLoopbackOriginPattern(origin)) {
      unique.add(origin);
    }
  }
  return [...unique].sort();
}
```

In `chrome-extension/content.js`, add an idempotent mount guard at the top of the IIFE so an immediate `chrome.scripting.executeScript` after grant never double-mounts observers or shadow capsules on a tab where the registered script also ran:

```js
if (globalThis.__idmCollectorMounted) return;
globalThis.__idmCollectorMounted = true;
```

Clear `globalThis.__idmCollectorMounted = false` inside the existing teardown path (`chrome.runtime.id` invalidated).

### 3.2 Idempotent Reconciliation (`syncContentScriptRegistration`)

```js
async function syncContentScriptRegistration() {
  if (!chrome.permissions?.getAll || !chrome.scripting?.registerContentScripts) return [];
  const { origins = [] } = await chrome.permissions.getAll();
  const matches = sanitizeGrantedMatches(origins);
  const existing = await chrome.scripting.getRegisteredContentScripts({ ids: [DYNAMIC_SCRIPT_ID] });

  if (matches.length === 0) {
    if (existing.length > 0) {
      await chrome.scripting.unregisterContentScripts({ ids: [DYNAMIC_SCRIPT_ID] });
    }
    return [];
  }

  const spec = {
    id: DYNAMIC_SCRIPT_ID,
    matches,
    excludeMatches: LOOPBACK_EXCLUDES,
    js: ['readability.js', 'content.js'],
    runAt: 'document_idle',
    allFrames: false,
    persistAcrossSessions: true,
  };

  if (existing.length > 0) {
    await chrome.scripting.updateContentScripts([spec]);
  } else {
    await chrome.scripting.registerContentScripts([spec]);
  }
  return matches;
}
```

Key design invariants:
- `js` order stays strictly `['readability.js', 'content.js']` (`allFrames: false`, matching `isContent()` requiring `sender.frameId === 0`).
- `persistAcrossSessions: true` survives service-worker termination and browser restarts without a background keep-alive.
- Serialize `syncContentScriptRegistration()` via a promise chain to avoid races if `onAdded` and `onInstalled` fire back-to-back.

### 3.3 Event Hook Wiring (`background.js`)

| Hook | Responsibility |
|---|---|
| `chrome.runtime.onInstalled` (`install` & `update`) | Call `initialize()` and `syncContentScriptRegistration()` so dynamic registrations survive extension upgrades (`v0.5.0` → `v0.6.0` and future `0.6.x`). |
| `chrome.runtime.onStartup` | Defensive reconciliation via `syncContentScriptRegistration()`. |
| `chrome.permissions.onAdded` | Re-run `syncContentScriptRegistration()` and notify open tabs if collection is already enabled. |
| `chrome.permissions.onRemoved` | Re-run `syncContentScriptRegistration()`, evict any `tabUrlHistory` entries whose origin matches `removed.origins` (preventing stale post-revocation `RECORD_VISIT` / `RECORD_FEED` acceptance), and call `notifyContent()`. |
| Popup `REQUEST_INJECT_ACTIVE_TAB` (or `SYNC_PERMISSIONS`) | After `chrome.permissions.request()` resolves `true` inside the popup user gesture, wait for `syncContentScriptRegistration()`, then optionally call `chrome.scripting.executeScript({ target: { tabId, allFrames: false }, files: ['readability.js', 'content.js'] })` once if the active tab is a non-loopback HTTP(S) page so the user sees instant capture without reloading. |

> **Critical MV3 constraint:** `chrome.permissions.request()` **must** be invoked synchronously inside a user-gesture handler in `popup.js` — never delegated to `background.js` over `sendMessage`, or Chromium rejects it with `"This function must be called during a user gesture"`. Also note `chrome.tabs.query` in `notifyContent()` remains safe without `tabs` permission once an origin is granted (and ignores ungranted tabs cleanly).

---

## 4. First-Run Opt-In Banner — Two-Button UX

Keep the existing compact Apple App Privacy Label style `#optInBanner` in `popup.html` (maintaining collapsed resting height `<= 540px` and the `privacy.html` link). Replace the passive notice footer with a calm, non-coercive two-button authorization row:

1. **Primary (gentle, least-privilege default): `仅授权当前站点`**
   - Enabled only when the active tab is a non-loopback `http:` or `https:` page without existing host permission.
   - Calls `chrome.permissions.request({ origins: [currentOriginPattern] })` (e.g. `https://example.com/*`).
   - On approval: persists `enabled: true` only if the user explicitly clicked the grant action (or keeps a clear confirmation state), triggers `SYNC_PERMISSIONS`, and runs one-shot `executeScript` on the active tab.
   - Hidden or disabled cleanly on `chrome://`, `edge://`, `about:`, new-tab, and loopback pages with a short helper note (*"先打开想记录的文章页，或点击右侧授权所有网页"*).
2. **Secondary (full reading companion): `授权所有网页`**
   - Calls `chrome.permissions.request({ origins: ['http://*/*', 'https://*/*'] })`.
   - Surfaces Chrome's standard runtime host-permission prompt **only when clicked**, never at install time.
   - On approval: runs `SYNC_PERMISSIONS` + optional `enabled: true`, hides `#optInBanner`, and updates `#activeSiteCard`.

### 4.1 Denial, Partial Grants, and Revocation UX

- **User clicks Cancel:** Stay disabled, show calm inline copy in `#result` (*"未授予站点访问权限，当前不会读取任何网页。可随时在弹窗中重试。"*), zero nag modals.
- **Collection ON with zero granted sites:** Clicking `#toggleBtn` (`开启`) while `grantedOrigins.length === 0` must **not** silently show *"正常收录"*; instead keep `#optInBanner` visible and highlight the two grant buttons so truth in UI state is preserved.
- **Active site card (`#activeSiteCard`):** Add a fourth truthful badge state when `enabled === true` and `activeTabInfo` lacks host permission:
  - Badge: `尚未授权此站` (`is-muted`)
  - Action button: `授权此站` (calls `chrome.permissions.request({ origins: [origin] })` directly from click gesture)
  - When already granted per-site (not wildcard), show a secondary subtle action or settings link `撤销此站授权` calling `chrome.permissions.remove({ origins: [origin] })` (cannot remove a subset of a granted wildcard `http://*/*` — show `管理站点授权` opening `chrome://extensions/?id=<id>` or hint to use `不记录此站`!).
- **Settings panel:** Add a compact row showing granted scope summary (`尚未授权` / `已授权 N 个站点` / `已授权全部 HTTP(S) 网页`) + `管理 / 撤销授权` action.

---

## 5. Exact Gated Invariants & Test Suites to Update in `v0.6.0`

Every existing security gate that assumes Stage A must be updated in the same commit as the `v0.6.0` manifest flip:

### 5.1 `scripts/build_extension_cws.py` & `scripts/tests/test_build_extension_cws.py`

- `ALLOWED_PERMISSIONS`: update from `{"storage", "alarms"}` to `{"storage", "alarms", "scripting", "activeTab"}`.
- Add `ALLOWED_LOOPBACK_HOST_PERMISSIONS`:
  `{"http://127.0.0.1/*", "http://localhost/*", "http://[::1]/*", "https://127.0.0.1/*", "https://localhost/*", "https://[::1]/*"}` — reject any non-loopback pattern (including `http://*/*`, `https://*/*`, `<all_urls>`) in `manifest.host_permissions`.
- Validate `manifest.optional_host_permissions` is a subset of `{"http://*/*", "https://*/*"}` (forbid `<all_urls>`, `file:///*`, `chrome://*/*`).
- Flip the `content_scripts` invariant: require `manifest.get("content_scripts")` to be **absent or empty** in Stage B.
- Add a static check verifying `background.js` registers `DYNAMIC_SCRIPT_ID` via `chrome.scripting.registerContentScripts` with **all** entries of `REQUIRED_LOOPBACK_EXCLUDES` present in `excludeMatches`, and keeps `js: ['readability.js', 'content.js']`.
- Keep all `_locales/{zh_CN,en}/messages.json` validations (`name <= 75`, `description <= 132`, key parity, strict JSON) and `privacy.html` / CSP / Readability provenance / secret / remote-eval scans intact.
- Update `test_build_extension_cws.py`: replace `test_fails_on_missing_loopback_exclude_matches` with checks against `background.js` + `host_permissions` loopback-only enforcement + `optional_host_permissions` bounds + rejection of static `content_scripts`.

### 5.2 `scripts/generate_dependency_inventory.py` & `scripts/tests/test_dependency_inventory.py`

Currently lines 321–324 of `generate_dependency_inventory.py` hard-require static `manifest.content_scripts`:

```python
scripts = extension.get("content_scripts")
_require(isinstance(scripts, list) and all(isinstance(entry, dict) and isinstance(entry.get("js"), list)
         and all(isinstance(js, str) for js in entry["js"]) for entry in scripts), "Invalid extension content_scripts")
_require(any("readability.js" in entry["js"] for entry in scripts), "Vendored readability.js is not referenced by manifest")
```

Update for Stage B:
1. Add `"chrome-extension/background.js"` to `INPUT_PATHS` (increasing fixed inventory input count from `14` to `15`).
2. When `content_scripts` is absent (Stage B), verify `readability.js` is referenced in `background.js` inside `registerContentScripts` / `executeScript` string literals (and fail if neither manifest nor `background.js` references it).
3. Update `scripts/tests/test_dependency_inventory.py`:
   - Add `chrome-extension/background.js` to `setUp()`.
   - Update `self.assertEqual(len(first["inputs"]), 14)` → `15`.
   - Update `test_vendor_reference_and_header_change_do_not_invent_provenance` to cover the dynamic `background.js` reference and missing-reference failure.
   - Update `vendored_files[0]["referenced_by"]` documentation if it switches from `chrome-extension/manifest.json` to `chrome-extension/background.js` (note: bump `GENERATOR_VERSION` accordingly!).

### 5.3 `chrome-extension/tests/boundaries.test.cjs`

- Add `chrome.permissions` (`getAll`, `contains`, `onAdded`, `onRemoved`) and `chrome.scripting` (`getRegisteredContentScripts`, `registerContentScripts`, `updateContentScripts`, `unregisterContentScripts`, `executeScript`) fakes to the `worker()` harness.
- Add boundary tests for:
  1. `sanitizeGrantedMatches` dropping loopback origins (`http://127.0.0.1/*`, `http://localhost/*`, `http://[::1]/*`, `http://0.0.0.0/*`, `http://sub.localhost/*`).
  2. `onInstalled` (`install` and `update`) re-registering surviving granted origins with `persistAcrossSessions: true`, `allFrames: false`, and full `LOOPBACK_EXCLUDES`.
  3. `permissions.onRemoved` shrinking/unregistering the script AND evicting revoked-origin URLs from `tabUrlHistory` so stale `RECORD_VISIT` / `RECORD_FEED` payloads return `invalid_url`.
  4. `executeScript` never firing for loopback, `incognito`, or ungranted origins.
  5. Double-injection guard in `content.js` (`__idmCollectorMounted`) ensuring observers/timers register once.

### 5.4 `chrome-extension/tests/extension.e2e.cjs`

**Playwright constraint:** Real `chrome.permissions.request()` invokes a native Chromium permission bubble outside the DOM; Playwright cannot click it in `headless: true` (and `extension.e2e.cjs` currently relies on static `content_scripts`).

Recommended Stage B E2E split (never ship test bypasses in CWS artifacts):
- **Automated CI (`extension.e2e.cjs`):** Run against a **temporary unpacked copy** created inside `os.tmpdir()` where `manifest.json` is strictly left unchanged for packaging tests, OR drive `chrome.permissions` verification via Node/unit tests plus real loopback pairing/popup checks in Playwright while tracking full host-grant E2E as a **headed manual release gate** (Section 6). Do **not** add any hidden URL param, `window.__testGrant`, or `--unsafe` hook to `chrome-extension/` source files.
- **Note:** Re-confirm in `PRIVACY.md`, `privacy.html`, and `STORE_LISTING.md` that Stage B disclosures match the shipped manifest (`storage`, `alarms`, `scripting`, `activeTab`, loopback `host_permissions`, `optional_host_permissions`).

---

## 6. Manual Headed Verification Checklist (`v0.6.0`, Windows + Chrome 120+)

Use a clean temporary Chrome profile (`chrome.exe --user-data-dir=<temp>`) and synthetic backend DB (`IDM_DB_PATH=<temp>`):

1. **Zero install-time website warning:** Load unpacked `chrome-extension/` (or the built CWS zip) in `chrome://extensions/`. Confirm zero manifest/CSP errors, zero bracketed-IPv6 pattern warnings, and `incognito` disabled (`not_allowed`).
2. **Default-off & compact popup:** Open popup before granting anything. Verify collapsed resting height `<= 540px`, `#optInBanner` displays both `仅授权当前站点` and `授权所有网页`, and zero network/DOM requests occur.
3. **Loopback pairing without broad host grant:** Expand settings and click `一键握手配对本机工作台` against `http://127.0.0.1:8000` (and repeat on `localhost` / `[::1]` if enabled). Confirm pairing succeeds **before** granting any external site.
4. **Single-site grant (`仅授权当前站点`):** Visit a synthetic non-loopback article page. Click `仅授权当前站点` → approve Chrome's single-origin prompt. Confirm:
   - The already-open tab captures immediately (no reload required).
   - Another ungranted domain is **not** injected (`activeSiteCard` shows `尚未授权此站`).
   - Navigating within the granted site (including SPA `history.pushState`) continues capturing automatically.
5. **All-sites grant (`授权所有网页`):** Click `授权所有网页` → approve prompt. Confirm Chrome reports access on all HTTP/HTTPS sites and dynamic `idm-collector-content` covers `http://*/*` + `https://*/*` with all 10 `excludeMatches`.
6. **Loopback & sensitive skips:** Visit `http://127.0.0.1:<port>/`, a page with `<input type="password">`, and an open Shadow-DOM OTP page. Confirm zero items enqueued and `activeSiteCard` shows `天然隔离` on loopback.
7. **Portal feed dual-ledger mode:** Visit `zhihu.com/hot` (or host-mapped fixture). Confirm popup badge shows `瀑布流仅计节律` and `/collect/feed` records origin-only telemetry while `/items` stays unchanged.
8. **Persistence across SW sleep, reload, and browser restart:** Let the service worker terminate, trigger an extension reload in `chrome://extensions/` (`onInstalled({ reason: 'update' })`), and fully restart Chrome. Confirm granted origins stay registered and capture resumes without re-prompting.
9. **Revocation cleanup:** Remove one granted site (or switch Site Access to "On click") in `chrome://extensions/`. Confirm `idm-collector-content` updates/unregisters immediately, popup updates to `尚未授权此站`, and closing/hiding that tab does not send stale `RECORD_VISIT` / `RECORD_FEED` payloads.
10. **Clean packaging parity:** Run `scripts/build_extension_cws.py --normalize-readability-lf --normalize-text-lf` twice and verify identical SHA-256 checksums, plus `build_portable_windows.py --layout-only`.

---

## 7. Implementation Status (`v0.6.0`)

- **Stage B (`v0.6.0`) is now implemented and gated** across `chrome-extension/` (`manifest.json`, `package.json`, `package-lock.json`, `background.js`, `content.js`, `popup.html`, `popup.css`, `popup.js`, `_locales/{zh_CN,en}/messages.json`, `PRIVACY.md`, `privacy.html`, `STORE_LISTING.md`), `scripts/build_extension_cws.py`, `scripts/generate_dependency_inventory.py`, unit boundary tests (`chrome-extension/tests/boundaries.test.cjs`), and 2-phase Playwright Chromium E2E (`chrome-extension/tests/extension.e2e.cjs`: Phase A tests unmodified `chrome-extension/` for zero-grant isolation + loopback PKCE pairing; Phase B tests a temp `os.tmpdir()` copy with synthetic test origins pre-granted in `host_permissions` while keeping `content_scripts` absent so dynamic `chrome.scripting.registerContentScripts` runs live).
- Complete the manual headed native-dialog confirmation steps in Section 6 (clicking Chrome's native runtime permission prompt for single-site and all-sites grants) prior to Chrome Web Store upload.
