"""Analysis orchestration, visualization snapshot, inference status, and embedding reindex routes."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from ..analysis_json import load_analysis_json, validate_analysis_value
from ..models import MAX_INGEST_TS
from ..owned_work import run_owned_sync

router = APIRouter(tags=["analysis"])

DEFAULT_VIS_DAYS = 7
_UNCHECKED_SIG: Any = object()


def _app():
    from .. import app as app_module

    return app_module


def _global_statistics(*, force: bool, backfill_limit: int, record_run: bool) -> Dict[str, Any]:
    """Whole-library page counts, never windowed model scores.

    stats_daily is a compatibility projection only: old releases wrote arbitrary
    analysis windows there. Only explicitly versioned global run payloads can
    be reused, and all state/count/cache reads share a short write transaction.
    """
    api = _app()
    day = api.datetime.now(api.timezone.utc).date().isoformat()
    with api.get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        item_state = api._item_dataset_state(conn)
        max_created_at = int(item_state["max_created_at"])
        data_version = api._stable_hash_payload(item_state)
        existing = conn.execute(
            "SELECT payload FROM analysis_runs WHERE day = ? ORDER BY id DESC LIMIT 1",
            (day,),
        ).fetchone()
        payload = None
        if not force and existing is not None:
            candidate = api._load_analysis_cache(existing["payload"])
            if api.valid_global_statistics_cache(
                candidate, day=day, data_version=data_version, total_count=item_state["total_count"],
            ):
                payload = {**candidate, "cached": True, "embeddings_backfilled": 0}

        if payload is None:
            backfilled = api._backfill_missing_embeddings(conn, limit=backfill_limit) if backfill_limit > 0 else 0
            content = conn.execute(
                "SELECT COUNT(*) AS measured, COUNT(DISTINCT content_hash) AS distinct_count "
                "FROM items WHERE content_hash IS NOT NULL AND content_hash != ''"
            ).fetchone()
            sample_count = int(content["measured"])
            repeat_ratio = ((sample_count - int(content["distinct_count"])) / sample_count
                            if sample_count else None)
            channel_rows = conn.execute("SELECT channel, COUNT(*) AS cnt FROM items GROUP BY channel").fetchall()
            channel_counts = {key: 0 for key in api.CHANNEL_CANONICAL_KEYS}
            for row in channel_rows:
                channel_counts[api._canonicalize_channel_key(row["channel"])] += int(row["cnt"])
            payload = {
                "day": day,
                "total_count": int(item_state["total_count"]),
                "channel_counts": channel_counts,
                "repeat_ratio": repeat_ratio,
                "repeat_sample_count": sample_count,
                "repeat_metric": "duplicate_normalized_content_hash_fraction",
                "negative_ratio": None,
                "avg_sentiment": None,
                "generated_at": api._now_ms(),
                "cached": False,
                "embeddings_backfilled": backfilled,
                "statistics_scope": "all_saved_pages",
                "statistics_version": 1,
                "data_version": data_version,
            }

        # Rewrite even a cache hit: this repairs old/mixed daily projections
        # without ever interpreting them as trustworthy global statistics.
        conn.execute(
            """
            INSERT INTO stats_daily (
                day, total_count, channel_counts, repeat_ratio, negative_ratio,
                avg_sentiment, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(day) DO UPDATE SET
                total_count=excluded.total_count,
                channel_counts=excluded.channel_counts,
                repeat_ratio=excluded.repeat_ratio,
                negative_ratio=excluded.negative_ratio,
                avg_sentiment=excluded.avg_sentiment,
                updated_at=excluded.updated_at
            """,
            (
                day,
                payload["total_count"],
                api._as_json(payload["channel_counts"]),
                payload["repeat_ratio"],
                None,
                None,
                payload["generated_at"],
                payload["generated_at"],
            ),
        )
        if record_run or not payload["cached"]:
            conn.execute(
                """
                INSERT INTO analysis_runs (
                    day, total_count, channel_counts, repeat_ratio, negative_ratio, avg_sentiment,
                    payload, cached, item_max_created_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (day, payload["total_count"], api._as_json(payload["channel_counts"]), payload["repeat_ratio"],
                 None, None, api._as_json(payload), int(payload["cached"]), max_created_at, api._now_ms()),
            )
        api._prune_analysis_history(conn)
    if payload.get("embeddings_backfilled", 0) > 0:
        api.invalidate_vector_cache(api.db.DB_PATH)
    return payload


@router.post("/analyze/run")
async def run_analysis(
    force: bool = Query(False),
    backfill_limit: int = Query(2000, ge=0, le=20000),
) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(api._global_statistics, force=force, backfill_limit=backfill_limit, record_run=True)


def _analyze_history_sync(*, limit: int) -> Dict[str, Any]:
    api = _app()
    with api.get_conn() as conn:
        conn.execute("BEGIN")
        total = conn.execute("SELECT COUNT(*) AS cnt FROM analysis_runs").fetchone()["cnt"]
        rows = conn.execute(
            """
            SELECT id, day, total_count, channel_counts, repeat_ratio, negative_ratio, avg_sentiment,
                   cached, item_max_created_at, created_at
            FROM analysis_runs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    runs: List[Dict[str, Any]] = []
    for row in rows:
        run = dict(row)
        api._validate_stored_analysis(run)
        run["channel_counts"] = api._read_stored_analysis(run.get("channel_counts"))
        run["cached"] = bool(run.get("cached", 0))
        runs.append(run)
    return {"total": int(total), "returned": len(runs), "runs": runs}


@router.get("/analyze/history")
async def analyze_history(limit: int = Query(20, ge=1, le=200)) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(api._analyze_history_sync, limit=limit)


@router.post("/analyze/run_full")
async def run_full_analysis(
    force: bool = Query(False),
    from_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    to_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    limit_rows: int = Query(5000, ge=1, le=50000),
) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(
        api._run_full_analysis_snapshot, force=force, from_ts=from_ts,
        to_ts=to_ts, limit_rows=limit_rows,
    )


def _failed_analysis_response(conn, job_id, started_mono, input_count, status, message):
    api = _app()
    duration = api._elapsed_ms(started_mono)
    api._update_analysis_job(
        conn, job_id, status=api.JOB_FAILED, error=message,
        metrics_json={"cache_hit": False, "input_count": input_count, "duration_ms": duration},
        duration_ms=duration, finished_at=api._now_ms(),
    )
    # Returning lets the connection commit the failed job.
    return JSONResponse(status_code=status, content={"job_id": job_id, "status": api.JOB_FAILED, "detail": message})


def _require_analysis_revision(
    conn: Any,
    expected: Dict[str, Any],
    *,
    job_id: Optional[int] = None,
    expected_curation_sig: Any = _UNCHECKED_SIG,
    expected_onnx_sig: Any = _UNCHECKED_SIG,
) -> None:
    api = _app()
    actual = dict(conn.execute("SELECT database_id, revision FROM items_revision WHERE singleton = 1").fetchone())
    job = None if job_id is None else conn.execute("SELECT status FROM analysis_jobs WHERE id = ?", (job_id,)).fetchone()
    job_inactive = job_id is not None and (job is None or job["status"] != api.JOB_RUNNING)
    curation_changed = (
        expected_curation_sig is not _UNCHECKED_SIG
        and api.curation_category_signature(api.db.DB_PATH) != expected_curation_sig
    )
    onnx_changed = (
        expected_onnx_sig is not _UNCHECKED_SIG
        and api.active_onnx_analysis_signature(api.db.DB_PATH) != expected_onnx_sig
    )
    if actual != expected or job_inactive or curation_changed or onnx_changed:
        if job_id is not None:
            # A delete/restore may already have removed this job: UPDATE never
            # recreates it. Direct external updates can leave it present; finish
            # that job before raising so it cannot remain RUNNING indefinitely.
            api._update_analysis_job(conn, job_id, status=api.JOB_FAILED,
                                     error="analysis snapshot expired", finished_at=api._now_ms())
            conn.commit()
        raise HTTPException(409, detail={
            "code": "analysis_snapshot_expired",
            "message": "Records changed during analysis; run analysis again.",
        })


def _run_full_analysis_snapshot(*, force, from_ts, to_ts, limit_rows):
    api = _app()
    if from_ts is not None and to_ts is not None and from_ts > to_ts:
        raise HTTPException(
            status_code=400, detail="from_ts cannot be greater than to_ts"
        )
    day = api.datetime.now(api.timezone.utc).date().isoformat()
    with api.get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        item_state = api._item_dataset_state(conn)
        revision = {key: item_state[key] for key in ("database_id", "revision")}
        max_created_at = int(item_state["max_created_at"])
        rows = api._load_items_for_analysis(
            conn, from_ts=from_ts, to_ts=to_ts, limit_rows=limit_rows
        )
        input_count = len(rows)
        job_key = {
            "day": day,
            "from_ts": from_ts,
            "to_ts": to_ts,
            "limit_rows": limit_rows,
            "mode": "run_full",
            "schema_version": 2,
            "dataset": item_state,
        }
        onnx_sig = api.active_onnx_analysis_signature(api.db.DB_PATH)
        if onnx_sig is not None:
            job_key["onnx_models"] = onnx_sig
        curation_sig = api.curation_category_signature(api.db.DB_PATH)
        if curation_sig is not None:
            job_key["curation_sig"] = curation_sig
        input_hash = api._stable_hash_payload(job_key)

        if not force:
            cached = conn.execute(
                """
                SELECT id, result_payload FROM analysis_jobs
                WHERE input_hash = ? AND item_max_created_at = ? AND status = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (input_hash, max_created_at, api.JOB_COMPLETED),
            ).fetchone()
            cached_payload = api._load_analysis_cache(cached["result_payload"]) if cached else {}
            if cached and api.valid_full_analysis_cache(
                cached_payload, day=day, from_ts=from_ts, to_ts=to_ts,
                limit_rows=limit_rows, input_count=input_count,
            ):
                reused_from_job_id = int(cached["id"])
                job_id = api._insert_analysis_job(
                    conn,
                    status=api.JOB_COMPLETED,
                    input_hash=input_hash,
                    day=day,
                    from_ts=from_ts,
                    to_ts=to_ts,
                    limit_rows=limit_rows,
                    item_max_created_at=max_created_at,
                    input_count=input_count,
                    cache_hit=True,
                )
                api._update_analysis_job(
                    conn,
                    job_id,
                    status=api.JOB_COMPLETED,
                    result_payload={
                        **cached_payload,
                        "experimental": True,
                        "experimental_notice": api.EXPERIMENTAL_ANALYSIS_NOTICE,
                    },
                    metrics_json={
                        "cache_reuse_from_job_id": int(cached["id"]),
                        "input_count": input_count,
                        "cache_hit": True,
                    },
                    duration_ms=0,
                    started_at=api._now_ms(),
                    finished_at=api._now_ms(),
                )
                return {
                    "job_id": job_id,
                    "status": api.JOB_COMPLETED,
                    "cached": True,
                    "reused_from_job_id": reused_from_job_id,
                    "result": {
                        **cached_payload,
                        "experimental": True,
                        "experimental_notice": api.EXPERIMENTAL_ANALYSIS_NOTICE,
                    },
                }
        job_id = api._insert_analysis_job(
            conn,
            status=api.JOB_QUEUED,
            input_hash=input_hash,
            day=day,
            from_ts=from_ts,
            to_ts=to_ts,
            limit_rows=limit_rows,
            item_max_created_at=max_created_at,
            input_count=input_count,
            cache_hit=False,
        )
        started_at = api._now_ms()
        started_mono = api.time.monotonic()
        api._update_analysis_job(
            conn,
            job_id,
            status=api.JOB_RUNNING,
            started_at=started_at,
        )

    # Inference owns no SQLite connection or data-operation lock. Inserts can
    # proceed; destructive changes invalidate this snapshot before publication.
    failure = None
    try:
        pipeline = api._run_lsj_pipeline(rows)
        now_ms = api._now_ms()

        channel_counts: Dict[str, int] = {}
        for r in rows:
            key = api._canonicalize_channel_key(r.get("channel"))
            channel_counts[key] = channel_counts.get(key, 0) + 1
        channel_counts = api._normalize_channel_counts(channel_counts) or {
            key: 0 for key in api.CHANNEL_CANONICAL_KEYS
        }

        # Windowed experimental metrics belong only to their run/job.
        # stats_daily is reserved for whole-library basic page statistics.
        payload = {
            "day": day,
            "statistics_scope": "analysis_window",
            "statistics_version": 2,
            "experimental": True,
            "experimental_notice": api.EXPERIMENTAL_ANALYSIS_NOTICE,
            "analysis_status": "ready" if input_count else "empty",
            "repeat_metric": "legacy_adjacent_text_similarity_threshold_fraction",
            "window": {"from_ts": from_ts, "to_ts": to_ts, "limit_rows": limit_rows,
                       "input_count": input_count},
            "total_count": int(pipeline["input_count"]),
            "channel_counts": channel_counts,
            "category_counts": pipeline["category_counts"],
            "sentiment_counts": pipeline["sentiment_counts"],
            "comparison_count": pipeline["comparison_count"],
            "sentiment_count": pipeline["sentiment_count"],
            "polarity_count": pipeline["polarity_count"],
            "repeat_ratio": pipeline["repeat_ratio"],
            "negative_ratio": pipeline["negative_ratio"],
            "avg_sentiment": pipeline["avg_sentiment"],
            "quick_evaluation": pipeline["quick_evaluation"],
            "full_report": pipeline["full_report"],
            "pipeline_warning": pipeline.get("pipeline_warning"),
            "generated_at": now_ms,
            "cached": False,
        }
    except api.AnalysisUnavailableError:
        failure = (503, "Experimental analysis is unavailable; check the local analysis dependencies and configuration.")
    except ValueError:
        failure = (422, "Legacy scoring lacks complete valid measurements; use /dashboard/visualization for partial statistics.")
    except Exception:
        failure = (500, "Legacy analysis failed; no valid result was produced.")

    with api.get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        api._require_analysis_revision(
            conn,
            revision,
            job_id=job_id,
            expected_curation_sig=curation_sig,
            expected_onnx_sig=onnx_sig,
        )
        if failure is not None:
            return api._failed_analysis_response(conn, job_id, started_mono, input_count, *failure)
        conn.execute("SAVEPOINT legacy_analysis_result")
        try:
            # Newly published reports must satisfy the same finite, UTF-8 and
            # depth contract as historical reads. Fail inside the savepoint.
            validate_analysis_value(payload)
            conn.execute(
                """
                INSERT INTO analysis_runs (
                    day, total_count, channel_counts, repeat_ratio, negative_ratio, avg_sentiment,
                    payload, cached, item_max_created_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    day,
                    int(pipeline["input_count"]),
                    api._as_json(channel_counts),
                    payload["repeat_ratio"],
                    payload["negative_ratio"],
                    payload["avg_sentiment"],
                    # Reject non-finite legacy reports inside the savepoint;
                    # never persist a completed job with invalid JSON numbers.
                    json.dumps(payload, ensure_ascii=False, allow_nan=False),
                    0,
                    max_created_at,
                    now_ms,
                ),
            )
            duration_ms = api._elapsed_ms(started_mono)
            api._update_analysis_job(
                conn,
                job_id,
                status=api.JOB_COMPLETED,
                result_payload=payload,
                metrics_json={
                    "cache_hit": False,
                    "input_count": input_count,
                    "duration_ms": duration_ms,
                },
                duration_ms=duration_ms,
                finished_at=api._now_ms(),
            )
            conn.execute("RELEASE legacy_analysis_result")
            return {
                "job_id": job_id,
                "status": api.JOB_COMPLETED,
                "cached": False,
                "result": payload,
            }
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK TO legacy_analysis_result")
                conn.execute("RELEASE legacy_analysis_result")
            else:
                # A whole-transaction rollback removes the savepoint and
                # releases the writer; another change may now own this data.
                conn.execute("BEGIN IMMEDIATE")
                api._require_analysis_revision(
                    conn,
                    revision,
                    job_id=job_id,
                    expected_curation_sig=curation_sig,
                    expected_onnx_sig=onnx_sig,
                )
            return api._failed_analysis_response(
                conn, job_id, started_mono, input_count, 500,
                "Legacy analysis failed; no valid result was produced.",
            )


def _get_analyze_job_sync(*, job_id: int) -> Dict[str, Any]:
    api = _app()
    with api.get_conn() as conn:
        row = api._get_job_row(conn, job_id)
    if row is None:
        raise HTTPException(status_code=404, detail="job not found")
    return row


@router.get("/analyze/jobs/{job_id}")
async def get_analyze_job(job_id: int) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(api._get_analyze_job_sync, job_id=job_id)


def _get_analyze_result_sync(*, job_id: int) -> Dict[str, Any]:
    api = _app()
    with api.get_conn() as conn:
        row = api._get_job_row(conn, job_id)
    if row is None:
        raise HTTPException(status_code=404, detail="job not found")
    if row.get("status") != api.JOB_COMPLETED:
        raise HTTPException(
            status_code=409, detail=f"job not completed: {row.get('status')}"
        )
    return {
        "job_id": row["id"],
        "status": row["status"],
        "result": row.get("result_payload"),
        "metrics": row.get("metrics_json"),
        "cache_hit": row.get("cache_hit"),
    }


@router.get("/analyze/result/{job_id}")
async def get_analyze_result(job_id: int) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(api._get_analyze_result_sync, job_id=job_id)


@router.get("/dashboard/summary")
async def dashboard_summary() -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(api._global_statistics, force=False, backfill_limit=2000, record_run=False)


@router.get("/dashboard/visualization")
async def dashboard_visualization(
    days: int = Query(DEFAULT_VIS_DAYS, ge=1, le=90),
    from_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    to_ts: Optional[int] = Query(None, ge=0, le=MAX_INGEST_TS),
    limit_rows: int = Query(5000, ge=1, le=50000),
    force: bool = Query(False),
    tz_offset_minutes: Optional[int] = Query(None, ge=-840, le=840),
) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(
        api._dashboard_visualization_snapshot, days=days, from_ts=from_ts,
        to_ts=to_ts, limit_rows=limit_rows, force=force,
        tz_offset_minutes=tz_offset_minutes,
    )


def _dashboard_visualization_snapshot(*, days, from_ts, to_ts, limit_rows, force, tz_offset_minutes=None):
    api = _app()
    if from_ts is not None and to_ts is not None and from_ts > to_ts:
        raise HTTPException(
            status_code=400, detail="from_ts cannot be greater than to_ts"
        )

    now_ms = api._now_ms()
    resolved_to_ts = to_ts if to_ts is not None else now_ms
    resolved_from_ts = (
        from_ts
        if from_ts is not None
        else max(0, resolved_to_ts - days * 24 * 60 * 60 * 1000)
    )
    if resolved_from_ts > resolved_to_ts:
        raise HTTPException(400, detail="from_ts cannot be greater than the resolved to_ts")

    day = api.datetime.now(api.timezone.utc).date().isoformat()
    with api.get_conn() as conn:
        # Keep the coverage count and selected rows in the same read snapshot.
        conn.execute("BEGIN")
        available_count = conn.execute(
            "SELECT COUNT(*) FROM items WHERE ts >= ? AND ts <= ?",
            (resolved_from_ts, resolved_to_ts),
        ).fetchone()[0]
        item_state = conn.execute(
            "SELECT COALESCE(MAX(created_at), 0) AS max_created_at, COALESCE(MAX(id), 0) AS max_id FROM items"
        ).fetchone()
        revision = dict(conn.execute("SELECT database_id, revision FROM items_revision WHERE singleton = 1").fetchone())
        max_created_at = int(item_state["max_created_at"] or 0)
        rows = api._load_items_for_analysis(
            conn,
            from_ts=resolved_from_ts,
            to_ts=resolved_to_ts,
            limit_rows=limit_rows,
        )
        input_count = len(rows)
        resolved_offset = 0 if tz_offset_minutes is None else int(tz_offset_minutes)
        job_key = {
            "days": days,
            "from_ts": resolved_from_ts,
            "to_ts": resolved_to_ts,
            "limit_rows": limit_rows,
            "mode": "dashboard_visualization",
            "schema_version": 3,
            "data_revision": revision,
            "max_id": int(item_state["max_id"]),
        }
        if resolved_offset != 0:
            job_key["tz_offset_minutes"] = resolved_offset
        onnx_sig = api.active_onnx_analysis_signature(api.db.DB_PATH)
        if onnx_sig is not None:
            job_key["onnx_models"] = onnx_sig
        curation_sig = api.curation_category_signature(api.db.DB_PATH)
        if curation_sig is not None:
            job_key["curation_sig"] = curation_sig
        input_hash = api._stable_hash_payload(job_key)

    # Release the read snapshot before writing job/cache metadata.
    with api.get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        api._require_analysis_revision(
            conn,
            revision,
            expected_curation_sig=curation_sig,
            expected_onnx_sig=onnx_sig,
        )
        if not force:
            cached = conn.execute(
                """
                SELECT id, result_payload FROM analysis_jobs
                WHERE input_hash = ? AND item_max_created_at = ? AND status = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (input_hash, max_created_at, api.JOB_COMPLETED),
            ).fetchone()
            if cached:
                cached_payload = api._load_analysis_cache(cached["result_payload"])
                if api._valid_visualization_cache(
                    cached_payload, from_ts=resolved_from_ts, to_ts=resolved_to_ts,
                    limit_rows=limit_rows, input_count=input_count, available_count=int(available_count),
                    tz_offset_minutes=resolved_offset,
                ):
                    reused_from_job_id = int(cached["id"])
                    return {
                        **cached_payload,
                        "cached": True,
                        "reused_from_job_id": reused_from_job_id,
                    }

        job_id = api._insert_analysis_job(
            conn,
            status=api.JOB_RUNNING,
            input_hash=input_hash,
            day=day,
            from_ts=resolved_from_ts,
            to_ts=resolved_to_ts,
            limit_rows=limit_rows,
            item_max_created_at=max_created_at,
            input_count=input_count,
            cache_hit=False,
        )

    # Optional inference must not hold SQLite's writer lock and block collection
    # or deletion. Destructive changes invalidate the result before publication.
    started_at = api._now_ms()
    started_mono = api.time.monotonic()
    payload = api._build_visualization_result(
        rows,
        from_ts=resolved_from_ts,
        to_ts=resolved_to_ts,
        limit_rows=limit_rows,
        tz_offset_minutes=resolved_offset,
    )
    payload["window"]["available_count"] = int(available_count)
    payload["window"]["truncated"] = available_count > len(rows)
    payload["cached"] = False
    with api.get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        api._require_analysis_revision(
            conn,
            revision,
            job_id=job_id,
            expected_curation_sig=curation_sig,
            expected_onnx_sig=onnx_sig,
        )
        conn.execute("SAVEPOINT visualization_result")
        try:
            # Validate the persisted JSON representation: hourly keys are
            # integers in metrics and have always become strings on the wire.
            # Keep serialization and partial write effects in one boundary.
            payload = load_analysis_json(json.dumps(payload, ensure_ascii=False, allow_nan=False))
            is_failed = payload["analysis_status"] in {"failed", "unavailable"}
            api._update_analysis_job(
                conn,
                job_id,
                status=api.JOB_FAILED if is_failed else api.JOB_COMPLETED,
                error=(payload.get("pipeline_warning") or "visualization analysis failed") if is_failed else None,
                result_payload=payload,
                metrics_json={
                    "input_count": input_count,
                    "cache_hit": False,
                    "mode": "dashboard_visualization",
                    "pipeline_warning": payload.get("pipeline_warning"),
                },
                duration_ms=api._elapsed_ms(started_mono),
                started_at=started_at,
                finished_at=api._now_ms(),
            )
            conn.execute("RELEASE visualization_result")
            return payload
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK TO visualization_result")
                conn.execute("RELEASE visualization_result")
            else:
                # SQLite can abort the entire transaction (including its
                # savepoints). Reacquire and recheck before recording failure.
                conn.execute("BEGIN IMMEDIATE")
                api._require_analysis_revision(
                    conn,
                    revision,
                    job_id=job_id,
                    expected_curation_sig=curation_sig,
                    expected_onnx_sig=onnx_sig,
                )
            return api._failed_analysis_response(
                conn, job_id, started_mono, input_count, 500,
                "Visualization analysis failed; no valid result was produced.",
            )


def _inference_status_sync() -> Dict[str, Any]:
    api = _app()
    with api.get_conn() as conn:
        return api.get_inference_status(conn, api.db.DB_PATH)


@router.get("/inference/status")
async def inference_status() -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(api._inference_status_sync)


def _reindex_embeddings_sync(*, force: bool, limit: int) -> Dict[str, Any]:
    api = _app()
    active_model, active_dim, tier = api.active_embedding_spec(api.db.DB_PATH)
    now_ms = api._now_ms()
    with api.get_conn() as conn:
        conn.execute("BEGIN")
        if force:
            raw_rows = conn.execute(
                """
                SELECT id, title, text
                FROM items
                ORDER BY id ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        else:
            raw_rows = conn.execute(
                """
                SELECT i.id, i.title, i.text
                FROM items AS i
                LEFT JOIN embeddings AS e ON e.item_id = i.id
                WHERE e.item_id IS NULL OR e.model IS NOT ? OR e.dim IS NOT ? OR e.vector IS NULL
                ORDER BY i.id ASC
                LIMIT ?
                """,
                (active_model, active_dim, limit),
            ).fetchall()
        rows = [(int(r["id"]), r["title"], r["text"]) for r in raw_rows]

    reindexed = 0
    model_changed = False
    chunk_size = 128
    for start in range(0, len(rows), chunk_size):
        chunk = rows[start : start + chunk_size]
        inputs = [api._embedding_input_text(title, text) for _id, title, text in chunk]
        # Compute embeddings outside any write transaction so reads and ingestion remain unblocked.
        vecs, model_id, dim = api.embed_texts(inputs, db_path=api.db.DB_PATH)
        if (model_id, dim) != (active_model, active_dim):
            model_changed = True
        chunk_ids = [item_id for item_id, _t, _b in chunk]
        placeholders = ",".join("?" for _ in chunk_ids)
        with api.get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing_by_id = {
                int(er["id"]): (er["title"], er["text"])
                for er in conn.execute(
                    f"SELECT id, title, text FROM items WHERE id IN ({placeholders})",
                    tuple(chunk_ids),
                ).fetchall()
            }
            params = [
                (item_id, api._vector_to_blob(vec), None, model_id, dim, now_ms)
                for (item_id, title, text), vec in zip(chunk, vecs)
                if existing_by_id.get(item_id) == (title, text)
            ]
            if params:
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
                reindexed += len(params)

    if model_changed:
        active_model, active_dim, tier = api.active_embedding_spec(api.db.DB_PATH)

    with api.get_conn() as conn:
        conn.execute("BEGIN")
        remaining = int(
            conn.execute(
                """
                SELECT COUNT(*)
                FROM items AS i
                LEFT JOIN embeddings AS e ON e.item_id = i.id
                WHERE e.item_id IS NULL OR e.model IS NOT ? OR e.dim IS NOT ? OR e.vector IS NULL
                """,
                (active_model, active_dim),
            ).fetchone()[0]
        )
    api.invalidate_vector_cache(api.db.DB_PATH)
    return {
        "reindexed": reindexed,
        "remaining": remaining,
        "model": active_model,
        "dim": active_dim,
        "backend": tier,
        "model_changed": model_changed,
    }


@router.post("/embeddings/reindex")
async def reindex_embeddings(
    force: bool = Query(False),
    limit: int = Query(5000, ge=1, le=50000),
) -> Dict[str, Any]:
    api = _app()
    return await run_owned_sync(api._reindex_embeddings_sync, force=force, limit=limit)
