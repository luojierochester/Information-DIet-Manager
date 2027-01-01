# Privacy Policy — Information Diet Manager · 随身信息饮食表

**Last updated / 更新日期:** 2026-12-29  
**Extension version / 扩展版本:** 0.6.0

> **Publisher action required / 发布前须知：** Before submitting to the Chrome Web Store, the repository owner must host this policy at a publicly reachable **HTTPS URL** and enter that URL in the Chrome Web Store Developer Dashboard. Inside the extension popup, `#privacyLink` opens the bundled local formatted page [`privacy.html`](privacy.html). The owner must also confirm and add a top-level repository `LICENSE` file for first-party code.

---

## English

### 1. Local-Only Architecture & On-Demand Site Consent
Information Diet Manager is an open-source, local-first browser companion for managing everyday reading nutrition and digestion rhythm.

- **Disabled by default with zero install-time website access.** After installation, the extension declares only local loopback `host_permissions` (`http://127.0.0.1/*`, `http://localhost/*`, `http://[::1]/*`, `https://127.0.0.1/*`, `https://localhost/*`, `https://[::1]/*`) for companion pairing and sync. External websites (`http://*/*`, `https://*/*`) are declared solely in `optional_host_permissions` and are never read until you click **仅授权当前站点** (current site only) or **授权所有网页** (all websites) inside the popup and approve Chrome's native permission prompt.
- **Minimal MV3 permissions (`storage`, `alarms`, `scripting`, `activeTab`).** Static `content_scripts` are not used. Once you grant one or more non-loopback origins, `background.js` registers a single dynamic script (`idm-collector-content`, `persistAcrossSessions: true`, `allFrames: false`, `js: ['readability.js', 'content.js']`) via `chrome.scripting.registerContentScripts` with all 10 loopback `excludeMatches` enforced, and optionally performs a one-shot `chrome.scripting.executeScript` on your newly granted active tab so capture begins without reloading. `activeTab` is used solely so the popup can identify the current tab's hostname when you click the toolbar icon.
- **Loopback-only transmission (6 endpoints total).** Collected records, telemetry, pulse checks, and pairing handshakes are sent **only** to the local loopback endpoint you configure (`http://127.0.0.1:<port>`, `http://localhost:<port>`, or `http://[::1]:<port>`, or their **HTTPS loopback** equivalents). The extension's Content Security Policy (`connect-src`) enforces loopback-only network connections.
- **Loopback HTTP plaintext nuance.** By default the companion workbench runs over `http://127.0.0.1:<port>`. That traffic is strictly confined to the operating system loopback interface and never leaves your device or traverses a public network. HTTPS loopback (`https://127.0.0.1:*`, `https://localhost:*`, `https://[::1]:*`) is also supported by both the CSP and the endpoint validator.
- **No cloud servers, no telemetry, no ads.** The extension does not transmit browsing data to the developer, any cloud backend, analytics service, ad network, or data broker.

### 2. All 6 Loopback Endpoints & Data Processed When Enabled
Only after you grant website access and turn collection **ON** in the popup, and only for granted regular `http://` or `https://` tabs not excluded by your rules or loopback guards, the extension interacts with exactly these 6 loopback endpoints:

1. **`POST /collect`** — Sanitized page items: normalized URL (hash, username/password, and known secret/auth/email query parameters stripped), page title (max 300 chars), extracted article excerpt or media title/creator/host/synopsis (max 1,000 chars), language, inferred channel (`edu`/`ent`/`soc`/`news`/`web`), author (if present), up to **4** distilled topic tags extracted by the content script (**up to 10** accepted during queue normalization, max 40 chars each), timestamp, and extension version (`meta.pluginVersion`).
2. **`POST /collect/visit`** — Reading digestion telemetry: normalized page URL (verified against current host permission plus the active tab URL or session-backed `tabUrlHistory` LRU — `idm_tab_url_history_v1`, max 100 tabs, last 5 normalized URLs per tab — to support post-navigation `pagehide` and tab-close flushes while blocking spoofing), visit timestamp, cumulative visible foreground dwell time (`active_dwell_ms`), and maximum scroll depth percentage (`max_scroll_pct`).
3. **`POST /collect/feed`** — Portal feed rhythm telemetry: **origin-only** URL (e.g., `https://www.zhihu.com/` — no path or query string; source URL also verified against current host permission and `tabUrlHistory` LRU), channel, session start timestamp, foreground dwell time, and vertical scroll burst count. **No feed DOM text or posts are scraped.**
4. **`GET /diet/pulse`** — Read-only fetch (Bearer auth) of the user's current local diet mode and digestion-rhythm thresholds (`restricted_channels` kept empty `[]` for legacy schema compatibility) from the companion workbench to power optional closed Shadow-DOM ambient rhythm nudges.
5. **`POST /pair/request`** — Initiates a local PKCE S256 handshake sending `client_name` (`IDM Chrome Extension`) and SHA-256 `code_challenge`, receiving a short-lived `request_id` and human-readable `verification_code` (works over loopback `host_permissions` before any external website is granted).
6. **`POST /pair/claim`** — Polls/claims approval using `request_id` and `code_verifier` to receive the write-only `collector_token` stored in `TRUSTED_CONTEXTS`-restricted `chrome.storage.local`.

Local storage is split across two `TRUSTED_CONTEXTS`-restricted areas (page scripts cannot read either):
- **`chrome.storage.local` (persistent, `TRUSTED_CONTEXTS`):** Stores `idm_state_v1` — explicit opt-in (`enabled`), sync/filter configuration, pending article `queue`, counters/stats, and the write-only `collector_token` (`apiToken`, sent strictly in the `Authorization: Bearer` header to your loopback service). Legacy keys (`idm_queue`, `idm_settings`, `idm_stats`) are migrated and removed.
- **`chrome.storage.session` (ephemeral, `TRUSTED_CONTEXTS`):** Stores `idm_session_state_v1` (nudge snooze deadline `snoozedUntil`, up to 30 `recentVisits` timestamp/dwell entries with no URLs in a 10-minute window, `cachedPulse`, and bounded retry queues `visitQueue`/`feedQueue` up to 100 entries each), `idm_pending_pairing_v1` (temporary PKCE S256 handshake state: `requestId`, `codeVerifier`, `verificationCode`, `baseUrl`, `collectHref`, `expiresAt`), `idm_pending_grant_intent_v1` (short-lived 60-second site-grant intent: target `origins`, optional active `tabId`, `enableIfPaused` flag, and `expiresAt`, used so `chrome.permissions.onAdded` completes activation and active-tab injection even if Chrome's native permission dialog closes the toolbar popup), and `idm_tab_url_history_v1` (session-persisted `tabUrlHistory` LRU tracking at most **100** tabs and the last **5** normalized URLs per tab solely to validate post-navigation `pagehide` telemetry across MV3 service worker sleep cycles). All session keys clear automatically on browser restart; `recentVisits` expires after 10 minutes; `idm_pending_pairing_v1` clears on completion, rejection, expiry, or endpoint/token change; `idm_pending_grant_intent_v1` clears immediately on 60-second expiry, consumption in `chrome.permissions.onAdded`, or `SYNC_PERMISSIONS`; `idm_tab_url_history_v1` clears immediately on pause, per tab on close, and per origin upon host permission revocation (`chrome.permissions.onRemoved`).

### 3. Loopback & Private-Network Exclusion & Data Never Collected
- **Layered loopback & intranet blocking (dynamic `excludeMatches` + origin sanitizer + JS CIDR/mDNS guard):** Dynamic content script registration (`idm-collector-content`) enforces all 10 loopback `excludeMatches` (`localhost`, `*.localhost`, `127.0.0.1`, `[::1]`, and `0.0.0.0` over HTTP/HTTPS) and filters loopback/intranet patterns out of `matches` before registering or calling `executeScript`. In addition, JavaScript URL guards (`allowedUrl`, `isFeedTrackingAllowed`, `isBlockedHost`) block `[::]` (`::`), IPv4 loopback (`^127\.`), IPv4-mapped IPv6 loopback/unspecified (`^::ffff:7f[0-9a-f]{2}:`, `^::ffff:0:`), RFC1918 private LAN IPs (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), link-local (`169.254.0.0/16`, `fe80::/10`), ULA (`fc00::/7`), CGNAT (`100.64.0.0/10`), and local mDNS/intranet hostnames (`*.local`, `*.internal`, `*.lan`).
- Any website for which you have not explicitly granted `optional_host_permissions`.
- Incognito / private windows (`"incognito": "not_allowed"`).
- Browser internal pages (`chrome://`, `edge://`, `about:`, extension pages).
- Pages containing password inputs or sensitive autocomplete fields (`current-password`, `new-password`, `one-time-code`, `cc-number`, `cc-csc`, `cc-exp`), checked via an iterative stack walk including open and closed Shadow DOM trees (`chrome.dom.openOrClosedShadowRoot`; safety cap: 25,000 elements / depth 12, **failing closed** — skipping collection — if capped).
- Form fields, `<textarea>`, `<input>`, `<select>`, `contenteditable`, `[role="textbox"]`, `<script>`, `<style>`, and `<noscript>` contents (removed prior to extraction).
- User-blocked domains (`blockedDomains`). When Smart Filter (`smartFilter`) is **ON** (default), search result pages and login/checkout/payment utility paths are skipped, and bare portal homepages enter origin-only `/collect/feed` rhythm mode. When `smartFilter` is **OFF**, `/collect/feed` rhythm tracking is disabled and portal homepages (plus search/utility pages) fall back to standard `/collect` page extraction — still subject to host permissions, loopback exclusions, `blockedDomains`, incognito blocking, password/sensitive-input checks, and `minTextLength`.
- Cookies, browsing history via the `history` API, bookmarks, downloads, clipboard, or cross-site tracking identifiers.

### 4. Chrome Web Store Limited Use Compliance
The use of information received from Google APIs or browser APIs by this extension adheres to the **Chrome Web Store User Data Policy**, including the **Limited Use requirements**:
- User data is used solely to provide the user-facing local information diet tracking, digestion rhythm, and ambient nudge features requested by the user.
- Data is **never sold**, **never transferred to third parties**, **never used for advertising or creditworthiness**, and **never used to train generalized external AI/ML models**.

### 5. User Controls & Data Deletion
- **Grant or revoke site permissions anytime:** Choose **仅授权当前站点** (single site) or **授权所有网页** (all websites) in the popup, revoke an individual site via **撤销此站授权**, revoke all optional external permissions in Settings, or adjust Site Access in `chrome://extensions/`. On revocation (`chrome.permissions.onRemoved`), the dynamic content script immediately shrinks or unregisters and matching URLs are evicted from `tabUrlHistory` (`idm_tab_url_history_v1`).
- **Pause immediately:** Toggle collection off in the popup at any time. In-flight sync requests are aborted and `tabUrlHistory` (`idm_tab_url_history_v1`) is cleared immediately.
- **Exclude any site:** Click "不记录此站" on the active site card or edit `blockedDomains` in settings.
- **Clear queued data (`CLEAR_QUEUE`):** Click "清空队列" to permanently delete the pending article `queue` in `chrome.storage.local` (`idm_state_v1`, resetting `lastError`) and pending `visitQueue`/`feedQueue` in `chrome.storage.session` (`idm_session_state_v1`). It does **not** clear URL-free `recentVisits` (expires after 10 minutes or browser restart), `snoozedUntil`, `cachedPulse`, `idm_pending_grant_intent_v1` (expires after 60 seconds or clears upon grant consumption), or `tabUrlHistory` (`idm_tab_url_history_v1`, which clears on pause, tab close, permission revocation, or browser restart).
- **Disconnect pairing:** Open Settings and click "断开配对" to remove the stored `collector_token` and clear any pending `idm_pending_pairing_v1` handshake while preserving queued items if desired.
- **Local database deletion:** Stored records inside the companion local app reside on your own computer and can be deleted inside the local workbench or by removing your local database file.

---

## 中文说明

### 1. 纯本地架构与按需网站授权
Information Diet Manager（随身信息饮食表）是一款开源、本地优先的阅读营养与消化节律辅助扩展。

- **默认关闭，安装时不申请外部网页访问权限：** 安装时 `host_permissions` 仅声明本机回环地址（`127.0.0.1`、`localhost`、`[::1]` 的 HTTP/HTTPS）用于与本机工作台配对与同步；外部网页（`http://*/*`、`https://*/*`）仅声明于 `optional_host_permissions`。仅当您在弹窗中主动点击「仅授权当前站点」或「授权所有网页」并确认浏览器原生授权弹窗后，扩展才会读取对应网站。
- **最小化 MV3 权限（`storage`、`alarms`、`scripting`、`activeTab`）：** 不使用静态 `content_scripts`。在您授予至少一个外部站点权限后，`background.js` 通过 `chrome.scripting.registerContentScripts` 动态注册脚本（ID 为 `idm-collector-content`，`persistAcrossSessions: true`、`allFrames: false`、`js: ['readability.js', 'content.js']`）并强制附加全部 10 条回环 `excludeMatches`；新授权当前页时仅执行一次 `chrome.scripting.executeScript` 使其无需刷新即可生效。`activeTab` 仅用于在您点击扩展图标时识别当前标签页域名。
- **仅限本机回环传输（全部 6 个接口）：** 所有数据与配对握手仅发送至您配置的本机回环地址（`127.0.0.1`、`localhost` 或 `[::1]`，亦支持 HTTPS 回环）。扩展 CSP（`connect-src`）从浏览器层面禁止访问任何外部网络域名。
- **本机 HTTP 明文说明：** 默认使用 `http://127.0.0.1:<port>`，流量严格局限于操作系统本地回环接口，不会离开本机或经过公网；同时支持 HTTPS 回环地址。
- **零云端、零埋点、零广告：** 不向开发者、任何云端服务器、统计分析平台、广告网络或数据经纪商传输任何浏览数据。

### 2. 开启后调用的全部 6 个本机接口
1. **`POST /collect`（净菜摘要记录）**：脱敏 URL、标题（≤300 字）、正文摘录或视听节目真实元信息（≤1,000 字）、语言、频道分类、作者、最多提纯 **4** 个主题标签（队列规范化最多接受 **10** 个，单个 ≤40 字）、时间戳及扩展版本号。
2. **`POST /collect/visit`（阅读消化遥测）**：脱敏 URL（经当前站点授权状态及当前标签页或会话级 `tabUrlHistory` LRU — `idm_tab_url_history_v1`，最多 100 个标签页、每标签页最近 5 条规范化 URL — 校验）、访问时间戳、前台可见停留时长与最大滚动深度百分比。
3. **`POST /collect/feed`（瀑布流节律遥测）**：**仅包含站点 Origin**（如 `https://www.zhihu.com/`，不含路径与参数；来源 URL 同样经站点授权状态与 `tabUrlHistory` 校验）、频道、开始时间、前台停留时长及滚动脉冲次数，**绝不抓取信息流正文**。
4. **`GET /diet/pulse`（食谱节律读取）**：只读读取本机工作台当前食谱模式与消化节律阈值（`restricted_channels` 恒为空列表以保持旧版字段兼容），仅用于可选的网页端轻提醒胶囊。
5. **`POST /pair/request`（配对握手发起）**：发送客户端名称与 PKCE SHA-256 `code_challenge`，返回临时 `request_id` 与校验码（依托本机回环权限，在授予任何外部网页权限前即可完成配对）。
6. **`POST /pair/claim`（配对密钥领取）**：携带 `request_id` 与 `code_verifier` 轮询获取只写 `collector_token`，保存至 `TRUSTED_CONTEXTS` 受限的 `chrome.storage.local`。

本地存储分为两个均锁定为 `TRUSTED_CONTEXTS` 的浏览器存储区（网页脚本均无法读取）：
- **`chrome.storage.local`（持久化，`TRUSTED_CONTEXTS`）：** 保存 `idm_state_v1`（显式开启开关 `enabled`、同步与过滤配置、待同步文章队列 `queue`、统计计数及只写 `collector_token` / `apiToken`）。旧键 `idm_queue`、`idm_settings`、`idm_stats` 仅在迁移后删除。
- **`chrome.storage.session`（会话级临时，`TRUSTED_CONTEXTS`）：** 保存 `idm_session_state_v1`（轻提醒静默截止时间 `snoozedUntil`、近 10 分钟最多 30 条不含 URL 的访问记录 `recentVisits`、食谱脉搏缓存 `cachedPulse` 以及上限各 100 条的 `visitQueue` 与 `feedQueue`）、`idm_pending_pairing_v1`（临时 PKCE S256 配对握手状态：`requestId`、`codeVerifier`、`verificationCode`、`baseUrl`、`collectHref`、`expiresAt`）、`idm_pending_grant_intent_v1`（临时网站授权意图状态：目标来源列表、可选当前标签页 ID、自动开启标志与 60 秒过期时间 `expiresAt`，用于在浏览器原生授权框关闭扩展弹窗后由 `chrome.permissions.onAdded` 完成自动开启与当页注入）及 `idm_tab_url_history_v1`（会话级 `tabUrlHistory` LRU，最多追踪 **100** 个标签页、每标签页保留最近 **5** 条规范化 URL，用于跨 MV3 工作线程休眠校验导航切换后的 `pagehide` 遥测）。浏览器重启后自动清空；`recentVisits` 超过 10 分钟过期；`idm_pending_pairing_v1` 在完成、被拒、过期或修改地址/密钥时清除；`idm_pending_grant_intent_v1` 在 60 秒过期、授权完成消费或 `SYNC_PERMISSIONS` 同步时立即清除；`idm_tab_url_history_v1` 在暂停采集时立即清空、关闭标签页时移除对应条目、撤销权限时立即剔除已撤权域名的历史 URL。

### 3. 回环/内网排除与绝不采集的数据
- **动态 `excludeMatches` + 授权过滤 + JS 双重回环与局域网拦截：** 动态注册脚本强制附加全部 10 条回环 `excludeMatches`（`localhost`、`*.localhost`、`127.0.0.1`、`[::1]` 与 `0.0.0.0`），并在注册与 `executeScript` 前过滤回环及内网来源；JS 校验（`isBlockedHost`）额外屏蔽 `[::]`（`::`）、IPv4 回环（`^127\.`）、IPv4 映射 IPv6 回环/未指定地址（`^::ffff:7f[0-9a-f]{2}:`、`^::ffff:0:`）、RFC1918 私有局域网 IP（`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`）、链路本地（`169.254.0.0/16`、`fe80::/10`）、ULA（`fc00::/7`）、CGNAT（`100.64.0.0/10`）及局域网/mDNS 域名（`*.local`、`*.internal`、`*.lan`）。
- 您尚未主动授予 `optional_host_permissions` 的任何外部网站。
- 无痕/隐私窗口及浏览器内部页。
- 含密码输入框或 `current-password` / `new-password` / `one-time-code` / `cc-number` / `cc-csc` / `cc-exp` 敏感字段的页面（迭代遍历开放与封闭 Shadow DOM，上限 25,000 元素 / 深度 12，超限**安全失败关闭**并跳过采集）。
- 表单、输入域、富文本编辑器与脚本/样式标签内容。
- 用户黑名单域名。开启净菜过滤（`smartFilter`，默认开启）时自动跳过搜索结果页与登录/结算/支付路径，纯门户首页进入仅计 Origin 的 `/collect/feed` 节律模式；**关闭 `smartFilter` 时**，停用 `/collect/feed` 节律模式，门户首页、搜索页与工具页会回退为常规 `/collect` 页面提取，但仍受网站授权状态、回环排除、`blockedDomains`、无痕禁止、密码/敏感字段拦截与 `minTextLength` 约束。

### 4. 删除与控制权
- **按需授权与随时撤销：** 可在弹窗选择「仅授权当前站点」或「授权所有网页」，在当前站卡片点击「撤销此站授权」，或在设置中「撤销全部」/ 前往 `chrome://extensions/` 调整站点访问范围。撤销权限后（`chrome.permissions.onRemoved`），动态脚本立即收缩或注销，且 `tabUrlHistory`（`idm_tab_url_history_v1`）中对应域名条目会立即清除。
- **暂停与隔离：** 随时在弹窗暂停采集会中止在途请求并立即清空 `tabUrlHistory`（`idm_tab_url_history_v1`）；点击「不记录此站」将域名加入黑名单。
- **清空队列（`CLEAR_QUEUE`）精确范围：** 永久删除 `chrome.storage.local`（`idm_state_v1`）中的待同步文章队列并重置 `lastError`，同时清空 `chrome.storage.session`（`idm_session_state_v1`）中的 `visitQueue` 与 `feedQueue`；**不清除**不含 URL 的 `recentVisits`（10 分钟或重启浏览器后过期）、`snoozedUntil`、`cachedPulse`、`idm_pending_grant_intent_v1`（60 秒或消费后自动清除）或 `tabUrlHistory`（`idm_tab_url_history_v1`，暂停、关闭标签页、撤销权限或重启浏览器时清空）。
- **断开配对：** 点击「断开配对」清除本地 `collector_token` 及未完成的 `idm_pending_pairing_v1` 握手，可保留待同步队列。
- 本机工作台内的历史数据库完全保存在您的电脑上，可在工作台内随时删除。
