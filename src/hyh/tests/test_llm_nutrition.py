"""Contract, SSRF security, secret masking, and sidecar lifecycle tests for AI Nutritionist."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
import json
from pathlib import Path
import threading

from fastapi.testclient import TestClient
import pytest

from src.hyh import db
from src.hyh.app import app


ADMIN_KEY = "a" * 44
COLLECTOR_KEY = "c" * 44


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "nutrition_test.sqlite3"
    monkeypatch.setenv("IDM_DB_PATH", str(db_file))
    monkeypatch.setenv("IDM_ADMIN_TOKEN", ADMIN_KEY)
    monkeypatch.setenv("IDM_COLLECTOR_TOKEN", COLLECTOR_KEY)
    monkeypatch.setattr(db, "DB_PATH", db_file)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        yield client, db_file


@pytest.fixture()
def local_ollama_stub():
    state = {"chat_calls": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path == "/api/tags":
                payload = {"models": [{"name": "qwen2.5:3b"}, {"name": "gemma2:2b"}]}
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            if self.path == "/api/chat":
                state["chat_calls"] += 1
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                inner_json = {
                    "diet_quality": "whole_food",
                    "sodium_level": 12,
                    "category": "Entertainment",
                    "refined_tags": ["#电影声学", "沙丘2", "IMAX摄影", "电影声学"],
                    "one_line_essence": "拆解了低频声场与沙漠构图如何共同建立叙事沉浸感，论据扎实。",
                    "digestion_tip": "适合搭配影片原声细读，不必匆忙略过。",
                }
                reply = {
                    "message": {
                        "role": "assistant",
                        "content": f"<think>先评估营养密度与情绪盐分</think>\n```json\n{json.dumps(inner_json, ensure_ascii=False)}\n```",
                    }
                }
                body = json.dumps(reply, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", state
    finally:
        server.shutdown()
        server.server_close()


def test_collector_cannot_access_nutrition_endpoints_and_default_is_disabled(isolated_client):
    client, _ = isolated_client
    admin_headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    collector_headers = {"Authorization": f"Bearer {COLLECTOR_KEY}"}

    for method, path in [
        ("GET", "/nutrition/config"),
        ("POST", "/nutrition/config"),
        ("POST", "/nutrition/analyze/1"),
        ("POST", "/nutrition/analyze_batch"),
    ]:
        res = client.request(method, path, headers=collector_headers, json={})
        assert res.status_code == 403

    cfg = client.get("/nutrition/config", headers=admin_headers).json()
    assert cfg["provider"] == "disabled"
    assert cfg["enabled"] is False
    assert cfg["has_api_key"] is False
    assert cfg["experimental"] is True


def test_ssrf_tls_and_secret_masking_boundaries(isolated_client):
    client, _ = isolated_client
    headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    confirm_headers = {**headers, "X-IDM-Confirm": "update-llm-config"}

    # Missing confirmation header is rejected
    assert client.post("/nutrition/config", headers=headers, json={"provider": "ollama"}).status_code == 400

    # Ollama rejects non-loopback hosts
    for bad_ollama in ["https://api.deepseek.com", "http://192.168.1.20:11434", "http://10.0.0.2:11434"]:
        res = client.post(
            "/nutrition/config",
            headers=confirm_headers,
            json={"provider": "ollama", "base_url": bad_ollama},
        )
        assert res.status_code == 400

    # OpenAI-compatible rejects remote without explicit allow_remote_api, plain HTTP, and private/metadata IPs
    assert client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={"provider": "openai_compatible", "base_url": "https://api.deepseek.com/v1", "allow_remote_api": False},
    ).status_code == 400
    assert client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={"provider": "openai_compatible", "base_url": "http://api.deepseek.com/v1", "allow_remote_api": True},
    ).status_code == 400
    for ssrf_ip in ["https://169.254.169.254/v1", "https://192.168.1.1/v1", "https://10.0.0.8/v1"]:
        assert client.post(
            "/nutrition/config",
            headers=confirm_headers,
            json={"provider": "openai_compatible", "base_url": ssrf_ip, "allow_remote_api": True},
        ).status_code == 400

    # Valid remote HTTPS BYOK stores key safely and never echoes raw secret back
    secret_key = "sk-synthetic_secret_token_for_unit_test_9876"
    saved = client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={
            "provider": "openai_compatible",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "allow_remote_api": True,
            "api_key": secret_key,
        },
    )
    assert saved.status_code == 200
    raw_body = saved.text
    assert secret_key not in raw_body
    body = saved.json()
    assert body["has_api_key"] is True
    assert body["api_key_masked"] == "sk-••••9876"

    # Updating model without resending api_key preserves stored secret
    updated = client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={
            "provider": "openai_compatible",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-reasoner",
            "allow_remote_api": True,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["has_api_key"] is True
    assert updated.json()["model"] == "deepseek-reasoner"


def test_end_to_end_local_ollama_enrichment_cache_and_deletion_hygiene(isolated_client, local_ollama_stub):
    client, db_file = isolated_client
    ollama_url, state = local_ollama_stub
    headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    confirm_headers = {**headers, "X-IDM-Confirm": "update-llm-config"}

    # Seed two synthetic items + dwell visit on item 2
    for idx, url in enumerate(["https://example.test/skim", "https://douban.example.test/review/dune2"], start=1):
        res = client.post(
            "/collect",
            headers=headers,
            json={
                "url": url,
                "title": f"Synthetic Title {idx}",
                "text": "Synthetic article content for nutrition test. " * 8,
                "ts": 1790208000000 + idx * 1000,
                "source": "plugin",
            },
        )
        assert res.status_code == 200

    assert client.post(
        "/collect/visit",
        headers=headers,
        json={
            "url": "https://douban.example.test/review/dune2",
            "visited_at": 1790208002000,
            "active_dwell_ms": 180000,
            "max_scroll_pct": 88,
        },
    ).status_code == 200

    # Configure local Ollama & probe models
    cfg_res = client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={"provider": "ollama", "base_url": ollama_url, "model": "qwen2.5:3b"},
    )
    assert cfg_res.status_code == 200
    assert cfg_res.json()["ollama_detected"] is True
    assert "qwen2.5:3b" in cfg_res.json()["ollama_models"]

    # Analyze item 2 -> parses <think> + code fence, deduplicates tags, caches result
    r1 = client.post("/nutrition/analyze/2", headers=headers)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["cached"] is False
    assert d1["nutrition"]["diet_quality"] == "whole_food"
    assert d1["nutrition"]["sodium_level"] == 12
    assert d1["nutrition"]["refined_tags"] == ["电影声学", "沙丘2", "IMAX摄影"]
    assert state["chat_calls"] == 1

    # Second call hits content_hash cache without invoking LLM again
    r2 = client.post("/nutrition/analyze/2", headers=headers)
    assert r2.status_code == 200
    assert r2.json()["cached"] is True
    assert state["chat_calls"] == 1

    # GET /items without include_nutrition omits 'nutrition'; with include_nutrition=true attaches it
    plain_items = client.get("/items", headers=headers).json()["items"]
    assert "nutrition" not in plain_items[0]
    rich_items = client.get("/items?include_nutrition=true", headers=headers).json()["items"]
    by_id = {it["id"]: it for it in rich_items}
    assert by_id[2]["nutrition"]["diet_quality"] == "whole_food"
    assert by_id[1]["nutrition"] is None

    # Batch analyze processes remaining unanalyzed item 1 while reusing cache for item 2
    batch = client.post("/nutrition/analyze_batch", headers=headers, json={"limit": 5, "scope": "priority"})
    assert batch.status_code == 200
    assert batch.json()["analyzed"] == 1
    assert batch.json()["analyzed_total"] == 2
    assert state["chat_calls"] == 2

    # Deleting item 2 evicts its nutrition card; deleting all removes nutrition sidecar cleanly
    assert client.delete("/items/2", headers={**headers, "X-IDM-Confirm": "delete-record"}).status_code == 200
    assert client.get("/nutrition/config", headers=headers).json()["analyzed_count"] == 1
    assert client.delete("/data", headers={**headers, "X-IDM-Confirm": "delete-all"}).status_code == 200
    assert client.get("/nutrition/config", headers=headers).json()["analyzed_count"] == 0
    assert not Path(str(db_file) + ".nutrition.sqlite3").exists()


def test_nutrition_analysis_closes_main_conn_before_llm_io_and_skips_deleted_item(isolated_client, monkeypatch):
    import sqlite3
    from src.hyh import app as api, llm_nutrition

    client, db_file = isolated_client
    headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    confirm_headers = {**headers, "X-IDM-Confirm": "update-llm-config"}
    assert client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={"provider": "ollama", "base_url": "http://127.0.0.1:11434", "model": "qwen2.5:3b"},
    ).status_code == 200
    assert client.post(
        "/collect",
        headers=headers,
        json={
            "url": "https://example.test/delete-in-flight",
            "title": "Transient Article",
            "text": "Content analyzed while deleted in flight.",
            "ts": 1790208005000,
            "source": "plugin",
        },
    ).status_code == 200

    def fake_transport(_cfg, _prompt):
        # Delete the row during LLM I/O using a separate writer connection; must not block or persist orphan card.
        with sqlite3.connect(db_file, timeout=0.5) as conn:
            conn.execute("DELETE FROM items WHERE id = 1")
            conn.commit()
        return json.dumps({
            "diet_quality": "whole_food",
            "sodium_level": 10,
            "category": "Learning",
            "refined_tags": ["测试标签", "并发"],
            "one_line_essence": "验证外部推理期间不持有主数据库连接。",
            "digestion_tip": "删除后不应写入孤儿营养标签。",
        }, ensure_ascii=False)

    monkeypatch.setattr(llm_nutrition, "_ACTIVE_TRANSPORT", fake_transport)
    res = client.post("/nutrition/analyze/1", headers=headers)
    assert res.status_code == 404
    assert client.get("/nutrition/config", headers=headers).json()["analyzed_count"] == 0


def test_http_nutrition_remote_privacy_gates_and_skipped_privacy(isolated_client, monkeypatch):
    from src.hyh import llm_nutrition

    client, _ = isolated_client
    headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    confirm_headers = {**headers, "X-IDM-Confirm": "update-llm-config"}

    assert client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={
            "provider": "openai_compatible",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "allow_remote_api": True,
            "api_key": "sk-synthetic_remote_privacy_test_0001",
        },
    ).status_code == 200

    urls = [
        ("http://192.168.1.10/intranet", "Router Admin"),
        ("https://example.com/login?next=/dashboard", "Sign in"),
        ("https://example.com/article/deep-dive", "Deep Dive Essay"),
    ]
    for idx, (url, title) in enumerate(urls, start=1):
        assert client.post(
            "/collect",
            headers=headers,
            json={"url": url, "title": title, "text": "Synthetic text body " * 5, "ts": 1790208010000 + idx, "source": "plugin"},
        ).status_code == 200

    called_prompts = []

    def fake_transport(_cfg, prompt):
        called_prompts.append(prompt)
        return json.dumps({
            "diet_quality": "whole_food",
            "sodium_level": 15,
            "category": "Learning",
            "refined_tags": ["深度阅读", "隐私门控"],
            "one_line_essence": "仅公网非登录文章进入远端分析。",
            "digestion_tip": "适合慢慢消化。",
        }, ensure_ascii=False)

    monkeypatch.setattr(llm_nutrition, "_ACTIVE_TRANSPORT", fake_transport)

    # Single-item route rejects private and login URLs without calling LLM
    assert client.post("/nutrition/analyze/1", headers=headers).status_code == 400
    assert client.post("/nutrition/analyze/2", headers=headers).status_code == 400
    assert called_prompts == []

    # Batch route skips private/login URLs, reports skipped_privacy, analyzes only public item
    batch = client.post("/nutrition/analyze_batch", headers=headers, json={"limit": 10, "scope": "recent"})
    assert batch.status_code == 200
    data = batch.json()
    assert data["analyzed"] == 1
    assert data["skipped_privacy"] == 2
    assert data["failed"] == 0
    assert len(called_prompts) == 1
    assert "Deep Dive Essay" in called_prompts[0]


def test_http_nutrition_busts_cache_on_model_change(isolated_client, monkeypatch):
    from src.hyh import llm_nutrition

    client, _ = isolated_client
    headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    confirm_headers = {**headers, "X-IDM-Confirm": "update-llm-config"}

    assert client.post(
        "/collect",
        headers=headers,
        json={"url": "https://example.test/model-cache", "title": "Model Cache", "text": "Body text", "ts": 1790208020000, "source": "plugin"},
    ).status_code == 200

    models_seen = []

    def fake_transport(cfg, _prompt):
        models_seen.append(cfg["model"])
        return json.dumps({
            "diet_quality": "light_snack",
            "sodium_level": 25,
            "category": "Learning",
            "refined_tags": ["缓存", "模型切换"],
            "one_line_essence": f"模型 {cfg['model']} 的测试营养标签。",
            "digestion_tip": "切换模型后应重新生成。",
        }, ensure_ascii=False)

    monkeypatch.setattr(llm_nutrition, "_ACTIVE_TRANSPORT", fake_transport)

    assert client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={"provider": "ollama", "base_url": "http://127.0.0.1:11434", "model": "qwen2.5:3b"},
    ).status_code == 200

    first = client.post("/nutrition/analyze/1", headers=headers).json()
    assert first["cached"] is False
    assert first["nutrition"]["model"] == "qwen2.5:3b"
    assert client.post("/nutrition/analyze/1", headers=headers).json()["cached"] is True
    assert models_seen == ["qwen2.5:3b"]

    assert client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={"provider": "ollama", "base_url": "http://127.0.0.1:11434", "model": "gemma2:2b"},
    ).status_code == 200

    after_model_change = client.post("/nutrition/analyze/1", headers=headers).json()
    assert after_model_change["cached"] is False
    assert after_model_change["nutrition"]["model"] == "gemma2:2b"
    assert models_seen == ["qwen2.5:3b", "gemma2:2b"]

    batch_same = client.post("/nutrition/analyze_batch", headers=headers, json={"limit": 5, "scope": "recent"}).json()
    assert batch_same["analyzed"] == 0
    assert batch_same["cached"] == 1
    assert models_seen == ["qwen2.5:3b", "gemma2:2b"]

    assert client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={"provider": "ollama", "base_url": "http://127.0.0.1:11434", "model": "llama3.2:3b"},
    ).status_code == 200
    batch_new_model = client.post("/nutrition/analyze_batch", headers=headers, json={"limit": 5, "scope": "recent"}).json()
    assert batch_new_model["analyzed"] == 1
    assert batch_new_model["cached"] == 0
    assert models_seen == ["qwen2.5:3b", "gemma2:2b", "llama3.2:3b"]


def test_http_nutrition_batch_sanitizes_last_error_and_propagates_409(isolated_client, monkeypatch):
    import sqlite3
    from src.hyh import llm_nutrition

    client, db_file = isolated_client
    headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    confirm_headers = {**headers, "X-IDM-Confirm": "update-llm-config"}
    secret_marker = "SYNTHETIC_INTERNAL_PROVIDER_SECRET_XYZ"

    assert client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={"provider": "ollama", "base_url": "http://127.0.0.1:11434", "model": "qwen2.5:3b"},
    ).status_code == 200
    assert client.post(
        "/collect",
        headers=headers,
        json={"url": "https://example.test/error-item", "title": "Error Item", "text": "Body", "ts": 1790208030000, "source": "plugin"},
    ).status_code == 200

    def failing_inference(_cfg, _prompt):
        raise llm_nutrition.NutritionInferenceError(f"leaked {secret_marker}")

    monkeypatch.setattr(llm_nutrition, "_ACTIVE_TRANSPORT", failing_inference)
    failed_batch = client.post("/nutrition/analyze_batch", headers=headers, json={"limit": 5, "scope": "recent"})
    assert failed_batch.status_code == 200
    body = failed_batch.json()
    assert body["failed"] == 1
    assert body["last_error"] is not None
    assert secret_marker not in body["last_error"]

    def mutating_transport(_cfg, _prompt):
        with sqlite3.connect(db_file, timeout=1.0) as conn:
            conn.execute("UPDATE items SET content_hash = 'changed-hash-during-llm' WHERE id = 1")
            conn.commit()
        return json.dumps({
            "diet_quality": "whole_food",
            "sodium_level": 10,
            "category": "Learning",
            "refined_tags": ["并发", "冲突"],
            "one_line_essence": "模拟推理期间记录变化触发409冲突。",
            "digestion_tip": "请重试分析。",
        }, ensure_ascii=False)

    monkeypatch.setattr(llm_nutrition, "_ACTIVE_TRANSPORT", mutating_transport)
    conflict_batch = client.post("/nutrition/analyze_batch", headers=headers, json={"limit": 5, "scope": "recent"})
    assert conflict_batch.status_code == 409


def test_http_nutrition_does_not_block_health_or_items_while_in_flight(isolated_client, monkeypatch):
    from src.hyh import llm_nutrition

    client, _ = isolated_client
    headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    confirm_headers = {**headers, "X-IDM-Confirm": "update-llm-config"}

    assert client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={"provider": "ollama", "base_url": "http://127.0.0.1:11434", "model": "qwen2.5:3b"},
    ).status_code == 200
    assert client.post(
        "/collect",
        headers=headers,
        json={"url": "https://example.test/slow-llm", "title": "Slow LLM", "text": "Body", "ts": 1790208040000, "source": "plugin"},
    ).status_code == 200

    entered = threading.Event()
    release = threading.Event()

    def slow_transport(_cfg, _prompt):
        entered.set()
        assert release.wait(timeout=5.0), "LLM transport release timed out"
        return json.dumps({
            "diet_quality": "whole_food",
            "sodium_level": 8,
            "category": "Learning",
            "refined_tags": ["异步", "解耦"],
            "one_line_essence": "验证慢速LLM调用不会阻塞健康检查与读取接口。",
            "digestion_tip": "主数据库读写保持畅通。",
        }, ensure_ascii=False)

    monkeypatch.setattr(llm_nutrition, "_ACTIVE_TRANSPORT", slow_transport)

    for path, payload in [
        ("/nutrition/analyze/1", None),
        ("/nutrition/analyze_batch", {"limit": 1, "scope": "recent", "force": True}),
    ]:
        entered.clear()
        release.clear()
        outcome = {}

        def run_nutrition():
            if payload is None:
                outcome["res"] = client.post(path, headers=headers)
            else:
                outcome["res"] = client.post(path, headers=headers, json=payload)

        worker = threading.Thread(target=run_nutrition)
        worker.start()
        try:
            assert entered.wait(timeout=5.0), f"{path} did not enter LLM transport"
            health_res = client.get("/health")
            items_res = client.get("/items", headers=headers)
            assert health_res.status_code == 200
            assert items_res.status_code == 200
            assert items_res.json()["total"] == 1
        finally:
            release.set()
            worker.join(timeout=5.0)
        assert not worker.is_alive()
        assert outcome["res"].status_code == 200


def test_security_and_io_boundary_hardening(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from pydantic import ValidationError
    from src.hyh import app as api, db, llm_nutrition
    from src.hyh.export_io import _neutralize_csv_cell
    from src.hyh.ingestion_parsers import _coerce_int, _parse_meta, _parse_tags
    from src.hyh.models import IngestItem, NutritionConfigPayload
    from src.hyh.training_export import _is_internal_url
    from src.hyh.utils import normalize_url, sanitize_ingest_url

    # LLM endpoint strict rejections: empty userinfo, empty ?/#, port 0, non-ASCII/fullwidth hosts
    for bad_url in [
        "https://@api.deepseek.com/v1",
        "https://:@api.deepseek.com/v1",
        "https://api.deepseek.com/v1?",
        "https://api.deepseek.com/v1#",
        "https://api.deepseek.com:0/v1",
        "https://ａｐｉ.deepseek.com/v1",
    ]:
        with pytest.raises(llm_nutrition.NutritionConfigError):
            llm_nutrition.validate_llm_endpoint("openai_compatible", bad_url, allow_remote_api=True)
    for bad_ollama in [
        "http://１２７.０.０.１:11434",
        "http://ｌｏｃａｌｈｏｓｔ:11434",
        "http://127.0.0.1:0",
        "http://127.0.0.1:11434?",
        "http://127.0.0.1:11434#",
        "http://@127.0.0.1:11434",
    ]:
        with pytest.raises(llm_nutrition.NutritionConfigError):
            llm_nutrition.validate_llm_endpoint("ollama", bad_ollama, allow_remote_api=False)

    # _is_internal_url rejects @, port 0, and fullwidth loopback/private hosts; keeps public IDN
    for internal in [
        "https://@example.com/a",
        "https://user:pass@example.com/a",
        "https://example.com:0/a",
        "http://１２７.０.０.１/a",
        "http://ｌｏｃａｌｈｏｓｔ/a",
        "http://127。0。0。1/a",
    ]:
        assert _is_internal_url(internal) is True
    assert _is_internal_url("https://例え.jp/article?id=1#top") is False

    # _default_llm_transport rejects NaN/Infinity JSON
    class NaNHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            body = b'{"message":{"content":"ok"},"extra":NaN}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    nan_server = HTTPServer(("127.0.0.1", 0), NaNHandler)
    nan_thread = threading.Thread(target=nan_server.serve_forever, daemon=True)
    nan_thread.start()
    try:
        with pytest.raises(llm_nutrition.NutritionInferenceError):
            llm_nutrition._default_llm_transport(
                {
                    "provider": "ollama",
                    "base_url": f"http://127.0.0.1:{nan_server.server_address[1]}",
                    "model": "qwen2.5:3b",
                    "allow_remote_api": False,
                    "api_key": "",
                },
                "{}",
            )
    finally:
        nan_server.shutdown()
        nan_server.server_close()

    # CSV formula neutralization covers \v, \f, \xa0, \ufeff
    for trig in ("\v=1", "\f=1", "\xa0=1", "\ufeff=1", "\nplain", "\t+1"):
        assert _neutralize_csv_cell(trig) == "'" + trig

    # Recursive meta bad-char checks & NutritionConfigPayload bad-char checks
    for bad in ("\x00", "\ud800"):
        with pytest.raises(ValidationError):
            IngestItem(url="https://example.invalid/k", title="t", ts=1, source="import", meta={bad: "ok"})
        with pytest.raises(ValidationError):
            IngestItem(url="https://example.invalid/v", title="t", ts=1, source="import", meta={"nested": [bad]})
        with pytest.raises(ValidationError):
            NutritionConfigPayload(provider="ollama", base_url=f"http://127.0.0.1:11434/{bad}")
        with pytest.raises(ValidationError):
            NutritionConfigPayload(provider="ollama", model=f"m{bad}")
        with pytest.raises(ValidationError):
            NutritionConfigPayload(provider="openai_compatible", api_key=f"sk-{bad}")

    # _coerce_int rejects bool and non-ASCII digits; _parse_tags / _parse_meta reject NaN/Infinity
    for bad_int in (True, False, "١٢٣", "²", "-1"):
        with pytest.raises(ValueError):
            _coerce_int(bad_int, "ts")
    assert _coerce_int("1790208000000", "ts") == 1790208000000
    with pytest.raises(ValueError):
        _parse_tags("[NaN]")
    with pytest.raises(ValueError):
        _parse_meta('{"x": Infinity}')

    # utils URL helpers reject port 0, invalid ports, and backslashes in netloc
    for bad_url in [
        "https://example.com:0/path",
        "https://example.com:99999/path",
        "https://example.com\\@evil.com/path",
    ]:
        with pytest.raises(ValueError):
            sanitize_ingest_url(bad_url)
        with pytest.raises(ValueError):
            normalize_url(bad_url)

    # Restore rejects NaN JSON payloads; HEAD /assets/{asset_name} is routed (not 405)
    monkeypatch.setenv("IDM_SERVE_FRONTEND", "1")
    monkeypatch.setenv("IDM_FRONTEND_DIST", str(tmp_path))
    monkeypatch.setenv("IDM_ADMIN_TOKEN", ADMIN_KEY)
    monkeypatch.setenv("IDM_COLLECTOR_TOKEN", COLLECTOR_KEY)
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    (assets_dir / "app.js").write_text("console.log('ok');", encoding="utf-8")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "boundary.sqlite3")
    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        assert client.head("/assets/app.js").status_code == 200
        res = client.post(
            "/data/restore",
            content='{"format":"idm-page-records","version":1,"exported_at":NaN,"items":[],"sha256":"' + "0" * 64 + '"}',
            headers={
                "Authorization": f"Bearer {ADMIN_KEY}",
                "Content-Type": "application/json",
                "X-IDM-Confirm": "replace-records",
            },
        )
        assert res.status_code == 422


def test_r3_3_nutrition_sidecar_key_normalization_single_acl_and_static_csp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from src.hyh import llm_nutrition, static_ui

    # 1. _NUTRITION_CONNS normalizes keys with resolve() & calls protect_private_files once post-WAL
    protect_calls = []

    def spy_protect(paths):
        protect_calls.append([Path(p).name for p in paths])

    monkeypatch.setattr(llm_nutrition, "protect_private_files", spy_protect)
    monkeypatch.setattr(
        llm_nutrition,
        "protect_credential_file",
        lambda _p: pytest.fail("pre-connect protect_credential_file should not be called for SQLite sidecar"),
    )
    db_file = tmp_path / "sub" / ".." / "norm.sqlite3"
    resolved_db = db_file.resolve()
    try:
        conn1 = llm_nutrition._get_nutrition_conn(db_file, create_if_missing=True)
        conn2 = llm_nutrition._get_nutrition_conn(resolved_db, create_if_missing=True)
        assert conn1 is conn2
        assert len(protect_calls) == 1
        assert "norm.sqlite3.nutrition.sqlite3" in protect_calls[0]
        assert len(llm_nutrition._NUTRITION_CONNS) == 1
        llm_nutrition.close_nutrition_sidecar(resolved_db)
        assert len(llm_nutrition._NUTRITION_CONNS) == 0
    finally:
        llm_nutrition.remove_nutrition_sidecar(resolved_db)

    # 2. static_ui serves conservative same-origin CSP on index.html
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><html><head><title>IDM</title></head><body></body></html>", encoding="utf-8")
    monkeypatch.setenv("IDM_SERVE_FRONTEND", "1")
    monkeypatch.setenv("IDM_FRONTEND_DIST", str(dist))
    resp = static_ui.serve_ui_asset("/")
    assert resp is not None
    csp = resp.headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "connect-src 'self'" in csp


def test_nutrition_sidecar_database_id_mismatch_upgrade_midflight_conflict_and_unlink_warning(
    isolated_client, monkeypatch: pytest.MonkeyPatch, caplog
):
    from contextlib import closing
    import sqlite3
    from src.hyh import llm_nutrition

    client, db_file = isolated_client
    headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    confirm_headers = {**headers, "X-IDM-Confirm": "update-llm-config"}
    assert client.post(
        "/collect",
        headers=headers,
        json={"url": "https://example.test/nut-dbid", "title": "Nutrition Sidecar", "text": "Body text", "ts": 1790208050000, "source": "plugin"},
    ).status_code == 200
    with db.get_conn() as conn:
        orig_db_id = conn.execute("SELECT database_id FROM items_revision WHERE singleton = 1").fetchone()[0]

    # 1. Legacy sidecar without sidecar_meta preserves existing row and stamps current database_id
    sidecar = llm_nutrition.nutrition_sidecar_path(db_file)
    with closing(sqlite3.connect(sidecar)) as sconn:
        sconn.executescript(
            """
            CREATE TABLE item_nutrition (
                item_id INTEGER PRIMARY KEY,
                content_hash TEXT NOT NULL,
                diet_quality TEXT NOT NULL,
                sodium_level INTEGER NOT NULL,
                category TEXT NOT NULL,
                refined_tags TEXT NOT NULL,
                one_line_essence TEXT NOT NULL,
                digestion_tip TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                analyzed_at INTEGER NOT NULL
            );
            """
        )
        sconn.execute(
            "INSERT INTO item_nutrition VALUES (1, 'h1', 'whole_food', 10, 'Learning', '[]', 'legacy essence', 'tip', 'ollama', 'qwen2.5:3b', 1790208050000)"
        )
        sconn.commit()

    upgraded = llm_nutrition.enrich_items_with_nutrition(db_file, [1])
    assert 1 in upgraded and upgraded[1]["one_line_essence"] == "legacy essence"
    with closing(sqlite3.connect(sidecar)) as sconn:
        assert sconn.execute("SELECT value FROM sidecar_meta WHERE key = 'database_id'").fetchone()[0] == orig_db_id

    # 2. Simulate crash between apply_restore(mode='replace') DB commit and sidecar unlink() (cached handle)
    with db.get_conn() as conn:
        conn.execute("UPDATE items_revision SET database_id = ?, revision = revision + 1 WHERE singleton = 1", ("1" * 32,))
    with caplog.at_level("WARNING", logger=llm_nutrition.__name__):
        assert llm_nutrition.enrich_items_with_nutrition(db_file, [1]) == {}
    assert llm_nutrition.count_analyzed_nutrition(db_file) == 0
    assert any("database_id mismatch" in rec.message for rec in caplog.records)

    # 3. Mid-flight database_id rotation during outbound LLM call returns 409 without persisting stale card
    assert client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={"provider": "ollama", "base_url": "http://127.0.0.1:11434", "model": "qwen2.5:3b"},
    ).status_code == 200

    def rotating_transport(_cfg, _prompt):
        with closing(sqlite3.connect(db_file, timeout=1.0)) as conn:
            conn.execute("UPDATE items_revision SET database_id = ?, revision = revision + 1 WHERE singleton = 1", ("2" * 32,))
            conn.commit()
        return json.dumps({
            "diet_quality": "whole_food",
            "sodium_level": 8,
            "category": "Learning",
            "refined_tags": ["一致性"],
            "one_line_essence": "模拟恢复切换库ID时应拒绝写入旧分析结果。",
            "digestion_tip": "请重试。",
        }, ensure_ascii=False)

    monkeypatch.setattr(llm_nutrition, "_ACTIVE_TRANSPORT", rotating_transport)
    assert client.post("/nutrition/analyze/1", headers=headers).status_code == 409
    assert llm_nutrition.count_analyzed_nutrition(db_file) == 0

    # 4. Cold-open mismatch reset after closing cached sidecar handle
    with closing(sqlite3.connect(sidecar)) as sconn:
        sconn.execute(
            "INSERT INTO item_nutrition VALUES (1, 'h2', 'light_snack', 20, 'Tools', '[]', 'stale card', 'tip', 'ollama', 'qwen2.5:3b', 1790208051000)"
        )
        sconn.commit()
    llm_nutrition.close_nutrition_sidecar(db_file)
    with db.get_conn() as conn:
        conn.execute("UPDATE items_revision SET database_id = ?, revision = revision + 1 WHERE singleton = 1", ("3" * 32,))
    assert llm_nutrition.count_analyzed_nutrition(db_file) == 0

    # 5. remove_nutrition_sidecar logs warning on unlink OSError
    def fail_unlink(self, missing_ok=False):
        raise OSError("synthetic locked nutrition sidecar")

    caplog.clear()
    monkeypatch.setattr(Path, "unlink", fail_unlink)
    with caplog.at_level("WARNING", logger=llm_nutrition.__name__):
        llm_nutrition.remove_nutrition_sidecar(db_file)
    assert any("Failed to unlink nutrition sidecar file" in rec.message for rec in caplog.records)


def test_ssrf_dns_resolution_blocks_non_global_ips_and_pins_public_ip(monkeypatch: pytest.MonkeyPatch):
    import socket
    import ssl
    from src.hyh import llm_nutrition

    socket_calls = []

    def fail_socket(*_args, **_kwargs):
        socket_calls.append("socket")
        raise AssertionError("socket.socket must not be called for blocked DNS resolution")

    monkeypatch.setattr(socket, "socket", fail_socket)

    bad_ips = [
        "127.0.0.1",
        "::1",
        "::ffff:127.0.0.1",
        "10.0.0.8",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "240.0.0.1",
    ]
    cfg = {
        "provider": "openai_compatible",
        "base_url": "https://127.0.0.1.nip.io/v1",
        "model": "gpt-test",
        "allow_remote_api": True,
        "api_key": "sk-synthetic_dns_test_key_0001",
    }

    for ip in bad_ips:
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        with pytest.raises(llm_nutrition.NutritionConfigError):
            llm_nutrition._default_llm_transport(
                cfg,
                "{}",
                resolver=lambda _h, _p, type=None, _ip=ip, _fam=family: [
                    (_fam, socket.SOCK_STREAM, 6, "", (_ip, 443))
                ],
            )
    # Mixed public + loopback DNS answer must also fail closed before connecting.
    with pytest.raises(llm_nutrition.NutritionConfigError):
        llm_nutrition._default_llm_transport(
            cfg,
            "{}",
            resolver=lambda _h, _p, type=None: [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
            ],
        )
    assert socket_calls == []

    # Public IP pins directly, keeps SNI + Host header, and resolves DNS exactly once.
    events = {"resolve_calls": 0, "connect_addr": None, "sni": None, "sent": b""}
    response_bytes = (
        b"HTTP/1.1 200 OK\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: 55\r\n"
        b"Connection: close\r\n\r\n"
        b'{"choices":[{"message":{"content":"{\\"ok\\":true}"}}]}'
    )

    class FakeSocket:
        def __init__(self, family, socktype):
            assert family == socket.AF_INET
            assert socktype == socket.SOCK_STREAM
            self._buf = bytearray(response_bytes)

        def settimeout(self, _timeout):
            pass

        def connect(self, addr):
            events["connect_addr"] = addr

        def sendall(self, data):
            events["sent"] += data

        def makefile(self, mode="rb", *_args, **_kwargs):
            import io

            return io.BytesIO(bytes(self._buf))

        def close(self):
            pass

    class FakeSSLContext:
        def wrap_socket(self, sock, server_hostname=None):
            events["sni"] = server_hostname
            return sock

    def public_resolver(host, port, type=None):
        events["resolve_calls"] += 1
        assert host == "api.example.com"
        assert port == 443
        assert type == socket.SOCK_STREAM
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    monkeypatch.setattr(socket, "socket", FakeSocket)
    monkeypatch.setattr(ssl, "create_default_context", lambda: FakeSSLContext())

    content = llm_nutrition._default_llm_transport(
        {
            "provider": "openai_compatible",
            "base_url": "https://api.example.com/v1",
            "model": "gpt-test",
            "allow_remote_api": True,
            "api_key": "sk-synthetic_pin_test_0002",
        },
        "{}",
        resolver=public_resolver,
    )
    assert content == '{"ok":true}'
    assert events["resolve_calls"] == 1
    assert events["connect_addr"] == ("93.184.216.34", 443)
    assert events["sni"] == "api.example.com"
    assert b"Host: api.example.com\r\n" in events["sent"]

    # Transport OSError suppresses exception chaining (from None).
    def broken_resolver(_h, _p, type=None):
        raise socket.gaierror("synthetic secret-host failure")

    with pytest.raises(llm_nutrition.NutritionInferenceError) as exc_info:
        llm_nutrition._default_llm_transport(
            {
                "provider": "openai_compatible",
                "base_url": "https://api.example.com/v1",
                "model": "gpt-test",
                "allow_remote_api": True,
                "api_key": "sk-synthetic_chain_test_0003",
            },
            "{}",
            resolver=broken_resolver,
        )
    assert exc_info.value.__cause__ is None
    assert exc_info.value.__suppress_context__ is True


def test_read_with_deadline_and_probe_ollama_trickle_abort():
    import time
    from src.hyh import llm_nutrition

    class TricklingResponse:
        def __init__(self):
            self.reads = 0

        def read(self, _n):
            self.reads += 1
            time.sleep(0.08)
            return b"x"

    class TricklingSock:
        def __init__(self):
            self.timeouts = []

        def settimeout(self, t):
            self.timeouts.append(t)

    sock = TricklingSock()
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        llm_nutrition._read_with_deadline(
            TricklingResponse(),
            1024,
            start + 0.15,
            sock=sock,
            chunk_size=16,
        )
    assert sock.timeouts and all(t <= 0.16 for t in sock.timeouts)
    assert (time.monotonic() - start) < 1.0

    # End-to-end trickling local Ollama HTTP stub aborts under probe_local_ollama deadline.
    stop_event = threading.Event()

    class TrickleHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "500")
            self.end_headers()
            for _ in range(50):
                if stop_event.is_set():
                    return
                try:
                    self.wfile.write(b"{")
                    self.wfile.flush()
                except OSError:
                    return
                stop_event.wait(0.1)

    server = HTTPServer(("127.0.0.1", 0), TrickleHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        t0 = time.monotonic()
        ok, models = llm_nutrition.probe_local_ollama(
            f"http://127.0.0.1:{server.server_address[1]}",
            timeout=0.35,
        )
        elapsed = time.monotonic() - t0
        assert ok is False and models == []
        assert elapsed < 1.2
    finally:
        stop_event.set()
        server.shutdown()
        server.server_close()


def test_evict_item_nutrition_rolls_back_resets_handle_and_checks_wal_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
):
    import sqlite3
    from src.hyh import llm_nutrition

    db_file = tmp_path / "evict_nut.sqlite3"
    conn = llm_nutrition._get_nutrition_conn(db_file, create_if_missing=True)
    assert conn is not None
    sidecar_key = llm_nutrition._normalize_db_key(llm_nutrition.nutrition_sidecar_path(db_file))

    events = {"rolled_back": False, "closed": False}

    class FailingConn:
        def execute(self, sql, *args, **kwargs):
            if sql.startswith("DELETE"):
                raise sqlite3.OperationalError("synthetic secret-url error")
            return conn.execute(sql, *args, **kwargs)

        def commit(self):
            return conn.commit()

        def rollback(self):
            events["rolled_back"] = True

        def close(self):
            events["closed"] = True

    class BusyCheckpointConn:
        def execute(self, sql, *args, **kwargs):
            if "wal_checkpoint" in sql:
                return type("_Cur", (), {"fetchone": lambda _s: (1, 10, 0)})()
            return conn.execute(sql, *args, **kwargs)

        def commit(self):
            return conn.commit()

        def rollback(self):
            return conn.rollback()

        def close(self):
            return conn.close()

    try:
        monkeypatch.setattr(llm_nutrition, "_NUTRITION_CONNS", {sidecar_key: FailingConn()})
        monkeypatch.setattr(llm_nutrition, "_get_nutrition_conn", lambda *_a, **_k: llm_nutrition._NUTRITION_CONNS.get(sidecar_key))
        with caplog.at_level("WARNING", logger=llm_nutrition.__name__):
            llm_nutrition.evict_item_nutrition(db_file, item_id=1)
        assert events["rolled_back"] is True
        assert events["closed"] is True
        assert sidecar_key not in llm_nutrition._NUTRITION_CONNS
        assert any("Failed to evict nutrition record" in rec.message for rec in caplog.records)
        assert all("secret-url" not in rec.message for rec in caplog.records)

        caplog.clear()
        monkeypatch.setattr(llm_nutrition, "_NUTRITION_CONNS", {sidecar_key: BusyCheckpointConn()})
        with caplog.at_level("WARNING", logger=llm_nutrition.__name__):
            llm_nutrition.evict_item_nutrition(db_file, item_id=1)
        assert any("WAL checkpoint remained busy" in rec.message for rec in caplog.records)
    finally:
        conn.close()
        llm_nutrition._NUTRITION_CONNS.clear()
        llm_nutrition.remove_nutrition_sidecar(db_file)


@pytest.mark.parametrize("bad_flag", ["false", "true", "1", 1, 0, None, [], {}])
def test_load_raw_llm_config_requires_strict_bool_true_for_allow_remote_api(
    tmp_path: Path, bad_flag
):
    from src.hyh import llm_nutrition

    db_file = tmp_path / "strict_allow_remote.sqlite3"
    cfg_path = llm_nutrition.llm_config_path(db_file)
    cfg_path.write_text(
        json.dumps(
            {
                "version": 1,
                "provider": "openai_compatible",
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "allow_remote_api": bad_flag,
                "api_key": "sk-synthetic_test_key_0001",
                "updated_at": 1,
            }
        ),
        encoding="utf-8",
    )
    loaded = llm_nutrition.load_raw_llm_config(db_file)
    assert loaded["allow_remote_api"] is False
    assert loaded["provider"] == "disabled"
    assert loaded["api_key"] == ""

    cfg_path.write_text(
        json.dumps(
            {
                "version": 1,
                "provider": "openai_compatible",
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "allow_remote_api": True,
                "api_key": "sk-synthetic_test_key_0001",
                "updated_at": 2,
            }
        ),
        encoding="utf-8",
    )
    loaded_ok = llm_nutrition.load_raw_llm_config(db_file)
    assert loaded_ok["allow_remote_api"] is True
    assert loaded_ok["provider"] == "openai_compatible"


def test_nutrition_config_ollama_probe_endpoint_and_embedding_model_filtering(isolated_client):
    from src.hyh import llm_nutrition

    client, _ = isolated_client
    admin_headers = {"Authorization": f"Bearer {ADMIN_KEY}"}

    # Pure helper priority & embedding model exclusion checks
    assert llm_nutrition.is_ollama_embedding_model("nomic-embed-text:latest") is True
    assert llm_nutrition.is_ollama_embedding_model("bge-m3:latest") is True
    assert llm_nutrition.is_ollama_embedding_model("mxbai-embed-large:latest") is True
    assert llm_nutrition.is_ollama_embedding_model("snowflake-arctic-embed:335m") is True
    assert llm_nutrition.is_ollama_embedding_model("all-minilm:l6-v2") is True
    assert llm_nutrition.is_ollama_embedding_model("qwen2.5:3b") is False
    assert llm_nutrition.is_ollama_embedding_model("qwen3:4b") is False

    assert llm_nutrition.select_recommended_ollama_model(
        ["nomic-embed-text:latest", "bge-m3:latest", "gemma3:4b", "qwen3:4b", "qwen2.5:3b"]
    ) == "qwen2.5:3b"
    assert llm_nutrition.select_recommended_ollama_model(
        ["nomic-embed-text:latest", "bge-m3:latest", "qwen3:4b", "gemma3:4b"]
    ) == "qwen3:4b"
    assert llm_nutrition.select_recommended_ollama_model(
        ["nomic-embed-text:latest", "llama3.2:3b"]
    ) == "llama3.2:3b"
    assert llm_nutrition.select_recommended_ollama_model(
        ["nomic-embed-text:latest", "bge-m3:latest", "mxbai-embed-large", "all-minilm:l6-v2"]
    ) is None

    # Local stub advertising embedding models first + a chat model
    class MixedModelsHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path == "/api/tags":
                payload = {
                    "models": [
                        {"name": "nomic-embed-text:latest"},
                        {"name": "bge-m3:latest"},
                        {"name": "qwen3:4b"},
                        {"name": "gemma3:1b"},
                    ]
                }
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), MixedModelsHandler)
    stub_url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # Without probe_ollama=true, probe fields are None and no network call occurs
        base_cfg = client.get("/nutrition/config", headers=admin_headers)
        assert base_cfg.status_code == 200
        assert base_cfg.json()["provider"] == "disabled"
        assert base_cfg.json()["recommended_ollama_model"] is None
        assert base_cfg.json()["ollama_probe_endpoint"] is None

        # Probe custom loopback endpoint without persisting config (provider remains disabled)
        probed = client.get(
            "/nutrition/config",
            params={"probe_ollama": "true", "ollama_endpoint": stub_url},
            headers=admin_headers,
        )
        assert probed.status_code == 200
        data = probed.json()
        assert data["provider"] == "disabled"
        assert data["enabled"] is False
        assert data["ollama_detected"] is True
        assert data["ollama_probe_endpoint"] == stub_url
        assert data["recommended_ollama_model"] == "qwen3:4b"
        assert data["ollama_models"] == [
            "nomic-embed-text:latest",
            "bge-m3:latest",
            "qwen3:4b",
            "gemma3:1b",
        ]

        # Non-loopback / SSRF ollama_endpoint returns 400 without echoing input or modifying config
        for bad_ep in (
            "http://169.254.169.254:11434",
            "https://evil.example.com:11434",
            "http://user:pass@127.0.0.1:11434",
            "http://127.0.0.1:11434?x=1",
        ):
            bad_res = client.get(
                "/nutrition/config",
                params={"probe_ollama": "true", "ollama_endpoint": bad_ep},
                headers=admin_headers,
            )
            assert bad_res.status_code == 400
            assert bad_ep not in bad_res.text

        # Config was never mutated
        after = client.get("/nutrition/config", headers=admin_headers).json()
        assert after["provider"] == "disabled"
        assert after["base_url"] == llm_nutrition.DEFAULT_OLLAMA_URL
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_ollama_live_test_endpoint_auth_ssrf_secret_isolation_and_fallback(
    isolated_client, monkeypatch: pytest.MonkeyPatch
):
    import socket
    from src.hyh import llm_nutrition

    client, _ = isolated_client
    admin_headers = {"Authorization": f"Bearer {ADMIN_KEY}"}
    collector_headers = {"Authorization": f"Bearer {COLLECTOR_KEY}"}
    confirm_headers = {**admin_headers, "X-IDM-Confirm": "update-llm-config"}

    # 1. Auth & schema/body boundaries
    assert client.post("/nutrition/ollama/test", json={}).status_code == 401
    assert client.post("/nutrition/ollama/test", headers=collector_headers, json={}).status_code == 403
    assert client.post("/nutrition/ollama/test", headers=admin_headers, json={"extra_field": 1}).status_code == 422
    # Body > 2 KiB rejected with 413
    oversize = client.post(
        "/nutrition/ollama/test",
        headers=admin_headers,
        content=json.dumps({"model": "a" * 2200}),
    )
    assert oversize.status_code == 413

    # 2. SSRF & DNS rebinding blocked BEFORE socket creation (HTTP + direct socket guard)
    for bad_url in (
        "http://169.254.169.254:11434",
        "https://api.deepseek.com/v1",
        "http://10.0.0.5:11434",
        "http://0x7f000001:11434",
        "http://user:pass@127.0.0.1:11434",
    ):
        res = client.post("/nutrition/ollama/test", headers=admin_headers, json={"base_url": bad_url})
        assert res.status_code == 400
    for bad_model in ("   ", "bad\nmodel", "bad\rmodel"):
        res = client.post(
            "/nutrition/ollama/test",
            headers=admin_headers,
            json={"base_url": "http://127.0.0.1:11434", "model": bad_model},
        )
        assert res.status_code == 400

    socket_calls = []

    def fail_socket(*args, **kwargs):
        socket_calls.append((args, kwargs))
        raise AssertionError("SSRF guard must block before socket creation")

    with monkeypatch.context() as mp:
        mp.setattr(socket, "socket", fail_socket)
        for bad_url in (
            "http://169.254.169.254:11434",
            "https://api.deepseek.com/v1",
            "http://10.0.0.5:11434",
            "http://0x7f000001:11434",
            "http://user:pass@127.0.0.1:11434",
        ):
            with pytest.raises(llm_nutrition.NutritionConfigError):
                llm_nutrition.test_local_ollama_connection(isolated_client[1], base_url=bad_url)
        with pytest.raises(llm_nutrition.NutritionConfigError):
            llm_nutrition.test_local_ollama_connection(
                isolated_client[1],
                base_url="http://localhost:11434",
                resolver=lambda _h, port, **_k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port))],
            )
        assert socket_calls == []

    # 3. Configure a BYOK secret key first -> verify /nutrition/ollama/test NEVER reads/forwards it or overwrites config
    secret_byok = "sk-synthetic_byok_never_forward_9999"
    assert client.post(
        "/nutrition/config",
        headers=confirm_headers,
        json={
            "provider": "openai_compatible",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "allow_remote_api": True,
            "api_key": secret_byok,
        },
    ).status_code == 200

    # 4. Full happy path + think:false + JSON Schema + older-Ollama HTTP 400 fallback
    seen_chat_bodies = []
    seen_auth_headers = []
    mode_state = {"behavior": "ready"}

    class DynamicOllamaHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path != "/api/tags":
                self.send_response(404)
                self.end_headers()
                return
            if mode_state["behavior"] == "no_models":
                payload = {"models": []}
            else:
                payload = {
                    "models": [
                        {"name": "nomic-embed-text:latest"},
                        {"name": "qwen3:4b"},
                    ]
                }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw_req = self.rfile.read(length)
            seen_auth_headers.append(self.headers.get("Authorization"))
            req_json = json.loads(raw_req.decode("utf-8"))
            seen_chat_bodies.append(req_json)

            beh = mode_state["behavior"]
            if beh == "legacy_400_fallback":
                if "think" in req_json or isinstance(req_json.get("format"), dict):
                    self.send_response(400)
                    self.end_headers()
                    self.wfile.write(b'{"error":"unknown field think"}')
                    return
                resp_body = json.dumps({"message": {"content": '{"ok": true}'}}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp_body)))
                self.end_headers()
                self.wfile.write(resp_body)
                return
            if beh == "redirect":
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
                self.end_headers()
                return
            if beh == "server_500":
                err_body = b"Traceback: C:\\Users\\AliceSecret\\ollama.exe sk-upstream-leak"
                self.send_response(500)
                self.send_header("Content-Length", str(len(err_body)))
                self.end_headers()
                self.wfile.write(err_body)
                return
            if beh == "oversize_chat":
                huge = json.dumps({"message": {"content": '{"ok": true}'}, "pad": "x" * (65 * 1024)}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(huge)))
                self.end_headers()
                self.wfile.write(huge)
                return
            if beh == "bad_output":
                resp_body = json.dumps({"message": {"content": "not valid json"}}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp_body)))
                self.end_headers()
                self.wfile.write(resp_body)
                return

            resp_body = json.dumps({"message": {"content": '{"ok": true}'}}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp_body)))
            self.end_headers()
            self.wfile.write(resp_body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), DynamicOllamaHandler)
    stub_url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # Happy path: auto-selects non-embedding chat model qwen3:4b, passes think:false + JSON Schema
        res_ok = client.post("/nutrition/ollama/test", headers=admin_headers, json={"base_url": stub_url})
        assert res_ok.status_code == 200
        assert secret_byok not in res_ok.text
        data_ok = res_ok.json()
        assert data_ok["ok"] is True
        assert data_ok["status_code"] == "ready"
        assert data_ok["reachable"] is True
        assert data_ok["endpoint"] == stub_url
        assert data_ok["model"] == "qwen3:4b"
        assert data_ok["model_installed"] is True
        assert data_ok["recommended_model"] == "qwen3:4b"
        assert isinstance(data_ok["latency_ms"], int) and data_ok["latency_ms"] >= 0
        assert data_ok["experimental"] is True
        assert seen_auth_headers == [None]
        assert seen_chat_bodies[-1]["think"] is False
        assert isinstance(seen_chat_bodies[-1]["format"], dict)
        assert seen_chat_bodies[-1]["options"]["num_predict"] == 64

        # Saved BYOK config was NOT overwritten or disabled by test endpoint
        saved_cfg = client.get("/nutrition/config", headers=admin_headers).json()
        assert saved_cfg["provider"] == "openai_compatible"
        assert saved_cfg["has_api_key"] is True

        # Older Ollama HTTP 400 fallback retries once without think and with format="json"
        seen_chat_bodies.clear()
        mode_state["behavior"] = "legacy_400_fallback"
        res_fb = client.post(
            "/nutrition/ollama/test",
            headers=admin_headers,
            json={"base_url": stub_url, "model": "qwen3:4b"},
        )
        assert res_fb.status_code == 200
        assert res_fb.json()["ok"] is True
        assert res_fb.json()["status_code"] == "ready"
        assert len(seen_chat_bodies) == 2
        assert seen_chat_bodies[0]["think"] is False and isinstance(seen_chat_bodies[0]["format"], dict)
        assert "think" not in seen_chat_bodies[1] and seen_chat_bodies[1]["format"] == "json"

        # Model not installed
        mode_state["behavior"] = "ready"
        res_missing = client.post(
            "/nutrition/ollama/test",
            headers=admin_headers,
            json={"base_url": stub_url, "model": "nonexistent:1b"},
        )
        assert res_missing.status_code == 200
        assert res_missing.json()["ok"] is False
        assert res_missing.json()["status_code"] == "model_not_installed"
        assert res_missing.json()["model_installed"] is False
        assert res_missing.json()["latency_ms"] is None

        # No models installed
        mode_state["behavior"] = "no_models"
        res_empty = client.post("/nutrition/ollama/test", headers=admin_headers, json={"base_url": stub_url})
        assert res_empty.status_code == 200
        assert res_empty.json()["ok"] is False
        assert res_empty.json()["status_code"] == "no_models_installed"

        # 302 redirect fails closed
        mode_state["behavior"] = "redirect"
        res_redir = client.post("/nutrition/ollama/test", headers=admin_headers, json={"base_url": stub_url})
        assert res_redir.status_code == 200
        assert res_redir.json()["ok"] is False
        assert res_redir.json()["status_code"] == "inference_failed"

        # 500 raw upstream body never leaks
        mode_state["behavior"] = "server_500"
        res_500 = client.post("/nutrition/ollama/test", headers=admin_headers, json={"base_url": stub_url})
        assert res_500.status_code == 200
        assert res_500.json()["ok"] is False
        assert res_500.json()["status_code"] == "inference_failed"
        assert "AliceSecret" not in res_500.text
        assert "sk-upstream-leak" not in res_500.text

        # Oversize > 64 KiB chat response fails closed
        mode_state["behavior"] = "oversize_chat"
        res_huge = client.post("/nutrition/ollama/test", headers=admin_headers, json={"base_url": stub_url})
        assert res_huge.status_code == 200
        assert res_huge.json()["ok"] is False
        assert res_huge.json()["status_code"] == "invalid_model_output"

        # Non-JSON model output fails closed
        mode_state["behavior"] = "bad_output"
        res_bad = client.post("/nutrition/ollama/test", headers=admin_headers, json={"base_url": stub_url})
        assert res_bad.status_code == 200
        assert res_bad.json()["ok"] is False
        assert res_bad.json()["status_code"] == "invalid_model_output"

        # _default_llm_transport also sends think:false + JSON Schema and retries once on HTTP 400
        transport_calls = []

        class LegacyNutritionStub(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                req_json = json.loads(self.rfile.read(length).decode("utf-8"))
                transport_calls.append(req_json)
                if "think" in req_json or isinstance(req_json.get("format"), dict):
                    self.send_response(400)
                    self.end_headers()
                    return
                inner = json.dumps({
                    "diet_quality": "whole_food",
                    "sodium_level": 10,
                    "category": "Learning",
                    "refined_tags": ["离线模型"],
                    "one_line_essence": "兼容旧版 Ollama 格式降级测试。",
                    "digestion_tip": "运行正常。",
                }, ensure_ascii=False)
                body = json.dumps({"message": {"content": inner}}, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        legacy_srv = HTTPServer(("127.0.0.1", 0), LegacyNutritionStub)
        legacy_thread = threading.Thread(target=legacy_srv.serve_forever, daemon=True)
        legacy_thread.start()
        try:
            content = llm_nutrition._default_llm_transport(
                {
                    "provider": "ollama",
                    "base_url": f"http://127.0.0.1:{legacy_srv.server_address[1]}",
                    "model": "qwen3:4b",
                    "allow_remote_api": False,
                    "api_key": "",
                },
                "{}",
            )
            parsed = llm_nutrition.parse_and_validate_nutrition_json(content)
            assert parsed["diet_quality"] == "whole_food"
            assert len(transport_calls) == 2
            assert transport_calls[0]["think"] is False
            assert isinstance(transport_calls[0]["format"], dict)
            assert "think" not in transport_calls[1] and transport_calls[1]["format"] == "json"
        finally:
            legacy_srv.shutdown()
            legacy_srv.server_close()
            legacy_thread.join(timeout=2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    # 5. Offline Ollama (closed port) returns 200 ollama_unreachable
    res_off = client.post("/nutrition/ollama/test", headers=admin_headers, json={"base_url": stub_url})
    assert res_off.status_code == 200
    assert res_off.json()["ok"] is False
    assert res_off.json()["status_code"] == "ollama_unreachable"
    assert res_off.json()["reachable"] is False

    # 6. Auto-selected invalid model name rejected before /api/chat
    with monkeypatch.context() as mp:
        mp.setattr(llm_nutrition, "probe_local_ollama", lambda *_a, **_k: (True, ["bad\nmodel"]))
        res_auto_bad = client.post(
            "/nutrition/ollama/test",
            headers=admin_headers,
            json={"base_url": "http://127.0.0.1:11434"},
        )
        assert res_auto_bad.status_code == 400

    # 7. Timeout handling on stalling /api/chat + non-blocking operation_lock isolation
    entered = threading.Event()
    release = threading.Event()

    class SlowChatHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            body = json.dumps({"models": [{"name": "qwen2.5:3b"}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            entered.set()
            release.wait(timeout=5.0)
            body = json.dumps({"message": {"content": '{"ok": true}'}}).encode("utf-8")
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                return

    slow_srv = ThreadingHTTPServer(("127.0.0.1", 0), SlowChatHandler)
    slow_url = f"http://127.0.0.1:{slow_srv.server_address[1]}"
    slow_thread = threading.Thread(target=slow_srv.serve_forever, daemon=True)
    slow_thread.start()
    try:
        # Direct timeout check (clamped tight deadline)
        res_to = llm_nutrition.test_local_ollama_connection(
            isolated_client[1], base_url=slow_url, model="qwen2.5:3b", timeout=0.35
        )
        assert res_to["ok"] is False
        assert res_to["status_code"] == "inference_timeout"
        assert res_to["reachable"] is True
        release.set()

        # Reset for HTTP lock-isolation test: /nutrition/ollama/test MUST NOT block /health, /items, or /collect!
        # Use fresh events so the previous timed-out server thread cannot race on the new events.
        entered = threading.Event()
        release = threading.Event()
        outcome = {}

        def run_test_call():
            outcome["res"] = client.post(
                "/nutrition/ollama/test",
                headers=admin_headers,
                json={"base_url": slow_url, "model": "qwen2.5:3b"},
            )

        worker = threading.Thread(target=run_test_call)
        worker.start()
        try:
            assert entered.wait(timeout=5.0)
            assert client.get("/health").status_code == 200
            assert client.get("/items", headers=admin_headers).status_code == 200
            assert client.post(
                "/collect",
                headers=collector_headers,
                json={
                    "url": "https://example.test/while-ollama-testing",
                    "title": "Non-blocking Collect",
                    "text": "Collect remains unblocked while Ollama live test runs.",
                    "ts": 1790208090000,
                    "source": "plugin",
                },
            ).status_code == 200
        finally:
            release.set()
            worker.join(timeout=5.0)
        assert not worker.is_alive()
        assert outcome["res"].status_code == 200
        assert outcome["res"].json()["ok"] is True
    finally:
        release.set()
        slow_srv.shutdown()
        slow_srv.server_close()
        slow_thread.join(timeout=2)
