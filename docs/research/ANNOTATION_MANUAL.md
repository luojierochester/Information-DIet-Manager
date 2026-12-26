# Information Diet Manager — Annotation Manual (v1.0)

> **Status**: Protocol Specification (`v1.0`, ready for 50-item pilot calibration; zero human-annotated gold data is committed to this repository).
> **Founding Principle Alignment**: *"Manage the information you take in every day just like you manage your diet."* (`AGENTS.md`). Annotations measure **information type, extraction quality, and affective tone** — **never** utilitarian productivity or moral judgment of leisure.

---

## 1. Purpose & Non-Goals

This manual defines the annotation rules for building the frozen bilingual (`ZH` / `EN`) gold evaluation and calibration dataset (`gold.jsonl`, target `N = 1,500–2,000` real browsing items under opt-in consent and PII scrubbing) described in [`PAPER_PROTOCOL.md`](./PAPER_PROTOCOL.md).

**Core Design Constraints**
1. **Mutual exclusivity**: Every item receives **exactly one** canonical category from the 7-class taxonomy (`Entertainment`, `Learning`, `News`, `Other`, `Shopping`, `Social`, `Tools`), matching `DEFAULT_CLASSIFIER_ID2LABEL` in `src/hyh/local_analysis_pipeline.py`.
2. **Blind annotation**: Annotators work exclusively on blind shards produced by `scripts/paper_annotation_tools.py export-blind`, which strip `STRIPPED_FIELDS` (including `channel`, `rule_cat`, `onnx_pred`, `curation`, `nutrition`, `label`, `label_provenance`, `digestion_override`, and prediction/score fields; see Section 6) plus `item_id`/`source_index`/hash keys (and `url`/`domain_group` when `--hide-url` is used for text-only ablations) and assign opaque `doc_uid` identifiers.
3. **No topic bias against leisure**: Reading a film essay, watching a documentary, listening to a coffee/tea craft podcast, or browsing a hobby guide is **nourishing `Entertainment`** — never label culturally rich leisure as `Other` or treat it as "waste", and never mislabel `Shopping` hype or rage-bait threads as `Entertainment` merely because they appear on a video platform.
4. **No utilitarian re-labeling of social drama**: Community fights, burnout rants, or viral rumor threads belong in `Social` even when hosted on technical platforms (`github.com/.../discussions`, `reddit.com/r/cscareerquestions`).

---

## 2. Canonical 7-Category Taxonomy

Label order matches alphabetical ID mapping: `0=Entertainment`, `1=Learning`, `2=News`, `3=Other`, `4=Shopping`, `5=Social`, `6=Tools`.

### 2.1 `Entertainment`
- **Core definition**: Creative, narrative, cultural, recreational, culinary-leisure, sports, audio/visual, or hobby enjoyment content intended primarily for appreciation, relaxation, storytelling, or aesthetic enrichment.
- **Include**:
  - Film essays, auteur cinematography critiques, movie/TV/anime reviews, documentaries (nature, history, art, science-for-wonder).
  - Music, podcasts, vinyl/audio appreciation, comedy, fiction, novels, poetry, manga, fan works.
  - Video game design breakdowns, esports, gameplay streams, hobby culture (e.g., pour-over coffee tasting podcasts, photography aesthetics).
  - Sports coverage focused on matches, fandom, and narrative highlights.
- **Exclude**:
  - Step-by-step formal academic courses, API documentation, or exam prep (`→ Learning`).
  - Product purchase pages, affiliate discount lists, or unboxing/buying comparisons (`→ Shopping`).
  - Comment-section rumor wars or gossip forums driven by community threads rather than creative content (`→ Social`).
  - Breaking industry financials or regulatory news about a media company (`→ News`).

### 2.2 `Learning`
- **Core definition**: Structured knowledge acquisition, formal or self-directed study, research papers, technical documentation, reference encyclopedias, tutorials, lectures, and analytical craft manuals.
- **Include**:
  - Academic papers and preprints (`arxiv.org`, `nature.com`, `science.org`), textbooks, lecture notes, syllabus guides.
  - Software/engineering documentation, API references, algorithm problems & solutions (`leetcode`, `oi-wiki`, MDN).
  - Encyclopedic explainers (`wikipedia.org`) and long-form conceptual tutorials across any domain (science, architecture, history, linguistics, philosophy, craft theory).
  - Exam preparation (IELTS, TOEFL, graduate/civil-service prep) and interactive courses.
- **Exclude**:
  - Issue-tracker burnout vents, "Show HN" feedback chatter, or Q&A flame threads on developer hosts (`→ Social`).
  - App/workspace landing pages, login portals, or SaaS utility screens (`→ Tools`).
  - Breaking R&D announcements or quarterly foundry earnings (`→ News`).
  - Film reviews or aesthetic essays without instructional/encyclopedic framing (`→ Entertainment`).

### 2.3 `News`
- **Core definition**: Timely reporting, journalism, macroeconomic briefings, policy/regulatory updates, public affairs, breaking incidents, and periodic industry/trade newsletters whose primary function is informing about recent events.
- **Include**:
  - Hard news, breaking incidents, financial/market/supply-chain reports, central bank briefings, legal/antitrust rulings.
  - Trade and domain-agnostic Substack-style memos tracking recent indicators (e.g., freight spot rates, quarterly capacity).
  - Investigative journalism and editorial columns tied to current public events.
- **Exclude**:
  - Evergreen encyclopedic summaries or textbook explanations (`→ Learning`).
  - Unverified viral hot-search rumor threads and comment-driven outrage (`→ Social`).
  - Product deal roundups or consumer promo announcements (`→ Shopping`).

### 2.4 `Social`
- **Core definition**: Community-generated discussion, Q&A exchanges, forums, personal social-feed posts, group topics, experience-sharing threads, crowdsourced advice, and conversational discourse.
- **Include**:
  - Microblog/feed posts, hot-topic comment threads, rumor debates, Reddit/HN/Zhihu/Douban/Xiaohongshu community posts.
  - GitHub Discussions or issue threads centered on interpersonal/community grievances rather than technical specs.
  - Hobbyist trip reports, personal anecdotes, and exhibition logs shared inside social communities where interaction/thread identity dominates.
- **Exclude**:
  - Authoritative long-form standalone blog tutorials with no community-thread framing (`→ Learning`).
  - Enthusiast buying-comparison threads whose primary intent is evaluating a specific purchase/SKU (`→ Shopping`).
  - Embedded streaming media pages where watching/listening is primary (`→ Entertainment`).

### 2.5 `Shopping`
- **Core definition**: E-commerce, transactional product pages, pricing/discount evaluation, purchase-oriented unboxing/comparisons, warranties, deals, and consumer buying guides.
- **Include**:
  - Retail SKU listings (`jd.com`, `taobao.com`, `tmall.com`, `amazon.com`, `ebay.com`, `pdd`), carts, coupons, deal alerts.
  - Pre-purchase comparisons, buyer reviews focused on specs-for-money, shipping/logistics, defects/consumer rights (`维权`).
  - Enthusiast forum threads focused strictly on hardware purchasing decisions (e.g., keyboard switch aging for buyers, NAS deals).
- **Exclude**:
  - Pure aesthetic/craft appreciation without purchase evaluation (`→ Entertainment` or `Other`).
  - Corporate earnings or macroeconomic retail trends (`→ News`).

### 2.6 `Tools`
- **Core definition**: Interactive utilities, productivity/creative software apps, web search/translation/mail/calendar/file-conversion workflows, local configuration guides for utilities, and software tool product pages.
- **Include**:
  - Email clients, calendars, note-taking/PKM apps (`obsidian.md`, `notion.so`), design/prototyping apps (`figma.com`), converters, translators, calculators, maps, cloud drives.
  - Utility troubleshooting notes (e.g., reducing shell prompt latency, sync extension crash diagnostics, mail filter rules).
- **Exclude**:
  - General-purpose programming language docs, CS theory, or distributed-systems papers (`→ Learning`).
  - Auth/login walls, SSO redirects, or blank error shells (keep category as primary destination if known, otherwise `Other`, and mark `extraction_status` accurately).

### 2.7 `Other`
- **Core definition**: Genuine residual category for coherent items that do not cleanly fit any of the 6 substantive categories above — typically standalone personal logs, private journals, cooking/fermentation records, travel diaries, personal finance ledgers, or miscellaneous maker benches lacking clear instructional, news, social, shopping, or tool intent.
- **Include**:
  - Personal notes without tutorial/community framing (e.g., steak Maillard temperature log, sourdough hydration diary, personal ETF rebalance journal, coastal rail travel note).
  - Unclassifiable boilerplate/JS-shell pages where title and text carry zero topical signal (always pair with the appropriate `extraction_status`!).
- **Exclude**:
  - Do **not** use `Other` as a lazy bucket for ambiguous items that clearly lean toward a primary category (e.g., a quiet tea-steeping essay analyzing glaze & infusion kinetics → `Learning` or `Entertainment` per Section 3).

---

## 3. Precedence & Tie-Breaking Rules

Apply rules **in strict top-down order**:

1. **Primary User/Content Intent over URL Host (`Intent > URL`)**
   - Always judge *what the document actually is*, not merely the domain hosting it.
   - Example A: `github.com/org/project/discussions/992` ("Maintainer Burnout Thread: Endless Unpaid Support Demands") → **`Social`**, NOT `Learning`.
   - Example B: `youtube.com/watch?v=...` delivering a 90-minute University Linear Algebra lecture → **`Learning`**, NOT `Entertainment`.
   - Example C: `geekhack.example.org/thread/...` comparing tactile switch pricing and longevity before buying → **`Shopping`**, NOT `Social`.
   - Example D: `bilibili.com/video/...` critiquing a movie's narrative and cinematography → **`Entertainment`**, NOT `Learning`.
   - *Exception*: Under `--hide-url` ablation, annotators must decide solely from `title` + `text`; do not guess the host.
2. **Primary Function when Mixed (`Function > Format`)**
   - Podcast discussing pour-over coffee tasting & storytelling (`xiaoyuzhoufm`) → `Entertainment`.
   - Podcast episode that is strictly a recorded academic course lecture → `Learning`.
   - Film review with strong emotional criticism ("ironic masterpiece... narrative collapse") → still `Entertainment` (affective polarity goes in `sentiment`, not category).
3. **Rule-Based tie-break for borderline standalone notes**
   - If a piece teaches reproducible principles/definitions/theory (`how/why it works` structured for learning) → `Learning`.
   - If it primarily tells a story, evokes mood, or reviews a creative work → `Entertainment`.
   - If it reports a dated/recent external event or market indicator → `News`.
   - If it is a personal diary/log without teaching, reporting, selling, or thread discussion → `Other`.
4. **Never abstain on `category` during gold creation**: If evidence is genuinely zero (`js_shell`, blank title/text), assign `Other` AND set `extraction_status` accordingly. Downstream evaluation slices can then cleanly filter or report `ok` vs degraded extraction!

---

## 4. Secondary Labels

### 4.1 `extraction_status` (Closed Enum)
Records whether the captured `title` + `text` faithfully represent the underlying webpage. Critical for preventing noisy-extraction confounders (see `PAPER_PROTOCOL.md` Section 4).

| Value | Definition | Operational Example |
| :--- | :--- | :--- |
| `ok` | Substantive, readable content representing the actual page (headline + meaningful body or complete self-contained abstract/video description). | Full article text, arXiv abstract, Wikipedia lead/body, complete forum post. |
| `boilerplate` | Extracted text is dominated by navigation menus, cookie banners, footer links, copyright notices, or repeated site chrome. | `"Home | Sign In | Privacy Policy | © 2026..."` |
| `js_shell` | Client-side SPA placeholder or empty/loading stub lacking substantive prose. | `"Loading..."`, `"Enable JavaScript to continue"`, empty `text` with generic title. |
| `paywall` | Content clearly truncated behind a subscription wall, login gate, or preview teaser. | First 2 lines + `"Subscribe to read the full story"`. |
| `truncated` | Valid prose started cleanly but cut off abnormally mid-sentence/early relative to expected length (distinct from paywall). | Parser/length cap cutoff (`len >= max_input_len`) or broken fetch. |

> **Compatibility note**: In `src/hyh/training_export.py` (`include_research_meta=True`), `is_title_only` (`bool`) captures cases where raw `text` was absent or identical to `title`. Annotators still assign `extraction_status` based on whether that title alone suffices (`ok` is rare for title-only — usually `js_shell`, `boilerplate`, or `truncated`).

### 4.2 `sentiment` (5-Label Scheme; Collapsible to 3-Class Benchmarks)
Labels capture **affective tone expressed in the document text**, NOT whether the annotator personally agrees with or likes the topic.

| Label | Definition | Benchmark Mapping (`3-class`) |
| :--- | :--- | :--- |
| `Positive` | Predominantly constructive, praising, optimistic, calm-appreciative, enthusiastic, or solution-affirming tone. | `Positive` |
| `Neutral` | Factual, descriptive, analytical, procedural, balanced technical reporting, or matter-of-fact logging with minimal emotional polarity. | `Neutral` |
| `Negative` | Predominantly critical, outraged, anxious, panicked, mocking, warning of severe flaws/scams/crisis, or expressing disappointment. | `Negative` |
| `Mixed` | Substantial, comparable positive AND negative sentiment targeting different aspects with no dominant overall polarity. | Excluded or analyzed separately in 3-class Macro-F1; retained in 5-class & abstention analyses. |
| `Unknown` | Insufficient text (`js_shell` / `boilerplate` / pure URL / non-linguistic stub) to determine tone. Never guess `Neutral`! | Excluded from sentiment F1 denominator (reported as coverage). |

**Irony / Sarcasm & Contrast Rule**
- Contrastive constructions (`"surface praise..., yet actually catastrophic failure"`) take the polarity of the **author's net conclusion** (`Negative` for a scathing review that briefly praises cinematography before calling the film a disaster).
- Reserve `Mixed` strictly for genuinely balanced evaluations (e.g., `"great battery life and display, terrible software bugs, wait for a patch"`), not mild hedging.
- Technical words like `"bug"`, `"error"`, `"attack"`, `"loss"` in neutral documentation or scholarly prose (e.g., `"KV cache loss minimization"`, `"fault-tolerant mutex"`) → **`Neutral`**, NOT `Negative`.

---

## 5. Blind Double-Annotation & Pilot Calibration Protocol

### 5.1 Team Roles (4 Annotators)
- Annotators: `A`, `B`, `C`, `D` (corresponding to the 4-person research team).
- Assign items via `scripts/paper_annotation_tools.py export-blind --overlap 350 --overlap-ways 2 --annotators a,b,c,d --seed 42`.
- All items in the overlap subset are annotated independently by **at least 2 annotators** (with optional 3–4-way overlap for the pilot set). Annotators must **not** inspect model outputs, URL rules, or each other's JSONLs prior to adjudication.

### 5.2 50-Item Pilot Calibration (Mandatory Gate Before Full Batch)
1. **Sample**: Draw 50 stratified bilingual items covering all 7 tentative buckets (blinded via `export-blind --overlap 50 --annotators a,b,c,d --seed 42`, ensuring zero overlap with final held-out test IDs or flagging them clearly as pilot/calibration-only if kept separate).
2. **Independent pass**: All 4 annotators independently label `category`, `extraction_status`, and `sentiment`.
3. **Agreement gate**: Run `scripts/paper_annotation_tools.py iaa` (emits `iaa_summary.json` and annotator-blind `adjudicate.jsonl`):
   - **Pass threshold**: **`Cohen's κ ≥ 0.75`** on every pairwise `category` pair and **`Fleiss' κ ≥ 0.75`** across overlapping raters (`scripts/check_annotation_readiness.py --min-kappa 0.75` enforces both as hard blockers on `category`; undefined or `< min_kappa` secondary `extraction_status`/`sentiment` Fleiss' κ emit warnings).
   - **If `κ < 0.75`**: Convene a 45-minute error-analysis meeting inspecting the top confusion pairs in the emitted confusion matrix. Clarify ambiguous boundary examples in this manual (bump to `v1.1` with changelog), then run a fresh 50-item pilot round before unlocking full annotation.
4. **Adjudication**:
   - All disagreements in the main overlap batch (`adjudicate.jsonl`, annotator-blind) are resolved by majority vote + tie-break chair discussion (record final `category`, `extraction_status`, `sentiment`, and short `adjudication_note`).
   - Annotators who labeled a conflicting item cannot unilaterally override without consensus.
5. **Freeze & Go/No-Go gate**:
   - Run `scripts/paper_annotation_tools.py merge-gold --base ... --adjudicated ... --id-map <id_map.json> --out <gold.jsonl>` to re-attach private split metadata (`url`, `domain_group`, `canonical_url_hash`, `content_hash`, `ts`, `is_title_only`, `active_dwell_ms`, `max_scroll_pct`, `item_id`, `source`) and produce immutable `gold.jsonl` plus its SHA-256 sidecar `gold.jsonl.summary.json`. Always pass `--id-map` (especially after `--hide-url`).
   - After running `group-split` (see `PAPER_PROTOCOL.md` Section 9.1), run `scripts/check_annotation_readiness.py --gold <gold.jsonl> --splits <splits.json> --iaa-report <iaa_summary.json>` (exits `0` ready, `1` blocked, `2` missing/corrupt/invalid input). The gate checks unique `doc_uid`, canonical labels, bilingual `zh`+`en` coverage, non-empty `text` within `--max-chars 1000`, `min_items=100`, `min_class_count=5` overall and per non-empty split, `min_split_items=10` (when `min_items>=50`, else `min_class_count`), disjoint splits, matching `gold_sha256`, passing leakage certificate, and `min_kappa=0.75`.
   - Commit **only** aggregate statistics and codebook revisions to git — **never** commit raw personal browsing URLs or private `id_map.json`.

---

## 6. JSONL Record Schema

### Input to `export-blind`
```json
{
  "item_id": 1042,
  "url": "https://example.org/post/quiet-tea",
  "title": "Quiet Afternoon Oolong Tea Steeping",
  "text": "Observing leaf unfolding speed across three infusions...",
  "lang": "en",
  "ts": 1795000120000,
  "domain_group": "example.org",
  "url_hash": "a1b2...",
  "content_hash": "c3d4...",
  "is_title_only": false,
  "active_dwell_ms": 142000,
  "max_scroll_pct": 85
}
```
> Forbidden leaked fields stripped automatically by `export-blind` (`STRIPPED_FIELDS` in `scripts/paper_annotation_tools.py`): `channel`, `rule_cat`, `onnx_pred`, `curation`, `nutrition`, `label`, `label_provenance`, `digestion_override`, `pred`, `prediction`, `predicted_category`, `model_pred`, `native_label`, `mapped_7_label`, `metadata`, `score`, `confidence`, `probs`, `logits`, `prior` (plus `item_id`, `source_index`, `url_hash`, `canonical_url_hash`, `content_hash`, which are preserved only in private `id_map.json`). When `--hide-url` is passed, `url` and `domain_group` are also stripped from blind shards and re-attached during `merge-gold --id-map`. Note that `merge-gold` writes `canonical_url_hash` (not `url_hash`) into `gold.jsonl` alongside the `gold.jsonl.summary.json` sidecar.

### Returned by Annotator (`<annotator>.jsonl`)
```json
{
  "doc_uid": "d_9f3c2a1b4e7d",
  "category": "Learning",
  "extraction_status": "ok",
  "sentiment": "Positive",
  "notes": "optional brief rationale for tricky edge cases"
}
```

---

## 7. Changelog
- **v1.0**: Initial protocol aligned with `AGENTS.md` Founding Principle, 7 canonical classes (`DEFAULT_CLASSIFIER_ID2LABEL`), `training_export.py` research metadata contract, and blind IAA adjudication CLI.
- **v1.0 operational sync (2026-12)**: Aligned CLI flags (`--overlap-ways 2`, `merge-gold --id-map`, full `STRIPPED_FIELDS` list, `canonical_url_hash` / `gold.jsonl.summary.json` outputs) and documented the `scripts/check_annotation_readiness.py` Go/No-Go gate (pairwise Cohen's κ and Fleiss' κ both enforced). No taxonomy or labeling-rule changes (`v1.1` remains reserved for post-pilot error analysis).
