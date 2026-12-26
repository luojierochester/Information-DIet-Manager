# Information Diet Manager — Research Paper Protocol (Calibrated Evidence Gating)

> **Status**: Active Research Protocol (**no real human-annotated dataset, trained weights, or empirical paper results are committed yet**). All automated checks and `--smoke-synthetic` outputs in this repository are strictly stamped `SYNTHETIC_SMOKE_ONLY` or regression fixtures.
> **Founding Principle Alignment**: *"Manage the information you take in every day just like you manage your diet."* (`AGENTS.md`). The paper investigates **local-first nutritional quality measurement, calibrated abstention, and bilingual retrieval** — never productivity policing or topic-bias scoring.
> **Companion Docs**: [`references.bib`](./references.bib) (verified BibTeX), [`RELATED_WORK_AND_CITATIONS.md`](./RELATED_WORK_AND_CITATIONS.md) (calibrated evidence gating positioning matrix), [`ANNOTATION_MANUAL.md`](./ANNOTATION_MANUAL.md) (blind annotation rubric v1.0), [`ARTIFACT_EVALUATION.md`](./paper_draft/ARTIFACT_EVALUATION.md) (AE & reproducibility guide), and staged drafting/review assets under `docs/research/paper_draft/` ([`TOP_VENUE_WRITING_BLUEPRINT.md`](./paper_draft/TOP_VENUE_WRITING_BLUEPRINT.md), [`PHASE1_MERGE_CHECKLIST.md`](./paper_draft/PHASE1_MERGE_CHECKLIST.md), [`fig1_teaser_concept.svg`](./paper_draft/fig1_teaser_concept.svg), [`fig1_teaser_print.svg`](./paper_draft/fig1_teaser_print.svg), [`algorithm1_gated_intake.tex`](./paper_draft/algorithm1_gated_intake.tex), [`tables_booktabs_preview.tex`](./paper_draft/tables_booktabs_preview.tex), [`missing_refs_verified_candidates.bib`](./paper_draft/missing_refs_verified_candidates.bib)). `main_lncs.tex` and `references.bib` remain untouched pending owner review and frozen real-data runs.

---

## 1. Target Venues & Verified Deadlines (2027)

| Venue | Location | Format & Review | Round / Deadline | Verification Status | Fit |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`APWeb-WAIM 2027`** | Guiyang, China | ≤15 pp LNCS, double-blind | Round 1: **`2027-03-09`** | Verified target | Early stretch target for applied web/IR + local-first bilingual systems if pilot & public benchmarks finish ahead of schedule. |
| **`APWeb-WAIM 2027`** | Guiyang, China | ≤15 pp LNCS, double-blind | Round 2: **`2027-05-14`** | Verified target (**Primary**) | Primary submission window aligned with the `2027-02-01` – `2027-05-10` execution schedule below. |
| **`WISE 2027`** | Hangzhou, China | ≤15 pp LNCS, double-blind | Main Track: **`2027-07-31`** | Verified target (**Fallback**) | Full backup window supporting extended multi-annotator scale-up, longitudinal cohort study, and revision rounds. |
| **`CIKM 2027`** | Sydney, Australia | Hist. ACM `sigconf` 9 pp + unlimited refs (verify CFP) | **CFP TBD** | Venue verified; deadline TBD | Parallel/stretch candidate if strong public-dataset + engagement-proxy evidence completes ahead of CFP release. |

---

## 2. Unified Thesis: Calibrated Evidence Gating

Instead of pitching a broad "all-in-one app demo" (high rejection risk), the paper adopts a unified **calibrated evidence gating** thesis — jointly governing noisy web intake and leakage-safe personal re-finding — grounded in a local-first artifact:

- **Core Empirical & Methodological Contribution (Intake & Re-Finding Gating)**:
  - Formalizing **noise-aware, calibrated selective classification and adaptive routing** for local bilingual web streams under realistic extraction degradation (`ok` vs `boilerplate`, `js_shell`, `paywall`, `truncated`).
  - Evaluating **zero-leakage cross-domain, near-duplicate, and temporal generalization** on paired public benchmarks (Section 6) plus a rigorously double-annotated 1,500–2,000-item bilingual web corpus.
  - Auditing **zero-download cross-lingual (`ZH ↔ EN`) hybrid retrieval** with strict metric separation (`Recall@k` vs `Hit@k`, `MRR@k`, `nDCG@k`), fusion ablations (`RRF`, linear, `CombSUM`, `CombMNZ`), temporal-decay priors (strictly pre-query), token-overlap checks, and paired statistical testing.
- **Local-First Open-Source Artifact & Systems Grounding**:
  - Privacy-preserving SQLite WAL + disposable FTS5 sidecar architecture (`<55 MiB` target budget at 10k items / 40k visits, single-digit-ms steady-state retrieval), explicit missing-data semantics, and human-in-the-loop priority-0 taste curation (`POST /curation/item`).
  - Reproducible evaluation harness (`scripts/paper_annotation_tools.py`, `scripts/check_annotation_readiness.py`, `scripts/paper_calibration.py`, `scripts/paper_retrieval_eval.py`, `scripts/paper_stats.py`, `scripts/paper_ml_baseline_runner.py`, `scripts/paper_figures.py`, `scripts/run_paper_experiments.py`, `scripts/run_benchmarks.py`, `scripts/verify_paper_draft.py`, and local-only `scripts/paper_datasets/` loaders) with SHA-256 dataset freezing, leakage certificates, and `booktabs` LaTeX generation.

---

## 3. Research Questions (RQ1–RQ3)

- **RQ1 — Multi-Calibrator Uncertainty & Selective Risk Control Under Noisy Extraction**:
  *How well do post-hoc probability calibrators — Temperature scaling, Vector scaling, Matrix scaling, Dirichlet calibration (`kull2019dirichlet`), Platt scaling (`platt1999probabilistic`), Isotonic regression (`zadrozny2002transforming`), and Scaling-Binning calibration (`kumar2019verified`) — paired with uncertainty/OOD scoring (MSP, margin, entropy, **free-energy gating** `liu2020energy`, and extraction-status gating) control classification error on local bilingual web pages, especially when comparing clean (`ok`) prose against `boilerplate`/`js_shell`/`paywall`/`truncated` captures?*
  - **Risk-control distinction**: Benchmark **Conformal Risk Control (CRC)** (`angelopoulos2024crc`, finite-sample guarantee *only* for monotone bounded losses under exchangeability) separately from **Learn then Test (LTT)** (`angelopoulos2025ltt`) and **Selective Risk Control / SGR** (`geifman2017selective`) for non-monotone or conditional singleton risk targets. **Selective CRC (SCRC, `arXiv:2512.12844v2`)** (`xu2025scrc`) is scoped as a **future set-valued conformal prediction-set extension** (Stage 1 selection $S_{\lambda_1}(X)$, Stage 2 nested prediction sets $C_{\lambda_2}(X)$): locking $|C(X)| \equiv 1$ collapses SCRC to SGR/LTT, and SCRC-I's union-bound margin $\sqrt{\frac{1}{2n}\ln\frac{4|\Lambda_1||\Lambda_2|}{\delta}}$ requires large calibration splits ($n \gtrsim 700\text{–}2{,}250$ depending on grid size), making it suitable for large public benchmarks (`THUCNews`, `AG News`, `TNEWS`) rather than tiny splits.
  - Primary metrics: Macro-F1, Accuracy, ECE, adaptive ECE, MCE (`nixon2019measuring`), Brier score (`brier1950verification`), NLL, **AURC**, and Accuracy/F1 at fixed coverages (`0.5, 0.7, 0.8, 0.9, 1.0`) with stratified bootstrap 95% CIs.
  - *Implementation note*: `scripts/paper_calibration.py` implements temperature scaling (`fit_temperature_scaling`), vector scaling (`fit_vector_scaling`), matrix scaling (`fit_matrix_scaling`), Dirichlet calibration (`fit_dirichlet_calibration`), Platt OvR (`fit_platt_ovr`), isotonic OvR (`fit_isotonic_ovr`), scaling-binning (`fit_scaling_binning`), Tier-0 rule priors, `energy` gating (with `src/hyh/adaptive_routing.py`), CRC (`fit_crc_threshold`), LTT (`fit_ltt_conditional_risk_threshold`), NLL, Brier, ECE/adaptive ECE/classwise ECE/debiased ECE-L2/MCE, AURC/risk–coverage curves, cascade router gain, and Pareto analysis. Future set-valued **SCRC** (`xu2025scrc`) and real empirical/human benchmark runs remain pending.

- **RQ2 — Non-Trivial Adaptive Routing vs. Matched-Budget Baselines**:
  *Does confidence-, energy-, and extraction-aware adaptive routing (Tier-0 rule/lexical gate → Tier-1 compact local ONNX classifier → calibrated abstention / optional local LLM) strictly dominate naive cascading and single-tier baselines along the accuracy–latency–abstention Pareto frontier under matched local CPU budgets?*
  - Positioning vs. cloud LLM routers: `chen2024frugalgpt`, `ding2024hybridllm`, `aggarwal2024automix`, `ong2025routellm`, `dekoninck2025unified`, `valkanas2025c3po` (see [`RELATED_WORK_AND_CITATIONS.md`](./RELATED_WORK_AND_CITATIONS.md)).
  - Primary metrics: End-to-end Macro-F1, risk–coverage curve, P50/P95 per-item CPU latency, abstention/escalation fraction, RouteLLM **`apgr`** (Average Performance Gap Recovered) and **`cpt`** (Call-Performance Threshold, default `cpt_targets = [0.5, 0.8]`; `ong2025routellm`), AutoMix **`delta_ibc`** (`Delta_IBC` %, `aggarwal2024automix`), and Holm-Bonferroni adjusted (`holm1979`) plus Benjamini-Hochberg (`q_bh`) significance using **McNemar's test** (`mcnemar1947`) for binary correctness, **Wilcoxon signed-rank test** (`wilcoxon1945`) for continuous per-item/per-query paired deltas, exact-discrete **paired permutation** (`phipson2010perm`), and paired bootstrap CIs (`dror2018hitchhiker`).
  - *Implementation note*: `scripts/paper_calibration.py` implements `apgr`, `cpt`, and `delta_ibc` (wired into `scripts/run_paper_experiments.py` under `routing_pareto.{apgr_by_policy, cpt_by_policy, delta_ibc_by_policy, efficiency_diagnostics}` with explicit `apgr_none_reasons` / `delta_ibc_none_reasons` and `delta_ibc_by_budget`; `apgr` returns `None` for `<2` distinct `t2_rate` values, `cpt` returns `None` for unreachable targets, and `delta_ibc` returns `None` — never `0.0` — when `method_cost <= weak_cost`, `strong_cost <= weak_cost`, or `strong_perf <= weak_perf`). `scripts/paper_stats.py` implements paired bootstrap CIs, stratified bootstrap CIs, McNemar's test, Wilcoxon signed-rank test (`wilcoxon_signed_rank`), paired permutation (`(b+1)/(m+1)`), Clopper-Pearson upper bounds, Cohen's `κ` (`cohens_kappa`), Fleiss' `κ` (`fleiss_kappa`), kappa bootstrap CIs, Holm-Bonferroni (`holm_bonferroni`), and Benjamini-Hochberg (`benjamini_hochberg`). Real empirical/human benchmark runs remain pending.

- **RQ3 — Cross-Lingual Cold-Start Hybrid Retrieval, Fusion & Temporal Decay**:
  *In a zero-download local archive, how do lexical BM25 (`fts`, `robertson2009bm25`), hashed chargram vectors (`chargram-v1`), bilingual concept subspace embeddings (`semantic` / `hybrid-concept-v2`), **RRF** (`cormack2009rrf`), Convex Combination with Theoretical Minimum-Max normalization (**CC/TMM**, `bruch2023fusion`), **CombSUM / CombMNZ** rank-score fusion (Fox & Shaw 1994; staged as `fox1994combination` in `paper_draft/missing_refs_verified_candidates.bib`, not yet merged into `references.bib`), and **temporal-decay** priors (strictly pre-query) compare on strict `ZH ↔ EN` cross-lingual vs. monolingual retrieval once URL/text token overlaps are audited and multi-relevant queries distinguish true `Recall@k` from `Hit@k`?*
  - Primary metrics: `Recall@5`, `Recall@10`, `Hit@5`, `Hit@10`, `MRR@10`, `nDCG@10`, `MAP@10`, cross-lingual vs. monolingual slices, per-query **`fusion_tax_pct`** and **`hurt_query_rate`** against best single retrievers, paired bootstrap 95% CIs, Wilcoxon signed-rank tests, and zero-overlap audit reports.
  - **Temporal anti-leakage**: Any behavioral reading-depth prior, curation prior, or **temporal-decay** recency weight MUST be computed exclusively from events timestamped strictly *before* the query timestamp — never post-query clicks, dwell, or future curations.
  - *Implementation note*: `scripts/paper_retrieval_eval.py` implements reading-depth/curation priors, pre-query temporal-decay priors (`compute_temporal_decay_prior`), weighted RRF (`multiplicative`/`additive`), linear/score-based fusion (`compute_linear_fusion`: `CombSUM` and `CombMNZ`), CC/TMM fusion (`fuse_cc_tmm`), `fusion_tax_pct` (`(best_single - fused) / best_single * 100`; `>0` degraded, `<0` net gain, `None` when `best_single <= 0` or missing), `hurt_query_rate` (per-query `fused(q)` vs. `max_i single_i(q)`, `mean_delta = fused - best_single` with opposite sign from `fusion_tax_pct`, missing/empty-fusion queries counted in `n_skipped` without zero imputation), `ablate_rrf_grid`, `true_recall_at_k`, `hit_at_k`, `mrr_at_k`, `ndcg_at_k`, `ap_at_k`/`map_at_k`, and `validate_zero_overlap`. `scripts/run_paper_experiments.py` evaluates `rrf_ablation.cc_tmm` (and emits a `cc_tmm_fusion` row in `rrf_ablation.{csv,tex}`) only when explicit `theoretical_mins` are supplied (never guesses bounds; negate SQLite FTS5 `bm25()` scores before supplying `m_t = 0.0`), and emits `fusion_tax_pct` and `hurt_query_rate` under `results.json["retrieval"]["details"]["rrf_ablation"]["fusion_diagnostics"]`. Real empirical/human benchmark runs remain pending.

---

## 4. Reviewer-Trap Mitigation Matrix

| # | Reviewer Trap | Failure Mode | Concrete Mitigation in This Protocol |
| :-: | :--- | :--- | :--- |
| 1 | **拼盘感 (Grab-bag / Frankenstein system)** | Reviewers see unrelated widgets (extension + classifier + sentiment + FTS + LLM + UI) stitched together without a thesis. | Anchor every section to **one unified problem**: *reliable, low-cost, privacy-preserving information-intake understanding on noisy local web streams*. Keep UI/constellation/packaging strictly in a brief Artifact/Deployment subsection; move secondary widgets out of main claims. |
| 2 | **Reading-depth authenticity** | Reviewers reject raw `active_dwell_ms` or `max_scroll_pct` as naive proxies (background tabs, fast scroll-skimming, video playback, or short poems misread as shallow). | Frame attention metrics strictly as **observable behavioral signals** with explicit confounder filtering (`kelly2004display`, `kovacs2021browsing`: visibility/focus gating, idle timeout, content-length normalization), validate against human-judged reading-depth rubrics and **public engagement/click proxies** (`Tenrec` multi-signal engagement, `MIND` click-only — **never** misrepresented as dwell time, Section 6), and never claim cognitive comprehension from timer thresholds alone. |
| 3 | **Trivial cascading** | Reviewers dismiss "rules → ONNX → LLM" as textbook engineering with no algorithmic insight or fair baseline. | Compare against **calibrated single-tier baselines, multi-calibrator uncertainty/energy gating, CRC vs. LTT risk control (with set-valued SCRC scoped as a future extension on large public splits), extraction-aware routing, and matched-budget cost–accuracy Pareto curves**. Report oracle upper bounds, per-tier escalation error decomposition, and Holm-adjusted significance tests — never claim wins without isolating calibration/abstention gains. |
| 4 | **Generalization of 1.5k–2k set** | Reviewers reject conclusions drawn solely from a small self-collected student browsing corpus (selection bias, domain skew, circular rules). | (a) Pair with **public benchmarks** (`THUCNews`, `TNEWS`, `AG News`, `BBC News`, `20 Newsgroups`, `ChnSentiCorp`, plus `Tenrec` engagement & `MIND` click-only proxies — Section 6); (b) enforce **zero-leakage grouped splits** (`domain`, `neardup`, `temporal_group`) with a machine-verifiable leakage certificate; (c) blind human annotation (`κ ≥ 0.75` gate, `ANNOTATION_MANUAL.md`); (d) disclose rule-lexicon circularity, `native_label` vs. `mapped_7_label`, and synthetic fixture limits explicitly. |

---

## 5. Zero-Leakage Dataset & Split Protocol

1. **Privacy & Consent**:
   - Opt-in participation only; local PII scrubbing removes auth/login, search-query, internal/LAN, and credential-bearing URLs (aligned with `src/hyh/training_export.py` filters: `exclude_internal`, `exclude_auth_pages`, `exclude_search_pages`).
   - Personal raw URLs and `id_map.json` **never** enter git or public release bundles; publish only anonymized hashes, reproducible scripts, and permitted local-path public-dataset loaders (`scripts/paper_datasets/`).
2. **Blind Double Annotation**:
   - Follow [`ANNOTATION_MANUAL.md`](./ANNOTATION_MANUAL.md) v1.0 strictly: strip `channel`, `rule_cat`, `onnx_pred`, `curation`, `nutrition`, `label`, `label_provenance`, and `digestion_override`.
   - 50-item pilot gate targeting **`Cohen's κ ≥ 0.75`** on pairwise `category` before scaling to 1,500–2,000 items (`overlap = 350` double-annotated across 4 annotators).
   - Freeze `gold.jsonl` with SHA-256 dataset hash and sidecar `gold.jsonl.summary.json` via `scripts/paper_annotation_tools.py merge-gold --id-map <id_map.json>`, then pass the Go/No-Go gate `scripts/check_annotation_readiness.py` (enforces both pairwise Cohen's `κ ≥ 0.75` and Fleiss' `κ ≥ 0.75` on `category`, bilingual `zh`+`en` coverage, non-empty `text <= 1000` chars, `min_items=100`, `min_class_count=5` overall and per non-empty split, `min_split_items=10` when `min_items>=50` else `min_class_count`, disjoint splits, and passing leakage certificate).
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

To prevent overfitting to a 1.5k–2k opt-in web corpus, every primary classification, sentiment, and behavioral-proxy claim is paired with established public benchmarks via **pure-stdlib, local-path-only loaders** in `scripts/paper_datasets/` (zero network downloads; **never** commit downloaded corpora):

| Task / Aspect | Public Dataset (`references.bib`) | Loader (`scripts/paper_datasets/`) | Native Signal / Taxonomy | `mapped_7_label` & Proxy Caveats |
| :--- | :--- | :--- | :--- | :--- |
| **ZH long/news topic classification** | **`THUCNews`** (`sun2016thuctc`) | `load_thucnews.py` | Native Chinese news folder labels (e.g., 财经, 科技, 体育, 娱乐, 教育, 时政, etc.) | Emits both `native_label` and optional `mapped_7_label`; ambiguous/residual native classes stay `None` (never forced). |
| **ZH short-headline classification** | **`TNEWS` (CLUE)** (`xu2020clue`) | `load_tnews.py` | Native 15-class CLUE news-title IDs/names (`100`–`116`, skipping unused IDs) | Stress-tests short-text / truncated-capture calibration; unmapped native classes stay `None`. |
| **EN 4-class topic classification** | **`AG News`** (`zhang2015agnews`) | `load_ag_news.py` | `{World, Sports, Business, Sci/Tech}` | Native 4-class reported separately alongside conservative `mapped_7_label` (`None` where ambiguous). |
| **EN 5-class news classification** | **`BBC News`** (`greene2006bbc`) | `load_bbc_news.py` | `{business, entertainment, politics, sport, tech}` | Cross-publisher EN shift benchmark; reports native 5-class and optional mapped-7 separately. |
| **EN 20-group discussion shift** | **`20 Newsgroups`** (`lang1995newsweeder`) | `load_20newsgroups.py` | 20 hierarchical Usenet group names (`comp.*`, `rec.*`, `sci.*`, `talk.*`, etc.) | High-cardinality forum/discussion OOD shift; optional conservative `mapped_7_label` with unmapped groups as `None`. |
| **ZH sentiment polarity** | **`ChnSentiCorp`** (`tan2008chnsenticorp`) | `load_chnsenticorp.py` | Binary sentiment (`0=Negative`, `1=Positive`) | **Sentiment-only** — orthogonal to the 7-class topic taxonomy (`mapped_7_label=None` for all rows). |
| **Multi-signal engagement proxy** | **`Tenrec`** (`yuan2022tenrec`) | `load_tenrec_proxy.py` | Recommender-feed multi-signal interactions (`click`, `like`, `share`, `follow`, etc. if present) | **ENGAGEMENT PROXY ONLY**: NOT browser active tab dwell time, NOT scroll depth, and NOT reading comprehension! Prints explicit runtime warning. |
| **Click-only news behavior proxy** | **`MIND`** (`wu2020mind`) | `load_mind_proxy.py` | News impressions + binary clicks (`news.tsv` / `behaviors.tsv`) | **CLICK-ONLY — NO DWELL TIME**: MIND contains **no dwell time, no scroll percentage, and no reading-depth telemetry**. Used *only* as a click/news-category sanity check; prints explicit runtime warning. |

> **Dual-Label & Truncation Rules**:
> 1. Every dataset loader emits **both `native_label` and `mapped_7_label`** (setting unmapped classes to `None` rather than inventing categories). Always report **native-taxonomy metrics** separately from mapped-7 transfer tables.
> 2. Loaders expose `truncate_chars(text, max_chars=1000)` to simulate IDM's `readability.js` text-cap ablation (clearly flagged as *synthetic truncation*, not a substitute for real `js_shell`/`paywall` DOM failures — see Section 9).
> 3. Loaders emit a deterministic **SHA-256 dataset manifest** and print license/terms reminders before use. Always invoke loaders as Python modules (`python -m scripts.paper_datasets.<loader>`) because they use package-relative imports.

---

## 7. Threats to Validity (8 Core Threats)

1. **Exchangeability breakdown under shift**: Conformal Risk Control (`angelopoulos2024crc`) and finite-sample calibration guarantees assume exchangeable calibration/test draws. Under real domain shift (`domain` split), temporal drift (`temporal_group` split), or changing web layouts, empirical risk can exceed target `α`. *Mitigation*: evaluate all three split modes separately and report realized risk/coverage violations rather than claiming unconditional guarantees.
2. **Dwell-time & engagement proxy limits**: Raw `active_dwell_ms` and `max_scroll_pct` suffer from idle background tabs, media playback, short-form essays/poems vs. dense papers, and task-dependent variance (`kelly2004display`, `kovacs2021browsing`). Public proxies have stricter gaps: **`MIND` is click-only (zero dwell time)**, and **`Tenrec` is feed engagement (not browser scroll/dwell)**. *Mitigation*: treat signals strictly as observable behavioral priors with missing-data neutrality (`None → 0.0`), never as comprehension scores.
3. **Synthetic truncation vs. real extraction pathologies**: Capping public benchmark text at `max_chars=1000` tests short-context degradation but **cannot reproduce** real-world `js_shell` hydration stubs, `paywall` teasers, cookie banners, or `boilerplate` navigation clutter. *Mitigation*: evaluate synthetic truncation *and* real extraction-status slices (`ok`, `boilerplate`, `js_shell`, `paywall`, `truncated`) from the annotated web corpus separately.
4. **Native taxonomy vs. mapped-7 distortion**: Forcing `THUCNews`/`TNEWS`/`AG News`/`BBC News`/`20 Newsgroups` onto IDM's 7 canonical categories (`Entertainment`, `Learning`, `News`, `Other`, `Shopping`, `Social`, `Tools`) blurs boundaries (e.g., `Sports` or `Business` vs. `Entertainment`/`News`) and drops unmapped classes. *Mitigation*: preserve `native_label`, explicitly set unmapped `mapped_7_label=None`, and report native-taxonomy results alongside mapped-7 transfer tables.
5. **Small-sample & domain-skew variance**: A 1,500–2,000-item opt-in browsing corpus collected by a small annotator pool exhibits demographic/interest skew, sparse tail classes (`Shopping`, `Tools`, `Other`), and higher CI width on rare extraction-status slices. *Mitigation*: report stratified bootstrap 95% CIs, exact counts per slice, inter-annotator `κ`, and paired public benchmarks.
6. **Hardware & deployment assumptions**: Local CPU latency/memory measurements target Windows + Chrome with a compact ONNX runtime and single-user SQLite WAL/FTS5 archive; numbers do not generalize directly to mobile browsers, ARM SoCs, multi-tenant servers, or GPU-accelerated cloud endpoints. *Mitigation*: report exact CPU/OS/RAM/Python/ONNX versions and separate fixture latencies from real model-inference timing.
7. **Retrospective, rule-lexicon & temporal leakage**: Reusing rule-predicted labels risks circularity; URL hostnames can act as brittle shortcuts; post-query clicks, dwell, or curations silently leak future relevance; duplicate/syndicated articles leak across splits. *Mitigation*: blind annotation stripping rules/labels, `--hide-url` ablation, pre-query temporal cutoff enforcement, and zero-leakage grouped-split certificates (`splits.json["leakage_audit"]`).
8. **Zero real empirical results yet**: At protocol freeze time, **no human-annotated `gold.jsonl`, no real downloaded public corpora, no trained ONNX paper baselines, and no empirical RQ1–RQ3 tables are committed**. Every pipeline output currently generated in CI/tests is strictly stamped `SYNTHETIC_SMOKE_ONLY` or fixture-only. *Mitigation*: prohibit citing smoke outputs as scientific evidence in drafts or abstracts; enforce provenance stamps in `run_paper_experiments.py`.

---

## 8. 4-Person Authorship & Schedule (`2027-02-01` – `2027-05-10`)

### Suggested 4-Person Ownership (Alphabetical / Contribution-Adjusted at Submission)
- **Author A — Research Core & Statistics** (corresponds to Dept 1): calibration & risk control (`paper_calibration.py`), paired statistics & Holm correction (`paper_stats.py`), retrieval evaluation & overlap auditing (`paper_retrieval_eval.py`), adaptive routing (`adaptive_routing.py`).
- **Author B — Data Pipeline, Annotation Chair & Reproducibility** (corresponds to Dept 2): blind export/IAA/adjudication/splits CLI (`paper_annotation_tools.py`), readiness gate (`check_annotation_readiness.py`), experiment runner & LaTeX table generator (`run_paper_experiments.py`), figure generator (`paper_figures.py`), benchmark suite (`run_benchmarks.py`), `ANNOTATION_MANUAL.md` / `PAPER_PROTOCOL.md` / `RELATED_WORK_AND_CITATIONS.md`, and staging assets (`paper_draft/TOP_VENUE_WRITING_BLUEPRINT.md`, `paper_draft/PHASE1_MERGE_CHECKLIST.md`, `paper_draft/fig1_teaser_concept.svg`, `paper_draft/fig1_teaser_print.svg`, `paper_draft/algorithm1_gated_intake.tex`, `paper_draft/tables_booktabs_preview.tex`, `paper_draft/missing_refs_verified_candidates.bib` — 14 staged candidates awaiting review/merge; `main_lncs.tex` and `references.bib` untouched).
- **Author C — Runtime ML & Public Benchmarks** (corresponds to Dept 3): ONNX classifier/embedding export & inference baselines (`paper_ml_baseline_runner.py`), `training_export.py` research metadata, local-only `scripts/paper_datasets/` loaders (`THUCNews`, `TNEWS`, `AG News`, `BBC News`, `20 Newsgroups`, `ChnSentiCorp`, `Tenrec`, `MIND`).
- **Author D — Systems Artifact, Extension Collection & Visualization** (corresponds to Depts 4–5): privacy-preserving opt-in collector, latency/memory/footprint profiling at 10k+ scale, artifact packaging, paper figures & writing polish.

### Milestone Timeline (`2027-02-01` – `2027-05-10` → APWeb-WAIM Round 2 `2027-05-14`)

| Dates | Milestone | Exit Gate |
| :--- | :--- | :--- |
| **`2027-02-01` – `2027-02-14`** | Protocol freeze, PII scrub dry-run, 50-item pilot calibration (all 4 annotators). | `Cohen's κ ≥ 0.75` on `category`; manual updated to `v1.1` if needed. |
| **`2027-02-15` – `2027-03-07`** | Full 1,500–2,000 item blind annotation (`overlap = 350`) + adjudication + freeze `gold.jsonl`; verify public dataset loaders against local downloads. *(Optional Round 1 Go/No-Go check on `2027-03-05` for `2027-03-09`.)* | Immutable `gold.jsonl` + SHA-256 + `splits.json` leakage certificate (`0` overlaps) + public dataset SHA-256 manifests. |
| **`2027-03-08` – `2027-03-28`** | Train/calibrate multi-calibrator baselines (Temperature/Vector/Matrix/Dirichlet/Platt/Isotonic/Scaling-Binning, `energy` gating, CRC vs LTT; optional future set-valued SCRC on large public splits `THUCNews`/`AG News`/`TNEWS` where $n \gtrsim 700\text{–}2{,}250$); run RQ1–RQ3 experiments (`CombSUM`/`CombMNZ`, temporal decay, Wilcoxon/McNemar/Holm) across `domain`, `neardup`, and `temporal_group` splits + public datasets. | Complete `provenance.json`, CSV/TeX tables with 95% CIs & Holm tests. |
| **`2027-03-29` – `2027-04-18`** | Ablations (extraction-status slices, `--hide-url` ablation, `max_chars=1000` synthetic truncation, matched-budget Pareto curves, `Tenrec`/`MIND` proxy checks), error analysis, and draft manuscript v1. | Full draft with zero TBD numbers; every claim traced to a table/script hash. |
| **`2027-04-19` – `2027-05-03`** | Internal red-team review against the 4 reviewer traps (Section 4) and 8 threats to validity (Section 7); citation `% TODO` audit in `references.bib`; re-run missing checks. | Clean artifact reproduction from fresh temp directory. |
| **`2027-05-04` – `2027-05-10`** | Camera-ready LNCS/ACM formatting, anonymity check, final sign-off by all 4 authors. | Ready to submit for **`APWeb-WAIM 2027` Round 2 (`2027-05-14`)** (fallback **`WISE 2027` `2027-07-31`**; watch **`CIKM 2027`** CFP TBD). |

---

## 9. Exact Reproduction CLI Commands

### 9.1 Annotation, IAA, Freezing & Zero-Leakage Splits
```powershell
# 1. Blind export with stratified overlap across 4 annotators (strips leaked labels/rules; add --hide-url for text-only ablation)
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py export-blind `
  --input data/private/exported_items.jsonl --seed 42 --overlap 350 --overlap-ways 2 `
  --annotators a,b,c,d --out-dir data/private/blind_shards

# 2. Compute pairwise Cohen's kappa, multi-annotator Fleiss' kappa, confusion matrix & blind adjudicate.jsonl
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py iaa `
  --inputs data/private/blind_shards/a.jsonl data/private/blind_shards/b.jsonl `
           data/private/blind_shards/c.jsonl data/private/blind_shards/d.jsonl `
  --out-dir data/private/iaa_report

# 3. Merge base annotations + adjudicated tie-breaks + private id_map.json into immutable SHA-256 gold.jsonl (+ gold.jsonl.summary.json)
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py merge-gold `
  --base data/private/blind_shards/a.jsonl,data/private/blind_shards/b.jsonl,data/private/blind_shards/c.jsonl,data/private/blind_shards/d.jsonl `
  --adjudicated data/private/iaa_report/adjudicate_resolved.jsonl `
  --id-map data/private/blind_shards/id_map.json `
  --out data/private/gold.jsonl

# 4. Create zero-leakage grouped splits + leakage audit certificate (repeat for --mode neardup, temporal_group)
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py group-split `
  --gold data/private/gold.jsonl --ratios 0.5,0.2,0.3 --mode domain --seed 42 `
  --jaccard-threshold 0.70 --out data/private/splits_domain.json

# 5. Pre-experiment Go/No-Go readiness gate (exit 0=ready, 1=blocked, 2=missing/corrupt input)
.\.venv\Scripts\python.exe scripts/check_annotation_readiness.py `
  --gold data/private/gold.jsonl `
  --splits data/private/splits_domain.json `
  --iaa-report data/private/iaa_report/iaa_summary.json `
  --min-kappa 0.75 --min-items 100 --min-class-count 5 --max-chars 1000 `
  --out data/private/readiness_report.json
```

### 9.2 Local Public Dataset Loaders (Zero Network Downloads; Invoke with `-m`)
```powershell
# Always run with `-m` (package-relative imports fail if executed directly as scripts/*.py).
# Optional flags: --no-truncate, --limit <N>, --manifest-out <path.json>.
.\.venv\Scripts\python.exe -m scripts.paper_datasets.load_ag_news --input-path data/public/ag_news --max-chars 1000 --out out/public_ag_news.jsonl
.\.venv\Scripts\python.exe -m scripts.paper_datasets.load_mind_proxy --input-path data/public/mind --out out/public_mind_proxy.jsonl
.\.venv\Scripts\python.exe -m scripts.paper_datasets.load_tenrec_proxy --input-path data/public/tenrec --out out/public_tenrec_proxy.jsonl
```

### 9.3 Experiment Runner, Figures & LaTeX Tables
```powershell
# End-to-end synthetic smoke test (strictly stamped SYNTHETIC_SMOKE_ONLY in EVERY output; figures enabled by default unless --no-figures)
.\.venv\Scripts\python.exe scripts/run_paper_experiments.py --smoke-synthetic --seed 42 --out-dir out/smoke_paper

# Real experiment run (once frozen gold.jsonl, splits, model predictions & qrels exist; pass --emit-figures for SVG/TikZ)
.\.venv\Scripts\python.exe scripts/run_paper_experiments.py `
  --gold data/private/gold.jsonl `
  --splits data/private/splits_domain.json `
  --predictions-dir data/private/predictions `
  --qrels data/private/qrels.json `
  --seed 42 --n-resamples 2000 --emit-figures --out-dir out/paper_run_domain

# Regenerate figures standalone from an existing results.json
.\.venv\Scripts\python.exe scripts/paper_figures.py --results out/paper_run_domain/results.json --out-dir out/paper_run_domain/figures
```
Optional `run_paper_experiments.py` flags: `--tier1-file <file>`, `--tier2-file <file>` (explicit Tier-1 / Tier-2 prediction JSONL filename inside `--predictions-dir` or path; required when multiple `tier1*.jsonl` / `tier2*.jsonl` candidates exist), `--baseline-model <stem>`, `--baseline-engine <engine>`, `--no-figures`. See `scripts/paper_ml_baseline_runner.py --help` for the optional prediction-generation harness (`--gold`, `--splits`, `--out-dir`, `--input-mode`, `--max-chars`, `--alpha`, `--onnx-model-dir`, loopback-only `--ollama-url`/`--ollama-model`, `--smoke-synthetic`).

### 9.4 Regression Benchmark Suite & Automated Pipeline Tests
```powershell
# Synthetic regression fixture + 10k-scale latency harness
.\.venv\Scripts\python.exe scripts/run_benchmarks.py --scale 10000 --iterations 50 --json

# Automated unit & fixture tests (strictly isolated synthetic temp dirs)
.\.venv\Scripts\python.exe -m pytest `
  scripts/tests/test_paper_datasets.py `
  scripts/tests/test_check_annotation_readiness.py `
  scripts/tests/test_paper_pipeline.py `
  scripts/tests/test_paper_research_core.py `
  scripts/tests/test_paper_draft.py `
  scripts/tests/test_paper_e2e_dryrun.py `
  scripts/tests/test_paper_ml_baseline_runner.py `
  scripts/tests/test_benchmarks.py -q
```
