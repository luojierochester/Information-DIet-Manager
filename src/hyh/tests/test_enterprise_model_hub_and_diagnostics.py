from __future__ import annotations

from contextlib import contextmanager
import getpass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import inspect
import json
import math
import os
from pathlib import Path
import re
import shlex
import socket
import stat
import threading
import time
from typing import Any, Dict, Tuple

from fastapi.testclient import TestClient
import pytest

from src.hyh import app as api, db, diagnostics, llm_nutrition, model_manager
from src.hyh.llm_nutrition import save_llm_config

ADMIN_TOKEN = "E2AdminToken_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
COLLECTOR_TOKEN = "E2CollectorToken_abcdefghijklmnopqrstuvwxyz9876543210"
ADMIN_HEADERS = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
COLLECTOR_HEADERS = {"Authorization": f"Bearer {COLLECTOR_TOKEN}"}
BASE_TS = 1770000000000


def _configure_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str = "enterprise.sqlite3") -> Path:
    db_file = tmp_path / name
    monkeypatch.setattr(db, "DB_PATH", db_file)
    monkeypatch.setenv("IDM_ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("IDM_COLLECTOR_TOKEN", COLLECTOR_TOKEN)
    for var in (
        "IDM_EMBEDDING_MODEL_PATH",
        "IDM_CLASSIFIER_MODEL_PATH",
        "IDM_SENTIMENT_MODEL_PATH",
    ):
        monkeypatch.delenv(var, raising=False)
    return db_file


def _start_local_http_server(handler_cls: type[BaseHTTPRequestHandler]) -> Tuple[ThreadingHTTPServer, str, threading.Thread]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    host, port = server.server_address
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://{host}:{port}", thread


def _write_valid_onnx_bundle(
    task_dir: Path,
    *,
    filename: str = "model_quantized.onnx",
    include_id2label: bool = True,
    payload_bytes: bytes = b"\x08\x07" + b"\x00" * 4096,
) -> Path:
    task_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = task_dir / filename
    onnx_path.write_bytes(payload_bytes)
    (task_dir / "tokenizer.json").write_text(
        json.dumps({"version": "1.0", "model": {"type": "WordPiece", "vocab": {"[UNK]": 0}}}),
        encoding="utf-8",
    )
    if include_id2label:
        (task_dir / "id2label.json").write_text(
            json.dumps({"0": "Learning", "1": "Entertainment"}),
            encoding="utf-8",
        )
    return onnx_path


def test_enterprise_endpoints_require_strict_admin_auth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _configure_env(monkeypatch, tmp_path, "auth-boundary.sqlite3")
    monkeypatch.setattr(model_manager, "probe_ollama_tags", lambda *_a, **_k: (False, []))

    assert inspect.iscoroutinefunction(api.models_status)
    assert inspect.iscoroutinefunction(api.diagnostics_bundle)

    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        for route in ("/models/status", "/diagnostics/bundle"):
            unauth = client.get(route)
            assert unauth.status_code == 401
            assert unauth.headers.get("www-authenticate") == "Bearer"
            assert unauth.headers.get("cache-control") == "no-store"
            assert unauth.headers.get("x-content-type-options") == "nosniff"

            collector_resp = client.get(route, headers=COLLECTOR_HEADERS)
            assert collector_resp.status_code == 403
            assert collector_resp.headers.get("cache-control") == "no-store"

            admin_resp = client.get(route, headers=ADMIN_HEADERS)
            assert admin_resp.status_code == 200
            assert admin_resp.headers.get("cache-control") == "no-store"
            assert admin_resp.headers.get("x-content-type-options") == "nosniff"


def test_models_status_onnx_valid_corrupt_and_symlink_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = _configure_env(monkeypatch, tmp_path, "models-inspect.sqlite3")
    models_root = db_file.parent / "models"

    # 1. Valid embedding bundle (no id2label required for embedding)
    _write_valid_onnx_bundle(
        models_root / "embedding",
        filename="model_quantized.onnx",
        include_id2label=False,
        payload_bytes=b"\x08\x07" + b"E" * 8192,
    )

    # 2. Corrupt classifier bundle (0-byte ONNX + malformed id2label.json)
    cls_dir = models_root / "classifier"
    cls_dir.mkdir(parents=True, exist_ok=True)
    (cls_dir / "model.onnx").write_bytes(b"")
    (cls_dir / "tokenizer.json").write_text('{"version":"1.0"}', encoding="utf-8")
    (cls_dir / "id2label.json").write_text("{corrupt-json", encoding="utf-8")

    # 3. Sentiment bundle where the ONNX file is a symlink / Windows reparse point
    outside_secret = tmp_path / "outside_secret.bin"
    outside_secret.write_bytes(b"SECRET_TARGET_BYTES" * 512)
    sent_dir = models_root / "sentiment"
    sent_dir.mkdir(parents=True, exist_ok=True)
    (sent_dir / "tokenizer.json").write_text('{"version":"1.0"}', encoding="utf-8")
    (sent_dir / "id2label.json").write_text('{"0":"positive","1":"negative"}', encoding="utf-8")
    sent_link = sent_dir / "model.onnx"
    created_real_symlink = False
    try:
        os.symlink(outside_secret, sent_link)
        created_real_symlink = True
    except OSError:
        # Unprivileged Windows accounts may disallow os.symlink; simulate reparse point below.
        sent_link.write_bytes(b"simulated-reparse")

    if not created_real_symlink:
        orig_lstat = model_manager.os.lstat

        class _FakeReparseStat:
            def __init__(self, inner: os.stat_result) -> None:
                self._inner = inner
                self.st_mode = inner.st_mode
                self.st_size = inner.st_size
                self.st_file_attributes = getattr(inner, "st_file_attributes", 0) | 0x00000400
                self.st_reparse_tag = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)

            def __getattr__(self, item: str) -> Any:
                return getattr(self._inner, item)

        def fake_lstat(path: Any, *args: Any, **kwargs: Any):
            st = orig_lstat(path, *args, **kwargs)
            if Path(path) == sent_link:
                return _FakeReparseStat(st)
            return st

        monkeypatch.setattr(model_manager.os, "lstat", fake_lstat)

    monkeypatch.setattr(model_manager, "is_onnxruntime_available", lambda: True)
    monkeypatch.setattr(model_manager, "probe_ollama_tags", lambda *_a, **_k: (False, []))

    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50001)) as client:
        resp = client.get("/models/status", headers=ADMIN_HEADERS)
        assert resp.status_code == 200
        body = resp.json()

    # Exact top-level schema
    assert set(body.keys()) == {
        "engine_tier",
        "models_dir",
        "onnx_runtime_available",
        "installed_onnx",
        "ollama",
        "recommended_catalog",
    }
    assert body["engine_tier"] == "onnx_local"
    assert body["onnx_runtime_available"] is True
    assert body["models_dir"] == "<app_data>/models"

    # Never leak tmp_path, drive paths, or OS username in models/status
    serialized = json.dumps(body, ensure_ascii=False)
    assert str(tmp_path) not in serialized
    assert tmp_path.name not in serialized
    assert not re.search(r"[A-Za-z]:\\", serialized)
    assert "SECRET_TARGET_BYTES" not in serialized

    by_task = {entry["task"]: entry for entry in body["installed_onnx"]}
    # Embedding bundle is valid
    assert "embedding" in by_task
    emb = by_task["embedding"]
    assert set(emb.keys()) == {"task", "filename", "valid", "size_mb", "has_tokenizer", "has_id2label"}
    assert emb["filename"] == "model_quantized.onnx"
    assert emb["valid"] is True
    assert emb["has_tokenizer"] is True
    assert emb["has_id2label"] is False
    assert isinstance(emb["size_mb"], (int, float)) and math.isfinite(emb["size_mb"]) and emb["size_mb"] > 0

    # Classifier bundle is present but marked corrupt/invalid
    assert "classifier" in by_task
    cls_entry = by_task["classifier"]
    assert cls_entry["filename"] == "model.onnx"
    assert cls_entry["valid"] is False
    assert cls_entry["size_mb"] == 0.0
    assert cls_entry["has_tokenizer"] is True
    assert cls_entry["has_id2label"] is False

    # Symlink / junction sentiment ONNX was safely rejected (never reported as installed/valid)
    assert "sentiment" not in by_task

    # Recommended catalog reflects live ONNX install state
    catalog_by_id = {entry["id"]: entry for entry in body["recommended_catalog"]}
    for item in body["recommended_catalog"]:
        assert set(item.keys()) == {
            "id",
            "name",
            "runtime",
            "task",
            "approx_size_mb",
            "min_ram_gb",
            "command",
            "installed",
        }
    assert catalog_by_id["onnx-bge-small-zh-int8"]["installed"] is True
    assert catalog_by_id["onnx-modernbert-classifier-int8"]["installed"] is False
    assert catalog_by_id["qwen2.5:1.5b"]["installed"] is False


def test_models_status_rejects_symlinked_models_root_and_tokenizer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = _configure_env(monkeypatch, tmp_path, "symlink-root.sqlite3")
    models_root = db_file.parent / "models"
    _write_valid_onnx_bundle(models_root / "classifier", filename="model.onnx", include_id2label=True)

    # Simulate symlinked models_root: must refuse descent without raising
    orig_is_sym = model_manager._is_symlink_or_junction
    monkeypatch.setattr(
        model_manager,
        "_is_symlink_or_junction",
        lambda p: True if Path(p) == models_root else orig_is_sym(p),
    )
    assert model_manager.inspect_installed_onnx_models(db_file) == []

    # Simulate symlinked tokenizer.json inside a real directory: bundle must be invalid
    tok_path = models_root / "classifier" / "tokenizer.json"
    monkeypatch.setattr(
        model_manager,
        "_is_symlink_or_junction",
        lambda p: True if Path(p) == tok_path else orig_is_sym(p),
    )
    entries = model_manager.inspect_installed_onnx_models(db_file)
    assert len(entries) == 1
    assert entries[0]["task"] == "classifier"
    assert entries[0]["has_tokenizer"] is False
    assert entries[0]["has_id2label"] is True
    assert entries[0]["valid"] is False

    # On Windows, also verify refusal of a real unprivileged NTFS directory junction
    if os.name == "nt":
        import _winapi

        monkeypatch.setattr(model_manager, "_is_symlink_or_junction", orig_is_sym)
        outside_dir = tmp_path / "outside_junction_target"
        _write_valid_onnx_bundle(outside_dir, filename="model.onnx", include_id2label=True)
        junction_dir = models_root / "sentiment"
        _winapi.CreateJunction(str(outside_dir), str(junction_dir))
        try:
            entries_after = model_manager.inspect_installed_onnx_models(db_file)
            assert all(entry["task"] != "sentiment" for entry in entries_after)
        finally:
            os.rmdir(junction_dir)


def test_ollama_probe_reachable_offline_ssrf_redirect_and_body_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = _configure_env(monkeypatch, tmp_path, "ollama-probe.sqlite3")

    # 1. Reachable local loopback Ollama mock server
    class _HealthyOllamaHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/api/tags":
                payload = json.dumps({
                    "models": [
                        {"name": "qwen2.5:1.5b"},
                        {"name": "gemma3:1b"},
                        {"name": "qwen2.5:1.5b"},
                    ]
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *_args):
            return

    server, base_url, thread = _start_local_http_server(_HealthyOllamaHandler)
    try:
        reachable, models = model_manager.probe_ollama_tags(base_url, timeout=0.8)
        assert reachable is True
        assert models == ["qwen2.5:1.5b", "gemma3:1b"]

        # End-to-end via /models/status with saved Ollama config
        save_llm_config(db_file, provider="ollama", base_url=base_url, model="qwen2.5:1.5b")
        with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50002)) as client:
            resp = client.get("/models/status", headers=ADMIN_HEADERS)
            assert resp.status_code == 200
            data = resp.json()
        assert data["engine_tier"] == "ollama_hybrid"
        assert data["ollama"] == {
            "configured": True,
            "reachable": True,
            "endpoint": base_url,
            "active_model": "qwen2.5:1.5b",
            "installed_models": ["qwen2.5:1.5b", "gemma3:1b"],
        }
        cat = {c["id"]: c["installed"] for c in data["recommended_catalog"]}
        assert cat["qwen2.5:1.5b"] is True
        assert cat["gemma3:1b"] is True
        assert cat["qwen3:1.7b"] is False
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    # 2. Offline Ollama (just closed loopback port): never raises, returns (False, [])
    reachable_off, models_off = model_manager.probe_ollama_tags(base_url, timeout=0.2)
    assert reachable_off is False
    assert models_off == []

    # 3. Redirect refusal (302 to metadata endpoint MUST NOT be followed)
    class _RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.end_headers()

        def log_message(self, *_args):
            return

    r_server, r_url, r_thread = _start_local_http_server(_RedirectHandler)
    try:
        ok, mods = model_manager.probe_ollama_tags(r_url, timeout=0.6)
        assert ok is False
        assert mods == []
    finally:
        r_server.shutdown()
        r_server.server_close()
        r_thread.join(timeout=2)

    # 4. Oversize body cap (> 256 KiB rejected safely)
    class _OversizeHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            filler = "a" * (model_manager.MAX_OLLAMA_TAGS_BODY_BYTES + 4096)
            payload = json.dumps({"models": [{"name": "qwen2.5:1.5b"}], "pad": filler}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            return

    o_server, o_url, o_thread = _start_local_http_server(_OversizeHandler)
    try:
        ok, mods = model_manager.probe_ollama_tags(o_url, timeout=0.6)
        assert ok is False
        assert mods == []
    finally:
        o_server.shutdown()
        o_server.server_close()
        o_thread.join(timeout=2)

    # 5. Non-loopback SSRF & DNS rebinding MUST be blocked before opening any socket
    socket_calls = []

    def forbidden_socket(*args: Any, **kwargs: Any):
        socket_calls.append((args, kwargs))
        raise AssertionError("SSRF guard must block before socket creation")

    monkeypatch.setattr(socket, "socket", forbidden_socket)
    for bad_endpoint in (
        "http://169.254.169.254:11434",
        "https://evil.example.com:11434",
        "http://10.0.0.5:11434",
        "http://192.168.1.25:11434",
        "http://0x7f000001:11434",
        "http://user:pass@127.0.0.1:11434",
        "http://127.0.0.1:11434?redirect=1",
    ):
        ok, mods = model_manager.probe_ollama_tags(bad_endpoint, timeout=0.5)
        assert ok is False
        assert mods == []

    # DNS rebinding: localhost resolving to non-loopback IP is rejected before socket creation
    def poisoned_resolver(_host: str, port: int, **_kwargs: Any):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port))]

    ok, mods = model_manager.probe_ollama_tags("http://localhost:11434", timeout=0.5, resolver=poisoned_resolver)
    assert ok is False
    assert mods == []
    assert socket_calls == []

    # Engine tier falls back to heuristic_only when SSRF endpoint is supplied to status
    status = model_manager.get_model_hub_status(
        db_file,
        ollama_endpoint="http://169.254.169.254:11434",
        probe_ollama=True,
    )
    assert status["ollama"]["reachable"] is False
    assert status["ollama"]["endpoint"] == llm_nutrition.DEFAULT_OLLAMA_URL
    assert status["engine_tier"] == "heuristic_only"


def test_diagnostics_bundle_strict_scrubbing_and_accurate_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = _configure_env(monkeypatch, tmp_path, "diagnostics-scrub.sqlite3")
    monkeypatch.setattr(model_manager, "probe_ollama_tags", lambda *_a, **_k: (False, []))
    monkeypatch.setattr(model_manager, "is_onnxruntime_available", lambda: False)

    sensitive_url = "https://private-vault.internal.example/docs/tax-return-2026?secret_key=super_secret_val"
    sensitive_title = "Confidential Medical Records & Payroll 2026"
    sensitive_error = (
        f"RuntimeError: failed reading C:\\Users\\AliceSecret\\private.db and D:\\Vault\\keys.json "
        f"for {sensitive_url} title={sensitive_title} Bearer {ADMIN_TOKEN}"
    )

    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50003)) as client:
        # Fresh DB check: diagnostics must NOT create missing sidecars
        fresh = client.get("/diagnostics/bundle", headers=ADMIN_HEADERS)
        assert fresh.status_code == 200
        fresh_data = fresh.json()
        assert fresh_data["database"]["item_count"] == 0
        assert fresh_data["database"]["visit_count"] == 0
        assert fresh_data["database"]["feed_session_count"] == 0
        assert fresh_data["database"]["sidecars"] == {
            "fts5": False,
            "curation": False,
            "nutrition": False,
            "diet_mode": False,
        }

        # Populate items, visits, feed sessions, diet mode, and FTS5 search sidecar
        assert client.post(
            "/collect",
            headers=COLLECTOR_HEADERS,
            json={
                "url": sensitive_url,
                "title": sensitive_title,
                "text": "Sensitive account password notes should never appear in diagnostics.",
                "ts": BASE_TS,
                "source": "plugin",
                "channel": "edu",
            },
        ).status_code == 200
        assert client.post(
            "/collect/visit",
            headers=COLLECTOR_HEADERS,
            json={
                "url": sensitive_url,
                "visited_at": BASE_TS + 5000,
                "active_dwell_ms": 45000,
                "max_scroll_pct": 85,
            },
        ).status_code == 200
        assert client.post(
            "/collect/feed",
            headers=COLLECTOR_HEADERS,
            json={
                "url": "https://weibo.com/hot/secret-feed",
                "channel": "soc",
                "started_at": BASE_TS + 10000,
                "active_dwell_ms": 12000,
                "scroll_bursts": 4,
            },
        ).status_code == 200
        assert client.post(
            "/diet/mode",
            headers=ADMIN_HEADERS,
            json={"mode": "deep_work"},
        ).status_code == 200
        # Trigger FTS5 sidecar creation
        assert client.get("/items/search?q=Payroll", headers=ADMIN_HEADERS).status_code == 200

        # Insert 12 failed analysis_jobs with sensitive raw exception strings
        with db.get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for idx in range(12):
                ts_ms = BASE_TS + idx * 1000
                conn.execute(
                    """
                    INSERT INTO analysis_jobs (
                        status, input_hash, day, from_ts, to_ts, limit_rows,
                        item_max_created_at, input_count, cache_hit, error,
                        finished_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "failed",
                        f"hash-{idx}",
                        "2026-02-01",
                        BASE_TS,
                        BASE_TS + 100000,
                        5000,
                        ts_ms,
                        1,
                        0,
                        f"{sensitive_error} #{idx}",
                        ts_ms,
                        ts_ms,
                        ts_ms,
                    ),
                )

        resp = client.get("/diagnostics/bundle", headers=ADMIN_HEADERS)
        assert resp.status_code == 200
        bundle = resp.json()

    assert set(bundle.keys()) == {
        "bundle_version",
        "generated_at",
        "app_version",
        "platform",
        "database",
        "engine",
        "recent_errors",
        "privacy_guarantees",
    }
    assert bundle["bundle_version"] == 1
    assert bundle["app_version"] == api.app.version
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z", bundle["generated_at"])

    assert set(bundle["platform"].keys()) == {"os", "python_version", "arch"}
    assert bundle["platform"]["os"]
    assert bundle["platform"]["python_version"]

    db_info = bundle["database"]
    assert set(db_info.keys()) == {
        "schema_version",
        "journal_mode",
        "item_count",
        "visit_count",
        "feed_session_count",
        "sidecars",
    }
    assert db_info["schema_version"] == 1
    assert db_info["journal_mode"] in {"delete", "truncate", "persist", "memory", "wal", "off"}
    assert db_info["item_count"] == 1
    # Plugin collect creates 1 initial visit + explicit /collect/visit creates 2nd visit
    assert db_info["visit_count"] == 2
    assert db_info["feed_session_count"] == 1
    assert db_info["sidecars"] == {
        "fts5": True,
        "curation": True,
        "nutrition": False,
        "diet_mode": True,
    }

    assert bundle["engine"] == {
        "tier": "heuristic_only",
        "onnx_runtime_available": False,
        "ollama_configured": False,
    }

    # Recent errors capped at 10 with ONLY sanitized fixed category/code, status, timestamp
    assert len(bundle["recent_errors"]) == 10
    for err in bundle["recent_errors"]:
        assert set(err.keys()) == {"code", "status", "timestamp"}
        assert err["code"] == "analysis_failed"
        assert err["status"] == "failed"
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z", err["timestamp"])

    assert bundle["privacy_guarantees"] == {
        "contains_urls": False,
        "contains_titles": False,
        "contains_tokens": False,
        "contains_user_paths": False,
    }

    # Strict zero-leak check across the ENTIRE serialized diagnostics JSON
    raw_json = json.dumps(bundle, ensure_ascii=False)
    forbidden_substrings = [
        "private-vault",
        "tax-return",
        "super_secret_val",
        "Confidential",
        "Medical Records",
        "Payroll",
        "weibo.com",
        "http://",
        "https://",
        ADMIN_TOKEN,
        COLLECTOR_TOKEN,
        "Bearer",
        "AliceSecret",
        "RuntimeError",
        "C:\\Users\\",
        "D:\\",
        str(tmp_path),
        tmp_path.name,
        db_file.name,
    ]
    current_user = getpass.getuser()
    if current_user and len(current_user) >= 3:
        forbidden_substrings.append(current_user)
    hostname = socket.gethostname()
    if hostname and len(hostname) >= 4 and hostname.lower() not in {"windows", "linux", "darwin", "amd64"}:
        forbidden_substrings.append(hostname)

    for needle in forbidden_substrings:
        assert needle not in raw_json, f"Diagnostics bundle leaked forbidden string: {needle!r}"
    assert not re.search(r"[A-Za-z]:\\", raw_json), "Diagnostics bundle leaked Windows drive path"
    assert "/Users/" not in raw_json and "/home/" not in raw_json


def test_engine_tier_matrix_and_probe_timeout_clamp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = _configure_env(monkeypatch, tmp_path, "tier-matrix.sqlite3")
    _write_valid_onnx_bundle(db_file.parent / "models" / "embedding", include_id2label=False)

    # Valid ONNX on disk, but onnxruntime missing -> heuristic_only
    monkeypatch.setattr(model_manager, "is_onnxruntime_available", lambda: False)
    monkeypatch.setattr(model_manager, "probe_ollama_tags", lambda *_a, **_k: (False, []))
    s1 = model_manager.get_model_hub_status(db_file)
    assert s1["engine_tier"] == "heuristic_only"

    # onnxruntime available + Ollama reachable with 0 models -> falls back to onnx_local
    monkeypatch.setattr(model_manager, "is_onnxruntime_available", lambda: True)
    monkeypatch.setattr(model_manager, "probe_ollama_tags", lambda *_a, **_k: (True, []))
    s2 = model_manager.get_model_hub_status(db_file)
    assert s2["engine_tier"] == "onnx_local"

    # Ollama reachable with >= 1 model -> ollama_hybrid
    monkeypatch.setattr(model_manager, "probe_ollama_tags", lambda *_a, **_k: (True, ["qwen3:1.7b"]))
    s3 = model_manager.get_model_hub_status(db_file)
    assert s3["engine_tier"] == "ollama_hybrid"

    # Real stalling loopback server verifies strict <= 0.8s timeout clamping even when larger timeout passed
    monkeypatch.undo()
    release_stall = threading.Event()

    class _StallingHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            release_stall.wait(3.0)

        def log_message(self, *_args):
            return

    server, base_url, thread = _start_local_http_server(_StallingHandler)
    try:
        started = time.monotonic()
        ok, mods = model_manager.probe_ollama_tags(base_url, timeout=5.0)
        elapsed = time.monotonic() - started
        assert ok is False
        assert mods == []
        assert elapsed < 1.5
    finally:
        release_stall.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_onnx_bundle_accepts_vocab_txt_and_config_id2label_and_ignores_arbitrary_onnx(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    db_file = _configure_env(monkeypatch, tmp_path, "onnx-vocab-config.sqlite3")
    models_root = db_file.parent / "models"

    # 1. Classifier bundle using vocab.txt + config.json["id2label"] (export_onnx_models.py layout)
    cls_dir = models_root / "classifier"
    cls_dir.mkdir(parents=True, exist_ok=True)
    (cls_dir / "model_quantized.onnx").write_bytes(b"\x08\x07" + b"C" * 4096)
    (cls_dir / "vocab.txt").write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\nlearning\n", encoding="utf-8")
    (cls_dir / "config.json").write_text(
        json.dumps({"id2label": {"0": "Learning", "1": "Entertainment"}}),
        encoding="utf-8",
    )

    # 2. Embedding bundle using model_int8.onnx + vocab.txt only
    emb_dir = models_root / "embedding"
    emb_dir.mkdir(parents=True, exist_ok=True)
    (emb_dir / "model_int8.onnx").write_bytes(b"\x08\x07" + b"E" * 4096)
    (emb_dir / "vocab.txt").write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\nvector\n", encoding="utf-8")

    # 3. Sentiment dir with only an arbitrary non-canonical ONNX filename (foo.onnx) -> MUST be ignored
    sent_dir = models_root / "sentiment"
    _write_valid_onnx_bundle(sent_dir, filename="foo.onnx", include_id2label=True)

    entries = model_manager.inspect_installed_onnx_models(db_file)
    by_task = {entry["task"]: entry for entry in entries}

    assert set(by_task.keys()) == {"classifier", "embedding"}
    assert by_task["classifier"]["filename"] == "model_quantized.onnx"
    assert by_task["classifier"]["has_tokenizer"] is True
    assert by_task["classifier"]["has_id2label"] is True
    assert by_task["classifier"]["valid"] is True

    assert by_task["embedding"]["filename"] == "model_int8.onnx"
    assert by_task["embedding"]["has_tokenizer"] is True
    assert by_task["embedding"]["has_id2label"] is False
    assert by_task["embedding"]["valid"] is True

    # Symlink / reparse point on vocab.txt must be rejected
    orig_is_sym = model_manager._is_symlink_or_junction
    vocab_path = cls_dir / "vocab.txt"
    monkeypatch.setattr(
        model_manager,
        "_is_symlink_or_junction",
        lambda p: True if Path(p) == vocab_path else orig_is_sym(p),
    )
    sym_vocab_entries = {e["task"]: e for e in model_manager.inspect_installed_onnx_models(db_file)}
    assert sym_vocab_entries["classifier"]["has_tokenizer"] is False
    assert sym_vocab_entries["classifier"]["valid"] is False

    # Symlink / reparse point on config.json must be rejected
    config_path = cls_dir / "config.json"
    monkeypatch.setattr(
        model_manager,
        "_is_symlink_or_junction",
        lambda p: True if Path(p) == config_path else orig_is_sym(p),
    )
    sym_cfg_entries = {e["task"]: e for e in model_manager.inspect_installed_onnx_models(db_file)}
    assert sym_cfg_entries["classifier"]["has_id2label"] is False
    assert sym_cfg_entries["classifier"]["valid"] is False

    # Default HuggingFace LABEL_* map in config.json and blank vocab.txt must both be rejected
    monkeypatch.setattr(model_manager, "_is_symlink_or_junction", orig_is_sym)
    (cls_dir / "config.json").write_text(
        json.dumps({"id2label": {"0": "LABEL_0", "1": "LABEL_1"}}),
        encoding="utf-8",
    )
    (emb_dir / "vocab.txt").write_text("   \n\n", encoding="utf-8")
    rejected = {e["task"]: e for e in model_manager.inspect_installed_onnx_models(db_file)}
    assert rejected["classifier"]["has_id2label"] is False
    assert rejected["classifier"]["valid"] is False
    assert rejected["embedding"]["has_tokenizer"] is False
    assert rejected["embedding"]["valid"] is False


def test_onnx_runtime_available_requires_numpy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = _configure_env(monkeypatch, tmp_path, "missing-numpy.sqlite3")
    _write_valid_onnx_bundle(db_file.parent / "models" / "embedding", include_id2label=False)

    monkeypatch.setattr(
        model_manager.importlib.util,
        "find_spec",
        lambda name: object() if name == "onnxruntime" else None,
    )
    assert model_manager.is_onnxruntime_available() is False
    status = model_manager.get_model_hub_status(db_file, probe_ollama=False)
    assert status["onnx_runtime_available"] is False
    assert status["engine_tier"] == "heuristic_only"

    monkeypatch.setattr(
        model_manager.importlib.util,
        "find_spec",
        lambda name: object() if name in {"onnxruntime", "numpy"} else None,
    )
    assert model_manager.is_onnxruntime_available() is True
    status_ready = model_manager.get_model_hub_status(db_file, probe_ollama=False)
    assert status_ready["onnx_runtime_available"] is True
    assert status_ready["engine_tier"] == "onnx_local"


def test_ollama_probe_localhost_multi_address_proportional_timeout(monkeypatch: pytest.MonkeyPatch):
    class _HealthyOllamaHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            payload = json.dumps({"models": [{"name": "qwen2.5:1.5b"}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            return

    server, _base_url, thread = _start_local_http_server(_HealthyOllamaHandler)
    port = server.server_address[1]
    ipv6_timeouts = []
    ipv4_attempted = False
    orig_socket = socket.socket

    class _SlowDeadIPv6Socket:
        def __init__(self) -> None:
            self._timeout: float = 0.0

        def settimeout(self, value: float) -> None:
            self._timeout = float(value)
            ipv6_timeouts.append(self._timeout)

        def connect(self, _addr: Any) -> None:
            # Simulate a blackholed ::1 socket: if ::1 received the whole budget (> 0.30s)
            # it would exhaust the 0.5s deadline and starve 127.0.0.1; with proportional split
            # (~0.25s) it times out quickly and 127.0.0.1 connects cleanly.
            time.sleep(min(self._timeout, 0.12) if self._timeout <= 0.30 else self._timeout)
            raise TimeoutError("simulated ::1 connect timeout")

        def close(self) -> None:
            return

    def fake_socket(family: int, *args: Any, **kwargs: Any):
        nonlocal ipv4_attempted
        if family == socket.AF_INET6:
            return _SlowDeadIPv6Socket()
        if family == socket.AF_INET:
            ipv4_attempted = True
        return orig_socket(family, *args, **kwargs)

    def dual_stack_resolver(_host: str, req_port: int, **_kwargs: Any):
        return [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", req_port)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", req_port)),
        ]

    monkeypatch.setattr(socket, "socket", fake_socket)
    try:
        ok, models = model_manager.probe_ollama_tags(
            f"http://localhost:{port}",
            timeout=0.5,
            resolver=dual_stack_resolver,
        )
        assert ok is True
        assert models == ["qwen2.5:1.5b"]
        assert ipv4_attempted is True
        assert len(ipv6_timeouts) == 1
        assert 0.05 < ipv6_timeouts[0] <= 0.26
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_recommended_catalog_onnx_commands_and_app_version_060(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    db_file = _configure_env(monkeypatch, tmp_path, "catalog-version.sqlite3")
    monkeypatch.setattr(model_manager, "probe_ollama_tags", lambda *_a, **_k: (False, []))

    onnx_entries = {
        entry["id"]: entry
        for entry in model_manager.RECOMMENDED_MODEL_CATALOG
        if entry["runtime"] == "onnx"
    }
    assert onnx_entries
    for entry in onnx_entries.values():
        tokens = shlex.split(entry["command"])
        assert "scripts/export_onnx_models.py" in tokens
        for flag in ("--task", "--model-id", "--output-dir"):
            assert flag in tokens
            flag_idx = tokens.index(flag)
            assert flag_idx + 1 < len(tokens)
            assert tokens[flag_idx + 1] and not tokens[flag_idx + 1].startswith("--")

    assert onnx_entries["onnx-bge-small-zh-int8"]["command"] == (
        "python scripts/export_onnx_models.py --task embedding "
        "--model-id BAAI/bge-small-zh-v1.5 --output-dir models/embedding --pooling cls"
    )
    assert onnx_entries["onnx-modernbert-classifier-int8"]["command"] == (
        "python scripts/export_onnx_models.py --task classifier "
        "--model-id <local-classifier-dir> --output-dir models/classifier"
    )

    assert api.app.version == "0.6.0"
    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50004)) as client:
        resp = client.get("/diagnostics/bundle", headers=ADMIN_HEADERS)
        assert resp.status_code == 200
        assert resp.json()["app_version"] == "0.6.0"

    with db.get_conn() as conn:
        default_bundle = diagnostics.build_diagnostics_bundle(conn, db_file, probe_ollama=False)
    assert default_bundle["app_version"] == "0.6.0"


def test_diagnostics_bundle_calls_model_hub_status_before_sqlite_begin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _configure_env(monkeypatch, tmp_path, "diag-order.sqlite3")
    events = []
    stub_status = {
        "engine_tier": "heuristic_only",
        "models_dir": model_manager.REDACTED_MODELS_DIR,
        "onnx_runtime_available": False,
        "installed_onnx": [],
        "ollama": {
            "configured": False,
            "reachable": False,
            "endpoint": llm_nutrition.DEFAULT_OLLAMA_URL,
            "active_model": None,
            "installed_models": [],
        },
        "recommended_catalog": [],
    }

    orig_get_conn = api.get_conn
    orig_build = diagnostics.build_diagnostics_bundle

    class _TracingConn:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def execute(self, sql: str, *args: Any, **kwargs: Any):
            if str(sql).strip().upper().startswith("BEGIN"):
                events.append("sqlite_BEGIN")
            return self._inner.execute(sql, *args, **kwargs)

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

    @contextmanager
    def tracing_get_conn():
        with orig_get_conn() as real_conn:
            events.append("get_conn_enter")
            yield _TracingConn(real_conn)

    def fake_api_model_status(_db_path: Any) -> Dict[str, Any]:
        events.append("get_model_hub_status")
        return stub_status

    def forbid_inner_model_status(*_args: Any, **_kwargs: Any):
        raise AssertionError("build_diagnostics_bundle must use precomputed model_status outside SQLite BEGIN")

    def tracing_build(conn: Any, db_path: Any = None, **kwargs: Any) -> Dict[str, Any]:
        assert kwargs.get("model_status") is stub_status
        events.append("build_diagnostics_bundle")
        return orig_build(conn._inner, db_path, **kwargs)

    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50005)) as client:
        # Patch after TestClient startup so lifespan DB init isn't mixed into events
        monkeypatch.setattr(api, "get_model_hub_status", fake_api_model_status)
        monkeypatch.setattr(api, "get_conn", tracing_get_conn)
        monkeypatch.setattr(api, "build_diagnostics_bundle", tracing_build)
        monkeypatch.setattr(diagnostics, "get_model_hub_status", forbid_inner_model_status)

        resp = client.get("/diagnostics/bundle", headers=ADMIN_HEADERS)
        assert resp.status_code == 200
        assert resp.json()["app_version"] == "0.6.0"

    assert events == [
        "get_model_hub_status",
        "get_conn_enter",
        "sqlite_BEGIN",
        "build_diagnostics_bundle",
    ]


def test_model_manager_probe_shares_unified_hardened_llm_nutrition_probe():
    assert model_manager.MAX_OLLAMA_PROBE_TIMEOUT_SECONDS == llm_nutrition.MAX_OLLAMA_PROBE_TIMEOUT_SECONDS == 0.8
    assert model_manager.MAX_OLLAMA_TAGS_BODY_BYTES == llm_nutrition.MAX_OLLAMA_TAGS_BODY_BYTES == 256 * 1024
    assert model_manager.MAX_OLLAMA_MODELS_RETURNED == llm_nutrition.MAX_OLLAMA_MODELS_RETURNED == 64

    class _LargeModelListHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            models = [{"name": f"qwen2.5:model-{i}"} for i in range(70)]
            models.insert(1, {"name": "qwen2.5:model-0"})
            payload = json.dumps({"models": models}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            return

    server, base_url, thread = _start_local_http_server(_LargeModelListHandler)
    try:
        ok_mm, mods_mm = model_manager.probe_ollama_tags(base_url, timeout=0.8)
        ok_llm, mods_llm = llm_nutrition.probe_local_ollama(base_url, timeout=0.8)
        assert ok_mm is True and ok_llm is True
        assert mods_mm == mods_llm
        assert len(mods_mm) == 64
        assert len(set(mods_mm)) == 64
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

