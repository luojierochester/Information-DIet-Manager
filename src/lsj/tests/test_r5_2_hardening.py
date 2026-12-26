"""Regression tests for R5-2 P1 pickle.load gating and statistical truthfulness hardening."""
from contextlib import nullcontext
import importlib.util
import json
import logging
import os
from pathlib import Path
import sys
import types

import numpy as np
import pandas as pd
import pytest

ALGORITHMS = Path(__file__).resolve().parents[1] / "src" / "algorithms"


def _load_mod(monkeypatch, name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ALGORITHMS / filename)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def _stub(monkeypatch, name: str, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    monkeypatch.setitem(sys.modules, name, mod)
    return mod


def _load_sentiment(monkeypatch, *, cntext_mod=None, torch_mod=None, transformers_mod=None):
    _stub(monkeypatch, "jieba")
    _stub(monkeypatch, "yaml")
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("r5-2-sent"))
    monkeypatch.setitem(sys.modules, "torch", torch_mod)
    monkeypatch.setitem(sys.modules, "transformers", transformers_mod)
    orig_find = importlib.util.find_spec
    if cntext_mod is None:
        monkeypatch.setattr(
            importlib.util,
            "find_spec",
            lambda name, *a, **k: None if name == "cntext" else orig_find(name, *a, **k),
        )
    else:
        monkeypatch.setitem(sys.modules, "cntext", cntext_mod)
        monkeypatch.setattr(
            importlib.util,
            "find_spec",
            lambda name, *a, **k: object() if name == "cntext" else orig_find(name, *a, **k),
        )
    return _load_mod(monkeypatch, f"_r5_2_sentiment_{id(cntext_mod)}_{id(torch_mod)}", "sentiment.py")


def _bare_sentiment_analyzer(module):
    analyzer = module.SentimentAnalyzer.__new__(module.SentimentAnalyzer)
    analyzer.custom_dict = None
    analyzer._cntext_dict_cache = None
    analyzer.model = None
    analyzer.vectorizer = None
    analyzer.bert_model = None
    analyzer.bert_tokenizer = None
    analyzer.label_encoder = None
    analyzer.bert_model_name = "bert-base-chinese"
    analyzer.use_bert = False
    analyzer.device = "cpu"
    analyzer._onnx_sentiment = None
    analyzer.cntext_backend = module.CntextSentimentBackend(analyzer)
    analyzer.model_backend = module.ModelBackend(analyzer)
    return analyzer


def _load_evaluator(monkeypatch):
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("r5-2-eval"))
    _stub(monkeypatch, "sentiment", SentimentAnalyzer=object)
    _stub(monkeypatch, "classifier", ContentClassifier=object)
    _stub(monkeypatch, "similarity", SimilarityAnalyzer=object)
    _load_mod(monkeypatch, "markdown_builder", "markdown_builder.py")
    ev = _load_mod(monkeypatch, "_r5_2_evaluator", "evaluator.py")
    evaluator = ev.InformationQualityEvaluator(
        sentiment_analyzer=object(),
        content_classifier=object(),
        similarity_analyzer=object(),
    )
    return ev, evaluator


def _load_similarity(monkeypatch, *, on_vectorizer_init=None, on_kmeans_init=None):
    class _FakeCSR:
        def __init__(self, data_tuple, shape):
            vals, cols, indptr = data_tuple
            self.data = np.asarray(vals, dtype=np.float32)
            self.indices = np.asarray(cols, dtype=np.int32)
            self.indptr = np.asarray(indptr, dtype=np.int32)
            self.shape = tuple(shape)

        def tocsr(self):
            return self

        def toarray(self):
            mat = np.zeros(self.shape, dtype=np.float64)
            for r in range(self.shape[0]):
                for p in range(self.indptr[r], self.indptr[r + 1]):
                    mat[r, self.indices[p]] = self.data[p]
            return mat

    class _FakeVectorizer:
        def __init__(
            self,
            max_features=5000,
            tokenizer=None,
            token_pattern=None,
            lowercase=True,
            ngram_range=(1, 4),
            dtype=np.float32,
            sublinear_tf=True,
            norm="l2",
            use_idf=True,
            smooth_idf=True,
            min_df=1,
            max_df=1.0,
            vocabulary=None,
        ):
            if on_vectorizer_init is not None:
                on_vectorizer_init(
                    {
                        "max_features": max_features,
                        "min_df": min_df,
                        "max_df": max_df,
                        "norm": norm,
                    }
                )
            self.max_features = max_features
            self.tokenizer = tokenizer
            self.token_pattern = token_pattern
            self.lowercase = lowercase
            self.ngram_range = ngram_range
            self.dtype = dtype
            self.sublinear_tf = sublinear_tf
            self.norm = norm
            self.use_idf = use_idf
            self.smooth_idf = smooth_idf
            self.min_df = min_df
            self.max_df = max_df
            self.vocabulary_ = dict(vocabulary) if vocabulary is not None else {}
            self.fixed_vocabulary_ = vocabulary is not None
            self._tfidf = types.SimpleNamespace(
                idf_=np.ones(len(self.vocabulary_), dtype=np.float64),
                _idf_diag=None,
                use_idf=use_idf,
                smooth_idf=smooth_idf,
                sublinear_tf=sublinear_tf,
                norm=norm,
            )

        @property
        def idf_(self):
            return self._tfidf.idf_

        def fit_transform(self, docs):
            vocab = {}
            for d in docs:
                for tok in self.tokenizer(d):
                    if tok not in vocab:
                        vocab[tok] = len(vocab)
            self.vocabulary_ = vocab
            self._tfidf.idf_ = np.ones(len(vocab), dtype=np.float64)
            return self.transform(docs)

        def transform(self, docs):
            cols, vals = [], []
            indptr = [0]
            for d in docs:
                counts = {}
                for t in self.tokenizer(d):
                    if t in self.vocabulary_:
                        idx = self.vocabulary_[t]
                        counts[idx] = counts.get(idx, 0) + 1
                vec = np.zeros(len(self.vocabulary_), dtype=self.dtype)
                for idx, cnt in counts.items():
                    tf = 1.0 + np.log(cnt) if self.sublinear_tf else float(cnt)
                    vec[idx] = tf * self._tfidf.idf_[idx]
                vec_norm = np.linalg.norm(vec)
                if vec_norm > 0:
                    vec /= vec_norm
                for idx in sorted(counts.keys()):
                    cols.append(idx)
                    vals.append(float(vec[idx]))
                indptr.append(len(cols))
            return _FakeCSR((vals, cols, indptr), shape=(len(docs), len(self.vocabulary_)))

    class _FakeKMeans:
        def __init__(self, n_clusters, **_kwargs):
            self.n_clusters = n_clusters
            if on_kmeans_init is not None:
                on_kmeans_init(n_clusters)

        def fit_predict(self, matrix):
            return np.arange(matrix.shape[0]) % self.n_clusters

    sp_sparse_stub = types.SimpleNamespace(
        csr_matrix=_FakeCSR,
        diags=lambda arr, format="csr": np.diag(arr),
    )
    scipy_stub = types.ModuleType("scipy")
    scipy_stub.sparse = sp_sparse_stub
    monkeypatch.setitem(sys.modules, "scipy", scipy_stub)
    monkeypatch.setitem(sys.modules, "scipy.sparse", sp_sparse_stub)

    _stub(monkeypatch, "jieba", lcut=lambda text: text.lower().split())
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("r5-2-sim"))
    _stub(monkeypatch, "sklearn")
    _stub(monkeypatch, "sklearn.feature_extraction")
    _stub(monkeypatch, "sklearn.feature_extraction.text", TfidfVectorizer=_FakeVectorizer)
    _stub(monkeypatch, "sklearn.metrics")
    _stub(monkeypatch, "sklearn.metrics.pairwise", linear_kernel=lambda a, b: a.toarray() @ b.toarray().T)
    _stub(
        monkeypatch,
        "sklearn.cluster",
        KMeans=_FakeKMeans,
        DBSCAN=_FakeKMeans,
        MiniBatchKMeans=_FakeKMeans,
    )
    return _load_mod(monkeypatch, "_r5_2_similarity", "similarity.py")


def _make_base_frame():
    return pd.DataFrame(
        {
            "title": [f"t{i}" for i in range(5)],
            "url": [f"https://example.invalid/{i}" for i in range(5)],
            "category": ["learning", "news", "tools", "social", "entertainment"],
            "sentiment": ["positive", "neutral", "negative", "positive", "neutral"],
            "polarity": [0.5, 0.0, -0.5, 0.3, 0.1],
            "similarity": [0.2, 0.4, 0.6, 0.8, 0.5],
            "timestamp": pd.date_range("2026-01-01 09:00:00", periods=5, freq="h"),
        }
    )


# ==================== sentiment.py ====================


def test_sentiment_bert_metadata_pickle_gated_by_allow_unsafe_pickle(monkeypatch, tmp_path):
    calls = []

    class FakeBert:
        @classmethod
        def from_pretrained(cls, _src, **kwargs):
            calls.append(("from_pretrained", kwargs))
            return cls()

        def to(self, _d):
            return self

    class FakeTok:
        @classmethod
        def from_pretrained(cls, _src, **kwargs):
            calls.append(("tokenizer", kwargs))
            return cls()

    transformers_stub = types.SimpleNamespace(
        BertForSequenceClassification=FakeBert,
        BertTokenizer=FakeTok,
    )
    torch_stub = types.SimpleNamespace(
        __version__="stub",
        cuda=types.SimpleNamespace(is_available=lambda: False),
        device=lambda v: v,
        no_grad=lambda: nullcontext(),
    )
    mod = _load_sentiment(monkeypatch, torch_mod=torch_stub, transformers_mod=transformers_stub)
    analyzer = _bare_sentiment_analyzer(mod)
    analyzer._onnx_sentiment = object()

    bert_dir = tmp_path / "bert_with_pkl"
    bert_dir.mkdir()
    (bert_dir / "config.json").write_text("{}", encoding="utf-8")
    (bert_dir / "metadata.json").write_text(json.dumps({"api_version": "1.0"}), encoding="utf-8")
    (bert_dir / "metadata.pkl").write_bytes(b"stub")

    pickle_calls = []
    monkeypatch.setattr(
        mod.pickle,
        "load",
        lambda *_a, **_kw: pickle_calls.append(True)
        or {"label_encoder": "enc", "bert_model_name": "custom-bert"},
    )

    with pytest.raises(ValueError, match="allow_unsafe_pickle=True"):
        analyzer.model_backend.load_bert_model(str(bert_dir))
    assert calls == []
    assert pickle_calls == []
    assert analyzer._onnx_sentiment is None

    # Public load_model returns False and resets stale state when unsafe pickle is disabled
    analyzer._onnx_sentiment = object()
    assert analyzer.load_model(str(bert_dir)) is False
    assert calls == []
    assert pickle_calls == []
    assert analyzer._onnx_sentiment is None

    # Explicit opt-in emits DeprecationWarning and completes loading
    with pytest.warns(DeprecationWarning, match="unsafe and deprecated"):
        assert analyzer.load_model(str(bert_dir), allow_unsafe_pickle=True) is True
    assert len(pickle_calls) == 1
    assert analyzer.label_encoder == "enc"
    assert analyzer.bert_model_name == "custom-bert"
    assert analyzer.use_bert is True


def test_sentiment_nb_and_init_pickle_gated_by_allow_unsafe_pickle(monkeypatch, tmp_path):
    cntext_stub = types.SimpleNamespace(
        __file__="stub",
        __version__="0",
        read_yaml_dict=lambda *_a, **_kw: {"Dictionary": {"pos": ["good"]}},
    )
    mod = _load_sentiment(monkeypatch, cntext_mod=cntext_stub)
    analyzer = _bare_sentiment_analyzer(mod)
    pkl_path = tmp_path / "nb_model.pkl"
    pkl_path.write_bytes(b"stub")

    pickle_calls = []
    monkeypatch.setattr(
        mod.pickle,
        "load",
        lambda *_a, **_kw: pickle_calls.append(True) or {"model": "M", "vectorizer": "V"},
    )

    # Direct load_naive_bayes_model raises ValueError by default
    with pytest.raises(ValueError, match="allow_unsafe_pickle=True"):
        analyzer.model_backend.load_naive_bayes_model(str(pkl_path))
    assert pickle_calls == []

    # load_model returns False by default; load() raises ValueError by default
    assert analyzer.load_model(str(pkl_path)) is False
    with pytest.raises(ValueError, match="Failed to load model"):
        mod.SentimentAnalyzer.load(pkl_path)
    assert pickle_calls == []

    # __init__(model_path=...) raises ValueError by default
    with pytest.raises(ValueError, match="allow_unsafe_pickle=True"):
        mod.SentimentAnalyzer(model_path=str(pkl_path))
    assert pickle_calls == []

    # Explicit opt-in emits DeprecationWarning on direct/public loaders (load() stays safe-only)
    with pytest.warns(DeprecationWarning, match="unsafe and deprecated"):
        assert analyzer.model_backend.load_naive_bayes_model(
            str(pkl_path), allow_unsafe_pickle=True
        ) is True
    assert analyzer.model == "M" and analyzer.vectorizer == "V"

    with pytest.warns(DeprecationWarning, match="unsafe and deprecated"):
        assert analyzer.load_model(str(pkl_path), allow_unsafe_pickle=True) is True
    assert analyzer.model == "M" and analyzer.vectorizer == "V"

    with pytest.warns(DeprecationWarning, match="unsafe and deprecated"):
        from_init = mod.SentimentAnalyzer(model_path=str(pkl_path), allow_unsafe_pickle=True)
    assert from_init.model == "M" and from_init.vectorizer == "V"
    assert len(pickle_calls) == 3


def test_sentiment_emotion_counts_reject_bool_negative_and_non_finite(monkeypatch):
    cntext_stub = types.SimpleNamespace(
        __file__="stub",
        __version__="0",
        sentiment=lambda *_a, **_kw: {
            "乐_num": True,
            "喜_num": 2,
            "怒_num": -3,
            "哀_num": False,
            "惧_num": float("nan"),
            "恶_num": float("inf"),
            "惊_num": 1.5,
            "好_num": 0,
        },
    )
    mod = _load_sentiment(monkeypatch, cntext_mod=cntext_stub)
    analyzer = _bare_sentiment_analyzer(mod)
    analyzer.custom_dict = {"乐": ["开心"], "喜": ["高兴"], "好": ["不错"]}

    emotions = analyzer.cntext_backend.analyze_emotions("测试文本")
    assert emotions == {analyzer.EMOTION_JOY: 2, analyzer.EMOTION_GOOD: 0}

    df = pd.DataFrame(
        {
            "emotions": [
                {"Joy": True, "Anger": -1, "Fear": float("inf"), "Sadness": 1.2, 123: 5},
                {"Joy": 0, "Surprise": 3, "Anger": False},
            ]
        }
    )
    dist = analyzer.get_emotion_distribution(df)
    assert dist.to_dict("records") == [
        {"emotion": "Surprise", "count": 3},
        {"emotion": "Joy", "count": 0},
    ]

    invalid_only = analyzer.get_emotion_distribution(
        pd.DataFrame({"emotions": [{"Joy": True, "Anger": -2}]})
    )
    assert list(invalid_only.columns) == ["emotion", "count"]
    assert invalid_only.empty


def test_sentiment_semantic_similarity_returns_none_on_error_and_non_finite(monkeypatch):
    def boom(*_a, **_kw):
        raise RuntimeError("boom")

    cntext_err = types.SimpleNamespace(__file__="stub", __version__="0", cosine_sim=boom)
    mod_err = _load_sentiment(monkeypatch, cntext_mod=cntext_err)
    assert _bare_sentiment_analyzer(mod_err).calculate_semantic_similarity("甲", "乙") is None

    cntext_nan = types.SimpleNamespace(
        __file__="stub", __version__="0", cosine_sim=lambda *_a, **_kw: float("nan")
    )
    mod_nan = _load_sentiment(monkeypatch, cntext_mod=cntext_nan)
    assert _bare_sentiment_analyzer(mod_nan).calculate_semantic_similarity("甲", "乙") is None


@pytest.mark.parametrize("bad_pos,bad_neg", [(-1, 0), (0, -2), (True, 1), (0, False), (1.5, 0), (float("inf"), 0)])
def test_sentiment_calculate_polarity_rejects_invalid_counts(monkeypatch, bad_pos, bad_neg):
    mod = _load_sentiment(monkeypatch)
    analyzer = _bare_sentiment_analyzer(mod)
    with pytest.raises(ValueError):
        analyzer.calculate_polarity(bad_pos, bad_neg)


def test_sentiment_calculate_polarity_valid_counts(monkeypatch):
    mod = _load_sentiment(monkeypatch)
    analyzer = _bare_sentiment_analyzer(mod)
    assert analyzer.calculate_polarity(0, 0) == 0.0
    assert analyzer.calculate_polarity(3, 1) == 0.5
    assert analyzer.calculate_polarity(0, 2) == -1.0


def test_sentiment_trend_handles_epoch_ms_and_seconds(monkeypatch):
    mod = _load_sentiment(monkeypatch)
    analyzer = _bare_sentiment_analyzer(mod)

    # Epoch milliseconds (> 1e11)
    ms_df = pd.DataFrame(
        {
            "ts": [1704067200000, 1704153600000],  # 2024-01-01, 2024-01-02 UTC
            "sentiment": ["Positive", "Negative"],
            "polarity": [0.5, -0.5],
        }
    )
    ms_trend = analyzer.analyze_sentiment_trend(ms_df, time_column="ts", freq="D")
    assert ms_trend["ts"].dt.strftime("%Y-%m-%d").tolist() == ["2024-01-01", "2024-01-02"]

    # Epoch seconds (<= 1e11) with missing value (object dtype)
    s_df = pd.DataFrame(
        {
            "ts": [1704067200, None, 1704153600],
            "sentiment": ["Positive", "Neutral", "Negative"],
            "polarity": [0.5, 0.0, -0.5],
        }
    )
    s_trend = analyzer.analyze_sentiment_trend(s_df, time_column="ts", freq="D")
    assert s_trend["ts"].dt.strftime("%Y-%m-%d").tolist() == ["2024-01-01", "2024-01-02"]

    # Non-finite numeric timestamp must become NaT rather than crashing or corrupting unit inference
    inf_df = pd.DataFrame(
        {
            "ts": [1704067200000.0, float("inf")],
            "sentiment": ["Positive", "Neutral"],
            "polarity": [0.5, 0.0],
        }
    )
    inf_trend = analyzer.analyze_sentiment_trend(inf_df, time_column="ts", freq="D")
    assert inf_trend["ts"].dt.strftime("%Y-%m-%d").tolist() == ["2024-01-01"]


# ==================== evaluator.py ====================


def test_evaluator_drops_inf_instead_of_clipping(monkeypatch):
    _ev, evaluator = _load_evaluator(monkeypatch)
    df = _make_base_frame()
    extra = pd.DataFrame(
        {
            "title": ["inf_pol", "neg_inf_pol", "inf_sim", "neg_inf_sim"],
            "url": [f"https://example.invalid/x{i}" for i in range(4)],
            "category": ["news"] * 4,
            "sentiment": ["positive"] * 4,
            "polarity": [float("inf"), float("-inf"), 0.2, 0.2],
            "similarity": [0.3, 0.3, float("inf"), float("-inf")],
            "timestamp": pd.date_range("2026-01-02 09:00:00", periods=4, freq="h"),
        }
    )
    combined = pd.concat([df, extra], ignore_index=True)

    processed = evaluator._preprocess_data(combined)
    assert len(processed) == 5
    assert set(processed["title"]) == set(df["title"])

    # Direct helper calls must also exclude Inf/-Inf rather than clipping to 1.0
    only_inf = pd.DataFrame({"similarity": [float("inf"), float("-inf")], "category": ["news", "news"]})
    assert evaluator._calculate_content_diversity(only_inf) is None
    _exists, _sev, evidence = evaluator._detect_echo_chamber(only_inf)
    assert evidence["avg_similarity"] == 0.0

    # Content quality and quick dimension scores ignore Inf similarities (fall back to variety-only branch)
    mixed_inf = df.copy()
    mixed_inf.loc[:, "similarity"] = [float("inf"), float("-inf"), float("nan"), float("inf"), float("-inf")]
    q_score = evaluator._calculate_content_quality(mixed_inf)
    expected_variety_only = evaluator._calculate_content_quality(mixed_inf.drop(columns=["similarity"]))
    assert q_score == pytest.approx(expected_variety_only)

    quick_inf = evaluator._compute_quick_dimension_scores(mixed_inf)
    quick_no_sim = evaluator._compute_quick_dimension_scores(mixed_inf.drop(columns=["similarity"]))
    assert quick_inf["content_quality"] == pytest.approx(quick_no_sim["content_quality"])

    # get_visualization_data drops Inf rows and never emits histogram counts from Inf
    vis = evaluator.get_visualization_data(combined)
    assert sum(vis["similarity_histogram"].values()) == 5


def test_evaluator_empty_content_diversity_returns_none_without_mutable_cache(monkeypatch):
    _ev, evaluator = _load_evaluator(monkeypatch)
    assert not hasattr(evaluator, "_cache")

    empty_df = pd.DataFrame({"similarity": [np.nan, float("inf"), "bad"]})
    score, details = evaluator._calculate_content_diversity_with_details(empty_df)
    assert score is None
    assert evaluator._calculate_content_diversity(empty_df) is None
    assert details["avg_similarity"] is None
    assert details["duplicate_ratio"] is None
    assert details["cluster_count"] is None
    assert details["concentration"] is None
    assert details["similarity_distribution"] == []

    # _build_metrics with explicit None content diversity keeps None truthfully and _identify_risks handles it
    base = _make_base_frame()
    metrics = evaluator._build_metrics(
        processed_df=base,
        category_diversity_score=0.8,
        content_diversity_score=None,
        content_quality_score=0.7,
        sentiment_health_score=0.6,
        time_alloc={"time_allocation_score": 0.5},
        content_diversity_details=details,
    )
    assert metrics.diversity.content_diversity_score is None
    assert metrics.diversity.avg_similarity is None
    assert metrics.diversity.duplicate_ratio is None
    assert metrics.diversity.cluster_count is None
    assert evaluator._identify_risks(metrics) == []

    # Calling with valid data followed by empty data must not leak prior details
    valid_score, valid_details = evaluator._calculate_content_diversity_with_details(base)
    assert valid_score is not None and valid_details["avg_similarity"] is not None
    after_score, after_details = evaluator._calculate_content_diversity_with_details(empty_df)
    assert after_score is None and after_details["avg_similarity"] is None


# ==================== similarity.py ====================


def test_similarity_save_portable_model_atomic_private_and_cleanup(monkeypatch, tmp_path):
    sim_mod = _load_similarity(monkeypatch)
    sw = tmp_path / "sw.txt"
    sw.write_text("the\n", encoding="utf-8")
    analyzer = sim_mod.SimilarityAnalyzer(stopwords_path=str(sw), max_features=50)
    analyzer.fit(["alpha beta gamma", "beta gamma delta"])

    open_calls = []
    fsync_calls = []
    real_open = os.open
    real_fsync = os.fsync

    def spy_open(path, flags, mode=0o777):
        open_calls.append((Path(path), flags, mode))
        return real_open(path, flags, mode)

    def spy_fsync(fd):
        fsync_calls.append(fd)
        return real_fsync(fd)

    monkeypatch.setattr(sim_mod.os, "open", spy_open)
    monkeypatch.setattr(sim_mod.os, "fsync", spy_fsync)

    base = tmp_path / "model"
    meta_path, arrays_path = analyzer.save_portable_model(base)
    assert meta_path == tmp_path / "model.json"
    assert arrays_path == tmp_path / "model.npz"
    assert not (tmp_path / "model.npz.npz").exists()
    assert len(open_calls) == 2
    assert len(fsync_calls) == 2
    for tmp_file, flags, mode in open_calls:
        assert flags & os.O_EXCL
        assert mode == 0o600
        assert tmp_file.name.endswith(".tmp")
        assert not tmp_file.exists()

    # Verify temp files are cleaned up when json.dump fails
    def fail_dump(*_a, **_kw):
        raise RuntimeError("disk full")

    monkeypatch.setattr(sim_mod.json, "dump", fail_dump)
    with pytest.raises(RuntimeError, match="disk full"):
        analyzer.save_portable_model(tmp_path / "failed_model")
    assert list(tmp_path.glob("*.tmp")) == []
    assert not (tmp_path / "failed_model.json").exists()
    assert not (tmp_path / "failed_model.npz").exists()


def test_similarity_load_portable_model_rejects_non_finite_json_and_bad_vectorizer_params(
    monkeypatch, tmp_path
):
    vec_calls = []
    sim_mod = _load_similarity(monkeypatch, on_vectorizer_init=vec_calls.append)
    sw = tmp_path / "sw.txt"
    sw.write_text("the\n", encoding="utf-8")
    analyzer = sim_mod.SimilarityAnalyzer(stopwords_path=str(sw), max_features=50)
    analyzer.fit(["alpha beta gamma", "beta gamma delta"])
    base = tmp_path / "good"
    meta_path, arrays_path = analyzer.save_portable_model(base)
    good_meta = json.loads(meta_path.read_text(encoding="utf-8"))

    restored = sim_mod.SimilarityAnalyzer(stopwords_path=str(sw))
    vec_calls.clear()

    # Non-finite JSON constants must be rejected via parse_constant
    for bad_token in ("NaN", "Infinity", "-Infinity"):
        bad_base = tmp_path / f"nan_{bad_token.replace('-', 'neg')}"
        bad_base.with_suffix(".npz").write_bytes(arrays_path.read_bytes())
        bad_text = meta_path.read_text(encoding="utf-8").replace('"max_df": 1.0', f'"max_df": {bad_token}')
        bad_base.with_suffix(".json").write_text(bad_text, encoding="utf-8")
        assert restored.load_portable_model(bad_base) is False

    # Invalid vectorizer parameters rejected before TfidfVectorizer instantiation
    invalid_overrides = [
        {"min_df": True},
        {"min_df": 0},
        {"min_df": -0.1},
        {"min_df": 1.5},
        {"min_df": "1"},
        {"max_df": False},
        {"max_df": 0},
        {"max_df": 1.2},
        {"min_df": 0.8, "max_df": 0.2},
        {"min_df": 3, "max_df": 1},
        {"norm": "l3"},
        {"max_features": 0},
        {"max_features": True},
        {"lowercase": 1},
    ]
    for idx, override in enumerate(invalid_overrides):
        bad_meta = json.loads(json.dumps(good_meta))
        bad_meta["vectorizer_params"].update(override)
        bad_base = tmp_path / f"bad_param_{idx}"
        bad_base.with_suffix(".json").write_text(json.dumps(bad_meta), encoding="utf-8")
        bad_base.with_suffix(".npz").write_bytes(arrays_path.read_bytes())
        assert restored.load_portable_model(bad_base) is False, f"Expected rejection for {override}"
    assert vec_calls == []


def test_similarity_kmeans_validates_n_docs_and_n_clusters(monkeypatch, tmp_path):
    kmeans_n = []
    sim_mod = _load_similarity(monkeypatch, on_kmeans_init=kmeans_n.append)
    sw = tmp_path / "sw.txt"
    sw.write_text("", encoding="utf-8")
    analyzer = sim_mod.SimilarityAnalyzer(stopwords_path=str(sw), max_features=50)

    with pytest.raises(ValueError, match="at least 2 valid documents"):
        analyzer.cluster_texts(["only one valid doc", ""], method="kmeans")

    with pytest.raises(ValueError, match="integer"):
        analyzer.cluster_texts(["alpha beta", "gamma delta"], n_clusters=True, method="kmeans")

    with pytest.raises(ValueError, match="positive"):
        analyzer.cluster_texts(["alpha beta", "gamma delta"], n_clusters=0, method="kmeans")

    with pytest.raises(ValueError, match=r"\[1, 2\]"):
        analyzer.cluster_texts(["alpha beta", "gamma delta"], n_clusters=3, method="kmeans")

    labels = analyzer.cluster_texts(["alpha beta", "gamma delta"], n_clusters=None, method="kmeans")
    assert len(labels) == 2
    assert kmeans_n == [2]


def test_similarity_semantic_similarity_rejects_non_finite_vectors_and_denom(monkeypatch, tmp_path):
    sim_mod = _load_similarity(monkeypatch)
    sw = tmp_path / "sw.txt"
    sw.write_text("", encoding="utf-8")
    analyzer = sim_mod.SimilarityAnalyzer(stopwords_path=str(sw), use_word_vectors=False)
    analyzer.use_word_vectors = True
    analyzer.word_vectors = object()

    vectors = {
        "nan": np.array([float("nan"), 1.0]),
        "inf": np.array([float("inf"), 1.0]),
        "huge": np.array([1e200, 1e200]),
        "zero": np.array([0.0, 0.0]),
        "unit": np.array([1.0, 0.0]),
    }
    analyzer._text_to_vector = lambda text: vectors[text]

    assert analyzer.calculate_semantic_similarity("nan", "unit") is None
    assert analyzer.calculate_semantic_similarity("inf", "unit") is None
    assert analyzer.calculate_semantic_similarity("huge", "huge") is None
    assert analyzer.calculate_semantic_similarity("zero", "unit") == 0.0
    assert analyzer.calculate_semantic_similarity("unit", "unit") == pytest.approx(1.0)
