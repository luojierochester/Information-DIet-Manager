"""Zero-network end-to-end integration test across every CCF Route B paper pipeline stage.

Runs the real CLI entrypoints in subprocesses inside pytest's ``tmp_path`` (zero mocks):
  1. ``scripts/paper_datasets/load_tnews.py`` & ``load_ag_news.py`` (local synthetic dirs)
  2. ``scripts/paper_annotation_tools.py export-blind``
  3. ``scripts/paper_annotation_tools.py iaa`` + ``merge-gold`` (with adjudication)
  4. ``scripts/paper_annotation_tools.py group-split`` (connected-component leakage certificate)
  5. ``scripts/run_paper_experiments.py`` (explicit ``--gold``, ``--splits``,
     ``--predictions-dir``, ``--qrels`` — NOT ``--smoke-synthetic``)
  6. ``scripts/paper_figures.py`` standalone repeatability check on emitted ``results.json``
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import random
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from scripts import paper_annotation_tools as pat
from scripts import paper_retrieval_eval as pre
from scripts import paper_stats as ps

ROOT = Path(__file__).resolve().parents[2]
ANNOTATION_CLI = ROOT / "scripts" / "paper_annotation_tools.py"
EXPERIMENTS_CLI = ROOT / "scripts" / "run_paper_experiments.py"
FIGURES_CLI = ROOT / "scripts" / "paper_figures.py"
READINESS_CLI = ROOT / "scripts" / "check_annotation_readiness.py"


def _run_py(*args: str) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        [sys.executable, *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, (
        f"Command failed (rc={proc.returncode}): {' '.join(args)}\n"
        f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    return proc


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _build_synthetic_tnews_dir(target: Path) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    long_zh = "中文深度分析" + ("信息营养与阅读节奏观察" * 120)  # > 1000 chars
    train_rows = [
        {"sentence": "深度学习课程入门与线性代数实践指南", "label": "108", "label_desc": "news_edu", "keywords": "课程"},
        {"sentence": "电影导演专访与年度票房市场回顾", "label": "102", "label_desc": "news_entertainment", "keywords": "电影"},
        {"sentence": "国际经济峰会发布季度宏观通胀预测", "label": "104", "label_desc": "news_finance", "keywords": "经济"},
        {"sentence": "新型开源编译器工具链性能评估报告", "label": "109", "label_desc": "news_tech", "keywords": "科技"},
        {"sentence": "国内联赛决赛加时赛逆转夺冠集锦", "label": "103", "label_desc": "news_sports", "keywords": "体育"},
        {"sentence": "城市咖啡馆文化与慢阅读生活随笔", "label": "101", "label_desc": "news_culture", "keywords": "文化"},
    ]
    dev_rows = [
        {"sentence": long_zh, "label": "108", "label_desc": "news_edu", "keywords": "阅读"},
        {"sentence": "全球科技外交与多边贸易协定最新进展", "label": "113", "label_desc": "news_world", "keywords": "国际"},
        {"sentence": "独立策略游戏开发幕后与音效设计解析", "label": "116", "label_desc": "news_game", "keywords": "游戏"},
    ]
    _write_jsonl(target / "train.json", train_rows)
    _write_jsonl(target / "dev.json", dev_rows)
    return target


def _build_synthetic_ag_news_dir(target: Path) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    long_en = "Detailed engineering briefing covering distributed indexing and local privacy. " * 25  # > 1000 chars
    train_rows = [
        ("1", "Global Climate Accord Reaches Implementation Milestone", "Ministers agreed on quarterly reporting rules across twenty coastal cities."),
        ("2", "Championship Marathon Sets Coastal Course Record", "Two veteran runners broke the decade-old finish mark under clear skies."),
        ("3", "Regional Transit Cooperative Publishes Annual Budget", "Operating margins stabilized following electric bus depot upgrades."),
        ("4", "Open Compiler Toolkit Adds Vectorized Kernel Pass", "Maintainers benchmarked lower memory pressure on commodity laptops."),
    ]
    test_rows = [
        ("1", "Oceanographic Buoy Network Expands Pacific Coverage", long_en),
        ("2", "Independent Film Festival Opens With Restored Classics", "Curators highlighted archival documentary prints from five decades."),
        ("3", "Retail Supply Chains Pilot Reusable Shipping Crates", "Warehouses tracked turnaround speed across regional distribution hubs."),
        ("4", "Browser Privacy Engine Releases Local Filter Update", "Developers documented deterministic rule matching without telemetry."),
    ]
    for fname, rows in (("train.csv", train_rows), ("test.csv", test_rows)):
        with (target / fname).open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["Class Index", "Title", "Description"])
            writer.writerows(rows)
    return target


def test_full_paper_pipeline_end_to_end_real_cli(tmp_path: Path):
    # ------------------------------------------------------------------
    # Stage 1: Local synthetic TNEWS + AG News loaders (zero network)
    # ------------------------------------------------------------------
    tnews_dir = _build_synthetic_tnews_dir(tmp_path / "raw_tnews")
    ag_dir = _build_synthetic_ag_news_dir(tmp_path / "raw_ag_news")

    tnews_out = tmp_path / "loaded" / "tnews.jsonl"
    tnews_manifest_1 = tmp_path / "loaded" / "tnews_manifest_1.json"
    tnews_manifest_2 = tmp_path / "loaded" / "tnews_manifest_2.json"
    _run_py("-m", "scripts.paper_datasets.load_tnews", "--input-path", str(tnews_dir), "--out", str(tnews_out), "--manifest-out", str(tnews_manifest_1))
    _run_py("-m", "scripts.paper_datasets.load_tnews", "--input-path", str(tnews_dir), "--manifest-out", str(tnews_manifest_2))

    tm1 = json.loads(tnews_manifest_1.read_text(encoding="utf-8"))
    tm2 = json.loads(tnews_manifest_2.read_text(encoding="utf-8"))
    assert re.fullmatch(r"[0-9a-f]{64}", tm1["manifest_sha256"])
    assert tm1["manifest_sha256"] == tm2["manifest_sha256"]
    assert tm1["record_count"] == 9
    assert tm1["truncated_count"] == 1
    tnews_records = _read_jsonl(tnews_out)
    assert all(len(r["truncated_text"]) <= 1000 for r in tnews_records)
    assert any(r["truncated"] and len(r["text"]) > 1000 for r in tnews_records)
    # Dual-label honesty: ambiguous native classes map explicitly to None.
    assert any(r["native_label"] == "news_tech" and r["mapped_7_label"] is None for r in tnews_records)
    assert any(r["native_label"] == "news_edu" and r["mapped_7_label"] == "Learning" for r in tnews_records)

    ag_out = tmp_path / "loaded" / "ag_news.jsonl"
    ag_manifest_path = tmp_path / "loaded" / "ag_manifest.json"
    _run_py("-m", "scripts.paper_datasets.load_ag_news", "--input-path", str(ag_dir), "--out", str(ag_out), "--manifest-out", str(ag_manifest_path))
    am = json.loads(ag_manifest_path.read_text(encoding="utf-8"))
    assert re.fullmatch(r"[0-9a-f]{64}", am["manifest_sha256"])
    assert am["record_count"] == 8
    assert am["truncated_count"] == 1
    ag_records = _read_jsonl(ag_out)
    assert all(len(r["truncated_text"]) <= 1000 for r in ag_records)
    assert any(r["native_label"] == "Sci/Tech" and r["mapped_7_label"] is None for r in ag_records)
    assert any(r["native_label"] == "World" and r["mapped_7_label"] == "News" for r in ag_records)

    # ------------------------------------------------------------------
    # Stage 2: Convert to raw candidate JSONL + export-blind
    # ------------------------------------------------------------------
    # Build 42 unique bilingual items (6 per each of 7 canonical classes, incorporating real
    # loader outputs) + 3 leakage-trap copies (domain, canonical URL tracking, 5-gram near-dup).
    cats = list(pat.CATEGORIES)
    candidates: list[dict] = []
    # Seed initial candidates from loaded TNEWS + AG News items (converting explicitly to strip
    # loader-side native_label/mapped_7_label/metadata, which export-blind does not strip itself).
    loaded_seed = tnews_records + ag_records
    for i in range(42):
        cat = cats[i % len(cats)]
        if i < len(loaded_seed):
            src_rec = loaded_seed[i]
            lang = src_rec["lang"]
            title = src_rec["title"][:120]
            body = src_rec["truncated_text"]
        else:
            lang = "zh" if i % 2 == 0 else "en"
            title = f"合成条目编号 {i} 主题 {cat}" if lang == "zh" else f"Synthetic Entry {i} About {cat} Alpha {i * 31}"
            body = (
                f"第{i}篇独立中文测试正文，讨论信息营养、阅读深度与类别 {cat}，标记词 zh{i * 19} q{i * 23}。"
                if lang == "zh"
                else f"Independent English synthetic passage {i} examining topic {cat} with markers en{i * 17} z{i * 29} v{i * 37}."
            )
        status = "ok" if i % 5 != 0 else ("boilerplate" if i % 10 == 0 else "truncated")
        candidates.append(
            {
                "item_id": 1000 + i,
                "url": f"https://sub.e2edom{i}.example/item/{i}?utm_source=rss",
                "title": title,
                "text": body[:1000],
                "lang": lang,
                "ts": 1_796_000_000_000 + i * 86_400_000,
                "source": "tnews_or_ag_syn",
                "active_dwell_ms": 60_000 + i * 2500,
                "max_scroll_pct": 70 + (i % 25),
                # Deliberately leaked prior/label fields that export-blind MUST strip:
                "channel": "edu" if i % 2 == 0 else "ent",
                "rule_cat": cat,
                "onnx_pred": cat,
                "curation": {"category": cat},
                "nutrition": {"tier": "whole"},
                "label": cat,
                "label_provenance": "seed_prior",
                "digestion_override": "deep",
                "pred": cat,
                "prediction": cat,
                "predicted_category": cat,
                "model_pred": cat,
            }
        )

    # Leakage trap A: same registrable domain as item 0 (e2edom0.example)
    candidates.append(
        {
            **candidates[0],
            "item_id": 2001,
            "url": "https://blog.e2edom0.example/different-path",
            "title": "Same domain distinct article alpha",
            "text": "Completely distinct prose hosted on e2edom0 subdomain alpha beta gamma delta epsilon.",
            "ts": 1_796_000_000_000 + 50 * 86_400_000,
        }
    )
    # Leakage trap B: same canonical URL (tracking query stripped) as item 1
    candidates.append(
        {
            **candidates[1],
            "item_id": 2002,
            "url": "https://www.sub.e2edom1.example/item/1/?utm_campaign=repost&fbclid=xyz",
            "title": "Canonical URL tracking repost",
            "text": "Distinct short text sharing exact canonical URL after tracking stripping.",
            "ts": 1_796_000_000_000 + 51 * 86_400_000,
        }
    )
    # Leakage trap C: char-5gram Jaccard >= 0.70 near-duplicate of item 18 (different domain & URL)
    base_nd = candidates[18]
    candidates.append(
        {
            **base_nd,
            "item_id": 2003,
            "url": "https://mirror.other-nd-host.co.uk/reprint/18",
            "text": base_nd["text"] + "!",
            "ts": 1_796_000_000_000 + 52 * 86_400_000,
        }
    )

    raw_candidates_path = tmp_path / "candidates.jsonl"
    _write_jsonl(raw_candidates_path, candidates)

    blind_dir = tmp_path / "blind"
    _run_py(
        str(ANNOTATION_CLI),
        "export-blind",
        "--input",
        str(raw_candidates_path),
        "--seed",
        "42",
        "--overlap",
        "16",
        "--overlap-ways",
        "2",
        "--annotators",
        "ann_a,ann_b",
        "--hide-url",
        "--out-dir",
        str(blind_dir),
    )

    id_map = json.loads((blind_dir / "id_map.json").read_text(encoding="utf-8"))
    assert id_map["total_items"] == 45
    assert id_map["overlap_items"] == 16

    forbidden_keys = (
        set(pat.STRIPPED_FIELDS)
        | set(pat.HIDE_URL_FIELDS)
        | {
            "item_id",
            "url_hash",
            "canonical_url_hash",
            "content_hash",
            "native_label",
            "mapped_7_label",
            "score",
            "confidence",
            "probs",
            "logits",
            "prior",
        }
    )
    shards: dict[str, list[dict]] = {}
    uid_seen: dict[str, int] = {}
    for ann in ("ann_a", "ann_b"):
        rows = _read_jsonl(blind_dir / f"{ann}.jsonl")
        assert rows
        for r in rows:
            assert r["doc_uid"].startswith("d_")
            leaked = forbidden_keys & set(r.keys())
            assert not leaked, f"Leaked field(s) in {ann}.jsonl: {leaked}"
            uid_seen[r["doc_uid"]] = uid_seen.get(r["doc_uid"], 0) + 1
        shards[ann] = rows
    overlap_uids = sorted(u for u, c in uid_seen.items() if c == 2)
    assert len(overlap_uids) == 16
    assert len(uid_seen) == 45

    # Map doc_uid -> true synthetic category strictly in test code via id_map source_index.
    uid_to_true_cat: dict[str, str] = {}
    uid_to_status: dict[str, str] = {}
    for uid, meta in id_map["records"].items():
        sidx = int(meta["source_index"])
        base_idx = 0 if sidx == 42 else (1 if sidx == 43 else (18 if sidx == 44 else sidx))
        uid_to_true_cat[uid] = cats[base_idx % len(cats)]
        uid_to_status[uid] = "ok" if base_idx % 5 != 0 else ("boilerplate" if base_idx % 10 == 0 else "truncated")

    # ------------------------------------------------------------------
    # Stage 3: Dual annotations (15/16 agree, 1 disagreement) -> iaa -> merge-gold
    # ------------------------------------------------------------------
    disagree_uid = overlap_uids[0]
    labeled_paths: dict[str, Path] = {}
    for ann in ("ann_a", "ann_b"):
        out_rows = []
        for r in shards[ann]:
            uid = r["doc_uid"]
            cat = uid_to_true_cat[uid]
            if ann == "ann_b" and uid == disagree_uid:
                cat = cats[(cats.index(cat) + 1) % len(cats)]
            out_rows.append(
                {
                    **r,
                    "category": cat,
                    "extraction_status": uid_to_status[uid],
                    "sentiment": "Neutral",
                }
            )
        p = tmp_path / "labeled" / f"{ann}.jsonl"
        _write_jsonl(p, out_rows)
        labeled_paths[ann] = p

    iaa_dir = tmp_path / "iaa"
    _run_py(
        str(ANNOTATION_CLI),
        "iaa",
        "--inputs",
        str(labeled_paths["ann_a"]),
        str(labeled_paths["ann_b"]),
        "--out-dir",
        str(iaa_dir),
    )
    iaa_summary = json.loads((iaa_dir / "iaa_summary.json").read_text(encoding="utf-8"))
    assert iaa_summary["overlap_docs"] == 16
    assert iaa_summary["adjudicate_docs"] == 1
    pair_stats = iaa_summary["pairwise"]["category"]["ann_a__vs__ann_b"]
    # Cross-check exact Cohen's kappa directly against paper_stats.
    a_map = {r["doc_uid"]: r["category"] for r in _read_jsonl(labeled_paths["ann_a"])}
    b_map = {r["doc_uid"]: r["category"] for r in _read_jsonl(labeled_paths["ann_b"])}
    expected_k = ps.cohens_kappa([a_map[u] for u in overlap_uids], [b_map[u] for u in overlap_uids])["kappa"]
    assert pair_stats["cohens_kappa"] == pytest.approx(round(expected_k, 4), abs=1e-4)
    assert 0.75 < pair_stats["cohens_kappa"] < 1.0

    adj_rows = _read_jsonl(iaa_dir / "adjudicate.jsonl")
    assert len(adj_rows) == 1
    assert adj_rows[0]["doc_uid"] == disagree_uid
    assert '"ann_a"' not in (iaa_dir / "adjudicate.jsonl").read_text(encoding="utf-8")

    adj_resolved = tmp_path / "iaa" / "adjudicate_resolved.jsonl"
    adj_rows[0]["category"] = uid_to_true_cat[disagree_uid]
    adj_rows[0]["extraction_status"] = uid_to_status[disagree_uid]
    adj_rows[0]["sentiment"] = "Neutral"
    _write_jsonl(adj_resolved, adj_rows)

    gold_path = tmp_path / "gold.jsonl"
    _run_py(
        str(ANNOTATION_CLI),
        "merge-gold",
        "--base",
        str(labeled_paths["ann_a"]),
        str(labeled_paths["ann_b"]),
        "--adjudicated",
        str(adj_resolved),
        "--id-map",
        str(blind_dir / "id_map.json"),
        "--out",
        str(gold_path),
    )
    gold_summary = json.loads((tmp_path / "gold.jsonl.summary.json").read_text(encoding="utf-8"))
    assert gold_summary["frozen"] is True
    assert gold_summary["total_items"] == 45
    assert gold_summary["adjudicated_items"] == 1
    assert gold_summary["gold_sha256"] == _sha256_file(gold_path)

    # ------------------------------------------------------------------
    # Stage 4: Zero-leakage connected-component group-split
    # ------------------------------------------------------------------
    splits_path = tmp_path / "splits.json"
    _run_py(
        str(ANNOTATION_CLI),
        "group-split",
        "--gold",
        str(gold_path),
        "--ratios",
        "0.35,0.30,0.35",
        "--mode",
        "domain",
        "--seed",
        "42",
        "--out",
        str(splits_path),
    )
    splits_obj = json.loads(splits_path.read_text(encoding="utf-8"))
    audit = splits_obj["leakage_audit"]
    assert audit["all_checks_passed"] is True
    assert audit["domain_enforced"] is True
    assert audit["doc_uid_cross_split_overlap"] == 0
    assert audit["canonical_url_hash_cross_split_overlap"] == 0
    assert audit["content_hash_cross_split_overlap"] == 0
    assert audit["neardup_component_cross_split_overlap"] == 0
    assert audit["domain_group_cross_split_overlap"] == 0
    assert audit["max_cross_split_char5gram_jaccard"] < 0.70

    # Confirm all 3 planted leakage-trap pairs stay strictly in the same split.
    uid_to_split = {u: sp for sp, uids in splits_obj["splits"].items() for u in uids}
    idx_to_uid = {int(meta["source_index"]): uid for uid, meta in id_map["records"].items()}
    assert uid_to_split[idx_to_uid[0]] == uid_to_split[idx_to_uid[42]]
    assert uid_to_split[idx_to_uid[1]] == uid_to_split[idx_to_uid[43]]
    assert uid_to_split[idx_to_uid[18]] == uid_to_split[idx_to_uid[44]]
    assert set(splits_obj["splits"]["cal"]).isdisjoint(splits_obj["splits"]["test"])
    assert len(splits_obj["splits"]["cal"]) >= 10
    assert len(splits_obj["splits"]["test"]) >= 10

    # ------------------------------------------------------------------
    # Stage 5: Real CLI run_paper_experiments.py (NO --smoke-synthetic!)
    # ------------------------------------------------------------------
    gold_rows = _read_jsonl(gold_path)
    rng = random.Random(123)
    pred_dir = tmp_path / "predictions"
    t0_rows, t1_rows, t2_rows = [], [], []
    for r in gold_rows:
        uid = r["doc_uid"]
        true_id = cats.index(r["category"])
        rule_bucket = true_id % 3
        rule_ok = rng.random() < (0.88 if rule_bucket == 0 else 0.50)
        rule_id = true_id if rule_ok else ((true_id + 1) % len(cats))
        t0_rows.append(
            {
                "doc_uid": uid,
                "pred": cats[rule_id],
                "tier0_signal": {
                    "label": cats[rule_id],
                    "rule_key": f"rule_{rule_bucket}",
                    "conflict": r["extraction_status"] != "ok",
                },
            }
        )
        # Deliberately overconfident logits so temperature scaling yields T != 1.0.
        logits = [-2.5 + rng.gauss(0.0, 0.4) for _ in cats]
        t1_ok = rng.random() < 0.72
        chosen = true_id if t1_ok else ((true_id + 1 + rng.randrange(len(cats) - 1)) % len(cats))
        logits[chosen] += 6.0 if t1_ok else 4.8
        t1_rows.append({"doc_uid": uid, "logits": [round(x, 5) for x in logits]})

        t2_ok = rng.random() < 0.92
        t2_id = true_id if t2_ok else ((true_id + 2) % len(cats))
        t2_rows.append({"doc_uid": uid, "pred": cats[t2_id]})

    _write_jsonl(pred_dir / "tier0.jsonl", t0_rows)
    _write_jsonl(pred_dir / "tier1.jsonl", t1_rows)
    _write_jsonl(pred_dir / "tier2.jsonl", t2_rows)

    base_ts = 1_796_000_000_000.0
    docs = {
        f"rdoc_{i}": {
            "title": f"RetrievalDoc{i}" if i % 2 == 0 else f"检索文档{i}",
            "text": f"bodytoken{i}",
            "url": f"https://ret{i}.example.org/d/{i}",
            "ts_ms": base_ts - i * 4.0 * 86_400_000.0,
        }
        for i in range(10)
    }
    queries = {
        f"rq_{i}": {
            "query": f"跨语种查询词{i}" if i % 2 == 0 else f"monolingualquery{i}",
            "relevant": [f"rdoc_{i}"],
            "is_cross_lingual": i % 2 == 0,
        }
        for i in range(8)
    }
    lex_run = {
        f"rq_{i}": [f"rdoc_{(i + 3) % 10}", f"rdoc_{(i + 4) % 10}"]
        if i % 2 == 0
        else [f"rdoc_{(i + 1) % 10}", f"rdoc_{i}", f"rdoc_{(i + 2) % 10}"]
        for i in range(8)
    }
    hyb_run = {f"rq_{i}": [f"rdoc_{i}", f"rdoc_{(i + 1) % 10}", f"rdoc_{(i + 2) % 10}"] for i in range(8)}
    recency = {
        qid: {did: pre.compute_temporal_decay_prior(docs[did]["ts_ms"], base_ts, half_life_days=30.0) for did in docs}
        for qid in queries
    }
    dev_q = [f"rq_{i}" for i in range(4)]
    test_q = [f"rq_{i}" for i in range(4, 8)]
    qrels_path = tmp_path / "qrels.json"
    qrels_path.write_text(
        json.dumps(
            {
                "docs": docs,
                "queries": queries,
                "runs": {"fts_bm25": lex_run, "hybrid_rrf": hyb_run},
                "rrf_ablation": {
                    "dev_queries": {q: [lex_run[q], hyb_run[q]] for q in dev_q},
                    "dev_relevances": {q: queries[q]["relevant"] for q in dev_q},
                    "test_queries": {q: [lex_run[q], hyb_run[q]] for q in test_q},
                    "test_relevances": {q: queries[q]["relevant"] for q in test_q},
                    "weights": [0.4, 0.6],
                    "dev_recency_priors": {q: recency[q] for q in dev_q},
                    "test_recency_priors": {q: recency[q] for q in test_q},
                    "k_grid": [60.0],
                    "alpha_grid": [0.0],
                    "beta_grid": [0.0],
                    "gamma_grid": [0.0, 0.25],
                    "retriever_names": ["fts_bm25", "hybrid_rrf"],
                    "linear_fusion": {
                        "weights": [0.4, 0.6],
                        "norm": "minmax",
                        "comb_mode": "sum",
                        "test_score_maps": {
                            q: [
                                {d: float(len(lex_run[q]) - r) for r, d in enumerate(lex_run[q])},
                                {d: float(len(hyb_run[q]) - r) for r, d in enumerate(hyb_run[q])},
                            ]
                            for q in test_q
                        },
                    },
                    "cc_tmm": {
                        "retriever_names": ["fts_bm25", "hybrid_rrf"],
                        "weights": [0.4, 0.6],
                        "theoretical_mins": [0.0, -1.0],
                        "missing_policy": "zero",
                        "score_range_note": (
                            "Synthetic test BM25-scale scores (>= 0.0) and cosine-scale scores ([-1.0, 1.0])."
                        ),
                        "test_score_maps": {
                            q: [
                                {d: [3.2, 1.8, 0.6][r] for r, d in enumerate(lex_run[q])},
                                {d: [0.85, 0.40, -0.10][r] for r, d in enumerate(hyb_run[q])},
                            ]
                            for q in test_q
                        },
                    },
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    exp_out = tmp_path / "exp_out"
    _run_py(
        str(EXPERIMENTS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--predictions-dir",
        str(pred_dir),
        "--qrels",
        str(qrels_path),
        "--baseline-model",
        "tier0",
        "--baseline-engine",
        "fts_bm25",
        "--seed",
        "42",
        "--n-resamples",
        "100",
        "--emit-figures",
        "--out-dir",
        str(exp_out),
    )

    def _reject_nan(tok: str) -> None:
        raise AssertionError(f"Non-standard JSON constant emitted: {tok}")

    prov = json.loads((exp_out / "provenance.json").read_text(encoding="utf-8"), parse_constant=_reject_nan)
    results = json.loads((exp_out / "results.json").read_text(encoding="utf-8"), parse_constant=_reject_nan)
    assert prov["data_regime"] == "FROZEN_EVAL"
    assert prov["smoke_only"] is False
    assert results["data_regime"] == "FROZEN_EVAL"
    assert results["smoke_only"] is False

    # Verify all input & output SHA-256 hashes in provenance.json.
    for inp in (gold_path, splits_path, pred_dir / "tier0.jsonl", pred_dir / "tier1.jsonl", pred_dir / "tier2.jsonl", qrels_path):
        assert prov["inputs_sha256"][str(inp)] == _sha256_file(inp)
    assert prov["artifacts_sha256"]
    for rel_path, expected_sha in prov["artifacts_sha256"].items():
        full_path = exp_out / rel_path
        assert full_path.is_file(), f"Missing artifact listed in provenance: {rel_path}"
        assert _sha256_file(full_path) == expected_sha

    # Verify fitted temperature T1 != 1.0 propagated cleanly into routing.
    fitted_t1 = results["classification"]["details"]["tier1"]["temperature_t"]
    assert fitted_t1 is not None and fitted_t1 != 1.0
    assert prov["temperature_t1_used"] == pytest.approx(fitted_t1, rel=1e-9)
    assert results["routing"]["details"]["temperature_t1_used"] == pytest.approx(fitted_t1, rel=1e-9)
    assert results["routing"]["details"]["temperature_t1_source_model"] == "tier1"
    assert results["routing"]["details"]["tier0_priors_source"] == "cal_split"

    # Verify None preserved strictly on missing metrics (no zero imputation!).
    cls_by_model = {r["model"]: r for r in results["classification"]["summary"]}
    for no_prob_model in ("tier0", "tier2"):
        for metric_key in ("temperature_t", "nll", "brier", "ece", "adaptive_ece", "mce", "aurc", "excess_aurc"):
            assert cls_by_model[no_prob_model][metric_key] is None
    assert cls_by_model["tier0"]["p_holm"] is None
    for b in results["reliability_bins"]["overall"]["raw"]:
        if b["count"] == 0:
            assert b["mean_conf"] is None and b["mean_acc"] is None and b["gap"] is None
    assert results["retrieval"]["details"]["overlap_findings"] == []

    # Verify Route B retrieval ablation metrics (CC/TMM, fusion_tax_pct, hurt_query_rate).
    rrf_abl = results["retrieval"]["details"]["rrf_ablation"]
    for legacy_key in ("best_params", "selection_metric", "best_dev_score", "leave_one_prior_out", "linear_fusion_eval"):
        assert legacy_key in rrf_abl
    cc_tmm = rrf_abl["cc_tmm"]
    assert cc_tmm["status"] == "ok"
    assert cc_tmm["theoretical_mins"] == [0.0, -1.0]
    assert cc_tmm["n_queries_evaluated"] == len(test_q)
    assert cc_tmm["eval"] is not None
    fdiag = rrf_abl["fusion_diagnostics"]
    assert fdiag["retriever_names"] == ["fts_bm25", "hybrid_rrf"]
    assert "ndcg@10" in fdiag["metrics"] and "mrr@10" in fdiag["metrics"]
    for method_name in ("rrf_base", "rrf_full", "linear_fusion", "cc_tmm"):
        for mkey in ("ndcg@10", "mrr@10"):
            entry = fdiag["methods"][method_name][mkey]
            assert "fusion_tax_pct" in entry
            hqr = entry["hurt_query_rate"]
            assert hqr["n_valid"] == len(test_q)
            assert hqr["n_skipped"] == 0
            assert hqr["hurt_count"] + hqr["helped_count"] + hqr["tied_count"] == hqr["n_valid"]

    # Verify Route B routing efficiency metrics (APGR, CPT, Delta_IBC) and honest None semantics.
    rp_out = results["routing_pareto"]
    eff = rp_out["efficiency_diagnostics"]
    assert eff["cost_frac_source"] == "realized_t2_rate"
    assert "method_cost <= weak_cost" in eff["honesty_note"]
    assert "strong_perf <= weak_perf" in eff["honesty_note"]
    assert rp_out["apgr_by_policy"] == eff["apgr_by_policy"]
    assert rp_out["cpt_by_policy"] == eff["cpt_by_policy"]
    assert rp_out["delta_ibc_by_policy"] == eff["delta_ibc_by_policy"]
    assert results["routing"]["details"]["delta_ibc_by_policy"] == eff["delta_ibc_by_policy"]
    for single_pol in ("rule_only", "tier1_only", "tier2_only"):
        assert eff["apgr_by_policy"][single_pol] is None
        assert eff["apgr_none_reasons"][single_pol] == "fewer_than_two_distinct_t2_rates"
    for pol, cpt_dict in eff["cpt_by_policy"].items():
        assert set(cpt_dict.keys()) == {"0.5", "0.8"}
    for pol in ("tier1_only", "rule_only"):
        assert eff["delta_ibc_by_policy"][pol] is None
        assert eff["delta_ibc_none_reasons"][pol] == "method_cost_le_weak_cost"
    assert eff["delta_ibc_by_policy"]["tier2_only"] == pytest.approx(0.0, abs=1e-9) or (
        eff["strong_perf"] <= eff["weak_perf"] and eff["delta_ibc_by_policy"]["tier2_only"] is None
    )

    # Verify all expected tables exist & have FROZEN_EVAL regime (no smoke stamp).
    expected_tables = (
        "classification",
        "extraction_slices",
        "calibrators",
        "stratified_calibration",
        "risk_control",
        "routing_policies",
        "routing_pareto",
        "retrieval",
        "rrf_ablation",
    )
    for stem in expected_tables:
        csv_p = exp_out / "tables" / f"{stem}.csv"
        tex_p = exp_out / "tables" / f"{stem}.tex"
        assert csv_p.is_file() and tex_p.is_file(), f"Missing table pair for {stem}"
        assert "SYNTHETIC_SMOKE_ONLY" not in csv_p.read_text(encoding="utf-8")
        assert "SYNTHETIC_SMOKE_ONLY" not in tex_p.read_text(encoding="utf-8")

    # Verify all 4 SVG + 4 TeX figures emitted, valid XML, and no smoke stamp.
    fig_stems = ("reliability_diagram", "risk_coverage", "routing_pareto", "retrieval_ablation")
    figs_dir = exp_out / "figures"
    for stem in fig_stems:
        svg_p = figs_dir / f"{stem}.svg"
        tex_p = figs_dir / f"{stem}.tex"
        assert svg_p.is_file() and tex_p.is_file(), f"Missing figure pair for {stem}"
        svg_text = svg_p.read_text(encoding="utf-8")
        tex_text = tex_p.read_text(encoding="utf-8")
        assert "SYNTHETIC_SMOKE_ONLY" not in svg_text
        assert "SYNTHETIC_SMOKE_ONLY" not in tex_text
        elem = ET.fromstring(svg_text)
        assert elem.tag.endswith("svg")

    # ------------------------------------------------------------------
    # Stage 6: Standalone scripts/paper_figures.py repeatability check
    # ------------------------------------------------------------------
    figs_repeat = tmp_path / "figs_repeat"
    _run_py(
        str(FIGURES_CLI),
        "--results",
        str(exp_out / "results.json"),
        "--out-dir",
        str(figs_repeat),
    )
    for stem in fig_stems:
        for ext in (".svg", ".tex"):
            orig_bytes = (figs_dir / f"{stem}{ext}").read_bytes()
            rep_bytes = (figs_repeat / f"{stem}{ext}").read_bytes()
            assert orig_bytes == rep_bytes, f"Figure mismatch on repeat run: {stem}{ext}"

    # Sanity-check our readiness gate CLI cleanly reads the real E2E artifacts too.
    gate_proc = subprocess.run(
        [
            sys.executable,
            str(READINESS_CLI),
            "--gold",
            str(gold_path),
            "--splits",
            str(splits_path),
            "--iaa-report",
            str(iaa_dir / "iaa_summary.json"),
            "--min-kappa",
            "0.75",
            "--min-items",
            "45",
            "--min-class-count",
            "1",
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    gate_report = json.loads(gate_proc.stdout)
    assert gate_proc.returncode == 0, gate_report
    assert gate_report["ready"] is True
