"""Contract tests for Step 1: page_visits attention telemetry, FTS5, and hybrid/semantic search."""
from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from src.hyh import app as api, db
from src.hyh.search_engine import fts_sidecar_path

ADMIN = {"Authorization": "Bearer " + "a" * 43}
COLLECTOR = {"Authorization": "Bearer " + "c" * 43}
BASE_TS = 1790208000000


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "step1-attention-search.sqlite3")
    with TestClient(
        api.app,
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 51600),
        raise_server_exceptions=False,
    ) as http:
        yield http


def test_visit_telemetry_revisits_dwell_monotonicity_and_attention_dashboard(client):
    # First visit via /collect
    r1 = client.post(
        "/collect",
        headers=COLLECTOR,
        json={
            "url": "https://arxiv.org/abs/2603.09124?token=secret#abstract",
            "title": "Scaling Local-First Personal Knowledge Engines",
            "text": "Local-first architecture with SQLite FTS5 and hybrid vector retrieval.",
            "ts": BASE_TS,
            "source": "plugin",
            "channel": "edu",
        },
    )
    assert r1.status_code == 200 and r1.json()["inserted"] == 1

    # Duplicate retry at identical timestamp does NOT inflate visit_count
    retry = client.post(
        "/collect",
        headers=COLLECTOR,
        json={
            "url": "https://arxiv.org/abs/2603.09124",
            "title": "Scaling Local-First Personal Knowledge Engines",
            "text": "Local-first architecture with SQLite FTS5 and hybrid vector retrieval.",
            "ts": BASE_TS,
            "source": "plugin",
            "channel": "edu",
        },
    )
    assert retry.status_code == 200 and retry.json()["duplicates"] == 1

    # Dwell telemetry update for first session (deep read: 180s, 92% scroll)
    v1 = client.post(
        "/collect/visit",
        headers=COLLECTOR,
        json={
            "url": "https://arxiv.org/abs/2603.09124?token=other#sec2",
            "visited_at": BASE_TS,
            "active_dwell_ms": 180_000,
            "max_scroll_pct": 92,
        },
    )
    assert v1.status_code == 200 and v1.json() == {"recorded": 1, "matched": True}

    # Lower out-of-order dwell update for same session keeps monotonic MAX
    v1_stale = client.post(
        "/collect/visit",
        headers=COLLECTOR,
        json={
            "url": "https://arxiv.org/abs/2603.09124",
            "visited_at": BASE_TS,
            "active_dwell_ms": 40_000,
            "max_scroll_pct": 50,
        },
    )
    assert v1_stale.status_code == 200

    # Genuine second revisit 10 seconds later (< 20s rapid switch gap, skim 8s)
    v2 = client.post(
        "/collect/visit",
        headers=COLLECTOR,
        json={
            "url": "https://arxiv.org/abs/2603.09124",
            "visited_at": BASE_TS + 10_000,
            "active_dwell_ms": 8_000,
            "max_scroll_pct": 30,
        },
    )
    assert v2.status_code == 200 and v2.json() == {"recorded": 1, "matched": True}

    # Unmatched URL does not create orphan page_visits rows
    unmatched = client.post(
        "/collect/visit",
        headers=COLLECTOR,
        json={
            "url": "https://unknown.example/not-collected",
            "visited_at": BASE_TS + 20_000,
            "active_dwell_ms": 5_000,
        },
    )
    assert unmatched.status_code == 200 and unmatched.json() == {"recorded": 0, "matched": False}

    # Collector cannot read /dashboard/attention (admin only)
    assert client.get("/dashboard/attention", headers=COLLECTOR).status_code == 403

    # Enriched /items?include_attention=true reflects exact aggregated telemetry
    default_items = client.get("/items", headers=ADMIN).json()["items"]
    assert "attention" not in default_items[0]

    enriched = client.get("/items", headers=ADMIN, params={"include_attention": "true"}).json()["items"]
    assert enriched[0]["attention"] == {
        "visit_count": 2,
        "total_dwell_ms": 188_000,
        "max_scroll_pct": 92,
        "last_visited_at": BASE_TS + 10_000,
    }

    att = client.get(
        "/dashboard/attention",
        headers=ADMIN,
        params={"from_ts": BASE_TS - 1000, "to_ts": BASE_TS + 60_000, "tz_offset_minutes": 480},
    ).json()
    assert att["window"]["date_timezone"] == "UTC+08:00"
    assert att["totals"] == {
        "unique_pages": 1,
        "total_visits": 2,
        "revisit_pages": 1,
        "total_dwell_ms": 188_000,
        "measured_visits": 2,
        "avg_dwell_ms": 94_000,
        "deep_visits": 1,
        "skim_visits": 1,
        "deep_visit_ratio": 0.5,
        # Both visits are to the same item, so self-revisits must not inflate rapid switching.
        "rapid_switch_pairs": 0,
        "rapid_switch_ratio": 0.0,
    }
    assert att["channel_dwell_ms"]["edu"] == 188_000
    assert len(att["top_pages"]) == 1 and att["top_pages"][0]["visit_count"] == 2


def test_fts5_cjk_trigram_hybrid_semantic_search_and_deletion_purge(client):
    docs = [
        {
            "url": "https://arxiv.org/abs/attention-is-all-you-need",
            "title": "Transformer 自注意力机制与长上下文架构深度解析",
            "text": "本文系统梳理多头自注意力机制 KV Cache 量化与推理加速方案。",
            "ts": BASE_TS + 1000,
            "source": "plugin",
            "channel": "edu",
        },
        {
            "url": "https://github.com/org/transformer-kv-quant",
            "title": "Transformer KV Cache 推理加速工程实践",
            "text": "针对自注意力机制的显存瓶颈提供 INT8 量化算子与推理基准。",
            "ts": BASE_TS + 2000,
            "source": "plugin",
            "channel": "edu",
        },
        {
            "url": "https://bilibili.com/video/BV1cooking",
            "title": "周末家常红烧肉与糖醋排骨食谱",
            "text": "慢火炖煮五花肉收汁技巧与厨房香料搭配指南。",
            "ts": BASE_TS + 3000,
            "source": "plugin",
            "channel": "ent",
        },
    ]
    assert client.post("/collect/batch", headers=COLLECTOR, json={"items": docs}).status_code == 200

    # 2-char CJK query ("食谱") and multi-char CJK query ("注意力机制") via FTS-accelerated /items
    cjk_two = client.get("/items", headers=ADMIN, params={"pagination": "cursor", "q": "食谱"}).json()
    assert cjk_two["total"] == 1 and "cooking" in cjk_two["items"][0]["url"]

    cjk_phrase = client.get("/items", headers=ADMIN, params={"pagination": "cursor", "q": "自注意力机制"}).json()
    assert cjk_phrase["total"] == 2

    # Ranked FTS, Semantic, and Hybrid RRF search
    for mode in ("fts", "semantic", "hybrid"):
        res = client.get(
            "/items/search",
            headers=ADMIN,
            params={"q": "Transformer 注意力推理量化", "mode": mode, "limit": 5},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["mode"] == mode
        assert body["total"] >= 2
        top_urls = [row["url"] for row in body["items"][:2]]
        assert "https://bilibili.com/video/BV1cooking" not in top_urls
        assert "search_meta" in body["items"][0]

    # Related / similar items endpoint
    first_id = cjk_phrase["items"][0]["id"]
    sim = client.get(f"/items/{first_id}/similar", headers=ADMIN, params={"limit": 3})
    assert sim.status_code == 200
    sim_items = sim.json()["items"]
    assert sim_items
    assert sim_items[0]["channel"] == "edu"
    assert sim_items[0]["id"] != first_id
    assert client.get("/items/999999/similar", headers=ADMIN).status_code == 404

    # Deleting a record immediately purges the sidecar FTS5 index and never leaks deleted text
    sidecar = fts_sidecar_path(db.DB_PATH)
    assert sidecar.exists()
    cooking_id = cjk_two["items"][0]["id"]
    deleted = client.delete(
        f"/items/{cooking_id}",
        headers={**ADMIN, "X-IDM-Confirm": "delete-record"},
    )
    assert deleted.status_code == 200
    assert sidecar.exists()
    assert "红烧肉".encode("utf-8") not in sidecar.read_bytes()

    after_search = client.get("/items/search", headers=ADMIN, params={"q": "红烧肉食谱", "mode": "hybrid"}).json()
    assert after_search["total"] == 0

    # Delete-all removes page_visits and sidecar index completely
    assert client.delete("/data", headers={**ADMIN, "X-IDM-Confirm": "delete-all"}).status_code == 200
    assert not sidecar.exists()
    with db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM page_visits").fetchone()[0] == 0


def test_import_and_duplicate_collect_do_not_synthesize_zero_dwell_visits(client):
    assert client.post(
        "/collect",
        headers=COLLECTOR,
        json={
            "url": "https://example.invalid/imported",
            "title": "Imported Page",
            "text": "Imported text",
            "ts": BASE_TS,
            "source": "import",
            "channel": "edu",
        },
    ).status_code == 200
    assert client.post(
        "/collect",
        headers=COLLECTOR,
        json={
            "url": "https://example.invalid/plugin-page",
            "title": "Plugin Page",
            "text": "Plugin text",
            "ts": BASE_TS + 1000,
            "source": "plugin",
            "channel": "edu",
        },
    ).status_code == 200
    # Duplicate plugin collect with later ts must not synthesize another visit row
    assert client.post(
        "/collect",
        headers=COLLECTOR,
        json={
            "url": "https://example.invalid/plugin-page",
            "title": "Plugin Page",
            "text": "Plugin text",
            "ts": BASE_TS + 5000,
            "source": "plugin",
            "channel": "edu",
        },
    ).json()["duplicates"] == 1
    with db.get_conn() as conn:
        rows = conn.execute("SELECT item_id, visited_at, source FROM page_visits ORDER BY id").fetchall()
        assert [(r["visited_at"], r["source"]) for r in rows] == [(BASE_TS + 1000, "plugin")]


def test_vector_cache_lru_cap_missing_ts_filter_and_unlink_warning(tmp_path, monkeypatch, caplog):
    from pathlib import Path
    import sqlite3
    from src.hyh import search_engine

    # 1. Missing ts must never match from_ts=0 or to_ts=0; explicit epoch 0 must match
    assert search_engine._passes_metadata_filters(
        {"source": "plugin", "channel": "edu", "ts": None},
        source=None, channel=None, from_ts=0, to_ts=None,
    ) is False
    assert search_engine._passes_metadata_filters(
        {"source": "plugin", "channel": "edu", "ts": None},
        source=None, channel=None, from_ts=None, to_ts=0,
    ) is False
    assert search_engine._passes_metadata_filters(
        {"source": "plugin", "channel": "edu", "ts": 0},
        source=None, channel=None, from_ts=0, to_ts=0,
    ) is True
    assert search_engine._passes_metadata_filters(
        {"source": "plugin", "channel": "edu", "ts": None},
        source=None, channel=None, from_ts=None, to_ts=None,
    ) is True

    # 2. _VECTOR_CACHE enforces LRU cap of 4 entries and retains MRU entry
    from contextlib import closing
    search_engine._VECTOR_CACHE.clear()
    db_paths = [tmp_path / f"lru_{i}.sqlite3" for i in range(6)]
    for i, path in enumerate(db_paths):
        with closing(sqlite3.connect(path)) as conn:
            conn.row_factory = sqlite3.Row
            conn.executescript(
                """
                CREATE TABLE items_revision (singleton INTEGER PRIMARY KEY, database_id TEXT NOT NULL, revision INTEGER NOT NULL);
                INSERT INTO items_revision VALUES (1, 'db-%d', 0);
                CREATE TABLE items (id INTEGER PRIMARY KEY);
                CREATE TABLE embeddings (id INTEGER PRIMARY KEY, item_id INTEGER, vector BLOB, model TEXT, dim INTEGER, created_at INTEGER);
                """ % i
            )
            search_engine._load_vector_cache(conn, path, target_model="hybrid-concept-v2", target_dim=256)
            if i == 3:
                # Touch db_paths[0] so db_paths[1] becomes the LRU victim when db_paths[4] loads
                with closing(sqlite3.connect(db_paths[0])) as c0:
                    c0.row_factory = sqlite3.Row
                    search_engine._load_vector_cache(c0, db_paths[0], target_model="hybrid-concept-v2", target_dim=256)
        assert len(search_engine._VECTOR_CACHE) <= 4
    keys = list(search_engine._VECTOR_CACHE.keys())
    assert len(keys) == 4
    assert search_engine._normalize_db_key(db_paths[1]) not in keys
    assert search_engine._normalize_db_key(db_paths[0]) in keys
    assert search_engine._normalize_db_key(db_paths[5]) in keys
    search_engine._VECTOR_CACHE.clear()

    # 3. _reset_sidecar_files logs warning on unlink OSError
    def fail_unlink(self, missing_ok=False):
        raise OSError("synthetic locked fts sidecar")

    monkeypatch.setattr(Path, "unlink", fail_unlink)
    with caplog.at_level("WARNING", logger=search_engine.__name__):
        search_engine._reset_sidecar_files(db_paths[0])
    assert any("Failed to unlink FTS5 sidecar file" in rec.message for rec in caplog.records)


def test_attention_channel_taxonomy_none_tz_and_bool_guards(tmp_path):
    import sqlite3
    from contextlib import closing
    from src.hyh.attention_metrics import (
        CHANNEL_ALIAS_MAP,
        CHANNEL_CANONICAL_KEYS,
        build_attention_summary,
        upsert_page_visit,
    )

    assert CHANNEL_CANONICAL_KEYS == ("ent", "edu", "news", "soc", "shopping", "tools", "other")
    assert CHANNEL_ALIAS_MAP["shopping"] == "shopping"
    assert CHANNEL_ALIAS_MAP["购物"] == "shopping"
    assert CHANNEL_ALIAS_MAP["tools"] == "tools"
    assert CHANNEL_ALIAS_MAP["工具"] == "tools"

    db_file = tmp_path / "att_guards.sqlite3"
    with closing(sqlite3.connect(db_file)) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                channel TEXT
            );
            CREATE TABLE page_visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                visited_at INTEGER NOT NULL,
                active_dwell_ms INTEGER NOT NULL,
                max_scroll_pct INTEGER,
                source TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                UNIQUE(item_id, visited_at)
            );
            """
        )

        # Empty DB with tz_offset_minutes=None defaults cleanly to UTC.
        empty = build_attention_summary(
            conn, from_ts=BASE_TS - 1000, to_ts=BASE_TS + 10_000, days=1, tz_offset_minutes=None,
        )
        assert empty["window"]["date_timezone"] == "UTC"
        assert set(empty["channel_dwell_ms"].keys()) == set(CHANNEL_CANONICAL_KEYS)
        assert set(empty["channel_visits"].keys()) == set(CHANNEL_CANONICAL_KEYS)

        # Reject bool for active_dwell_ms and max_scroll_pct.
        for bad_dwell, bad_scroll in ((True, 50), (False, None), (1000, True), (1000, False)):
            with pytest.raises(TypeError):
                upsert_page_visit(
                    conn,
                    item_id=1,
                    visited_at=BASE_TS,
                    active_dwell_ms=bad_dwell,
                    max_scroll_pct=bad_scroll,
                    now_ms=BASE_TS,
                )

        # Seed shopping/tools (both English and CJK aliases) and confirm they are preserved.
        channels = [("shopping", 10_000), ("购物", 20_000), ("tools", 30_000), ("工具", 40_000)]
        for idx, (ch, dwell) in enumerate(channels):
            cur = conn.execute(
                "INSERT INTO items (title, url, channel) VALUES (?, ?, ?)",
                (f"Page {idx}", f"https://example.invalid/{idx}", ch),
            )
            upsert_page_visit(
                conn,
                item_id=int(cur.lastrowid),
                visited_at=BASE_TS + idx * 1000,
                active_dwell_ms=dwell,
                max_scroll_pct=50,
                now_ms=BASE_TS + idx * 1000,
            )

        # Non-empty DB with tz_offset_minutes=None must not raise TypeError.
        summary = build_attention_summary(
            conn, from_ts=BASE_TS - 1000, to_ts=BASE_TS + 10_000, days=1, tz_offset_minutes=None,
        )
        assert summary["window"]["date_timezone"] == "UTC"
        assert summary["hourly_visits"]
        assert summary["channel_dwell_ms"]["shopping"] == 30_000
        assert summary["channel_visits"]["shopping"] == 2
        assert summary["channel_dwell_ms"]["tools"] == 70_000
        assert summary["channel_visits"]["tools"] == 2
        assert summary["channel_dwell_ms"]["other"] == 0
        assert summary["channel_visits"]["other"] == 0
        assert {p["channel"] for p in summary["top_pages"]} == {"shopping", "tools"}
