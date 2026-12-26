# Related Work & Citation Positioning Matrix (Calibrated Evidence Gating)

> **Status**: Literature positioning companion to [`PAPER_PROTOCOL.md`](./PAPER_PROTOCOL.md) and [`references.bib`](./references.bib). **No real human-annotated dataset, trained weights, or empirical paper numbers are committed yet.**
> **Founding Principle**: *"Manage the information you take in every day just like you manage your diet."* Every comparison anchors on **nutritional quality measurement, extraction-noise-aware calibration, and local bilingual re-finding** — never productivity policing or utilitarian topic bias.

---

## 1. Calibrated Evidence Gating Positioning Matrix

This matrix separates **what Information Diet Manager (IDM) adapts directly from prior work** versus **what IDM contributes specifically for noisy, local-first, bilingual (`ZH ↔ EN`) web-intake streams**.

| Research Thread | Core Prior Work (`references.bib` key) | What IDM Adapts (Reuse / Baseline) | What IDM Contributes Beyond Prior Work |
| :--- | :--- | :--- | :--- |
| **Post-hoc Calibration & Uncertainty** | `guo2017calibration`, `nixon2019measuring`, `kull2019dirichlet`, `kumar2019verified`, `platt1999probabilistic`, `zadrozny2002transforming`, `brier1950verification`, `liu2020energy` | Temperature scaling, Platt scaling, vector/matrix/Dirichlet calibration, isotonic regression, scaling-binning calibration, Brier score, NLL, ECE / adaptive ECE, and energy-score OOD gating as comparative baselines. | Evaluates calibrator robustness specifically across **browser extraction-degradation slices** (`ok` vs `boilerplate`, `js_shell`, `paywall`, `truncated`) on bilingual (`ZH`/`EN`) short-to-long captures, pairing native public benchmarks with explicit `mapped_7_label` transfer tables rather than assuming clean iid inputs. |
| **Selective Classification & Risk Control** | `chow1970optimum`, `geifman2017selective`, `geifman2019selectivenet`, `hendrickx2024reject`, `angelopoulos2024crc`, `angelopoulos2025ltt`, `xu2025scrc` | Reject-option error–coverage framing, risk–coverage curves & AURC, SelectiveNet-style framing, **CRC** for monotone losses, and **LTT / SCRC** framing for non-monotone / conditional selective risk control. | Separates **monotone CRC guarantees** from **non-monotone / conditional LTT & SGR procedures** explicitly under grouped zero-leakage splits (`domain`, `neardup`, `temporal_group`), auditing whether finite-sample exchangeability holds when real web streams drift across domains and extraction states. |
| **Adaptive Routing & Cascading** | `chen2024frugalgpt`, `ding2024hybridllm`, `aggarwal2024automix`, `ong2025routellm`, `dekoninck2025unified`, `valkanas2025c3po` | Matched-budget cost–quality Pareto frontiers, cascade escalation protocols, self-consistency / verifier-free confidence routing concepts, and unified routing-vs-cascading framing. | Targets **local-first, zero-cloud CPU budgets** (Tier-0 deterministic rule/lexical gate → Tier-1 compact local ONNX classifier → calibrated abstention / optional local LLM) rather than cloud LLM API routing (`FrugalGPT`/`RouteLLM`/`Hybrid LLM`/`AutoMix`/`C3PO`), adding **extraction-status-aware gating** and exact latency–abstention–Macro-F1 Pareto audits with Holm-adjusted paired tests. |
| **Hybrid Retrieval & Score/Rank Fusion** | `robertson2009bm25`, `cormack2009rrf`, `bruch2023fusion`; staged `fox1994combination` | BM25 lexical scoring (via SQLite FTS5), Reciprocal Rank Fusion (`RRF`, `k=60`), calibrated Convex Combination with TMM normalization (**CC/TMM**, `bruch2023fusion`), and **CombSUM / CombMNZ** linear/hit-weighted fusion (Fox & Shaw 1994; staged in `paper_draft/missing_refs_verified_candidates.bib`, not yet in `references.bib`). | Audits **zero-download `ZH ↔ EN` cross-lingual cold-start retrieval** inside a disposable local FTS5 + chargram/subspace sidecar, separating `Recall@k` from `Hit@k`, auditing URL/text token overlaps explicitly, and enforcing **strict pre-query temporal anti-leakage** for behavioral priors and temporal decay. |
| **Personal IR, Re-finding & Implicit Feedback** | `dumais2003sis`, `kelly2004display`, `fox2005implicit`, `teevan2007reretrieval`, `tyler2010refinding`, `kim2014dwell`, `kovacs2021browsing` | Personal archive re-finding framing (`Stuff I've Seen`), awareness of task-dependent display-time variance (`Kelly & Belkin`), revisit/re-finding signals, dwell-satisfaction modeling, and focus/visibility reconstruction limits. | Applies implicit behavioral signals strictly as **observable nutritional reading-depth priors** (never claiming cognitive comprehension), enforces missing-data neutrality (`None → 0.0` delta rather than zero imputation), and **explicitly distinguishes click-only logs (`MIND`) and feed engagement proxies (`Tenrec`) from browser scroll/dwell telemetry**. |
| **Statistical Rigor & Annotation Agreement** | `wilcoxon1945`, `mcnemar1947`, `cohen1960kappa`, `fleiss1971kappa`, `holm1979`, `phipson2010perm`, `dror2018hitchhiker` | Paired McNemar tests (binary correctness), Wilcoxon signed-rank tests (per-query / per-item continuous deltas), exact-discrete permutation tests (`(b+1)/(m+1)`), paired bootstrap CIs, Cohen's `κ` / Fleiss' `κ`, and Holm-Bonferroni FWER adjustment. | Enforces zero-degenerate agreement handling (`p_e == 1.0 → None` instead of fabricating `0.0`), blind double annotation with rule/URL leak stripping, and machine-verifiable zero-leakage certificates across `doc_uid`, canonical URL, content hash, near-duplicate 5-gram Jaccard components, and registrable domains. |

---

## 2. Key Distinctions Reviewers Should Not Miss

1. **Not Cloud LLM API Routing (`FrugalGPT`, `RouteLLM`, `Hybrid LLM`, `AutoMix`, `Dekoninck`, `C3PO`)**:
   Prior LLM routing papers trade off dollar cost vs. accuracy across cloud foundation models on clean QA/chat prompts. IDM operates on **single-user local Windows/Chrome CPUs** with strict privacy (raw browsing history never leaves the device), noisy DOM-extracted web text, and an abstention option (`defer` to human curation / residual unknown) rather than forcing a guess.
2. **Not Naive "Click = Dwell = Comprehension" (`Kelly & Belkin`, `Kim et al.`, `Kovács`)**:
   `kelly2004display` proved display time depends heavily on task type. Accordingly, IDM never equates dwell timers with learning/comprehension or treats leisure essays as low-value. External public pairing explicitly marks **`MIND` as click-only (NO dwell time)** and **`Tenrec` as engagement proxy (NOT browser scroll/dwell)**.
3. **Not Un-audited Hybrid Fusion (`Cormack`, `Bruch`, Fox & Shaw)**:
   Following `bruch2023fusion` (key retained; *ACM TOIS* 42(1), 2024), IDM does not treat `RRF` as universally optimal over calibrated Convex Combination with TMM normalization (**CC/TMM**); separately, `CombSUM` and `CombMNZ` are attributed to **Fox & Shaw (1994)** (staged as `fox1994combination` in [`paper_draft/missing_refs_verified_candidates.bib`](./paper_draft/missing_refs_verified_candidates.bib), not yet merged into `references.bib`). All fusion families must be compared side-by-side under fixed candidate pools, zero-overlap audits, and `Recall@k` vs. `Hit@k` separation.
4. **Honest Conformal / Selective Guarantees (`Angelopoulos`, `Xu et al.`)**:
   `angelopoulos2024crc` requires **monotone** bounded losses and exchangeability. Non-monotone selective risk / precision targets require **Learn then Test (`angelopoulos2025ltt`)**, Selective Risk Guarantees / SGR (`geifman2017selective`), or **Selective Conformal Risk Control (`xu2025scrc`)**. Under domain or temporal shift (`domain` / `temporal_group` splits), exchangeability does not strictly hold — IDM reports empirical coverage/risk violations rather than claiming distribution-free guarantees under shift.

---

## 3. Public Dataset Pairing Summary & License Notes

| Dataset | Citation Key | Loader Script (`scripts/paper_datasets/`) | Primary Role | Taxonomy / Signal Caveat |
| :--- | :--- | :--- | :--- | :--- |
| **THUCNews** | `sun2016thuctc` | `load_thucnews.py` | ZH news topic classification | Native Chinese categories (14 typical news folders); unmapped categories set `mapped_7_label=None` (`News` only where unambiguous — verify mapping policy per split). |
| **TNEWS (CLUE)** | `xu2020clue` | `load_tnews.py` | ZH short-headline classification | Native 15-category CLUE IDs/names preserved; unmapped sports/story/stock codes explicitly documented or `None` per mapping table. |
| **AG News** | `zhang2015agnews` | `load_ag_news.py` | EN 4-class topic classification | Native `{World, Sports, Business, Sci/Tech}` preserved; coarse `mapped_7_label` only where semantically defensible, evaluated separately from native 4-class. |
| **BBC News** | `greene2006bbc` | `load_bbc_news.py` | EN 5-class news classification | Native `{business, entertainment, politics, sport, tech}` preserved alongside optional `mapped_7_label`. |
| **20 Newsgroups** | `lang1995newsweeder` | `load_20newsgroups.py` | EN 20-group forum/discussion shift | Native newsgroup names preserved; forum/discussion structure differs from web articles. |
| **ChnSentiCorp** | `tan2008chnsenticorp` | `load_chnsenticorp.py` | ZH binary sentiment calibration | Sentiment labels (`0`/`1` → `Negative`/`Positive`), **orthogonal to the 7-class topic taxonomy** (`mapped_7_label=None`). |
| **Tenrec (Proxy)** | `yuan2022tenrec` | `load_tenrec_proxy.py` | Multi-signal engagement sanity check | **PROXY ONLY**: article/video feed engagement (`click`, `like`, `share`, `follow`, etc.) — **NOT** browser scroll percentage or active tab dwell! |
| **MIND (Proxy)** | `wu2020mind` | `load_mind_proxy.py` | News click-behavior sanity check | **CLICK-ONLY PROXY**: impressions and binary clicks only — **NO dwell time, NO scroll depth, NO reading completion!** |

*Never download or commit public corpora inside this repository. All loaders in `scripts/paper_datasets/` are pure-stdlib, local-path-only parsers that compute SHA-256 manifests and print proxy/license notices.*

---

## 4. Camera-Ready Citation Verification Checklist

Before submitting to any venue, verify every remaining `% TODO` entry in [`references.bib`](./references.bib) (`2` open items):
- [x] `aggarwal2024automix`: resolved in `references.bib` (13 co-authors, NeurIPS 2024 vol. 37, pp. `131000--131034`, DOI `10.52202/079017-4164`; `% TODO` cleared).
- [x] `cohen1960kappa`: resolved in `references.bib` (DOI `10.1177/001316446002000104`; `% TODO` cleared).
- [ ] `xu2025scrc`: **open `% TODO` in `references.bib`** — verify whether a peer-reviewed venue replaced the arXiv preprint (`arXiv:2512.12844`, v1 Dec 2025 / v2 Apr 2026; set-valued prediction sets, not singleton top-1).
- [ ] `valkanas2025c3po`: **open `% TODO` in `references.bib`** — upgraded to NeurIPS 2025 (vol. 38); spot-check page range `84481--84522` against the NeurIPS 2025 PDF header before final camera-ready.
- [x] `sun2016thuctc`: resolved in `references.bib` (THUNLP academic-research license wording and ``THUCTC'' acknowledgement phrase recorded; `% TODO` cleared).
- [x] `xu2020clue`, `wu2020mind`, `yuan2022tenrec`: `% TODO` cleared in `references.bib` (ACL Anthology DOIs added for `xu2020clue` and `wu2020mind`; full author lists present).

### Staged Candidates (Not Yet Merged into `references.bib`)
- [`paper_draft/missing_refs_verified_candidates.bib`](./paper_draft/missing_refs_verified_candidates.bib) stages **14 verified candidate entries** (including `fox1994combination` for `CombSUM`/`CombMNZ`, `su2026cprouter`, `hou2026edgecloudexpert`, `farquhar2024semantic`, `tan2025eatac`, `wang2026balancing`, `chauhan2026fusiontax`, `zerhoudi2026memex`, `ko2025crown`, `lu2024c3`, `huang2025conformalalignment`, `kotte2026ucci`, `zhang2026cauc`, and `yang2026personatrail`): **9 `verified_complete`**, **5 `verified_preprint`**, **0 wholly unverified**, and **0 duplicates** against the 46 entries currently in `references.bib`. Review the 5 minor sub-field notes at the bottom of that staging file before merging any candidate into `references.bib`.
