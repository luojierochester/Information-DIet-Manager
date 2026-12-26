"""Resolve the user's Hugging Face Hub cache without filesystem side effects.

Call before importing model dependencies; Hugging Face reads configuration at
import time. This module never changes environment variables or creates paths.
"""

import os
from pathlib import Path


def _env_or_default(key: str, default: str) -> str:
    value = os.environ.get(key)
    if value is None:
        return default
    stripped = value.strip()
    return stripped if stripped else default


def resolve_hub_cache() -> Path:
    """Follow Hugging Face's current/legacy cache environment precedence."""
    default_home = os.path.join(_env_or_default("XDG_CACHE_HOME", "~/.cache"), "huggingface")
    hf_home = os.path.expandvars(os.path.expanduser(_env_or_default("HF_HOME", default_home)))
    legacy_cache = _env_or_default("HUGGINGFACE_HUB_CACHE", os.path.join(hf_home, "hub"))
    hub_cache = _env_or_default("HF_HUB_CACHE", legacy_cache)
    return Path(os.path.expandvars(os.path.expanduser(hub_cache)))
