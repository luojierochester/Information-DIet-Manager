"""Local-process ownership, capability keys and HTTP request boundaries."""
from __future__ import annotations

import asyncio
import ctypes
import errno
import ipaddress
import json
import logging
import os
import re
import secrets
import stat
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

from .owned_work import WorkOwnerClosed
from .static_ui import desktop_mode_enabled, is_public_ui_asset_request

TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43,128}\Z")
EXTENSION_ORIGIN = r"chrome-extension://[a-p]{32}"
DEFAULT_ORIGINS = (
    "http://127.0.0.1:5173,http://localhost:5173,http://[::1]:5173,"
    "http://127.0.0.1:4173,http://localhost:4173,http://[::1]:4173"
)
BODY_LIMITS = {
    "/collect": 64 * 1024,
    "/collect/batch": 256 * 1024,
    "/collect/visit": 4 * 1024,
    "/import": 10 * 1024 * 1024,
    "/data/restore": 20 * 1024 * 1024,
    "/pair/request": 2 * 1024,
    "/pair/claim": 2 * 1024,
    "/desktop/exchange": 1024,
    "/diet/mode": 1024,
    "/nutrition/config": 4 * 1024,
    "/nutrition/ollama/test": 2 * 1024,
    "/nutrition/analyze_batch": 2 * 1024,
    "/collect/feed": 2 * 1024,
    "/curation/item": 4 * 1024,
}
COLLECTOR_ROUTES = frozenset({
    ("/collect", "POST"),
    ("/collect/batch", "POST"),
    ("/collect/visit", "POST"),
    ("/collect/feed", "POST"),
    ("/diet/pulse", "GET"),
    ("/session", "GET"),
})
EXPORT_PATHS = frozenset({"/export/lsj", "/export/lsj/training", "/data/backup"})
_OPERATION_LOCK_EXEMPT_ROUTES = frozenset({
    ("/models/status", "GET"),
    ("/diagnostics/bundle", "GET"),
    ("/nutrition/config", "GET"),
    ("/nutrition/config", "POST"),
})
_NUTRITION_ANALYZE_ITEM_RE = re.compile(r"/nutrition/analyze/\s*[+-]?\d+(?:_\d+)*\s*")


def is_symlink_or_reparse_point(path: Path | str) -> bool:
    """Detect POSIX/Windows symlinks, NTFS junctions, and reparse points without following them."""
    candidate = Path(path)
    try:
        if os.path.islink(candidate) or candidate.is_symlink():
            return True
    except OSError:
        return True
    isjunction = getattr(os.path, "isjunction", None)
    if callable(isjunction):
        try:
            if isjunction(candidate):
                return True
        except OSError:
            return True
    try:
        st = os.lstat(candidate)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    if os.name == "nt" and bool(getattr(st, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT):
        return True
    return False


def fsync_directory(path: Path) -> None:
    """Flush directory entry metadata to durable storage on POSIX (no-op on Windows)."""
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno in {errno.EINVAL, errno.EBADF, errno.EROFS}:
            return
        raise
    try:
        try:
            os.fsync(fd)
        except OSError as exc:
            if exc.errno not in {errno.EINVAL, errno.EBADF, errno.EROFS}:
                raise
    finally:
        os.close(fd)


def open_private_file_nofollow(path: Path, flags: int, mode: int = 0o600) -> int:
    """Open a regular private file without following symlinks or reparse points."""
    if os.name != "nt":
        open_flags = flags | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path, open_flags, mode)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise RuntimeError("Could not open private file; symlinks are not allowed.") from None
            raise
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise RuntimeError("Could not open private file; expected a regular file.")
        except BaseException:
            os.close(fd)
            raise
        return fd

    if os.path.lexists(path):
        st_before = os.lstat(path)
        if (
            stat.S_ISLNK(st_before.st_mode)
            or bool(getattr(st_before, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT)
        ):
            raise RuntimeError("Could not open private file; symlinks and reparse points are not allowed.")
        if not stat.S_ISREG(st_before.st_mode):
            raise RuntimeError("Could not open private file; expected a regular file.")
    fd = os.open(path, flags, mode)
    try:
        st_after = os.fstat(fd)
        if not stat.S_ISREG(st_after.st_mode):
            raise RuntimeError("Could not open private file; expected a regular file.")
    except BaseException:
        os.close(fd)
        raise
    return fd


def _database_lock_path(db_path: Path) -> Path:
    lock_path = db_path.with_suffix(".lock")
    # with_suffix keeps the parent; compare only the two final names. Normal
    # Win32 file opens discard trailing ASCII spaces/dots, while \\?\ paths
    # preserve them. macOS APFS is case-insensitive by default.
    database_name, lock_name = db_path.name, lock_path.name
    if os.name == "nt":
        if not str(db_path).startswith("\\\\?\\"):
            database_name = database_name.rstrip(" .")
            lock_name = lock_name.rstrip(" .")
        database_name, lock_name = database_name.lower(), lock_name.lower()
    elif sys.platform == "darwin":
        database_name, lock_name = database_name.lower(), lock_name.lower()
    if database_name == lock_name:
        raise RuntimeError("Database path conflicts with its process lock file; choose a different database filename.")
    return lock_path


@contextmanager
def process_ownership(db_path: Path):
    """One API process per DB; also used by offline credential rotation."""
    lock_path = _database_lock_path(db_path)
    parent_created = not db_path.parent.exists()
    db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if parent_created:
        protect_private_directory(db_path.parent)
    open_flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
    try:
        fd = open_private_file_nofollow(lock_path, open_flags, 0o600)
    except OSError as exc:
        raise RuntimeError(f"Could not open database lock file ({type(exc).__name__}).") from None
    try:
        lock = os.fdopen(fd, "r+b")
    except BaseException:
        os.close(fd)
        raise
    try:
        if os.name != "nt":
            try:
                os.fchmod(lock.fileno(), 0o600)
            except OSError as exc:
                raise RuntimeError(f"Could not secure database lock file permissions ({type(exc).__name__}).") from None
        if lock.seek(0, 2) == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            contention_errnos = (
                {errno.EACCES, errno.EDEADLK}
                if os.name == "nt"
                else {errno.EAGAIN, errno.EWOULDBLOCK}
            )
            if exc.errno in contention_errnos:
                raise RuntimeError("Another IDM process owns this database; stop it before continuing.") from None
            raise RuntimeError(f"Could not lock database ownership file ({type(exc).__name__}).") from None
        yield
    finally:
        lock.close()  # Closing releases the OS lock, including after a failed operation.


def credential_path(db_path: Path) -> Path:
    return db_path.with_suffix(".credentials.json")


_FILE_READ_ATTRIBUTES = 0x00000080
_READ_CONTROL = 0x00020000
_WRITE_DAC = 0x00040000
_WRITE_OWNER = 0x00080000
_FILE_ALL_ACCESS = 0x001F01FF
_FILE_SHARE_ALL = 0x00000007
_OPEN_EXISTING = 3
_FILE_ATTRIBUTE_DIRECTORY = 0x00000010
_FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1
_ACL_REVISION = 2
_OBJECT_INHERIT_ACE = 0x01
_CONTAINER_INHERIT_ACE = 0x02
_SE_FILE_OBJECT = 1
_OWNER_SECURITY_INFORMATION = 0x00000001
_DACL_SECURITY_INFORMATION = 0x00000004
_PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
_ERROR_SUCCESS = 0
_ERROR_INSUFFICIENT_BUFFER = 122
_SYSTEM_SID = "S-1-5-18"
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


@dataclass(frozen=True)
class _Win32AclApi:
    kernel32: Any
    advapi32: Any
    system_sid_bytes: bytes


@lru_cache(maxsize=1)
def _win32_acl_api() -> _Win32AclApi:
    from ctypes import wintypes

    class _BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("dwFileAttributes", wintypes.DWORD),
            ("ftCreationTime", wintypes.FILETIME),
            ("ftLastAccessTime", wintypes.FILETIME),
            ("ftLastWriteTime", wintypes.FILETIME),
            ("dwVolumeSerialNumber", wintypes.DWORD),
            ("nFileSizeHigh", wintypes.DWORD),
            ("nFileSizeLow", wintypes.DWORD),
            ("nNumberOfLinks", wintypes.DWORD),
            ("nFileIndexHigh", wintypes.DWORD),
            ("nFileIndexLow", wintypes.DWORD),
        ]

    class _SID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("Sid", ctypes.c_void_p),
            ("Attributes", wintypes.DWORD),
        ]

    class _TOKEN_USER(ctypes.Structure):
        _fields_ = [
            ("User", _SID_AND_ATTRIBUTES),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.GetFileInformationByHandle.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_BY_HANDLE_FILE_INFORMATION),
    ]
    kernel32.GetFileInformationByHandle.restype = wintypes.BOOL

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.IsValidSid.argtypes = [ctypes.c_void_p]
    advapi32.IsValidSid.restype = wintypes.BOOL
    advapi32.GetLengthSid.argtypes = [ctypes.c_void_p]
    advapi32.GetLengthSid.restype = wintypes.DWORD
    advapi32.ConvertStringSidToSidW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.ConvertStringSidToSidW.restype = wintypes.BOOL
    advapi32.InitializeAcl.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
    advapi32.InitializeAcl.restype = wintypes.BOOL
    advapi32.AddAccessAllowedAceEx.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    advapi32.AddAccessAllowedAceEx.restype = wintypes.BOOL
    advapi32.SetSecurityInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    advapi32.SetSecurityInfo.restype = wintypes.DWORD

    # Stash helper struct types directly on the API object so callers stay aligned.
    system_sid_ptr = ctypes.c_void_p()
    if not advapi32.ConvertStringSidToSidW(_SYSTEM_SID, ctypes.byref(system_sid_ptr)):
        err = ctypes.get_last_error()
        raise RuntimeError(f"Could not resolve SYSTEM SID (Win32 error {err}).")
    try:
        if not system_sid_ptr.value or not advapi32.IsValidSid(system_sid_ptr):
            raise RuntimeError("Resolved SYSTEM SID is invalid.")
        sid_len = advapi32.GetLengthSid(system_sid_ptr)
        system_sid_bytes = ctypes.string_at(system_sid_ptr, sid_len)
    finally:
        kernel32.LocalFree(system_sid_ptr)

    _win32_acl_api._file_info_type = _BY_HANDLE_FILE_INFORMATION  # type: ignore[attr-defined]
    _win32_acl_api._token_user_type = _TOKEN_USER  # type: ignore[attr-defined]
    return _Win32AclApi(kernel32=kernel32, advapi32=advapi32, system_sid_bytes=system_sid_bytes)


def _current_user_sid_bytes(api: _Win32AclApi, kind: str) -> bytes:
    from ctypes import wintypes

    token = wintypes.HANDLE()
    if not api.advapi32.OpenProcessToken(api.kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
        err = ctypes.get_last_error()
        raise RuntimeError(
            f"Could not secure private {kind} permissions; use a private NTFS data directory. (Win32 error {err})"
        )
    try:
        needed = wintypes.DWORD(0)
        ok = api.advapi32.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(needed))
        err = ctypes.get_last_error()
        if ok or err != _ERROR_INSUFFICIENT_BUFFER or needed.value == 0:
            raise RuntimeError(
                f"Could not secure private {kind} permissions; use a private NTFS data directory. (Win32 error {err})"
            )
        token_buf = ctypes.create_string_buffer(needed.value)
        if not api.advapi32.GetTokenInformation(
            token, _TOKEN_USER, token_buf, needed.value, ctypes.byref(needed)
        ):
            err = ctypes.get_last_error()
            raise RuntimeError(
                f"Could not secure private {kind} permissions; use a private NTFS data directory. (Win32 error {err})"
            )
        token_user = ctypes.cast(token_buf, ctypes.POINTER(_win32_acl_api._token_user_type)).contents  # type: ignore[attr-defined]
        sid_ptr = token_user.User.Sid
        if not sid_ptr or not api.advapi32.IsValidSid(sid_ptr):
            raise RuntimeError(f"Could not secure private {kind} permissions; invalid user SID.")
        sid_len = api.advapi32.GetLengthSid(sid_ptr)
        return ctypes.string_at(sid_ptr, sid_len)
    finally:
        api.kernel32.CloseHandle(token)


def _build_private_win32_dacl(
    api: _Win32AclApi,
    *,
    is_dir: bool,
    kind: str,
) -> tuple[ctypes.Array[ctypes.c_char], ctypes.Array[ctypes.c_char], list[ctypes.Array[ctypes.c_char]]]:
    owner_sid_bytes = _current_user_sid_bytes(api, kind)
    owner_buf = ctypes.create_string_buffer(owner_sid_bytes)
    if owner_sid_bytes == api.system_sid_bytes:
        sid_bufs = [owner_buf]
    else:
        sid_bufs = [ctypes.create_string_buffer(api.system_sid_bytes), owner_buf]

    # Exact ACL size: sizeof(ACL)=8 + per ACE (sizeof(ACE_HEADER)+sizeof(ACCESS_MASK)=8 + len(SID)).
    acl_size = 8 + sum(8 + len(buf.raw) for buf in sid_bufs)
    acl_size = (acl_size + 3) & ~3
    acl_buf = ctypes.create_string_buffer(acl_size)
    if not api.advapi32.InitializeAcl(acl_buf, acl_size, _ACL_REVISION):
        err = ctypes.get_last_error()
        raise RuntimeError(
            f"Could not secure private {kind} permissions; use a private NTFS data directory. (Win32 error {err})"
        )
    ace_flags = (_OBJECT_INHERIT_ACE | _CONTAINER_INHERIT_ACE) if is_dir else 0
    for sid_buf in sid_bufs:
        if not api.advapi32.AddAccessAllowedAceEx(
            acl_buf, _ACL_REVISION, ace_flags, _FILE_ALL_ACCESS, sid_buf
        ):
            err = ctypes.get_last_error()
            raise RuntimeError(
                f"Could not secure private {kind} permissions; use a private NTFS data directory. (Win32 error {err})"
            )
    return owner_buf, acl_buf, sid_bufs


def _apply_win32_private_acl(
    api: _Win32AclApi,
    path: Path,
    owner_buf: ctypes.Array[ctypes.c_char],
    acl_buf: ctypes.Array[ctypes.c_char],
    *,
    is_dir: bool,
    kind: str,
) -> None:
    # Open the target entry itself (never following symlinks/junctions) and
    # mutate its owner + protected DACL directly on the handle to prevent TOCTOU.
    desired_access = _FILE_READ_ATTRIBUTES | _READ_CONTROL | _WRITE_DAC | _WRITE_OWNER
    flags = _FILE_FLAG_OPEN_REPARSE_POINT | _FILE_FLAG_BACKUP_SEMANTICS
    handle = api.kernel32.CreateFileW(
        str(path),
        desired_access,
        _FILE_SHARE_ALL,
        None,
        _OPEN_EXISTING,
        flags,
        None,
    )
    if handle is None or handle == _INVALID_HANDLE_VALUE:
        err = ctypes.get_last_error()
        raise RuntimeError(
            f"Could not secure private {kind} permissions; use a private NTFS data directory. (Win32 error {err})"
        )
    try:
        info = _win32_acl_api._file_info_type()  # type: ignore[attr-defined]
        if not api.kernel32.GetFileInformationByHandle(handle, ctypes.byref(info)):
            err = ctypes.get_last_error()
            raise RuntimeError(
                f"Could not secure private {kind} permissions; use a private NTFS data directory. (Win32 error {err})"
            )
        attrs = info.dwFileAttributes
        if attrs & _FILE_ATTRIBUTE_REPARSE_POINT:
            raise RuntimeError(
                f"Could not secure private {kind} permissions; symlinks and reparse points are not allowed."
            )
        actual_is_dir = bool(attrs & _FILE_ATTRIBUTE_DIRECTORY)
        if is_dir and not actual_is_dir:
            raise RuntimeError("Could not secure private directory permissions; expected a directory.")
        if not is_dir and actual_is_dir:
            raise RuntimeError("Could not secure private file permissions; expected a regular file.")
        rc = api.advapi32.SetSecurityInfo(
            handle,
            _SE_FILE_OBJECT,
            _OWNER_SECURITY_INFORMATION | _DACL_SECURITY_INFORMATION | _PROTECTED_DACL_SECURITY_INFORMATION,
            owner_buf,
            None,
            acl_buf,
            None,
        )
        if rc != _ERROR_SUCCESS:
            raise RuntimeError(
                f"Could not secure private {kind} permissions; use a private NTFS data directory. (Win32 error {rc})"
            )
    finally:
        api.kernel32.CloseHandle(handle)


def _apply_posix_private_mode(path: Path, *, is_dir: bool, kind: str) -> None:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise RuntimeError(
                f"Could not secure private {kind} permissions; symlinks are not allowed."
            ) from None
        raise RuntimeError(
            f"Could not secure private {kind} permissions ({type(exc).__name__})."
        ) from None
    try:
        st = os.fstat(fd)
        if is_dir:
            if not stat.S_ISDIR(st.st_mode):
                raise RuntimeError("Could not secure private directory permissions; expected a directory.")
            target_mode = 0o700
        else:
            if not stat.S_ISREG(st.st_mode):
                raise RuntimeError("Could not secure private file permissions; expected a regular file.")
            target_mode = 0o600
        os.fchmod(fd, target_mode)
    except RuntimeError:
        raise
    except OSError as exc:
        raise RuntimeError(
            f"Could not secure private {kind} permissions ({type(exc).__name__})."
        ) from None
    finally:
        os.close(fd)


def protect_private_files(paths: list[Path] | tuple[Path, ...]) -> None:
    # Use lexists so dangling symlinks are detected and rejected rather than skipped.
    existing = [p for p in paths if os.path.lexists(p)]
    if not existing:
        return
    if os.name != "nt":
        for target in existing:
            _apply_posix_private_mode(target, is_dir=False, kind="file")
        return
    api = _win32_acl_api()
    # Keep SID/ACL buffers alive for the full batch.
    owner_buf, acl_buf, _sid_bufs = _build_private_win32_dacl(api, is_dir=False, kind="file")
    for target in existing:
        _apply_win32_private_acl(api, target, owner_buf, acl_buf, is_dir=False, kind="file")


def protect_credential_file(path: Path) -> None:
    protect_private_files([path])


def protect_private_directory(path: Path) -> None:
    if os.name != "nt":
        _apply_posix_private_mode(path, is_dir=True, kind="directory")
        return
    api = _win32_acl_api()
    owner_buf, acl_buf, _sid_bufs = _build_private_win32_dacl(api, is_dir=True, kind="directory")
    _apply_win32_private_acl(api, path, owner_buf, acl_buf, is_dir=True, kind="directory")


def write_new_credentials(path: Path, *, replace: bool = False) -> None:
    payload = {"version": 1, "admin_token": secrets.token_urlsafe(32), "collector_token": secrets.token_urlsafe(32)}
    temporary = path.with_name(f"{path.name}.{secrets.token_hex(6)}.new")
    created = False
    # The caller holds process_ownership. A leftover temporary file is never treated as valid credentials.
    try:
        fd = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        created = True
        try:
            stream = os.fdopen(fd, "w", encoding="utf-8")
        except BaseException:
            os.close(fd)
            raise
        with stream:
            protect_credential_file(temporary)
            json.dump(payload, stream)
            stream.flush()
            os.fsync(stream.fileno())
        if os.path.lexists(path) and not replace:
            raise RuntimeError("Credential file already exists.")
        os.replace(temporary, path)
        fsync_directory(path.parent)
    finally:
        if created:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as exc:
                logging.getLogger("uvicorn.error").warning(
                    "Failed to remove temporary credential file (%s)",
                    type(exc).__name__,
                )


def valid_loopback_netloc(value: str) -> bool:
    if not isinstance(value, str) or not value or "@" in value or value.endswith(":"):
        return False
    try:
        parsed = urlsplit("http://" + value)
        return (parsed.hostname in {"localhost", "127.0.0.1", "::1"}
                and parsed.username is None and parsed.password is None and not parsed.path
                and not parsed.query and not parsed.fragment
                and (parsed.port is None or 1 <= parsed.port <= 65535)
                and value.lower() == parsed.netloc.lower())
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class LocalSecurity:
    admin_token: str = field(repr=False)
    collector_token: str = field(repr=False)
    origins: tuple[str, ...]

    @classmethod
    def load(cls, db_path: Path):
        origins = tuple(value.strip() for value in os.getenv("IDM_FRONTEND_ORIGINS", DEFAULT_ORIGINS).split(",") if value.strip())
        if not origins or any(not value.startswith(("http://", "https://"))
                              or not valid_loopback_netloc(value.split("://", 1)[1]) for value in origins):
            raise RuntimeError("IDM_FRONTEND_ORIGINS must contain exact loopback origins without paths.")
        admin, collector = os.getenv("IDM_ADMIN_TOKEN"), os.getenv("IDM_COLLECTOR_TOKEN")
        if admin is None and collector is None:
            path = credential_path(db_path)
            if not os.path.lexists(path):
                write_new_credentials(path)
            try:
                protect_credential_file(path)
                fd = open_private_file_nofollow(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
                try:
                    stream = os.fdopen(fd, "rb")
                except BaseException:
                    os.close(fd)
                    raise
                with stream:
                    if os.fstat(stream.fileno()).st_size > 4096:
                        raise ValueError()
                    raw = stream.read(4097)
                if len(raw) > 4096:
                    raise ValueError()
                payload = json.loads(raw.decode("utf-8"))
                if (not isinstance(payload, dict)
                        or type(payload.get("version")) is not int
                        or payload.get("version") != 1):
                    raise ValueError()
                admin, collector = payload["admin_token"], payload["collector_token"]
            except RuntimeError:
                raise
            except (OSError, ValueError, KeyError, AttributeError):
                raise RuntimeError("Invalid local credential file; repair or rotate it while the service is stopped.") from None
            logging.getLogger("uvicorn.error").info("Local access keys: %s (keep this file private)", path)
        if not all(isinstance(value, str) and TOKEN_PATTERN.fullmatch(value) for value in (admin, collector)) or admin == collector:
            raise RuntimeError("Two distinct, valid local access keys are required; authentication cannot be disabled.")
        return cls(admin, collector, origins)

    def role(self, authorization: str) -> str | None:
        if not authorization.startswith("Bearer "):
            return None
        token = authorization[7:]
        if not TOKEN_PATTERN.fullmatch(token):
            return None
        if secrets.compare_digest(token, self.admin_token):
            return "admin"
        if secrets.compare_digest(token, self.collector_token):
            return "collector"
        return None


class LocalAccessMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        security = scope["app"].state.security
        # Capture this lifespan before any await; an old request must never
        # attach its worker to a later lifespan's owner after body/lock waits.
        work_owner = scope["app"].state.work_owner
        headers = {}
        for key, value in scope["headers"]:
            key = key.lower()
            if key in headers and key in {b"host", b"origin", b"authorization", b"content-length"}:
                return await JSONResponse({"detail": "Duplicate request header"}, status_code=400)(scope, receive, send)
            headers[key] = value.decode("latin-1")
        try:
            local_peer = ipaddress.ip_address(scope.get("client", [""])[0]).is_loopback
        except (ValueError, TypeError, IndexError):
            local_peer = False
        if not local_peer or not valid_loopback_netloc(headers.get(b"host", "")):
            return await JSONResponse({"detail": "Local requests only"}, status_code=403)(scope, receive, send)
        origin = headers.get(b"origin")
        if origin is not None and origin not in security.origins and not re.fullmatch(EXTENSION_ORIGIN, origin):
            return await JSONResponse({"detail": "Origin not allowed"}, status_code=403)(scope, receive, send)

        async def authorized(scope, receive, send):
            async def protected_send(message):
                if message["type"] == "http.response.start":
                    existing_headers = list(message["headers"])
                    present = {key.lower() for key, _ in existing_headers}
                    if b"cache-control" not in present:
                        existing_headers.append((b"cache-control", b"no-store"))
                    if b"x-content-type-options" not in present:
                        existing_headers.append((b"x-content-type-options", b"nosniff"))
                    message["headers"] = existing_headers
                await send(message)

            if scope["path"] == "/health" and scope["method"] == "GET":
                return await self.app(scope, receive, protected_send)
            if is_public_ui_asset_request(scope["path"], scope["method"]):
                return await self.app(scope, receive, protected_send)
            if (scope["path"], scope["method"]) in {("/pair/request", "POST"), ("/pair/claim", "POST")}:
                if origin is None or (origin not in security.origins and not re.fullmatch(EXTENSION_ORIGIN, origin)):
                    return await JSONResponse({"detail": "Origin required for pairing"}, status_code=403)(scope, receive, protected_send)
                role = "pairing_handshake"
            elif scope["path"] == "/desktop/exchange" and scope["method"] == "POST":
                if not desktop_mode_enabled():
                    return await JSONResponse({"detail": "Not Found"}, status_code=404)(scope, receive, protected_send)
                if origin is None or origin not in security.origins:
                    return await JSONResponse({"detail": "Desktop origin required"}, status_code=403)(scope, receive, protected_send)
                role = "desktop_bootstrap"
            else:
                role = security.role(headers.get(b"authorization", ""))
                if role is None:
                    return await JSONResponse({"detail": "Local access key required"}, status_code=401,
                                              headers={"WWW-Authenticate": "Bearer"})(scope, receive, protected_send)
                if role == "collector" and (scope["path"], scope["method"]) not in COLLECTOR_ROUTES:
                    return await JSONResponse({"detail": "Admin access required"}, status_code=403)(scope, receive, protected_send)
            scope["idm_role"] = role
            if work_owner.closing:
                return await JSONResponse({"detail": "Service is shutting down; retry later"}, status_code=503,
                                          headers={"Retry-After": "5"})(scope, receive, protected_send)
            slots = (
                scope["app"].state.pairing_slots
                if role == "pairing_handshake"
                else scope["app"].state.request_slots
            )
            try:
                await asyncio.wait_for(slots.acquire(), timeout=0.1)
            except TimeoutError:
                return await JSONResponse({"detail": "Request capacity reached; retry later"}, status_code=503,
                                          headers={"Retry-After": "5"})(scope, receive, protected_send)
            export_slot = None
            try:
                if scope["method"] == "GET" and scope["path"] in EXPORT_PATHS:
                    export_slot = scope["app"].state.export_slots
                    # Do not queue exports behind slow consumers or consume
                    # every general request slot waiting for an export slot.
                    if export_slot.locked():
                        export_slot = None
                        return await JSONResponse({"detail": "Export capacity reached; retry later"}, status_code=503,
                                                  headers={"Retry-After": "5"})(scope, receive, protected_send)
                    await export_slot.acquire()
                return await bounded(scope, receive, protected_send)
            finally:
                if export_slot is not None:
                    export_slot.release()
                slots.release()

        async def bounded(scope, receive, protected_send):
            limit = BODY_LIMITS.get(scope["path"], 64 * 1024)
            length = headers.get(b"content-length")
            if length is not None and (not length.isascii() or not length.isdecimal()):
                return await JSONResponse({"detail": "Invalid content length"}, status_code=400)(scope, receive, protected_send)
            if length is not None and (len(length) > 10 or int(length) > limit):
                return await JSONResponse({"detail": "Request body too large"}, status_code=413)(scope, receive, protected_send)
            body = bytearray()
            deadline = asyncio.get_running_loop().time() + 10
            try:
                while True:
                    message = await asyncio.wait_for(receive(), timeout=max(0, deadline - asyncio.get_running_loop().time()))
                    if message["type"] == "http.disconnect":
                        return
                    body.extend(message.get("body", b""))
                    if len(body) > limit:
                        return await JSONResponse({"detail": "Request body too large"}, status_code=413)(scope, receive, protected_send)
                    if not message.get("more_body", False):
                        break
            except TimeoutError:
                return await JSONResponse({"detail": "Request body timed out"}, status_code=408)(scope, receive, protected_send)
            sent = False

            async def buffered_receive():
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await receive()

            # Both analysis routes check transactional versions before and
            # after inference. Keep them single-flight without blocking collection
            # and recovery for the duration of optional model loading/inference.
            # Embedding reindex also runs chunked outside write transactions.
            # Other data operations retain their shared ordering boundary.
            state = scope["app"].state
            if scope["path"] in {"/dashboard/visualization", "/analyze/run_full", "/embeddings/reindex"}:
                gates = [state.analysis_lock]
            elif (scope.get("idm_role") == "pairing_handshake"
                  or (scope["path"], scope["method"]) in _OPERATION_LOCK_EXEMPT_ROUTES
                  or scope["path"] == "/nutrition/analyze_batch"
                  or scope["path"] == "/nutrition/ollama/test"
                  or _NUTRITION_ANALYZE_ITEM_RE.fullmatch(scope["path"])):
                # Pairing uses its own in-memory lock; read-only/probe and nutrition
                # config/inference routes rely on their own sidecar/config locks or
                # state.nutrition_lock so slow outbound probes/LLM calls never block
                # collection, reads, health, or deletes.
                gates = []
            else:
                gates = [state.operation_lock]
            acquired = []
            response_started = False

            async def operation_send(message):
                nonlocal response_started
                if message["type"] == "http.response.start":
                    response_started = True
                    if (scope["method"] == "GET" and scope["path"] in EXPORT_PATHS
                            and scope.get("idm_export_ready") is True and message["status"] == 200):
                        # The complete bounded artifact owns no DB connection.
                        # Slow downloads retain only their export/request slots.
                        for gate in reversed(acquired):
                            gate.release()
                        acquired.clear()
                await protected_send(message)

            try:
                try:
                    for gate in gates:
                        await asyncio.wait_for(gate.acquire(), timeout=2)
                        acquired.append(gate)
                except TimeoutError:
                    return await JSONResponse({"detail": "Service busy; retry later"}, status_code=503,
                                              headers={"Retry-After": "5"})(scope, receive, protected_send)
                try:
                    if work_owner.closing:
                        raise WorkOwnerClosed()
                    with work_owner.bind():
                        await self.app(scope, buffered_receive, operation_send)
                except WorkOwnerClosed:
                    if response_started:
                        raise
                    await JSONResponse({"detail": "Service is shutting down; retry later"}, status_code=503,
                                       headers={"Retry-After": "5"})(scope, buffered_receive, protected_send)
                except Exception as error:
                    if response_started:
                        raise
                    # Keep failures inside the CORS/no-store boundary without reflecting private data.
                    logging.getLogger("uvicorn.error").error("Local data operation failed (%s)", type(error).__name__)
                    await JSONResponse({"detail": "Local data operation failed"}, status_code=500)(scope, buffered_receive, protected_send)
            finally:
                for gate in reversed(acquired):
                    gate.release()

        cors = CORSMiddleware(authorized, allow_origins=list(security.origins), allow_origin_regex=EXTENSION_ORIGIN,
                              allow_methods=["GET", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type", "X-IDM-Confirm"],
                              expose_headers=["Content-Disposition"], allow_credentials=False, max_age=600)
        await cors(scope, receive, send)
