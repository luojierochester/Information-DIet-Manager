"""Product-grade single-process Cross-Platform Desktop Launcher & Supervisor.

Capabilities:
1. Single-process unified FastAPI + compiled Vue frontend hosting on loopback
   across Windows, macOS, and Linux.
2. Zero-copy-paste auto-unlock via a single-use 256-bit ephemeral bootstrap nonce
   delivered to a native Edge/Chrome/Brave/Chromium ``--app=...`` window (never
   exposing capability keys in URLs, browser storage, stdout, or logs).
3. Windows: pure-stdlib 64-bit Win32 system tray icon (``Shell_NotifyIconW``) with
   right-click menu, ``TaskbarCreated`` auto-recovery, ``WM_ENDSESSION`` clean
   drain, and native ``MessageBoxW`` 1-click PKCE extension pairing confirmation.
4. macOS & Linux: ``SIGTERM``/``SIGINT`` clean-drain service loop, headless/SSH
   safety (never hijacking SSH with a terminal browser), native ``osascript`` /
   ``zenity`` / ``kdialog`` PKCE extension pairing dialogs, and isolated ephemeral
   ``--demo`` sandboxes cleaned up after server shutdown.
"""
from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
import copy
import ctypes
from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
import urllib.error
import urllib.request
import webbrowser

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block HTTP 3xx redirects on loopback probes so off-loopback redirects fail closed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_DEVNULL_STREAMS: list[object] = []
_LOOPBACK_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    _NoRedirectHandler(),
)

ERROR_ALREADY_EXISTS = 183
WM_APP = 0x8000
WM_IDM_OPEN_WORKBENCH = WM_APP + 1
INSTANCE_METADATA_FILENAME = "desktop.instance.json"
ALLOWED_INSTANCE_METADATA_KEYS = frozenset({"pid", "port", "url", "started_at", "app_version"})
_FORBIDDEN_INSTANCE_SUBSTRINGS = (
    "admin_token",
    "collector_token",
    "idm-bootstrap",
    "authorization",
    "bearer ",
)
AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE_NAME = "InformationDietManager"
DEFAULT_APP_VERSION = "0.6.0"

_MACOS_PAIRING_APPLESCRIPT = "\n".join(
    [
        "on run argv",
        "    set clientName to item 1 of argv",
        "    set originStr to item 2 of argv",
        "    set verifyCode to item 3 of argv",
        '    set promptText to "Browser extension pairing request:" & return & return & '
        '"Client: " & clientName & return & '
        '"Origin: " & originStr & return & '
        '"Verification code: " & verifyCode & return & return & '
        '"Allow write-only collector pairing? (Cannot read or delete your data)"',
        '    display dialog promptText with title "Information Diet Manager" '
        'buttons {"Deny", "Allow"} default button "Deny"',
        "    return button returned of result",
        "end run",
    ]
)


def _is_windowless_python() -> bool:
    """Detect Windows pythonw.exe BEFORE _ensure_stdio_streams() replaces None streams."""
    if os.name != "nt":
        return False
    exe_name = Path(sys.executable or "").name.lower()
    return exe_name == "pythonw.exe" or (sys.stdout is None and sys.stderr is None)


def _ensure_stdio_streams() -> None:
    """Prevent pythonw.exe (where sys.stdout/sys.stderr are None) from crashing logging."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name, None) is None:
            stream = open(os.devnull, "w", encoding="utf-8")
            _DEVNULL_STREAMS.append(stream)
            setattr(sys, name, stream)


def _show_windows_error_box(title: str, message: str) -> None:
    """Display a modal Win32 error dialog when running under pythonw.exe."""
    if os.name != "nt":
        return
    try:
        from ctypes import wintypes

        MB_OK = 0x00000000
        MB_ICONERROR = 0x00000010
        MB_TOPMOST = 0x00040000
        user32 = ctypes.windll.user32
        user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
        user32.MessageBoxW.restype = ctypes.c_int
        user32.MessageBoxW(None, message, title, MB_OK | MB_ICONERROR | MB_TOPMOST)
    except Exception:
        pass


def _enable_windows_high_dpi() -> None:
    """Enable Per-Monitor V2 High-DPI awareness so Win32 tray menus & dialogs stay crisp on 2K/4K screens."""
    if os.name != "nt":
        return
    try:
        from ctypes import wintypes

        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        ctypes.windll.user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _configure_loopback_socket(sock: socket.socket) -> None:
    """Apply platform-appropriate socket reuse/exclusivity flags before bind()."""
    if os.name == "nt":
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)


def _bind_loopback_socket(preferred: int = 8000) -> tuple[socket.socket, int]:
    """Bind a loopback listening socket atomically to eliminate port-probe TOCTOU."""
    if preferred > 0:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            _configure_loopback_socket(s)
            s.bind(("127.0.0.1", preferred))
            s.listen(128)
            return s, preferred
        except OSError:
            s.close()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _configure_loopback_socket(s)
        s.bind(("127.0.0.1", 0))
        s.listen(128)
        return s, int(s.getsockname()[1])
    except BaseException:
        s.close()
        raise


def _find_free_port(preferred: int = 8000) -> int:
    sock, port = _bind_loopback_socket(preferred)
    sock.close()
    return port


def _merge_frontend_origins(existing: str, port: int) -> str:
    unified = f"http://127.0.0.1:{port},http://localhost:{port}"
    origins: list[str] = []
    seen: set[str] = set()
    for raw in f"{existing},{unified}".split(","):
        origin = raw.strip()
        if origin and origin not in seen:
            seen.add(origin)
            origins.append(origin)
    return ",".join(origins)


def _ensure_frontend_dist() -> Path:
    env_dist = os.environ.get("IDM_FRONTEND_DIST", "").strip()
    if env_dist:
        custom_dir = Path(env_dist)
        if not (custom_dir / "index.html").is_file():
            raise RuntimeError(
                f"IDM_FRONTEND_DIST is set to {custom_dir}, but index.html is missing."
            )
        return custom_dir
    dist_dir = PROJECT_ROOT / "frontend" / "dist"
    if (dist_dir / "index.html").is_file():
        return dist_dir
    npm_cmd = shutil.which("npm")
    if not npm_cmd:
        raise RuntimeError(
            "frontend/dist is missing and npm was not found on PATH; "
            "run 'npm --prefix frontend run build' first."
        )
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    if not (PROJECT_ROOT / "frontend" / "node_modules").is_dir():
        subprocess.check_call(
            [npm_cmd, "--prefix", str(PROJECT_ROOT / "frontend"), "ci"],
            creationflags=flags,
            timeout=600,
        )
    subprocess.check_call(
        [npm_cmd, "--prefix", str(PROJECT_ROOT / "frontend"), "run", "build"],
        creationflags=flags,
        timeout=600,
    )
    return dist_dir


def _has_gui_display(
    *,
    os_name: str | None = None,
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Return True when an interactive local desktop display is available."""
    effective_os = os.name if os_name is None else os_name
    effective_platform = sys.platform if platform is None else platform
    effective_env = os.environ if env is None else env
    if effective_os == "nt":
        return True
    if effective_platform == "darwin":
        return not bool(
            (effective_env.get("SSH_CONNECTION") or "").strip()
            or (effective_env.get("SSH_TTY") or "").strip()
        )
    return bool(
        (effective_env.get("DISPLAY") or "").strip()
        or (effective_env.get("WAYLAND_DISPLAY") or "").strip()
    )


def _find_app_mode_browser(
    *,
    os_name: str | None = None,
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
    which: Callable[[str], str | None] | None = None,
) -> str | None:
    """Locate a Chromium-family browser supporting ``--app=...`` on Windows, macOS, or Linux."""
    effective_os = os.name if os_name is None else os_name
    effective_platform = sys.platform if platform is None else platform
    effective_env = os.environ if env is None else env
    effective_home = Path.home() if home is None else Path(home)
    effective_which = shutil.which if which is None else which

    if effective_os == "nt":
        pf_x86 = effective_env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        pf = effective_env.get("ProgramFiles", r"C:\Program Files")
        local_app_data = effective_env.get("LOCALAPPDATA", "")
        candidates = [
            Path(pf_x86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(pf) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(pf) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(pf_x86) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(pf) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
            Path(pf_x86) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
            Path(pf) / "Chromium" / "Application" / "chrome.exe",
        ]
        if local_app_data:
            candidates.extend(
                [
                    Path(local_app_data) / "Google" / "Chrome" / "Application" / "chrome.exe",
                    Path(local_app_data) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
                    Path(local_app_data) / "Chromium" / "Application" / "chrome.exe",
                ]
            )
        for path in candidates:
            if path.is_file():
                return str(path)
        for name in ("msedge", "chrome", "brave", "chromium"):
            found = effective_which(name)
            if found:
                return found
        return None

    if effective_platform == "darwin":
        app_bundles = (
            ("Google Chrome.app", "Google Chrome"),
            ("Microsoft Edge.app", "Microsoft Edge"),
            ("Brave Browser.app", "Brave Browser"),
            ("Chromium.app", "Chromium"),
        )
        for base in (Path("/Applications"), effective_home / "Applications"):
            for bundle_name, binary_name in app_bundles:
                candidate = base / bundle_name / "Contents" / "MacOS" / binary_name
                if candidate.is_file():
                    return str(candidate)
        return None

    for name in (
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "microsoft-edge",
        "brave-browser",
    ):
        found = effective_which(name)
        if found:
            return found
    return None


def _open_url_in_browser(launch_url: str) -> bool:
    """Open a local workbench URL in app-mode Chromium or the system browser."""
    browser_exe = _find_app_mode_browser()
    if browser_exe:
        popen_kwargs: dict[str, object] = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            popen_kwargs["start_new_session"] = True
        try:
            subprocess.Popen(
                [browser_exe, f"--app={launch_url}", "--window-size=1360,900"],
                **popen_kwargs,
            )
            return True
        except OSError as exc:
            print(
                f"[IDM] Failed to launch app-mode browser ({exc}); falling back to default browser.",
                file=sys.stderr,
            )
    webbrowser.open(launch_url)
    return True


def open_desktop_console(port: int) -> bool:
    """Open the unified UI with single-use bootstrap nonce, or print a safe headless banner."""
    origin = f"http://127.0.0.1:{port}"
    if not _has_gui_display():
        from src.hyh import db
        from src.hyh.security import credential_path

        cred_file = credential_path(db.DB_PATH)
        print(
            f"[IDM] Headless session detected (no GUI display). Open {origin} via port-forwarding.\n"
            f"[IDM] Local access key file: {cred_file} (keys are never printed to stdout/logs)."
        )
        return False

    from src.hyh.pairing import GLOBAL_PAIRING

    nonce = GLOBAL_PAIRING.issue_desktop_bootstrap(origin, ttl_seconds=45.0)
    launch_url = f"{origin}/#idm-bootstrap={nonce}"
    return _open_url_in_browser(launch_url)


def open_running_instance_url(url: str) -> bool:
    """Open an already-running desktop instance's loopback workbench URL (no tokens)."""
    parsed = _validate_loopback_instance_url(url)
    if parsed is None:
        raise ValueError(f"Refusing non-loopback or unsafe handoff URL: {url!r}")
    if not _has_gui_display():
        print(f"[IDM] Another instance is already running at {parsed}")
        return False
    return _open_url_in_browser(parsed)


def protect_private_file(path: Path) -> None:
    """Apply owner-only OS permissions (Win32 NTFS DACL / POSIX 0600) to a single private file."""
    from src.hyh.security import protect_private_files

    protect_private_files([path])


def _get_app_version() -> str:
    loaded_app = sys.modules.get("src.hyh.app")
    if loaded_app is not None:
        app_obj = getattr(loaded_app, "app", None)
        ver = getattr(app_obj, "version", None)
        if isinstance(ver, str) and ver.strip():
            return ver.strip()
    manifest_path = PROJECT_ROOT / "chrome-extension" / "manifest.json"
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        ver = data.get("version")
        if isinstance(ver, str) and ver.strip():
            return ver.strip()
    except Exception:
        pass
    return DEFAULT_APP_VERSION


def _validate_loopback_instance_url(url: object, expected_port: int | None = None) -> str | None:
    if not isinstance(url, str):
        return None
    if not url.startswith("http://127.0.0.1:"):
        return None
    port_text = url[len("http://127.0.0.1:") :]
    if not port_text.isascii() or not port_text.isdecimal():
        return None
    port_num = int(port_text)
    if not (1 <= port_num <= 65535):
        return None
    if expected_port is not None and port_num != expected_port:
        return None
    canonical = f"http://127.0.0.1:{port_num}"
    return canonical if url == canonical else None


def _normalize_db_path_for_mutex(db_path: Path) -> str:
    resolved = str(Path(db_path).resolve())
    if os.name == "nt" or sys.platform == "darwin":
        return resolved.lower()
    return resolved


def _db_instance_hash(db_path: Path, length: int = 24) -> str:
    normalized = _normalize_db_path_for_mutex(db_path)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:length]


def compute_instance_mutex_name(db_path: Path) -> str:
    """Return the per-database Windows Local named mutex identifier."""
    return f"Local\\InformationDietManager_{_db_instance_hash(db_path, 24)}"


def compute_tray_window_name(db_path: Path) -> str:
    """Return the deterministic per-database Win32 tray window class/title for IPC wakeup."""
    return f"IDM_Tray_{_db_instance_hash(db_path, 16)}"


def instance_metadata_path(db_path: Path) -> Path:
    """Return per-database instance metadata path under ``<db_dir>``.

    The default ``idm.sqlite3`` uses ``desktop.instance.json``; any other
    database filename uses ``<stem>.<hash8>.desktop.instance.json`` so
    co-located databases never clobber each other.
    """
    resolved = Path(db_path).resolve()
    is_default_name = (
        resolved.name.lower() == "idm.sqlite3"
        if (os.name == "nt" or sys.platform == "darwin")
        else resolved.name == "idm.sqlite3"
    )
    if is_default_name:
        return resolved.parent / INSTANCE_METADATA_FILENAME
    safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", resolved.stem).strip("._")[:32] or "db"
    short_hash = _db_instance_hash(resolved, 8)
    return resolved.parent / f"{safe_stem}.{short_hash}.{INSTANCE_METADATA_FILENAME}"


def instance_lock_path(db_path: Path) -> Path:
    """Return the per-database POSIX flock lock path alongside the metadata file."""
    meta_path = instance_metadata_path(db_path)
    return meta_path.with_name(f".{meta_path.name}.lock")


def signal_running_instance_open(
    db_path: Path,
    *,
    os_name: str | None = None,
    user32: Any = None,
) -> bool:
    """Signal a running Windows tray instance via ``WM_IDM_OPEN_WORKBENCH`` to open with a fresh nonce."""
    effective_os = os.name if os_name is None else os_name
    if effective_os != "nt":
        return False
    window_name = compute_tray_window_name(db_path)
    try:
        if user32 is None:
            from ctypes import wintypes

            u32 = ctypes.windll.user32
            u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
            u32.FindWindowW.restype = wintypes.HWND
            u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            u32.PostMessageW.restype = wintypes.BOOL
        else:
            u32 = user32
        hwnd = u32.FindWindowW(window_name, window_name)
        if not hwnd:
            return False
        return bool(u32.PostMessageW(hwnd, WM_IDM_OPEN_WORKBENCH, 0, 0))
    except Exception:
        return False


def _validate_instance_metadata_payload(payload: object) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    if set(payload.keys()) != ALLOWED_INSTANCE_METADATA_KEYS:
        return None
    pid = payload.get("pid")
    port = payload.get("port")
    url = payload.get("url")
    started_at = payload.get("started_at")
    app_version = payload.get("app_version")
    if type(pid) is not int or pid <= 0:
        return None
    if type(port) is not int or not (1 <= port <= 65535):
        return None
    canonical_url = _validate_loopback_instance_url(url, expected_port=port)
    if canonical_url is None:
        return None
    if not isinstance(started_at, str) or not started_at.strip() or len(started_at) > 64:
        return None
    if not isinstance(app_version, str) or not app_version.strip() or len(app_version) > 64:
        return None
    serialized = json.dumps(payload, sort_keys=True).lower()
    if any(forbidden in serialized for forbidden in _FORBIDDEN_INSTANCE_SUBSTRINGS):
        return None
    return {
        "pid": pid,
        "port": port,
        "url": canonical_url,
        "started_at": started_at.strip(),
        "app_version": app_version.strip(),
    }


def write_instance_metadata(
    db_path: Path,
    *,
    port: int,
    pid: int | None = None,
    started_at: str | None = None,
    app_version: str | None = None,
) -> Path:
    """Atomically write ``<db_dir>/desktop.instance.json`` with 0o600 + ``protect_private_file()``.

    Strictly stores ONLY ``pid``, ``port``, ``url`` (without token), ``started_at``,
    and ``app_version``. Never writes capability tokens or bootstrap nonces.
    """
    from src.hyh.security import fsync_directory, protect_private_directory

    resolved_pid = os.getpid() if pid is None else pid
    resolved_started = (
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if started_at is None
        else started_at
    )
    resolved_version = _get_app_version() if app_version is None else app_version
    payload = _validate_instance_metadata_payload(
        {
            "pid": resolved_pid,
            "port": port,
            "url": f"http://127.0.0.1:{port}",
            "started_at": resolved_started,
            "app_version": resolved_version,
        }
    )
    if payload is None:
        raise ValueError("Invalid desktop instance metadata payload.")

    meta_path = instance_metadata_path(db_path)
    parent = meta_path.parent
    parent_created = not parent.exists()
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if parent_created:
        protect_private_directory(parent)

    if os.path.lexists(meta_path):
        st_existing = os.lstat(meta_path)
        import stat as _stat

        if (
            _stat.S_ISLNK(st_existing.st_mode)
            or bool(getattr(st_existing, "st_file_attributes", 0) & 0x00000400)
            or not _stat.S_ISREG(st_existing.st_mode)
        ):
            raise RuntimeError("Refusing to overwrite symlink or non-regular desktop.instance.json.")

    tmp_path = meta_path.with_name(f".{meta_path.name}.{secrets.token_hex(6)}.tmp")
    created = False
    try:
        fd = os.open(
            tmp_path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        created = True
        try:
            stream = os.fdopen(fd, "w", encoding="utf-8", newline="\n")
        except BaseException:
            os.close(fd)
            raise
        with stream:
            protect_private_file(tmp_path)
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, meta_path)
        created = False
        fsync_directory(parent)
        return meta_path
    finally:
        if created:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def read_instance_metadata(db_path: Path) -> dict[str, Any] | None:
    """Safely read and validate ``<db_dir>/desktop.instance.json`` without following symlinks."""
    from src.hyh.security import open_private_file_nofollow

    meta_path = instance_metadata_path(db_path)
    if not os.path.lexists(meta_path):
        return None
    try:
        fd = open_private_file_nofollow(meta_path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        try:
            stream = os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise
        with stream:
            if os.fstat(stream.fileno()).st_size > 4096:
                return None
            raw = stream.read(4097)
        if len(raw) > 4096:
            return None
        parsed = json.loads(raw.decode("utf-8"))
        return _validate_instance_metadata_payload(parsed)
    except Exception:
        return None


def cleanup_instance_metadata(db_path: Path, *, expected_pid: int | None = None) -> bool:
    """Remove ``<db_dir>/desktop.instance.json`` if it belongs to ``expected_pid``."""
    import stat as _stat

    meta_path = instance_metadata_path(db_path)
    if not os.path.lexists(meta_path):
        return False
    try:
        st = os.lstat(meta_path)
        if _stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x00000400):
            return False
        if not _stat.S_ISREG(st.st_mode):
            return False
        if expected_pid is not None:
            current = read_instance_metadata(db_path)
            if current is None or current["pid"] != expected_pid:
                return False
        meta_path.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def probe_running_instance(
    db_path: Path,
    *,
    timeout: float = 0.5,
    opener: Any = None,
) -> dict[str, Any] | None:
    """Verify ``desktop.instance.json`` and probe loopback ``GET /health`` within ``timeout``."""
    meta = read_instance_metadata(db_path)
    if meta is None:
        return None
    health_url = f"{meta['url']}/health"
    http_opener = _LOOPBACK_OPENER if opener is None else opener
    try:
        with http_opener.open(health_url, timeout=timeout) as resp:
            if getattr(resp, "status", None) != 200:
                return None
            body = resp.read(2048).decode("utf-8", errors="replace")
            health_payload = json.loads(body)
            if not isinstance(health_payload, dict) or health_payload.get("status") != "ok":
                return None
            return meta
    except Exception:
        return None


def wait_for_running_instance(
    db_path: Path,
    *,
    timeout: float = 1.5,
    probe_timeout: float = 0.5,
    poll_interval: float = 0.15,
    opener: Any = None,
) -> dict[str, Any] | None:
    """Poll briefly for an already-starting primary instance to publish healthy metadata."""
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        meta = probe_running_instance(db_path, timeout=probe_timeout, opener=opener)
        if meta is not None:
            return meta
        if time.monotonic() >= deadline:
            return None
        time.sleep(min(poll_interval, max(0.01, deadline - time.monotonic())))


class SingleInstanceGuard:
    """Per-database single-instance mutex handle wrapper."""

    def __init__(
        self,
        *,
        mutex_name: str,
        already_running: bool,
        handle: int | None = None,
        close_fn: Callable[[int], Any] | None = None,
    ) -> None:
        self.mutex_name = mutex_name
        self.already_running = already_running
        self._handle = handle
        self._close_fn = close_fn

    def release(self) -> None:
        handle = self._handle
        if handle is None:
            return
        self._handle = None
        if self._close_fn is not None:
            try:
                self._close_fn(handle)
            except Exception:
                pass

    def __enter__(self) -> SingleInstanceGuard:
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        self.release()


def _acquire_windows_named_mutex(
    mutex_name: str,
    *,
    kernel32: Any = None,
    get_last_error: Callable[[], int] | None = None,
) -> SingleInstanceGuard:
    if kernel32 is None:
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        ctypes.set_last_error(0)
        handle = k32.CreateMutexW(None, False, mutex_name)
        last_error = ctypes.get_last_error() if get_last_error is None else int(get_last_error())
        close_fn = k32.CloseHandle
    else:
        handle = kernel32.CreateMutexW(None, False, mutex_name)
        if get_last_error is not None:
            last_error = int(get_last_error())
        elif hasattr(kernel32, "GetLastError"):
            last_error = int(kernel32.GetLastError())
        else:
            last_error = 0
        close_fn = getattr(kernel32, "CloseHandle", None)

    if not handle:
        raise OSError(last_error, f"CreateMutexW failed for {mutex_name} (Win32 error {last_error})")
    if last_error == ERROR_ALREADY_EXISTS:
        if close_fn is not None:
            try:
                close_fn(handle)
            except Exception:
                pass
        return SingleInstanceGuard(mutex_name=mutex_name, already_running=True, handle=None)
    return SingleInstanceGuard(
        mutex_name=mutex_name,
        already_running=False,
        handle=handle,
        close_fn=close_fn,
    )


def _is_pid_alive(
    pid: int,
    *,
    kill_fn: Callable[[int, int], Any] | None = None,
) -> bool:
    """Return True if process ``pid`` exists (POSIX ``os.kill(pid, 0)`` semantics)."""
    if type(pid) is not int or pid <= 0:
        return False
    killer = os.kill if kill_fn is None else kill_fn
    try:
        killer(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        err = getattr(exc, "errno", None)
        if err == errno.ESRCH:
            return False
        if err == errno.EPERM:
            return True
        return False


def _acquire_posix_instance_guard(
    db_path: Path,
    mutex_name: str,
    *,
    fcntl_module: Any = None,
    kill_fn: Callable[[int, int], Any] | None = None,
) -> SingleInstanceGuard:
    from src.hyh.security import protect_private_directory

    if fcntl_module is None:
        try:
            import fcntl as resolved_fcntl  # type: ignore[import-not-found]
        except ImportError:
            resolved_fcntl = None
    elif fcntl_module is False:
        resolved_fcntl = None
    else:
        resolved_fcntl = fcntl_module

    if resolved_fcntl is not None:
        lock_path = instance_lock_path(db_path)
        parent = lock_path.parent
        parent_created = not parent.exists()
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if parent_created:
            protect_private_directory(parent)

        if os.path.lexists(lock_path):
            import stat as _stat

            st_existing = os.lstat(lock_path)
            if (
                _stat.S_ISLNK(st_existing.st_mode)
                or bool(getattr(st_existing, "st_file_attributes", 0) & 0x00000400)
                or not _stat.S_ISREG(st_existing.st_mode)
            ):
                raise RuntimeError(f"Refusing symlink or non-regular instance lock file: {lock_path}")

        fd = os.open(
            lock_path,
            os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        try:
            protect_private_file(lock_path)
            resolved_fcntl.flock(fd, resolved_fcntl.LOCK_EX | resolved_fcntl.LOCK_NB)
        except (BlockingIOError, OSError) as exc:
            try:
                os.close(fd)
            except OSError:
                pass
            if isinstance(exc, BlockingIOError) or getattr(exc, "errno", None) in (
                errno.EACCES,
                errno.EAGAIN,
                getattr(errno, "EWOULDBLOCK", errno.EAGAIN),
            ):
                return SingleInstanceGuard(mutex_name=mutex_name, already_running=True, handle=None)
            raise

        def _release_flock(lock_fd: int) -> None:
            try:
                resolved_fcntl.flock(lock_fd, resolved_fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                os.close(lock_fd)
            except OSError:
                pass

        existing_meta = read_instance_metadata(db_path)
        if existing_meta is not None:
            existing_pid = existing_meta["pid"]
            if existing_pid != os.getpid() and _is_pid_alive(existing_pid, kill_fn=kill_fn):
                if probe_running_instance(db_path, timeout=0.5) is not None:
                    _release_flock(fd)
                    return SingleInstanceGuard(mutex_name=mutex_name, already_running=True, handle=None)
            elif not _is_pid_alive(existing_pid, kill_fn=kill_fn):
                cleanup_instance_metadata(db_path, expected_pid=existing_pid)

        return SingleInstanceGuard(
            mutex_name=mutex_name,
            already_running=False,
            handle=fd,
            close_fn=_release_flock,
        )

    meta = read_instance_metadata(db_path)
    if meta is not None and _is_pid_alive(meta["pid"], kill_fn=kill_fn):
        running = probe_running_instance(db_path, timeout=0.5)
        return SingleInstanceGuard(mutex_name=mutex_name, already_running=running is not None, handle=None)
    return SingleInstanceGuard(mutex_name=mutex_name, already_running=False, handle=None)


def acquire_single_instance_guard(
    db_path: Path,
    *,
    os_name: str | None = None,
    kernel32: Any = None,
    get_last_error: Callable[[], int] | None = None,
    fcntl_module: Any = None,
    kill_fn: Callable[[int, int], Any] | None = None,
) -> SingleInstanceGuard:
    """Acquire the per-database single-instance guard (Win32 named mutex or POSIX flock + PID check)."""
    effective_os = os.name if os_name is None else os_name
    mutex_name = compute_instance_mutex_name(db_path)
    if effective_os == "nt":
        return _acquire_windows_named_mutex(
            mutex_name,
            kernel32=kernel32,
            get_last_error=get_last_error,
        )
    return _acquire_posix_instance_guard(
        db_path,
        mutex_name,
        fcntl_module=fcntl_module,
        kill_fn=kill_fn,
    )


def _import_winreg() -> Any:
    if os.name != "nt":
        raise RuntimeError("Windows auto-start via HKCU Run registry is only supported on Windows.")
    import winreg

    return winreg


def _default_autostart_executable() -> Path:
    # Use abspath (not resolve) so virtualenv python/pythonw shims/symlinks stay inside the venv.
    exe = Path(os.path.abspath(sys.executable))
    if os.name == "nt" and exe.name.lower() == "python.exe":
        pythonw = exe.with_name("pythonw.exe")
        if pythonw.is_file():
            return pythonw
    return exe


def build_autostart_command(
    *,
    executable: Path | str | None = None,
    script_path: Path | str | None = None,
) -> str:
    """Build the strictly quoted HKCU Run command (executable + run_desktop.py + --no-open)."""
    raw_exe = str(_default_autostart_executable()) if executable is None else os.fspath(executable)
    raw_script = str(Path(__file__).resolve()) if script_path is None else os.fspath(script_path)
    raw_items = (("executable", raw_exe), ("script_path", raw_script))

    for label, raw_value in raw_items:
        if not isinstance(raw_value, str) or not raw_value.strip():
            raise ValueError(f"{label} must not be empty.")
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch == '"' for ch in raw_value):
            raise ValueError(f"{label} contains unsafe characters for Windows Run registry command.")
        if raw_value != raw_value.strip():
            raise ValueError(f"{label} must not have leading or trailing whitespace.")

    normalized_items: list[str] = []
    for label, raw_value in raw_items:
        if raw_value.endswith("\\"):
            raise ValueError(f"{label} must not end with a trailing backslash.")
        path_obj = Path(raw_value)
        is_win_abs = (
            len(raw_value) >= 3
            and raw_value[0].isalpha()
            and raw_value[1] == ":"
            and raw_value[2] in ("\\", "/")
        )
        is_unc = raw_value.startswith("\\\\")
        if not (path_obj.is_absolute() or is_win_abs or is_unc):
            raise ValueError(f"{label} must be an absolute path: {raw_value!r}")
        normalized = str(path_obj)
        if normalized.endswith("\\"):
            raise ValueError(f"{label} must not end with a trailing backslash.")
        normalized_items.append(normalized)

    return f'"{normalized_items[0]}" "{normalized_items[1]}" --no-open'


def _read_autostart_value(*, winreg_module: Any = None) -> str | None:
    reg = winreg_module if winreg_module is not None else _import_winreg()
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, reg.KEY_READ) as key:
            value, reg_type = reg.QueryValueEx(key, AUTOSTART_VALUE_NAME)
            if reg_type in (reg.REG_SZ, getattr(reg, "REG_EXPAND_SZ", reg.REG_SZ)) and isinstance(value, str):
                cleaned = value.strip()
                return cleaned if cleaned else None
            return None
    except FileNotFoundError:
        return None


def get_autostart_enabled(*, winreg_module: Any = None) -> bool:
    """Return True if HKCU Run auto-start is registered for Information Diet Manager."""
    if winreg_module is None and os.name != "nt":
        return False
    return _read_autostart_value(winreg_module=winreg_module) is not None


def get_autostart_status(*, winreg_module: Any = None) -> dict[str, Any]:
    """Return structured auto-start status suitable for CLI JSON output."""
    supported = winreg_module is not None or os.name == "nt"
    if not supported:
        return {
            "supported": False,
            "enabled": False,
            "registry_key": f"HKCU\\{AUTOSTART_REG_PATH}",
            "value_name": AUTOSTART_VALUE_NAME,
            "command": None,
        }
    command = _read_autostart_value(winreg_module=winreg_module)
    return {
        "supported": True,
        "enabled": command is not None,
        "registry_key": f"HKCU\\{AUTOSTART_REG_PATH}",
        "value_name": AUTOSTART_VALUE_NAME,
        "command": command,
    }


def set_autostart_enabled(
    enabled: bool,
    *,
    executable: Path | str | None = None,
    script_path: Path | str | None = None,
    winreg_module: Any = None,
) -> dict[str, Any]:
    """Enable or disable per-user Windows HKCU Run auto-start (zero admin elevation)."""
    reg = winreg_module if winreg_module is not None else _import_winreg()
    if enabled:
        command = build_autostart_command(executable=executable, script_path=script_path)
        opener = getattr(reg, "CreateKeyEx", None)
        if opener is not None:
            ctx = opener(reg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, reg.KEY_SET_VALUE)
        else:
            ctx = reg.OpenKey(reg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, reg.KEY_SET_VALUE)
        with ctx as key:
            reg.SetValueEx(key, AUTOSTART_VALUE_NAME, 0, reg.REG_SZ, command)
        return {
            "supported": True,
            "enabled": True,
            "registry_key": f"HKCU\\{AUTOSTART_REG_PATH}",
            "value_name": AUTOSTART_VALUE_NAME,
            "command": command,
        }

    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH, 0, reg.KEY_SET_VALUE) as key:
            try:
                reg.DeleteValue(key, AUTOSTART_VALUE_NAME)
            except FileNotFoundError:
                pass
    except FileNotFoundError:
        pass
    return {
        "supported": True,
        "enabled": False,
        "registry_key": f"HKCU\\{AUTOSTART_REG_PATH}",
        "value_name": AUTOSTART_VALUE_NAME,
        "command": None,
    }


def _handle_autostart_cli(action: str, *, winreg_module: Any = None) -> int:
    if action == "status":
        payload = get_autostart_status(winreg_module=winreg_module)
    elif action == "on":
        payload = set_autostart_enabled(True, winreg_module=winreg_module)
    elif action == "off":
        payload = set_autostart_enabled(False, winreg_module=winreg_module)
    else:
        raise ValueError(f"Unsupported autostart action: {action!r}")
    print(json.dumps(payload, ensure_ascii=False))
    return 0


def _open_folder_in_file_manager(folder: Path) -> bool:
    if os.name == "nt":
        os.startfile(str(folder))  # type: ignore[attr-defined]
        return True
    if not _has_gui_display():
        print(f"[IDM] Directory path: {folder}")
        return False
    if sys.platform == "darwin":
        opener = shutil.which("open") or "open"
        try:
            subprocess.Popen(
                [opener, str(folder)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError:
            return False
    xdg_open = shutil.which("xdg-open")
    if xdg_open:
        try:
            subprocess.Popen(
                [xdg_open, str(folder)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError:
            return False
    print(f"[IDM] Directory path: {folder}")
    return False


def open_data_directory() -> bool:
    from src.hyh import db
    from src.hyh.security import protect_private_directory

    folder = db.DB_PATH.parent
    created = not folder.exists()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if created:
        protect_private_directory(folder)
    return _open_folder_in_file_manager(folder)


def open_extension_directory() -> bool:
    ext_dir = PROJECT_ROOT / "chrome-extension"
    if not ext_dir.is_dir():
        return False
    return _open_folder_in_file_manager(ext_dir)


def _format_pairing_prompt_text(candidate: Mapping[str, str]) -> str:
    return (
        f"检测到浏览器扩展请求连接本机服务：\n\n"
        f"客户端名称：{candidate['client_name']}\n"
        f"扩展来源（请核对）：{candidate['origin']}\n"
        f"安全校验码：{candidate['verification_code']}\n\n"
        f"是否允许配对？（默认“否”；仅授予只写页面采集 collector 权限，无法读取或删除数据）"
    )


def _has_native_pairing_dialog_support() -> bool:
    if os.name == "nt":
        return True
    if not _has_gui_display():
        return False
    if sys.platform == "darwin":
        return bool(shutil.which("osascript"))
    return bool(shutil.which("zenity") or shutil.which("kdialog"))


def prompt_native_pairing_dialog(
    candidate: Mapping[str, str],
    *,
    timeout: float = 90.0,
) -> bool | None:
    """Show a native OS confirmation dialog for extension PKCE pairing.

    Returns:
        ``True`` if explicitly approved, ``False`` if explicitly denied/cancelled,
        or ``None`` if the dialog could not be displayed or timed out (caller MUST
        call ``GLOBAL_PAIRING.reset_native_prompt(request_id)``).
    """
    if os.name == "nt":
        try:
            from ctypes import wintypes

            MB_YESNO = 0x00000004
            MB_ICONQUESTION = 0x00000020
            MB_DEFBUTTON2 = 0x00000100
            MB_TOPMOST = 0x00040000
            IDYES = 6
            user32 = ctypes.windll.user32
            user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
            user32.MessageBoxW.restype = ctypes.c_int
            ans = user32.MessageBoxW(
                None,
                _format_pairing_prompt_text(candidate),
                "Information Diet Manager · 扩展一键配对授权",
                MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2 | MB_TOPMOST,
            )
            if ans == 0:
                return None
            return ans == IDYES
        except Exception:
            return None

    if not _has_gui_display():
        return None

    if sys.platform == "darwin":
        osascript_bin = shutil.which("osascript")
        if not osascript_bin:
            return None
        try:
            res = subprocess.run(
                [
                    osascript_bin,
                    "-e",
                    _MACOS_PAIRING_APPLESCRIPT,
                    "--",
                    str(candidate["client_name"]),
                    str(candidate["origin"]),
                    str(candidate["verification_code"]),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if res.returncode == 0:
            choice = (res.stdout or "").strip()
            if choice == "Allow":
                return True
            if choice == "Deny":
                return False
            return None
        stderr_lower = (res.stderr or "").lower()
        if "-128" in stderr_lower or "user canceled" in stderr_lower:
            return False
        return None

    msg = _format_pairing_prompt_text(candidate)
    zenity_bin = shutil.which("zenity")
    if zenity_bin:
        try:
            res = subprocess.run(
                [
                    zenity_bin,
                    "--question",
                    "--no-markup",
                    "--title",
                    "Information Diet Manager · Pairing Request",
                    "--text",
                    msg,
                    "--default-cancel",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if res.returncode == 0:
            return True
        if res.returncode == 1:
            return False
        return None

    kdialog_bin = shutil.which("kdialog")
    if kdialog_bin:
        try:
            res = subprocess.run(
                [
                    kdialog_bin,
                    "--yesno",
                    msg,
                    "--title",
                    "Information Diet Manager · Pairing Request",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if res.returncode == 0:
            return True
        if res.returncode == 1:
            return False
        return None

    return None


def _dispatch_native_pairing_prompt(candidate: Mapping[str, str], *, timeout: float = 90.0) -> bool | None:
    from src.hyh.pairing import GLOBAL_PAIRING

    request_id = str(candidate["request_id"])
    try:
        decision = prompt_native_pairing_dialog(candidate, timeout=timeout)
    except Exception:
        GLOBAL_PAIRING.reset_native_prompt(request_id)
        return None
    if decision is None:
        GLOBAL_PAIRING.reset_native_prompt(request_id)
        return None
    GLOBAL_PAIRING.resolve(request_id, approve=decision)
    return decision


def create_windows_desktop_shortcut() -> bool:
    if os.name != "nt":
        return False
    launcher = PROJECT_ROOT / "Start-IDM-Desktop.bat"
    if not launcher.is_file():
        return False
    system32 = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32"
    ps_exe = system32 / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not ps_exe.is_file():
        return False
    icon_file = PROJECT_ROOT / "assets" / "idm-app.ico"
    icon_loc = f"{icon_file},0" if icon_file.is_file() else "shell32.dll,277"
    ps_script = (
        "$ErrorActionPreference = 'Stop'\n"
        "$ws = New-Object -ComObject WScript.Shell\n"
        "$desktop = [Environment]::GetFolderPath('Desktop')\n"
        "$lnkPath = Join-Path $desktop '信息饮食管家 (IDM).lnk'\n"
        "$sc = $ws.CreateShortcut($lnkPath)\n"
        "$sc.TargetPath = $env:IDM_TARGET_BAT\n"
        "$sc.WorkingDirectory = $env:IDM_WORK_DIR\n"
        "$sc.Description = 'Information Diet Manager - 像管理日常饮食一样管理每天摄入的信息'\n"
        "$sc.IconLocation = $env:IDM_ICON_LOC\n"
        "$sc.Save()\n"
    )
    import base64

    encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
    res = subprocess.run(
        [str(ps_exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True,
        env={
            **os.environ,
            "IDM_TARGET_BAT": str(launcher),
            "IDM_WORK_DIR": str(PROJECT_ROOT),
            "IDM_ICON_LOC": icon_loc,
        },
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=15,
    )
    return res.returncode == 0


def _start_embedded_server(port: int, *, listen_socket: socket.socket | None = None):
    started = False
    server = None
    thread = None
    try:
        import uvicorn
        import uvicorn.config

        _ensure_stdio_streams()
        os.environ["IDM_SERVE_FRONTEND"] = "1"
        os.environ["IDM_DESKTOP_MODE"] = "1"
        from src.hyh.security import DEFAULT_ORIGINS

        existing = os.environ.get("IDM_FRONTEND_ORIGINS", DEFAULT_ORIGINS)
        os.environ["IDM_FRONTEND_ORIGINS"] = _merge_frontend_origins(existing, port)

        log_config = copy.deepcopy(uvicorn.config.LOGGING_CONFIG)
        for formatter in log_config.get("formatters", {}).values():
            if isinstance(formatter, dict) and "use_colors" in formatter:
                formatter["use_colors"] = False
            elif isinstance(formatter, dict) and "()" in formatter:
                formatter["use_colors"] = False

        config = uvicorn.Config(
            "src.backend_api.app:app",
            host="127.0.0.1",
            port=port,
            log_level="warning",
            log_config=log_config,
            proxy_headers=False,
            timeout_keep_alive=1,
        )
        server = uvicorn.Server(config)
        sockets = [listen_socket] if listen_socket is not None else None
        thread = threading.Thread(
            target=lambda: server.run(sockets=sockets),
            name="idm-uvicorn-desktop",
            daemon=True,
        )
        thread.start()
        started = True

        deadline = time.monotonic() + 15.0
        health_url = f"http://127.0.0.1:{port}/health"
        while time.monotonic() < deadline:
            if not thread.is_alive():
                raise RuntimeError(
                    "Embedded IDM backend exited during startup (check if another instance holds the DB lock)."
                )
            try:
                with _LOOPBACK_OPENER.open(health_url, timeout=1.0) as resp:
                    if resp.status == 200:
                        return server, thread
            except Exception:
                time.sleep(0.1)
        raise RuntimeError("Timed out waiting for embedded IDM server startup.")
    except BaseException:
        if started and server is not None:
            server.should_exit = True
        if started and thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        if listen_socket is not None:
            try:
                listen_socket.close()
            except OSError:
                pass
        raise


def _run_headless_self_check(port: int) -> int:
    """Deterministic non-GUI verification of unified UI + bootstrap + PKCE pairing."""
    _ensure_stdio_streams()
    _enable_windows_high_dpi()
    saved_env = {
        key: os.environ.get(key)
        for key in ("IDM_FRONTEND_DIST", "IDM_DEMO_MODE", "IDM_DB_PATH")
    }
    prev_db_path = None
    db_mod = None
    try:
        with tempfile.TemporaryDirectory(prefix="idm-desktop-check-", ignore_cleanup_errors=True) as temp_dir:
            default_dist = PROJECT_ROOT / "frontend" / "dist" / "index.html"
            env_dist = os.environ.get("IDM_FRONTEND_DIST", "").strip()
            if not env_dist and not default_dist.is_file():
                synth_dist = Path(temp_dir) / "dist"
                synth_dist.mkdir(parents=True, exist_ok=True)
                (synth_dist / "index.html").write_text(
                    "<!DOCTYPE html><html><head><title>IDM</title></head><body>ok</body></html>",
                    encoding="utf-8",
                )
                os.environ["IDM_FRONTEND_DIST"] = str(synth_dist)
            else:
                _ensure_frontend_dist()
            isolated_db = Path(temp_dir) / "desktop-check.sqlite3"
            os.environ["IDM_DEMO_MODE"] = "0"
            os.environ["IDM_DB_PATH"] = str(isolated_db)
            from src.hyh import db as db_mod

            prev_db_path = db_mod.DB_PATH
            db_mod.DB_PATH = isolated_db
            listen_sock, actual_port = _bind_loopback_socket(port)
            server, thread = _start_embedded_server(actual_port, listen_socket=listen_sock)
            origin = f"http://127.0.0.1:{actual_port}"
            try:
                from src.hyh.pairing import GLOBAL_PAIRING

                # 0. Verify isolated desktop.instance.json metadata + health probe (no token leak)
                meta_file = write_instance_metadata(isolated_db, port=actual_port, pid=os.getpid())
                probed = probe_running_instance(isolated_db, timeout=1.0)
                assert probed is not None and probed["port"] == actual_port and probed["url"] == origin
                assert set(probed.keys()) == ALLOWED_INSTANCE_METADATA_KEYS
                assert meta_file.is_file()

                # 1. Verify unified root HTML includes same-origin marker
                with _LOOPBACK_OPENER.open(f"{origin}/", timeout=5.0) as res:
                    html = res.read().decode("utf-8")
                    assert res.status == 200 and 'name="idm-same-origin-api"' in html

                # 2. Verify single-use desktop bootstrap exchange & replay rejection
                nonce = GLOBAL_PAIRING.issue_desktop_bootstrap(origin, ttl_seconds=30.0)
                req = urllib.request.Request(
                    f"{origin}/desktop/exchange",
                    data=json.dumps({"bootstrap_code": nonce}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": origin},
                    method="POST",
                )
                with _LOOPBACK_OPENER.open(req, timeout=5.0) as res:
                    admin_token = json.loads(res.read().decode("utf-8"))["admin_token"]
                    assert len(admin_token) >= 43

                replay_blocked = False
                try:
                    with _LOOPBACK_OPENER.open(req, timeout=5.0):
                        pass
                except urllib.error.HTTPError as err:
                    replay_blocked = err.code == 403
                assert replay_blocked, "Bootstrap ticket must be single-use"

                # 3. Verify 1-click PKCE extension pairing flow
                ext_origin = "chrome-extension://" + ("a" * 32)
                verifier = secrets.token_urlsafe(32)
                challenge = hashlib.sha256(verifier.encode("utf-8")).hexdigest()
                pair_req = urllib.request.Request(
                    f"{origin}/pair/request",
                    data=json.dumps({"client_name": "SelfCheck Ext", "code_challenge": challenge}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": ext_origin},
                    method="POST",
                )
                with _LOOPBACK_OPENER.open(pair_req, timeout=5.0) as res:
                    ticket = json.loads(res.read().decode("utf-8"))

                approve_req = urllib.request.Request(
                    f"{origin}/pair/approve/{ticket['request_id']}",
                    data=b"",
                    headers={
                        "Authorization": f"Bearer {admin_token}",
                        "Origin": origin,
                        "X-IDM-Confirm": "approve-pairing",
                    },
                    method="POST",
                )
                with _LOOPBACK_OPENER.open(approve_req, timeout=5.0) as res:
                    assert res.status == 200

                claim_req = urllib.request.Request(
                    f"{origin}/pair/claim",
                    data=json.dumps({"request_id": ticket["request_id"], "code_verifier": verifier}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": ext_origin},
                    method="POST",
                )
                with _LOOPBACK_OPENER.open(claim_req, timeout=5.0) as res:
                    claimed = json.loads(res.read().decode("utf-8"))
                    assert claimed["status"] == "approved" and len(claimed["collector_token"]) >= 43
                    assert claimed["collector_token"] != admin_token

                # 4. Verify Cognitive Metabolism & Diet Mode pulse synchronization
                mode_req = urllib.request.Request(
                    f"{origin}/diet/mode",
                    data=json.dumps({"mode": "deep_work"}).encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {admin_token}",
                        "Content-Type": "application/json",
                        "Origin": origin,
                    },
                    method="POST",
                )
                with _LOOPBACK_OPENER.open(mode_req, timeout=5.0) as res:
                    assert json.loads(res.read().decode("utf-8"))["mode"] == "deep_work"

                pulse_req = urllib.request.Request(
                    f"{origin}/diet/pulse",
                    headers={"Authorization": f"Bearer {claimed['collector_token']}"},
                    method="GET",
                )
                with _LOOPBACK_OPENER.open(pulse_req, timeout=5.0) as res:
                    assert json.loads(res.read().decode("utf-8"))["mode"] == "deep_work"

                # 5. Verify optional AI Nutritionist sidecar defaults to disabled offline state
                nutri_req = urllib.request.Request(
                    f"{origin}/nutrition/config",
                    headers={"Authorization": f"Bearer {admin_token}"},
                    method="GET",
                )
                with _LOOPBACK_OPENER.open(nutri_req, timeout=5.0) as res:
                    nutri_cfg = json.loads(res.read().decode("utf-8"))
                    assert nutri_cfg["provider"] == "disabled" and nutri_cfg["enabled"] is False

                print(json.dumps({"desktop_self_check": "passed", "port": actual_port}))
                return 0
            finally:
                cleanup_instance_metadata(isolated_db, expected_pid=os.getpid())
                server.should_exit = True
                thread.join(timeout=8.0)
    finally:
        for key, prev_val in saved_env.items():
            if prev_val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev_val
        if db_mod is not None and prev_db_path is not None:
            db_mod.DB_PATH = prev_db_path


def _run_posix_service_loop(
    port: int,
    server,
    thread: threading.Thread,
    *,
    demo_mode: bool = False,
    data_dir: Path | None = None,
    poll_interval: float = 0.5,
) -> int:
    """macOS & Linux service loop with SIGTERM/SIGINT clean drain and native pairing prompts."""
    from src.hyh.pairing import GLOBAL_PAIRING

    stop_event = threading.Event()
    mode_label = "Isolated Demo Sandbox (ephemeral)" if demo_mode else "Personal Local Data"
    resolved_dir = data_dir
    if resolved_dir is None:
        from src.hyh import db

        resolved_dir = db.DB_PATH.parent

    print(
        f"\n"
        f"============================================================\n"
        f"  Information Diet Manager · Desktop Service Ready\n"
        f"  Local URL : http://127.0.0.1:{port}\n"
        f"  Mode      : {mode_label}\n"
        f"  Data Dir  : {resolved_dir}\n"
        f"  Stop Hint : Press Ctrl+C (or send SIGTERM) to exit cleanly\n"
        f"============================================================",
        flush=True,
    )

    prev_handlers: dict[int, object] = {}
    if threading.current_thread() is threading.main_thread():
        def _handle_stop_signal(_signum, _frame) -> None:
            server.should_exit = True
            stop_event.set()

        for sig_name in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                try:
                    prev_handlers[int(sig)] = signal.getsignal(sig)
                    signal.signal(sig, _handle_stop_signal)
                except (OSError, ValueError):
                    pass

    prompt_lock = threading.Lock()
    prompt_state = {"busy": False, "retry_after": 0.0}

    def _poll_pairing_dialog() -> None:
        if not _has_native_pairing_dialog_support():
            return
        with prompt_lock:
            if prompt_state["busy"] or time.monotonic() < prompt_state["retry_after"]:
                return
            candidate = GLOBAL_PAIRING.next_unprompted_for_native_dialog()
            if candidate is None:
                return
            prompt_state["busy"] = True

        def _ask() -> None:
            try:
                decision = _dispatch_native_pairing_prompt(candidate)
                if decision is None:
                    with prompt_lock:
                        prompt_state["retry_after"] = time.monotonic() + 5.0
            finally:
                with prompt_lock:
                    prompt_state["busy"] = False

        try:
            threading.Thread(target=_ask, name="idm-pairing-dialog", daemon=True).start()
        except Exception:
            GLOBAL_PAIRING.reset_native_prompt(str(candidate["request_id"]))
            with prompt_lock:
                prompt_state["busy"] = False

    try:
        while not stop_event.is_set():
            if not thread.is_alive():
                print("[IDM] Embedded backend server exited unexpectedly.", file=sys.stderr, flush=True)
                return 1
            _poll_pairing_dialog()
            stop_event.wait(timeout=poll_interval)
        server.should_exit = True
        return 0
    finally:
        for sig_num, handler in prev_handlers.items():
            try:
                signal.signal(sig_num, handler)  # type: ignore[arg-type]
            except (OSError, ValueError):
                pass


def _run_windows_tray_loop(
    port: int,
    server,
    thread: threading.Thread | None = None,
    *,
    db_path: Path | None = None,
) -> int:
    """64-bit Win32 system tray icon + native MessageBoxW extension pairing prompt."""
    from ctypes import wintypes

    from src.hyh import db as db_mod
    from src.hyh.pairing import GLOBAL_PAIRING

    tray_window_name = compute_tray_window_name(db_mod.DB_PATH if db_path is None else Path(db_path))

    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32

    WM_NULL = 0x0000
    WM_DESTROY = 0x0002
    WM_QUERYENDSESSION = 0x0011
    WM_ENDSESSION = 0x0016
    WM_TIMER = 0x0113
    WM_USER = 0x0400
    WM_TRAYICON = WM_USER + 20
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205

    NIM_ADD = 0x00000000
    NIM_DELETE = 0x00000002
    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004

    TPM_RIGHTBUTTON = 0x0002
    TPM_NONOTIFY = 0x0080
    TPM_RETURNCMD = 0x0100
    MF_STRING = 0x0000
    MF_CHECKED = 0x0008
    MF_SEPARATOR = 0x0800
    IDI_INFORMATION = 32516

    CMD_OPEN_UI = 1001
    CMD_OPEN_DATA = 1002
    CMD_QUIT = 1003
    CMD_OPEN_EXT = 1004
    CMD_SHORTCUT = 1005
    CMD_AUTOSTART = 1006
    DIET_MENU_ITEMS = [
        (1010, "balanced", "食谱模式：均衡膳食 (Balanced)"),
        (1011, "deep_work", "食谱模式：原切深读 (Whole-Food)"),
        (1012, "exploration", "食谱模式：风味漫游 (Exploration)"),
        (1013, "detox", "食谱模式：低钠清淡 (Low-Sodium)"),
    ]
    DIET_CMD_MAP = {cmd_id: mode_key for cmd_id, mode_key, _ in DIET_MENU_ITEMS}
    TIMER_PAIRING = 1

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        # Official Win32 V1 layout (szTip[64], matching NOTIFYICONDATAW_V1_SIZE).
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 64),
        ]

    # Explicit 64-bit safe Win32 prototypes so handles/pointers are never truncated to 32-bit c_int.
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterWindowMessageW.restype = wintypes.UINT
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.UnregisterClassW.restype = wintypes.BOOL
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreatePopupMenu.argtypes = []
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    user32.AppendMenuW.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.TrackPopupMenu.argtypes = [
        wintypes.HMENU,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.LPVOID,
    ]
    user32.TrackPopupMenu.restype = ctypes.c_int
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.DestroyMenu.restype = wintypes.BOOL
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None
    user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE,
        wintypes.LPCWSTR,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
    user32.LoadIconW.restype = wintypes.HICON
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL
    user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, wintypes.LPVOID]
    user32.SetTimer.restype = ctypes.c_size_t
    user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
    user32.KillTimer.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL

    WM_TASKBARCREATED = user32.RegisterWindowMessageW("TaskbarCreated")

    prompt_busy = False
    prompt_lock = threading.Lock()
    exiting_cleanly = False
    server_crashed = False
    nid_ref: list[NOTIFYICONDATAW] = []

    def check_native_pairing_prompt() -> None:
        nonlocal prompt_busy
        with prompt_lock:
            if prompt_busy:
                return
            candidate = GLOBAL_PAIRING.next_unprompted_for_native_dialog()
            if candidate is None:
                return
            prompt_busy = True

        def _ask() -> None:
            nonlocal prompt_busy
            try:
                _dispatch_native_pairing_prompt(candidate)
            finally:
                with prompt_lock:
                    prompt_busy = False

        try:
            threading.Thread(target=_ask, name="idm-win32-pairing", daemon=True).start()
        except Exception as exc:
            GLOBAL_PAIRING.reset_native_prompt(str(candidate["request_id"]))
            with prompt_lock:
                prompt_busy = False
            print(f"[IDM tray] Failed to start pairing prompt thread ({type(exc).__name__})", file=sys.stderr)

    def _create_shortcut_async() -> None:
        try:
            create_windows_desktop_shortcut()
        except Exception as exc:
            print(f"[IDM tray] Shortcut creation failed: {exc}", file=sys.stderr)

    def show_tray_menu(hwnd: int) -> None:
        nonlocal exiting_cleanly
        from src.hyh import db
        from src.hyh.cognitive_metabolism import get_active_diet_mode, set_active_diet_mode

        try:
            active_mode = get_active_diet_mode(db.DB_PATH).get("mode", "balanced")
        except Exception as exc:
            print(f"[IDM tray] Failed to read active diet mode: {exc}", file=sys.stderr)
            active_mode = "balanced"
        try:
            autostart_on = get_autostart_enabled()
        except Exception as exc:
            print(f"[IDM tray] Failed to read auto-start state: {exc}", file=sys.stderr)
            autostart_on = False
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        user32.AppendMenuW(menu, MF_STRING, CMD_OPEN_UI, "打开信息饮食控制台")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        for cmd_id, mode_key, label in DIET_MENU_ITEMS:
            flags = MF_STRING | (MF_CHECKED if active_mode == mode_key else 0)
            user32.AppendMenuW(menu, flags, cmd_id, label)
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, CMD_OPEN_EXT, "打开浏览器扩展目录（用于 Chrome 加载）")
        user32.AppendMenuW(menu, MF_STRING, CMD_OPEN_DATA, "打开本地数据目录")
        user32.AppendMenuW(menu, MF_STRING, CMD_SHORTCUT, "发送快捷方式到桌面")
        autostart_flags = MF_STRING | (MF_CHECKED if autostart_on else 0)
        user32.AppendMenuW(menu, autostart_flags, CMD_AUTOSTART, "开机自启")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, CMD_QUIT, "退出本地常驻服务")
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(hwnd)
        cmd = user32.TrackPopupMenu(
            menu,
            TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD,
            pt.x,
            pt.y,
            0,
            hwnd,
            None,
        )
        user32.PostMessageW(hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(menu)
        try:
            if cmd == CMD_OPEN_UI:
                open_desktop_console(port)
            elif cmd in DIET_CMD_MAP:
                set_active_diet_mode(db.DB_PATH, DIET_CMD_MAP[cmd])
            elif cmd == CMD_OPEN_EXT:
                open_extension_directory()
            elif cmd == CMD_OPEN_DATA:
                open_data_directory()
            elif cmd == CMD_SHORTCUT:
                threading.Thread(target=_create_shortcut_async, name="idm-shortcut", daemon=True).start()
            elif cmd == CMD_AUTOSTART:
                try:
                    set_autostart_enabled(not autostart_on)
                except Exception as exc:
                    print(f"[IDM tray] Auto-start toggle failed: {exc}", file=sys.stderr)
            elif cmd == CMD_QUIT:
                exiting_cleanly = True
                user32.DestroyWindow(hwnd)
        except Exception as exc:
            print(f"[IDM tray] Menu action {cmd} failed: {exc}", file=sys.stderr)

    window_destroyed = False

    @WNDPROC
    def wnd_proc(hwnd, msg, wparam, lparam):
        nonlocal window_destroyed, exiting_cleanly, server_crashed
        if WM_TASKBARCREATED and msg == WM_TASKBARCREATED:
            if nid_ref:
                shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid_ref[0]))
            return 0
        if msg == WM_IDM_OPEN_WORKBENCH:
            try:
                open_desktop_console(port)
            except Exception as exc:
                print(f"[IDM tray] Failed to open console via IPC wakeup: {exc}", file=sys.stderr)
            return 0
        if msg == WM_TRAYICON:
            if lparam == WM_LBUTTONDBLCLK:
                try:
                    open_desktop_console(port)
                except Exception as exc:
                    print(f"[IDM tray] Failed to open console: {exc}", file=sys.stderr)
                return 0
            if lparam == WM_RBUTTONUP:
                show_tray_menu(hwnd)
                return 0
        elif msg == WM_TIMER and wparam == TIMER_PAIRING:
            if thread is not None and not thread.is_alive() and not exiting_cleanly:
                server_crashed = True
                user32.DestroyWindow(hwnd)
                return 0
            check_native_pairing_prompt()
            return 0
        elif msg == WM_QUERYENDSESSION:
            return 1
        elif msg == WM_ENDSESSION:
            if wparam:
                exiting_cleanly = True
                server.should_exit = True
                user32.DestroyWindow(hwnd)
            return 0
        elif msg == WM_DESTROY:
            window_destroyed = True
            server.should_exit = True
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    hinst = kernel32.GetModuleHandleW(None)
    if not hinst:
        raise RuntimeError("Failed to retrieve Win32 module handle for tray host.")
    class_name = tray_window_name
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = wnd_proc
    wc.hInstance = hinst
    wc.lpszClassName = class_name
    if not user32.RegisterClassExW(ctypes.byref(wc)):
        raise RuntimeError("Failed to register Win32 window class for system tray host.")

    hwnd = user32.CreateWindowExW(0, class_name, tray_window_name, 0, 0, 0, 0, 0, None, None, hinst, None)
    if not hwnd:
        user32.UnregisterClassW(class_name, hinst)
        raise RuntimeError("Failed to create Win32 hidden window for system tray host.")
    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x0010
    LR_DEFAULTSIZE = 0x0040
    custom_ico = PROJECT_ROOT / "assets" / "idm-app.ico"
    loaded_custom_icon = None
    if custom_ico.is_file():
        loaded_custom_icon = user32.LoadImageW(
            None,
            str(custom_ico),
            IMAGE_ICON,
            0,
            0,
            LR_LOADFROMFILE | LR_DEFAULTSIZE,
        )
    hicon = loaded_custom_icon or user32.LoadIconW(None, ctypes.cast(IDI_INFORMATION, wintypes.LPCWSTR))

    from src.hyh.static_ui import demo_mode_enabled

    nid = NOTIFYICONDATAW()
    nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
    nid.hWnd = hwnd
    nid.uID = 1
    nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
    nid.uCallbackMessage = WM_TRAYICON
    nid.hIcon = hicon
    tray_tag = " · 演示沙盒" if demo_mode_enabled() else ""
    nid.szTip = f"Information Diet Manager{tray_tag} (127.0.0.1:{port})"[:63]
    nid_ref.append(nid)
    if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
        if loaded_custom_icon:
            user32.DestroyIcon(loaded_custom_icon)
        user32.DestroyWindow(hwnd)
        user32.UnregisterClassW(class_name, hinst)
        raise RuntimeError("Failed to add Information Diet Manager icon to Windows notification area.")
    timer_id = user32.SetTimer(hwnd, TIMER_PAIRING, 1200, None)
    if not timer_id:
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        if loaded_custom_icon:
            user32.DestroyIcon(loaded_custom_icon)
        user32.DestroyWindow(hwnd)
        user32.UnregisterClassW(class_name, hinst)
        raise RuntimeError("Failed to start Win32 pairing prompt timer.")

    try:
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        return 1 if server_crashed else 0
    finally:
        user32.KillTimer(hwnd, TIMER_PAIRING)
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        if not window_destroyed and hwnd:
            user32.DestroyWindow(hwnd)
        user32.UnregisterClassW(class_name, hinst)
        if loaded_custom_icon:
            user32.DestroyIcon(loaded_custom_icon)


def _create_ephemeral_demo_dir() -> Path:
    demo_dir = Path(tempfile.mkdtemp(prefix="idm-demo-")).resolve()
    if os.name != "nt":
        os.chmod(demo_dir, 0o700)
    return demo_dir


def main(argv: Sequence[str] | None = None) -> int:
    windowless = _is_windowless_python()
    _ensure_stdio_streams()
    parser = argparse.ArgumentParser(description="Launch Information Diet Manager Desktop App & System Tray")
    parser.add_argument("--port", type=int, default=None, help="Loopback port (defaults to 8010 in --demo mode, else 8000)")
    parser.add_argument("--no-open", action="store_true", help="Start desktop service without opening initial window")
    parser.add_argument("--demo", action="store_true", help="Launch in an isolated temporary demo sandbox without touching personal data")
    parser.add_argument("--headless-check", action="store_true", help="Run automated unified desktop self-verification and exit")
    parser.add_argument(
        "--autostart",
        choices=("on", "off", "status"),
        default=None,
        help="Configure or inspect per-user Windows auto-start registration (prints JSON and exits)",
    )
    args = parser.parse_args(argv)

    if args.port is not None and not (1 <= args.port <= 65535):
        parser.error("--port must be between 1 and 65535.")

    demo_temp_dir: Path | None = None
    active_db_path: Path | None = None
    instance_guard: SingleInstanceGuard | None = None
    instance_meta_written = False
    server = None
    thread: threading.Thread | None = None
    try:
        if args.autostart is not None:
            return _handle_autostart_cli(args.autostart)

        if args.headless_check:
            return _run_headless_self_check(0 if args.port is None else args.port)

        if args.demo:
            demo_temp_dir = _create_ephemeral_demo_dir()
            demo_db = demo_temp_dir / "idm_demo_showcase.sqlite3"
            # Configure env BEFORE importing src.hyh.db so invalid shell IDM_DB_PATH never crashes --demo.
            os.environ["IDM_DEMO_MODE"] = "1"
            os.environ["IDM_DB_PATH"] = str(demo_db)

            from scripts.seed_demo_showcase import seed_isolated_demo_database
            from src.hyh import db
            from src.hyh.security import protect_private_directory

            protect_private_directory(demo_temp_dir)
            db.DB_PATH = demo_db
            seed_isolated_demo_database(demo_db, force_reset=True)
            active_db_path = demo_db
            active_data_dir = demo_temp_dir
        else:
            os.environ["IDM_DEMO_MODE"] = "0"
            from src.hyh import db

            active_db_path = db.DB_PATH
            active_data_dir = active_db_path.parent

        instance_guard = acquire_single_instance_guard(active_db_path)
        if instance_guard.already_running:
            handoff_meta = wait_for_running_instance(
                active_db_path,
                timeout=1.5,
                probe_timeout=0.5,
            )
            if handoff_meta is not None:
                if not args.no_open:
                    if not signal_running_instance_open(active_db_path):
                        open_running_instance_url(handoff_meta["url"])
                return 0
            raise RuntimeError(
                "Another Information Diet Manager instance is already running for this database, "
                "but its local /health endpoint did not respond."
            )

        _enable_windows_high_dpi()
        _ensure_frontend_dist()
        preferred_port = (8010 if args.demo else 8000) if args.port is None else args.port
        listen_sock, port = _bind_loopback_socket(preferred_port)
        server, thread = _start_embedded_server(port, listen_socket=listen_sock)
        write_instance_metadata(active_db_path, port=port, pid=os.getpid())
        instance_meta_written = True
        if not args.no_open:
            open_desktop_console(port)
        if os.name == "nt":
            return _run_windows_tray_loop(port, server, thread)
        return _run_posix_service_loop(
            port,
            server,
            thread,
            demo_mode=bool(args.demo),
            data_dir=active_data_dir,
        )
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        if windowless:
            _show_windows_error_box(
                "Information Diet Manager · 启动失败",
                f"本地桌面服务启动失败，请检查端口占用或本地数据目录权限：\n\n{exc}",
            )
        else:
            print(f"[IDM] Desktop startup failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if instance_meta_written and active_db_path is not None:
            cleanup_instance_metadata(active_db_path, expected_pid=os.getpid())
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=8.0)
        if instance_guard is not None:
            instance_guard.release()
        if demo_temp_dir is not None:
            shutil.rmtree(demo_temp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
