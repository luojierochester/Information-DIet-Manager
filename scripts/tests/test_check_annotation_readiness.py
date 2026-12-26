"""Unit tests for scripts/check_annotation_readiness.py (synthetic data only)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys

from scripts import paper_annotation_tools as pat

ROOT = Path(__file__).resolve().parents[2]
GATE_SCRIPT = ROOT / "scripts" / "check_annotation_readiness.py"


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_gate(
    gold: Path,
    splits: Path,
    iaa: Path,
    *extra: str,
) -> tuple[int, dict]:
    proc = subprocess.run(
        [
            sys.executable,
            str(GATE_SCRIPT),
            "--gold",
            str(gold),
            "--splits",
            str(splits),
            "--iaa-report",
            str(iaa),
            *extra,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(ROOT),
        check=False,
    )
    report = json.loads(proc.stdout)
    assert isinstance(report["ready"], bool)
    assert isinstance(report["blockers"], list)
    assert isinstance(report["warnings"], list)
    assert isinstance(report["stats"], dict)
    return proc.returncode, report


def _make_ready_bundle(
    tmp_path: Path,
    *,
    per_class_per_split: int = 5,
    splits_names: tuple[str, ...] = ("train", "cal", "test"),
) -> tuple[Path, Path, Path]:
    rows: list[dict] = []
    split_map: dict[str, list[str]] = {s: [] for s in splits_names}
    idx = 0
    for s_idx, sp in enumerate(splits_names):
        for c_idx, cat in enumerate(pat.CATEGORIES):
            for k in range(per_class_per_split):
                uid = f"d_{idx:06d}"
                lang = "zh" if (idx % 2 == 0) else "en"
                url = f"https://dom-{sp}-{c_idx}-{k}.example/p/{idx}"
                text = f"Synthetic unique body {sp} {cat} item {idx} token{idx * 17}"
                rows.append(
                    {
                        "doc_uid": uid,
                        "category": cat,
                        "lang": lang,
                        "extraction_status": "ok" if k % 4 != 0 else "truncated",
                        "sentiment": "Neutral",
                        "title": f"Title {idx}",
                        "text": text,
                        "url": url,
                        "domain_group": f"dom-{sp}-{c_idx}-{k}.example",
                        "canonical_url_hash": hashlib.sha256(url.encode("utf-8")).hexdigest(),
                        "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    }
                )
                split_map[sp].append(uid)
                idx += 1

    gold_path = tmp_path / "gold.jsonl"
    _write_jsonl(gold_path, rows)

    splits_obj = {
        "mode": "domain",
        "jaccard_threshold": 0.70,
        "gold_sha256": _sha256(gold_path),
        "splits": split_map,
        "leakage_audit": {
            "all_checks_passed": True,
            "domain_enforced": True,
            "doc_uid_cross_split_overlap": 0,
            "canonical_url_hash_cross_split_overlap": 0,
            "content_hash_cross_split_overlap": 0,
            "neardup_component_cross_split_overlap": 0,
            "domain_group_cross_split_overlap": 0,
            "max_cross_split_char5gram_jaccard": 0.12,
        },
    }
    splits_path = tmp_path / "splits.json"
    _write_json(splits_path, splits_obj)

    iaa_obj = {
        "annotators": ["a", "b"],
        "overlap_docs": 30,
        "pairwise": {
            "category": {
                "a__vs__b": {
                    "n_items": 30,
                    "agreement_rate": 0.90,
                    "p_e": 0.15,
                    "cohens_kappa": 0.8824,
                }
            }
        },
        "fleiss": {
            "category": {
                "n_items": 30,
                "n_raters": 2,
                "p_o": 0.90,
                "p_e": 0.15,
                "fleiss_kappa": 0.8824,
            },
            "extraction_status": {
                "n_items": 30,
                "n_raters": 2,
                "fleiss_kappa": 0.85,
            },
        },
    }
    iaa_path = tmp_path / "iaa_summary.json"
    _write_json(iaa_path, iaa_obj)
    return gold_path, splits_path, iaa_path


def test_ready_corpus_passes_with_exit_0(tmp_path: Path):
    gold, splits, iaa = _make_ready_bundle(tmp_path)
    out_report = tmp_path / "gate.json"
    code, report = _run_gate(
        gold,
        splits,
        iaa,
        "--min-kappa",
        "0.75",
        "--min-items",
        "100",
        "--min-class-count",
        "5",
        "--out",
        str(out_report),
    )
    assert code == 0, report
    assert report["ready"] is True
    assert report["blockers"] == []
    assert report["stats"]["total_items"] == 105
    assert report["stats"]["lang_counts"]["zh"] > 0
    assert report["stats"]["lang_counts"]["en"] > 0
    assert report["stats"]["leakage_certificate_passed"] is True
    assert report["stats"]["iaa_min_kappa_observed"] == 0.8824
    assert json.loads(out_report.read_text(encoding="utf-8")) == report


def test_leakage_certificate_alias_accepted(tmp_path: Path):
    gold, splits, iaa = _make_ready_bundle(tmp_path)
    splits_obj = json.loads(splits.read_text(encoding="utf-8"))
    splits_obj.pop("leakage_audit")
    splits_obj["leakage_certificate"] = {"passed": True, "cross_split_groups": 0}
    _write_json(splits, splits_obj)

    code, report = _run_gate(gold, splits, iaa)
    assert code == 0, report
    assert report["stats"]["leakage_certificate_key"] == "leakage_certificate"


def test_low_kappa_blocked(tmp_path: Path):
    gold, splits, iaa = _make_ready_bundle(tmp_path)
    iaa_obj = json.loads(iaa.read_text(encoding="utf-8"))
    iaa_obj["pairwise"]["category"]["a__vs__b"]["cohens_kappa"] = 0.72
    iaa_obj["fleiss"]["category"]["fleiss_kappa"] = 0.72
    _write_json(iaa, iaa_obj)

    code, report = _run_gate(gold, splits, iaa, "--min-kappa", "0.75")
    assert code == 1
    assert report["ready"] is False
    assert any("Cohen's kappa" in b for b in report["blockers"])
    assert any("Fleiss' kappa" in b for b in report["blockers"])


def test_degenerate_none_kappa_blocked(tmp_path: Path):
    gold, splits, iaa = _make_ready_bundle(tmp_path)
    iaa_obj = json.loads(iaa.read_text(encoding="utf-8"))
    iaa_obj["pairwise"]["category"]["a__vs__b"]["cohens_kappa"] = None
    iaa_obj["fleiss"]["category"]["fleiss_kappa"] = None
    _write_json(iaa, iaa_obj)

    code, report = _run_gate(gold, splits, iaa)
    assert code == 1
    assert report["ready"] is False
    assert any("degenerate/undefined" in b for b in report["blockers"])


def test_overlapping_cal_test_and_dev_blocked(tmp_path: Path):
    gold, splits, iaa = _make_ready_bundle(tmp_path, splits_names=("train", "dev", "cal", "test"))
    splits_obj = json.loads(splits.read_text(encoding="utf-8"))
    shared_cal_test = splits_obj["splits"]["cal"][0]
    splits_obj["splits"]["test"].append(shared_cal_test)
    shared_dev_cal = splits_obj["splits"]["dev"][0]
    splits_obj["splits"]["cal"].append(shared_dev_cal)
    _write_json(splits, splits_obj)

    code, report = _run_gate(gold, splits, iaa)
    assert code == 1
    assert report["ready"] is False
    assert any("'cal' and 'test' overlap" in b for b in report["blockers"])
    assert any("'cal' and 'dev' overlap" in b for b in report["blockers"])


def test_missing_or_failed_leakage_certificate_blocked(tmp_path: Path):
    gold, splits, iaa = _make_ready_bundle(tmp_path)
    splits_obj = json.loads(splits.read_text(encoding="utf-8"))
    splits_obj.pop("leakage_audit")
    _write_json(splits, splits_obj)

    code, report = _run_gate(gold, splits, iaa)
    assert code == 1
    assert any("missing a leakage certificate" in b for b in report["blockers"])

    splits_obj["leakage_audit"] = {
        "all_checks_passed": False,
        "domain_enforced": True,
        "domain_group_cross_split_overlap": 2,
    }
    _write_json(splits, splits_obj)
    code2, report2 = _run_gate(gold, splits, iaa)
    assert code2 == 1
    assert any("all_checks_passed is not true" in b for b in report2["blockers"])
    assert any("domain_group_cross_split_overlap=2" in b for b in report2["blockers"])


def test_minority_classes_flagged_across_splits(tmp_path: Path):
    gold, splits, iaa = _make_ready_bundle(tmp_path)
    rows = [json.loads(line) for line in gold.read_text(encoding="utf-8").splitlines() if line.strip()]
    splits_obj = json.loads(splits.read_text(encoding="utf-8"))
    test_set = set(splits_obj["splits"]["test"])
    # Relabel 3 Shopping items in test to Learning so Shopping drops to 2 in test.
    changed = 0
    for r in rows:
        if r["doc_uid"] in test_set and r["category"] == "Shopping" and changed < 3:
            r["category"] = "Learning"
            changed += 1
    _write_jsonl(gold, rows)
    splits_obj["gold_sha256"] = _sha256(gold)
    _write_json(splits, splits_obj)

    code, report = _run_gate(gold, splits, iaa, "--min-class-count", "5")
    assert code == 1
    assert report["ready"] is False
    assert any(m["scope"] == "test" and m["category"] == "Shopping" and m["count"] == 2 for m in report["stats"]["minority_classes"])
    assert any("Shopping" in b for b in report["blockers"])


def test_duplicate_uid_over_cap_empty_text_and_monolingual_blocked(tmp_path: Path):
    gold, splits, iaa = _make_ready_bundle(tmp_path)
    rows = [json.loads(line) for line in gold.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows.append(dict(rows[0]))  # duplicate doc_uid
    rows[1]["text"] = "x" * 1001  # exceeds 1000-char cap
    rows[2]["text"] = "   "  # empty text
    rows[3]["category"] = "InvalidCat"
    for r in rows:
        r["lang"] = "en"  # drop zh coverage
    _write_jsonl(gold, rows)

    splits_obj = json.loads(splits.read_text(encoding="utf-8"))
    splits_obj["gold_sha256"] = _sha256(gold)
    _write_json(splits, splits_obj)

    code, report = _run_gate(gold, splits, iaa)
    assert code == 1
    assert report["ready"] is False
    joined = " | ".join(report["blockers"])
    assert "duplicate doc_uid" in joined
    assert "exceeding max_chars=1000" in joined
    assert "empty/missing text" in joined
    assert "invalid canonical category" in joined
    assert "missing language(s): zh" in joined


def test_missing_or_corrupt_inputs_exit_2_with_valid_json(tmp_path: Path):
    gold, splits, iaa = _make_ready_bundle(tmp_path)
    missing = tmp_path / "does_not_exist.jsonl"
    code, report = _run_gate(missing, splits, iaa)
    assert code == 2
    assert report["ready"] is False
    assert report["blockers"]

    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not valid json", encoding="utf-8")
    code2, report2 = _run_gate(gold, corrupt, iaa)
    assert code2 == 2
    assert report2["ready"] is False
    assert "Corrupt JSON" in report2["blockers"][0]


def test_r18_2_readiness_nan_missing_sha_jaccard_empty_train_sentiment_kappa_and_bom(tmp_path: Path):
    gold, splits, iaa = _make_ready_bundle(tmp_path)

    # NaN rejected with exit 2.
    nan_iaa = tmp_path / "nan_iaa.json"
    nan_iaa.write_text('{"overlap_docs": 10, "fleiss": {"category": {"fleiss_kappa": NaN}}}', encoding="utf-8")
    code_nan, rep_nan = _run_gate(gold, splits, nan_iaa)
    assert code_nan == 2
    assert "Non-finite JSON constant" in rep_nan["blockers"][0]

    # Omitted gold_sha256, invalid jaccard_threshold, and empty train split blocked.
    splits_obj = json.loads(splits.read_text(encoding="utf-8"))
    splits_obj.pop("gold_sha256")
    splits_obj["jaccard_threshold"] = 1.5
    splits_obj["splits"]["train"] = []
    _write_json(splits, splits_obj)
    code_sp, rep_sp = _run_gate(gold, splits, iaa)
    assert code_sp == 1
    joined_sp = " | ".join(rep_sp["blockers"])
    assert "missing 'gold_sha256'" in joined_sp
    assert "jaccard_threshold" in joined_sp
    assert "split 'train' is empty" in joined_sp

    # Restore valid splits, test case-insensitive sentiment + UTF-8 BOM + out-of-range kappa.
    ok_dir = tmp_path / "ok_bundle"
    ok_dir.mkdir()
    gold, splits, iaa = _make_ready_bundle(ok_dir)
    rows = [json.loads(ln) for ln in gold.read_text(encoding="utf-8").splitlines() if ln.strip()]
    rows[0]["sentiment"] = "positive"
    gold.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8-sig")
    splits_obj2 = json.loads(splits.read_text(encoding="utf-8"))
    splits_obj2["gold_sha256"] = _sha256(gold)
    splits.write_text(json.dumps(splits_obj2), encoding="utf-8-sig")
    iaa_obj2 = json.loads(iaa.read_text(encoding="utf-8"))
    iaa_obj2["pairwise"]["category"]["a__vs__b"]["cohens_kappa"] = 1.25
    iaa_obj2["fleiss"]["category"]["fleiss_kappa"] = -1.1
    iaa.write_text(json.dumps(iaa_obj2), encoding="utf-8-sig")

    code_k, rep_k = _run_gate(gold, splits, iaa)
    assert code_k == 1
    joined_k = " | ".join(rep_k["blockers"])
    assert "invalid sentiment" not in joined_k.lower()
    assert "outside [-1.0, 1.0]" in joined_k
    assert rep_k["stats"]["sentiment_counts"]["Positive"] == 1
