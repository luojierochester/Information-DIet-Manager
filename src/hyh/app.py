from __future__ import annotations

import asyncio
import csv
import json
import math
import os
import sys
import time
from contextlib import asynccontextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from . import db, export_io, llm_nutrition
from .analysis_json import InvalidStoredAnalysis, load_analysis_json, validate_analysis_value
from .attention_metrics import (
    build_attention_summary,
    enrich_items_with_attention,
    record_visit_by_url,
    upsert_page_visit,
)
from .data_management import install_data_routes
from .db import get_conn, init_db
from .diagnostics import build_diagnostics_bundle
from .full_analysis_contract import valid_full_analysis_cache
from .global_statistics_contract import valid_global_statistics_cache
from .model_manager import get_model_hub_status
from .ingestion_parsers import (
    EMBEDDING_DIM,
    EMBEDDING_MODEL,
    ImportLimitError,
    MAX_IMPORT_ITEMS,
    MAX_TEXT_LEN,
    _WORD_RE,
    _as_json,
    _clean_import_str,
    _clean_optional_str,
    _coerce_int,
    _embedding_input_text,
    _hashed_chargram_embedding,
    _load_items_from_csv,
    _load_items_from_json,
    _load_items_from_jsonl,
    _parse_meta,
    _parse_tags,
    _prepare_item,
    _read_upload,
    _truncate_text,
    _vector_to_blob,
)
from .cognitive_metabolism import (
    compute_cognitive_metabolism,
    get_active_diet_mode,
    set_active_diet_mode,
)
from .item_pagination import read_cursor_page
from .local_analysis_pipeline import execute_local_lightweight_pipeline
from .local_inference import (
    active_embedding_spec,
    active_onnx_analysis_signature,
    embed_texts,
    get_inference_status,
)
from .llm_nutrition import (
    NutritionConfigError,
    NutritionConflictError,
    NutritionInferenceError,
    analyze_batch_nutrition_two_phase,
    analyze_single_item_nutrition_two_phase,
    close_nutrition_sidecar,
    enrich_items_with_nutrition,
    get_public_llm_config,
    save_llm_config,
)
from .models import (
    DesktopExchangePayload,
    DietModePayload,
    FeedTelemetryAck,
    FeedTelemetryRequest,
    IngestAck,
    IngestItem,
    IngestRequest,
    ItemCurationPayload,
    MAX_INGEST_TS,
    NutritionBatchPayload,
    NutritionConfigPayload,
    PairingClaimPayload,
    PairingRequestPayload,
    VisitTelemetryAck,
    VisitTelemetryRequest,
)
from .owned_work import WorkOwner, run_owned_sync
from .pairing import GLOBAL_PAIRING
from .search_engine import (
    close_search_sidecar,
    find_related_items,
    fts_prefilter_ids,
    invalidate_vector_cache,
    search_items,
)
from .security import LocalAccessMiddleware, LocalSecurity, process_ownership
from .static_ui import desktop_mode_enabled, serve_ui_asset
from .taste_curation import (
    CurationValidationError,
    close_curation_sidecar,
    curation_category_signature,
    enrich_items_with_curation,
    get_all_curated_categories,
    get_curated_category_map,
    record_feed_session,
    upsert_item_curation,
)
from .training_export import (
    EXPORT_CSV_COLUMNS,
    TRAINING_CSV_COLUMNS,
    TRAINING_RESEARCH_CSV_COLUMNS,
    _compress_ws,
    _host_is_private,
    _is_auth_like,
    _is_internal_url,
    _is_search_like,
    prepare_training_rows as _prepare_training_rows,
    shape_export_rows as _shape_export_rows,
)
from .utils import normalize_text, normalize_url, sanitize_ingest_url, sha256_hex
from .visualization_cache import (
    _cache_count,
    format_timezone_label as _format_timezone_label,
    valid_visualization_cache as _check_visualization_cache,
    valid_visualization_series as _valid_visualization_series,
)
from .visualization_metrics import finite_metric
JOB_QUEUED = "queued"
JOB_RUNNING = "running"
JOB_COMPLETED = "completed"
JOB_FAILED = "failed"
MAX_ANALYSIS_JOB_HISTORY = 500
MAX_ANALYSIS_RUN_HISTORY = 365
EXPERIMENTAL_ANALYSIS_NOTICE = (
    "Experimental legacy analysis only; not a health, psychological, personality, or diagnostic assessment."
)
DEFAULT_VIS_DAYS = 7
MIN_VIS_RECORDS = 5
DEFAULT_REPEAT_THRESHOLD = 0.85
CATEGORY_ALIAS_MAP = {
    "entertainment": "ent",
    "learning": "edu",
    "news": "news",
    "social": "soc",
    "shopping": "shopping",
    "tools": "tools",
    "other": "other",
}
CHANNEL_CANONICAL_KEYS = ("ent", "edu", "news", "soc", "other")
CHANNEL_ALIAS_MAP = {
    "ent": "ent",
    "edu": "edu",
    "news": "news",
    "soc": "soc",
    "other": "other",
    "entertainment": "ent",
    "learning": "edu",
    "social": "soc",
    "娱乐": "ent",
    "学习": "edu",
    "新闻": "news",
    "社交": "soc",
}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _elapsed_ms(started_mono: float) -> int:
    return max(0, int((time.monotonic() - started_mono) * 1000))


def _schema_path() -> Path:
    return Path(__file__).resolve().parent / "schema.sql"


def _row_from_item(item: IngestItem, *, preserve_text: bool = False) -> Dict[str, Any]:
    title = (item.title or "").strip()
    # Versioned backups already passed their schema/checksum checks. Preserve
    # their text exactly; new collection/import retains its normal text policy.
    text = item.text
    if not preserve_text:
        text = _clean_optional_str(text)
        if text is None:
            text = title
        text = _truncate_text(text)
    stored_url = sanitize_ingest_url(str(item.url))
    url_norm = normalize_url(stored_url)
    content_norm = normalize_text(title, text)
    return {
        "url": stored_url,
        "title": title,
        "text": text,
        "ts": item.ts,
        "source": item.source,
        "lang": item.lang,
        "channel": item.channel,
        "author": item.author,
        "tags": _as_json(item.tags),
        "meta": _as_json(item.meta),
        "url_hash": sha256_hex(url_norm),
        "content_hash": sha256_hex(content_norm),
        "created_at": _now_ms(),
    }


def _upsert_embedding(
    conn: Any, item_id: int, title: Optional[str], text: Optional[str]
) -> None:
    input_text = _embedding_input_text(title, text)
    vectors, model_id, dim = embed_texts([input_text], db_path=db.DB_PATH)
    vector = vectors[0]
    conn.execute(
        """
        INSERT INTO embeddings (item_id, vector, vector_path, model, dim, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(item_id) DO UPDATE SET
            vector=excluded.vector,
            vector_path=excluded.vector_path,
            model=excluded.model,
            dim=excluded.dim,
            created_at=excluded.created_at
        """,
        (
            item_id,
            _vector_to_blob(vector),
            None,
            model_id,
            dim,
            _now_ms(),
        ),
    )


_DEFAULT_UPSERT_EMBEDDING = _upsert_embedding


def _upsert_embeddings_batch(
    conn: Any, batch_rows: List[Tuple[int, Optional[str], Optional[str]]]
) -> None:
    if not batch_rows:
        return
    now_ms = _now_ms()
    step = 128
    for start in range(0, len(batch_rows), step):
        chunk = batch_rows[start : start + step]
        inputs = [_embedding_input_text(title, text) for _id, title, text in chunk]
        vectors, model_id, dim = embed_texts(inputs, db_path=db.DB_PATH)
        params = [
            (item_id, _vector_to_blob(vec), None, model_id, dim, now_ms)
            for (item_id, _t, _b), vec in zip(chunk, vectors)
        ]
        conn.executemany(
            """
            INSERT INTO embeddings (item_id, vector, vector_path, model, dim, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(item_id) DO UPDATE SET
                vector=excluded.vector,
                vector_path=excluded.vector_path,
                model=excluded.model,
                dim=excluded.dim,
                created_at=excluded.created_at
            """,
            params,
        )


def _backfill_missing_embeddings(conn: Any, limit: int = 2000) -> int:
    rows = conn.execute(
        """
        SELECT i.id, i.title, i.text
        FROM items AS i
        LEFT JOIN embeddings AS e ON e.item_id = i.id
        WHERE e.item_id IS NULL
        ORDER BY i.id ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    if not rows:
        return 0
    if _upsert_embedding is _DEFAULT_UPSERT_EMBEDDING:
        _upsert_embeddings_batch(
            conn,
            [(int(row["id"]), row["title"], row["text"]) for row in rows],
        )
        return len(rows)
    count = 0
    for row in rows:
        _upsert_embedding(conn, int(row["id"]), row["title"], row["text"])
        count += 1
    return count


def _item_dataset_state(conn: Any) -> Dict[str, Any]:
    """Read inside the caller's transaction; timestamps alone miss same-ms inserts."""
    state = dict(conn.execute(
        "SELECT COUNT(*) AS total_count, COALESCE(MAX(id), 0) AS max_id, "
        "COALESCE(MAX(created_at), 0) AS max_created_at FROM items"
    ).fetchone())
    state.update(dict(conn.execute(
        "SELECT database_id, revision FROM items_revision WHERE singleton = 1"
    ).fetchone()))
    return state


def _stable_hash_payload(data: Dict[str, Any]) -> str:
    payload = json.dumps(
        data, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return sha256_hex(payload)


def _lsj_algorithms_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "lsj" / "src" / "algorithms"


def _ensure_lsj_import_path() -> None:
    alg_dir = _lsj_algorithms_dir()
    path = str(alg_dir)
    if path not in sys.path:
        sys.path.insert(0, path)


def _normalize_category_key(value: Any) -> str:
    return str(value or "other").strip().lower() or "other"


def _canonicalize_channel_key(value: Any) -> str:
    key = _clean_optional_str(value) or "other"
    return CHANNEL_ALIAS_MAP.get(key.lower(), "other")


def _normalize_channel_counts(counts: Optional[Dict[str, Any]]) -> Optional[Dict[str, int]]:
    if counts is None:
        return None

    normalized: Dict[str, int] = {}
    for raw_key, raw_count in counts.items():
        canonical_key = _canonicalize_channel_key(raw_key)
        try:
            count = int(raw_count or 0)
        except (TypeError, ValueError):
            continue
        normalized[canonical_key] = normalized.get(canonical_key, 0) + count

    return {key: normalized.get(key, 0) for key in CHANNEL_CANONICAL_KEYS}


def _default_visualization_payload() -> Dict[str, Any]:
    return {
        "time_series": [],
        "category_distribution": {},
        "sentiment_distribution": {},
        "similarity_histogram": {},
        "hourly_distribution": {},
    }


def _default_visualization_result(
    *,
    from_ts: Optional[int],
    to_ts: Optional[int],
    limit_rows: int,
    input_count: int = 0,
    generated_at: Optional[int] = None,
    pipeline_warning: Optional[str] = None,
    tz_offset_minutes: Optional[int] = None,
) -> Dict[str, Any]:
    aliases = {
        key: alias for key, alias in sorted(CATEGORY_ALIAS_MAP.items(), key=lambda item: item[0])
    }
    return {
        "window": {
            "from_ts": from_ts,
            "to_ts": to_ts,
            "limit_rows": limit_rows,
            "input_count": input_count,
        },
        "global": _default_visualization_payload(),
        "categories": {},
        "category_aliases": aliases,
        "category_counts": {},
        "analysis_status": "not_computed",
        "minimum_records": MIN_VIS_RECORDS,
        "date_timezone": _format_timezone_label(tz_offset_minutes),
        "pipeline_warning": pipeline_warning,
        "generated_at": generated_at if generated_at is not None else _now_ms(),
    }


def _prepare_analysis_dataframe(rows: List[Dict[str, Any]]) -> Any:
    import pandas as pd  # type: ignore

    df = pd.DataFrame(rows)
    df["title"] = df["title"].fillna("").astype(str)
    df["text"] = df["text"].fillna(df["title"]).astype(str)
    df["analysis_text"] = df["text"].where(
        df["text"].str.strip() != "", df["title"]
    )
    df["url"] = df["url"].fillna("").astype(str)
    df["channel"] = df["channel"].fillna("unknown").astype(str)
    return df


def _execute_lsj_pipeline(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {"ok": True, "input_count": 0}

    try:
        _ensure_lsj_import_path()
        try:
            from classifier import ContentClassifier  # type: ignore
            from evaluator import InformationQualityEvaluator  # type: ignore
            from sentiment import SentimentAnalyzer  # type: ignore
            from similarity import SimilarityAnalyzer  # type: ignore
        except ImportError:
            return execute_local_lightweight_pipeline(rows, db_path=db.DB_PATH)

        df = _prepare_analysis_dataframe(rows)

        classifier_model = (os.environ.get("IDM_CLASSIFIER_MODEL_PATH") or "").strip() or None
        sentiment_model = (os.environ.get("IDM_SENTIMENT_MODEL_PATH") or "").strip() or None

        classifier = ContentClassifier(model_path=None)
        if classifier_model and classifier.load_model(classifier_model) is not True:
            raise RuntimeError("Configured classifier model could not be loaded")

        sentiment = SentimentAnalyzer()
        if sentiment_model and sentiment.load_model(sentiment_model) is not True:
            raise RuntimeError("Configured sentiment model could not be loaded")
        similarity = SimilarityAnalyzer()
        evaluator = InformationQualityEvaluator(
            sentiment_analyzer=sentiment,
            content_classifier=classifier,
            similarity_analyzer=similarity,
        )

        df1 = classifier.batch_predict(
            df[["id", "title", "url", "analysis_text", "channel", "ts"]].copy()
        )
        curated_cat_map = get_curated_category_map(
            db.DB_PATH, [int(r["id"]) for r in rows if r.get("id") is not None]
        )
        if curated_cat_map and "id" in df1.columns and "category" in df1.columns:
            df1["category"] = [
                curated_cat_map.get(int(rid), orig)
                for rid, orig in zip(df1["id"].tolist(), df1["category"].tolist())
            ]
        df2 = sentiment.batch_predict(
            df1, text_column="analysis_text", include_emotions=False, batch_size=500
        )
        df3 = similarity.batch_calculate_similarity(df2, text_column="analysis_text")
        if "similarity" not in df3.columns and "similarity_to_previous" in df3.columns:
            df3["similarity"] = df3["similarity_to_previous"]

        return {
            "ok": True,
            "input_count": int(len(df3)),
            "evaluator": evaluator,
            "df3": df3,
        }
    except Exception:
        # Model exceptions can contain source text or private filesystem paths.
        # Do not expose/persist them or replace failed inference with hash scores.
        return {
            "ok": False,
            "input_count": len(rows),
            "warning": "Experimental analysis is unavailable; check the local analysis dependencies and configuration.",
        }


def _build_visualization_result(
    rows: List[Dict[str, Any]],
    *,
    from_ts: Optional[int],
    to_ts: Optional[int],
    limit_rows: int,
    tz_offset_minutes: Optional[int] = None,
) -> Dict[str, Any]:
    resolved_offset = 0 if tz_offset_minutes is None else int(tz_offset_minutes)
    base = _default_visualization_result(
        from_ts=from_ts,
        to_ts=to_ts,
        limit_rows=limit_rows,
        input_count=len(rows),
        tz_offset_minutes=resolved_offset,
    )
    if not rows:
        base["analysis_status"] = "empty"
        return base
    if len(rows) < MIN_VIS_RECORDS:
        base["analysis_status"] = "insufficient_data"
        return base
    execution = _execute_lsj_pipeline(rows)

    if not execution.get("ok"):
        base["analysis_status"] = "unavailable"
        base["pipeline_warning"] = execution.get("warning")
        return base

    try:
        from .visualization_metrics import build_visualization_metrics

        df3 = execution["df3"]
        # Adjacent-pair results only describe the original (ts, id) sequence.
        # A pipeline that drops or reorders rows must not silently relabel them.
        if (len(df3) != len(rows) or df3["id"].tolist() != [r["id"] for r in rows]
                or df3["ts"].tolist() != [r["ts"] for r in rows]):
            raise ValueError("Pipeline record alignment changed")
        metrics = build_visualization_metrics(
            df3, repeat_threshold=DEFAULT_REPEAT_THRESHOLD,
            category_aliases=CATEGORY_ALIAS_MAP, tz_offset_minutes=resolved_offset,
        )
    except Exception:
        # Do not turn a failed metric computation into zeroes or a successful chart.
        base["analysis_status"] = "failed"
        base["pipeline_warning"] = "visualization computation failed"
        return base

    base["window"]["processed_count"] = metrics["processed_count"]
    base["analysis_status"] = "ready"
    base["global"] = metrics["global"]
    base["categories"] = metrics["categories"]
    base["category_counts"] = metrics["category_counts"]
    base["coverage"] = metrics["coverage"]
    return base


def _load_items_for_analysis(
    conn: Any,
    from_ts: Optional[int],
    to_ts: Optional[int],
    limit_rows: int,
) -> List[Dict[str, Any]]:
    where_parts = ["1=1"]
    params: List[Any] = []
    if from_ts is not None:
        where_parts.append("ts >= ?")
        params.append(from_ts)
    if to_ts is not None:
        where_parts.append("ts <= ?")
        params.append(to_ts)
    where_sql = " AND ".join(where_parts)
    sql = f"""
        SELECT id, url, title, text, ts, channel, created_at
        FROM items
        WHERE {where_sql}
        ORDER BY ts ASC, id ASC
        LIMIT ?
    """
    params.append(limit_rows)
    rows = conn.execute(sql, tuple(params)).fetchall()
    return [dict(r) for r in rows]


def _insert_analysis_job(
    conn: Any,
    *,
    status: str,
    input_hash: str,
    day: str,
    from_ts: Optional[int],
    to_ts: Optional[int],
    limit_rows: int,
    item_max_created_at: int,
    input_count: int,
    cache_hit: bool,
) -> int:
    now_ms = _now_ms()
    cur = conn.execute(
        """
        INSERT INTO analysis_jobs (
            status, input_hash, day, from_ts, to_ts, limit_rows, item_max_created_at,
            input_count, cache_hit, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            status,
            input_hash,
            day,
            from_ts,
            to_ts,
            limit_rows,
            item_max_created_at,
            input_count,
            1 if cache_hit else 0,
            now_ms,
            now_ms,
        ),
    )
    return int(cur.lastrowid)


def _prune_analysis_history(conn: Any) -> None:
    """Keep terminal analysis history bounded without touching active work.

    Jobs are also used as a best-effort cache.  Retaining the newest terminal
    rows keeps recent cache reuse intact while allowing older keys to be
    recomputed instead of letting payloads grow the per-user database forever.
    The latest run rows are retained for the history endpoint; destructive
    data operations still clear all derived state through ``clear_derived``.
    """
    conn.execute(
        """
        DELETE FROM analysis_jobs
        WHERE status IN (?, ?)
          AND id NOT IN (
              SELECT id
              FROM analysis_jobs
              WHERE status IN (?, ?)
              ORDER BY id DESC
              LIMIT ?
          )
        """,
        (JOB_COMPLETED, JOB_FAILED, JOB_COMPLETED, JOB_FAILED,
         max(1, int(MAX_ANALYSIS_JOB_HISTORY))),
    )
    conn.execute(
        """
        DELETE FROM analysis_runs
        WHERE id NOT IN (
            SELECT id
            FROM analysis_runs
            ORDER BY id DESC
            LIMIT ?
        )
        """,
        (max(1, int(MAX_ANALYSIS_RUN_HISTORY)),),
    )


def _update_analysis_job(
    conn: Any,
    job_id: int,
    *,
    status: str,
    error: Optional[str] = None,
    result_payload: Optional[Dict[str, Any]] = None,
    metrics_json: Optional[Dict[str, Any]] = None,
    duration_ms: Optional[int] = None,
    started_at: Optional[int] = None,
    finished_at: Optional[int] = None,
) -> None:
    now_ms = _now_ms()
    conn.execute(
        """
        UPDATE analysis_jobs
        SET status = ?,
            error = ?,
            result_payload = COALESCE(?, result_payload),
            metrics_json = COALESCE(?, metrics_json),
            duration_ms = COALESCE(?, duration_ms),
            started_at = COALESCE(?, started_at),
            finished_at = COALESCE(?, finished_at),
            updated_at = ?
        WHERE id = ?
        """,
        (
            status,
            error,
            _as_json(result_payload) if result_payload is not None else None,
            _as_json(metrics_json) if metrics_json is not None else None,
            duration_ms,
            started_at,
            finished_at,
            now_ms,
            job_id,
        ),
    )
    if status in {JOB_COMPLETED, JOB_FAILED}:
        _prune_analysis_history(conn)


def _recover_interrupted_analysis_jobs() -> None:
    """Called only during startup while this process owns the database lock."""
    recovered_at = _now_ms()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            UPDATE analysis_jobs
            SET status = ?, error = ?, finished_at = ?, updated_at = ?
            WHERE status IN (?, ?)
            """,
            (JOB_FAILED, "Analysis was interrupted before this service start; run it again.",
             recovered_at, recovered_at, JOB_QUEUED, JOB_RUNNING),
        )
        _prune_analysis_history(conn)


class AnalysisUnavailableError(RuntimeError):
    """Expected optional-inference failure; never carries raw model exceptions."""


def _run_lsj_pipeline(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {
            "input_count": 0,
            "category_counts": {},
            "sentiment_counts": {},
            "comparison_count": 0,
            "sentiment_count": 0,
            "polarity_count": 0,
            "negative_ratio": None,
            "avg_sentiment": None,
            "repeat_ratio": None,
            "quick_evaluation": None,
            "full_report": None,
        }

    execution = _execute_lsj_pipeline(rows)
    if not execution.get("ok"):
        raise AnalysisUnavailableError("Experimental analysis is unavailable.")

    df3 = execution["df3"]
    # Scores and adjacent comparisons must describe the original input sequence.
    # Broken adapter output is an internal failure, not incomplete measurements.
    try:
        aligned = (type(execution.get("input_count")) is int
                   and execution["input_count"] == len(rows) and len(df3) == len(rows)
                   and df3["id"].tolist() == [row["id"] for row in rows]
                   and df3["ts"].tolist() == [row["ts"] for row in rows])
    except Exception:
        aligned = False
    if not aligned:
        raise RuntimeError("Pipeline record alignment changed")
    evaluator = execution["evaluator"]
    quick = evaluator.quick_evaluate(df3)
    report = evaluator.evaluate(df3, detailed=False).to_dict()

    category_norm = df3["category"].fillna("other").astype(str)
    similarities: List[float] = []
    polarities: List[float] = []
    sentiment_counts: Dict[str, int] = {}
    for index, row in enumerate(df3.to_dict("records")):
        similarity = finite_metric(row.get("similarity"), 0, 1)
        if (index > 0 and similarity is not None
                and ("similarity_valid" not in row or row["similarity_valid"] is True)):
            similarities.append(similarity)
        sentiment = row.get("sentiment")
        label = sentiment.strip().lower() if isinstance(sentiment, str) else None
        if (label not in {"positive", "neutral", "negative"}
                or ("sentiment_valid" in row and row["sentiment_valid"] is not True)):
            continue
        # Only the metric with missing measurements loses observations; category
        # counts above retain the complete input, including the first record.
        key = label.title()
        sentiment_counts[key] = sentiment_counts.get(key, 0) + 1
        polarity = finite_metric(row.get("polarity"), -1, 1)
        if polarity is not None:
            polarities.append(polarity)
    sentiment_count = sum(sentiment_counts.values())
    negative_ratio = sentiment_counts.get("Negative", 0) / sentiment_count if sentiment_count else None
    avg_sentiment = math.fsum(polarities) / len(polarities) if polarities else None
    repeat_ratio = (sum(value >= DEFAULT_REPEAT_THRESHOLD for value in similarities) / len(similarities)
                    if similarities else None)

    category_counts = {
        str(k): int(v) for k, v in category_norm.value_counts().to_dict().items()
    }
    return {
        "input_count": len(rows),
        "category_counts": category_counts,
        "sentiment_counts": sentiment_counts,
        "comparison_count": len(similarities),
        "sentiment_count": sentiment_count,
        "polarity_count": len(polarities),
        "negative_ratio": negative_ratio,
        "avg_sentiment": avg_sentiment,
        "repeat_ratio": repeat_ratio,
        "quick_evaluation": quick,
        "full_report": report,
        "pipeline_warning": None,
    }


def _get_job_row(conn: Any, job_id: int) -> Optional[Dict[str, Any]]:
    # Python integers are unbounded, but SQLite INTEGER primary keys are not.
    # An unrepresentable identifier cannot name a stored job.
    if not -(2**63) <= job_id <= 2**63 - 1:
        return None
    row = conn.execute(
        "SELECT * FROM analysis_jobs WHERE id = ? LIMIT 1",
        (job_id,),
    ).fetchone()
    if row is None:
        return None
    data = dict(row)
    _validate_stored_analysis(data)
    for key in ("result_payload", "metrics_json"):
        data[key] = _read_stored_analysis(data.get(key))
    data["cache_hit"] = bool(data.get("cache_hit", 0))
    return data


def insert_items(items: Iterable[IngestItem], *, connection=None, preserve_text: bool = False) -> Tuple[int, int]:
    inserted = 0
    duplicates = 0
    sql = """
        INSERT INTO items (
            url, title, text, ts, source, lang, channel, author, tags, meta,
            url_hash, content_hash, created_at
        ) VALUES (
            :url, :title, :text, :ts, :source, :lang, :channel, :author, :tags, :meta,
            :url_hash, :content_hash, :created_at
        ) ON CONFLICT(url_hash) DO NOTHING
    """
    with (get_conn() if connection is None else nullcontext(connection)) as conn:
        if connection is None:
            conn.execute("BEGIN IMMEDIATE")
        pending_embeddings: List[Tuple[int, Optional[str], Optional[str]]] = []
        use_batch_embed = _upsert_embedding is _DEFAULT_UPSERT_EMBEDDING
        for item in items:
            row = _row_from_item(item, preserve_text=True) if preserve_text else _row_from_item(item)
            cur = conn.execute(sql, row)
            if cur.rowcount == 1:
                inserted += 1
                item_id = int(cur.lastrowid)
                if use_batch_embed:
                    pending_embeddings.append((item_id, row.get("title"), row.get("text")))
                else:
                    _upsert_embedding(
                        conn, item_id, row.get("title"), row.get("text")
                    )
                if not preserve_text and str(row["source"]) == "plugin" and item_id > 0:
                    upsert_page_visit(
                        conn,
                        item_id=item_id,
                        visited_at=int(row["ts"]),
                        active_dwell_ms=0,
                        source="plugin",
                        now_ms=int(row["created_at"]),
                    )
            else:
                duplicates += 1
        if pending_embeddings:
            _upsert_embeddings_batch(conn, pending_embeddings)
    return inserted, duplicates


# 以下函数用于辅助“后端->逻辑”的接口实现
def _stored_analysis_conflict() -> HTTPException:
    return HTTPException(status_code=409, detail={
        "code": "stored_analysis_invalid", "message": "Stored analysis data is invalid.",
    })


def _validate_stored_analysis(value: Any) -> None:
    try:
        validate_analysis_value(value)
    except InvalidStoredAnalysis:
        raise _stored_analysis_conflict() from None


def _read_stored_analysis(value: Any) -> Any:
    try:
        return load_analysis_json(value)
    except InvalidStoredAnalysis:
        raise _stored_analysis_conflict() from None


def _load_analysis_cache(value: Any) -> Dict[str, Any]:
    """Invalid stored caches are recomputed; their historical rows stay intact."""
    try:
        payload = load_analysis_json(value)
        return payload if isinstance(payload, dict) else {}
    except InvalidStoredAnalysis:
        return {}


def _valid_visualization_cache(
    payload: Dict[str, Any], *, from_ts: int, to_ts: int, limit_rows: int,
    input_count: int, available_count: int, tz_offset_minutes: Optional[int] = None,
) -> bool:
    return _check_visualization_cache(
        payload,
        from_ts=from_ts,
        to_ts=to_ts,
        limit_rows=limit_rows,
        input_count=input_count,
        available_count=available_count,
        tz_offset_minutes=tz_offset_minutes,
        min_vis_records=MIN_VIS_RECORDS,
        max_ingest_ts=MAX_INGEST_TS,
        category_alias_map=CATEGORY_ALIAS_MAP,
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    with process_ownership(db.DB_PATH):
        GLOBAL_PAIRING.clear()
        _app.state.security = LocalSecurity.load(db.DB_PATH)
        _app.state.operation_lock = asyncio.Lock()
        _app.state.analysis_lock = asyncio.Lock()
        _app.state.nutrition_lock = asyncio.Lock()
        _app.state.request_slots = asyncio.Semaphore(4)
        _app.state.pairing_slots = asyncio.Semaphore(2)
        _app.state.export_slots = asyncio.Semaphore(2)
        work_owner = WorkOwner()
        _app.state.work_owner = work_owner
        init_db(_schema_path())
        _recover_interrupted_analysis_jobs()
        try:
            yield
        finally:
            # Uvicorn may end lifespan immediately after cancelling requests.
            # Retain the OS database lock until their actual workers finish.
            try:
                await work_owner.drain()
            finally:
                GLOBAL_PAIRING.clear()
                close_search_sidecar(db.DB_PATH)
                close_nutrition_sidecar(db.DB_PATH)
                close_curation_sidecar(db.DB_PATH)


app = FastAPI(
    title="Information Diet Manager",
    version="0.6.0",
    lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
)

@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request, exc: RequestValidationError):
    # Do not echo page text, invalid JSON values or exception contexts from a request.
    details = [{"type": error["type"], "loc": error["loc"], "msg": error["msg"]}
               for error in exc.errors()]
    return Response(json.dumps({"detail": details}, ensure_ascii=True),
                    status_code=422, media_type="application/json")


app.add_middleware(LocalAccessMiddleware)
install_data_routes(app, insert_items)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/session")
def session(request: Request):
    return {"role": request.scope["idm_role"]}


from .routers import (
    analysis as analysis_router,
    enterprise as enterprise_router,
    exports as exports_router,
    include_all_routers,
    ingestion as ingestion_router,
    items as items_router,
    nutrition as nutrition_router,
    pairing as pairing_router,
)

# Backwards-compatible module-level re-exports for direct imports & test monkeypatches
_collect_sync = ingestion_router._collect_sync
_collect_batch_sync = ingestion_router._collect_batch_sync
_collect_visit_sync = ingestion_router._collect_visit_sync
_collect_feed_sync = ingestion_router._collect_feed_sync
_import_items_sync = ingestion_router._import_items_sync
collect = ingestion_router.collect
collect_batch = ingestion_router.collect_batch
collect_visit = ingestion_router.collect_visit
collect_feed = ingestion_router.collect_feed
import_items = ingestion_router.import_items

_read_stored_item_json = items_router._read_stored_item_json
_validate_filter_text = items_router._validate_filter_text
_build_items_filter = items_router._build_items_filter
_list_items_sync = items_router._list_items_sync
_ranked_search_items_sync = items_router._ranked_search_items_sync
_similar_items_sync = items_router._similar_items_sync
_update_item_curation_sync = items_router._update_item_curation_sync
list_items = items_router.list_items
ranked_search_items = items_router.ranked_search_items
similar_items = items_router.similar_items
update_item_curation = items_router.update_item_curation

_global_statistics = analysis_router._global_statistics
_analyze_history_sync = analysis_router._analyze_history_sync
_failed_analysis_response = analysis_router._failed_analysis_response
_require_analysis_revision = analysis_router._require_analysis_revision
_run_full_analysis_snapshot = analysis_router._run_full_analysis_snapshot
_get_analyze_job_sync = analysis_router._get_analyze_job_sync
_get_analyze_result_sync = analysis_router._get_analyze_result_sync
_dashboard_visualization_snapshot = analysis_router._dashboard_visualization_snapshot
_inference_status_sync = analysis_router._inference_status_sync
_reindex_embeddings_sync = analysis_router._reindex_embeddings_sync
run_analysis = analysis_router.run_analysis
analyze_history = analysis_router.analyze_history
run_full_analysis = analysis_router.run_full_analysis
get_analyze_job = analysis_router.get_analyze_job
get_analyze_result = analysis_router.get_analyze_result
dashboard_summary = analysis_router.dashboard_summary
dashboard_visualization = analysis_router.dashboard_visualization
inference_status = analysis_router.inference_status
reindex_embeddings = analysis_router.reindex_embeddings

request_extension_pairing = pairing_router.request_extension_pairing
claim_extension_pairing = pairing_router.claim_extension_pairing
list_pending_pairings = pairing_router.list_pending_pairings
approve_extension_pairing = pairing_router.approve_extension_pairing
reject_extension_pairing = pairing_router.reject_extension_pairing
exchange_desktop_bootstrap = pairing_router.exchange_desktop_bootstrap

_dashboard_attention_sync = nutrition_router._dashboard_attention_sync
_dashboard_cognitive_metabolism_sync = nutrition_router._dashboard_cognitive_metabolism_sync
dashboard_attention = nutrition_router.dashboard_attention
dashboard_cognitive_metabolism = nutrition_router.dashboard_cognitive_metabolism
update_diet_mode = nutrition_router.update_diet_mode
read_diet_pulse = nutrition_router.read_diet_pulse
read_nutrition_config = nutrition_router.read_nutrition_config
update_nutrition_config = nutrition_router.update_nutrition_config
run_item_nutrition = nutrition_router.run_item_nutrition
run_batch_nutrition = nutrition_router.run_batch_nutrition

export_lsj = exports_router.export_lsj
export_lsj_training = exports_router.export_lsj_training

_models_status_sync = enterprise_router._models_status_sync
_diagnostics_bundle_sync = enterprise_router._diagnostics_bundle_sync
models_status = enterprise_router.models_status
diagnostics_bundle = enterprise_router.diagnostics_bundle

include_all_routers(app)


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/index.html", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/vite.svg", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/favicon.svg", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
def serve_root_ui(request: Request) -> Response:
    res = serve_ui_asset(request.url.path)
    if res is None:
        raise HTTPException(status_code=404, detail="Not Found")
    return res


@app.api_route("/assets/{asset_name}", methods=["GET", "HEAD"], include_in_schema=False)
def serve_bundle_asset(asset_name: str) -> Response:
    res = serve_ui_asset(f"/assets/{asset_name}")
    if res is None:
        raise HTTPException(status_code=404, detail="Not Found")
    return res


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000, proxy_headers=False)
