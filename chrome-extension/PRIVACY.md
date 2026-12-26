# Privacy Policy — Information Diet Manager · 随身信息饮食表

**Last updated / 更新日期:** 2026-12-26  
**Extension version / 扩展版本:** 0.5.0

> **Publisher action required / 发布前须知：** Before submitting to the Chrome Web Store, the repository owner must host this policy at a publicly reachable **HTTPS URL** and enter that URL in the Chrome Web Store Developer Dashboard. Inside the extension popup, `#privacyLink` opens the bundled local formatted page [`privacy.html`](privacy.html). The owner must also confirm and add a top-level repository `LICENSE` file for first-party code.

---

## English

### 1. Local-Only Architecture & Opt-In Default
Information Diet Manager is an open-source, local-first browser companion for managing everyday reading nutrition and digestion rhythm.

- **Disabled by default.** After installation, collection does not run until you explicitly enable it inside the extension popup.
- **Loopback-only transmission (6 endpoints total).** Collected records, telemetry, pulse checks, and pairing handshakes are sent **only** to the local loopback endpoint you configure (`http://127.0.0.1:<port>`, `http://localhost:<port>`, or `http://[::1]:<port>`, or their **HTTPS loopback** equivalents). The extension's Content Security Policy (`connect-src`) enforces loopback-only network connections.
- **Loopback HTTP plaintext nuance.** By default the companion workbench runs over `http://127.0.0.1:<port>`. That traffic is strictly confined to the operating system loopback interface and never leaves your device or traverses a public network. HTTPS loopback (`https://127.0.0.1:*`, `https://localhost:*`, `https://[::1]:*`) is also supported by both the CSP and the endpoint validator.
- **No cloud servers, no telemetry, no ads.** The extension does not transmit browsing data to the developer, any cloud backend, analytics service, ad network, or data broker.

### 2. All 6 Loopback Endpoints & Data Processed When Enabled
Only after you turn collection **ON** in the popup, and only for regular `http://` or `https://` tabs not excluded by your rules or loopback guards, the extension interacts with exactly these 6 loopback endpoints:

1. **`POST /collect`** — Sanitized page items: normalized URL (hash, username/password, and known secret/auth/email query parameters stripped), page title (max 300 chars), extracted article excerpt or media title/creator/host/synopsis (max 1,000 chars), language, inferred channel (`edu`/`ent`/`soc`/`news`/`web`), author (if present), up to 4 distilled topic tags, timestamp, and extension version (`meta.pluginVersion`).
2. **`POST /collect/visit`** — Reading digestion telemetry: normalized page URL (verified against the active tab URL or bounded last-5 per-tab LRU to support post-navigation `pagehide` flushes while blocking spoofing), visit timestamp, cumulative visible foreground dwell time (`active_dwell_ms`), and maximum scroll depth percentage (`max_scroll_pct`).
3. **`POST /collect/feed`** — Portal feed rhythm telemetry: **origin-only** URL (e.g., `https://www.zhihu.com/` — no path or query string; source URL also verified against current/last-5 tab LRU), channel, session start timestamp, foreground dwell time, and vertical scroll burst count. **No feed DOM text or posts are scraped.**
4. **`GET /diet/pulse`** — Read-only fetch (Bearer auth) of the user's current local diet mode and restricted channel list from the companion workbench to power optional closed Shadow-DOM ambient rhythm nudges.
5. **`POST /pair/request`** — Initiates a local PKCE S256 handshake sending `client_name` (`IDM Chrome Extension`) and SHA-256 `code_challenge`, receiving a short-lived `request_id` and human-readable `verification_code`.
6. **`POST /pair/claim`** — Polls/claims approval using `request_id` and `code_verifier` to receive the write-only `collector_token` stored in `TRUSTED_CONTEXTS`-restricted `chrome.storage.local`.

Local preferences & session state are stored in `chrome.storage.local` and `chrome.storage.session` (both restricted to `TRUSTED_CONTEXTS` so page scripts cannot read them). The `collector_token` is write-only in the popup UI and sent strictly in the `Authorization: Bearer` header to your loopback service. Session-only UI state (nudge snooze deadline, last 30 recent visits in a 10-minute window, cached diet pulse, and bounded retry queues for visit/feed telemetry) lives in `chrome.storage.session`.

### 3. Loopback Exclusion & Data Never Collected
- **Layered loopback blocking (`exclude_matches` + JS CIDR guard):** MV3 static `content_scripts.exclude_matches` prevents script injection on `localhost`, `*.localhost`, `127.0.0.1`, `[::1]`, and `0.0.0.0`. In addition, JavaScript URL guards (`allowedUrl`, `isFeedTrackingAllowed`, `isLoopbackHost`) block the entire IPv4 loopback CIDR (`^127\.`) and IPv4-mapped IPv6 loopback addresses (`^::ffff:7f[0-9a-f]{2}:`).
- Incognito / private windows (`"incognito": "not_allowed"`).
- Browser internal pages (`chrome://`, `edge://`, `about:`, extension pages).
- Pages containing password inputs or sensitive autocomplete fields (`current-password`, `new-password`, `one-time-code`), checked via an iterative stack walk including open Shadow DOM trees (safety cap: 25,000 elements / depth 12, **failing closed** — skipping collection — if capped).
- Form fields, `<textarea>`, `<input>`, `<select>`, `contenteditable`, `[role="textbox"]`, `<script>`, `<style>`, and `<noscript>` contents (removed prior to extraction).
- User-blocked domains (`blockedDomains`) and, when Smart Filter (`smartFilter`) is enabled, search result pages and login/checkout/payment utility paths.
- Cookies, browsing history via the `history` API, bookmarks, downloads, clipboard, or cross-site tracking identifiers.

### 4. Chrome Web Store Limited Use Compliance
The use of information received from Google APIs or browser APIs by this extension adheres to the **Chrome Web Store User Data Policy**, including the **Limited Use requirements**:
- User data is used solely to provide the user-facing local information diet tracking, digestion rhythm, and ambient nudge features requested by the user.
- Data is **never sold**, **never transferred to third parties**, **never used for advertising or creditworthiness**, and **never used to train generalized external AI/ML models**.

### 5. User Controls & Data Deletion
- **Pause immediately:** Toggle collection off in the popup at any time. In-flight sync requests are aborted.
- **Exclude any site:** Click "不记录此站" on the active site card or edit `blockedDomains` in settings.
- **Clear queued data:** Click "清空队列" to permanently delete pending article, visit, and feed telemetry queues from the extension.
- **Disconnect pairing:** Open Settings and click "断开配对" to remove the stored `collector_token` while preserving queued items if desired.
- **Local database deletion:** Stored records inside the companion local app reside on your own computer and can be deleted inside the local workbench or by removing your local database file.

---

## 中文说明

### 1. 纯本地架构与显式开启
Information Diet Manager（随身信息饮食表）是一款开源、本地优先的阅读营养与消化节律辅助扩展。

- **默认关闭：** 安装后不会自动采集，仅在您于弹窗中明确点击「开启」后才会运行。
- **仅限本机回环传输（全部 6 个接口）：** 所有数据与配对握手仅发送至您配置的本机回环地址（`127.0.0.1`、`localhost` 或 `[::1]`，亦支持 HTTPS 回环）。扩展 CSP（`connect-src`）从浏览器层面禁止访问任何外部网络域名。
- **本机 HTTP 明文说明：** 默认使用 `http://127.0.0.1:<port>`，流量严格局限于操作系统本地回环接口，不会离开本机或经过公网；同时支持 HTTPS 回环地址。
- **零云端、零埋点、零广告：** 不向开发者、任何云端服务器、统计分析平台、广告网络或数据经纪商传输任何浏览数据。

### 2. 开启后调用的全部 6 个本机接口
1. **`POST /collect`（净菜摘要记录）**：脱敏 URL、标题（≤300 字）、正文摘录或视听节目真实元信息（≤1,000 字）、语言、频道分类、作者、最多 4 个提纯主题标签、时间戳及扩展版本号。
2. **`POST /collect/visit`（阅读消化遥测）**：脱敏 URL（经当前标签页或最近 5 条标签页 LRU 校验）、访问时间戳、前台可见停留时长与最大滚动深度百分比。
3. **`POST /collect/feed`（瀑布流节律遥测）**：**仅包含站点 Origin**（如 `https://www.zhihu.com/`，不含路径与参数）、频道、开始时间、前台停留时长及滚动脉冲次数，**绝不抓取信息流正文**。
4. **`GET /diet/pulse`（食谱节律读取）**：只读读取本机工作台当前食谱模式与受限频道，仅用于可选的网页端轻提醒胶囊。
5. **`POST /pair/request`（配对握手发起）**：发送客户端名称与 PKCE SHA-256 `code_challenge`，返回临时 `request_id` 与校验码。
6. **`POST /pair/claim`（配对密钥领取）**：携带 `request_id` 与 `code_verifier` 轮询获取只写 `collector_token`，保存至 `TRUSTED_CONTEXTS` 受限存储。

### 3. 回环排除与绝不采集的数据
- **静态 + JS 双重回环拦截：** `exclude_matches` 静态排除 `localhost`、`*.localhost`、`127.0.0.1`、`[::1]` 与 `0.0.0.0`；JS 校验额外屏蔽整个 IPv4 回环网段（`^127\.`）及 IPv4 映射 IPv6 回环（`^::ffff:7f[0-9a-f]{2}:`）。
- 无痕/隐私窗口及浏览器内部页。
- 含密码输入框或 `current-password` / `new-password` / `one-time-code` 字段的页面（迭代遍历开放 Shadow DOM，上限 25,000 元素 / 深度 12，超限**安全失败关闭**并跳过采集）。
- 表单、输入域、富文本编辑器与脚本/样式标签内容。
- 用户黑名单域名；开启净菜过滤时自动跳过搜索结果页与登录/结算/支付路径。

### 4. 删除与控制权
- 随时在弹窗暂停采集、将站点加入不记录名单、清空待同步队列或点击「断开配对」清除本地密钥。
- 本机工作台内的历史数据库完全保存在您的电脑上，可在工作台内随时删除。
