"""Automated unit & smoke-pipeline tests for the Route B paper toolkit (synthetic only)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import pytest

from scripts import paper_annotation_tools as pat
from scripts import run_benchmarks as rb
from scripts import run_paper_experiments as rpe


def _make_synthetic_items() -> list[dict]:
    cats = ["Learning", "Entertainment", "News", "Social", "Shopping", "Tools", "Other"]
    items = []
    for i in range(18):
        cat = cats[i % len(cats)]
        lang = "zh" if i % 2 == 0 else "en"
        items.append(
            {
                "item_id": 100 + i,
                "url": f"https://sub{i % 3}.domain{i}.example.org/post/{i}?utm_source=feed",
                "title": f"Unique Synthetic Item Number {i} About Topic {cat} Alpha {i * 37}",
                "text": (
                    f"This is synthetic document body {i} discussing distinct concepts "
                    f"omega{i * 13} sigma{i * 29} lambda{i * 41} for category {cat} testing."
                ),
                "lang": lang,
                "ts": 1_795_000_000_000 + i * 86_400_000,
                # Deliberately leaked fields that export-blind MUST strip:
                "channel": "edu" if i % 2 == 0 else "ent",
                "rule_cat": cat,
                "onnx_pred": cat,
                "curation": {"category": cat},
                "nutrition": {"tier": "whole"},
                "label": cat,
                "label_provenance": "curated",
                "digestion_override": "deep",
                "active_dwell_ms": 95_000 + i * 1000,
                "max_scroll_pct": 80,
            }
        )
    # Add domain, URL-tracking, content-hash, and char-5gram near-dup leakage traps:
    items.append(
        {
            **items[0],
            "item_id": 200,
            "url": "https://www.sub0.domain0.example.org/post/0/?utm_campaign=repost",
            "title": "Mirror copy with tracking query stripped",
            "ts": 1_795_000_000_000 + 20 * 86_400_000,
        }
    )
    items.append(
        {
            **items[1],
            "item_id": 201,
            "url": "https://other.foo.co.uk/article/1",
            "title": items[1]["title"],
            "text": items[1]["text"],
            "ts": 1_795_000_000_000 + 21 * 86_400_000,
        }
    )
    items.append(
        {
            **items[2],
            "item_id": 202,
            "url": "https://shop.foo.co.uk/article/2",
            "title": items[2]["title"],
            "text": items[2]["text"] + "!",  # char-5gram Jaccard well above 0.70
            "ts": 1_795_000_000_000 + 22 * 86_400_000,
        }
    )
    return items


def test_export_blind_iaa_merge_and_zero_leakage_splits(tmp_path: Path):
    src_path = tmp_path / "source.jsonl"
    pat.write_jsonl(src_path, _make_synthetic_items())

    blind_dir = tmp_path / "blind"
    assert (
        pat.main(
            [
                "export-blind",
                "--input",
                str(src_path),
                "--seed",
                "42",
                "--overlap",
                "10",
                "--overlap-ways",
                "2",
                "--annotators",
                "a,b,c,d",
                "--hide-url",
                "--out-dir",
                str(blind_dir),
            ]
        )
        == 0
    )

    id_map = json.loads((blind_dir / "id_map.json").read_text(encoding="utf-8"))
    assert id_map["total_items"] == 21
    assert id_map["overlap_items"] == 10
    assert id_map["hide_url"] is True

    forbidden = pat.STRIPPED_FIELDS | pat.HIDE_URL_FIELDS | {"item_id", "url_hash", "content_hash"}
    ann_assignments: dict[str, list[dict]] = {}
    uid_counts: dict[str, int] = {}
    for ann in ("a", "b", "c", "d"):
        rows = pat.read_jsonl(blind_dir / f"{ann}.jsonl")
        assert rows
        for r in rows:
            assert r["doc_uid"].startswith("d_")
            assert not (forbidden & set(r.keys())), f"Leaked field(s) in {ann}.jsonl: {forbidden & set(r.keys())}"
            uid_counts[r["doc_uid"]] = uid_counts.get(r["doc_uid"], 0) + 1
        ann_assignments[ann] = rows

    assert sum(1 for c in uid_counts.values() if c >= 2) == 10
    assert len(uid_counts) == 21

    # Simulate annotator labels with 2 deliberate disagreements on overlap items.
    disagree_uids: list[str] = []
    seen_overlap_first: dict[str, str] = {}
    cats = list(pat.CATEGORIES)
    labeled_paths: list[Path] = []
    for ann in ("a", "b", "c", "d"):
        out_rows = []
        for idx, r in enumerate(ann_assignments[ann]):
            uid = r["doc_uid"]
            base_cat = cats[int(uid[2:4], 16) % len(cats)]
            if uid_counts[uid] >= 2 and uid in seen_overlap_first and len(disagree_uids) < 2:
                # Force deterministic disagreement on second rater for first 2 overlap items.
                chosen = cats[(cats.index(seen_overlap_first[uid]) + 1) % len(cats)]
                disagree_uids.append(uid)
            else:
                chosen = base_cat
                if uid_counts[uid] >= 2 and uid not in seen_overlap_first:
                    seen_overlap_first[uid] = chosen
            out_rows.append(
                {
                    **r,
                    "category": chosen,
                    "extraction_status": "ok",
                    "sentiment": "Neutral",
                }
            )
        p = tmp_path / f"{ann}.jsonl"
        pat.write_jsonl(p, out_rows)
        labeled_paths.append(p)

    iaa_dir = tmp_path / "iaa"
    assert (
        pat.main(
            [
                "iaa",
                "--inputs",
                *[str(p) for p in labeled_paths],
                "--out-dir",
                str(iaa_dir),
            ]
        )
        == 0
    )
    iaa_summary = json.loads((iaa_dir / "iaa_summary.json").read_text(encoding="utf-8"))
    assert iaa_summary["overlap_docs"] == 10
    assert iaa_summary["adjudicate_docs"] == 2
    assert iaa_summary["fleiss"]["category"]["fleiss_kappa"] is not None

    adj_rows = pat.read_jsonl(iaa_dir / "adjudicate.jsonl")
    assert len(adj_rows) == 2
    raw_adj_text = (iaa_dir / "adjudicate.jsonl").read_text(encoding="utf-8")
    assert '"annotator' not in raw_adj_text.lower()

    # Refuses merge-gold while disagreements remain unresolved.
    gold_path = tmp_path / "gold.jsonl"
    with pytest.raises(ValueError, match="Unresolved category disagreement"):
        pat.main(
            [
                "merge-gold",
                "--base",
                ",".join(str(p) for p in labeled_paths),
                "--out",
                str(gold_path),
            ]
        )

    # Resolve disagreements and freeze immutable gold.jsonl.
    resolved_adj = tmp_path / "adjudicate_resolved.jsonl"
    for row in adj_rows:
        row["category"] = "Learning"
        row["extraction_status"] = "ok"
        row["sentiment"] = "Neutral"
    pat.write_jsonl(resolved_adj, adj_rows)

    assert (
        pat.main(
            [
                "merge-gold",
                "--base",
                ",".join(str(p) for p in labeled_paths),
                "--adjudicated",
                str(resolved_adj),
                "--id-map",
                str(blind_dir / "id_map.json"),
                "--out",
                str(gold_path),
            ]
        )
        == 0
    )
    summary = json.loads((tmp_path / "gold.jsonl.summary.json").read_text(encoding="utf-8"))
    assert summary["frozen"] is True
    assert summary["total_items"] == 21
    assert summary["adjudicated_items"] == 2
    assert summary["gold_sha256"] == hashlib.sha256(gold_path.read_bytes()).hexdigest()

    # Immutability guard: refuses overwrite without --force.
    with pytest.raises(FileExistsError):
        pat.main(
            [
                "merge-gold",
                "--base",
                ",".join(str(p) for p in labeled_paths),
                "--adjudicated",
                str(resolved_adj),
                "--out",
                str(gold_path),
            ]
        )

    # Zero-leakage group splits across all 3 modes.
    for mode in ("domain", "neardup", "temporal_group"):
        split_out = tmp_path / f"splits_{mode}.json"
        assert (
            pat.main(
                [
                    "group-split",
                    "--gold",
                    str(gold_path),
                    "--ratios",
                    "0.5,0.2,0.3",
                    "--mode",
                    mode,
                    "--seed",
                    "42",
                    "--out",
                    str(split_out),
                ]
            )
            == 0
        )
        split_obj = json.loads(split_out.read_text(encoding="utf-8"))
        audit = split_obj["leakage_audit"]
        assert audit["all_checks_passed"] is True
        assert audit["doc_uid_cross_split_overlap"] == 0
        assert audit["canonical_url_hash_cross_split_overlap"] == 0
        assert audit["content_hash_cross_split_overlap"] == 0
        assert audit["neardup_component_cross_split_overlap"] == 0
        if mode in ("domain", "temporal_group"):
            assert audit["domain_group_cross_split_overlap"] == 0
        assert (audit["max_cross_split_char5gram_jaccard"] or 0.0) < 0.70


def test_merge_gold_rejects_invalid_category(tmp_path: Path):
    bad = tmp_path / "a.jsonl"
    pat.write_jsonl(bad, [{"doc_uid": "d_0001", "category": "NotACategory"}])
    with pytest.raises(ValueError, match="Invalid category"):
        pat.main(["merge-gold", "--base", str(bad), "--out", str(tmp_path / "gold.jsonl")])


def test_run_paper_experiments_smoke_synthetic_stamps_all_outputs(tmp_path: Path):
    out_dir = tmp_path / "smoke_out"
    assert (
        rpe.main(
            [
                "--smoke-synthetic",
                "--seed",
                "42",
                "--n-resamples",
                "100",
                "--out-dir",
                str(out_dir),
            ]
        )
        == 0
    )

    prov = json.loads((out_dir / "provenance.json").read_text(encoding="utf-8"))
    assert prov["data_regime"] == "SYNTHETIC_SMOKE_ONLY"
    assert prov["python"]
    assert prov["sqlite"]
    assert prov["os"]
    assert prov["cpu"]
    assert prov["wall_clock_sec"] >= 0.0
    assert prov["artifacts_sha256"]

    results = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
    assert results["data_regime"] == "SYNTHETIC_SMOKE_ONLY"
    assert "classification" in results and "routing" in results and "retrieval" in results

    csv_files = list((out_dir / "tables").glob("*.csv"))
    tex_files = list((out_dir / "tables").glob("*.tex"))
    assert len(csv_files) >= 3
    assert len(tex_files) >= 3

    for cf in csv_files:
        text = cf.read_text(encoding="utf-8")
        assert "SYNTHETIC_SMOKE_ONLY" in text
        data_lines = [ln for ln in text.splitlines() if ln and not ln.startswith("#")][1:]
        assert all(ln.startswith("SYNTHETIC_SMOKE_ONLY,") for ln in data_lines)

    for tf in tex_files:
        text = tf.read_text(encoding="utf-8")
        assert "SYNTHETIC_SMOKE_ONLY" in text or r"SYNTHETIC\_SMOKE\_ONLY" in text
        assert r"\toprule" in text
        assert r"\midrule" in text
        assert r"\bottomrule" in text

    cls_tex = (out_dir / "tables" / "classification.tex").read_text(encoding="utf-8")
    assert r"00\_rule\_baseline\_syn" in cls_tex


def test_run_paper_experiments_rejects_mixed_mode(tmp_path: Path):
    with pytest.raises(ValueError, match="Do not mix --smoke-synthetic"):
        rpe.main(["--smoke-synthetic", "--gold", "g.jsonl", "--splits", "s.json", "--out-dir", str(tmp_path)])


def test_run_benchmarks_true_recall_overlap_audit_and_provenance():
    report = rb.run_all_benchmarks(scale_items=120, query_iterations=8)
    env = report["environment"]
    for key in ("python", "sqlite", "numpy_version", "platform", "cpu", "scale_items", "query_iterations", "wal_mode"):
        assert key in env
    assert env["scale_items"] == 120
    assert env["query_iterations"] == 8
    assert env["wal_mode"] is True

    golden = report["golden"]
    assert golden["corpus_size"] == 48
    assert golden["category_counts"]["Other"] == 6
    assert golden["sentiment_counts"] == {"Neutral": 25, "Positive": 15, "Negative": 8}
    assert golden["chargram_v1_via_search_items"] is True

    overlap = golden["cross_lingual_overlap_audit"]
    assert overlap["validator"] == "scripts.paper_retrieval_eval.validate_zero_overlap"
    assert overlap["text_overlap_count"] == 0
    assert overlap["url_overlap_count"] == 2
    slugs = {item["slug"] for item in overlap["url_overlaps"]}
    assert slugs == {"coffee-pourover", "bauhaus-arch"}

    ret = golden["retrieval"]
    for mode in ("fts", "chargram-v1", "semantic", "hybrid"):
        assert ret[mode]["recall_at_5"] <= ret[mode]["hit_at_5"]
        assert ret[mode]["recall_at_10"] <= ret[mode]["hit_at_10"]
    # Because 2 monolingual queries have 2 relevant docs and semantic returns 1, true Recall@5 < Hit@5!
    assert ret["semantic"]["recall_at_5"] < ret["semantic"]["hit_at_5"]
