"""Zero-network fixture tests for scripts/paper_ml_baseline_runner.py."""
from __future__ import annotations

import hashlib
import http.server
import importlib.util
import io
import json
import math
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import types
from typing import Any

import pytest

from scripts import paper_ml_baseline_runner as runner
from src.hyh.adaptive_routing import CANONICAL_LABELS, energy_score, softmax_temperature

ROOT = Path(__file__).resolve().parents[2]
HARNESS_CLI = ROOT / "scripts" / "paper_ml_baseline_runner.py"
EXPERIMENTS_CLI = ROOT / "scripts" / "run_paper_experiments.py"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows),
        encoding="utf-8",
    )


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _run_py(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _strip_latency(path: Path) -> bytes:
    """Serialize JSONL canonically excluding wall-clock latency_ms for byte-identical checks."""
    cleaned: list[str] = []
    for row in _read_jsonl(path):
        row = dict(row)
        row.pop("latency_ms", None)
        cleaned.append(json.dumps(row, ensure_ascii=False, sort_keys=True))
    return ("\n".join(cleaned) + "\n").encode("utf-8")


def _build_bilingual_fixture(tmp_path: Path, *, include_train: bool = True) -> tuple[Path, Path, list[dict[str, Any]], dict[str, Any]]:
    """Build 84 bilingual synthetic records (12 per class: 6 train, 3 cal, 3 test)."""
    templates = {
        "Entertainment": (
            ("https://bilibili.com/video/BV{i}", "纪录片影评与电影音乐赏析 {i}", "深入剖析动漫电影叙事、长镜头摄影与交响乐配乐细节。"),
            ("https://letterboxd.com/film/{i}", "Documentary Film Podcast {i}", "Cinema critique discussing anime storytelling, jazz soundtracks, and indie games."),
        ),
        "Learning": (
            ("https://arxiv.org/abs/2612.{i:04d}", "机器学习算法与数学论文教程 {i}", "从零开始系统推导概率统计、线性代数、认知科学与Python练习题解。"),
            ("https://developer.mozilla.org/docs/{i}", "Machine Learning Research Paper {i}", "Tutorial and documentation explaining neuroscience, linguistics, and Python exercises."),
        ),
        "News": (
            ("https://reuters.com/world/{i}", "国际财经早报与通胀新闻通报 {i}", "央视与澎湃最新突发时政资讯，覆盖季度财报与宏观经济政策解读。"),
            ("https://bbc.com/news/{i}", "Breaking News Inflation Report {i}", "Correspondents cover global economic policy, quarterly earnings, and diplomatic news."),
        ),
        "Other": (
            ("https://plain-note-{i}.example.org/x", "午后散步观察笔记 {i}", "随手记录小区树木变化、天气云层和周末读书间隙的零星感想。"),
            ("https://plain-memo-{i}.example.org/x", "Quiet Afternoon Walk Note {i}", "Brief uncategorized observation about shadows on pavement and rainy clouds."),
        ),
        "Shopping": (
            ("https://taobao.com/item/{i}", "旗舰店促销优惠券开箱测评 {i}", "比较机械键盘价格、秒杀折扣、包邮物流与购物车下单选购指南。"),
            ("https://amazon.com/dp/{i}", "Ecommerce Unboxing Discount {i}", "Price comparison covering coupon deals, express shipping, and seasonal sale reviews."),
        ),
        "Social": (
            ("https://zhihu.com/question/{i}", "知乎热榜讨论与社区网友问答 {i}", "豆瓣论坛群聊与朋友圈分享日常体验，围绕热门话题展开长帖交流。"),
            ("https://reddit.com/r/topic/{i}", "Community Forum Discussion {i}", "Active thread where members reply, debate ideas, and exchange daily perspectives."),
        ),
        "Tools": (
            ("https://notion.so/page/{i}", "自动化工作流与PDF格式转换 {i}", "集合邮箱、网盘、日历、截图、翻译、压缩解压等日常效率小工具配置。"),
            ("https://obsidian.md/note/{i}", "Workflow Automation Utility {i}", "Setup covering PDF conversion, calendar alarms, mail filters, and quick translation."),
        ),
    }

    rows: list[dict[str, Any]] = []
    train_uids: list[str] = []
    cal_uids: list[str] = []
    test_uids: list[str] = []
    idx = 0
    for cat in CANONICAL_LABELS:
        zh_t, en_t = templates[cat]
        for j in range(12):
            uid = f"fx_{idx:04d}"
            idx += 1
            lang = "zh" if j % 2 == 0 else "en"
            url_t, title_t, text_t = zh_t if lang == "zh" else en_t
            url = url_t.format(i=idx)
            title = title_t.format(i=idx)
            text = text_t
            # Plant an explicit neutral miss (no rule keyword/domain) and an explicit conflict item.
            if cat == "Other" and j == 0:
                url = "https://neutral-blank.example.org/entry"
                title = "静物素描片段"
                text = "铅笔线条记录光影层次变化。"
            if cat == "Learning" and j == 10:
                url = "https://github.com/org/repo-video"
                title = "Tutorial and documentary film podcast notes"
                text = "Cross-category conflict combining machine learning tutorial with cinema podcast."
            rows.append(
                {
                    "doc_uid": uid,
                    "category": cat,
                    "lang": lang,
                    "extraction_status": "ok" if j % 4 != 0 else "truncated",
                    "url": url,
                    "title": title,
                    "text": text,
                }
            )
            if j < 6:
                train_uids.append(uid)
            elif j < 9:
                cal_uids.append(uid)
            else:
                test_uids.append(uid)

    gold_path = tmp_path / "gold.jsonl"
    _write_jsonl(gold_path, rows)
    splits_dict: dict[str, list[str]] = {"cal": cal_uids, "test": test_uids}
    if include_train:
        splits_dict["train"] = train_uids
    else:
        # Remove unused train docs? Keep them in gold.jsonl, splits only lists cal/test.
        pass

    splits_obj: dict[str, Any] = {
        "gold_sha256": _sha256(gold_path),
        "leakage_audit": {"all_checks_passed": True},
        "leakage_certificate": {"passed": True},
        "splits": splits_dict,
    }
    splits_path = tmp_path / "splits.json"
    splits_path.write_text(json.dumps(splits_obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return gold_path, splits_path, rows, splits_obj


def test_baseline_runner_feeds_run_paper_experiments_and_propagates_temperature(tmp_path: Path) -> None:
    gold_path, splits_path, _rows, splits_obj = _build_bilingual_fixture(tmp_path)
    pred_dir = tmp_path / "preds"

    proc = _run_py(
        str(HARNESS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--out-dir",
        str(pred_dir),
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    prov = json.loads((pred_dir / "harness_provenance.json").read_text(encoding="utf-8"))
    assert prov["data_regime"] == "FROZEN_EVAL"
    assert prov["smoke_only"] is False
    assert prov["train_split_used"] == "train"
    assert prov["fallback_trained_on_cal"] is False
    assert prov["test_overlap_checked"] is True
    assert prov["inputs_sha256"][str(gold_path)] == _sha256(gold_path)
    assert prov["inputs_sha256"][str(splits_path)] == _sha256(splits_path)
    assert set(prov["models"].keys()) == {"tier0_rules", "tier1_mnb_chargram"}
    assert prov["models"]["tier0_rules"]["output_file"] == "tier0.jsonl"
    assert prov["models"]["tier0_rules"]["output_sha256"] == _sha256(pred_dir / "tier0.jsonl")
    assert prov["models"]["tier1_mnb_chargram"]["output_file"] == "tier1_mnb_chargram.jsonl"
    assert prov["models"]["tier1_mnb_chargram"]["output_sha256"] == _sha256(pred_dir / "tier1_mnb_chargram.jsonl")
    assert prov["models"]["tier1_mnb_chargram"]["mnb_score_semantics"] == "centered_log_joint"
    assert prov["models"]["tier1_mnb_chargram"]["energy_gating_note"]

    expected_eval_uids = sorted(set(splits_obj["splits"]["cal"]) | set(splits_obj["splits"]["test"]))

    t0_rows = _read_jsonl(pred_dir / "tier0.jsonl")
    assert [r["doc_uid"] for r in t0_rows] == expected_eval_uids
    assert all(r["probs"] is None and r["logits"] is None for r in t0_rows)
    assert all(isinstance(r["rule_hit"], bool) and isinstance(r["latency_ms"], (int, float)) and r["latency_ms"] >= 0.0 for r in t0_rows)
    assert all(r["pred"] in CANONICAL_LABELS for r in t0_rows)
    assert any(r["rule_hit"] for r in t0_rows)
    assert any(not r["rule_hit"] and r["pred"] == "Other" for r in t0_rows)
    assert any(r["tier0_signal"]["conflict"] is True for r in t0_rows)

    mnb_rows = _read_jsonl(pred_dir / "tier1_mnb_chargram.jsonl")
    assert [r["doc_uid"] for r in mnb_rows] == expected_eval_uids
    for r in mnb_rows:
        lg = r["logits"]
        assert isinstance(lg, list) and len(lg) == len(CANONICAL_LABELS)
        assert all(isinstance(x, float) and math.isfinite(x) for x in lg)
        best_idx = max(range(len(lg)), key=lambda i: (lg[i], -i))
        assert r["pred"] == CANONICAL_LABELS[best_idx]
        assert r["probs"] is None
        assert r["latency_ms"] >= 0.0

    # Feed raw runner output directly into scripts/run_paper_experiments.py --predictions-dir.
    exp_out = tmp_path / "exp_out"
    exp_proc = _run_py(
        str(EXPERIMENTS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--predictions-dir",
        str(pred_dir),
        "--seed",
        "42",
        "--n-resamples",
        "100",
        "--no-figures",
        "--out-dir",
        str(exp_out),
    )
    assert exp_proc.returncode == 0, f"STDOUT:\n{exp_proc.stdout}\nSTDERR:\n{exp_proc.stderr}"

    exp_prov = json.loads((exp_out / "provenance.json").read_text(encoding="utf-8"))
    assert exp_prov["data_regime"] == "FROZEN_EVAL"
    assert exp_prov["smoke_only"] is False
    assert exp_prov["baseline_model"] == "tier0"
    assert exp_prov["primary_calibration_model"] == "tier1_mnb_chargram"

    exp_results = json.loads((exp_out / "results.json").read_text(encoding="utf-8"))
    t_fitted = exp_results["classification"]["details"]["tier1_mnb_chargram"]["temperature_t"]
    assert isinstance(t_fitted, float) and math.isfinite(t_fitted) and t_fitted > 0.0
    assert "calibrators" in exp_results
    assert "risk_control" in exp_results

    # Also verify temperature_t1_used propagation through routing bundle (tier0 + tier1 + tier2).
    routing_pred_dir = tmp_path / "routing_preds"
    routing_pred_dir.mkdir(parents=True)
    shutil.copy2(pred_dir / "tier0.jsonl", routing_pred_dir / "tier0.jsonl")
    shutil.copy2(pred_dir / "tier1_mnb_chargram.jsonl", routing_pred_dir / "tier1.jsonl")
    t2_rows = [{"doc_uid": u, "pred": CANONICAL_LABELS[i % len(CANONICAL_LABELS)]} for i, u in enumerate(expected_eval_uids)]
    _write_jsonl(routing_pred_dir / "tier2.jsonl", t2_rows)

    rt_out = tmp_path / "rt_out"
    rt_proc = _run_py(
        str(EXPERIMENTS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--predictions-dir",
        str(routing_pred_dir),
        "--seed",
        "42",
        "--n-resamples",
        "100",
        "--no-figures",
        "--out-dir",
        str(rt_out),
    )
    assert rt_proc.returncode == 0, f"STDOUT:\n{rt_proc.stdout}\nSTDERR:\n{rt_proc.stderr}"
    rt_prov = json.loads((rt_out / "provenance.json").read_text(encoding="utf-8"))
    rt_res = json.loads((rt_out / "results.json").read_text(encoding="utf-8"))
    expected_t1 = rt_res["classification"]["details"]["tier1"]["temperature_t"]
    assert rt_prov["temperature_t1_used"] == pytest.approx(expected_t1, rel=1e-9, abs=1e-12)
    assert rt_res["routing"]["details"]["temperature_t1_used"] == pytest.approx(expected_t1, rel=1e-9, abs=1e-12)
    assert rt_res["routing"]["details"]["tier0_priors_source"] == "cal_split"


def test_zero_test_leakage_byte_identical_when_test_labels_modified(tmp_path: Path) -> None:
    gold_a, splits_a, rows, splits_obj = _build_bilingual_fixture(tmp_path / "run_a")
    out_a = tmp_path / "out_a"
    proc_a = _run_py(str(HARNESS_CLI), "--gold", str(gold_a), "--splits", str(splits_a), "--out-dir", str(out_a))
    assert proc_a.returncode == 0, proc_a.stderr

    # Flip EVERY test label to a different canonical category.
    test_set = set(splits_obj["splits"]["test"])
    flipped_rows = []
    for r in rows:
        nr = dict(r)
        if nr["doc_uid"] in test_set:
            ci = CANONICAL_LABELS.index(nr["category"])
            nr["category"] = CANONICAL_LABELS[(ci + 3) % len(CANONICAL_LABELS)]
        flipped_rows.append(nr)

    dir_b = tmp_path / "run_b"
    dir_b.mkdir()
    gold_b = dir_b / "gold.jsonl"
    _write_jsonl(gold_b, flipped_rows)
    splits_b_obj = json.loads(json.dumps(splits_obj))
    splits_b_obj["gold_sha256"] = _sha256(gold_b)
    splits_b = dir_b / "splits.json"
    splits_b.write_text(json.dumps(splits_b_obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    out_b = tmp_path / "out_b"
    proc_b = _run_py(str(HARNESS_CLI), "--gold", str(gold_b), "--splits", str(splits_b), "--out-dir", str(out_b))
    assert proc_b.returncode == 0, proc_b.stderr

    assert _strip_latency(out_a / "tier0.jsonl") == _strip_latency(out_b / "tier0.jsonl")
    assert _strip_latency(out_a / "tier1_mnb_chargram.jsonl") == _strip_latency(out_b / "tier1_mnb_chargram.jsonl")


def test_cal_only_fallback_sets_warning_and_stays_test_leak_free(tmp_path: Path) -> None:
    gold_path, splits_path, rows, splits_obj = _build_bilingual_fixture(tmp_path / "cal_only", include_train=False)
    out_a = tmp_path / "out_a"
    proc = _run_py(str(HARNESS_CLI), "--gold", str(gold_path), "--splits", str(splits_path), "--out-dir", str(out_a))
    assert proc.returncode == 0, proc.stderr

    prov = json.loads((out_a / "harness_provenance.json").read_text(encoding="utf-8"))
    assert prov["train_split_used"] == "cal"
    assert prov["fallback_trained_on_cal"] is True
    assert any("cal" in w.lower() for w in prov["warnings"])

    # Flip test labels and verify still byte-identical (excluding wall-clock latency_ms).
    test_set = set(splits_obj["splits"]["test"])
    flipped = []
    for r in rows:
        nr = dict(r)
        if nr["doc_uid"] in test_set:
            nr["category"] = CANONICAL_LABELS[(CANONICAL_LABELS.index(nr["category"]) + 2) % len(CANONICAL_LABELS)]
        flipped.append(nr)
    gold_b = tmp_path / "cal_only_b" / "gold.jsonl"
    _write_jsonl(gold_b, flipped)
    sp_b = json.loads(json.dumps(splits_obj))
    sp_b["gold_sha256"] = _sha256(gold_b)
    splits_b = tmp_path / "cal_only_b" / "splits.json"
    splits_b.write_text(json.dumps(sp_b, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    out_b = tmp_path / "out_b"
    proc_b = _run_py(str(HARNESS_CLI), "--gold", str(gold_b), "--splits", str(splits_b), "--out-dir", str(out_b))
    assert proc_b.returncode == 0, proc_b.stderr
    assert _strip_latency(out_a / "tier1_mnb_chargram.jsonl") == _strip_latency(out_b / "tier1_mnb_chargram.jsonl")


def test_fail_closed_leakage_gates_and_gold_sha_mismatch(tmp_path: Path) -> None:
    gold_path, _splits_path, _rows, splits_obj = _build_bilingual_fixture(tmp_path)

    # 1. Failed leakage_audit
    bad_audit = json.loads(json.dumps(splits_obj))
    bad_audit["leakage_audit"]["all_checks_passed"] = False
    p_audit = tmp_path / "splits_bad_audit.json"
    p_audit.write_text(json.dumps(bad_audit), encoding="utf-8")
    r1 = _run_py(str(HARNESS_CLI), "--gold", str(gold_path), "--splits", str(p_audit), "--out-dir", str(tmp_path / "o1"))
    assert r1.returncode == 2
    assert "leakage_audit" in r1.stderr

    # 2. Failed leakage_certificate
    bad_cert = json.loads(json.dumps(splits_obj))
    bad_cert["leakage_certificate"]["passed"] = False
    p_cert = tmp_path / "splits_bad_cert.json"
    p_cert.write_text(json.dumps(bad_cert), encoding="utf-8")
    r2 = _run_py(str(HARNESS_CLI), "--gold", str(gold_path), "--splits", str(p_cert), "--out-dir", str(tmp_path / "o2"))
    assert r2.returncode == 2
    assert "leakage_certificate" in r2.stderr

    # 3. gold_sha256 mismatch
    bad_sha = json.loads(json.dumps(splits_obj))
    bad_sha["gold_sha256"] = "0" * 64
    p_sha = tmp_path / "splits_bad_sha.json"
    p_sha.write_text(json.dumps(bad_sha), encoding="utf-8")
    r3 = _run_py(str(HARNESS_CLI), "--gold", str(gold_path), "--splits", str(p_sha), "--out-dir", str(tmp_path / "o3"))
    assert r3.returncode == 2
    assert "gold_sha256 mismatch" in r3.stderr

    # 4. Both leakage_audit and leakage_certificate absent -> fail closed
    no_cert = json.loads(json.dumps(splits_obj))
    no_cert.pop("leakage_audit", None)
    no_cert.pop("leakage_certificate", None)
    p_nocert = tmp_path / "splits_no_cert.json"
    p_nocert.write_text(json.dumps(no_cert), encoding="utf-8")
    r4 = _run_py(str(HARNESS_CLI), "--gold", str(gold_path), "--splits", str(p_nocert), "--out-dir", str(tmp_path / "o4"))
    assert r4.returncode == 2
    assert "leakage certificate" in r4.stderr.lower()

    # 5. Non-dict leakage_audit with absent leakage_certificate -> fail closed
    corrupt_cert = json.loads(json.dumps(splits_obj))
    corrupt_cert["leakage_audit"] = "passed"
    corrupt_cert.pop("leakage_certificate", None)
    p_corrupt = tmp_path / "splits_corrupt_cert.json"
    p_corrupt.write_text(json.dumps(corrupt_cert), encoding="utf-8")
    r5 = _run_py(str(HARNESS_CLI), "--gold", str(gold_path), "--splits", str(p_corrupt), "--out-dir", str(tmp_path / "o5"))
    assert r5.returncode == 2
    assert "leakage_audit" in r5.stderr

    # 6. Missing / empty / non-string gold_sha256 -> fail closed
    for label, val in (("missing", ...), ("empty", "   "), ("non_str", 12345)):
        bad_gsha = json.loads(json.dumps(splits_obj))
        if val is ...:
            bad_gsha.pop("gold_sha256", None)
        else:
            bad_gsha["gold_sha256"] = val
        p_gsha = tmp_path / f"splits_gsha_{label}.json"
        p_gsha.write_text(json.dumps(bad_gsha), encoding="utf-8")
        rg = _run_py(str(HARNESS_CLI), "--gold", str(gold_path), "--splits", str(p_gsha), "--out-dir", str(tmp_path / f"og_{label}"))
        assert rg.returncode == 2
        assert "gold_sha256" in rg.stderr

    # 7. Valid leakage_certificate alone (no leakage_audit) passes
    cert_only = json.loads(json.dumps(splits_obj))
    cert_only.pop("leakage_audit", None)
    p_cert_only = tmp_path / "splits_cert_only.json"
    p_cert_only.write_text(json.dumps(cert_only), encoding="utf-8")
    r7 = _run_py(str(HARNESS_CLI), "--gold", str(gold_path), "--splits", str(p_cert_only), "--out-dir", str(tmp_path / "o7"))
    assert r7.returncode == 0, r7.stderr

    # 8. Valid leakage_audit alone (no leakage_certificate) passes
    audit_only = json.loads(json.dumps(splits_obj))
    audit_only.pop("leakage_certificate", None)
    p_audit_only = tmp_path / "splits_audit_only.json"
    p_audit_only.write_text(json.dumps(audit_only), encoding="utf-8")
    r8 = _run_py(str(HARNESS_CLI), "--gold", str(gold_path), "--splits", str(p_audit_only), "--out-dir", str(tmp_path / "o8"))
    assert r8.returncode == 0, r8.stderr

    # 9. Valid leakage_audit paired with corrupt non-dict leakage_certificate -> fail closed
    mixed_corrupt = json.loads(json.dumps(splits_obj))
    mixed_corrupt["leakage_certificate"] = "ok"
    p_mixed = tmp_path / "splits_mixed_corrupt.json"
    p_mixed.write_text(json.dumps(mixed_corrupt), encoding="utf-8")
    r9 = _run_py(str(HARNESS_CLI), "--gold", str(gold_path), "--splits", str(p_mixed), "--out-dir", str(tmp_path / "o9"))
    assert r9.returncode == 2
    assert "leakage_certificate" in r9.stderr


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://example.com:11434",
        "https://192.168.1.50:11434",
        "http://0.0.0.0:11434",
        "http://127.0.0.1.evil.com:11434",
        "http://localhost.evil.com:11434",
        "http://user:pass@127.0.0.1:11434",
        "ftp://127.0.0.1:11434",
        "http://127.0.0.1:11434?x=1",
    ],
)
def test_non_loopback_ollama_url_rejected(tmp_path: Path, bad_url: str) -> None:
    gold_path, splits_path, _rows, _sp = _build_bilingual_fixture(tmp_path)
    proc = _run_py(
        str(HARNESS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--ollama-url",
        bad_url,
        "--ollama-model",
        "llama3:8b",
        "--out-dir",
        str(tmp_path / "out_ol"),
    )
    assert proc.returncode == 2
    assert "ERROR" in proc.stderr


def test_loopback_ollama_hook_mocked_transport() -> None:
    assert runner.validate_loopback_ollama_url("http://127.0.0.1:11434") == "http://127.0.0.1:11434"
    assert runner.validate_loopback_ollama_url("http://localhost:11434/") == "http://localhost:11434"
    assert runner.validate_loopback_ollama_url("http://[::1]:11434") == "http://[::1]:11434"

    class _FakeResp(io.BytesIO):
        def __enter__(self) -> "_FakeResp":
            return self

        def __exit__(self, *_exc: Any) -> None:
            return None

    class _FakeOpener:
        def __init__(self) -> None:
            self.seen_urls: list[str] = []

        def open(self, req: Any, timeout: float = 0.0) -> _FakeResp:
            self.seen_urls.append(req.full_url)
            return _FakeResp(json.dumps({"response": "Learning"}).encode("utf-8"))

    fake = _FakeOpener()
    rows, meta = runner._run_tier2_ollama(
        "http://127.0.0.1:11434",
        "qwen2.5:3b",
        ["u1"],
        {"u1": "Machine learning paper notes"},
        timeout_sec=5.0,
        opener_factory=lambda: fake,
    )
    assert fake.seen_urls == ["http://127.0.0.1:11434/api/generate"]
    assert rows[0]["pred"] == "Learning"
    assert rows[0]["raw_response_matched"] is True
    assert meta["matched_rate"] == 1.0


def test_missing_onnxruntime_fails_with_exit_code_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gold_path, splits_path, _rows, _sp = _build_bilingual_fixture(tmp_path)
    fake_onnx_dir = tmp_path / "onnx_dir"
    fake_onnx_dir.mkdir()

    # Deterministic check even if onnxruntime is installed in another environment.
    real_find_spec = importlib.util.find_spec

    def _hide_ort(name: str, package: str | None = None) -> Any:
        if name == "onnxruntime":
            return None
        return real_find_spec(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", _hide_ort)
    rc = runner.main(
        [
            "--gold",
            str(gold_path),
            "--splits",
            str(splits_path),
            "--onnx-model-dir",
            str(fake_onnx_dir),
            "--out-dir",
            str(tmp_path / "out_onnx"),
        ]
    )
    assert rc == 2

    # Also verify CLI subprocess exit code directly when onnxruntime is absent.
    if real_find_spec("onnxruntime") is None:
        proc = _run_py(
            str(HARNESS_CLI),
            "--gold",
            str(gold_path),
            "--splits",
            str(splits_path),
            "--onnx-model-dir",
            str(fake_onnx_dir),
            "--out-dir",
            str(tmp_path / "out_onnx_cli"),
        )
        assert proc.returncode == 2
        assert "onnxruntime" in proc.stderr


def test_smoke_synthetic_flag_stamps_provenance(tmp_path: Path) -> None:
    out_dir = tmp_path / "smoke"
    proc = _run_py(str(HARNESS_CLI), "--smoke-synthetic", "--seed", "7", "--out-dir", str(out_dir))
    assert proc.returncode == 0, proc.stderr
    prov = json.loads((out_dir / "harness_provenance.json").read_text(encoding="utf-8"))
    assert prov["data_regime"] == "SYNTHETIC_SMOKE_ONLY"
    assert prov["smoke_only"] is True
    assert "SYNTHETIC_SMOKE_ONLY" in prov["banner"]
    assert prov["test_overlap_checked"] is True
    assert prov["train_split_used"] == "train"


def _serve_local_ollama(handler_cls: type[http.server.BaseHTTPRequestHandler]) -> tuple[http.server.ThreadingHTTPServer, int]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


@pytest.mark.parametrize("status_code", [301, 302, 303, 307, 308])
def test_ollama_blocks_all_http_redirects(status_code: int) -> None:
    seen_paths: list[str] = []

    class _RedirectHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            seen_paths.append(self.path)
            self.send_response(status_code)
            self.send_header("Location", "http://127.0.0.1:9999/redirected")
            self.end_headers()

        def log_message(self, _fmt: str, *_args: Any) -> None:
            return None

    server, port = _serve_local_ollama(_RedirectHandler)
    try:
        with pytest.raises(runner.HarnessError, match="redirect"):
            runner._run_tier2_ollama(
                f"http://127.0.0.1:{port}",
                "qwen2.5:3b",
                ["u1"],
                {"u1": "test doc"},
                timeout_sec=5.0,
            )
        assert seen_paths == ["/api/generate"]
    finally:
        server.shutdown()
        server.server_close()


def test_ollama_dns_pinning_preserves_host_and_rejects_non_loopback() -> None:
    seen_hosts: list[str | None] = []

    class _OkHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            seen_hosts.append(self.headers.get("Host"))
            payload = json.dumps({"response": "Learning"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, _fmt: str, *_args: Any) -> None:
            return None

    server, port = _serve_local_ollama(_OkHandler)
    try:
        rows, meta = runner._run_tier2_ollama(
            f"http://localhost:{port}",
            "qwen2.5:3b",
            ["u1"],
            {"u1": "deep learning paper"},
            timeout_sec=5.0,
            resolver=lambda host, p, type=None: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", p))],
        )
        assert rows[0]["pred"] == "Learning"
        assert meta["ollama_pinned_ip"] == "127.0.0.1"
        assert seen_hosts == [f"localhost:{port}"]

        # Reject hosts-file alias resolving to non-loopback IP, dual-homed mix, IPv4-mapped IPv6, scoped IP, or empty.
        bad_resolutions = [
            [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
            [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port)),
            ],
            [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::ffff:127.0.0.1", port, 0, 0))],
            [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("fe80::1%lo0", port, 0, 0))],
            [],
        ]
        for bad_infos in bad_resolutions:
            with pytest.raises(runner.HarnessError):
                runner._run_tier2_ollama(
                    f"http://localhost:{port}",
                    "qwen2.5:3b",
                    ["u1"],
                    {"u1": "deep learning paper"},
                    timeout_sec=5.0,
                    resolver=lambda host, p, type=None, _infos=bad_infos: _infos,
                )
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize(
    ("body", "expected_msg"),
    [
        (b'{"response": "' + (b"a" * (256 * 1024 + 32)) + b'"}', "exceeded"),
        (b'{"response": "Learning", "score": NaN}', "Non-standard JSON constant"),
        (b'{"response": "Learning", "score": Infinity}', "Non-standard JSON constant"),
        (b'["Learning"]', "JSON object"),
        (b"\xff\xfeinvalid-utf8", "Invalid UTF-8"),
    ],
    ids=["oversized_body", "json_nan", "json_infinity", "json_array", "invalid_utf8"],
)
def test_ollama_response_validation_caps_bytes_and_rejects_bad_payloads(body: bytes, expected_msg: str) -> None:
    class _BadBodyHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _fmt: str, *_args: Any) -> None:
            return None

    server, port = _serve_local_ollama(_BadBodyHandler)
    try:
        with pytest.raises(runner.HarnessError, match=expected_msg):
            runner._run_tier2_ollama(
                f"http://127.0.0.1:{port}",
                "qwen2.5:3b",
                ["u1"],
                {"u1": "test doc"},
                timeout_sec=5.0,
            )
    finally:
        server.shutdown()
        server.server_close()


def test_mnb_centered_log_joint_prevents_energy_inversion_and_guards_raw_mode() -> None:
    texts = [
        "机器学习 深度学习 概率统计 线性代数 tutorial paper research",
        "电影配乐 纪录片 长镜头 cinema documentary podcast soundtrack",
        "国际财经 宏观经济 财报 通胀 breaking news trade policy",
        "日常随笔 散步记录 观察片段 personal memo walk note",
        "优惠券 机械键盘 开箱 促销 coupon unboxing discount price",
        "社区问答 热榜讨论 论坛帖 forum thread debate community",
        "效率工具 格式转换 日历 自动化 workflow automation pdf calendar",
    ]
    labels = list(CANONICAL_LABELS)

    raw_model = runner.BilingualMultinomialNB(alpha=1.0, score_semantics="raw_log_joint").fit(texts, labels)
    centered_model = runner.BilingualMultinomialNB(alpha=1.0, score_semantics="centered_log_joint").fit(texts, labels)

    sample_long = "机器学习 深度学习 概率统计 线性代数 " * 12 + "tutorial paper research " * 8
    raw_long = raw_model.predict_logits(sample_long)
    raw_empty = raw_model.predict_logits("")
    ctr_long = centered_model.predict_logits(sample_long)
    ctr_empty = centered_model.predict_logits("")

    # Sanity-check shift invariance: softmax & argmax identical between raw and centered.
    assert softmax_temperature(ctr_long, 1.0) == pytest.approx(softmax_temperature(raw_long, 1.0), abs=1e-12)
    assert math.fsum(ctr_long) == pytest.approx(0.0, abs=1e-9)
    assert math.fsum(ctr_empty) == pytest.approx(0.0, abs=1e-9)

    # Raw log-joint exhibits the inversion bug (empty beats long under energy_score).
    assert energy_score(raw_empty, 1.0) > energy_score(raw_long, 1.0)
    # Centered log-joint eliminates the inversion across temperatures and respects Jensen floor T*log(K).
    for temp in (0.5, 1.0, 2.0):
        jensen_floor = temp * math.log(len(CANONICAL_LABELS))
        assert energy_score(ctr_empty, temp) == pytest.approx(jensen_floor, abs=1e-12)
        assert energy_score(ctr_long, temp) > energy_score(ctr_empty, temp)

    # Raw unnormalized and log_posterior MNB reject uncertainty_fn="energy".
    with pytest.raises(runner.HarnessError, match="energy"):
        runner.validate_mnb_uncertainty_method("energy", score_semantics="raw_log_joint")
    with pytest.raises(runner.HarnessError, match="energy"):
        runner.validate_mnb_uncertainty_method("energy", score_semantics="log_posterior")
    with pytest.raises(runner.HarnessError, match="energy"):
        runner._run_tier1_mnb(
            ["t0"],
            {"t0": "Learning"},
            ["t0"],
            {"t0": "machine learning"},
            alpha=1.0,
            train_split_used="train",
            score_semantics="raw_log_joint",
            uncertainty_fn="energy",
        )


def test_run_tier1_onnx_passes_none_default_id2label(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    onnx_dir = tmp_path / "onnx_fake"
    onnx_dir.mkdir()
    onnx_file = onnx_dir / "model.onnx"
    onnx_file.write_bytes(b"fake-onnx")

    real_find_spec = importlib.util.find_spec

    def _pretend_installed(name: str, package: str | None = None) -> Any:
        if name in ("onnxruntime", "numpy"):
            return object()
        return real_find_spec(name, package)

    captured: dict[str, Any] = {}

    class _FakeOnnxClassifier:
        def __init__(self, model_path: Path, *, default_id2label: Any = "UNSET", max_length: int = 128) -> None:
            captured["model_path"] = model_path
            captured["default_id2label"] = default_id2label
            captured["max_length"] = max_length
            raise RuntimeError("ONNX classifier requires a non-empty id2label mapping")

    fake_mod = types.ModuleType("src.hyh.local_inference")
    fake_mod.OnnxSequenceClassifier = _FakeOnnxClassifier  # type: ignore[attr-defined]
    monkeypatch.setattr(importlib.util, "find_spec", _pretend_installed)
    monkeypatch.setitem(sys.modules, "src.hyh.local_inference", fake_mod)

    with pytest.raises(runner.HarnessError, match="id2label"):
        runner._run_tier1_onnx(
            onnx_dir,
            ["u1"],
            {"u1": "sample text"},
            max_length=128,
            batch_size=8,
        )
    assert captured["default_id2label"] is None


def test_baseline_runner_to_experiments_direct_handoff_smoke_and_fail_closed(tmp_path: Path) -> None:
    """Zero-mock CLI integration across the baseline runner -> experiment runner filename seam."""
    gold_path, splits_path, rows, splits_obj = _build_bilingual_fixture(tmp_path)
    gold_by_uid = {r["doc_uid"]: r for r in rows}

    def _reject_nan(tok: str) -> None:
        raise AssertionError(f"Non-standard JSON constant emitted: {tok}")

    def _load_strict(path: Path) -> dict[str, Any]:
        return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_nan)

    class _LoopbackOllamaHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length)
            req_obj = json.loads(raw_body.decode("utf-8"))
            prompt = str(req_obj.get("prompt", "")).lower()
            if "machine learning" in prompt or "算法" in prompt or "arxiv" in prompt:
                label = "Learning"
            elif "film" in prompt or "纪录片" in prompt or "bilibili" in prompt:
                label = "Entertainment"
            elif "breaking news" in prompt or "财经" in prompt or "reuters" in prompt:
                label = "News"
            elif "unboxing" in prompt or "优惠券" in prompt or "taobao" in prompt:
                label = "Shopping"
            elif "forum" in prompt or "知乎" in prompt or "reddit" in prompt:
                label = "Social"
            elif "workflow" in prompt or "工作流" in prompt or "notion" in prompt:
                label = "Tools"
            else:
                label = "Other"
            payload = json.dumps({"response": label}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, _fmt: str, *_args: Any) -> None:
            return None

    server, port = _serve_local_ollama(_LoopbackOllamaHandler)
    try:
        # 1. Direct FROZEN_EVAL handoff (tier0.jsonl + tier1_mnb_chargram.jsonl + tier2_ollama.jsonl), NO renaming/copying.
        pred_dir = tmp_path / "direct_preds"
        h_proc = _run_py(
            str(HARNESS_CLI),
            "--gold",
            str(gold_path),
            "--splits",
            str(splits_path),
            "--ollama-url",
            f"http://127.0.0.1:{port}",
            "--ollama-model",
            "syn-loopback:test",
            "--out-dir",
            str(pred_dir),
        )
        assert h_proc.returncode == 0, f"STDOUT:\n{h_proc.stdout}\nSTDERR:\n{h_proc.stderr}"
        assert {p.name for p in pred_dir.glob("*.jsonl")} == {
            "tier0.jsonl",
            "tier1_mnb_chargram.jsonl",
            "tier2_ollama.jsonl",
        }

        exp_out = tmp_path / "direct_exp"
        e_proc = _run_py(
            str(EXPERIMENTS_CLI),
            "--gold",
            str(gold_path),
            "--splits",
            str(splits_path),
            "--predictions-dir",
            str(pred_dir),
            "--seed",
            "42",
            "--n-resamples",
            "100",
            "--no-figures",
            "--out-dir",
            str(exp_out),
        )
        assert e_proc.returncode == 0, f"STDOUT:\n{e_proc.stdout}\nSTDERR:\n{e_proc.stderr}"
        prov = _load_strict(exp_out / "provenance.json")
        res = _load_strict(exp_out / "results.json")
        assert prov["data_regime"] == "FROZEN_EVAL"
        assert prov["smoke_only"] is False
        assert res["data_regime"] == "FROZEN_EVAL"
        assert res["smoke_only"] is False
        expected_files = {
            "tier0": "tier0.jsonl",
            "tier1": "tier1_mnb_chargram.jsonl",
            "tier2": "tier2_ollama.jsonl",
        }
        assert prov["routing_source_files"] == expected_files
        assert res["routing"]["details"]["routing_source_files"] == expected_files
        assert res["routing"]["details"]["temperature_t1_source_model"] == "tier1_mnb_chargram"
        t_mnb = res["classification"]["details"]["tier1_mnb_chargram"]["temperature_t"]
        assert prov["temperature_t1_used"] == pytest.approx(t_mnb, rel=1e-9, abs=1e-12)
        assert res["routing"]["details"]["temperature_t1_used"] == pytest.approx(t_mnb, rel=1e-9, abs=1e-12)
        assert res["routing"]["details"]["tier0_priors_source"] == "cal_split"
        for inp in (
            pred_dir / "tier0.jsonl",
            pred_dir / "tier1_mnb_chargram.jsonl",
            pred_dir / "tier2_ollama.jsonl",
            pred_dir / "harness_provenance.json",
        ):
            assert prov["inputs_sha256"][str(inp)] == _sha256(inp)

        # 2. Smoke provenance propagation: runner --smoke-synthetic -> run_paper_experiments stamps SYNTHETIC_SMOKE_ONLY.
        smoke_pred_dir = tmp_path / "smoke_preds"
        sh_proc = _run_py(
            str(HARNESS_CLI),
            "--gold",
            str(gold_path),
            "--splits",
            str(splits_path),
            "--smoke-synthetic",
            "--ollama-url",
            f"http://127.0.0.1:{port}",
            "--ollama-model",
            "syn-loopback:test",
            "--out-dir",
            str(smoke_pred_dir),
        )
        assert sh_proc.returncode == 0, f"STDOUT:\n{sh_proc.stdout}\nSTDERR:\n{sh_proc.stderr}"
        smoke_exp_out = tmp_path / "smoke_exp"
        se_proc = _run_py(
            str(EXPERIMENTS_CLI),
            "--gold",
            str(gold_path),
            "--splits",
            str(splits_path),
            "--predictions-dir",
            str(smoke_pred_dir),
            "--seed",
            "42",
            "--n-resamples",
            "100",
            "--no-figures",
            "--out-dir",
            str(smoke_exp_out),
        )
        assert se_proc.returncode == 0, f"STDOUT:\n{se_proc.stdout}\nSTDERR:\n{se_proc.stderr}"
        s_prov = _load_strict(smoke_exp_out / "provenance.json")
        s_res = _load_strict(smoke_exp_out / "results.json")
        assert s_prov["data_regime"] == "SYNTHETIC_SMOKE_ONLY"
        assert s_prov["smoke_only"] is True
        assert s_res["data_regime"] == "SYNTHETIC_SMOKE_ONLY"
        assert s_res["smoke_only"] is True
        assert "SYNTHETIC_SMOKE_ONLY" in s_res["warning"]
        assert s_prov["routing_source_files"] == expected_files
        for tbl in (smoke_exp_out / "tables").glob("*.csv"):
            assert "SYNTHETIC_SMOKE_ONLY" in tbl.read_text(encoding="utf-8")
        for tbl in (smoke_exp_out / "tables").glob("*.tex"):
            txt = tbl.read_text(encoding="utf-8")
            assert "SYNTHETIC_SMOKE_ONLY" in txt or r"SYNTHETIC\_SMOKE\_ONLY" in txt
    finally:
        server.shutdown()
        server.server_close()

    # 3. Multiple tier1 candidates (no tier2) remain allowed for classification/calibration only.
    eval_uids = sorted(set(splits_obj["splits"]["cal"]) | set(splits_obj["splits"]["test"]))
    t1_onnx_rows = []
    for idx, uid in enumerate(eval_uids):
        true_idx = CANONICAL_LABELS.index(gold_by_uid[uid]["category"])
        logits = [-0.8] * len(CANONICAL_LABELS)
        chosen = true_idx if idx % 3 != 0 else ((true_idx + 1) % len(CANONICAL_LABELS))
        logits[chosen] = 4.5
        t1_onnx_rows.append({"doc_uid": uid, "model": "tier1_onnx", "pred": CANONICAL_LABELS[chosen], "logits": logits})

    cls_only_dir = tmp_path / "cls_only_multi_t1"
    cls_only_dir.mkdir()
    shutil.copy2(pred_dir / "tier0.jsonl", cls_only_dir / "tier0.jsonl")
    shutil.copy2(pred_dir / "tier1_mnb_chargram.jsonl", cls_only_dir / "tier1_mnb_chargram.jsonl")
    _write_jsonl(cls_only_dir / "tier1_onnx.jsonl", t1_onnx_rows)

    cls_only_out = tmp_path / "cls_only_exp"
    co_proc = _run_py(
        str(EXPERIMENTS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--predictions-dir",
        str(cls_only_dir),
        "--seed",
        "42",
        "--n-resamples",
        "50",
        "--no-figures",
        "--out-dir",
        str(cls_only_out),
    )
    assert co_proc.returncode == 0, co_proc.stderr
    co_res = _load_strict(cls_only_out / "results.json")
    assert "routing" not in co_res
    assert {r["model"] for r in co_res["classification"]["summary"]} == {
        "tier0",
        "tier1_mnb_chargram",
        "tier1_onnx",
    }

    # Explicit --tier1-file without any matching tier2 fails closed.
    no_t2_exp = _run_py(
        str(EXPERIMENTS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--predictions-dir",
        str(cls_only_dir),
        "--tier1-file",
        "tier1_onnx.jsonl",
        "--no-figures",
        "--out-dir",
        str(tmp_path / "explicit_no_t2"),
    )
    assert no_t2_exp.returncode != 0
    assert "tier2" in no_t2_exp.stderr.lower()

    # 4. Ambiguous tier1 candidates alongside tier2 MUST fail closed listing all candidates.
    ambig_dir = tmp_path / "ambig_preds"
    shutil.copytree(pred_dir, ambig_dir)
    _write_jsonl(ambig_dir / "tier1_onnx.jsonl", t1_onnx_rows)

    ambig_t1_proc = _run_py(
        str(EXPERIMENTS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--predictions-dir",
        str(ambig_dir),
        "--no-figures",
        "--out-dir",
        str(tmp_path / "ambig_t1_out"),
    )
    assert ambig_t1_proc.returncode != 0
    assert "tier1_mnb_chargram.jsonl" in ambig_t1_proc.stderr
    assert "tier1_onnx.jsonl" in ambig_t1_proc.stderr
    assert "--tier1-file" in ambig_t1_proc.stderr

    # Explicit --tier1-file disambiguates and propagates tier1_onnx's fitted temperature T.
    disambig_t1_out = tmp_path / "disambig_t1_out"
    ok_t1_proc = _run_py(
        str(EXPERIMENTS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--predictions-dir",
        str(ambig_dir),
        "--tier1-file",
        "tier1_onnx.jsonl",
        "--seed",
        "42",
        "--n-resamples",
        "50",
        "--no-figures",
        "--out-dir",
        str(disambig_t1_out),
    )
    assert ok_t1_proc.returncode == 0, ok_t1_proc.stderr
    dt1_prov = _load_strict(disambig_t1_out / "provenance.json")
    dt1_res = _load_strict(disambig_t1_out / "results.json")
    assert dt1_prov["routing_source_files"] == {
        "tier0": "tier0.jsonl",
        "tier1": "tier1_onnx.jsonl",
        "tier2": "tier2_ollama.jsonl",
    }
    assert dt1_res["routing"]["details"]["temperature_t1_source_model"] == "tier1_onnx"
    t_onnx = dt1_res["classification"]["details"]["tier1_onnx"]["temperature_t"]
    assert dt1_prov["temperature_t1_used"] == pytest.approx(t_onnx, rel=1e-9, abs=1e-12)
    assert t_onnx != pytest.approx(t_mnb, rel=1e-6, abs=1e-6)

    # 5. Ambiguous tier2 candidates MUST fail closed listing all candidates; --tier2-file disambiguates.
    t2_alt_rows = [{"doc_uid": u, "pred": CANONICAL_LABELS[0]} for u in eval_uids]
    _write_jsonl(ambig_dir / "tier2_alt.jsonl", t2_alt_rows)

    ambig_t2_proc = _run_py(
        str(EXPERIMENTS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--predictions-dir",
        str(ambig_dir),
        "--tier1-file",
        "tier1_onnx.jsonl",
        "--no-figures",
        "--out-dir",
        str(tmp_path / "ambig_t2_out"),
    )
    assert ambig_t2_proc.returncode != 0
    assert "tier2_alt.jsonl" in ambig_t2_proc.stderr
    assert "tier2_ollama.jsonl" in ambig_t2_proc.stderr
    assert "--tier2-file" in ambig_t2_proc.stderr

    disambig_both_out = tmp_path / "disambig_both_out"
    ok_both_proc = _run_py(
        str(EXPERIMENTS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--predictions-dir",
        str(ambig_dir),
        "--tier1-file",
        "tier1_onnx.jsonl",
        "--tier2-file",
        "tier2_ollama.jsonl",
        "--seed",
        "42",
        "--n-resamples",
        "50",
        "--no-figures",
        "--out-dir",
        str(disambig_both_out),
    )
    assert ok_both_proc.returncode == 0, ok_both_proc.stderr
    db_prov = _load_strict(disambig_both_out / "provenance.json")
    assert db_prov["routing_source_files"] == {
        "tier0": "tier0.jsonl",
        "tier1": "tier1_onnx.jsonl",
        "tier2": "tier2_ollama.jsonl",
    }

    # 6. Ambiguous tier0 candidates alongside resolved tier1/tier2 MUST fail closed.
    ambig_t0_dir = tmp_path / "ambig_t0_preds"
    shutil.copytree(pred_dir, ambig_t0_dir)
    shutil.copy2(pred_dir / "tier0.jsonl", ambig_t0_dir / "tier0_alt.jsonl")
    ambig_t0_proc = _run_py(
        str(EXPERIMENTS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--predictions-dir",
        str(ambig_t0_dir),
        "--no-figures",
        "--out-dir",
        str(tmp_path / "ambig_t0_out"),
    )
    assert ambig_t0_proc.returncode != 0
    assert "tier0.jsonl" in ambig_t0_proc.stderr
    assert "tier0_alt.jsonl" in ambig_t0_proc.stderr

    # 7. Missing explicit --tier1-file and logits-less explicit --tier1-file both fail closed.
    missing_proc = _run_py(
        str(EXPERIMENTS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--predictions-dir",
        str(pred_dir),
        "--tier1-file",
        "does_not_exist.jsonl",
        "--no-figures",
        "--out-dir",
        str(tmp_path / "missing_t1_out"),
    )
    assert missing_proc.returncode != 0
    assert "does_not_exist.jsonl" in missing_proc.stderr

    nologits_proc = _run_py(
        str(EXPERIMENTS_CLI),
        "--gold",
        str(gold_path),
        "--splits",
        str(splits_path),
        "--predictions-dir",
        str(pred_dir),
        "--tier1-file",
        "tier0.jsonl",
        "--no-figures",
        "--out-dir",
        str(tmp_path / "nologits_t1_out"),
    )
    assert nologits_proc.returncode != 0
    assert "logits" in nologits_proc.stderr.lower()
