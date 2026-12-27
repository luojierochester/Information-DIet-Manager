"""Round 20 comprehensive hardening regression suite for LSJ algorithms & utilities."""
from __future__ import annotations

import asyncio
from contextlib import nullcontext
import csv
import datetime
import importlib.util
import io
import json
import logging
import math
import os
from pathlib import Path
import sqlite3
import sys
import types

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[3]
LSJ_SRC = ROOT / "src" / "lsj" / "src"
ALGORITHMS = LSJ_SRC / "algorithms"
UTILS = ALGORITHMS / "utils"

for _p in (str(LSJ_SRC), str(ALGORITHMS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


@pytest.fixture(autouse=True)
def _isolate_user_log_env(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    env_root = tmp_path_factory.mktemp("r20-lsj-env")
    monkeypatch.setenv("LOCALAPPDATA", str(env_root / "local"))
    monkeypatch.setenv("HOME", str(env_root / "home"))
    monkeypatch.setenv("XDG_STATE_HOME", str(env_root / "state"))


def _stub(monkeypatch: pytest.MonkeyPatch, name: str, **attrs) -> types.ModuleType:
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    monkeypatch.setitem(sys.modules, name, mod)
    return mod


def _load_module(monkeypatch: pytest.MonkeyPatch, name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(name, str(file_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, mod)
    spec.loader.exec_module(mod)
    return mod


def _load_evaluator(monkeypatch: pytest.MonkeyPatch):
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a, **_k: logging.getLogger("r20-eval"))
    _stub(monkeypatch, "sentiment", SentimentAnalyzer=object)
    _stub(monkeypatch, "classifier", ContentClassifier=object)
    _stub(monkeypatch, "similarity", SimilarityAnalyzer=object)
    _load_module(monkeypatch, "markdown_builder", ALGORITHMS / "markdown_builder.py")
    ev_mod = _load_module(monkeypatch, "_r20_evaluator", ALGORITHMS / "evaluator.py")
    ev = ev_mod.InformationQualityEvaluator(
        sentiment_analyzer=object(),
        content_classifier=object(),
        similarity_analyzer=object(),
    )
    return ev_mod, ev


def _load_sentiment(monkeypatch: pytest.MonkeyPatch, *, torch_mod=None, transformers_mod=None):
    _stub(monkeypatch, "jieba", lcut=lambda s: list(str(s)))
    _stub(monkeypatch, "yaml")
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a, **_k: logging.getLogger("r20-sent"))
    monkeypatch.setitem(sys.modules, "torch", torch_mod)
    monkeypatch.setitem(sys.modules, "transformers", transformers_mod)
    orig_find = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *a, **k: None if name == "cntext" else orig_find(name, *a, **k),
    )
    return _load_module(monkeypatch, f"_r20_sentiment_{id(torch_mod)}", ALGORITHMS / "sentiment.py")


class _MinimalSparseCSR:
    """Minimal CSR matrix compatible with similarity.py portable save/load and dot products."""

    def __init__(self, data: np.ndarray, indices: np.ndarray, indptr: np.ndarray, shape: tuple[int, int]):
        self.data = np.asarray(data, dtype=np.float64)
        self.indices = np.asarray(indices, dtype=np.int32)
        self.indptr = np.asarray(indptr, dtype=np.int32)
        self.shape = tuple(shape)

    def tocsr(self):
        return self

    def __getitem__(self, key):
        if isinstance(key, int):
            arr = self.toarray()[key : key + 1]
            return _MinimalSparseCSR.from_dense(arr)
        arr = self.toarray()[key]
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        return _MinimalSparseCSR.from_dense(arr)

    def toarray(self) -> np.ndarray:
        out = np.zeros(self.shape, dtype=np.float64)
        for row in range(self.shape[0]):
            s, e = int(self.indptr[row]), int(self.indptr[row + 1])
            for idx, val in zip(self.indices[s:e], self.data[s:e]):
                out[row, int(idx)] = val
        return out

    @classmethod
    def from_dense(cls, dense: np.ndarray) -> "_MinimalSparseCSR":
        dense = np.asarray(dense, dtype=np.float64)
        rows, cols = dense.shape
        data_l, idx_l, ptr_l = [], [], [0]
        for r in range(rows):
            for c in range(cols):
                if dense[r, c] != 0.0:
                    data_l.append(dense[r, c])
                    idx_l.append(c)
            ptr_l.append(len(data_l))
        return cls(
            np.asarray(data_l, dtype=np.float64),
            np.asarray(idx_l, dtype=np.int32),
            np.asarray(ptr_l, dtype=np.int32),
            (rows, cols),
        )


class _MinimalTfidfVectorizer:
    def __init__(self, **kwargs):
        self.max_features = kwargs.get("max_features")
        self.min_df = kwargs.get("min_df", 1)
        self.max_df = kwargs.get("max_df", 1.0)
        self.ngram_range = kwargs.get("ngram_range", (1, 1))
        self.sublinear_tf = kwargs.get("sublinear_tf", False)
        self.use_idf = kwargs.get("use_idf", True)
        self.smooth_idf = kwargs.get("smooth_idf", True)
        self.norm = kwargs.get("norm", "l2")
        self._tfidf = types.SimpleNamespace(use_idf=self.use_idf)

    def _tokenize(self, text: str) -> list[str]:
        return [tok for tok in str(text).split() if tok]

    def fit_transform(self, docs: list[str]) -> _MinimalSparseCSR:
        vocab: dict[str, int] = {}
        tokenized = [self._tokenize(d) for d in docs]
        for toks in tokenized:
            for t in toks:
                if t not in vocab:
                    vocab[t] = len(vocab)
        self.vocabulary_ = vocab
        self.fixed_vocabulary_ = True
        if self.use_idf:
            self.idf_ = np.ones(max(1, len(vocab)), dtype=np.float64)[: len(vocab)]
            self._tfidf.idf_ = self.idf_
        return self.transform(docs)

    def transform(self, docs: list[str]) -> _MinimalSparseCSR:
        vocab = getattr(self, "vocabulary_", {})
        dense = np.zeros((len(docs), len(vocab)), dtype=np.float64)
        for r, doc in enumerate(docs):
            for t in self._tokenize(doc):
                if t in vocab:
                    dense[r, vocab[t]] += 1.0
            norm = float(np.linalg.norm(dense[r]))
            if norm > 0:
                dense[r] /= norm
        return _MinimalSparseCSR.from_dense(dense)


def _minimal_cosine_similarity(a, b=None) -> np.ndarray:
    A = a.toarray() if hasattr(a, "toarray") else np.asarray(a, dtype=np.float64)
    B = A if b is None else (b.toarray() if hasattr(b, "toarray") else np.asarray(b, dtype=np.float64))
    if A.ndim == 1:
        A = A.reshape(1, -1)
    if B.ndim == 1:
        B = B.reshape(1, -1)
    an = np.linalg.norm(A, axis=1, keepdims=True)
    bn = np.linalg.norm(B, axis=1, keepdims=True)
    an = np.where(an == 0, 1.0, an)
    bn = np.where(bn == 0, 1.0, bn)
    return (A / an) @ (B / bn).T


def _load_similarity(monkeypatch: pytest.MonkeyPatch):
    _stub(monkeypatch, "jieba", cut=lambda s: str(s).split(), lcut=lambda s: str(s).split())
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a, **_k: logging.getLogger("r20-sim"))
    _stub(monkeypatch, "sklearn")
    _stub(monkeypatch, "sklearn.feature_extraction")
    _stub(monkeypatch, "sklearn.feature_extraction.text", TfidfVectorizer=_MinimalTfidfVectorizer)
    _stub(monkeypatch, "sklearn.metrics")
    _stub(
        monkeypatch,
        "sklearn.metrics.pairwise",
        cosine_similarity=_minimal_cosine_similarity,
        linear_kernel=_minimal_cosine_similarity,
    )
    _stub(monkeypatch, "sklearn.cluster", KMeans=object, DBSCAN=object, MiniBatchKMeans=object)
    _stub(monkeypatch, "scipy")
    _stub(
        monkeypatch,
        "scipy.sparse",
        csr_matrix=lambda arg, shape=None: _MinimalSparseCSR(arg[0], arg[1], arg[2], shape),
        issparse=lambda x: isinstance(x, _MinimalSparseCSR),
    )
    return _load_module(monkeypatch, "_r20_similarity", ALGORITHMS / "similarity.py")


# ---------------------------------------------------------------------------
# 1. evaluator.py
# ---------------------------------------------------------------------------
class TestEvaluatorHardening:
    def _sample_df(self, n: int = 5, *, with_ts: bool = True, tz: str | None = None) -> pd.DataFrame:
        base = pd.date_range("2025-01-10 10:00:00", periods=n, freq="h", tz=tz)
        data = {
            "title": [f"Article {i}" for i in range(n)],
            "url": [f"https://example.com/{i}" for i in range(n)],
            "category": (["Learning", "News", "Tools", "Entertainment", "Learning"] * 3)[:n],
            "sentiment": (["Positive", "Neutral", "Positive", "Negative", "Positive"] * 3)[:n],
            "polarity": ([0.6, 0.0, 0.5, -0.4, 0.7] * 3)[:n],
            "similarity": [np.nan] + [0.25] * (n - 1),
        }
        if with_ts:
            data["timestamp"] = base
        return pd.DataFrame(data)

    def test_row0_nan_similarity_preserved_and_5_item_minimum_succeeds(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _, ev = _load_evaluator(monkeypatch)
        df = self._sample_df(5)
        assert pd.isna(df.loc[0, "similarity"])
        report = ev.evaluate(df)
        assert report.metadata.valid_records == 5
        assert report.metrics.diversity.avg_similarity == pytest.approx(0.25)

    def test_drops_real_none_nan_before_stringify_and_rejects_bool_numerics(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _, ev = _load_evaluator(monkeypatch)
        df = self._sample_df(7)
        df.loc[5, "category"] = None
        df.loc[6, "sentiment"] = np.nan
        processed = ev._preprocess_data(df)
        assert len(processed) == 5
        assert "none" not in set(processed["category"].str.lower())
        assert "nan" not in set(processed["sentiment"].str.lower())

        # Boolean polarity / similarity must be rejected as non-numeric
        df_bool = self._sample_df(6)
        df_bool["polarity"] = df_bool["polarity"].astype(object)
        df_bool.loc[5, "polarity"] = True
        proc_bool = ev._preprocess_data(df_bool)
        assert len(proc_bool) == 5

    def test_tz_aware_vs_naive_time_filter_and_post_filter_min_records(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _, ev = _load_evaluator(monkeypatch)
        df_aware = self._sample_df(6, tz="UTC")
        start_naive = datetime.datetime(2025, 1, 10, 10, 0, 0)
        end_naive = datetime.datetime(2025, 1, 10, 15, 0, 0)
        report = ev.evaluate(df_aware, time_range=(start_naive, end_naive))
        assert report.metadata.valid_records == 6

        # Narrow range leaving < min_records (5) must raise ValueError after filtering
        narrow_end = datetime.datetime(2025, 1, 10, 11, 0, 0)
        with pytest.raises(ValueError, match="不足"):
            ev.evaluate(df_aware, time_range=(start_naive, narrow_end))

    def test_missing_data_semantics_peak_hour_temporal_trends_and_math_guards(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        evaluator, ev = _load_evaluator(monkeypatch)

        # 0 daytime visits (all at 02:00) -> peak_hour_efficiency must be None, NOT fabricated 0.5
        df_night = self._sample_df(5)
        df_night["timestamp"] = pd.date_range("2025-01-10 02:00:00", periods=5, freq="min")
        time_metrics = ev._analyze_time_allocation(df_night)
        assert time_metrics["peak_hour_efficiency"] is None

        # Temporal trends with all-NaN similarity -> avg_similarity is None (not 0.0)
        df_nan_sim = self._sample_df(5)
        df_nan_sim["similarity"] = np.nan
        trends = ev._analyze_temporal_trends(df_nan_sim)
        assert trends["series"][0]["avg_similarity"] is None
        assert trends["summary"]["avg_similarity"] is None

        # Missing timestamp column in evaluate() -> succeeds with time_allocation_score = None
        df_no_ts = self._sample_df(5, with_ts=False)
        report_no_ts = ev.evaluate(df_no_ts)
        assert report_no_ts.metrics.time_allocation.time_allocation_score is None
        assert math.isfinite(report_no_ts.health_status.score)

        # normalize_score & weighted_average NaN/bool guards
        with pytest.raises(ValueError):
            evaluator.normalize_score(float("nan"), 0.0, 1.0)
        with pytest.raises(ValueError):
            evaluator.normalize_score(True, 0.0, 1.0)  # type: ignore[arg-type]
        assert evaluator.weighted_average(
            {"a": float("nan"), "b": 0.8}, {"a": 0.0, "b": 1.0}
        ) == pytest.approx(0.8)
        with pytest.raises(ValueError):
            evaluator.weighted_average({"a": float("nan"), "b": 0.8}, {"a": 0.5, "b": 0.5})

        # Atomic private JSON & HTML exports call _fsync_directory
        fsynced: list[Path] = []
        monkeypatch.setattr(evaluator, "_fsync_directory", lambda p: fsynced.append(Path(p)))
        out_json = tmp_path / "rep.json"
        out_html = tmp_path / "rep.html"
        report_no_ts.to_json(str(out_json))
        ev.export_report(report_no_ts, str(out_html), format="html")
        assert out_json.is_file() and out_html.is_file()
        assert len(fsynced) >= 2

    def test_validity_flags_all_nan_similarity_rejection_and_str_json_keys(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from src.hyh.analysis_json import validate_analysis_value

        ev_mod, ev = _load_evaluator(monkeypatch)

        # 1) sentiment_valid=False rows are dropped rather than treated as valid Neutral
        df_sent = self._sample_df(6)
        df_sent["sentiment_valid"] = [True, True, True, True, True, False]
        df_sent.loc[5, "sentiment"] = "Neutral"
        df_sent.loc[5, "polarity"] = 0.0
        proc_sent = ev._preprocess_data(df_sent)
        assert len(proc_sent) == 5

        # Non-strict-boolean sentiment_valid (e.g. 1, "true", None) also rejected
        df_sent_nonbool = self._sample_df(5)
        df_sent_nonbool["sentiment_valid"] = [True, True, True, True, 1]
        with pytest.raises(ValueError, match="不足"):
            ev._preprocess_data(df_sent_nonbool)

        # 2) similarity_valid=False masks fake finite similarity to NaN; all-invalid raises ValueError
        df_sim_bad = self._sample_df(5)
        df_sim_bad["similarity"] = [0.5] * 5
        df_sim_bad["similarity_valid"] = [False] * 5
        with pytest.raises(ValueError, match="相似度"):
            ev._preprocess_data(df_sim_bad)

        df_sim_all_nan = self._sample_df(5)
        df_sim_all_nan["similarity"] = [np.nan] * 5
        with pytest.raises(ValueError, match="相似度"):
            ev.evaluate(df_sim_all_nan)

        # Row 0 invalid + rows 1..4 valid succeeds cleanly and masks Row 0 fake placeholder to NaN
        df_sim_partial = self._sample_df(5)
        df_sim_partial["similarity"] = [0.99, 0.25, 0.25, 0.25, 0.25]
        df_sim_partial["similarity_valid"] = [False, True, True, True, True]
        report = ev.evaluate(df_sim_partial)
        assert report.metadata.valid_records == 5
        assert report.metrics.diversity.avg_similarity == pytest.approx(0.25)

        # 3) TimeAllocationMetrics.to_dict() and EvaluationReport.to_dict() emit str keys
        ta_dict = report.metrics.time_allocation.to_dict()
        assert ta_dict["hourly_distribution"]
        assert all(isinstance(k, str) for k in ta_dict["hourly_distribution"])
        assert all(type(v) is int for v in ta_dict["hourly_distribution"].values())

        report_dict = report.to_dict()
        hourly_in_report = report_dict["metrics"]["time_allocation"]["hourly_distribution"]
        assert hourly_in_report
        assert all(isinstance(k, str) for k in hourly_in_report)
        validate_analysis_value(report_dict)
        # Also verify direct TimeAllocationMetrics with integer keys converts cleanly
        direct_ta = ev_mod.TimeAllocationMetrics(
            time_allocation_score=0.8,
            peak_hour_efficiency=0.5,
            off_hour_waste_ratio=0.1,
            fragmentation_score=0.2,
            avg_session_duration=15.0,
            low_efficiency_duration=0.1,
            late_night_entertainment_duration=0.0,
            hourly_distribution={0: 5, 14: 2},
        )
        assert direct_ta.to_dict()["hourly_distribution"] == {"0": 5, "14": 2}


# ---------------------------------------------------------------------------
# 2. sentiment.py
# ---------------------------------------------------------------------------
class TestSentimentHardening:
    def test_bert_loads_metadata_json_polarity_alignment_onnx_and_batch_guards(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        class FakeTensor:
            def __init__(self, vals):
                self._vals = np.asarray(vals, dtype=float)

            def to(self, _dev):
                return self

            def cpu(self):
                return self

            def numpy(self):
                return self._vals

            def __getitem__(self, idx):
                return FakeTensor(self._vals[idx])

            def item(self):
                return float(self._vals.flat[0])

        class FakeModel:
            config = types.SimpleNamespace(id2label={0: "Negative", 1: "Neutral", 2: "Positive"})

            def to(self, _dev):
                return self

            def eval(self):
                return self

            def __call__(self, **_kw):
                return types.SimpleNamespace(logits=FakeTensor([[0.1, 0.2, 4.0]]))

        class FakeTok:
            def __call__(self, *_a, **_kw):
                return {"input_ids": FakeTensor([[1, 2]]), "attention_mask": FakeTensor([[1, 1]])}

        fake_torch = types.SimpleNamespace(
            __version__="2.0.0",
            cuda=types.SimpleNamespace(is_available=lambda: False),
            device=lambda s: s,
            no_grad=nullcontext,
            isfinite=lambda t: types.SimpleNamespace(all=lambda: bool(np.isfinite(t._vals).all())),
            softmax=lambda logits, dim=-1: FakeTensor([[0.02, 0.03, 0.95]]),
            argmax=lambda probs, dim=-1: FakeTensor([2]),
        )
        fake_transformers = types.SimpleNamespace(
            BertTokenizer=types.SimpleNamespace(from_pretrained=lambda *_a, **_k: FakeTok()),
            BertForSequenceClassification=types.SimpleNamespace(from_pretrained=lambda *_a, **_k: FakeModel()),
        )

        sentiment = _load_sentiment(monkeypatch, torch_mod=fake_torch, transformers_mod=fake_transformers)

        def _make_analyzer():
            an = sentiment.SentimentAnalyzer.__new__(sentiment.SentimentAnalyzer)
            an.custom_dict = None
            an._cntext_dict_cache = None
            an._stopwords_cache = set()
            an.stopwords_path = None
            an.model = None
            an.vectorizer = None
            an.bert_model = None
            an.bert_tokenizer = None
            an.bert_id2label = None
            an.label_encoder = None
            an.bert_model_name = "bert-base-chinese"
            an.use_bert = False
            an.device = "cpu"
            an._onnx_sentiment = None
            an.cntext_backend = sentiment.CntextSentimentBackend(an)
            an.model_backend = sentiment.ModelBackend(an)
            return an

        # 1) load_bert_model loads id2label from metadata.json (no legacy metadata.pkl required!)
        model_dir = tmp_path / "bert_sentiment"
        model_dir.mkdir()
        (model_dir / "metadata.json").write_text(
            json.dumps({"id2label": {"0": "Negative", "1": "Neutral", "2": "Positive"}}),
            encoding="utf-8",
        )

        analyzer = _make_analyzer()
        assert analyzer.model_backend.load_bert_model(str(model_dir)) is True
        assert analyzer.bert_id2label == {0: "Negative", 1: "Neutral", 2: "Positive"}
        label = analyzer.model_backend.predict_by_bert("非常棒的文章")
        assert label == "Positive"

        # 2) Polarity sign aligns when custom model overrides cntext label
        monkeypatch.setattr(analyzer.model_backend, "predict_by_bert", lambda _t: "Negative")
        monkeypatch.setattr(
            analyzer.cntext_backend,
            "analyze_score",
            lambda _t: sentiment.SentimentScore(pos=5, neg=1, pos_word=["好"], neg_word=[], valid=True),
        )
        res = analyzer.predict("反讽句子", use_custom_model=True)
        assert res["sentiment"] == "Negative"
        assert res["polarity"] < 0.0

        # 3) ONNX fallback uppercase keys & bool rejection
        analyzer2 = _make_analyzer()
        analyzer2._onnx_sentiment = types.SimpleNamespace(
            predict_batch=lambda texts: [("POSITIVE", 0.88, {"POSITIVE": 0.88, "NEGATIVE": 0.12})]
        )
        monkeypatch.setattr(
            analyzer2.cntext_backend,
            "analyze_score",
            lambda _t: sentiment.SentimentScore(valid=False),
        )
        res_onnx = analyzer2.predict("Great deep reading", use_custom_model=True)
        assert res_onnx["sentiment"] == "Positive"
        assert res_onnx["polarity"] == pytest.approx(0.76)

        # Boolean score in ONNX dist must be rejected (returning empty/missing result)
        analyzer2._onnx_sentiment = types.SimpleNamespace(
            predict_batch=lambda texts: [("POSITIVE", 0.88, {"POSITIVE": True, "NEGATIVE": 0.0})]
        )
        res_onnx_bool = analyzer2.predict("Great deep reading", use_custom_model=True)
        assert res_onnx_bool["sentiment"] is None

        # 4) batch_size < 1 or bool rejected
        df = pd.DataFrame({"title": ["hello"]})
        for bad_bs in (0, -3, True):
            with pytest.raises(ValueError, match="batch_size"):
                analyzer.batch_predict(df, text_column="title", batch_size=bad_bs)  # type: ignore[arg-type]

        # 5) UTF-8 BOM CSV custom dict loading
        csv_dict = tmp_path / "custom.csv"
        csv_dict.write_bytes("\ufeffword,sentiment\n真香,positive\n".encode("utf-8"))
        assert analyzer.identify_file_format(str(csv_dict)) == "csv"
        loaded_words = analyzer._load_custom_dict(str(csv_dict))
        assert loaded_words["pos"] == ["真香"]

        # 6) local_inference reused via sys.modules instead of re-executing
        m1 = sentiment._load_local_inference_module()
        m2 = sentiment._load_local_inference_module()
        assert m1 is m2


# ---------------------------------------------------------------------------
# 3. similarity.py, classifier.py, classifier_train.py
# ---------------------------------------------------------------------------
class TestSimilarityAndClassifierHardening:
    def test_similarity_unfitted_non_mutation_top_k_portable_and_edit_distance(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        similarity = _load_similarity(monkeypatch)

        sa = similarity.SimilarityAnalyzer()
        score = sa.calculate_cosine_similarity("机器学习 基础 教程", "机器学习 入门 指南")
        assert 0.0 <= score <= 1.0
        # Unfitted analyzer's self.vectorizer must NOT be mutated/poisoned!
        assert not hasattr(sa.vectorizer, "vocabulary_")

        # top_k < 0 or bool rejected; top_k == 0 returns []
        sa.fit(["alpha beta", "gamma delta"])
        for bad_k in (-1, True, False):
            with pytest.raises(ValueError, match="top_k"):
                sa.find_similar_texts("alpha", top_k=bad_k)  # type: ignore[arg-type]
        assert sa.find_similar_texts("alpha", top_k=0) == []

        # use_idf=False round-trip + fsync_directory
        fsynced: list[Path] = []
        monkeypatch.setattr(similarity, "_fsync_directory", lambda p: fsynced.append(Path(p)))
        sa_noidf = similarity.SimilarityAnalyzer()
        sa_noidf.vectorizer.use_idf = False
        sa_noidf.vectorizer._tfidf.use_idf = False
        sa_noidf.fit(["rust async runtime", "python sqlite wal"])
        model_file = tmp_path / "sim_noidf.json"
        sa_noidf.save_portable_model(str(model_file))
        assert tmp_path in fsynced

        loaded = similarity.SimilarityAnalyzer()
        loaded.load_portable_model(str(model_file))
        assert loaded.vectorizer.use_idf is False
        assert loaded.find_similar_texts("rust async", top_k=1)

        # Reject float dtype for integer arrays in load_portable_model
        npz_path = Path(str(model_file.with_suffix("")) + ".npz")
        arrays = dict(np.load(npz_path, allow_pickle=False))
        arrays["tfidf_indices"] = arrays["tfidf_indices"].astype(np.float64)
        np.savez_compressed(npz_path, **arrays)
        broken = similarity.SimilarityAnalyzer()
        assert broken.load_portable_model(str(model_file)) is False
        assert broken.tfidf_matrix is None

        # Huge string edit distance completes fast without quadratic explosion
        big_a = "a" * 3000 + "x" * 100
        big_b = "b" * 3000 + "x" * 100
        dist = sa._calculate_edit_distance(big_a, big_b)
        assert dist > 0

    def test_classifier_nan_normalization_module_reuse_and_trainer_hf_signature(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        classifier = _load_module(monkeypatch, "_r20_classifier", ALGORITHMS / "classifier.py")
        clf = classifier.ContentClassifier(model_path=None)

        assert clf._normalize_text(np.nan) == ""
        assert clf._normalize_text(None) == ""
        assert clf._normalize_text("  Hello  ") == "Hello"

        m1 = classifier._load_local_inference_module()
        m2 = classifier._load_local_inference_module()
        assert m1 is m2

        # Stub torch/transformers/sklearn/huggingface_hub to load classifier_train.py
        fake_torch = types.SimpleNamespace(
            Tensor=object,
            no_grad=lambda: (lambda fn: fn),
            cuda=types.SimpleNamespace(is_available=lambda: False, manual_seed_all=lambda _s: None),
            device=lambda s: types.SimpleNamespace(type=s),
            manual_seed=lambda _s: None,
            nn=types.SimpleNamespace(CrossEntropyLoss=object),
        )
        _stub(monkeypatch, "torch", **vars(fake_torch))
        _stub(monkeypatch, "torch.nn", CrossEntropyLoss=object)
        _stub(monkeypatch, "torch.optim", AdamW=object)
        _stub(monkeypatch, "torch.utils")
        _stub(monkeypatch, "torch.utils.data", DataLoader=object, Dataset=object)
        _stub(
            monkeypatch,
            "transformers",
            AutoModelForSequenceClassification=object,
            AutoTokenizer=object,
            DataCollatorWithPadding=object,
            get_linear_schedule_with_warmup=lambda *_a, **_k: None,
        )
        _stub(monkeypatch, "sklearn")
        _stub(
            monkeypatch,
            "sklearn.metrics",
            accuracy_score=lambda *a, **k: 1.0,
            classification_report=lambda *a, **k: "",
            confusion_matrix=lambda *a, **k: np.zeros((1, 1)),
            f1_score=lambda *a, **k: 1.0,
        )
        _stub(monkeypatch, "sklearn.model_selection", train_test_split=lambda *a, **k: (a[0], a[0]))
        _stub(monkeypatch, "huggingface_hub", snapshot_download=None)

        classifier_train = _load_module(monkeypatch, "_r20_classifier_train", ALGORITHMS / "classifier_train.py")

        # classifier_train.ensure_model_cached omits removed kwargs on HF hub >= 1.0
        captured_kwargs: dict = {}

        def fake_snapshot_v1(repo_id: str, cache_dir: str, local_dir: str, token=None):
            captured_kwargs.update(repo_id=repo_id, cache_dir=cache_dir, local_dir=local_dir, token=token)
            Path(local_dir).mkdir(parents=True, exist_ok=True)
            return local_dir

        monkeypatch.setattr(classifier_train, "HF_HUB_CACHE_DIR", tmp_path / "hf")
        monkeypatch.setattr(classifier_train, "HF_PERSISTENT_MODELS_DIR", tmp_path / "hf" / "persistent")
        monkeypatch.setattr(classifier_train, "snapshot_download", fake_snapshot_v1)

        out_dir = classifier_train.ensure_model_cached("org/demo-model")
        assert Path(out_dir).exists()
        assert "local_dir_use_symlinks" not in captured_kwargs
        assert "resume_download" not in captured_kwargs


# ---------------------------------------------------------------------------
# 4. sentiment_train.py
# ---------------------------------------------------------------------------
class TestSentimentTrainHardening:
    def test_split_fallback_hyperparam_guards_full_label2id_and_atomic_save(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        fake_torch = types.SimpleNamespace(
            cuda=types.SimpleNamespace(is_available=lambda: False, manual_seed_all=lambda _s: None),
            device=lambda s: types.SimpleNamespace(type=s),
            manual_seed=lambda _s: None,
        )
        fake_F = types.SimpleNamespace()
        _stub(monkeypatch, "torch", **vars(fake_torch))
        _stub(monkeypatch, "torch.nn", functional=fake_F)
        _stub(monkeypatch, "torch.nn.functional")
        _stub(monkeypatch, "torch.optim", AdamW=object)
        _stub(monkeypatch, "torch.utils")
        _stub(monkeypatch, "torch.utils.data", DataLoader=object, Dataset=object)
        _stub(
            monkeypatch,
            "transformers",
            BertForSequenceClassification=object,
            BertTokenizer=object,
            get_linear_schedule_with_warmup=lambda *_a, **_k: None,
        )
        _stub(monkeypatch, "huggingface_hub", snapshot_download=None)
        _stub(monkeypatch, "sklearn")
        _stub(
            monkeypatch,
            "sklearn.metrics",
            accuracy_score=lambda *a, **k: 1.0,
            classification_report=lambda *a, **k: "",
            confusion_matrix=lambda *a, **k: np.zeros((1, 1)),
            precision_recall_fscore_support=lambda *a, **k: (1.0, 1.0, 1.0, None),
        )

        # Mimic sklearn train_test_split enforcing stratify >= 2 per class
        def fake_train_test_split(frame, *, test_size=0.2, random_state=42, stratify=None):
            if stratify is not None:
                counts = pd.Series(stratify).value_counts()
                if int(counts.min()) < 2:
                    raise ValueError("The least populated class in y has only 1 member")
            n_test = max(1, int(round(len(frame) * float(test_size))))
            return frame.iloc[:-n_test].copy(), frame.iloc[-n_test:].copy()

        _stub(monkeypatch, "sklearn.model_selection", train_test_split=fake_train_test_split)

        st = _load_module(monkeypatch, "_r20_sentiment_train", ALGORITHMS / "sentiment_train.py")

        # Non-stratified fallback when a class has < 2 rows
        df = pd.DataFrame({
            "text": [f"sample text {i}" for i in range(10)],
            "sentiment": ["Positive"] * 5 + ["Negative"] * 4 + ["RareClass"],
        })
        trainer = st.SentimentTrainer(st.TrainConfig(test_size=0.2, val_size=0.2))
        tr, va, te = trainer.split_data(df)
        assert len(tr) + len(va) + len(te) == 10

        # Invalid test_size + val_size == 0 rejected
        t_bad_split = st.SentimentTrainer(st.TrainConfig(test_size=0.0, val_size=0.0))
        with pytest.raises(ValueError, match="test_size \\+ val_size"):
            t_bad_split.split_data(df)

        # Invalid hyperparams in train()
        for bad_cfg in (
            st.TrainConfig(batch_size=0),
            st.TrainConfig(epochs=-1),
            st.TrainConfig(max_grad_norm=float("nan")),
            st.TrainConfig(max_grad_norm=float("inf")),
        ):
            t_bad = st.SentimentTrainer(bad_cfg)
            with pytest.raises(ValueError):
                t_bad.train(tr, va)

        # epochs=0 fast-fails with RuntimeError matching existing contract
        t_zero = st.SentimentTrainer(st.TrainConfig(epochs=0))
        with pytest.raises(RuntimeError, match="No valid best checkpoint"):
            t_zero.train(tr, va)

        # save_artifacts rejects NaN (allow_nan=False) & calls _fsync_directory on valid save
        fsynced: list[Path] = []
        monkeypatch.setattr(st, "_fsync_directory", lambda p: fsynced.append(Path(p)))
        trainer.model = types.SimpleNamespace(save_pretrained=lambda d: None)
        trainer.tokenizer = types.SimpleNamespace(save_pretrained=lambda d: None)
        trainer._build_label_mapping(df["sentiment"].tolist())
        assert "RareClass" in trainer.label2id

        with pytest.raises(ValueError):
            trainer.save_artifacts(str(tmp_path / "out_nan"), {"best_val_loss": float("nan")}, {})

        saved = trainer.save_artifacts(
            str(tmp_path / "out_ok"),
            {"best_val_loss": 0.25, "history": []},
            {"f1_weighted": 0.9},
        )
        assert (saved / "metadata.json").is_file()
        assert (saved / "train_config.json").is_file()
        assert (saved / "model_card.md").is_file()
        assert saved in fsynced

        # Atomic text writer must not double CR on Windows
        crlf_target = tmp_path / "sentiment_train_crlf.txt"
        st._atomic_write_private_text(crlf_target, "line1\r\nline2\n", encoding="utf-8")
        assert b"\r\r\n" not in crlf_target.read_bytes()
        assert crlf_target.read_bytes() == b"line1\r\nline2\n"

        # ensure_model_cached respects snapshot_download signature (HF >= 1.0)
        captured: dict = {}

        def fake_snap(repo_id: str, cache_dir: str, local_dir: str, token=None):
            captured.update(repo_id=repo_id, cache_dir=cache_dir, local_dir=local_dir, token=token)
            Path(local_dir).mkdir(parents=True, exist_ok=True)
            return local_dir

        monkeypatch.setattr(st, "HF_HUB_CACHE_DIR", tmp_path / "hf")
        monkeypatch.setattr(st, "HF_PERSISTENT_MODELS_DIR", tmp_path / "hf" / "persistent")
        monkeypatch.setattr(st, "snapshot_download", fake_snap)
        st.ensure_model_cached("org/bert-demo")
        assert "local_dir_use_symlinks" not in captured
        assert "resume_download" not in captured


# ---------------------------------------------------------------------------
# 5. main.py & markdown_builder.py
# ---------------------------------------------------------------------------
class TestMainAndMarkdownHardening:
    def test_main_json_safe_timestamps_stdin_utf8_and_atomic_dump(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        main_mod = _load_module(monkeypatch, "_r20_lsj_main", LSJ_SRC / "main.py")

        payload = {
            "ts": pd.Timestamp("2025-02-01T12:30:00Z"),
            "dt": datetime.datetime(2025, 2, 1, 12, 30),
            "nat": pd.NaT,
            "nan": float("nan"),
        }
        safe = main_mod._json_safe(payload)
        assert safe["ts"].startswith("2025-02-01T12:30:00")
        assert safe["dt"] == "2025-02-01T12:30:00"
        assert safe["nat"] is None
        assert safe["nan"] is None

        # UTF-8-BOM bytes via stdin.buffer
        raw_bytes = '\ufeff{"records":[{"title":"中文标题"}]}'.encode("utf-8")
        fake_stdin = types.SimpleNamespace(buffer=io.BytesIO(raw_bytes), encoding="cp1252")
        monkeypatch.setattr(sys, "stdin", fake_stdin)
        loaded = main_mod.load_json_payload(None)
        assert loaded["records"][0]["title"] == "中文标题"

        # dump_output writes atomically and calls _fsync_directory
        fsynced: list[Path] = []
        monkeypatch.setattr(main_mod, "_fsync_directory", lambda p: fsynced.append(Path(p)))
        out = tmp_path / "out.json"
        main_mod.dump_output(payload, str(out))
        assert json.loads(out.read_text(encoding="utf-8"))["nat"] is None
        assert tmp_path in fsynced

    def test_markdown_builder_emotion_distribution_sorting_and_atomic_save(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        markdown_builder = _load_module(monkeypatch, "_r20_md_builder", ALGORITHMS / "markdown_builder.py")

        gen = markdown_builder.ReportMarkdownGenerator()
        sentiment_obj = types.SimpleNamespace(
            positive_ratio=0.5,
            neutral_ratio=0.3,
            negative_ratio=0.2,
            polarity_mean=0.2,
            polarity_std=0.1,
            extreme_emotion_count=1,
            emotion_distribution={"开心": 5, "平静": None, "生气": float("nan"), "惊讶": True, "伤心": 2},
        )
        gen._add_sentiment_metrics(sentiment_obj)
        md_text = gen.md.build()
        assert "开心: 5 次" in md_text
        assert "平静: N/A 次" in md_text

        fsynced: list[Path] = []
        monkeypatch.setattr(markdown_builder, "_fsync_directory", lambda p: fsynced.append(Path(p)))
        out = tmp_path / "report.md"
        gen.md.save(str(out))
        assert out.is_file()
        assert tmp_path in fsynced


# ---------------------------------------------------------------------------
# 6. utils/fetch_data.py, logger.py, collectors & convert_sentiment_training_data.py
# ---------------------------------------------------------------------------
class TestLsjUtilsHardening:
    def test_fetch_data_pre1970_wal_linux_paths_headless_and_atomic_exports(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from utils import fetch_data

        # Negative pre-1970 timestamps -> None consistently
        df_pre = pd.DataFrame({
            "url": ["https://a.example", "https://b.example"],
            "title": ["PreEpoch", "Modern"],
            "visit_count": [1, 2],
            "last_visit_time": [1, 13_380_000_000_000_000],  # 1601 vs ~2025
        })
        proc = fetch_data.process_history(df_pre)
        assert proc is not None
        assert pd.isna(proc.loc[0, "ts"]) or proc.loc[0, "ts"] is None
        assert proc.loc[1, "ts"] > 0

        # WAL-mode History DB snapshot read cleanly
        hist_db = tmp_path / "History"
        conn = sqlite3.connect(hist_db)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("CREATE TABLE urls (url TEXT, title TEXT, visit_count INTEGER, last_visit_time INTEGER)")
        conn.execute(
            "INSERT INTO urls VALUES (?, ?, ?, ?)",
            ("https://wal.example", "WAL Row", 3, 13_380_000_000_000_000),
        )
        conn.commit()
        extracted = fetch_data.safe_extract_history(str(hist_db))
        conn.close()
        assert extracted is not None and len(extracted) == 1
        assert extracted.loc[0, "title"] == "WAL Row"

        # Linux XDG_CONFIG_HOME / Chromium / Snap / Flatpak discovery
        xdg_dir = tmp_path / "xdg_cfg"
        chromium_hist = xdg_dir / "chromium" / "Default" / "History"
        chromium_hist.parent.mkdir(parents=True)
        chromium_hist.write_bytes(b"sqlite")
        monkeypatch.setattr(fetch_data.sys, "platform", "linux")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_dir))
        assert fetch_data.get_chrome_history_path() == str(chromium_hist)

        # Headless Linux analyze_and_plot does not call plt.show() (stub matplotlib cleanly)
        closed_figs: list[object] = []
        fake_plt = types.SimpleNamespace(
            style=types.SimpleNamespace(use=lambda _s: None),
            rcParams={},
            figure=lambda **_k: object(),
            title=lambda _s: None,
            xlabel=lambda _s: None,
            ylabel=lambda _s: None,
            xticks=lambda *_a, **_k: None,
            grid=lambda _b: None,
            tight_layout=lambda: None,
            show=lambda: (_ for _ in ()).throw(AssertionError("should not call plt.show() on headless Linux")),
            close=lambda fig=None: closed_figs.append(fig),
        )
        fake_mpl = types.SimpleNamespace(get_backend=lambda: "TkAgg", pyplot=fake_plt)
        _stub(monkeypatch, "matplotlib", **vars(fake_mpl))
        _stub(monkeypatch, "matplotlib.pyplot", **vars(fake_plt))
        monkeypatch.setattr(pd.Series, "plot", lambda self, *a, **k: None)
        monkeypatch.delenv("DISPLAY", raising=False)
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        fetch_data.analyze_and_plot(proc)
        assert len(closed_figs) == 2

        # Atomic CSV & JSONL exports call _fsync_directory
        fsynced: list[Path] = []
        monkeypatch.setattr(fetch_data, "_fsync_directory", lambda p: fsynced.append(Path(p)))
        out_dir = tmp_path / "exports"
        csv_p = fetch_data.save_as_csv(proc, str(out_dir))
        jsonl_p = fetch_data.save_as_jsonl(proc, str(out_dir))
        assert Path(csv_p).is_file() and Path(jsonl_p).is_file()
        assert len(fsynced) >= 2

    def test_logger_cross_platform_default_dirs(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from utils import logger as logger_mod

        # macOS -> ~/Library/Logs/InformationDietManager (ignores LOCALAPPDATA)
        fake_home = tmp_path / "home"
        assert (
            logger_mod._default_log_dir(
                os_name="posix",
                platform="darwin",
                env={"LOCALAPPDATA": str(tmp_path / "should_not_use")},
                home=fake_home,
            )
            == fake_home / "Library" / "Logs" / "InformationDietManager"
        )

        # Linux with POSIX absolute XDG_STATE_HOME
        assert (
            logger_mod._default_log_dir(
                os_name="posix",
                platform="linux",
                env={"XDG_STATE_HOME": "/var/lib/idm_state", "LOCALAPPDATA": str(tmp_path / "ignored")},
                home=fake_home,
            ).as_posix()
            == "/var/lib/idm_state/InformationDietManager/logs"
        )

        # Linux without XDG_STATE_HOME -> ~/.local/state/InformationDietManager/logs (never LOCALAPPDATA)
        assert (
            logger_mod._default_log_dir(
                os_name="posix",
                platform="linux",
                env={"LOCALAPPDATA": str(tmp_path / "ignored")},
                home=fake_home,
            )
            == fake_home / ".local" / "state" / "InformationDietManager" / "logs"
        )

    def test_collectors_clamp_monotonic_allow_nan_rollback_hf_kwargs_and_fsync(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        cls_mod = _load_module(monkeypatch, "_r20_cls_collector", UTILS / "classifier_data_collector.py")
        snt_mod = _load_module(monkeypatch, "_r20_snt_collector", UTILS / "sentiment_data_collector.py")

        # 1) Sentiment collector clamps max_workers/batch_size >= 1 and does NOT eagerly load SBERT
        sbert_loaded = []
        _stub(monkeypatch, "sentence_transformers", SentenceTransformer=lambda *a, **k: sbert_loaded.append(a))
        scfg = snt_mod.RuntimeConfig(
            output=str(tmp_path / "snt.jsonl"),
            target_count=2,
            categories=["开心"],
            distribution=[1.0],
            max_workers=0,
            batch_size=-5,
        )
        scol = snt_mod.SentimentDataCollector(scfg, [snt_mod.ModelConfig(name="m", provider="openai")])
        assert scol.max_workers == 1
        assert scol.batch_size == 1
        assert sbert_loaded == []  # No eager HF network download!

        # 2) Sentiment _try_load_ppl_model passes trust_remote_code=False & use_safetensors=True
        tok_calls: list[dict] = []
        mdl_calls: list[dict] = []

        class FakeAutoTok:
            @staticmethod
            def from_pretrained(name: str, trust_remote_code: bool = True):
                tok_calls.append({"name": name, "trust_remote_code": trust_remote_code})
                return object()

        class FakeAutoMdl:
            @staticmethod
            def from_pretrained(name: str, trust_remote_code: bool = True, use_safetensors: bool = False):
                mdl_calls.append(
                    {"name": name, "trust_remote_code": trust_remote_code, "use_safetensors": use_safetensors}
                )
                return types.SimpleNamespace(eval=lambda: None)

        _stub(monkeypatch, "transformers", AutoTokenizer=FakeAutoTok, AutoModelForCausalLM=FakeAutoMdl)
        _stub(monkeypatch, "torch")
        scol._try_load_ppl_model()
        assert tok_calls == [{"name": "uer/gpt2-chinese-cluecorpussmall", "trust_remote_code": False}]
        assert mdl_calls == [
            {"name": "uer/gpt2-chinese-cluecorpussmall", "trust_remote_code": False, "use_safetensors": True}
        ]

        # 3) CircuitBreaker uses time.monotonic() (immune to time.time() wall-clock jumps)
        mono = [100.0]
        monkeypatch.setattr(cls_mod.time, "monotonic", lambda: mono[0])
        monkeypatch.setattr(cls_mod.time, "time", lambda: 9_999_999_999.0)
        cb = cls_mod.CircuitBreaker(fail_threshold=1, reset_timeout=10.0)
        cb.on_failure()
        assert cb.is_open() is True
        mono[0] = 111.0
        assert cb.is_open() is False

        # 4) Reject NaN in JSON serialization (allow_nan=False)
        with pytest.raises(ValueError):
            cls_mod.log_event(scol.logger, "info", "bad_nan", val=float("nan"))

        # 5) Classifier collector rolls back dedup state when relabel check rejects candidate
        ccfg = cls_mod.RuntimeConfig(
            output=str(tmp_path / "cls.json"),
            target_count=2,
            categories=["News"],
            distribution=[1.0],
            enable_relabel_check=True,
            max_workers=0,
            batch_size=0,
        )
        ccol = cls_mod.ClassifierDataCollector(ccfg, [cls_mod.ModelConfig(name="m", provider="openai")])
        assert ccol.max_workers == 1 and ccol.batch_size == 1

        async def _test_rollback():
            rec = cls_mod.Record(
                entry_id="eid-rollback",
                input="BBC News - World Economy Today",
                label="News",
                confidence=0.95,
            )
            monkeypatch.setattr(ccol, "_generate_one", lambda _s: asyncio.sleep(0, result=rec))
            monkeypatch.setattr(ccol, "_relabel_check", lambda _r: asyncio.sleep(0, result=False))
            ok = await ccol._process_spec(ccol._build_base_spec())
            assert ok is False
            assert "eid-rollback" not in ccol.id_set
            assert rec.input not in ccol.exact_set
            await ccol.pool.close()
            await scol.pool.close()

        asyncio.run(_test_rollback())

        # 6) parse_model_configs recognizes forward-slash relative/posix paths on all platforms
        cfg_file = tmp_path / "models_cfg"
        cfg_file.write_text(json.dumps([{"name": "m1", "provider": "openai"}]), encoding="utf-8")
        posix_style = cfg_file.as_posix()
        parsed = cls_mod.parse_model_configs(types.SimpleNamespace(model_config=posix_style))
        assert len(parsed) == 1 and parsed[0].name == "m1"

        # 7) AtomicFileIO calls _fsync_directory
        fsynced: list[Path] = []
        monkeypatch.setattr(cls_mod, "_fsync_directory", lambda p: fsynced.append(Path(p)))
        cls_mod.AtomicFileIO.atomic_write_text(str(tmp_path / "atomic.txt"), "hello")
        assert tmp_path in fsynced

    def test_convert_sentiment_training_data_drops_blank_nan_and_file_relative_paths(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        conv = _load_module(monkeypatch, "_r20_convert_sentiment", UTILS / "convert_sentiment_training_data.py")
        assert conv.DEFAULT_INPUT_CSV_PATH.is_absolute()
        assert conv.DEFAULT_OUTPUT_CSV_PATH.is_absolute()

        src_csv = tmp_path / "in.csv"
        dst_csv = tmp_path / "out.csv"
        pd.DataFrame({
            "text": ["今天很开心", "   ", np.nan, "太气人了", "无效标签行"],
            "label": ["开心", "开心", "开心", "生气", "未知"],
        }).to_csv(src_csv, index=False, encoding="utf-8-sig")

        fsynced: list[Path] = []
        monkeypatch.setattr(conv, "_fsync_directory", lambda p: fsynced.append(Path(p)))
        conv.convert_labels(str(src_csv), str(dst_csv))

        out_df = pd.read_csv(dst_csv, encoding="utf-8-sig")
        assert len(out_df) == 2
        assert out_df["text"].tolist() == ["今天很开心", "太气人了"]
        assert out_df["label"].tolist() == ["Positive", "Negative"]
        assert tmp_path in fsynced

        # Regression: Windows CSV atomic writes must NEVER emit \r\r\n or empty rows
        raw_conv_bytes = dst_csv.read_bytes()
        assert b"\r\r\n" not in raw_conv_bytes
        with dst_csv.open("r", encoding="utf-8-sig", newline="") as handle:
            conv_rows = list(csv.reader(handle))
        assert all(row for row in conv_rows)
        assert len(conv_rows) == 3  # header + 2 data rows

        from utils import fetch_data

        hist_df = pd.DataFrame({
            "url": ["https://a.example", "https://b.example"],
            "title": ["Row 1", "Row 2"],
            "ts": [1700000000000, 1700000001000],
        })
        hist_csv = Path(fetch_data.save_as_csv(hist_df, str(tmp_path / "hist_csv")))
        raw_hist_bytes = hist_csv.read_bytes()
        assert b"\r\r\n" not in raw_hist_bytes
        with hist_csv.open("r", encoding="utf-8-sig", newline="") as handle:
            hist_rows = list(csv.reader(handle))
        assert all(row for row in hist_rows)
        assert len(hist_rows) == 3  # header + 2 data rows

        # Also check atomic text writers in main, markdown_builder, and sentiment_train preserve CRLF without doubling
        main_mod = _load_module(monkeypatch, "_r20_crlf_main", LSJ_SRC / "main.py")
        md_mod = _load_module(monkeypatch, "_r20_crlf_md", ALGORITHMS / "markdown_builder.py")
        for label, writer in (
            ("convert", conv._atomic_write_private_text),
            ("fetch", fetch_data._atomic_write_private_text),
            ("main", main_mod._atomic_write_private_text),
            ("markdown", md_mod._atomic_write_private_text),
        ):
            target = tmp_path / f"crlf_{label}.txt"
            writer(target, "line1\r\nline2\n", encoding="utf-8")
            written = target.read_bytes()
            assert b"\r\r\n" not in written
            assert written == b"line1\r\nline2\n"
