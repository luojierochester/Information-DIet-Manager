"""Tests for Cognitive Metabolism Rings, 24h Circadian Spectrum, 256-d PCA Constellation,
Serendipity Resurfacing, and Diet Prescription Modes."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.hyh import app as app_mod
from src.hyh import db
from src.hyh.search_engine import remove_search_index


ADMIN_KEY = "A" * 44
COLLECTOR_KEY = "C" * 44


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "metabolism_test.sqlite3"
    monkeypatch.setenv("IDM_DB_PATH", str(db_file))
    monkeypatch.setenv("IDM_ADMIN_TOKEN", ADMIN_KEY)
    monkeypatch.setenv("IDM_COLLECTOR_TOKEN", COLLECTOR_KEY)
    monkeypatch.setattr(db, "DB_PATH", db_file)
    with TestClient(app_mod.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        yield client
    remove_search_index(db_file)


def test_empty_database_preserves_strict_null_ring_truthfulness(isolated_client: TestClient):
    headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    res = isolated_client.get("/dashboard/metabolism?days=7", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["rings"]["deep_signal"]["score"] is None
    assert body["rings"]["focus_calm"]["score"] is None
    assert body["rings"]["perspective_entropy"]["score"] is None
    assert len(body["circadian_hours"]) == 24
    assert all(h["item_count"] == 0 and h["dwell_ms"] == 0 for h in body["circadian_hours"])
    assert body["constellation"]["node_count"] == 0
    assert body["serendipity"] == []


def test_diet_mode_and_collector_pulse_boundary(isolated_client: TestClient):
    admin_headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    collector_headers = {"Authorization": f"Bearer {COLLECTOR_KEY}"}

    # Collector cannot read private metabolism or mutate diet mode
    assert isolated_client.get("/dashboard/metabolism", headers=collector_headers).status_code == 403
    assert isolated_client.post("/diet/mode", json={"mode": "deep_work"}, headers=collector_headers).status_code == 403

    expected_modes = {
        "balanced": {
            "target_deep_pct": 35.0,
            "max_rapid_switch_pct": 35.0,
            "target_entropy_pct": 50.0,
            "restricted_channels": [],
            "rapid_switch_threshold": 4,
            "feed_snack_budget_minutes": 5,
            "feed_scroll_burst_limit": 12,
            "sodium_sensitivity": "standard",
        },
        "deep_work": {
            "target_deep_pct": 55.0,
            "max_rapid_switch_pct": 20.0,
            "target_entropy_pct": 35.0,
            "restricted_channels": [],
            "rapid_switch_threshold": 3,
            "feed_snack_budget_minutes": 3,
            "feed_scroll_burst_limit": 8,
            "sodium_sensitivity": "standard",
        },
        "exploration": {
            "target_deep_pct": 30.0,
            "max_rapid_switch_pct": 40.0,
            "target_entropy_pct": 68.0,
            "restricted_channels": [],
            "rapid_switch_threshold": 6,
            "feed_snack_budget_minutes": 6,
            "feed_scroll_burst_limit": 14,
            "sodium_sensitivity": "relaxed",
        },
        "detox": {
            "target_deep_pct": 40.0,
            "max_rapid_switch_pct": 15.0,
            "target_entropy_pct": 45.0,
            "restricted_channels": [],
            "rapid_switch_threshold": 3,
            "feed_snack_budget_minutes": 2,
            "feed_scroll_burst_limit": 6,
            "sodium_sensitivity": "strict",
        },
    }

    # Admin updates each diet mode; collector reads non-private rhythm-only pulse policy
    for mode_id, expected_targets in expected_modes.items():
        res = isolated_client.post("/diet/mode", json={"mode": mode_id}, headers=admin_headers)
        assert res.status_code == 200
        body = res.json()
        assert body["mode"] == mode_id
        assert body["targets"] == expected_targets

        pulse = isolated_client.get("/diet/pulse", headers=collector_headers)
        assert pulse.status_code == 200
        assert len(pulse.content) < 400
        pulse_body = pulse.json()
        assert pulse_body["mode"] == mode_id
        assert set(pulse_body.keys()) == {"mode", "updated_at", "targets"}
        assert pulse_body["targets"] == expected_targets
        # Zero blanket channel policing in any diet mode
        assert pulse_body["targets"]["restricted_channels"] == []

        meta = isolated_client.get(f"/dashboard/metabolism?diet_mode={mode_id}", headers=admin_headers)
        assert meta.status_code == 200
        assert meta.json()["diet_mode"]["targets"] == expected_targets


def test_metabolism_rings_pca_constellation_and_serendipity_end_to_end(isolated_client: TestClient):
    admin_headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    collector_headers = {"Authorization": f"Bearer {COLLECTOR_KEY}"}
    now_ms = 1_760_000_000_000

    # Seed an older deep-read item on SQLite architecture (for Serendipity resurfacing)
    older_ts = now_ms - 5 * 86_400_000
    items = [
        {
            "url": "https://sqlite.org/wal-internals",
            "title": "SQLite WAL B-tree Concurrency Internals",
            "text": "Database indexing, B-tree query planner, write-ahead log isolation and SQLite storage.",
            "ts": older_ts,
            "source": "plugin",
            "channel": "edu",
        },
        {
            "url": "https://arxiv.org/abs/neural-attention",
            "title": "Transformer Neural Attention Scaling Laws",
            "text": "Deep learning transformer quantization, ONNX inference, tensor embedding space.",
            "ts": now_ms - 7_200_000,
            "source": "plugin",
            "channel": "edu",
        },
        {
            "url": "https://economist.example/macro-policy",
            "title": "Global Central Bank Monetary Interest Rates",
            "text": "Inflation bond yield curves, fiscal liquidity and macroeconomic trade balances.",
            "ts": now_ms - 5_400_000,
            "source": "plugin",
            "channel": "news",
        },
        {
            "url": "https://video.example/short-meme",
            "title": "Viral Funny Cat Compilation Clip",
            "text": "Hilarious meme trends celebrity gossip entertainment video stream.",
            "ts": now_ms - 3_600_000,
            "source": "plugin",
            "channel": "ent",
        },
        {
            "url": "https://db-notes.example/postgres-vs-sqlite",
            "title": "数据库索引优化与事务隔离查询计划",
            "text": "深入剖析数据库索引 B-tree 与慢查询优化、WAL 并发读写性能调优。",
            "ts": now_ms - 1_200_000,
            "source": "plugin",
            "channel": "edu",
        },
    ]
    for item in items:
        r = isolated_client.post("/collect", json=item, headers=collector_headers)
        assert r.status_code == 200

    # Record visits: 2 deep reads + 1 shallow switch
    visits = [
        {"url": "https://sqlite.org/wal-internals", "visited_at": older_ts + 1000, "active_dwell_ms": 240_000, "max_scroll_pct": 92},
        {"url": "https://db-notes.example/postgres-vs-sqlite", "visited_at": now_ms - 1_100_000, "active_dwell_ms": 180_000, "max_scroll_pct": 85},
        {"url": "https://video.example/short-meme", "visited_at": now_ms - 3_500_000, "active_dwell_ms": 8_000, "max_scroll_pct": 15},
    ]
    for v in visits:
        vr = isolated_client.post("/collect/visit", json=v, headers=collector_headers)
        assert vr.status_code == 200

    from src.hyh.cognitive_metabolism import compute_cognitive_metabolism
    with db.get_conn() as conn:
        snap = compute_cognitive_metabolism(conn, db.DB_PATH, days=7, now_ms=now_ms)

    # Measured attention rings: 420s deep out of 428s total (~98.1%), 1 shallow out of 3 visits (focus_calm = 66.7%)
    assert snap["rings"]["deep_signal"]["score"] > 95.0
    assert snap["rings"]["focus_calm"]["score"] == pytest.approx(66.7, abs=0.2)
    assert snap["rings"]["perspective_entropy"]["score"] is not None
    assert snap["rings"]["perspective_entropy"]["score"] > 40.0

    # 256-d PCA Constellation has 5 nodes in [-1, 1] and links the bilingual DB articles!
    const = snap["constellation"]
    assert const["dim"] == 256
    assert const["node_count"] == 5
    for node in const["nodes"]:
        assert -1.0 <= node["x"] <= 1.0
        assert -1.0 <= node["y"] <= 1.0
        assert node["category"] in {
            "learning",
            "news",
            "tools",
            "social",
            "entertainment",
            "shopping",
            "other",
        }
    node_cats = {node["url"]: node["category"] for node in const["nodes"]}
    assert node_cats["https://arxiv.org/abs/neural-attention"] == "learning"
    assert node_cats["https://economist.example/macro-policy"] == "news"
    assert node_cats["https://video.example/short-meme"] == "entertainment"
    assert const["edge_count"] >= 1

    # Serendipity Resurfacing: recent Chinese DB article (index 4) awakens older English SQLite WAL article (index 0)
    # Wait: recent_focus takes latest min(5, 5) when <=5 items; let's add 4 more recent items so older_ts is outside top-5!
    for extra in range(4):
        isolated_client.post(
            "/collect",
            json={
                "url": f"https://recent.example/note-{extra}",
                "title": f"Recent Systems Note {extra}",
                "text": "SQLite B-tree database query optimization and WAL concurrency.",
                "ts": now_ms - (500_000 - extra * 50_000),
                "source": "plugin",
                "channel": "edu",
            },
            headers=collector_headers,
        )

    with db.get_conn() as conn:
        snap2 = compute_cognitive_metabolism(conn, db.DB_PATH, days=7, now_ms=now_ms)
    assert len(snap2["serendipity"]) >= 1
    gem_urls = [g["url"] for g in snap2["serendipity"]]
    assert "https://sqlite.org/wal-internals" in gem_urls


def test_set_active_diet_mode_uses_exclusive_unique_private_temp_file_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import json as json_mod
    import threading
    from src.hyh import cognitive_metabolism as cm

    db_file = tmp_path / "mode_atomic.sqlite3"
    sidecar = cm._mode_sidecar_path(db_file)
    assert sidecar is not None

    open_calls: list[tuple[Path, int, int]] = []
    real_open = os.open

    def spy_open(path, flags, mode=0o777, *args, **kwargs):
        open_calls.append((Path(path), flags, mode))
        return real_open(path, flags, mode, *args, **kwargs)

    monkeypatch.setattr(cm.os, "open", spy_open)
    res = cm.set_active_diet_mode(db_file, "deep_work")
    assert res["mode"] == "deep_work"
    assert len(open_calls) == 1
    tmp_path_used, flags, mode = open_calls[0]
    assert tmp_path_used != sidecar.with_suffix(".tmp")
    assert tmp_path_used.name.startswith(f"{sidecar.name}.")
    assert tmp_path_used.name.endswith(".tmp")
    assert flags == (os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    assert mode == 0o600
    assert list(tmp_path.glob("*.tmp")) == []
    assert json_mod.loads(sidecar.read_text(encoding="utf-8"))["mode"] == "deep_work"

    # Failure during write cleans up the unique temp file and preserves existing mode file.
    def boom_dump(*_args, **_kwargs):
        raise RuntimeError("disk write failed")

    monkeypatch.setattr(cm.json, "dump", boom_dump)
    with pytest.raises(RuntimeError, match="disk write failed"):
        cm.set_active_diet_mode(db_file, "detox")
    assert list(tmp_path.glob("*.tmp")) == []
    assert json_mod.loads(sidecar.read_text(encoding="utf-8"))["mode"] == "deep_work"
    monkeypatch.undo()

    # Concurrent toggles never collide on a shared .tmp path.
    modes = ["balanced", "deep_work", "exploration", "detox"] * 5
    errors: list[BaseException] = []

    def worker(target_mode: str) -> None:
        try:
            cm.set_active_diet_mode(db_file, target_mode)
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(m,)) for m in modes]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert list(tmp_path.glob("*.tmp")) == []
    assert cm.get_active_diet_mode(db_file)["mode"] in set(modes)

    # remove_diet_mode_sidecar cleans sidecar plus legacy and unique leftover temp files.
    stale_legacy = sidecar.with_suffix(".tmp")
    stale_unique = sidecar.with_name(f"{sidecar.name}.deadbeef1234.tmp")
    stale_legacy.write_text("stale", encoding="utf-8")
    stale_unique.write_text("stale", encoding="utf-8")
    cm.remove_diet_mode_sidecar(db_file)
    assert not sidecar.exists()
    assert not stale_legacy.exists()
    assert not stale_unique.exists()


def test_diet_mode_sidecar_hardening_database_id_corrupt_and_missing_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import json as json_mod
    import sqlite3
    from src.hyh import cognitive_metabolism as cm

    db_file = tmp_path / "mode_hardened.sqlite3"
    sidecar = cm._mode_sidecar_path(db_file)
    assert sidecar is not None

    # Create a real SQLite DB with items_revision.database_id = "db-one"
    with sqlite3.connect(db_file) as conn:
        conn.execute(
            "CREATE TABLE items_revision (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), database_id TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0)"
        )
        conn.execute("INSERT INTO items_revision (singleton, database_id, revision) VALUES (1, 'db-one', 0)")

    # Spy on protect_private_files + os.replace order across initial write and overwrite.
    events: list[tuple[str, Path]] = []
    real_protect = cm.protect_private_files
    real_replace = cm.os.replace

    def spy_protect(paths):
        for p in paths:
            events.append(("protect", Path(p)))
        return real_protect(paths)

    def spy_replace(src, dst):
        events.append(("replace", Path(src)))
        return real_replace(src, dst)

    monkeypatch.setattr(cm, "protect_private_files", spy_protect)
    monkeypatch.setattr(cm.os, "replace", spy_replace)

    cm.set_active_diet_mode(db_file, "deep_work")
    assert events[0][0] == "protect"
    assert events[1][0] == "replace"
    assert events[0][1] == events[1][1]
    assert events[0][1] != sidecar
    assert events[0][1].name.endswith(".tmp")
    assert json_mod.loads(sidecar.read_text(encoding="utf-8"))["database_id"] == "db-one"

    # Overwriting a pre-existing sidecar MUST still harden the temp file before replace.
    events.clear()
    cm.set_active_diet_mode(db_file, "exploration")
    assert events[0][0] == "protect"
    assert events[1][0] == "replace"
    assert events[0][1] == events[1][1]

    # Failure in protect_private_files aborts cleanly without updating cache or sidecar; retry succeeds.
    def fail_protect(_paths):
        raise RuntimeError("acl failed")

    monkeypatch.setattr(cm, "protect_private_files", fail_protect)
    with pytest.raises(RuntimeError, match="acl failed"):
        cm.set_active_diet_mode(db_file, "detox")
    assert cm.get_active_diet_mode(db_file)["mode"] == "exploration"
    assert list(tmp_path.glob("*.tmp")) == []

    monkeypatch.setattr(cm, "protect_private_files", spy_protect)
    events.clear()
    cm.set_active_diet_mode(db_file, "detox")
    assert [name for name, _ in events] == ["protect", "replace"]
    assert cm.get_active_diet_mode(db_file)["mode"] == "detox"

    # Relative path and resolved path share the exact same _MEMORY_MODES key.
    monkeypatch.chdir(tmp_path)
    rel_db = Path("mode_hardened.sqlite3")
    assert cm._mode_cache_key(rel_db) == cm._mode_cache_key(db_file)
    assert cm.get_active_diet_mode(rel_db)["mode"] == "detox"

    # Explicit database_id mismatch resets cache, removes stale sidecar, and returns balanced.
    assert cm.get_active_diet_mode(db_file, database_id="db-other")["mode"] == "balanced"
    assert not sidecar.exists()
    assert cm._mode_cache_key(db_file) not in cm._MEMORY_MODES

    # Automatic items_revision.database_id mismatch detection when DB file is replaced.
    cm.set_active_diet_mode(db_file, "deep_work", database_id="db-one")
    with sqlite3.connect(db_file) as conn:
        conn.execute("UPDATE items_revision SET database_id = 'db-two' WHERE singleton = 1")
    res_auto = cm.get_active_diet_mode(db_file)
    assert res_auto["mode"] == "balanced"
    assert res_auto["updated_at"] == 0
    assert not sidecar.exists()

    # Legacy sidecar without database_id stays backward-compatible.
    sidecar.write_text('{"mode": "exploration", "updated_at": 1234}', encoding="utf-8")
    res_legacy = cm.get_active_diet_mode(db_file, database_id="db-two")
    assert res_legacy["mode"] == "exploration"
    assert res_legacy["updated_at"] == 1234

    # Corrupt JSON or invalid updated_at/mode/database_id resets cache instead of returning stale mode.
    bad_payloads = [
        "{broken json",
        "[]",
        '{"mode": "invalid_mode", "updated_at": 100}',
        '{"mode": "detox", "updated_at": true}',
        '{"mode": "detox", "updated_at": false}',
        '{"mode": "detox", "updated_at": 12.5}',
        '{"mode": "detox", "updated_at": -1}',
        '{"mode": "detox", "updated_at": null}',
        '{"mode": "detox", "updated_at": "100"}',
        '{"mode": "detox", "updated_at": 100, "database_id": ""}',
        '{"mode": "detox", "updated_at": 100, "database_id": 42}',
    ]
    for raw in bad_payloads:
        cm.set_active_diet_mode(db_file, "detox")
        sidecar.write_text(raw, encoding="utf-8")
        res_bad = cm.get_active_diet_mode(db_file)
        assert res_bad["mode"] == "balanced", f"failed for payload: {raw}"
        assert res_bad["updated_at"] == 0, f"failed for payload: {raw}"
        assert cm._mode_cache_key(db_file) not in cm._MEMORY_MODES

    # Missing parent directory raises OSError/FileNotFoundError and does not pollute cache.
    missing_db = tmp_path / "does_not_exist" / "vault.sqlite3"
    with pytest.raises(FileNotFoundError):
        cm.set_active_diet_mode(missing_db, "deep_work")
    assert cm._mode_cache_key(missing_db) not in cm._MEMORY_MODES

    # Bracket characters in filename are cleaned safely by remove_diet_mode_sidecar.
    bracket_db = tmp_path / "vault[1].sqlite3"
    bracket_sidecar = cm._mode_sidecar_path(bracket_db)
    assert bracket_sidecar is not None
    cm.set_active_diet_mode(bracket_db, "deep_work")
    stale_tmp = bracket_sidecar.with_name(f"{bracket_sidecar.name}.abc123.tmp")
    stale_tmp.write_text("stale", encoding="utf-8")
    cm.remove_diet_mode_sidecar(bracket_db)
    assert not bracket_sidecar.exists()
    assert not stale_tmp.exists()


def test_metabolism_channel_canonicalization_window_truncation_and_visit_bounds(
    tmp_path: Path,
):
    import math
    import sqlite3
    import struct
    from src.hyh.cognitive_metabolism import compute_cognitive_metabolism

    db_file = tmp_path / "meta_bounds.sqlite3"
    now_ms = 1_760_000_000_000
    day_ms = 86_400_000

    def pack_vec(vals: list[float]) -> bytes:
        return struct.pack(f"<{len(vals)}f", *vals)

    with sqlite3.connect(db_file) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                title TEXT NOT NULL,
                text TEXT,
                ts INTEGER,
                source TEXT NOT NULL DEFAULT 'plugin',
                channel TEXT
            );
            CREATE TABLE embeddings (
                item_id INTEGER PRIMARY KEY,
                vector BLOB,
                model TEXT,
                dim INTEGER
            );
            CREATE TABLE page_visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                visited_at INTEGER NOT NULL,
                active_dwell_ms INTEGER NOT NULL,
                max_scroll_pct INTEGER
            );
            """
        )
        # 3 aliases of learning with identical orthogonal vec -> 1 canonical channel ("learning")
        # + 1 entertainment item with same url domain -> 2 distinct channels total.
        # Add 1 NULL-ts item that MUST be excluded from window_rows.
        rows = [
            ("https://shared.example/a", "Note A", now_ms - 10_000, "edu", [1.0, 0.0, 0.0, 0.0]),
            ("https://shared.example/b", "Note B", now_ms - 20_000, "Learning", [0.0, 1.0, 0.0, 0.0]),
            ("https://shared.example/c", "Note C", now_ms - 30_000, "学习", [0.0, 0.0, 1.0, 0.0]),
            ("https://shared.example/d", "Clip D", now_ms - 40_000, "ENT", [0.0, 0.0, 0.0, 1.0]),
            ("https://shared.example/null", "Undated", None, "news", [0.5, 0.5, 0.5, 0.5]),
        ]
        for url, title, ts, channel, vec in rows:
            cur = conn.execute(
                "INSERT INTO items (url, title, text, ts, channel) VALUES (?, ?, '', ?, ?)",
                (url, title, ts, channel),
            )
            conn.execute(
                "INSERT INTO embeddings (item_id, vector, model, dim) VALUES (?, ?, 'test-m', 4)",
                (cur.lastrowid, pack_vec(vec)),
            )
        # Record one in-window visit and one older pre-cutoff visit for Note A.
        conn.execute(
            "INSERT INTO page_visits (item_id, visited_at, active_dwell_ms, max_scroll_pct) VALUES (1, ?, 100000, 40)",
            (now_ms - 5_000,),
        )
        conn.execute(
            "INSERT INTO page_visits (item_id, visited_at, active_dwell_ms, max_scroll_pct) VALUES (1, ?, 500000, 99)",
            (now_ms - 20 * day_ms,),
        )
        snap = compute_cognitive_metabolism(conn, db_file, days=7, now_ms=now_ms)

        # NULL-ts item excluded -> 4 embedded nodes, not 5.
        assert snap["window_truncated"] is False
        assert snap["rings"]["perspective_entropy"]["embedded_count"] == 4
        # Orthogonal unit vectors => mean_cos = 0 => angular_diversity = 1.0.
        # Canonical channels: 3 learning + 1 entertainment => Shannon = -(0.75 ln 0.75 + 0.25 ln 0.25).
        expected_shannon = -(0.75 * math.log(0.75) + 0.25 * math.log(0.25))
        expected_entropy = round(min(100.0, (0.76 * 1.0 + 0.24 * min(1.0, expected_shannon / math.log(5.0))) * 100.0), 1)
        assert snap["rings"]["perspective_entropy"]["score"] == expected_entropy

        # Constellation node dwell_ms/scroll_pct excludes pre-cutoff visit.
        note_a = next(n for n in snap["constellation"]["nodes"] if n["url"] == "https://shared.example/a")
        assert note_a["dwell_ms"] == 100_000
        assert note_a["scroll_pct"] == 40

        # Identical channel aliases ("edu" vs "Learning") do not create false channel bridges.
        conn.execute("DELETE FROM items")
        conn.execute("DELETE FROM embeddings")
        conn.execute("DELETE FROM page_visits")
        for idx, ch in enumerate(("edu", "Learning", "学习")):
            cur = conn.execute(
                "INSERT INTO items (url, title, text, ts, channel) VALUES (?, ?, '', ?, ?)",
                (f"https://same.example/{idx}", f"Doc {idx}", now_ms - (idx + 1) * 1000, ch),
            )
            conn.execute(
                "INSERT INTO embeddings (item_id, vector, model, dim) VALUES (?, ?, 'test-m', 4)",
                (cur.lastrowid, pack_vec([1.0, 0.0, 0.0, 0.0])),
            )
        snap_alias = compute_cognitive_metabolism(conn, db_file, days=7, now_ms=now_ms)
        assert snap_alias["constellation"]["edge_count"] >= 1
        assert snap_alias["constellation"]["cross_domain_bridges"] == 0
        assert snap_alias["constellation"]["cross_topic_bridges"] == 0
        assert all(edge["cross_topic"] is False for edge in snap_alias["constellation"]["edges"])

        # Exact 160 items -> window_truncated False; 161 items -> window_truncated True.
        conn.execute("DELETE FROM items")
        conn.execute("DELETE FROM embeddings")
        for idx in range(160):
            conn.execute(
                "INSERT INTO items (url, title, text, ts, channel) VALUES (?, ?, '', ?, 'edu')",
                (f"https://cap.example/{idx}", f"Item {idx}", now_ms - (idx + 1) * 1000),
            )
        assert compute_cognitive_metabolism(conn, db_file, days=7, now_ms=now_ms)["window_truncated"] is False
        conn.execute(
            "INSERT INTO items (url, title, text, ts, channel) VALUES (?, ?, '', ?, 'edu')",
            ("https://cap.example/160", "Item 160", now_ms - 161_000),
        )
        assert compute_cognitive_metabolism(conn, db_file, days=7, now_ms=now_ms)["window_truncated"] is True


def test_metabolism_window_delta_rounding_serendipity_and_pca_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import math
    import sqlite3
    import struct
    from src.hyh import cognitive_metabolism as cm
    from src.hyh.taste_curation import record_feed_session, remove_curation_sidecar

    db_file = tmp_path / "meta_p1_6.sqlite3"
    now_ms = 1_760_000_000_000
    day_ms = 86_400_000

    def pack_vec(vals: list[float]) -> bytes:
        return struct.pack(f"<{len(vals)}f", *vals)

    with sqlite3.connect(db_file) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                title TEXT NOT NULL,
                text TEXT,
                ts INTEGER NOT NULL,
                source TEXT NOT NULL DEFAULT 'plugin',
                channel TEXT
            );
            CREATE TABLE embeddings (
                item_id INTEGER PRIMARY KEY,
                vector BLOB,
                model TEXT,
                dim INTEGER
            );
            CREATE TABLE page_visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                visited_at INTEGER NOT NULL,
                active_dwell_ms INTEGER NOT NULL,
                max_scroll_pct INTEGER
            );
            """
        )
        # 1. Exact unrounded delta test:
        #    curr deep = 100_000 / 995_600 = 10.04419% -> rounds to 10.0
        #    prev deep = 100_000 / 1_004_500 = 9.95520% -> rounds to 10.0
        #    round(curr - prev, 1) == 0.1 (whereas round(curr) - round(prev) == 0.0).
        item_ids = []
        for idx, (url, ts, vec) in enumerate([
            ("https://old.example/gem", now_ms - 12 * day_ms, [1.0, 0.0, 0.0, 0.0]),
            ("https://curr.example/a", now_ms - 10_000, [1.0, 0.0, 0.0, 0.0]),
            ("https://curr.example/b", now_ms - 20_000, [1.0, 0.0, 0.0, 0.0]),
            ("https://curr.example/c", now_ms - 30_000, [1.0, 0.0, 0.0, 0.0]),
            ("https://curr.example/d", now_ms - 40_000, [1.0, 0.0, 0.0, 0.0]),
            ("https://curr.example/e", now_ms - 50_000, [1.0, 0.0, 0.0, 0.0]),
            ("https://curr.example/in-window-candidate", now_ms - 3 * day_ms, [1.0, 0.0, 0.0, 0.0]),
        ]):
            cur = conn.execute(
                "INSERT INTO items (url, title, text, ts, channel) VALUES (?, ?, '', ?, 'edu')",
                (url, f"Doc {idx}", ts),
            )
            iid = cur.lastrowid
            item_ids.append(iid)
            conn.execute(
                "INSERT INTO embeddings (item_id, vector, model, dim) VALUES (?, ?, 'test-m', 4)",
                (iid, pack_vec(vec)),
            )
        # Current window: 1 deep visit (100_000ms) + 20 non-deep visits totaling 895_600ms (max_scroll_pct 10)
        conn.execute(
            "INSERT INTO page_visits (item_id, visited_at, active_dwell_ms, max_scroll_pct) VALUES (?, ?, 100000, 80)",
            (item_ids[1], now_ms - 5_000),
        )
        for k in range(20):
            dwell = 44_780
            conn.execute(
                "INSERT INTO page_visits (item_id, visited_at, active_dwell_ms, max_scroll_pct) VALUES (?, ?, ?, 10)",
                (item_ids[2], now_ms - 6_000 - k, dwell),
            )
        # Previous window: 1 deep visit (100_000ms) + 20 non-deep visits totaling 904_500ms (max_scroll_pct 10)
        prev_base = now_ms - 10 * day_ms
        conn.execute(
            "INSERT INTO page_visits (item_id, visited_at, active_dwell_ms, max_scroll_pct) VALUES (?, ?, 100000, 80)",
            (item_ids[0], prev_base),
        )
        for k in range(20):
            dwell = 45_225
            conn.execute(
                "INSERT INTO page_visits (item_id, visited_at, active_dwell_ms, max_scroll_pct) VALUES (?, ?, ?, 10)",
                (item_ids[0], prev_base - 1_000 - k, dwell),
            )

        snap = cm.compute_cognitive_metabolism(conn, db_file, days=7, now_ms=now_ms)
        assert snap["rings"]["deep_signal"]["score"] == 10.0
        assert snap["window_delta"]["has_baseline"] is True
        assert snap["window_delta"]["deep_pct_delta"] == 0.1

        # 2. Serendipity excludes in-window candidate when older archive item qualifies,
        #    and allows genuine similarity_pct == 100.
        assert [g["url"] for g in snap["serendipity"]] == ["https://old.example/gem"]
        assert snap["serendipity"][0]["similarity_pct"] == 100

        # 3. Feed-only previous window (prev_measured == 0) has_baseline MUST be False.
        conn.execute("DELETE FROM page_visits WHERE visited_at < ?", (now_ms - 7 * day_ms,))
        record_feed_session(
            db_file,
            url_or_host="https://weibo.com/hot",
            channel="soc",
            started_at=prev_base,
            active_dwell_ms=60_000,
            scroll_bursts=5,
            now_ms=now_ms,
        )
        snap_feed_only = cm.compute_cognitive_metabolism(conn, db_file, days=7, now_ms=now_ms)
        assert snap_feed_only["window_delta"]["has_baseline"] is False
        assert snap_feed_only["window_delta"]["prev_measured_visits"] == 1

        # 4. NumPy constellation edge loop skips non-finite similarities cleanly.
        if cm._np is not None:
            real_np = cm._np
            real_asarray = real_np.asarray

            def nan_f32_asarray(data, dtype=None, *args, **kwargs):
                arr = real_asarray(data, dtype=dtype, *args, **kwargs)
                if dtype is real_np.float32:
                    out = arr.copy()
                    out[0, 0] = real_np.nan
                    return out
                return arr

            monkeypatch.setattr(real_np, "asarray", nan_f32_asarray)
            snap_nan = cm.compute_cognitive_metabolism(conn, db_file, days=7, now_ms=now_ms)
            nan_node_id = snap_nan["constellation"]["nodes"][0]["id"]
            assert all(math.isfinite(e["similarity"]) for e in snap_nan["constellation"]["edges"])
            assert all(
                e["source"] != nan_node_id and e["target"] != nan_node_id
                for e in snap_nan["constellation"]["edges"]
            )
            monkeypatch.setattr(real_np, "asarray", real_asarray)

        remove_curation_sidecar(db_file)

    # 4. _project_pca_2d falls back cleanly on np.linalg.LinAlgError.
    if cm._np is not None:
        def boom_svd(*_args, **_kwargs):
            raise cm._np.linalg.LinAlgError("SVD did not converge")

        monkeypatch.setattr(cm._np.linalg, "svd", boom_svd)
        coords = cm._project_pca_2d([
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0],
        ])
        assert len(coords) == 3
        assert all(-1.0 <= x <= 1.0 and -1.0 <= y <= 1.0 for x, y in coords)


def test_constellation_cross_topic_bridges_and_top1_cross_category_preservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import sqlite3
    import struct
    from src.hyh import cognitive_metabolism as cm

    db_file = tmp_path / "cross_topic.sqlite3"
    now_ms = 1_760_000_000_000

    def pack_vec(vals: list[float]) -> bytes:
        return struct.pack(f"<{len(vals)}f", *vals)

    with sqlite3.connect(db_file) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                title TEXT NOT NULL,
                text TEXT,
                ts INTEGER NOT NULL,
                source TEXT NOT NULL DEFAULT 'plugin',
                channel TEXT
            );
            CREATE TABLE embeddings (
                item_id INTEGER PRIMARY KEY,
                vector BLOB,
                model TEXT,
                dim INTEGER
            );
            CREATE TABLE page_visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL,
                visited_at INTEGER NOT NULL,
                active_dwell_ms INTEGER NOT NULL,
                max_scroll_pct INTEGER
            );
            """
        )
        # Anchor (learning, host-a) has TWO very close same-category neighbors (sim ~0.99 & ~0.97)
        # plus ONE cross-category neighbor (news, sim ~0.55 >= 0.28). Top-2 overall alone would
        # eclipse the cross-category bridge; top-2 + top-1 cross-category MUST preserve it!
        # Also include an isolated cross-category node below threshold (< 0.28) that MUST NOT bridge.
        rows = [
            ("https://host-a.example/anchor", "Anchor Systems", "edu", [1.0, 0.0, 0.0, 0.0]),
            ("https://host-b.example/same-1", "Same Cluster One", "edu", [0.99, 0.14, 0.0, 0.0]),
            ("https://host-c.example/same-2", "Same Cluster Two", "edu", [0.97, 0.24, 0.0, 0.0]),
            ("https://news-x.example/bridge", "Cross Topic News", "news", [0.55, 0.0, 0.835, 0.0]),
            ("https://ent-y.example/distant", "Unrelated Clip", "ent", [0.0, 0.0, 0.0, 1.0]),
        ]
        id_by_url: dict[str, int] = {}
        for idx, (url, title, channel, vec) in enumerate(rows):
            cur = conn.execute(
                "INSERT INTO items (url, title, text, ts, channel) VALUES (?, ?, '', ?, ?)",
                (url, title, now_ms - (idx + 1) * 1000, channel),
            )
            iid = int(cur.lastrowid)
            id_by_url[url] = iid
            conn.execute(
                "INSERT INTO embeddings (item_id, vector, model, dim) VALUES (?, ?, 'test-m', 4)",
                (iid, pack_vec(vec)),
            )

        # Verify both NumPy path and pure-Python fallback produce identical truthful cross-topic results.
        snap_np = cm.compute_cognitive_metabolism(conn, db_file, days=7, now_ms=now_ms)
        monkeypatch.setattr(cm, "_np", None)
        snap_py = cm.compute_cognitive_metabolism(conn, db_file, days=7, now_ms=now_ms)

        anchor_id = id_by_url["https://host-a.example/anchor"]
        news_id = id_by_url["https://news-x.example/bridge"]
        distant_id = id_by_url["https://ent-y.example/distant"]

        for snap in (snap_np, snap_py):
            const = snap["constellation"]
            edges = const["edges"]
            assert const["cross_topic_bridges"] == sum(1 for e in edges if e["cross_topic"])
            assert const["cross_domain_bridges"] == sum(1 for e in edges if e["bridge"])
            assert const["cross_topic_bridges"] >= 1
            assert const["cross_domain_bridges"] > const["cross_topic_bridges"]

            # Anchor <-> News bridge MUST survive even though Anchor had 2 closer same-category neighbors
            bridge_edge = next(
                (
                    e
                    for e in edges
                    if {e["source"], e["target"]} == {anchor_id, news_id}
                ),
                None,
            )
            assert bridge_edge is not None
            assert bridge_edge["cross_topic"] is True
            assert bridge_edge["bridge"] is True
            assert bridge_edge["similarity"] >= 0.50

            # Same-category cross-domain edge stays bridge=True, cross_topic=False
            same_cat_edges = [e for e in edges if not e["cross_topic"]]
            assert len(same_cat_edges) >= 1
            assert all(e["bridge"] is True for e in same_cat_edges)

            # Distant unrelated node below 0.28 has zero edges
            assert all(distant_id not in (e["source"], e["target"]) for e in edges)

        # NumPy and pure-Python edge sets match exactly
        np_edge_keys = {(e["source"], e["target"], e["cross_topic"], e["bridge"]) for e in snap_np["constellation"]["edges"]}
        py_edge_keys = {(e["source"], e["target"], e["cross_topic"], e["bridge"]) for e in snap_py["constellation"]["edges"]}
        assert np_edge_keys == py_edge_keys

