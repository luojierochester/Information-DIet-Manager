# Changelog

All notable changes to **Information Diet Manager** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the companion Chrome extension uses semantic versioning (`0.5.0`).

## [Unreleased]

### Added
- `docs/research/paper_draft/PHASE1_MERGE_CHECKLIST.md`: portable VS Code Phase 1 merge checklist (`44/44` relative links verified, `0` leaks) covering the 3 owner decisions, 5-step merge order, exact `fig1_teaser_concept.svg` LNCS/ACM scaled font-size audit, and verbatim pre-submission experiment commands (`main_lncs.tex` and `references.bib` untouched).
- `docs/research/paper_draft/missing_refs_verified_candidates.bib`: 14 candidate BibTeX entries from `TOP_VENUE_WRITING_BLUEPRINT.md` verified independently via authoritative web sources (`9` `verified_complete` including AAAI-26 `su2026cprouter`, PVLDB 19(8) 2026 `wang2026balancing`, IEEE Access 2026 `chauhan2026fusiontax`, ACM ICTIR '26 `As We May Search`, NIST TREC-2 1994 `Fox & Shaw`; `5` `verified_preprint`; `0` duplicates vs `references.bib`; `references.bib` and `main_lncs.tex` untouched).
- `scripts/run_paper_experiments.py`: wired `cc_tmm` (`fuse_cc_tmm`, explicit bounds required), `fusion_tax_pct`, `hurt_query_rate`, `apgr`, `cpt` (`0.5`, `0.8`), and `delta_ibc` with strict `None` + `none_reason` semantics and `SYNTHETIC_SMOKE_ONLY` stamping.
- `docs/research/paper_draft/algorithm1_gated_intake.tex`: standalone `algorithm2e` pseudocode (`Cal-Gate`, TeX Live 2025 `llncs` + `pdflatex` test-compiled to `1` page with `0` errors and `0` Overfull hboxes; `main_lncs.tex` and `references.bib` untouched).
- `scripts/paper_retrieval_eval.py`: `hurt_query_rate` (per-query Chauhan & Agarwal 2026 metric, Mapping + Sequence modes, strict `None`/`NaN`/`±Inf` skipping) and pure-stdlib `paper_figures.py` SVG verification (`calibrators=None` crash fixed).
- `docs/research/paper_draft/fig1_teaser_concept.svg`: standalone Okabe-Ito 3-panel conceptual teaser architecture diagram (`viewBox="0 0 960 320"`, zero fabricated metrics, explicitly labeled `Conceptual Architecture (no empirical curves plotted)`; `main_lncs.tex` and `references.bib` untouched).
- `scripts/paper_retrieval_eval.py`: `normalize_tmm`, `fuse_cc_tmm` (Bruch et al., *ACM TOIS* 2024), and `fusion_tax_pct` (Chauhan & Agarwal 2026) in pure stdlib.
- `scripts/paper_calibration.py`: `performance_gap_recovered`, `apgr`, `cpt` (RouteLLM, *ICLR* 2025), and `delta_ibc` (AutoMix, *NeurIPS* 2024) in pure stdlib with IEEE-754 boundary tolerance.
- `docs/research/paper_draft/TOP_VENUE_WRITING_BLUEPRINT.md`: 24-paper (2022–2026) top-venue writing blueprint synthesized for owner review in VS Code (`main_lncs.tex` and `references.bib` kept untouched pending owner sign-off; 14 entries noted as draft stubs pending PDF-header verification).
- `.gitattributes`: pins `*.bat`/`*.ps1` to CRLF and `*.py`/`*.sh`/`requirements/locks/*.txt`/`requirements*.txt` to LF.
- `scripts/tests/test_export_onnx_models.py`: regression tests for `_validate_id2label`, `--id2label`, `id2label.json`, `--allow-custom-labels`, `--max-length`, `trust_remote_code=False`, `_ensure_pad_token`, INT8 verification-before-delete, and stale INT8 cleanup on `--no-quantize`.
- `chrome-extension/_locales/{zh_CN,en}/messages.json` & `manifest.json` (`default_locale: "zh_CN"`): native bilingual ZH/EN Chrome Web Store metadata with strict duplicate-key & UTF-16 length validation in `scripts/build_extension_cws.py` (`CWS_ALLOWLIST` and `build_portable_windows.py` expanded from 17 to **19 files**).
- `chrome-extension/OPTIONAL_HOST_PERMISSIONS_MIGRATION.md`: concrete `v0.6.0` RFC for migrating static host permissions to runtime per-site/all-sites grants.
- `scripts/paper_ml_baseline_runner.py` & `docs/research/paper_draft/CIKM_2027_PORTING_GUIDE.md`: zero-leakage baseline runner (`tier0_rules`, pure-stdlib bilingual `tier1_mnb_chargram`, fail-closed ONNX & loopback-only Ollama hooks) and 9-page ACM `sigconf` porting guide.

### Fixed (Round 14 Snapshot Integrity, Import Caps, Metabolism Correctness & Benchmarks)
- `src/hyh/export_io.py` & `src/hyh/app.py`: added `pass_conn=True` single read-snapshot reuse in `export_lsj_training` (eliminates up to ~782 per-chunk `meta_conn` opens and honors the 15s deadline); enforced `expected_curation_sig` & `expected_onnx_sig` race checks in `_require_analysis_revision`; bounded `GET /items` `page <= 100,000`; wrapped `GET /dashboard/metabolism` in `BEGIN`/`ROLLBACK`; batched `_backfill_missing_embeddings`.
- `src/hyh/ingestion_parsers.py` & `src/hyh/item_pagination.py`: added `MAX_IMPORT_ITEMS = 10,000` & `MAX_IMPORT_BYTES = 10 MiB` early-stop caps (HTTP `413`), `dim <= 0` guard in `_hashed_chargram_embedding`, and `1 <= page_size <= 200` guard in `read_cursor_page`.
- `src/hyh/cognitive_metabolism.py` & `src/hyh/adaptive_routing.py`: bound `diet_mode.json` to `database_id` with `.resolve()` cache key, pre-replace private ACL, strict schema/corrupt reset, and `FileNotFoundError` on missing parent dir; canonicalized `channel_counts`, added `window_truncated`, restricted `window_rows` (`ts IS NOT NULL`) & `page_visits` to `[cutoff_ms, current_ms]`, computed `window_delta` from unrounded floats (`prev_measured >= 1`), prioritized pre-window serendipity gems, allowed true `100` `similarity_pct`, guarded `isfinite` & `LinAlgError`; caught `OverflowError`/`RecursionError` and reported `escalated_from="unavailable"` when Tier-1 skipped.
- Refreshed [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) on `b23111c` (cold FTS5 build `506.06 ms`, `21,625.4 items/s`, `cursor_page_50` P95 `0.162 ms`, `fts5_bm25` `3.479 ms`, `semantic_256d` `5.501 ms`, `hybrid_rrf` `7.724 ms`), confirmed `0` vulnerabilities across both npm locks and all 4 Python SHA-256 hash locks (`pip-audit --strict --require-hashes`), and verified CWS double-build determinism (`19 files, 114,414 bytes, cdd85aa9...`).

### Changed (Round 13 Win32 ACL Speedup, Frontend A11y & Paper Docs Sync)
- `src/hyh/security.py`: replaced PowerShell `SetAccessControl` spawns with pure-stdlib `ctypes` handle-based Win32 `CreateFileW(FILE_FLAG_OPEN_REPARSE_POINT)` + `SetSecurityInfo(PROTECTED_DACL_SECURITY_INFORMATION)` preserving the stricter 2-principal policy (current user SID + `S-1-5-18` SYSTEM, locale-independent binary SIDs, TOCTOU-free reparse-point refusal); `init_db()` dropped from `708.3 ms` to `18.78 ms` (`37.7×` faster), standalone ACL setup from `~690 ms` to `0.86 ms` (`~800×` faster), and full `pytest` from `10m33s` to **`4m31s`**.
- `frontend/src/components/{DietNarrativeReceipt,PreferencesModal,CognitiveMetabolismStudio,AmbientParticleField}.vue` & `frontend/src/styles/liquid-glass.css`: upgraded PNG share-card canvas contrast to WCAG AA + `fitCanvasText()` truncation; removed compounded disabled/muted-zero opacity; fixed light error banner & `--accent-ink` AA contrast; added swatch `aria-label`/`aria-pressed`/`forced-colors` outlines, single `#ui-color` label with visible `:focus-within` ring, `role="alert"` error live regions, mobile horizontal tab scrolling; added WAI-ARIA roving `tabindex` & arrow/Home/End keys on `.mode-pills` and keyboard-accessible 24h bars; fixed mobile full-width `.rings-readouts`; null-guarded `gem.similarity_pct`; RAF-throttled `AmbientParticleField` resize with paused static redraw; added `.preferences-modal`/`.ring-micro-fill`/`.seed-cap` to `prefers-reduced-motion: reduce`; refreshed all 10 CWS/README PNGs (incl. `screenshot-5`).
- `docs/research/{ANNOTATION_MANUAL,PAPER_PROTOCOL}.md` & `docs/research/paper_draft/ARTIFACT_EVALUATION.md`: fixed broken `load_*.py` CLI invocations to `python -m scripts.paper_datasets.load_*`, added required `--id-map` on `merge-gold`, documented `check_annotation_readiness.py` Go/No-Go gate, and synced Round 10–12 metrics/assets (`main_lncs.tex` and `references.bib` untouched).

### Fixed (Round 12 Deep Security, Concurrency & Privacy Closure)
- `src/hyh/llm_nutrition.py`: added `_PinnedHTTPSConnection` single-shot DNS resolution & non-global IP rejection (blocks `127.0.0.1.nip.io` / rebinding SSRF while preserving TLS SNI & `Host`); added `_read_with_deadline` using `read1()` (preventing `BufferedReader.read()` trickle bypass); switched error chaining to `from None`; hardened `evict_item_nutrition` with rollback, handle reset, and `wal_checkpoint(TRUNCATE)` busy warning.
- `src/hyh/pairing.py`, `src/hyh/db.py`, `src/hyh/taste_curation.py`, `src/hyh/security.py`: added per-origin pairing pending cap (`2`) and sliding-window rate limit (`6/60s`); protected new primary SQLite DB directory/files (`0o700`/`0o600` + Windows private ACL) and set `PRAGMA trusted_schema = OFF`; hardened `evict_item_curation` rollback + `wal_checkpoint(TRUNCATE)`; rejected `@`/trailing `:` in `valid_loopback_netloc`, enforced exact `int` `version` check, and added `/collect/visit: 4096` body limit.
- `chrome-extension/privacy.html`, `PRIVACY.md`, `collector-core.js`, `popup.js`: synced bilingual disclosures for `chrome.storage.local` vs `chrome.storage.session` (`idm_session_state_v1`, `idm_pending_pairing_v1`), in-memory `tabUrlHistory` LRU, `smartFilter`-off fallback, tag limits (`4`/`10`), and exact `CLEAR_QUEUE` scope; blocked IPv6 `[::]`; added streaming `4096`-byte `readBoundedText` cap; validated loopback origin in `openStudioBtn`; rebuilt deterministic **19-file** bilingual CWS zip (**`114,414` bytes**, SHA-256 `cdd85aa927ff9b66ac5356ea6adab4d307b2c48dc597e7e110126fd93ee31a53`).

### Fixed (Round 11 Deep Core Audit Closure)
- `src/hyh/local_analysis_pipeline.py`: fixed `_CJK_NEGATION_PREFIX_RE` to include `没有` in the leading alternation (stopping polarity flips on `'系统没有漏洞'`, `'研究没有突破'`, `'完全没有安全'`, `'系统没有故障'`), sanitized texts entering the sentiment ONNX path, and added missing-rules & unknown-ONNX-label warnings.
- `src/hyh/export_io.py` & `src/hyh/models.py`: escaped `\u2028`, `\u2029`, and `\u0085` in JSONL output; extended `_CSV_FORMULA_RE` (`|`, `\x00`, zero-width chars); sanitized `Content-Disposition` filename; checked Windows symlink/junction safety; rejected blank/whitespace-only `ItemCurationPayload.custom_tags` (preserving forward-compat `future_client_field` & backup round-trip contract tests).
- `frontend/src/dashboard-data.js` & `frontend/src/local-api.js`: blocked `__proto__` prototype pollution & `global` overwrite in `analysisSnapshot`, guarded `Object.hasOwn`, added `http:`/`https:` protocol allowlist & YouTube `?v=` check in `isMediaConsumptionUrl`, normalized `-0`, bounded `date_timezone` offsets (`<= 14:00`), rejected embedded URL credentials, stripped caller `Authorization`/`Content-Type` headers case-insensitively, and removed `this.pair` coupling.
- `chrome-extension/STORE_LISTING.md`, `manifest.json`, `README.md`, `README.en.md`: synced `action.default_title` (`__MSG_extName__`), bilingual store listing copy, `过滤与连接设置` label, accurate `storage.local` vs `storage.session` disclosure, centered Spotlight description, Quiet Tech Observatory v2 palette, and `19`-file CWS `0.5.0` snapshot; rebuilt deterministic CWS zip (**`110,771` bytes**, SHA-256 `0cb0c63fa1b1b700be3ffbd898149ff62de648808bc3e8a02ae8b0ee67b6abcb`).

### Fixed (Round 10 QA Gatekeeper Closure)
- `frontend/src/components/RecordsDrawer.vue`: gated resting `.row-action-secondary` with `pointer-events: none; visibility: hidden;` and stopped `.meta-right:has(.active)` from permanently overlapping gallery card metadata at rest.
- `frontend/src/components/SpotlightModal.vue`, `frontend/src/styles/liquid-glass.css`, `frontend/src/App.vue`, `frontend/src/cyber-charts.js`: added `tabindex="-1"` on `.sr-select-proxy`; disabled backdrop blur on `.curtain-backdrop` under `prefers-reduced-transparency`/`forced-colors` and added `SelectedItem`/`Highlight` row-selection frame; raised dark `.idm-kbd` (`#9ca2ae`) and `--curtain-muted` (`#8e94a0`) above WCAG AA 4.5:1; moved SVG `feDisplacementMap` refraction onto stationary sibling `.curtain-glass-bg`; fixed `highlightSegments` dedup/length-sort/odd-split indexing; wrapped `startViewTransition` in `try/catch` with `await nextTick()` and rejection guards; fixed mobile `≤ 600px` `field-sizing: fixed` & row-meta truncation; guarded near-degenerate collinear constellations (`minSpan/maxSpan < 0.15`).
- `chrome-extension/popup.css` & `popup.js`: raised placeholder contrast to dark `6.28:1` / light `5.35:1`; added `title` attributes on truncated `.site-host`, `.site-desc`, and `.section-sub`.
- `Start-IDM-Desktop.bat`, `scripts/windows_bootstrap.ps1`, `scripts/export_onnx_models.py`, `src/hyh/local_inference.py`: added `SystemRoot` guard; mapped `--headless-check` to `-CheckOnly` and handled `--help`/`-h` without bootstrap; staged ONNX/INT8/tokenizer/meta atomically with rollback before promotion and offline HF-cache `1_Pooling/config.json` check (+ `bge` warning); tightened `last_token` `mask > 0` and duplicate/whitespace `id2label` rejection.

### Changed
- **Quiet Tech Observatory v2 & Liquid Glass v2.1 UI Overhaul (Round 9)**: redesigned desktop workbench, drawer, Spotlight, Preferences, and MV3 popup around Calm Graphite (`#0b0c0e` / `#121316` / `#181a1e`) and Warm Alabaster (`#f6f5f2` / `#ffffff` / `#efefec`), progressive `oklch()` / `color-mix(in oklch, ...)` wide-gamut tokens, `corner-shape: squircle` superellipses, `View Transitions API` theme crossfade, global hardware `<kbd>` keycaps (`.idm-kbd`), Chromium SVG `<feDisplacementMap>` Liquid Glass lens refraction + 2% fine noise grain on Spotlight, Vercel/Stripe topbar search bar pill, domain monogram badges, XSS-safe `<mark>` query highlighting, precision segmented mode bar, and flush-right `field-sizing: content` footer chip.
- **V2 Pixel & Chart Polish**: added `preserveAspect: 'contain'` on ECharts 6.1 `graph` constellation series so nodes stay mathematically circular across all desktop aspect ratios; hid resting secondary row actions in `RecordsDrawer` (`opacity: 0`, floating pill on hover/focus-within in 2-col gallery mode, touch fallback under `@media (hover: none)`); nudged light-mode `--text-tertiary` / `--ink-emerald` / `--ink-amber` for WCAG AA contrast; improved `35% 警戒` dashed line legibility; aligned `capture_showcase_and_store_screenshots.cjs` RGB flatten backgrounds (`#0b0c0e` / `#f6f5f2`); refreshed all `5 × 1280×800` CWS RGB screenshots and `5` README showcase PNGs (`0` horizontal overflow across `1440×900`, `1280×720`, and `390×844` light/dark).
- **Round 8 Launchers, ONNX & CLI Hardening**: fixed `Start-IDM-Desktop.bat` / `Start-IDM-Demo.bat` parse-time `%ERRORLEVEL%` with flat `goto` labels and pinned `System32\powershell.exe`; re-encoded root `requirements.txt` from UTF-16 LE BOM to UTF-8 LF; hardened `windows_bootstrap.ps1`, `scripts/check_npm_audit.py`, `scripts/seed_demo_showcase.py` (`close_search_sidecar`, `AND` safety guard), `scripts/run_backend.py` (reject `--reload`), `scripts/rotate_local_keys.py`, `src/hyh/local_inference.py` (masked `last_token` pooling), and `src/hyh/app.py` (`FastAPI(title="Information Diet Manager", version="0.5.0")`).
- Rebuilt deterministic **19-file** bilingual `output/cws/information-diet-manager-0.5.0.zip` (**`110,822` bytes**, SHA-256 `099300a3bf1aca04e9bf257bf17ad06f52c5e4c9adb5cdba246ce81b1b8060bc`) after Round 10 popup polish.
- Refreshed [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) with fresh `10,000`-item / `40,000`-visit / `50`-iteration measurements on commit `12fe42eced87c4e52b60f2e760c665485ae01134` (semantic P95 `5.58 ms`, hybrid P95 `7.43 ms`, cold FTS5 build `805.60 ms`, `53.00 MiB` disk; tracked tree clean, noting untracked local `docs/audit-2026-09-24/`).
- Verified read-only lockfile `npm audit --registry=https://registry.npmjs.org --package-lock-only --include=dev --include=optional --include=peer --audit-level=low` returning `0 vulnerabilities` for both `frontend/` and `chrome-extension/` (default `registry.npmmirror.com` mirror returns `404 [NOT_IMPLEMENTED]` for bulk audit).
- Updated [`docs/quality-status-2026-12-27.md`](docs/quality-status-2026-12-27.md) with all pushed milestones (`7e4d8f7..bc1116f`) and the Round 8–9 verification snapshot.

## [0.5.0] - 2026-12-27 (Commit `12fe42e`)

### Security & Hardening
- `src/hyh/security.py`: switched `write_new_credentials` to unique `O_EXCL 0o600` temp files with `fsync` and failure cleanup.
- `src/hyh/taste_curation.py`, `src/hyh/llm_nutrition.py`, `src/hyh/data_management.py`: bound sidecars to the main DB `database_id` via `sidecar_meta`, rotating `database_id` on non-empty replace-restore / delete-all, auto-resetting stale sidecars, and returning `409` on mid-flight rotation.
- `src/lsj/src/algorithms/sentiment.py`: gated all `pickle.load` paths behind keyword-only `allow_unsafe_pickle=False` (`ValueError` by default, `DeprecationWarning` when opted in).
- `src/lsj/src/algorithms/similarity.py`, `src/lsj/src/algorithms/evaluator.py`, `src/lsj/src/algorithms/markdown_builder.py`: rejected bool/negative emotion counts, returned `None` on similarity error/overflow and empty diversity (removing mutable `self._cache`), dropped `Inf`/`-Inf` instead of clipping at all 6 evaluator sites, hardened `save_portable_model` atomic `0o600` writes, clamped `kmeans` `n_clusters`, checked `np.isfinite`, and rejected `NaN`/`Inf` JSON in `load_portable_model`. Added 18 regression tests in `src/lsj/tests/test_r5_2_hardening.py`.

### Fixed & Polished
- `src/hyh/search_engine.py`, `src/hyh/db.py`: capped `_VECTOR_CACHE` LRU at 4, fixed `ts IS NULL` handling for `from_ts=0`, logged unlink `OSError`s, stripped DEL/C1 controls in custom tags, gated `synchronous=NORMAL` on active `wal` mode, and updated `src/hyh/CONTRACT.md` for `model_changed` recount.
- `frontend/`: unified Receipt and Constellation cross-topic bridge counting, restricted dashed edges to cross-category links, added live `forced-colors` chart/equalizer palettes and `prefers-contrast: more` opaque backgrounds, refined `390×844` mobile topbar and 2×2 diet-mode grid, prevented constellation right-edge label clipping, expanded the 3-ring Metabolism hollow core, and refreshed ZH/EN copy (`349/349` parity).
- `scripts/png_to_rgb.py`: added atomic temp-replace Windows lock retries; refreshed CWS screenshots 1–4 (`1280×800` 24-bit RGB) and all 5 README showcase PNGs.
- `docs/research/references.bib`, `docs/research/paper_draft/main_lncs.tex`: resolved 6 of 8 `references.bib` TODOs, clarified SCRC prediction-set scope, and re-verified 15-page TeX Live 2025 LNCS build (`0` errors, `0` BibTeX warnings, `0` Overfull hboxes, `46/46` citations, `verify_paper_draft.py ok: true`).

### Verification Snapshot (`12fe42e`)
- `pytest src/hyh/tests src/lsj/tests scripts/tests -q`: `2,057 passed, 195 subtests passed, 0 failed` (`1` intentional NumPy `overflow` warning in `test_r5_2_hardening.py`).
- `frontend`: `43/43` unit tests, `339ms / 0 warnings` Vite build, `36/36` real Chromium E2E tests, `349/349` ZH/EN key parity.
- `chrome-extension`: `59/59` unit tests, `17/17` real Chromium E2E tests.
- Real ML/ONNX/Ollama inference, real dual-annotated corpus evaluation, remote GitHub Actions CI run status, and CWS manual review remain unverified.

## [0.5.0-round4] - 2026-12-27 (Commit `812591e`)

### Added
- `scripts/png_to_rgb.py`, `scripts/capture_showcase_and_store_screenshots.cjs`, and `scripts/tests/test_cws_screenshots.py`: generated `5 × 1280×800` full-bleed 24-bit RGB no-alpha CWS screenshots and refreshed all `5` landscape `docs/assets/showcase-*.png` images.
- `docs/research/paper_draft/main_lncs.tex`, `ARTIFACT_EVALUATION.md`, `README.md`, `scripts/verify_paper_draft.py`, and `scripts/tests/test_paper_draft.py`: double-blind Springer LNCS draft skeleton with explicit `\TBD{}` placeholders and static leak/citation verification.

### Fixed
- Switched `cognitive_metabolism.py` diet-mode sidecar temp writes to unique `O_EXCL 0o600` files with failure cleanup and stale temp sweeps.
- Tracked `model_changed` and active spec recount in `/embeddings/reindex`.
- Disabled remaining `5` extension popup inputs until `GET_SETTINGS` completes and cleared `background.js` `tabUrlHistory` immediately when collection is disabled.

## [0.5.0-round3] - 2026-12-27 (Commit `7aa569f`)

### Added
- Route B calibration, conformal risk control (CRC/LTT), exact DP Wilcoxon/Clopper-Pearson/FDR stats, pre-query temporal decay and reading-depth priors, Okabe-Ito SVG/PGFPlots generator (`scripts/paper_figures.py`), `46` verified BibTeX entries (`references.bib`), and `8` zero-network dataset loaders under `scripts/paper_datasets/`.
- Pure-stdlib CWS graphic asset generator (`scripts/generate_store_assets.py`) producing `store-icon-128.png` (`16px` transparent margin), `promo-small-440x280.png`, and `promo-marquee-1400x560.png` (24-bit RGB, no alpha).
- Open-source governance & CI scaffolding: `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `CHANGELOG.md`, `pyproject.toml`, `.github/ISSUE_TEMPLATE/`, `.github/pull_request_template.md`, `.github/dependabot.yml`, `README.en.md`, and CI steps in `.github/workflows/quality.yml`.

### Changed
- Expanded `CWS_ALLOWLIST` in `scripts/build_extension_cws.py` from 16 to **17 files** with `privacy.html` (disclosing all 6 loopback endpoints); hardened `hasSensitiveInput` Shadow DOM traversal, per-tab URL LRU, popup controls, and HIG light/dark/forced-colors styling.
- Upgraded runtime ML/export safety (`embedding_config_error`, strict `id2label` checks, snapshot `include_research_meta`, same-origin CSP matching `manifest.json`) and aligned portable zip with all 17 extension runtime/legal/privacy files.
- Completed Apple Liquid Glass frontend overhaul with semantic WCAG AA light/dark tokens, Daylight Quartz `#f2f4f8` canvas, `:inert` focus traps, `clear_api_key`, FDA-style Information Nutrition Facts label, and `scripts/npm-audit-allowlist.json` cleared (`allowed: []`, `vite 8.4.1`).

## [0.5.0-round2] - 2026-12-26 (Commit `44dd311`)

### Added
- Route B paper pipeline (`src/hyh/adaptive_routing.py`, `scripts/paper_calibration.py`, `scripts/paper_stats.py`, `scripts/paper_retrieval_eval.py`, `scripts/paper_annotation_tools.py`, `scripts/run_paper_experiments.py` stamping `SYNTHETIC_SMOKE_ONLY`, `ANNOTATION_MANUAL.md`, `PAPER_PROTOCOL.md`).
- Chrome Extension CWS `0.5.0` compliance hardening (explicit MV3 CSP & loopback exclusions, first-run opt-in banner, collapsible `464px` popup, closed Shadow DOM capsule, Readability Apache-2.0 license + `NOTICE`, `PRIVACY.md`, `STORE_LISTING.md`) and deterministic 16-file packager (`scripts/build_extension_cws.py`).
- Engineering playbook (`docs/ENGINEERING_PLAYBOOK.md`).

### Changed
- Added covering partial index `idx_embeddings_state` in `src/hyh/schema.sql`, cutting 10,000-item synthetic semantic P95 latency from `45.26 ms` / `29.00 ms` to `5.24 ms` and hybrid P95 from `48.21 ms` to `7.14 ms` in Round 2; separated true `Recall@k` from `Hit@k` and disclosed 2 URL-segment overlaps in `docs/BENCHMARKS.md`.
- Removed redundant Windows pre-connect ACL PowerShell spawns in `search_engine.py` and `taste_curation.py`, hardened ONNX/`id2label` and portable JSON+NPZ serialization, added `"bbc.com"` News rule, and reconciled `CONTRACT.md`, `import_formats.md`, and `local-security-and-recovery.md`.
- Refined `SpotlightModal`, `DietNarrativeReceipt`, `CognitiveMetabolismStudio`, `RecordsDrawer`, constellation label spacing, and ZH/EN four-tier mode copy.

## [0.4.x] - 2026-12-26 (Commit `7e4d8f7`)

### Fixed & Hardened
- Comprehensive security, statistical-validity, Windows runtime, and UI polish round covering `src/hyh/`, `src/lsj/`, `chrome-extension/`, `frontend/`, and `scripts/` (64 files updated).
- Tightened ingestion/import parser boundaries, backup URL round-trip safety, AI Nutritionist (`llm_nutrition.py`) flows, ONNX export & inference checks, desktop launcher/pairing ergonomics, demo showcase seeding, and themed scrollbar/accessibility details.
- Fixed npm audit policy test expiry (`2027-01-01`) and real Chromium extension/frontend E2E regressions.

## [Earlier History]

- Prior commits including `f4891f2`, `0a964f5`, and the 2026-11-26 hardening series (`3039fbe`..`592b700`) are documented in `git log` and [`docs/quality-status-2026-11-26.md`](docs/quality-status-2026-11-26.md).
