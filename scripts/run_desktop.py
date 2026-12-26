"""Product-grade single-process Windows Desktop Launcher & System Tray Supervisor.

Capabilities:
1. Single-process unified FastAPI + compiled Vue frontend hosting on loopback.
2. Zero-copy-paste auto-unlock via a single-use 256-bit ephemeral bootstrap nonce
   delivered to a native Edge/Chrome ``--app=...`` desktop window (never exposing
   capability keys in URLs, browser storage, or logs).
3. Pure-stdlib 64-bit Win32 system tray icon (``Shell_NotifyIconW``) with right-click
   menu ("打开信息饮食控制台", "打开本地数据目录", "安全退出服务") and native ``MessageBoxW``
   1-click confirmation prompts when the Chrome extension requests PKCE pairing.
"""
from __future__ import annotations

import argparse
import copy
import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

_DEVNULL_STREAMS: list[object] = []
_LOOPBACK_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _ensure_stdio_streams() -> None:
    """Prevent pythonw.exe (where sys.stdout/sys.stderr are None) from crashing logging."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name, None) is None:
            stream = open(os.devnull, "w", encoding="utf-8")
            _DEVNULL_STREAMS.append(stream)
            setattr(sys, name, stream)


def _enable_windows_high_dpi() -> None:
    """Enable Per-Monitor V2 High-DPI awareness so Win32 tray menus & dialogs stay crisp on 2K/4K screens."""
    if os.name != "nt":
        return
    try:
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


def _bind_loopback_socket(preferred: int = 8000) -> tuple[socket.socket, int]:
    """Bind a loopback listening socket atomically to eliminate port-probe TOCTOU."""
    if preferred > 0:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            s.bind(("127.0.0.1", preferred))
            s.listen(128)
            return s, preferred
        except OSError:
            s.close()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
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
        raise RuntimeError("frontend/dist is missing and npm was not found on PATH; run 'npm --prefix frontend run build' first.")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    if not (PROJECT_ROOT / "frontend" / "node_modules").is_dir():
        subprocess.check_call(
            [npm_cmd, "--prefix", str(PROJECT_ROOT / "frontend"), "ci"],
            creationflags=flags,
        )
    subprocess.check_call(
        [npm_cmd, "--prefix", str(PROJECT_ROOT / "frontend"), "run", "build"],
        creationflags=flags,
    )
    return dist_dir


def _find_app_mode_browser() -> str | None:
    if os.name != "nt":
        return None
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    return shutil.which("msedge") or shutil.which("chrome")


def open_desktop_console(port: int) -> None:
    from src.hyh.pairing import GLOBAL_PAIRING

    origin = f"http://127.0.0.1:{port}"
    nonce = GLOBAL_PAIRING.issue_desktop_bootstrap(origin, ttl_seconds=45.0)
    launch_url = f"{origin}/#idm-bootstrap={nonce}"
    browser_exe = _find_app_mode_browser()
    if browser_exe:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        subprocess.Popen(
            [browser_exe, f"--app={launch_url}", "--window-size=1360,900"],
            creationflags=flags,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        webbrowser.open(launch_url)


def open_data_directory() -> None:
    from src.hyh import db
    from src.hyh.security import protect_private_directory

    folder = db.DB_PATH.parent
    created = not folder.exists()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if created:
        protect_private_directory(folder)
    if os.name == "nt":
        os.startfile(str(folder))  # type: ignore[attr-defined]
    else:
        webbrowser.open(folder.as_uri())


def open_extension_directory() -> None:
    ext_dir = PROJECT_ROOT / "chrome-extension"
    if not ext_dir.is_dir():
        return
    if os.name == "nt":
        os.startfile(str(ext_dir))  # type: ignore[attr-defined]
    else:
        webbrowser.open(ext_dir.as_uri())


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
    import uvicorn
    import uvicorn.config

    _ensure_stdio_streams()
    os.environ["IDM_SERVE_FRONTEND"] = "1"
    os.environ["IDM_DESKTOP_MODE"] = "1"
    default_origins = (
        "http://127.0.0.1:5173,http://localhost:5173,"
        "http://127.0.0.1:4173,http://localhost:4173"
    )
    existing = os.environ.get("IDM_FRONTEND_ORIGINS", default_origins)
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

    deadline = time.monotonic() + 15.0
    health_url = f"http://127.0.0.1:{port}/health"
    while time.monotonic() < deadline:
        if not thread.is_alive():
            if listen_socket is not None:
                try:
                    listen_socket.close()
                except OSError:
                    pass
            raise RuntimeError("Embedded IDM backend exited during startup (check if another instance holds the DB lock).")
        try:
            with _LOOPBACK_OPENER.open(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    return server, thread
        except Exception:
            time.sleep(0.1)
    server.should_exit = True
    thread.join(timeout=2.0)
    if listen_socket is not None:
        try:
            listen_socket.close()
        except OSError:
            pass
    raise RuntimeError("Timed out waiting for embedded IDM server startup.")


def _run_headless_self_check(port: int) -> int:
    """Deterministic non-GUI verification of unified UI + bootstrap + PKCE pairing."""
    import json
    import secrets

    _ensure_stdio_streams()
    _enable_windows_high_dpi()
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
        os.environ["IDM_DB_PATH"] = str(Path(temp_dir) / "desktop-check.sqlite3")
        from src.hyh import db

        db.DB_PATH = Path(os.environ["IDM_DB_PATH"])
        listen_sock, actual_port = _bind_loopback_socket(port)
        server, thread = _start_embedded_server(actual_port, listen_socket=listen_sock)
        origin = f"http://127.0.0.1:{actual_port}"
        try:
            from src.hyh.pairing import GLOBAL_PAIRING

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
            server.should_exit = True
            thread.join(timeout=8.0)


def _run_windows_tray_loop(port: int, server) -> None:
    """64-bit Win32 system tray icon + native MessageBoxW extension pairing prompt."""
    from src.hyh.pairing import GLOBAL_PAIRING

    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32

    WM_NULL = 0x0000
    WM_DESTROY = 0x0002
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
    MB_YESNO = 0x00000004
    MB_ICONQUESTION = 0x00000020
    MB_DEFBUTTON2 = 0x00000100
    MB_TOPMOST = 0x00040000
    IDYES = 6

    CMD_OPEN_UI = 1001
    CMD_OPEN_DATA = 1002
    CMD_QUIT = 1003
    CMD_OPEN_EXT = 1004
    CMD_SHORTCUT = 1005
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
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM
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
    user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    user32.MessageBoxW.restype = ctypes.c_int
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL

    prompt_busy = False
    prompt_lock = threading.Lock()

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
                msg = (
                    f"检测到浏览器扩展请求连接本机服务：\n\n"
                    f"客户端名称：{candidate['client_name']}\n"
                    f"扩展来源（请核对）：{candidate['origin']}\n"
                    f"安全校验码：{candidate['verification_code']}\n\n"
                    f"是否允许配对？（默认“否”；仅授予只写页面采集 collector 权限，无法读取或删除数据）"
                )
                ans = user32.MessageBoxW(
                    None,
                    msg,
                    "Information Diet Manager · 扩展一键配对授权",
                    MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2 | MB_TOPMOST,
                )
                if ans != 0:
                    GLOBAL_PAIRING.resolve(candidate["request_id"], approve=(ans == IDYES))
            finally:
                with prompt_lock:
                    prompt_busy = False

        try:
            threading.Thread(target=_ask, daemon=True).start()
        except Exception:
            with prompt_lock:
                prompt_busy = False
            raise

    def show_tray_menu(hwnd: int) -> None:
        from src.hyh import db
        from src.hyh.cognitive_metabolism import get_active_diet_mode, set_active_diet_mode

        try:
            active_mode = get_active_diet_mode(db.DB_PATH).get("mode", "balanced")
        except Exception as exc:
            print(f"[IDM tray] Failed to read active diet mode: {exc}", file=sys.stderr)
            active_mode = "balanced"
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
                create_windows_desktop_shortcut()
            elif cmd == CMD_QUIT:
                user32.DestroyWindow(hwnd)
        except Exception as exc:
            print(f"[IDM tray] Menu action {cmd} failed: {exc}", file=sys.stderr)

    window_destroyed = False

    @WNDPROC
    def wnd_proc(hwnd, msg, wparam, lparam):
        nonlocal window_destroyed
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
            check_native_pairing_prompt()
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
    class_name = f"IDMTrayHost_{os.getpid()}"
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = wnd_proc
    wc.hInstance = hinst
    wc.lpszClassName = class_name
    if not user32.RegisterClassExW(ctypes.byref(wc)):
        raise RuntimeError("Failed to register Win32 window class for system tray host.")

    hwnd = user32.CreateWindowExW(0, class_name, "IDM Desktop Host", 0, 0, 0, 0, 0, None, None, hinst, None)
    if not hwnd:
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
    if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
        if loaded_custom_icon:
            user32.DestroyIcon(loaded_custom_icon)
        user32.DestroyWindow(hwnd)
        raise RuntimeError("Failed to add Information Diet Manager icon to Windows notification area.")
    timer_id = user32.SetTimer(hwnd, TIMER_PAIRING, 1200, None)
    if not timer_id:
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        if loaded_custom_icon:
            user32.DestroyIcon(loaded_custom_icon)
        user32.DestroyWindow(hwnd)
        raise RuntimeError("Failed to start Win32 pairing prompt timer.")

    try:
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    finally:
        user32.KillTimer(hwnd, TIMER_PAIRING)
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        if not window_destroyed and hwnd:
            user32.DestroyWindow(hwnd)
        if loaded_custom_icon:
            user32.DestroyIcon(loaded_custom_icon)


def main() -> int:
    _ensure_stdio_streams()
    parser = argparse.ArgumentParser(description="Launch Information Diet Manager Desktop App & System Tray")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-open", action="store_true", help="Start tray service without opening initial window")
    parser.add_argument("--demo", action="store_true", help="Launch in an isolated temporary demo sandbox without touching personal data")
    parser.add_argument("--headless-check", action="store_true", help="Run automated unified desktop self-verification and exit")
    args = parser.parse_args()

    if not (1 <= args.port <= 65535):
        parser.error("--port must be between 1 and 65535.")

    if args.headless_check:
        return _run_headless_self_check(0 if args.port == 8000 else args.port)

    if args.demo:
        os.environ["IDM_DEMO_MODE"] = "1"
        from scripts.seed_demo_showcase import default_demo_db_path, seed_isolated_demo_database
        from src.hyh import db

        demo_db = default_demo_db_path()
        os.environ["IDM_DB_PATH"] = str(demo_db)
        db.DB_PATH = demo_db
        seed_isolated_demo_database(demo_db, force_reset=True)
    else:
        os.environ["IDM_DEMO_MODE"] = "0"

    _enable_windows_high_dpi()
    _ensure_frontend_dist()
    preferred_port = 8010 if (args.demo and args.port == 8000) else args.port
    listen_sock, port = _bind_loopback_socket(preferred_port)
    server, thread = _start_embedded_server(port, listen_socket=listen_sock)
    try:
        if not args.no_open:
            open_desktop_console(port)
        if os.name == "nt":
            _run_windows_tray_loop(port, server)
        else:
            while thread.is_alive():
                time.sleep(0.5)
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        server.should_exit = True
        thread.join(timeout=8.0)


if __name__ == "__main__":
    raise SystemExit(main())
