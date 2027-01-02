from __future__ import annotations

import os
import re
import sqlite3
import sys
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path


def _is_xdg_absolute(value: str) -> bool:
    if Path(value).is_absolute():
        return True
    # Allow POSIX absolute paths when simulating POSIX behavior on Windows in tests.
    return os.name == "nt" and value.startswith("/")


def default_app_data_dir(
    *,
    os_name: str | None = None,
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    effective_os = os.name if os_name is None else os_name
    effective_platform = sys.platform if platform is None else platform
    effective_env = os.environ if env is None else env
    effective_home = Path.home() if home is None else Path(home)

    if effective_os == "nt":
        raw_local = effective_env.get("LOCALAPPDATA")
        stripped = raw_local.strip() if isinstance(raw_local, str) else ""
        base = Path(stripped) if stripped else effective_home / ".local" / "share"
        return base / "InformationDietManager"

    if effective_platform == "darwin":
        standard = effective_home / "Library" / "Application Support" / "InformationDietManager"
        legacy = effective_home / ".local" / "share" / "InformationDietManager"
        if not os.path.lexists(standard / "idm.sqlite3") and os.path.exists(legacy / "idm.sqlite3"):
            return legacy
        return standard

    raw_xdg = effective_env.get("XDG_DATA_HOME")
    xdg = raw_xdg.strip() if isinstance(raw_xdg, str) else ""
    if xdg and _is_xdg_absolute(xdg):
        base = Path(xdg)
    else:
        base = effective_home / ".local" / "share"
    return base / "InformationDietManager"


def _default_db_path() -> Path:
    return default_app_data_dir() / "idm.sqlite3"


def _is_memory_db(path: Path | str) -> bool:
    raw = str(path or "").strip()
    return not raw or raw == ":memory:" or raw.startswith("file::memory:")


def _is_symlink_or_reparse_point(path: Path) -> bool:
    if __package__:
        from .security import is_symlink_or_reparse_point
    else:
        from src.hyh.security import is_symlink_or_reparse_point
    return is_symlink_or_reparse_point(path)


def _security_helpers():
    # Support standalone module loading used by isolated DB unit tests.
    if __package__:
        from .security import protect_private_directory, protect_private_files
    else:
        from src.hyh.security import protect_private_directory, protect_private_files
    return protect_private_directory, protect_private_files


def _configured_db_path() -> Path:
    configured = os.environ.get("IDM_DB_PATH")
    if configured is not None:
        trimmed = configured.strip()
        if not trimmed:
            raise RuntimeError("IDM_DB_PATH must be a non-empty database file path.")
        if _is_memory_db(trimmed):
            return Path(trimmed)
        candidate = Path(configured).expanduser()
    else:
        candidate = _default_db_path().expanduser()
    if _is_symlink_or_reparse_point(candidate):
        raise RuntimeError("Database path must not be a symbolic link.")
    if candidate.name in {"", ".", ".."}:
        path = candidate.resolve()
    else:
        path = candidate.parent.resolve() / candidate.name
    if _is_symlink_or_reparse_point(path):
        raise RuntimeError("Database path must not be a symbolic link.")
    if path.is_dir():
        raise RuntimeError("Database path must name a file, not an existing directory.")
    return path


DB_PATH = _configured_db_path()


def wal_enabled() -> bool:
    return os.environ.get("IDM_SQLITE_WAL", "").strip().lower() in {"1", "true", "yes"}


@contextmanager
def _connection_scope(conn: sqlite3.Connection) -> Generator[sqlite3.Connection, None, None]:
    try:
        yield conn
    except BaseException:
        # Cleanup must not replace the first business/setup/commit failure.
        # Even a system-level interruption in rollback must attempt close.
        try:
            try:
                conn.rollback()
            except Exception:
                pass
        finally:
            try:
                conn.close()
            except Exception:
                pass
        raise
    else:
        # A standalone close failure is still a failure, even after commit.
        conn.close()


def _validate_existing_timestamp_column(conn: sqlite3.Connection) -> None:
    """Reject known-unsafe time affinity before additive initialization writes."""
    existing = conn.execute(
        "SELECT type FROM sqlite_master WHERE name = 'items' COLLATE NOCASE AND type IN ('table', 'view')"
    ).fetchone()
    if existing is None:
        return
    declared_type = None
    if existing[0] == "table":
        declared_type = next(
            (row[2] for row in conn.execute("PRAGMA main.table_info(items)") if row[1].lower() == "ts"),
            None,
        )
    # SQLite's first affinity rule is ASCII-case-insensitive containment of INT,
    # before the TEXT/REAL rules (so CHARINT and FLOATING POINT also qualify).
    if declared_type is None or re.search("INT", declared_type, re.IGNORECASE | re.ASCII) is None:
        raise RuntimeError(
            "Database items.ts must be an INTEGER-affinity table column; automatic migration is not supported."
        )


def _apply_synchronous_for_journal_mode(conn: sqlite3.Connection, *, enable_wal: bool = False) -> None:
    if enable_wal:
        try:
            row = conn.execute("PRAGMA journal_mode = WAL").fetchone()
        except sqlite3.OperationalError:
            row = None
    else:
        row = conn.execute("PRAGMA journal_mode").fetchone()
    actual_mode = str(row[0]).strip().lower() if row is not None and row[0] is not None else ""
    if actual_mode == "wal":
        conn.execute("PRAGMA synchronous = NORMAL")
    else:
        conn.execute("PRAGMA synchronous = FULL")


def _connect_db(*, timeout: float | None = None) -> sqlite3.Connection:
    raw = str(DB_PATH)
    kwargs: dict[str, object] = {}
    if timeout is not None:
        kwargs["timeout"] = timeout
    if raw.startswith("file::memory:"):
        kwargs["uri"] = True
    return sqlite3.connect(DB_PATH, **kwargs)


def init_db(schema_path: Path) -> None:
    # A missing/unreadable schema must not create an empty database file.
    schema = schema_path.read_text(encoding="utf-8")
    is_memory = _is_memory_db(DB_PATH)
    protect_private_directory, protect_private_files = _security_helpers()
    parent_created = False
    if not is_memory:
        for suffix in ("", "-wal", "-shm", "-journal"):
            if _is_symlink_or_reparse_point(Path(f"{DB_PATH}{suffix}")):
                raise RuntimeError("Database path must not be a symbolic link.")
        parent_created = not DB_PATH.parent.exists()
        DB_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if parent_created:
            protect_private_directory(DB_PATH.parent)
        if os.name != "nt":
            if _is_symlink_or_reparse_point(DB_PATH):
                raise RuntimeError("Database path must not be a symbolic link.")
            if not os.path.lexists(DB_PATH):
                try:
                    fd = os.open(
                        DB_PATH,
                        os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0),
                        0o600,
                    )
                    os.close(fd)
                except FileExistsError:
                    if _is_symlink_or_reparse_point(DB_PATH):
                        raise RuntimeError("Database path must not be a symbolic link.") from None
    with _connection_scope(_connect_db()) as conn:
        conn.execute("PRAGMA trusted_schema = OFF")
        _validate_existing_timestamp_column(conn)
        # executescript otherwise commits each DDL statement independently.
        # Keep additive setup atomic without attempting to migrate old tables.
        conn.executescript("BEGIN IMMEDIATE;\n" + schema + "\nCOMMIT;")
        if wal_enabled():
            _apply_synchronous_for_journal_mode(conn, enable_wal=True)
        if not is_memory:
            protect_private_files(
                [Path(f"{DB_PATH}{suffix}") for suffix in ("", "-wal", "-shm", "-journal")]
            )


@contextmanager
def get_conn(*, timeout: float = 5.0) -> Generator[sqlite3.Connection, None, None]:
    with _connection_scope(_connect_db(timeout=timeout)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA trusted_schema = OFF")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA secure_delete = ON")
        conn.execute("PRAGMA temp_store = MEMORY")
        if wal_enabled():
            _apply_synchronous_for_journal_mode(conn, enable_wal=False)
        yield conn
        conn.commit()
