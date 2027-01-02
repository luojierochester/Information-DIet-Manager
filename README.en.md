<div align="center">

# Information Diet Manager

> ***“Manage the information you take in every day just like you manage your diet.”***

Read a deep film essay, hobby guide, or technical paper with unhurried focus — that is nourishing whole-food intake. Bounce rapidly through `<15s` algorithmic slop or rage-bait — that is empty, high-sodium processing regardless of topic.

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20%7C%20macOS%20%7C%20Linux-0078D6?style=flat-square)](#quick-start)
[![Extension](https://img.shields.io/badge/Extension-Chrome%20MV3%200.6.0-10B981?style=flat-square)](#quick-start)
[![Privacy](https://img.shields.io/badge/Privacy-100%25%20Local--Only-38BDF8?style=flat-square)](#privacy-and-statistical-honesty)
[![Search](https://img.shields.io/badge/Search-SQLite%20FTS5%20%2B%20256D%20Vector-818CF8?style=flat-square)](#what-it-does)

[Why](#why-this-exists) · [Features](#what-it-does) · [Quick Start](#quick-start) · [Architecture](#architecture) · [Privacy](#privacy-and-statistical-honesty) · [Research & Docs](#documentation) · **[中文 README](README.md)**

</div>

---

![Information Diet Manager Quiet Tech Observatory v2 dark workbench (Calm Graphite)](docs/assets/showcase-observatory-dark.png)

## Why This Exists

Smartwatches track steps, sleep, and heart rate — yet we have almost no honest mirror for what we feed our minds each day. Browser history is a flat wall of timestamps that treats a three-second bounce the same as a forty-minute deep read, and read-it-later queues quietly pile up unread.

**Information Diet Manager** is an open-source, local-first desktop workbench (Windows tray app / macOS & Linux local launcher + Chrome MV3 companion extension) with zero accounts and zero cloud uploads. After explicit opt-in, the extension quietly measures foreground dwell time and reading depth; the Quiet Tech Observatory v2 workbench (Spatial Liquid Glass in Calm Graphite `#0b0c0e` and Warm Alabaster `#f6f5f2`) turns it into calm nutrition telemetry, a 256-D semantic constellation, and a searchable digestion drawer.

## What It Does

- **Unified Hero Observatory & 24h Rhythm Spectrum**: Summarizes foreground deep reading, reading pace (`浏览节奏`), and topic breadth across three concentric rings plus a unique 4th **Revisit (`持续回看`)** companion axis and a 1-line qualitative summary (zero duplicated metrics), paired with an hourly circadian spectrum, a compact **Information Diet Receipt**, Obsidian-safe Markdown export, and an anti-hoarding **3-slot Continue Reading Shelf** (automatically excluding shopping/utility pages unless starred, with guilt-free `×` dismiss).
- **256-D Bilingual Semantic Resonance Constellation**: Projects every archived page onto a 256-D bilingual (`ZH` / `EN`) vector space (`hybrid-concept-v2`), surfacing explicit cross-topic resonance bridges (`cross_topic_bridges`) and letting you click any sector or star to inspect provenance in the right-side drawer.
- **Digestion Drawer & Taste Curation Loop**: Organizes archived pages into deep reads, unfinished reads, shallow skims, and starred favorites (`★`). Correct misclassified pages inline to override experimental stats and export human-curated golden sets for optional local fine-tuning.
- **Instant `Ctrl+K` / `⌘K` Spotlight Command Palette**: Opens a centered Liquid Glass command palette with keyword highlighting, exact filters, SQLite FTS5 BM25 lexical matching, 256-D vector similarity, and score-aware convex hybrid fusion (concave BM25 saturation + stopword-clean fallback) with live preview.
- **Least-Privilege Dual-Ledger Extension (`v0.6.0`) & Rhythm-Only Recipes**: Declares loopback-only install-time `host_permissions` with runtime per-site/all-sites `optional_host_permissions`. Defaults to skipping search result pages, incognito windows, password pages, and loopback/intranet addresses. On major portal infinite-scroll feeds, it logs **origin-only dwell and scroll bursts** without scraping feed text. Switch between four unified recipe modes (`Balanced / Deep / Roam / Calm`) across workbench and popup — ambient capsules react strictly to rapid switching or prolonged feed scrolling, never policing websites by topic.
- **Optional AI Nutritionist (1-Click Local Ollama / BYOK, Off by Default)**: Auto-detect a local offline **Ollama** instance in *Preferences → Analysis & AI* (DNS-pinned loopback probe, embedding-model filter, model dropdown, and live *Test Connection* without blocking collection) or supply your own compatible HTTPS key, while keeping developer/ONNX/diagnostics controls cleanly tucked inside collapsed *Advanced & Diagnostics* disclosures.

## Quick Start

Primary target: **Windows 10/11 (64-bit) + Chrome** (system tray host & portable x64 zip bundle), with full **macOS and Linux** runtime support (POSIX bootstrap scripts, XDG / `Application Support` data paths, `O_NOFOLLOW`/`fchmod` hardening, `SIGTERM` graceful drain, native `osascript`/`zenity`/`kdialog` pairing dialogs, and GitHub Actions `ubuntu-latest` / `macos-latest` CI matrix; native tray icons and standalone bundles remain Windows-only). No multi-gigabyte model downloads are required to run the full UI and search stack.

### Option 1: One-Command Desktop Bootstrap (Recommended)

**Windows 10/11:**
1. Install **Python 3.12** (or use a standalone Windows x64 portable bundle containing `runtime\python`).
2. Double-click **`Start-IDM-Desktop.bat`** to create `.venv`, install hash-locked runtime dependencies, verify the frontend bundle, launch the system tray host, and open the unlocked loopback workbench.
3. Want to explore first without touching personal data? Double-click **`Start-IDM-Demo.bat`** (or run `python scripts/run_desktop.py --demo`) to launch an isolated per-session temporary sandbox (auto-cleaned on exit) populated with synthetic multi-day data.

**macOS & Linux:**
```bash
# Bootstrap .venv (hash-locked on Python 3.12), build frontend if needed, and launch locally
./start-idm-desktop.sh

# Isolated temporary demo sandbox (auto-cleaned on exit)
./start-idm-demo.sh
```

### Option 2: Manual Setup (Developers)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r requirements/locks/installer.txt
.\.venv\Scripts\python.exe -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r requirements/locks/runtime-windows-py312.txt
.\.venv\Scripts\python.exe scripts/run_desktop.py
```

### Pair the Chrome Extension (`0.6.0`)

1. Open `chrome://extensions/`, enable **Developer mode**, and click **Load unpacked** → select `chrome-extension/` (bilingual `_locales/{zh_CN,en}` metadata; deterministic `19`-file CWS allowlist; zero external website permissions at install time).
2. Open the extension popup, expand **Filter & connection settings**, click **One-click pair with local workbench**, approve the confirmation dialog, and then click **Current Site Only** (`仅授权当前站点`) or **All Websites** (`授权所有网页`) to grant runtime access (collection starts disabled by default and permissions can be revoked anytime).

## Architecture

```mermaid
flowchart LR
    Browser["Web Browsing (Chrome)\nForeground dwell / scroll / excerpt"] -->|"Opt-in only\nSkips incognito & password pages"| Ext["MV3 Extension\n(chrome-extension/)"]
    Ext -->|"PKCE pairing · collector_token\n127.0.0.1 write-scoped"| API["FastAPI Loopback API\n(src/hyh/, 127.0.0.1)"]
    API --> DB[("SQLite WAL\nidm.sqlite3")]
    API --> Sidecars["Isolated Sidecars\n.fts5 / .curation / .nutrition / .diet_mode"]
    UI["Vue Workbench (Quiet Tech Observatory v2 · Liquid Glass)\nadmin_token in memory only"] <-->|"Bearer auth\n127.0.0.1 loopback"| API
```

## Privacy and Statistical Honesty

- **100% local storage**: Data and credentials reside in your OS private user data directory (Windows: `%LOCALAPPDATA%\InformationDietManager\`; macOS: `~/Library/Application Support/InformationDietManager/` with legacy `~/.local/share/` preservation; Linux: `$XDG_DATA_HOME/InformationDietManager/` or `~/.local/share/InformationDietManager/`), protected with handle-level NTFS DACLs on Windows and `O_NOFOLLOW`/`fchmod(0o700/0o600)` + directory `fsync` on POSIX. The API binds strictly to `127.0.0.1`, validates peer IP, `Host`, `Origin`, and Bearer tokens, and isolates write-only `collector_token` from in-memory `admin_token`.
- **No silent backfilling or invented accuracy**: Dwell time and scroll depth come directly from browser telemetry. Classifications, sentiment scores, homogeneity indices, and 256-D embeddings are explicitly labeled **experimental**. Missing days or samples under threshold remain blank (`null`), never plotted as fake zeros.
- **Reproducible benchmarks vs. real-world evaluation**: Current figures in [docs/BENCHMARKS.md](docs/BENCHMARKS.md) come from an internal **48-document synthetic regression fixture** (disclosing **2 URL-segment overlaps** among 12 cross-lingual pairs) plus a **10,000-item latency benchmark** — not an independent human-annotated accuracy claim. The Route B paper evaluation toolkit (`scripts/run_paper_experiments.py`) stamps synthetic smoke runs with `SYNTHETIC_SMOKE_ONLY`.
- **Local verification snapshot (Windows synthetic & E2E only)**: Python `2,499 passed, 1 skipped, 201 subtests passed, 0 failed` (Round 23), frontend `90/90` unit / `0` warnings build / `36/36` Chromium E2E / `20/20` live interactive & computed-typography check (`min=12px`, `0` console/page errors) / `460/460` ZH/EN i18n parity (Round 23), and Chrome extension `0.6.0` (`optional_host_permissions`) `98/98` unit / `21/21` 2-phase Chromium E2E / `19 files, 133,463 bytes` cross-OS deterministic CWS bundle (`--normalize-readability-lf --normalize-text-lf`, Round 23). Real ML/ONNX/Ollama inference, frozen human-annotated accuracy, and remote GitHub Actions results (`windows-latest`, `ubuntu-latest`, `macos-latest`) remain unverified locally.
- **License status**: This repository does **not** yet ship a top-level `LICENSE` for first-party code (owner decision pending). The Chrome extension bundle includes Mozilla Readability's Apache-2.0 license and `NOTICE`.

## Documentation

| Topic | Link |
| --- | --- |
| Project overview & limits | [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md) |
| Architecture & contracts | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [src/hyh/CONTRACT.md](src/hyh/CONTRACT.md) · [docs/display-data-contract.md](docs/display-data-contract.md) |
| Benchmarks (48-doc synthetic + 10k latency) | [docs/BENCHMARKS.md](docs/BENCHMARKS.md) |
| Security, dual-key isolation & recovery | [docs/local-security-and-recovery.md](docs/local-security-and-recovery.md) |
| Quality status & dependency policy | [docs/quality-status-2026-12-27.md](docs/quality-status-2026-12-27.md) · [docs/dependency-audit-policy.md](docs/dependency-audit-policy.md) |
| Engineering playbook & research protocol | [docs/ENGINEERING_PLAYBOOK.md](docs/ENGINEERING_PLAYBOOK.md) · [docs/research/PAPER_PROTOCOL.md](docs/research/PAPER_PROTOCOL.md) · [docs/research/ANNOTATION_MANUAL.md](docs/research/ANNOTATION_MANUAL.md) |
| Community, signing & CWS compliance | [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) · [CHANGELOG.md](CHANGELOG.md) · [docs/ENTERPRISE_SIGNING_AND_DISTRIBUTION_GUIDE.md](docs/ENTERPRISE_SIGNING_AND_DISTRIBUTION_GUIDE.md) · [chrome-extension/PRIVACY.md](chrome-extension/PRIVACY.md) · [chrome-extension/STORE_LISTING.md](chrome-extension/STORE_LISTING.md) |
