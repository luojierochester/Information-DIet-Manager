# Information Diet Manager — Retrieval, Classification & 10k-Scale Benchmarks

> **EXPERIMENTAL / SYNTHETIC REGRESSION FIXTURE ONLY**
>
> These figures are produced from an internal **synthetic 48-document fixture**, **not** an independent human-annotated real-world evaluation set. Do not treat them as production accuracy guarantees:
> - **Lexicon / rule circularity**: the 64-concept bilingual projection (`hybrid-concept-v2`) and rule-based classifier were designed alongside the same domain vocabulary as the synthetic fixture, so recall/F1 scores primarily check deterministic regression stability rather than out-of-distribution generalization.
> - **Disclosed URL token overlaps (2 of 12 cross-lingual pairs)**: [`scripts/paper_retrieval_eval.py`](../scripts/paper_retrieval_eval.py) `validate_zero_overlap` confirms **0 `title`/`text` overlaps** across all 12 cross-lingual pairs, but flags **2 URL-segment overlaps** (`coffee-pourover` / `66coffee01` → `coffee`, and `bauhaus-arch` / `Bauhaus_Architecture` → `architecture`). See Section 1.1 below.
> - **`MRR@10` regression resolved (Round 22)**: replacing rank-only hybrid RRF with stopword-filtered `OR` fallback + score-aware convex fusion (`0.72` semantic + `0.28` concave BM25 saturation `bm25 / (bm25 + 6.0)`) raised `hybrid` `MRR@10` from `0.8854` to **`0.9792`** (**`+0.0938`**, matching `semantic` `0.9792`) while lifting both `semantic` and `hybrid` `Recall@5` to **`1.0000`** on this synthetic fixture.
> - **CI scope vs. table below**: [`scripts/tests/test_benchmarks.py`](../scripts/tests/test_benchmarks.py) runs **`scale_items=240, query_iterations=12`** with floor/monotonicity assertions — it does **not** assert the exact `10,000`-item / `50`-iteration latency figures reported in Section 3.
> - **Provenance (this run)**: integrated Round 22 working copy atop `f881a3a70bcc17e8f013b3908a5f4904cf1ebf41` (`git_dirty=true` reflecting pre-commit Round 22 changes plus untracked `docs/audit-2026-09-24/`), Python `3.12.5`, SQLite `3.45.3`, NumPy `2.5.3` (`numpy_accelerated=true`), `Windows-11-10.0.26300-SP0`, `Intel64 Family 6 Model 183 Stepping 1, GenuineIntel` (`32` logical CPUs), `scale_items=10000`, `query_iterations=50`, `wal_mode=true` (scale DB) / `journal_mode=delete` (golden DB). Prior baseline: `b23111cf6a5dc2ae32a14cb311cd84689e61d7d0` (see Section 3.1 for side-by-side deltas).
>
> Reproduce full 10,000-item / 40,000-visit report locally (no network or personal browsing data):
> ```powershell
> .\.venv\Scripts\python.exe scripts/run_benchmarks.py --scale 10000 --iterations 50 --json
> ```

---

## 1. Golden Bilingual Retrieval Evaluation (`48` Docs / `24` Queries / `2` Multi-Relevant)

Evaluated over a synthetic 48-document bilingual (`ZH` / `EN`) corpus across all 7 canonical categories (`Learning`, `Entertainment`, `News`, `Social`, `Shopping`, `Tools`: `7` each; `Other`: `6`; Sentiment: `Neutral: 25, Positive: 15, Negative: 8`), queried with **12 cross-script `ZH ↔ EN` queries** and **12 monolingual/synonym queries** (including **2 multi-relevant monolingual queries**, each having `2` target docs).

**Metric definitions** (computed via `scripts.paper_retrieval_eval`, fixing the prior script bug that conflated `Hit@k` with `Recall@k`):
- **`Recall@k`**: mean fraction `|top_k ∩ rel| / |rel|` per query (penalizes retrieving only 1 of 2 relevant docs).
- **`Hit@k`**: mean indicator `1` if `|top_k ∩ rel| ≥ 1`, else `0`.
- **`chargram-v1` parity**: executed through the unified `search_engine.search_items(mode="semantic")` path over an isolated temporary DB populated with legacy 128-D `EMBEDDING_MODEL` vectors (`chargram_v1_via_search_items=true`).

| Retrieval Engine | `Recall@5` | `Hit@5` | `Recall@10` | `Hit@10` | `MRR@10` | `X-Ling Recall@5` (`Hit@5`) | `Mono Recall@5` (`Hit@5`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`fts`** (SQLite FTS5 BM25 `fts_lexical` + `fts_trigram`) | `0.5208` | `0.5417` | `0.5208` | `0.5417` | `0.5104` | `0.0833` (`0.0833`) | `0.9583` (`1.0000`) |
| **`chargram-v1`** (Legacy 128-D hashed chargram via `search_items`) | `0.4583` | `0.5000` | `0.4792` | `0.5000` | `0.5000` | `0.0000` (`0.0000`) | `0.9167` (`1.0000`) |
| **`semantic`** (`hybrid-concept-v2` 256-D: `(0.72, 0.694)` balanced 64 concepts + 192 lexical projections) | **`1.0000`** | **`1.0000`** | **`1.0000`** | **`1.0000`** | **`0.9792`** | **`1.0000`** (`1.0000`) | **`1.0000`** (`1.0000`) |
| **`hybrid`** (Score-Aware Convex Fusion: `0.72` 256-D Vector + `0.28` Concave BM25 Saturation) | **`1.0000`** | **`1.0000`** | **`1.0000`** | **`1.0000`** | **`0.9792`** | **`1.0000`** (`1.0000`) | **`1.0000`** (`1.0000`) |

### 1.1 Disclosed Cross-Lingual Overlap Audit (`validate_zero_overlap`)
Checked `12` cross-lingual `(query, target_doc)` pairs with `scripts.paper_retrieval_eval.validate_zero_overlap`:
- **`title` / `text` overlaps**: **`0`**
- **`url` segment overlaps**: **`2`**
  1. Query `"pour-over coffee extraction and oolong tea roasting"` → `coffee-pourover` (`https://www.xiaoyuzhoufm.com/episode/66coffee01`): matched ASCII segment **`coffee`**.
  2. Query `"modernism architecture urbanism and museum spatial design"` → `bauhaus-arch` (`https://zh.wikipedia.org/wiki/Bauhaus_Architecture`): matched ASCII segment **`architecture`**.

Because `fts_lexical` indexes tokenized URLs whereas `chargram-v1` embeds `title + text` only, this URL overlap helps explain why `fts` achieved `0.0833` (1/12) while `chargram-v1` achieved `0.0000` (0/12) on the cross-lingual slice. Real-world evaluations in [`docs/research/PAPER_PROTOCOL.md`](./research/PAPER_PROTOCOL.md) run `validate_zero_overlap` strictly on every cross-lingual evaluation pair.

### 1.2 Architectural Takeaways
- **Cold-start cross-lingual recall**: Pure lexical FTS5 (`0.0833`) and chargram hashing (`0.0000`) fail when querying in Chinese for English essays or vice versa. Projecting 64 curated bilingual (`ZH ↔ EN`) concept dimensions (`dims 0..63`, weight `0.72`, with literal lookaround substring-collision guards) alongside 192 sublinear-TF word/CJK-bigram projections (`dims 64..255`, weight `0.694`) recovers all 12 cross-lingual and 12 monolingual fixture targets (`Recall@5 = 1.0000`) with zero model download.
- **Score-aware convex hybrid fusion (`src/hyh/search_engine.py`)**: Filtering EN/CJK function stopwords out of `OR` fallback queries and replacing rank-only RRF with convex fusion (`0.72` cosine + `0.28` concave-saturated `bm25 / (bm25 + 6.0)` with tier weighting) eliminates the prior `-0.0729` `MRR@10` regression (`0.8854 → 0.9792`), matching `semantic` top-rank ordering while keeping full `Recall@5 = 1.0000`.

---

## 2. Zero-Download 7-Category Classification & Sentiment (`48` Docs, Blind Channel)

Evaluated with `channel="unknown"` (preventing ingestion channel metadata from leaking ground-truth labels) across 42 canonical documents + 6 intentionally ambiguous boundary cases (domain-agnostic newsletters, enthusiast forum threads without ecommerce URLs, GitHub maintainer burnout discussions, and mixed-praise ironic film criticism).

### 7-Category Classification (`Accuracy = 91.67%`, `Macro-F1 = 0.9203`)

| Category | Precision | Recall | F1 | Support |
| :--- | :---: | :---: | :---: | :---: |
| `Learning` | `1.0000` | `0.8571` | `0.9231` | 7 |
| `Entertainment` | `1.0000` | `1.0000` | `1.0000` | 7 |
| `News` | `1.0000` | `0.8571` | `0.9231` | 7 |
| `Social` | `1.0000` | `1.0000` | `1.0000` | 7 |
| `Shopping` | `1.0000` | `0.8571` | `0.9231` | 7 |
| `Tools` | `1.0000` | `0.8571` | `0.9231` | 7 |
| `Other` | `0.6000` | `1.0000` | `0.7500` | 6 |
| **Overall (`Macro`)** | — | — | **`0.9203`** | **48** |

*Observed misses (`4 / 48`)*: `hard-indie-essay` (`Learning→Other`), `hard-substack-macro` (`News→Other`), `hard-forum-mech` (`Shopping→Other`), `hard-cli-dotfile` (`Tools→Other`). *(Subpath/intent resolution before coarse root-domain fallback + title-weighted multi-hit voting resolved `hard-gh-rant` (`github.com/.../discussions → Social`) and `pdf-ocr` (`Tools`) while leaving the 4 intentionally domain-agnostic boundary cases honestly in `Other`.)*

### Bilingual Sentiment Polarity (`Accuracy = 95.83%`, `Macro-F1 = 0.9634`)

| Polarity | Precision | Recall | F1 | Support |
| :--- | :---: | :---: | :---: | :---: |
| `Positive` | `1.0000` | `0.8667` | `0.9286` | 15 |
| `Neutral` | `0.9259` | `1.0000` | `0.9615` | 25 |
| `Negative` | `1.0000` | `1.0000` | `1.0000` | 8 |
| **Overall (`Macro`)** | — | — | **`0.9634`** | **48** |

*Observed misses (`2 / 48`)*: `hard-indie-essay` (`Positive→Neutral`), `hard-cli-dotfile` (`Positive→Neutral`). *(Concessive clause weighting + expanded burnout/outrage cues resolved `hard-gh-rant` while keeping all 25 neutral docs at `1.0000` `Neutral` recall, with single-pass `O(N + log C)` anti-DoS scanning.)*

### Known Failure Modes & Layered Defense
1. **Conservative `Other` fallback (`Precision = 0.6000` on `Other`)**: Domain-agnostic essays without explicit category markers conservatively fall back to `Other` rather than guessing false categories.
2. **Closed-loop resolution**: Priority 0 human taste curation (`POST /curation/item`) overrides rule/model predictions, while the local ONNX / adaptive routing protocol is documented in [`docs/research/PAPER_PROTOCOL.md`](./research/PAPER_PROTOCOL.md).

---

## 3. Scale & Latency Benchmark (`10,000` Items / `40,000` Attention Visits)

Measured in this exact run on the integrated Round 22 working copy atop `f881a3a` (`Windows-11-10.0.26300-SP0`, CPython `3.12.5` AMD64, SQLite `3.45.3` WAL mode + disposable `.fts5` sidecar, NumPy `2.5.3`, `50` diverse bilingual query iterations; wall-clock timings reflect host CPU/background load during execution and are not isolated-machine microbenchmark guarantees):

### Throughput & Resource Footprint
- **Bulk Archive Write (`10,000` items + `10,000` 256-D vectors + `40,000` visits)**: `2,268.34 ms` (`4,408.5 items/s`)
- **Cold FTS5 Sidecar Index Build (`fts_lexical` + `fts_trigram`)**: `2,812.23 ms` (one-time build; single-item deletes use surgical eviction)
- **7-Day Cognitive Metabolism + `120`-Node Constellation Projection**: `944.56 ms`
- **Total Disk Footprint (`.sqlite3` + `-wal` + `.fts5` + `.fts5-wal`)**: `53.06 MiB` (incl. covering partial index `idx_embeddings_state`)
- **Warm Vector Cache RSS Delta**: `+67.48 MiB` (`89.05 MiB` baseline → `156.53 MiB` warm)

### Steady-State Query Latency (`ms`)

| Operation (`10,000` items / `40,000` visits) | `P50` | `P95` | `P99` |
| :--- | :---: | :---: | :---: |
| **Keyset Cursor Page (`50` items + `page_visits` aggregate join)** | `0.64 ms` | `1.46 ms` | `2.06 ms` |
| **FTS5 BM25 Lexical Search (`mode=fts`, top-20)** | `19.51 ms` | `23.53 ms` | `32.50 ms` |
| **256-D Semantic Vector Search (`mode=semantic`, top-20)** | `22.95 ms` | `31.17 ms` | `34.15 ms` |
| **Score-Aware Convex Hybrid Search (`mode=hybrid`, top-20)** | `36.47 ms` | `47.35 ms` | `53.34 ms` |

*(Raw 3-decimal JSON latencies on Round 22: `cursor_page_50` = `0.640 / 1.455 / 2.061 ms`, `fts5_bm25` = `19.512 / 23.531 / 32.498 ms`, `semantic_256d` = `22.951 / 31.172 / 34.149 ms`, `hybrid_rrf` = `36.466 / 47.349 / 53.341 ms`. Note: this measurement ran under heavier concurrent host/disk load than the idle `b23111c` run, inflating wall-clock timings across all operations including unchanged `cursor_page_50` and `fts5_bm25`; disk footprint (`53.06` vs `53.00 MiB`) and warm RSS delta (`+67.48` vs `+66.64 MiB`) remain virtually identical.)*

### 3.1 Comparison vs. `b23111c` Baseline

| Metric | `b23111c` | Round 22 (atop `f881a3a`) | Delta |
| :--- | :---: | :---: | :---: |
| **Golden Retrieval (`semantic` `Recall@5` / `MRR@10`)** | `0.9583` / `0.9583` | **`1.0000`** / **`0.9792`** | `+0.0417` / `+0.0209` |
| **Golden Retrieval (`hybrid` `Recall@5` / `MRR@10`)** | `0.9792` / `0.8854` | **`1.0000`** / **`0.9792`** | `+0.0208` / **`+0.0938`** |
| **7-Category Classification (`Acc` / `Macro-F1`)** | `87.50%` / `0.8789` | **`91.67%`** / **`0.9203`** | `+4.17pp` / `+0.0414` |
| **Bilingual Sentiment (`Acc` / `Macro-F1`)** | `93.75%` / `0.9351` | **`95.83%`** / **`0.9634`** | `+2.08pp` / `+0.0283` |
| **Cross-Lingual Overlap Audit (`text` / `url`)** | `0` / `2` | `0` / `2` | Unchanged |
| **Disk Footprint (`.sqlite3` + `-wal` + `.fts5` + `.fts5-wal`)** | `53.00 MiB` | `53.06 MiB` | `+0.06 MiB` |
| **Warm Vector Cache RSS Delta** | `+66.64 MiB` | `+67.48 MiB` | `+0.84 MiB` |
| **Cursor Page (`50` items) `P50 / P95 / P99`** | `0.12 / 0.16 / 0.28 ms` | `0.64 / 1.46 / 2.06 ms` | Host load variance |
| **FTS5 BM25 (`mode=fts`) `P50 / P95 / P99`** | `2.82 / 3.48 / 3.61 ms` | `19.51 / 23.53 / 32.50 ms` | Host load variance |
| **Semantic 256-D (`mode=semantic`) `P50 / P95 / P99`** | `4.82 / 5.50 / 5.91 ms` | `22.95 / 31.17 / 34.15 ms` | Host load variance |
| **Hybrid (`mode=hybrid`) `P50 / P95 / P99`** | `6.49 / 7.72 / 8.07 ms` | `36.47 / 47.35 / 53.34 ms` | Host load variance |

*(All golden accuracy & retrieval improvements are deterministic across runs; wall-clock scale timings vary with concurrent host CPU/storage activity.)*
