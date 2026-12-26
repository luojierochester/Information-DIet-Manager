"""Zero-network fixture tests for scripts/paper_ml_baseline_runner.py."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any

import pytest

from scripts import paper_ml_baseline_runner as runner
from src.hyh.adaptive_routing import CANONICAL_LABELS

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
