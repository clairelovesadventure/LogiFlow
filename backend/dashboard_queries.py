"""Read persisted attempt outcomes and lineage without reprocessing source bytes."""

from collections import Counter
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import Engine, text

from publication import version_counts
from queries import submission_evidence
from ranking_store import current_counts
from reconciliation import ORDER_COVERAGE
from silver_queries import EXACT_VERSION, OWNERSHIP, VERIFIED


@contextmanager
def _snapshot(engine: Engine):
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        with conn.begin():
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            yield conn


def bronze(engine: Engine, reference_date: date) -> dict:
    end = reference_date + timedelta(days=1)
    start = end - timedelta(days=28)
    totals = Counter()
    daily = [Counter() for _ in range(28)]
    # Collapse older and later attempts into one extra group per status.
    with _snapshot(engine) as conn:
        rows = conn.execute(text("""
            SELECT CASE WHEN created_at >= :start AND created_at < :end
                        THEN (created_at AT TIME ZONE 'UTC')::date END AS day,
                   status, count(*) AS attempts
            FROM submissions GROUP BY 1, 2
        """), {"start": datetime.combine(start, time.min, UTC),
               "end": datetime.combine(end, time.min, UTC)})
        for day, status, attempts in rows:
            totals[status] += attempts
            if day is not None:
                daily[(day - start).days][status] = attempts

    def bucket(index: int, length: int) -> dict:
        counts = sum(daily[index:index + length], Counter())
        return dict(start_date=start + timedelta(days=index),
                    end_date_exclusive=start + timedelta(days=index + length),
                    counts=dict(counts, total=counts.total()))

    return dict(reference_date=reference_date, timezone="UTC", totals=dict(totals, total=totals.total()),
                activity=dict(days=[bucket(i, 1) for i in range(21, 28)],
                              weeks=[bucket(i, 7) for i in range(0, 28, 7)]))


def submissions(engine: Engine, *, limit: int, offset: int, submission_id: int | None,
                source: str | None, ingestion_type: str | None, outcome: str | None) -> dict:
    clauses = []
    params = {}
    if submission_id is not None:
        clauses.append("s.id = :id")
        params["id"] = submission_id
    if source is not None:
        clauses.append("strpos(lower(m.source), lower(:source)) > 0")
        params["source"] = source
    if ingestion_type == "unknown":
        clauses.append("s.ingestion_type IS NULL")
    elif ingestion_type is not None:
        clauses.append("s.ingestion_type = :route")
        params["route"] = ingestion_type
    if outcome is not None:
        clauses.append("s.status = :status")
        params["status"] = outcome

    relation = " FROM submissions s LEFT JOIN logical_messages m ON m.id = s.logical_message_id"
    if clauses:
        relation += " WHERE " + " AND ".join(clauses)
    with _snapshot(engine) as conn:
        total = conn.scalar(text("SELECT count(*)" + relation), params)
        items = conn.execute(text("""
            SELECT s.id, s.artifact_id, s.status AS outcome, s.ingestion_type,
                   s.created_at, s.completed_at, m.source, m.message_type, m.message_id
        """ + relation + " ORDER BY s.created_at DESC, s.id DESC LIMIT :limit OFFSET :offset"),
            dict(params, limit=limit, offset=offset)).mappings().all()
    return dict(total=total, limit=limit, offset=offset, items=items)


def detail(engine: Engine, key: int) -> dict | None:
    with _snapshot(engine) as conn:
        row = submission_evidence(conn, key, include_adapter=True)
    if row is not None:
        row["outcome"] = row.pop("status")
    return row


_SILVER = text(VERIFIED + OWNERSHIP.format(local="") + ORDER_COVERAGE + """
SELECT count(*) FILTER (WHERE issue IS NULL AND status_event_id IS NOT NULL) AS verified_status_references,
       count(*) FILTER (WHERE issue IS NULL AND asn_id IS NOT NULL) AS verified_asn_lines,
       count(*) FILTER (WHERE issue IS NOT NULL) AS unresolved_references,
       (SELECT count(*) FROM ownership WHERE trips > 1) AS cross_trip_conflict_orders,
       (SELECT count(DISTINCT o.id) FROM orders o LEFT JOIN coverage c ON c.order_id=o.id
        WHERE c.units IS NULL OR c.units=0) AS orders_missing_despatch_evidence
FROM checked
""")


def evidence(engine: Engine) -> dict:
    with _snapshot(engine) as conn:
        counts = conn.execute(_SILVER, {"version": EXACT_VERSION}).one()
        evaluations, ambiguous = current_counts(conn)
        gold = version_counts(conn)
    silver = dict(
        verified_status_references=counts.verified_status_references,
        verified_asn_lines=counts.verified_asn_lines,
        verified_relationships=counts.verified_status_references + counts.verified_asn_lines,
        unresolved_references=counts.unresolved_references,
        current_candidate_evaluations=evaluations,
        ambiguous_candidate_evaluations=ambiguous,
    )
    exceptions = dict(
        unresolved_references=counts.unresolved_references,
        ambiguous_candidate_evaluations=ambiguous,
        orders_missing_despatch_evidence=counts.orders_missing_despatch_evidence,
        cross_trip_conflict_orders=counts.cross_trip_conflict_orders,
    )
    return dict(silver=silver, gold=gold, exceptions=exceptions)
