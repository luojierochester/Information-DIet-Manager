"""Synthetic regression tests for R18-3 hardening in markdown_builder and utils."""
from __future__ import annotations

import asyncio
from collections import deque
import csv
import importlib.util
import json
import logging
import os
from pathlib import Path
import sqlite3
import sys
import threading
import types
from types import SimpleNamespace
import uuid

import pandas as pd
import pytest


ALGORITHMS = Path(__file__).resolve().parents[1] / "src" / "algorithms"
UTILS = ALGORITHMS / "utils"


@pytest.fixture(autouse=True)
def _isolate_user_log_env(monkeypatch, tmp_path_factory):
    env_root = tmp_path_factory.mktemp("r18-utils-env")
    monkeypatch.setenv("LOCALAPPDATA", str(env_root / "local"))
    monkeypatch.setenv("HOME", str(env_root / "home"))
    monkeypatch.setenv("XDG_STATE_HOME", str(env_root / "state"))


def _load_mod(monkeypatch, name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def _stub(monkeypatch, name: str, **attrs):
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    monkeypatch.setitem(sys.modules, name, module)
    return module


@pytest.fixture
def md_module(monkeypatch):
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a, **_k: logging.getLogger("r18-md"))
    return _load_mod(monkeypatch, "_r18_markdown_builder", ALGORITHMS / "markdown_builder.py")


@pytest.fixture(params=["classifier", "sentiment"])
def collector_mod(request, monkeypatch):
    kind = request.param
    name = f"_r18_collector_{kind}"
    module = _load_mod(monkeypatch, name, UTILS / f"{kind}_data_collector.py")
    cls = getattr(module, f"{kind.title()}DataCollector")
    monkeypatch.setattr(cls, "_try_load_sbert", lambda self: None)
    monkeypatch.setattr(module, "setup_logger", lambda *_a, **_k: logging.getLogger(name))
    return SimpleNamespace(kind=kind, module=module, cls=cls)


# ---------------------------------------------------------------------------
# 1. markdown_builder.py
# ---------------------------------------------------------------------------
def test_markdown_builder_handles_none_nan_inf_bool_and_zero_records(md_module):
    gen = md_module.ReportMarkdownGenerator()
    report = SimpleNamespace(
        metadata=SimpleNamespace(
            start_date=pd.Timestamp("2026-01-01"),
            end_date=pd.Timestamp("2026-01-07"),
            time_span_days=7,
            total_records=0,
            valid_records=0,
            generated_at=pd.Timestamp("2026-01-08 10:00:00"),
        ),
        health_status=SimpleNamespace(
            level=SimpleNamespace(value="一般"),
            score=None,
            justification="ok",
        ),
        metrics=SimpleNamespace(
            dimension_weights={"多样性": float("nan")},
            diversity=SimpleNamespace(
                category_distribution={"学习": 2, "坏值": None, "布尔": True},
                category_count=1,
                category_diversity_score=None,
                category_entropy=float("nan"),
                content_diversity_score=float("inf"),
                avg_similarity=True,
                duplicate_ratio=False,
                cluster_count=True,
            ),
            sentiment_health=SimpleNamespace(
                sentiment_health_score=float("nan"),
                positive_ratio=None,
                neutral_ratio=float("inf"),
                negative_ratio=True,
                polarity_mean=None,
                polarity_std=float("nan"),
                extreme_emotion_count=0,
                emotion_distribution={},
            ),
            content_quality=SimpleNamespace(
                content_quality_score=None,
                weighted_quality_score=float("inf"),
                learning_ratio=None,
                news_ratio=float("nan"),
                tools_ratio=True,
                entertainment_ratio=0.0,
                social_ratio=0.0,
                shopping_ratio=0.0,
                other_ratio=0.0,
            ),
            time_allocation=SimpleNamespace(
                time_allocation_score=True,
                avg_session_duration=None,
                fragmentation_score=float("nan"),
                peak_hour_efficiency=None,
                low_efficiency_duration=float("inf"),
                late_night_entertainment_duration=False,
            ),
        ),
        risk_alerts=[],
        detailed_analysis=SimpleNamespace(
            category_analysis=SimpleNamespace(
                distribution_table={"学习": {}}
            ),
            sentiment_analysis=SimpleNamespace(
                top_positive_content=[{"title": "正向"}],
                top_negative_content=[{"title": "负向", "polarity": float("nan")}],
            ),
            time_pattern_analysis=SimpleNamespace(
                peak_hours=[20],
                weekday_vs_weekend={"weekday": {}, "weekend": {"avg_count": None}},
            ),
        ),
        recommendations=SimpleNamespace(
            urgent_recommendations=[],
            important_recommendations=[],
            normal_recommendations=[],
        ),
        trend_analysis=None,
    )

    text = gen.generate(report, detailed=True)
    lower = text.lower()
    assert "nan" not in lower
    assert "inf" not in lower
    assert "有效率 N/A" in text
    assert "类别多样性: N/A (香农熵: N/A)" in text
    assert "重复内容比例: 不可用" in text
    assert "平均极性: N/A (标准差: N/A)" in text
    assert "基础质量分: N/A/100" in text
    assert "加权质量分: N/A/100" in text
    assert "| 学习 | N/A | N/A | N/A |" in text
    assert "正向 (极性: N/A)" in text
    assert "负向 (极性: N/A)" in text
    assert "工作日平均: N/A 条/天" in text
    assert "周末平均: N/A 条/天" in text
    # Founding principle softened wording
    assert "低效浏览时长" not in text
    assert "高峰时段效率" not in text
    assert "时间分配合理性" not in text
    assert "高峰时段深度浏览比例" in text
    assert "短时快刷时长" in text


def test_markdown_builder_add_table_sanitizes_without_double_escaping(md_module):
    b = md_module.MarkdownBuilder()
    already_escaped = md_module.escape_markdown_text("<script>x</script>|a\nb")
    b.add_table(
        ["Col|1", "<b>Hdr</b>\r\n2"],
        [
            ["<script>alert(1)</script>\r\nfoo|bar", "val\\\\|raw"],
            [already_escaped, "plain"],
        ],
    )
    out = b.build()
    assert "<script>" not in out
    assert "<b>Hdr</b>" not in out
    assert "| Col\\|1 | &lt;b&gt;Hdr&lt;/b&gt; 2 |" in out
    assert "| &lt;script&gt;alert(1)&lt;/script&gt; foo\\|bar | val\\\\\\|raw |" in out
    # Already-escaped text must remain single-escaped (&lt; not &amp;lt;, \| not \\|)
    assert f"| {already_escaped} | plain |" in out
    assert "&amp;lt;" not in out


# ---------------------------------------------------------------------------
# 2. fetch_data.py
# ---------------------------------------------------------------------------
def test_fetch_data_windows_localappdata_priority(monkeypatch, tmp_path):
    from src.lsj.src.algorithms.utils import fetch_data

    custom_local = tmp_path / "CustomLocal"
    hist = custom_local / "Google" / "Chrome" / "User Data" / "Default" / "History"
    hist.parent.mkdir(parents=True)
    hist.write_bytes(b"placeholder")
    monkeypatch.setattr(fetch_data.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(custom_local))
    assert fetch_data.get_chrome_history_path() == str(hist)

    monkeypatch.setenv("LOCALAPPDATA", "   ")
    monkeypatch.setattr(
        fetch_data.os.path,
        "expanduser",
        lambda _p: str(tmp_path / "missing-fallback"),
    )
    assert fetch_data.get_chrome_history_path() is None


def test_fetch_data_wal_snapshot_and_process_guards(tmp_path):
    from src.lsj.src.algorithms.utils import fetch_data

    db_path = tmp_path / "History"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE urls (url TEXT, title TEXT, visit_count INTEGER, last_visit_time INTEGER)")
        conn.execute("INSERT INTO urls VALUES (?, ?, ?, ?)", ("https://example.com/wal", "WAL", 2, 13411785600000000))
        conn.execute("INSERT INTO urls VALUES (?, ?, ?, ?)", ("http://[::1", "BadURL", 1, 13411785600000000))
        conn.execute("INSERT INTO urls VALUES (?, ?, ?, ?)", ("https://example.com/old", "Overflow", 1, 2**63 - 1))
        conn.execute("INSERT INTO urls VALUES (?, ?, ?, ?)", ("https://example.com/winerr", "PreEpoch", 1, 1))
        conn.commit()
        assert (tmp_path / "History-wal").exists()
        raw = fetch_data.safe_extract_history(str(db_path))
    finally:
        conn.close()

    assert raw is not None and len(raw) == 4
    processed = fetch_data.process_history(raw)
    assert processed is not None
    assert processed.loc[processed["title"] == "WAL", "domain"].iloc[0] == "example.com"
    assert processed.loc[processed["title"] == "BadURL", "domain"].iloc[0] == ""
    assert pd.isna(processed.loc[processed["title"] == "Overflow", "visit_time"].iloc[0])
    assert pd.isna(processed.loc[processed["title"] == "Overflow", "ts"].iloc[0])

    # CSV formula neutralization & utf-8-sig BOM
    csv_df = pd.DataFrame({
        "url": ["=HYPERLINK('http://evil','x')", "https://ok.example"],
        "title": ["   +SUM(1,2)", "Normal"],
        "ts": [1700000000000, float("nan")],
    })
    csv_file = Path(fetch_data.save_as_csv(csv_df, str(tmp_path / "csv_out")))
    raw_bytes = csv_file.read_bytes()
    assert raw_bytes.startswith(b"\xef\xbb\xbf")
    with csv_file.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["url"].startswith("'=HYPERLINK")
    assert rows[0]["title"].startswith("'   +SUM")
    assert rows[1]["ts"] == ""

    # JSONL skips null/non-finite ts and uses allow_nan=False
    jsonl_df = pd.DataFrame({
        "url": ["https://ok.example", "https://nan.example", "https://bool.example"],
        "title": ["OK", "NaN", "Bool"],
        "ts": [1700000000000, float("nan"), True],
    })
    jsonl_file = Path(fetch_data.save_as_jsonl(jsonl_df, str(tmp_path / "jsonl_out")))
    lines = jsonl_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0], parse_constant=lambda c: pytest.fail(c))["url"] == "https://ok.example"
    assert len(fetch_data.to_ingest_items(jsonl_df)) == 1


def test_fetch_data_filter_by_date_range_edge_cases():
    from src.lsj.src.algorithms.utils import fetch_data

    df_aware = pd.DataFrame({
        "visit_time": pd.to_datetime([
            "2026-01-05 00:00:10+00:00",
            "2026-01-05 00:00:45+00:00",
            "2026-01-05 15:00:00+00:00",
        ]),
        "id": [1, 2, 3],
    })
    for bad_days in (True, False, 0, -3, float("nan"), float("inf"), 1e12):
        with pytest.raises(ValueError):
            fetch_data.filter_by_date_range(df_aware, days=bad_days)
    with pytest.raises(ValueError):
        fetch_data.filter_by_date_range(df_aware, start_date="not-a-date")
    with pytest.raises(ValueError):
        fetch_data.filter_by_date_range(df_aware, end_date="not-a-date")

    # Reversed range returns empty frame, never unfiltered rows
    assert fetch_data.filter_by_date_range(df_aware, start_date="2026-01-06", end_date="2026-01-04").empty
    # Non-zero seconds in end_date must NOT expand to end of day
    narrow = fetch_data.filter_by_date_range(
        df_aware,
        start_date="2026-01-05 00:00:00",
        end_date="2026-01-05 00:00:30",
    )
    assert narrow["id"].tolist() == [1]
    # Midnight end_date expands to cover afternoon on that day (even when min_time is afternoon)
    afternoon_only = df_aware[df_aware["id"] == 3].copy()
    assert fetch_data.filter_by_date_range(afternoon_only, end_date="2026-01-05")["id"].tolist() == [3]

    # Tz-naive DF with tz-aware bounds
    df_naive = pd.DataFrame({
        "visit_time": pd.to_datetime(["2026-01-05 12:00:00", "2026-01-06 12:00:00"]),
        "id": [1, 2],
    })
    res = fetch_data.filter_by_date_range(
        df_naive,
        start_date="2026-01-05T00:00:00Z",
        end_date="2026-01-05T23:59:59Z",
    )
    assert res["id"].tolist() == [1]


# ---------------------------------------------------------------------------
# 3. hf_cache.py
# ---------------------------------------------------------------------------
def test_hf_cache_treats_empty_and_whitespace_env_as_unset(monkeypatch, tmp_path):
    helper = _load_mod(monkeypatch, "_r18_hf_cache", UTILS / "hf_cache.py")
    home = tmp_path / "home"
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    for key in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "HF_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(key, "   " if key != "HF_HOME" else "")
    assert helper.resolve_hub_cache() == home / ".cache" / "huggingface" / "hub"


# ---------------------------------------------------------------------------
# 4. classifier_data_collector.py & sentiment_data_collector.py
# ---------------------------------------------------------------------------
def test_sentiment_cli_forwards_all_twelve_flags(monkeypatch, tmp_path):
    mod = _load_mod(monkeypatch, "_r18_sent_cli", UTILS / "sentiment_data_collector.py")
    captured = {}

    class FakeCollector:
        def __init__(self, runtime_cfg, model_configs):
            captured["cfg"] = runtime_cfg
            captured["models"] = model_configs

        async def collect(self):
            return None

    monkeypatch.setattr(mod, "SentimentDataCollector", FakeCollector)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "sentiment_data_collector.py",
            "--output", str(tmp_path / "out.csv"),
            "--target_count", "10",
            "--scenes", "S1,S2",
            "--scene_distribution", "0.2,0.8",
            "--personas", "P1,P2",
            "--persona_distribution", "0.3,0.7",
            "--intensity_levels", "L1,L2",
            "--intensity_distribution", "0.4,0.6",
            "--event_types", "E1,E2",
            "--event_distribution", "0.1,0.9",
            "--tone_styles", "T1,T2",
            "--tone_distribution", "0.5,0.5",
            "--enable_contrast_pairs",
            "--contrast_pair_ratio", "0.6",
        ],
    )
    asyncio.run(mod.async_main())
    cfg = captured["cfg"]
    assert cfg.scenes == ["S1", "S2"]
    assert cfg.scene_distribution == pytest.approx([0.2, 0.8])
    assert cfg.personas == ["P1", "P2"]
    assert cfg.persona_distribution == pytest.approx([0.3, 0.7])
    assert cfg.intensity_levels == ["L1", "L2"]
    assert cfg.intensity_distribution == pytest.approx([0.4, 0.6])
    assert cfg.event_types == ["E1", "E2"]
    assert cfg.event_distribution == pytest.approx([0.1, 0.9])
    assert cfg.tone_styles == ["T1", "T2"]
    assert cfg.tone_distribution == pytest.approx([0.5, 0.5])
    assert cfg.enable_contrast_pairs is True
    assert cfg.contrast_pair_ratio == 0.6


def test_classifier_english_titles_and_custom_category_prompt(monkeypatch, tmp_path):
    mod = _load_mod(monkeypatch, "_r18_cls_en", UTILS / "classifier_data_collector.py")
    monkeypatch.setattr(mod.ClassifierDataCollector, "_try_load_sbert", lambda self: None)
    monkeypatch.setattr(mod, "setup_logger", lambda *_a, **_k: logging.getLogger("r18-cls-en"))
    cfg = mod.RuntimeConfig(
        output=str(tmp_path / "out.json"),
        target_count=4,
        categories=["Learning", "Social", "Other", "CustomCat"],
        distribution=[0.25, 0.25, 0.25, 0.25],
    )
    col = mod.ClassifierDataCollector(cfg, [mod.ModelConfig(name="m", provider="openai")])
    assert col.quality_filter("Coursera - Machine Learning Week 3", "Learning") is True
    assert col.quality_filter("Discord - Community Chat", "Social") is True
    assert col.quality_filter("Sign in - Account Settings", "Other") is True
    prompt = json.loads(col._build_prompt({
        "label": "CustomCat",
        "domain": "资讯门户",
        "page_type": "首页",
        "language_style": "简洁标题",
        "brand_presence": "含品牌名",
        "title_length": "短标题",
        "language_mix": "中文",
    }))
    assert prompt["few_shot"][0]["label"] == "CustomCat"


def test_collector_parse_model_configs_redacts_json_error_preview(collector_mod):
    secret = "SYNTHETIC_SECRET_API_KEY_XYZ"
    args = SimpleNamespace(model_config=f'{{"api_key": "{secret}", broken')
    with pytest.raises(ValueError) as raised:
        collector_mod.module.parse_model_configs(args)
    msg = str(raised.value)
    assert secret not in msg
    assert "第" in msg and "行" in msg and "列" in msg


def test_collector_datastore_bak_fsync_cleanup_created_at_and_csv_formula(collector_mod, monkeypatch, tmp_path):
    mod = collector_mod.module
    text_field = "input" if collector_mod.kind == "classifier" else "text"
    label = "News" if collector_mod.kind == "classifier" else "平静"
    out = tmp_path / "nested" / "records.csv"
    store = mod.DataStore(str(out), logging.getLogger("r18-store"))

    # _write_csv creates parent dir, neutralizes formula prefixes, and calls fsync
    fsync_calls = []
    real_fsync = os.fsync
    monkeypatch.setattr(mod.os, "fsync", lambda fd: (fsync_calls.append(fd), real_fsync(fd))[1])
    rec = mod.Record(entry_id="e1", label=label, created_at=100.0, **{text_field: "=CMD|calc"})
    store.rewrite_all([rec])
    assert out.exists() and len(fsync_calls) == 1
    with out.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows[0][text_field].startswith("'=CMD")

    # Second rewrite_all writes .bak copy of previous contents
    prev_bytes = out.read_bytes()
    rec2 = mod.Record(entry_id="e2", label=label, created_at=200.0, **{text_field: "normal title"})
    store.rewrite_all([rec2])
    bak = tmp_path / "nested" / "records.csv.bak"
    assert bak.read_bytes() == prev_bytes

    # Failed AtomicFileIO and _write_csv clean up temp files
    def boom(_src, _dst):
        raise OSError("replace failed")

    monkeypatch.setattr(mod.os, "replace", boom)
    with pytest.raises(OSError):
        mod.AtomicFileIO.atomic_write_text(str(tmp_path / "atomic" / "f.txt"), "hello")
    assert list((tmp_path / "atomic").iterdir()) == []
    with pytest.raises(OSError):
        store._write_csv([rec2])
    remaining = {p.name for p in out.parent.iterdir()}
    assert remaining == {"records.csv", "records.csv.bak"}

    # created_at validation rejects bool/nan/inf/non-numeric
    json_out = tmp_path / "bad_ts.json"
    json_out.write_text(
        json.dumps([
            {"entry_id": "ok1", text_field: "valid one", "label": label, "created_at": 123.0},
            {"entry_id": "ok2", text_field: "missing ts", "label": label},
            {"entry_id": "b1", text_field: "bool ts", "label": label, "created_at": True},
            {"entry_id": "b2", text_field: "nan ts", "label": label, "created_at": "NaN"},
            {"entry_id": "b3", text_field: "inf ts", "label": label, "created_at": "Infinity"},
            {"entry_id": "b4", text_field: "str ts", "label": label, "created_at": "oops"},
        ]),
        encoding="utf-8",
    )
    loaded, stats = mod.DataStore(str(json_out), logging.getLogger("r18-store")).load_existing_records()
    assert [r.entry_id for r in loaded] == ["ok1", "ok2"]
    assert stats["invalid"] == 4


def test_collector_clients_auth_choices_base_url_and_pool_hardening(collector_mod, monkeypatch):
    mod = collector_mod.module
    posts = []
    responses = []

    class FakeHTTP:
        def __init__(self, **_kwargs):
            pass

        async def post(self, url, headers=None, json=None):
            posts.append((url, headers, json))
            status, payload = responses.pop(0)
            return mod.httpx.Response(status, json=payload, request=mod.httpx.Request("POST", url))

        async def aclose(self):
            pass

    monkeypatch.setattr(mod.httpx, "AsyncClient", FakeHTTP)

    async def no_rate(_self):
        pass

    monkeypatch.setattr(mod.BaseModelClient, "_rate_limit_wait", no_rate)

    async def run():
        # OpenAI omits Authorization when api_key is None/blank
        oa = mod.OpenAIClient(mod.ModelConfig(name="gpt", provider="openai", api_key="  "))
        responses.append((200, {"choices": [{"message": {"content": "ok"}}]}))
        assert await oa.generate("p", 0.5, 10) == "ok"
        assert "Authorization" not in posts[-1][1]

        # OpenAI guards empty choices
        responses.append((200, {"choices": []}))
        with pytest.raises(ValueError):
            await oa.generate("p", 0.5, 10)

        # Classifier must NOT retry response_format on 404
        if collector_mod.kind == "classifier":
            before = len(posts)
            responses.append((404, {"error": "not found"}))
            with pytest.raises(mod.httpx.HTTPStatusError):
                await oa.generate("p", 0.5, 10)
            assert len(posts) == before + 1

        # Anthropic honors base_url and skips non-dict items / text: None
        anth = mod.AnthropicClient(
            mod.ModelConfig(name="claude", provider="anthropic", api_key="k", base_url="https://proxy.invalid/v1/")
        )
        responses.append((200, {"content": ["skip", {"text": None}, {"text": "hello"}]}))
        assert await anth.generate("p", 0.5, 10) == "hello"
        assert posts[-1][0] == "https://proxy.invalid/v1/messages"
        await oa.close()
        await anth.close()

        # ModelPool duplicate model names do not collide & respect retry timeout/backoff cap
        sleeps = []
        real_sleep = asyncio.sleep

        async def fake_sleep(s):
            sleeps.append(s)

        monkeypatch.setattr(mod.asyncio, "sleep", fake_sleep)
        c1 = mod.ModelConfig(name="dup-model", provider="openai", base_url="https://a.invalid/v1", max_retries=2)
        c2 = mod.ModelConfig(name="dup-model", provider="openai", base_url="https://b.invalid/v1", max_retries=2)
        retry_cfg = mod.RetryConfig(request_timeout=0.05, backoff_base=0.1, backoff_max=0.15)
        pool = mod.ModelPool([c1, c2], logging.getLogger("r18-pool"), retry_cfg)
        assert len(pool.cfgs) == 2 and len(pool.clients) == 2 and len(pool.stats) == 2

        keys = list(pool.clients.keys())
        assert keys[0] != keys[1]

        async def slow_fail(*_a):
            await real_sleep(0.3)
            return "late"

        pool.clients[keys[0]].generate = slow_fail
        pool.clients[keys[1]].generate = slow_fail
        with pytest.raises(RuntimeError):
            await pool.generate("p", 0.5, 10)
        assert sleeps and all(s <= 0.15 for s in sleeps)
        await pool.close()

    asyncio.run(run())
    # ModelStats.latencies is capped
    st = mod.ModelStats()
    assert isinstance(st.latencies, deque) and st.latencies.maxlen == 1000
    for i in range(1500):
        st.latencies.append(float(i))
    assert len(st.latencies) == 1000


def test_collector_ratios_threads_dedup_resume_and_flush_counters(collector_mod, monkeypatch, tmp_path):
    mod = collector_mod.module
    cls = collector_mod.cls
    label = "News" if collector_mod.kind == "classifier" else "平静"
    text_field = "input" if collector_mod.kind == "classifier" else "text"

    # Ratio validation
    for bad in ([float("nan"), 1.0], [float("inf"), 1.0], [-0.1, 1.0], [0.0, 0.0], [True, 1.0]):
        with pytest.raises(ValueError):
            cls._build_targets(["a", "b"], bad, 10)
    with pytest.raises(ValueError):
        cls._build_targets(["a", "b"], [1.0], 10)

    out = tmp_path / "sub" / "records.jsonl"
    cfg = mod.RuntimeConfig(
        output=str(out),
        target_count=5,
        categories=[label],
        distribution=[1.0],
        enable_contrast_pairs=False,
        flush_every=2,
    )
    col = cls(cfg, [mod.ModelConfig(name="m", provider="openai")])

    # semantic_deduplicate offloads blocking encode via to_thread and re-checks exact dup inside lock
    threads = []

    def fake_encode(texts, **_kwargs):
        threads.append(threading.get_ident())
        return [[1.0, 0.0] for _ in texts]

    main_tid = threading.get_ident()
    col.embed_model = SimpleNamespace(encode=fake_encode)

    async def run():
        assert await col.semantic_deduplicate("id-1", "unique text one") is True
        assert threads and threads[0] != main_tid
        assert await col.semantic_deduplicate("id-1", "unique text one") is False

        # Resume compares resolved paths
        alias = str(tmp_path / "sub" / ".." / "sub" / "records.jsonl")
        await col.progress.save(mod.ProgressState(output_path=alias, target_count=5, attempt_count=7, status="partial"))
        await col._load_existing_state()
        assert col.state.attempt_count == 7 and col.state.status == "resumed"

        # Sentiment offloads quality_filter via to_thread when ppl_model is set
        if collector_mod.kind == "sentiment":
            ppl_tids = []
            col.ppl_model = object()
            monkeypatch.setattr(col, "quality_filter", lambda *_a: (ppl_tids.append(threading.get_ident()), True)[1])
            monkeypatch.setattr(col, "_generate_one", lambda _s: asyncio.sleep(0, result=mod.Record(entry_id="p1", text="你好世界测试文本", label=label)))
            monkeypatch.setattr(col, "semantic_deduplicate", lambda *_a: asyncio.sleep(0, result=False))
            await col._process_spec(col._build_base_spec())
            assert ppl_tids and ppl_tids[0] != main_tid

        # Counters must NOT increment until flush succeeds
        col2 = cls(cfg, [mod.ModelConfig(name="m", provider="openai")])
        spec = col2._build_base_spec()
        r1 = mod.Record(entry_id="c1", label=label, **{text_field: "first pending"})
        r2 = mod.Record(entry_id="c2", label=label, **{text_field: "second pending"})
        await col2._append_record(r1, spec)
        assert col2.state.generated_count == 0
        assert col2.state.label_counts[label] == 0

        def fail_append(_records):
            raise OSError("disk full")

        monkeypatch.setattr(col2.store, "append_records", fail_append)
        with pytest.raises(mod.CollectorPersistenceError):
            await col2._append_record(r2, spec)
        assert col2.state.generated_count == 0
        assert col2.state.accepted_new_count == 0
        assert col2.state.label_counts[label] == 0
        await col.pool.close()
        await col2.pool.close()

    asyncio.run(run())


# ---------------------------------------------------------------------------
# 5. convert_sentiment_training_data.py
# ---------------------------------------------------------------------------
def test_convert_sentiment_training_data_bom_strip_and_mkdir(tmp_path):
    from src.lsj.src.algorithms.utils.convert_sentiment_training_data import convert_labels

    src = tmp_path / "in.csv"
    dst = tmp_path / "nested" / "dir" / "out.csv"
    src.write_bytes("\ufefftext,label\n好耶, 开心 \n未知,无效标签\n空白,\n".encode("utf-8"))
    convert_labels(str(src), str(dst))
    raw = dst.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    with dst.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows == [{"text": "好耶", "label": "Positive"}]


# ---------------------------------------------------------------------------
# 6. logger.py
# ---------------------------------------------------------------------------
def test_logger_concurrent_setup_initializes_handlers_once(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    mod = _load_mod(monkeypatch, "_r18_logger", UTILS / "logger.py")
    name = "idm.r18.concurrent." + uuid.uuid4().hex
    barrier = threading.Barrier(8)
    results = []

    def worker():
        barrier.wait()
        results.append(mod.setup_logger(name, "race.log", console=True))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    try:
        logger = results[0]
        assert all(r is logger for r in results)
        file_handlers = [h for h in logger.handlers if isinstance(h, logging.FileHandler)]
        stream_handlers = [h for h in logger.handlers if type(h) is logging.StreamHandler]
        assert len(file_handlers) == 1
        assert len(stream_handlers) == 1
    finally:
        logger = logging.getLogger(name)
        for h in list(logger.handlers):
            h.close()
            logger.removeHandler(h)
        logging.Logger.manager.loggerDict.pop(name, None)
