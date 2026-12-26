"""Pure-fixture unit tests for scripts/export_onnx_models.py (zero torch/ORT downloads)."""
from __future__ import annotations

import contextlib
import json
from pathlib import Path
import sys
import types

import pytest

from scripts import export_onnx_models as exporter
from src.hyh import local_analysis_pipeline


class _FakeConfig:
    def __init__(self, id2label=None, num_labels=None):
        self.id2label = id2label
        self.num_labels = num_labels
        self.label2id = None
        self.saved_dirs = []

    def save_pretrained(self, out_dir: Path) -> None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        self.saved_dirs.append(out)
        (out / "config.json").write_text(
            json.dumps(
                {
                    "id2label": {str(k): v for k, v in (self.id2label or {}).items()},
                    "label2id": self.label2id,
                    "num_labels": self.num_labels,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )


class _FakeTokenizer:
    def __init__(
        self,
        *,
        pad_token="[PAD]",
        pad_token_id=0,
        eos_token="</s>",
        eos_token_id=2,
        unk_token="[UNK]",
        unk_token_id=1,
        include_token_type_ids=False,
    ):
        self.pad_token = pad_token
        self.pad_token_id = pad_token_id
        self.eos_token = eos_token
        self.eos_token_id = eos_token_id
        self.unk_token = unk_token
        self.unk_token_id = unk_token_id
        self.include_token_type_ids = include_token_type_ids
        self.saved_dirs = []
        self.calls = []

    def save_pretrained(self, out_dir: Path) -> None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        self.saved_dirs.append(out)
        (out / "tokenizer_config.json").write_text(
            json.dumps({"pad_token": self.pad_token, "pad_token_id": self.pad_token_id}),
            encoding="utf-8",
        )

    def __call__(self, texts, *, padding, truncation, max_length, return_tensors):
        if padding == "max_length" and self.pad_token is None:
            raise ValueError("Tokenizer missing pad_token")
        self.calls.append(
            {
                "texts": list(texts),
                "padding": padding,
                "truncation": truncation,
                "max_length": max_length,
                "return_tensors": return_tensors,
            }
        )
        out = {
            "input_ids": [[1, 2, 3]],
            "attention_mask": [[1, 1, 1]],
        }
        if self.include_token_type_ids:
            out["token_type_ids"] = [[0, 0, 0]]
        return out


class _FakeModel:
    def __init__(self, config=None):
        self.config = config
        self.eval_called = False

    def eval(self):
        self.eval_called = True
        return self


def _install_fake_export_stack(
    monkeypatch,
    *,
    tokenizer=None,
    model=None,
    export_fn=None,
    quantize_fn=None,
    ort_session_fn=None,
    include_ort=True,
):
    recorded = {
        "tok_kwargs": [],
        "model_kwargs": [],
        "export_calls": [],
        "quantize_calls": [],
        "ort_sessions": [],
    }
    tok = tokenizer if tokenizer is not None else _FakeTokenizer()
    mdl = model if model is not None else _FakeModel(_FakeConfig(id2label=dict(exporter.DEFAULT_CLASSIFIER_ID2LABEL), num_labels=7))

    def _default_export(_model, _args, out_path, **kwargs):
        recorded["export_calls"].append({"out_path": Path(out_path), **kwargs})
        Path(out_path).write_bytes(b"fp32-onnx-payload")

    def _default_quantize(*, model_input, model_output, weight_type):
        recorded["quantize_calls"].append(
            {"model_input": Path(model_input), "model_output": Path(model_output), "weight_type": weight_type}
        )
        Path(model_output).write_bytes(b"int8-onnx-payload")

    fake_torch = types.SimpleNamespace(
        no_grad=lambda: contextlib.nullcontext(),
        onnx=types.SimpleNamespace(export=export_fn or _default_export),
    )

    class _FakeAutoTokenizer:
        @staticmethod
        def from_pretrained(model_id, **kwargs):
            recorded["tok_kwargs"].append({"model_id": model_id, **kwargs})
            return tok

    class _FakeAutoModel:
        @staticmethod
        def from_pretrained(model_id, **kwargs):
            recorded["model_kwargs"].append({"kind": "embedding", "model_id": model_id, **kwargs})
            return mdl

    class _FakeAutoClassifier:
        @staticmethod
        def from_pretrained(model_id, **kwargs):
            recorded["model_kwargs"].append({"kind": "classifier", "model_id": model_id, **kwargs})
            return mdl

    fake_transformers = types.SimpleNamespace(
        AutoTokenizer=_FakeAutoTokenizer,
        AutoModel=_FakeAutoModel,
        AutoModelForSequenceClassification=_FakeAutoClassifier,
    )

    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)

    if include_ort:
        class _FakeSessionOptions:
            intra_op_num_threads = 1
            inter_op_num_threads = 1

        def _default_session(path, **_kwargs):
            recorded["ort_sessions"].append(Path(path))
            return object()

        fake_ort = types.SimpleNamespace(
            SessionOptions=_FakeSessionOptions,
            get_available_providers=lambda: ["CPUExecutionProvider"],
            InferenceSession=ort_session_fn or _default_session,
        )
        fake_quant = types.SimpleNamespace(
            QuantType=types.SimpleNamespace(QInt8="QInt8"),
            quantize_dynamic=quantize_fn or _default_quantize,
        )
        monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
        monkeypatch.setitem(sys.modules, "onnxruntime.quantization", fake_quant)
    else:
        monkeypatch.delitem(sys.modules, "onnxruntime", raising=False)
        monkeypatch.delitem(sys.modules, "onnxruntime.quantization", raising=False)

    return recorded, tok, mdl


def test_canonical_classifier_labels_match_runtime_pipeline():
    assert exporter.DEFAULT_CLASSIFIER_ID2LABEL == local_analysis_pipeline.DEFAULT_CLASSIFIER_ID2LABEL
    assert exporter.DEFAULT_SENTIMENT_ID2LABEL == {0: "Negative", 1: "Neutral", 2: "Positive"}


def test_validate_id2label_rejects_bad_maps_and_allows_explicit_custom_labels():
    # Empty / non-dict
    with pytest.raises(ValueError, match="non-empty"):
        exporter._validate_id2label({}, task="classifier")
    with pytest.raises(ValueError, match="non-empty"):
        exporter._validate_id2label(None, task="sentiment")

    # All-LABEL_* rejected even with allow_custom_labels=True
    hf_default = {str(i): f"LABEL_{i}" for i in range(7)}
    with pytest.raises(ValueError, match="LABEL_\\*"):
        exporter._validate_id2label(hf_default, task="classifier")
    with pytest.raises(ValueError, match="LABEL_\\*"):
        exporter._validate_id2label(hf_default, task="classifier", allow_custom_labels=True)

    # Non-contiguous keys / num_labels mismatch / bool & duplicate keys
    with pytest.raises(ValueError, match="contiguous"):
        exporter._validate_id2label({0: "Negative", 2: "Positive"}, task="sentiment")
    with pytest.raises(ValueError, match="contiguous"):
        exporter._validate_id2label({0: "Negative", 1: "Neutral", 2: "Positive"}, task="sentiment", num_labels=4)
    with pytest.raises(ValueError, match="Boolean"):
        exporter._validate_id2label({True: "Neutral"}, task="sentiment")
    with pytest.raises(ValueError, match="Duplicate"):
        exporter._validate_id2label({0: "Negative", "0": "Neutral"}, task="sentiment")
    with pytest.raises(ValueError, match="empty"):
        exporter._validate_id2label({0: "Negative", 1: "  ", 2: "Positive"}, task="sentiment")

    # Wrong label order rejected by default for both classifier and sentiment
    swapped_cls = dict(exporter.DEFAULT_CLASSIFIER_ID2LABEL)
    swapped_cls[0], swapped_cls[1] = swapped_cls[1], swapped_cls[0]
    with pytest.raises(ValueError, match="canonical mapping"):
        exporter._validate_id2label(swapped_cls, task="classifier")

    swapped_sent = {0: "Positive", 1: "Neutral", 2: "Negative"}
    with pytest.raises(ValueError, match="canonical mapping"):
        exporter._validate_id2label(swapped_sent, task="sentiment")

    # Explicit custom labels flag accepts valid contiguous non-LABEL_* maps
    assert exporter._validate_id2label(swapped_cls, task="classifier", allow_custom_labels=True) == swapped_cls
    custom = {0: "Low", 1: "Medium", 2: "High"}
    assert exporter._validate_id2label(custom, task="sentiment", allow_custom_labels=True, num_labels=3) == custom


def test_export_rejects_invalid_labels_before_saving_or_exporting(tmp_path, monkeypatch):
    bad_model = _FakeModel(
        _FakeConfig(id2label={str(i): f"LABEL_{i}" for i in range(7)}, num_labels=7)
    )
    recorded, tok, mdl = _install_fake_export_stack(monkeypatch, model=bad_model)
    out_dir = tmp_path / "should_not_exist"

    with pytest.raises(ValueError, match="LABEL_\\*"):
        exporter.export_huggingface_to_onnx(
            task="classifier",
            model_id="org/fake-clf",
            output_dir=out_dir,
        )

    assert not out_dir.exists()
    assert tok.saved_dirs == []
    assert mdl.config.saved_dirs == []
    assert recorded["export_calls"] == []
    assert recorded["tok_kwargs"][0]["trust_remote_code"] is False
    assert recorded["model_kwargs"][0]["trust_remote_code"] is False


def test_export_id2label_override_writes_sidecar_and_full_metadata(tmp_path, monkeypatch):
    bad_model = _FakeModel(
        _FakeConfig(id2label={"0": "LABEL_0", "1": "LABEL_1", "2": "LABEL_2"}, num_labels=3)
    )
    recorded, tok, mdl = _install_fake_export_stack(monkeypatch, model=bad_model)
    override_file = tmp_path / "sent_labels.json"
    override_file.write_text(
        json.dumps({"0": "Negative", "1": "Neutral", "2": "Positive"}),
        encoding="utf-8",
    )
    out_dir = tmp_path / "sent_out"

    final_path = exporter.export_huggingface_to_onnx(
        task="sentiment",
        model_id="./",
        output_dir=out_dir,
        quantize_int8=True,
        max_length=128,
        id2label_path=override_file,
    )

    assert final_path == out_dir / "model_quantized.onnx"
    assert not (out_dir / "model.onnx").exists()
    assert recorded["tok_kwargs"][0]["trust_remote_code"] is False
    assert recorded["model_kwargs"][0]["trust_remote_code"] is False
    assert recorded["export_calls"][0]["opset_version"] == 14
    assert len(recorded["ort_sessions"]) == 1
    assert recorded["ort_sessions"][0].name == "model_quantized.onnx"
    assert recorded["ort_sessions"][0].parent != out_dir
    assert not list(tmp_path.glob("*.staging-*"))
    assert not list(tmp_path.glob("*.backup-*"))

    expected_labels = {"0": "Negative", "1": "Neutral", "2": "Positive"}
    assert json.loads((out_dir / "id2label.json").read_text(encoding="utf-8")) == expected_labels
    saved_cfg = json.loads((out_dir / "config.json").read_text(encoding="utf-8"))
    assert saved_cfg["id2label"] == expected_labels
    assert saved_cfg["label2id"] == {"Negative": 0, "Neutral": 1, "Positive": 2}
    assert mdl.config.num_labels == 3
    assert len(tok.saved_dirs) == 1 and tok.saved_dirs[0] != out_dir
    assert (out_dir / "tokenizer_config.json").is_file()

    meta = json.loads((out_dir / "idm_model_meta.json").read_text(encoding="utf-8"))
    assert meta["task"] == "sentiment"
    assert meta["model_name"] != ""
    assert meta["id2label"] == expected_labels
    assert meta["num_labels"] == 3
    assert meta["max_length"] == 128
    assert meta["opset_version"] == 14
    assert meta["quantized_int8"] is True
    assert meta["pooling"] is None


def test_export_quantization_verification_stages_and_preserves_output_on_failure(tmp_path, monkeypatch):
    out_dir = tmp_path / "quant_guard"
    out_dir.mkdir(parents=True)
    # Seed stale INT8 + metadata + orphaned data files + unrelated file
    (out_dir / "model_quantized.onnx").write_bytes(b"stale-quantized")
    (out_dir / "model_int8.onnx").write_bytes(b"stale-int8")
    (out_dir / "model_int8.onnx.data").write_bytes(b"stale-int8-data")
    (out_dir / "orphan.onnx.data").write_bytes(b"orphan-data")
    (out_dir / "idm_model_meta.json").write_text('{"marker":"old"}', encoding="utf-8")
    (out_dir / "README.md").write_text("keep-me", encoding="utf-8")
    prior_snapshot = {p.name: p.read_bytes() for p in out_dir.iterdir()}

    def _export_with_data(_model, _args, out_path, **_kwargs):
        p = Path(out_path)
        p.write_bytes(b"fresh-fp32")
        Path(f"{p}.data").write_bytes(b"fresh-fp32-data")

    # 1. Silent quantizer no-op must NOT pass using stale model_quantized.onnx, and must leave out_dir untouched
    _install_fake_export_stack(
        monkeypatch,
        export_fn=_export_with_data,
        quantize_fn=lambda **_kw: None,
    )
    with pytest.raises(RuntimeError, match="missing or empty"):
        exporter.export_huggingface_to_onnx(
            task="classifier",
            model_id="org/clf",
            output_dir=out_dir,
            quantize_int8=True,
        )
    assert {p.name: p.read_bytes() for p in out_dir.iterdir()} == prior_snapshot
    assert not list(tmp_path.glob("*.staging-*"))
    assert not list(tmp_path.glob("*.backup-*"))

    # 2. Empty (0-byte) model_quantized.onnx must leave out_dir untouched
    _install_fake_export_stack(
        monkeypatch,
        export_fn=_export_with_data,
        quantize_fn=lambda *, model_output, **_kw: Path(model_output).write_bytes(b""),
    )
    with pytest.raises(RuntimeError, match="missing or empty"):
        exporter.export_huggingface_to_onnx(
            task="classifier",
            model_id="org/clf",
            output_dir=out_dir,
            quantize_int8=True,
        )
    assert {p.name: p.read_bytes() for p in out_dir.iterdir()} == prior_snapshot
    assert not list(tmp_path.glob("*.staging-*"))

    # 3. Unloadable model_quantized.onnx (ORT raises) must leave out_dir untouched
    def _boom_ort(_path, **_kw):
        raise RuntimeError("corrupt quantized graph")

    _install_fake_export_stack(
        monkeypatch,
        export_fn=_export_with_data,
        quantize_fn=lambda *, model_output, **_kw: Path(model_output).write_bytes(b"bad-int8"),
        ort_session_fn=_boom_ort,
    )
    with pytest.raises(RuntimeError, match="corrupt quantized graph"):
        exporter.export_huggingface_to_onnx(
            task="classifier",
            model_id="org/clf",
            output_dir=out_dir,
            quantize_int8=True,
        )
    assert {p.name: p.read_bytes() for p in out_dir.iterdir()} == prior_snapshot
    assert not list(tmp_path.glob("*.staging-*"))

    # 4. Valid quantized artifact promotes cleanly, removing stale .onnx* & orphan data while keeping unrelated files
    def _quant_with_data(*, model_output, **_kw):
        p = Path(model_output)
        p.write_bytes(b"valid-int8")
        Path(f"{p}.data").write_bytes(b"valid-int8-data")

    _install_fake_export_stack(
        monkeypatch,
        export_fn=_export_with_data,
        quantize_fn=_quant_with_data,
    )
    out = exporter.export_huggingface_to_onnx(
        task="classifier",
        model_id="org/clf",
        output_dir=out_dir,
        quantize_int8=True,
    )
    assert out == out_dir / "model_quantized.onnx"
    assert not (out_dir / "model.onnx").exists()
    assert not (out_dir / "model.onnx.data").exists()
    assert not (out_dir / "model_int8.onnx").exists()
    assert not (out_dir / "model_int8.onnx.data").exists()
    assert not (out_dir / "orphan.onnx.data").exists()
    assert (out_dir / "model_quantized.onnx.data").read_bytes() == b"valid-int8-data"
    assert (out_dir / "README.md").read_text(encoding="utf-8") == "keep-me"
    assert json.loads((out_dir / "idm_model_meta.json").read_text(encoding="utf-8"))["quantized_int8"] is True
    assert not list(tmp_path.glob("*.staging-*"))
    assert not list(tmp_path.glob("*.backup-*"))


def test_export_no_quantize_cleans_stale_int8_and_orphaned_data(tmp_path, monkeypatch):
    out_dir = tmp_path / "fp32_out"
    out_dir.mkdir(parents=True)
    (out_dir / "model_quantized.onnx").write_bytes(b"stale-quantized")
    (out_dir / "model_quantized.onnx.data").write_bytes(b"stale-quantized-data")
    (out_dir / "model_int8.onnx").write_bytes(b"stale-int8")
    (out_dir / "model_int8.onnx.data").write_bytes(b"stale-int8-data")
    (out_dir / "model.onnx.data").write_bytes(b"stale-fp32-data")

    _install_fake_export_stack(monkeypatch, include_ort=False)
    out = exporter.export_huggingface_to_onnx(
        task="classifier",
        model_id="org/clf",
        output_dir=out_dir,
        quantize_int8=False,
    )
    assert out == out_dir / "model.onnx"
    assert out.is_file()
    assert not (out_dir / "model_quantized.onnx").exists()
    assert not (out_dir / "model_quantized.onnx.data").exists()
    assert not (out_dir / "model_int8.onnx").exists()
    assert not (out_dir / "model_int8.onnx.data").exists()
    assert not (out_dir / "model.onnx.data").exists()


def test_export_pad_token_guard_embedding_metadata_and_cli_flags(tmp_path, monkeypatch):
    # 1. Missing pad_token falls back to eos_token before warmup
    emb_src = tmp_path / "emb_src"
    (emb_src / "1_Pooling").mkdir(parents=True)
    (emb_src / "1_Pooling" / "config.json").write_text(
        json.dumps({"pooling_mode_lasttoken": True}),
        encoding="utf-8",
    )
    tok_eos = _FakeTokenizer(pad_token=None, pad_token_id=None, eos_token="<|endoftext|>", eos_token_id=42)
    _install_fake_export_stack(monkeypatch, tokenizer=tok_eos, model=_FakeModel())
    out_dir = tmp_path / "emb_out"

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "export_onnx_models.py",
            "--task", "embedding",
            "--model-id", str(emb_src),
            "--output-dir", str(out_dir),
            "--pooling", "auto",
            "--max-length", "512",
            "--no-quantize",
        ],
    )
    exporter.main()
    assert tok_eos.pad_token == "<|endoftext|>"
    assert tok_eos.pad_token_id == 42
    meta = json.loads((out_dir / "idm_model_meta.json").read_text(encoding="utf-8"))
    assert meta["pooling"] == "last_token"
    assert meta["max_length"] == 512
    assert meta["opset_version"] == 14
    assert meta["id2label"] is None
    assert meta["num_labels"] is None
    assert meta["model_name"] == "emb_src"

    # 2. Tokenizer with no pad/eos/unk raises ValueError before saving anything
    tok_none = _FakeTokenizer(
        pad_token=None, pad_token_id=None,
        eos_token=None, eos_token_id=None,
        unk_token=None, unk_token_id=None,
    )
    _install_fake_export_stack(monkeypatch, tokenizer=tok_none, model=_FakeModel())
    no_pad_out = tmp_path / "no_pad_out"
    with pytest.raises(ValueError, match="pad_token"):
        exporter.export_huggingface_to_onnx(
            task="embedding",
            model_id="org/no-pad",
            output_dir=no_pad_out,
        )
    assert not no_pad_out.exists()

    # 3. --id2label rejected for embedding task; invalid max_length rejected
    dummy_labels = tmp_path / "labels.json"
    dummy_labels.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="--id2label"):
        exporter.export_huggingface_to_onnx(
            task="embedding",
            model_id="org/emb",
            output_dir=tmp_path / "bad1",
            id2label_path=dummy_labels,
        )
    with pytest.raises(ValueError, match="max_length"):
        exporter.export_huggingface_to_onnx(
            task="embedding",
            model_id="org/emb",
            output_dir=tmp_path / "bad2",
            max_length=0,
        )
    with pytest.raises(ValueError, match="max_length"):
        exporter.export_huggingface_to_onnx(
            task="embedding",
            model_id="org/emb",
            output_dir=tmp_path / "bad3",
            max_length=True,  # type: ignore[arg-type]
        )

    # 4. Path("./").name == "" resolves to non-empty name
    assert exporter._resolve_model_name("./") != ""
    assert exporter._resolve_model_name(".") != ""


def test_detect_pooling_mode_hf_cache_and_bge_warning(tmp_path, monkeypatch, capsys):
    # 1. Remote Hub ID hits cached 1_Pooling/config.json with local_files_only=True
    cached_pool = tmp_path / "cached_pooling.json"
    cached_pool.write_text(json.dumps({"pooling_mode_cls_token": True}), encoding="utf-8")
    dl_calls = []

    def fake_hf_hub_download(**kwargs):
        dl_calls.append(kwargs)
        return str(cached_pool)

    monkeypatch.setitem(
        sys.modules,
        "huggingface_hub",
        types.SimpleNamespace(hf_hub_download=fake_hf_hub_download),
    )
    mode = exporter._detect_pooling_mode("BAAI/bge-small-zh-v1.5", "auto", revision="main")
    assert mode == "cls"
    assert dl_calls == [
        {
            "repo_id": "BAAI/bge-small-zh-v1.5",
            "filename": "1_Pooling/config.json",
            "local_files_only": True,
            "revision": "main",
        }
    ]
    assert capsys.readouterr().err == ""

    # 2. Missing cache entry for BGE name or model_type emits warning on stderr and falls back to mean
    def missing_hf_hub_download(**_kwargs):
        raise FileNotFoundError("not cached")

    monkeypatch.setitem(
        sys.modules,
        "huggingface_hub",
        types.SimpleNamespace(hf_hub_download=missing_hf_hub_download),
    )
    assert exporter._detect_pooling_mode("BAAI/bge-small-zh-v1.5", "auto") == "mean"
    assert "bge" in capsys.readouterr().err.lower()

    assert exporter._detect_pooling_mode("org/custom-embedder", "auto", model_type="bge") == "mean"
    assert "bge" in capsys.readouterr().err.lower()

    # Non-BGE fallback stays quiet
    assert exporter._detect_pooling_mode("org/custom-embedder", "auto", model_type="bert") == "mean"
    assert capsys.readouterr().err == ""


def test_promote_staged_bundle_rollback_and_embedding_removes_stale_id2label(tmp_path, monkeypatch):
    # 1. Mid-promotion error restores original output_dir contents completely
    out_dir = tmp_path / "rollback_out"
    stage_dir = tmp_path / "stage_dir"
    out_dir.mkdir()
    stage_dir.mkdir()
    (out_dir / "model.onnx").write_bytes(b"old-onnx")
    (out_dir / "idm_model_meta.json").write_text('{"v":1}', encoding="utf-8")
    (out_dir / "id2label.json").write_text('{"0":"Old"}', encoding="utf-8")
    (out_dir / "keep.txt").write_text("unrelated", encoding="utf-8")
    (stage_dir / "model_quantized.onnx").write_bytes(b"new-int8")
    (stage_dir / "idm_model_meta.json").write_text('{"v":2}', encoding="utf-8")

    real_replace = exporter.os.replace
    calls = {"promote_n": 0}

    def flaky_replace(src, dst):
        if Path(src).parent == stage_dir:
            calls["promote_n"] += 1
            if calls["promote_n"] == 2:
                raise OSError("simulated disk failure")
        return real_replace(src, dst)

    monkeypatch.setattr(exporter.os, "replace", flaky_replace)
    with pytest.raises(OSError, match="simulated disk failure"):
        exporter._promote_staged_bundle(stage_dir, out_dir, task="embedding")

    assert (out_dir / "model.onnx").read_bytes() == b"old-onnx"
    assert (out_dir / "idm_model_meta.json").read_text(encoding="utf-8") == '{"v":1}'
    assert (out_dir / "id2label.json").read_text(encoding="utf-8") == '{"0":"Old"}'
    assert (out_dir / "keep.txt").read_text(encoding="utf-8") == "unrelated"
    assert not (out_dir / "model_quantized.onnx").exists()
    assert not list(tmp_path.glob("*.backup-*"))

    # 2. Successful embedding promotion removes stale id2label.json while keeping unrelated files
    monkeypatch.setattr(exporter.os, "replace", real_replace)
    (stage_dir / "idm_model_meta.json").write_text('{"v":2}', encoding="utf-8")
    (stage_dir / "model_quantized.onnx").write_bytes(b"new-int8")
    exporter._promote_staged_bundle(stage_dir, out_dir, task="embedding")
    assert not (out_dir / "model.onnx").exists()
    assert not (out_dir / "id2label.json").exists()
    assert (out_dir / "model_quantized.onnx").read_bytes() == b"new-int8"
    assert (out_dir / "idm_model_meta.json").read_text(encoding="utf-8") == '{"v":2}'
    assert (out_dir / "keep.txt").read_text(encoding="utf-8") == "unrelated"
