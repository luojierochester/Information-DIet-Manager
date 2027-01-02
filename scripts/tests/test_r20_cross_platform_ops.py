"""Comprehensive cross-platform regression tests for Desktop Host, Launchers,
Packaging, ONNX Export, Dependency Locking, Paper Scripts, and CI Workflow.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time
import types
from unittest.mock import MagicMock, patch

import pytest

from scripts import build_portable_windows as bpw
from scripts import check_repository_hygiene as hygiene
from scripts import export_onnx_models as exporter
from scripts import lock_python_dependencies as lock_gen
from scripts import paper_annotation_tools as pat
from scripts import paper_ml_baseline_runner as pml
from scripts import run_backend
from scripts import run_desktop
from scripts import run_paper_experiments as rpe
from scripts import seed_demo_showcase as sds
from scripts import verify_python_dependencies as dep_verify

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _isolate_idm_env_and_db():
    """Guarantee tests never leak IDM_* environment variables or db.DB_PATH into sibling test modules."""
    from src.hyh import db

    saved_env = {k: v for k, v in os.environ.items() if k.startswith("IDM_")}
    saved_db_path = db.DB_PATH
    try:
        yield
    finally:
        for key in [k for k in os.environ if k.startswith("IDM_")]:
            os.environ.pop(key, None)
        os.environ.update(saved_env)
        db.DB_PATH = saved_db_path


# ---------------------------------------------------------------------------
# 1. scripts/run_desktop.py cross-platform safety & lifecycle
# ---------------------------------------------------------------------------


def test_run_desktop_has_no_top_level_wintypes_import():
    tree = ast.parse((PROJECT_ROOT / "scripts" / "run_desktop.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            imported = [alias.name for alias in node.names]
            assert "wintypes" not in imported, "wintypes must be lazy-imported inside Windows-only helpers"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "ctypes.wintypes"


def test_bind_loopback_socket_sets_platform_appropriate_options(monkeypatch: pytest.MonkeyPatch):
    recorded: list[tuple[int, int, int]] = []
    real_socket = socket.socket

    class _SpySocket(real_socket):
        def setsockopt(self, level, optname, value, *args):  # type: ignore[override]
            recorded.append((level, optname, int(value)))
            return super().setsockopt(level, optname, value, *args)

    monkeypatch.setattr(run_desktop.socket, "socket", _SpySocket)

    # POSIX path: sets SO_REUSEADDR
    monkeypatch.setattr(run_desktop.os, "name", "posix")
    recorded.clear()
    sock, port = run_desktop._bind_loopback_socket(0)
    try:
        assert port > 0
        assert (socket.SOL_SOCKET, socket.SO_REUSEADDR, 1) in recorded
    finally:
        sock.close()

    # Windows path: sets SO_EXCLUSIVEADDRUSE when present on socket module
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        monkeypatch.setattr(run_desktop.os, "name", "nt")
        recorded.clear()
        sock2, port2 = run_desktop._bind_loopback_socket(0)
        try:
            assert port2 > 0
            assert (socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1) in recorded
        finally:
            sock2.close()


def test_start_embedded_server_closes_listen_socket_if_setup_fails_before_thread_start(
    monkeypatch: pytest.MonkeyPatch,
):
    for key in ("IDM_SERVE_FRONTEND", "IDM_DESKTOP_MODE", "IDM_FRONTEND_ORIGINS"):
        monkeypatch.delenv(key, raising=False)
    fake_sock = MagicMock(spec=socket.socket)

    class _BoomUvicorn:
        class config:
            LOGGING_CONFIG = {"formatters": {}}

        @staticmethod
        def Config(*_args, **_kwargs):
            raise RuntimeError("simulated config failure before thread.start")

    monkeypatch.setitem(sys.modules, "uvicorn", _BoomUvicorn)
    monkeypatch.setitem(sys.modules, "uvicorn.config", _BoomUvicorn.config)

    with pytest.raises(RuntimeError, match="simulated config failure"):
        run_desktop._start_embedded_server(18999, listen_socket=fake_sock)

    fake_sock.close.assert_called_once()


def test_find_app_mode_browser_supports_windows_macos_and_linux(tmp_path: Path):
    # macOS: detects ~/Applications/Brave Browser.app when /Applications has none
    fake_home = tmp_path / "mac_home"
    brave_bin = fake_home / "Applications" / "Brave Browser.app" / "Contents" / "MacOS" / "Brave Browser"
    brave_bin.parent.mkdir(parents=True)
    brave_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    # Patch Path.is_file only for /Applications so test doesn't depend on host /Applications
    real_is_file = Path.is_file

    def _no_sys_apps(self: Path) -> bool:
        if str(self).startswith("/Applications"):
            return False
        return real_is_file(self)

    with patch.object(Path, "is_file", _no_sys_apps):
        found_mac = run_desktop._find_app_mode_browser(
            os_name="posix",
            platform="darwin",
            env={},
            home=fake_home,
        )
    assert found_mac == str(brave_bin)

    # Linux: finds chromium-browser via which
    found_linux = run_desktop._find_app_mode_browser(
        os_name="posix",
        platform="linux",
        env={},
        which=lambda name: "/usr/bin/chromium-browser" if name == "chromium-browser" else None,
    )
    assert found_linux == "/usr/bin/chromium-browser"

    # Windows: detects Brave under LOCALAPPDATA
    fake_local = tmp_path / "LocalAppData"
    win_brave = fake_local / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"
    win_brave.parent.mkdir(parents=True)
    win_brave.write_bytes(b"MZ")
    found_win = run_desktop._find_app_mode_browser(
        os_name="nt",
        platform="win32",
        env={
            "ProgramFiles(x86)": str(tmp_path / "empty_pf86"),
            "ProgramFiles": str(tmp_path / "empty_pf"),
            "LOCALAPPDATA": str(fake_local),
        },
        which=lambda _name: None,
    )
    assert found_win == str(win_brave)


def test_headless_linux_never_invokes_webbrowser_or_leaks_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    from src.hyh import db

    real_has_gui_display = run_desktop._has_gui_display
    fake_db = tmp_path / "headless.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", fake_db)
    monkeypatch.setattr(run_desktop, "_has_gui_display", lambda **_kw: False)
    wb_mock = MagicMock()
    monkeypatch.setattr(run_desktop.webbrowser, "open", wb_mock)

    opened = run_desktop.open_desktop_console(8042)
    assert opened is False
    wb_mock.assert_not_called()

    out = capsys.readouterr().out
    assert "http://127.0.0.1:8042" in out
    assert "headless.credentials.json" in out
    assert "idm-bootstrap=" not in out

    # Headless display matrix checks (against the real implementation)
    assert real_has_gui_display(os_name="posix", platform="linux", env={}) is False
    assert real_has_gui_display(os_name="posix", platform="linux", env={"DISPLAY": ":0"}) is True
    assert real_has_gui_display(os_name="posix", platform="linux", env={"WAYLAND_DISPLAY": "wayland-0"}) is True
    assert real_has_gui_display(os_name="posix", platform="darwin", env={}) is True
    assert real_has_gui_display(os_name="posix", platform="darwin", env={"SSH_CONNECTION": "1 2 3 4"}) is False
    assert real_has_gui_display(os_name="nt", platform="win32", env={}) is True


def test_open_desktop_console_falls_back_to_webbrowser_on_browser_oserror(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(run_desktop, "_has_gui_display", lambda **_kw: True)
    monkeypatch.setattr(run_desktop, "_find_app_mode_browser", lambda **_kw: "/bad/chrome")
    monkeypatch.setattr(run_desktop.subprocess, "Popen", MagicMock(side_effect=OSError("exec format error")))
    wb_mock = MagicMock()
    monkeypatch.setattr(run_desktop.webbrowser, "open", wb_mock)

    assert run_desktop.open_desktop_console(8099) is True
    wb_mock.assert_called_once()
    launched_url = wb_mock.call_args.args[0]
    assert launched_url.startswith("http://127.0.0.1:8099/#idm-bootstrap=")


def test_open_folder_uses_open_on_macos_and_xdg_open_on_linux(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    popen_mock = MagicMock()
    monkeypatch.setattr(run_desktop.subprocess, "Popen", popen_mock)
    monkeypatch.setattr(run_desktop, "_has_gui_display", lambda **_kw: True)

    # macOS -> open
    monkeypatch.setattr(run_desktop.os, "name", "posix")
    monkeypatch.setattr(run_desktop.sys, "platform", "darwin")
    monkeypatch.setattr(run_desktop.shutil, "which", lambda cmd: "/usr/bin/open" if cmd == "open" else None)
    assert run_desktop._open_folder_in_file_manager(tmp_path) is True
    assert popen_mock.call_args.args[0] == ["/usr/bin/open", str(tmp_path)]

    # Linux -> xdg-open
    popen_mock.reset_mock()
    monkeypatch.setattr(run_desktop.sys, "platform", "linux")
    monkeypatch.setattr(run_desktop.shutil, "which", lambda cmd: "/usr/bin/xdg-open" if cmd == "xdg-open" else None)
    assert run_desktop._open_folder_in_file_manager(tmp_path) is True
    assert popen_mock.call_args.args[0] == ["/usr/bin/xdg-open", str(tmp_path)]

    # Linux headless -> never calls Popen or webbrowser
    popen_mock.reset_mock()
    monkeypatch.setattr(run_desktop, "_has_gui_display", lambda **_kw: False)
    assert run_desktop._open_folder_in_file_manager(tmp_path) is False
    popen_mock.assert_not_called()


def test_native_pairing_dialog_macos_argv_safety_and_reset_on_failure(monkeypatch: pytest.MonkeyPatch):
    from src.hyh.pairing import PairingCoordinator

    coord = PairingCoordinator()
    ticket = coord.create_pairing_request(
        origin="chrome-extension://" + ("a" * 32),
        client_name="Ext-Test (v1)",
        code_challenge=hashlib.sha256(b"v" * 48).hexdigest(),
    )
    cand = coord.next_unprompted_for_native_dialog()
    assert cand is not None
    # Simulate an adversarial client_name passed into prompt_native_pairing_dialog directly
    tricky_cand = {**cand, "client_name": 'Evil" & do shell script "id" & "'}

    monkeypatch.setattr(run_desktop.os, "name", "posix")
    monkeypatch.setattr(run_desktop.sys, "platform", "darwin")
    monkeypatch.setattr(run_desktop, "_has_gui_display", lambda **_kw: True)
    monkeypatch.setattr(run_desktop.shutil, "which", lambda cmd: "/usr/bin/osascript" if cmd == "osascript" else None)

    recorded_cmds: list[list[str]] = []

    def _fake_run(cmd, **kwargs):
        assert kwargs.get("shell") is not True
        recorded_cmds.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="Allow\n", stderr="")

    monkeypatch.setattr(run_desktop.subprocess, "run", _fake_run)
    assert run_desktop.prompt_native_pairing_dialog(tricky_cand) is True
    assert recorded_cmds[0][0] == "/usr/bin/osascript"
    assert recorded_cmds[0][1] == "-e"
    assert "on run argv" in recorded_cmds[0][2]
    assert tricky_cand["client_name"] not in recorded_cmds[0][2]  # ZERO interpolation into script!
    assert recorded_cmds[0][3] == "--"
    assert recorded_cmds[0][4] == tricky_cand["client_name"]
    assert recorded_cmds[0][5] == tricky_cand["origin"]
    assert recorded_cmds[0][6] == tricky_cand["verification_code"]

    # Deny / user cancel (-128) -> False
    monkeypatch.setattr(
        run_desktop.subprocess,
        "run",
        lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="execution error: User canceled. (-128)"),
    )
    assert run_desktop.prompt_native_pairing_dialog(cand) is False

    # Launch failure (nonzero without -128) -> None -> _dispatch calls reset_native_prompt!
    import src.hyh.pairing as pairing_mod

    monkeypatch.setattr(pairing_mod, "GLOBAL_PAIRING", coord)
    monkeypatch.setattr(
        run_desktop.subprocess,
        "run",
        lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="no window server"),
    )
    assert run_desktop._dispatch_native_pairing_prompt(cand) is None
    # Because reset_native_prompt was called, ticket is re-queued for prompting!
    requeued = coord.next_unprompted_for_native_dialog()
    assert requeued is not None and requeued["request_id"] == ticket["request_id"]


def test_native_pairing_dialog_linux_zenity_and_kdialog(monkeypatch: pytest.MonkeyPatch):
    cand = {
        "request_id": "req-1",
        "client_name": "IDM Ext",
        "origin": "chrome-extension://" + ("b" * 32),
        "verification_code": "123-456",
    }
    monkeypatch.setattr(run_desktop.os, "name", "posix")
    monkeypatch.setattr(run_desktop.sys, "platform", "linux")
    monkeypatch.setattr(run_desktop, "_has_gui_display", lambda **_kw: True)

    # Zenity approve (0), deny (1), timeout (TimeoutExpired -> None)
    monkeypatch.setattr(run_desktop.shutil, "which", lambda cmd: "/usr/bin/zenity" if cmd == "zenity" else None)
    monkeypatch.setattr(run_desktop.subprocess, "run", lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, "", ""))
    assert run_desktop.prompt_native_pairing_dialog(cand) is True

    monkeypatch.setattr(run_desktop.subprocess, "run", lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 1, "", ""))
    assert run_desktop.prompt_native_pairing_dialog(cand) is False

    monkeypatch.setattr(
        run_desktop.subprocess,
        "run",
        MagicMock(side_effect=subprocess.TimeoutExpired("zenity", 90.0)),
    )
    assert run_desktop.prompt_native_pairing_dialog(cand) is None

    # KDialog fallback
    monkeypatch.setattr(run_desktop.shutil, "which", lambda cmd: "/usr/bin/kdialog" if cmd == "kdialog" else None)
    seen_kdialog: list[list[str]] = []

    def _fake_kdialog(cmd, **kwargs):
        assert kwargs.get("shell") is not True
        seen_kdialog.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(run_desktop.subprocess, "run", _fake_kdialog)
    assert run_desktop.prompt_native_pairing_dialog(cand) is True
    assert seen_kdialog[0][0] == "/usr/bin/kdialog"
    assert seen_kdialog[0][1] == "--yesno"


def test_posix_service_loop_returns_1_on_backend_crash_and_0_on_signal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    class _FakeServer:
        should_exit = False

    # 1. Dead thread -> exit code 1 (not 0!)
    dead_thread = threading.Thread(target=lambda: None)
    dead_thread.start()
    dead_thread.join()

    monkeypatch.setattr(run_desktop, "_has_native_pairing_dialog_support", lambda: False)
    rc_crash = run_desktop._run_posix_service_loop(
        8010,
        _FakeServer(),
        dead_thread,
        demo_mode=True,
        data_dir=tmp_path,
        poll_interval=0.05,
    )
    assert rc_crash == 1
    captured = capsys.readouterr()
    assert "http://127.0.0.1:8010" in captured.out
    assert "Demo" in captured.out
    assert "exited unexpectedly" in captured.err

    # 2. Alive thread stopped by SIGINT handler -> exit code 0 & server.should_exit = True
    release = threading.Event()
    alive_thread = threading.Thread(target=release.wait, daemon=True)
    alive_thread.start()
    srv = _FakeServer()
    installed_handlers: dict[int, object] = {}

    def _fake_signal(sig, handler):
        installed_handlers[int(sig)] = handler
        return None

    def _trigger_later():
        time.sleep(0.08)
        handler = installed_handlers.get(int(run_desktop.signal.SIGINT))
        if callable(handler):
            handler(int(run_desktop.signal.SIGINT), None)

    monkeypatch.setattr(run_desktop.signal, "signal", _fake_signal)
    monkeypatch.setattr(run_desktop.signal, "getsignal", lambda _s: None)
    trigger = threading.Thread(target=_trigger_later, daemon=True)
    trigger.start()
    try:
        rc_ok = run_desktop._run_posix_service_loop(
            8000,
            srv,
            alive_thread,
            demo_mode=False,
            data_dir=tmp_path,
            poll_interval=0.05,
        )
        assert rc_ok == 0
        assert srv.should_exit is True
    finally:
        release.set()
        alive_thread.join(timeout=2.0)


def test_desktop_demo_cleans_up_ephemeral_dir_after_join_and_handles_invalid_shell_db_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from src.hyh import db

    monkeypatch.setattr(db, "DB_PATH", db.DB_PATH)
    for key in ("IDM_DEMO_MODE", "IDM_SERVE_FRONTEND", "IDM_DESKTOP_MODE", "IDM_FRONTEND_ORIGINS"):
        monkeypatch.delenv(key, raising=False)
    events: list[str] = []
    created_dirs: list[Path] = []
    real_mkdtemp = run_desktop.tempfile.mkdtemp

    def _track_mkdtemp(*args, **kwargs):
        d = real_mkdtemp(*args, **kwargs)
        created_dirs.append(Path(d))
        return d

    class _FakeServer:
        should_exit = False

    class _FakeThread:
        def is_alive(self) -> bool:
            return True

        def join(self, timeout=None) -> None:
            events.append("thread.join")
            # Ephemeral demo dir MUST still exist while thread.join runs (lock release order!)
            assert created_dirs and created_dirs[0].is_dir()

    synth_dist = tmp_path / "dist"
    synth_dist.mkdir()
    (synth_dist / "index.html").write_text("<html></html>", encoding="utf-8")

    monkeypatch.setenv("IDM_DB_PATH", "")  # Invalid shell IDM_DB_PATH must NOT crash --demo
    monkeypatch.setenv("IDM_FRONTEND_DIST", str(synth_dist))
    monkeypatch.setattr(run_desktop.tempfile, "mkdtemp", _track_mkdtemp)
    monkeypatch.setattr(run_desktop, "_start_embedded_server", lambda _port, **_kw: (_FakeServer(), _FakeThread()))
    monkeypatch.setattr(run_desktop, "_run_windows_tray_loop", lambda _p, _s, _t=None: 0)
    monkeypatch.setattr(run_desktop, "_run_posix_service_loop", lambda _p, _s, _t, **_kw: 0)

    rc = run_desktop.main(["--demo", "--no-open"])
    assert rc == 0
    assert events == ["thread.join"]
    assert len(created_dirs) == 1
    assert not created_dirs[0].exists(), "Ephemeral demo directory must be removed after server shutdown"


def test_desktop_windowless_error_shows_win32_error_box(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("IDM_DEMO_MODE", raising=False)
    shown: list[tuple[str, str]] = []
    monkeypatch.setattr(run_desktop, "_is_windowless_python", lambda: True)
    monkeypatch.setattr(run_desktop, "_ensure_frontend_dist", MagicMock(side_effect=RuntimeError("boom dist")))
    monkeypatch.setattr(run_desktop, "_show_windows_error_box", lambda title, msg: shown.append((title, msg)))

    rc = run_desktop.main(["--no-open"])
    assert rc == 1
    assert len(shown) == 1
    assert "boom dist" in shown[0][1]


# ---------------------------------------------------------------------------
# 2. seed_demo_showcase, run_backend, rotate_local_keys
# ---------------------------------------------------------------------------


def test_seed_demo_showcase_default_path_is_pure_stdlib_and_user_scoped():
    # Subprocess with invalid IDM_DB_PATH="" must import seed_demo_showcase cleanly without touching src.hyh.db
    env = {**os.environ, "IDM_DB_PATH": "", "PYTHONUTF8": "1"}
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from scripts.seed_demo_showcase import default_demo_db_path; "
            "assert 'src.hyh.db' not in sys.modules; print(default_demo_db_path())",
        ],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr
    out_path = Path(proc.stdout.strip())
    assert "InformationDietManager-Demo-" in out_path.parent.name
    assert out_path.name == "idm_demo_showcase.sqlite3"


def test_run_backend_demo_defaults_port_8010_and_cleans_ephemeral_dir(monkeypatch: pytest.MonkeyPatch):
    from src.hyh import db

    monkeypatch.setattr(db, "DB_PATH", db.DB_PATH)
    for key in ("IDM_DEMO_MODE", "IDM_SERVE_FRONTEND", "IDM_FRONTEND_ORIGINS"):
        monkeypatch.delenv(key, raising=False)
    captured_uvicorn: list[dict[str, object]] = []
    created_dirs: list[Path] = []
    real_mkdtemp = run_backend.tempfile.mkdtemp

    def _track_mkdtemp(*args, **kwargs):
        d = real_mkdtemp(*args, **kwargs)
        created_dirs.append(Path(d))
        return d

    fake_uvicorn = types.SimpleNamespace(
        run=lambda app_ref, **kwargs: captured_uvicorn.append({"app": app_ref, **kwargs})
    )
    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)
    monkeypatch.setenv("IDM_DB_PATH", "")
    monkeypatch.setattr(run_backend.tempfile, "mkdtemp", _track_mkdtemp)

    rc = run_backend.main(["--demo"])
    assert rc == 0
    assert captured_uvicorn[0]["port"] == 8010
    assert os.environ.get("IDM_DEMO_MODE") == "1"
    assert len(created_dirs) == 1
    assert not created_dirs[0].exists()

    # Non-demo explicitly resets IDM_DEMO_MODE="0" and defaults port to 8000
    captured_uvicorn.clear()
    rc2 = run_backend.main([])
    assert rc2 == 0
    assert captured_uvicorn[0]["port"] == 8000
    assert os.environ.get("IDM_DEMO_MODE") == "0"


def test_rotate_local_keys_handles_invalid_db_path_cleanly_without_traceback(tmp_path: Path):
    for bad_db in ("", str(tmp_path)):
        env = {**os.environ, "IDM_DB_PATH": bad_db, "PYTHONUTF8": "1"}
        env.pop("IDM_ADMIN_TOKEN", None)
        env.pop("IDM_COLLECTOR_TOKEN", None)
        proc = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "scripts" / "rotate_local_keys.py")],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert proc.returncode == 1
        assert "Traceback" not in proc.stderr
        assert proc.stderr.strip() != ""


# ---------------------------------------------------------------------------
# 3. Shell & Windows launchers
# ---------------------------------------------------------------------------


def test_posix_and_windows_launchers_formatting_and_contracts():
    # POSIX shell launchers: strict LF, no BOM, Bash 3.2 safe expansion
    for rel in ("start-idm-desktop.sh", "start-idm-demo.sh"):
        raw = (PROJECT_ROOT / rel).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{rel} must not have UTF-8 BOM"
        assert b"\r" not in raw, f"{rel} must use LF line endings"
        text = raw.decode("utf-8")
        assert text.startswith("#!/usr/bin/env bash\n")
        assert "set -euo pipefail" in text
        # Guard against unguarded "$@" under macOS Bash 3.2 `set -u`
        assert re.search(r'(?<!\+)"\$@"', text) is None, f"{rel} contains unguarded \"$@\" under set -u"

    desktop_sh = (PROJECT_ROOT / "start-idm-desktop.sh").read_text(encoding="utf-8")
    assert "--check-only" in desktop_sh
    assert "for arg; do" in desktop_sh
    assert 'for arg in "$@"' not in desktop_sh
    assert "-h|--help)" in desktop_sh
    assert "export PYTHONNOUSERSITE=1" in desktop_sh
    assert "unset PYTHONPATH" in desktop_sh
    assert '"$VENV_PY" -s -c "import fastapi, uvicorn, pydantic, python_multipart"' in desktop_sh
    assert '"$VENV_PY" -s -m pip --version' in desktop_sh
    assert 'rm -rf -- "$VENV_DIR"' in desktop_sh
    assert "sudo apt install python3.12-venv" in desktop_sh
    assert "PIP_CONFIG_FILE=/dev/null" in desktop_sh
    assert "runtime-windows-py312.txt" in desktop_sh
    assert "requirements-runtime.txt" in desktop_sh
    assert '${FORWARD_ARGS[@]+"${FORWARD_ARGS[@]}"}' in desktop_sh
    assert '${CHECK_PORT_ARGS[@]+"${CHECK_PORT_ARGS[@]}"}' in desktop_sh
    assert "$VENV_DIR/Scripts/python.exe" in desktop_sh

    demo_sh = (PROJECT_ROOT / "start-idm-demo.sh").read_text(encoding="utf-8")
    assert 'exec bash "$SCRIPT_DIR/start-idm-desktop.sh" --demo ${1+"$@"}' in demo_sh

    # Windows PowerShell bootstrap: MUST retain UTF-8 BOM + CRLF for Windows PowerShell 5.1
    ps1_bytes = (PROJECT_ROOT / "scripts" / "windows_bootstrap.ps1").read_bytes()
    assert ps1_bytes.startswith(b"\xef\xbb\xbf"), "windows_bootstrap.ps1 must keep UTF-8 BOM"
    assert b"\r\n" in ps1_bytes, "windows_bootstrap.ps1 must keep CRLF line endings"
    ps1_text = ps1_bytes.decode("utf-8-sig")
    assert "Invoke-CreateDesktopShortcut" in ps1_text
    assert "sys.path.insert(0, sys.argv[1])" in ps1_text
    assert "Test-Python312Command @($VenvPy)" in ps1_text
    assert "Resolve-Path -LiteralPath" in ps1_text
    assert "$env:PYTHONNOUSERSITE = '1'" in ps1_text
    assert "IsInputRedirected" in ps1_text
    assert "-not $NoLaunch" in ps1_text
    assert "IDM_FRONTEND_DIST" in ps1_text
    assert "--autostart" in ps1_text
    assert "Invoke-NativeCommand" in ps1_text
    assert "@CheckArgs" in ps1_text

    # Batch launchers: flag routing, env isolation, -s, --autostart console routing, & portable fast-path
    desktop_bat = (PROJECT_ROOT / "Start-IDM-Desktop.bat").read_text(encoding="utf-8")
    assert "-CheckOnly" in desktop_bat and "IDM_BOOTSTRAP_ONLY" in desktop_bat
    assert "import fastapi, uvicorn, pydantic, python_multipart" in desktop_bat
    assert "--autostart" in desktop_bat
    assert 'set "PYTHONNOUSERSITE=1"' in desktop_bat
    assert 'set "PYTHONPATH="' in desktop_bat
    assert "IDM_FRONTEND_DIST" in desktop_bat
    assert '".venv\\Scripts\\python.exe" -s' in desktop_bat

    demo_bat = (PROJECT_ROOT / "Start-IDM-Demo.bat").read_text(encoding="utf-8")
    assert "runtime\\python\\pythonw.exe" in demo_bat
    assert "--autostart" in demo_bat
    assert 'set "PYTHONNOUSERSITE=1"' in demo_bat
    assert 'set "PYTHONPATH="' in demo_bat
    assert '"runtime\\python\\python.exe" -s' in demo_bat
    assert "if not defined SystemRoot" not in demo_bat
    assert "powershell.exe" not in demo_bat


# ---------------------------------------------------------------------------
# 4. ONNX export, hygiene, dependency lock, paper scripts, CI workflow
# ---------------------------------------------------------------------------


def test_onnx_exporter_online_pooling_retry_stale_tokenizer_cleanup_and_external_data_hash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    # 1. Online retry fetches 1_Pooling/config.json when cache misses and HF_HUB_OFFLINE is unset
    downloaded_cfg = tmp_path / "online_pool.json"
    downloaded_cfg.write_text(json.dumps({"pooling_mode_cls_token": True}), encoding="utf-8")
    calls: list[dict[str, object]] = []

    def _cache_miss_then_online(**kwargs):
        calls.append(dict(kwargs))
        if kwargs.get("local_files_only"):
            raise FileNotFoundError("cache miss")
        return str(downloaded_cfg)

    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(hf_hub_download=_cache_miss_then_online))
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.delenv("TRANSFORMERS_OFFLINE", raising=False)
    assert exporter._detect_pooling_mode("BAAI/bge-small-zh-v1.5", "auto") == "cls"
    assert len(calls) == 2
    assert calls[0]["local_files_only"] is True
    assert "local_files_only" not in calls[1]

    # When HF_HUB_OFFLINE=1, online retry is strictly suppressed
    calls.clear()
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    assert exporter._detect_pooling_mode("BAAI/bge-small-zh-v1.5", "auto") == "mean"
    assert len(calls) == 1 and calls[0]["local_files_only"] is True

    # 2. _promote_staged_bundle prunes stale tokenizer artifacts on fast->slow switch
    out_dir = tmp_path / "tok_switch_out"
    stage_dir = tmp_path / "tok_switch_stage"
    out_dir.mkdir()
    stage_dir.mkdir()
    (out_dir / "tokenizer.json").write_text('{"fast":true}', encoding="utf-8")
    (out_dir / "merges.txt").write_text("a b\n", encoding="utf-8")
    (out_dir / "spm.model").write_bytes(b"old-spm")
    (out_dir / "keep_notes.txt").write_text("keep", encoding="utf-8")
    (stage_dir / "vocab.txt").write_text("[PAD]\n[UNK]\n", encoding="utf-8")
    (stage_dir / "model.onnx").write_bytes(b"new-onnx")

    exporter._promote_staged_bundle(stage_dir, out_dir, task="embedding")
    assert not (out_dir / "tokenizer.json").exists()
    assert not (out_dir / "merges.txt").exists()
    assert not (out_dir / "spm.model").exists()
    assert (out_dir / "vocab.txt").is_file()
    assert (out_dir / "keep_notes.txt").read_text(encoding="utf-8") == "keep"

    # 3. Companion .onnx.data SHA-256 is streamed and recorded in idm_model_meta.json
    sample_file = tmp_path / "chunked.bin"
    payload = b"A" * (1024 * 1024 + 17)
    sample_file.write_bytes(payload)
    assert exporter._sha256_file_stream(sample_file) == hashlib.sha256(payload).hexdigest()


def test_hygiene_classifies_diet_mode_temp_files_specifically():
    assert hygiene.violation_reason("data/idm.sqlite3.diet_mode.json.a1b2c3d4.tmp") == "local diet mode state"
    assert hygiene.violation_reason("diet_mode.json.tmp") == "local diet mode state"


def test_lock_python_dependencies_guards_none_distribution_metadata(tmp_path: Path):
    tools = {"pip-tools": "7.6.1"}
    installer = {"pip": "26.2.1"}
    locks = tmp_path / "requirements" / "locks"
    locks.mkdir(parents=True)
    for name, pins in (("toolchain-windows-py312.txt", tools), ("installer.txt", installer)):
        (locks / name).write_text(
            "\n".join(f"{k}=={v} --hash=sha256:{'a' * 64}" for k, v in pins.items()) + "\n",
            encoding="utf-8",
        )
    expected = {**tools, **installer}
    bad_dist = types.SimpleNamespace(metadata=None, version="1.0.0")
    with (
        patch.object(lock_gen, "ROOT", tmp_path),
        patch.object(lock_gen.sys, "platform", "win32"),
        patch.object(lock_gen.sys, "version_info", (3, 12)),
        patch.object(lock_gen.sysconfig, "get_platform", return_value="win-amd64"),
        patch.object(lock_gen.importlib.metadata, "version", side_effect=expected.__getitem__),
        patch.object(lock_gen.importlib.metadata, "distributions", return_value=[bad_dist]),
    ):
        with pytest.raises(dep_verify.DependencyVerificationError):
            lock_gen.validate_generator()


def test_paper_scripts_lf_json_utf8_sig_jsonl_and_safe_git_provenance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    # 1. JSON writers enforce LF (no CRLF) across all 3 paper scripts
    for idx, writer in enumerate((rpe._write_json, pml._write_json, pat.write_json)):
        out = tmp_path / f"lf_{idx}.json"
        writer(out, {"a": 1, "b": ["x", "y"]})
        raw = out.read_bytes()
        assert b"\r\n" not in raw and raw.endswith(b"\n")

    # 2. UTF-8 BOM JSONL reading in run_paper_experiments and paper_ml_baseline_runner
    bom_jsonl = tmp_path / "bom.jsonl"
    bom_jsonl.write_bytes(b'\xef\xbb\xbf{"doc_uid": "d1", "category": "Learning"}\n')
    assert rpe._read_jsonl(bom_jsonl) == [{"doc_uid": "d1", "category": "Learning"}]
    assert pml._read_jsonl(bom_jsonl) == [{"doc_uid": "d1", "category": "Learning"}]

    # 3. _git_provenance passes safe.directory, UTF-8 decoding, and strips GIT_CONFIG_*
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "bad.key")
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", "'bad'")
    for mod in (rpe, pml):
        seen_calls: list[tuple[list[str], dict[str, object]]] = []

        def _spy_run(cmd, **kwargs):
            seen_calls.append((list(cmd), dict(kwargs)))
            return subprocess.CompletedProcess(cmd, 0, stdout="deadbeef\n", stderr="")

        monkeypatch.setattr(mod.subprocess, "run", _spy_run)
        prov = mod._git_provenance()
        assert prov["git_sha"] == "deadbeef"
        assert len(seen_calls) == 2
        for cmd, kwargs in seen_calls:
            assert "-c" in cmd and any(a.startswith("safe.directory=") for a in cmd)
            assert kwargs.get("encoding") == "utf-8"
            assert kwargs.get("errors") == "replace"
            sub_env = kwargs["env"]
            assert isinstance(sub_env, dict)
            assert "GIT_CONFIG_COUNT" not in sub_env
            assert "GIT_CONFIG_KEY_0" not in sub_env
            assert "GIT_CONFIG_PARAMETERS" not in sub_env


def test_ci_workflow_covers_runtime_venv_and_posix_matrix():
    wf = (PROJECT_ROOT / ".github" / "workflows" / "quality.yml").read_text(encoding="utf-8")
    assert "& $env:IDM_TEST_PYTHON scripts/run_desktop.py --headless-check" in wf
    assert "& $env:IDM_TEST_PYTHON scripts/run_paper_experiments.py --smoke-synthetic" in wf
    assert "cross-platform-posix-checks:" in wf

    win_section, posix_section = wf.split("cross-platform-posix-checks:", 1)
    assert win_section.count("--normalize-readability-lf --normalize-text-lf") == 2
    assert posix_section.count("--normalize-readability-lf --normalize-text-lf") == 2

    assert "[ubuntu-latest, macos-latest]" in posix_section
    assert "test -x start-idm-desktop.sh" in posix_section
    assert "test -x start-idm-demo.sh" in posix_section
    assert "bash -n start-idm-desktop.sh start-idm-demo.sh" in posix_section
    assert "bash start-idm-desktop.sh --help >/dev/null" in posix_section
    assert "bash start-idm-demo.sh --help >/dev/null" in posix_section
    assert "export PIP_CONFIG_FILE=/dev/null" in posix_section


def test_fallback_frontend_origins_match_security_default_origins_including_ipv6(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from src.hyh.security import DEFAULT_ORIGINS

    expected_defaults = {origin.strip() for origin in DEFAULT_ORIGINS.split(",") if origin.strip()}
    assert "http://[::1]:5173" in expected_defaults
    assert "http://[::1]:4173" in expected_defaults

    # 1. scripts/run_desktop.py fallback IDM_FRONTEND_ORIGINS includes DEFAULT_ORIGINS + [::1]
    for key in ("IDM_SERVE_FRONTEND", "IDM_DESKTOP_MODE", "IDM_FRONTEND_ORIGINS"):
        monkeypatch.delenv(key, raising=False)
    fake_sock = MagicMock(spec=socket.socket)
    captured_desktop_origins: list[str] = []

    class _AbortUvicorn:
        class config:
            LOGGING_CONFIG = {"formatters": {}}

        @staticmethod
        def Config(*_args, **_kwargs):
            captured_desktop_origins.append(os.environ.get("IDM_FRONTEND_ORIGINS", ""))
            raise RuntimeError("stop after capturing origins")

    monkeypatch.setitem(sys.modules, "uvicorn", _AbortUvicorn)
    monkeypatch.setitem(sys.modules, "uvicorn.config", _AbortUvicorn.config)
    with pytest.raises(RuntimeError, match="stop after capturing origins"):
        run_desktop._start_embedded_server(8024, listen_socket=fake_sock)

    fake_sock.close.assert_called_once()
    assert len(captured_desktop_origins) == 1
    desktop_origin_set = set(captured_desktop_origins[0].split(","))
    assert expected_defaults <= desktop_origin_set
    assert "http://127.0.0.1:8024" in desktop_origin_set
    assert "http://localhost:8024" in desktop_origin_set

    # 2. scripts/run_backend.py --serve-ui fallback IDM_FRONTEND_ORIGINS includes DEFAULT_ORIGINS + [::1]
    for key in ("IDM_DEMO_MODE", "IDM_SERVE_FRONTEND", "IDM_FRONTEND_ORIGINS"):
        monkeypatch.delenv(key, raising=False)
    synth_dist = tmp_path / "dist"
    synth_dist.mkdir()
    (synth_dist / "index.html").write_text("<html></html>", encoding="utf-8")
    monkeypatch.setenv("IDM_FRONTEND_DIST", str(synth_dist))

    captured_backend_origins: list[str] = []
    fake_uvicorn = types.SimpleNamespace(
        run=lambda *_args, **_kwargs: captured_backend_origins.append(os.environ.get("IDM_FRONTEND_ORIGINS", ""))
    )
    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)

    rc = run_backend.main(["--serve-ui", "--port", "8025"])
    assert rc == 0
    assert len(captured_backend_origins) == 1
    backend_origin_set = set(captured_backend_origins[0].split(","))
    assert expected_defaults <= backend_origin_set
    assert "http://127.0.0.1:8025" in backend_origin_set
    assert "http://localhost:8025" in backend_origin_set


def test_portable_builder_records_self_check_skipped_reason_on_non_windows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    out_dir = tmp_path / "portable_cross"
    monkeypatch.setattr(bpw, "_host_is_windows", lambda: False)
    monkeypatch.setattr(bpw.sys, "platform", "linux")
    monkeypatch.setattr(bpw, "assemble_portable_layout", lambda *_a, **_kw: None)
    monkeypatch.setattr(bpw, "provision_embedded_python", lambda *_a, **_kw: out_dir / "staging" / "runtime" / "python" / "python.exe")
    monkeypatch.setattr(bpw, "create_portable_zip", lambda *_a, **_kw: "a" * 64)

    rc = bpw.main(["--output-dir", str(out_dir)])
    assert rc == 0
    report = json.loads(capsys.readouterr().out.strip())
    assert report["status"] == "ok"
    assert "self_check_skipped_reason" in report
    assert "linux" in report["self_check_skipped_reason"]


def test_windows_messagebox_failure_resets_native_pairing_prompt(monkeypatch: pytest.MonkeyPatch):
    from src.hyh import pairing as pairing_mod

    coord = pairing_mod.PairingCoordinator()
    ticket = coord.create_pairing_request(
        origin="chrome-extension://" + ("c" * 32),
        client_name="WinExt",
        code_challenge=hashlib.sha256(b"w" * 48).hexdigest(),
    )
    cand = coord.next_unprompted_for_native_dialog()
    assert cand is not None
    monkeypatch.setattr(pairing_mod, "GLOBAL_PAIRING", coord)
    monkeypatch.setattr(run_desktop, "prompt_native_pairing_dialog", lambda _cand, **_kw: None)

    assert run_desktop._dispatch_native_pairing_prompt(cand) is None
    requeued = coord.next_unprompted_for_native_dialog()
    assert requeued is not None and requeued["request_id"] == ticket["request_id"]
