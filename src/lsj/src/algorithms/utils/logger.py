from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import threading
from typing import Mapping, Optional, Union

DEFAULT_LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
FILE_LOG_UNAVAILABLE = "File logging is unavailable; using console logging."
FILE_LOG_MAX_BYTES = 5 * 1024 * 1024
FILE_LOG_BACKUP_COUNT = 3
_INIT_LOCK = threading.Lock()


def _default_log_dir(
    *,
    os_name: Optional[str] = None,
    platform: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    """Resolve the cross-platform per-user log directory without leaking LOCALAPPDATA on POSIX."""
    effective_os = os.name if os_name is None else os_name
    effective_platform = sys.platform if platform is None else platform
    effective_env = os.environ if env is None else env
    effective_home = Path.home() if home is None else Path(home)

    if effective_os == "nt":
        configured = (effective_env.get("LOCALAPPDATA") or "").strip()
        base = Path(configured).expanduser() if configured else effective_home / ".local" / "share"
        return base / "InformationDietManager" / "logs"
    if effective_platform == "darwin":
        return effective_home / "Library" / "Logs" / "InformationDietManager"
    xdg_state = (effective_env.get("XDG_STATE_HOME") or "").strip()
    if xdg_state:
        xdg_path = Path(xdg_state)
        if xdg_path.is_absolute() or xdg_state.startswith("/"):
            return xdg_path / "InformationDietManager" / "logs"
    return effective_home / ".local" / "state" / "InformationDietManager" / "logs"


def _resolve_log_path(log_file: str) -> Path:
    path = Path(log_file).expanduser()
    if path.is_absolute():
        return path
    # Existing callers use ../../logs/<name>. Only their filename is relevant:
    # the working directory must never select a location outside the app data.
    return _default_log_dir() / path.name


def _normalize_level(level: Union[int, str]) -> int:
    if isinstance(level, int):
        return level
    if isinstance(level, str):
        return getattr(logging, level.upper(), logging.INFO)
    return logging.INFO


def setup_logger(
    name: str,
    log_file: Optional[str] = None,
    level: Union[int, str] = logging.INFO,
    fmt: str = DEFAULT_LOG_FORMAT,
    console: bool = True,
) -> logging.Logger:
    """Configure once; relative filenames use per-user application data.

    Explicit absolute paths remain supported. File-system failures must not
    prevent optional analysis modules from importing; console=False stays quiet.
    """
    file_unavailable = False
    with _INIT_LOCK:
        logger_obj = logging.getLogger(name)
        logger_obj.setLevel(_normalize_level(level))

        if getattr(logger_obj, "_custom_setup_logger_configured", False):
            return logger_obj

        formatter = logging.Formatter(fmt)

        if log_file:
            try:
                log_path = _resolve_log_path(log_file)
                parent_created = not log_path.parent.exists()
                log_path.parent.mkdir(parents=True, exist_ok=True)
                if os.name != "nt" and (parent_created or log_path.parent == _default_log_dir()):
                    try:
                        os.chmod(log_path.parent, 0o700)
                    except OSError:
                        pass
                file_handler = RotatingFileHandler(
                    log_path,
                    maxBytes=FILE_LOG_MAX_BYTES,
                    backupCount=FILE_LOG_BACKUP_COUNT,
                    encoding="utf-8",
                )
                if os.name != "nt" and log_path.exists():
                    try:
                        os.chmod(log_path, 0o600)
                    except OSError:
                        pass
                file_handler.setFormatter(formatter)
                logger_obj.addHandler(file_handler)
            except OSError:
                file_unavailable = True

        if console:
            console_handler = logging.StreamHandler()
            console_handler.setFormatter(formatter)
            logger_obj.addHandler(console_handler)
        elif not logger_obj.handlers:
            # Avoid logging.lastResort emitting warnings despite console=False.
            logger_obj.addHandler(logging.NullHandler())

        logger_obj.propagate = False
        logger_obj._custom_setup_logger_configured = True
    if file_unavailable and console:
        logger_obj.warning(FILE_LOG_UNAVAILABLE)
    return logger_obj
