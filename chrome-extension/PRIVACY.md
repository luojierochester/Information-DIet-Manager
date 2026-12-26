# Privacy Policy — Information Diet Manager · 随身信息饮食表

**Last updated / 更新日期:** 2026-12-26  
**Extension version / 扩展版本:** 0.5.0

> **Publisher action required / 发布前须知：** Before submitting to the Chrome Web Store, the repository owner must host this policy at a publicly reachable **HTTPS URL** and enter that URL in the Chrome Web Store Developer Dashboard. The owner must also confirm and add a top-level repository `LICENSE` file for first-party code.

---

## English

### 1. Local-Only Architecture & Opt-In Default
Information Diet Manager is an open-source, local-first browser companion for managing everyday reading nutrition and digestion rhythm.

- **Disabled by default.** After installation, collection does not run until you explicitly enable it inside the extension popup.
- **Loopback-only transmission.** Collected records are sent **only** to the local loopback endpoint you configure (`http://127.0.0.1:<port>/collect`, `http://localhost:<port>/collect`, or `http://[::1]:<port>/collect`, or their HTTPS loopback equivalents). The extension's Content Security Policy (`connect-src`) enforces loopback-only network connections.
- **No cloud servers, no telemetry, no ads.** The extension does not transmit browsing data to the developer, any cloud backend, analytics service, ad network, or data broker.

### 2. Data Processed When Explicitly Enabled
Only after you turn collection **ON** in the popup, and only for regular `http://` or `https://` tabs that are not excluded by your rules, the extension processes:

1. **Sanitized page items (`/collect`)**: Normalized page URL (hash, username/password, and known secret/auth/email query parameters stripped), page title (max 300 chars), extracted article excerpt or media title/creator/host/synopsis (max 1,000 chars), language, inferred channel (`edu`/`ent`/`soc`/`news`/`web`), author (if present), up to 4 distilled topic tags, timestamp, and extension version (`meta.pluginVersion`).
2. **Reading digestion telemetry (`/collect/visit`)**: Normalized page URL, visit timestamp, cumulative visible foreground dwell time (`active_dwell_ms`), and maximum scroll depth percentage (`max_scroll_pct`).
3. **Portal feed rhythm telemetry (`/collect/feed`)**: **Origin-only** URL (e.g., `https://www.zhihu.com/` — no path or query string), channel, session start timestamp, foreground dwell time, and vertical scroll burst count. **No feed DOM text or posts are scraped.**
4. **Local preferences & pairing state**: Stored in `chrome.storage.local` and `chrome.storage.session` (restricted to `TRUSTED_CONTEXTS` so page scripts cannot read them). The pairing credential (`collector_token`) is write-only in the popup UI and sent strictly in the `Authorization: Bearer` header to your loopback service. Session-only UI state (nudge snooze deadline, last 30 recent visits in a 10-minute window, cached diet pulse, and bounded retry queues for visit/feed telemetry) lives in `chrome.storage.session`.

### 3. Data Never Collected
- Incognito / private windows (`"incognito": "not_allowed"`).
- Browser internal pages (`chrome://`, `edge://`, `about:`, extension pages) and loopback addresses (`localhost`, `*.localhost`, `127.0.0.1`, `[::1]`, `0.0.0.0`).
- Pages containing password inputs or sensitive autocomplete fields (`current-password`, `new-password`, `one-time-code`), including inside open Shadow DOM trees.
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
- **仅限本机回环传输：** 所有数据仅发送至您配置的本机回环地址（`127.0.0.1`、`localhost` 或 `[::1]`，路径固定为 `/collect` 等接口）。扩展 CSP（`connect-src`）从浏览器层面禁止访问任何外部网络域名。
- **零云端、零埋点、零广告：** 不向开发者、任何云端服务器、统计分析平台、广告网络或数据经纪商传输任何浏览数据。

### 2. 开启后处理的数据
1. **净菜摘要记录（`/collect`）**：去除片段哈希、账号密码及常见敏感查询参数后的 URL、标题（≤300 字）、正文摘录或视听节目真实元信息（≤1,000 字，不填充虚构模板文字）、语言、频道分类、作者、最多 4 个提纯主题标签、时间戳及扩展版本号。
2. **阅读消化遥测（`/collect/visit`）**：脱敏 URL、访问时间戳、前台可见停留时长与最大滚动深度百分比。
3. **瀑布流节律遥测（`/collect/feed`）**：**仅包含站点 Origin**（如 `https://www.zhihu.com/`，不含路径与参数）、频道、开始时间、前台停留时长及滚动脉冲次数，**绝不抓取信息流正文**。
4. **本地配置与配对凭证**：保存在仅限 `TRUSTED_CONTEXTS` 访问的 `chrome.storage.local` 与 `chrome.storage.session` 中；采集密钥在弹窗中为只写字段，仅通过 `Authorization: Bearer` 请求头发送至本机服务。

### 3. 绝不采集的数据
- 无痕/隐私窗口、浏览器内部页及本机回环地址。
- 含密码输入框或 `current-password` / `new-password` / `one-time-code` 字段的页面（含开放 Shadow DOM 递归检测）。
- 表单、输入域、富文本编辑器与脚本/样式标签内容。
- 用户黑名单域名；开启净菜过滤时自动跳过搜索结果页与登录/结算/支付路径。

### 4. 删除与控制权
- 随时在弹窗暂停采集、将站点加入不记录名单、清空待同步队列或点击「断开配对」清除本地密钥。
- 本机工作台内的历史数据库完全保存在您的电脑上，可在工作台内随时删除。
