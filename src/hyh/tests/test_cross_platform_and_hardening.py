"""Comprehensive regression tests for Pod 1 cross-platform storage & security hardening."""
from __future__ import annotations

import ast
import asyncio
import errno
import hashlib
import inspect
import json
import logging
import os
from pathlib import Path
import secrets
import sqlite3
import stat
import sys
import threading
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from src.hyh import app as api, data_management, db, ingestion_parsers, models, pairing, security, static_ui
from src.hyh.data_management import canonical_items
from src.hyh.security import (
    DEFAULT_ORIGINS,
    LocalSecurity,
    _database_lock_path,
    credential_path,
    fsync_directory,
    open_private_file_nofollow,
    process_ownership,
    protect_private_directory,
    protect_private_files,
    write_new_credentials,
)

ADMIN_TOKEN = "a" * 43
COLLECTOR_TOKEN = "c" * 43
ADMIN_HEADERS = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
COLLECTOR_HEADERS = {"Authorization": f"Bearer {COLLECTOR_TOKEN}"}
EXT_ORIGIN = "chrome-extension://" + ("b" * 32)
SCHEMA = Path(__file__).resolve().parents[1] / "schema.sql"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "hardening" / "test.sqlite3")
    monkeypatch.setenv("IDM_ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("IDM_COLLECTOR_TOKEN", COLLECTOR_TOKEN)
    with TestClient(
        api.app,
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    ) as c:
        yield c


def sample_item(idx: int = 1, **overrides):
    return {
        "url": f"https://example.invalid/hardening-{idx}",
        "title": f"Hardening synthetic {idx}",
        "text": "Synthetic reading content",
        "ts": 1790208000000 + idx,
        "source": "plugin",
        **overrides,
    }


def test_fsync_directory_windows_noop_and_posix_behavior(tmp_path, monkeypatch):
    # Windows path is a safe no-op
    monkeypatch.setattr(security.os, "name", "nt")
    fsync_directory(tmp_path)

    # Simulated POSIX path opens with O_DIRECTORY, calls fsync, always closes fd
    monkeypatch.setattr(security.os, "name", "posix")
    monkeypatch.setattr(security.os, "O_DIRECTORY", 0x10000, raising=False)
    events: list[tuple[str, object]] = []
    monkeypatch.setattr(security.os, "open", lambda path, flags: (events.append(("open", flags)), 99)[1])
    monkeypatch.setattr(security.os, "fsync", lambda fd: events.append(("fsync", fd)))
    monkeypatch.setattr(security.os, "close", lambda fd: events.append(("close", fd)))

    fsync_directory(tmp_path)
    assert events == [("open", os.O_RDONLY | 0x10000), ("fsync", 99), ("close", 99)]

    # Ignored fsync errnos (EINVAL / EBADF / EROFS) still close fd cleanly
    for err in (errno.EINVAL, errno.EBADF, errno.EROFS):
        closed: list[int] = []
        monkeypatch.setattr(security.os, "open", lambda *_a: 77)
        monkeypatch.setattr(
            security.os,
            "fsync",
            lambda _fd, e=err: (_ for _ in ()).throw(OSError(e, "unsupported")),
        )
        monkeypatch.setattr(security.os, "close", lambda fd: closed.append(fd))
        fsync_directory(tmp_path)
        assert closed == [77]

    # Unexpected fsync errors (e.g. EIO) still propagate AND close fd
    closed.clear()
    monkeypatch.setattr(security.os, "open", lambda *_a: 88)
    monkeypatch.setattr(
        security.os,
        "fsync",
        lambda _fd: (_ for _ in ()).throw(OSError(errno.EIO, "io failure")),
    )
    with pytest.raises(OSError) as exc_info:
        fsync_directory(tmp_path)
    assert exc_info.value.errno == errno.EIO
    assert closed == [88]


def test_open_private_file_nofollow_posix_and_windows_protections(tmp_path, monkeypatch):
    # POSIX simulation: ELOOP raises RuntimeError about symlinks; non-regular file closes fd & raises
    monkeypatch.setattr(security.os, "name", "posix")
    monkeypatch.setattr(security.os, "O_NOFOLLOW", 0x20000, raising=False)
    seen_flags: list[int] = []

    def raise_eloop(_path, flags, _mode=0o600):
        seen_flags.append(flags)
        raise OSError(errno.ELOOP, "symlink loop")

    monkeypatch.setattr(security.os, "open", raise_eloop)
    with pytest.raises(RuntimeError, match="symlinks are not allowed"):
        open_private_file_nofollow(tmp_path / "link.bin", os.O_RDONLY)
    assert seen_flags == [os.O_RDONLY | 0x20000]

    closed: list[int] = []
    monkeypatch.setattr(security.os, "open", lambda *_a: 55)
    monkeypatch.setattr(security.os, "fstat", lambda _fd: SimpleNamespace(st_mode=stat.S_IFIFO | 0o600))
    monkeypatch.setattr(security.os, "close", lambda fd: closed.append(fd))
    with pytest.raises(RuntimeError, match="expected a regular file"):
        open_private_file_nofollow(tmp_path / "pipe.bin", os.O_RDONLY)
    assert closed == [55]

    # Windows simulation: rejects reparse points and directories before opening
    monkeypatch.setattr(security.os, "name", "nt")
    monkeypatch.setattr(security.os.path, "lexists", lambda _p: True)
    monkeypatch.setattr(
        security.os,
        "lstat",
        lambda _p: SimpleNamespace(
            st_mode=stat.S_IFREG | 0o600,
            st_file_attributes=security._FILE_ATTRIBUTE_REPARSE_POINT,
        ),
    )
    with pytest.raises(RuntimeError, match="symlinks and reparse points are not allowed"):
        open_private_file_nofollow(tmp_path / "reparse.bin", os.O_RDONLY)

    monkeypatch.setattr(
        security.os,
        "lstat",
        lambda _p: SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_file_attributes=0),
    )
    with pytest.raises(RuntimeError, match="expected a regular file"):
        open_private_file_nofollow(tmp_path / "dir", os.O_RDONLY)


def test_process_ownership_hardens_fresh_parent_and_distinguishes_non_contention_oserror(tmp_path, monkeypatch):
    protected_dirs: list[Path] = []
    real_protect_dir = security.protect_private_directory

    def tracked_protect_dir(path: Path):
        protected_dirs.append(Path(path))
        return real_protect_dir(path)

    monkeypatch.setattr(security, "protect_private_directory", tracked_protect_dir)
    fresh_db = tmp_path / "brand-new-dir" / "idm.sqlite3"
    with process_ownership(fresh_db):
        assert fresh_db.parent.is_dir()
    assert protected_dirs == [fresh_db.parent]

    # Re-entering an existing directory does not re-trigger fresh-parent hardening
    protected_dirs.clear()
    with process_ownership(fresh_db):
        pass
    assert protected_dirs == []

    # Non-contention OSError during OS locking must NOT masquerade as "Another IDM process"
    if os.name == "nt":
        import msvcrt

        monkeypatch.setattr(
            msvcrt,
            "locking",
            lambda *_a: (_ for _ in ()).throw(OSError(errno.EINVAL, "unsupported lock")),
        )
    else:
        import fcntl

        monkeypatch.setattr(
            fcntl,
            "flock",
            lambda *_a: (_ for _ in ()).throw(OSError(errno.EOPNOTSUPP, "unsupported lock")),
        )
    with pytest.raises(RuntimeError) as exc_info:
        with process_ownership(fresh_db):
            pass
    assert "Another IDM process" not in str(exc_info.value)
    assert "Could not lock database ownership file" in str(exc_info.value)


def test_posix_protect_private_files_and_directory_reject_symlinks_and_use_fchmod(tmp_path, monkeypatch):
    monkeypatch.setattr(security.os, "name", "posix")
    monkeypatch.setattr(security.os, "O_NOFOLLOW", 0x20000, raising=False)
    monkeypatch.setattr(security.os, "O_NONBLOCK", 0x4000, raising=False)

    target_file = tmp_path / "secret.sqlite3"
    target_dir = tmp_path / "secret-dir"

    # Regular file & directory succeed using fchmod on the open fd
    fchmod_calls: list[tuple[int, int]] = []
    closed_fds: list[int] = []
    monkeypatch.setattr(security.os.path, "lexists", lambda _p: True)
    monkeypatch.setattr(security.os, "open", lambda p, _flags: 101 if str(p) == str(target_file) else 102)
    monkeypatch.setattr(
        security.os,
        "fstat",
        lambda fd: SimpleNamespace(st_mode=(stat.S_IFREG | 0o644) if fd == 101 else (stat.S_IFDIR | 0o755)),
    )
    monkeypatch.setattr(security.os, "fchmod", lambda fd, mode: fchmod_calls.append((fd, mode)), raising=False)
    monkeypatch.setattr(security.os, "close", lambda fd: closed_fds.append(fd))

    protect_private_files([target_file])
    protect_private_directory(target_dir)
    assert fchmod_calls == [(101, 0o600), (102, 0o700)]
    assert closed_fds == [101, 102]

    # Wrong entry types (directory passed to protect_private_files, file passed to protect_private_directory) are rejected
    with pytest.raises(RuntimeError, match="expected a regular file"):
        protect_private_files([target_dir])
    with pytest.raises(RuntimeError, match="expected a directory"):
        protect_private_directory(target_file)

    # Dangling symlink (lexists=True, exists=False) triggers ELOOP and raises RuntimeError
    monkeypatch.setattr(
        security.os,
        "open",
        lambda _p, _flags: (_ for _ in ()).throw(OSError(errno.ELOOP, "dangling symlink")),
    )
    with pytest.raises(RuntimeError, match="symlinks are not allowed"):
        protect_private_files([tmp_path / "dangling-link"])
    with pytest.raises(RuntimeError, match="symlinks are not allowed"):
        protect_private_directory(tmp_path / "dangling-dir-link")

    # LocalSecurity.load() rejects symlink credential file without overwriting it
    monkeypatch.delenv("IDM_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("IDM_COLLECTOR_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="symlinks are not allowed"):
        LocalSecurity.load(tmp_path / "symlink-cred.sqlite3")


def test_database_lock_path_case_insensitivity_on_macos_and_windows_only(tmp_path, monkeypatch):
    # macOS APFS is case-insensitive by default: synthetic.LOCK collides with synthetic.lock
    monkeypatch.setattr(security.os, "name", "posix")
    monkeypatch.setattr(security.sys, "platform", "darwin")
    with pytest.raises(RuntimeError, match="conflicts with its process lock file"):
        _database_lock_path(tmp_path / "synthetic.LOCK")

    # Linux is case-sensitive: synthetic.LOCK does not collide with synthetic.lock
    monkeypatch.setattr(security.sys, "platform", "linux")
    assert _database_lock_path(tmp_path / "synthetic.LOCK").name == "synthetic.lock"


def test_write_new_credentials_checks_lexists_and_fsyncs_parent(tmp_path, monkeypatch):
    cred = tmp_path / "creds.credentials.json"
    fsynced: list[Path] = []
    monkeypatch.setattr(security, "fsync_directory", lambda p: fsynced.append(Path(p)))

    write_new_credentials(cred)
    assert cred.is_file()
    assert fsynced == [tmp_path]

    # Dangling symlink at target must block replace=False via lexists()
    dangling = tmp_path / "dangling.credentials.json"
    real_lexists = security.os.path.lexists
    monkeypatch.setattr(
        security.os.path,
        "lexists",
        lambda p: True if Path(p) == dangling else real_lexists(p),
    )
    with pytest.raises(RuntimeError, match="Credential file already exists"):
        write_new_credentials(dangling, replace=False)


def test_default_origins_include_ipv6_loopback_and_static_ui_has_no_duplicate_headers(tmp_path, monkeypatch):
    assert "http://[::1]:5173" in DEFAULT_ORIGINS
    assert "http://[::1]:4173" in DEFAULT_ORIGINS

    fake_dist = tmp_path / "dist"
    fake_dist.mkdir()
    (fake_dist / "index.html").write_text("<!doctype html><html><head></head><body>ok</body></html>", encoding="utf-8")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "ipv6-ui.sqlite3")
    monkeypatch.setenv("IDM_ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("IDM_COLLECTOR_TOKEN", COLLECTOR_TOKEN)
    monkeypatch.setenv("IDM_SERVE_FRONTEND", "1")
    monkeypatch.setenv("IDM_FRONTEND_DIST", str(fake_dist))

    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
        res = c.get("/")
        assert res.status_code == 200
        cc_values = res.headers.get_list("cache-control")
        cto_values = res.headers.get_list("x-content-type-options")
        assert cc_values == ["no-store"]
        assert cto_values == ["nosniff"]

        # IPv6 loopback dev origin is accepted by CORS by default
        cors_res = c.get("/items", headers={**ADMIN_HEADERS, "Origin": "http://[::1]:5173"})
        assert cors_res.status_code == 200
        assert cors_res.headers["access-control-allow-origin"] == "http://[::1]:5173"


def test_nutrition_item_path_variants_never_acquire_operation_lock(client):
    gate = api.app.state.operation_lock
    client.portal.call(gate.acquire)
    try:
        # Even while operation_lock is held, signed/spaced/encoded item_id paths bypass operation_lock
        for path in (
            "/nutrition/analyze/9999",
            "/nutrition/analyze/+9999",
            "/nutrition/analyze/%2B9999",
            "/nutrition/analyze/%209999%20",
            "/nutrition/analyze/9_999",
        ):
            res = client.post(path, headers=ADMIN_HEADERS)
            assert res.status_code == 404, f"Unexpected status {res.status_code} for {path}: {res.text}"
        assert gate.locked()
    finally:
        client.portal.call(gate.release)


def test_pairing_slots_are_isolated_from_authenticated_request_slots(client):
    pairing_slots = api.app.state.pairing_slots
    for _ in range(2):
        client.portal.call(pairing_slots.acquire)
    try:
        # Pairing requests hit their own 503 capacity ceiling
        challenge = hashlib.sha256(b"x" * 43).hexdigest()
        blocked = client.post(
            "/pair/request",
            headers={"Origin": EXT_ORIGIN},
            json={"client_name": "Ext", "code_challenge": challenge},
        )
        assert blocked.status_code == 503
        assert blocked.headers["retry-after"] == "5"
        assert blocked.headers["access-control-allow-origin"] == EXT_ORIGIN

        # Authenticated collector & admin traffic remain completely unaffected
        assert api.app.state.request_slots._value == 4
        assert client.post("/collect", headers=COLLECTOR_HEADERS, json=sample_item(1)).status_code == 200
        assert client.get("/items", headers=ADMIN_HEADERS).json()["total"] == 1
    finally:
        for _ in range(2):
            client.portal.call(pairing_slots.release)


def test_embeddings_reindex_uses_analysis_lock_not_operation_lock(client):
    # Holding operation_lock does NOT block /embeddings/reindex
    op_gate = api.app.state.operation_lock
    client.portal.call(op_gate.acquire)
    try:
        res = client.post("/embeddings/reindex", headers=ADMIN_HEADERS)
        assert res.status_code == 200
        assert op_gate.locked()
    finally:
        client.portal.call(op_gate.release)

    # Holding analysis_lock DOES gate /embeddings/reindex with 503
    an_gate = api.app.state.analysis_lock
    client.portal.call(an_gate.acquire)
    try:
        busy = client.post("/embeddings/reindex", headers=ADMIN_HEADERS)
        assert busy.status_code == 503
        assert busy.headers["retry-after"] == "5"
    finally:
        client.portal.call(an_gate.release)


def test_all_eleven_db_sidecar_routes_are_async_and_drained_by_work_owner(tmp_path, monkeypatch):
    route_handlers = (
        api.list_items,
        api.ranked_search_items,
        api.similar_items,
        api.dashboard_attention,
        api.analyze_history,
        api.get_analyze_job,
        api.get_analyze_result,
        api.inference_status,
        api.dashboard_cognitive_metabolism,
        api.update_diet_mode,
        api.read_diet_pulse,
    )
    for handler in route_handlers:
        assert inspect.iscoroutinefunction(handler), f"{handler.__name__} must be async def"

    # Smoke-test every single converted route end-to-end over HTTP
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "owned-routes.sqlite3")
    monkeypatch.setenv("IDM_ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("IDM_COLLECTOR_TOKEN", COLLECTOR_TOKEN)
    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
        assert c.post("/collect", headers=COLLECTOR_HEADERS, json=sample_item(1)).status_code == 200
        item_id = c.get("/items", headers=ADMIN_HEADERS).json()["items"][0]["id"]
        assert c.get("/items/search?q=Hardening", headers=ADMIN_HEADERS).status_code == 200
        assert c.get(f"/items/{item_id}/similar", headers=ADMIN_HEADERS).status_code == 200
        assert c.get("/dashboard/attention", headers=ADMIN_HEADERS).status_code == 200
        assert c.get("/analyze/history", headers=ADMIN_HEADERS).status_code == 200
        job_id = c.post("/analyze/run_full", headers=ADMIN_HEADERS).json()["job_id"]
        assert c.get(f"/analyze/jobs/{job_id}", headers=ADMIN_HEADERS).status_code == 200
        assert c.get(f"/analyze/result/{job_id}", headers=ADMIN_HEADERS).status_code == 200
        assert c.get("/inference/status", headers=ADMIN_HEADERS).status_code == 200
        assert c.get("/dashboard/metabolism", headers=ADMIN_HEADERS).status_code == 200
        assert c.post("/diet/mode", headers=ADMIN_HEADERS, json={"mode": "deep_work"}).json()["mode"] == "deep_work"
        assert c.get("/diet/pulse", headers=COLLECTOR_HEADERS).json()["mode"] == "deep_work"

    # Verify work_owner.drain() actually waits for an in-flight GET /items worker
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "owned-read.sqlite3")
    monkeypatch.setenv("IDM_ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("IDM_COLLECTOR_TOKEN", COLLECTOR_TOKEN)
    entered, release, exited = threading.Event(), threading.Event(), threading.Event()
    real_list_sync = api._list_items_sync

    def slow_list_sync(**kwargs):
        entered.set()
        try:
            assert release.wait(5)
            return real_list_sync(**kwargs)
        finally:
            exited.set()

    monkeypatch.setattr(api, "_list_items_sync", slow_list_sync)

    async def scenario():
        import httpx

        async with api.app.router.lifespan_context(api.app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=api.app, client=("127.0.0.1", 51000)),
                base_url="http://127.0.0.1",
                headers=ADMIN_HEADERS,
            ) as http:
                req_task = asyncio.create_task(http.get("/items"))
                assert await asyncio.to_thread(entered.wait, 5)
                drain_task = asyncio.create_task(api.app.state.work_owner.drain())
                await asyncio.sleep(0.05)
                assert not drain_task.done()
                assert not exited.is_set()
                release.set()
                resp = await asyncio.wait_for(req_task, 5)
                await asyncio.wait_for(drain_task, 5)
                assert resp.status_code == 200
                assert exited.is_set()

    asyncio.run(scenario())


def test_app_main_disables_proxy_headers():
    source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    run_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "run"
    ]
    assert run_calls
    main_call = run_calls[-1]
    kw = {k.arg: k.value for k in main_call.keywords}
    assert "proxy_headers" in kw
    assert isinstance(kw["proxy_headers"], ast.Constant) and kw["proxy_headers"].value is False


def test_analyze_history_uses_single_read_transaction_snapshot(client, monkeypatch):
    executed_sql: list[str] = []
    real_get_conn = api.get_conn

    from contextlib import contextmanager

    @contextmanager
    def traced_get_conn(*args, **kwargs):
        with real_get_conn(*args, **kwargs) as conn:
            conn.set_trace_callback(executed_sql.append)
            yield conn

    monkeypatch.setattr(api, "get_conn", traced_get_conn)
    assert client.get("/analyze/history", headers=ADMIN_HEADERS).status_code == 200
    normalized = [sql.strip().upper() for sql in executed_sql]
    begin_idx = next(i for i, sql in enumerate(normalized) if sql == "BEGIN")
    count_idx = next(i for i, sql in enumerate(normalized) if "SELECT COUNT(*)" in sql and "ANALYSIS_RUNS" in sql)
    select_idx = next(i for i, sql in enumerate(normalized) if "FROM ANALYSIS_RUNS" in sql and "LIMIT" in sql)
    assert begin_idx < count_idx < select_idx


def test_pairing_clear_on_lifespan_and_reset_native_prompt(tmp_path, monkeypatch):
    coord = pairing.PairingCoordinator()
    nonce = coord.issue_desktop_bootstrap("http://127.0.0.1:5173", ttl_seconds=60.0)
    verifier = secrets.token_urlsafe(32)
    challenge = hashlib.sha256(verifier.encode("utf-8")).hexdigest()
    req = coord.create_pairing_request(origin=EXT_ORIGIN, client_name="Ext", code_challenge=challenge)
    first = coord.next_unprompted_for_native_dialog()
    assert first is not None and first["request_id"] == req["request_id"]
    assert coord.next_unprompted_for_native_dialog() is None

    # reset_native_prompt re-enables native prompt if OS dialog failed to display
    assert coord.reset_native_prompt(req["request_id"]) is True
    second = coord.next_unprompted_for_native_dialog()
    assert second is not None and second["request_id"] == req["request_id"]
    assert coord.reset_native_prompt("nonexistent") is False

    # clear() wipes desktop ticket, pending pairings, and rate history
    coord.clear()
    assert coord.list_pending() == []
    assert coord.consume_desktop_bootstrap(nonce, origin="http://127.0.0.1:5173") is False

    # Lifespan clears GLOBAL_PAIRING on both startup and shutdown
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "lifespan-pair.sqlite3")
    monkeypatch.setenv("IDM_ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("IDM_COLLECTOR_TOKEN", COLLECTOR_TOKEN)
    api.GLOBAL_PAIRING.create_pairing_request(origin=EXT_ORIGIN, client_name="Stale", code_challenge=challenge)
    assert len(api.GLOBAL_PAIRING.list_pending()) == 1
    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
        assert api.GLOBAL_PAIRING.list_pending() == []
        assert c.post("/pair/request", headers={"Origin": EXT_ORIGIN}, json={"code_challenge": challenge}).status_code == 200
        assert len(api.GLOBAL_PAIRING.list_pending()) == 1
    assert api.GLOBAL_PAIRING.list_pending() == []


def test_analysis_duration_ms_uses_monotonic_clock_not_wall_clock(client, monkeypatch):
    wall_ms = [2_000_000_000_000]
    mono_sec = [500.0]

    def fake_now_ms():
        current = wall_ms[0]
        # Simulate wall clock stepping backwards by 10 seconds on each call
        wall_ms[0] -= 10_000
        return current

    def fake_monotonic():
        current = mono_sec[0]
        mono_sec[0] += 0.05
        return current

    monkeypatch.setattr(api, "_now_ms", fake_now_ms)
    monkeypatch.setattr(api.time, "monotonic", fake_monotonic)

    res = client.post("/analyze/run_full", headers=ADMIN_HEADERS)
    assert res.status_code == 200
    job_id = res.json()["job_id"]
    job = client.get(f"/analyze/jobs/{job_id}", headers=ADMIN_HEADERS).json()
    assert job["duration_ms"] >= 0
    assert job["metrics_json"]["duration_ms"] >= 0


def test_url_port_zero_rejected_as_422_and_restore_sanitize_error_is_422(client, monkeypatch):
    bad_url = "http://example.invalid:0/page"
    assert client.post("/collect", headers=COLLECTOR_HEADERS, json=sample_item(1, url=bad_url)).status_code == 422
    assert (
        client.post(
            "/collect/visit",
            headers=COLLECTOR_HEADERS,
            json={"url": bad_url, "visited_at": 1790208000000, "active_dwell_ms": 1000},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/collect/feed",
            headers=COLLECTOR_HEADERS,
            json={"url": bad_url, "channel": "soc", "started_at": 1790208000000, "active_dwell_ms": 1000},
        ).status_code
        == 422
    )

    # Restore rejects port 0 cleanly as 422
    bad_items = [sample_item(1, url=bad_url)]
    bad_backup = {
        "format": "idm-page-records",
        "version": 1,
        "exported_at": 1790208000000,
        "items": bad_items,
        "sha256": hashlib.sha256(canonical_items(bad_items)).hexdigest(),
    }
    assert (
        client.post(
            "/data/restore",
            headers={**ADMIN_HEADERS, "X-IDM-Confirm": "replace-records"},
            json=bad_backup,
        ).status_code
        == 422
    )

    # Unexpected ValueError inside sanitize_ingest_url during restore also returns 422 (not 500)
    good_items = [sample_item(2)]
    good_backup = {
        "format": "idm-page-records",
        "version": 1,
        "exported_at": 1790208000000,
        "items": good_items,
        "sha256": hashlib.sha256(canonical_items(good_items)).hexdigest(),
    }
    monkeypatch.setattr(
        data_management,
        "sanitize_ingest_url",
        lambda _u: (_ for _ in ()).throw(ValueError("synthetic bad url")),
    )
    res = client.post(
        "/data/restore",
        headers={**ADMIN_HEADERS, "X-IDM-Confirm": "replace-records"},
        json=good_backup,
    )
    assert res.status_code == 422


def test_delete_item_isolates_sidecar_eviction_failures_and_still_checkpoints_wal(client, monkeypatch, caplog):
    assert client.post("/collect", headers=COLLECTOR_HEADERS, json=sample_item(1)).status_code == 200
    item_id = client.get("/items", headers=ADMIN_HEADERS).json()["items"][0]["id"]

    calls: list[str] = []
    monkeypatch.setattr(
        data_management,
        "evict_item_nutrition",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("synthetic secret nutrition boom")),
    )
    monkeypatch.setattr(
        data_management,
        "evict_item_curation",
        lambda *_a, **_k: calls.append("curation_evicted"),
    )
    monkeypatch.setattr(data_management, "_is_wal_mode", lambda _conn: True)
    monkeypatch.setattr(data_management, "_checkpoint_wal_after_delete", lambda: calls.append("wal_checkpointed"))

    caplog.set_level(logging.WARNING, logger="uvicorn.error")
    res = client.delete(
        f"/items/{item_id}",
        headers={**ADMIN_HEADERS, "X-IDM-Confirm": "delete-record"},
    )
    assert res.status_code == 200
    assert res.json() == {"deleted": 1, "analysis_cleared": True}
    assert calls == ["curation_evicted", "wal_checkpointed"]
    assert any("nutrition_sidecar" in rec.message and "RuntimeError" in rec.message for rec in caplog.records)
    assert "synthetic secret nutrition boom" not in caplog.text


def test_empty_items_delete_and_replace_still_rotate_database_id_when_feed_sessions_exist(client, monkeypatch):
    # Record feed telemetry with ZERO rows in primary `items` table
    feed = client.post(
        "/collect/feed",
        headers=COLLECTOR_HEADERS,
        json={
            "url": "https://weibo.com/home",
            "channel": "soc",
            "started_at": 1790208000000,
            "active_dwell_ms": 15000,
            "scroll_bursts": 8,
        },
    )
    assert feed.status_code == 200 and feed.json()["recorded"] == 1
    assert client.get("/items", headers=ADMIN_HEADERS).json()["total"] == 0

    # Simulate sidecar unlink failure on DELETE /data: rotated database_id must still wipe feed_sessions!
    monkeypatch.setattr(
        data_management,
        "remove_curation_sidecar",
        lambda _p: (_ for _ in ()).throw(OSError("synthetic file busy")),
    )
    with db.get_conn() as conn:
        db_id_before = conn.execute("SELECT database_id FROM items_revision WHERE singleton = 1").fetchone()[0]

    assert client.delete("/data", headers={**ADMIN_HEADERS, "X-IDM-Confirm": "delete-all"}).status_code == 200
    with db.get_conn() as conn:
        db_id_after_delete = conn.execute("SELECT database_id FROM items_revision WHERE singleton = 1").fetchone()[0]
    assert db_id_after_delete != db_id_before

    # Sidecar auto-resets because database_id rotated
    from src.hyh.taste_curation import summarize_feed_snacking

    summary = summarize_feed_snacking(db.DB_PATH, from_ts=0, to_ts=2_000_000_000_000)
    assert summary["session_count"] == 0

    # Same guarantee for POST /data/restore?mode=replace with empty items backup
    assert (
        client.post(
            "/collect/feed",
            headers=COLLECTOR_HEADERS,
            json={
                "url": "https://zhihu.com/",
                "channel": "soc",
                "started_at": 1790208010000,
                "active_dwell_ms": 12000,
                "scroll_bursts": 5,
            },
        ).status_code
        == 200
    )
    empty_backup = {
        "format": "idm-page-records",
        "version": 1,
        "exported_at": 1790208020000,
        "items": [],
        "sha256": hashlib.sha256(canonical_items([])).hexdigest(),
    }
    res = client.post(
        "/data/restore?mode=replace",
        headers={**ADMIN_HEADERS, "X-IDM-Confirm": "replace-records"},
        json=empty_backup,
    )
    assert res.status_code == 200
    with db.get_conn() as conn:
        db_id_after_restore = conn.execute("SELECT database_id FROM items_revision WHERE singleton = 1").fetchone()[0]
    assert db_id_after_restore != db_id_after_delete
    assert summarize_feed_snacking(db.DB_PATH, from_ts=0, to_ts=2_000_000_000_000)["session_count"] == 0


def test_static_ui_oserror_returns_clean_json_without_path_leak(tmp_path, monkeypatch, caplog):
    secret_dist = tmp_path / "SYNTHETIC_SECRET_DIST_PATH"
    secret_dist.mkdir()
    index = secret_dist / "index.html"
    index.write_text("<html><head></head><body>hi</body></html>", encoding="utf-8")
    monkeypatch.setenv("IDM_SERVE_FRONTEND", "1")
    monkeypatch.setenv("IDM_FRONTEND_DIST", str(secret_dist))

    # FileNotFoundError race -> returns None (404 at route layer)
    monkeypatch.setattr(Path, "read_bytes", lambda _self: (_ for _ in ()).throw(FileNotFoundError("vanished")))
    assert static_ui.serve_ui_asset("/") is None

    # PermissionError -> 500 JSON without leaking path
    caplog.set_level(logging.WARNING, logger="uvicorn.error")
    monkeypatch.setattr(
        Path,
        "read_bytes",
        lambda _self: (_ for _ in ()).throw(PermissionError(f"denied {secret_dist}")),
    )
    resp = static_ui.serve_ui_asset("/")
    assert resp is not None and resp.status_code == 500
    body = json.loads(resp.body.decode("utf-8"))
    assert body == {"detail": "Static asset unavailable"}
    assert "SYNTHETIC_SECRET_DIST_PATH" not in resp.body.decode("utf-8")
    assert "SYNTHETIC_SECRET_DIST_PATH" not in caplog.text


def test_prepare_item_rejects_bad_chars_past_truncation_limit_and_feed_channel_strips():
    for bad in ("\x00", "\ud800", "\udfff"):
        raw = {
            "url": "https://example.invalid/long-bad",
            "title": "Synthetic title",
            "text": ("a" * 1200) + bad + "tail",
            "ts": 1790208000000,
            "source": "import",
        }
        with pytest.raises(ValueError, match="null bytes or lone Unicode surrogates"):
            ingestion_parsers._prepare_item(raw)

    # FeedTelemetryRequest.channel strips surrounding whitespace and normalizes whitespace-only to None
    req_trimmed = models.FeedTelemetryRequest(
        url="https://example.invalid/feed",
        channel="  ent  ",
        started_at=1790208000000,
        active_dwell_ms=5000,
    )
    assert req_trimmed.channel == "ent"
    req_blank = models.FeedTelemetryRequest(
        url="https://example.invalid/feed",
        channel="   \t  ",
        started_at=1790208000000,
        active_dwell_ms=5000,
    )
    assert req_blank.channel is None


def test_init_db_rejects_symlinks_on_posix_and_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "symlink.sqlite3")
    monkeypatch.setattr(db.os.path, "islink", lambda p: Path(p) == db.DB_PATH)
    with pytest.raises(RuntimeError, match="symbolic link"):
        db.init_db(SCHEMA)


def test_configured_db_path_rejects_leaf_symlink_and_real_posix_kernel_protections(tmp_path, monkeypatch):
    target_link = tmp_path / "leaf-link.sqlite3"
    monkeypatch.setenv("IDM_DB_PATH", str(target_link))
    real_is_symlink = Path.is_symlink
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: True if str(self) == str(target_link) else real_is_symlink(self),
    )
    with pytest.raises(RuntimeError, match="symbolic link"):
        db._configured_db_path()

    # On POSIX CI (Ubuntu/macOS), also exercise real OS symlinks, fchmod 0o600/0o700, and fsync_directory
    if os.name != "nt":
        monkeypatch.undo()
        real_dir = tmp_path / "real-posix"
        real_dir.mkdir()
        real_file = real_dir / "real.sqlite3"
        real_file.write_bytes(b"")
        os.chmod(real_file, 0o644)
        os.chmod(real_dir, 0o755)
        protect_private_directory(real_dir)
        protect_private_files([real_file])
        assert real_dir.stat().st_mode & 0o777 == 0o700
        assert real_file.stat().st_mode & 0o777 == 0o600
        fsync_directory(real_dir)

        dangling = real_dir / "dangling.sqlite3"
        os.symlink(real_dir / "missing-target.sqlite3", dangling)
        with pytest.raises(RuntimeError, match="symlinks are not allowed"):
            protect_private_files([dangling])
        with pytest.raises(RuntimeError, match="symlinks are not allowed"):
            open_private_file_nofollow(dangling, os.O_RDONLY)
        monkeypatch.setenv("IDM_DB_PATH", str(dangling))
        with pytest.raises(RuntimeError, match="symbolic link"):
            db._configured_db_path()

