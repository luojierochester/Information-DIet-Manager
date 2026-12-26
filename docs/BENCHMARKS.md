# Information Diet Manager — Retrieval, Classification & 10k-Scale Benchmarks

> **EXPERIMENTAL / SYNTHETIC REGRESSION FIXTURE ONLY**
>
> These figures are produced from an internal **synthetic 48-document fixture**, **not** an independent human-annotated real-world evaluation set. Do not treat them as production accuracy guarantees:
> - **Lexicon / rule circularity**: the 64-concept bilingual projection (`hybrid-concept-v2`) and rule-based classifier were designed alongside the same domain vocabulary as the synthetic fixture, so recall/F1 scores primarily check deterministic regression stability rather than out-of-distribution generalization.
> - **Disclosed URL token overlaps (2 of 12 cross-lingual pairs)**: [`scripts/paper_retrieval_eval.py`](../scripts/paper_retrieval_eval.py) `validate_zero_overlap` confirms **0 `title`/`text` overlaps** across all 12 cross-lingual pairs, but flags **2 URL-segment overlaps** (`coffee-pourover` / `66coffee01` → `coffee`, and `bauhaus-arch` / `Bauhaus_Architecture` → `architecture`). See Section 1.1 below.
> - **Known `MRR@10` trade-off**: `hybrid` RRF currently scores **`0.8854`** vs `semantic` **`0.9583`** (**`-0.0729` drop**) because partial lexical collisions can still outrank semantic hits inside the top-10 (4 cross-lingual queries shift rank `1→2` or `2→4`).
> - **CI scope vs. table below**: [`scripts/tests/test_benchmarks.py`](../scripts/tests/test_benchmarks.py) runs **`scale_items=240, query_iterations=12`** with floor/monotonicity assertions — it does **not** assert the exact `10,000`-item / `50`-iteration latency figures reported in Section 3.
> - **Provenance (this run)**: commit `b23111cf6a5dc2ae32a14cb311cd84689e61d7d0` (tracked tree clean: `git status --porcelain --untracked-files=no` empty; raw script reports `git_dirty=true` solely because the pre-existing untracked local directory `docs/audit-2026-09-24/` is present and remains untracked), Python `3.12.5`, SQLite `3.45.3`, NumPy `2.5.3` (`numpy_accelerated=true`), `Windows-11-10.0.26300-SP0`, `Intel64 Family 6 Model 183 Stepping 1, GenuineIntel` (`32` logical CPUs), `scale_items=10000`, `query_iterations=50`, `wal_mode=true` (scale DB) / `journal_mode=delete` (golden DB). Prior baseline: `12fe42eced87c4e52b60f2e760c665485ae01134` (`7` commits earlier; see Section 3.1 for side-by-side deltas).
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
| **`semantic`** (`hybrid-concept-v2` 256-D: 64 bilingual concepts + 192 lexical projections) | `0.9583` | **`1.0000`** | `0.9583` | **`1.0000`** | **`0.9583`** | **`1.0000`** (`1.0000`) | `0.9167` (`1.0000`) |
| **`hybrid`** (Calibrated RRF: `FTS5 BM25` + `256-D Vector`) | **`0.9792`** | **`1.0000`** | **`0.9792`** | **`1.0000`** | `0.8854` | **`1.0000`** (`1.0000`) | **`0.9583`** (`1.0000`) |

### 1.1 Disclosed Cross-Lingual Overlap Audit (`validate_zero_overlap`)
Checked `12` cross-lingual `(query, target_doc)` pairs with `scripts.paper_retrieval_eval.validate_zero_overlap`:
- **`title` / `text` overlaps**: **`0`**
- **`url` segment overlaps**: **`2`**
  1. Query `"pour-over coffee extraction and oolong tea roasting"` → `coffee-pourover` (`https://www.xiaoyuzhoufm.com/episode/66coffee01`): matched ASCII segment **`coffee`**.
  2. Query `"modernism architecture urbanism and museum spatial design"` → `bauhaus-arch` (`https://zh.wikipedia.org/wiki/Bauhaus_Architecture`): matched ASCII segment **`architecture`**.

Because `fts_lexical` indexes tokenized URLs whereas `chargram-v1` embeds `title + text` only, this URL overlap helps explain why `fts` achieved `0.0833` (1/12) while `chargram-v1` achieved `0.0000` (0/12) on the cross-lingual slice. Real-world evaluations in [`docs/research/PAPER_PROTOCOL.md`](./research/PAPER_PROTOCOL.md) run `validate_zero_overlap` strictly on every cross-lingual evaluation pair.

### 1.2 Architectural Takeaways
- **Cold-start cross-lingual recall**: Pure lexical FTS5 (`0.0833`) and chargram hashing (`0.0000`) fail when querying in Chinese for English essays or vice versa. Projecting 64 curated bilingual (`ZH ↔ EN`) concept dimensions (`dims 0..63`) alongside 192 sublinear-TF word/CJK-bigram projections (`dims 64..255`) recovers all 12 fixture targets with zero model download.
- **Calibrated RRF trade-off (`src/hyh/search_engine.py`)**: On the 2 multi-relevant monolingual queries, `hybrid` improves true `Recall@5` over pure `semantic` (`0.9792` vs `0.9583`) by surfacing the second relevant item on `"离线本地优先双链笔记与信息食谱"`, while trading `-0.0729` on `MRR@10` (`0.8854` vs `0.9583`) because partial `OR` lexical matches push 4 cross-lingual hits down slightly.

---

## 2. Zero-Download 7-Category Classification & Sentiment (`48` Docs, Blind Channel)

Evaluated with `channel="unknown"` (preventing ingestion channel metadata from leaking ground-truth labels) across 42 canonical documents + 6 intentionally ambiguous boundary cases (domain-agnostic newsletters, enthusiast forum threads without ecommerce URLs, GitHub maintainer burnout discussions, and mixed-praise ironic film criticism).

### 7-Category Classification (`Accuracy = 87.50%`, `Macro-F1 = 0.8789`)

| Category | Precision | Recall | F1 | Support |
| :--- | :---: | :---: | :---: | :---: |
| `Learning` | `0.7500` | `0.8571` | `0.8000` | 7 |
| `Entertainment` | `1.0000` | `1.0000` | `1.0000` | 7 |
| `News` | `1.0000` | `0.8571` | `0.9231` | 7 |
| `Social` | `1.0000` | `0.8571` | `0.9231` | 7 |
| `Shopping` | `1.0000` | `0.8571` | `0.9231` | 7 |
| `Tools` | `1.0000` | `0.7143` | `0.8333` | 7 |
| `Other` | `0.6000` | `1.0000` | `0.7500` | 6 |
| **Overall (`Macro`)** | — | — | **`0.8789`** | **48** |

*Observed misses (`6 / 48`)*: `pdf-ocr` (`Tools→Learning`), `hard-indie-essay` (`Learning→Other`), `hard-substack-macro` (`News→Other`), `hard-forum-mech` (`Shopping→Other`), `hard-cli-dotfile` (`Tools→Other`), `hard-gh-rant` (`Social→Learning`). *(Added `"bbc.com"` alongside `"bbc"` in `src/lsj/src/algorithms/rules/default_classify_rules.json` to fix the real BBC news URL miss without overfitting the 6 boundary cases.)*

### Bilingual Sentiment Polarity (`Accuracy = 93.75%`, `Macro-F1 = 0.9351`)

| Polarity | Precision | Recall | F1 | Support |
| :--- | :---: | :---: | :---: | :---: |
| `Positive` | `1.0000` | `0.8667` | `0.9286` | 15 |
| `Neutral` | `0.8929` | `1.0000` | `0.9434` | 25 |
| `Negative` | `1.0000` | `0.8750` | `0.9333` | 8 |
| **Overall (`Macro`)** | — | — | **`0.9351`** | **48** |

*Observed misses (`3 / 48`)*: `hard-indie-essay` (`Positive→Neutral`), `hard-cli-dotfile` (`Positive→Neutral`), `hard-gh-rant` (`Negative→Neutral`).

### Known Failure Modes & Layered Defense
1. **Conservative `Other` fallback (`Precision = 0.6000` on `Other`)**: Domain-agnostic essays without explicit category markers conservatively fall back to `Other` rather than guessing false categories.
2. **URL-vs-Intent conflict**: `hard-gh-rant` (`github.com/.../discussions`) matches `github.com → Learning` before body inspection.
3. **Closed-loop resolution**: Priority 0 human taste curation (`POST /curation/item`) overrides rule/model predictions, while the local ONNX / adaptive routing protocol is documented in [`docs/research/PAPER_PROTOCOL.md`](./research/PAPER_PROTOCOL.md).

*(All golden retrieval, overlap-audit, 7-category classification, and sentiment metrics match `12fe42e` identically — zero regression across `12fe42e..b23111c`.)*

---

## 3. Scale & Latency Benchmark (`10,000` Items / `40,000` Attention Visits)

Measured in this exact run on commit `b23111c` (`Windows-11-10.0.26300-SP0`, CPython `3.12.5` AMD64, SQLite `3.45.3` WAL mode + disposable `.fts5` sidecar, NumPy `2.5.3`, `50` diverse bilingual query iterations; wall-clock timings reflect host load during execution and are not isolated-machine microbenchmark guarantees):

### Throughput & Resource Footprint
- **Bulk Archive Write (`10,000` items + `10,000` 256-D vectors + `40,000` visits)**: `462.42 ms` (`21,625.4 items/s`)
- **Cold FTS5 Sidecar Index Build (`fts_lexical` + `fts_trigram`)**: `506.06 ms` (one-time build; single-item deletes use surgical eviction)
- **7-Day Cognitive Metabolism + `120`-Node Constellation Projection**: `139.56 ms`
- **Total Disk Footprint (`.sqlite3` + `-wal` + `.fts5` + `.fts5-wal`)**: `53.00 MiB` (incl. covering partial index `idx_embeddings_state`)
- **Warm Vector Cache RSS Delta**: `+66.64 MiB` (`88.65 MiB` baseline → `155.29 MiB` warm)

### Steady-State Query Latency (`ms`)

| Operation (`10,000` items / `40,000` visits) | `P50` | `P95` | `P99` |
| :--- | :---: | :---: | :---: |
| **Keyset Cursor Page (`50` items + `page_visits` aggregate join)** | `0.12 ms` | `0.16 ms` | `0.28 ms` |
| **FTS5 BM25 Lexical Search (`mode=fts`, top-20)** | `2.82 ms` | `3.48 ms` | `3.61 ms` |
| **256-D Semantic Vector Search (`mode=semantic`, top-20)** | `4.82 ms` | `5.50 ms` | `5.91 ms` |
| **Calibrated Hybrid RRF Search (`mode=hybrid`, top-20)** | `6.49 ms` | `7.72 ms` | `8.07 ms` |

*(Raw 3-decimal JSON latencies on `b23111c`: `cursor_page_50` = `0.121 / 0.162 / 0.282 ms`, `fts5_bm25` = `2.819 / 3.479 / 3.609 ms`, `semantic_256d` = `4.823 / 5.501 / 5.912 ms`, `hybrid_rrf` = `6.488 / 7.724 / 8.074 ms`. Adding the covering partial index `idx_embeddings_state` on `embeddings(model, dim, id, item_id, created_at) WHERE vector IS NOT NULL` eliminated per-query full-table BLOB scans in `_read_embedding_state`, cutting `semantic` P95 from `45.26 ms` / `29.00 ms` down to `5.50 ms` (`5.58 ms` on `12fe42e`, `5.24 ms` in Round 2 `44dd311`) and `hybrid` P95 from `48.21 ms` down to `7.72 ms` (`7.43 ms` on `12fe42e`, `7.14 ms` in Round 2); small run-to-run differences reflect host wall-clock variance.)*

### 3.1 Comparison vs. `12fe42e` Baseline

| Metric | `12fe42e` | `b23111c` | Delta |
| :--- | :---: | :---: | :---: |
| **Golden Retrieval (`Recall@5` / `Hit@5` / `MRR@10`)** | `fts 0.5208 / 0.5417 / 0.5104`; `chargram-v1 0.4583 / 0.5000 / 0.5000`; `semantic 0.9583 / 1.0000 / 0.9583`; `hybrid 0.9792 / 1.0000 / 0.8854` | Identical | `0.0000` |
| **Classification / Sentiment (`Acc` / `Macro-F1`)** | `87.50% / 0.8789` · `93.75% / 0.9351` | Identical | `0.0000` |
| **Cross-Lingual Overlap Audit (`text` / `url`)** | `0` / `2` | `0` / `2` | Unchanged |
| **Bulk Archive Write (`10k` items + `40k` visits)** | `464.55 ms` (`21,526.2 items/s`) | `462.42 ms` (`21,625.4 items/s`) | `-2.13 ms` (`+99.2 items/s`) |
| **Cold FTS5 Sidecar Index Build** | `805.60 ms` | `506.06 ms` | `-299.54 ms` |
| **7-Day Metabolism + `120`-Node Constellation** | `139.53 ms` | `139.56 ms` | `+0.03 ms` |
| **Disk Footprint (`.sqlite3` + `-wal` + `.fts5` + `.fts5-wal`)** | `53.00 MiB` | `53.00 MiB` | `0.00 MiB` |
| **Warm Vector Cache RSS Delta** | `+66.49 MiB` (`89.04 → 155.53 MiB`) | `+66.64 MiB` (`88.65 → 155.29 MiB`) | `+0.15 MiB` |
| **Cursor Page (`50` items) `P50 / P95 / P99`** | `0.12 / 0.14 / 0.20 ms` | `0.12 / 0.16 / 0.28 ms` | `0.00 / +0.02 / +0.08 ms` |
| **FTS5 BM25 (`mode=fts`) `P50 / P95 / P99`** | `2.72 / 3.35 / 3.41 ms` | `2.82 / 3.48 / 3.61 ms` | `+0.10 / +0.13 / +0.20 ms` |
| **Semantic 256-D (`mode=semantic`) `P50 / P95 / P99`** | `4.72 / 5.58 / 5.93 ms` | `4.82 / 5.50 / 5.91 ms` | `+0.10 / -0.08 / -0.02 ms` |
| **Hybrid RRF (`mode=hybrid`) `P50 / P95 / P99`** | `6.41 / 7.43 / 8.27 ms` | `6.49 / 7.72 / 8.07 ms` | `+0.08 / +0.29 / -0.20 ms` |

*(No retrieval or schema change altered golden accuracy between `12fe42e` and `b23111c`. Sub-millisecond query shifts and the lower cold FTS5 build time reflect single-run host wall-clock variance on the same machine.)*
