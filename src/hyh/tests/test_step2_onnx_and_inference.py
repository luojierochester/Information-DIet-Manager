"""Tests for Step 1 surgical eviction & Step 2 ONNX Runtime / bilingual inference."""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pytest

from scripts.export_onnx_models import (
    write_synthetic_onnx_classifier_bundle,
    write_synthetic_onnx_embedder_bundle,
)
from src.hyh import app as api, db, local_analysis_pipeline, local_inference, search_engine
from src.hyh.ingestion_parsers import EMBEDDING_DIM, EMBEDDING_MODEL, _hashed_chargram_embedding, _vector_to_blob

ADMIN_TOKEN = "a" * 43
COLLECTOR_TOKEN = "c" * 43
ADMIN_HEADERS = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
BASE_TS = 1_790_500_000_000


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "step2-verify.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", db_file)
    monkeypatch.setenv("IDM_ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("IDM_COLLECTOR_TOKEN", COLLECTOR_TOKEN)
    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
        yield c
    search_engine.remove_search_index(db_file)


def test_surgical_single_item_delete_keeps_fts5_sidecar_warm_and_purges_deleted_item(client):
    batch = [
        {
            "url": "https://arxiv.org/abs/2612.0001",
            "title": "端侧 ONNX INT8 动态量化与混合检索架构",
            "text": "利用算子融合与注意力掩码均值池化实现毫秒级本地推理",
            "ts": BASE_TS + 1000,
            "source": "plugin",
            "channel": "edu",
        },
        {
            "url": "https://github.com/idm-lab/surgical-eviction",
            "title": "SQLite FTS5 单条删除增量剔除方案",
            "text": "避免十万级侧车索引全量重建，保持亚毫秒级响应",
            "ts": BASE_TS + 2000,
            "source": "plugin",
            "channel": "edu",
        },
        {
            "url": "https://example.invalid/shopping-deal",
            "title": "机械键盘双十一旗舰店促销清单",
            "text": "电商优惠券满减与轴体手感开箱测评",
            "ts": BASE_TS + 3000,
            "source": "import",
            "channel": "other",
        },
    ]
    assert client.post("/collect/batch", headers=ADMIN_HEADERS, json={"items": batch}).status_code == 200

    # Warm FTS5 sidecar and vector cache
    hit_before = client.get(
        "/items/search", headers=ADMIN_HEADERS, params={"q": "增量剔除方案", "mode": "hybrid"}
    ).json()
    assert hit_before["total"] >= 1
    sidecar_path = search_engine.fts_sidecar_path(db.DB_PATH)
    assert sidecar_path.exists()

    target_id = next(
        r["id"]
        for r in client.get("/items", headers=ADMIN_HEADERS).json()["items"]
        if "surgical-eviction" in r["url"]
    )
    del_res = client.delete(
        f"/items/{target_id}",
        headers={**ADMIN_HEADERS, "X-IDM-Confirm": "delete-record"},
    )
    assert del_res.status_code == 200

    # Sidecar stays warm (not unlinked) while the deleted item is completely purged from both FTS & vectors
    assert sidecar_path.exists()
    fts_after = client.get(
        "/items/search", headers=ADMIN_HEADERS, params={"q": "增量剔除方案", "mode": "fts"}
    ).json()
    assert all(r["id"] != target_id for r in fts_after["items"])
    sem_after = client.get(
        "/items/search", headers=ADMIN_HEADERS, params={"q": "增量剔除方案", "mode": "semantic"}
    ).json()
    assert all(r["id"] != target_id for r in sem_after["items"])

    # Surviving records remain immediately searchable
    surviving = client.get(
        "/items/search", headers=ADMIN_HEADERS, params={"q": "ONNX INT8 动态量化", "mode": "hybrid"}
    ).json()
    assert surviving["total"] >= 1


def test_cross_lingual_concept_embeddings_legacy_compat_reindex_and_zero_dep_visualization(client):
    pages = [
        {
            "url": "https://arxiv.org/abs/llm-edge",
            "title": "LLM Quantization and KV Cache Inference Optimization",
            "text": "Breakthrough efficient INT8 transformer deployment on local CPU hardware.",
            "ts": BASE_TS + 10_000,
            "source": "plugin",
            "channel": "edu",
        },
        {
            "url": "https://github.com/rust-lang/tokio",
            "title": "Tokio Async Runtime Work-Stealing Scheduler",
            "text": "Reliable high-concurrency systems programming with zero-copy buffers.",
            "ts": BASE_TS + 20_000,
            "source": "plugin",
            "channel": "edu",
        },
        {
            "url": "https://reuters.com/tech/wafer",
            "title": "Global Semiconductor Wafer Lithography Supply Report",
            "text": "Foundry EUV equipment utilization and chip packaging capacity.",
            "ts": BASE_TS + 30_000,
            "source": "import",
            "channel": "news",
        },
        {
            "url": "https://bilibili.com/video/BV1raytrace",
            "title": "独立游戏引擎实时光线追踪着色器拆解",
            "text": "优秀流畅的全局光照渲染管线干货推荐。",
            "ts": BASE_TS + 40_000,
            "source": "plugin",
            "channel": "ent",
        },
        {
            "url": "https://weibo.com/rumor-thread",
            "title": "深夜社交热榜谣言与焦虑情绪吐槽",
            "text": "令人焦虑崩溃的标题党虚假消息引发骂战与恐慌。",
            "ts": BASE_TS + 50_000,
            "source": "plugin",
            "channel": "soc",
        },
    ]
    assert client.post("/collect/batch", headers=ADMIN_HEADERS, json={"items": pages}).status_code == 200

    # Cross-lingual pure Chinese query recalls pure English LLM Quantization article via hybrid-concept-v2!
    cross_hit = client.get(
        "/items/search",
        headers=ADMIN_HEADERS,
        params={"q": "大模型推理量化端侧优化", "mode": "semantic", "limit": 3},
    ).json()
    assert cross_hit["embedding_model"] == "hybrid-concept-v2"
    assert cross_hit["total"] >= 1
    assert cross_hit["items"][0]["url"] == "https://arxiv.org/abs/llm-edge"

    # Simulate a legacy database containing hash-chargram-v1 (128-d) rows before reindexing
    with db.get_conn() as conn:
        rows = conn.execute("SELECT id, title, text FROM items").fetchall()
        for r in rows:
            vec128 = _hashed_chargram_embedding(f"{r['title']} {r['text']}", dim=EMBEDDING_DIM)
            conn.execute(
                "UPDATE embeddings SET vector = ?, model = ?, dim = ? WHERE item_id = ?",
                (_vector_to_blob(vec128), EMBEDDING_MODEL, EMBEDDING_DIM, int(r["id"])),
            )
    search_engine.invalidate_vector_cache(db.DB_PATH)

    status_before = client.get("/inference/status", headers=ADMIN_HEADERS).json()
    assert status_before["embedding"]["needs_reindex"] == 5

    # Legacy 128-d semantic search still works seamlessly before reindexing
    legacy_sem = client.get(
        "/items/search",
        headers=ADMIN_HEADERS,
        params={"q": "Lithography Supply", "mode": "semantic"},
    ).json()
    assert legacy_sem["embedding_model"] == EMBEDDING_MODEL
    assert legacy_sem["total"] >= 1

    # Reindex upgrades all 5 items to hybrid-concept-v2 (256-d)
    reidx = client.post("/embeddings/reindex", headers=ADMIN_HEADERS).json()
    assert reidx["reindexed"] == 5 and reidx["remaining"] == 0 and reidx["dim"] == 256

    status_after = client.get("/inference/status", headers=ADMIN_HEADERS).json()
    assert status_after["embedding"]["needs_reindex"] == 0
    assert status_after["embedding"]["indexed_active_model"] == 5

    # Zero-heavy-dependency experimental pipeline powers /dashboard/visualization and /analyze/run_full!
    vis = client.get(
        "/dashboard/visualization",
        headers=ADMIN_HEADERS,
        params={"from_ts": BASE_TS, "to_ts": BASE_TS + 100_000},
    ).json()
    assert vis["analysis_status"] == "ready"
    assert vis["window"]["processed_count"] == 5
    assert sum(vis["category_counts"].values()) == 5
    assert len(vis["global"]["time_series"]) >= 1

    full_res = client.post(
        "/analyze/run_full",
        headers=ADMIN_HEADERS,
        params={"from_ts": BASE_TS, "to_ts": BASE_TS + 100_000, "force": True},
    )
    assert full_res.status_code == 200
    full_body = full_res.json()["result"]
    assert full_body["experimental"] is True
    assert full_body["analysis_status"] == "ready"
    assert full_body["sentiment_count"] == 5
    assert full_body["comparison_count"] == 4
    assert "overall_score" in full_body["quick_evaluation"]


def test_onnx_tokenizer_and_onnx_embedder_classifier_integration(tmp_path, monkeypatch):
    emb_dir = tmp_path / "models" / "embedding"
    cls_dir = tmp_path / "models" / "classifier"
    sent_dir = tmp_path / "models" / "sentiment"

    write_synthetic_onnx_embedder_bundle(emb_dir, dim=64, quantized_name=True)
    write_synthetic_onnx_classifier_bundle(
        cls_dir,
        id2label=local_analysis_pipeline.DEFAULT_CLASSIFIER_ID2LABEL,
        positive_tokens_by_class={1: ["rust", "onnx", "算", "法"], 0: ["游", "戏"]},
    )
    write_synthetic_onnx_classifier_bundle(
        sent_dir,
        id2label={0: "Negative", 1: "Neutral", 2: "Positive"},
        positive_tokens_by_class={2: ["优", "秀", "great"], 0: ["崩", "溃", "crash"]},
    )

    # Verify pure-stdlib LightweightTokenizer (both vocab.txt and tokenizer.json)
    tok = local_inference.LightweightTokenizer(emb_dir, max_length=32)
    batch_enc = tok.encode_batch(["Rust ONNX 大模型推理", "游戏"])
    assert batch_enc["input_ids"].shape[0] == 2
    assert int(batch_enc["attention_mask"][0].sum()) > int(batch_enc["attention_mask"][1].sum())

    tok_json_dir = tmp_path / "tok_json_model"
    tok_json_dir.mkdir()
    (tok_json_dir / "tokenizer.json").write_text(
        json.dumps({
            "model": {"vocab": {"[PAD]": 0, "[UNK]": 1, "[CLS]": 2, "[SEP]": 3, "quantum": 4, "##ize": 5, "量": 6}},
            "added_tokens": [{"id": 7, "content": "[MASK]"}],
        }),
        encoding="utf-8",
    )
    tok2 = local_inference.LightweightTokenizer(tok_json_dir, max_length=16)
    enc2 = tok2.encode_batch(["quantumize 量"])
    assert enc2["input_ids"][0].tolist()[:4] == [2, 4, 5, 6]

    # If real onnxruntime is not in the minimal test lock, install a deterministic ORT session stub
    if local_inference._ort is None:
        class FakeInput:
            def __init__(self, name: str):
                self.name = name

        class FakeSessionOptions:
            graph_optimization_level = None
            intra_op_num_threads = 1
            inter_op_num_threads = 1

        class FakeGraphOpt:
            ORT_ENABLE_ALL = 99

        class FakeInferenceSession:
            def __init__(self, model_path: str, **_kwargs):
                self.model_path = Path(model_path)
                cfg = self.model_path.parent / "config.json"
                self.num_labels = len(json.loads(cfg.read_text(encoding="utf-8"))["id2label"]) if cfg.is_file() else 0

            def get_inputs(self):
                return [FakeInput("input_ids"), FakeInput("attention_mask")]

            def run(self, _out_names, feed):
                ids = np.asarray(feed["input_ids"], dtype=np.int64)
                bsz, seq = ids.shape
                if self.num_labels > 0:
                    logits = np.zeros((bsz, self.num_labels), dtype=np.float32)
                    for b in range(bsz):
                        cls_idx = int(ids[b].sum()) % self.num_labels
                        logits[b, cls_idx] = 4.0
                    return [logits]
                hidden = np.zeros((bsz, seq, 64), dtype=np.float32)
                for b in range(bsz):
                    for s in range(seq):
                        tid = int(ids[b, s])
                        if tid > 3:
                            hidden[b, s, tid % 64] = 1.0
                return [hidden]

        fake_ort = types.SimpleNamespace(
            SessionOptions=FakeSessionOptions,
            GraphOptimizationLevel=FakeGraphOpt,
            get_available_providers=lambda: ["CPUExecutionProvider"],
            InferenceSession=FakeInferenceSession,
        )
        monkeypatch.setattr(local_inference, "_ort", fake_ort)

    monkeypatch.setenv("IDM_EMBEDDING_MODEL_PATH", str(emb_dir))
    monkeypatch.setenv("IDM_CLASSIFIER_MODEL_PATH", str(cls_dir))
    monkeypatch.setenv("IDM_SENTIMENT_MODEL_PATH", str(sent_dir))
    monkeypatch.setattr(local_inference, "_CACHED_ONNX_EMBEDDER_KEY", None)
    monkeypatch.setattr(local_inference, "_CACHED_ONNX_EMBEDDER", None)

    vecs, model_id, dim = local_inference.embed_texts(["Rust ONNX 大模型推理", "游戏娱乐视频"])
    assert model_id == "onnx:bge-micro-zh-int8:64"
    assert dim == 64
    assert len(vecs) == 2 and len(vecs[0]) == 64
    assert pytest.approx(sum(x * x for x in vecs[0]), rel=1e-5) == 1.0

    # End-to-end local analysis pipeline running through ONNX embedder + ONNX classifier + ONNX sentiment
    sample_rows = [
        {"id": i + 1, "ts": BASE_TS + i * 1000, "title": f"Unmatched custom note {i}", "text": "普通中性文本", "url": f"https://custom.invalid/{i}", "channel": "web"}
        for i in range(5)
    ]
    out = api.execute_local_lightweight_pipeline(sample_rows, db_path=tmp_path / "onnx.sqlite3")
    assert out["ok"] is True
    report = out["evaluator"].quick_evaluate(out["df3"])
    assert report["engine"]["classifier"] == "onnxruntime"
    assert report["engine"]["sentiment"] == "onnxruntime"
    assert report["engine"]["embedding"] == "onnx:bge-micro-zh-int8:64"


def test_default_labels_url_rule_hardening_honest_empty_similarity_and_warning_logs(
    tmp_path, monkeypatch, caplog
):
    # 1. Canonical alphabetical label map shared by both pipeline entry points
    assert local_analysis_pipeline.DEFAULT_CLASSIFIER_ID2LABEL == {
        0: "Entertainment",
        1: "Learning",
        2: "News",
        3: "Other",
        4: "Shopping",
        5: "Social",
        6: "Tools",
    }

    # 2. Non-host schemes, path segment boundaries, and longest-domain/path-first precedence
    assert local_analysis_pipeline._parse_url_host_path("mailto:user@github.com") == ("", "")
    assert local_analysis_pipeline._parse_url_host_path("javascript:location='github.com'") == ("", "")
    assert local_analysis_pipeline._classify_by_rules("mailto:user@github.com", "", "") is None
    assert local_analysis_pipeline._classify_by_rules("https://google.com/search2", "", "") is None
    assert local_analysis_pipeline._classify_by_rules("https://google.com/search", "", "") == "Tools"
    assert local_analysis_pipeline._classify_by_rules("https://google.com/search/images", "", "") == "Tools"
    # mail.qq.com (Tools, len 11) must beat qq.com (Social, len 6) even though Social appears earlier
    assert local_analysis_pipeline._classify_by_rules("https://mail.qq.com/cgi-bin/frame", "", "") == "Tools"
    domain_rules, _text_rules = local_analysis_pipeline._load_compiled_default_rules()
    lengths = [len(d_host) + len(d_path) for _cat, d_host, d_path, _pat in domain_rules]
    assert lengths == sorted(lengths, reverse=True)

    # 3. Default-path ONNX load/inference failures log warnings; explicit model failure propagates
    db_file = tmp_path / "warn-test.sqlite3"
    default_cls_dir = tmp_path / "models" / "classifier"
    default_cls_dir.mkdir(parents=True)
    (default_cls_dir / "model.onnx").write_bytes(b"not-a-real-onnx")
    monkeypatch.delenv("IDM_CLASSIFIER_MODEL_PATH", raising=False)

    def _boom_load(*_args, **_kwargs):
        raise ValueError("corrupt onnx")

    monkeypatch.setattr(local_analysis_pipeline, "OnnxSequenceClassifier", _boom_load)
    with caplog.at_level("WARNING", logger=local_analysis_pipeline.__name__):
        loaded = local_analysis_pipeline._load_optional_onnx_classifier(
            "IDM_CLASSIFIER_MODEL_PATH",
            "classifier",
            local_analysis_pipeline.DEFAULT_CLASSIFIER_ID2LABEL,
            db_file,
        )
    assert loaded is None
    assert any("Default classifier ONNX model failed to load" in rec.message for rec in caplog.records)

    class _ExplodingClassifier:
        def __init__(self, *_args, **_kwargs):
            pass

        def predict_batch(self, _texts):
            raise RuntimeError("inference boom")

    monkeypatch.setattr(local_analysis_pipeline, "OnnxSequenceClassifier", _ExplodingClassifier)
    unmatched_rows = [
        {"id": 1, "ts": BASE_TS, "title": "custom note", "text": "", "url": "https://unmatched.invalid/a", "channel": "web"}
    ]
    caplog.clear()
    with caplog.at_level("WARNING", logger=local_analysis_pipeline.__name__):
        fallback_cats = local_analysis_pipeline.classify_items_categories(unmatched_rows, db_path=db_file)
    assert fallback_cats == ["other"]
    assert any("Default classifier ONNX inference failed" in rec.message for rec in caplog.records)

    explicit_dir = tmp_path / "explicit_cls"
    explicit_dir.mkdir()
    (explicit_dir / "model.onnx").write_bytes(b"synthetic")
    monkeypatch.setenv("IDM_CLASSIFIER_MODEL_PATH", str(explicit_dir))
    with pytest.raises(RuntimeError, match="inference boom"):
        local_analysis_pipeline.classify_items_categories(unmatched_rows, db_path=db_file)
    monkeypatch.delenv("IDM_CLASSIFIER_MODEL_PATH", raising=False)

    # 4. Empty similarity set yields None for similarity-derived metrics and renormalizes overall_score
    evaluator = local_analysis_pipeline._LocalDietEvaluator(
        classifier_engine="rules-domain-v2",
        sentiment_engine="bilingual-lexicon-v2",
        embedding_model="hybrid-concept-v2",
    )
    frame_single = local_analysis_pipeline._LightweightFrame([
        {
            "category": "Learning",
            "sentiment": "Neutral",
            "polarity": 0.0,
            "sentiment_valid": True,
            "similarity": 0.0,
            "similarity_valid": False,
        }
    ])
    rep_single = evaluator.evaluate(frame_single).to_dict()
    assert rep_single["diversity"]["similarity_count"] == 0
    assert rep_single["diversity"]["avg_similarity"] is None
    assert rep_single["diversity"]["duplicate_ratio"] is None
    assert rep_single["diversity"]["content_diversity_score"] is None
    assert rep_single["content_quality"]["content_quality_score"] is None
    assert rep_single["overall_score"] == 50.0

    # Two distinct categories with invalid similarity (e.g. zero vectors) must not fabricate 90.34
    frame_two = local_analysis_pipeline._LightweightFrame([
        {
            "category": "Learning",
            "sentiment": "Neutral",
            "polarity": 0.0,
            "sentiment_valid": True,
            "similarity": 0.0,
            "similarity_valid": False,
        },
        {
            "category": "News",
            "sentiment": "Neutral",
            "polarity": 0.0,
            "sentiment_valid": True,
            "similarity": None,
            "similarity_valid": False,
        },
    ])
    rep_two = evaluator.evaluate(frame_two).to_dict()
    assert rep_two["diversity"]["similarity_count"] == 0
    assert rep_two["diversity"]["avg_similarity"] is None
    assert rep_two["diversity"]["content_diversity_score"] is None
    assert rep_two["content_quality"]["content_quality_score"] is None
    expected_cat_div = rep_two["diversity"]["category_diversity_score"]
    assert rep_two["overall_score"] == round(100.0 * ((0.30 * expected_cat_div + 0.30 * 1.0) / 0.60), 2)

    # 5. Corrupt idm_model_meta.json logs a warning in _onnx_model_fingerprint without leaking content
    bad_model_dir = tmp_path / "bad_meta_model"
    bad_model_dir.mkdir()
    onnx_file = bad_model_dir / "model.onnx"
    onnx_file.write_bytes(b"synthetic")
    (bad_model_dir / "idm_model_meta.json").write_text("{SECRET_CORRUPT_JSON", encoding="utf-8")
    caplog.clear()
    with caplog.at_level("WARNING", logger=local_inference.__name__):
        fp = local_inference._onnx_model_fingerprint(onnx_file, include_pooling=True)
    assert "pooling=mean" in fp
    assert any("Failed to parse idm_model_meta.json" in rec.message for rec in caplog.records)
    assert all("SECRET_CORRUPT_JSON" not in rec.message for rec in caplog.records)


def test_dept3_acl_nameerror_fix_onnx_logits_sep_status_and_lexicon_fixes(
    tmp_path, monkeypatch, caplog
):
    from src.hyh import taste_curation

    # 1. Windows ACL helper uses protect_private_files (no NameError) and does not swallow errors
    seen_paths = []

    def fake_protect(paths):
        seen_paths.extend(Path(p) for p in paths)

    monkeypatch.setattr(search_engine.os, "name", "nt")
    monkeypatch.setattr(taste_curation.os, "name", "nt")
    monkeypatch.setattr(search_engine, "protect_private_files", fake_protect)
    monkeypatch.setattr(taste_curation, "protect_private_files", fake_protect)
    fts_file = tmp_path / "acl.sqlite3.fts5"
    cur_file = tmp_path / "acl.sqlite3.curation.sqlite3"
    search_engine._ensure_private_sqlite_file(fts_file)
    taste_curation._ensure_private_file(cur_file)
    assert fts_file.exists() and cur_file.exists()
    # NTFS ACL hardening runs in a single batched call after WAL + schema init
    search_engine._harden_sqlite_sidecars(fts_file)
    taste_curation._harden_sidecar_files(cur_file)
    assert fts_file in seen_paths and cur_file in seen_paths

    def boom_protect(_paths):
        raise RuntimeError("acl failed")

    monkeypatch.setattr(search_engine, "protect_private_files", boom_protect)
    monkeypatch.setattr(taste_curation, "protect_private_files", boom_protect)
    with pytest.raises(RuntimeError, match="acl failed"):
        search_engine._harden_sqlite_sidecars(fts_file)
    with pytest.raises(RuntimeError, match="acl failed"):
        taste_curation._harden_sidecar_files(cur_file)

    # 2. LightweightTokenizer exposes sep_token cleanly and never defaults missing sep to 0 ([PAD])
    no_sep_dir = tmp_path / "no_sep_tok"
    no_sep_dir.mkdir()
    (no_sep_dir / "vocab.txt").write_text("[PAD]\n[UNK]\n[CLS]\nhello\n", encoding="utf-8")
    with caplog.at_level("WARNING", logger=local_inference.__name__):
        tok_no_sep = local_inference.LightweightTokenizer(no_sep_dir, max_length=16)
    assert tok_no_sep.sep_token is None
    assert tok_no_sep.sep_id is None
    enc_no_sep = tok_no_sep.encode_batch(["hello"])
    assert enc_no_sep["input_ids"][0].tolist() == [2, 3]

    xlmr_dir = tmp_path / "xlmr_tok"
    xlmr_dir.mkdir()
    (xlmr_dir / "vocab.txt").write_text("<pad>\n<unk>\n<s>\n</s>\nworld\n", encoding="utf-8")
    tok_xlmr = local_inference.LightweightTokenizer(xlmr_dir, max_length=16)
    assert tok_xlmr.sep_token == "</s>"
    assert tok_xlmr.sep_id == 3

    # 3. OnnxSequenceClassifier: return_logits, JSON guards, reject HF LABEL_*, width check
    cls_dir = tmp_path / "cls_dept3"
    write_synthetic_onnx_classifier_bundle(
        cls_dir,
        id2label=local_analysis_pipeline.DEFAULT_CLASSIFIER_ID2LABEL,
        positive_tokens_by_class={1: ["rust"]},
    )
    # Overwrite config.json with HF default LABEL_0..LABEL_6; canonical fallback must win
    (cls_dir / "config.json").write_text(
        json.dumps({"id2label": {str(i): f"LABEL_{i}" for i in range(7)}}),
        encoding="utf-8",
    )
    (cls_dir / "id2label.json").write_text("{CORRUPT_ID2LABEL", encoding="utf-8")

    class FakeInput:
        def __init__(self, name: str):
            self.name = name

    class FakeSessionOptions:
        graph_optimization_level = None
        intra_op_num_threads = 1
        inter_op_num_threads = 1

    class FakeGraphOpt:
        ORT_ENABLE_ALL = 99

    logits_width = {"n": 7}

    class FakeInferenceSession:
        def __init__(self, *_a, **_kw):
            pass

        def get_inputs(self):
            return [FakeInput("input_ids"), FakeInput("attention_mask")]

        def run(self, _out_names, feed):
            ids = np.asarray(feed["input_ids"], dtype=np.int64)
            rows = []
            for b in range(ids.shape[0]):
                vec = [0.0] * logits_width["n"]
                vec[1 % logits_width["n"]] = 3.0
                rows.append(vec)
            return [np.asarray(rows, dtype=np.float32)]

    monkeypatch.setattr(
        local_inference,
        "_ort",
        types.SimpleNamespace(
            SessionOptions=FakeSessionOptions,
            GraphOptimizationLevel=FakeGraphOpt,
            get_available_providers=lambda: ["CPUExecutionProvider"],
            InferenceSession=FakeInferenceSession,
        ),
    )
    caplog.clear()
    with caplog.at_level("WARNING", logger=local_inference.__name__):
        clf = local_inference.OnnxSequenceClassifier(
            cls_dir,
            default_id2label=local_analysis_pipeline.DEFAULT_CLASSIFIER_ID2LABEL,
        )
    assert clf.id2label == local_analysis_pipeline.DEFAULT_CLASSIFIER_ID2LABEL
    assert any("LABEL_*" in rec.message for rec in caplog.records)
    assert any("Failed to parse id2label.json" in rec.message for rec in caplog.records)
    assert all("CORRUPT_ID2LABEL" not in rec.message for rec in caplog.records)

    preds_only = clf.predict_batch(["hello"])
    assert isinstance(preds_only, list) and len(preds_only) == 1 and len(preds_only[0]) == 3
    preds_with_logits, raw_logits = clf.predict_batch(["hello"], return_logits=True)
    assert preds_with_logits == preds_only
    assert len(raw_logits) == 1 and len(raw_logits[0]) == 7 and raw_logits[0][1] == 3.0

    logits_width["n"] = 3
    with pytest.raises(RuntimeError, match="does not match logits width"):
        clf.predict_batch(["hello"])

    # 4. get_inference_status must NOT fall back to default subdir when explicit env path is broken
    db_file = tmp_path / "status-check.sqlite3"
    default_cls = tmp_path / "models" / "classifier"
    default_sent = tmp_path / "models" / "sentiment"
    default_cls.mkdir(parents=True)
    default_sent.mkdir(parents=True)
    (default_cls / "model.onnx").write_bytes(b"default")
    (default_sent / "model.onnx").write_bytes(b"default")
    monkeypatch.setenv("IDM_CLASSIFIER_MODEL_PATH", str(tmp_path / "missing_cls"))
    monkeypatch.setenv("IDM_SENTIMENT_MODEL_PATH", str(tmp_path / "missing_sent"))
    monkeypatch.setattr(db, "DB_PATH", db_file)
    db.init_db(api._schema_path())
    with db.get_conn() as conn:
        status = local_inference.get_inference_status(conn, db_file)
    assert status["analysis"]["classifier_backend"] == "rule-hybrid"
    assert status["analysis"]["classifier_config_error"] is True
    assert status["analysis"]["sentiment_backend"] == "lexicon-hybrid"
    assert status["analysis"]["sentiment_config_error"] is True
    monkeypatch.delenv("IDM_CLASSIFIER_MODEL_PATH", raising=False)
    monkeypatch.delenv("IDM_SENTIMENT_MODEL_PATH", raising=False)

    # 5. CJK negation handling + lexicon hit count provenance + zero-hit Neutral contract
    assert local_analysis_pipeline._is_negated("不可推荐", 2) is True
    assert local_analysis_pipeline._is_negated("不可能成功", 3) is True
    assert local_analysis_pipeline._is_negated("不足以解决", 3) is True
    assert local_analysis_pipeline._is_negated("无奈失败", 2) is False
    assert local_analysis_pipeline._is_negated("无聊标题党", 2) is False
    assert local_analysis_pipeline._is_negated("无关焦虑", 2) is False
    assert local_analysis_pipeline._is_negated("不同创新", 2) is False
    assert local_analysis_pipeline._is_negated("不均优化", 2) is False
    assert local_analysis_pipeline._is_negated("不足优化", 2) is False
    lbl0, pol0, val0, hits0 = local_analysis_pipeline._score_bilingual_sentiment_with_hits("普通中性文本")
    assert (lbl0, pol0, val0, hits0) == ("Neutral", 0.0, True, 0)
    lbl1, pol1, val1, hits1 = local_analysis_pipeline._score_bilingual_sentiment_with_hits("不可推荐")
    assert lbl1 == "Negative" and pol1 < 0 and val1 is True and hits1 == 1

    # 6. execute_local_lightweight_pipeline unifies default-subdir ONNX inference fallback
    class _BoomOnnx:
        sep_token = "</s>"

        def __init__(self, *_a, **_kw):
            pass

        def predict_batch(self, _texts):
            raise RuntimeError("boom")

    monkeypatch.setattr(local_analysis_pipeline, "OnnxSequenceClassifier", _BoomOnnx)
    rows = [
        {"id": 1, "ts": BASE_TS, "title": "custom note", "text": "普通中性文本", "url": "https://unmatched.invalid/1", "channel": "web"},
        {"id": 2, "ts": BASE_TS + 1000, "title": "another note", "text": "优秀优化", "url": "https://unmatched.invalid/2", "channel": "web"},
    ]
    caplog.clear()
    with caplog.at_level("WARNING", logger=local_analysis_pipeline.__name__):
        out = local_analysis_pipeline.execute_local_lightweight_pipeline(rows, db_path=db_file)
    report = out["evaluator"].evaluate(out["df3"]).to_dict()
    assert report["engine"]["classifier"] == "rules-domain-v2"
    assert report["engine"]["sentiment"] == "bilingual-lexicon-v2"
    assert report["sentiment"]["lexicon_hit_count"] == 2
    assert report["sentiment"]["lexicon_zero_hit_count"] == 1
    assert any("Default classifier ONNX inference failed" in rec.message for rec in caplog.records)
    assert any("Default sentiment ONNX inference failed" in rec.message for rec in caplog.records)


def test_r3_3_inference_status_fallback_label_guards_fingerprint_cache_and_reindex(tmp_path, monkeypatch, caplog):
    from src.hyh import taste_curation

    # 1. Corrupt/missing explicit IDM_EMBEDDING_MODEL_PATH returns HTTP 200 with safe fallback + error flag
    db_file = tmp_path / "r3-3-status.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", db_file)
    monkeypatch.setenv("IDM_ADMIN_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("IDM_COLLECTOR_TOKEN", COLLECTOR_TOKEN)
    monkeypatch.setenv("IDM_EMBEDDING_MODEL_PATH", str(tmp_path / "nonexistent_embedder"))

    with TestClient(api.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
        res = c.get("/inference/status", headers=ADMIN_HEADERS)
        assert res.status_code == 200
        emb = res.json()["embedding"]
        assert emb["backend"] == "hybrid-concept"
        assert emb["model"] == local_inference.DEFAULT_CONCEPT_EMBEDDING_MODEL
        assert emb["dim"] == local_inference.DEFAULT_CONCEPT_EMBEDDING_DIM
        assert emb["embedding_config_error"] is True

    # 2. OnnxSequenceClassifier rejects empty and HF LABEL_* maps when default_id2label is None
    class FakeInput:
        def __init__(self, name: str):
            self.name = name

    class FakeSessionOptions:
        graph_optimization_level = None
        intra_op_num_threads = 1
        inter_op_num_threads = 1

    class FakeGraphOpt:
        ORT_ENABLE_ALL = 99

    class FakeInferenceSession:
        def __init__(self, *_a, **_kw):
            pass

        def get_inputs(self):
            return [FakeInput("input_ids"), FakeInput("attention_mask")]

        def run(self, _out_names, feed):
            ids = np.asarray(feed["input_ids"], dtype=np.int64)
            return [np.asarray([[0.1, 2.0]] * ids.shape[0], dtype=np.float32)]

    monkeypatch.setattr(
        local_inference,
        "_ort",
        types.SimpleNamespace(
            SessionOptions=FakeSessionOptions,
            GraphOptimizationLevel=FakeGraphOpt,
            get_available_providers=lambda: ["CPUExecutionProvider"],
            InferenceSession=FakeInferenceSession,
        ),
    )

    label_dir = tmp_path / "cls_hf_default"
    label_dir.mkdir()
    (label_dir / "model.onnx").write_bytes(b"onnx")
    (label_dir / "vocab.txt").write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\nhello\n", encoding="utf-8")

    # Empty id2label (no config.json or id2label.json)
    with pytest.raises(RuntimeError, match="non-empty id2label"):
        local_inference.OnnxSequenceClassifier(label_dir)
    clf_empty_ok = local_inference.OnnxSequenceClassifier(label_dir, allow_default_labels=True)
    assert clf_empty_ok.id2label == {}

    # HF default LABEL_* map with no canonical fallback
    (label_dir / "config.json").write_text(
        json.dumps({"id2label": {"0": "LABEL_0", "1": "LABEL_1"}}),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="LABEL_\\*"):
        local_inference.OnnxSequenceClassifier(label_dir)
    clf_default_ok = local_inference.OnnxSequenceClassifier(label_dir, allow_default_labels=True)
    assert clf_default_ok.id2label == {0: "LABEL_0", 1: "LABEL_1"}

    # 3. _onnx_model_fingerprint includes sibling .onnx.data; cache clears when model disappears
    onnx_file = label_dir / "model.onnx"
    fp_no_data = local_inference._onnx_model_fingerprint(onnx_file)
    ext_data = Path(f"{onnx_file}.data")
    ext_data.write_bytes(b"weights-v1")
    fp_v1 = local_inference._onnx_model_fingerprint(onnx_file)
    assert fp_v1 != fp_no_data
    ext_data.write_bytes(b"weights-v2-longer")
    fp_v2 = local_inference._onnx_model_fingerprint(onnx_file)
    assert fp_v2 != fp_v1

    local_inference._CACHED_ONNX_EMBEDDER_KEY = "stale-key"
    local_inference._CACHED_ONNX_EMBEDDER = object()  # type: ignore[assignment]
    monkeypatch.delenv("IDM_EMBEDDING_MODEL_PATH", raising=False)
    assert local_inference.get_active_onnx_embedder(db_file) is None
    assert local_inference._CACHED_ONNX_EMBEDDER_KEY is None
    assert local_inference._CACHED_ONNX_EMBEDDER is None

    local_inference._CACHED_ONNX_EMBEDDER_KEY = "stale-key-2"
    local_inference._CACHED_ONNX_EMBEDDER = object()  # type: ignore[assignment]
    monkeypatch.setenv("IDM_EMBEDDING_MODEL_PATH", str(tmp_path / "missing_dir"))
    with pytest.raises(RuntimeError):
        local_inference.get_active_onnx_embedder(db_file)
    assert local_inference._CACHED_ONNX_EMBEDDER_KEY is None
    assert local_inference._CACHED_ONNX_EMBEDDER is None
    monkeypatch.delenv("IDM_EMBEDDING_MODEL_PATH", raising=False)

    # 4. Unknown ONNX label normalizes to 'Other'; rules-only batch keeps 'rules-domain-v2'
    default_cls = tmp_path / "models" / "classifier"
    default_cls.mkdir(parents=True)
    (default_cls / "model.onnx").write_bytes(b"onnx")

    class _UnknownLabelOnnx:
        sep_token = "</s>"

        def __init__(self, *_a, **_kw):
            pass

        def predict_batch(self, texts):
            return [("WeirdCustomLabel", 0.77, {"WeirdCustomLabel": 0.77}) for _ in texts]

    monkeypatch.setattr(local_analysis_pipeline, "OnnxSequenceClassifier", _UnknownLabelOnnx)
    caplog.clear()
    with caplog.at_level("WARNING", logger=local_analysis_pipeline.__name__):
        out_unk = local_analysis_pipeline.execute_local_lightweight_pipeline(
            [{"id": 1, "ts": BASE_TS, "title": "unmatched note", "text": "普通中性文本", "url": "https://unmatched.invalid/x", "channel": "web"}],
            db_path=db_file,
        )
    assert out_unk["df3"]["category"].tolist() == ["Other"]
    assert any("unknown label" in rec.message for rec in caplog.records)

    out_rules_only = local_analysis_pipeline.execute_local_lightweight_pipeline(
        [{"id": 2, "ts": BASE_TS, "title": "Paper", "text": "研究", "url": "https://arxiv.org/abs/2601.0001", "channel": "edu"}],
        db_path=db_file,
    )
    assert out_rules_only["evaluator"].evaluate(out_rules_only["df3"]).to_dict()["engine"]["classifier"] == "rules-domain-v2"

    # 5. _reindex_embeddings_sync computes outside write lock and skips rows deleted/edited mid-batch
    db.init_db(api._schema_path())
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO items(id, url, title, text, ts, source, channel, url_hash, content_hash, created_at) "
            "VALUES (1, 'https://a.invalid/1', 'Keep Title', 'Keep Body', ?, 'import', 'edu', 'u1', 'c1', ?)",
            (BASE_TS, BASE_TS),
        )
        conn.execute(
            "INSERT INTO items(id, url, title, text, ts, source, channel, url_hash, content_hash, created_at) "
            "VALUES (2, 'https://a.invalid/2', 'Delete Me', 'Old Body', ?, 'import', 'edu', 'u2', 'c2', ?)",
            (BASE_TS + 1, BASE_TS),
        )
        conn.execute(
            "INSERT INTO items(id, url, title, text, ts, source, channel, url_hash, content_hash, created_at) "
            "VALUES (3, 'https://a.invalid/3', 'Edit Me', 'Old Text', ?, 'import', 'edu', 'u3', 'c3', ?)",
            (BASE_TS + 2, BASE_TS),
        )

    real_embed = api.embed_texts

    def mutating_embed(texts, *, db_path=None):
        # Verify no SQLite write lock is held while embedding computation runs.
        with db.get_conn() as side_conn:
            side_conn.execute("BEGIN IMMEDIATE")
            side_conn.execute("DELETE FROM items WHERE id = 2")
            side_conn.execute("UPDATE items SET text = 'New Text' WHERE id = 3")
        return real_embed(texts, db_path=db_path)

    monkeypatch.setattr(api, "embed_texts", mutating_embed)
    summary = api._reindex_embeddings_sync(force=False, limit=100)
    assert summary["reindexed"] == 1
    assert summary["remaining"] == 1
    assert summary["model_changed"] is False
    with db.get_conn() as conn:
        emb_ids = [r[0] for r in conn.execute("SELECT item_id FROM embeddings ORDER BY item_id").fetchall()]
    assert emb_ids == [1]

    # 6. _reindex_embeddings_sync sets model_changed=True and re-counts remaining when active model switches mid-run
    active_spec_calls = {"n": 0}
    real_spec = api.active_embedding_spec

    def switching_spec(_db_path):
        active_spec_calls["n"] += 1
        if active_spec_calls["n"] == 1:
            return ("hybrid-concept-v2", 256, "hybrid-concept")
        return ("onnx:switched-mid-run:4", 4, "onnxruntime")

    def switched_embed(texts, *, db_path=None):
        _ = db_path
        return ([[1.0, 0.0, 0.0, 0.0] for _ in texts], "onnx:switched-mid-run:4", 4)

    monkeypatch.setattr(api, "active_embedding_spec", switching_spec)
    monkeypatch.setattr(api, "embed_texts", switched_embed)
    switched_summary = api._reindex_embeddings_sync(force=False, limit=100)
    assert switched_summary["model_changed"] is True
    assert switched_summary["model"] == "onnx:switched-mid-run:4"
    assert switched_summary["dim"] == 4
    assert switched_summary["backend"] == "onnxruntime"
    assert switched_summary["reindexed"] == 1
    # Item 1 still holds hybrid-concept-v2 (256-d), so remaining against the new spec is 1.
    assert switched_summary["remaining"] == 1
    taste_curation.remove_curation_sidecar(db_file)


def test_onnx_embedder_last_token_pooling_and_unknown_pooling_rejection(tmp_path, monkeypatch):
    class FakeInput:
        def __init__(self, name: str):
            self.name = name

    class FakeSessionOptions:
        graph_optimization_level = None
        intra_op_num_threads = 1
        inter_op_num_threads = 1

    class FakeGraphOpt:
        ORT_ENABLE_ALL = 99

    # Deterministic per-(batch, seq) hidden states so each position yields a unique unit vector.
    state = {"hidden": None}

    class FakeInferenceSession:
        def __init__(self, *_a, **_kw):
            pass

        def get_inputs(self):
            return [FakeInput("input_ids"), FakeInput("attention_mask")]

        def run(self, _out_names, feed):
            if state["hidden"] is not None:
                return [state["hidden"]]
            bsz, seq = np.asarray(feed["input_ids"]).shape
            return [np.ones((bsz, seq, 4), dtype=np.float32)]

    monkeypatch.setattr(
        local_inference,
        "_ort",
        types.SimpleNamespace(
            SessionOptions=FakeSessionOptions,
            GraphOptimizationLevel=FakeGraphOpt,
            get_available_providers=lambda: ["CPUExecutionProvider"],
            InferenceSession=FakeInferenceSession,
        ),
    )

    emb_dir = tmp_path / "last_token_emb"
    emb_dir.mkdir()
    (emb_dir / "model.onnx").write_bytes(b"onnx")
    (emb_dir / "vocab.txt").write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\ntok\n", encoding="utf-8")
    (emb_dir / "idm_model_meta.json").write_text(
        json.dumps({"model_name": "qwen-emb", "pooling": " LAST_TOKEN "}),
        encoding="utf-8",
    )

    embedder = local_inference.OnnxTextEmbedder(emb_dir, max_length=16)
    assert embedder.pooling == "last_token"

    # Override tokenizer output to test exact masking math:
    # row 0: right-padded [1, 1, 0, 0] -> token index 1
    # row 1: unpadded     [1, 1, 1, 1] -> token index 3
    # row 2: left-padded  [0, 0, 1, 1] -> token index 3
    # row 3: interior 0s  [1, 0, 1, 0] -> token index 2
    # row 4: all-zero     [0, 0, 0, 0] -> zero vector (safe guard)
    hidden = np.zeros((5, 4, 4), dtype=np.float32)
    for b in range(5):
        for s in range(4):
            hidden[b, s, s] = 2.0  # L2-normalizes to unit basis vector e_s
    masks = np.asarray(
        [
            [1, 1, 0, 0],
            [1, 1, 1, 1],
            [0, 0, 1, 1],
            [1, 0, 1, 0],
            [0, 0, 0, 0],
        ],
        dtype=np.int64,
    )
    state["hidden"] = hidden
    monkeypatch.setattr(
        embedder.tokenizer,
        "encode_batch",
        lambda texts: {
            "input_ids": np.zeros((len(texts), 4), dtype=np.int64),
            "attention_mask": masks,
        },
    )

    out = embedder.encode_batch(["r0", "r1", "r2", "r3", "r4"])
    assert out == [
        [0.0, 1.0, 0.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
        [0.0, 0.0, 0.0, 1.0],
        [0.0, 0.0, 1.0, 0.0],
        [0.0, 0.0, 0.0, 0.0],
    ]

    # Mismatched attention_mask shape raises RuntimeError
    monkeypatch.setattr(
        embedder.tokenizer,
        "encode_batch",
        lambda _texts: {
            "input_ids": np.zeros((5, 4), dtype=np.int64),
            "attention_mask": np.ones((5, 2), dtype=np.int64),
        },
    )
    with pytest.raises(RuntimeError, match="attention_mask shape"):
        embedder.encode_batch(["r0", "r1", "r2", "r3", "r4"])

    # Mutated unknown pooling rejected in encode_batch with ValueError
    embedder.pooling = "max"
    with pytest.raises(ValueError, match="Unsupported ONNX pooling mode"):
        embedder.encode_batch(["r0"])

    # Unknown pooling in idm_model_meta.json rejected at init with ValueError
    bad_dir = tmp_path / "bad_pooling_emb"
    bad_dir.mkdir()
    (bad_dir / "model.onnx").write_bytes(b"onnx")
    (bad_dir / "vocab.txt").write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\ntok\n", encoding="utf-8")
    (bad_dir / "idm_model_meta.json").write_text(
        json.dumps({"model_name": "bad-emb", "pooling": "unknown_pool"}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Unsupported ONNX pooling mode"):
        local_inference.OnnxTextEmbedder(bad_dir, max_length=16)


def test_last_token_float_mask_and_strict_parse_id2label_dict(tmp_path, monkeypatch):
    class FakeInput:
        def __init__(self, name: str):
            self.name = name

    class FakeSessionOptions:
        graph_optimization_level = None
        intra_op_num_threads = 1
        inter_op_num_threads = 1

    class FakeGraphOpt:
        ORT_ENABLE_ALL = 99

    state = {"hidden": None}
    hidden = np.zeros((2, 4, 4), dtype=np.float32)
    for b in range(2):
        for s in range(4):
            hidden[b, s, s] = 1.0

    class FakeInferenceSession:
        def __init__(self, *_a, **_kw):
            pass

        def get_inputs(self):
            return [FakeInput("input_ids"), FakeInput("attention_mask")]

        def run(self, _out_names, feed):
            if state["hidden"] is not None:
                return [state["hidden"]]
            bsz, seq = np.asarray(feed["input_ids"]).shape
            return [np.ones((bsz, seq, 4), dtype=np.float32)]

    monkeypatch.setattr(
        local_inference,
        "_ort",
        types.SimpleNamespace(
            SessionOptions=FakeSessionOptions,
            GraphOptimizationLevel=FakeGraphOpt,
            get_available_providers=lambda: ["CPUExecutionProvider"],
            InferenceSession=FakeInferenceSession,
        ),
    )

    emb_dir = tmp_path / "float_mask_emb"
    emb_dir.mkdir()
    (emb_dir / "model.onnx").write_bytes(b"onnx")
    (emb_dir / "vocab.txt").write_text("[PAD]\n[UNK]\n[CLS]\n[SEP]\ntok\n", encoding="utf-8")
    (emb_dir / "idm_model_meta.json").write_text(
        json.dumps({"model_name": "float-mask", "pooling": "last_token"}),
        encoding="utf-8",
    )
    embedder = local_inference.OnnxTextEmbedder(emb_dir, max_length=16)
    state["hidden"] = hidden
    monkeypatch.setattr(
        embedder.tokenizer,
        "encode_batch",
        lambda texts: {
            "input_ids": np.zeros((len(texts), 4), dtype=np.int64),
            "attention_mask": np.asarray(
                [
                    [1.0, 0.5, 0.0, 0.0],
                    [0.0, -1.0, 0.0, 0.0],
                ],
                dtype=np.float32,
            ),
        },
    )
    assert embedder.encode_batch(["a", "b"]) == [
        [0.0, 1.0, 0.0, 0.0],
        [0.0, 0.0, 0.0, 0.0],
    ]

    # Strict _parse_id2label_dict checks
    assert local_inference._parse_id2label_dict({0: "A", "1": " B "}, source_name="test") == {0: "A", 1: "B"}
    bad_maps = [
        {0: "A", "0": "B"},       # duplicate int/str key
        {"0": "A", "00": "B"},    # duplicate numeric key
        {" 0": "A"},              # leading whitespace
        {"0 ": "A"},              # trailing whitespace
        {True: "A"},              # bool key
        {-1: "A"},                # negative int key
        {"-1": "A"},              # negative str key
        {"+0": "A"},              # plus-prefixed key
        {"1.0": "A"},             # float string key
        {1.0: "A"},               # float key
        {"abc": "A"},             # non-integer string key
        {"０": "A"},              # fullwidth Unicode digit
        {0: "   "},               # whitespace-only label
        {0: None},                # non-string label
    ]
    for bad in bad_maps:
        assert local_inference._parse_id2label_dict(bad, source_name="test") is None, f"Should reject {bad!r}"


def test_r11_1_cjk_meiyou_negation_sentiment_sanitization_and_warnings(tmp_path, monkeypatch, caplog):
    # P1-3: '没有' in leading alternation negates both positive and negative terms accurately.
    assert local_analysis_pipeline._is_negated("系统没有漏洞", 4) is True
    assert local_analysis_pipeline._is_negated("研究没有突破", 4) is True
    assert local_analysis_pipeline._is_negated("完全没有安全", 4) is True
    assert local_analysis_pipeline._is_negated("系统没有故障", 4) is True
    assert local_analysis_pipeline._is_negated("没有明显漏洞", 4) is True
    assert local_analysis_pipeline._is_negated("无奈失败", 2) is False
    assert local_analysis_pipeline._is_negated("没事故障", 2) is False
    assert local_analysis_pipeline._is_negated("没错成功", 2) is False

    lbl, pol, valid = local_analysis_pipeline._score_bilingual_sentiment("系统没有漏洞")
    assert lbl == "Positive" and pol is not None and pol > 0 and valid is True
    lbl, pol, valid = local_analysis_pipeline._score_bilingual_sentiment("研究没有突破")
    assert lbl == "Negative" and pol is not None and pol < 0 and valid is True
    lbl, pol, valid = local_analysis_pipeline._score_bilingual_sentiment("完全没有安全")
    assert lbl == "Negative" and pol is not None and pol < 0 and valid is True
    lbl, pol, valid = local_analysis_pipeline._score_bilingual_sentiment("系统没有故障")
    assert lbl == "Positive" and pol is not None and pol > 0 and valid is True

    # P1-4: Sentiment ONNX path sanitizes control chars / surrogates and skips control-char-only text.
    db_file = tmp_path / "r11-1-sent.sqlite3"
    default_sent = tmp_path / "models" / "sentiment"
    default_sent.mkdir(parents=True)
    (default_sent / "model.onnx").write_bytes(b"onnx")
    monkeypatch.delenv("IDM_CLASSIFIER_MODEL_PATH", raising=False)
    monkeypatch.delenv("IDM_SENTIMENT_MODEL_PATH", raising=False)

    seen_inputs = []

    class _SpySentOnnx:
        sep_token = "</s>"

        def __init__(self, *_a, **_kw):
            pass

        def predict_batch(self, texts):
            seen_inputs.append(list(texts))
            return [("Positive", 0.9, {"Positive": 0.9, "Neutral": 0.05, "Negative": 0.05}) for _ in texts]

    monkeypatch.setattr(local_analysis_pipeline, "OnnxSequenceClassifier", _SpySentOnnx)

    # All control-char-only batch must skip ONNX inference completely and mark sentiment invalid/empty.
    ctrl_only_rows = [
        {"id": 1, "ts": BASE_TS, "title": "\x01\x02", "text": "\x01\x02", "url": "https://unmatched.invalid/1", "channel": "web"},
    ]
    out_ctrl = local_analysis_pipeline.execute_local_lightweight_pipeline(ctrl_only_rows, db_path=db_file)
    assert seen_inputs == []
    rec_ctrl = out_ctrl["df3"].to_dict("records")[0]
    assert rec_ctrl["sentiment"] is None
    assert rec_ctrl["polarity"] is None
    assert rec_ctrl["sentiment_valid"] is False

    # Mixed batch strips control chars & lone surrogates before ONNX and skips control-char-only row.
    mixed_rows = [
        {"id": 1, "ts": BASE_TS, "title": "\x01\x02", "text": "\x01\x02", "url": "https://unmatched.invalid/1", "channel": "web"},
        {"id": 2, "ts": BASE_TS + 1000, "title": "Clean", "text": "优秀\x00\x01\ud800内容", "url": "https://unmatched.invalid/2", "channel": "web"},
    ]
    out_mixed = local_analysis_pipeline.execute_local_lightweight_pipeline(mixed_rows, db_path=db_file)
    assert seen_inputs == [["优秀内容"]]
    recs_mixed = out_mixed["df3"].to_dict("records")
    assert recs_mixed[0]["sentiment"] is None and recs_mixed[0]["sentiment_valid"] is False
    assert recs_mixed[1]["sentiment"] == "Positive" and recs_mixed[1]["sentiment_valid"] is True

    # P2: classify_items_categories logs warning on unknown ONNX label and normalizes to 'other'.
    default_cls = tmp_path / "models" / "classifier"
    default_cls.mkdir(parents=True)
    (default_cls / "model.onnx").write_bytes(b"onnx")

    class _UnknownClsOnnx:
        sep_token = "</s>"

        def __init__(self, *_a, **_kw):
            pass

        def predict_batch(self, texts):
            return [("CustomUnknown", 0.8, {"CustomUnknown": 0.8}) for _ in texts]

    monkeypatch.setattr(local_analysis_pipeline, "OnnxSequenceClassifier", _UnknownClsOnnx)
    caplog.clear()
    with caplog.at_level("WARNING", logger=local_analysis_pipeline.__name__):
        cats = local_analysis_pipeline.classify_items_categories(
            [{"id": 1, "ts": BASE_TS, "title": "unmatched", "text": "plain", "url": "https://unmatched.invalid/x", "channel": "web"}],
            db_path=db_file,
        )
    assert cats == ["other"]
    assert any("unknown label" in rec.message for rec in caplog.records)

    # P2: _load_compiled_default_rules warns when default_classify_rules.json is missing.
    monkeypatch.setattr(local_analysis_pipeline, "_COMPILED_DEFAULT_RULES", None)
    real_is_file = Path.is_file

    def missing_rules_is_file(self: Path) -> bool:
        if self.name == "default_classify_rules.json":
            return False
        return real_is_file(self)

    monkeypatch.setattr(Path, "is_file", missing_rules_is_file)
    caplog.clear()
    with caplog.at_level("WARNING", logger=local_analysis_pipeline.__name__):
        dom_rules, txt_rules = local_analysis_pipeline._load_compiled_default_rules()
    assert dom_rules == [] and txt_rules == []
    assert any("default_classify_rules.json" in rec.message for rec in caplog.records)

