# Artifact Evaluation & Reproducibility Guide (ACM / CCF Standard)

> **Status**: Protocol & Harness Ready (**zero frozen human-annotated `gold.jsonl`, zero downloaded public corpora, and zero empirical paper results are committed yet**).
> **Double-Blind Placeholder**: `[ANONYMOUS_ARTIFACT_URL]` (replace only for camera-ready after acceptance).
> **Founding Principle**: *"Manage the information you take in every day just like you manage your diet."* All scripts operate strictly locally with zero cloud telemetry and zero personal data committed to version control.

---

## 1. Environment Requirements

| Component | Target Specification | Notes |
| :--- | :--- | :--- |
| **OS** | Windows 10/11 (AMD64) primary; Linux/macOS compatible for pure-stdlib harness | Core evaluation scripts require zero third-party packages. |
| **Python** | CPython 3.12 (`.\.venv\Scripts\python.exe`) | Locked runtime/test sets live under `requirements/locks/`. Core pure-stdlib evaluation harness requires zero third-party packages; optional ML baseline flags in `scripts/paper_ml_baseline_runner.py` (`--onnx-model-dir` requires `onnxruntime`; `--ollama-url` is loopback-only). |
| **Browser (optional, collection only)** | Chromium / Chrome | Not needed to reproduce evaluation harness or static draft checks. |
| **LaTeX (optional, PDF build)** | TeX Live 2025 (`pdflatex`, `bibtex`, `llncs.cls`, `splncs04.bst`, `booktabs`, `pgfplots`) | Needed only to compile `main_lncs.tex` into PDF. |
| **Network** | **Zero network required** for evaluation, dataset loading, and draft verification | Public datasets must be downloaded manually by the evaluator into a local directory. |

---

## 2. Provenance Stamp Policy: `SYNTHETIC_SMOKE_ONLY` vs. `FROZEN_EVAL` (`REAL_GOLD`)

`scripts/run_paper_experiments.py` stamps a mandatory `data_regime` certificate into **every** emitted JSON, CSV, TeX, and SVG/TikZ artifact (plus `provenance.json`):

| Certificate / Stamp | Trigger Condition | Permitted Use |
| :--- | :--- | :--- |
| **`SYNTHETIC_SMOKE_ONLY`** (`smoke_only: true`) | `--smoke-synthetic` | End-to-end pipeline verification, CI smoke checks, and AE "kick-the-tires" validation **only**. **NEVER cite, plot, or paste these numbers as empirical paper results.** |
| **`FROZEN_EVAL`** (`smoke_only: false`, representing the real frozen `REAL_GOLD` evaluation regime) | `--gold <gold.jsonl> --splits <splits.json> [...]` | Official experimental evaluation once backed by an immutable SHA-256-verified `gold.jsonl` and a zero-overlap `splits.json["leakage_audit"]` certificate (plus real model predictions / qrels). |

Reviewers can confirm any artifact's regime programmatically:
1. Check `provenance.json` → `data_regime` (`"FROZEN_EVAL"` vs. `"SYNTHETIC_SMOKE_ONLY"`) and `smoke_only` (`false` vs. `true`).
2. Check line 1 of every `.csv` (`# data_regime: ...`) and `.tex` (`% data_regime: ...`).
3. Confirm `scripts/verify_paper_draft.py` reports **zero** `SYNTHETIC_SMOKE_ONLY` leaks inside `docs/research/paper_draft/main_lncs.tex`.

---

## 3. Step-by-Step Reproduction Commands

All commands run from the repository root using an isolated virtual environment (never a personal browser profile or legacy tracked database).

### 3.1 Kick-the-Tires Smoke Verification (No External Data Needed)
```powershell
# 1. Automated unit & fixture test suites (research core, dataset loaders, readiness gate, pipeline, ML runner, e2e dry-run, benchmarks, draft verifier)
.\.venv\Scripts\python.exe -m pytest `
  scripts/tests/test_paper_research_core.py `
  scripts/tests/test_paper_datasets.py `
  scripts/tests/test_check_annotation_readiness.py `
  scripts/tests/test_paper_pipeline.py `
  scripts/tests/test_paper_ml_baseline_runner.py `
  scripts/tests/test_paper_e2e_dryrun.py `
  scripts/tests/test_benchmarks.py `
  scripts/tests/test_paper_draft.py -q

# 2. Pure-stdlib static verification of the LaTeX manuscript (double-blind, cite/ref, env/brace, smoke-leak checks; add --fail-on-tbd at final submission)
.\.venv\Scripts\python.exe scripts/verify_paper_draft.py

# 3. End-to-end synthetic smoke run (outputs strictly stamped SYNTHETIC_SMOKE_ONLY!; emits figures unless --no-figures)
.\.venv\Scripts\python.exe scripts/run_paper_experiments.py --smoke-synthetic --seed 42 --out-dir out/smoke_paper

# 4. Standalone figure regeneration from any emitted results.json
.\.venv\Scripts\python.exe scripts/paper_figures.py --results out/smoke_paper/results.json --out-dir out/smoke_paper/figures

# 5. Synthetic 10k-scale systems latency microbenchmark (separate from real ML inference!)
.\.venv\Scripts\python.exe scripts/run_benchmarks.py --scale 10000 --iterations 50 --json
```

### 3.2 Blind Annotation, IAA Gate, Gold Freeze & Zero-Leakage Splits (Private Real Corpus)
```powershell
# Step A: Export blind shards (strips channel, rule_cat, onnx_pred, curation, nutrition, label, label_provenance, digestion_override)
# Add --hide-url for URL-free text-only ablations.
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py export-blind `
  --input data/private/exported_items.jsonl --seed 42 --overlap 350 --overlap-ways 2 `
  --annotators a,b,c,d --out-dir data/private/blind_shards

# Step B: Compute pairwise Cohen's kappa, Fleiss' kappa, confusion matrix & blind adjudicate.jsonl
# Gate: pilot pairwise Cohen's kappa >= 0.75 on category before scaling to 1,500-2,000 items.
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py iaa `
  --inputs data/private/blind_shards/a.jsonl data/private/blind_shards/b.jsonl `
           data/private/blind_shards/c.jsonl data/private/blind_shards/d.jsonl `
  --out-dir data/private/iaa_report

# Step C: Merge base annotations + resolved adjudications + id_map.json into immutable SHA-256 gold.jsonl (+ gold.jsonl.summary.json)
# Always pass --id-map (omitting it after --hide-url drops url, domain_group, and canonical_url_hash!).
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py merge-gold `
  --base data/private/blind_shards/a.jsonl data/private/blind_shards/b.jsonl `
         data/private/blind_shards/c.jsonl data/private/blind_shards/d.jsonl `
  --adjudicated data/private/iaa_report/adjudicate_resolved.jsonl `
  --id-map data/private/blind_shards/id_map.json `
  --out data/private/gold.jsonl

# Step D: Emit zero-leakage grouped splits (repeat for --mode domain, neardup, temporal_group)
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py group-split `
  --gold data/private/gold.jsonl --ratios 0.5,0.2,0.3 --mode domain --seed 42 `
  --jaccard-threshold 0.70 --out data/private/splits_domain.json

# Step E: Run Go/No-Go readiness gate (exit 0=ready, 1=blocked, 2=missing/corrupt/invalid input)
.\.venv\Scripts\python.exe scripts/check_annotation_readiness.py `
  --gold data/private/gold.jsonl `
  --splits data/private/splits_domain.json `
  --iaa-report data/private/iaa_report/iaa_summary.json `
  --min-kappa 0.75 --min-items 100 --min-class-count 5 --max-chars 1000 `
  --out data/private/readiness_report.json
```
Optional `check_annotation_readiness.py` flag: `--min-split-items` (default `10` when `--min-items >= 50`, else `--min-class-count`). The gate enforces bilingual `zh`+`en` coverage, non-empty `text <= --max-chars`, unique `doc_uid`, matching `gold_sha256`, passing leakage certificate, pairwise Cohen's κ and Fleiss' κ on `category`, and per-class counts overall and per non-empty split. Verify `splits_domain.json["leakage_audit"]` reports `0` cross-split overlaps across `doc_uid`, `canonical_url_hash`, `content_hash`, `neardup_component_id`, and (for `domain` mode) `domain_group`. **Never commit `data/private/` or `id_map.json`!**

### 3.3 Full Frozen Evaluation Run (`FROZEN_EVAL`)
```powershell
.\.venv\Scripts\python.exe scripts/run_paper_experiments.py `
  --gold data/private/gold.jsonl `
  --splits data/private/splits_domain.json `
  --predictions-dir data/private/predictions `
  --qrels data/private/qrels.json `
  --seed 42 --n-resamples 2000 --emit-figures `
  --out-dir out/paper_run_domain
```
Optional routing file flags: `--tier1-file <file>` and `--tier2-file <file>` (filename in `--predictions-dir` or path; required when multiple `tier1*.jsonl` / `tier2*.jsonl` candidates exist).
Expected outputs under `out/paper_run_domain/`:
- `provenance.json` and `results.json`
- `tables/`: `classification.{csv,tex}`, `extraction_slices.{csv,tex}` (stored under `results["classification"]["extraction_slices"]`, not `results["tables"]`), `calibrators.{csv,tex}`, `stratified_calibration.{csv,tex}`, `risk_control.{csv,tex}`, `routing_policies.{csv,tex}`, `routing_pareto.{csv,tex}`, `retrieval.{csv,tex}`, `rrf_ablation.{csv,tex}` (adds a `cc_tmm_fusion` row when `rrf_ablation.cc_tmm` supplies explicit `theoretical_mins` — negate SQLite FTS5 `bm25()` scores before supplying `m_t = 0.0`)
- `figures/`: `reliability_diagram.{svg,tex}`, `risk_coverage.{svg,tex}`, `routing_pareto.{svg,tex}`, `retrieval_ablation.{svg,tex}`
- Key Round 10–12 diagnostics in `results.json`:
  - `routing_pareto.{apgr_by_policy, cpt_by_policy, delta_ibc_by_policy, efficiency_diagnostics}` (`apgr_none_reasons`, `delta_ibc_none_reasons`, `delta_ibc_by_budget`, `cpt_targets: [0.5, 0.8]`, `by_metric`, `honesty_note`).
  - `retrieval.details.rrf_ablation.{cc_tmm, fusion_diagnostics}` (`fusion_diagnostics.methods.{rrf_base, rrf_full, linear_fusion, cc_tmm}.<metric>.{fusion_tax_pct, hurt_query_rate}`; missing/empty-fusion queries are counted in `n_skipped` without zero imputation).

Staged manuscript companion assets under `docs/research/paper_draft/` (not yet integrated into `main_lncs.tex` or `references.bib`, which remain untouched with `\TBD{...}` placeholders):
- `fig1_teaser_concept.svg` & `fig1_teaser_print.svg` — conceptual Figure 1 architecture SVGs (no empirical curves plotted): wide schematic (`960×320`) and print-legible stacked edition (`600×320`, `6.34–7.49 pt` at LNCS `12.2 cm`).
- `algorithm1_gated_intake.tex` — standalone `Cal-Gate` Algorithm 1 snippet using unified collision-free notation.
- `tables_booktabs_preview.tex` — standalone LNCS `12.2 cm` `booktabs` Tables 1–5 preview (zero `\resizebox`, unified notation, `\TBD{--}` placeholders only).
- `missing_refs_verified_candidates.bib` — 14 verified staging BibTeX candidates (`9 verified_complete`, `5 verified_preprint`, including `fox1994combination` for `CombSUM`/`CombMNZ` separate from `bruch2023fusion` CC/TMM).
- `TOP_VENUE_WRITING_BLUEPRINT.md` — owner-review editorial and structural blueprint.
- `PHASE1_MERGE_CHECKLIST.md` — VS Code handoff guide covering owner decisions, merge order, experiment gates, and metric specs.

---

## 4. `provenance.json` Schema & Hardware Specification

Every experiment run emits `provenance.json` containing cryptographic hashes and runtime hardware details:

```json
{
  "data_regime": "FROZEN_EVAL | SYNTHETIC_SMOKE_ONLY",
  "smoke_only": false,
  "banner": "<human-readable regime notice>",
  "started_at_utc": "<ISO-8601 UTC timestamp>",
  "wall_clock_sec": 0.0,
  "seed": 42,
  "n_resamples": 2000,
  "baseline_model": "<model stem>",
  "baseline_engine": "<engine name>",
  "primary_calibration_model": "<model stem or null>",
  "temperature_t1_used": 1.0,
  "git_sha": "<40-char commit SHA or null>",
  "git_dirty": false,
  "python": "3.12.x",
  "sqlite": "3.x.x",
  "numpy_version": "<version or null>",
  "os": "<platform.platform()>",
  "cpu": "<platform.processor() or machine>",
  "cpu_count": 0,
  "inputs_sha256": { "<input path>": "<64-hex SHA-256>" },
  "artifacts_sha256": { "<relative output path>": "<64-hex SHA-256>" }
}
```

When reporting latency or footprint in the camera-ready paper, supplement `provenance.json` with: physical RAM (GiB), CPU base/boost model string, storage type (NVMe/SSD), Chrome version, ONNX Runtime version (if active), and exact power mode (plugged-in vs. battery). Always separate synthetic fixture latency (`scripts/run_benchmarks.py`) from real model-inference timing.

---

## 5. Zero-Network Public Dataset Loaders, Licenses & Proxy Disclaimers

All loaders in `scripts/paper_datasets/` are pure-stdlib, local-path-only parsers (`--input-path <local_dir>`, optional `--max-chars 1000`, `--out <output.jsonl>`). **Never download or commit public corpora inside the repository.** Each loader emits dual labels (`native_label` + conservative `mapped_7_label` with unmapped classes as `None`), deterministic SHA-256 manifests (excluding wall-clock timestamps), and runtime license/proxy notices:

| Loader Script | Dataset (`references.bib`) | License / Terms Reminder | Proxy / Taxonomy Disclaimer |
| :--- | :--- | :--- | :--- |
| `load_thucnews.py` | `THUCNews` (`sun2016thuctc`) | Academic research use only; verify terms at `http://thuctc.thunlp.org/` before redistribution. | Native Chinese news folders preserved; unmapped classes stay `None`. |
| `load_tnews.py` | `CLUE TNEWS` (`xu2020clue`) | Research use per CLUE repository terms; verify upstream license before redistribution. | Short-headline 15-class native taxonomy; stresses synthetic 1{,}000-char truncation. |
| `load_ag_news.py` | `AG News` (`zhang2015agnews`) | Non-commercial research use only; verify original source terms. | Native 4-class `{World, Sports, Business, Sci/Tech}` reported separately from mapped-7. |
| `load_bbc_news.py` | `BBC News` (`greene2006bbc`) | Non-commercial research use only; attribute BBC & Greene/Cunningham (ICML 2006). | Native 5-class; `tech` left `None` (blends `News`, `Learning`, and `Tools`). |
| `load_20newsgroups.py` | `20 Newsgroups` (`lang1995newsweeder`) | Research use only (Usenet archive via UCI/qwone); strip PII headers when publishing derivatives. | 20 Usenet groups; forum discussion differs structurally from web articles. |
| `load_chnsenticorp.py` | `ChnSentiCorp` (`tan2008chnsenticorp`) | Academic research use only; verify distribution terms of local copy. | **Sentiment-only** (`0=Negative`, `1=Positive`); `mapped_7_label=None` for all rows. |
| `load_tenrec_proxy.py` | `Tenrec` (`yuan2022tenrec`) | Academic non-commercial research use only; review official Tencent dataset terms. | **ENGAGEMENT PROXY ONLY**: recommender-feed signals (`click`, `like`, `share`, `follow`, etc.) — **NOT** browser active tab dwell time, **NOT** browser scroll depth, **NOT** comprehension! |
| `load_mind_proxy.py` | `MIND` (`wu2020mind`) | Microsoft Research license — academic non-commercial research use only (`https://msnews.github.io/`). | **CLICK-ONLY PROXY — NO DWELL TIME**: impressions + binary clicks only; **zero** dwell time, **zero** scroll percentage, **zero** reading depth! |

Example invocation (always use `-m` — package-relative imports fail if invoked directly as `scripts/paper_datasets/load_*.py`):
```powershell
.\.venv\Scripts\python.exe -m scripts.paper_datasets.load_ag_news `
  --input-path data/public/ag_news --max-chars 1000 --out out/public_ag_news.jsonl
```
Optional flags across all 8 loaders: `--no-truncate`, `--limit <N>`, `--manifest-out <path.json>`. Note: `truncate_chars(text, max_chars=1000)` flags records with `truncated: true` to mark *synthetic truncation* separately from real DOM `js_shell`/`paywall`/`boilerplate` failures.

---

## 6. Security & Anonymity Checklist Before Packaging an AE Archive

- [ ] No personal SQLite databases, browsing URLs, `id_map.json`, or `data/private/` files included.
- [ ] No downloaded public corpora included.
- [ ] No capability keys, tokens, credentials, or `.env` files included.
- [ ] No temporary browser profiles, screenshots containing personal tabs, or diagnostic dumps included.
- [ ] `scripts/verify_paper_draft.py` passes with exit code `0`.
- [ ] All real tables in the camera-ready archive carry `data_regime: "FROZEN_EVAL"` with matching SHA-256 hashes in `provenance.json`.
