# Top-Venue Paper Writing & Architecture Blueprint

> **Document Status**: Owner-review blueprint for restructuring [`main_lncs.tex`](main_lncs.tex) (`440` lines, `15` pp compiled in `build/main_lncs.pdf`, `665,531` bytes) and [`references.bib`](../references.bib) (`46` verified entries, all `46` cited).
> **Edit Boundary**: Zero edits have been made to `main_lncs.tex` or `references.bib`. Every metric remains strictly held as `\TBD{...}` pending frozen real-data runs; zero fabricated results or unverified bibliographic fields are introduced.
> **Target Venues & Verified CCF Ranks (`ccf.org.cn`)**:
> - **Primary LNCS (`≤ 15` pp incl. references)**: `APWeb-WAIM 2027` Round 2 (`2027-05-14`, **CCF-C**) / fallback `WISE 2027` (`2027-07-31`, **CCF-C** — note third-party trackers sometimes mislabel `WISE` as B; always verify against `ccf.org.cn`).
> - **Primary CCF-B Target (ACM `sigconf`, `9` pp body + unlimited refs, verify 2027 CFP)**: `CIKM 2027` (**CCF-B**, aligned with [`CIKM_2027_PORTING_GUIDE.md`](CIKM_2027_PORTING_GUIDE.md)); other reference benchmarks: `DASFAA` (**CCF-B**), `ECIR` (**CCF-C** in `ccf.org.cn` despite strong European IR / CORE-A standing — verify official 7th-edition PDF before treating as B), and **CCF-A** comparators `SIGIR` / `WWW` / `SIGKDD` (`KDD`).
> - **Core CCF-B Algorithmic Differentiation**: **Extraction-Conditioned Empirical-Bayes Temperature Scaling (`EC-TS`)** — now implemented and unit-tested in `scripts/paper_calibration.py` (`fit_extraction_conditioned_temperature_scaling` / `apply_extraction_conditioned_temperature_scaling`) and ready to merge into Eq. (1) when editing `main_lncs.tex`.

---

## Executive Summary

1. **One unifying thesis instead of a split-ratio pitch.** Retire all `10` `"70/30"` / `"70%"` / `"30%"` meta-labels (and fix the **130% subsection header bug** in Section 3) in favor of a single intellectual principle: **calibrated evidence gating** across both noisy web intake and leakage-safe personal re-finding.
2. **Five highest-ROI defects verified directly on disk.** (a) `bruch2023fusion` misattributed to `CombSUM`/`CombMNZ` across 5 locations instead of Fox & Shaw (1994); (b) Eq. (6) revisit bonus clipped to zero by `0.6 + 0.4 = 1.0` saturation on deeply read items; (c) extraction status $e_{\text{stat}}$ absent from Eqs. (1)–(5); (d) 6 cross-section symbol collisions (`k`, `c`, `\alpha`, `\gamma`, `r`, `n`) plus unmatched $\alpha$ sweep rows in Table 5; (e) zero real figures (`Figure 1` teaser missing), no `Algorithm 1`, no Big-O complexity, `3` `\resizebox` hacks, and `137` `\texttt{}` spans cluttering prose.
3. **14 missing literature anchors ready for PDF-header verification.** Six direct 2024–2026 routing/conformal neighbors (`C³`, `CP-Router`, `Conformal Alignment`, `Edge-Cloud-Expert`, `UCCI`, `CAUC`), six IR/local-first anchors (Fox & Shaw 1994, `Balancing the Blend`, `The Fusion Tax`, `As We May Search`, `PersonaTrail`, `CROWN`), and two top-venue uncertainty/calibration benchmarks (*Nature* 2024 Semantic Entropy; *IEEE TPAMI* 2025 EATA-C) sharply define the novelty gap reviewers will test.

---

## 1. Unifying Thesis, Founding Principle & Title Options

### 1.1 Single Unifying Thesis

> **"Calibrated Evidence Gating for Local-First Information Diets: Jointly Governing Noisy Intake and Leakage-Safe Personal Re-Finding."**

Why this unifies what currently feels like two stitched halves:
- **Intake routing** asks: *when is the evidence in a truncated, noisy webpage sufficient for a compact local classifier to accept, escalate, or abstain?*
- **Personal re-finding** asks: *when is pre-query behavioral, curation, and temporal evidence trustworthy enough to re-rank an archive without leaking future clicks or hurting queries via blind fusion?*
- **Shared mechanism:** **Never act on uncalibrated or leaked evidence.** Neutral `None` handling, extraction-conditioned uncertainty gating, strict $t_i \le t_q$ enforcement, and abstention are four expressions of the same epistemic contract.

### 1.2 Alignment with the Founding Principle

*Information Diet Manager* (IDM) manages everyday **information nutrition and digestion**, never utilitarian work/study productivity policing and never rigid domain blocking. Every line of copy and figure label should preserve this stance:
- Savoring a thoughtful film essay, pour-over coffee guide, or cultural critique is **nourishing whole-food intake**.
- Rapid-bouncing through `< 15 s` algorithmic slop or rage-bait is **empty-calorie clutter** regardless of host domain.
- Respecting curiosity and leisure aligns naturally with **abstention over forced labeling** and **user-owned curation overrides**.

### 1.3 Candidate Title Options

| Option | Title | Best Fit | Words |
| :--- | :--- | :--- | :---: |
| **A (Recommended)** | *Calibrated Evidence Gating for Local-First Information Diets: Jointly Governing Noisy Intake and Leakage-Safe Personal Re-Finding* | Both LNCS & ACM `sigconf`; strongest unifying conceptual frame | 15 |
| **B (Routing-forward)** | *Extraction-Aware Calibrated Routing and Pre-Query Temporal Re-Finding for Local-First Bilingual Information Diets* | `APWeb-WAIM` / `WISE` reviewers expecting an explicit systems+NLP descriptor | 13 |
| **C (Short, ACM-style)** | *Calibrated Evidence Gating for Local-First Bilingual Information Diets* | Tight two-column `CIKM` title block; sub-claims placed in Abstract & Intro | 8 |

*Running title suggestion:* `Calibrated Evidence Gating for Local Information Diets` (`54` chars, fits LNCS headers cleanly).

### 1.4 Removal of All 10 `"70/30"` Meta-Labels & the `130%` Header Bug

A full regex audit of `main_lncs.tex` found **exactly `10` self-referential ratio labels**, plus a summing error where Section 3's three subsection headers total **`30% + 70% + 30% = 130%`**:

| Line | Current Text in `main_lncs.tex` | Count | Replacement Direction |
| :--- | :--- | :---: | :--- |
| `L38` | `We adopt a 70/30 systems-and-methodology design...` / `(70\%)` / `(30\%)` | 3 | Replace with the *Nature*-funnel Abstract in §3.2 (zero percentage self-grading). |
| `L57` | `To avoid a grab-bag system paper, this manuscript follows a \textbf{70/30 spine}: 70\% ... while 30\% ...` | 3 | State the unified *calibrated evidence gating* thesis with two tightly coupled pillars: intake gating (§3.2) and re-finding gating (§3.3). |
| `L78` | `...across the 70/30 routing and personal re-finding spine.` | 1 | `Capability comparison against adaptive routing, conformal gating, and hybrid re-finding methods.` |
| `L107` | `\subsection{Local-First Edge Architecture (30\% Artifact Grounding)}` | 1 | `\subsection{Local-First Architecture and Design Invariants}` *(was +30%)* |
| `L119` | `\subsection{Three-Tier Confidence-Calibrated Adaptive Routing (70\% Core)}` | 1 | `\subsection{Extraction-Aware Calibrated Routing and Risk Control}` *(was +70%)* |
| `L166` | `\subsection{Personal Re-Finding via Pre-Query Priors and Weighted RRF (30\% Core)}` | 1 | `\subsection{Leakage-Safe Personal Re-Finding via Weighted Fusion}` *(was +30% → **130% total!**)* |
| **Total** | | **10** | **Target: `0` internal effort-ratio labels anywhere in the manuscript.** |

> **Style rule:** Reviewers judge contribution weight from pages, theorems, and experiments—never from author-assigned percentages. Also check `references.bib` header comment `L2` (`% Route B (70/30) Protocol Reference File`) during Phase 2 cleanup (non-rendering, optional).

---

## 2. Verified 2023–2026 Related-Work & Competitive Positioning Matrix

> All papers below are drawn strictly from verified session sources (Analyst A & Analyst B) and disk files. Items marked **Missing** are **not** yet in `docs/research/references.bib` and have draft stubs in §8 awaiting PDF-header checks.

### 2.1 Routing, Calibration & Conformal Risk Control Matrix (`17` Core Papers)

| # | Short Name / Work | Venue & Year | Identifier | Key Mechanism / Metric | Role & Gap vs. IDM | In `.bib`? |
| :---: | :--- | :--- | :--- | :--- | :--- | :---: |
| 1 | **FrugalGPT** (Chen et al.) | *TMLR*, Dec 2024 | `arXiv:2305.05176` | Cost-aware multi-LLM cascade with learned scorer | Baseline cascade framing; assumes clean API prompts, no abstention or DOM noise | Yes |
| 2 | **Hybrid LLM** (Ding et al.) | *ICLR* 2024 | `arXiv:2404.14618` | Binary small-vs-large router from quality-gap predictions | Single-shot routing contrast; no conformal risk bound or edge extraction slices | Yes |
| 3 | **AutoMix** (Aggarwal et al.) | *NeurIPS* 2024 | `arXiv:2310.12963` | Self-verification + POMDP router; metric **`Δ_IBC`** (Incremental Benefit over Cost) | Adopt/compare `Δ_IBC` alongside 2D Pareto HV to normalize gain-per-cost | Yes |
| 4 | **RouteLLM** (Ong et al.) | *ICLR* 2025 | `arXiv:2406.18665` | Preference-trained routers; metrics **`APGR`** & **`CPT`** (Call Performance Threshold) | Useful scalar frontier metrics; relies on cloud LLM pairwise preference logs | Yes |
| 5 | **Unified Routing & Cascading** (Dekoninck et al.) | *ICML* 2025 (PMLR 267) | `arXiv:2410.10347` | Joint theoretical formulation of routing + cascading | Primary theoretical foundation for IDM's antitonic PAV deferral gain $\hat{g}(s)$ | Yes |
| 6 | **C3PO** (Valkanas et al.) | *NeurIPS* 2025 (vol. 38) | `arXiv:2511.07396` | Probabilistic cost-constrained reasoning cascades; **split Fig. 1 & capability matrix** | Visual/structural template for IDM's Fig. 1 & Table 1; verify page range `84481–84522` | Yes *(TODO)* |
| 7 | **CRC** (Angelopoulos et al.) | *ICLR* 2024 | `arXiv:2208.02814` | Monotone marginal expected loss control under exchangeability | Directly implements Eq. (3); must audit exchangeability violations under shift | Yes |
| 8 | **LTT** (Angelopoulos et al.) | *Ann. Appl. Stat.* 19(2), 2025 | `arXiv:2110.01052` | Multiple hypothesis testing (fixed-sequence) for non-monotone risk | Directly implements conditional selective risk Eq. (4) with Clopper–Pearson bounds | Yes |
| 9 | **SCRC** (Xu, Guo, Wei) | arXiv 2025/2026 (`v2` Apr 2026) | `arXiv:2512.12844v2` | Two-stage selective conformal **set-valued** prediction sets | Scoped strictly as future extension ($|C(X)|\equiv 1$ collapses to SGR/LTT; large $n$ needed) | Yes *(TODO)* |
| 10 | **Semantic Entropy** (Farquhar et al.) | *Nature* 2024 | *(verify DOI/vol)* | Semantic-equivalence clustering entropy for LLM confabulation | Contrast baseline: expensive multi-sample generative check vs. single-pass free energy on CPU | **Missing** |
| 11 | **EATA-C** (Tan et al.) | *IEEE TPAMI* 47(8), 2025 | *(verify DOI/pp)* | Calibrated test-time adaptation under stream/distribution shift | Key shift-calibration neighbor; IDM keeps frozen local weights with post-hoc gating | **Missing** |
| 12 | **C³** | *(verify venue)* 2024 | `arXiv:2402.15991` | **Cross-lingual confidence-calibrated cascade** | **Direct neighbor!** Compare explicitly on bilingual (`ZH/EN`) confidence calibration; lacks DOM noise & local archive framing | **Missing** |
| 13 | **CP-Router** | *(verify venue)* 2025 | `arXiv:2505.19970` | **Conformal + entropy training-free EN/ZH router** | **Direct neighbor!** Same EN/ZH + conformal/entropy ingredients; IDM adds 7 pooled + EC-TS calibrator audit, extraction status $e_{\text{stat}}$, & personal re-finding | **Missing** |
| 14 | **Conformal Alignment** | *(verify venue)* 2025 | `arXiv:2510.17543` | **Edge–cloud MHT conditional coverage** | **Direct neighbor!** Relate fixed-sequence LTT to MHT conditional coverage across edge→cloud boundaries | **Missing** |
| 15 | **Edge-Cloud-Expert** | *IEEE Trans. Commun.* 2026 | `arXiv:2512.20012` | **3-tier edge → cloud → human expert** deferral | **Closest architectural twin!** Explicitly distinguish IDM's local-only zero-cloud default, privacy boundary, & human curation override | **Missing** |
| 16 | **UCCI** | *(verify venue)* 2026 | `arXiv:2605.18796` | **Isotonic-calibrated margin cascade** | **Direct neighbor!** Overlaps IDM's isotonic OvR + margin baseline; contrast with free-energy + extraction-slice evaluation | **Missing** |
| 17 | **CAUC** | *(verify venue)* 2026 | `arXiv:2609.11446` | **Post-hoc shared-scale heterogeneous cascade** | **Direct neighbor!** Directly informs heterogeneous Tier-0 rule / Tier-1 ONNX / Tier-2 score alignment | **Missing** |

*Foundational calibration/selective anchors already in `references.bib` (retain, cite concisely): Guo et al. (2017), Kull et al. (2019), Kumar et al. (2019), Liu et al. (2020), Platt (1999), Zadrozny & Elkan (2002), Brier (1950), Geifman & El-Yaniv (2017, 2019), Chow (1970), Hendrickx et al. (2024).*

### 2.2 Hybrid IR, Local-First & Personal Re-Finding Matrix (`7` Core Papers)

| # | Short Name / Work | Venue & Year | Identifier | Key Finding / Primitive | Action Needed in `main_lncs.tex` | In `.bib`? |
| :---: | :--- | :--- | :--- | :--- | :--- | :---: |
| 1 | **Bruch, Gai, Ingber** | *ACM TOIS* 42(1), Art. 20, 2024 | `arXiv:2210.11934` | Analyzes **Convex Combination (CC) + TMM** vs. RRF (shows CC beats RRF when tuned, **not** `CombSUM`/`CombMNZ`!) | **CRITICAL FIX:** Remove `CombSUM`/`CombMNZ` attribution at L90, L101, L198, L387, L388; cite accurately for CC/TMM vs. RRF | Yes *(cite fix)* |
| 2 | **Fox & Shaw** | *TREC-2* (NIST SP 500-215), 1994 | *(verify exact pages)* | Original definition of **`CombSUM` and `CombMNZ`** linear/hit-weighted fusion | **CRITICAL FIX:** Add to `.bib` and cite at L90, L101, L198, L387, L388 as true origin of `CombSUM`/`CombMNZ` | **Missing** |
| 3 | **Balancing the Blend** (Wang et al.) | *PVLDB* 2025 | `arXiv:2508.01405` | **3-list RRF interference:** uncalibrated rank blending degrades strong lists when a weak third list contributes noise | **Direct motivation!** IDM fuses 3 lists (`BM25`, `chargram-v1`, `hybrid-concept-v2`)—explicitly justify weighted RRF + ablations | **Missing** |
| 4 | **The Fusion Tax** (Chauhan & Agarwal) | arXiv 2026 | `arXiv:2610.30612` | Fusion hurts **`13%–48%` of individual queries** despite aggregate mean gains | **Evaluation upgrade!** Add per-query win/tie/loss ("hurt-query rate") beside mean `Recall@5`/`MRR@10` in Table 7 | **Missing** |
| 5 | **As We May Search** (Zerhoudi et al.) | *ACM ICTIR* 2026 | `arXiv:2606.29652` | Modern Memex vision for **Local-First IR** (privacy-preserving personal archives) | **Anchor citation** for local-first desktop IR framing alongside Dumais et al. (2003) *Stuff I've Seen* | **Missing** |
| 6 | **PersonaTrail** (Yang et al.) | arXiv 2026 | `arXiv:2607.20482` | Browsing trails separating **factual memory vs. preference memory** | Directly reinforces IDM's distinction between observable telemetry (`dwell`/`scroll`) and explicit human curation (`starred`/`deep`/`dismissed`) | **Missing** |
| 7 | **CROWN** (Ko, Ryu, Kim) | *WWW* 2025 (Oral) | `arXiv:2310.09401` | Documents the **MIND post-read preference gap** (click ≠ post-read satisfaction) | **Strengthens threat #2!** Gives peer-reviewed 2025 evidence for why IDM flags `MIND` as *click-only (zero dwell)* | **Missing** |

### 2.3 C3PO-Inspired Capability-Matrix Upgrade for Table 1 (`tab:positioning`)

Replacing the current prose-heavy 6-row `tab:positioning` (L78–L94) with a compact **`✓` / `◐` / `✗` capability matrix** (modeled on C3PO `arXiv:2511.07396`) lets a skeptical reviewer verify IDM's differentiation in **3 seconds**:

| Method / Family | Local CPU (No Cloud) | Bilingual (`ZH/EN`) | DOM / Truncation Status | Post-Hoc Multi-Calib. | CRC / LTT Risk Control | Abstention / Human Tier | Leakage-Safe Re-Finding |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| FrugalGPT / RouteLLM / Hybrid LLM | ✗ | ✗ | ✗ | ✗ | ✗ | ◐ *(defer)* | ✗ |
| AutoMix / Unified / C3PO | ✗ | ✗ | ✗ | ◐ *(self-verif.)* | ◐ *(cost)* | ◐ *(defer)* | ✗ |
| `C³` (`2402.15991`) / `UCCI` (`2605.18796`) | ◐ | ✓ *(`C³`)* | ✗ | ◐ *(1–2)* | ✗ | ◐ | ✗ |
| `CP-Router` (`2505.19970`) | ◐ | ✓ | ✗ | ✗ *(training-free)* | ◐ *(CP)* | ◐ | ✗ |
| `Conformal Alignment` (`2510.17543`) | ✗ *(edge–cloud)* | ✗ | ✗ | ◐ | ✓ *(MHT)* | ◐ | ✗ |
| `Edge-Cloud-Expert` (`2512.20012`) | ◐ *(uses cloud)* | ✗ | ✗ | ◐ | ✗ | ✓ *(human)* | ✗ |
| `CAUC` (`2609.11446`) | ◐ | ✗ | ✗ | ◐ *(shared scale)* | ✗ | ◐ | ✗ |
| *As We May Search* / *PersonaTrail* | ✓ / ◐ | ✗ | ✗ | ✗ | ✗ | ✗ | ✓ / ◐ |
| **IDM (This Work)** | **✓** | **✓** | **✓** | **✓ *(7 pooled + EC-TS)*** | **✓ *(CRC+LTT)*** | **✓** | **✓ *(pre-query)*** |

*(Double-check every `✓ / ◐ / ✗` cell against the final PDF of each newly cited neighbor during Phase 1 `.bib` verification — never leave an unchecked capability claim against a competing paper!)*

---

## 3. Official *Nature* & *IEEE* Editorial Style Rules (Applied to IDM)

### 3.1 Editorial Rulebook Adapted for LNCS / ACM `sigconf`

| Source Standard | Rule | Concrete Application to `main_lncs.tex` |
| :--- | :--- | :--- |
| ***Nature* Summary Paragraph** | **4-move funnel:** (1) broad context → (2) specific barrier/gap → (3) *"Here we..."* core contribution → (4) payoff & scope | Condense Abstract from `226` tokens to `169` words; zero `"70/30"` jargon; keep honest `[TBD]` status explicit (see §3.2). |
| ***Nature* Plain Prose** | Short declarative sentences, concrete nouns, minimal jargon stacks, zero nested parentheticals | Cut `137` `\texttt{}` spans to `≤ 30`; unpack dense 50-word sentences (e.g., L38, L98, L101, L237). |
| ***Nature* Reporting Summary** | Declare split policy, statistical tests, sample-size limits, negative/infeasible cases, data provenance, ethics | Surface exact split counts, infeasible LTT rows (`α = 0.05` if $n < 59$), `MIND`/`Tenrec` caveats, SHA-256 manifests, and per-query hurt rate. |
| ***Nature* Display Items** | **4–6 high-signal display items** carrying the entire story visually | Add `Figure 1` teaser + `Algorithm 1`, merge overlapping skeleton tables, push slice tables to Appendix/Artifact (see §6.3). |
| ***IEEE* Active Voice & Tense** | Prefer active voice (*"IDM gates..."*, *"We evaluate..."*); use present tense for method/facts, past tense for completed runs | Replace passive phrasing where actor vanishes; verify consistent tense once `FROZEN_EVAL` numbers land. |
| ***IEEE* Hype Ban** | Eliminate unsupported superlatives: *novel, groundbreaking, revolutionary, seamlessly, drastically, paradigm shift, state-of-the-art* (without comparison) | Keep neutral, auditable phrasing (*"extraction-conditioned"*, *"zero-overlap"*, *"pure-stdlib"*). |
| ***IEEE* Self-Contained Captions** | Every caption states **what**, **conditions/budget/split**, **metric**, and **sample/uncertainty convention** without forcing body lookup | Upgrade all 7 table captions and 2 figure captions (e.g., specify `δ = 0.05`, `15` bins, `2,000` bootstrap resamples, `budget = 0.20`). |
| ***IEEE* Units & Abbreviations** | Define abbreviations once at first use; SI units with thin/non-breaking spaces (`1,000` chars, `15` s, `30` days, `12.2` cm); American English | Fix **`savouring` (L38) → `savoring`**; consistently write `1{,}000` chars, `15\,s`, `64`-bit IEEE float (`float64`), `ms`. |
| ***IEEE* Notation & Complexity** | Dedicated **Notation Table** early in §3 + explicit **Big-O time/space complexity** for every proposed algorithm | Add Table 2 (Notation, §5 below) and Big-O table beneath `Algorithm 1` (§6.2 below). |

### 3.2 Sample *Nature*-Funnel Abstract (American English, Zero Hype, Zero Fake Numbers)

> **[Move 1 — Context]** Personal web archives shape everyday knowledge and curiosity, yet existing routing and retrieval stacks assume clean prompts, cloud budgets, and centralized logs. **[Move 2 — Specific Gap]** On local edge CPUs, browser captures truncate articles to roughly 1,000 characters and introduce extraction failures (boilerplate, JavaScript stubs, and paywall teasers) that induce overconfident misclassification, while naive archive evaluations leak future clicks and duplicate pages into re-finding. **[Move 3 — "Here we..."]** Here we present *Information Diet Manager* (IDM), a local-first bilingual (ZH/EN) framework unified by calibrated evidence gating: accept, escalate, or abstain under auditable evidence, treating savoring a thoughtful essay on par with technical study rather than policing productivity. For intake routing, IDM pairs seven pooled post-hoc calibrators plus extraction-conditioned empirical-Bayes temperature scaling (EC-TS) and shift-safe free-energy scoring with extraction-conditioned Conformal Risk Control, conditional Learn-then-Test bounds, and antitonic cascade-gain deferral. For personal re-finding, it combines lexical BM25, character $n$-grams, and concept vectors through strictly pre-query temporal-decay weighted reciprocal rank fusion benchmarked against linear fusion. **[Move 4 — Scope & Integrity]** This draft specifies the formulation, zero-leakage protocol, and pure-Python harness; all empirical metrics remain pending frozen annotations and public-corpus runs, explicitly marked `[TBD]`.

*Note: Remove bracketed `[Move k]` tags before inserting into `main_lncs.tex` (`169` words total, clean of em-dashes, British spellings, and `"70/30"` jargon; cuts ~25% from the current `226`-token abstract while strengthening narrative punch).*

---

## 4. Exact Line-by-Line Audit of `main_lncs.tex` (`440` Lines)

### 4.1 Master Defect Triage Table

| Priority | Line(s) | Verified Defect on Disk | Concrete Fix | Code Sync Note |
| :---: | :--- | :--- | :--- | :--- |
| **P0** | `L90, L101, L198, L387, L388` | **`bruch2023fusion` misattribution:** Cites Bruch, Gai, & Ingber (*ACM TOIS* 2024) as the source of `CombSUM`/`CombMNZ`, when Bruch et al. analyze **CC/TMM** vs. RRF. | Add **Fox & Shaw (1994)** for `CombSUM`/`CombMNZ`; cite Bruch et al. strictly for CC/TMM vs. RRF. Optionally benchmark CC/TMM as an extra baseline row. | Verify whether `rrf` harness also supports CC/TMM or only `CombSUM`/`CombMNZ` before claiming CC/TMM runs. |
| **P0** | `L38, L57, L78, L107, L119, L166` | **`10×` `"70/30"` meta-labels + `130%` header bug:** §3.1 (`30%`) + §3.2 (`70%`) + §3.3 (`30%`) = **`130%`**. | Replace with §1.4 headers and unified *calibrated evidence gating* thesis. | Pure prose/LaTeX. |
| **P0** | `L174–L181` | **Eq. (6) (`eq:depth_prior`) revisit saturation bug:** `0.6 + 0.4 = 1.0` leaves zero headroom inside $\mathrm{clip}_{[-1,1]}(\cdot)$, clipping the revisit term $+\min(0.25, 0.10\ln(1+r))$ to `0` on every complete deep read (see §4.2). | Choose Option A/B (requires updating code + tests) **or** Option C (disclose saturation ceiling verbatim if code stays frozen). | **DO NOT silently diverge from code!** |
| **P0** | `L122–L165` | **Missing explicit `$e_{\text{stat}}$` in Eqs. (1)–(5):** Text claims extraction-aware routing/calibration, yet Eqs. (1)–(5) never reference $e_{\text{stat}}$ (see §4.3). | Index temperature $T_e$ (or state pooled vs. slice-conditional variant explicitly), condition risk $\hat{R}_{n,e}$ and deferral gate $\hat{g}(s, e)$ on $e \in \mathcal{E}$. | Flag which conditioning mode is implemented vs. experimental ablation. |
| **P0** | `L124–L198, L237, L302–L314, L385–L386` | **6 major symbol collisions** (`k`, `c`, `\alpha`, `\gamma`, `r`, `n`) + 3 minor (`e`, `b`, `m`) across routing and retrieval. | Adopt the collision-free **Master Notation Table** in §5 across prose, equations, tables, and `Algorithm 1`. | Pure LaTeX consistency. |
| **P1** | `L237` vs. `L310–L314` | **Unmatched $\alpha$ sweep in Table 5:** Prose promises $\alpha \in \{0.05, 0.10, 0.15, 0.20\}$ ($\delta = 0.05$); Table 5 omits CRC `{0.15, 0.20}` and LTT `{0.05}`. | List **all 8 `(Method, α)` rows** (4 CRC + 4 LTT). Even infeasible LTT rows (e.g., `Feas. = No` if $n < n_{\min}$) are informative (see §4.4). | Confirm runner outputs all 8 pairs. |
| **P1** | *(missing)* | **Missing `Figure 1` teaser:** First visual appears on p. 11 as dashed placeholder boxes (`L324–L331`); `0` `tikz`/`pgfplots`/`includegraphics` assets in draft. | Insert a 3-panel C3PO-inspired vector `Figure 1` on p. 1–2 (blueprint in §6.1). | Pure vector LaTeX/PDF asset. |
| **P1** | *(missing)* | **Missing `Algorithm 1` & Big-O complexity:** Zero `algorithm` environment; reviewers cannot audit tie-breaking, conflict flags, or runtime scaling. | Insert `Algorithm 1` + Big-O table in §3.2 (blueprint in §6.2). | Verify step order matches Python harness. |
| **P1** | `L259, L281, L376` | **`3×` `\resizebox{\textwidth}{!}{...}`:** Shrinks fonts unevenly across Tables 3, 4, and 7 (fails typographic checks in LNCS and illegible in 2-col `sigconf`). | Delete all 3 `\resizebox` wrappers; use `\scriptsize`/`\footnotesize`, `\setlength{\tabcolsep}{2.5pt–3.5pt}`, compact column headers (e.g., `R@5`, `H@5`, `MRR`), or `table*` in `sigconf`. | Update emitter script if auto-generating tables. |
| **P2** | Throughout (`137` hits) | **`\texttt{}` visual clutter (`137` hits ≈ `0.31`/line):** Monospace overused for ordinary concepts (`ok`, `boilerplate`, `Recall@k`, `msp`, `margin`, `entropy`, `energy`, `domain`). | Cut to **`≤ 25–30` `\texttt{}` total**, reserved strictly for CLI flags, file names, schema fields, and code identifiers (see §4.5). | Pure LaTeX polish. |
| **P2** | `L38`, `L193–L195`, `L432`, prose | **Minor polish items:** (a) British `savouring` (L38) → `savoring`; (b) `\psi(i)` defined on L193 but repeated verbatim on L195 (Eq. 8); (c) awkward cross-ref on L432 `(Sections~\ref{sec:intro}--\ref{sec:related}, \ref{sec:arch}--\ref{sec:retrieval})`; (d) `8` Unicode em-dashes (`—`) breaking *Nature*/*IEEE* rhythm. | Fix all four in one pass; add `1` sentence citing *The Fusion Tax* (`2610.30612`) for hurt-query rate and `Balancing the Blend` (`2508.01405`) for 3-list interference. | Pure LaTeX polish. |
| Info | `L247–L400` | **`217` `\TBD{...}` placeholders** (`208` `\TBD{--}` table cells + `9` prose `\TBD{...}`). | Keep strictly until `FROZEN_EVAL` manifests exist; enforce `verify_paper_draft.py --fail-on-tbd` only at final submission gate. | Never replace with smoke-test numbers! |

### 4.2 Deep Dive: Eq. (6) Revisit Saturation Bug (`L174–L181`)

Current formula in `main_lncs.tex`:
$$d(i) = \mathrm{clip}_{[-1,1]}\!\left(0.6\left[2\min\!\left(1, \frac{\ln(1 + t_d/1000)}{\ln(1 + t_{\text{exp}})}\right) - 1\right] + 0.4\left[\frac{2q_s}{100} - 1\right] + \min\!\big(0.25, 0.10\ln(1 + r)\big)\right)$$

Check the boundary arithmetic directly:

| Reading Scenario | Dwell Term ($\tilde{t}_d$) | Scroll Term ($\tilde{q}_s$) | Revisit Bonus ($\Delta_r$) | Raw Sum | After $\mathrm{clip}_{[-1,1]}$ | Bug? |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| Bounce (`0 ms`, `0%`, `r=0`) | `-0.60` | `-0.40` | `0.00` | `-1.00` | `-1.00` | OK |
| Bounce, revisited 11× (`0 ms`, `0%`, `r=11`) | `-0.60` | `-0.40` | `+0.25` | `-0.75` | `-0.75` | Boosts bounce! |
| Deep read, 1st visit (`t_d ≥ t_exp`, `100%`, `r=0`) | `+0.60` | `+0.40` | `0.00` | **`+1.00`** | **`+1.00`** | Saturated! |
| Deep read, revisited 11× (`t_d ≥ t_exp`, `100%`, `r=11`) | `+0.60` | `+0.40` | **`+0.25`** | `+1.25` | **`+1.00`** | **Zero marginal effect!** |

**Why reviewers catch this immediately:** A revisit bonus intended to reward *nourishing pieces a reader returns to* works on bounced pages (`+0.25`) but vanishes completely (`0.00`) on finished deep reads!

**Three honest fix paths (pick one with owner sign-off before editing):**
- **Option A — Normalized headroom (recommended if updating code):** Divide by the true positive upper bound `1.25`: $d(i) = \frac{1}{1.25}\big(0.6\tilde{t}_d + 0.4\tilde{q}_s + \Delta_r\big) \in [-0.80, 1.00]$ (or map `0.48\tilde{t}_d + 0.32\tilde{q}_s + \min(0.20, 0.08\ln(1+r))` so zero-revisit spans `[-0.80, +0.80]` and `(0.80, 1.00]` strictly encodes revisited deep reads). Strict monotonicity everywhere; note asymmetry at `-0.80` floor or shift if symmetric `[-1, 1]` is desired.
- **Option B — Convex reweighting with signed revisit term:** Set $w_d = 0.50, w_q = 0.30, w_r = 0.20$ with $\tilde{r} = 2\min(1, \ln(1+r)/\ln(1+r_{\text{sat}})) - 1 \in [-1, 1]$. Clean symmetric `[-1, 1]` range, though `r=0` penalizes first-time deep reads (`+0.60` max instead of `+1.00`).
- **Option C — Keep code frozen, disclose honestly:** If frozen experiments cannot touch code, retain Eq. (6) verbatim and add an explicit sentence: *"Because the dwell and scroll terms span $[-1,1]$ at full weight, the additive revisit term differentiates partial reads and bounces but saturates at the $+1.0$ ceiling for fully read, 100%-scrolled items."*

### 4.3 Deep Dive: Making Extraction Status $e_{\text{stat}}$ Explicit in Eqs. (1)–(5)

Rename $e_{\text{stat}} \to q \in \mathcal{Q} = \{\text{ok}, \text{boilerplate}, \text{js\_shell}, \text{paywall}, \text{truncated}\}$ (eliminating collision with error $e_i$; see §5) and show *explicitly* whether each parameter is pooled or extraction-conditioned:

1. **Eq. (1) — Temperature-calibrated probabilities (pooled $T_{\text{global}}$ vs. Extraction-Conditioned Empirical-Bayes Temperature Scaling `EC-TS` $T_q^{\text{shrunk}}$):**
   $$p_y(\mathbf{z}, q; T_q^{\text{shrunk}}) = \frac{\exp\!\big((z_y - z_{\max}) / T_q^{\text{shrunk}}\big)}{\sum_{j=1}^{K} \exp\!\big((z_j - z_{\max}) / T_q^{\text{shrunk}}\big)}, \qquad \log T_q^{\text{shrunk}} = \frac{n_q}{n_q + \nu_0} \log T_q + \frac{\nu_0}{n_q + \nu_0} \log T_{\text{global}},$$
   with clean fallback $T_q^{\text{shrunk}} = T_{\text{global}}$ whenever $n_q < n_{\text{min,slice}}$ (default `min_slice_n = 5`) or $q \notin \mathcal{Q}_{\text{cal}}$ is unseen at inference time (default $\nu_0 = \texttt{shrinkage\_n} = 25.0$). **Core CCF-B differentiation:** implemented & unit-tested in `scripts/paper_calibration.py` (`fit_extraction_conditioned_temperature_scaling` & `apply_extraction_conditioned_temperature_scaling`); because calibration NLL is convex in $\beta = 1/T$ and $T_q^{\text{shrunk}}$ lies strictly between slice MLE $T_q$ and $T_{\text{global}}$, `EC-TS` strictly bridges pooled TS under-fitting on noisy `js_shell`/`boilerplate`/`paywall` slices and unregularized small-slice variance blow-up at $O(1)$ inference cost!
2. **Eq. (2) — Shift-safe negated free energy:**
   $$s_{\text{energy}}(\mathbf{z}, q; T_q) = z_{\max} + T_q \ln \sum_{j=1}^{K} \exp\!\left(\frac{z_j - z_{\max}}{T_q}\right).$$
3. **Eq. (3) — Marginal CRC with extraction-slice audit:**
   Let loss be $\ell_i(\tau) = \varepsilon_i \cdot \mathbf{1}[s_i \ge \tau] \in [0, B]$ (with binary error $\varepsilon_i \in \{0,1\}$, $B=1$) and define empirical risk globally and per extraction stratum $q \in \mathcal{Q}$:
   $$\hat{R}_{n_{\text{cal}}, q}(\tau') = \frac{1}{|\mathcal{D}_{\text{cal}, q}|} \sum_{i \in \mathcal{D}_{\text{cal}, q}} \ell_i(\tau'), \qquad \frac{n_{\text{cal}}}{n_{\text{cal}}+1}\,\hat{R}_{n_{\text{cal}}}(\tau') + \frac{B}{n_{\text{cal}}+1} \le \alpha_{\text{risk}}.$$
   *(State plainly: marginal CRC controls the pooled mixture $\mathbb{E}[\ell_{n_{\text{cal}}+1}(\tau_{\text{CRC}})] \le \alpha_{\text{risk}}$; per-stratum $\hat{R}_{n_{\text{cal}}, q}$ diagnoses hidden degradation inside rare `js_shell`/`paywall` slices where pooled averages look deceptively safe!)*
4. **Eq. (4) — LTT conditional risk control (fixed-sequence Clopper–Pearson):**
   $$n_{\min}(\alpha_{\text{risk}}, \delta) = \left\lceil \frac{\ln \delta}{\ln(1 - \alpha_{\text{risk}})} \right\rceil, \qquad U_{\text{CP}}\!\big(e_{\text{acc}}(\tau), n_{\text{acc}}(\tau); \delta\big) \le \alpha_{\text{risk}}.$$
   *(Optionally run slice-specific LTT only on slices satisfying $|\mathcal{D}_{\text{cal}, q}| \ge n_{\min}$; otherwise report `Feas. = No` honestly.)*
5. **Eq. (5) — Extraction-conditioned cascade deferral gain:**
   $$g(s, q) = \mathbb{E}\!\big[\mathbf{1}(\hat{y}_{T_2} = y) - \mathbf{1}(\hat{y}_{T_1} = y) \mid s, q\big],$$
   estimated via tie-invariant equal-mass bins + antitonic PAV smoothing, deferring iff $\hat{g}(s, q) > \lambda_{\text{cost}} \cdot \kappa_2$ (with pooled fallback $g(s)$ for sparse $q$).

### 4.4 Deep Dive: Table 5 Unmatched $\alpha$ Sweep & Large-Public vs. Small-Web LTT `n_min` Split Allocation (`L237` vs. `L310–L314`)

Verified exact minimum accepted sample counts for one-sided Clopper–Pearson LTT at $\delta = 0.05$ (`ceil(ln(0.05) / ln(1 - α_risk))`):

| Target $\alpha_{\text{risk}}$ ($\delta = 0.05$) | Exact LTT $n_{\min}$ | Currently in Table 5 (CRC)? | Currently in Table 5 (LTT)? | Large Public Splits ($n_{\text{cal}} \ge 1\text{k–}3\text{k}$) | Small Web Corpus ($n_{\text{cal}} \approx 300\text{–}400$ at `0.5/0.2/0.3`; rare `js_shell`/`paywall`/`Shopping` $\approx 6\text{–}30$) | Required Fix |
| :---: | :---: | :---: | :---: | :--- | :--- | :--- |
| `0.05` | **`59`** | Yes (`L310`) | **NO** | Feasible globally & per-slice | Global & `ok` feasible; sparse `js_shell`/`paywall`/`Shopping` **structurally `Feas. = No`** | Add LTT row (report `Feas. = No` honestly if slice $< 59$; use **EC-TS** shrinkage for sparse-slice calibration) |
| `0.10` | **`29`** | Yes (`L311`) | Yes (`L312`) | Feasible globally & per-slice | Global, `ok`, `boilerplate`/`truncated` feasible; rare slices `< 29` stay `Feas. = No` | Keep |
| `0.15` | **`19`** | **NO** | Yes (`L313`) | Feasible globally & per-slice | Global & medium slices feasible; ultra-rare `< 19` stay `Feas. = No` | Add CRC row |
| `0.20` | **`14`** | **NO** | Yes (`L314`) | Feasible globally & per-slice | Global & most slices feasible; `< 14` stay `Feas. = No` | Add CRC row |

> **February Two-Stage Execution & 2025–2026 Modern Baselines Alignment** (full tables in [`../PAPER_PROTOCOL.md`](../PAPER_PROTOCOL.md) §6.1–§6.2 & §8):
> - **Stage 1 (Public-Corpus Gate First, Isolated `.venv-ml`)**: Validate **EC-TS** + routing + retrieval hypotheses on `TNEWS`, `AG News`, and `20 Newsgroups` *before* committing 4-author hours to Stage 2 (`1,500–2,000` blind dual annotations).
> - **Modern Baselines to Plug Into §5 Results Tables**: Tier-1 (`ModernBERT`, `DeBERTa-v3-small`, quantized `Qwen2.5-0.5B`/`Qwen3-0.6B`), Tier-2 local quantized SLMs (`Qwen2.5-1.5B–3B`, `Qwen3-1.7B`, `Gemma-3-1B/4B`), and Retrieval 3-axis Pareto (`BGE-M3` / `bge-small-zh` / `multilingual-e5-small` INT8 vs. zero-download `hybrid-concept-v2` 256D across `Accuracy × Disk MB × CPU ms`).

### 4.5 `\texttt{}` Clutter Reduction Guide (`137` → Target `≤ 25–30`)

| Keep in `\texttt{}` (Strict Code Artifacts) | Move to Plain Text / `\emph{}` / Math / `\textsc{}` | Example Before → After |
| :--- | :--- | :--- |
| Script/file names: `gold.jsonl`, `provenance.json`, `scripts/run_paper_experiments.py` | Extraction labels in prose: *ok*, *boilerplate*, *JS-shell*, *paywall*, *truncated* (or small-caps/italic) | `\texttt{js\_shell}` → *JS-shell* (inside prose); keep raw key only once in schema table |
| CLI flags: `--hide-url`, `--fail-on-tbd` | IR metrics: `Recall@$k$` → Recall@$K_r$, `Hit@5` → Hit@5, `MRR@10` → MRR@10, `nDCG@10` → nDCG@10 | `\texttt{Recall@5/@10}` → Recall@5/@10 |
| Config/internal IDs: `chargram-v1`, `hybrid-concept-v2`, `mapped_7_label` (once) | Uncertainty scores: MSP, margin, inverse entropy, free energy | `\texttt{msp}, \texttt{margin}` → MSP, margin |
| External placeholders: `[ANONYMOUS_ARTIFACT_URL]`, `None` (when referring to Python sentinel) | Split modes & categories: domain, near-duplicate, temporal-group; Entertainment, Learning, News, … | `\texttt{temporal\_group}` → temporal-group split |

---

## 5. Collision-Free Master Notation Table

Drop this compact table near the start of Section 3 (`IEEE` editorial best practice). It resolves **all 6 major collisions (`k`, `c`, `\alpha`, `\gamma`, `r`, `n`)** and **3 secondary collisions (`e`, `b`, `m`)** in `main_lncs.tex`:

| Symbol | Old Colliding Meaning(s) in `main_lncs.tex` | New Unambiguous Meaning | Domain / Default |
| :--- | :--- | :--- | :--- |
| $K$ | Class count (already clean) | Number of canonical intake categories | $K = 7$ |
| $y, \hat{y} \in \{1,\dots,K\}$ | `c` collided with cost `c_2` & curation `c(i)` | Ground-truth / predicted class index | $\{1,\dots,7\}$ |
| $q \in \mathcal{Q}$ | `e_{\text{stat}}` collided with binary error `e_i` | DOM extraction status (`ok`, `boilerplate`, `js_shell`, `paywall`, `truncated`) | Categorical (`|\mathcal{Q}| = 5`) |
| $\varepsilon_i \in [0, B]$ | `e_i` collided with `e_{\text{stat}}` | Bounded prediction loss/error for item $i$ ($0$–$1$ error) | $B = 1$ |
| $r_{\text{key}} \in \mathcal{R}$ | `r` collided with revisit count `r` | Tier-0 deterministic rule key (with empirical precision prior $\hat{\pi}_{r_{\text{key}}}$) | Rule set $\mathcal{R}$ |
| $v_i \in \mathbb{Z}_{\ge 0}$ | `r` collided with Tier-0 rule key `r` | Pre-query revisit count for item $i$ in reading-depth prior | $v_i \ge 0$ |
| $\kappa_2 \ge 0$ | `c_2` collided with class index `c` & curation `c(i)` | Relative Tier-2 compute/abstention cost unit | $\kappa_2 \ge 0$ |
| $u(i) \in \{-1, 0, +1\}$ | `c(i)` collided with `c_2` & class index `c` | Explicit human curation prior (`+1` starred/deep, `-1` dismissed, `0` none) | $\{-1, 0, +1\}$ |
| $n_{\text{cal}}$ | `n` collided with `n`-gram | Held-out calibration-split sample size | $\mathbb{Z}_{>0}$ |
| $n_{\text{acc}}(\tau), e_{\text{acc}}(\tau)$ | `k(\tau)` collided with RRF `k` & `@k` cutoff | Accepted count and accepted error count at threshold $\tau$ | $0 \le e_{\text{acc}} \le n_{\text{acc}} \le n_{\text{cal}}$ |
| $k_{\text{RRF}}$ | `k` collided with `k(\tau)` & `@k` cutoff | Reciprocal rank fusion smoothing constant | Default $k_{\text{RRF}} = 60$ |
| $K_r$ | `@k` collided with `k(\tau)` & RRF `k` | Retrieval evaluation rank cutoff (e.g., Recall@$K_r$, Hit@$K_r$) | $K_r \in \{5, 10\}$ |
| $\alpha_{\text{risk}} \in (0, 1)$ | `\alpha` collided with wRRF depth weight `\alpha` | Target CRC / LTT risk tolerance | $\{0.05, 0.10, 0.15, 0.20\}$ |
| $\delta \in (0, 1)$ | Already clean | LTT family-wise failure probability | Default $\delta = 0.05$ |
| $\lambda_{\text{cost}} \ge 0$ | `\gamma` collided with wRRF decay weight `\gamma` | Routing cost-vs-accuracy trade-off weight in $\hat{g}(s, q) > \lambda_{\text{cost}}\kappa_2$ | Sweep $[0, \infty)$ |
| $w_d, w_u, w_{\rho} \ge 0$ | `\alpha, \beta, \gamma` collided with CRC `\alpha` & routing `\gamma` | wRRF weights on depth $d(i)$, curation $u(i)$, and recency $\rho(i, t_q)$ | $\psi(i) = w_d d(i) + w_u u(i) + w_{\rho}\rho(i, t_q)$ |
| $B_{\text{route}} \in [0, 1]$ | `b` collided with permutation exceedance `b` | Routing escalation budget fraction (sweep of 10 budgets) | $\{0.0, 0.05, \dots, 1.0\}$ |
| $b_{\text{perm}}, M_{\text{perm}}$ | `b, m` collided with budget `b` & retriever index `m` | Permutation test exceedance count and total draws: $(b_{\text{perm}}+1)/(M_{\text{perm}}+1)$ | $M_{\text{perm}} \ge 1{,}000$ |
| $j \in \{1,\dots,M_{\text{ret}}\}$ | `m` collided with permutation draws `m` | Retriever list index (`BM25`, `chargram`, `concept`), list weight $\omega_j$ | $M_{\text{ret}} = 3$ |
| $T_q > 0, \tau \in \mathbb{R}$ | Already clean (now indexed by $q$) | Calibration temperature (pooled or slice-conditional) & CRC/LTT acceptance threshold | $T_q > 0$ |
| $\nu_0 > 0$ | Previously collided with CRC/LTT threshold $\tau$ | EC-TS empirical-Bayes log-space shrinkage pseudocount (`shrinkage_n`) toward $T_{\text{global}}$ | Default $\nu_0 = 25.0$ |
| $H_{\text{days}} > 0$ | `H` (clean; clarified from entropy $H(\mathbf{p})$!) | Exponential recency half-life in days (frees $H(\mathbf{p})$ for Shannon entropy!) | Default $H_{\text{days}} = 30$ |
| $t_d, q_s, t_{\text{exp}}, t_q, t_i$ | Clean (`q_s` distinct from status $q$!) | Dwell (ms), scroll (%), expected read time (s), query timestamp, item timestamp | $t_i \le t_q$ enforced |

*(Bonus catch while building this table: `H` was also silently overloaded between Shannon entropy `H(\mathbf{p})` on L138 and temporal half-life `H` days on L186–L188! Renaming half-life to $H_{\text{days}}$ eliminates that hidden clash too.)*

---

## 6. Blueprint for Missing High-Impact Display Items

### 6.1 `Figure 1` Teaser Blueprint (3-Panel C3PO-Inspired Architecture Split)

Place **`Figure 1` at the top of page 2** (spanning full `12.2 cm` LNCS width or two-column `figure*` in ACM `sigconf`). Target height: **`4.6–5.2 cm`** (LNCS) / **`3.6–4.0 cm`** (`sigconf`).

```mermaid
flowchart LR
  subgraph A["Panel A: Local Capture & Noise (On-Device)"]
    A1["Browser DOM\n(ZH / EN, <= 1,000 chars)"] --> A2["Extraction Status q\nok | boilerplate | js_shell\npaywall | truncated"]
    A2 --> A3["PII Scrubber +\nSQLite WAL / FTS5"]
  end

  subgraph B["Panel B: Calibrated Intake Gate (Zero-Cloud Default)"]
    B1["Tier-0 Rules\nno conflict & pi >= tau_rule"] -->|accept| OUT1["Label + Provenance"]
    B1 -->|miss / conflict| B2["Tier-1 ONNX CPU\nCalibrator T_q + Free Energy"]
    B2 -->|"g_hat(s,q) <= lambda * kappa_2\n& s >= tau_CRC / tau_LTT"| OUT1
    B2 -->|defer| B3["Tier-2 Fallback\nor Abstain to Human"]
  end

  subgraph C["Panel C: Leakage-Safe Re-Finding (Pre-Query Only)"]
    C1["Query t_q\n(Hard Gate: t_i <= t_q)"] --> C2["3-List Fusion\nBM25 + chargram + concept"]
    C2 --> C3["Pre-Query Priors\ndepth d(i), curation u(i),\ndecay rho(i, t_q)"]
    C3 --> OUT2["wRRF vs. CombSUM/MNZ\n(Recall@K_r, Hit@K_r, Hurt %)"]
  end

  A3 --> B1
  A3 --> C2
```

*Visual polish notes for the final vector TikZ/PDF figure (do **not** ship the raw Mermaid box in LaTeX):*
- Colorblind-safe palette (e.g., Okabe–Ito slate `#334155`, teal `#0072B2`, amber `#E69F00`, muted crimson `#D55E00` only for abstention/leak-block gates).
- Draw a crisp **dashed privacy boundary** wrapping Panels A–C labeled *"User Device — Zero Mandatory Cloud Calls"*.
- Add a tiny bottom callout bar: **Unified Gate Principle** — *"Accept only when calibrated evidence passes risk & anti-leakage checks."*
- **Draft self-contained *IEEE*-style caption:**
  > **Figure 1.** Overview of *Information Diet Manager* (IDM), showing how calibrated evidence gating governs both noisy web intake and personal re-finding strictly on local hardware (Windows/Chrome, SQLite WAL/FTS5). **(A)** Bilingual (ZH/EN) page captures truncated to 1,000 characters receive an extraction-status tag $q$ and pass PII scrubbing before local storage. **(B)** Three-tier intake routing applies deterministic Tier-0 rules, a post-hoc calibrated Tier-1 CPU classifier with shift-safe free-energy scoring, and CRC/LTT or antitonic PAV cascade-gain deferral to Tier-2 or explicit human abstention. **(C)** Personal re-finding enforces $t_i \le t_q$ before fusing BM25, character $n$-gram, and concept rankings with observable reading-depth, human curation, and temporal-decay priors.

### 6.2 `Algorithm 1` Blueprint (`CAL-GATE`) + Explicit Big-O Complexity

Insert in Section 3.2 using `algorithm2e` or `algpseudocode` (add package to preamble when editing `main_lncs.tex`). Keep **pseudocode ≤ 22 lines** so it fits cleanly inside one column of ACM `sigconf`:

```text
Algorithm 1  CAL-GATE: Extraction-Aware Calibration and Three-Tier Evidence Gating
Input:  Calibration set D_cal = {(x_i, z_i, q_i, y_i, y_T2_i)}_{i=1}^{n_cal}, test item x = (title, url, text, q),
        risk tolerance alpha_risk, failure prob. delta, cost weight lambda_cost, Tier-2 cost kappa_2,
        rule precision floor tau_rule, control mode m_ctrl in {CRC, LTT, PAV}.
Output: Decision (hat_y, tier, score s, provenance tag).

// Offline Calibration Phase (fit once on D_cal; never inspect D_test)
1: Fit Tier-0 rule precisions pi_hat[r_key] and conflict map on D_cal.
2: Fit post-hoc calibrator (pooled T or shrunk slice-conditional T_q) minimizing NLL on D_cal.
3: Compute calibrated probabilities p_i and certainty score s_i (e.g., s_energy(z_i, q_i; T_{q_i})).
4: if m_ctrl == CRC then
5:     Sort {s_i} ascending; find smallest tau* such that Eq. (3) holds for all tau' >= tau*.
6: else if m_ctrl == LTT then
7:     n_min <- ceil(ln(delta) / ln(1 - alpha_risk)); scan distinct tau downward;
8:     accept largest feasible set with U_CP(e_acc(tau), n_acc(tau); delta) <= alpha_risk, stop on first fail.
9: else  // PAV cascade-gain deferral
10:    Partition {(s_i, q_i)} into tie-merged equal-mass bins; fit antitonic PAV curve g_hat(s, q).
11: end if

// Online Single-Item Edge Routing Phase
12: Evaluate Tier-0 rules R(x). If |R(x)| >= 1, no conflict flag, and pi_hat[r*] >= tau_rule:
13:    return (y_rule(r*), Tier-0, pi_hat[r*], "rule_accept").
14: Run Tier-1 ONNX CPU -> z(x) in R^K; compute p(z, q; T_q) and s = s_energy(z, q; T_q).
15: accept_flag <- (m_ctrl == PAV) ? (g_hat(s, q) <= lambda_cost * kappa_2) : (s >= tau*).
16: if accept_flag then return (argmax p, Tier-1, s, "calibrated_accept").
17: if Tier-2 model enabled then return (Tier-2(x), Tier-2, s, "escalated").
18: return (ABSTAIN, Human/Unknown, s, "abstained").
```

**Explicit Big-O Complexity Table** (add right below `Algorithm 1`, addressing *IEEE* rigor!):

| Phase / Routine | Time Complexity | Space Complexity | Notes |
| :--- | :--- | :--- | :--- |
| Temp. scaling fit (scalar $T$, $I$ iter.) | $O(I \cdot n_{\text{cal}} \cdot K)$ | $O(n_{\text{cal}} \cdot K)$ | Pure `float64`; milliseconds on CPU for $n_{\text{cal}} \le 2\text{k}, K = 7$ |
| CRC / LTT threshold scan | $O(n_{\text{cal}} \log n_{\text{cal}})$ | $O(n_{\text{cal}})$ | Dominated by sorting certainty scores; exact Beta/CP lookup per step |
| Antitonic PAV cascade-gain fit | $O(n_{\text{cal}} \log n_{\text{cal}} + B_{\text{bin}})$ | $O(n_{\text{cal}})$ | Single linear-time PAV stack pass after sorting & tie-merging |
| **Online Tier-0 → Tier-1 routing (1 page)** | $O(|\mathcal{R}_{\text{hit}}| + C_{\text{ONNX}}(L_{\max}) + K)$ | $O(K + |\mathcal{R}|)$ | $L_{\max} = 1{,}000$ chars; threshold/bin check is $O(\log B_{\text{bin}})$ |
| Pre-query wRRF fusion ($M_{\text{ret}}$ lists, depth $D$) | $O(M_{\text{ret}} \cdot D + U \log U)$ | $O(U)$ | $U \le M_{\text{ret}} D$ unique candidates; $t_i \le t_q$ check is $O(1)$/item |

*(Note: verify exact iteration/Clopper–Pearson solver complexity in the pure-stdlib Python harness before finalizing the LTT row!)*

### 6.3 *Nature*-Inspired 6-Display-Item Core Set (Main Body vs. Appendix/Artifact)

Current `main_lncs.tex` carries `7` tables + `2` figures = **`9` display items** (and still misses `Figure 1`, `Algorithm 1`, and a Notation Table!). Tightening to **`6` primary result/system display items** (+ compact Notation Table & `Algorithm 1` inline) creates breathing room in both venues:

| Display Item | LNCS (`15 pp`) | ACM `sigconf` (`9 pp`) | Action |
| :--- | :---: | :---: | :--- |
| **`Figure 1`** (3-panel IDM teaser, §6.1) | Main (p. 2) | Main (`figure*`, p. 2) | **NEW** — anchors whole story visually |
| **`Table 1`** (Capability matrix vs. 2024–2026 neighbors, §2.3) | Main (p. 3) | Main (`table*`) | **UPGRADE** — C3PO-style `✓/◐/✗` |
| **`Notation Table` + `Algorithm 1`** (§5, §6.2) | Main (§3.2) | Main (compact 1-col) | **NEW** — eliminates symbol bugs + adds Big-O |
| **`Table 2`** (`tab:datasets`, 8 public benchmarks + caveats) | Main (§4) | Compact `table*` or 4-col | **KEEP** — explicit `MIND`/`Tenrec` warnings |
| **`Table 3`** (Merged Headline Classification + Multi-Calibrator + Extraction delta?) *or* keep split | Main (§5.1, split if room) | Keep 2 compact tables or merge secondary rows to Appendix | **REMOVE `\resizebox`** on all tables |
| **`Table 4`** (`tab:risk_control_skeleton`: full 8-row CRC/LTT sweep) | Main (§5.1) | Main (8 compact rows) | **FIX** unmatched $\alpha \in \{0.05,0.10,0.15,0.20\}$ |
| **`Figure 2`** (2-panel Reliability + Risk–Coverage) | Main (§5.1) | Main (`figure*`, short ~3.0 cm) | Replace placeholder box with vector PGFPlots |
| **`Table 5`** (`tab:routing_skeleton`: budget `0.20` + HV + `Δ_IBC`?) | Main (§5.2) | Main (1-col compact) | Optionally add `Δ_IBC` (AutoMix) / `APGR` (RouteLLM) |
| **`Table 6`** (`tab:retrieval_skeleton`: R@5, H@5, MRR, nDCG, X-Ling, **Hurt %**) | Main (§5.3) | Main (`table*`) | **FIX** Fox & Shaw 1994; **add Hurt-Query %** (`2610.30612`) |
| **`Figure 3`** (2-panel Routing Pareto + Retrieval CI) | Main (§5.3) | Main (`figure*`, short ~3.0 cm) | Replace placeholder box with vector PGFPlots |
| `extraction_slices.tex`, `stratified_calibration.tex`, full CSV sweeps, annotation manual | Appendix / Artifact | Artifact only *(if CFP forbids appendix)* | Keeps main body sharp & scannable |

---

## 7. Dual-Venue Page Budget (`15 pp` LNCS vs. `9 pp` ACM `sigconf`)

Baseline verified from `build/main_lncs.log` & `CIKM_2027_PORTING_GUIDE.md`: current draft is **`12.0 pp` body/floats + `3.0 pp` references = `15.0 pp` total** (`0` overflow, `12` minor underfull hboxes). Adding `Figure 1`, `Algorithm 1`, Notation Table, and `14` new `.bib` entries (~`+0.85 pp` references in LNCS!) **requires intentional trimming** to stay `≤ 15.0 pp` in LNCS!

| Section | Current LNCS (`15 pp`) | Target LNCS (`≤ 15.0 pp` incl. refs!) | Target ACM `sigconf` (`≤ 9.0 pp` body + refs) | Main Compression / Expansion Lever |
| :--- | :---: | :---: | :---: | :--- |
| Title, Abstract, Keywords / CCS | 0.50 p | **0.45 p** | **0.42 p** | Abstract `226 → 169` words; remove `"70/30"` |
| **1. Intro + `Figure 1` teaser** | 1.80 p | **1.65 p** | **1.15 p** | Tighten 4 challenges & RQs; put `Figure 1` at top of p. 2 |
| **2. Related Work (`Table 1` matrix)** | 1.60 p | **1.35 p** | **0.85 p** | `✓/◐/✗` matrix replaces dense prose repetition |
| **3. Method** (Arch + Notation + Eqs. 1–8 + `Alg. 1` + Big-O) | 3.50 p | **3.55 p** | **2.45 p** | Notation table replaces inline re-definitions; compact `Alg. 1` |
| **4. Experimental Protocol (`Table 2`)** | 1.50 p | **1.05 p** | **0.85 p** | Move full stripped-field list & CLI flags to `ARTIFACT_EVALUATION.md` |
| **5. Results** (Tables 3–6 + Figs. 2–3) | 2.70 p | **2.40 p** | **2.25 p** | Remove `\resizebox`, drop Integrity Notice once `FROZEN_EVAL` lands (`-0.2 p`) |
| **6. Threats to Validity & Ethics** | 0.60 p | **0.45 p** | **0.50 p** | Compact 2-col table or tight bulleted risk/mitigation list (`CROWN` cited) |
| **7. Conclusion, Artifact (+ GenAI Disc.)** | 0.30 p | **0.25 p** | **0.40 p** | Mandatory ACM GenAI disclosure paragraph (verify 2027 CFP placement!) |
| **Subtotal (Body + Floats)** | **12.00 p** | **11.15 p** | **8.87 p** *(buffer 0.13 p)* | Tight LNCS buffer absorbs `14` new citations! |
| **References (`46 → 60` entries)** | **3.00 p** | **3.80 p** *(est. +0.80 p)* | **Unlimited** *(verify 2027 CFP)* | Check `splncs04` compresses URLs/notes cleanly; drop verbose `.bib` `note` fields if `> 15.0 pp` |
| **GRAND TOTAL** | **15.00 p** | **14.95 p (`≤ 15.0`!)** | **8.87 p + Refs** | If LNCS hits `15.2 pp`: trim `note` fields + merge Tables 3 & 4 or shrink `Figure 2/3` height to `2.7 cm` |

---

## 8. Draft BibTeX Reminder List (Pending PDF-Header Check!)

> **CRITICAL INTEGRITY GUARD:** Do **NOT** copy-paste these drafts blindly into `docs/research/references.bib`. Every entry below includes explicit `% TODO:` comments flagging exact fields (`author` full names, `booktitle`/`journal` volume/pages, `doi`, peer-reviewed venue status) that **must** be verified against the official PDF header, ACL Anthology, DBLP, or IEEE Xplore before merging. Zero author names, DOIs, or page ranges are guessed here!

### 8.1 Existing `references.bib` Items Needing Action (`3` items)

- `valkanas2025c3po` (`arXiv:2511.07396`, NeurIPS 2025): spot-check page range `84481--84522` against the NeurIPS 2025 PDF header.
- `xu2025scrc` (`arXiv:2512.12844v2`): check whether a peer-reviewed venue replaced the arXiv preprint before camera-ready.
- `bruch2023fusion` (`arXiv:2210.11934`, *ACM TOIS* 42(1), Art. 20, 2024): entry metadata is valid, **but** fix all 5 in-text citations in `main_lncs.tex` (`L90, L101, L198, L387, L388`) so it is cited strictly for **CC/TMM vs. RRF**, never `CombSUM`/`CombMNZ`! *(Optional: keep cite key `bruch2023fusion` to avoid churning diffs, or rename to `bruch2024fusion` alongside `main_lncs.tex`.)*

### 8.2 Draft Stubs for the `14` Missing References

> **Status update**: All `14` draft stubs below are now staged with verified metadata in [`missing_refs_verified_candidates.bib`](missing_refs_verified_candidates.bib) (`9 verified_complete`, `5 verified_preprint`, `0` duplicates against `../references.bib`).

```bibtex
% --- A. Six Newly Discovered Direct Routing / Conformal Neighbors ---

% TODO: verify full author list, exact title, peer-reviewed venue, pages, and DOI from PDF header
@article{c3_2024_cascade,
  author        = {TODO: verify from arXiv:2402.15991 PDF header},
  title         = {TODO: verify exact title (C3 cross-lingual confidence-calibrated cascade)},
  journal       = {arXiv preprint arXiv:2402.15991},
  year          = {2024},
  eprint        = {2402.15991},
  archivePrefix = {arXiv}
}

% TODO: verify full author list, exact title, peer-reviewed venue, pages, and DOI from PDF header
@article{cprouter_2025,
  author        = {TODO: verify from arXiv:2505.19970 PDF header},
  title         = {TODO: verify exact title (CP-Router conformal + entropy training-free EN/ZH router)},
  journal       = {arXiv preprint arXiv:2505.19970},
  year          = {2025},
  eprint        = {2505.19970},
  archivePrefix = {arXiv}
}

% TODO: verify full author list, exact title, peer-reviewed venue, pages, and DOI from PDF header
@article{conformal_alignment_2025,
  author        = {TODO: verify from arXiv:2510.17543 PDF header},
  title         = {TODO: verify exact title (Conformal Alignment edge-cloud MHT conditional coverage)},
  journal       = {arXiv preprint arXiv:2510.17543},
  year          = {2025},
  eprint        = {2510.17543},
  archivePrefix = {arXiv}
}

% TODO: verify full author list, exact title, IEEE Trans. Commun. vol/issue/pages/DOI from PDF header
@article{edge_cloud_expert_2026,
  author        = {TODO: verify from arXiv:2512.20012 PDF header},
  title         = {TODO: verify exact title (3-tier edge-cloud-human expert cascade)},
  journal       = {IEEE Transactions on Communications},
  year          = {2026},
  eprint        = {2512.20012},
  archivePrefix = {arXiv},
  note          = {TODO: verify final IEEE vol/no/pages/DOI vs. preprint}
}

% TODO: verify full author list, exact title, peer-reviewed venue, pages, and DOI from PDF header
@article{ucci_2026,
  author        = {TODO: verify from arXiv:2605.18796 PDF header},
  title         = {TODO: verify exact title (UCCI isotonic-calibrated margin cascade)},
  journal       = {arXiv preprint arXiv:2605.18796},
  year          = {2026},
  eprint        = {2605.18796},
  archivePrefix = {arXiv}
}

% TODO: verify full author list, exact title, peer-reviewed venue, pages, and DOI from PDF header
@article{cauc_2026,
  author        = {TODO: verify from arXiv:2609.11446 PDF header},
  title         = {TODO: verify exact title (CAUC post-hoc shared-scale heterogeneous cascade)},
  journal       = {arXiv preprint arXiv:2609.11446},
  year          = {2026},
  eprint        = {2609.11446},
  archivePrefix = {arXiv}
}

% --- B. Two Top-Venue Uncertainty & Shift-Calibration Anchors ---

% TODO: verify full author list, exact title, Nature volume/issue/pages/DOI from PDF header
@article{farquhar2024semantic,
  author  = {Farquhar, Sebastian and TODO: verify remaining authors},
  title   = {TODO: verify exact title (Semantic Entropy, Nature 2024)},
  journal = {Nature},
  year    = {2024},
  note    = {TODO: verify vol/pages/DOI}
}

% TODO: verify full author list, exact title, pages, and DOI from IEEE Xplore / PDF header
@article{tan2025eatac,
  author  = {Tan, TODO: verify initials and remaining authors},
  title   = {TODO: verify exact title (EATA-C)},
  journal = {IEEE Transactions on Pattern Analysis and Machine Intelligence},
  volume  = {47},
  number  = {8},
  year    = {2025},
  note    = {TODO: verify pages/DOI}
}

% --- C. Six Hybrid IR, Local-First & Re-Finding Anchors ---

% TODO: verify exact TREC-2 NIST SP 500-215 page range and exact paper title
@inproceedings{fox1994combination,
  author    = {Fox, Edward A. and Shaw, Joseph A.},
  title     = {Combination of Multiple Searches},
  booktitle = {Proceedings of the Second Text REtrieval Conference (TREC-2), NIST Special Publication 500-215},
  pages     = {TODO: verify exact page range against NIST PDF},
  year      = {1994}
}

% TODO: verify full author list, PVLDB vol/no/pages/DOI from PDF header
@article{wang2025balancing,
  author        = {Wang, TODO: verify full author list from arXiv:2508.01405},
  title         = {Balancing the Blend: TODO: verify subtitle},
  journal       = {Proceedings of the VLDB Endowment},
  year          = {2025},
  eprint        = {2508.01405},
  archivePrefix = {arXiv},
  note          = {TODO: verify vol/no/pages/DOI}
}

% TODO: verify full author initials, exact subtitle, venue status from arXiv:2610.30612 PDF header
@article{chauhan2026fusiontax,
  author        = {Chauhan, TODO and Agarwal, TODO},
  title         = {The Fusion Tax: TODO: verify subtitle},
  journal       = {arXiv preprint arXiv:2610.30612},
  year          = {2026},
  eprint        = {2610.30612},
  archivePrefix = {arXiv}
}

% TODO: verify full author list, exact subtitle, ACM ICTIR '26 pages/DOI from PDF header
@inproceedings{zerhoudi2026memex,
  author        = {Zerhoudi, TODO: verify full author list from arXiv:2606.29652},
  title         = {As We May Search: TODO: verify subtitle},
  booktitle     = {Proceedings of the ACM SIGIR International Conference on Theory of Information Retrieval (ICTIR '26)},
  year          = {2026},
  eprint        = {2606.29652},
  archivePrefix = {arXiv},
  note          = {TODO: verify pages/DOI}
}

% TODO: verify full author list, exact subtitle, venue status from arXiv:2607.20482 PDF header
@article{yang2026personatrail,
  author        = {Yang, TODO: verify full author list from arXiv:2607.20482},
  title         = {PersonaTrail: TODO: verify subtitle},
  journal       = {arXiv preprint arXiv:2607.20482},
  year          = {2026},
  eprint        = {2607.20482},
  archivePrefix = {arXiv}
}

% TODO: verify full author initials, exact title, ACM WWW '25 pages/DOI from PDF header
@inproceedings{ko2025crown,
  author        = {Ko, TODO and Ryu, TODO and Kim, TODO},
  title         = {{CROWN}: TODO: verify full title},
  booktitle     = {Proceedings of the ACM Web Conference (WWW '25)},
  year          = {2025},
  eprint        = {2310.09401},
  archivePrefix = {arXiv},
  note          = {Oral; TODO: verify pages/DOI}
}
```

---

## 9. Staged Revision Roadmap & Verification Checklist

Execute **only after owner sign-off on this blueprint** (especially the three decisions flagged below):

1. **Phase 0 — Owner Decisions (Before Touching `main_lncs.tex`):**
   - [ ] Pick final title (**Option A / B / C** in §1.3).
   - [ ] Pick **Eq. (6) revisit saturation policy** (**Option A** convex/normalized code+paper fix, **Option B** symmetric signed revisit term, or **Option C** freeze code + disclose ceiling verbatim).
   - [ ] Confirm whether Table 1 stays compact in LNCS or expands to full 9-row capability matrix, and whether Table 3/4 stay split or merge.
2. **Phase 1 — Bibliography Verification & Merge (`docs/research/references.bib`):**
   - [ ] Download/open PDF headers for all `14` entries in §8.2 + `valkanas2025c3po` + `xu2025scrc` + `fox1994combination`.
   - [ ] Replace every `TODO` with exact PDF-verified authors, titles, venues, volumes, pages, and DOIs.
   - [ ] Verify every `✓ / ◐ / ✗` cell in the upgraded `Table 1` capability matrix against those papers.
3. **Phase 2 — Core Manuscript Refactor (`main_lncs.tex`):**
   - [ ] Swap Abstract to *Nature*-funnel draft (§3.2); remove all `10` `"70/30"` meta-labels and fix the `130%` header bug (§1.4).
   - [ ] Fix `bruch2023fusion` → Fox & Shaw (1994) across `L90, L101, L198, L387, L388`; cite `2508.01405`, `2610.30612`, `2606.29652`, `2607.20482`, `2310.09401`, and the 6 routing neighbors.
   - [ ] Add Notation Table (§5), upgrade Eqs. (1)–(5) with explicit $q$ conditioning (§4.3), resolve Eq. (6) per Phase 0, reuse $\psi(i)$ in Eq. (8), complete all 8 Table 5 rows (§4.4).
   - [ ] Strip all `3` `\resizebox` wrappers, reduce `\texttt{}` from `137` to `≤ 30`, fix `savouring` → `savoring` and `L432` cross-ref, tighten em-dashes.
4. **Phase 3 — High-Impact Display Items:**
   - [ ] Create vector `Figure 1` teaser (3-panel, privacy boundary, colorblind-safe Okabe–Ito palette).
   - [ ] Add `Algorithm 1` (`CAL-GATE`) + Big-O table (§6.2); verify complexity matches Python implementation.
   - [ ] Upgrade all captions to self-contained *IEEE* standard.
5. **Phase 4 — Static Audit & Out-of-Tree Build:**
   - [ ] Run `.\.venv\Scripts\python.exe scripts/verify_paper_draft.py` (expect `0` undefined cites/refs, `0` leaks, balanced braces/envs).
   - [ ] Compile out-of-tree via TeX Live (`pdflatex → bibtex → pdflatex × 2`); verify **`≤ 15.0 pp` incl. references**, `0` overfull hboxes, `0` warnings beyond benign `amsmath \vec`.
   - [ ] Confirm `pdfinfo` contains no local OS username or identifying path metadata.
6. **Phase 5 — Frozen Real-Data Plug-In (`2027-05-10` Go/No-Go Gate):**
   - [ ] Replace `\TBD{...}` exclusively with `FROZEN_EVAL` outputs carrying SHA-256 `provenance.json` (`smoke_only: false`).
   - [ ] Add per-query **Hurt-Query %** (`2610.30612`), optional `Δ_IBC` (AutoMix), and native vs. `mapped_7_label` separations.
   - [ ] Run `.\.venv\Scripts\python.exe scripts/verify_paper_draft.py --fail-on-tbd` → exit `0`.
   - [ ] Re-verify `CIKM 2027` official CFP before porting to ACM `sigconf`.
