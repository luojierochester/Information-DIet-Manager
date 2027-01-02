"""Tests for Enterprise Windows desktop lifecycle, autostart, release manifests, and CI workflow."""
from __future__ import annotations

import ast
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import struct
import threading
import types
from unittest.mock import MagicMock, patch
import xml.etree.ElementTree as ET
import zlib

import pytest

from scripts import build_portable_windows as bpw
from scripts import generate_windows_release_manifests as gen_manifests
from scripts import run_desktop

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class _FakeWinRegKey:
    def __init__(self, store: dict[tuple[int, str], dict[str, tuple[object, int]]], key_id: tuple[int, str]) -> None:
        self._store = store
        self._key_id = key_id

    def __enter__(self) -> _FakeWinRegKey:
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        return None


class _FakeWinReg:
    """In-memory mock of stdlib ``winreg`` so tests never touch the real Windows registry."""

    HKEY_CURRENT_USER = 0x80000001
    KEY_READ = 0x20019
    KEY_SET_VALUE = 0x0002
    REG_SZ = 1
    REG_EXPAND_SZ = 2

    def __init__(self) -> None:
        self.store: dict[tuple[int, str], dict[str, tuple[object, int]]] = {}
        self.calls: list[tuple[str, object]] = []

    def OpenKey(self, root: int, subkey: str, _reserved: int = 0, access: int = KEY_READ) -> _FakeWinRegKey:
        self.calls.append(("OpenKey", (root, subkey, access)))
        key_id = (root, subkey)
        if key_id not in self.store:
            raise FileNotFoundError(subkey)
        return _FakeWinRegKey(self.store, key_id)

    def CreateKeyEx(self, root: int, subkey: str, _reserved: int = 0, access: int = KEY_SET_VALUE) -> _FakeWinRegKey:
        self.calls.append(("CreateKeyEx", (root, subkey, access)))
        key_id = (root, subkey)
        self.store.setdefault(key_id, {})
        return _FakeWinRegKey(self.store, key_id)

    def QueryValueEx(self, key: _FakeWinRegKey, name: str) -> tuple[object, int]:
        self.calls.append(("QueryValueEx", (key._key_id, name)))
        bucket = self.store.get(key._key_id, {})
        if name not in bucket:
            raise FileNotFoundError(name)
        return bucket[name]

    def SetValueEx(self, key: _FakeWinRegKey, name: str, _reserved: int, reg_type: int, value: object) -> None:
        self.calls.append(("SetValueEx", (key._key_id, name, reg_type, value)))
        self.store.setdefault(key._key_id, {})[name] = (value, reg_type)

    def DeleteValue(self, key: _FakeWinRegKey, name: str) -> None:
        self.calls.append(("DeleteValue", (key._key_id, name)))
        bucket = self.store.get(key._key_id, {})
        if name not in bucket:
            raise FileNotFoundError(name)
        del bucket[name]


@contextmanager
def _local_health_server(*, status_code: int = 200, payload: dict[str, object] | None = None):
    body = json.dumps({"status": "ok"} if payload is None else payload).encode("utf-8")

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, _fmt: str, *_args: object) -> None:
            return None

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = int(httpd.server_address[1])
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=3.0)


@pytest.fixture(autouse=True)
def _isolate_env_and_db():
    from src.hyh import db

    saved_env = {k: v for k, v in os.environ.items() if k.startswith("IDM_")}
    saved_db = db.DB_PATH
    try:
        yield
    finally:
        for key in [k for k in os.environ if k.startswith("IDM_")]:
            os.environ.pop(key, None)
        os.environ.update(saved_env)
        db.DB_PATH = saved_db


# ---------------------------------------------------------------------------
# 1. Single-Instance Guard, desktop.instance.json, Handoff & Headless Isolation
# ---------------------------------------------------------------------------


def test_run_desktop_has_no_top_level_winreg_or_wintypes_imports():
    source = (PROJECT_ROOT / "scripts" / "run_desktop.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name not in {"winreg", "ctypes.wintypes"}
        elif isinstance(node, ast.ImportFrom):
            assert node.module != "winreg"
            assert "wintypes" not in [alias.name for alias in node.names]


def test_compute_instance_mutex_name_is_per_database_and_stable(tmp_path: Path):
    db_a = tmp_path / "profile_a" / "idm.sqlite3"
    db_b = tmp_path / "profile_b" / "idm.sqlite3"
    name_a = run_desktop.compute_instance_mutex_name(db_a)
    name_b = run_desktop.compute_instance_mutex_name(db_b)
    assert name_a.startswith("Local\\InformationDietManager_")
    assert re.fullmatch(r"Local\\InformationDietManager_[0-9a-f]{24}", name_a)
    assert name_a != name_b
    assert name_a == run_desktop.compute_instance_mutex_name(tmp_path / "profile_a" / "." / "idm.sqlite3")


def test_windows_named_mutex_mocked_and_real_win32(tmp_path: Path):
    db_path = tmp_path / "mutex_test.sqlite3"
    closed_handles: list[int] = []

    class _FakeKernel32:
        def __init__(self, last_error: int, handle: int = 0x1234) -> None:
            self._last_error = last_error
            self._handle = handle
            self.created_names: list[str] = []

        def CreateMutexW(self, _sa, _owner, name: str) -> int:  # noqa: N802
            self.created_names.append(name)
            return self._handle

        def GetLastError(self) -> int:  # noqa: N802
            return self._last_error

        def CloseHandle(self, handle: int) -> int:  # noqa: N802
            closed_handles.append(handle)
            return 1

    # Primary acquisition (GetLastError == 0)
    k32_first = _FakeKernel32(last_error=0, handle=42)
    guard1 = run_desktop.acquire_single_instance_guard(db_path, os_name="nt", kernel32=k32_first)
    assert guard1.already_running is False
    assert k32_first.created_names == [run_desktop.compute_instance_mutex_name(db_path)]
    guard1.release()
    guard1.release()  # idempotent
    assert closed_handles == [42]

    # Duplicate acquisition (GetLastError == 183 ERROR_ALREADY_EXISTS) closes duplicate handle immediately
    closed_handles.clear()
    k32_dup = _FakeKernel32(last_error=run_desktop.ERROR_ALREADY_EXISTS, handle=99)
    guard2 = run_desktop.acquire_single_instance_guard(db_path, os_name="nt", kernel32=k32_dup)
    assert guard2.already_running is True
    assert closed_handles == [99]

    # Real Windows kernel named mutex verification (isolated synthetic DB path)
    if os.name == "nt":
        real_db = tmp_path / "real_win32_mutex.sqlite3"
        first = run_desktop.acquire_single_instance_guard(real_db)
        try:
            assert first.already_running is False
            second = run_desktop.acquire_single_instance_guard(real_db)
            assert second.already_running is True
        finally:
            first.release()
        third = run_desktop.acquire_single_instance_guard(real_db)
        try:
            assert third.already_running is False
        finally:
            third.release()


def test_instance_metadata_atomic_write_no_tokens_and_safe_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    db_path = tmp_path / "data" / "idm.sqlite3"
    protected_paths: list[Path] = []
    real_protect = run_desktop.protect_private_file

    def _spy_protect(path: Path) -> None:
        protected_paths.append(path)
        real_protect(path)

    monkeypatch.setattr(run_desktop, "protect_private_file", _spy_protect)

    meta_file = run_desktop.write_instance_metadata(
        db_path,
        port=8123,
        pid=24680,
        started_at="2026-12-29T03:07:01Z",
        app_version="0.6.0",
    )
    assert meta_file == db_path.parent / "desktop.instance.json"
    assert meta_file.is_file()
    assert len(protected_paths) == 1
    assert protected_paths[0].name.startswith(".desktop.instance.json.")

    # No leftover temporary files
    assert list(db_path.parent.glob(".desktop.instance.json.*.tmp")) == []

    raw = meta_file.read_text(encoding="utf-8")
    parsed = json.loads(raw)
    assert set(parsed.keys()) == {"pid", "port", "url", "started_at", "app_version"}
    assert parsed == {
        "pid": 24680,
        "port": 8123,
        "url": "http://127.0.0.1:8123",
        "started_at": "2026-12-29T03:07:01Z",
        "app_version": "0.6.0",
    }
    lowered = raw.lower()
    for forbidden in ("admin_token", "collector_token", "idm-bootstrap", "bearer", "token"):
        assert forbidden not in lowered

    assert run_desktop.read_instance_metadata(db_path) == parsed

    # Validation rejects extra token keys or tokenized URLs
    assert run_desktop._validate_instance_metadata_payload({**parsed, "admin_token": "x" * 44}) is None
    assert run_desktop._validate_instance_metadata_payload({**parsed, "url": "http://127.0.0.1:8123/#idm-bootstrap=abc"}) is None
    assert run_desktop._validate_instance_metadata_payload({**parsed, "url": "http://example.com:8123"}) is None

    # Wrong PID must not delete another owner's metadata
    assert run_desktop.cleanup_instance_metadata(db_path, expected_pid=99999) is False
    assert meta_file.is_file()

    # Matching PID cleans up cleanly
    assert run_desktop.cleanup_instance_metadata(db_path, expected_pid=24680) is True
    assert not meta_file.exists()


def test_second_instance_handoff_verifies_health_opens_url_and_never_spawns_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from src.hyh import db

    db_path = tmp_path / "personal" / "idm.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", db_path)

    with _local_health_server(status_code=200, payload={"status": "ok"}) as live_port:
        meta_path = run_desktop.write_instance_metadata(db_path, port=live_port, pid=54321)

        opened_urls: list[str] = []
        monkeypatch.setattr(
            run_desktop,
            "acquire_single_instance_guard",
            lambda _p: run_desktop.SingleInstanceGuard(mutex_name="Local\\IDM_TEST", already_running=True),
        )
        monkeypatch.setattr(run_desktop, "open_running_instance_url", lambda url: opened_urls.append(url) or True)
        bind_mock = MagicMock(side_effect=AssertionError("Second instance must never bind a socket"))
        server_mock = MagicMock(side_effect=AssertionError("Second instance must never spawn uvicorn"))
        monkeypatch.setattr(run_desktop, "_bind_loopback_socket", bind_mock)
        monkeypatch.setattr(run_desktop, "_start_embedded_server", server_mock)

        # Normal launch: opens running workbench URL and exits 0
        rc = run_desktop.main([])
        assert rc == 0
        assert opened_urls == [f"http://127.0.0.1:{live_port}"]
        assert meta_path.is_file()  # primary metadata preserved

        # --no-open launch: does not open browser, still exits 0 without spawning server
        opened_urls.clear()
        rc_no_open = run_desktop.main(["--no-open"])
        assert rc_no_open == 0
        assert opened_urls == []

        bind_mock.assert_not_called()
        server_mock.assert_not_called()


def test_second_instance_unhealthy_health_fails_closed_without_spawning_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from src.hyh import db

    db_path = tmp_path / "personal" / "idm.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", db_path)

    with _local_health_server(status_code=503, payload={"status": "degraded"}) as bad_port:
        run_desktop.write_instance_metadata(db_path, port=bad_port, pid=54321)
        monkeypatch.setattr(
            run_desktop,
            "acquire_single_instance_guard",
            lambda _p: run_desktop.SingleInstanceGuard(mutex_name="Local\\IDM_TEST", already_running=True),
        )
        monkeypatch.setattr(
            run_desktop,
            "wait_for_running_instance",
            lambda p, **_kw: run_desktop.probe_running_instance(p, timeout=0.5),
        )
        server_mock = MagicMock(side_effect=AssertionError("Must not start duplicate server"))
        monkeypatch.setattr(run_desktop, "_start_embedded_server", server_mock)

        rc = run_desktop.main(["--no-open"])
        assert rc == 1
        server_mock.assert_not_called()


def test_primary_instance_writes_and_cleans_up_metadata_and_releases_mutex(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from src.hyh import db

    db_path = tmp_path / "primary" / "idm.sqlite3"
    synth_dist = tmp_path / "dist"
    synth_dist.mkdir()
    (synth_dist / "index.html").write_text("<html></html>", encoding="utf-8")
    monkeypatch.setattr(db, "DB_PATH", db_path)
    monkeypatch.setenv("IDM_FRONTEND_DIST", str(synth_dist))

    events: list[str] = []

    class _SpyGuard(run_desktop.SingleInstanceGuard):
        def release(self) -> None:
            events.append("mutex.release")

    class _FakeServer:
        should_exit = False

    class _FakeThread:
        def join(self, timeout=None) -> None:
            events.append("thread.join")

    def _fake_loop(port: int, _srv, _thread=None, **_kw) -> int:
        meta = run_desktop.read_instance_metadata(db_path)
        assert meta is not None
        assert meta["port"] == port
        assert meta["pid"] == os.getpid()
        assert meta["url"] == f"http://127.0.0.1:{port}"
        events.append("loop.ran")
        return 0

    monkeypatch.setattr(
        run_desktop,
        "acquire_single_instance_guard",
        lambda _p: _SpyGuard(mutex_name="Local\\IDM_PRIMARY", already_running=False),
    )
    monkeypatch.setattr(run_desktop, "_bind_loopback_socket", lambda _pref: (MagicMock(), 18421))
    monkeypatch.setattr(run_desktop, "_start_embedded_server", lambda _port, **_kw: (_FakeServer(), _FakeThread()))
    monkeypatch.setattr(run_desktop, "_run_windows_tray_loop", _fake_loop)
    monkeypatch.setattr(run_desktop, "_run_posix_service_loop", _fake_loop)

    rc = run_desktop.main(["--no-open"])
    assert rc == 0
    assert events == ["loop.ran", "thread.join", "mutex.release"]
    assert not run_desktop.instance_metadata_path(db_path).exists()


def test_headless_check_uses_isolated_temp_db_without_colliding_with_running_instance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    from src.hyh import db

    running_db = tmp_path / "live_user" / "idm.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", running_db)
    live_meta = run_desktop.write_instance_metadata(running_db, port=8000, pid=77777)

    # Hold the real mutex for running_db so any accidental collision would fail
    live_guard = run_desktop.acquire_single_instance_guard(running_db)
    try:
        rc = run_desktop.main(["--headless-check"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["desktop_self_check"] == "passed"
        assert live_meta.is_file()
        assert run_desktop.read_instance_metadata(running_db)["pid"] == 77777
        assert db.DB_PATH == running_db
    finally:
        live_guard.release()


# ---------------------------------------------------------------------------
# 2. Opt-In Windows Auto-Start (mocked winreg, zero real registry mutations)
# ---------------------------------------------------------------------------


def test_build_autostart_command_strictly_quoted_and_rejects_injection():
    cmd = run_desktop.build_autostart_command(
        executable=r"C:\Program Files\IDM\runtime\python\pythonw.exe",
        script_path=r"C:\Program Files\IDM\scripts\run_desktop.py",
    )
    assert cmd == (
        '"C:\\Program Files\\IDM\\runtime\\python\\pythonw.exe" '
        '"C:\\Program Files\\IDM\\scripts\\run_desktop.py" --no-open'
    )
    with pytest.raises(ValueError, match="unsafe characters"):
        run_desktop.build_autostart_command(executable='C:\\bad"quote\\pythonw.exe', script_path="run_desktop.py")
    with pytest.raises(ValueError, match="unsafe characters"):
        run_desktop.build_autostart_command(executable="pythonw.exe", script_path="bad\nscript.py")


def test_autostart_on_off_status_via_mocked_winreg_and_cli(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    fake_reg = _FakeWinReg()

    # Initially disabled
    assert run_desktop.get_autostart_enabled(winreg_module=fake_reg) is False

    # Enable via helper -> writes HKCU\...\Run\InformationDietManager with REG_SZ
    on_res = run_desktop.set_autostart_enabled(
        True,
        executable=r"C:\Apps\IDM\pythonw.exe",
        script_path=r"C:\Apps\IDM\scripts\run_desktop.py",
        winreg_module=fake_reg,
    )
    assert on_res["enabled"] is True
    assert on_res["registry_key"] == r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
    assert on_res["value_name"] == "InformationDietManager"
    assert on_res["command"].endswith(" --no-open")
    assert on_res["command"].startswith('"C:\\Apps\\IDM\\pythonw.exe"')
    assert run_desktop.get_autostart_enabled(winreg_module=fake_reg) is True

    # Disable via helper (and verify idempotency)
    off_res = run_desktop.set_autostart_enabled(False, winreg_module=fake_reg)
    assert off_res["enabled"] is False
    assert off_res["command"] is None
    assert run_desktop.get_autostart_enabled(winreg_module=fake_reg) is False
    assert run_desktop.set_autostart_enabled(False, winreg_module=fake_reg)["enabled"] is False

    # CLI flags: --autostart status / on / off (mocked _import_winreg so real registry is never touched!)
    monkeypatch.setattr(run_desktop.os, "name", "nt")
    monkeypatch.setattr(run_desktop, "_import_winreg", lambda: fake_reg)

    assert run_desktop.main(["--autostart", "status"]) == 0
    status_before = json.loads(capsys.readouterr().out.strip())
    assert status_before["supported"] is True and status_before["enabled"] is False

    assert run_desktop.main(["--autostart", "on"]) == 0
    turned_on = json.loads(capsys.readouterr().out.strip())
    assert turned_on["enabled"] is True and turned_on["command"].endswith(" --no-open")

    assert run_desktop.main(["--autostart", "status"]) == 0
    status_after = json.loads(capsys.readouterr().out.strip())
    assert status_after["enabled"] is True and status_after["command"] == turned_on["command"]

    assert run_desktop.main(["--autostart", "off"]) == 0
    turned_off = json.loads(capsys.readouterr().out.strip())
    assert turned_off["enabled"] is False and turned_off["command"] is None


def test_windows_tray_menu_contains_autostart_toggle_with_mf_checked():
    src = (PROJECT_ROOT / "scripts" / "run_desktop.py").read_text(encoding="utf-8")
    assert "CMD_AUTOSTART" in src
    assert '"开机自启"' in src
    assert "autostart_flags = MF_STRING | (MF_CHECKED if autostart_on else 0)" in src
    assert "set_autostart_enabled(not autostart_on)" in src


# ---------------------------------------------------------------------------
# 3. Windows Release Manifests Generator & Templates
# ---------------------------------------------------------------------------


def test_generate_windows_release_manifests_renders_validates_and_is_deterministic(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
):
    sample_sha = "a1b2c3d4" * 8
    out1 = tmp_path / "render1"
    out2 = tmp_path / "render2"

    rc1 = gen_manifests.main([
        "--version", "0.6.0",
        "--publisher", "CN=Contoso Diet Labs",
        "--installer-sha256", sample_sha,
        "--output-dir", str(out1),
    ])
    assert rc1 == 0
    report1 = json.loads(capsys.readouterr().out)
    assert report1["status"] == "ok"
    assert report1["app_version"] == "0.6.0"
    assert report1["msix_version"] == "0.6.0.0"
    assert report1["installer_sha256"] == sample_sha.upper()
    assert report1["installer_sha256_is_placeholder"] is False

    rc2 = gen_manifests.main([
        "--version", "0.6.0",
        "--publisher", "CN=Contoso Diet Labs",
        "--installer-sha256", sample_sha,
        "--output-dir", str(out2),
    ])
    assert rc2 == 0
    report2 = json.loads(capsys.readouterr().out)
    assert report1["sha256"] == report2["sha256"]

    # Deterministic byte-for-byte output with LF line endings
    for name in ("AppxManifest.xml", "idm-installer.iss", "winget-manifest.yaml"):
        b1 = (out1 / name).read_bytes()
        b2 = (out2 / name).read_bytes()
        assert b1 == b2
        assert b"\r\n" not in b1

    # Inspect rendered AppxManifest.xml
    root = ET.fromstring((out1 / "AppxManifest.xml").read_text(encoding="utf-8"))
    ns = gen_manifests._APPX_NS
    assert "uap11" in root.attrib.get("IgnorableNamespaces", "").split()
    ident = root.find("pkg:Identity", ns)
    assert ident is not None
    assert ident.attrib["Version"] == "0.6.0.0"
    assert ident.attrib["Publisher"] == "CN=Contoso Diet Labs"
    tdf = root.find("pkg:Dependencies/pkg:TargetDeviceFamily", ns)
    assert tdf is not None and tdf.attrib["MinVersion"] == "10.0.19041.0"
    assert root.find("pkg:Capabilities/rescap:Capability[@Name='runFullTrust']", ns) is not None
    app_node = root.find("pkg:Applications/pkg:Application", ns)
    assert app_node is not None
    assert app_node.attrib[f"{{{ns['uap11']}}}CurrentDirectoryPath"] == "$(package.effectivePath)"
    startup_ext = app_node.find("pkg:Extensions/desktop:Extension[@Category='windows.startupTask']", ns)
    assert startup_ext is not None
    assert startup_ext.attrib[f"{{{ns['uap10']}}}Parameters"] == r"scripts\run_desktop.py --no-open"
    assert startup_ext.attrib[f"{{{ns['uap11']}}}CurrentDirectoryPath"] == "$(package.effectivePath)"
    startup = startup_ext.find("desktop:StartupTask", ns)
    assert startup is not None and startup.attrib["Enabled"] == "false"

    # Inspect rendered Inno Setup script
    iss_text = (out1 / "idm-installer.iss").read_text(encoding="utf-8")
    assert "PrivilegesRequired=lowest" in iss_text
    assert "Name: \"desktopicon\"" in iss_text
    assert "Name: \"startmenuicon\"" in iss_text
    assert "Name: \"autostart\"" in iss_text
    assert "AppVersion=0.6.0" in iss_text
    assert r"SetupIconFile=..\..\build\portable\staging\assets\idm-app.ico" in iss_text
    assert r'Parameters: "-B ""{app}\scripts\run_desktop.py"""' in iss_text
    assert r'ValueData: """{app}\runtime\python\pythonw.exe"" -B ""{app}\scripts\run_desktop.py"" --no-open"' in iss_text
    assert r'Name: "{app}\src\hyh\routers\__pycache__"' in iss_text

    # Inspect rendered Winget singleton manifest
    winget_text = (out1 / "winget-manifest.yaml").read_text(encoding="utf-8")
    assert "PackageVersion: 0.6.0" in winget_text
    assert "Publisher: Contoso Diet Labs" in winget_text
    assert f"InstallerSha256: {sample_sha.upper()}" in winget_text
    assert "ManifestType: singleton" in winget_text
    assert "ManifestVersion: 1.6.0" in winget_text
    assert "wingetcreate" in winget_text

    # --validate-only writes nothing
    validate_out = tmp_path / "never_created"
    rc_val = gen_manifests.main([
        "--version", "0.6.0",
        "--output-dir", str(validate_out),
        "--validate-only",
    ])
    assert rc_val == 0
    val_report = json.loads(capsys.readouterr().out)
    assert val_report["mode"] == "validate_only"
    assert val_report["installer_sha256_is_placeholder"] is True
    assert not validate_out.exists()


@pytest.mark.parametrize(
    "bad_version",
    ["0.6.0.1", "0.6", "1.2.3-beta", "v0.6.0", "70000.0.0", "01.2.3", "", "abc"],
)
def test_manifest_generator_rejects_invalid_msix_versions(bad_version: str):
    with pytest.raises(gen_manifests.ManifestValidationError):
        gen_manifests.render_windows_release_manifests(version=bad_version)


def test_manifest_generator_rejects_invalid_msix_override():
    with pytest.raises(gen_manifests.ManifestValidationError, match="fourth component must be 0"):
        gen_manifests.render_windows_release_manifests(version="0.6.0", msix_version_override="0.6.0.5")


def test_manifest_generator_rejects_unexpanded_placeholders_and_bad_xml(tmp_path: Path):
    # Copy templates to tmp_path and inject an unexpanded placeholder
    tpl_dir = tmp_path / "templates"
    shutil.copytree(PROJECT_ROOT / "packaging" / "windows", tpl_dir)
    winget_tpl = tpl_dir / "winget-manifest.template.yaml"
    winget_tpl.write_text(
        winget_tpl.read_text(encoding="utf-8") + "ExtraField: {{UNEXPANDED_KEY}}\n",
        encoding="utf-8",
    )
    with pytest.raises(gen_manifests.ManifestValidationError, match=r"UNEXPANDED_KEY"):
        gen_manifests.render_windows_release_manifests(version="0.6.0", templates_dir=tpl_dir)

    # Restore winget template and break AppxManifest XML syntax
    shutil.copy2(PROJECT_ROOT / "packaging" / "windows" / "winget-manifest.template.yaml", winget_tpl)
    appx_tpl = tpl_dir / "AppxManifest.template.xml"
    appx_tpl.write_text("<Package><Broken></Package>", encoding="utf-8")
    with pytest.raises(gen_manifests.ManifestValidationError, match="not valid XML"):
        gen_manifests.render_windows_release_manifests(version="0.6.0", templates_dir=tpl_dir)


def test_manifest_generator_rejects_personal_paths_and_secrets():
    with pytest.raises(gen_manifests.ManifestValidationError, match="Forbidden personal/local path"):
        gen_manifests.render_windows_release_manifests(
            version="0.6.0",
            staging_dir=r"C:\Users\alice\InformationDietManager\staging",
        )
    with pytest.raises(gen_manifests.ManifestValidationError, match="Forbidden personal/local path"):
        gen_manifests.render_windows_release_manifests(
            version="0.6.0",
            publisher="CN=/home/bob/private",
        )
    with pytest.raises(gen_manifests.ManifestValidationError, match="Forbidden secret pattern"):
        gen_manifests.render_windows_release_manifests(
            version="0.6.0",
            license_text="ghp" + "_" + ("a" * 32),
        )
    with pytest.raises(gen_manifests.ManifestValidationError, match="Forbidden secret pattern"):
        gen_manifests.render_windows_release_manifests(
            version="0.6.0",
            license_text="See desktop.instance.json for local config",
        )
    with pytest.raises(gen_manifests.ManifestValidationError, match="64-character hexadecimal"):
        gen_manifests.render_windows_release_manifests(
            version="0.6.0",
            installer_sha256="not-a-sha256",
        )


# ---------------------------------------------------------------------------
# 4. Portable Builder Hygiene Gate for desktop.instance.json
# ---------------------------------------------------------------------------


def test_portable_builder_rejects_desktop_instance_json_in_staging_audit(tmp_path: Path):
    synth_dist = tmp_path / "dist"
    (synth_dist / "assets").mkdir(parents=True)
    (synth_dist / "index.html").write_text("<!doctype html><html><body>ok</body></html>", encoding="utf-8")
    staging = tmp_path / "staging"
    bpw.assemble_portable_layout(
        PROJECT_ROOT,
        staging,
        auto_build_frontend=False,
        dist_override=synth_dist,
    )
    assert bpw.audit_portable_staging_tree(staging) == []

    for bad_rel in (
        "desktop.instance.json",
        ".desktop.instance.json.deadbeef1234.tmp",
        "scripts/desktop.instance.json",
    ):
        target = staging / bad_rel
        target.write_text('{"pid": 1, "port": 8000}\n', encoding="utf-8")
        violations = bpw.audit_portable_staging_tree(staging)
        assert any("desktop.instance.json" in v for v in violations), f"{bad_rel} was not flagged: {violations}"
        with pytest.raises(RuntimeError, match="dirty staging tree"):
            bpw.create_portable_zip(staging, tmp_path / "blocked.zip")
        target.unlink()


# ---------------------------------------------------------------------------
# 5. GitHub Actions Release Workflow Sanity & SHA-Pinning Gate
# ---------------------------------------------------------------------------


def test_release_windows_workflow_triggers_sha_pinning_and_pipeline_steps():
    release_wf = (PROJECT_ROOT / ".github" / "workflows" / "release-windows.yml").read_text(encoding="utf-8")
    quality_wf = (PROJECT_ROOT / ".github" / "workflows" / "quality.yml").read_text(encoding="utf-8")

    # 1. Trigger scope: ONLY workflow_dispatch (version + signing_mode choices) and v*.*.* tags
    assert "workflow_dispatch:" in release_wf
    assert "pull_request:" not in release_wf
    assert "- 'v*.*.*'" in release_wf
    assert "unsigned_preview" in release_wf
    assert "azure_artifact_signing" in release_wf
    assert "permissions:\n  contents: read" in release_wf

    # 2. Every uses: action MUST be SHA-pinned to an exact 40-char SHA verified in quality.yml
    uses_re = re.compile(r"^\s*uses:\s*([^\s#]+)", re.MULTILINE)
    release_uses = uses_re.findall(release_wf)
    quality_uses = set(uses_re.findall(quality_wf))
    assert len(release_uses) >= 4
    for action_ref in release_uses:
        assert re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}", action_ref), (
            f"Unpinned or non-SHA action in release-windows.yml: {action_ref}"
        )
        assert action_ref in quality_uses, (
            f"Action SHA in release-windows.yml does not match quality.yml verified pins: {action_ref}"
        )

    # 3. Required pipeline steps, version parity, preview manifest safety & Azure signing gate
    for expected in (
        "scripts/check_repository_hygiene.py",
        "src/hyh/app.py",
        "chrome-extension/manifest.json",
        "chrome-extension/package.json",
        "requirements/locks/installer.txt",
        "requirements/locks/runtime-windows-py312.txt",
        "npm run build",
        "scripts/build_extension_cws.py --normalize-readability-lf",
        "scripts/build_portable_windows.py --layout-only",
        "scripts/generate_windows_release_manifests.py",
        "SHA256SUMS.txt",
        "vars.AZURE_ARTIFACT_SIGNING_ENDPOINT != ''",
        "azure_signing_pending",
        "windows-release-v${{ env.IDM_RELEASE_VERSION }}-${{ env.IDM_ARTIFACT_SIGNING_SUFFIX }}",
    ):
        assert expected in release_wf, f"Missing expected step/gate in release-windows.yml: {expected}"
    assert "--installer-sha256" not in release_wf.split("scripts/generate_windows_release_manifests.py", 1)[1].split("\n      - name:", 1)[0]
    assert "windows-release-v${{ env.IDM_RELEASE_VERSION }}-${{ env.IDM_SIGNING_MODE }}" not in release_wf

    # 4. Prevent direct ${{ inputs.* }} interpolation inside shell run blocks
    in_run_block = False
    run_indent = 0
    for line in release_wf.splitlines():
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if stripped.startswith("run:"):
            in_run_block = stripped.endswith("|") or stripped.endswith(">")
            run_indent = indent
            assert "${{ inputs." not in stripped and "${{ github.event.inputs." not in stripped
            continue
        if in_run_block:
            if stripped and indent <= run_indent:
                in_run_block = False
            else:
                assert "${{ inputs." not in line and "${{ github.event.inputs." not in line


# ---------------------------------------------------------------------------
# 6. Closure Remediation Regression Tests (R-B P0/P1/P2/P3)
# ---------------------------------------------------------------------------


def _read_png_dimensions(path: Path) -> tuple[int, int]:
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", f"{path} is not a valid PNG"
    ihdr_len = struct.unpack(">I", raw[8:12])[0]
    assert ihdr_len == 13 and raw[12:16] == b"IHDR"
    ihdr_body = raw[16:29]
    crc_actual = struct.unpack(">I", raw[29:33])[0]
    crc_expected = zlib.crc32(b"IHDR" + ihdr_body) & 0xFFFFFFFF
    assert crc_actual == crc_expected, f"Invalid IHDR CRC in {path}"
    width, height = struct.unpack(">II", ihdr_body[:8])
    return width, height


def test_appx_manifest_declared_visual_assets_exist_on_disk_with_exact_dimensions():
    tpl_path = PROJECT_ROOT / "packaging" / "windows" / "AppxManifest.template.xml"
    root = ET.fromstring(tpl_path.read_text(encoding="utf-8"))
    ns = gen_manifests._APPX_NS

    declared: list[str] = []
    logo_el = root.find("pkg:Properties/pkg:Logo", ns)
    assert logo_el is not None and logo_el.text
    declared.append(logo_el.text.strip())

    visual = root.find("pkg:Applications/pkg:Application/uap:VisualElements", ns)
    assert visual is not None
    assert list(visual) == [], "AppxManifest.template.xml should only declare the 3 required MSIX visual assets"
    for attr_name, attr_val in visual.attrib.items():
        if attr_name.endswith("Logo") or attr_name.endswith("Image"):
            declared.append(attr_val.strip())

    expected_dims = {
        r"Assets\StoreLogo.png": (50, 50),
        r"Assets\Square44x44Logo.png": (44, 44),
        r"Assets\Square150x150Logo.png": (150, 150),
    }
    assert set(declared) == set(expected_dims.keys())
    for rel_win, (exp_w, exp_h) in expected_dims.items():
        asset_path = PROJECT_ROOT / "packaging" / "windows" / Path(*rel_win.split("\\"))
        assert asset_path.is_file(), f"Missing MSIX asset on disk: {asset_path}"
        assert _read_png_dimensions(asset_path) == (exp_w, exp_h)


def test_inno_and_winget_manifest_hardening_against_injection_and_yaml_scalars():
    # Reject C0/DEL control chars, quotes, semicolons, braces, and unsafe paths on Inno-bound inputs
    for kwargs in (
        {"staging_dir": r"..\..\bad;inject"},
        {"staging_dir": r'..\..\bad"quote'},
        {"staging_dir": r"..\..\bad'quote"},
        {"staging_dir": r"..\..\bad{app}"},
        {"staging_dir": "..\\..\\bad\x07ctrl"},
        {"staging_dir": r"\rooted\path"},
        {"staging_dir": r"..\..\bad space"},
        {"output_subdir": r"..\..\out;dir"},
        {"setup_icon_file": r"..\..\icon;bad.ico"},
        {"setup_icon_file": r"..\..\icon{1}.ico"},
        {"publisher": "CN=Acme;Bad"},
        {"publisher": "CN=O'Brien"},
        {"publisher": "CN=Acme{x}"},
        {"publisher": "CN=Acme\x7f"},
        {"publisher_display_name": "Acme;Inc"},
        {"publisher_display_name": "Acme's"},
        {"project_url": "https://github.com/org/repo:"},
        {"project_url": "https://github.com/org/repo\nfoo"},
        {"installer_url": "https://github.com/org/repo/app.exe:"},
        {"installer_url": "https://github.com/org/repo/app;exe"},
    ):
        with pytest.raises(gen_manifests.ManifestValidationError):
            gen_manifests.render_windows_release_manifests(version="0.6.0", **kwargs)

    # Custom relative setup_icon_file renders into SetupIconFile
    rendered = gen_manifests.render_windows_release_manifests(
        version="0.6.0",
        setup_icon_file=r"..\..\custom\app.ico",
    )
    assert r"SetupIconFile=..\..\custom\app.ico" in rendered.files["idm-installer.iss"]
    # Placeholder 64-zero SHA256 is quoted in YAML so parsers treat it as a string, not int 0
    assert f'    InstallerSha256: "{"0" * 64}"' in rendered.files["winget-manifest.yaml"]

    # _format_yaml_scalar quotes YAML null, numeric, special float, and ISO date literals
    for literal in ("~", "null", "NULL", "12345", "-3.14", "0x1a", ".inf", "-.inf", ".nan", "2026-12-29", "0" * 64):
        formatted = gen_manifests._format_yaml_scalar(literal)
        assert formatted == f'"{literal}"', f"Expected {literal!r} to be YAML-quoted, got {formatted!r}"
    assert gen_manifests._format_yaml_scalar("0.6.0") == "0.6.0"

    # Precomputed URLs in Winget YAML are cleanly formatted as whole scalars
    winget_yaml = rendered.files["winget-manifest.yaml"]
    assert "PublisherSupportUrl: https://github.com/luojierochester/Information-DIet-Manager/issues\n" in winget_yaml
    assert "ReleaseNotesUrl: https://github.com/luojierochester/Information-DIet-Manager/releases/tag/v0.6.0\n" in winget_yaml

    # _validate_inno_setup_script catches unbalanced quotes and extra injected lines
    bad_quotes = rendered.files["idm-installer.iss"].replace(
        'Name: "english"; MessagesFile: "compiler:Default.isl"',
        'Name: "english; MessagesFile: "compiler:Default.isl"',
    )
    with pytest.raises(gen_manifests.ManifestValidationError, match="unbalanced double quotes"):
        gen_manifests._validate_inno_setup_script(bad_quotes)

    injected_run = rendered.files["idm-installer.iss"] + '\n[Run]\nFilename: "evil.exe"\n'
    with pytest.raises(gen_manifests.ManifestValidationError, match="duplicate section"):
        gen_manifests._validate_inno_setup_script(injected_run)

    extra_line = rendered.files["idm-installer.iss"].replace(
        "[Languages]\n",
        '[Languages]\nName: "french"; MessagesFile: "compiler:Languages\\French.isl"\n',
    )
    with pytest.raises(gen_manifests.ManifestValidationError, match="expected 1"):
        gen_manifests._validate_inno_setup_script(extra_line)


def test_run_desktop_version_ipc_wakeup_autostart_guards_no_redirect_and_scoped_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    assert run_desktop.DEFAULT_APP_VERSION == "0.6.0"
    assert run_desktop.WM_IDM_OPEN_WORKBENCH == run_desktop.WM_APP + 1

    # 1. Scoped instance_metadata_path prevents co-located DB collisions
    default_db = tmp_path / "idm.sqlite3"
    alpha_db = tmp_path / "alpha.sqlite3"
    alpha_alt = tmp_path / "alpha.db"
    beta_db = tmp_path / "beta.sqlite3"
    assert run_desktop.instance_metadata_path(default_db) == tmp_path / "desktop.instance.json"
    p_alpha = run_desktop.instance_metadata_path(alpha_db)
    p_alpha_alt = run_desktop.instance_metadata_path(alpha_alt)
    p_beta = run_desktop.instance_metadata_path(beta_db)
    assert len({p_alpha, p_alpha_alt, p_beta, tmp_path / "desktop.instance.json"}) == 4
    assert p_alpha.name.endswith(".desktop.instance.json")
    assert p_alpha_alt.name.endswith(".desktop.instance.json")

    # 2. Win32 IPC wakeup helper + main() prefers IPC over URL fallback
    posted: list[tuple[int, int, int, int]] = []

    class _FakeUser32:
        def __init__(self, hwnd: int, post_ok: bool = True) -> None:
            self._hwnd = hwnd
            self._post_ok = post_ok
            self.queried: list[tuple[str, str]] = []

        def FindWindowW(self, cls_name: str, win_name: str) -> int:  # noqa: N802
            self.queried.append((cls_name, win_name))
            return self._hwnd

        def PostMessageW(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:  # noqa: N802
            posted.append((hwnd, msg, wparam, lparam))
            return 1 if self._post_ok else 0

    expected_win = run_desktop.compute_tray_window_name(default_db)
    assert re.fullmatch(r"IDM_Tray_[0-9a-f]{16}", expected_win)
    u32_ok = _FakeUser32(hwnd=0xBEEF, post_ok=True)
    assert run_desktop.signal_running_instance_open(default_db, os_name="nt", user32=u32_ok) is True
    assert u32_ok.queried == [(expected_win, expected_win)]
    assert posted == [(0xBEEF, run_desktop.WM_IDM_OPEN_WORKBENCH, 0, 0)]

    u32_miss = _FakeUser32(hwnd=0)
    assert run_desktop.signal_running_instance_open(default_db, os_name="nt", user32=u32_miss) is False
    assert run_desktop.signal_running_instance_open(default_db, os_name="posix", user32=u32_ok) is False

    # Verify main() skips open_running_instance_url() when IPC wakeup succeeds
    from src.hyh import db

    with monkeypatch.context() as mp:
        mp.setattr(db, "DB_PATH", default_db)
        with _local_health_server(status_code=200, payload={"status": "ok"}) as live_port:
            run_desktop.write_instance_metadata(default_db, port=live_port, pid=65432)
            mp.setattr(
                run_desktop,
                "acquire_single_instance_guard",
                lambda _p: run_desktop.SingleInstanceGuard(mutex_name="Local\\IDM_TEST", already_running=True),
            )
            ipc_calls: list[Path] = []
            mp.setattr(run_desktop, "signal_running_instance_open", lambda p: ipc_calls.append(p) or True)
            url_mock = MagicMock(side_effect=AssertionError("Fallback URL opener must not run when IPC succeeds"))
            mp.setattr(run_desktop, "open_running_instance_url", url_mock)
            assert run_desktop.main([]) == 0
            assert ipc_calls == [default_db]
            url_mock.assert_not_called()

    # 3. build_autostart_command rejects empty raw strings, relative paths, and trailing backslashes
    for bad_args in (
        {"executable": "", "script_path": r"C:\Apps\IDM\scripts\run_desktop.py"},
        {"executable": "   ", "script_path": r"C:\Apps\IDM\scripts\run_desktop.py"},
        {"executable": r"C:\Apps\IDM\pythonw.exe", "script_path": ""},
        {"executable": "pythonw.exe", "script_path": r"C:\Apps\IDM\scripts\run_desktop.py"},
        {"executable": r"C:\Apps\IDM\pythonw.exe", "script_path": r"scripts\run_desktop.py"},
        {"executable": "C:\\Apps\\IDM\\", "script_path": r"C:\Apps\IDM\scripts\run_desktop.py"},
        {"executable": r"C:\Apps\IDM\pythonw.exe", "script_path": "C:\\Apps\\IDM\\scripts\\"},
        {"executable": "C:\\Apps\\IDM\\pythonw.exe\x07", "script_path": r"C:\Apps\IDM\scripts\run_desktop.py"},
    ):
        with pytest.raises(ValueError):
            run_desktop.build_autostart_command(**bad_args)

    # 4. _LOOPBACK_OPENER blocks HTTP 3xx redirects during probe_running_instance()
    target_hits: list[str] = []

    class _TargetHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            target_hits.append(self.path)
            body = b'{"status":"ok"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _fmt: str, *_args: object) -> None:
            return None

    target_srv = ThreadingHTTPServer(("127.0.0.1", 0), _TargetHandler)
    target_port = int(target_srv.server_address[1])
    target_thread = threading.Thread(target=target_srv.serve_forever, daemon=True)
    target_thread.start()

    class _RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{target_port}/health")
            self.end_headers()

        def log_message(self, _fmt: str, *_args: object) -> None:
            return None

    redir_srv = ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
    redir_port = int(redir_srv.server_address[1])
    redir_thread = threading.Thread(target=redir_srv.serve_forever, daemon=True)
    redir_thread.start()
    try:
        redir_db = tmp_path / "redir" / "idm.sqlite3"
        run_desktop.write_instance_metadata(redir_db, port=redir_port, pid=12345)
        assert run_desktop.probe_running_instance(redir_db, timeout=1.0) is None
        assert target_hits == [], "probe_running_instance must never follow 3xx redirects"
    finally:
        redir_srv.shutdown()
        redir_srv.server_close()
        redir_thread.join(timeout=3.0)
        target_srv.shutdown()
        target_srv.server_close()
        target_thread.join(timeout=3.0)

    # 5. POSIX fcntl.flock + PID liveness guard (mocked so verifiable on Windows too)
    flock_ops: list[tuple[int, int]] = []

    class _FakeFcntl:
        LOCK_EX = 2
        LOCK_NB = 4
        LOCK_UN = 8

        def __init__(self, *, busy: bool = False) -> None:
            self._busy = busy

        def flock(self, fd: int, op: int) -> None:
            flock_ops.append((fd, op))
            if self._busy and (op & self.LOCK_EX):
                raise BlockingIOError("locked")

    posix_db = tmp_path / "posix_test" / "idm.sqlite3"
    # Stale metadata with dead PID gets cleaned when flock succeeds
    run_desktop.write_instance_metadata(posix_db, port=19001, pid=999999)
    guard_ok = run_desktop.acquire_single_instance_guard(
        posix_db,
        os_name="posix",
        fcntl_module=_FakeFcntl(busy=False),
        kill_fn=lambda _pid, _sig: (_ for _ in ()).throw(ProcessLookupError()),
    )
    assert guard_ok.already_running is False
    assert not run_desktop.instance_metadata_path(posix_db).exists()
    guard_ok.release()
    assert any(op == _FakeFcntl.LOCK_UN for _, op in flock_ops)

    # Busy flock -> already_running=True
    guard_busy = run_desktop.acquire_single_instance_guard(
        posix_db,
        os_name="posix",
        fcntl_module=_FakeFcntl(busy=True),
    )
    assert guard_busy.already_running is True

    # Fallback without fcntl checks PID liveness + /health
    with _local_health_server(status_code=200, payload={"status": "ok"}) as h_port:
        run_desktop.write_instance_metadata(posix_db, port=h_port, pid=42424)
        g_dead = run_desktop.acquire_single_instance_guard(
            posix_db,
            os_name="posix",
            fcntl_module=False,
            kill_fn=lambda _pid, _sig: (_ for _ in ()).throw(ProcessLookupError()),
        )
        assert g_dead.already_running is False
        g_live = run_desktop.acquire_single_instance_guard(
            posix_db,
            os_name="posix",
            fcntl_module=False,
            kill_fn=lambda _pid, _sig: None,
        )
        assert g_live.already_running is True

    # 6. Portable QUICKSTART_TXT documents v0.6.0 per-site / all-sites authorization
    assert "v0.6.0" in bpw.QUICKSTART_TXT
    assert "仅授权当前站点" in bpw.QUICKSTART_TXT
    assert "授权所有网站" in bpw.QUICKSTART_TXT


def test_r23_desktop_build_timeout_and_win32_tray_cleanup_hardening(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    # 1. _ensure_frontend_dist passes an explicit timeout=600 to both npm ci and npm run build
    fake_root = tmp_path / "repo"
    (fake_root / "frontend").mkdir(parents=True)
    calls: list[tuple[list[str], dict[str, object]]] = []

    def _fake_check_call(cmd, **kwargs):
        calls.append((list(cmd), dict(kwargs)))
        return 0

    monkeypatch.delenv("IDM_FRONTEND_DIST", raising=False)
    monkeypatch.setattr(run_desktop, "PROJECT_ROOT", fake_root)
    monkeypatch.setattr(run_desktop.shutil, "which", lambda _name: "npm")
    monkeypatch.setattr(run_desktop.subprocess, "check_call", _fake_check_call)

    dist_dir = run_desktop._ensure_frontend_dist()
    assert dist_dir == fake_root / "frontend" / "dist"
    assert len(calls) == 2
    assert calls[0][0][-1] == "ci" and calls[0][1].get("timeout") == 600
    assert calls[1][0][-2:] == ["run", "build"] and calls[1][1].get("timeout") == 600

    # 2. Win32 tray host calls UnregisterClassW on Shell_NotifyIconW(NIM_ADD) & SetTimer failures,
    #    and check_native_pairing_prompt catches Thread.start() failures safely inside WNDPROC.
    if os.name == "nt":
        import ctypes

        class _FakeFn:
            def __init__(self, impl):
                self._impl = impl
                self.argtypes = None
                self.restype = None

            def __call__(self, *args):
                return self._impl(*args)

        def _run_tray_with_fakes(*, nim_add_ok: int, set_timer_ok: int, dispatch_timer: bool = False):
            events: list[str] = []
            captured_wndproc: list[object] = []

            class _FakeKernel32:
                GetModuleHandleW = _FakeFn(lambda _name: 0x1000)

            class _FakeUser32:
                DefWindowProcW = _FakeFn(lambda *_a: 0)
                RegisterWindowMessageW = _FakeFn(lambda _m: 0xC001)
                RegisterClassExW = _FakeFn(
                    lambda wc_ptr: (
                        captured_wndproc.append(wc_ptr._obj.lpfnWndProc),
                        events.append("RegisterClassExW"),
                        1,
                    )[-1]
                )
                UnregisterClassW = _FakeFn(lambda _c, _h: (events.append("UnregisterClassW"), 1)[-1])
                CreateWindowExW = _FakeFn(lambda *_a: (events.append("CreateWindowExW"), 0x2000)[-1])
                CreatePopupMenu = _FakeFn(lambda: 1)
                AppendMenuW = _FakeFn(lambda *_a: 1)
                GetCursorPos = _FakeFn(lambda *_a: 1)
                SetForegroundWindow = _FakeFn(lambda *_a: 1)
                TrackPopupMenu = _FakeFn(lambda *_a: 0)
                DestroyMenu = _FakeFn(lambda *_a: 1)
                DestroyWindow = _FakeFn(lambda _h: (events.append("DestroyWindow"), 1)[-1])
                PostMessageW = _FakeFn(lambda *_a: 1)
                PostQuitMessage = _FakeFn(lambda _c: None)
                LoadImageW = _FakeFn(lambda *_a: 0)
                LoadIconW = _FakeFn(lambda *_a: 0x3000)
                DestroyIcon = _FakeFn(lambda _i: 1)
                SetTimer = _FakeFn(lambda *_a: set_timer_ok)
                KillTimer = _FakeFn(lambda *_a: (events.append("KillTimer"), 1)[-1])
                GetMessageW = _FakeFn(lambda *_a: 0)
                TranslateMessage = _FakeFn(lambda *_a: 1)
                DispatchMessageW = _FakeFn(lambda *_a: 0)

            class _FakeShell32:
                Shell_NotifyIconW = _FakeFn(
                    lambda msg, _nid: (
                        events.append(f"Shell_NotifyIconW:{msg}"),
                        nim_add_ok if msg == 0 else 1,
                    )[-1]
                )

            fake_windll = types.SimpleNamespace(
                user32=_FakeUser32(),
                shell32=_FakeShell32(),
                kernel32=_FakeKernel32(),
            )
            fake_server = types.SimpleNamespace(should_exit=False)
            fake_thread = types.SimpleNamespace(is_alive=lambda: True)
            monkeypatch.setattr(ctypes, "windll", fake_windll)

            if dispatch_timer:
                def _get_msg_once(*_a):
                    if captured_wndproc:
                        # Invoke WM_TIMER (0x0113), TIMER_PAIRING (1) directly via WNDPROC
                        captured_wndproc[0](0x2000, 0x0113, 1, 0)
                    return 0

                fake_windll.user32.GetMessageW = _FakeFn(_get_msg_once)

            rc = run_desktop._run_windows_tray_loop(
                18000,
                fake_server,
                fake_thread,
                db_path=tmp_path / "tray.sqlite3",
            )
            return rc, events

        # (a) Shell_NotifyIconW(NIM_ADD) failure & (b) SetTimer failure must UnregisterClassW
        def _run_expect_fail(nim_add_ok: int, set_timer_ok: int, match: str) -> list[str]:
            events: list[str] = []

            class _FakeKernel32:
                GetModuleHandleW = _FakeFn(lambda _name: 0x1000)

            class _FakeUser32:
                DefWindowProcW = _FakeFn(lambda *_a: 0)
                RegisterWindowMessageW = _FakeFn(lambda _m: 0xC001)
                RegisterClassExW = _FakeFn(lambda _wc: (events.append("RegisterClassExW"), 1)[-1])
                UnregisterClassW = _FakeFn(lambda _c, _h: (events.append("UnregisterClassW"), 1)[-1])
                CreateWindowExW = _FakeFn(lambda *_a: (events.append("CreateWindowExW"), 0x2000)[-1])
                CreatePopupMenu = _FakeFn(lambda: 1)
                AppendMenuW = _FakeFn(lambda *_a: 1)
                GetCursorPos = _FakeFn(lambda *_a: 1)
                SetForegroundWindow = _FakeFn(lambda *_a: 1)
                TrackPopupMenu = _FakeFn(lambda *_a: 0)
                DestroyMenu = _FakeFn(lambda *_a: 1)
                DestroyWindow = _FakeFn(lambda _h: (events.append("DestroyWindow"), 1)[-1])
                PostMessageW = _FakeFn(lambda *_a: 1)
                PostQuitMessage = _FakeFn(lambda _c: None)
                LoadImageW = _FakeFn(lambda *_a: 0)
                LoadIconW = _FakeFn(lambda *_a: 0x3000)
                DestroyIcon = _FakeFn(lambda _i: 1)
                SetTimer = _FakeFn(lambda *_a: set_timer_ok)
                KillTimer = _FakeFn(lambda *_a: 1)
                GetMessageW = _FakeFn(lambda *_a: 0)
                TranslateMessage = _FakeFn(lambda *_a: 1)
                DispatchMessageW = _FakeFn(lambda *_a: 0)

            class _FakeShell32:
                Shell_NotifyIconW = _FakeFn(
                    lambda msg, _nid: (
                        events.append(f"Shell_NotifyIconW:{msg}"),
                        nim_add_ok if msg == 0 else 1,
                    )[-1]
                )

            monkeypatch.setattr(
                ctypes,
                "windll",
                types.SimpleNamespace(user32=_FakeUser32(), shell32=_FakeShell32(), kernel32=_FakeKernel32()),
            )
            with pytest.raises(RuntimeError, match=match):
                run_desktop._run_windows_tray_loop(
                    18000,
                    types.SimpleNamespace(should_exit=False),
                    types.SimpleNamespace(is_alive=lambda: True),
                    db_path=tmp_path / "tray.sqlite3",
                )
            return events

        ev_nim = _run_expect_fail(nim_add_ok=0, set_timer_ok=1, match="notification area")
        assert "DestroyWindow" in ev_nim and "UnregisterClassW" in ev_nim
        assert ev_nim.index("DestroyWindow") < ev_nim.index("UnregisterClassW")

        ev_timer = _run_expect_fail(nim_add_ok=1, set_timer_ok=0, match="pairing prompt timer")
        assert "Shell_NotifyIconW:2" in ev_timer
        assert "DestroyWindow" in ev_timer and "UnregisterClassW" in ev_timer
        assert ev_timer.index("DestroyWindow") < ev_timer.index("UnregisterClassW")

        # (c) Thread.start() failure inside WM_TIMER check_native_pairing_prompt must not raise out of WNDPROC
        from src.hyh import pairing as pairing_mod

        reset_ids: list[str] = []
        fake_pairing = types.SimpleNamespace(
            next_unprompted_for_native_dialog=lambda: {"request_id": "req-r23-1", "verification_code": "123-456"},
            reset_native_prompt=lambda rid: reset_ids.append(rid),
        )
        monkeypatch.setattr(pairing_mod, "GLOBAL_PAIRING", fake_pairing)

        class _ExplodingThread:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                raise RuntimeError("cannot start thread")

        monkeypatch.setattr(run_desktop.threading, "Thread", _ExplodingThread)
        rc, ev_ok = _run_tray_with_fakes(nim_add_ok=1, set_timer_ok=1, dispatch_timer=True)
        assert rc == 0
        assert reset_ids == ["req-r23-1"]
        assert "UnregisterClassW" in ev_ok
