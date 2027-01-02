"""Round 23 backend hardening regression tests (CSP, lock isolation, ONNX caching/fallback,
batch nutrition dedup/DB-ID pinning/wall-clock cap, NTFS reparse-point & bounded-read parity,
metabolism cutoff clamping, and curation empty-tag normalization).
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import threading
import time
import types

from fastapi.testclient import TestClient
import pytest

from src.hyh import (
    app as api,
    cognitive_metabolism,
    db,
    llm_nutrition,
    local_analysis_pipeline,
    local_inference,
    model_manager,
    search_engine,
    security,
    static_ui,
    taste_curation,
)
from src.hyh.tests.conftest import ADMIN_TOKEN, COLLECTOR_TOKEN

ADMIN_HEADERS = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
COLLECTOR_HEADERS = {"Authorization": f"Bearer {COLLECTOR_TOKEN}"}
SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schema.sql"


@pytest.fixture
def isolated_client(tmp_path, monkeypatch):
    db_file = tmp_path / "r23_hardening.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", db_file)
    monkeypatch.setattr(api.db, "DB_PATH", db_file)
    monkeypatch.delenv("IDM_CLASSIFIER_MODEL_PATH", raising=False)
    monkeypatch.delenv("IDM_SENTIMENT_MODEL_PATH", raising=False)
    monkeypatch.delenv("IDM_EMBEDDING_MODEL_PATH", raising=False)
    monkeypatch.setattr(local_inference, "_CACHED_ONNX_EMBEDDER_KEY", None)
    monkeypatch.setattr(local_inference, "_CACHED_ONNX_EMBEDDER", None)
    local_analysis_pipeline._CACHED_ONNX_CLASSIFIERS.clear()
    db.init_db(SCHEMA_PATH)
    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        yield client, db_file
    llm_nutrition.close_nutrition_sidecar(db_file)
    taste_curation.close_curation_sidecar(db_file)
    search_engine.close_search_sidecar(db_file)
    local_analysis_pipeline._CACHED_ONNX_CLASSIFIERS.clear()


def _sample_nutrition_json(tag: str = "精读") -> str:
    return json.dumps(
        {
            "diet_quality": "whole_food",
            "sodium_level": 18,
            "category": "Learning",
            "refined_tags": [tag, "架构"],
            "one_line_essence": "结构清晰的深度技术文章，值得精读。",
            "digestion_tip": "结合实践笔记消化核心概念。",
        },
        ensure_ascii=False,
    )


def test_index_csp_omits_invalid_ipv6_bracket_tokens():
    csp = static_ui._INDEX_CSP
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "connect-src 'self' http://127.0.0.1:* http://localhost:* https://127.0.0.1:* https://localhost:*" in csp
    assert "[::1]" not in csp


def test_probe_and_nutrition_config_routes_bypass_operation_lock_and_keep_security_gates(
    isolated_client, monkeypatch
):
    client, _db_file = isolated_client
    probe_lock_free = []

    def _spy_probe(_endpoint=llm_nutrition.DEFAULT_OLLAMA_URL, **_kwargs):
        # Verify _CONFIG_LOCK is NOT held by another thread while outbound Ollama probe runs.
        result: list[bool] = []

        def _try_lock() -> None:
            acquired = llm_nutrition._CONFIG_LOCK.acquire(blocking=False)
            if acquired:
                llm_nutrition._CONFIG_LOCK.release()
            result.append(acquired)

        t = threading.Thread(target=_try_lock)
        t.start()
        t.join(timeout=2.0)
        probe_lock_free.append(bool(result and result[0]))
        return True, ["qwen2.5:3b"]

    monkeypatch.setattr(llm_nutrition, "probe_local_ollama", _spy_probe)
    monkeypatch.setattr(model_manager, "probe_local_ollama", _spy_probe)

    # 1. Security boundaries remain 100% enforced (401 unauth, 403 collector, 400 missing confirm, 413 body limit)
    for path in ("/models/status", "/diagnostics/bundle", "/nutrition/config"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers=COLLECTOR_HEADERS).status_code == 403
    assert client.post("/nutrition/config", json={"provider": "disabled"}).status_code == 401
    assert client.post(
        "/nutrition/config",
        headers={**COLLECTOR_HEADERS, "X-IDM-Confirm": "update-llm-config"},
        json={"provider": "disabled"},
    ).status_code == 403
    assert client.post(
        "/nutrition/config",
        headers=ADMIN_HEADERS,
        json={"provider": "disabled"},
    ).status_code == 400
    assert client.post(
        "/nutrition/config",
        headers={**ADMIN_HEADERS, "X-IDM-Confirm": "update-llm-config"},
        content=b"{" + b" " * 5000 + b"}",
    ).status_code == 413

    # 2. Holding operation_lock must NOT stall any of the 4 exempted probe/config routes
    gate = api.app.state.operation_lock
    client.portal.call(gate.acquire)
    try:
        res_models = client.get("/models/status", headers=ADMIN_HEADERS)
        assert res_models.status_code == 200
        assert res_models.json()["ollama"]["reachable"] is True

        res_diag = client.get("/diagnostics/bundle", headers=ADMIN_HEADERS)
        assert res_diag.status_code == 200
        assert res_diag.json()["privacy_guarantees"]["contains_tokens"] is False

        res_cfg_get = client.get("/nutrition/config?probe_ollama=true", headers=ADMIN_HEADERS)
        assert res_cfg_get.status_code == 200
        assert res_cfg_get.json()["ollama_detected"] is True

        res_cfg_post = client.post(
            "/nutrition/config",
            headers={**ADMIN_HEADERS, "X-IDM-Confirm": "update-llm-config"},
            json={"provider": "ollama", "base_url": "http://127.0.0.1:11434", "model": "qwen2.5:3b"},
        )
        assert res_cfg_post.status_code == 200
        assert res_cfg_post.json()["provider"] == "ollama"
        assert res_cfg_post.json()["ollama_detected"] is True
        assert gate.locked()
    finally:
        client.portal.call(gate.release)

    assert probe_lock_free and all(probe_lock_free), "Ollama probe must run outside _CONFIG_LOCK"


def test_onnx_sequence_classifier_cached_by_fingerprint_and_metabolism_never_500s_on_broken_classifier(
    isolated_client, tmp_path, monkeypatch
):
    client, db_file = isolated_client

    # 1. OnnxSequenceClassifier caching & fingerprint invalidation
    model_dir = tmp_path / "models" / "classifier"
    model_dir.mkdir(parents=True)
    onnx_file = model_dir / "model.onnx"
    onnx_file.write_bytes(b"v1-weights")

    init_calls = 0

    class _CountingClassifier:
        sep_token = "</s>"

        def __init__(self, target, default_id2label=None):
            nonlocal init_calls
            init_calls += 1
            self.target = target
            self.default_id2label = default_id2label

        def predict_batch(self, texts):
            return [("Learning", 0.9, {"Learning": 0.9}) for _ in texts]

    monkeypatch.setattr(local_analysis_pipeline, "OnnxSequenceClassifier", _CountingClassifier)

    m1 = local_analysis_pipeline._load_optional_onnx_classifier(
        "IDM_CLASSIFIER_MODEL_PATH",
        "classifier",
        local_analysis_pipeline.DEFAULT_CLASSIFIER_ID2LABEL,
        db_file,
    )
    m2 = local_analysis_pipeline._load_optional_onnx_classifier(
        "IDM_CLASSIFIER_MODEL_PATH",
        "classifier",
        local_analysis_pipeline.DEFAULT_CLASSIFIER_ID2LABEL,
        db_file,
    )
    assert m1 is not None and m1 is m2
    assert init_calls == 1

    # Fingerprint change triggers reload cleanly
    onnx_file.write_bytes(b"v2-weights-updated-length")
    m3 = local_analysis_pipeline._load_optional_onnx_classifier(
        "IDM_CLASSIFIER_MODEL_PATH",
        "classifier",
        local_analysis_pipeline.DEFAULT_CLASSIFIER_ID2LABEL,
        db_file,
    )
    assert m3 is not None and m3 is not m1
    assert init_calls == 2

    # Removal clears cached slot
    onnx_file.unlink()
    m4 = local_analysis_pipeline._load_optional_onnx_classifier(
        "IDM_CLASSIFIER_MODEL_PATH",
        "classifier",
        local_analysis_pipeline.DEFAULT_CLASSIFIER_ID2LABEL,
        db_file,
    )
    assert m4 is None
    assert "classifier" not in local_analysis_pipeline._CACHED_ONNX_CLASSIFIERS

    # 2. Broken explicit IDM_CLASSIFIER_MODEL_PATH must NEVER brick GET /dashboard/metabolism (500)
    now_ms = int(time.time() * 1000)
    seed_items = [
        {"url": "https://mail.qq.com/cgi-bin/frame", "title": "Local Mail Tool", "text": "Inbox utility workflow", "ts": now_ms - 3000, "source": "plugin", "channel": "other"},
        {"url": "https://arxiv.org/abs/2601.00042", "title": "Attention Mechanism Study", "text": "Deep learning research paper", "ts": now_ms - 2000, "source": "plugin", "channel": "edu"},
        {"url": "https://unmatched.example.test/essay", "title": "Quiet Essay", "text": "Long form calm essay about architecture", "ts": now_ms - 1000, "source": "plugin", "channel": "news"},
    ]
    for item in seed_items:
        res = client.post("/collect", headers=ADMIN_HEADERS, json=item)
        assert res.status_code == 200
    with db.get_conn() as conn:
        ids = [int(r[0]) for r in conn.execute("SELECT id FROM items ORDER BY id ASC").fetchall()]
    assert len(ids) == 3

    # Human curation on item 3 should still apply during fallback!
    assert client.post(
        "/curation/item",
        headers={**ADMIN_HEADERS, "X-IDM-Confirm": "update-curation"},
        json={"item_id": ids[2], "custom_category": "Shopping"},
    ).status_code == 200

    monkeypatch.setenv("IDM_CLASSIFIER_MODEL_PATH", str(tmp_path / "does_not_exist_model"))
    res_meta = client.get("/dashboard/metabolism?days=7", headers=ADMIN_HEADERS)
    assert res_meta.status_code == 200
    nodes = res_meta.json()["constellation"]["nodes"]
    assert len(nodes) == 3
    by_id = {int(n["id"]): n["category"] for n in nodes}
    assert by_id[ids[0]] == "tools"
    assert by_id[ids[1]] == "learning"
    assert by_id[ids[2]] == "shopping"


def test_auto_discovered_corrupt_onnx_embedder_falls_back_cleanly_while_explicit_still_raises(
    isolated_client, tmp_path, monkeypatch, caplog
):
    client, db_file = isolated_client
    embed_dir = db_file.parent / "models" / "embedding"
    embed_dir.mkdir(parents=True)
    (embed_dir / "model.onnx").write_bytes(b"corrupt-partial-onnx-bytes")

    secret_path_marker = "SECRET_USER_PATH_SHOULD_NOT_LEAK"
    monkeypatch.setattr(local_inference, "_ort", object())
    monkeypatch.setattr(local_inference, "_np", object())

    def _corrupt_embedder(_target):
        raise RuntimeError(f"failed reading C:\\Users\\{secret_path_marker}\\model.onnx")

    monkeypatch.setattr(local_inference, "OnnxTextEmbedder", _corrupt_embedder)
    local_inference._CACHED_ONNX_EMBEDDER_KEY = "stale"
    local_inference._CACHED_ONNX_EMBEDDER = object()  # type: ignore[assignment]

    # Default auto-discovered corrupt embedder falls back cleanly without path leak
    caplog.clear()
    with caplog.at_level("WARNING", logger=local_inference.__name__):
        assert local_inference.get_active_onnx_embedder(db_file) is None
    assert local_inference._CACHED_ONNX_EMBEDDER_KEY is None
    assert local_inference._CACHED_ONNX_EMBEDDER is None
    assert any("RuntimeError" in rec.message for rec in caplog.records)
    assert all(secret_path_marker not in rec.message for rec in caplog.records)
    assert local_inference.active_embedding_spec(db_file)[0] == local_inference.DEFAULT_CONCEPT_EMBEDDING_MODEL

    # Ingestion, summary, and search remain 200 OK instead of 500
    now_ms = int(time.time() * 1000)
    assert client.post(
        "/collect",
        headers=ADMIN_HEADERS,
        json={"url": "https://example.test/corrupt-fallback", "title": "Fallback Test", "text": "Content", "ts": now_ms, "source": "plugin"},
    ).status_code == 200
    assert client.get("/dashboard/summary", headers=ADMIN_HEADERS).status_code == 200
    assert client.get("/items/search?q=Fallback", headers=ADMIN_HEADERS).status_code == 200

    # Explicit IDM_EMBEDDING_MODEL_PATH still raises strictly
    monkeypatch.setenv("IDM_EMBEDDING_MODEL_PATH", str(embed_dir))
    with pytest.raises(RuntimeError):
        local_inference.get_active_onnx_embedder(db_file)
    assert local_inference._CACHED_ONNX_EMBEDDER_KEY is None
    assert local_inference._CACHED_ONNX_EMBEDDER is None


def test_batch_nutrition_dedups_across_pages_pins_database_id_and_enforces_wall_clock_cap(
    isolated_client, monkeypatch
):
    client, db_file = isolated_client
    headers = ADMIN_HEADERS
    confirm_headers = {**headers, "X-IDM-Confirm": "update-llm-config"}
    monkeypatch.setattr(llm_nutrition, "probe_local_ollama", lambda *_a, **_kw: (False, []))
    assert client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={"provider": "ollama", "base_url": "http://127.0.0.1:11434", "model": "qwen2.5:3b"},
    ).status_code == 200

    # Seed 205 items so page 1 has 200 rows and page 2 has the rest
    base_ts = 1790200000000
    with db.get_conn() as conn:
        for i in range(1, 206):
            conn.execute(
                """
                INSERT INTO items (url, url_hash, title, text, content_hash, ts, source, lang, channel, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'plugin', 'zh', 'edu', ?)
                """,
                (
                    f"https://example.test/batch-{i}",
                    f"uh-{i:04d}",
                    f"Article {i}",
                    f"Body text {i}",
                    f"ch-{i:04d}",
                    base_ts + i * 1000,
                    base_ts + i * 1000,
                ),
            )

    # Mark the first 200 newest items as already cached so the scan MUST advance to page 2 (OFFSET 200)
    with db.get_conn() as conn:
        db_id = llm_nutrition._read_db_id_from_conn(conn)
        newest_200 = conn.execute(
            "SELECT id, content_hash FROM items ORDER BY ts DESC, id DESC LIMIT 200"
        ).fetchall()
    with llm_nutrition._DB_LOCK:
        for r in newest_200:
            llm_nutrition._persist_nutrition_row(
                db_file,
                item_id=int(r["id"]),
                content_hash=str(r["content_hash"]),
                validated=llm_nutrition.parse_and_validate_nutrition_json(_sample_nutrition_json()),
                config={"provider": "ollama", "model": "qwen2.5:3b"},
                database_id=db_id,
            )

    # 1. Concurrent insert between page 1 and page 2 shifts an already-seen item onto page 2:
    #    dedup ensures zero duplicate transport calls & zero duplicate results.
    conn_calls = 0

    @contextmanager
    def _shifting_conn_factory():
        nonlocal conn_calls
        conn_calls += 1
        with db.get_conn() as conn:
            if conn_calls == 2:
                # Insert 2 brand-new items BEFORE page 2 query so 2 items from page 1 shift into OFFSET 200!
                for k in (1, 2):
                    conn.execute(
                        """
                        INSERT INTO items (url, url_hash, title, text, content_hash, ts, source, lang, channel, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, 'plugin', 'zh', 'edu', ?)
                        """,
                        (
                            f"https://example.test/concurrent-{k}",
                            f"uh-conc-{k}",
                            f"Concurrent {k}",
                            f"Body concurrent {k}",
                            f"ch-conc-{k}",
                            base_ts + (500 + k) * 1000,
                            base_ts + (500 + k) * 1000,
                        ),
                    )
                conn.commit()
            yield conn

    llm_calls: list[str] = []

    def _recording_transport(_cfg, prompt):
        llm_calls.append(prompt)
        return _sample_nutrition_json()

    batch_out = llm_nutrition.analyze_batch_nutrition_two_phase(
        db_file,
        conn_factory=_shifting_conn_factory,
        limit=5,
        scope="recent",
        force=False,
        transport_fn=_recording_transport,
    )
    returned_ids = [int(it["item_id"]) for it in batch_out["items"]]
    assert len(returned_ids) == len(set(returned_ids)), "Batch results must never contain duplicate item IDs"
    assert len(llm_calls) == len(returned_ids)
    # 200 cached items from page 1 must NOT be double-counted when 2 shift onto page 2
    assert batch_out["cached"] == 200

    # 2. Mid-scan database_id replacement raises NutritionConflictError
    replace_calls = 0

    @contextmanager
    def _replacing_db_conn_factory():
        nonlocal replace_calls
        replace_calls += 1
        with db.get_conn() as conn:
            if replace_calls == 2:
                conn.execute("UPDATE items_revision SET database_id = 'replaced-db-id-r23' WHERE singleton = 1")
                conn.commit()
            yield conn

    # Make sure page 1 is all cached (including concurrent inserts) so page 2 is queried
    with db.get_conn() as conn:
        cur_db_id = llm_nutrition._read_db_id_from_conn(conn)
        top_200 = conn.execute(
            "SELECT id, content_hash FROM items ORDER BY ts DESC, id DESC LIMIT 200"
        ).fetchall()
    with llm_nutrition._DB_LOCK:
        for r in top_200:
            llm_nutrition._persist_nutrition_row(
                db_file,
                item_id=int(r["id"]),
                content_hash=str(r["content_hash"]),
                validated=llm_nutrition.parse_and_validate_nutrition_json(_sample_nutrition_json()),
                config={"provider": "ollama", "model": "qwen2.5:3b"},
                database_id=cur_db_id,
            )

    with pytest.raises(llm_nutrition.NutritionConflictError, match="replaced"):
        llm_nutrition.analyze_batch_nutrition_two_phase(
            db_file,
            conn_factory=_replacing_db_conn_factory,
            limit=5,
            scope="recent",
            force=False,
            transport_fn=_recording_transport,
        )

    # 3. Wall-clock batch deadline stops remaining targets cleanly
    clock = {"t": 1000.0}
    monkeypatch.setattr(llm_nutrition.time, "monotonic", lambda: clock["t"])
    timed_calls = 0

    def _slow_transport(_cfg, _prompt):
        nonlocal timed_calls
        timed_calls += 1
        clock["t"] += 15.0
        return _sample_nutrition_json()

    capped = llm_nutrition.analyze_batch_nutrition_two_phase(
        db_file,
        conn_factory=db.get_conn,
        limit=4,
        scope="recent",
        force=True,
        transport_fn=_slow_transport,
        batch_deadline_seconds=10.0,
    )
    assert timed_calls == 1
    assert capped["analyzed"] == 1
    assert capped["failed"] == 3
    assert capped["last_error"] is not None and "time limit" in capped["last_error"]


def test_reparse_point_and_bounded_read_parity_across_db_sidecars_onnx_and_configs(
    tmp_path, monkeypatch
):
    regular = tmp_path / "regular.txt"
    regular.write_text("ok", encoding="utf-8")
    assert security.is_symlink_or_reparse_point(regular) is False
    assert security.is_symlink_or_reparse_point(tmp_path / "nonexistent.txt") is False
    assert security.is_symlink_or_reparse_point(regular / "child.txt") is False

    # Real Windows NTFS directory junction check (no admin privileges required)
    if os.name == "nt":
        real_dir = tmp_path / "real_target_dir"
        real_dir.mkdir()
        (real_dir / "model.onnx").write_bytes(b"onnx")
        junction_dir = tmp_path / "ntfs_junction_dir"
        rc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction_dir), str(real_dir)],
            capture_output=True,
            text=True,
        )
        if rc.returncode == 0:
            try:
                assert security.is_symlink_or_reparse_point(junction_dir) is True
                assert local_inference.resolve_onnx_file(junction_dir) is None
                assert local_inference.resolve_onnx_file(junction_dir / "model.onnx") is None
            finally:
                subprocess.run(["cmd", "/c", "rmdir", str(junction_dir)], capture_output=True)

    # Simulated Windows reparse-point attribute (0x400) via os.lstat across every hardened module
    reparse_targets: set[Path] = set()
    real_lstat = os.lstat

    def _fake_lstat(p, *args, **kwargs):
        st = real_lstat(p, *args, **kwargs)
        if Path(p) in reparse_targets:
            return types.SimpleNamespace(
                st_mode=st.st_mode,
                st_size=st.st_size,
                st_file_attributes=0x00000400,
                st_reparse_tag=0,
            )
        return st

    monkeypatch.setattr(os, "lstat", _fake_lstat)
    monkeypatch.setattr(os, "name", "nt")

    fake_rep = tmp_path / "reparse_probe.bin"
    fake_rep.write_bytes(b"x")
    reparse_targets.add(fake_rep)
    assert security.is_symlink_or_reparse_point(fake_rep) is True

    # 1) db._configured_db_path() & db.init_db() reject reparse points
    monkeypatch.setenv("IDM_DB_PATH", str(fake_rep))
    with pytest.raises(RuntimeError, match="symbolic link"):
        db._configured_db_path()
    monkeypatch.delenv("IDM_DB_PATH", raising=False)

    db_file = tmp_path / "app.sqlite3"
    wal_file = Path(f"{db_file}-wal")
    wal_file.write_bytes(b"wal")
    reparse_targets.add(wal_file)
    monkeypatch.setattr(db, "DB_PATH", db_file)
    with pytest.raises(RuntimeError, match="symbolic link"):
        db.init_db(SCHEMA_PATH)
    reparse_targets.discard(wal_file)
    wal_file.unlink()

    # 2) search_engine & taste_curation reject reparse points on -wal sidecars
    fts_wal = Path(f"{search_engine.fts_sidecar_path(db_file)}-wal")
    fts_wal.write_bytes(b"x")
    reparse_targets.add(fts_wal)
    with pytest.raises(RuntimeError, match="symbolic link"):
        search_engine._reject_sidecar_symlinks(search_engine.fts_sidecar_path(db_file))
    reparse_targets.discard(fts_wal)

    cur_wal = Path(f"{taste_curation.curation_sidecar_path(db_file)}-wal")
    cur_wal.write_bytes(b"x")
    reparse_targets.add(cur_wal)
    with pytest.raises(RuntimeError, match="symbolic link"):
        taste_curation._reject_sidecar_symlinks(taste_curation.curation_sidecar_path(db_file))
    reparse_targets.discard(cur_wal)

    # 3) local_inference.resolve_onnx_file rejects reparse points on .onnx and .onnx.data
    onnx_dir = tmp_path / "onnx_rep"
    onnx_dir.mkdir()
    onnx_bin = onnx_dir / "model.onnx"
    onnx_bin.write_bytes(b"onnx")
    assert local_inference.resolve_onnx_file(onnx_dir) == onnx_bin
    reparse_targets.add(onnx_bin)
    assert local_inference.resolve_onnx_file(onnx_dir) is None
    assert local_inference.resolve_onnx_file(onnx_bin) is None
    reparse_targets.discard(onnx_bin)
    onnx_ext = Path(f"{onnx_bin}.data")
    onnx_ext.write_bytes(b"weights")
    reparse_targets.add(onnx_ext)
    assert local_inference.resolve_onnx_file(onnx_dir) is None
    assert local_inference.resolve_onnx_file(onnx_bin) is None
    reparse_targets.discard(onnx_ext)

    # 4) cognitive_metabolism diet_mode.json: reparse rejection + <= 8 KiB bounded read
    diet_sidecar = cognitive_metabolism._mode_sidecar_path(db_file)
    assert diet_sidecar is not None
    diet_sidecar.write_text('{"mode":"detox","updated_at":1}', encoding="utf-8")
    reparse_targets.add(diet_sidecar)
    with pytest.raises(RuntimeError, match="symbolic link"):
        cognitive_metabolism.get_active_diet_mode(db_file)
    with pytest.raises(RuntimeError, match="symbolic link"):
        cognitive_metabolism.set_active_diet_mode(db_file, "deep_work")
    reparse_targets.discard(diet_sidecar)

    # Oversized (> 8 KiB) diet_mode.json falls back cleanly to balanced without reading unboundedly
    diet_sidecar.write_text('{"mode":"detox","pad":"' + ("a" * 9000) + '"}', encoding="utf-8")
    assert cognitive_metabolism.get_active_diet_mode(db_file)["mode"] == "balanced"

    # 5) llm_nutrition llm_config.json & sidecar: reparse rejection + <= 8 KiB bounded read
    cfg_path = llm_nutrition.llm_config_path(db_file)
    cfg_path.write_text('{"version":1,"provider":"ollama"}', encoding="utf-8")
    reparse_targets.add(cfg_path)
    with pytest.raises(RuntimeError, match="symbolic link"):
        llm_nutrition.load_raw_llm_config(db_file)
    with pytest.raises(RuntimeError, match="symbolic link"):
        llm_nutrition.save_llm_config(db_file, provider="disabled")
    reparse_targets.discard(cfg_path)

    cfg_path.write_text('{"version":1,"provider":"ollama","pad":"' + ("b" * 9000) + '"}', encoding="utf-8")
    assert llm_nutrition.load_raw_llm_config(db_file)["provider"] == "disabled"

    nutri_wal = Path(f"{llm_nutrition.nutrition_sidecar_path(db_file)}-wal")
    nutri_wal.write_bytes(b"x")
    reparse_targets.add(nutri_wal)
    with pytest.raises(RuntimeError, match="symbolic link"):
        llm_nutrition._get_nutrition_conn(db_file, create_if_missing=False)
    reparse_targets.discard(nutri_wal)


def test_metabolism_cutoff_clamped_at_zero_and_curation_empty_sanitized_tags_normalize_to_none(
    isolated_client,
):
    client, db_file = isolated_client

    # 1. cognitive_metabolism cutoff_ms clamps at 0 for early epoch now_ms
    with db.get_conn() as conn:
        result = cognitive_metabolism.compute_cognitive_metabolism(
            conn, db_file, days=7, now_ms=1_000
        )
    assert result["schema_version"] == 1
    assert result["generated_at"] == 1_000
    assert result["window_delta"]["has_baseline"] is False

    # 2. taste_curation normalizes custom_tags=["###", "[]"] -> None (not "[]") and prunes empty row
    res_item = client.post(
        "/collect",
        headers=ADMIN_HEADERS,
        json={"url": "https://example.test/tag-norm", "title": "Tag Norm", "text": "Body", "ts": 1790209000000, "source": "plugin"},
    )
    assert res_item.status_code == 200
    with db.get_conn() as conn:
        item_id = int(conn.execute("SELECT id FROM items ORDER BY id DESC LIMIT 1").fetchone()[0])

    # Empty-after-sanitization tags on an uncurated item return None and leave no stale "[]" row
    r1 = client.post(
        "/curation/item",
        headers={**ADMIN_HEADERS, "X-IDM-Confirm": "update-curation"},
        json={"item_id": item_id, "custom_tags": ["###", "[]"]},
    )
    assert r1.status_code == 200
    assert r1.json()["curation"]["custom_tags"] is None
    assert taste_curation.enrich_items_with_curation(db_file, [item_id]) == {}

    # Set real tags, then pass ["###"] -> clears custom_tags to None while preserving starred=True
    r2 = client.post(
        "/curation/item",
        headers={**ADMIN_HEADERS, "X-IDM-Confirm": "update-curation"},
        json={"item_id": item_id, "starred": True, "custom_tags": ["电影"]},
    )
    assert r2.status_code == 200
    assert r2.json()["curation"]["custom_tags"] == ["电影"]

    r3 = client.post(
        "/curation/item",
        headers={**ADMIN_HEADERS, "X-IDM-Confirm": "update-curation"},
        json={"item_id": item_id, "custom_tags": ["###"]},
    )
    assert r3.status_code == 200
    assert r3.json()["curation"]["starred"] is True
    assert r3.json()["curation"]["custom_tags"] is None
    enriched = taste_curation.enrich_items_with_curation(db_file, [item_id])[item_id]
    assert enriched["custom_tags"] is None
