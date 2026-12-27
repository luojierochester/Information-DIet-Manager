"""Export & INT8-quantize HuggingFace models to local ONNX Runtime bundles,
plus pure-stdlib ONNX IR v8 builders for deterministic offline verification.

Usage (when torch + transformers + onnxruntime are installed in an offline-export venv):
  python scripts/export_onnx_models.py --task embedding --model-id BAAI/bge-small-zh-v1.5 --output-dir models/embedding --quantize-int8
  python scripts/export_onnx_models.py --task classifier --model-id ./trained_classifier --output-dir models/classifier --quantize-int8
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import tempfile
from typing import Dict, List, Optional, Sequence, Tuple

# Canonical label maps aligned with src/hyh/local_analysis_pipeline.py.
DEFAULT_CLASSIFIER_ID2LABEL: Dict[int, str] = {
    0: "Entertainment",
    1: "Learning",
    2: "News",
    3: "Other",
    4: "Shopping",
    5: "Social",
    6: "Tools",
}
DEFAULT_SENTIMENT_ID2LABEL: Dict[int, str] = {
    0: "Negative",
    1: "Neutral",
    2: "Positive",
}
SUPPORTED_POOLING_MODES = frozenset({"mean", "cls", "last_token"})
STALE_TOKENIZER_FILES = frozenset(
    {
        "tokenizer.json",
        "vocab.txt",
        "tokenizer_config.json",
        "special_tokens_map.json",
        "sentencepiece.bpe.model",
        "spm.model",
        "merges.txt",
        "vocab.json",
        "added_tokens.json",
    }
)
OPSET_VERSION = 14
_SHA256_CHUNK_SIZE = 1024 * 1024
_HF_DEFAULT_LABEL_RE = re.compile(r"^LABEL_\d+$", re.IGNORECASE)
_INT_KEY_RE = re.compile(r"^-?\d+$")


# ---------------------------------------------------------------------------
# Pure-stdlib ONNX IR v8 (opset 13) Protobuf wire builders (zero external deps)
# ---------------------------------------------------------------------------

def _varint(value: int) -> bytes:
    if value < 0:
        value += 1 << 64
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out)


def _tag(field_num: int, wire_type: int) -> bytes:
    return _varint((field_num << 3) | wire_type)


def _pb_int(field_num: int, value: int) -> bytes:
    return _tag(field_num, 0) + _varint(value)


def _pb_bytes(field_num: int, data: bytes) -> bytes:
    return _tag(field_num, 2) + _varint(len(data)) + data


def _pb_str(field_num: int, text: str) -> bytes:
    return _pb_bytes(field_num, text.encode("utf-8"))


def _onnx_shape(dims: Sequence[int | str]) -> bytes:
    parts = bytearray()
    for d in dims:
        if isinstance(d, str):
            dim_msg = _pb_str(2, d)
        else:
            dim_msg = _pb_int(1, int(d))
        parts.extend(_pb_bytes(1, dim_msg))
    return bytes(parts)


def _onnx_value_info(name: str, elem_type: int, dims: Sequence[int | str]) -> bytes:
    tensor_type = _pb_int(1, elem_type) + _pb_bytes(2, _onnx_shape(dims))
    type_proto = _pb_bytes(1, tensor_type)
    return _pb_str(1, name) + _pb_bytes(2, type_proto)


def _onnx_tensor_float(name: str, dims: Sequence[int], values: Sequence[float]) -> bytes:
    parts = bytearray()
    for d in dims:
        parts.extend(_pb_int(1, int(d)))
    parts.extend(_pb_int(2, 1))  # TensorProto.FLOAT = 1
    parts.extend(_pb_str(8, name))
    raw = struct.pack(f"<{len(values)}f", *values)
    parts.extend(_pb_bytes(9, raw))
    return bytes(parts)


def _onnx_attr_int(name: str, value: int) -> bytes:
    # AttributeProto.INT = 2 (field 20)
    return _pb_str(1, name) + _pb_int(3, value) + _pb_int(20, 2)


def _onnx_attr_ints(name: str, values: Sequence[int]) -> bytes:
    # AttributeProto.INTS = 7 (field 20)
    parts = bytearray(_pb_str(1, name))
    for v in values:
        parts.extend(_pb_int(8, int(v)))
    parts.extend(_pb_int(20, 7))
    return bytes(parts)


def _onnx_node(
    op_type: str,
    inputs: Sequence[str],
    outputs: Sequence[str],
    *,
    name: str,
    attrs: Sequence[bytes] = (),
) -> bytes:
    parts = bytearray()
    for inp in inputs:
        parts.extend(_pb_str(1, inp))
    for out in outputs:
        parts.extend(_pb_str(2, out))
    parts.extend(_pb_str(3, name))
    parts.extend(_pb_str(4, op_type))
    for attr in attrs:
        parts.extend(_pb_bytes(5, attr))
    return bytes(parts)


def _onnx_model(graph_bytes: bytes, *, opset: int = 13) -> bytes:
    opset_proto = _pb_str(1, "") + _pb_int(2, opset)
    return (
        _pb_int(1, 8)  # ir_version = 8
        + _pb_str(2, "idm-onnx-exporter")
        + _pb_bytes(7, graph_bytes)
        + _pb_bytes(8, opset_proto)
    )


def write_synthetic_onnx_embedder_bundle(
    output_dir: Path,
    *,
    vocab_tokens: Optional[Sequence[str]] = None,
    dim: int = 64,
    quantized_name: bool = True,
) -> Path:
    """Emit a spec-valid ONNX IR v8 Gather embedding bundle for real ORT verification."""
    output_dir.mkdir(parents=True, exist_ok=True)
    base_vocab = list(
        vocab_tokens
        or [
            "[PAD]", "[UNK]", "[CLS]", "[SEP]",
            "rust", "tokio", "async", "llm", "transformer", "onnx", "sqlite", "fts5",
            "大", "模", "型", "推", "理", "量", "化", "注", "意", "力", "检", "索",
            "游", "戏", "音", "乐", "电", "影", "新", "闻", "购", "物", "工", "具",
        ]
    )
    vocab_size = len(base_vocab)

    # Orthogonal-like structured token embeddings so related tokens align semantically
    weights: List[float] = []
    for tok in base_vocab:
        row = [0.0] * dim
        if tok not in {"[PAD]", "[CLS]", "[SEP]"}:
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=16).digest()
            # Cluster AI/systems tokens onto dims 0..7 for semantic similarity tests
            if tok in {"llm", "transformer", "onnx", "大", "模", "型", "推", "理", "量", "化", "注", "意", "力"}:
                row[0] = 0.85
                row[1] = 0.45
            elif tok in {"rust", "tokio", "async", "sqlite", "fts5", "检", "索"}:
                row[2] = 0.85
                row[3] = 0.45
            for k in range(4, min(dim, 12)):
                row[k] = ((digest[k % 16] / 127.5) - 1.0) * 0.35
            norm = math.sqrt(sum(v * v for v in row)) or 1.0
            row = [v / norm for v in row]
        weights.extend(row)

    init_tensor = _onnx_tensor_float("embed_table", [vocab_size, dim], weights)
    gather_node = _onnx_node(
        "Gather",
        ["embed_table", "input_ids"],
        ["last_hidden_state"],
        name="token_gather",
        attrs=[_onnx_attr_int("axis", 0)],
    )
    # FLOAT = 1, INT64 = 7
    inp_vi = _onnx_value_info("input_ids", 7, ["batch", "seq"])
    out_vi = _onnx_value_info("last_hidden_state", 1, ["batch", "seq", dim])

    graph = (
        _pb_bytes(1, gather_node)
        + _pb_str(2, "idm_embedder_graph")
        + _pb_bytes(5, init_tensor)
        + _pb_bytes(11, inp_vi)
        + _pb_bytes(12, out_vi)
    )
    onnx_bytes = _onnx_model(graph, opset=13)
    filename = "model_quantized.onnx" if quantized_name else "model.onnx"
    onnx_path = output_dir / filename
    onnx_path.write_bytes(onnx_bytes)
    (output_dir / "vocab.txt").write_text("\n".join(base_vocab) + "\n", encoding="utf-8")
    (output_dir / "idm_model_meta.json").write_text(
        json.dumps(
            {
                "model_name": "bge-micro-zh",
                "pooling": "mean",
                "embedding_dim": dim,
                "sha256": hashlib.sha256(onnx_bytes).hexdigest(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return onnx_path


def write_synthetic_onnx_classifier_bundle(
    output_dir: Path,
    *,
    id2label: Dict[int, str],
    positive_tokens_by_class: Optional[Dict[int, Sequence[str]]] = None,
    hidden_dim: int = 16,
) -> Path:
    """Emit a spec-valid ONNX IR v8 Gather+ReduceMean+MatMul+Add classifier bundle."""
    output_dir.mkdir(parents=True, exist_ok=True)
    num_labels = len(id2label)
    vocab = ["[PAD]", "[UNK]", "[CLS]", "[SEP]"]
    token_class_map: Dict[str, int] = {}
    for cls_idx, toks in (positive_tokens_by_class or {}).items():
        for t in toks:
            tl = t.lower()
            if tl not in vocab:
                vocab.append(tl)
            token_class_map[tl] = int(cls_idx)

    vocab_size = len(vocab)
    emb_weights: List[float] = []
    for tok in vocab:
        row = [0.0] * hidden_dim
        if tok in token_class_map:
            target_cls = token_class_map[tok] % hidden_dim
            row[target_cls] = 4.0
        emb_weights.extend(row)

    cls_weights: List[float] = []
    for h in range(hidden_dim):
        for c in range(num_labels):
            cls_weights.append(3.0 if (h == (c % hidden_dim)) else 0.0)
    cls_bias = [0.0] * num_labels

    n_gather = _onnx_node(
        "Gather", ["embed_table", "input_ids"], ["tok_emb"],
        name="cls_gather", attrs=[_onnx_attr_int("axis", 0)],
    )
    n_pool = _onnx_node(
        "ReduceMean", ["tok_emb"], ["pooled"],
        name="cls_pool", attrs=[_onnx_attr_ints("axes", [1]), _onnx_attr_int("keepdims", 0)],
    )
    n_matmul = _onnx_node("MatMul", ["pooled", "cls_weight"], ["proj"], name="cls_matmul")
    n_add = _onnx_node("Add", ["proj", "cls_bias"], ["logits"], name="cls_add")

    graph = (
        _pb_bytes(1, n_gather)
        + _pb_bytes(1, n_pool)
        + _pb_bytes(1, n_matmul)
        + _pb_bytes(1, n_add)
        + _pb_str(2, "idm_classifier_graph")
        + _pb_bytes(5, _onnx_tensor_float("embed_table", [vocab_size, hidden_dim], emb_weights))
        + _pb_bytes(5, _onnx_tensor_float("cls_weight", [hidden_dim, num_labels], cls_weights))
        + _pb_bytes(5, _onnx_tensor_float("cls_bias", [num_labels], cls_bias))
        + _pb_bytes(11, _onnx_value_info("input_ids", 7, ["batch", "seq"]))
        + _pb_bytes(12, _onnx_value_info("logits", 1, ["batch", num_labels]))
    )
    onnx_bytes = _onnx_model(graph, opset=13)
    onnx_path = output_dir / "model_quantized.onnx"
    onnx_path.write_bytes(onnx_bytes)
    (output_dir / "vocab.txt").write_text("\n".join(vocab) + "\n", encoding="utf-8")
    (output_dir / "config.json").write_text(
        json.dumps(
            {
                "id2label": {str(k): v for k, v in id2label.items()},
                "label2id": {v: int(k) for k, v in id2label.items()},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return onnx_path


# ---------------------------------------------------------------------------
# Offline HuggingFace -> ONNX FP32 / INT8 Quantization CLI
# ---------------------------------------------------------------------------

def _read_pooling_config(pool_cfg: Path) -> Optional[str]:
    if not pool_cfg.is_file():
        return None
    try:
        cfg = json.loads(pool_cfg.read_text(encoding="utf-8"))
        if isinstance(cfg, dict):
            if cfg.get("pooling_mode_cls_token"):
                return "cls"
            if cfg.get("pooling_mode_mean_tokens"):
                return "mean"
            if cfg.get("pooling_mode_lasttoken"):
                return "last_token"
    except (OSError, ValueError, TypeError):
        return None
    return None


def _offline_hub_enabled() -> bool:
    for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        if os.environ.get(key, "").strip().lower() in {"1", "true", "yes", "on"}:
            return True
    return False


def _sha256_file_stream(path: Path, *, chunk_size: int = _SHA256_CHUNK_SIZE) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _detect_pooling_mode(
    model_id: str,
    pooling: str,
    *,
    revision: Optional[str] = None,
    model_type: Optional[str] = None,
) -> str:
    if pooling != "auto":
        if pooling not in SUPPORTED_POOLING_MODES:
            raise ValueError(f"Unsupported pooling mode: {pooling!r}")
        return pooling

    local_path = Path(model_id)
    if local_path.is_dir():
        detected = _read_pooling_config(local_path / "1_Pooling" / "config.json")
        if detected is not None:
            return detected
    else:
        try:
            from huggingface_hub import hf_hub_download  # type: ignore
        except ImportError:
            hf_hub_download = None
        if hf_hub_download is not None:
            base_kwargs: Dict[str, object] = {
                "repo_id": model_id,
                "filename": "1_Pooling/config.json",
            }
            if revision:
                base_kwargs["revision"] = revision
            # Check local HF cache first; if absent and online Hub access is enabled, fetch 1_Pooling/config.json.
            attempts: List[Dict[str, object]] = [{**base_kwargs, "local_files_only": True}]
            if not _offline_hub_enabled():
                attempts.append(dict(base_kwargs))
            for dl_kwargs in attempts:
                try:
                    cfg_path = hf_hub_download(**dl_kwargs)
                    detected = _read_pooling_config(Path(cfg_path))
                    if detected is not None:
                        return detected
                except (OSError, ValueError, TypeError):
                    continue

    if "bge" in str(model_id or "").lower() or "bge" in str(model_type or "").lower():
        print(
            f"WARNING: Could not find 1_Pooling/config.json for {model_id!r}; "
            "falling back to pooling='mean'. BGE models typically require --pooling cls.",
            file=sys.stderr,
        )
    return "mean"


def _resolve_model_name(model_id: str) -> str:
    raw = str(model_id or "").strip()
    if not raw:
        return "onnx-model"
    p = Path(raw)
    return p.name or p.resolve().name or "onnx-model"


def _ensure_pad_token(tokenizer: object) -> None:
    pad_tok = getattr(tokenizer, "pad_token", None)
    has_pad_id_attr = hasattr(tokenizer, "pad_token_id")
    if pad_tok is not None and (not has_pad_id_attr or getattr(tokenizer, "pad_token_id", None) is not None):
        return
    for fallback_attr in ("eos_token", "unk_token"):
        tok = getattr(tokenizer, fallback_attr, None)
        tok_id_attr = f"{fallback_attr}_id"
        tok_id = getattr(tokenizer, tok_id_attr, None)
        if tok is not None and (tok_id is not None or not hasattr(tokenizer, tok_id_attr)):
            setattr(tokenizer, "pad_token", tok)
            if has_pad_id_attr and tok_id is not None:
                setattr(tokenizer, "pad_token_id", tok_id)
            return
    raise ValueError(
        "Tokenizer is missing pad_token (and no eos_token/unk_token fallback); "
        "cannot export with padding='max_length'"
    )


def _validate_id2label(
    raw_id2label: object,
    *,
    task: str,
    allow_custom_labels: bool = False,
    num_labels: Optional[int] = None,
) -> Dict[int, str]:
    if not isinstance(raw_id2label, dict) or not raw_id2label:
        raise ValueError(f"{task} model requires a non-empty id2label mapping")
    parsed: Dict[int, str] = {}
    for k, v in raw_id2label.items():
        if isinstance(k, bool):
            raise ValueError(f"Boolean key in id2label is not allowed: {k!r}")
        if isinstance(k, int):
            idx = k
        elif isinstance(k, str) and _INT_KEY_RE.fullmatch(k.strip()):
            idx = int(k.strip())
        else:
            raise ValueError(f"Invalid integer key in id2label: {k!r}")
        if idx < 0:
            raise ValueError(f"Negative key in id2label is not allowed: {idx}")
        if idx in parsed:
            raise ValueError(f"Duplicate integer key in id2label: {idx}")
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"Invalid empty or non-string label for index {idx}: {v!r}")
        parsed[idx] = v.strip()

    if all(_HF_DEFAULT_LABEL_RE.fullmatch(label) for label in parsed.values()):
        raise ValueError(
            "Refusing to export default HuggingFace LABEL_* id2label mapping; "
            "provide real labels via config.json or --id2label"
        )

    if num_labels is not None:
        if isinstance(num_labels, bool) or not isinstance(num_labels, int) or num_labels <= 0:
            raise ValueError(f"Invalid model config num_labels: {num_labels!r}")
        expected_count = num_labels
    else:
        expected_count = len(parsed)

    if len(parsed) != expected_count or set(parsed.keys()) != set(range(expected_count)):
        raise ValueError(
            f"id2label keys must be contiguous 0..{expected_count - 1}; got {sorted(parsed.keys())}"
        )

    ordered = {i: parsed[i] for i in range(expected_count)}
    if not allow_custom_labels:
        expected = DEFAULT_CLASSIFIER_ID2LABEL if task == "classifier" else DEFAULT_SENTIMENT_ID2LABEL
        if ordered != expected:
            raise ValueError(
                f"{task} id2label does not match canonical mapping {expected!r}; got {ordered!r}. "
                "Fix the model label order/names, pass --id2label, or pass --allow-custom-labels."
            )
    return ordered


def _verify_onnx_file(onnx_path: Path) -> None:
    if not onnx_path.is_file() or onnx_path.stat().st_size <= 0:
        raise RuntimeError(f"Exported ONNX artifact is missing or empty: {onnx_path}")
    try:
        import onnxruntime as ort  # type: ignore
    except ImportError:
        return
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    opts.inter_op_num_threads = 1
    available = list(ort.get_available_providers())
    providers = [p for p in ("CPUExecutionProvider",) if p in available] or available
    session = ort.InferenceSession(str(onnx_path), sess_options=opts, providers=providers)
    del session


def _cleanup_orphaned_onnx_data(output_dir: Path) -> None:
    for data_file in output_dir.glob("*.onnx.data"):
        base_onnx = data_file.with_name(data_file.name[: -len(".data")])
        if not base_onnx.is_file():
            data_file.unlink(missing_ok=True)


def _promote_staged_bundle(
    stage_dir: Path,
    output_dir: Path,
    *,
    task: str,
) -> None:
    """Atomically promote verified staged artifacts into output_dir with rollback on error."""
    existed_before = output_dir.exists()
    output_dir.mkdir(parents=True, exist_ok=True)
    staged_items = sorted(stage_dir.iterdir(), key=lambda p: p.name)
    to_replace_names = {p.name for p in staged_items}
    # Always prune stale tokenizer artifacts (e.g. fast->slow tokenizer switch) atomically under backup rollback.
    to_replace_names.update(STALE_TOKENIZER_FILES)
    if task == "embedding":
        to_replace_names.add("id2label.json")

    backed_up: List[Tuple[Path, Path]] = []
    promoted: List[Path] = []
    with tempfile.TemporaryDirectory(
        prefix=f".{output_dir.name}.backup-",
        dir=str(output_dir.resolve().parent),
    ) as backup_root:
        backup_dir = Path(backup_root)
        try:
            for existing in sorted(output_dir.iterdir(), key=lambda p: p.name):
                if existing.name in to_replace_names or (
                    existing.is_file()
                    and (existing.name.endswith(".onnx") or existing.name.endswith(".onnx.data"))
                ):
                    backup_path = backup_dir / existing.name
                    os.replace(existing, backup_path)
                    backed_up.append((backup_path, existing))

            for staged in staged_items:
                dest = output_dir / staged.name
                os.replace(staged, dest)
                promoted.append(dest)
        except BaseException:
            for dest in reversed(promoted):
                if dest.is_dir():
                    shutil.rmtree(dest, ignore_errors=True)
                else:
                    dest.unlink(missing_ok=True)
            for backup_path, orig_path in reversed(backed_up):
                if backup_path.exists():
                    os.replace(backup_path, orig_path)
            if not existed_before:
                try:
                    output_dir.rmdir()
                except OSError:
                    pass
            raise


def export_huggingface_to_onnx(
    *,
    task: str,
    model_id: str,
    output_dir: Path,
    quantize_int8: bool = True,
    max_length: int = 256,
    pooling: str = "auto",
    revision: Optional[str] = None,
    use_safetensors: bool = True,
    id2label_path: Optional[Path] = None,
    allow_custom_labels: bool = False,
) -> Path:
    if task not in ("embedding", "classifier", "sentiment"):
        raise ValueError(f"Unsupported task: {task!r}")
    if isinstance(max_length, bool) or not isinstance(max_length, int) or max_length < 1:
        raise ValueError(f"max_length must be a positive integer; got {max_length!r}")
    if task == "embedding" and id2label_path is not None:
        raise ValueError("--id2label is only supported for classifier and sentiment tasks")
    if pooling != "auto" and pooling not in SUPPORTED_POOLING_MODES:
        raise ValueError(f"Unsupported pooling mode: {pooling!r}")

    override_id2label: Optional[object] = None
    if id2label_path is not None:
        override_id2label = json.loads(Path(id2label_path).read_text(encoding="utf-8"))

    import torch  # type: ignore
    from transformers import AutoModel, AutoModelForSequenceClassification, AutoTokenizer  # type: ignore

    load_kwargs: Dict[str, object] = {"trust_remote_code": False}
    if revision:
        load_kwargs["revision"] = revision
    tokenizer = AutoTokenizer.from_pretrained(model_id, **load_kwargs)
    _ensure_pad_token(tokenizer)

    model_kwargs: Dict[str, object] = {**load_kwargs, "use_safetensors": use_safetensors}
    resolved_id2label: Optional[Dict[int, str]] = None
    resolved_pooling: Optional[str] = None
    if task == "embedding":
        model = AutoModel.from_pretrained(model_id, **model_kwargs)
        model_type = getattr(getattr(model, "config", None), "model_type", None)
        resolved_pooling = _detect_pooling_mode(
            model_id,
            pooling,
            revision=revision,
            model_type=str(model_type) if model_type is not None else None,
        )
    else:
        model = AutoModelForSequenceClassification.from_pretrained(model_id, **model_kwargs)
        raw_id2label = (
            override_id2label
            if id2label_path is not None
            else getattr(model.config, "id2label", None)
        )
        raw_num_labels = getattr(model.config, "num_labels", None)
        resolved_id2label = _validate_id2label(
            raw_id2label,
            task=task,
            allow_custom_labels=allow_custom_labels,
            num_labels=raw_num_labels if raw_num_labels is not None else None,
        )
        model.config.id2label = dict(resolved_id2label)
        model.config.label2id = {v: k for k, v in resolved_id2label.items()}
        model.config.num_labels = len(resolved_id2label)

    output_dir = Path(output_dir)
    staging_parent = output_dir.resolve().parent
    staging_parent.mkdir(parents=True, exist_ok=True)
    final_filename = "model_quantized.onnx" if quantize_int8 else "model.onnx"

    with tempfile.TemporaryDirectory(
        prefix=f".{output_dir.name}.staging-",
        dir=str(staging_parent),
    ) as staging_root:
        stage_dir = Path(staging_root)
        tokenizer.save_pretrained(stage_dir)
        if resolved_id2label is not None:
            model.config.save_pretrained(stage_dir)
            (stage_dir / "id2label.json").write_text(
                json.dumps({str(k): v for k, v in resolved_id2label.items()}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        model.eval()

        dummy = tokenizer(
            ["Information Diet Manager ONNX export warmup"],
            padding="max_length",
            truncation=True,
            max_length=min(32, max_length),
            return_tensors="pt",
        )
        input_names = ["input_ids", "attention_mask"]
        args: Tuple[object, ...] = (dummy["input_ids"], dummy["attention_mask"])
        dynamic_axes = {
            "input_ids": {0: "batch", 1: "seq"},
            "attention_mask": {0: "batch", 1: "seq"},
        }
        if "token_type_ids" in dummy:
            input_names.append("token_type_ids")
            args = (*args, dummy["token_type_ids"])
            dynamic_axes["token_type_ids"] = {0: "batch", 1: "seq"}

        output_name = "last_hidden_state" if task == "embedding" else "logits"
        dynamic_axes[output_name] = {0: "batch", 1: "seq"} if task == "embedding" else {0: "batch"}

        fp32_path = stage_dir / "model.onnx"
        with torch.no_grad():
            torch.onnx.export(
                model,
                args,
                str(fp32_path),
                input_names=input_names,
                output_names=[output_name],
                dynamic_axes=dynamic_axes,
                opset_version=OPSET_VERSION,
                do_constant_folding=True,
            )

        staged_final_path = fp32_path
        int8_path = stage_dir / "model_quantized.onnx"
        alt_int8_path = stage_dir / "model_int8.onnx"
        if quantize_int8:
            from onnxruntime.quantization import QuantType, quantize_dynamic  # type: ignore

            quantize_dynamic(
                model_input=str(fp32_path),
                model_output=str(int8_path),
                weight_type=QuantType.QInt8,
            )
            _verify_onnx_file(int8_path)
            fp32_path.unlink(missing_ok=True)
            alt_int8_path.unlink(missing_ok=True)
            _cleanup_orphaned_onnx_data(stage_dir)
            staged_final_path = int8_path
        else:
            _verify_onnx_file(fp32_path)
            int8_path.unlink(missing_ok=True)
            alt_int8_path.unlink(missing_ok=True)
            _cleanup_orphaned_onnx_data(stage_dir)

        digest = _sha256_file_stream(staged_final_path)
        external_data_path = Path(f"{staged_final_path}.data")
        external_data_sha256 = (
            _sha256_file_stream(external_data_path) if external_data_path.is_file() else None
        )
        (stage_dir / "idm_model_meta.json").write_text(
            json.dumps(
                {
                    "task": task,
                    "model_name": _resolve_model_name(model_id),
                    "revision": revision,
                    "quantized_int8": quantize_int8,
                    "pooling": resolved_pooling,
                    "id2label": (
                        {str(k): v for k, v in resolved_id2label.items()}
                        if resolved_id2label is not None
                        else None
                    ),
                    "num_labels": len(resolved_id2label) if resolved_id2label is not None else None,
                    "max_length": int(max_length),
                    "opset_version": OPSET_VERSION,
                    "sha256": digest,
                    "external_data_file": external_data_path.name if external_data_sha256 is not None else None,
                    "external_data_sha256": external_data_sha256,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
            newline="\n",
        )
        _promote_staged_bundle(stage_dir, output_dir, task=task)

    return output_dir / final_filename


def main() -> None:
    parser = argparse.ArgumentParser(description="Export & INT8-quantize models for IDM ONNX Runtime")
    parser.add_argument("--task", choices=("embedding", "classifier", "sentiment"), required=True)
    parser.add_argument("--model-id", required=True, help="Local directory or HuggingFace model ID")
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--pooling", choices=("auto", "mean", "cls", "last_token"), default="auto")
    parser.add_argument("--max-length", type=int, default=256, help="Max token length recorded for runtime")
    parser.add_argument("--id2label", type=Path, default=None, help="Optional JSON file overriding config.id2label")
    parser.add_argument(
        "--allow-custom-labels",
        action="store_true",
        help="Allow non-canonical label names/order for classifier or sentiment exports",
    )
    parser.add_argument("--revision", default=None, help="Optional pinned HuggingFace commit/tag revision")
    parser.add_argument("--no-quantize", action="store_true", help="Keep FP32 weights instead of INT8")
    args = parser.parse_args()
    out = export_huggingface_to_onnx(
        task=args.task,
        model_id=args.model_id,
        output_dir=args.output_dir,
        quantize_int8=not args.no_quantize,
        max_length=args.max_length,
        pooling=args.pooling,
        revision=args.revision,
        id2label_path=args.id2label,
        allow_custom_labels=args.allow_custom_labels,
    )
    print(f"Exported ONNX bundle: {out}")


if __name__ == "__main__":
    main()
