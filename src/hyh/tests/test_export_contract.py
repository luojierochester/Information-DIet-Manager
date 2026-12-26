"""Export HTTP contracts using synthetic records and temporary SQLite only."""
import csv
import io
import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.hyh import app as api, db


BASE_TS = 1790208000000
CSV_CASES = [
    ("/export/lsj", {"view": "analysis"},
     ["id", "title", "url", "analysis_text", "text", "channel", "ts", "source", "lang", "author", "tags", "meta"]),
    ("/export/lsj", {"view": "raw"},
     ["id", "url", "title", "text", "ts", "source", "lang", "channel", "author", "tags", "meta", "created_at"]),
    ("/export/lsj/training", {}, ["input", "label", "ts", "url", "title", "source"]),
]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "synthetic-export.sqlite3")
    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000),
                    headers={"Authorization": "Bearer " + "a" * 43}) as client:
        yield client


def collect(client, index=0, **overrides):
    record = {"url": f"https://example.com/export/{index}", "title": f"Synthetic page {index}",
              "text": f"Synthetic export {index}", "ts": BASE_TS + index,
              "source": "import", "channel": "edu"}
    record.update(overrides)
    response = client.post("/collect", json=record)
    assert response.status_code == 200, response.text
    assert response.json()["inserted"] == 1


@pytest.mark.parametrize("endpoint,params,columns", CSV_CASES)
@pytest.mark.parametrize("empty_window", [False, True])
def test_empty_csv_has_stable_columns_and_is_readable_by_pandas(client, endpoint, params, columns, empty_window):
    params = {**params, "fmt": "csv"}
    if empty_window:
        collect(client)
        params["from_ts"] = BASE_TS + 1
    response = client.get(endpoint, params=params)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"].endswith('.csv"')
    reader = csv.DictReader(io.StringIO(response.text))
    assert reader.fieldnames == columns and list(reader) == []
    frame = pd.read_csv(io.StringIO(response.text))
    assert list(frame.columns) == columns and frame.empty


def test_training_csv_retains_header_when_all_rows_are_filtered(client):
    collect(client, url="http://[fd00::1]/synthetic")
    response = client.get("/export/lsj/training", params={"fmt": "csv"})
    assert response.status_code == 200
    frame = pd.read_csv(io.StringIO(response.text))
    assert list(frame.columns) == CSV_CASES[2][2] and frame.empty


@pytest.mark.parametrize("endpoint,params,columns", CSV_CASES)
def test_csv_round_trips_quotes_unicode_and_literal_training_text(client, endpoint, params, columns):
    title = '=SUM(1,2) "测试"\nsecond line'
    text = '=1+1,"quoted"\n下一行'
    collect(client, title=title, text=text, tags=["测试", 'a,"b'], meta={"nested": [1, "二"]})
    response = client.get(endpoint, params={**params, "fmt": "csv"})
    assert response.status_code == 200
    reader = csv.DictReader(io.StringIO(response.text))
    rows = list(reader)
    assert reader.fieldnames == columns and len(rows) == 1
    expected_title = "'" + title
    assert rows[0]["title"] == expected_title
    frame = pd.read_csv(io.StringIO(response.text), keep_default_na=False)
    assert list(frame.columns) == columns and frame.iloc[0]["title"] == expected_title
    if endpoint.endswith("training"):
        # Neutralize leading formula triggers in CSV while preserving whitespace normalization.
        expected = '\'=1+1,"quoted" 下一行'
        assert rows[0]["input"] == frame.iloc[0]["input"] == expected
        assert rows[0]["label"] == "edu"
    else:
        expected_text = "'" + text
        assert rows[0]["text"] == frame.iloc[0]["text"] == expected_text
        assert json.loads(rows[0]["tags"]) == ["测试", 'a,"b']
        assert json.loads(rows[0]["meta"]) == {"nested": [1, "二"]}
        if params["view"] == "analysis":
            assert rows[0]["analysis_text"] == expected_text


INTERNAL_URLS = [
    "http://127.0.0.2/page", "http://127.255.255.254/page", "http://10.1.2.3/page",
    "http://172.16.0.1/page", "http://172.31.255.254/page", "http://192.168.1.1/page",
    "http://169.254.1.2/page", "http://100.64.0.1/page", "http://0.0.0.0/page",
    "http://224.0.0.1/page", "http://255.255.255.255/page", "http://[::]/page",
    "http://[::1]/page", "http://[fc00::1]/page", "http://[fd00::1]/page",
    "http://[fe80::1]/page", "http://[fec0::1]/page", "http://[feff::1]/page",
    "http://[ff02::1]/page", "http://[::127.0.0.1]/page", "http://[::192.168.1.1]/page",
    "http://[4000::1]/page", "http://[::ffff:127.0.0.2]/page",
    "http://[::ffff:192.168.1.1]/page", "http://[::ffff:100.64.0.1]/page",
    "http://[::ffff:224.0.0.1]/page", "http://LOCALHOST./page", "http://sub.localhost/page",
    "http://sub.localhost./page", "http://host.local/page", "http://host.local./page",
]
PUBLIC_URLS = [
    "https://example.com/page", "https://10.example.com/page", "https://172.16.example.com/page",
    "https://192.168.example.com/page", "https://localhost.example.com/page",
    "https://host.local.example.com/page", "http://8.8.8.8/page", "http://172.15.0.1/page",
    "http://172.32.0.1/page", "http://[2001:4860:4860::8888]/page", "http://[::ffff:8.8.8.8]/page",
]


def training_inputs(response, fmt):
    assert response.status_code == 200, response.text
    if fmt == "json":
        rows = response.json()
    elif fmt == "jsonl":
        rows = [json.loads(line) for line in response.text.splitlines()]
    else:
        rows = list(csv.DictReader(io.StringIO(response.text)))
    return [row["input"] for row in rows]


@pytest.mark.parametrize("fmt", ["json", "jsonl", "csv"])
def test_training_filters_address_literals_and_local_names_without_losing_public_hosts(client, fmt, monkeypatch):
    import socket

    def no_dns(*args, **kwargs):
        pytest.fail("Export must not resolve or contact stored browsing hosts")

    monkeypatch.setattr(socket, "getaddrinfo", no_dns)
    for index, url in enumerate(INTERNAL_URLS + PUBLIC_URLS):
        collect(client, index, url=url)
    response = client.get("/export/lsj/training", params={"fmt": fmt})
    assert training_inputs(response, fmt) == [
        f"Synthetic export {index}" for index in range(len(INTERNAL_URLS), len(INTERNAL_URLS) + len(PUBLIC_URLS))
    ]
    response = client.get("/export/lsj/training", params={"fmt": fmt, "exclude_internal": "false"})
    assert training_inputs(response, fmt) == [
        f"Synthetic export {index}" for index in range(len(INTERNAL_URLS) + len(PUBLIC_URLS))
    ]


@pytest.mark.parametrize("view", ["analysis", "raw"])
def test_general_export_remains_unfiltered(client, view):
    collect(client, url="http://[fd00::1]/synthetic")
    response = client.get("/export/lsj", params={"view": view})
    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert response.json()["items"][0]["text"] == "Synthetic export 0"


@pytest.mark.parametrize("endpoint", ["/export/lsj", "/export/lsj/training"])
def test_export_still_requires_administrator_capability(client, endpoint):
    response = client.get(endpoint, headers={"Authorization": "Bearer " + "c" * 43})
    assert response.status_code == 403


def test_csv_formula_neutralization_preserves_json_and_jsonl(client):
    from src.hyh.export_io import _neutralize_csv_cell

    for trig in ("=1+1", "+SUM(A1)", "-cmd", "@SUM(1)", "\t=1", "  =1", "\r=1", "\n=1", " \t@x"):
        assert _neutralize_csv_cell(trig) == "'" + trig
    assert _neutralize_csv_cell(-0.0) == -0.0
    assert _neutralize_csv_cell("normal") == "normal"

    payloads = ["=1+1", "+SUM(A1)", "-cmd", "@SUM(1)"]
    for index, title in enumerate(payloads):
        collect(client, index, title=title, text=title)
    csv_rows = list(csv.DictReader(io.StringIO(
        client.get("/export/lsj", params={"view": "raw", "fmt": "csv"}).text, newline=""
    )))
    assert [row["title"] for row in csv_rows] == ["'" + p for p in payloads]
    json_rows = client.get("/export/lsj", params={"view": "raw", "fmt": "json"}).json()["items"]
    assert [row["title"] for row in json_rows] == payloads
    jsonl_rows = [json.loads(line) for line in client.get("/export/lsj", params={"view": "raw", "fmt": "jsonl"}).text.splitlines()]
    assert [row["title"] for row in jsonl_rows] == payloads


def test_auth_filter_keeps_engineering_essays_and_drops_real_auth_endpoints():
    from src.hyh.training_export import _is_auth_like

    # Engineering / CS essays referencing register/verify/callback/auth in prose or slugs must pass
    assert _is_auth_like("https://example.com/posts/cpu-register-allocation", "CPU Register Allocation in LLVM") is False
    assert _is_auth_like("https://example.com/blog/verify-rust-proofs", "How to verify distributed consensus algorithms") is False
    assert _is_auth_like("https://example.com/docs/async-callback-hell", "Avoiding callback patterns in TypeScript") is False
    assert _is_auth_like("https://example.com/guide/modern-auth-design", "Modern auth architecture deep dive") is False
    assert _is_auth_like("https://author.example.com/essays/oauth-flow", "Understanding OAuth2 token lifetimes") is False

    # Actual auth endpoints, hosts, query keys, redirect targets, and auth titles must be excluded
    assert _is_auth_like("https://auth.example.com/session", "Portal") is True
    assert _is_auth_like("https://example.com/oauth2/callback?code=abc&state=xyz", "Redirecting") is True
    assert _is_auth_like("https://example.com/account/register", "Create account") is True
    assert _is_auth_like("https://example.com/verify.html", "Confirm") is True
    assert _is_auth_like("https://example.com/page?auth_token=tok", "Doc") is True
    assert _is_auth_like("https://example.com/page?next=/login", "App") is True
    assert _is_auth_like("https://example.com/page", "Sign in to Example") is True
    assert _is_auth_like("https://example.com/app#/login", "SPA") is True


def test_prepare_training_rows_opt_in_research_meta_preserves_legacy_default():
    from src.hyh.export_io import PreparationBudget
    from src.hyh.training_export import (
        TRAINING_CSV_COLUMNS,
        TRAINING_RESEARCH_CSV_COLUMNS,
        prepare_training_rows,
    )

    sample_rows = [
        {
            "id": 10,
            "url": "https://blog.example.co.uk/posts/register-allocation",
            "title": "CPU Register Allocation",
            "text": "Deep compiler essay about graph coloring register allocation.",
            "ts": BASE_TS,
            "source": "plugin",
            "channel": "edu",
            "url_hash": "uh-10",
            "content_hash": "ch-10",
        },
        {
            "id": 11,
            "url": "https://www.news.sina.com.cn/story/1",
            "title": "Short Title Only",
            "text": None,
            "ts": BASE_TS + 1000,
            "source": "import",
            "channel": "news",
            "url_hash": "uh-11",
            "content_hash": "ch-11",
        },
        {
            "id": 12,
            "url": "http://8.8.8.8/dns-notes",
            "title": "DNS Notes",
            "text": "DNS Notes",
            "ts": BASE_TS + 2000,
            "source": "plugin",
            "channel": "tools",
            "url_hash": "uh-12",
            "content_hash": "ch-12",
        },
    ]

    legacy = list(
        prepare_training_rows(
            sample_rows,
            budget=PreparationBudget(),
            label_field="channel",
            exclude_internal=True,
            exclude_auth_pages=True,
            exclude_search_pages=False,
            dedup_by_input=True,
            max_input_len=1000,
        )
    )
    assert len(legacy) == 3
    assert all(tuple(row.keys()) == TRAINING_CSV_COLUMNS for row in legacy)

    enriched = list(
        prepare_training_rows(
            sample_rows,
            budget=PreparationBudget(),
            label_field="curated",
            curated_labels={10: "Learning", 11: "News", 12: "Tools"},
            exclude_internal=True,
            exclude_auth_pages=True,
            exclude_search_pages=False,
            dedup_by_input=True,
            max_input_len=1000,
            include_research_meta=True,
            curation_meta={10: {"digestion_override": "deep"}},
            attention_meta={10: {"active_dwell_ms": 185000, "max_scroll_pct": 92}},
        )
    )
    assert len(enriched) == 3
    assert all(tuple(row.keys()) == TRAINING_RESEARCH_CSV_COLUMNS for row in enriched)
    assert enriched[0]["item_id"] == 10
    assert enriched[0]["domain_group"] == "example.co.uk"
    assert enriched[0]["url_hash"] == "uh-10"
    assert enriched[0]["content_hash"] == "ch-10"
    assert enriched[0]["is_title_only"] is False
    assert enriched[0]["label_provenance"] == "curated"
    assert enriched[0]["digestion_override"] == "deep"
    assert enriched[0]["active_dwell_ms"] == 185000
    assert enriched[0]["max_scroll_pct"] == 92
    assert enriched[1]["domain_group"] == "sina.com.cn"
    assert enriched[1]["is_title_only"] is True
    assert enriched[1]["digestion_override"] is None
    assert enriched[1]["active_dwell_ms"] is None
    assert enriched[2]["domain_group"] == "8.8.8.8"
    assert enriched[2]["is_title_only"] is True


def test_search_and_cjk_auth_filters_avoid_technical_article_false_positives():
    from src.hyh.training_export import _is_auth_like, _is_search_like

    # Technical articles containing "search" inside slugs must survive
    assert _is_search_like("https://example.com/blog/binary-search-tree", "Binary Search Tree") is False
    assert _is_search_like("https://example.com/posts/full-text-search", "Full Text Search Guide") is False
    # Actual search endpoints remain excluded
    assert _is_search_like("https://example.com/search?q=trees", "Results") is True
    assert _is_search_like("https://example.com/search/", "Search") is True
    assert _is_search_like("https://example.com/search/results", "Search") is True
    assert _is_search_like("https://example.com/search.html", "Search") is True
    assert _is_search_like("https://example.com/search.php", "Search") is True
    assert _is_search_like("https://example.com/app#/search", "SPA") is True

    # Engineering titles/paths mentioning 订单, search, order, or cart must survive; checkout/order pages must be dropped
    assert _is_auth_like("https://example.com/posts/order-arch", "订单系统架构设计") is False
    assert _is_auth_like("https://example.com/blog/binary-search-tree", "Binary Search Tree") is False
    assert _is_auth_like("https://example.com/blog/order-of-growth", "Asymptotic Order of Growth") is False
    assert _is_auth_like("https://example.com/blog/cartography", "Modern Cartography") is False
    for checkout_title in (
        "我的订单 - 商城", "订单详情", "确认订单", "订单结算", "提交订单",
        "订单中心", "订单列表", "订单支付", "支付订单", "订单确认",
        "待付款订单", "取消订单", "历史订单", "全部订单", "去结算", "确认收货",
    ):
        assert _is_auth_like("https://example.com/shop/page", checkout_title) is True
    for checkout_url in (
        "https://example.com/checkout",
        "https://example.com/orders/12345",
        "https://example.com/payment",
        "https://example.com/cart",
    ):
        assert _is_auth_like(checkout_url, "Example Store") is True


def test_http_training_export_include_research_meta_and_snapshot_curation(client, monkeypatch):
    from src.hyh import taste_curation
    from src.hyh.training_export import TRAINING_RESEARCH_CSV_COLUMNS

    collect(
        client,
        0,
        url="https://blog.example.co.uk/posts/binary-search-tree",
        title="订单系统架构设计",
        text="Detailed architectural notes on distributed order state machines.",
        channel="edu",
    )
    collect(
        client,
        1,
        url="https://example.com/plain-page",
        title="Plain Title Only",
        text=None,
        channel="news",
    )

    # Record visit telemetry for item 1 only so item 2 retains null attention fields
    assert client.post(
        "/collect/visit",
        json={
            "url": "https://blog.example.co.uk/posts/binary-search-tree",
            "visited_at": BASE_TS + 500,
            "active_dwell_ms": 145000,
            "max_scroll_pct": 87,
        },
    ).status_code == 200

    # Curate item 1 with custom category & digestion_override
    c_res = client.post(
        "/curation/item",
        headers={"X-IDM-Confirm": "update-curation"},
        json={"item_id": 1, "custom_category": "Learning", "digestion_override": "deep"},
    )
    assert c_res.status_code == 200

    # Verify curated_map is fetched inside export worker (not pre-fetched before prepare_export_response)
    order = []
    real_get_curated = api.get_all_curated_categories
    real_prepare = api.export_io.prepare_export_response

    async def spy_prepare(**kwargs):
        order.append("prepare_enter")
        return await real_prepare(**kwargs)

    def spy_curated(path):
        order.append("curated_load")
        return real_get_curated(path)

    monkeypatch.setattr(api.export_io, "prepare_export_response", spy_prepare)
    monkeypatch.setattr(api, "get_all_curated_categories", spy_curated)

    res = client.get(
        "/export/lsj/training",
        params={"label_field": "curated", "fmt": "csv", "include_research_meta": "true", "exclude_search_pages": "true"},
    )
    assert res.status_code == 200
    assert order == ["prepare_enter", "curated_load"]
    rows = list(csv.DictReader(io.StringIO(res.text)))
    assert list(rows[0].keys()) == list(TRAINING_RESEARCH_CSV_COLUMNS)
    assert len(rows) == 1
    assert rows[0]["item_id"] == "1"
    assert rows[0]["domain_group"] == "example.co.uk"
    assert rows[0]["url_hash"]
    assert rows[0]["content_hash"]
    assert rows[0]["is_title_only"] == "False"
    assert rows[0]["label_provenance"] == "curated"
    assert rows[0]["digestion_override"] == "deep"
    assert rows[0]["active_dwell_ms"] == "145000"
    assert rows[0]["max_scroll_pct"] == "87"

    res_all = client.get(
        "/export/lsj/training",
        params={"fmt": "json", "include_research_meta": "true"},
    )
    assert res_all.status_code == 200
    data = res_all.json()
    by_id = {r["item_id"]: r for r in data}
    assert by_id[2]["is_title_only"] is True
    assert by_id[2]["digestion_override"] is None
    assert by_id[2]["active_dwell_ms"] is None
    assert by_id[2]["max_scroll_pct"] is None
    taste_curation.remove_curation_sidecar(db.DB_PATH)


def test_r11_1_jsonl_line_separators_csv_triggers_filename_and_symlink_safety(client, monkeypatch, tmp_path):
    from src.hyh import export_io

    # P1-5a: Extended CSV formula neutralization for leading |, NUL, and zero-width prefixes.
    for trig in (
        "|cmd",
        "\x00=1+1",
        "\u200b=1+1",
        "\u200c+SUM(A1)",
        "\u200d-cmd",
        "\ufeff@SUM(1)",
        "\u200b|calc",
        " \x00\u200b=1",
    ):
        assert export_io._neutralize_csv_cell(trig) == "'" + trig
    assert export_io._neutralize_csv_cell("foo|bar") == "foo|bar"
    assert export_io._neutralize_csv_cell("normal") == "normal"

    # P1-5b: JSONL escapes \u2028, \u2029, and \u0085 so splitlines() keeps 1 line per record.
    seps_text = "alpha\u2028beta\u2029gamma\u0085delta"
    collect(client, 0, title="Line sep 0", text=seps_text)
    collect(client, 1, title="Line sep 1", text="plain")
    res = client.get("/export/lsj", params={"view": "raw", "fmt": "jsonl"})
    assert res.status_code == 200
    assert "\u2028" not in res.text
    assert "\u2029" not in res.text
    assert "\u0085" not in res.text
    lines = res.text.splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["text"] == seps_text
    assert json.loads(lines[1])["text"] == "plain"

    # P2: PreparedExportResponse sanitizes Content-Disposition filename while preserving safe names.
    buf = io.BytesIO(b"a,b\n")
    normal_resp = export_io.PreparedExportResponse(buf, 4, fmt="csv", filename="lsj_export_raw")
    assert normal_resp.headers["content-disposition"] == 'attachment; filename="lsj_export_raw.csv"'
    evil_resp = export_io.PreparedExportResponse(buf, 4, fmt="csv", filename='evil"\r\nX-Injected: 1')
    cd = evil_resp.headers["content-disposition"]
    assert "\r" not in cd and "\n" not in cd
    assert cd == 'attachment; filename="evil_X-Injected_1.csv"'
    fallback_resp = export_io.PreparedExportResponse(buf, 4, fmt="jsonl", filename='"""')
    assert fallback_resp.headers["content-disposition"] == 'attachment; filename="export.jsonl"'

    # P2: _ensure_private_export_dir rejects symlink or junction and resets cached path.
    fake_dir = tmp_path / "stage_link"
    fake_dir.mkdir()
    monkeypatch.setattr(export_io, "_private_export_dir", fake_dir)
    monkeypatch.setattr(export_io.os.path, "islink", lambda p: str(p) == str(fake_dir))
    with pytest.raises(OSError, match="symlink or junction"):
        export_io._ensure_private_export_dir()
    assert export_io._private_export_dir is None
    assert fake_dir.is_dir()

    monkeypatch.setattr(export_io.os.path, "islink", lambda _p: False)
    if hasattr(export_io.os.path, "isjunction"):
        monkeypatch.setattr(export_io, "_private_export_dir", fake_dir)
        monkeypatch.setattr(export_io.os.path, "isjunction", lambda p: str(p) == str(fake_dir))
        with pytest.raises(OSError, match="symlink or junction"):
            export_io._ensure_private_export_dir()
        assert export_io._private_export_dir is None


def test_r15_3_auth_filter_hardening_and_max_input_len_validation():
    from src.hyh.export_io import PreparationBudget
    from src.hyh.training_export import _is_auth_like, prepare_training_rows

    # Extended query keys must be caught.
    for key in (
        "token", "api_key", "apikey", "key", "session", "sessionid", "session_id",
        "sid", "phpsessid", "jsessionid", "csrf_token", "xsrf_token",
        "client_secret", "secret", "jwt", "sig", "signature", "code", "state",
        "nonce", "reset_token", "invite_token", "magic_token", "email",
    ):
        assert _is_auth_like(f"https://example.com/docs/page?{key}=val", "Doc") is True, key

    # Benign query parameters and fragments still pass.
    assert _is_auth_like("https://example.com/docs/page?lang=en&page=2", "Guide") is False
    assert _is_auth_like("https://example.com/docs/intro#getting-started", "Intro") is False
    assert _is_auth_like("https://example.com/docs/physics#/wiki/E=mc2", "Relativity") is False

    # OAuth implicit-flow fragments without '?' must be parsed and caught.
    for frag_url in (
        "https://example.com/app#access_token=eyJabc",
        "https://example.com/app#id_token=eyJxyz&token_type=bearer",
        "https://example.com/app#access_token%3Dabc%26state%3D1",
        "https://example.com/app#access_token=a?b=c",
    ):
        assert _is_auth_like(frag_url, "App") is True, frag_url

    # Matrix parameters in path segments must be stripped before _AUTH_PATH_RE matching.
    for matrix_url in (
        "https://example.com/orders;jsessionid=ABC/123",
        "https://example.com/orders%253Bjsessionid=ABC/123",
        "https://example.com/page?next=/orders;jsessionid=ABC/123",
        "https://example.com/app#/orders;jsessionid=ABC/123",
    ):
        assert _is_auth_like(matrix_url, "Store") is True, matrix_url

    # Iterative percent-decoding up to 4 passes catches triple/quadruple-encoded auth paths.
    for encoded_url in (
        "https://example.com/app%25252flogin",
        "https://example.com/%25252flogin",
        "https://example.com/app%2525252flogin",
        "https://example.com/app#%25252flogin",
        "https://example.com/page?next=%25252flogin",
    ):
        assert _is_auth_like(encoded_url, "Portal") is True, encoded_url

    # prepare_training_rows eagerly rejects bool and non-positive max_input_len values.
    for bad_len in (0, -1, -100, True, False, 1.5):
        with pytest.raises(ValueError, match="max_input_len"):
            prepare_training_rows(
                [],
                budget=PreparationBudget(),
                label_field="channel",
                exclude_internal=True,
                exclude_auth_pages=True,
                exclude_search_pages=False,
                dedup_by_input=True,
                max_input_len=bad_len,
            )
