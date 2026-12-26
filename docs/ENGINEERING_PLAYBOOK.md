# Information Diet Manager — Engineering Playbook

> **Founding Principle**: *"Manage the information you take in every day just like you manage your diet."*
> Every architectural decision, metric, experiment, and store listing must preserve information nutrition & digestion rhythm, strict privacy, and statistical honesty (never turning the app into a utilitarian productivity blocker or fabricating unmeasured values).

This playbook defines how Information Diet Manager is **architected, built, maintained, tested, run, and released** across its two primary milestones:
1. **Milestone 1 (Primary)**: Reproducible **Route B CCF Paper** pipeline under the unified **calibrated evidence gating** thesis (jointly governing noisy intake via 3-tier confidence-calibrated edge classification and leakage-safe personal re-finding via reading-depth & curation weighted RRF).
2. **Milestone 2 (Secondary)**: **Chrome Web Store (CWS) MV3** publication alongside the turnkey Windows portable desktop app.

---

## 1. Repository Topology & Ownership Boundaries

| Module | Path | Responsibility | Verification Owner |
| :--- | :--- | :--- | :--- |
| **Desktop & Core API** | `src/hyh/` | FastAPI loopback service (`127.0.0.1`), dual-key auth (`admin`/`collector`), SQLite WAL + isolated sidecars (`.fts5`, `.curation.sqlite3`, `.nutrition.sqlite3`, `.diet_mode.json`), HMAC cursor pagination, backup/restore, optional local Ollama/BYOK | `pytest src/hyh/tests` |
| **Research & Routing Core** | `src/hyh/adaptive_routing.py`, `scripts/paper_{calibration,stats,retrieval_eval,annotation_tools}.py` | Pure Python stdlib (+ optional NumPy): Temperature Scaling, ECE/MCE/Brier/NLL/AURC, 3-tier adaptive router & Pareto frontiers, paired bootstrap / McNemar / permutation tests, Cohen's & Fleiss' κ, true `Recall@K` / `NDCG@10` / `MRR@10` / `MAP` | `pytest src/hyh/tests/test_adaptive_routing.py scripts/tests/test_paper_research_core.py scripts/tests/test_paper_pipeline.py` |
| **Legacy / ML Training** | `src/lsj/` | PyTorch/ONNX training pipelines, rule classifier, sentiment lexicon/evaluator, portable similarity persistence, markdown report builder | `pytest src/lsj/tests` |
| **Chrome MV3 Extension** | `chrome-extension/` | Opt-in page extraction (`readability.js`), `smartFilter`, dual-ledger portal feed rhythm, active dwell/scroll telemetry, Shadow DOM capsule, PKCE S256 pairing, CWS compliance assets | `node --test chrome-extension/tests/*.test.cjs` + `npm --prefix chrome-extension run test:e2e` |
| **Frontend Workbench** | `frontend/` | Vue 3.5 + Vite 8 + ECharts 6 Spatial Liquid Glass studio, `Ctrl+K` centered Spotlight command palette, digestion drawer, narrative receipt, segmented preferences modal | `npm --prefix frontend test`, `npm --prefix frontend run build`, `npm --prefix frontend run test:e2e` |
| **Ops, Packaging & Research CLIs** | `scripts/` | Windows bootstrapper & tray host, portable `.zip` builder, CWS `.zip` builder, ONNX exporter, dependency lock/audit gates, annotation & paper experiment runners | `pytest scripts/tests`, `check_repository_hygiene.py`, `run_desktop.py --headless-check` |
| **Documentation & Protocol** | `docs/` | Architecture, contracts, security/recovery, benchmark disclosures, research annotation manual, paper protocol | Manual & link/claim review |

**Key architectural rule — Sidecar Isolation**: User curations, search indexes, optional LLM nutrition cards, and diet mode live in separate sidecar files hardened with private OS ACLs (`protect_private_files` on Windows, `0o600` on POSIX) so `idm.sqlite3` stays clean, portable, and snapshot-cursor-safe.

---

## 2. Build Matrix

| Target | Command | Output | Notes |
| :--- | :--- | :--- | :--- |
| **Python runtime venv** | `py -3.12 -m venv .venv` → install `requirements/locks/installer.txt` → install `requirements/locks/runtime-windows-py312.txt` (with `--isolated --only-binary=:all: --require-hashes`) | `.venv/` | Minimal runtime: no `torch`/`scipy`/`sklearn` required |
| **Python test deps** | Install `requirements/locks/test-windows-py312.txt` into `.venv` | `.venv/` | Required for `pytest` & test helpers |
| **Frontend production build** | `npm --prefix frontend ci && npm --prefix frontend run build` | `frontend/dist/` | Code-split chunks (`vue`, `zrender`, `echarts`, `index`) |
| **Chrome Web Store `.zip`** | `.\.venv\Scripts\python.exe scripts/build_extension_cws.py` | `output/cws/information-diet-manager-<ver>.zip` + `.sha256` | Untracked artifact; excludes `tests/`, `node_modules/`, `package*.json`, `STORE_LISTING.md` |
| **Windows Portable `.zip`** | `.\.venv\Scripts\python.exe scripts/build_portable_windows.py` | `build/portable/` | Embeds CPython 3.12 AMD64 + wheels + `dist/` + extension |

Never commit `build/`, `output/`, `frontend/dist/`, `.venv/`, `*.sqlite3`, `*.credentials.json`, `*.llm_config.json*`, or `*.lock`.

---

## 3. Run Modes

| Mode | Command / Entry | Isolation Guarantee |
| :--- | :--- | :--- |
| **End-user Desktop** | `Start-IDM-Desktop.bat` (or `python scripts/run_desktop.py`) | Per-user `%LOCALAPPDATA%\InformationDietManager\`, loopback `127.0.0.1`, 45s one-time bootstrap ticket |
| **Zero-pollution Demo** | `Start-IDM-Demo.bat` (or `python scripts/run_desktop.py --demo`) | Ephemeral temp sandbox DB; never touches personal database |
| **Dev Backend + Vite** | `python scripts/run_backend.py` + `npm --prefix frontend run dev -- --host 127.0.0.1 --strictPort` | Hot reload; manual `admin_token` paste from credentials file |
| **Paper Annotation / Eval CLI** | `python scripts/paper_annotation_tools.py` / `python scripts/run_paper_experiments.py` | Reads frozen JSONL splits; emits provenance + CSV + LaTeX `booktabs` |

---

## 4. Test Pyramid & Release Gates

Run gates bottom-up; **never substitute mocked tests for real Chromium E2E** when changing auth, collection, popup, deletion, backup, or recovery:

1. **Hygiene & Supply Chain**
   - `.\.venv\Scripts\python.exe scripts/check_repository_hygiene.py`
   - `.\.venv\Scripts\python.exe scripts/verify_python_dependencies.py` (when locks change)
   - `.\.venv\Scripts\python.exe scripts/check_npm_audit.py` (with official registry audit JSON)
2. **Unit & Contract Suites** (synthetic fixtures, temp DBs only)
   - `.\.venv\Scripts\python.exe -m pytest src/hyh/tests src/lsj/tests scripts/tests -q`
   - `node --test chrome-extension/tests/*.test.cjs`
   - `npm --prefix frontend test`
3. **Build & Headless Self-Check**
   - `npm --prefix frontend run build`
   - `.\.venv\Scripts\python.exe scripts/run_desktop.py --headless-check`
   - `.\.venv\Scripts\python.exe scripts/build_extension_cws.py --output-dir <temp_dir>` (verified by `pytest scripts/tests/test_build_extension_cws.py`)
   - `.\.venv\Scripts\python.exe scripts/build_portable_windows.py --layout-only`
4. **Real Browser E2E** (`IDM_TEST_PYTHON` pointing to isolated `.venv`, temp profiles/DBs only)
   - `npm --prefix chrome-extension run test:e2e`
   - `npm --prefix frontend run test:e2e`
5. **Visual & Encoding Sanity**
   - Verify UTF-8 (no `U+FFFD`), UTF-8 BOM preserved on `scripts/windows_bootstrap.ps1`, zero unintended CRLF/LF mixing, and inspect key dark/light Playwright screenshots when changing UI layout or contrast.
6. **External / Unverified Boundary Disclosure**
   - Always report **fixture/unit tests**, **real Chromium E2E**, **live model inference/training** (separate environment), and **GitHub Actions CI** separately.

---

## 5. Paper Experiment Workflow (Route B — Zero Fabrication Rule)

```text
Frozen Public + Dual-Annotated Corpus (JSONL)
   │
   ├─► scripts/paper_annotation_tools.py  (blind split, overlap, Cohen's/Fleiss' κ, adjudication)
   │        └─► group-split check (strictly disjoint normalized host & content hash across train/val/test)
   │
   ├─► Tiered Inference (separate ML env for ONNX INT8 & Ollama 1B–3B)
   │        └─► raw logits + measured CPU latency (ms) + peak RSS (MiB)
   │
   └─► scripts/run_paper_experiments.py
            ├─► Temperature Scaling (fit strictly on val) + 3-tier routing Pareto sweep
            ├─► Fair baselines: Tier1-only, Tier2-only, Tier3-only, Random, Naive-conf, Calibrated, Oracle
            ├─► Downstream reading-depth + curation weighted RRF ablation (true Recall@K, NDCG@10, MRR@10)
            ├─► Significance: paired bootstrap 95% CI, McNemar, paired permutation test
            └─► Provenance JSON + CSV curves + LaTeX booktabs tables (tagged SYNTHETIC_SMOKE if synthetic)
```

---

## 6. Maintenance & Git Collaboration Workflow

1. **Fetch before integrating or publishing**: `git fetch origin`; never force-push shared history.
2. **Disjoint module ownership**: parallel agents/contributors own non-overlapping file sets and coordinate contract changes (schemas, error codes, label maps, privacy filters) explicitly before editing callers.
3. **Commit discipline**: inspect `git diff --cached`, keep commits focused on coherent behavior, never stage `docs/audit-2026-09-24/` or secrets/temp artifacts, push to `origin/main`, and record exact commit link + verification boundaries.
4. **Cross-layer parity invariants** (always update both sides together):
   - `chrome-extension/collector-core.js` `PRIVATE_PARAMS` ↔ `src/hyh/utils.py` `_PRIVATE_QUERY_PARAM_RE`
   - `src/lsj/src/algorithms/classifier_train.py` `build_label_mappings()` ↔ `classifier.py` ↔ `src/hyh/local_analysis_pipeline.py` `DEFAULT_CLASSIFIER_ID2LABEL`
   - `chrome-extension/manifest.json` `version` ↔ `chrome-extension/package.json` `version`
   - `src/hyh/cognitive_metabolism.py` `circadian_hours` (`article_dwell_ms` + `feed_dwell_ms` = `dwell_ms`) ↔ `frontend/src/components/CognitiveMetabolismStudio.vue`
   - `src/hyh/llm_nutrition.py` two-phase helpers ↔ `src/hyh/app.py` routes ↔ `frontend/src/components/PreferencesModal.vue` consent state
