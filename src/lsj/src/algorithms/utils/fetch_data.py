from __future__ import annotations

import errno
import json
import math
import os
import secrets
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.parse as urlparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, Optional

import pandas as pd

from .logger import setup_logger

logger = setup_logger(__name__, log_file="fetch_data.log", console=False)


def _sanitize_csv_cell(value: Any) -> Any:
    """Prefix spreadsheet formula triggers so exported CSV cells remain plain text."""
    if not isinstance(value, str) or not value:
        return value
    if value[0] in ("=", "+", "-", "@", "\t", "\r") or value.lstrip()[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def _fsync_directory(dir_path: Path) -> None:
    """Best-effort fsync of a directory entry on POSIX after atomic rename."""
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(str(dir_path), flags)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.EBADF, errno.EPERM, errno.EACCES, errno.EROFS):
            raise
    finally:
        os.close(fd)


def _atomic_write_private_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Atomically write a private file (0o600 on POSIX) with fsync + dir fsync."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(str(tmp_path), flags, 0o600)
    try:
        if os.name != "nt":
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                pass
        handle = os.fdopen(fd, "w", encoding=encoding, newline="")
        fd = -1
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        _fsync_directory(path.parent)
    except BaseException:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def get_chrome_history_path() -> Optional[str]:
    candidates: list[str] = []
    if sys.platform == "win32":
        local_app_data = (os.environ.get("LOCALAPPDATA") or "").strip()
        if local_app_data:
            candidates.append(os.path.join(local_app_data, "Google", "Chrome", "User Data", "Default", "History"))
        else:
            candidates.append(os.path.expanduser(r"~\AppData\Local\Google\Chrome\User Data\Default\History"))
    elif sys.platform == "darwin":
        candidates.append(os.path.expanduser(r"~/Library/Application Support/Google/Chrome/Default/History"))
    elif sys.platform.startswith("linux"):
        xdg_config = (os.environ.get("XDG_CONFIG_HOME") or "").strip()
        config_roots: list[str] = []
        if xdg_config and (os.path.isabs(xdg_config) or xdg_config.startswith("/")):
            config_roots.append(xdg_config)
        default_config = os.path.expanduser("~/.config")
        if default_config not in config_roots:
            config_roots.append(default_config)
        for root in config_roots:
            candidates.append(os.path.join(root, "google-chrome", "Default", "History"))
            candidates.append(os.path.join(root, "chromium", "Default", "History"))
        candidates.extend([
            os.path.expanduser("~/snap/chromium/common/chromium/Default/History"),
            os.path.expanduser("~/.var/app/com.google.Chrome/config/google-chrome/Default/History"),
            os.path.expanduser("~/.var/app/org.chromium.Chromium/config/chromium/Default/History"),
        ])
    else:
        return None

    for path in candidates:
        if os.path.exists(path):
            return path
    logger.warning("Default Chrome History file was not found.")
    return None


def _validate_history_df(_df: Optional[pd.DataFrame]) -> bool:
    if _df is None:
        logger.error("History DataFrame is None")
        return False
    if _df.empty:
        logger.warning("History DataFrame is empty")
        return False
    required_columns = ["url", "title", "visit_count", "last_visit_time"]
    missing_columns = [col for col in required_columns if col not in _df.columns]
    if missing_columns:
        logger.error("History DataFrame is missing required columns")
        return False
    if not pd.api.types.is_numeric_dtype(_df["last_visit_time"]):
        logger.error("Column 'last_visit_time' must have numeric dtype")
        return False
    return True


def safe_extract_history(history_path: Optional[str] = None) -> Optional[pd.DataFrame]:
    """Read a browser History SQLite snapshot via an isolated temporary directory."""
    logger.info("Starting browser history snapshot extraction")
    try:
        original_path = history_path if history_path is not None else get_chrome_history_path()
        if not original_path or not os.path.exists(original_path):
            logger.error("Browser History file is unavailable")
            return None
    except OSError:
        logger.error("Failed to resolve browser History path")
        return None

    df: Optional[pd.DataFrame] = None
    try:
        with tempfile.TemporaryDirectory(prefix="idm-history-") as temp_dir:
            temp_path = os.path.join(temp_dir, "chrome_temp_history.db")
            try:
                shutil.copy2(original_path, temp_path)
                for suffix in ("-wal", "-shm"):
                    sidecar = f"{original_path}{suffix}"
                    if os.path.exists(sidecar):
                        try:
                            shutil.copy2(sidecar, f"{temp_path}{suffix}")
                        except FileNotFoundError:
                            continue
            except PermissionError:
                logger.error("Cannot copy History database while browser holds an exclusive lock")
                return None
            except OSError:
                logger.error("Failed to stage temporary History copy")
                return None

            conn: Optional[sqlite3.Connection] = None
            query = """
                SELECT urls.url,
                       urls.title,
                       urls.visit_count,
                       urls.last_visit_time
                FROM urls
                WHERE urls.last_visit_time > 0
            """
            try:
                has_wal = os.path.exists(f"{temp_path}-wal")
                if os.name != "nt":
                    for copied in (temp_path, f"{temp_path}-wal", f"{temp_path}-shm"):
                        if os.path.exists(copied):
                            try:
                                os.chmod(copied, 0o600)
                            except OSError:
                                pass
                if has_wal:
                    # On isolated WAL copies, opening read-only fails when -shm
                    # cannot be mapped or recovered; open our disposable temp copy
                    # directly so SQLite can replay staged WAL frames safely.
                    conn = sqlite3.connect(temp_path)
                    df = pd.read_sql_query(query, conn)
                else:
                    ro_uri = f"{Path(temp_path).resolve().as_uri()}?mode=ro"
                    try:
                        conn = sqlite3.connect(ro_uri, uri=True)
                        df = pd.read_sql_query(query, conn)
                    except (sqlite3.Error, pd.errors.DatabaseError):
                        if conn is not None:
                            conn.close()
                            conn = None
                        conn = sqlite3.connect(temp_path)
                        df = pd.read_sql_query(query, conn)
                logger.info("Loaded %d history rows", len(df))
            except (sqlite3.Error, pd.errors.DatabaseError):
                logger.error("Failed to query staged History database")
                df = None
            finally:
                if conn is not None:
                    conn.close()
    except OSError:
        logger.error("Temporary directory lifecycle failed during history extraction")
        return None

    if not _validate_history_df(df):
        return None
    return df


def get_local_timezone() -> timezone:
    local_offset_seconds = -time.timezone
    if time.daylight and time.localtime().tm_isdst > 0:
        local_offset_seconds = -time.altzone
    return timezone(timedelta(seconds=local_offset_seconds))


def convert_to_local_time(df: pd.DataFrame, col_name: str = "visit_time") -> pd.DataFrame:
    local_timezone = get_local_timezone()
    df[col_name] = pd.to_datetime(df[col_name], errors="coerce")
    if df[col_name].dt.tz is None:
        df[col_name] = df[col_name].dt.tz_localize("UTC")
    else:
        df[col_name] = df[col_name].dt.tz_convert("UTC")
    df[col_name] = df[col_name].dt.tz_convert(local_timezone)
    return df


def process_history(df: Optional[pd.DataFrame]) -> Optional[pd.DataFrame]:
    if df is None or df.empty:
        return None

    def parse_webkit_time(microseconds: Any) -> Any:
        if microseconds is None or isinstance(microseconds, bool):
            return pd.NaT
        try:
            us = float(microseconds)
        except (TypeError, ValueError, OverflowError):
            return pd.NaT
        if not math.isfinite(us):
            return pd.NaT
        try:
            return datetime(1601, 1, 1) + timedelta(microseconds=us)
        except (OverflowError, ValueError):
            return pd.NaT

    def safe_netloc(url: Any) -> str:
        if not isinstance(url, str):
            return ""
        try:
            return urlparse.urlparse(url).netloc
        except ValueError:
            return ""

    def safe_ts_ms(value: Any) -> Optional[int]:
        if value is None or pd.isna(value):
            return None
        try:
            ts = value.timestamp()
        except (OSError, ValueError, OverflowError, AttributeError):
            return None
        if not math.isfinite(ts) or ts < 0:
            return None
        return int(ts * 1000)

    df = df.copy()
    df["visit_time"] = df["last_visit_time"].apply(parse_webkit_time)
    df = convert_to_local_time(df, "visit_time")
    df["domain"] = df["url"].apply(safe_netloc)
    df["hour"] = df["visit_time"].dt.hour
    df["ts"] = df["visit_time"].apply(safe_ts_ms)
    return df


def remove_duplicates(df: Optional[pd.DataFrame], subset=None, keep: str = "last") -> Optional[pd.DataFrame]:
    if df is None or df.empty:
        return None
    return df.drop_duplicates(subset=subset, keep=keep)


def filter_by_date_range(df: Optional[pd.DataFrame], start_date=None, end_date=None, days=None) -> Optional[pd.DataFrame]:
    if df is None or df.empty:
        return None
    if "visit_time" not in df.columns:
        return df

    df = df.copy()
    df["visit_time"] = pd.to_datetime(df["visit_time"], errors="coerce")
    df = df.dropna(subset=["visit_time"])
    if df.empty:
        return df

    tz = df["visit_time"].dt.tz
    current_time = pd.Timestamp.now(tz=tz) if tz is not None else pd.Timestamp.now()
    min_time = df["visit_time"].min()
    max_time = df["visit_time"].max()

    def align_bound(bound: Any, label: str) -> pd.Timestamp:
        ts = pd.to_datetime(bound, errors="coerce")
        if pd.isna(ts):
            raise ValueError(f"Invalid {label}")
        if tz is not None:
            if ts.tzinfo is None:
                ts = ts.tz_localize(tz)
            else:
                ts = ts.tz_convert(tz)
        elif ts.tzinfo is not None:
            ts = ts.tz_convert("UTC").tz_localize(None)
        return ts

    if days is not None:
        if isinstance(days, bool) or not isinstance(days, (int, float)) or not math.isfinite(days) or days <= 0:
            raise ValueError("days must be a positive finite number")
        try:
            delta = timedelta(days=float(days))
        except (OverflowError, ValueError) as exc:
            raise ValueError("days is out of range") from exc
        end_date = current_time
        start_date = current_time - delta
    else:
        if start_date is not None:
            start_date = align_bound(start_date, "start_date")
        if end_date is not None:
            end_date = align_bound(end_date, "end_date")
            if (
                end_date.hour == 0
                and end_date.minute == 0
                and end_date.second == 0
                and end_date.microsecond == 0
                and getattr(end_date, "nanosecond", 0) == 0
            ):
                end_date = end_date + timedelta(days=1) - timedelta(microseconds=1)

    if start_date is not None and end_date is not None and start_date > end_date:
        return df.iloc[0:0]
    if start_date is not None and start_date > max_time:
        return df.iloc[0:0]
    if end_date is not None and end_date < min_time:
        return df.iloc[0:0]
    if start_date is not None and start_date < min_time:
        start_date = min_time
    if end_date is not None and end_date > max_time:
        end_date = max_time

    if start_date is not None and end_date is not None:
        return df[df["visit_time"].between(start_date, end_date)]
    if start_date is not None:
        return df[df["visit_time"] >= start_date]
    if end_date is not None:
        return df[df["visit_time"] <= end_date]
    return df


def _coerce_ts_ms(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool) or pd.isna(value):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(num):
        return None
    return int(num)


def save_as_csv(df: pd.DataFrame, output_path: str, source: Literal["plugin", "import"] = "import") -> str:
    os.makedirs(output_path, exist_ok=True)
    new_df = pd.DataFrame({
        "url": [_sanitize_csv_cell("" if pd.isna(v) else v) for v in df["url"].tolist()],
        "title": [_sanitize_csv_cell("" if pd.isna(v) else v) for v in df["title"].tolist()],
        "text": [""] * len(df),
        "ts": ["" if _coerce_ts_ms(v) is None else _coerce_ts_ms(v) for v in df["ts"].tolist()],
        "source": [_sanitize_csv_cell(source)] * len(df),
        "lang": [""] * len(df),
        "channel": [""] * len(df),
        "author": [""] * len(df),
        "tags": [""] * len(df),
        "meta": [""] * len(df),
    })
    file_path = os.path.join(output_path, "history_data.csv")
    csv_text = new_df.to_csv(index=False, lineterminator="\n")
    _atomic_write_private_text(Path(file_path), csv_text, encoding="utf-8-sig")
    logger.info("Saved %d records to CSV export", len(new_df))
    return file_path


def save_as_jsonl(df: pd.DataFrame, output_path: str, source: Literal["plugin", "import"] = "import") -> str:
    os.makedirs(output_path, exist_ok=True)
    file_path = os.path.join(output_path, "history_data.jsonl")
    records = []
    skipped = 0
    for _, row in df.iterrows():
        ts = _coerce_ts_ms(row.get("ts"))
        if ts is None:
            skipped += 1
            continue
        url = "" if pd.isna(row.get("url")) else str(row["url"])
        title = "" if pd.isna(row.get("title")) else str(row["title"])
        records.append({
            "url": url,
            "title": title,
            "ts": ts,
            "source": source,
        })
    if skipped:
        logger.warning("Skipped %d history rows with invalid timestamps during JSONL export", skipped)
    jsonl_text = "".join(
        json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"
        for record in records
    )
    _atomic_write_private_text(Path(file_path), jsonl_text, encoding="utf-8")
    logger.info("Saved %d records to JSONL export", len(records))
    return file_path


def to_ingest_items(df: Optional[pd.DataFrame], source: Literal["plugin", "import"] = "import") -> list[dict]:
    if df is None or df.empty:
        return []
    items = []
    for _, row in df.iterrows():
        ts = _coerce_ts_ms(row.get("ts"))
        if ts is None:
            continue
        items.append({
            "url": "" if pd.isna(row.get("url")) else str(row["url"]),
            "title": "" if pd.isna(row.get("title")) else str(row["title"]),
            "ts": ts,
            "source": source,
        })
    return items


def analyze_and_plot(df: Optional[pd.DataFrame]) -> None:
    if df is None or df.empty:
        return
    import matplotlib
    import matplotlib.pyplot as plt

    backend = str(matplotlib.get_backend() or "").lower()
    is_headless_linux = (
        sys.platform.startswith("linux")
        and not (os.environ.get("DISPLAY") or "").strip()
        and not (os.environ.get("WAYLAND_DISPLAY") or "").strip()
    )
    can_show = (not is_headless_linux) and backend not in {"agg", "pdf", "pgf", "ps", "svg", "template"}

    top_domains = df["domain"].value_counts().head(10)
    plt.style.use("ggplot")
    plt.rcParams["font.sans-serif"] = ["SimHei", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False

    fig1 = plt.figure(figsize=(12, 6))
    top_domains.plot(kind="bar", color="skyblue")
    plt.title("Top 10 Domains by Visit Count")
    plt.xlabel("Domain")
    plt.ylabel("Visit Count")
    plt.xticks(rotation=45, ha="right")
    plt.tight_layout()
    if can_show:
        plt.show()
    else:
        plt.close(fig1)

    hourly_activity = df["hour"].value_counts().sort_index()
    fig2 = plt.figure(figsize=(12, 6))
    hourly_activity.plot(kind="line", marker="o", color="coral")
    plt.title("Hourly Browsing Distribution (24h)")
    plt.xlabel("Hour (0-23)")
    plt.ylabel("Visited Pages")
    plt.xticks(range(0, 24))
    plt.grid(True)
    plt.tight_layout()
    if can_show:
        plt.show()
    else:
        plt.close(fig2)
