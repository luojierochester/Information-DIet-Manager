# Information Diet Manager — Research Paper Protocol (Route B, 70/30)

> **Status**: Active Research Protocol (no real human-annotated dataset, trained weights, or empirical paper results are committed yet). All automated checks and `--smoke-synthetic` outputs in this repository are strictly stamped `SYNTHETIC_SMOKE_ONLY` or regression fixtures.
> **Founding Principle Alignment**: *"Manage the information you take in every day just like you manage your diet."* (`AGENTS.md`). The paper investigates **local-first nutritional quality measurement, calibrated abstention, and bilingual retrieval** — never productivity policing or topic-bias scoring.

---

## 1. Target Venues & Verified Deadlines

| Venue | Cycle / Round | Deadline | Verification Status | Fit |
| :--- | :--- | :--- | :--- | :--- |
| **`APWeb-WAIM 2027`** | Round 1 | **`2027-03-09`** | Verified target | Strong fit for applied web/IR + local-first systems & Chinese-English bilingual evaluation (early stretch target if pilot finishes ahead of schedule). |
| **`APWeb-WAIM 2027`** | Round 2 | **`2027-05-14`** | Verified target (**Primary**) | Primary submission window aligned with the `2027-02-01` – `2027-05-10` execution schedule below. |
| **`CIKM 2027`** | Full/Short | **`2027-05-21..23` (est., TBD)** | Estimated (verify official CFP) | Strong backup/parallel candidate if strong public-dataset + dwell-log evidence completes before mid-May. |
| **`WISE 2027`** | Main Track | **`2027-07-31`** | Verified target (**Fallback**) | Full backup window allowing extended multi-annotator scale-up, longitudinal cohort study, and revision rounds. |

---

## 2. Route B Spine (70% Method & Evidence / 30% Artifact & Systems)

Instead of pitching a broad "all-in-one app demo" (high rejection risk), the paper adopts a **70/30 Route B spine**:

- **70% Core Empirical & Methodological Contribution**:
  - Formalizing **noise-aware, calibrated selective classification and adaptive routing** for local bilingual web streams under realistic extraction degradation (`ok` vs `boilerplate`, `js_shell`, `paywall`, `truncated`).
  - Evaluating **zero-leakage cross-domain, near-duplicate, and temporal generalization** on paired public benchmarks plus a rigorously double-annotated 1,500–2,000-item bilingual web corpus.
  - Auditing **zero-download cross-lingual (`ZH ↔ EN`) hybrid retrieval** with strict metric separation (`Recall@k` vs `Hit@k`, `MRR@k`, `nDCG@k`), token-overlap checks, and paired statistical testing.
- **30% Local-First Open-Source Artifact & Systems Grounding**:
  - Privacy-preserving SQLite WAL + disposable FTS5 sidecar architecture (`<55 MiB` at 10k items / 40k visits, single-digit-ms steady-state retrieval), explicit missing-data semantics, and human-in-the-loop priority-0 taste curation (`POST /curation/item`).
  - Reproducible evaluation harness (`scripts/paper_annotation_tools.py`, `scripts/run_paper_experiments.py`, `scripts/run_benchmarks.py`) with SHA-256 dataset freezing, leakage certificates, and `booktabs` LaTeX generation.

---

## 3. Research Questions (RQ1–RQ3)

- **RQ1 — Calibration & Selective Prediction Under Noisy Extraction**:
  *How well do post-hoc probability calibration (temperature scaling, Platt scaling) and selective abstention (MSP, margin, entropy, extraction-status gating) control classification error on local bilingual web pages — especially when comparing clean (`ok`) prose against `boilerplate`/`js_shell`/`paywall`/`truncated` captures?*
  - Primary metrics: Macro-F1, Accuracy, ECE, Brier score, NLL, **AURC**, and Accuracy/F1 at fixed coverages (`0.5, 0.7, 0.8, 0.9, 1.0`) with stratified bootstrap 95% CIs.
- **RQ2 — Non-Trivial Adaptive Routing vs. Matched-Budget Baselines**:
  *Does confidence- and extraction-aware adaptive routing (cheap rule/lexical gate → compact local ONNX classifier → calibrated abstention / optional local LLM) strictly dominate naive cascading and single-tier baselines along the accuracy–latency–abstention Pareto frontier under matched compute budgets?*
  - Primary metrics: End-to-end Macro-F1, risk-coverage curve, P50/P95 per-item CPU latency, abstention/escalation fraction, and paired McNemar / bootstrap significance vs single-tier and random/uncalibrated cascade baselines (Holm-Bonferroni adjusted across comparisons).
- **RQ3 — Cross-Lingual Cold-Start Hybrid Retrieval & Overlap Auditing**:
  *In a zero-download local archive, how do lexical BM25 (`fts`), hashed chargram vectors (`chargram-v1`), bilingual concept subspace embeddings (`semantic` / `hybrid-concept-v2`), calibrated RRF (`hybrid`), and optional dense multilingual baselines compare on strict `ZH ↔ EN` cross-lingual vs monolingual retrieval once URL/text token overlaps are audited and multi-relevant queries distinguish true `Recall@k` from `Hit@k`?*
  - Primary metrics: `Recall@5`, `Recall@10`, `Hit@5`, `Hit@10`, `MRR@10`, `nDCG@10`, cross-lingual vs monolingual slices, paired bootstrap 95% CIs, and zero-overlap audit reports.

---

## 4. Reviewer-Trap Mitigation Matrix

| # | Reviewer Trap | Failure Mode | Concrete Mitigation in This Protocol |
| :-: | :--- | :--- | :--- |
| 1 | **拼盘感 (Grab-bag / Frankenstein system)** | Reviewers see unrelated widgets (extension + classifier + sentiment + FTS + LLM + UI) stitched together without a thesis. | Anchor every section to **one unified problem**: *reliable, low-cost, privacy-preserving information-intake understanding on noisy local web streams*. Keep UI/constellation/packaging strictly in a brief Artifact/Deployment subsection; move secondary widgets out of main claims. |
| 2 | **Reading-depth authenticity** | Reviewers reject raw `active_dwell_ms` or `max_scroll_pct` as naive proxies (background tabs, fast scroll-skimming, video playback, or short poems misread as shallow). | Frame attention metrics strictly as **observable behavioral signals** with explicit confounder filtering (visibility/focus gating, idle timeout, content-length normalization), validate against human-judged reading-depth rubrics or **public dwell/click logs** (Section 6), and never claim cognitive comprehension from timer thresholds alone. |
| 3 | **Trivial cascading** | Reviewers dismiss "rules → ONNX → LLM" as textbook engineering with no algorithmic insight or fair baseline. | Compare against **calibrated single-tier baselines, temperature-scaled MSP/entropy/margin gating, extraction-aware routing, and matched-budget cost-accuracy Pareto curves**. Report oracle upper bounds, per-tier escalation error decomposition, and Holm-adjusted significance tests — never claim wins without isolating calibration/abstention gains. |
| 4 | **Generalization of 1.5k–2k set** | Reviewers reject conclusions drawn solely from a small self-collected student browsing corpus (selection bias, domain skew, circular rules). | (a) Pair with **public benchmarks** (`THUCNews`, `ChnSentiCorp`, `AG News`, plus public click/dwell logs — Section 6); (b) enforce **zero-leakage grouped splits** (`domain`, `neardup`, `temporal_group`) with a machine-verifiable leakage certificate; (c) blind human annotation (`κ ≥ 0.75` gate, `ANNOTATION_MANUAL.md`); (d) disclose rule-lexicon circularity & synthetic fixture limits explicitly. |

---

## 5. Zero-Leakage Dataset & Split Protocol

1. **Privacy & Consent**:
   - Opt-in participation only; local PII scrubbing removes auth/login, search-query, internal/LAN, and credential-bearing URLs (aligned with `src/hyh/training_export.py` filters: `exclude_internal`, `exclude_auth_pages`, `exclude_search_pages`).
   - Personal raw URLs and `id_map.json` **never** enter git or public release bundles; publish only anonymized hashes, reproducible scripts, and permitted public-dataset scripts.
2. **Blind Double Annotation**:
   - Follow [`ANNOTATION_MANUAL.md`](./ANNOTATION_MANUAL.md) v1.0 strictly: strip `channel`, `rule_cat`, `onnx_pred`, `curation`, `nutrition`, `label`, `label_provenance`, and `digestion_override`.
   - 50-item pilot gate targeting **`Cohen's κ ≥ 0.75`** on pairwise `category` before scaling to 1,500–2,000 items (`overlap = 350` double-annotated across 4 annotators).
   - Freeze `gold.jsonl` with SHA-256 dataset hash and summary sidecar via `scripts/paper_annotation_tools.py merge-gold`.
3. **Grouped Zero-Leakage Splits (`group-split`, ratios `0.5 / 0.2 / 0.3` = train/cal/test)**:
   - **Connected-component grouping**: Two items are merged into the same atomic group if ANY of the following hold:
     1. Same normalized registrable domain (`eTLD+1`, matching `domain_group` semantics in `training_export.py`).
     2. Same canonical URL hash (`url_hash`, or canonicalized scheme/host/path/sorted non-tracking query SHA-256).
     3. Same non-empty content hash (`content_hash`, or normalized text SHA-256).
     4. Near-duplicate text: character 5-gram **Jaccard similarity `≥ 0.70`** (computed via inverted posting-index pruning for exact deterministic components).
   - **Split modes**:
     - `domain`: atomic groups by registrable domain + URL/content hash + near-dup components, greedy stratified by `category` and `lang`.
     - `neardup`: atomic groups by URL/content hash + near-dup components (allowing same domain across splits to isolate domain shift vs duplication — clearly flagged in metadata).
     - `temporal_group`: chronological windows over atomic groups (respecting component boundaries so no near-dup or domain group leaks across time cutoffs).
   - **Leakage Audit Certificate**: Emitted inside `splits.json["leakage_audit"]`, verifying **`0` cross-split overlap** on `doc_uid`, `canonical_url_hash`, `content_hash`, `neardup_component_id`, and (for `domain` mode) `domain_group`.

---

## 6. Public Dataset Pairing Plan

To prevent overfitting to a 1.5k–2k opt-in web corpus, every primary classification/sentiment/dwell claim is paired with established public datasets (scripts/loaders kept separate from tracked repo data; **never** commit downloaded datasets):

| Task / Aspect | Public Dataset(s) | Purpose |
| :--- | :--- | :--- |
| **ZH 7-class / topic classification** | **`THUCNews`** (mapped subset; document explicit label-mapping table + residual categories) | External generalization, scaling curves, zero-shot vs few-shot calibration, avoiding circular rule lexicons. |
| **EN topic classification** | **`AG News`** (4-class mapped evaluation + separate OOD stress test) | English generalization and cross-domain calibration (ECE / AURC) under domain shift. |
| **ZH sentiment polarity** | **`ChnSentiCorp`** (`Positive` / `Negative`; report 2-class vs 3-class mapping clearly) | Independent sentiment calibration & negation/irony robustness outside internal fixtures. |
| **Dwell / click / reading-depth validation** | **Public click/dwell logs** (e.g., MIND / Tianchi / Microsoft/Yahoo-style public reading/dwell benchmarks selected during data prep — verify license & terms before download) | External sanity check for dwell/engagement proxies without relying purely on self-collected extension telemetry. |

> **Mapping rule**: Whenever public labels differ from IDM's 7 canonical categories (`Entertainment`, `Learning`, `News`, `Other`, `Shopping`, `Social`, `Tools`), report **native-taxonomy evaluation** separately alongside any coarse mapped transfer table so label-mapping artifacts are never hidden.

---

## 7. 4-Person Authorship & Schedule (`2027-02-01` – `2027-05-10`)

### Suggested 4-Person Ownership (Alphabetical / Contribution-Adjusted at Submission)
- **Author A — Research Core & Statistics** (corresponds to Dept 1): calibration (`paper_calibration.py`), paired statistics & Holm correction (`paper_stats.py`), retrieval evaluation & overlap auditing (`paper_retrieval_eval.py`), adaptive routing (`adaptive_routing.py`).
- **Author B — Data Pipeline, Annotation Chair & Reproducibility** (corresponds to Dept 2): blind export/IAA/adjudication/splits CLI (`paper_annotation_tools.py`), experiment runner & LaTeX table generator (`run_paper_experiments.py`), benchmark suite (`run_benchmarks.py`), `ANNOTATION_MANUAL.md` / `PAPER_PROTOCOL.md`.
- **Author C — Runtime ML & Public Benchmarks** (corresponds to Dept 3): ONNX classifier/embedding export & inference baselines, `training_export.py` research metadata, `THUCNews`/`ChnSentiCorp`/`AG News` & dwell-log loaders.
- **Author D — Systems Artifact, Extension Collection & Visualization** (corresponds to Depts 4–5): privacy-preserving opt-in collector, latency/memory/footprint profiling at 10k+ scale, artifact packaging, paper figures & writing polish.

### Milestone Timeline (`2027-02-01` – `2027-05-10` → APWeb-WAIM Round 2 `2027-05-14`)

| Dates | Milestone | Exit Gate |
| :--- | :--- | :--- |
| **`2027-02-01` – `2027-02-14`** | Protocol freeze, PII scrub dry-run, 50-item pilot calibration (all 4 annotators). | `Cohen's κ ≥ 0.75` on `category`; manual updated to `v1.1` if needed. |
| **`2027-02-15` – `2027-03-07`** | Full 1,500–2,000 item blind annotation (`overlap = 350`) + adjudication + freeze `gold.jsonl`; public dataset loaders ready. *(Optional Round 1 Go/No-Go check on `2027-03-05` for `2027-03-09`.)* | Immutable `gold.jsonl` + SHA-256 + `splits.json` leakage certificate (`0` overlaps). |
| **`2027-03-08` – `2027-03-28`** | Train/calibrate baselines (rules, TF-IDF/Linear, compact ONNX, multilingual dense retrieval); run RQ1–RQ3 experiments across `domain`, `neardup`, and `temporal_group` splits + public datasets. | Complete `provenance.json`, CSV/TeX tables with 95% CIs & Holm tests. |
| **`2027-03-29` – `2027-04-18`** | Ablations (extraction-status slices, `--hide-url` ablation, matched-budget Pareto curves, public dwell-log validation), error analysis, and draft manuscript v1. | Full draft with zero TBD numbers; every claim traced to a table/script hash. |
| **`2027-04-19` – `2027-05-03`** | Internal red-team review against the 4 reviewer traps (Section 4); re-run missing checks; polish figures, limitations, and ethics/privacy statement. | Clean artifact reproduction from fresh temp directory. |
| **`2027-05-04` – `2027-05-10`** | Camera-ready formatting, citation audit, artifact anonymity check, final sign-off by all 4 authors. | Ready to submit for **`APWeb-WAIM 2027` Round 2 (`2027-05-14`)** (and buffer for `CIKM 2027` est. `2027-05-21..23` / `WISE 2027` `2027-07-31`). |

---

## 8. Exact Reproduction CLI Commands

### 8.1 Annotation, IAA, Freezing & Zero-Leakage Splits
```powershell
# 1. Blind export with stratified overlap across 4 annotators (strips leaked labels/rules)
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py export-blind `
  --input data/private/exported_items.jsonl --seed 42 --overlap 350 `
  --annotators a,b,c,d --out-dir data/private/blind_shards

# 2. Compute pairwise Cohen's kappa, multi-annotator Fleiss' kappa, confusion matrix & blind adjudicate.jsonl
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py iaa `
  --inputs data/private/blind_shards/a.jsonl data/private/blind_shards/b.jsonl `
           data/private/blind_shards/c.jsonl data/private/blind_shards/d.jsonl `
  --out-dir data/private/iaa_report

# 3. Merge base annotations + adjudicated tie-breaks into immutable SHA-256 gold.jsonl
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py merge-gold `
  --base data/private/blind_shards/a.jsonl,data/private/blind_shards/b.jsonl,data/private/blind_shards/c.jsonl,data/private/blind_shards/d.jsonl `
  --adjudicated data/private/iaa_report/adjudicate_resolved.jsonl `
  --out data/private/gold.jsonl

# 4. Create zero-leakage grouped splits + leakage audit certificate
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py group-split `
  --gold data/private/gold.jsonl --ratios 0.5,0.2,0.3 --mode domain --seed 42 `
  --out data/private/splits_domain.json
```

### 8.2 Experiment Runner & LaTeX Tables
```powershell
# End-to-end synthetic smoke test (strictly stamped SYNTHETIC_SMOKE_ONLY in EVERY output!)
.\.venv\Scripts\python.exe scripts/run_paper_experiments.py --smoke-synthetic --seed 42 --out-dir out/smoke_paper

# Real experiment run (once frozen gold.jsonl, splits, model predictions & qrels exist)
.\.venv\Scripts\python.exe scripts/run_paper_experiments.py `
  --gold data/private/gold.jsonl `
  --splits data/private/splits_domain.json `
  --predictions-dir data/private/predictions `
  --qrels data/private/qrels.json `
  --seed 42 --out-dir out/paper_run_domain
```

### 8.3 Regression Benchmark Suite & Automated Pipeline Tests
```powershell
# Synthetic regression fixture + 10k-scale latency harness
.\.venv\Scripts\python.exe scripts/run_benchmarks.py --scale 10000 --iterations 50 --json

# Automated unit & smoke tests (strictly isolated synthetic temp dirs)
.\.venv\Scripts\python.exe -m pytest scripts/tests/test_paper_pipeline.py scripts/tests/test_benchmarks.py -q
```
