# CIKM 2027 ACM `sigconf` Porting & Compression Guide

> **Status, CCF Official Rank & CFP Caveat**: **`CIKM 2027` is our primary CCF-B target** (`ccf.org.cn`: `CIKM` / `DASFAA` = **CCF-B**; `SIGIR` / `WWW` / `KDD` = **CCF-A**; `APWeb-WAIM` = **CCF-C**; `WISE` = **CCF-C** *[noting third-party trackers sometimes mislabel WISE as B]*; `ECIR` = **CCF-C** in `ccf.org.cn` *[CORE-A / often informally grouped with B — verify official 7th-edition PDF]*). Official **`CIKM 2027`** CFP dates, exact page limits, and GenAI disclosure wording remain TBD until the Call for Papers launches. This blueprint targets the **historical ACM `sigconf` Research Track format (9 pages of main content + unlimited references + mandatory GenAI usage disclosure)** as a parallel CCF-B port from our verified **15-page Springer LNCS draft (`main_lncs.tex`: 12 pp body/floats + 3 pp references)** for the **`2027-05-10` go/no-go gate** (primary LNCS venue: `APWeb-WAIM 2027` Round 2, `2027-05-14`, CCF-C).
> **Unified Thesis & Core CCF-B Algorithmic Differentiation**: Targets the unified *calibrated evidence gating* thesis from [`TOP_VENUE_WRITING_BLUEPRINT.md`](TOP_VENUE_WRITING_BLUEPRINT.md), anchored algorithmically by **Extraction-Conditioned Empirical-Bayes Temperature Scaling (`EC-TS`)** ($\log T_q^{\text{shrunk}} = \frac{n_q}{n_q + \nu_0}\log T_q + \frac{\nu_0}{n_q + \nu_0}\log T_{\text{global}}$, fallback to $T_{\text{global}}$ for $n_q < 5$ or unseen $q$; implemented & unit-tested in `scripts/paper_calibration.py`) plus **2025–2026 modern local baselines** (Tier-1 encoders, Tier-2 local quantized SLMs, and INT8 neural retrieval 3-axis Pareto). Legacy [`main_lncs.tex`](main_lncs.tex) still awaits owner-approved integration (see [`PHASE1_MERGE_CHECKLIST.md`](PHASE1_MERGE_CHECKLIST.md)).

---

## 1. Preamble, Metadata & Toolchain Mapping (`llncs` → `acmart`)

| LNCS (`main_lncs.tex`) | ACM `sigconf` (`main_cikm2027.tex`) | Notes |
| :--- | :--- | :--- |
| `\documentclass[runningheads]{llncs}` | `\documentclass[sigconf,anonymous,review]{acmart}` | Drop `anonymous,review` only for camera-ready post-acceptance. |
| `\usepackage[T1]{fontenc}`, `\usepackage[utf8]{inputenc}`, `\usepackage[hidelinks]{hyperref}` | **Remove** | Handled internally by `acmart`; avoid option clashes. |
| `\usepackage{amsmath,amssymb,booktabs,graphicx,multirow,url,xcolor,array}` | Keep `booktabs,graphicx,multirow,xcolor,array` (verify `amssymb` clash with `newtxmath` loaded by `acmart`) | `acmart` already loads `amsmath`, `hyperref`, and `url`. |
| `\titlerunning{...}` | `\title[Short Running Title]{Full Title}` | Optional bracketed short title for headers. |
| `\author{Anonymous Author(s)}` + `\institute{...}` | `\author{Anonymous Author(s)}` + `\affiliation{\institution{Anonymous}\country{Anonymous}}` + `\email{[ANONYMOUS_EMAIL]}` | Keep zero identifying paths/usernames in text, comments, or PDF metadata. |
| `\maketitle` then `\begin{abstract}...\end{abstract}` | **`\begin{abstract}...\end{abstract}` BEFORE `\maketitle`** | Mandatory `acmart` ordering; otherwise abstract drops or errors. |
| `\keywords{...}` (inside abstract) | `\begin{CCSXML}...\end{CCSXML}` + `\ccsdesc[...]{...}` + `\keywords{...}` (before `\maketitle`) | Required by ACM TAPS / submission checker. |
| `\bibliographystyle{splncs04}` | `\bibliographystyle{ACM-Reference-Format}` | `acmart` loads `natbib`; audit `\cite{...}` vs `\citet{...}` / `\citep{...}` prose grammar. |
| `\hypersetup{pdfauthor={},pdftitle={}}` | Set via `acmart` PDF options; verify `pdfinfo` shows no local OS username | Double-blind check before upload. |

### Recommended ACM CCS Concepts (generate exact XML via `dl.acm.org/ccs`)
- `Information systems → Personalization` (primary, weight `500`)
- `Information systems → Combination, fusion and federated search` (weight `500`)
- `Computing methodologies → Model verification and validation` / `Machine learning approaches` (weight `300`) — *or* `Information systems → Retrieval effectiveness` (weight `300`)
- `Human-centered computing → Empirical studies in ubiquitous and mobile computing` (weight `100`, optional local-first desktop framing)

*(Verify exact taxonomy labels in the ACM CCS 2012 generator before finalizing `\begin{CCSXML}`.)*

---

## 2. Per-Section Page Budget (15 pp LNCS → 9.0 pp ACM `sigconf` + Unlimited Refs)

Current LNCS baseline measured via TeX Live 2025 (`main_lncs.aux`): **12.0 pp body/floats + 3.0 pp references = 15.0 pp total**. ACM two-column `sigconf` packs roughly 1.25–1.35× more words per page than single-column LNCS (`12.2 cm` column), so trimming prose redundancy + relocating secondary tables yields a realistic **9.0 pp** main body.

| Section | Current LNCS Pages | Target `sigconf` Budget | Concrete Compression Action |
| :--- | :---: | :---: | :--- |
| Title, Abstract, CCS, Keywords | p. 1 (top ~0.5 p) | **0.45 p** | Trim abstract to ~170–180 words under the unified *calibrated evidence gating* thesis (aligned with [`TOP_VENUE_WRITING_BLUEPRINT.md`](TOP_VENUE_WRITING_BLUEPRINT.md), replacing legacy split-ratio wording pending owner-approved integration into [`main_lncs.tex`](main_lncs.tex)) + honest no-result disclaimer. |
| **1. Introduction** (RQs + Contribs) | pp. 1–2 (~1.8 p) | **1.00 p** | Fold 4 challenges into compact inline/tight bulleted list; tighten RQ1–RQ3 to 2 lines each. |
| **2. Related Work & Positioning** | pp. 3–4 (~1.6 p) | **0.90 p** | Keep condensed 2-col `table*` positioning matrix (`tab:positioning`); merge prose paragraphs. |
| **3. Method** (3.1 Arch + 3.2 Routing + 3.3 Retrieval) | pp. 4–7 (~3.5 p) | **2.35 p** | Keep Eqs. (1)–(8) under the unified *calibrated evidence gating* framing (intake gating §3.2 = 1.45 p; architecture §3.1 + re-finding gating §3.3 = 0.90 p; legacy `main_lncs.tex` headers/equations still await owner-approved integration). Move SCRC sample-size derivation note to Appendix A; summarize 7 pooled + EC-TS calibrator definitions in 1 compact paragraph. |
| **4. Experimental Protocol & Datasets** | pp. 8–9 (~1.5 p) | **1.05 p** | Compact `tab:datasets` (`table*` or trimmed 4-col single-col); move full field-stripping list & loader CLI specs to Appendix B / Artifact doc. |
| **5. Results & Ablations** (RQ1/RQ2/RQ3) | pp. 9–12 (~2.7 p) | **2.25 p** | **Primary empirical tables + 2 compact two-panel figures** (see Section 3 below); replace skeleton `\TBD{}` with `FROZEN_EVAL` booktabs rows only. |
| **6. Threats to Validity & Ethics** | pp. 11–12 (~0.6 p) | **0.55 p** | Convert 8 numbered threats into a tight 2-column-width `itemize` or compact risk/mitigation table (keep MIND click-only & Tenrec engagement caveats explicit!). |
| **7. Conclusion, Artifact & GenAI Disclosure** | p. 12 (~0.3 p) | **0.45 p** | Include mandatory ACM GenAI Usage Disclosure paragraph (check exact 2027 CFP placement rule — inside main 9 pp vs. after refs). |
| **References** | pp. 13–15 (~3.0 p) | **Unlimited** | Historical CIKM policy excludes references from the 9-page limit (re-verify in 2027 CFP). |
| **Total Main Content** | **12.0 pp** | **9.00 pp** | Buffer: target **8.75–8.95 pp** before camera-ready tweaks. |

---

## 3. Table & Figure Disposition Matrix (Main Body vs. Appendix / Artifact)

| Artifact / Label | LNCS Location | `sigconf` Action | Target Placement |
| :--- | :--- | :--- | :--- |
| `tab:positioning` | p. 3 | **KEEP** (convert to `table*`, compact 6-row) | Main (Sec. 2) |
| `tab:datasets` | p. 9 | **KEEP** (convert to `table*` or drop prose redundancy; retain `MIND`/`Tenrec` warnings) | Main (Sec. 4) |
| `tab:classification_skeleton` (`tables/classification.tex`) | p. 9 | **KEEP** (single-col or `table*`, core RQ1 headline) | Main (Sec. 5.1) |
| `tab:calibrators_skeleton` (`tables/calibrators.tex`) | p. 10 | **KEEP** (tight `table*`; primary Tier-1 only — move secondary model rows to Appendix) | Main (Sec. 5.1) |
| `tab:risk_control_skeleton` (`tables/risk_control.tex`) | p. 10 | **KEEP** (show $\alpha \in \{0.05, 0.10, 0.15, 0.20\}$; full `n_min`/`n_tested` cols to CSV) | Main (Sec. 5.1) |
| `fig:reliability_risk` (`reliability_diagram.tex`, `risk_coverage.tex`) | p. 11 | **KEEP** (`figure*`, short height ~3.2 cm) | Main (Sec. 5.1) |
| `tab:routing_skeleton` (`tables/routing_policies.tex` + `routing_pareto.tex`) | p. 11 | **MERGE & KEEP** (budget `0.20` + Policy HV column in one table) | Main (Sec. 5.2) |
| `tab:retrieval_skeleton` (`tables/retrieval.tex` + `rrf_ablation.tex`) | p. 12 | **KEEP** (`table*`, headline R@5/Hit@5/MRR@10/nDCG@10 + wRRF vs. CombSUM/CombMNZ) | Main (Sec. 5.3) |
| `fig:routing_retrieval` (`routing_pareto.tex`, `retrieval_ablation.tex`) | p. 12 | **KEEP** (`figure*`, short height ~3.2 cm) | Main (Sec. 5.3) |
| `tables/extraction_slices.tex` | companion | **MOVE** (summarize delta in 2 sentences in Sec. 5.1) | Appendix / Artifact |
| `tables/stratified_calibration.tex` | companion | **MOVE** (summarize `ZH` vs. `EN` gap in 1 sentence in Sec. 5.1) | Appendix / Artifact |
| Full budget-sweep rows (`routing_pareto.csv`) | companion | **MOVE** | Supplementary Artifact |
| Secondary `rrf_ablation.csv` grid & `native_label` vs. `mapped_7_label` per-dataset tables | companion | **MOVE** (cite summary headline deltas in text) | Appendix / Artifact |
| Annotation manual rules & PII scrubber field list | Sec. 4.1 | **MOVE** | Supplementary Artifact (`ANNOTATION_MANUAL.md`) |

*(If the CIKM 2027 CFP prohibits an appendix in the review PDF, host moved tables exclusively in the anonymized artifact bundle at `[ANONYMOUS_ARTIFACT_URL]`.)*

---

## 4. ACM Bibliography, CCS & Artifact Checklist

- [ ] Switch `\bibliographystyle{splncs04}` → `\bibliographystyle{ACM-Reference-Format}` and verify zero BibTeX warnings.
- [ ] Resolve the two pending `% TODO:` entries in `docs/research/references.bib` (from `README.md` §4.1):
  - [ ] `valkanas2025c3po`: spot-check page range `84481--84522` against the NeurIPS 2025 PDF header.
  - [ ] `xu2025scrc`: check whether a peer-reviewed venue replaced `arXiv:2512.12844v2`.
- [ ] Verify every `@inproceedings`/`@article` has complete `doi` (or `url`/`eprint`), `pages`, and `year` per ACM Reference Format rules.
- [ ] Verify `natbib` grammar: `\cite{...}` becomes bracketed `[1]`, while author-subject citations should use `\citet{...}` where prose names authors.
- [ ] Generate and insert valid `\begin{CCSXML}...\end{CCSXML}` + `\ccsdesc` tags (ACM portal auto-checks CCS presence).
- [ ] Audit ACM Artifact Review badge metadata (`Artifacts Available`, `Artifacts Evaluated — Functional/Reusable`) and confirm `[ANONYMOUS_ARTIFACT_URL]` leaks zero identifying info.
- [ ] Confirm zero `SYNTHETIC_SMOKE_ONLY` strings and run `.\.venv\Scripts\python.exe scripts/verify_paper_draft.py --tex docs/research/paper_draft/main_cikm2027.tex --fail-on-tbd`.

---

## 5. GenAI Disclosure & `2027-05-10` Go/No-Go Gate

### Mandatory ACM GenAI Usage Disclosure Checklist
- Follow the ACM Policy on Authorship & GenAI (verify updated wording in the CIKM 2027 CFP): disclose **every** generative AI tool used for editing, coding assistance, or boilerplate drafting (tool name, version, scope, and human verification performed).
- Confirm **zero** AI-generated empirical numbers, citations, or unverified claims; every metric must trace to a `FROZEN_EVAL` `provenance.json` SHA-256 manifest.
- Confirm AI tools are **not** listed as authors.

### `2027-05-10` Go/No-Go Decision Gate (Following Two-Stage February Execution)
| Gate Criterion | GO (port & submit **`CIKM 2027`**, **CCF-B**, once CFP opens) | NO-GO (hold on LNCS **`APWeb-WAIM 2027`** Round 2 `2027-05-14` / **`WISE 2027`** `2027-07-31`, both **CCF-C**) |
| :--- | :--- | :--- |
| **Stage 1 Public Gate (First)** | `TNEWS`, `AG News`, and `20 Newsgroups` completed FIRST in isolated `.venv-ml`, confirming statistically significant **EC-TS** & routing gains before Stage 2 human annotation. | Public hypothesis check skipped, failed, or only `SYNTHETIC_SMOKE_ONLY` outputs exist. |
| **Stage 2 Pilot & Gold Corpus** | `gold.jsonl` frozen (`1,500–2,000` items, `overlap=350`, pilot `κ ≥ 0.75`, `check_annotation_readiness.py` exit `0`). | Incomplete annotation, `κ < 0.75`, or unresolved adjudications. |
| **2025–2026 Modern Baselines & EC-TS** | **EC-TS** (`fit_extraction_conditioned_temperature_scaling`) benchmarked alongside 7 pooled calibrators (**7 pooled + EC-TS**) across Tier-1 modern encoders (`ModernBERT`, `DeBERTa-v3-small`, quantized `Qwen2.5-0.5B`/`Qwen3-0.6B`), Tier-2 local quantized SLMs (`Qwen2.5-1.5B–3B`, `Qwen3-1.7B`, `Gemma-3-1B/4B`), and retrieval INT8 neural Pareto (`BGE-M3` / `bge-small-zh` / `multilingual-e5-small` vs. zero-download `hybrid-concept-v2` 256D across `Accuracy × Disk × CPU ms`) across `domain`, `neardup`, and `temporal_group` splits with `0` overlap. | Only legacy MNB/fixture runs exist, or modern baselines / retrieval Pareto comparison missing. |
| **LTT `n_min` Split Integrity** | Large-public ($n_{\text{cal}} \ge 1\text{k–}3\text{k}$) vs. small-web ($n_{\text{cal}} \approx 300\text{–}400$) LTT `n_min` (`59/29/19/14` at $\delta=0.05$) strictly honored; sparse `js_shell`/`paywall`/`Shopping` slices report `Feas. = No` honestly while EC-TS shrinkage handles sparse calibration. | Sparse-slice LTT guarantees overclaimed or `native_label` vs. `mapped_7_label` conflated (`Tenrec`/`MIND` caveats omitted). |
| **Official CFP Verification** | `CIKM 2027` CFP published; exact page limit, anonymity rule, appendix policy, and GenAI disclosure verified. | CFP still TBD — do not finalize formatting assumptions early. |
| **Build & Integrity** | Compiled PDF ≤ CFP page limit, zero undefined refs/citations, `verify_paper_draft.py --fail-on-tbd` exits `0`. | Overflow, broken citations, or remaining `\TBD{}`. |
