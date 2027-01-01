"""Local Model Hub readiness inspector (pure stdlib, strictly offline / loopback-only).

Inspects local ONNX Runtime availability, validated ONNX model bundles under
``<db_dir>/models/`` (rejecting symlinks and Windows junctions/reparse points),
and optional local loopback Ollama ``/api/tags`` availability with DNS-pinned
loopback verification, strict timeout (<= 0.8s), redirect blocking, and bounded
response size (<= 256 KiB).

Never makes external internet requests and never leaks OS usernames or absolute
filesystem paths in API responses.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
from pathlib import Path
import stat
from typing import Any, Callable, Dict, List, Optional, Tuple

from .llm_nutrition import (
    DEFAULT_OLLAMA_PROBE_TIMEOUT_SECONDS,
    DEFAULT_OLLAMA_URL,
    MAX_OLLAMA_MODELS_RETURNED,
    MAX_OLLAMA_PROBE_TIMEOUT_SECONDS,
    MAX_OLLAMA_TAGS_BODY_BYTES,
    NutritionConfigError,
    _ProbePinnedHTTPConnection,
    _ProbePinnedHTTPSConnection,
    _compute_probe_per_address_timeout,
    _is_ollama_model_installed,
    _reject_json_constant,
    load_raw_llm_config,
    probe_local_ollama,
    validate_llm_endpoint,
)
from .local_inference import (
    _default_models_root,
    _is_hf_default_label_map,
    _parse_id2label_dict,
)
from .security import open_private_file_nofollow

_FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400

ONNX_TASKS: Tuple[Tuple[str, str], ...] = (
    ("classifier", "IDM_CLASSIFIER_MODEL_PATH"),
    ("sentiment", "IDM_SENTIMENT_MODEL_PATH"),
    ("embedding", "IDM_EMBEDDING_MODEL_PATH"),
)
_PREFERRED_ONNX_FILENAMES: Tuple[str, ...] = (
    "model_quantized.onnx",
    "model_int8.onnx",
    "model.onnx",
)

_MAX_TOKENIZER_JSON_BYTES = 32 * 1024 * 1024
_MAX_VOCAB_TXT_BYTES = 32 * 1024 * 1024
_MAX_ID2LABEL_JSON_BYTES = 256 * 1024

REDACTED_MODELS_DIR = "<app_data>/models"

RECOMMENDED_MODEL_CATALOG: Tuple[Dict[str, Any], ...] = (
    {
        "id": "qwen2.5:1.5b",
        "name": "Qwen 2.5 1.5B (Ollama)",
        "runtime": "ollama",
        "task": "nutrition",
        "approx_size_mb": 986,
        "min_ram_gb": 4,
        "command": "ollama pull qwen2.5:1.5b",
    },
    {
        "id": "qwen3:1.7b",
        "name": "Qwen 3 1.7B (Ollama)",
        "runtime": "ollama",
        "task": "nutrition",
        "approx_size_mb": 1360,
        "min_ram_gb": 4,
        "command": "ollama pull qwen3:1.7b",
    },
    {
        "id": "gemma3:1b",
        "name": "Gemma 3 1B (Ollama)",
        "runtime": "ollama",
        "task": "nutrition",
        "approx_size_mb": 815,
        "min_ram_gb": 4,
        "command": "ollama pull gemma3:1b",
    },
    {
        "id": "onnx-bge-small-zh-int8",
        "name": "BGE Small ZH v1.5 INT8 (ONNX)",
        "runtime": "onnx",
        "task": "embedding",
        "approx_size_mb": 26,
        "min_ram_gb": 2,
        "command": "python scripts/export_onnx_models.py --task embedding --model-id BAAI/bge-small-zh-v1.5 --output-dir models/embedding --pooling cls",
    },
    {
        "id": "onnx-modernbert-classifier-int8",
        "name": "ModernBERT Classifier INT8 (ONNX)",
        "runtime": "onnx",
        "task": "classifier",
        "approx_size_mb": 150,
        "min_ram_gb": 4,
        "command": "python scripts/export_onnx_models.py --task classifier --model-id <local-classifier-dir> --output-dir models/classifier",
    },
)


def is_onnxruntime_available() -> bool:
    """Return True when both ``onnxruntime`` and ``numpy`` are discoverable by Python's import machinery."""
    try:
        return (
            importlib.util.find_spec("onnxruntime") is not None
            and importlib.util.find_spec("numpy") is not None
        )
    except (ImportError, ValueError, AttributeError):
        return False


def _is_symlink_or_junction(path: Path) -> bool:
    """Detect POSIX/Windows symlinks, junctions, and reparse points without following them."""
    try:
        if path.is_symlink():
            return True
    except OSError:
        return True
    isjunction = getattr(os.path, "isjunction", None)
    if callable(isjunction):
        try:
            if isjunction(path):
                return True
        except OSError:
            return True
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    if os.name == "nt" and bool(getattr(st, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT):
        return True
    return False


def _safe_lstat_regular_file(path: Path) -> Optional[os.stat_result]:
    """Return lstat result only if ``path`` exists, is not a symlink/junction, and is a regular file."""
    if not os.path.lexists(path) or _is_symlink_or_junction(path):
        return None
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    return st


def _safe_read_json_dict(path: Path, *, max_bytes: int) -> Optional[Dict[str, Any]]:
    """Open a regular non-symlink JSON file safely (nofollow) and parse a JSON object."""
    st = _safe_lstat_regular_file(path)
    if st is None or st.st_size <= 0 or st.st_size > max_bytes:
        return None
    try:
        fd = open_private_file_nofollow(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except (OSError, RuntimeError):
        return None
    try:
        stream = os.fdopen(fd, "rb")
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        return None
    try:
        with stream:
            raw = stream.read(max_bytes + 1)
        if not raw or len(raw) > max_bytes:
            return None
        parsed = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
        return parsed if isinstance(parsed, dict) else None
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None


def _has_valid_tokenizer_json(model_dir: Path) -> bool:
    parsed = _safe_read_json_dict(model_dir / "tokenizer.json", max_bytes=_MAX_TOKENIZER_JSON_BYTES)
    return bool(parsed)


def _has_valid_vocab_txt(model_dir: Path) -> bool:
    vocab_path = model_dir / "vocab.txt"
    st = _safe_lstat_regular_file(vocab_path)
    if st is None or st.st_size <= 0 or st.st_size > _MAX_VOCAB_TXT_BYTES:
        return False
    try:
        fd = open_private_file_nofollow(vocab_path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except (OSError, RuntimeError):
        return False
    try:
        stream = os.fdopen(fd, "rb")
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        return False
    try:
        with stream:
            raw = stream.read(_MAX_VOCAB_TXT_BYTES + 1)
        if not raw or len(raw) > _MAX_VOCAB_TXT_BYTES:
            return False
        text = raw.decode("utf-8")
        return any(line.strip() for line in text.splitlines())
    except (OSError, UnicodeDecodeError):
        return False


def _has_valid_tokenizer(model_dir: Path) -> bool:
    tok_json = model_dir / "tokenizer.json"
    if os.path.lexists(tok_json):
        return _has_valid_tokenizer_json(model_dir)
    return _has_valid_vocab_txt(model_dir)


def _has_valid_id2label_json(model_dir: Path) -> bool:
    id2label_path = model_dir / "id2label.json"
    if os.path.lexists(id2label_path):
        parsed = _safe_read_json_dict(id2label_path, max_bytes=_MAX_ID2LABEL_JSON_BYTES)
        if not parsed:
            return False
        label_map = _parse_id2label_dict(parsed, source_name="id2label.json")
        if not label_map:
            return False
        return not _is_hf_default_label_map(label_map)

    config_path = model_dir / "config.json"
    if os.path.lexists(config_path):
        parsed_cfg = _safe_read_json_dict(config_path, max_bytes=_MAX_ID2LABEL_JSON_BYTES)
        if not parsed_cfg:
            return False
        label_map = _parse_id2label_dict(parsed_cfg.get("id2label"), source_name="config.json")
        if not label_map:
            return False
        return not _is_hf_default_label_map(label_map)

    return False


def _select_safe_onnx_candidate(task_dir: Path) -> Optional[Path]:
    """Select the preferred regular non-symlink ``.onnx`` file inside ``task_dir``."""
    for name in _PREFERRED_ONNX_FILENAMES:
        candidate = task_dir / name
        if os.path.lexists(candidate):
            if _is_symlink_or_junction(candidate):
                continue
            if _safe_lstat_regular_file(candidate) is not None:
                return candidate
    return None


def _inspect_onnx_bundle(task: str, onnx_file: Path, model_dir: Path) -> Optional[Dict[str, Any]]:
    st = _safe_lstat_regular_file(onnx_file)
    if st is None:
        return None
    size_bytes = int(st.st_size)
    ext_data_symlink = False
    ext_data = Path(f"{onnx_file}.data")
    if os.path.lexists(ext_data):
        if _is_symlink_or_junction(ext_data):
            ext_data_symlink = True
        else:
            ext_st = _safe_lstat_regular_file(ext_data)
            if ext_st is not None:
                size_bytes += int(ext_st.st_size)

    raw_mb = size_bytes / (1024.0 * 1024.0)
    size_mb = round(raw_mb, 3) if math.isfinite(raw_mb) and raw_mb >= 0.0 else 0.0

    has_tokenizer = _has_valid_tokenizer(model_dir)
    has_id2label = _has_valid_id2label_json(model_dir)

    requires_id2label = task in ("classifier", "sentiment")
    valid = (
        not ext_data_symlink
        and size_bytes > 0
        and has_tokenizer
        and (has_id2label if requires_id2label else True)
    )
    return {
        "task": task,
        "filename": onnx_file.name,
        "valid": bool(valid),
        "size_mb": size_mb,
        "has_tokenizer": bool(has_tokenizer),
        "has_id2label": bool(has_id2label),
    }


def inspect_installed_onnx_models(
    db_path: Optional[Path] = None,
    *,
    models_root: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Inspect local ONNX bundles for classifier, sentiment, and embedding without following symlinks."""
    root = models_root if models_root is not None else _default_models_root(db_path)
    root_is_safe_dir = (
        os.path.lexists(root)
        and not _is_symlink_or_junction(root)
        and root.is_dir()
    )

    installed: List[Dict[str, Any]] = []
    for task, env_var in ONNX_TASKS:
        raw_env = (os.environ.get(env_var) or "").strip() if models_root is None else ""
        if raw_env:
            target = Path(raw_env).expanduser()
        else:
            if not root_is_safe_dir:
                continue
            target = root / task

        if not os.path.lexists(target) or _is_symlink_or_junction(target):
            continue

        try:
            target_st = os.lstat(target)
        except OSError:
            continue

        if stat.S_ISREG(target_st.st_mode):
            if target.suffix.lower() != ".onnx":
                continue
            parent_dir = target.parent
            if _is_symlink_or_junction(parent_dir):
                continue
            entry = _inspect_onnx_bundle(task, target, parent_dir)
            if entry is not None:
                installed.append(entry)
        elif stat.S_ISDIR(target_st.st_mode):
            onnx_file = _select_safe_onnx_candidate(target)
            if onnx_file is None:
                continue
            entry = _inspect_onnx_bundle(task, onnx_file, target)
            if entry is not None:
                installed.append(entry)

    return installed


def probe_ollama_tags(
    endpoint: str = DEFAULT_OLLAMA_URL,
    *,
    timeout: float = DEFAULT_OLLAMA_PROBE_TIMEOUT_SECONDS,
    resolver: Optional[Callable[..., Any]] = None,
) -> Tuple[bool, List[str]]:
    """Probe local loopback Ollama ``/api/tags`` with DNS-pinned loopback verification.

    Delegates to ``llm_nutrition.probe_local_ollama`` so all Ollama probing shares a
    single hardened loopback/timeout/redirect/body-cap implementation.
    """
    return probe_local_ollama(endpoint, timeout=timeout, resolver=resolver)


def _build_recommended_catalog(
    installed_onnx: List[Dict[str, Any]],
    ollama_models: List[str],
) -> List[Dict[str, Any]]:
    valid_onnx_tasks = {entry["task"] for entry in installed_onnx if entry.get("valid") is True}
    catalog: List[Dict[str, Any]] = []
    for item in RECOMMENDED_MODEL_CATALOG:
        if item["runtime"] == "ollama":
            is_installed = _is_ollama_model_installed(item["id"], ollama_models)
        elif item["runtime"] == "onnx":
            is_installed = item["task"] in valid_onnx_tasks
        else:
            is_installed = False
        catalog.append({
            "id": item["id"],
            "name": item["name"],
            "runtime": item["runtime"],
            "task": item["task"],
            "approx_size_mb": item["approx_size_mb"],
            "min_ram_gb": item["min_ram_gb"],
            "command": item["command"],
            "installed": bool(is_installed),
        })
    return catalog


def get_model_hub_status(
    db_path: Optional[Path] = None,
    *,
    models_root: Optional[Path] = None,
    ollama_endpoint: Optional[str] = None,
    probe_ollama: bool = True,
    probe_timeout: float = DEFAULT_OLLAMA_PROBE_TIMEOUT_SECONDS,
    resolver: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """Return local intelligence readiness across ONNX Runtime and loopback Ollama."""
    onnx_runtime_available = is_onnxruntime_available()
    installed_onnx = inspect_installed_onnx_models(db_path, models_root=models_root)

    ollama_configured = False
    active_model: Optional[str] = None
    configured_endpoint = DEFAULT_OLLAMA_URL
    if db_path is not None:
        try:
            raw_cfg = load_raw_llm_config(db_path)
            if raw_cfg.get("provider") == "ollama":
                ollama_configured = True
                configured_endpoint = str(raw_cfg.get("base_url") or DEFAULT_OLLAMA_URL)
                active_model = str(raw_cfg.get("model") or "") or None
        except Exception:
            ollama_configured = False
            configured_endpoint = DEFAULT_OLLAMA_URL
            active_model = None

    candidate_endpoint = ollama_endpoint if ollama_endpoint is not None else configured_endpoint
    try:
        safe_endpoint = validate_llm_endpoint("ollama", candidate_endpoint, allow_remote_api=False)
        endpoint_allowed = True
    except NutritionConfigError:
        safe_endpoint = DEFAULT_OLLAMA_URL
        endpoint_allowed = False

    if probe_ollama and endpoint_allowed:
        ollama_reachable, installed_models = probe_ollama_tags(
            safe_endpoint,
            timeout=probe_timeout,
            resolver=resolver,
        )
    else:
        ollama_reachable, installed_models = False, []

    has_valid_onnx = any(entry.get("valid") is True for entry in installed_onnx)
    if ollama_reachable and len(installed_models) > 0:
        engine_tier = "ollama_hybrid"
    elif onnx_runtime_available and has_valid_onnx:
        engine_tier = "onnx_local"
    else:
        engine_tier = "heuristic_only"

    recommended_catalog = _build_recommended_catalog(installed_onnx, installed_models)

    return {
        "engine_tier": engine_tier,
        "models_dir": REDACTED_MODELS_DIR,
        "onnx_runtime_available": bool(onnx_runtime_available),
        "installed_onnx": installed_onnx,
        "ollama": {
            "configured": bool(ollama_configured),
            "reachable": bool(ollama_reachable),
            "endpoint": safe_endpoint,
            "active_model": active_model,
            "installed_models": installed_models,
        },
        "recommended_catalog": recommended_catalog,
    }
