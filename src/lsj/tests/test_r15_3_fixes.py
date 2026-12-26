"""Regression tests for R15-3 P1/P2 fixes across src/lsj."""
from contextlib import nullcontext
import importlib.util
import json
import logging
import os
from pathlib import Path
import random
import sys
import types

import numpy as np
import pandas as pd
import pytest

ALGORITHMS = Path(__file__).resolve().parents[1] / "src" / "algorithms"
MAIN_PATH = Path(__file__).resolve().parents[1] / "src" / "main.py"


def _load_mod(monkeypatch, name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def _stub(monkeypatch, name: str, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    monkeypatch.setitem(sys.modules, name, mod)
    return mod


def _load_sentiment_train(monkeypatch, *, report_calls=None):
    helper = _load_mod(monkeypatch, "_r15_3_hf_cache_st", ALGORITHMS / "utils" / "hf_cache.py")
    _stub(monkeypatch, "utils", __path__=[str(ALGORITHMS / "utils")])
    monkeypatch.setitem(sys.modules, "utils.hf_cache", helper)
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("r15-3-st"))
    monkeypatch.setitem(sys.modules, "matplotlib", None)

    def fake_report(*args, **kwargs):
        if report_calls is not None:
            report_calls.append((args, kwargs))
        return "report"

    _stub(
        monkeypatch,
        "sklearn.metrics",
        accuracy_score=lambda *a: 1.0,
        classification_report=fake_report,
        confusion_matrix=lambda *a, **k: np.zeros((2, 2)),
        precision_recall_fscore_support=lambda *a, **k: (1.0, 1.0, 1.0, None),
    )
    _stub(monkeypatch, "sklearn.model_selection", train_test_split=object)
    _stub(monkeypatch, "sklearn")

    class FakeBert:
        @classmethod
        def from_pretrained(cls, _src, **_kwargs):
            return cls()

        def to(self, _dev):
            return self

        def save_pretrained(self, save_dir):
            (Path(save_dir) / "config.json").write_text("{}", encoding="utf-8")

    class FakeTok:
        @classmethod
        def from_pretrained(cls, _src, **_kwargs):
            return cls()

        def save_pretrained(self, save_dir):
            (Path(save_dir) / "tokenizer_config.json").write_text("{}", encoding="utf-8")

    torch_stub = _stub(
        monkeypatch,
        "torch",
        Tensor=object,
        device=lambda v: types.SimpleNamespace(type=v),
        cuda=types.SimpleNamespace(is_available=lambda: False),
        amp=types.SimpleNamespace(GradScaler=object, autocast=lambda *_a, **_k: nullcontext()),
        inference_mode=lambda: nullcontext(),
        argmax=lambda *_a, **_k: None,
        manual_seed=lambda *_a: None,
    )
    torch_nn = _stub(
        monkeypatch,
        "torch.nn",
        functional=types.SimpleNamespace(cross_entropy=lambda *_a, **_k: None),
        utils=types.SimpleNamespace(clip_grad_norm_=lambda *_a, **_k: None),
    )
    torch_stub.nn = torch_nn
    _stub(monkeypatch, "torch.nn.functional", cross_entropy=lambda *_a, **_k: None)
    _stub(monkeypatch, "torch.optim", AdamW=object)
    _stub(monkeypatch, "torch.utils")
    _stub(monkeypatch, "torch.utils.data", DataLoader=object, Dataset=object)
    _stub(
        monkeypatch,
        "transformers",
        BertForSequenceClassification=FakeBert,
        BertTokenizer=FakeTok,
        get_linear_schedule_with_warmup=lambda *_a, **_k: None,
    )
    _stub(monkeypatch, "huggingface_hub", snapshot_download=None)
    return _load_mod(monkeypatch, "_r15_3_sentiment_train", ALGORITHMS / "sentiment_train.py")


def _load_classifier_train(monkeypatch, *, cuda_available=False, cudnn=None, report_calls=None):
    helper = _load_mod(monkeypatch, "_r15_3_hf_cache_ct", ALGORITHMS / "utils" / "hf_cache.py")
    _stub(monkeypatch, "utils", __path__=[str(ALGORITHMS / "utils")])
    monkeypatch.setitem(sys.modules, "utils.hf_cache", helper)
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("r15-3-ct"))
    _stub(monkeypatch, "classifier", ContentClassifier=object)

    def fake_report(*args, **kwargs):
        if report_calls is not None:
            report_calls.append((args, kwargs))
        return "report"

    _stub(
        monkeypatch,
        "sklearn.metrics",
        accuracy_score=lambda *a: 1.0,
        classification_report=fake_report,
        f1_score=lambda *a, **k: 1.0,
    )
    def fake_split(texts, labels, test_size=0.2, random_state=42, stratify=None):
        cut = max(1, int(round(len(texts) * (1.0 - test_size))))
        return texts[:cut], texts[cut:], labels[:cut], labels[cut:]

    _stub(monkeypatch, "sklearn")
    _stub(monkeypatch, "sklearn.model_selection", train_test_split=fake_split)

    class FakeModel:
        @classmethod
        def from_pretrained(cls, _src, **_k):
            return cls()

        def to(self, _d):
            return self

        def save_pretrained(self, save_dir):
            (Path(save_dir) / "config.json").write_text("{}", encoding="utf-8")

    class FakeTok:
        @classmethod
        def from_pretrained(cls, _src, **_k):
            return cls()

        def save_pretrained(self, save_dir):
            (Path(save_dir) / "tokenizer_config.json").write_text("{}", encoding="utf-8")

    torch_attrs = dict(
        Tensor=object,
        long=0,
        manual_seed=lambda *_a: None,
        device=lambda v: types.SimpleNamespace(type=v),
        cuda=types.SimpleNamespace(
            is_available=lambda: cuda_available,
            manual_seed_all=lambda *_a: None,
            amp=types.SimpleNamespace(GradScaler=lambda enabled=False: None, autocast=lambda enabled=False: nullcontext()),
        ),
        no_grad=lambda: lambda fn: fn,
    )
    if cudnn is not None:
        torch_attrs["backends"] = types.SimpleNamespace(cudnn=cudnn)
    _stub(monkeypatch, "torch", **torch_attrs)
    _stub(monkeypatch, "torch.optim", AdamW=object)
    _stub(monkeypatch, "torch.utils")
    _stub(monkeypatch, "torch.utils.data", DataLoader=object, Dataset=object)
    _stub(
        monkeypatch,
        "transformers",
        AutoModelForSequenceClassification=FakeModel,
        AutoTokenizer=FakeTok,
        DataCollatorWithPadding=lambda **k: None,
        get_linear_schedule_with_warmup=lambda *_a, **_k: None,
    )
    _stub(monkeypatch, "huggingface_hub", snapshot_download=None)
    return _load_mod(monkeypatch, "_r15_3_classifier_train", ALGORITHMS / "classifier_train.py")


def _load_classifier(monkeypatch):
    _stub(monkeypatch, "utils")
    _stub(monkeypatch, "utils.logger", setup_logger=lambda *_a: logging.getLogger("r15-3-cls"))
    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setitem(sys.modules, "transformers", None)
    return _load_mod(monkeypatch, "_r15_3_classifier", ALGORITHMS / "classifier.py")


_VALID_CACHE_NAMES = [
    ("hfl/chinese-macbert-base", "hfl__chinese-macbert-base"),
    ("xlm-roberta-base", "xlm-roberta-base"),
    ("org/model.v1", "org__model.v1"),
]

_INVALID_CACHE_NAMES = [
    "",
    "   ",
    ".",
    "..",
    "a/..",
    "a/.",
    "CON",
    "con.txt",
    "PRN",
    "AUX",
    "NUL",
    "COM1",
    "com9",
    "LPT1",
    "lpt9.bin",
    "sub/PRN",
    "sub\\NUL",
    "model.",
    "model ",
    "sub./model",
    "sub /model",
    "a\x00b",
]


def test_sentiment_train_save_artifacts_omits_metadata_pkl(monkeypatch, tmp_path):
    st = _load_sentiment_train(monkeypatch)
    assert not hasattr(st, "pickle")

    trainer = st.SentimentTrainer(st.TrainConfig(model_name="stub-model", model_output_name="safe_model"))
    trainer.model = types.SimpleNamespace(
        save_pretrained=lambda d: (Path(d) / "config.json").write_text("{}", encoding="utf-8")
    )
    trainer.tokenizer = types.SimpleNamespace(
        save_pretrained=lambda d: (Path(d) / "tokenizer_config.json").write_text("{}", encoding="utf-8")
    )
    trainer.label2id = {"Negative": 0, "Positive": 1}
    trainer.id2label = {0: "Negative", 1: "Positive"}

    save_dir = trainer.save_artifacts(str(tmp_path), {"best_val_loss": 0.1}, {"accuracy": 0.9})
    assert (save_dir / "metadata.json").is_file()
    assert (save_dir / "train_config.json").is_file()
    assert (save_dir / "model_card.md").is_file()
    assert not (save_dir / "metadata.pkl").exists()

    meta = json.loads((save_dir / "metadata.json").read_text(encoding="utf-8"))
    assert meta["label2id"] == {"Negative": 0, "Positive": 1}
    assert meta["id2label"] == {"0": "Negative", "1": "Positive"}


def test_sentiment_train_load_and_clean_data_filters_missing_nonstring_and_conflicts(monkeypatch):
    st = _load_sentiment_train(monkeypatch)
    trainer = st.SentimentTrainer(st.TrainConfig())

    raw = pd.DataFrame(
        {
            "text": [
                "  great film  ",
                "great film",
                np.nan,
                None,
                pd.NA,
                123,
                True,
                "   ",
                "good text",
                "good text",
                "conflict text",
                "conflict text",
            ],
            "sentiment": [
                "Positive",
                " Positive ",
                "Positive",
                "Negative",
                "Neutral",
                "Positive",
                "Positive",
                "Positive",
                None,
                123,
                "Positive",
                "Negative",
            ],
        }
    )
    cleaned = trainer.load_and_clean_data(raw)
    assert cleaned.to_dict(orient="records") == [{"text": "great film", "sentiment": "Positive"}]

    all_bad = pd.DataFrame({"text": [np.nan, None, 42], "sentiment": ["Positive", "Negative", True]})
    with pytest.raises(ValueError, match="No valid rows"):
        trainer.load_and_clean_data(all_bad)

    all_conflict = pd.DataFrame(
        {"text": ["same", "same"], "sentiment": ["Positive", "Negative"]}
    )
    with pytest.raises(ValueError, match="No valid rows"):
        trainer.load_and_clean_data(all_conflict)


@pytest.mark.parametrize("raw,expected", _VALID_CACHE_NAMES)
def test_sentiment_train_sanitize_model_cache_name_valid(monkeypatch, raw, expected):
    st = _load_sentiment_train(monkeypatch)
    assert st._sanitize_model_cache_name(raw) == expected


@pytest.mark.parametrize("bad_name", _INVALID_CACHE_NAMES)
def test_sentiment_train_sanitize_model_cache_name_rejects_invalid(monkeypatch, bad_name):
    st = _load_sentiment_train(monkeypatch)
    with pytest.raises(ValueError):
        st._sanitize_model_cache_name(bad_name)


@pytest.mark.parametrize("raw,expected", _VALID_CACHE_NAMES)
def test_classifier_train_sanitize_model_cache_name_valid(monkeypatch, raw, expected):
    ct = _load_classifier_train(monkeypatch)
    assert ct._sanitize_model_cache_name(raw) == expected


@pytest.mark.parametrize("bad_name", _INVALID_CACHE_NAMES)
def test_classifier_train_sanitize_model_cache_name_rejects_invalid(monkeypatch, bad_name):
    ct = _load_classifier_train(monkeypatch)
    with pytest.raises(ValueError):
        ct._sanitize_model_cache_name(bad_name)


@pytest.mark.parametrize("strategy", ["downsample", "upsample"])
def test_classifier_train_step8_balance_data_deterministic_and_isolated_rng(monkeypatch, strategy):
    ct = _load_classifier_train(monkeypatch)
    data_a = [
        {"text": f"news-{i}", "label": "News"} for i in range(12)
    ] + [
        {"text": f"tools-{i}", "label": "Tools"} for i in range(5)
    ]
    data_b = [
        {"text": f"tools-{i}", "label": "Tools"} for i in range(5)
    ] + [
        {"text": f"news-{i}", "label": "News"} for i in range(12)
    ]

    random.seed(111)
    state_before = random.getstate()
    res_a = ct.step8_balance_data(data_a, strategy=strategy, random_seed=1234)
    assert random.getstate() == state_before

    random.seed(999)
    _ = random.random()
    res_b = ct.step8_balance_data(data_b, strategy=strategy, random_seed=1234)
    assert res_a == res_b

    res_diff_seed = ct.step8_balance_data(data_a, strategy=strategy, random_seed=4321)
    assert res_diff_seed != res_a


def test_classifier_train_create_stratified_splits_forwards_random_seed(monkeypatch):
    ct = _load_classifier_train(monkeypatch)
    captured = {}

    def fake_step8(data, strategy="downsample", random_seed=42):
        captured["strategy"] = strategy
        captured["random_seed"] = random_seed
        return data

    monkeypatch.setattr(ct, "step8_balance_data", fake_step8)
    data = (
        [{"text": f"news-{i}", "label": "News"} for i in range(10)]
        + [{"text": f"tools-{i}", "label": "Tools"} for i in range(10)]
    )
    ct.create_stratified_splits(
        data,
        test_size=0.2,
        val_size=0.2,
        random_seed=77,
        train_balance_strategy="upsample",
    )
    assert captured == {"strategy": "upsample", "random_seed": 77}


def test_classifier_train_set_seed_configures_cudnn_safely(monkeypatch):
    cudnn = types.SimpleNamespace(deterministic=False, benchmark=True)
    ct = _load_classifier_train(monkeypatch, cuda_available=True, cudnn=cudnn)
    ct.set_seed(99)
    assert cudnn.deterministic is True
    assert cudnn.benchmark is False

    ct_no_backends = _load_classifier_train(monkeypatch, cuda_available=False, cudnn=None)
    ct_no_backends.set_seed(99)


def test_classifier_train_save_atomic_and_rejects_nan(monkeypatch, tmp_path):
    ct = _load_classifier_train(monkeypatch)
    local_model = tmp_path / "local"
    local_model.mkdir()
    trainer = ct.TransformerTrainer(
        {"Learning": 0, "News": 1},
        ct.TransformerTrainingConfig(pretrained_model_name=str(local_model)),
    )
    trainer._has_valid_checkpoint = True

    out_dir = tmp_path / "saved"
    replace_calls = []
    real_replace = os.replace
    real_fsync = os.fsync
    fsync_calls = []
    monkeypatch.setattr(ct.os, "replace", lambda src, dst: (replace_calls.append(Path(dst).name), real_replace(src, dst))[1])
    monkeypatch.setattr(ct.os, "fsync", lambda fd: (fsync_calls.append(fd), real_fsync(fd))[1])

    trainer.save(str(out_dir))
    assert replace_calls == ["label2id.json", "id2label.json", "training_config.json"]
    assert len(fsync_calls) == 3
    assert not list(out_dir.glob("*.tmp"))

    orig_label2id = (out_dir / "label2id.json").read_bytes()
    orig_id2label = (out_dir / "id2label.json").read_bytes()
    orig_cfg = (out_dir / "training_config.json").read_bytes()

    trainer.label2id = {"Social": 0}
    trainer.id2label = {0: float("nan")}
    with pytest.raises(ValueError):
        trainer.save(str(out_dir))

    assert (out_dir / "label2id.json").read_bytes() == orig_label2id
    assert (out_dir / "id2label.json").read_bytes() == orig_id2label
    assert (out_dir / "training_config.json").read_bytes() == orig_cfg
    assert not list(out_dir.glob("*.tmp"))


def test_classifier_train_evaluate_on_test_set_uses_zero_division_zero(monkeypatch):
    report_calls = []
    ct = _load_classifier_train(monkeypatch, report_calls=report_calls)

    class FakeClassifier:
        inference_batch_size = 2

        @staticmethod
        def predict_texts(texts, return_confidence=True, batch_size=2):
            return ["News"] * len(texts), [0.9] * len(texts)

    result = ct.evaluate_on_test_set(
        FakeClassifier(),
        [{"text": "a", "label": "News"}, {"text": "b", "label": "Tools"}],
    )
    assert result["report"] == "report"
    assert len(report_calls) == 1
    assert report_calls[0][1]["digits"] == 4
    assert report_calls[0][1]["zero_division"] == 0


@pytest.mark.parametrize(
    "payload,expected",
    [
        ({"0": "Learning", "1": "News"}, {0: "Learning", 1: "News"}),
        ({0: "Learning", 1: "News"}, {0: "Learning", 1: "News"}),
        ({"0": " Learning ", "1": "News"}, {0: "Learning", 1: "News"}),
    ],
)
def test_classifier_parse_id2label_json_valid(monkeypatch, payload, expected):
    cls_mod = _load_classifier(monkeypatch)
    assert cls_mod._parse_id2label_json(payload, source_name="id2label.json") == expected


@pytest.mark.parametrize(
    "payload",
    [
        {"+0": "A"},
        {"-0": "A"},
        {" 0 ": "A"},
        {"0\n": "A"},
        {"\u0660": "A"},
        {"0": "A", "00": "B"},
        {0: "A", "0": "B"},
        {"0": 123},
        {"0": None},
        {"0": True},
        {"0": ["A"]},
        {"0": "A", "1": "A"},
        {"0": "A", "1": " A "},
        {"0": "   "},
        {True: "A"},
        {"-1": "A"},
        [],
        {},
    ],
)
def test_classifier_parse_id2label_json_rejects_invalid(monkeypatch, payload):
    cls_mod = _load_classifier(monkeypatch)
    assert cls_mod._parse_id2label_json(payload, source_name="id2label.json") is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_length": True},
        {"max_length": False},
        {"max_length": 1.5},
        {"inference_batch_size": True},
        {"inference_batch_size": False},
        {"inference_batch_size": "8"},
    ],
)
def test_classifier_init_rejects_bool_and_non_int_sizing(monkeypatch, kwargs):
    cls_mod = _load_classifier(monkeypatch)
    with pytest.raises(ValueError):
        cls_mod.ContentClassifier(**kwargs)


def test_classifier_init_keeps_non_positive_int_defaults(monkeypatch):
    cls_mod = _load_classifier(monkeypatch)
    clf = cls_mod.ContentClassifier(max_length=0, inference_batch_size=-1)
    assert clf.max_length == 128
    assert clf.inference_batch_size == 8


def test_main_normalize_payload_rejects_none_title(monkeypatch):
    main_mod = _load_mod(monkeypatch, "_r15_3_main", MAIN_PATH)
    with pytest.raises(ValueError, match="title 不能为空"):
        main_mod.normalize_payload({"records": [{"title": None, "url": "https://example.invalid"}]})

    records, _options = main_mod.normalize_payload(
        {"records": [{"title": "  Valid Title  ", "url": "https://example.invalid"}]}
    )
    assert records[0]["title"] == "Valid Title"


def test_main_normalize_payload_handles_none_and_missing_url(monkeypatch):
    main_mod = _load_mod(monkeypatch, "_r15_3_main_url", MAIN_PATH)
    records, _options = main_mod.normalize_payload(
        {
            "records": [
                {"title": "None URL", "url": None},
                {"title": "Missing URL"},
                {"title": "Padded URL", "url": "  https://example.invalid  "},
            ]
        }
    )
    assert [row["url"] for row in records] == ["", "", "https://example.invalid"]


def test_sentiment_train_evaluate_test_uses_zero_division_zero(monkeypatch):
    report_calls = []
    st = _load_sentiment_train(monkeypatch, report_calls=report_calls)
    trainer = st.SentimentTrainer(st.TrainConfig())
    trainer.label2id = {"Negative": 0, "Positive": 1}
    trainer.id2label = {0: "Negative", 1: "Positive"}
    monkeypatch.setattr(trainer, "_to_loader", lambda *_a, **_k: [])
    monkeypatch.setattr(
        trainer,
        "_evaluate_loader",
        lambda _loader: {
            "accuracy": 0.5,
            "precision_weighted": 0.25,
            "recall_weighted": 0.5,
            "f1_weighted": 0.33,
            "pred_ids": [0, 0],
            "true_ids": [0, 1],
        },
    )
    result = trainer.evaluate_test(pd.DataFrame({"text": ["a", "b"], "sentiment": ["Negative", "Positive"]}))
    assert result["classification_report"] == "report"
    assert len(report_calls) == 1
    assert report_calls[0][1]["digits"] == 4
    assert report_calls[0][1]["zero_division"] == 0
