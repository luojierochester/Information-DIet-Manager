"""Regression tests for Fixer D security, label-order, and measurement-validity fixes."""
from contextlib import nullcontext
import importlib.util
import json
import logging
import math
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


def _load_classifier_module(monkeypatch, *, torch_mod=None, transformers_mod=None):
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("fixer-d-cls"))
    monkeypatch.setitem(sys.modules, "torch", torch_mod)
    monkeypatch.setitem(sys.modules, "transformers", transformers_mod)
    return _load_mod(monkeypatch, f"_fixer_d_classifier_{id(torch_mod)}", "classifier.py")


def _load_sentiment_module(monkeypatch, *, torch_mod=None, transformers_mod=None):
    _stub(monkeypatch, "jieba")
    _stub(monkeypatch, "yaml")
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("fixer-d-sent"))
    monkeypatch.setitem(sys.modules, "torch", torch_mod)
    monkeypatch.setitem(sys.modules, "transformers", transformers_mod)
    orig_find = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *a, **k: None if name == "cntext" else orig_find(name, *a, **k),
    )
    return _load_mod(monkeypatch, f"_fixer_d_sentiment_{id(torch_mod)}", "sentiment.py")


def test_classifier_domain_rules_are_hostname_anchored_and_longest_match_wins(monkeypatch):
    module = _load_classifier_module(monkeypatch)
    clf = module.ContentClassifier()

    cases = [
        # x.com must NOT match substring lookalikes, path/query mentions, or evil prefixes
        ("Browser", "https://www.firefox.com/en-US/", "", None),
        ("Cloud", "https://www.dropbox.com/home", "", None),
        ("Kernel", "https://www.linux.com/", "", None),
        ("Redirect", "https://example.invalid/x.com?ref=x.com", "", None),
        ("Spoof", "https://x.com.evil.invalid/", "", None),
        ("Post", "https://x.com/user/status/1", "", "Social"),
        ("Mobile", "https://mobile.x.com/home", "", "Social"),
        # ft.com must NOT match microsoft.com / ubisoft.com
        ("OS", "https://www.microsoft.com/", "", None),
        ("Games", "https://www.ubisoft.com/", "", None),
        ("Markets", "https://www.ft.com/content/123", "", "News"),
        # mail.qq.com (Tools) must NOT be shadowed by qq.com (Social)
        ("QQ Mail", "https://mail.qq.com/cgi-bin/frame_html", "", "Tools"),
        ("Qzone", "https://qzone.qq.com/123", "", "Social"),
        # google.com/search must anchor path boundary
        ("Search", "https://www.google.com/search?q=x.com", "", "Tools"),
        ("Other", "https://www.google.com/searchbox", "", None),
        # Title domain mentions follow the same rules
        ("在 mail.qq.com 查信", "https://example.invalid/", "", "Tools"),
        ("看看 microsoft.com 公告", "https://example.invalid/", "", None),
        ("在 x.com 看到的帖子", "https://example.invalid/", "", "Social"),
    ]
    df = pd.DataFrame(
        [{"title": t, "url": u, "analysis_text": b} for t, u, b, _ in cases]
    )
    expected = [exp or "Other" for _, _, _, exp in cases]
    single = [clf.predict_by_rules(t, u, b) or "Other" for t, u, b, _ in cases]
    batch = clf.batch_predict(df)["category"].tolist()
    assert single == expected
    assert batch == expected


def test_classifier_onnx_default_label_order_matches_training_and_resets_stale_backends(monkeypatch, tmp_path):
    captured = {}

    class FakeTensor:
        def __init__(self, data):
            self.arr = np.asarray(data, dtype=float)

        def to(self, _dev):
            return self

        def all(self, dim=-1):
            return FakeTensor(np.all(self.arr, axis=dim))

        def detach(self):
            return self

        def cpu(self):
            return self

        def tolist(self):
            return self.arr.tolist()

    class FakeTorch:
        cuda = types.SimpleNamespace(is_available=lambda: False)

        @staticmethod
        def device(v):
            return v

        @staticmethod
        def no_grad():
            return lambda fn: fn

        @staticmethod
        def isfinite(t):
            return FakeTensor(np.isfinite(t.arr))

        @staticmethod
        def softmax(t, dim=-1):
            shifted = t.arr - np.max(t.arr, axis=dim, keepdims=True)
            e = np.exp(shifted)
            return FakeTensor(e / np.sum(e, axis=dim, keepdims=True))

        @staticmethod
        def max(t, dim=-1):
            return FakeTensor(np.max(t.arr, axis=dim)), FakeTensor(np.argmax(t.arr, axis=dim).astype(int))

    class FakeModel:
        config = types.SimpleNamespace(label2id={"News": 0}, id2label={0: "News"})

        @classmethod
        def from_pretrained(cls, source, **kwargs):
            captured["model_kwargs"] = kwargs
            return cls()

        def to(self, _dev):
            return self

        def eval(self):
            return self

        def __call__(self, **_kwargs):
            return types.SimpleNamespace(logits=FakeTensor([[float("nan"), 1.0], [0.0, 10.0]]))

    class FakeTokenizer:
        @classmethod
        def from_pretrained(cls, source, **kwargs):
            captured["tok_kwargs"] = kwargs
            return cls()

        def __call__(self, texts, **_kwargs):
            return {"input_ids": FakeTensor([[1]] * len(texts))}

    transformers_stub = types.SimpleNamespace(
        AutoModelForSequenceClassification=FakeModel,
        AutoTokenizer=FakeTokenizer,
    )
    module = _load_classifier_module(monkeypatch, torch_mod=FakeTorch, transformers_mod=transformers_stub)

    # Intercept dynamic import of src/hyh/local_inference.py to verify default_id2label.
    li_stub = types.ModuleType("_idm_local_inference")

    class FakeOnnx:
        def __init__(self, _path, default_id2label=None, max_length=128):
            captured["onnx_default_id2label"] = dict(default_id2label or {})
            self.id2label = dict(default_id2label or {})

        def predict_batch(self, texts, batch_size=8):
            return [("Learning", float("nan"), {"Learning": float("nan")}) for _ in texts]

    li_stub.OnnxSequenceClassifier = FakeOnnx
    orig_spec = importlib.util.spec_from_file_location
    orig_mod = importlib.util.module_from_spec
    monkeypatch.setattr(
        importlib.util,
        "spec_from_file_location",
        lambda name, path, *a, **k: types.SimpleNamespace(name=name, loader=types.SimpleNamespace(exec_module=lambda m: None))
        if name == "_idm_local_inference"
        else orig_spec(name, path, *a, **k),
    )
    monkeypatch.setattr(
        importlib.util,
        "module_from_spec",
        lambda spec: li_stub if getattr(spec, "name", None) == "_idm_local_inference" else orig_mod(spec),
    )

    onnx_dir = tmp_path / "onnx_cls"
    onnx_dir.mkdir()
    (onnx_dir / "model.onnx").write_bytes(b"synthetic")

    pt_dir = tmp_path / "pt_cls"
    pt_dir.mkdir()
    (pt_dir / "label2id.json").write_text(json.dumps({"Learning": 0, "News": 1}), encoding="utf-8")
    (pt_dir / "id2label.json").write_text(json.dumps({"0": "Learning", "1": "News"}), encoding="utf-8")

    clf = module.ContentClassifier()
    assert clf.load_model(str(onnx_dir)) is True
    assert captured["onnx_default_id2label"] == {
        0: "Entertainment",
        1: "Learning",
        2: "News",
        3: "Other",
        4: "Shopping",
        5: "Social",
        6: "Tools",
    }
    # ONNX NaN confidence/dist rejected instead of trusted
    assert clf.predict_texts(["hello"], return_confidence=True) == (["Other"], [0.0])

    # Sequential load of PyTorch model must clear stale _onnx_classifier and use safe defaults
    assert clf.load_model(str(pt_dir)) is True
    assert clf._onnx_classifier is None
    assert clf.model is not None
    assert captured["tok_kwargs"] == {"local_files_only": True, "trust_remote_code": False}
    assert captured["model_kwargs"] == {
        "local_files_only": True,
        "trust_remote_code": False,
        "use_safetensors": True,
    }
    # NaN logits row rejected cleanly instead of returning class 0 ("Learning")
    labels, confs = clf.predict_texts(["bad", "good"], return_confidence=True)
    assert labels == ["Other", "News"]
    assert confs[0] == 0.0 and math.isfinite(confs[1]) and confs[1] > 0.99

    # Sequential load back to ONNX clears stale PyTorch backend
    assert clf.load_model(str(onnx_dir)) is True
    assert clf.model is None and clf.tokenizer is None

    # Failed load clears stale backend too
    assert clf.load_model(str(tmp_path / "missing")) is False
    assert clf._onnx_classifier is None and clf.model is None


def test_classifier_train_validation_ceil_steps_and_refuse_save(monkeypatch, tmp_path):
    calls = []
    scheduler_steps = {}
    helper = _load_mod(monkeypatch, "_hf_cache_fd", ALGORITHMS / "utils" / "hf_cache.py")
    _stub(monkeypatch, "utils", __path__=[str(ALGORITHMS / "utils")])
    monkeypatch.setitem(sys.modules, "utils.hf_cache", helper)
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("fixer-d-ct"))
    _stub(monkeypatch, "classifier", ContentClassifier=object)
    _stub(monkeypatch, "sklearn")
    _stub(
        monkeypatch,
        "sklearn.metrics",
        accuracy_score=lambda *a: 1.0,
        classification_report=lambda *a, **k: "",
        f1_score=lambda *a, **k: 1.0,
    )
    _stub(monkeypatch, "sklearn.model_selection", train_test_split=object)

    class FakeParam:
        pass

    class FakeLoss:
        def __init__(self, v):
            self.v = v

        def __truediv__(self, other):
            return FakeLoss(self.v / other)

        def item(self):
            return self.v

    class FakeScaler:
        def __init__(self, enabled=False):
            pass

        def scale(self, loss):
            return types.SimpleNamespace(backward=lambda: None)

        def step(self, _opt):
            pass

        def update(self):
            pass

    class FakeModel:
        @classmethod
        def from_pretrained(cls, source, **kwargs):
            calls.append(("model", kwargs))
            return cls()

        def to(self, _d):
            return self

        def parameters(self):
            return [FakeParam()]

        def train(self):
            pass

        def eval(self):
            pass

        def state_dict(self):
            return {}

        def load_state_dict(self, _sd):
            pass

        def __call__(self, **_b):
            return types.SimpleNamespace(loss=FakeLoss(float("nan")))

    class FakeTok:
        @classmethod
        def from_pretrained(cls, source, **kwargs):
            calls.append(("tok", kwargs))
            return cls()

    class FakeLoader:
        def __init__(self, dataset, **_k):
            self.dataset = dataset

        def __len__(self):
            return 5  # ceil(5 / 4) * 2 == 4 (old floor formula gave 2)

        def __iter__(self):
            for _ in range(5):
                yield {"input_ids": types.SimpleNamespace(to=lambda _d: None)}

    torch_stub = _stub(
        monkeypatch,
        "torch",
        Tensor=object,
        device=lambda v: types.SimpleNamespace(type=v),
        cuda=types.SimpleNamespace(
            is_available=lambda: False,
            amp=types.SimpleNamespace(GradScaler=FakeScaler, autocast=lambda enabled=False: nullcontext()),
        ),
        no_grad=lambda: lambda fn: fn,
    )
    _stub(monkeypatch, "torch.optim", AdamW=lambda *a, **k: types.SimpleNamespace(zero_grad=lambda: None))
    _stub(monkeypatch, "torch.utils")
    _stub(monkeypatch, "torch.utils.data", DataLoader=FakeLoader, Dataset=object)

    def capture_scheduler(_opt, num_warmup_steps, num_training_steps):
        scheduler_steps["warmup"] = num_warmup_steps
        scheduler_steps["total"] = num_training_steps
        return types.SimpleNamespace(step=lambda: None)

    _stub(
        monkeypatch,
        "transformers",
        AutoModelForSequenceClassification=FakeModel,
        AutoTokenizer=FakeTok,
        DataCollatorWithPadding=lambda **k: None,
        get_linear_schedule_with_warmup=capture_scheduler,
    )
    _stub(monkeypatch, "huggingface_hub", snapshot_download=None)
    ct = _load_mod(monkeypatch, "_fixer_d_classifier_train", "classifier_train.py")

    local_model = tmp_path / "local"
    local_model.mkdir()

    # Incompatible monitor/mode rejected
    with pytest.raises(ValueError, match="early_stopping_mode"):
        ct.TransformerTrainer(
            {"a": 0, "b": 1},
            ct.TransformerTrainingConfig(
                pretrained_model_name=str(local_model),
                monitor="val_loss",
                early_stopping_mode="max",
            ),
        )

    trainer = ct.TransformerTrainer(
        {"a": 0, "b": 1},
        ct.TransformerTrainingConfig(
            pretrained_model_name=str(local_model),
            monitor="val_loss",
            early_stopping_mode="min",
            num_epochs=2,
            gradient_accumulation_steps=4,
        ),
    )
    assert any(kind == "model" and kw.get("use_safetensors") is True and kw.get("trust_remote_code") is False for kind, kw in calls)
    assert any(kind == "tok" and kw.get("local_files_only") is True and kw.get("trust_remote_code") is False for kind, kw in calls)

    # Save refused when no valid checkpoint exists
    with pytest.raises(RuntimeError, match="refusing to save"):
        trainer.save(str(tmp_path / "out"))

    # Non-finite training loss aborted before checkpointing, and ceil step count used
    with pytest.raises(RuntimeError, match="Non-finite training loss"):
        trainer.train(
            [{"text": "hello", "label": "a"}] * 5,
            [{"text": "world", "label": "b"}],
        )
    assert scheduler_steps["total"] == 4


def test_sentiment_train_safetensors_unscale_order_and_path_traversal(monkeypatch, tmp_path):
    events = []
    model_kwargs_seen = {}
    helper = _load_mod(monkeypatch, "_hf_cache_fd_st", ALGORITHMS / "utils" / "hf_cache.py")
    _stub(monkeypatch, "utils", __path__=[str(ALGORITHMS / "utils")])
    monkeypatch.setitem(sys.modules, "utils.hf_cache", helper)
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("fixer-d-st"))
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    _stub(
        monkeypatch,
        "sklearn.metrics",
        accuracy_score=lambda *a: 1.0,
        classification_report=lambda *a, **k: "",
        confusion_matrix=lambda *a, **k: np.zeros((2, 2)),
        precision_recall_fscore_support=lambda *a, **k: (1.0, 1.0, 1.0, None),
    )
    _stub(monkeypatch, "sklearn.model_selection", train_test_split=object)
    _stub(monkeypatch, "sklearn")

    class FakeArr:
        def __init__(self, v):
            self.v = v

        def to(self, _d):
            return self

        def detach(self):
            return self

        def cpu(self):
            return self

        def tolist(self):
            return [0]

    class FakeLoss:
        def item(self):
            return 0.1

    class FakeScaler:
        def __init__(self, *_a, **_k):
            pass

        def scale(self, _loss):
            return types.SimpleNamespace(backward=lambda: events.append("backward"))

        def unscale_(self, _opt):
            events.append("unscale")

        def step(self, _opt):
            events.append("step")

        def update(self):
            events.append("update")

    class FakeBert:
        @classmethod
        def from_pretrained(cls, _src, **kwargs):
            model_kwargs_seen.update(kwargs)
            return cls()

        def to(self, _d):
            return self

        def train(self):
            pass

        def eval(self):
            pass

        def parameters(self):
            return []

        def state_dict(self):
            return {}

        def load_state_dict(self, _s):
            pass

        def save_pretrained(self, _d):
            pass

        def __call__(self, **_k):
            return types.SimpleNamespace(logits=FakeArr([0.1, 0.9]))

    class FakeTok:
        @classmethod
        def from_pretrained(cls, _src, **_k):
            return cls()

        def save_pretrained(self, _d):
            pass

    class FakeLoader:
        def __init__(self, *_a, **_k):
            pass

        def __len__(self):
            return 1

        def __iter__(self):
            yield {"input_ids": FakeArr([1]), "attention_mask": FakeArr([1]), "label": FakeArr([0])}

    torch_stub = _stub(
        monkeypatch,
        "torch",
        Tensor=object,
        device=lambda v: types.SimpleNamespace(type=v),
        cuda=types.SimpleNamespace(is_available=lambda: False),
        amp=types.SimpleNamespace(
            GradScaler=FakeScaler,
            autocast=lambda *_a, **_k: nullcontext(),
        ),
        inference_mode=lambda: nullcontext(),
        argmax=lambda *_a, **_k: FakeArr([0]),
        manual_seed=lambda *_a: None,
    )
    torch_nn = _stub(
        monkeypatch,
        "torch.nn",
        functional=types.SimpleNamespace(cross_entropy=lambda *_a, **_k: FakeLoss()),
        utils=types.SimpleNamespace(clip_grad_norm_=lambda *_a, **_k: events.append("clip")),
    )
    torch_stub.nn = torch_nn
    _stub(monkeypatch, "torch.nn.functional", cross_entropy=lambda *_a, **_k: FakeLoss())
    _stub(
        monkeypatch,
        "torch.optim",
        AdamW=lambda *_a, **_k: types.SimpleNamespace(
            zero_grad=lambda **_k: None,
            param_groups=[{"lr": 1e-5}],
        ),
    )
    _stub(monkeypatch, "torch.utils")
    _stub(monkeypatch, "torch.utils.data", DataLoader=FakeLoader, Dataset=object)
    _stub(
        monkeypatch,
        "transformers",
        BertForSequenceClassification=FakeBert,
        BertTokenizer=FakeTok,
        get_linear_schedule_with_warmup=lambda *_a, **_k: types.SimpleNamespace(step=lambda: None),
    )
    _stub(monkeypatch, "huggingface_hub", snapshot_download=None)
    st = _load_mod(monkeypatch, "_fixer_d_sentiment_train", "sentiment_train.py")

    local_model = tmp_path / "base"
    local_model.mkdir()
    trainer = st.SentimentTrainer(st.TrainConfig(model_name=str(local_model), epochs=1, model_output_name="../escape"))
    df = pd.DataFrame({"text": ["hello"], "sentiment": ["Positive"]})
    trainer.train(df, df)

    assert model_kwargs_seen["use_safetensors"] is True
    assert model_kwargs_seen["trust_remote_code"] is False
    assert events.index("unscale") < events.index("clip") < events.index("step")

    for bad_name in ("../escape", "..", ".", "", str(tmp_path / "abs")):
        trainer.config.model_output_name = bad_name
        with pytest.raises(ValueError, match="model_output_name"):
            trainer.save_artifacts(str(tmp_path / "out"), {}, {})


def test_sentiment_backend_reset_metadata_order_pickle_suffix_and_nan_rejection(monkeypatch, tmp_path):
    calls = []

    class FakeBert:
        @classmethod
        def from_pretrained(cls, _src, **kwargs):
            calls.append(("bert_model", kwargs))
            return cls()

        def to(self, _d):
            return self

    class FakeTok:
        @classmethod
        def from_pretrained(cls, _src, **kwargs):
            calls.append(("bert_tok", kwargs))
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
    module = _load_sentiment_module(monkeypatch, torch_mod=torch_stub, transformers_mod=transformers_stub)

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
    analyzer._onnx_sentiment = object()
    analyzer.cntext_backend = module.CntextSentimentBackend(analyzer)
    analyzer.model_backend = module.ModelBackend(analyzer)
    analyzer.predict_by_cntext = lambda _t: {"sentiment_valid": False}

    # Incompatible api_version must fail BEFORE calling from_pretrained
    bad_dir = tmp_path / "bad_bert"
    bad_dir.mkdir()
    (bad_dir / "config.json").write_text("{}", encoding="utf-8")
    (bad_dir / "metadata.json").write_text(json.dumps({"api_version": "999.0"}), encoding="utf-8")
    assert analyzer.load_model(str(bad_dir)) is False
    assert calls == []
    assert analyzer._onnx_sentiment is None

    # Compatible BERT load uses safe flags and clears stale ONNX state
    good_dir = tmp_path / "good_bert"
    good_dir.mkdir()
    (good_dir / "config.json").write_text("{}", encoding="utf-8")
    (good_dir / "metadata.json").write_text(json.dumps({"api_version": "1.0"}), encoding="utf-8")
    analyzer._onnx_sentiment = object()
    assert analyzer.load_model(str(good_dir)) is True
    assert analyzer._onnx_sentiment is None
    assert calls[0][1] == {"local_files_only": True, "trust_remote_code": False, "use_safetensors": True}
    assert calls[1][1] == {"local_files_only": True, "trust_remote_code": False}

    # Arbitrary non-.pkl file must NOT be passed to pickle.load
    arbitrary = tmp_path / "model.bin"
    arbitrary.write_bytes(b"not-a-pickle")
    assert analyzer.load_model(str(arbitrary)) is False
    assert analyzer.bert_model is None

    # NaN probabilities in ONNX fallback must NOT clamp to +1.0
    class NanOnnx:
        def predict_batch(self, _texts):
            return [("Positive", 0.9, {"Positive": float("nan"), "Negative": 0.0})]

    analyzer._onnx_sentiment = NanOnnx()
    out = analyzer.predict("synthetic", use_custom_model=True)
    assert out["sentiment_valid"] is False
    assert out["polarity"] is None


def test_hit_stopwords_cleaned_and_deduplicated():
    sw_path = ALGORITHMS / "rules" / "hit_stopwords.txt"
    lines = [line.strip() for line in sw_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    removed = {
        "别", "不怕", "不如", "恰恰相反", "反过来", "但", "但是", "然而", "可是", "虽然",
        "极了", "！", "？", "?", "ｎｇ昉", "ＺＸＦＩＴＬ", "元／吨", "\u0412",
    }
    assert not (set(lines) & removed)
    assert len(lines) == len(set(lines))


def test_evaluator_session_duration_config_validation_and_quick_time_score(monkeypatch):
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("fixer-d-eval"))
    _stub(monkeypatch, "sentiment", SentimentAnalyzer=object)
    _stub(monkeypatch, "classifier", ContentClassifier=object)
    _stub(monkeypatch, "similarity", SimilarityAnalyzer=object)
    _load_mod(monkeypatch, "markdown_builder", "markdown_builder.py")
    ev = _load_mod(monkeypatch, "_fixer_d_evaluator", "evaluator.py")

    evaluator = ev.InformationQualityEvaluator(
        sentiment_analyzer=object(), content_classifier=object(), similarity_analyzer=object()
    )

    # Unsorted two 10-minute sessions separated by an 8-hour gap -> avg duration must be 10 min, not 490 min
    ts = pd.to_datetime([
        "2026-01-01 09:00:00",
        "2026-01-01 09:10:00",
        "2026-01-01 17:10:00",
        "2026-01-01 17:20:00",
        "2026-01-01 09:05:00",
    ])
    frame = pd.DataFrame({
        "title": [f"t{i}" for i in range(5)],
        "url": [f"https://example.invalid/{i}" for i in range(5)],
        "category": ["learning"] * 5,
        "sentiment": ["neutral"] * 5,
        "polarity": [0.0] * 5,
        "similarity": [0.9] * 5,
        "timestamp": ts,
    })
    alloc = evaluator._analyze_time_allocation(frame)
    assert alloc["avg_session_duration"] == pytest.approx(10.0)
    assert alloc["fragmentation_score"] == pytest.approx(2.0 / 3.0)

    # update_config accepts its own defaults (including 1.0, 2.0, 3.0 hours)
    evaluator.update_config({"thresholds": dict(ev.DEFAULT_THRESHOLDS)})
    evaluator.update_config({"thresholds": {"time_waste_late_night_warning_hours": 24.0}})
    for bad in (25.0, float("nan"), float("inf"), True):
        with pytest.raises((TypeError, ValueError)):
            evaluator.update_config({"thresholds": {"time_waste_late_night_warning_hours": bad}})
    with pytest.raises(ValueError):
        evaluator.update_config({"min_records": True})
    with pytest.raises(TypeError):
        evaluator.update_config({
            "weights": {"diversity": True, "sentiment_health": 1, "content_quality": 1, "time_allocation": 1}
        })

    # quick_evaluate must NOT report 1 - avg_similarity as time_allocation when timestamps are absent
    no_ts_frame = frame.drop(columns=["timestamp"])
    quick_no_ts = evaluator.quick_evaluate(no_ts_frame)
    assert quick_no_ts["dimension_scores"]["time_allocation"] is None

    # With timestamps, quick_evaluate uses the real time allocation score
    quick_with_ts = evaluator.quick_evaluate(frame)
    assert quick_with_ts["dimension_scores"]["time_allocation"] == pytest.approx(
        round(alloc["time_allocation_score"] * 100, 2)
    )


def test_similarity_atomic_fit_allowlist_and_nan_edit(monkeypatch):
    _stub(monkeypatch, "jieba")
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("fixer-d-sim"))
    _stub(monkeypatch, "sklearn")
    _stub(monkeypatch, "sklearn.feature_extraction")
    _stub(monkeypatch, "sklearn.feature_extraction.text", TfidfVectorizer=object)
    _stub(monkeypatch, "sklearn.metrics")
    _stub(monkeypatch, "sklearn.metrics.pairwise", linear_kernel=lambda *_a: None)
    _stub(monkeypatch, "sklearn.cluster", KMeans=object, DBSCAN=object, MiniBatchKMeans=object)
    sim_mod = _load_mod(monkeypatch, "_fixer_d_similarity", "similarity.py")

    analyzer = sim_mod.SimilarityAnalyzer.__new__(sim_mod.SimilarityAnalyzer)
    analyzer._doc_indices = [0]
    analyzer.documents = ["old"]
    analyzer.tfidf_matrix = "OLD_MATRIX"

    def fail_fit(_docs):
        raise ValueError("empty vocabulary")

    analyzer.vectorizer = types.SimpleNamespace(fit_transform=fail_fit)
    with pytest.raises(ValueError, match="empty vocabulary"):
        analyzer.fit(["new"])
    assert analyzer._doc_indices == [0]
    assert analyzer.documents == ["old"]
    assert analyzer.tfidf_matrix == "OLD_MATRIX"

    stats = analyzer.get_similarity_statistics(
        pd.DataFrame({
            "similarity_to_previous": [np.nan, 0.4, 0.6],
            "similarity_valid": [False, True, True],
            "similarity_note": ["a", "b", "c"],
        })
    )
    assert list(stats.keys()) == ["similarity_to_previous"]
    assert stats["similarity_to_previous"]["mean"] == 0.5

    assert analyzer.calculate_edit_similarity(float("nan"), float("nan")) == 0.0
    assert analyzer.calculate_edit_similarity(float("nan"), "nan") == 0.0


def test_markdown_builder_nan_status_local_badge_and_escaping(monkeypatch):
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("fixer-d-md"))
    md_mod = _load_mod(monkeypatch, "_fixer_d_markdown", "markdown_builder.py")

    gen = md_mod.ReportMarkdownGenerator()
    assert gen._get_score_status(float("nan")) == "未知 ⚪"
    assert gen._get_score_status(float("inf")) == "未知 ⚪"
    assert "N/A" in gen.md.add_progress_bar(float("nan"), 100)
    assert "█" not in gen.md.add_progress_bar(float("nan"), 100)

    badge = gen.md.add_badge("<img src=x>", "<b>ok</b>", "green")
    assert "shields.io" not in badge
    assert "<img" not in badge and "&lt;img" in badge

    payload = "<script>x</script>\n- injected"
    gen._add_sentiment_metrics(types.SimpleNamespace(
        positive_ratio=0.5,
        neutral_ratio=0.5,
        negative_ratio=0.0,
        polarity_mean=0.1,
        polarity_std=0.2,
        extreme_emotion_count=0,
        emotion_distribution={payload: 3},
    ))
    gen._add_risk_detail(types.SimpleNamespace(
        risk_type=types.SimpleNamespace(value=payload),
        severity=4,
        brief_description=payload,
        detailed_description=payload,
        evidence=types.SimpleNamespace(key_statistics={payload: payload, "nan_val": float("nan")}),
        impact_analysis=payload,
        suggestions=[payload],
    ))
    gen._add_recommendation_detail(types.SimpleNamespace(
        action=payload,
        difficulty=types.SimpleNamespace(value=payload),
        reason=payload,
        expected_improvement=0.2,
    ), 1)
    gen._add_trend_analysis(types.SimpleNamespace(
        trend_analysis=types.SimpleNamespace(
            historical_comparison=types.SimpleNamespace(
                comparison_period=payload,
                metric_changes={payload: 5.0},
                improvement_trends=[payload],
                deterioration_trends=[payload],
            ),
            milestones=None,
        )
    ))
    built = gen.md.build()
    assert "<script>" not in built
    assert "\n- injected" not in built
    assert "&lt;script&gt;" in built


def test_evaluator_weight_overflow_single_row_fragmentation_and_founding_principle(monkeypatch):
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("polish3-eval"))
    _stub(monkeypatch, "sentiment", SentimentAnalyzer=object)
    _stub(monkeypatch, "classifier", ContentClassifier=object)
    _stub(monkeypatch, "similarity", SimilarityAnalyzer=object)
    _load_mod(monkeypatch, "markdown_builder", "markdown_builder.py")
    ev = _load_mod(monkeypatch, "_polish3_evaluator", "evaluator.py")

    evaluator = ev.InformationQualityEvaluator(
        sentiment_analyzer=object(), content_classifier=object(), similarity_analyzer=object()
    )

    # 1) 1e308 weight sum overflows float64 -> must raise ValueError instead of silently zeroing weights
    with pytest.raises(ValueError, match="有限正数"):
        evaluator.update_config({
            "weights": {
                "diversity": 1e308,
                "sentiment_health": 1e308,
                "content_quality": 1e308,
                "time_allocation": 1e308,
            }
        })

    # 2) Fewer than 2 timestamped rows must return None for fragmentation_score and avg_session_duration
    single_row = pd.DataFrame({
        "title": ["only"],
        "url": ["https://example.invalid/0"],
        "category": ["learning"],
        "sentiment": ["neutral"],
        "polarity": [0.0],
        "similarity": [0.2],
        "timestamp": pd.to_datetime(["2026-01-01 10:00:00"]),
    })
    alloc = evaluator._analyze_time_allocation(single_row)
    assert alloc["fragmentation_score"] is None
    assert alloc["avg_session_duration"] is None
    assert math.isfinite(alloc["time_allocation_score"])
    assert 0.0 <= alloc["time_allocation_score"] <= 1.0

    # 3) Topic-neutrality (Founding Principle): learning vs entertainment with identical signals score identically
    ts = pd.date_range("2026-01-01 10:00:00", periods=5, freq="5min")
    learning_df = pd.DataFrame({
        "title": [f"item {i}" for i in range(5)],
        "url": [f"https://example.invalid/{i}" for i in range(5)],
        "category": ["learning"] * 5,
        "sentiment": ["positive"] * 5,
        "polarity": [0.4] * 5,
        "similarity": [0.2] * 5,
        "timestamp": ts,
    })
    ent_df = learning_df.assign(category=["entertainment"] * 5)

    assert evaluator._calculate_content_quality(learning_df) == pytest.approx(
        evaluator._calculate_content_quality(ent_df)
    )
    assert evaluator.quick_evaluate(learning_df)["dimension_scores"]["content_quality"] == pytest.approx(
        evaluator.quick_evaluate(ent_df)["dimension_scores"]["content_quality"]
    )

    # Neutral/positive entertainment must NOT be flagged as toxic content
    exists, severity, examples = evaluator._detect_toxic_content(ent_df)
    assert exists is False
    assert severity == 0.0
    assert examples == []

    # Preachy legacy risk labels must be gone from RiskType enum values
    labels = {rt.value for rt in ev.RiskType}
    assert not (labels & {"信息毒品", "过度娱乐", "时间浪费"})

    # Risk generation with None fragmentation_score must not crash
    report = evaluator.evaluate(ent_df)
    report.metrics.time_allocation.fragmentation_score = None
    alerts = evaluator._identify_risks(report.metrics)
    assert all("信息毒品" not in a.brief_description and "信息毒品" not in a.detailed_description for a in alerts)


def test_markdown_builder_bool_width_overflow_nan_changes_and_missing_metrics(monkeypatch):
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("polish3-md"))
    md_mod = _load_mod(monkeypatch, "_polish3_markdown", "markdown_builder.py")
    gen = md_mod.ReportMarkdownGenerator()

    # Reject booleans on score, value, max_value, width
    assert gen._get_score_status(True) == "未知 ⚪"
    assert gen._get_score_status(False) == "未知 ⚪"
    assert "N/A" in gen.md.add_progress_bar(True, 100)
    assert "N/A" in gen.md.add_progress_bar(50, True)
    assert "N/A" in gen.md.add_progress_bar(50, 100, width=True)

    # Reject max_value <= 0 and non-finite inputs
    assert "N/A" in gen.md.add_progress_bar(50, 0)
    assert "N/A" in gen.md.add_progress_bar(50, -10)
    assert "N/A" in gen.md.add_progress_bar(float("inf"), 100)

    # Clamp width to [1, 100]
    narrow = gen.md.add_progress_bar(50, 100, width=-5)
    assert narrow.startswith("`") and len(narrow.split("`")[1]) == 1
    wide = gen.md.add_progress_bar(50, 100, width=999)
    assert len(wide.split("`")[1]) == 100

    # Format huge finite values with scientific notation instead of 309 digits
    huge = gen.md.add_progress_bar(1e308, 100)
    assert "e+308" in huge

    # Trend changes & milestones must never print nan%/inf or crash on None/bool
    gen._add_trend_analysis(types.SimpleNamespace(
        trend_analysis=types.SimpleNamespace(
            historical_comparison=types.SimpleNamespace(
                comparison_period="上周",
                metric_changes={
                    "nan_m": float("nan"),
                    "inf_m": float("inf"),
                    "none_m": None,
                    "bool_m": True,
                    "zero_m": 0.0,
                },
                improvement_trends=[],
                deterioration_trends=[],
            ),
            milestones=types.SimpleNamespace(
                best_performance_date=pd.Timestamp("2026-01-01"),
                best_performance_score=None,
                worst_performance_date=pd.Timestamp("2026-01-02"),
                worst_performance_score=float("nan"),
            ),
        )
    ))
    built = gen.md.build()
    assert "nan%" not in built.lower()
    assert "inf%" not in built.lower()
    assert "N/A" in built

    # Missing time allocation fields (None) must render cleanly
    gen.md.lines.clear()
    gen._add_time_allocation_metrics(types.SimpleNamespace(
        time_allocation_score=0.8,
        avg_session_duration=None,
        fragmentation_score=None,
        peak_hour_efficiency=0.5,
        low_efficiency_duration=0.0,
        late_night_entertainment_duration=0.0,
    ))
    assert "N/A" in gen.md.build()

    # Key findings skip None/NaN/bool dimensions cleanly
    findings = gen._generate_key_findings(types.SimpleNamespace(
        health_status=types.SimpleNamespace(level=types.SimpleNamespace(value="一般"), score=None),
        metrics=types.SimpleNamespace(
            diversity=types.SimpleNamespace(category_diversity_score=0.6),
            sentiment_health=types.SimpleNamespace(sentiment_health_score=float("nan")),
            content_quality=types.SimpleNamespace(content_quality_score=True),
            time_allocation=types.SimpleNamespace(time_allocation_score=None),
        ),
        risk_alerts=[],
        recommendations=None,
    ))
    assert any("N/A" in f for f in findings)
    assert any("多样性" in f for f in findings)


def test_classifier_train_bool_config_and_partial_grad_accum_scaling(monkeypatch, tmp_path):
    divisors = []
    helper = _load_mod(monkeypatch, "_hf_cache_p3_ct", ALGORITHMS / "utils" / "hf_cache.py")
    _stub(monkeypatch, "utils", __path__=[str(ALGORITHMS / "utils")])
    monkeypatch.setitem(sys.modules, "utils.hf_cache", helper)
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("polish3-ct"))
    _stub(monkeypatch, "classifier", ContentClassifier=object)
    _stub(monkeypatch, "sklearn")
    _stub(
        monkeypatch,
        "sklearn.metrics",
        accuracy_score=lambda *a: 1.0,
        classification_report=lambda *a, **k: "",
        f1_score=lambda *a, **k: 1.0,
    )
    _stub(monkeypatch, "sklearn.model_selection", train_test_split=object)

    class FakeLoss:
        def __init__(self, v):
            self.v = v

        def __truediv__(self, other):
            divisors.append(other)
            return FakeLoss(self.v / other)

        def item(self):
            return self.v

    class FakeScaler:
        def __init__(self, enabled=False):
            pass

        def scale(self, _loss):
            return types.SimpleNamespace(backward=lambda: None)

        def step(self, _opt):
            pass

        def update(self):
            pass

    class FakeModel:
        @classmethod
        def from_pretrained(cls, source, **kwargs):
            return cls()

        def to(self, _d):
            return self

        def parameters(self):
            return []

        def train(self):
            pass

        def eval(self):
            pass

        def state_dict(self):
            return {}

        def load_state_dict(self, _sd):
            pass

        def __call__(self, **b):
            if "labels" in b:
                return types.SimpleNamespace(loss=FakeLoss(1.0), logits=types.SimpleNamespace(detach=lambda: types.SimpleNamespace(cpu=lambda: types.SimpleNamespace(tolist=lambda: [0]))))
            return types.SimpleNamespace(loss=FakeLoss(1.0))

    class FakeTok:
        @classmethod
        def from_pretrained(cls, source, **kwargs):
            return cls()

    class FakeLoader:
        def __init__(self, dataset, **_k):
            self.n = len(dataset)

        def __len__(self):
            return self.n

        def __iter__(self):
            for _ in range(self.n):
                yield {"input_ids": types.SimpleNamespace(to=lambda _d: None)}

    _stub(
        monkeypatch,
        "torch",
        Tensor=object,
        device=lambda v: types.SimpleNamespace(type=v),
        cuda=types.SimpleNamespace(
            is_available=lambda: False,
            amp=types.SimpleNamespace(GradScaler=FakeScaler, autocast=lambda enabled=False: nullcontext()),
        ),
        no_grad=lambda: lambda fn: fn,
        argmax=lambda *_a, **_k: types.SimpleNamespace(detach=lambda: types.SimpleNamespace(cpu=lambda: types.SimpleNamespace(tolist=lambda: [0]))),
    )
    _stub(monkeypatch, "torch.optim", AdamW=lambda *a, **k: types.SimpleNamespace(zero_grad=lambda: None))
    _stub(monkeypatch, "torch.utils")
    _stub(monkeypatch, "torch.utils.data", DataLoader=FakeLoader, Dataset=object)
    _stub(
        monkeypatch,
        "transformers",
        AutoModelForSequenceClassification=FakeModel,
        AutoTokenizer=FakeTok,
        DataCollatorWithPadding=lambda **k: None,
        get_linear_schedule_with_warmup=lambda *_a, **_k: types.SimpleNamespace(step=lambda: None),
    )
    _stub(monkeypatch, "huggingface_hub", snapshot_download=None)
    ct = _load_mod(monkeypatch, "_polish3_classifier_train", "classifier_train.py")

    local_model = tmp_path / "local"
    local_model.mkdir()

    for bad_kwargs in (
        {"train_batch_size": True},
        {"eval_batch_size": True},
        {"gradient_accumulation_steps": True},
        {"gradient_accumulation_steps": 2.5},
        {"max_length": True},
        {"num_epochs": True},
        {"early_stopping_patience": True},
        {"random_seed": False},
        {"num_workers": False},
        {"min_length": True},
    ):
        with pytest.raises(ValueError):
            ct.TransformerTrainer(
                {"a": 0, "b": 1},
                ct.TransformerTrainingConfig(pretrained_model_name=str(local_model), **bad_kwargs),
            )

    trainer = ct.TransformerTrainer(
        {"a": 0, "b": 1},
        ct.TransformerTrainingConfig(
            pretrained_model_name=str(local_model),
            num_epochs=1,
            gradient_accumulation_steps=4,
            monitor="val_loss",
            early_stopping_mode="min",
        ),
    )
    # 5 batches with grad_accum=4 -> windows of [4, 4, 4, 4, 1]
    monkeypatch.setattr(trainer, "evaluate", lambda _loader: {"loss": 0.5, "accuracy": 1.0, "macro_f1": 1.0})
    trainer.train(
        [{"text": "hello", "label": "a"}] * 5,
        [{"text": "world", "label": "b"}],
    )
    assert divisors == [4, 4, 4, 4, 1]


def test_sentiment_train_non_finite_loss_missing_best_state_and_windows_names(monkeypatch, tmp_path):
    loss_value = {"val": float("nan")}
    helper = _load_mod(monkeypatch, "_hf_cache_p3_st", ALGORITHMS / "utils" / "hf_cache.py")
    _stub(monkeypatch, "utils", __path__=[str(ALGORITHMS / "utils")])
    monkeypatch.setitem(sys.modules, "utils.hf_cache", helper)
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("polish3-st"))
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    _stub(
        monkeypatch,
        "sklearn.metrics",
        accuracy_score=lambda *a: 1.0,
        classification_report=lambda *a, **k: "",
        confusion_matrix=lambda *a, **k: np.zeros((2, 2)),
        precision_recall_fscore_support=lambda *a, **k: (1.0, 1.0, 1.0, None),
    )
    _stub(monkeypatch, "sklearn.model_selection", train_test_split=object)
    _stub(monkeypatch, "sklearn")

    class FakeArr:
        def to(self, _d):
            return self

        def detach(self):
            return self

        def cpu(self):
            return self

        def tolist(self):
            return [0]

    class FakeLoss:
        def __init__(self, v):
            self.v = v

        def item(self):
            return self.v

    class FakeScaler:
        def __init__(self, *_a, **_k):
            pass

        def scale(self, _loss):
            return types.SimpleNamespace(backward=lambda: None)

        def unscale_(self, _opt):
            pass

        def step(self, _opt):
            pass

        def update(self):
            pass

    class FakeBert:
        @classmethod
        def from_pretrained(cls, _src, **_kwargs):
            return cls()

        def to(self, _d):
            return self

        def train(self):
            pass

        def eval(self):
            pass

        def parameters(self):
            return []

        def state_dict(self):
            return {}

        def load_state_dict(self, _s):
            pass

        def save_pretrained(self, _d):
            pass

        def __call__(self, **_k):
            return types.SimpleNamespace(logits=FakeArr())

    class FakeTok:
        @classmethod
        def from_pretrained(cls, _src, **_k):
            return cls()

        def save_pretrained(self, _d):
            pass

    class FakeLoader:
        def __init__(self, *_a, **_k):
            pass

        def __len__(self):
            return 1

        def __iter__(self):
            yield {"input_ids": FakeArr(), "attention_mask": FakeArr(), "label": FakeArr()}

    torch_stub = _stub(
        monkeypatch,
        "torch",
        Tensor=object,
        device=lambda v: types.SimpleNamespace(type=v),
        cuda=types.SimpleNamespace(is_available=lambda: False),
        amp=types.SimpleNamespace(GradScaler=FakeScaler, autocast=lambda *_a, **_k: nullcontext()),
        inference_mode=lambda: nullcontext(),
        argmax=lambda *_a, **_k: FakeArr(),
        manual_seed=lambda *_a: None,
    )
    torch_nn = _stub(
        monkeypatch,
        "torch.nn",
        functional=types.SimpleNamespace(cross_entropy=lambda *_a, **_k: FakeLoss(loss_value["val"])),
        utils=types.SimpleNamespace(clip_grad_norm_=lambda *_a, **_k: None),
    )
    torch_stub.nn = torch_nn
    _stub(monkeypatch, "torch.nn.functional", cross_entropy=lambda *_a, **_k: FakeLoss(loss_value["val"]))
    _stub(
        monkeypatch,
        "torch.optim",
        AdamW=lambda *_a, **_k: types.SimpleNamespace(
            zero_grad=lambda **_k: None,
            param_groups=[{"lr": 1e-5}],
        ),
    )
    _stub(monkeypatch, "torch.utils")
    _stub(monkeypatch, "torch.utils.data", DataLoader=FakeLoader, Dataset=object)
    _stub(
        monkeypatch,
        "transformers",
        BertForSequenceClassification=FakeBert,
        BertTokenizer=FakeTok,
        get_linear_schedule_with_warmup=lambda *_a, **_k: types.SimpleNamespace(step=lambda: None),
    )
    _stub(monkeypatch, "huggingface_hub", snapshot_download=None)
    st = _load_mod(monkeypatch, "_polish3_sentiment_train", "sentiment_train.py")

    local_model = tmp_path / "base"
    local_model.mkdir()
    df = pd.DataFrame({"text": ["hello"], "sentiment": ["Positive"]})

    # Non-finite training loss raises RuntimeError
    trainer = st.SentimentTrainer(st.TrainConfig(model_name=str(local_model), epochs=1))
    with pytest.raises(RuntimeError, match="Non-finite training loss"):
        trainer.train(df, df)

    # Non-finite validation loss raises RuntimeError
    loss_value["val"] = 0.2
    monkeypatch.setattr(
        trainer,
        "_evaluate_loader",
        lambda _l: {"loss": float("inf"), "accuracy": 0.0, "f1_weighted": 0.0},
    )
    with pytest.raises(RuntimeError, match="Non-finite loss"):
        trainer.train(df, df)

    # No best_state recorded (e.g. epochs=0) raises RuntimeError
    trainer_zero = st.SentimentTrainer(st.TrainConfig(model_name=str(local_model), epochs=0))
    with pytest.raises(RuntimeError, match="No valid best checkpoint"):
        trainer_zero.train(df, df)

    # Windows reserved device names and dangerous path characters rejected
    for bad_name in (
        "CON", "con.txt", "PRN", "AUX", "NUL", "COM1", "com9", "LPT1", "lpt9.bin",
        "sub/PRN", "a\x00b", "a:b", "trailing ", "trailing.", "seg./child", "a/../b",
    ):
        trainer.config.model_output_name = bad_name
        with pytest.raises(ValueError, match="model_output_name"):
            trainer.save_artifacts(str(tmp_path / "out"), {}, {})


def test_hit_stopwords_qa1_residual_semantic_and_ocr_garbage_removed():
    import re
    sw_path = ALGORITHMS / "rules" / "hit_stopwords.txt"
    raw = sw_path.read_text(encoding="utf-8")
    assert raw.endswith("\n")
    lines = raw.splitlines()
    assert all(line == line.strip() and len(line) > 0 for line in lines)
    assert len(lines) == len(set(lines))

    banned_semantic = {
        "不过", "反过来说", "反之", "固然", "尽管", "虽", "虽说", "虽则", "纵然",
        "不比", "不成", "不然", "不单", "不但", "不独", "不管", "不光", "不仅",
        "不拘", "不论", "不特", "不惟", "不问", "不只", "除非", "非但", "非徒",
        "否则", "莫若", "岂但", "若非", "要不", "要不然", "要不是", "与否",
        "哈哈", "哼", "呸", "呜呼", "乌乎", "啐",
    }
    banned_garbage = {
        "）÷（１－", "［⑤］］", "［①Ｄ］", "ｃ］", "［②④", "…………………………………………………③",
        "］∧′＝［", "∪φ∈", "Ｒ．Ｌ．", "［②", "［②⑩］", "ＬＩ", "㈧", "［－",
        "末##末", "sub", "exp", "sup", "Lex", ".一", "，也", "１．", "０：２",
        "一.", ".数", "数/", "１２％", ".日", "２．３％", "５：０",
    }
    token_set = set(lines)
    assert not (token_set & banned_semantic)
    assert not (token_set & banned_garbage)
    footnote_re = re.compile(r"[①②③④⑤⑥⑦⑧⑨⑩]|［.+］|［.|.］")
    assert not [tok for tok in lines if footnote_re.search(tok)]


def test_similarity_portable_json_npz_persistence_and_legacy_deprecation(monkeypatch, tmp_path):
    class _FakeCSR:
        def __init__(self, data_tuple, shape):
            data, indices, indptr = data_tuple
            self.data = np.asarray(data, dtype=np.float32)
            self.indices = np.asarray(indices, dtype=np.int32)
            self.indptr = np.asarray(indptr, dtype=np.int32)
            self.shape = tuple(int(x) for x in shape)

        def tocsr(self):
            return self

        def toarray(self):
            mat = np.zeros(self.shape, dtype=self.data.dtype)
            for r in range(self.shape[0]):
                start, end = int(self.indptr[r]), int(self.indptr[r + 1])
                for pos in range(start, end):
                    mat[r, int(self.indices[pos])] = self.data[pos]
            return mat

    class _FakeTfidf:
        def __init__(self):
            self.idf_ = None
            self._idf_diag = None
            self.use_idf = True
            self.smooth_idf = True
            self.sublinear_tf = True
            self.norm = "l2"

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
            self.vocabulary_ = dict(vocabulary) if vocabulary else {}
            self.fixed_vocabulary_ = vocabulary is not None
            self._tfidf = _FakeTfidf()

        @property
        def idf_(self):
            return self._tfidf.idf_

        def fit_transform(self, docs):
            vocab = {}
            tokenized = []
            for d in docs:
                toks = self.tokenizer(d)
                tokenized.append(toks)
                for t in toks:
                    if t not in vocab:
                        vocab[t] = len(vocab)
            self.vocabulary_ = vocab
            n_docs = len(docs)
            df = np.zeros(len(vocab), dtype=np.float64)
            for toks in tokenized:
                for idx in {vocab[t] for t in toks}:
                    df[idx] += 1.0
            idf = np.log((1.0 + n_docs) / (1.0 + df)) + 1.0
            self._tfidf.idf_ = idf
            self._tfidf._idf_diag = np.diag(idf)
            return self.transform(docs)

        def transform(self, docs):
            rows, cols, vals = [], [], []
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
                norm = np.linalg.norm(vec)
                if norm > 0:
                    vec /= norm
                for idx in sorted(counts.keys()):
                    cols.append(idx)
                    vals.append(float(vec[idx]))
                indptr.append(len(cols))
            return _FakeCSR((vals, cols, indptr), shape=(len(docs), len(self.vocabulary_)))

    def _fake_linear_kernel(a, b):
        return a.toarray() @ b.toarray().T

    sp_sparse_stub = types.SimpleNamespace(
        csr_matrix=_FakeCSR,
        diags=lambda arr, format="csr": np.diag(arr),
    )
    scipy_stub = types.ModuleType("scipy")
    scipy_stub.sparse = sp_sparse_stub
    monkeypatch.setitem(sys.modules, "scipy", scipy_stub)
    monkeypatch.setitem(sys.modules, "scipy.sparse", sp_sparse_stub)

    captured_log = {}
    _stub(monkeypatch, "jieba", lcut=lambda text: text.lower().split())
    _stub(
        monkeypatch,
        "utils",
        __path__=[str(ALGORITHMS / "utils")],
    )
    _stub(
        monkeypatch,
        "utils.logger",
        setup_logger=lambda name, log_file=None, **_kw: captured_log.setdefault("log_file", log_file)
        and logging.getLogger(name),
    )
    _stub(monkeypatch, "sklearn")
    _stub(monkeypatch, "sklearn.feature_extraction")
    _stub(monkeypatch, "sklearn.feature_extraction.text", TfidfVectorizer=_FakeVectorizer)
    _stub(monkeypatch, "sklearn.metrics")
    _stub(monkeypatch, "sklearn.metrics.pairwise", linear_kernel=_fake_linear_kernel)
    _stub(monkeypatch, "sklearn.cluster", KMeans=object, DBSCAN=object, MiniBatchKMeans=object)
    sim_mod = _load_mod(monkeypatch, "_dept3_similarity", "similarity.py")
    assert captured_log["log_file"] == "similarity.log"

    sw = tmp_path / "sw.txt"
    sw.write_text("the\n", encoding="utf-8")
    analyzer = sim_mod.SimilarityAnalyzer(stopwords_path=str(sw), max_features=100)
    secret_docs = [
        "private alpha compiler optimization secret",
        "",
        "private beta database index secret",
    ]
    analyzer.fit(secret_docs)
    base = tmp_path / "portable_sim"
    meta_path, arrays_path = analyzer.save_portable_model(base)
    assert meta_path.is_file() and arrays_path.is_file()

    # Raw browsing documents MUST NOT appear in persisted JSON metadata or NPZ arrays
    meta_text = meta_path.read_text(encoding="utf-8")
    assert "private alpha compiler" not in meta_text
    assert "documents" not in json.loads(meta_text)
    assert "private alpha compiler" not in arrays_path.read_bytes().decode("latin-1", errors="ignore")

    restored = sim_mod.SimilarityAnalyzer(stopwords_path=str(sw))
    assert restored.load_portable_model(base) is True
    assert restored.documents == []
    sim_orig = analyzer.calculate_cosine_similarity("alpha compiler", "alpha optimization")
    sim_rest = restored.calculate_cosine_similarity("alpha compiler", "alpha optimization")
    assert math.isclose(sim_orig, sim_rest, rel_tol=1e-5, abs_tol=1e-6)
    hits_orig = analyzer.find_similar_texts("database index", top_k=2, threshold=0.1)
    hits_rest = restored.find_similar_texts("database index", top_k=2, threshold=0.1)
    assert hits_orig == hits_rest and hits_rest[0][0] == 2

    # Tampered format version rejected cleanly without mutating state
    bad_meta = tmp_path / "bad_sim.json"
    bad_npz = tmp_path / "bad_sim.npz"
    bad_meta.write_text(json.dumps({"format": "wrong", "version": 99}), encoding="utf-8")
    bad_npz.write_bytes(arrays_path.read_bytes())
    assert restored.load_portable_model(tmp_path / "bad_sim") is False

    # Pickle object-dtype payload inside NPZ must be rejected by allow_pickle=False
    obj_npz = tmp_path / "obj_sim.npz"
    obj_meta = tmp_path / "obj_sim.json"
    obj_meta.write_text(meta_text, encoding="utf-8")
    np.savez(obj_npz, idf=np.array([{"evil": 1}], dtype=object), doc_indices=np.array([0], dtype=np.int64))
    assert restored.load_portable_model(tmp_path / "obj_sim") is False

    # Legacy pickle load refuses unsafe deserialization by default (keyword-only opt-in)
    # and emits DeprecationWarning when explicitly allowed.
    pkl_path = tmp_path / "legacy_sim.pkl"
    orig_dump = sim_mod.pickle.dump
    orig_load = sim_mod.pickle.load
    load_calls = []
    monkeypatch.setattr(sim_mod.pickle, "dump", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        sim_mod.pickle,
        "load",
        lambda *_a, **_kw: load_calls.append(True) or {
            "vectorizer": analyzer.vectorizer,
            "tfidf_matrix": analyzer.tfidf_matrix,
            "documents": ["legacy doc"],
            "stopwords": analyzer.stopwords,
            "_doc_indices": analyzer._doc_indices,
        },
    )
    with pytest.warns(DeprecationWarning, match="deprecated"):
        analyzer.save_model(str(pkl_path))
    pkl_path.write_bytes(b"stub")

    with pytest.raises(ValueError, match="allow_unsafe_pickle=True"):
        restored.load_model(str(pkl_path))
    with pytest.raises(ValueError, match="allow_unsafe_pickle=True"):
        restored.load_model(str(tmp_path / "missing_sim.pkl"))
    with pytest.raises(TypeError):
        restored.load_model(str(pkl_path), True)
    assert load_calls == []
    assert restored.documents == []

    with pytest.warns(DeprecationWarning, match="unsafe and deprecated"):
        assert restored.load_model(str(pkl_path), allow_unsafe_pickle=True) is True
    assert len(load_calls) == 1
    assert restored.documents == ["legacy doc"]
    assert orig_dump is not None and orig_load is not None


def test_classifier_save_model_atomic_json_writes_and_cleanup(monkeypatch, tmp_path):
    import os
    import stat

    module = _load_classifier_module(monkeypatch)
    clf = module.ContentClassifier()

    class FakeArtifact:
        def save_pretrained(self, out_dir):
            Path(out_dir).mkdir(parents=True, exist_ok=True)

    clf.model = FakeArtifact()
    clf.tokenizer = FakeArtifact()
    clf.label2id = {"Learning": 0, "News": 1}
    clf.id2label = {0: "Learning", 1: "News"}

    out_dir = tmp_path / "cls_saved"
    open_calls = []
    fsync_calls = []
    replace_calls = []
    real_open = module.os.open
    real_fsync = module.os.fsync
    real_replace = module.os.replace

    def spy_open(path, flags, mode=0o777, *args, **kwargs):
        open_calls.append((Path(path), flags, mode))
        return real_open(path, flags, mode, *args, **kwargs)

    def spy_fsync(fd):
        fsync_calls.append(fd)
        return real_fsync(fd)

    def spy_replace(src, dst):
        replace_calls.append((Path(src), Path(dst)))
        return real_replace(src, dst)

    monkeypatch.setattr(module.os, "open", spy_open)
    monkeypatch.setattr(module.os, "fsync", spy_fsync)
    monkeypatch.setattr(module.os, "replace", spy_replace)

    clf.save_model(str(out_dir))

    assert len(open_calls) == 2
    for tmp_file, flags, mode in open_calls:
        assert tmp_file.parent == out_dir
        assert flags & os.O_EXCL
        assert flags & os.O_CREAT
        assert flags & os.O_WRONLY
        assert mode == 0o600
    assert len(fsync_calls) == 2
    assert [dst.name for _, dst in replace_calls] == ["label2id.json", "id2label.json"]
    assert not list(out_dir.glob("*.tmp"))
    assert json.loads((out_dir / "label2id.json").read_text(encoding="utf-8")) == clf.label2id
    assert json.loads((out_dir / "id2label.json").read_text(encoding="utf-8")) == {
        "0": "Learning",
        "1": "News",
    }
    if os.name == "posix":
        assert stat.S_IMODE((out_dir / "label2id.json").stat().st_mode) == 0o600
        assert stat.S_IMODE((out_dir / "id2label.json").stat().st_mode) == 0o600

    # Failure during id2label.json serialization must preserve existing files and remove temp files.
    orig_label2id_bytes = (out_dir / "label2id.json").read_bytes()
    orig_id2label_bytes = (out_dir / "id2label.json").read_bytes()
    clf.label2id = {"Social": 0}
    clf.id2label = {0: float("nan")}
    clf.save_model(str(out_dir))

    assert (out_dir / "label2id.json").read_bytes() == orig_label2id_bytes
    assert (out_dir / "id2label.json").read_bytes() == orig_id2label_bytes
    assert not list(out_dir.glob("*.tmp"))

    # Failure during os.replace of the second file must still clean up its temp file.
    clf.label2id = {"Tools": 0}
    clf.id2label = {0: "Tools"}
    attempts = []

    def fail_second_replace(src, dst):
        attempts.append(Path(dst).name)
        if len(attempts) == 2:
            raise OSError("synthetic replace failure")
        return real_replace(src, dst)

    monkeypatch.setattr(module.os, "replace", fail_second_replace)
    clf.save_model(str(out_dir))

    assert attempts == ["label2id.json", "id2label.json"]
    assert (out_dir / "id2label.json").read_bytes() == orig_id2label_bytes
    assert not list(out_dir.glob("*.tmp"))


def test_classifier_reuses_adaptive_routing_sep_token_and_validates_id2label(monkeypatch, tmp_path):
    module = _load_classifier_module(monkeypatch)
    clf = module.ContentClassifier()
    clf._onnx_classifier = types.SimpleNamespace(sep_token="</s>")
    formatted = clf._prepare_text_for_model("Rust Guide", "https://example.com/rust")
    assert "[SEP]" not in formatted
    assert "</s>" in formatted

    captured = {}

    class FakeOnnx:
        sep_token = "</s>"

        def __init__(self, _path, default_id2label=None, max_length=128):
            captured["default_id2label"] = dict(default_id2label or {})
            self.id2label = dict(default_id2label or {})

    li_stub = types.ModuleType("_idm_local_inference")
    li_stub.OnnxSequenceClassifier = FakeOnnx
    orig_spec = importlib.util.spec_from_file_location
    orig_mod = importlib.util.module_from_spec
    monkeypatch.setattr(
        importlib.util,
        "spec_from_file_location",
        lambda name, path, *a, **k: types.SimpleNamespace(
            name=name, loader=types.SimpleNamespace(exec_module=lambda m: None)
        )
        if name == "_idm_local_inference"
        else orig_spec(name, path, *a, **k),
    )
    monkeypatch.setattr(
        importlib.util,
        "module_from_spec",
        lambda spec: li_stub if getattr(spec, "name", None) == "_idm_local_inference" else orig_mod(spec),
    )

    onnx_dir = tmp_path / "bad_id2label_onnx"
    onnx_dir.mkdir()
    (onnx_dir / "model.onnx").write_bytes(b"synthetic")
    (onnx_dir / "id2label.json").write_text('["not-a-dict"]', encoding="utf-8")
    assert clf.load_model(str(onnx_dir)) is True
    assert captured["default_id2label"] == {
        0: "Entertainment",
        1: "Learning",
        2: "News",
        3: "Other",
        4: "Shopping",
        5: "Social",
        6: "Tools",
    }

    (onnx_dir / "id2label.json").write_text(
        json.dumps({str(i): f"LABEL_{i}" for i in range(7)}), encoding="utf-8"
    )
    assert clf.load_model(str(onnx_dir)) is True
    assert captured["default_id2label"][1] == "Learning"


@pytest.mark.parametrize(
    "label2id_payload,id2label_payload,num_labels",
    [
        ({"Learning": True, "News": 1}, {"0": "Learning", "1": "News"}, 2),
        ({"Learning": -1, "News": 1}, {"-1": "Learning", "1": "News"}, 2),
        ({"": 0, "News": 1}, {"0": "", "1": "News"}, 2),
        ({"LABEL_0": 0, "LABEL_1": 1}, {"0": "LABEL_0", "1": "LABEL_1"}, 2),
        ({"Learning": 0, "News": 1}, {"0": "Learning", "1": "Social"}, 2),
        ({"Learning": 0, "News": 1}, {"0": "Learning", "1": "News"}, 3),
        ({"Learning": 0, "News": 0}, {"0": "News"}, 1),
        ("not-a-dict", {"0": "Learning"}, 1),
        ({"Learning": 0}, {"0": "Learning", "1": "Learning"}, 2),
    ],
)
def test_classifier_pytorch_load_model_rejects_invalid_label_maps(
    monkeypatch, tmp_path, label2id_payload, id2label_payload, num_labels
):
    class FakeTorch:
        cuda = types.SimpleNamespace(is_available=lambda: False)

        @staticmethod
        def device(v):
            return v

    class FakeModel:
        config = types.SimpleNamespace(label2id={}, id2label={}, num_labels=num_labels)

        @classmethod
        def from_pretrained(cls, _source, **_kwargs):
            return cls()

        def to(self, _dev):
            return self

        def eval(self):
            return self

    class FakeTokenizer:
        @classmethod
        def from_pretrained(cls, _source, **_kwargs):
            return cls()

    transformers_stub = types.SimpleNamespace(
        AutoModelForSequenceClassification=FakeModel,
        AutoTokenizer=FakeTokenizer,
    )
    module = _load_classifier_module(monkeypatch, torch_mod=FakeTorch, transformers_mod=transformers_stub)
    pt_dir = tmp_path / "bad_pt"
    pt_dir.mkdir()
    (pt_dir / "label2id.json").write_text(json.dumps(label2id_payload), encoding="utf-8")
    (pt_dir / "id2label.json").write_text(json.dumps(id2label_payload), encoding="utf-8")

    clf = module.ContentClassifier()
    assert clf.load_model(str(pt_dir)) is False
    assert clf.model is None and clf.tokenizer is None
