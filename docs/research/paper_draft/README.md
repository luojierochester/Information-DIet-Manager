# Paper Draft (`main_lncs.tex`) — Build & Submission Guide

> **Unified Thesis**: *Calibrated Evidence Gating for Local-First Information Diets: Jointly Governing Noisy Intake and Leakage-Safe Personal Re-Finding* — aligned with [`TOP_VENUE_WRITING_BLUEPRINT.md`](TOP_VENUE_WRITING_BLUEPRINT.md) (replacing the earlier split-ratio framing). The legacy [`main_lncs.tex`](main_lncs.tex) skeleton still awaits owner-approved integration (see [`PHASE1_MERGE_CHECKLIST.md`](PHASE1_MERGE_CHECKLIST.md)).
> **Current Status**: **Honest LaTeX skeleton only** — zero fabricated numbers, zero `SYNTHETIC_SMOKE_ONLY` results inserted, all empirical metrics held as `\TBD{...}` placeholders pending frozen real `gold.jsonl` and model runs.

---

## 1. Target Venues & Format Rules

| Venue | Format & Limit | Key Deadlines | Notes |
| :--- | :--- | :--- | :--- |
| **`APWeb-WAIM 2027`** (Primary) | Springer LNCS (`llncs.cls`), **≤ 15 pp incl. references**, double-blind | Round 1: `2027-03-09` (stretch) · Round 2: **`2027-05-14`** (primary) | Matches `main_lncs.tex` directly with `splncs04.bst`. |
| **`WISE 2027`** (Fallback) | Springer LNCS (`llncs.cls`), **≤ 15 pp incl. references**, double-blind | **`2027-07-31`** | Supports extended scale-up and revision rounds without format rewrite. |
| **`CIKM 2027`** (Parallel / Stretch) | ACM `sigconf` (hist. **9 pp + unlimited refs**; verify 2027 CFP) | CFP TBD | Requires porting notes in Section 3 below. |

### Staged Owner-Review Assets (Pending Integration)

These six staged entries (seven files) sit alongside the untouched legacy [`main_lncs.tex`](main_lncs.tex) skeleton and [`../references.bib`](../references.bib) (`46` entries) pending owner-approved integration:

| Asset | Purpose & Status |
| :--- | :--- |
| [`TOP_VENUE_WRITING_BLUEPRINT.md`](TOP_VENUE_WRITING_BLUEPRINT.md) | Restructuring blueprint: unified *calibrated evidence gating* thesis, editorial rules, collision-free notation table, and `main_lncs.tex` defect audit. |
| [`PHASE1_MERGE_CHECKLIST.md`](PHASE1_MERGE_CHECKLIST.md) | VS Code handoff checklist: three required owner decisions, step-by-step merge order, experiment gate commands, and metric/missing-data specs. |
| [`missing_refs_verified_candidates.bib`](missing_refs_verified_candidates.bib) | `14` staged BibTeX candidates (`9` `verified_complete` + `5` `verified_preprint`, `0` duplicates against `../references.bib`), awaiting PDF-header micro-checks. |
| [`fig1_teaser_concept.svg`](fig1_teaser_concept.svg) & [`fig1_teaser_print.svg`](fig1_teaser_print.svg) | Conceptual Figure 1 SVGs (zero empirical curves): wide schematic (`960 × 320`) and print-legible stacked edition (`600 × 320`, `6.34–7.49 pt` at LNCS `12.2 cm` / `9.25–10.93 pt` at ACM `17.8 cm`). |
| [`algorithm1_gated_intake.tex`](algorithm1_gated_intake.tex) | Standalone `algorithm2e` pseudocode (`Cal-Gate`, `0` errors in TeX Live 2025 `llncs` + `pdflatex`). |
| [`tables_booktabs_preview.tex`](tables_booktabs_preview.tex) | Standalone LNCS `12.2 cm` `booktabs` Tables 1–5 (zero `\resizebox`, unified notation, exact `LTT` $n_{\min} = \{59, 29, 19, 14\}$ at $\delta = 0.05$, `\TBD{--}` placeholders only; `0` errors / `0` Overfull / `0` Underfull in TeX Live 2025). |

---

## 2. Build & Verification Instructions

### 2.1 Static Integrity Check (Always Run First)
From repository root:
```powershell
.\.venv\Scripts\python.exe scripts/verify_paper_draft.py
```
This pure-stdlib verifier checks:
1. Every `\cite{...}` / `\citep{...}` / `\citet{...}` key exists verbatim in `docs/research/references.bib`.
2. Every `\ref{...}` / `\eqref{...}` / `\autoref{...}` / `\cref{...}` matches a defined `\label{...}`.
3. Balanced `\begin{env}` / `\end{env}` and `{` / `}` (ignoring `%` comments while catching escaped `\\%`).
4. Zero `SYNTHETIC_SMOKE_ONLY` leaks and zero double-blind leaks (author usernames, personal paths, non-placeholder emails) across raw lines including comments.

Optional strict pre-submission flag (fails if any `\TBD{...}` remains):
```powershell
.\.venv\Scripts\python.exe scripts/verify_paper_draft.py --fail-on-tbd
```

### 2.2 Compiling `main_lncs.tex` (Out-of-Tree Build Recommended)
Avoid polluting git with `.aux`, `.bbl`, `.blg`, `.log`, or `.pdf` build files. From repository root on Windows PowerShell with TeX Live 2025:
```powershell
# Stage an isolated temp copy (avoids TeX Live openin_any/openout_any restrictions on `../references`)
$stage = Join-Path $env:TEMP "idm_lncs_build"
New-Item -ItemType Directory -Force -Path $stage | Out-Null
$enc = New-Object System.Text.UTF8Encoding($false)
$src = [IO.File]::ReadAllText((Resolve-Path "docs/research/paper_draft/main_lncs.tex"), $enc) `
  -replace '\\bibliography\{\.\./references\}', '\bibliography{references}'
[IO.File]::WriteAllText("$stage\main_lncs.tex", $src, $enc)
Copy-Item "docs/research/references.bib" "$stage\references.bib"

Push-Location $stage
pdflatex -interaction=nonstopmode -halt-on-error main_lncs.tex
bibtex main_lncs
pdflatex -interaction=nonstopmode -halt-on-error main_lncs.tex
pdflatex -interaction=nonstopmode -halt-on-error main_lncs.tex
Pop-Location
```
Verify:
- Zero LaTeX errors, zero `Citation '...' undefined`, zero `Reference '...' undefined`.
- Total page count **≤ 15 pages including references** (`pdfinfo "$build\main_lncs.pdf"` or inspect final page).

*(If you plug in auto-generated PGFPlots/TikZ figures from `scripts/paper_figures.py`, add `\usepackage{pgfplots}` and `\pgfplotsset{compat=1.18}` in the preamble.)*

### 2.3 Plugging In Real `FROZEN_EVAL` Tables & Figures
Once real frozen runs complete via `scripts/run_paper_experiments.py --gold ... --splits ... --emit-figures --out-dir out/paper_run_domain`:
1. Confirm `out/paper_run_domain/provenance.json` has `"data_regime": "FROZEN_EVAL"` and `"smoke_only": false`.
2. Copy `out/paper_run_domain/tables/*.tex` into `docs/research/paper_draft/tables/` and `out/paper_run_domain/figures/*.tex` into `docs/research/paper_draft/figures/` (do **not** copy any `SYNTHETIC_SMOKE_ONLY` run!).
3. Uncomment the `\input{tables/*.tex}` and `\input{figures/*.tex}` lines inside Section 5 of `main_lncs.tex`, remove the placeholder `\TBD{}` tables/boxes, and check column widths against LNCS's `12.2 cm` text width.
4. Re-run `scripts/verify_paper_draft.py --fail-on-tbd` and rebuild the PDF to confirm **≤ 15 pp**.

---

## 3. Porting Notes: Springer LNCS → ACM `sigconf` (`CIKM 2027`)

Always verify the official 2027 Call for Papers before porting:
1. Replace `\documentclass[runningheads]{llncs}` with `\documentclass[sigconf,anonymous,review]{acmart}` (drop `anonymous,review` only for camera-ready).
2. Remove `\usepackage[T1]{fontenc}`, `\usepackage[utf8]{inputenc}`, and `\usepackage[hidelinks]{hyperref}` (loaded/configured by `acmart`).
3. Move `\begin{abstract}...\end{abstract}` **before** `\maketitle`; replace `\institute{...}` with `\affiliation{...}` and replace `\keywords{...}` with `\begin{CCSXML}...\end{CCSXML}` + `\ccsdesc` + `\keywords{...}` (ACM CCS concepts).
4. Replace `\bibliographystyle{splncs04}` with `\bibliographystyle{ACM-Reference-Format}` (double-check `natbib` citation style compatibility).
5. **Tight 9-page main-body budget** (refs unlimited historically):
   - Convert wide tables (`tab:positioning`, `tab:datasets`, `tab:calibrators_skeleton`, `tab:retrieval_skeleton`) to `table*` spanning two columns where helpful, or trim columns to fit `8.5 cm` single-column width.
   - Move detailed per-slice tables (`extraction_slices.tex`, `stratified_calibration.tex`), full budget-sweep rows, and secondary hyperparameter grids into an appendix / supplementary artifact section.
   - Check ACM Artifact Badge metadata (`Artifacts Available`, `Artifacts Evaluated — Functional/Reusable`) and anonymize `[ANONYMOUS_ARTIFACT_URL]`.

---

## 4. Camera-Ready Checklist (`% TODO:` Audit)

### 4.1 `docs/research/references.bib` Verification (`% TODO:` entries)
- [x] `aggarwal2024automix`: updated with all 13 verified NeurIPS 2024 authors, `volume = {37}`, `pages = {131000--131034}`, `year = {2024}`, `doi = {10.52202/079017-4164}` (`eprint = {2310.12963}` kept).
- [x] `cohen1960kappa`: verified `volume = {20}`, `number = {1}`, `pages = {37--46}`, and added `doi = {10.1177/001316446002000104}`.
- [x] `sun2016thuctc`: updated `note` with academic-free / commercial-license-required clause and official acknowledgement phrase (`"THUCTC"`).
- [x] `xu2020clue`: added verified ACL Anthology DOI `10.18653/v1/2020.coling-main.419`.
- [x] `wu2020mind`: added verified ACL Anthology DOI `10.18653/v1/2020.acl-main.331`.
- [x] `yuan2022tenrec`: confirmed `volume = {35}`, `pages = {11480--11493}`, and final author `Qie, Xiaohu`.
- [ ] `valkanas2025c3po`: upgraded to NeurIPS 2025 `@inproceedings` (`volume = {38}`, `eprint = {2511.07396}`); **spot-check page range `84481--84522` against the NeurIPS 2025 PDF header before final camera-ready**.
- [ ] `xu2025scrc`: updated `note` (`v1 Dec 2025; v2 Apr 2026 arXiv preprint`; set-valued prediction sets, not singleton top-1); **check whether a peer-reviewed venue replaced `arXiv:2512.12844v2` before final camera-ready**.

### 4.2 Empirical & Protocol Gates
- [ ] 50-item pilot completed with pairwise `Cohen's κ ≥ 0.75` on `category`.
- [ ] Frozen `gold.jsonl` (1,500–2,000 items, `overlap = 350`) with SHA-256 hash recorded.
- [ ] All three split modes (`domain`, `neardup`, `temporal_group`) show `0` cross-split overlap in `leakage_audit`.
- [ ] Future set-valued SCRC extension (`xu2025scrc`, `arXiv:2512.12844v2`: Stage 1 $S_{\lambda_1}(X)$, Stage 2 nested sets $C_{\lambda_2}(X)$) kept distinct from singleton CRC/LTT (locking $|C(X)| \equiv 1$ collapses to SGR/LTT; SCRC-I's union-bound margin $\sqrt{\frac{1}{2n}\ln\frac{4|\Lambda_1||\Lambda_2|}{\delta}}$ requires $n \gtrsim 700\text{–}2{,}250$, targeting large public splits such as `THUCNews`/`AG News`/`TNEWS` rather than tiny splits).
- [ ] `MIND` explicitly remains labeled *click-only (no dwell time)*; `Tenrec` explicitly remains labeled *engagement proxy only*.
- [ ] Native-taxonomy results on `THUCNews`, `TNEWS`, `AG News`, `BBC News`, `20 Newsgroups`, and `ChnSentiCorp` reported separately from `mapped_7_label` transfer tables.
- [ ] `scripts/verify_paper_draft.py --fail-on-tbd` exits `0` (zero `\TBD{}` remaining, zero leaks, zero missing citations or dangling refs).
- [ ] Double-blind PDF metadata scrubbed (`\hypersetup{pdfauthor={},pdftitle={}}` or verify `pdfinfo` shows no local username) before upload.
- [ ] Final PDF page count **≤ 15 pp incl. references** (LNCS) or CFP-specified limit (`CIKM`).
- [ ] De-anonymize author block, emails, acknowledgments, and artifact URL **only** for camera-ready post-acceptance.
