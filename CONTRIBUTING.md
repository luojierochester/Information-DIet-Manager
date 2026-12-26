# Contributing to Information Diet Manager

Thank you for helping keep **Information Diet Manager** calm, private, local-first, and statistically honest.

> **Founding Principle:** *"Manage the information you take in every day just like you manage your diet."*
> Keep every feature, metric, experiment, and line of copy grounded in **information nutrition and digestion rhythm** — never utilitarian productivity policing or rigid domain blocking.

Before opening a PR, please read:
- [AGENTS.md](AGENTS.md) — repository workflow, privacy/verification guardrails, and commit conventions.
- [docs/ENGINEERING_PLAYBOOK.md](docs/ENGINEERING_PLAYBOOK.md) — module topology, build matrix, test pyramid, and cross-layer parity invariants.

## Development Setup

Target platform: **Windows 10/11 + Python 3.12 (CPython AMD64) + Node.js 24 + Chrome**.

```powershell
# 1. Create an isolated Python 3.12 virtual environment and install hash-locked dependencies
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip --isolated install --disable-pip-version-check --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r requirements/locks/installer.txt
.\.venv\Scripts\python.exe -m pip --isolated install --disable-pip-version-check --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r requirements/locks/test-windows-py312.txt

# 2. Install frontend & extension dependencies
npm ci --prefix frontend
npm ci --prefix chrome-extension
```

Optional ML model training/inference (`torch`, `onnxruntime`, `transformers`) stays isolated in a separate environment so the local runtime remains lightweight and zero-download.

## Synthetic-Data & Privacy Rule

- **Never commit** personal browsing databases (`*.sqlite3`, `*.db`, `*.fts5*`), capability keys (`*.credentials.json`), local LLM configs (`*.llm_config.json*`), model weights, `.env` files, `node_modules/`, `.venv/`, `build/`, `output/`, or diagnostic logs.
- Use **synthetic fixtures and temporary databases** for all tests, screenshots, and issue reproductions.
- Never use the tracked legacy database or a personal Chrome profile for verification.
- Keep `scripts/check_repository_hygiene.py` passing before committing.

## Cross-Layer Parity Invariants

When changing any contract below, update all coupled layers in the same PR:

1. **URL privacy parameter stripping:** `chrome-extension/collector-core.js` (`PRIVATE_PARAMS`) ↔ `src/hyh/utils.py` (`_PRIVATE_QUERY_PARAM_RE`).
2. **Category label mapping:** `src/lsj/src/algorithms/classifier_train.py` (`build_label_mappings()`) ↔ `src/lsj/src/algorithms/classifier.py` ↔ `src/hyh/local_analysis_pipeline.py` (`DEFAULT_CLASSIFIER_ID2LABEL`).
3. **Extension version:** `chrome-extension/manifest.json` (`version`) ↔ `chrome-extension/package.json` (`version`).
4. **Circadian dwell partition:** `src/hyh/cognitive_metabolism.py` (`article_dwell_ms + feed_dwell_ms == dwell_ms`) ↔ `frontend/src/components/CognitiveMetabolismStudio.vue`.
5. **AI Nutritionist consent & routes:** `src/hyh/llm_nutrition.py` ↔ `src/hyh/app.py` ↔ `frontend/src/components/PreferencesModal.vue`.

## Verification Commands

Run the checks relevant to your change (and keep fixture/unit tests distinct from real Chromium E2E, live ML, and CI results in your PR description):

```powershell
# Repository hygiene
.\.venv\Scripts\python.exe scripts/check_repository_hygiene.py

# Python backend, algorithms, and script tests
.\.venv\Scripts\python.exe -m pytest src/hyh/tests src/lsj/tests scripts/tests -q

# Extension unit tests & Playwright E2E (isolated Chromium + temp Python env)
node --test chrome-extension/tests/*.test.cjs
$env:IDM_TEST_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
npm --prefix chrome-extension run test:e2e

# Frontend unit tests, build & Playwright E2E
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:e2e

# Packaging & desktop self-check
.\.venv\Scripts\python.exe scripts/run_desktop.py --headless-check
.\.venv\Scripts\python.exe scripts/build_extension_cws.py --normalize-readability-lf --output-dir <temp_dir>
.\.venv\Scripts\python.exe scripts/build_portable_windows.py --layout-only --output-dir <temp_dir>
```

For authentication, request handling, collection, popup, deletion, backup, or recovery changes, real Chromium E2E is required — do not rely on mocked responses alone.

## Dependency Locks

- Maintain direct Python inputs in `requirements-runtime.txt` and `requirements-test.txt`.
- Regenerate Windows CPython 3.12 AMD64 hash locks under `requirements/locks/` via `scripts/lock_python_dependencies.py` and verify with `scripts/verify_python_dependencies.py`.
- Keep frontend and extension `package-lock.json` files passing `npm audit` (see [docs/dependency-audit-policy.md](docs/dependency-audit-policy.md)).

## Licensing & Experimental Features

- Mark unvalidated metrics, classifications, sentiment scores, and synthetic smoke outputs explicitly as experimental (`SYNTHETIC_SMOKE_ONLY` for synthetic paper pipeline runs).
- Note that this repository does not yet ship a top-level `LICENSE` for first-party code; please avoid introducing third-party code with incompatible licenses without discussing it in an issue first.
