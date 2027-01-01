# Chrome Web Store Listing & Review Readiness Guide

> **Status:** CWS-ready Stage B (`0.6.0`) least-privilege `optional_host_permissions` packaging & engineering hardening. **Not yet published on the Chrome Web Store.**

## Pre-Publish Blockers (Owner Action Required)

1. **Top-level repository `LICENSE`**: This repository does not currently contain a top-level `LICENSE` file for first-party code. The extension bundle ships Mozilla Readability's Apache-2.0 license (`THIRD_PARTY_LICENSES/Readability-Apache-2.0.txt`) and `NOTICE` only. The repository owner must choose and add a top-level `LICENSE` before publishing.
2. **Public HTTPS Privacy Policy URL**: Host `chrome-extension/PRIVACY.md` (or `chrome-extension/privacy.html`) at a publicly reachable `https://` URL and enter it in the Chrome Web Store Developer Dashboard.
3. **Store promotional assets**: All `8` dashboard graphic assets listed in the Asset Checklist below (`store-icon-128.png`, `5 × screenshot-*-1280x800.png`, `promo-small-440x280.png`, `promo-marquee-1400x560.png`) are already generated in `chrome-extension/store-assets/` using synthetic demo content; only Dashboard upload remains pending. Note that `store-assets/store-icon-128.png` (`16px` transparent margin) is uploaded separately on the Dashboard, while `icons/icon-128.png` ships inside the extension zip.
4. **Stage B (`v0.6.0`) completed**: `http://*/*` and `https://*/*` have been migrated to `optional_host_permissions` with dynamic `chrome.scripting.registerContentScripts` and loopback-only install-time `host_permissions` — eliminating the broad install-time *"Read and change all your data on all websites"* warning.

---

## Listing Copy

### English
- **Name:** `Information Diet Manager`
- **Short description (<=132 chars):**
  `Manage daily info like a diet. Opt-in per site or web: sends excerpts, reading rhythm & feed dwell to local loopback only.`
- **Category:** **`Productivity → Tools`** *(alternative: `Lifestyle → Well-being`)*
- **Detailed Description:**
  Manage the information you take in every day just like you manage your diet.

  Information Diet Manager is an open-source, local-first companion extension that pairs with your local Information Diet Manager workbench (`http://127.0.0.1:<port>`). At install time it requests access only to your local loopback workbench — nothing on external websites is read until you choose **Current Site Only** (`仅授权当前站点`) or **All Websites** (`授权所有网页`) in the popup.

  **What it does (only on sites you explicitly authorize):**
  - Distills clean article excerpts, titles, authors, and up to 4 topic tags using Mozilla Readability (stripped of forms, editors, scripts, and sensitive query parameters).
  - Measures genuine digestion rhythm: foreground active reading duration and scroll depth.
  - Uses Dual-Ledger Feed Mode on major portal home/explore feeds: counts dwell time and scroll bursts only (origin-only URL, zero feed DOM text scraped).
  - Surfaces a calm, closed Shadow-DOM rhythm capsule when switching rapidly across shallow pages or spending extended time scrolling portal feeds according to your selected four-mode rhythm recipe (`Balanced`, `Deep`, `Roam`, `Calm`) — never policing or blocking websites by topic.
  - Stays 100% local: CSP restricts `connect-src` to loopback addresses only (`127.0.0.1`, `localhost`, `[::1]`). Incognito windows, password pages (including iterative open and closed Shadow DOM inspection that fails closed), internal pages, and loopback/intranet hosts (dynamic `excludeMatches` + origin sanitizer + `isBlockedHost` CIDR/mDNS guards) are excluded.

  **Privacy by design:** No accounts, no cloud servers, no ads, no analytics, no data resale. Grant per site, revoke any site or all sites, pause, exclude any site in one click, clear pending queues, or disconnect pairing at any time.

### 中文
- **名称：** `Information Diet Manager · 随身信息饮食表`
- **一句话简介（≤132 字）：**
  `像管理日常饮食一样管理每天摄入的信息。按站或全网授权并开启后，仅在本机回环提纯网页净菜摘要、阅读消化节律与瀑布流零嘴时长，零上云。`
- **分类：** `Productivity → Tools`（备选：`Lifestyle → Well-being`）
- **详细介绍：**
  像管理日常饮食一样管理你每天摄入的信息。

  Information Diet Manager（随身信息饮食表）是一款开源、本地优先的浏览器伴侣扩展，需配合本机运行的信息饮食工作台（`http://127.0.0.1:<端口>`）使用。安装时默认关闭且仅声明本机回环连接权限，绝不预先申请所有网站权限；仅在您在弹窗中按需点击「仅授权当前站点」或「授权所有网页」后才会记录对应网页，绝不拦截网页。

  **核心能力（仅在您授权的网站生效）：**
  - 使用 Mozilla Readability 提纯网页标题、正文摘录、作者及最多 4 个主题标签（自动剔除表单、输入框、脚本与敏感查询参数）。
  - 记录真实前台可见停留时长与滚动深度，区分“细嚼慢咽长文”与“短促快刷碎片”。
  - 门户信息流采用双账本节律模式：仅统计站点 Origin 与前台停留/滚动脉冲，绝不抓取信息流正文。
  - 支持与本地工作台同步**四档**信息食谱节律（`均衡` / `深读` / `漫游` / `清淡`，双端短标签统一），也可在弹窗中一键切换本地覆盖档位（另含「跟随」选项）；仅基于真实快刷切换与瀑布流久刷节律轻声提醒，绝不按主题或站点偏见拦截。
  - 纯本机回环通信：CSP 严格限制 `connect-src` 仅允许 `127.0.0.1`、`localhost`、`[::1]`。天然跳过未授权站点、无痕窗口、密码页（含开放与封闭 Shadow DOM 失败关闭检测）、浏览器内部页及全部本机回环与内网网段。

---

## Paste-Ready Chrome Web Store Developer Dashboard Answers

### 1. Single Purpose Statement
> Measure everyday reading nutrition and digestion rhythm solely on web pages explicitly authorized by the user, sending sanitized article excerpts, reading dwell telemetry, and origin-only portal feed rhythm strictly to the user's own local loopback Information Diet Manager workbench.

### 2. Permission Justifications & Remote Code
| Field | Paste-Ready Answer |
|---|---|
| `storage` | Persist the user's opt-in toggle, loopback endpoint, write-only pairing token (`collector_token`), blocked domains, and pending article retry queue in `TRUSTED_CONTEXTS`-restricted `chrome.storage.local`; store ephemeral session state (nudge snooze deadline, recent 10-minute visits, cached diet pulse, pending PKCE pairing state, session-backed `tabUrlHistory` LRU, and bounded visit/feed telemetry retry queues) in `TRUSTED_CONTEXTS`-restricted `chrome.storage.session`. |
| `alarms` | Schedule periodic background flush retries (1–30 min, user-configurable) for queued items when the user's local loopback workbench is temporarily offline. |
| `scripting` | Dynamically register and update a single local content script (`idm-collector-content`, `js: ['readability.js', 'content.js']`, `allFrames: false`, `persistAcrossSessions: true`, with all 10 loopback `excludeMatches`) strictly for the non-loopback HTTP/HTTPS origins explicitly granted by the user via `optional_host_permissions`, and perform a one-shot `executeScript` on the newly granted active tab so capture begins without reloading. Automatically unregisters when permissions are revoked. |
| `activeTab` | Identify the active tab's hostname when the user clicks the extension toolbar icon so the popup can offer least-privilege single-site authorization (`仅授权当前站点`) and show truthful site status without requiring the broad `tabs` permission. |
| `host_permissions` (loopback only: `http(s)://127.0.0.1/*`, `localhost/*`, `[::1]/*`) | Communicate solely with the user's own local loopback Information Diet Manager workbench (6 loopback endpoints including 1-click PKCE pairing before any external website permission is granted). Network egress is additionally restricted by CSP `connect-src` to loopback origins only. |
| `optional_host_permissions` (`http://*/*`, `https://*/*`) | Requested only at runtime inside an explicit user click gesture (`仅授权当前站点` for a single origin, or `授权所有网页` for full reading companion coverage). Zero external website access is requested at install time. Loopback addresses (`localhost`, `*.localhost`, `127.0.0.1`, `[::1]`, `0.0.0.0`) and private LAN/mDNS hosts are always excluded by dynamic `excludeMatches`, origin sanitization, and JS `isBlockedHost` guards. Incognito is disabled (`"incognito": "not_allowed"`). |
| **Are you using remote code?** | **No — I am not using remote code.** All JavaScript (including vendored Mozilla Readability v0.6.0, Apache-2.0) is bundled locally inside the zip, with `script-src 'self'`, zero `eval`, zero `new Function`, zero inline `<script>`, and zero `innerHTML`. |

### 3. Privacy Practices — Data Disclosure Checkboxes
- **Checked (processed strictly on-device / sent ONLY to user's own loopback workbench after site authorization & opt-in):**
  - [x] **Web history** — Normalized page URLs (hash, credentials, and sensitive query params stripped) sent to local `POST /collect` and `POST /collect/visit` (plus origin-only host URLs to `POST /collect/feed`) solely so the user can review their local reading diet log.
  - [x] **User activity** — Active visible foreground dwell time (`active_dwell_ms`), maximum scroll depth percentage (`max_scroll_pct`), and portal feed vertical scroll burst counts (`scroll_bursts`) used to distinguish deep reading from rapid bouncing.
  - [x] **Website content** — Sanitized page title (≤300 chars), extracted article excerpt or media synopsis (≤1,000 chars), language, author, and up to 4 distilled topic tags parsed via Mozilla Readability. Forms, editable inputs, scripts, and password pages are stripped/excluded. Portal feed DOM text is never read.
- **Unchecked (never collected):**
  - [ ] Personally identifiable information *(email/auth query params are stripped; no user accounts)*
  - [ ] Health information
  - [ ] Financial and payment information *(checkout/payment paths skipped by smart filter; `cc-number`/`cc-csc`/`cc-exp` inputs fail closed)*
  - [ ] Authentication information *(password / OTP pages skipped via iterative open & closed Shadow-DOM fail-closed check; cookies never read)*
  - [ ] Personal communications
  - [ ] Location

### 4. Limited Use Certifications
Check all 3 certifications in the CWS Developer Dashboard:
- [x] I do not sell or transfer user data to third parties, outside of the approved use cases.
- [x] I do not use or transfer user data for purposes that are unrelated to my item's single purpose.
- [x] I do not use or transfer user data to determine creditworthiness or for lending purposes.

### 5. Encryption in Transit Note
> Collected payloads are transmitted solely to the user's own local loopback interface (`http://127.0.0.1:<port>`, `http://localhost:<port>`, or `http://[::1]:<port>`) enforced by MV3 CSP `connect-src`. Loopback HTTP traffic never leaves the user's device or traverses any public network. HTTPS loopback equivalents (`https://127.0.0.1:*`, `https://localhost:*`, `https://[::1]:*`) are also supported.

### 6. All 6 Loopback Endpoints (Reviewer Reference)
- `POST /collect` — sanitized article/media excerpt
- `POST /collect/visit` — reading dwell & max scroll depth (tab URL verified against granted host permission + current or bounded last-5 per-tab LRU)
- `POST /collect/feed` — origin-only portal feed dwell & scroll burst count
- `GET /diet/pulse` — read-only local recipe mode & digestion-rhythm thresholds (`restricted_channels: []` kept empty for legacy compatibility) for optional ambient nudges
- `POST /pair/request` — PKCE S256 pairing initiation
- `POST /pair/claim` — PKCE S256 pairing approval claim for write-only `collector_token`

---

## Reviewer Instructions (No Cloud Account Required)

1. Load the packaged `.zip` (from `output/cws/information-diet-manager-0.6.0.zip`). Note that the extension installs with **zero external website host permissions** (loopback-only `host_permissions`), starts **disabled**, and displays the compact consent banner with **仅授权当前站点** and **授权所有网页**.
2. Confirm no network requests or DOM script injections occur on any website before user authorization.
3. Click the extension toolbar icon: verify popup resting height is compact (≤ 540px) with advanced settings collapsed under `过滤与连接设置`. Click `隐私说明 ↗` to inspect the bundled local formatted policy (`privacy.html`).
4. To test end-to-end collection locally without personal data:
   - Start the open-source companion FastAPI backend on `http://127.0.0.1:8000` with a temporary synthetic `IDM_DB_PATH` and freshly generated tokens (or run `npm --prefix chrome-extension run test:e2e` with `IDM_TEST_PYTHON` pointing to the isolated Python venv).
   - Expand `过滤与连接设置` → click `一键握手配对本机工作台` **before** granting any external website permission → confirm loopback PKCE pairing succeeds immediately, token input remains write-only (`已配对（留空保持不变）`), and `断开配对` is available.
   - Visit any non-loopback HTTP/HTTPS article page (no password input), open the popup, and click **仅授权当前站点** (or **授权所有网页**). Approve Chrome's runtime permission prompt and confirm immediate capture (no reload needed) syncing strictly to `http://127.0.0.1:<port>/collect`.
   - Confirm ungranted sites show `尚未授权此站` + `授权此站` and receive zero script injection; confirm revoking a site via `撤销此站授权` or `chrome://extensions/` immediately shrinks/unregisters the dynamic script and clears `tabUrlHistory`.
   - Visit a granted major portal homepage (e.g., `zhihu.com/hot`): confirm the popup badge shows `瀑布流仅计节律` and only origin-level dwell/scroll telemetry posts to `/collect/feed`.
   - Confirm `chrome://extensions` shows zero CSP or manifest errors and incognito mode is disallowed.

---

## Stage B (`v0.6.0`) Implementation Summary
Implemented in `v0.6.0` (see `OPTIONAL_HOST_PERMISSIONS_MIGRATION.md`):
1. Moved `http://*/*` and `https://*/*` from `host_permissions` to `optional_host_permissions`, keeping strictly loopback origins (`127.0.0.1`, `localhost`, `[::1]` HTTP/HTTPS) in `host_permissions`.
2. Removed static `content_scripts` and added serialized dynamic registration (`chrome.scripting.registerContentScripts`, ID `idm-collector-content`, `persistAcrossSessions: true`, `allFrames: false`, all 10 loopback `excludeMatches`, plus one-shot `executeScript` for newly granted active tabs and `permissions.onRemoved` revocation cleanup).
3. Added the two-button least-privilege consent banner (`仅授权当前站点` / `授权所有网页`), truthful `尚未授权此站` site card state with `授权此站` / `撤销此站授权`, and Settings granted-scope summary + revoke controls.

---

## Store Asset Checklist & Exact Specs

- [x] `icons/icon-16.png` (16×16 PNG, bundled in zip, verified by packager)
- [x] `icons/icon-32.png` (32×32 PNG, bundled in zip, verified by packager)
- [x] `icons/icon-48.png` (48×48 PNG, bundled in zip, verified by packager)
- [x] `icons/icon-128.png` (128×128 PNG, bundled in zip, verified by packager; current asset uses `6px` margin for crisp toolbar display)
- [x] `privacy.html` (bundled formatted local Apple App Privacy Label policy linked from `#privacyLink`)
- [x] Dashboard store icon: `store-assets/store-icon-128.png` (`128×128` PNG with **`16px` transparent margin** around a `96×96` canvas — uploaded separately on the CWS Dashboard)
- [x] Screenshots: **`1280×800`**, **24-bit RGB no-alpha** PNG (5 slides in `store-assets/screenshot-{1..5}-*-1280x800.png`, full-bleed square corners, synthetic demo content only)
- [x] Small promo tile: **`440×280`**, **24-bit RGB no-alpha** PNG/JPEG
- [x] Marquee promo tile (optional): `1400×560`, **24-bit RGB no-alpha** PNG/JPEG
- [ ] Hosted public `https://` Privacy Policy URL (hosting `chrome-extension/PRIVACY.md` or `privacy.html`)
- [ ] Top-level repository `LICENSE` chosen & committed by owner
