"""Round 20 comprehensive regression suite for HYH analytics, search, nutrition, curation & inference."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import socket
import sqlite3
import ssl
import struct
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.hyh import (
    attention_metrics,
    cognitive_metabolism,
    llm_nutrition,
    local_inference,
    search_engine,
    taste_curation,
)
SCHEMA_SQL = (Path(__file__).resolve().parents[1] / "schema.sql").read_text(encoding="utf-8")


def _decode_json(raw: str | None):
    return json.loads(raw) if raw else None


def _create_items_db(tmp_path: Path, name: str = "r20.sqlite3") -> tuple[Path, sqlite3.Connection]:
    db_path = tmp_path / name
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    return db_path, conn


def _insert_item(
    conn: sqlite3.Connection,
    *,
    url: str,
    title: str,
    text: str = "",
    ts: int = 1_700_000_000_000,
    source: str = "plugin",
    channel: str = "edu",
    with_embedding: bool = True,
) -> int:
    url_hash = f"h_{abs(hash((url, ts)))}_{ts}"
    cur = conn.execute(
        """
        INSERT INTO items (url, url_hash, title, text, ts, source, channel, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (url, url_hash, title, text, ts, source, channel, ts),
    )
    item_id = int(cur.lastrowid)
    if with_embedding:
        vecs, model_name, dim = local_inference.embed_texts([f"{title} {text}"])
        vec = vecs[0]
        conn.execute(
            """
            INSERT INTO embeddings (item_id, model, dim, vector, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (item_id, model_name, dim, struct.pack(f"<{len(vec)}f", *vec), ts),
        )
    conn.execute(
        "UPDATE items_revision SET revision = revision + 1 WHERE singleton = 1",
    )
    conn.commit()
    return item_id


# ---------------------------------------------------------------------------
# 1. llm_nutrition.py (B1, B2, B3, A3, A1/C1)
# ---------------------------------------------------------------------------
class TestLlmNutritionHardening:
    def test_b1_connection_close_socket_resolved_and_deadline_applied(self) -> None:
        timeouts: list[float] = []

        class FakeSock:
            def settimeout(self, t: float) -> None:
                timeouts.append(t)

        fake_sock = FakeSock()
        # Simulate http.client.HTTPConnection.getresponse() clearing conn.sock on Connection: close
        conn = SimpleNamespace(sock=None)
        resp_fp_raw = SimpleNamespace(fp=SimpleNamespace(raw=SimpleNamespace(_sock=fake_sock)))
        assert llm_nutrition._extract_response_socket(conn, resp_fp_raw) is fake_sock

        resp_fp_direct = SimpleNamespace(fp=SimpleNamespace(_sock=fake_sock))
        assert llm_nutrition._extract_response_socket(conn, resp_fp_direct) is fake_sock

        class TrickleResp:
            def __init__(self, payload: bytes) -> None:
                self._buf = io.BytesIO(payload)
                self.fp = SimpleNamespace(raw=SimpleNamespace(_sock=fake_sock))

            def read1(self, n: int) -> bytes:
                return self._buf.read(min(n, 4))

        data = llm_nutrition._read_with_deadline(
            TrickleResp(b'{"ok":true}'),
            1024,
            time.monotonic() + 5.0,
            sock=None,
        )
        assert data == b'{"ok":true}'
        assert len(timeouts) >= 2
        assert all(t > 0 for t in timeouts)

        # Already expired deadline must raise TimeoutError immediately
        with pytest.raises(TimeoutError):
            llm_nutrition._read_with_deadline(
                TrickleResp(b"slow"),
                1024,
                time.monotonic() - 0.01,
                sock=None,
            )

    def test_b2_strips_utf16_surrogates_and_parses_prose_with_braces(self, tmp_path: Path) -> None:
        raw_with_surrogates = (
            "Note {context for reader}: Here is your label:\n"
            '{"diet_quality":"whole_food","sodium_level":12,"category":"Learning",'
            '"refined_tags":["深读\ud800标签","科普\udfff"],'
            '"one_line_essence":"扎实\ud83d精粹内容",'
            '"digestion_tip":"慢读\udc00消化"}\n'
            "Trailing {footnote} text."
        )
        parsed = llm_nutrition.parse_and_validate_nutrition_json(raw_with_surrogates)
        assert parsed["diet_quality"] == "whole_food"
        assert parsed["sodium_level"] == 12
        assert parsed["category"] == "Learning"
        # No lone surrogates may survive — encoding as strict UTF-8 must succeed for SQLite
        for field_val in (
            parsed["one_line_essence"],
            parsed["digestion_tip"],
            *parsed["refined_tags"],
        ):
            field_val.encode("utf-8", errors="strict")

        # Verify SQLite insert into nutrition sidecar succeeds cleanly
        db_path, conn = _create_items_db(tmp_path)
        try:
            nut_conn = llm_nutrition._get_nutrition_conn(db_path, create_if_missing=True)
            assert nut_conn is not None
            nut_conn.execute(
                """
                INSERT INTO item_nutrition (
                    item_id, content_hash, diet_quality, sodium_level, category,
                    refined_tags, one_line_essence, digestion_tip, provider, model, analyzed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    1,
                    "hash1",
                    parsed["diet_quality"],
                    parsed["sodium_level"],
                    parsed["category"],
                    json.dumps(parsed["refined_tags"], ensure_ascii=False),
                    parsed["one_line_essence"],
                    parsed["digestion_tip"],
                    "ollama",
                    "test",
                    1_700_000_000_000,
                ),
            )
            nut_conn.commit()
        finally:
            llm_nutrition.close_nutrition_sidecar(db_path)
            conn.close()

    def test_b3_localhost_dns_verification_fails_closed_on_non_loopback(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Valid loopback resolution
        def good_resolver(host: str, port: int, type: int = 0):
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)),
                (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", port, 0, 0)),
            ]

        verified = llm_nutrition._resolve_and_verify_loopback_ips(
            "localhost", 11434, resolver=good_resolver
        )
        assert verified == [(socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")]

        # Poisoned /etc/hosts redirecting localhost off-host -> fail closed!
        def poisoned_resolver(host: str, port: int, type: int = 0):
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.42", port)),
            ]

        with pytest.raises(llm_nutrition.NutritionConfigError):
            llm_nutrition._resolve_and_verify_loopback_ips(
                "localhost", 11434, resolver=poisoned_resolver
            )

        # probe_local_ollama must also fail closed when localhost resolves non-loopback
        monkeypatch.setattr(socket, "getaddrinfo", poisoned_resolver)
        reachable, models = llm_nutrition.probe_local_ollama("http://localhost:11434")
        assert reachable is False
        assert models == []

    def test_a3_tls_certifi_fallback_and_ipv6_blackhole_timeout_cap(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        loaded_cafiles: list[str] = []

        class FakeSSLContext:
            def load_verify_locations(self, *, cafile: str | None = None, **_kw) -> None:
                if cafile:
                    loaded_cafiles.append(cafile)

        fake_ca = tmp_path / "cacert.pem"
        fake_ca.write_text("DUMMY CA", encoding="utf-8")

        monkeypatch.setattr(ssl, "create_default_context", lambda: FakeSSLContext())
        monkeypatch.setattr(
            ssl,
            "get_default_verify_paths",
            lambda: SimpleNamespace(cafile=str(tmp_path / "missing.pem"), capath=str(tmp_path / "missing_dir")),
        )
        import sys

        monkeypatch.setitem(sys.modules, "certifi", SimpleNamespace(where=lambda: str(fake_ca)))
        ctx = llm_nutrition._create_tls_context()
        assert isinstance(ctx, FakeSSLContext)
        assert loaded_cafiles == [str(fake_ca)]

        # Per-address connect timeout cap when IPv6 precedes IPv4
        addrs = [
            (socket.AF_INET6, "2001:db8::1"),
            (socket.AF_INET, "93.184.216.34"),
        ]
        ipv6_timeout = llm_nutrition._compute_per_address_timeout(addrs, 0, remaining=20.0)
        ipv4_timeout = llm_nutrition._compute_per_address_timeout(addrs, 1, remaining=15.0)
        assert ipv6_timeout <= 5.0
        assert ipv4_timeout == pytest.approx(15.0)

        # Verify _PinnedHTTPSConnection falls back to IPv4 after IPv6 timeout
        connect_calls: list[tuple[str, float]] = []

        class FakeSocket:
            def __init__(self, family: int, stype: int) -> None:
                self.family = family
                self._timeout = None
                self.closed = False

            def settimeout(self, t: float) -> None:
                self._timeout = t

            def connect(self, addr: tuple[str, int]) -> None:
                connect_calls.append((addr[0], float(self._timeout or 0.0)))
                if self.family == socket.AF_INET6:
                    raise TimeoutError("IPv6 blackholed")

            def close(self) -> None:
                self.closed = True

        class WrapCtx:
            def wrap_socket(self, sock: FakeSocket, server_hostname: str) -> FakeSocket:
                sock.wrapped_sni = server_hostname
                return sock

        monkeypatch.setattr(socket, "socket", FakeSocket)
        conn = llm_nutrition._PinnedHTTPSConnection(
            "api.example.com",
            443,
            pinned_addrs=addrs,
            deadline_monotonic=time.monotonic() + 20.0,
            context=WrapCtx(),  # type: ignore[arg-type]
            sni_hostname="api.example.com",
        )
        conn.connect()
        assert len(connect_calls) == 2
        assert connect_calls[0][0] == "2001:db8::1"
        assert connect_calls[0][1] <= 5.0
        assert connect_calls[1][0] == "93.184.216.34"
        assert getattr(conn.sock, "wrapped_sni", None) == "api.example.com"

    def test_a1_c1_symlink_rejected_fsync_directory_and_memory_db_guard(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        # :memory: must NEVER touch filesystem sidecars
        assert llm_nutrition._is_memory_db(":memory:") is True
        assert llm_nutrition._is_memory_db("file::memory:?cache=shared") is True
        assert llm_nutrition._get_nutrition_conn(Path(":memory:"), create_if_missing=True) is None
        assert llm_nutrition.count_analyzed_nutrition(Path(":memory:")) == 0
        llm_nutrition.remove_nutrition_sidecar(Path(":memory:"))
        assert not Path(":memory:.nutrition.sqlite3").exists()

        # Symlink sidecar must fail closed
        db_path = tmp_path / "sym.sqlite3"
        sidecar = llm_nutrition.nutrition_sidecar_path(db_path)
        orig_is_symlink = Path.is_symlink

        def fake_is_symlink(self: Path) -> bool:
            if self == sidecar:
                return True
            return orig_is_symlink(self)

        monkeypatch.setattr(Path, "is_symlink", fake_is_symlink)
        with pytest.raises(RuntimeError, match="symbolic link"):
            llm_nutrition._get_nutrition_conn(db_path, create_if_missing=True)

        monkeypatch.setattr(Path, "is_symlink", orig_is_symlink)

        # save_llm_config calls fsync_directory(path.parent) after os.replace
        fsynced: list[Path] = []
        monkeypatch.setattr(llm_nutrition, "fsync_directory", lambda p: fsynced.append(Path(p)))
        monkeypatch.setattr(llm_nutrition, "probe_local_ollama", lambda *_a, **_k: (False, []))
        llm_nutrition.save_llm_config(
            db_path,
            provider="ollama",
            base_url="http://127.0.0.1:11434",
            model="qwen2.5:3b",
        )
        assert tmp_path in fsynced


# ---------------------------------------------------------------------------
# 2. search_engine.py (A2, A1/C1, B8)
# ---------------------------------------------------------------------------
class TestSearchEngineHardening:
    def test_a2_fts5_unavailable_degrades_to_like_fallback_with_semantic_intact(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        db_path, conn = _create_items_db(tmp_path, "no_fts5.sqlite3")
        try:
            _insert_item(
                conn,
                url="https://example.com/rust",
                title="Rust Async Runtime Guide",
                text="Deep dive into Tokio runtime internals",
                ts=1_700_000_001_000,
                channel="edu",
            )
            _insert_item(
                conn,
                url="https://example.com/coffee",
                title="手冲咖啡萃取指南",
                text="浅烘豆子研磨度与水温控制",
                ts=1_700_000_002_000,
                channel="other",
            )

            # Force _open_sidecar_conn to report FTS5/trigram unavailable
            real_open = search_engine._open_sidecar_conn

            def open_without_fts5(sidecar: Path):
                sconn, _caps = real_open(sidecar)
                sconn.execute("DROP TABLE IF EXISTS fts_lexical")
                sconn.execute("DROP TABLE IF EXISTS fts_trigram")
                sconn.commit()
                return sconn, (False, False)

            search_engine.invalidate_vector_cache(db_path); search_engine.close_search_sidecar(db_path)
            monkeypatch.setattr(search_engine, "_open_sidecar_conn", open_without_fts5)

            res = search_engine.search_items(conn, db_path, query="Tokio", mode="hybrid", limit=10, decode_json_fn=_decode_json)
            assert res["total"] >= 1
            assert any("Rust Async" in item["title"] for item in res["items"])

            # Lexical-only (fts mode) query must degrade cleanly to LIKE fallback
            res_lex = search_engine.search_items(conn, db_path, query="咖啡", mode="fts", limit=10, decode_json_fn=_decode_json)
            assert any("手冲咖啡" in item["title"] for item in res_lex["items"])
        finally:
            search_engine.invalidate_vector_cache(db_path); search_engine.close_search_sidecar(db_path)
            conn.close()

    def test_a1_c1_symlink_fail_closed_and_memory_guard(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        assert search_engine._is_memory_db(":memory:") is True
        mem_conn = sqlite3.connect(":memory:")
        mem_conn.row_factory = sqlite3.Row
        mem_conn.executescript(SCHEMA_SQL)
        try:
            _insert_item(
                mem_conn,
                url="https://example.com/mem",
                title="In-Memory Article",
                text="Testing memory db search",
                ts=1_700_000_000_000,
            )
            res = search_engine.search_items(mem_conn, Path(":memory:"), query="Memory", mode="hybrid", decode_json_fn=_decode_json)
            assert res["total"] >= 1
            assert not Path(":memory:.fts5").exists()
        finally:
            mem_conn.close()

        db_path, conn = _create_items_db(tmp_path, "sym_search.sqlite3")
        try:
            sidecar = search_engine.fts_sidecar_path(db_path)
            orig_is_symlink = Path.is_symlink

            def fake_is_symlink(self: Path) -> bool:
                if self == sidecar:
                    return True
                return orig_is_symlink(self)

            monkeypatch.setattr(Path, "is_symlink", fake_is_symlink)
            with pytest.raises(RuntimeError, match="symbolic link"):
                search_engine._get_sidecar_conn(db_path)
        finally:
            search_engine.invalidate_vector_cache(db_path); search_engine.close_search_sidecar(db_path)
            conn.close()

    def test_b8_o1_eviction_preserves_emb_state_without_full_reload(
        self, tmp_path: Path
    ) -> None:
        db_path, conn = _create_items_db(tmp_path, "evict.sqlite3")
        try:
            ids = [
                _insert_item(
                    conn,
                    url=f"https://example.com/doc/{i}",
                    title=f"Document {i} about SQLite",
                    text=f"Body text {i} explaining WAL checkpoints",
                    ts=1_700_000_000_000 + i * 1000,
                )
                for i in range(6)
            ]
            # Warm vector cache
            first = search_engine.search_items(conn, db_path, query="SQLite", mode="semantic", limit=10, decode_json_fn=_decode_json)
            assert first["total"] == 6

            cache_key = search_engine._normalize_db_key(db_path)
            entry_before = search_engine._VECTOR_CACHE.get(cache_key)
            assert entry_before is not None
            assert entry_before.emb_state is not None

            # Delete middle item (ids[2]) in SQLite and evict in O(1)
            rev_row = conn.execute("SELECT database_id, revision FROM items_revision WHERE singleton = 1").fetchone()
            db_id, old_rev = str(rev_row["database_id"]), int(rev_row["revision"])
            victim = ids[2]
            conn.execute("DELETE FROM embeddings WHERE item_id = ?", (victim,))
            conn.execute("DELETE FROM items WHERE id = ?", (victim,))
            conn.commit()
            new_rev = int(conn.execute("SELECT revision FROM items_revision WHERE singleton = 1").fetchone()["revision"])
            new_max_id = int(conn.execute("SELECT COALESCE(MAX(id), 0) FROM items").fetchone()[0])

            search_engine.evict_item_from_search_index(
                db_path,
                item_id=victim,
                database_id=db_id,
                old_revision=old_rev,
                new_revision=new_rev,
                new_max_id=new_max_id,
            )

            entry_after = search_engine._VECTOR_CACHE.get(cache_key)
            assert entry_after is not None
            # Key invariant: emb_state MUST remain populated (NOT reset to None!)
            assert entry_after.emb_state is not None
            assert victim not in entry_after.id_to_index
            assert sum(1 for iid in entry_after.item_ids if iid > 0) == 5

            # Next search must hit the in-memory cache without re-creating the cache entry!
            second = search_engine.search_items(conn, db_path, query="SQLite", mode="semantic", limit=10, decode_json_fn=_decode_json)
            assert second["total"] == 5
            assert all(it["id"] != victim for it in second["items"])
            assert search_engine._VECTOR_CACHE.get(cache_key) is entry_after
        finally:
            search_engine.invalidate_vector_cache(db_path); search_engine.close_search_sidecar(db_path)
            conn.close()

    def test_b8_japanese_punctuation_and_nul_query_and_metadata_pushdown(
        self, tmp_path: Path
    ) -> None:
        # Japanese middle dot \u30fb and double hyphen \u30a0 excluded from _CJK_RUN_RE
        toks = search_engine.tokenize_lexical("アリス・ボブ゠テスト")
        assert "・" not in toks
        assert "゠" not in toks
        qterms = search_engine._extract_lexical_query_terms("アリス・ボブ゠テスト")
        assert all("・" not in t and "゠" not in t for t in qterms)
        assert '"b_アリ"' in qterms and '"b_ボブ"' in qterms and '"b_テス"' in qterms

        db_path, conn = _create_items_db(tmp_path, "meta_filter.sqlite3")
        try:
            _insert_item(
                conn,
                url="https://example.com/jp",
                title="アリス・ボブの暗号プロトコル",
                text="公開鍵暗号の仕組み",
                ts=1_700_000_000_000,
                channel="edu",
            )
            # NUL byte in query must never trigger sqlite3.OperationalError
            res_nul = search_engine.search_items(conn, db_path, query="アリス\x00・ボブ", mode="hybrid", limit=10, decode_json_fn=_decode_json)
            assert res_nul["total"] >= 1

            # Insert 180 matching-topic items in channel="ent" + 1 target item in channel="tools"
            # so global top 160 without metadata pushdown would drop the target item!
            for i in range(180):
                _insert_item(
                    conn,
                    url=f"https://example.com/ent/{i}",
                    title=f"Quantum Computing Breakthrough {i}",
                    text="Quantum computing quantum computing quantum computing",
                    ts=1_700_000_100_000 + i * 1000,
                    source="plugin",
                    channel="ent",
                )
            target_id = _insert_item(
                conn,
                url="https://example.com/tools/q",
                title="Quantum Circuit Debugger",
                text="Diagnostic tool for quantum circuits",
                ts=1_700_000_050_000,
                source="import",
                channel="tools",
            )

            filtered = search_engine.search_items(
                conn,
                db_path,
                query="Quantum",
                mode="hybrid",
                channel="tools",
                source="import",
                limit=10,
                decode_json_fn=_decode_json,
            )
            assert filtered["total"] >= 1
            assert any(it["id"] == target_id for it in filtered["items"])
        finally:
            search_engine.invalidate_vector_cache(db_path); search_engine.close_search_sidecar(db_path)
            conn.close()


# ---------------------------------------------------------------------------
# 3. taste_curation.py, cognitive_metabolism.py, local_inference.py, attention_metrics.py
# ---------------------------------------------------------------------------
class TestSupportingAnalyticsModules:
    def test_taste_curation_symlink_fail_closed_and_deterministic_signature(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        db_a, conn_a = _create_items_db(tmp_path, "cur_a.sqlite3")
        db_b, conn_b = _create_items_db(tmp_path, "cur_b.sqlite3")
        try:
            id_a = _insert_item(conn_a, url="https://a.example/1", title="Article A")
            id_b = _insert_item(conn_b, url="https://b.example/1", title="Article B")

            sig_initial = taste_curation.curation_category_signature(db_a)
            # Star-only edit must NOT change category signature
            taste_curation.upsert_item_curation(conn_a, db_a, item_id=id_a, starred=True)
            assert taste_curation.curation_category_signature(db_a) == sig_initial

            # Edit on another DB must NOT change db_a's signature
            taste_curation.upsert_item_curation(conn_b, db_b, item_id=id_b, custom_category="Tools")
            assert taste_curation.curation_category_signature(db_a) == sig_initial

            # Category override DOES change signature deterministically across sidecar restarts
            taste_curation.upsert_item_curation(conn_a, db_a, item_id=id_a, custom_category="Learning")
            sig_cat = taste_curation.curation_category_signature(db_a)
            assert sig_cat != sig_initial

            taste_curation.close_curation_sidecar(db_a)
            assert taste_curation.curation_category_signature(db_a) == sig_cat

            # Symlinked curation sidecar must fail closed
            sidecar = taste_curation.curation_sidecar_path(db_a)
            orig_is_symlink = Path.is_symlink
            monkeypatch.setattr(
                Path,
                "is_symlink",
                lambda self: True if self == sidecar else orig_is_symlink(self),
            )
            with pytest.raises(RuntimeError, match="symbolic link"):
                taste_curation.enrich_items_with_curation(db_a, [id_a])
        finally:
            taste_curation.close_curation_sidecar(db_a)
            taste_curation.close_curation_sidecar(db_b)
            conn_a.close()
            conn_b.close()

    def test_cognitive_metabolism_lock_fsync_and_deep_archive_serendipity(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        db_path, conn = _create_items_db(tmp_path, "metab.sqlite3")
        try:
            lock_held_during_read: list[bool] = []
            orig_read = cognitive_metabolism._read_current_database_id

            def spy_read(p):
                # Attempt non-blocking acquire: if lock is held by current thread, acquire(False) returns False!
                acquired = cognitive_metabolism._MODE_LOCK.acquire(blocking=False)
                if acquired:
                    cognitive_metabolism._MODE_LOCK.release()
                lock_held_during_read.append(not acquired)
                return orig_read(p)

            fsynced: list[Path] = []
            monkeypatch.setattr(cognitive_metabolism, "_read_current_database_id", spy_read)
            monkeypatch.setattr(cognitive_metabolism, "fsync_directory", lambda p: fsynced.append(Path(p)))

            cognitive_metabolism.set_active_diet_mode(db_path, "deep_work")
            cognitive_metabolism.get_active_diet_mode(db_path)
            assert lock_held_during_read and all(lock_held_during_read)
            assert tmp_path in fsynced

            # Deep archive serendipity: insert 430 old items outside 7d window + star item #425 (beyond oldest 400)
            now_ms = int(time.time() * 1000)
            old_base = now_ms - 60 * 86_400_000
            item_ids: list[int] = []
            for i in range(430):
                is_target = i == 425
                iid = _insert_item(
                    conn,
                    url=f"https://archive.example/p/{i}",
                    title=f"Kubernetes Scaling Deep Archive Essay {i}" if is_target else f"Deep Archive Essay {i}",
                    text=(
                        "Kubernetes deployment pipeline and microservice scaling architecture guide"
                        if is_target
                        else "Longform analytical essay on cinema and history"
                    ),
                    ts=old_base + i * 60_000,
                    channel="tools" if is_target else "edu",
                    with_embedding=True,
                )
                item_ids.append(iid)
            # Add a few current-window items so recent centroid exists
            for j in range(5):
                _insert_item(
                    conn,
                    url=f"https://recent.example/r/{j}",
                    title=f"Recent Tech Post {j}",
                    text="Kubernetes deployment pipeline and microservice scaling",
                    ts=now_ms - (j + 1) * 3600_000,
                    channel="tools",
                    with_embedding=True,
                )

            deep_starred_id = item_ids[425]
            taste_curation.upsert_item_curation(conn, db_path, item_id=deep_starred_id, starred=True)

            metabolism = cognitive_metabolism.compute_cognitive_metabolism(
                conn, db_path, days=7, now_ms=now_ms
            )
            returned_ids = {item["id"] for item in metabolism["serendipity"]}
            # Must be able to surface deep-archive starred item #425 beyond the oldest 400!
            assert deep_starred_id in returned_ids
        finally:
            taste_curation.close_curation_sidecar(db_path)
            conn.close()

    def test_local_inference_guards_bool_dim_max_length_memory_and_app_data_dir(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        # Reject max_length < 1 and bool in LightweightTokenizer
        model_dir = tmp_path / "tok"
        model_dir.mkdir()
        (model_dir / "vocab.txt").write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\nhello\n", encoding="utf-8")

        for bad_len in (0, -5, True, False):
            with pytest.raises(ValueError, match="max_length"):
                local_inference.LightweightTokenizer(model_dir, max_length=bad_len)  # type: ignore[arg-type]

        tok = local_inference.LightweightTokenizer(model_dir, max_length=16)
        for bad_len in (0, -1, True):
            with pytest.raises(ValueError, match="max_length"):
                tok.encode_batch(["hello"], max_length=bad_len)  # type: ignore[arg-type]

        # Reject bool embedding_dim in OnnxTextEmbedder idm_model_meta.json
        (model_dir / "model.onnx").write_bytes(b"fake-onnx")
        (model_dir / "idm_model_meta.json").write_text(
            json.dumps({"embedding_dim": True, "pooling": "mean"}),
            encoding="utf-8",
        )
        import numpy as np

        class FakeSession:
            def get_inputs(self):
                return [SimpleNamespace(name="input_ids"), SimpleNamespace(name="attention_mask")]

            def run(self, _out, feed):
                batch = len(feed["input_ids"])
                seq = len(feed["input_ids"][0])
                return [np.ones((batch, seq, 8), dtype=np.float32)]

        monkeypatch.setattr(local_inference, "_create_ort_session", lambda _p: FakeSession())
        embedder = local_inference.OnnxTextEmbedder(model_dir, max_length=16)
        assert embedder._slice_dim is None
        assert embedder.dim == 8

        # Default models dir delegates to default_app_data_dir()
        monkeypatch.delenv("IDM_MODELS_DIR", raising=False)
        monkeypatch.setattr(local_inference, "_resolve_default_app_data_dir", lambda: tmp_path / "appdata")
        assert local_inference._default_models_root() == tmp_path / "appdata" / "models"

        # :memory: path guard
        assert local_inference._is_memory_db(":memory:") is True
        assert local_inference._is_memory_db("file::memory:") is True
        assert local_inference._is_memory_db(tmp_path / "real.sqlite3") is False

    def test_attention_metrics_cross_item_denominator_and_tz_validation(self, tmp_path: Path) -> None:
        db_path, conn = _create_items_db(tmp_path, "attn.sqlite3")
        try:
            id1 = _insert_item(conn, url="https://a.example/1", title="Page 1", ts=1_700_000_000_000)
            id2 = _insert_item(conn, url="https://a.example/2", title="Page 2", ts=1_700_000_000_000)
            t0 = 1_700_000_000_000

            # 3 self-revisits on id1 (5s apart) + 1 rapid cross-item switch id1 -> id2 (5s apart)
            for offset_s in (0, 5, 10, 15):
                attention_metrics.upsert_page_visit(
                    conn,
                    item_id=id1,
                    visited_at=t0 + offset_s * 1000,
                    active_dwell_ms=4_000,
                    source="plugin",
                    now_ms=t0 + offset_s * 1000,
                )
            attention_metrics.upsert_page_visit(
                conn,
                item_id=id2,
                visited_at=t0 + 20_000,
                active_dwell_ms=4_000,
                source="plugin",
                now_ms=t0 + 20_000,
            )
            conn.commit()

            summary = attention_metrics.build_attention_summary(
                conn, from_ts=t0 - 1000, to_ts=t0 + 60_000, days=1, tz_offset_minutes=0
            )
            # 1 rapid cross-item switch out of 1 cross-item transition => 1.0 (NOT diluted by 3 self-revisits!)
            assert summary["totals"]["rapid_switch_pairs"] == 1
            assert summary["totals"]["rapid_switch_ratio"] == pytest.approx(1.0)

            # Accept full UTC-14:00..UTC+14:00 range (-840..840), matching app.py & visualization_cache.py
            west_summary = attention_metrics.build_attention_summary(
                conn, from_ts=t0 - 1000, to_ts=t0 + 60_000, days=1, tz_offset_minutes=-840
            )
            east_summary = attention_metrics.build_attention_summary(
                conn, from_ts=t0 - 1000, to_ts=t0 + 60_000, days=1, tz_offset_minutes=840
            )
            assert west_summary["window"]["date_timezone"] == "UTC-14:00"
            assert east_summary["window"]["date_timezone"] == "UTC+14:00"

            # Reject bool & out-of-range tz_offset_minutes
            for bad_tz in (True, False, -841, 841, "0"):
                with pytest.raises(ValueError, match="tz_offset_minutes"):
                    attention_metrics.build_attention_summary(
                        conn, from_ts=t0, to_ts=t0 + 60_000, days=1, tz_offset_minutes=bad_tz  # type: ignore[arg-type]
                    )
        finally:
            conn.close()

    def test_load_raw_llm_config_fd_ownership_no_double_close(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "fd_safety.sqlite3"
        cfg_path = llm_nutrition.llm_config_path(db_path)
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        # Invalid UTF-8 triggers UnicodeDecodeError inside stream.read() after os.fdopen adopts fd.
        cfg_path.write_bytes(b"\xff\xfe\x00\x80")

        closed_fds: list[int] = []
        real_close = os.close

        def spy_close(fd: int) -> None:
            closed_fds.append(fd)
            real_close(fd)

        monkeypatch.setattr(llm_nutrition.os, "close", spy_close)
        cfg = llm_nutrition.load_raw_llm_config(db_path)
        assert cfg["provider"] == "disabled"
        # stream.__exit__ closed the fd itself; os.close must NOT have been called a second time.
        assert closed_fds == []

        # Conversely, when os.fdopen itself fails before adopting fd, os.close(fd) MUST close it once.
        opened_fds: list[int] = []
        real_open_private = llm_nutrition.open_private_file_nofollow

        def spy_open_private(path: Path, flags: int, mode: int = 0o600) -> int:
            fd = real_open_private(path, flags, mode)
            opened_fds.append(fd)
            return fd

        def fail_fdopen(*_a, **_kw):
            raise OSError("synthetic fdopen failure")

        monkeypatch.setattr(llm_nutrition, "open_private_file_nofollow", spy_open_private)
        monkeypatch.setattr(llm_nutrition.os, "fdopen", fail_fdopen)
        cfg_after_fdopen_err = llm_nutrition.load_raw_llm_config(db_path)
        assert cfg_after_fdopen_err["provider"] == "disabled"
        assert len(opened_fds) == 1
        assert closed_fds == opened_fds
