# Chrome Web Store Listing & Review Readiness Guide

> **Status:** CWS-ready packaging & engineering hardening (`0.5.0`). **Not yet published on the Chrome Web Store.**

## Pre-Publish Blockers (Owner Action Required)

1. **Top-level repository `LICENSE`**: This repository does not currently contain a top-level `LICENSE` file for first-party code. The extension bundle ships Mozilla Readability's Apache-2.0 license (`THIRD_PARTY_LICENSES/Readability-Apache-2.0.txt`) and `NOTICE` only. The repository owner must choose and add a top-level `LICENSE` before publishing.
2. **Public HTTPS Privacy Policy URL**: Host `chrome-extension/PRIVACY.md` at a publicly reachable `https://` URL and enter it in the Chrome Web Store Developer Dashboard.
3. **Store promotional assets**: Generate the pending graphic assets listed in the Asset Checklist below (do not use personal browsing data in screenshots — use synthetic demo content only).
4. **Permission review trade-off**: The current build uses static `host_permissions` (`http://*/*`, `https://*/*`) + static `content_scripts` for seamless automated E2E verification, which triggers extended CWS review. See the `optional_host_permissions` migration path below if you want faster review turnaround.

---

## Listing Copy

### English
- **Name:** `Information Diet Manager · 随身信息饮食表`
- **Short description (<=132 chars):**
  `Opt-in local-only reading nutrition companion: distill article excerpts, track digestion rhythm & feed dwell. Zero cloud.`
- **Category:** Productivity (or Health & Wellness / Reading Tools)
- **Detailed Description:**
  Manage the information you take in every day just like you manage your diet.

  Information Diet Manager is an open-source, local-first companion extension that pairs with your local Information Diet Manager workbench (`http://127.0.0.1:<port>`). Nothing is collected until you explicitly toggle collection ON.

  **What it does (only after opt-in):**
  - Distills clean article excerpts, titles, authors, and up to 4 topic tags using Mozilla Readability (stripped of forms, editors, scripts, and sensitive query parameters).
  - Measures genuine digestion rhythm: foreground active reading duration and scroll depth.
  - Uses Dual-Ledger Feed Mode on major portal home/explore feeds: counts dwell time and scroll bursts only (origin-only URL, zero feed DOM text scraped).
  - Surfaces a calm, closed Shadow-DOM rhythm capsule when switching rapidly across shallow pages or drifting from your selected four-mode recipe (`Balanced Diet`, `Whole-Food Read`, `Flavor Roam`, `Low-Sodium Calm`).
  - Stays 100% local: CSP restricts `connect-src` to loopback addresses only (`127.0.0.1`, `localhost`, `[::1]`). Incognito windows, password pages (including open Shadow DOM), internal pages, and loopback hosts are excluded.

  **Privacy by design:** No accounts, no cloud servers, no ads, no analytics, no data resale. Pause, exclude any site in one click, clear pending queues, or disconnect pairing at any time.

### 中文
- **名称：** `Information Diet Manager · 随身信息饮食表`
- **一句话简介（≤132 字）：**
  `经用户开启后，在本机提纯网页净菜摘要、度量阅读消化节律与瀑布流零嘴时长，零数据上云。`
- **详细介绍：**
  像管理日常饮食一样管理你每天摄入的信息。

  Information Diet Manager（随身信息饮食表）是一款开源、本地优先的浏览器伴侣扩展，需配合本机运行的信息饮食工作台（`http://127.0.0.1:<端口>`）使用。安装后默认关闭，仅在您明确点击「开启」后才会运行。

  **核心能力（显式开启后生效）：**
  - 使用 Mozilla Readability 提纯网页标题、正文摘录、作者及最多 4 个主题标签（自动剔除表单、输入框、脚本与敏感查询参数）。
  - 记录真实前台可见停留时长与滚动深度，区分“细嚼慢咽长文”与“短促快刷碎片”。
  - 门户信息流采用双账本节律模式：仅统计站点 Origin 与前台停留/滚动脉冲，绝不抓取信息流正文。
  - 支持与本地工作台同步**四档**信息食谱（`均衡膳食` / `原切深读` / `风味漫游` / `低钠清淡`），也可在弹窗中一键切换本地覆盖档位（另含「跟随」选项）。
  - 纯本机回环通信：CSP 严格限制 `connect-src` 仅允许 `127.0.0.1`、`localhost`、`[::1]`。天然跳过无痕窗口、密码页（含开放 Shadow DOM 检测）、浏览器内部页及本机地址。

---

## Single Purpose Statement (CWS Dashboard)

> Measure everyday reading nutrition and digestion rhythm for web pages chosen by the user, sending sanitized article excerpts, reading dwell telemetry, and origin-only portal feed rhythm solely to the user's own local loopback Information Diet Manager workbench after explicit opt-in.

---

## Permission Justifications (CWS Dashboard)

| Permission | Justification |
|---|---|
| `storage` | Persist user opt-in toggle, loopback endpoint, write-only pairing token, blocked domains, and pending offline retry queues in `TRUSTED_CONTEXTS`-restricted `chrome.storage.local` and `chrome.storage.session`. |
| `alarms` | Schedule periodic background flush retries (1–30 min, user-configurable) for queued items when the local workbench is temporarily offline. |
| `host_permissions` (`http://*/*`, `https://*/*`) + `content_scripts` | Extract sanitized article metadata and measure active reading dwell/scroll depth on arbitrary web pages the user visits after explicitly opting in. Loopback addresses (`localhost`, `*.localhost`, `127.0.0.1`, `[::1]`, `0.0.0.0`) are excluded via `exclude_matches`. Incognito is disabled (`"incognito": "not_allowed"`). Network transmission is hard-restricted by CSP `connect-src` to loopback origins only. |

### Fastest-Review Migration Path: `optional_host_permissions`
Static `<all_urls>` / `http://*/*` + `https://*/*` permissions trigger in-depth manual CWS review. To accelerate future store reviews:
1. Move `http://*/*` and `https://*/*` from `host_permissions` to `optional_host_permissions` (keeping loopback origins in `host_permissions` only if needed for pairing).
2. Remove static `content_scripts` and inject `readability.js` + `content.js` programmatically via `chrome.scripting.executeScript` (adding `"scripting"` and `"activeTab"` permissions) only for origins the user explicitly grants via `chrome.permissions.request({ origins: [...] })`.
3. Add a per-site / all-sites grant prompt inside the popup's First-Run Opt-In banner so users retain full control with minimal install-time warnings.

---

## Reviewer Walkthrough (No Cloud Account Required)

1. Load the packaged `.zip` (from `output/cws/information-diet-manager-0.5.0.zip`). Note that the extension starts **disabled** (`开启` button visible, First-Run Opt-In Disclosure banner displayed prominently).
2. Confirm no network requests or DOM extraction occur while disabled.
3. Click the extension toolbar icon: verify popup resting height is compact (≤ 540px) with advanced settings collapsed under `净菜过滤、配对与高级设置`.
4. To test end-to-end collection locally without personal data:
   - Start the open-source companion FastAPI backend on `http://127.0.0.1:8000` with a temporary synthetic `IDM_DB_PATH` and freshly generated tokens (or run `npm --prefix chrome-extension run test:e2e` with `IDM_TEST_PYTHON` pointing to the isolated Python venv).
   - Expand `净菜过滤、配对与高级设置` → click `一键握手配对本机工作台` (or enter a synthetic `collector_token`) → note the token input is write-only and displays `已配对（留空保持不变）` once saved, with a `断开配对` button to clear it.
   - Click `开启` in the popup header and visit any non-loopback HTTP/HTTPS article page (no password input). Confirm the item appears in the pending queue (`待同步`) and syncs strictly to `http://127.0.0.1:<port>/collect`.
   - Visit a major portal homepage (e.g., `zhihu.com/hot`): confirm the popup badge shows `瀑布流仅计节律` and only origin-level dwell/scroll telemetry posts to `/collect/feed`.
   - Confirm `chrome://extensions` shows zero CSP or manifest errors and incognito mode is disallowed.

---

## Store Asset Checklist

- [x] `icons/icon-16.png` (16×16 PNG, verified by packager)
- [x] `icons/icon-32.png` (32×32 PNG, verified by packager)
- [x] `icons/icon-48.png` (48×48 PNG, verified by packager)
- [x] `icons/icon-128.png` (128×128 PNG, verified by packager)
- [ ] Small promo tile (`440×280` PNG/JPEG, no transparency)
- [ ] Marquee promo tile (`1400×560` PNG/JPEG, optional but recommended)
- [ ] Store screenshots (`1280×800` or `640×400`, 1–5 slides, synthetic content only — popup opt-in banner, active site badge, four-mode switcher, local workbench pairing)
- [ ] Hosted public `https://` Privacy Policy URL (hosting `chrome-extension/PRIVACY.md`)
- [ ] Top-level repository `LICENSE` chosen & committed by owner
