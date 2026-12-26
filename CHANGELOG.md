# Changelog

All notable changes to **Information Diet Manager** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the companion Chrome extension uses semantic versioning (`0.5.0`).

## [Unreleased]

### Added
- Pure-stdlib Chrome Web Store graphic asset generator (`scripts/generate_store_assets.py`) and verification tests (`scripts/tests/test_store_assets.py`) producing `store-icon-128.png` (128×128 RGBA with exact 96×96 centered artwork), `promo-small-440x280.png` (24-bit RGB, no alpha), and `promo-marquee-1400x560.png` (24-bit RGB, no alpha).
- Open-source governance & contributor scaffolding: `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `CHANGELOG.md`, `pyproject.toml` (minimal `[tool.ruff]` configuration), `.github/ISSUE_TEMPLATE/`, `.github/pull_request_template.md`, `.github/dependabot.yml`, and `README.en.md`.
- CI workflow checks in `.github/workflows/quality.yml` for CWS archive determinism, desktop headless self-check, portable layout verification, and Route B synthetic smoke CLI verification.
- Updated quality snapshot (`docs/quality-status-2026-12-27.md`) superseding `docs/quality-status-2026-11-26.md`.

### Changed
- Expanded `CWS_ALLOWLIST` in `scripts/build_extension_cws.py` from 16 to **17 files** by adding the bundled local privacy policy page (`privacy.html`).
- Updated `docs/dependency-audit-policy.md` and `docs/local-security-and-recovery.md` to reflect the cleared `scripts/npm-audit-allowlist.json` (`allowed: []`), `vite 8.4.1`, and the latest quality-status document.
- Updated `README.md` with a loopback-only Mermaid architecture diagram, accurate `docs/BENCHMARKS.md` wording, English README link, and community/security documentation links.

## [0.5.0] - 2026-12-26 (Commit `44dd311`)

### Added
- **Research & Paper Pipeline (Route B 70/30):** pure-stdlib adaptive 3-tier confidence routing (`src/hyh/adaptive_routing.py`), temperature scaling & Pareto calibration (`scripts/paper_calibration.py`), paired statistical tests (`scripts/paper_stats.py`), reading-depth & curation-weighted RRF evaluation with overlap auditing (`scripts/paper_retrieval_eval.py`), annotation & group-split CLI (`scripts/paper_annotation_tools.py`), reproducible experiment runner stamping `SYNTHETIC_SMOKE_ONLY` on synthetic outputs (`scripts/run_paper_experiments.py`), plus `docs/research/ANNOTATION_MANUAL.md` and `docs/research/PAPER_PROTOCOL.md`.
- **Chrome Extension CWS 0.5.0 Compliance:** explicit MV3 CSP & loopback exclusions, first-run opt-in disclosure banner, collapsible compact `464px` popup with write-only pairing token and WCAG AA muted contrast, closed Shadow DOM rhythm capsule, bounded coalescing `sessionStorage` queues, Mozilla Readability Apache-2.0 license + `NOTICE`, `chrome-extension/PRIVACY.md`, `chrome-extension/STORE_LISTING.md`, and deterministic 16-file packager (`scripts/build_extension_cws.py`).
- **Engineering Playbook:** `docs/ENGINEERING_PLAYBOOK.md`.

### Changed
- **Search Index & Benchmarks:** added covering partial index `idx_embeddings_state` in `src/hyh/schema.sql`, cutting 10,000-item semantic P95 latency from `45.26 ms` / `29.00 ms` to `5.24 ms` and hybrid P95 from `48.21 ms` to `7.14 ms` in synthetic benchmarks (`docs/BENCHMARKS.md`). Updated `scripts/run_benchmarks.py` and `docs/BENCHMARKS.md` to separate true `Recall@k` from `Hit@k` and disclose 2 URL-segment overlaps in the 12 cross-lingual pairs.
- **Runtime ML, Privacy & Persistence:** removed redundant Windows pre-connect ACL PowerShell spawns in `search_engine.py` and `taste_curation.py` while keeping batched sidecar protection after WAL init; hardened ONNX/`id2label` handling, portable JSON+NPZ similarity serialization, opt-in research export fields, and added `"bbc.com"` News classification rule. Reconciled `src/hyh/CONTRACT.md`, `src/hyh/import_formats.md`, and `docs/local-security-and-recovery.md`.
- **Frontend Liquid Glass Polish (UX-07..10):** refined `SpotlightModal`, flattened `DietNarrativeReceipt` and `CognitiveMetabolismStudio` strips, refined `RecordsDrawer` tags, capped constellation node labels with spatial separation, and aligned ZH/EN four-tier mode copy.

## [0.4.x] - 2026-12-26 (Commit `7e4d8f7`)

### Fixed & Hardened
- Comprehensive security, statistical-validity, Windows runtime, and UI polish round covering `src/hyh/`, `src/lsj/`, `chrome-extension/`, `frontend/`, and `scripts/` (64 files updated).
- Tightened ingestion/import parser boundaries, backup URL round-trip safety, AI Nutritionist (`llm_nutrition.py`) flows, ONNX export & inference checks, desktop launcher/pairing ergonomics, demo showcase seeding, and themed scrollbar/accessibility details.
- Fixed npm audit policy test expiry (`2027-01-01`) and real Chromium extension/frontend E2E regressions.

## [Earlier History]

- Prior commits including `f4891f2`, `0a964f5` (taste curation closed-loop, portal feed ledger, 64-D bilingual benchmarks, brand icons), and the 2026-11-26 hardening series (`3039fbe`..`592b700`) are documented in `git log` and [`docs/quality-status-2026-11-26.md`](docs/quality-status-2026-11-26.md).
