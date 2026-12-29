"""Synchronous batch orchestration and persisted outcome queries."""

import json
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from batch_input import MAX_BATCH_BYTES, scan_batch
from csv_input import VERSION as CSV_VERSION, scan_csv
from persistence import store_artifact, submit_t1
from message_input import MAX_MESSAGE_BYTES


class BatchBusy(Exception):
    pass


@contextmanager
def batch_lock(engine: Engine) -> Iterator[Connection]:
    # The two-int session key is disjoint from the single bigint issuer keys.
    with engine.connect() as conn:
        try:
            with conn.begin():
                if not conn.scalar(text("SELECT pg_try_advisory_lock(6006, 1)")):
                    raise BatchBusy
        except BatchBusy:
            raise
        except BaseException:
            conn.invalidate()
            raise
        try:
            yield conn
        finally:
            # A pooled connection must never be returned holding the lock.
            if not conn.invalidated:
                try:
                    with conn.begin():
                        conn.scalar(text("SELECT pg_advisory_unlock(6006, 1)"))
                except BaseException:
                    conn.invalidate()
                    raise


def _summary(conn: Connection, key: int) -> dict | None:
    rows = conn.execute(text("""
        SELECT b.*, encode(a.digest, 'hex') AS sha256,
               coalesce(s.status, 'validation_error') AS outcome, count(i.position) AS n
        FROM batch_imports b JOIN source_artifacts a ON a.id=b.artifact_id
        LEFT JOIN batch_items i ON i.batch_id=b.id
        LEFT JOIN submissions s ON s.id=i.submission_id
        WHERE b.id=:key GROUP BY b.id, a.digest, s.status
    """), {"key": key}).mappings().all()
    if not rows:
        return None
    result = dict(rows[0])
    del result["outcome"], result["n"]
    counts = dict.fromkeys(("created", "duplicate", "validation_error", "parse_error",
                            "conflict", "failed", "pending"), 0)
    for row in rows:
        counts[row.outcome] = row.n
    counts["unattempted"] = (result["item_count"] or 0) - sum(counts.values())
    return result | {"counts": counts}


def get_batch(engine: Engine, key: int) -> dict | None:
    with engine.connect() as conn:
        return _summary(conn, key)


def get_items(engine: Engine, key: int, limit: int, offset: int) -> list[dict] | None:
    with engine.connect() as conn:
        if not conn.scalar(text("SELECT id FROM batch_imports WHERE id=:key"), {"key": key}):
            return None
        rows = conn.execute(text("""
            SELECT i.position, i.submission_id, coalesce(s.status, 'validation_error') AS status,
                   coalesce(s.issues, jsonb_build_array(i.issue)) AS issues
            FROM batch_items i LEFT JOIN submissions s ON s.id=i.submission_id
            WHERE i.batch_id=:key ORDER BY i.position LIMIT :limit OFFSET :offset
        """), {"key": key, "limit": limit, "offset": offset}).mappings()
        return [dict(row) for row in rows]


def _finish(conn: Connection, key: int, status: str, error: str | None = None) -> None:
    issues = [{"code": error, "location": []}] if error else []
    conn.execute(text("""
        UPDATE batch_imports SET status=:status, issues=CAST(:issues AS jsonb),
            completed_at=clock_timestamp()
        WHERE id=:key AND completed_at IS NULL
    """), {"status": status, "key": key, "issues": json.dumps(issues)})


def _process(conn: Connection, key: int, raw: bytes, *, csv: bool) -> dict:
    batch = scan_csv(raw) if csv else scan_batch(raw)
    with conn.begin():
        conn.execute(text("""
            UPDATE batch_imports SET item_count=:count, status='processing' WHERE id=:key
        """), {"key": key, "count": batch.count})
        if batch.error:
            _finish(conn, key, "failed", batch.error)
            return _summary(conn, key)

    for position, item in enumerate(batch.items):
        if len(item) > MAX_MESSAGE_BYTES:
            issue = {"code": "message_too_large", "location": [position]}
            with conn.begin():
                conn.execute(text("""
                    INSERT INTO batch_items (batch_id, position, issue)
                    VALUES (:key, :pos, CAST(:issue AS jsonb))
                """), {"key": key, "pos": position, "issue": json.dumps(issue)})
        else:
            submit_t1(conn, item, batch_item=(key, position))

    with conn.begin():
        counts = _summary(conn, key)["counts"]
        successes = counts["created"] + counts["duplicate"]
        status = "completed" if successes == batch.count else "partial" if successes else "failed"
        _finish(conn, key, status)
        return _summary(conn, key)


def submit_batch(engine: Engine, raw: bytes, *, csv: bool = False) -> dict:
    if len(raw) > MAX_BATCH_BYTES:
        raise ValueError("batch_too_large")
    with batch_lock(engine) as conn:
        with conn.begin():
            artifact = store_artifact(conn, raw)
            key = conn.execute(text("""
                INSERT INTO batch_imports (artifact_id, format, adapter_version)
                VALUES (:artifact, :format, :version) RETURNING id
            """), {"artifact": artifact, "format": "csv" if csv else "json",
                  "version": CSV_VERSION if csv else "t1.json.v1"}).scalar_one()
        try:
            return _process(conn, key, raw, csv=csv)
        except Exception as error:
            try:
                with conn.begin():
                    _finish(conn, key, "failed", "processing_failed")
            except SQLAlchemyError:
                error.add_note(f"Could not record failure for batch {key}")
            raise
