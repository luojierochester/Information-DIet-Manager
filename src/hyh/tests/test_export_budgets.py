"""Export bounds and compatibility with synthetic records and temporary files."""
import csv
import io
import json
import sys
import tempfile

import pytest
from fastapi.testclient import TestClient

from src.hyh import app as api, db, export_io


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "export.sqlite3")
    files = []

    def temporary():
        stream = tempfile.TemporaryFile(mode="w+b", dir=tmp_path)
        files.append(stream)
        return stream

    # Test only synthetic data here; production private ACL creation is also
    # exercised by the unpatched export contract tests.
    monkeypatch.setattr(export_io, "_temporary_file", temporary)
    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000),
                    headers={"Authorization": "Bearer " + "a" * 43}) as client:
        yield client, files
    assert all(stream.closed for stream in files)


def collect(client, i=0, **changes):
    item = {"url": f"https://example.com/{i}", "title": f"Synthetic {i}", "text": f"文本 {i} 😀",
            "source": "import", "channel": "edu", "ts": 1000 + i}
    item.update(changes)
    assert client.post("/collect", json=item).status_code == 200


@pytest.mark.parametrize("path,params", [
    ("/export/lsj", {"view": "raw"}), ("/export/lsj", {"view": "analysis"}),
    ("/export/lsj/training", {"bare": "true"}), ("/export/lsj/training", {"bare": "false"}),
])
@pytest.mark.parametrize("fmt", ["json", "jsonl", "csv"])
def test_complete_encoded_byte_budget_includes_unicode_and_wrapper(client, monkeypatch, path, params, fmt):
    http, files = client
    collect(http)
    query = {**params, "fmt": fmt}
    baseline = http.get(path, params=query)
    assert baseline.status_code == 200
    size = len(baseline.content)
    assert int(baseline.headers["content-length"]) == size
    monkeypatch.setattr(export_io, "MAX_EXPORT_BYTES", size)
    exact = http.get(path, params=query)
    assert exact.status_code == 200 and exact.content == baseline.content
    monkeypatch.setattr(export_io, "MAX_EXPORT_BYTES", size - 1)
    rejected = http.get(path, params=query)
    assert rejected.status_code == 413
    assert rejected.headers["cache-control"] == "no-store"
    assert "文本" not in rejected.text and all(stream.closed for stream in files)


@pytest.mark.parametrize("fmt", ["json", "jsonl", "csv"])
def test_training_preserves_limit_before_filter_and_dedup_and_timestamp_order(client, fmt):
    http, _ = client
    collect(http, 1, ts=10, text="First input")
    collect(http, 2, ts=10, text="  First   input  ")
    collect(http, 3, ts=5, url="http://localhost/private", text="filtered")
    collect(http, 4, ts=15, text="Outside scanned limit")
    response = http.get("/export/lsj/training", params={"fmt": fmt, "limit_rows": 3, "bare": "false"})
    assert response.status_code == 200
    if fmt == "json":
        assert response.json() == {"items": [{"input": "First input", "label": "edu", "ts": 10,
            "url": "https://example.com/1", "title": "Synthetic 1", "source": "import"}],
            "count": 1, "label_field": "channel", "from_ts": None, "to_ts": None}
    elif fmt == "jsonl":
        assert not response.content.endswith(b"\n")
        assert json.loads(response.content)["input"] == "First input"
    else:
        rows = list(csv.DictReader(io.StringIO(response.text)))
        assert len(rows) == 1 and rows[0]["input"] == "First input"


@pytest.mark.parametrize("field", ["url", "title", "text", "lang", "channel", "author", "tags", "meta"])
def test_oversized_legacy_nullable_field_is_rejected_before_loading_record(client, monkeypatch, field):
    http, _ = client
    collect(http)
    with db.get_conn() as conn:
        conn.execute(f"UPDATE items SET {field} = ?", ("x" * (export_io.MAX_ROW_BYTES + 1),))
    shaped = []
    original = api._shape_export_rows

    def observe(rows, view):
        for row in rows:
            shaped.append(row)
            yield from original([row], view)

    monkeypatch.setattr(api, "_shape_export_rows", observe)
    response = http.get("/export/lsj")
    assert response.status_code == 413 and not shaped


def test_dedup_budget_keeps_exact_keys_and_does_not_charge_duplicates(client, monkeypatch):
    http, _ = client
    collect(http, 1, text="SAME input")
    collect(http, 2, text="same    input")
    normalized = api.normalize_text("", "SAME input")
    monkeypatch.setattr(export_io, "MAX_DEDUP_BYTES", sys.getsizeof(normalized) + 128)
    assert len(http.get("/export/lsj/training").json()) == 1
    collect(http, 3, text="a distinct input")
    assert http.get("/export/lsj/training").status_code == 413
    response = http.get("/export/lsj/training", params={"dedup_by_input": "false"})
    assert response.status_code == 200 and len(response.json()) == 3


@pytest.mark.parametrize("fault", ["write", "flush", "seek"])
def test_storage_failure_is_safe_and_closes_artifact(client, monkeypatch, fault):
    http, files = client
    collect(http)
    original = export_io._temporary_file

    class BrokenFile:
        def __init__(self):
            self.stream = original()

        def __getattr__(self, name):
            if name == fault:
                def fail(*args, **kwargs):
                    raise OSError("synthetic-private-path-and-text")
                return fail
            return getattr(self.stream, name)

    monkeypatch.setattr(export_io, "_temporary_file", BrokenFile)
    response = http.get("/export/lsj")
    assert response.status_code == 507
    assert "synthetic-private" not in response.text
    assert all(stream.closed for stream in files)
    assert http.get("/items").status_code == 200


def test_storage_creation_failure_and_timed_out_preparation_release_resources(client, monkeypatch):
    http, files = client
    original = export_io._temporary_file

    def unavailable():
        raise OSError("synthetic-private-path")

    monkeypatch.setattr(export_io, "_temporary_file", unavailable)
    assert http.get("/export/lsj").status_code == 507
    monkeypatch.setattr(export_io, "_temporary_file", original)
    monkeypatch.setattr(export_io, "PREPARE_SECONDS", 0)
    timeout = http.get("/export/lsj")
    assert timeout.status_code == 503 and timeout.headers["retry-after"] == "5"
    assert all(stream.closed for stream in files)
    monkeypatch.setattr(export_io, "PREPARE_SECONDS", 15)
    assert http.get("/export/lsj").status_code == 200


def test_invalid_legacy_json_cannot_emit_nonfinite_json_or_leak_data(client):
    http, files = client
    collect(http)
    with db.get_conn() as conn:
        conn.execute("UPDATE items SET meta = ?", ('{"private": NaN}',))
    response = http.get("/export/lsj")
    assert response.status_code == 409
    assert "private" not in response.text and all(stream.closed for stream in files)


def test_close_failure_does_not_mask_original_disk_error(client, monkeypatch, caplog):
    http, files = client
    original = export_io._temporary_file

    class BrokenFile:
        def __init__(self):
            self.stream = original()

        def write(self, *_args):
            raise OSError("synthetic-private-write-path")

        def close(self):
            self.stream.close()
            raise OSError("synthetic-private-close-path")

    monkeypatch.setattr(export_io, "_temporary_file", BrokenFile)
    response = http.get("/export/lsj")
    assert response.status_code == 507
    assert all(stream.closed for stream in files)
    assert "synthetic-private" not in response.text + caplog.text


def test_sql_scanning_timeout_closes_read_snapshot_and_allows_next_write(client, monkeypatch):
    from contextlib import contextmanager
    http, files = client
    for i in range(60):
        collect(http, i)
    original = export_io.get_conn

    @contextmanager
    def expire_when_scanning():
        with original() as conn:
            def trace(sql):
                if sql.startswith("SELECT id, ("):
                    monkeypatch.setattr(export_io, "_clock", lambda: float("inf"))
            conn.set_trace_callback(trace)
            yield conn

    with monkeypatch.context() as scoped:
        scoped.setattr(export_io, "get_conn", expire_when_scanning)
        real_clock = export_io._clock
        try:
            response = http.get("/export/lsj")
        finally:
            monkeypatch.setattr(export_io, "_clock", real_clock)
    assert response.status_code == 503
    assert all(stream.closed for stream in files)
    collect(http, 61)


def test_chunked_export_fetch_preserves_order_across_chunks(client, monkeypatch):
    from contextlib import contextmanager

    http, files = client
    total = 265
    # Reverse timestamps in groups of 3 so (ts ASC, id ASC) differs strongly from PK id order.
    for i in range(total):
        collect(http, i, ts=5000 - (i // 3))

    with db.get_conn() as conn:
        expected_ids = [
            row["id"]
            for row in conn.execute("SELECT id FROM items ORDER BY ts ASC, id ASC").fetchall()
        ]
    assert len(expected_ids) == total

    queries = []
    original = export_io.get_conn

    @contextmanager
    def traced_conn():
        with original() as conn:
            conn.set_trace_callback(queries.append)
            yield conn

    monkeypatch.setattr(export_io, "get_conn", traced_conn)
    response = http.get("/export/lsj", params={"view": "raw", "fmt": "json", "limit_rows": 500})
    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["id"] for item in items] == expected_ids
    chunk_selects = [q for q in queries if "WHERE id IN (" in q]
    assert len(chunk_selects) == 2
    assert not any("WHERE id = " in q for q in queries)
    assert all(stream.closed for stream in files)


def test_oversized_row_in_chunk_rejected_without_loading_chunk(client, monkeypatch):
    from contextlib import contextmanager

    http, files = client
    for i in range(5):
        collect(http, i, ts=100 + i)
    with db.get_conn() as conn:
        conn.execute(
            "UPDATE items SET text = ? WHERE id = 3",
            ("x" * (export_io.MAX_ROW_BYTES + 1),),
        )

    queries = []
    original = export_io.get_conn

    @contextmanager
    def traced_conn():
        with original() as conn:
            conn.set_trace_callback(queries.append)
            yield conn

    monkeypatch.setattr(export_io, "get_conn", traced_conn)
    response = http.get("/export/lsj", params={"view": "raw", "fmt": "json"})
    assert response.status_code == 413
    assert not any("WHERE id IN (" in q for q in queries)
    assert not any("WHERE id = " in q for q in queries)
    assert all(stream.closed for stream in files)


def test_export_lsj_training_research_meta_uses_single_read_connection(client, monkeypatch):
    from contextlib import contextmanager

    http, files = client
    total = 265
    for i in range(total):
        collect(http, i, ts=1000 + i, text=f"Distinct research body {i}")

    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO page_visits (item_id, visited_at, active_dwell_ms, max_scroll_pct, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (1, 2000, 12000, 50, "plugin", 2000),
        )
        conn.execute(
            "INSERT INTO page_visits (item_id, visited_at, active_dwell_ms, max_scroll_pct, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (total, 2001, 45000, 90, "plugin", 2001),
        )

    export_conns = []
    api_conns = []
    attention_conns = []
    real_export_get_conn = export_io.get_conn
    real_api_get_conn = api.get_conn
    real_enrich_attention = api.enrich_items_with_attention

    @contextmanager
    def spy_export_conn():
        with real_export_get_conn() as conn:
            export_conns.append(conn)
            yield conn

    @contextmanager
    def spy_api_conn():
        with real_api_get_conn() as conn:
            api_conns.append(conn)
            yield conn

    def spy_enrich_attention(conn, item_ids):
        attention_conns.append((conn, conn.in_transaction, len(item_ids)))
        return real_enrich_attention(conn, item_ids)

    monkeypatch.setattr(export_io, "get_conn", spy_export_conn)
    monkeypatch.setattr(api, "get_conn", spy_api_conn)
    monkeypatch.setattr(api, "enrich_items_with_attention", spy_enrich_attention)

    response = http.get(
        "/export/lsj/training",
        params={"fmt": "json", "include_research_meta": "true", "limit_rows": 500},
    )
    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == total
    assert len(export_conns) == 1
    assert len(api_conns) == 0
    assert len(attention_conns) == 2
    assert all(conn is export_conns[0] and in_tx for conn, in_tx, _ in attention_conns)
    by_id = {row["item_id"]: row for row in rows}
    assert by_id[1]["active_dwell_ms"] == 12000 and by_id[1]["max_scroll_pct"] == 50
    assert by_id[total]["active_dwell_ms"] == 45000 and by_id[total]["max_scroll_pct"] == 90
    assert by_id[1]["url_hash"] and by_id[total]["content_hash"]
    assert all(stream.closed for stream in files)
