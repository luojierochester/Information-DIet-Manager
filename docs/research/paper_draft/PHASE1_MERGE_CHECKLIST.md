# Phase 1 Merge Checklist (VS Code Handoff Guide)

> **Purpose**: Practical, owner-facing handoff checklist for merging the staged top-venue assets into [`main_lncs.tex`](main_lncs.tex) and [`../references.bib`](../references.bib) in VS Code, followed by the pre-submission experiment gate (`2027-02-01` → `2027-05-10`).
> **Current Edit Boundary**: Zero edits have been applied to [`main_lncs.tex`](main_lncs.tex) (`440` lines, `15` pp compiled locally) or [`../references.bib`](../references.bib) (`46` entries, all cited). Every empirical metric remains held as `\TBD{...}` (`217` total) pending frozen real-data runs.
> **Founding Principle**: *"Manage the information you take in every day just like you manage your diet."* Keep every edit focused on **nutritional quality, extraction-noise calibration, and leakage-safe re-finding** — never productivity policing or domain-blocking against leisure.

---

## 1. Three Required Owner Decisions (Decide Before Editing `main_lncs.tex`)

Confirm all three decisions below before touching [`main_lncs.tex`](main_lncs.tex) or [`../references.bib`](../references.bib):

| # | Decision | Verified Issue on Disk | Options / Approval Action |
| :-: | :--- | :--- | :--- |
| **1** | **Unify thesis & remove `"70/30"` + `130%` header bug** | [`main_lncs.tex`](main_lncs.tex) has `10` self-referential ratio labels (`3×` `70/30`, `3×` `70%`, `4×` `30%`) across `L38, L57, L78, L107, L119, L166`. Section 3's three subsection headers sum to **`30% + 70% + 30% = 130%`**. Related companion docs also retain `"70/30"` labels (see §5). | Approve retiring all `"70/30"` meta-labels in favor of the unified **calibrated evidence gating** thesis and picking title **Option A (recommended)**, **B**, or **C** from [`TOP_VENUE_WRITING_BLUEPRINT.md`](TOP_VENUE_WRITING_BLUEPRINT.md) §1.3–§1.4. |
| **2** | **Approve merging `14` BibTeX candidates + fix `CombSUM`/`CombMNZ` attribution** | [`missing_refs_verified_candidates.bib`](missing_refs_verified_candidates.bib) stages `14` verified candidates (`9 verified_complete`, `5 verified_preprint`, `0` duplicates against `references.bib`). [`main_lncs.tex`](main_lncs.tex) (`L90, L101, L198, L387, L388`) still misattributes `CombSUM`/`CombMNZ` to `bruch2023fusion` instead of Fox & Shaw (1994) (`RELATED_WORK_AND_CITATIONS.md` was already corrected in Round 15 `9e8d621`). | Approve appending the `14` entries (after the 5 micro-checks in §2.1), citing `fox1994combination` for `CombSUM`/`CombMNZ`, and restricting `bruch2023fusion` strictly to **CC/TMM vs. RRF**. Note two key renames vs. blueprint stubs: `su2026cprouter` (was `cprouter_2025`) and `wang2026balancing` (was `wang2025balancing`). |
| **3** | **Eq. (6) revisit saturation policy** | In [`main_lncs.tex`](main_lncs.tex) (`L174–L181`), `0.6 + 0.4 = 1.0` hits the $\mathrm{clip}_{[-1,1]}$ ceiling on fully read, `100%`-scrolled items, clamping the revisit bonus $\min(0.25, 0.10\ln(1+v_i))$ to **`0.00`** while still boosting bounced pages (`+0.25`). | Pick **Option A** (rescale by `1/1.25` — **requires updating Python code + unit tests**), **Option B** (convex `0.50 / 0.30 / 0.20` with signed revisit term — **requires updating code + tests**), or **Option C** (keep code frozen and disclose the `+1.0` saturation ceiling verbatim, matching current [`algorithm1_gated_intake.tex`](algorithm1_gated_intake.tex) `L20–L24, L57`). **Never let prose silently diverge from code.** |

---

## 2. Step-by-Step VS Code Merge Order

> **VS Code Tip**: [`paper_draft/.vscode/settings.json`](.vscode/settings.json) sets `"latex-workshop.latex.autoBuild.run": "onSave"`. Temporarily pause auto-build (or complete Steps 1–4 as a single clean save batch) to avoid noisy mid-edit undefined-citation warnings.

### Step 1 — Merge `missing_refs_verified_candidates.bib` & Run 5 PDF-Header Micro-Checks

1. Complete the **5 pending PDF-header micro-checks** listed at the bottom of [`missing_refs_verified_candidates.bib`](missing_refs_verified_candidates.bib) (plus the **2 existing `% TODO:` entries** in [`../references.bib`](../references.bib)):
   - [ ] `hou2026edgecloudexpert` (*IEEE TCOM* `74:9713--9728`, `2026`): verify issue number and IEEE DOI on IEEE Xplore PDF header.
   - [ ] `wang2026balancing` (*PVLDB* `19(8):1715--1730`, `2026`): verify exact `10.14778/...` DOI on vldb.org or ACM DL PDF header.
   - [ ] `ko2025crown` (*ACM WWW '25*, `1911--1921`): verify whether presentation was an Oral before mentioning `"Oral"` in prose (currently omitted safely).
   - [ ] `yang2026personatrail` (`arXiv:2607.20482`): verify exact `v1`/`v2` submission dates (month omitted due to snippet mismatch) and ACL ARR / venue outcome.
   - [ ] `kotte2026ucci` (`arXiv:2605.18796`): verify whether Forecast@ICML 2026 workshop paper is non-archival or has proceedings metadata.
   - [ ] *(Existing `references.bib`)* `valkanas2025c3po`: spot-check page range `84481--84522` against the NeurIPS 2025 PDF header.
   - [ ] *(Existing `references.bib`)* `xu2025scrc`: check whether a peer-reviewed venue replaced `arXiv:2512.12844v2`.
2. Append the reviewed `14` entries into [`../references.bib`](../references.bib) (`46 → 60` entries), optionally cleaning the non-rendering `L2` comment (`Route B (70/30)`).
3. Update all `5` `bruch2023fusion` misattributions in [`main_lncs.tex`](main_lncs.tex) (`L90, L101, L198, L387, L388`) to separate `fox1994combination` (`CombSUM`/`CombMNZ`) from `bruch2023fusion` (`CC/TMM` vs. `RRF`), and sync [`../RELATED_WORK_AND_CITATIONS.md`](../RELATED_WORK_AND_CITATIONS.md) (`L17, L29` + §4 checklist).

### Step 2 — Notation Sweep, Eq. (1)–(6) Update & Prose Polish

Cross-reference the full collision-free table in [`TOP_VENUE_WRITING_BLUEPRINT.md`](TOP_VENUE_WRITING_BLUEPRINT.md) §5 when sweeping [`main_lncs.tex`](main_lncs.tex) (equations, prose, tables, and captions):

| Colliding Old Symbol(s) | Replacement Symbol | Scope |
| :--- | :--- | :--- |
| `c` (class / `c_2` cost / `c(i)` curation) | $y, \hat{y}$ (class), $\kappa_2$ (Tier-2 cost), $u(i)$ (human curation) | §3.2–§3.3, `Alg. 1` |
| `k` (`k(\tau)` accepted / RRF `k` / `@k` cutoff) | $n_{\text{acc}}(\tau), e_{\text{acc}}(\tau)$; $k_{\text{RRF}}=60$; $K_r \in \{5,10\}$ | §3.2–§3.3, §4–§5 |
| `e_{\text{stat}}` vs. `e_i` | $q \in \mathcal{Q}$ (extraction status) vs. $\varepsilon_i \in [0, B]$ (loss/error) | §3.2, Eqs. (1)–(5) |
| `\alpha` (CRC risk vs. wRRF depth weight) | $\alpha_{\text{risk}}$ vs. $w_d$ | Eqs. (3)–(4), Eq. (8), Table 5 |
| `\gamma` (routing cost weight vs. wRRF decay weight) | $\lambda_{\text{cost}}$ vs. $w_{\rho}$ (and `\beta` → $w_u$) | Eq. (5), Eq. (8) |
| `r` (Tier-0 rule key vs. revisit count) | $r_{\text{key}} \in \mathcal{R}$ vs. $v_i \in \mathbb{Z}_{\ge 0}$ | §3.2–§3.3, Eq. (6) |
| `n` (cal. size vs. `n`-gram) & `b, m` (budget/perm./list) | $n_{\text{cal}}$; $B_{\text{route}}$; $b_{\text{perm}}, M_{\text{perm}}$; $j \in \{1,\dots,M_{\text{ret}}\}$ | §3.2–§3.3, §4 |
| `H` (Shannon entropy vs. half-life days) | $H(\mathbf{p})$ (entropy) vs. $H_{\text{days}}=30$ (half-life) | Eq. (2), Eq. (7) |
| `\tau` (EC-TS shrinkage vs. CRC/LTT threshold) | $\nu_0 = 25.0$ (EC-TS shrinkage pseudocount) vs. $\tau$ (CRC/LTT acceptance threshold) | Eq. (1), Eqs. (3)–(4) |

Also apply in the same sweep:
- [ ] Replace Abstract with the *Nature*-funnel draft (Blueprint §3.2) and remove all `10` `"70/30"`/`70%`/`30%` labels (fixing the `130%` §3 header bug).
- [ ] Make extraction status $q \in \mathcal{Q}$ explicit in Eqs. (1)–(5) and integrate the newly implemented **Extraction-Conditioned Empirical-Bayes Temperature Scaling (`EC-TS`)** formula ($\log T_q^{\text{shrunk}} = \frac{n_q}{n_q + \nu_0}\log T_q + \frac{\nu_0}{n_q + \nu_0}\log T_{\text{global}}$, fallback to $T_{\text{global}}$ for $n_q < 5$ or unseen $q$, implemented in `scripts/paper_calibration.py`) as the core CCF-B algorithmic differentiation over pooled $T$ (Blueprint §4.3; **7 pooled + EC-TS** calibrators).
- [ ] Apply Owner Decision #3 to Eq. (6) (`L174–L181`); reuse $\psi(i)$ inside Eq. (8) (`L193–L196`) rather than expanding twice.
- [ ] Complete all **8 rows** of Table 5 (`tab:risk_control_skeleton`, `L310–L314`): add LTT `0.05` ($n_{\min}=59$) and CRC `0.15` / `0.20` (LTT $n_{\min}=\{59, 29, 19, 14\}$ at $\delta=0.05$).
- [ ] Remove all `3` `\resizebox{\textwidth}{!}{...}` wrappers (`L259, L281, L376`); cut `\texttt{}` from `137` → `≤ 30`; fix `savouring` (`L38`) → `savoring`; fix awkward cross-ref on `L432`; trim `8` Unicode em-dashes (`—`).
  - Staged print-ready reference template: [`tables_booktabs_preview.tex`](tables_booktabs_preview.tex) (standalone `\input`-able LNCS `12.2 cm` `booktabs` + `tabular*` skeletons for Tables 1–5, zero `\resizebox`, unified §5 notation, exact 8-row CRC/LTT sweep with $n_{\min}=\{59,29,19,14\}$, all empirical cells `\TBD{--}`).
- [ ] Upgrade `Table 1` (`tab:positioning`) to the C3PO-inspired `✓/◐/✗` matrix (verify every cell against the actual PDFs) and check total LNCS page budget (**`≤ 15.0 pp` incl. references**, since `+14` entries add ~`+0.80 pp`).

### Step 3 — Include `algorithm1_gated_intake.tex` & Add `algorithm2e` Preamble

1. In [`main_lncs.tex`](main_lncs.tex) preamble (currently `L3–L12` only load `amsmath,amssymb,array,booktabs,graphicx,multirow,url,xcolor,hyperref`), add:
   ```latex
   \usepackage[ruled,vlined,linesnumbered]{algorithm2e}
   ```
   *(`amsmath,amssymb` are already loaded.)*
2. Insert in Section 3.2 (and place the compact Big-O table from Blueprint §6.2 right underneath):
   ```latex
   \input{algorithm1_gated_intake}
   ```
3. **Consistency check before building**:
   - [`algorithm1_gated_intake.tex`](algorithm1_gated_intake.tex) currently reflects **Option C** on `L57` (`0.6\tilde{t}_d + 0.4\tilde{q}_s + \min(0.25, 0.10\ln(1+v_i))`). If Owner Decision #3 chooses Option A or B, update `L57` and its header comment (`L20–L24`) in lockstep with the Python code.
   - `L36` writes pooled $T$ in $s_{\mathrm{energy}}$ while `p_{i,c}` and Phase II note $T_{q_i}$/$T_q$ (honestly explained in `L16–L19` fidelity notes). Keep that wording aligned with the paper prose.
   - [`verify_paper_draft.py`](../../../scripts/verify_paper_draft.py) records active `\input{...}` entries in its JSON report but **does not recursively lint inside `\input{...}` files** — inspect `algorithm1_gated_intake.tex` via `pdflatex` too (or pass `--tex` manually when needed).

### Step 4 — Prepare `fig1_teaser_concept.svg` (Print-Legibility Check + Vector PDF Export)

`pdflatex` cannot embed `.svg` natively without `--shell-escape`. Export [`fig1_teaser_concept.svg`](fig1_teaser_concept.svg) to vector PDF first, then include via `\includegraphics[width=\textwidth]{fig1_teaser_concept.pdf}` (inside `figure` for LNCS or `figure*` for ACM `sigconf`).

> **CRITICAL Print-Legibility Finding** (`viewBox="0 0 960 320"`, 3:1 aspect ratio, `font-size` range **`5.2 px` to `10.4 px`**, typical body label **`7.9 px`**):
>
> | Target Width | Rendered Height | Scale Factor | Smallest (`5.2 px`) | Typical Body (`7.9 px`) | Largest Header (`10.4 px`) | Print Verdict |
> | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
> | **LNCS `12.2 cm` (`345.83 pt`)** | `4.07 cm` | `0.360×` | **`1.87 pt`** | **`2.85 pt`** | **`3.75 pt`** | **Too small for print** (well below ~6–7 pt floor) |
> | **ACM `sigconf` `17.8 cm` (`504.57 pt`)** | `5.93 cm` | `0.526×` | **`2.73 pt`** | **`4.15 pt`** | **`5.47 pt`** | **Still cramped** (headers < 6 pt; subscripts < 3 pt) |
>
> **Action before camera-ready**: Either reflow Panel A/B/C into a taller stacked layout (e.g., `2` rows, ~`580–640 px` wide canvas) or increase SVG font sizes (`≥ 16.5–19 px` for LNCS `12.2 cm` or `≥ 11.5–13.5 px` for ACM `17.8 cm`) so rendered text stays **`≥ 6–7 pt`** in print. Also verify font substitution (`Arial, Helvetica, sans-serif`) during export.
>
> **Print-legible companion staged**: [`fig1_teaser_print.svg`](fig1_teaser_print.svg) (`viewBox="0 0 600 320"`, three stacked bands, `11–13 px` fonts → **`6.34–7.49 pt`** at LNCS `12.2 cm` and **`9.25–10.93 pt`** at ACM `17.8 cm`). Export it with the same Inkscape/`rsvg-convert` commands below when preparing the camera-ready PDF.

**Vector PDF export commands** (run from `docs/research/paper_draft/`, pick whichever tool is installed):
```powershell
# Option 1: Inkscape (preserves crisp vector paths & converts fonts reliably with --export-text-to-path if needed)
inkscape fig1_teaser_concept.svg --export-type=pdf --export-filename=fig1_teaser_concept.pdf

# Option 2: librsvg (fast, lightweight vector PDF)
rsvg-convert -f pdf -o fig1_teaser_concept.pdf fig1_teaser_concept.svg
```
Keep the conceptual-architecture disclaimer in the caption (*no empirical curves plotted*) and double-check Okabe–Ito contrast in grayscale print preview.

### Step 5 — Static Verification & VS Code LaTeX Workshop Build

1. **Run the pure-stdlib draft verifier** from repo root:
   ```powershell
   .\.venv\Scripts\python.exe scripts/verify_paper_draft.py
   ```
   *(Expected pre-results state: `0` missing citations, `0` dangling refs, balanced envs/braces, `0` smoke-stamp or double-blind leaks. Add `--fail-on-tbd` **only** at final submission after real `FROZEN_EVAL` numbers replace `\TBD{...}`.)*
2. **Build in VS Code (LaTeX Workshop)**:
   - Open `docs/research/paper_draft/` as a folder (or ensure LaTeX Workshop reads [`paper_draft/.vscode/settings.json`](.vscode/settings.json), which sits inside `paper_draft/`, **not** repo root `.vscode/`).
   - Run recipe **`pdflatex -> bibtex -> pdflatex x2 (LNCS)`** (`pdflatex-build` → `bibtex-build` with `BIBINPUTS: "..;"` → `pdflatex-build` ×2, writing outputs to `build/`).
   - *OS note*: `BIBINPUTS: "..;"` uses Windows semicolon syntax; Linux/macOS contributors need `":"`.
   - *Fallback CLI out-of-tree build* (matches [`README.md`](README.md) §2.2, avoids TeX Live `openin_any` issues on `../references`):
     ```powershell
     $stage = Join-Path $env:TEMP "idm_lncs_build"
     New-Item -ItemType Directory -Force -Path $stage | Out-Null
     $enc = New-Object System.Text.UTF8Encoding($false)
     $src = [IO.File]::ReadAllText((Resolve-Path "docs/research/paper_draft/main_lncs.tex"), $enc) `
       -replace '\\bibliography\{\.\./references\}', '\bibliography{references}'
     [IO.File]::WriteAllText("$stage\main_lncs.tex", $src, $enc)
     Copy-Item "docs/research/references.bib" "$stage\references.bib"
     Copy-Item "docs/research/paper_draft/algorithm1_gated_intake.tex" "$stage\"
     # Copy fig1_teaser_concept.pdf once exported!
     Push-Location $stage
     pdflatex -interaction=nonstopmode -halt-on-error main_lncs.tex
     bibtex main_lncs
     pdflatex -interaction=nonstopmode -halt-on-error main_lncs.tex
     pdflatex -interaction=nonstopmode -halt-on-error main_lncs.tex
     Pop-Location
     ```
3. **Post-build sanity checks**: `0` undefined citations/refs, `0` overfull hboxes, **`≤ 15.0` pages incl. references** (LNCS), and `pdfinfo` shows zero local OS username or path metadata.

---

## 3. Pre-Submission Experiment Gate (`2027-02-01` → `2027-05-10`)

> **Verified Official CCF Ranks (`ccf.org.cn`)**:
> - **CCF-A**: `SIGIR`, `WWW`, `SIGKDD` (`KDD`).
> - **CCF-B**: **`CIKM 2027`** (primary CCF-B target; verify official CFP before porting per [`CIKM_2027_PORTING_GUIDE.md`](CIKM_2027_PORTING_GUIDE.md)) and `DASFAA`.
> - **CCF-C**: **`APWeb-WAIM 2027`** (Round 1 stretch `2027-03-09`; primary LNCS Round 2 **`2027-05-14`**), **`WISE 2027`** (LNCS fallback `2027-07-31`; *note third-party sites sometimes mislabel WISE as CCF-B*), and `ECIR` *(officially CCF-C in `ccf.org.cn` despite CORE-A / strong European IR standing — verify official 7th-edition PDF before treating as B)*.

> **Two-Stage February Execution Gate (Mandatory Order — Validate Public Before Human Hours)**:
> 1. **Stage 1 (`2027-02-01` – `2027-02-10`, Isolated `.venv-ml`)**: Run **`TNEWS`**, **`AG News`**, and **`20 Newsgroups`** FIRST to validate **EC-TS** (`fit_extraction_conditioned_temperature_scaling`) + 2025–2026 modern baselines before spending 4-author annotation time:
>    - **Tier-1 modern encoders / compact classifiers**: `ModernBERT`, `DeBERTa-v3-small`, quantized `Qwen2.5-0.5B` / `Qwen3-0.6B`;
>    - **Tier-2 local quantized SLMs**: `Qwen2.5-1.5B–3B`, `Qwen3-1.7B`, `Gemma-3-1B` / `Gemma-3-4B`;
>    - **Retrieval 3-axis Pareto**: `BGE-M3` / `bge-small-zh` / `multilingual-e5-small` (INT8) vs. zero-download `hybrid-concept-v2` (256D) across **Accuracy × Disk MB × CPU Latency (ms)**.
> 2. **Stage 2 (`2027-02-11` – `2027-03-07`)**: Only after Stage 1 validates the core thesis, execute the 50-item pilot (`κ ≥ 0.75`) and scale to `1,500–2,000` blind dual annotations (`overlap = 350`).
> 3. **Large-Public vs. Small-Web LTT `n_min` Discipline ($\delta = 0.05$)**: Large public calibration splits ($n_{\text{cal}} \ge 1\text{k–}3\text{k}$) clear all LTT thresholds (`n_min = 59 / 29 / 19 / 14` for $\alpha_{\text{risk}} \in \{0.05, 0.10, 0.15, 0.20\}$) globally and per-slice. On the `1,500–2,000` web corpus (`0.5/0.2/0.3` → $n_{\text{cal}} \approx 300\text{–}400$), rare `js_shell` / `paywall` / `Shopping` slices ($n_q \approx 6\text{–}30$) are structurally infeasible for per-slice LTT at $\alpha_{\text{risk}} = 0.05$ (`n_min = 59`) — **report `Feas. = No` honestly**, use **EC-TS** empirical-Bayes shrinkage ($\nu_0 = 25$, `min_slice_n = 5`) for sparse-slice calibration, and run pooled LTT + per-slice empirical risk diagnostics (see [`../PAPER_PROTOCOL.md`](../PAPER_PROTOCOL.md) §6.2).

Run all commands from repository root inside the isolated Python environment (`.venv` for pure-stdlib evaluation harness; separate `.venv-ml` for February ML training/inference); **never** commit `data/private/`, `id_map.json`, or downloaded public corpora.

### 3.1 Public Dataset Loaders (Zero Network; Always Use `-m`)

Package-relative imports fail if invoked directly as `scripts/paper_datasets/load_*.py`. Verbatim example pattern from [`ARTIFACT_EVALUATION.md`](ARTIFACT_EVALUATION.md) §5 and [`../PAPER_PROTOCOL.md`](../PAPER_PROTOCOL.md) §9.2:

```powershell
.\.venv\Scripts\python.exe -m scripts.paper_datasets.load_ag_news --input-path data/public/ag_news --max-chars 1000 --out out/public_ag_news.jsonl
.\.venv\Scripts\python.exe -m scripts.paper_datasets.load_mind_proxy --input-path data/public/mind --out out/public_mind_proxy.jsonl
.\.venv\Scripts\python.exe -m scripts.paper_datasets.load_tenrec_proxy --input-path data/public/tenrec --out out/public_tenrec_proxy.jsonl
```

All `8` verified module invocations under `scripts/paper_datasets/` (shared optional flags: `--no-truncate`, `--limit <N>`, `--manifest-out <path.json>`):
- `python -m scripts.paper_datasets.load_thucnews` (`THUCNews`, native ZH news vs. `mapped_7_label`)
- `python -m scripts.paper_datasets.load_tnews` (`CLUE TNEWS`, 15-class short headlines)
- `python -m scripts.paper_datasets.load_ag_news` (`AG News`, 4-class EN news)
- `python -m scripts.paper_datasets.load_bbc_news` (`BBC News`, 5-class EN; `tech` left `None`)
- `python -m scripts.paper_datasets.load_20newsgroups` (`20 Newsgroups`, Usenet forum shift)
- `python -m scripts.paper_datasets.load_chnsenticorp` (`ChnSentiCorp`, **sentiment-only**, `mapped_7_label=None`)
- `python -m scripts.paper_datasets.load_tenrec_proxy` (`Tenrec`, **ENGAGEMENT PROXY ONLY** — not browser dwell/scroll)
- `python -m scripts.paper_datasets.load_mind_proxy` (`MIND`, **CLICK-ONLY PROXY — NO DWELL TIME / NO SCROLL**)

### 3.2 Blind Annotation, IAA, Gold Freeze, Grouped Splits & Readiness Gate

Copied verbatim from [`ARTIFACT_EVALUATION.md`](ARTIFACT_EVALUATION.md) §3.2 (add `--hide-url` to `export-blind` for URL-free text-only ablations; **always pass `--id-map`** to `merge-gold`, or `url`, `domain_group`, and `canonical_url_hash` are dropped):

```powershell
# Step A: Export blind shards (add --hide-url for URL-free text-only ablations)
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py export-blind `
  --input data/private/exported_items.jsonl --seed 42 --overlap 350 --overlap-ways 2 `
  --annotators a,b,c,d --hide-url --out-dir data/private/blind_shards

# Step B: Compute pairwise Cohen's kappa, Fleiss' kappa, confusion matrix & blind adjudicate.jsonl
# Gate: pilot pairwise Cohen's kappa >= 0.75 on category before scaling to 1,500-2,000 items.
.\.venv\Scripts\python.exe scripts/paper_annotation_tools.py iaa `
  --inputs data/private/blind_shards/a.jsonl data/private/blind_shards/b.jsonl `
           data/private/blind_shards/c.jsonl data/private/blind_shards/d.jsonl `
  --out-dir data/private/iaa_report

# Step C: Merge base annotations + resolved adjudications + id_map.json into immutable SHA-256 gold.jsonl (+ gold.jsonl.summary.json)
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

*(Optional `--min-split-items` defaults to `10` when `--min-items >= 50`. Verify `splits_*.json["leakage_audit"]` reports `0` cross-split overlaps across `doc_uid`, `canonical_url_hash`, `content_hash`, `neardup_component_id`, and — for `domain` mode — `domain_group`.)*

### 3.3 Frozen Evaluation Run (`FROZEN_EVAL`) & Final Pre-Submission Check

```powershell
# Smoke check ONLY (outputs stamped SYNTHETIC_SMOKE_ONLY — NEVER cite in the paper!)
.\.venv\Scripts\python.exe scripts/run_paper_experiments.py --smoke-synthetic --seed 42 --out-dir out/smoke_paper

# Official FROZEN_EVAL run (repeat per split: domain, neardup, temporal_group)
.\.venv\Scripts\python.exe scripts/run_paper_experiments.py `
  --gold data/private/gold.jsonl `
  --splits data/private/splits_domain.json `
  --predictions-dir data/private/predictions `
  --qrels data/private/qrels.json `
  --seed 42 --n-resamples 2000 --emit-figures `
  --out-dir out/paper_run_domain

# Final strict manuscript gate (exits 0 only when zero \TBD{...} remain)
.\.venv\Scripts\python.exe scripts/verify_paper_draft.py --fail-on-tbd
```

Confirm `out/paper_run_domain/provenance.json` reports `"data_regime": "FROZEN_EVAL"` and `"smoke_only": false`, and record hardware specs (RAM, CPU, storage, Chrome/ONNX versions, power mode) separately from `scripts/run_benchmarks.py` synthetic latency fixtures. See [`../PAPER_PROTOCOL.md`](../PAPER_PROTOCOL.md) §8 for the `2027-03-29` → `2027-05-10` ablation, red-team, and sign-off milestones (and verify CIKM 2027 CFP before porting).

---

## 4. Metric Conventions & Missing-Data Policy (Round 10–12 / R10-2 Spec)

Exact semantics verified against [`../../../scripts/paper_retrieval_eval.py`](../../../scripts/paper_retrieval_eval.py), [`../../../scripts/paper_calibration.py`](../../../scripts/paper_calibration.py), and [`../../../scripts/run_paper_experiments.py`](../../../scripts/run_paper_experiments.py):

| Metric / Function | Formula & Sign Convention | Strict Missing-Data / `None` Semantics | Output Path in `results.json` |
| :--- | :--- | :--- | :--- |
| **`hurt_query_rate`** *(per-query)* | Aligned by query ID: `best_single(q) = max(valid single scores for q)`; **`delta(q) = fused(q) - best_single(q)`** (`hurt` if `< -tie_tol`, `helped` if `> +tie_tol`, `tied` otherwise; default `tie_tol = 1e-12`). **Positive `mean_delta` = fusion helped** *(opposite sign from `fusion_tax_pct`!)*. | Missing/non-finite fused scores or queries with zero valid single scores are skipped and counted in `n_skipped` (**no zero imputation**). If `n_valid == 0`, rates and `mean_delta` are `None`. | `retrieval.details.rrf_ablation.fusion_diagnostics.methods.<method>.<metric>.hurt_query_rate` |
| **`fusion_tax_pct`** *(scalar)* | **`(best_single - fused) / best_single * 100`** (`> 0.0` = fusion **degraded** / positive tax; `== 0.0` = tied; `< 0.0` = fusion **improved** / net gain). Note **opposite sign** from `hurt_query_rate.mean_delta`! | Returns `None` when either input is `None`/non-finite or when `best_single <= 0.0` (never fabricates `0.0` or divides by zero). | `retrieval.details.rrf_ablation.fusion_diagnostics.methods.<method>.<metric>.fusion_tax_pct` |
| **`delta_ibc`** *(AutoMix `Delta_IBC` %)* | `IBC(M) = (P_M - P_weak) / (C_M - C_weak)`; `IBC_base = (P_strong - P_weak) / (C_strong - C_weak)`; **`Delta_IBC = ((IBC(M) - IBC_base) / IBC_base) * 100.0`**. | Returns **`None` — never `0.0`** — when any input is `None`/non-finite, `method_cost <= weak_cost`, `strong_cost <= weak_cost`, or `strong_perf <= weak_perf`. Reasons emitted in `delta_ibc_none_reasons`. | `routing_pareto.delta_ibc_by_policy` and `routing_pareto.efficiency_diagnostics.delta_ibc_by_budget` |
| **`apgr`** *(RouteLLM APGR)* | Trapezoidal integral of PGR over strong-model call fraction, normalized by the **observed** cost-fraction span **`x_max - x_min`** (**zero extrapolation** beyond observed points). Duplicate `cost_frac` values are averaged before integration (order-invariant). Optional `[c_min, c_max]` crop. Paired with `cpt` (`cpt_targets: [0.5, 0.8]`, minimum observed `c` without interpolation). | Drops `None`/non-finite entries. Returns `None` when `strong_perf <= weak_perf`, `< 2` distinct valid `cost_frac` points remain, or span is `0`. Reasons logged in `apgr_none_reasons`. | `routing_pareto.apgr_by_policy`, `routing_pareto.cpt_by_policy`, `routing_pareto.efficiency_diagnostics` |
| **`fuse_cc_tmm`** *(missing-doc policy)* | Convex Combination (CC) with TMM normalization (`bruch2023fusion`). **Two explicit policies**: **`missing_policy="zero"`** *(default)* treats an unretrieved document's score as the theoretical infimum `m_t` (normalized `0.0`), matching Bruch et al. (2024) top-*k* union fusion and `compute_linear_fusion`; **`missing_policy="renormalize"`** drops absent retrievers from that document's convex weight denominator so no floor value is imputed. | Runner emits a `cc_tmm_fusion` row in `rrf_ablation.{csv,tex}` **only** when explicit `theoretical_mins` are supplied (never guesses bounds). **Negate SQLite FTS5 `bm25()` scores before supplying `m_t = 0.0`!** Missing score maps / empty-fusion queries tracked in `n_queries_missing_score_maps` and `n_queries_skipped_empty_fusion`. | `retrieval.details.rrf_ablation.cc_tmm` (and `rrf_ablation.{csv,tex}`) |

---

## 5. Quick Read-Only Audit Snapshot (Non-Blocking Companion Drift)

Items observed during the read-only audit of [`../RELATED_WORK_AND_CITATIONS.md`](../RELATED_WORK_AND_CITATIONS.md) and sibling docs (**not edited** in this checklist step — fold into the Phase 1/2 commit):

1. [`../RELATED_WORK_AND_CITATIONS.md`](../RELATED_WORK_AND_CITATIONS.md):
   - **[Resolved — R18-4]**: Replaced legacy `(Route B, 70/30)` header labels with the unified *calibrated evidence gating* thesis.
   - **[Resolved — R15 (`9e8d621`)]**: `CombSUM / CombMNZ` attribution separated from `bruch2023fusion` (now cites Fox & Shaw 1994 / staged `fox1994combination`).
   - **[Resolved — R15 (`9e8d621`)]**: Summary section added for all `14` staged candidates in [`missing_refs_verified_candidates.bib`](missing_refs_verified_candidates.bib).
   - **[Resolved — R15 (`9e8d621`)]**: §4 checklist synced to `[x]` for `aggarwal2024automix`, `cohen1960kappa`, `sun2016thuctc`, `xu2020clue`, `wu2020mind`, and `yuan2022tenrec`; only `valkanas2025c3po` and `xu2025scrc` remain open `% TODO:` items in [`../references.bib`](../references.bib).
2. **[Resolved — R17 (`3dfcdda`)]** [`README.md`](README.md) & [`CIKM_2027_PORTING_GUIDE.md`](CIKM_2027_PORTING_GUIDE.md): updated from `"70/30"` framing to the unified *calibrated evidence gating* thesis (legacy [`main_lncs.tex`](main_lncs.tex) still awaits Decision #1).
3. [`fig1_teaser_concept.svg`](fig1_teaser_concept.svg): verified conceptual-only disclaimer, Okabe–Ito palette, and zero empirical curves — **only print font scaling** (§2 Step 4) needs adjustment before LNCS/ACM camera-ready PDF export (addressed by [`fig1_teaser_print.svg`](fig1_teaser_print.svg)).
4. [`tables_booktabs_preview.tex`](tables_booktabs_preview.tex): staged standalone LNCS `12.2 cm` `booktabs` skeletons (Tables 1–5, zero `\resizebox`, unified §5 notation, `\TBD{--}` placeholders only).
5. [`paper_draft/.vscode/settings.json`](.vscode/settings.json): confirmed located inside `docs/research/paper_draft/.vscode/` (not repo root `.vscode/`), configured for Windows LaTeX Workshop (`BIBINPUTS: "..;"`).
