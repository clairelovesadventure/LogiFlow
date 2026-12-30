"""Explicit order publication and current versus historical Gold projections."""

from dataclasses import asdict

from sqlalchemy import Connection, Engine, text

from asn import process_asn
from csv_input import VERSION as CSV_VERSION, scan_csv
from matching_store import lock_matching
from message_input import MAX_MESSAGE_BYTES
from silver_queries import EXACT_VERSION, VERIFIED, page
from t1 import process_t1

POLICY_VERSION = "publication.v1"

# The same column list defines the stored snapshot and its currentness test.
_FIELDS = (
    "asn_id", "asn_line_number", "asn_position", "order_id", "order_line_number",
    "part_number", "quantity", "unit", "decision_id", "rule_version", "policy_version",
    "source_submission_id", "source_artifact_id", "target_submission_id", "target_artifact_id",
)
_COLUMNS = ", ".join(_FIELDS)
_SAME = " AND ".join(f"p.{name}=e.{name}" for name in _FIELDS)

# Scope diagnostics by assertion or observation. Only VERIFIED can authorize a
# relationship. Count creators before filtering to reject ambiguous provenance.
_ORIGIN_SCOPE = """
, candidates AS (
    SELECT * FROM checked WHERE asn_id IS NOT NULL AND ({assertions})
), origins AS (
    SELECT c.*, s.ingestion_type, s.issues, s.completed_at,
           m.source, m.message_id, m.message_type,
           count(*) OVER (PARTITION BY c.asn_id, c.order_id) AS creator_count
    FROM creators c JOIN submissions s ON s.id=c.submission_id
    JOIN logical_messages m ON m.id=s.logical_message_id
    WHERE {orders} OR c.asn_id IN (SELECT asn_id FROM candidates)
)
"""

_ORIGINS = VERIFIED + _ORIGIN_SCOPE.format(
    assertions="order_id=:key OR observed_order_id=:key", orders="c.order_id=:key",
)
# Limit both creator validation and the SQL comparison to this batch of open lines.
_BATCH_ORIGINS = VERIFIED + _ORIGIN_SCOPE.format(
    assertions="""(asn_id, asn_line_number, order_id) IN (
        SELECT asn_id, asn_line_number, order_id FROM published_despatch_facts
        WHERE id=ANY(CAST(:ids AS bigint[])) AND superseded_at IS NULL
    )""",
    orders="c.order_id IN (SELECT order_id FROM candidates)",
)

# Validate the original bytes before JSONB can collapse duplicate keys. Stream
# one document per creator, retaining only the IDs for the set-based queries.
_INPUTS = """
SELECT c.submission_id, c.ingestion_type, s.changes, a.raw, o.order_number, i.batch_id, i.position
FROM origins c JOIN submissions s ON s.id=c.submission_id
JOIN source_artifacts a ON a.id=s.artifact_id
LEFT JOIN transport_orders o ON o.id=c.order_id
LEFT JOIN batch_items i ON i.submission_id=c.submission_id
WHERE c.creator_count=1 AND c.completed_at IS NOT NULL AND c.issues='[]'::jsonb
  AND c.ingestion_type=c.message_type AND octet_length(a.raw) BETWEEN 1 AND :max_bytes
"""


def _valid_document(kind: str, raw: bytes, order_number: str | None, changes: list) -> bool:
    if kind == "ASN":
        return process_asn(raw).advice is not None and changes == []
    if kind != "T1":
        return False
    result = process_t1(raw)
    if result.order is None or result.order.order_number != order_number:
        return False
    # JSON stores the location tuple as an array. Compare the entire sequence,
    # including the empty sequence when no normalization was performed.
    expected = [asdict(change) | {"location": list(change.location)} for change in result.changes]
    return changes == expected


def _valid_parent(conn: Connection, batch_id: int, position: int, child: bytes, *, publishing: bool) -> bool:
    # Only the single target T1 can have a batch parent. Keep the parent
    # stable through both writes, or use the current read's shared snapshot.
    query = """
        SELECT b.format, b.adapter_version, b.item_count,
               CASE WHEN b.format='csv' THEN a.raw END AS raw
        FROM batch_imports b JOIN source_artifacts a ON a.id=b.artifact_id
        WHERE b.id=:batch_id
    """
    if publishing:
        query += " FOR SHARE OF b, a"
    parent = conn.execute(text(query), {"batch_id": batch_id}).one_or_none()
    if parent is None:
        return False
    if parent.format == "json":
        return parent.adapter_version == "t1.json.v1"
    if parent.format != "csv" or parent.adapter_version != CSV_VERSION or parent.raw is None:
        return False
    replay = scan_csv(parent.raw)
    return (replay.error is None and replay.count == parent.item_count
            and 0 <= position < len(replay.items) and replay.items[position] == child)


def _verified_creators(conn: Connection, params: dict, *, publishing: bool, origins: str = _ORIGINS) -> list[int]:
    # Publication uses READ COMMITTED after waiting for the matching lock.
    # Hold the validated inputs stable until both transition statements finish.
    query = origins + _INPUTS + (" FOR SHARE OF s, a" if publishing else "")
    inputs = text(query).bindparams(max_bytes=MAX_MESSAGE_BYTES).execution_options(yield_per=16)
    with conn.execute(inputs, params) as rows:
        verified = []
        for row in rows:
            if not _valid_document(row.ingestion_type, row.raw, row.order_number, row.changes):
                continue
            if row.batch_id is not None and (
                row.ingestion_type != "T1" or not _valid_parent(
                    conn, row.batch_id, row.position, row.raw, publishing=publishing
                )
            ):
                continue
            verified.append(row.submission_id)
        return verified


_ELIGIBILITY = """
, documents AS MATERIALIZED (
    SELECT o.*, publication_document(a.raw) AS doc
    FROM origins o JOIN source_artifacts a ON a.id=o.artifact_id
    WHERE o.submission_id=ANY(CAST(:verified AS bigint[]))
), valid_origins AS (
    SELECT * FROM documents WHERE doc @> jsonb_build_object(
        'source', source, 'type', message_type, 'message_id', message_id
    )
), eligible AS (
    SELECT c.asn_id, c.asn_line_number, l.position AS asn_position,
           c.order_id, c.target_line_number AS order_line_number, l.part_number,
           l.quantity, l.unit, c.decision_id, c.rule_version, CAST(:policy AS text) AS policy_version,
           src.submission_id AS source_submission_id, src.artifact_id AS source_artifact_id,
           dst.submission_id AS target_submission_id, dst.artifact_id AS target_artifact_id
    FROM candidates c
    JOIN despatch_advice_lines l ON l.asn_id=c.asn_id AND l.line_number=c.asn_line_number
    JOIN valid_origins src ON src.asn_id=c.asn_id AND src.ingestion_type='ASN'
    JOIN valid_origins dst ON dst.order_id=c.order_id AND dst.ingestion_type='T1'
    JOIN despatch_advices a ON a.id=c.asn_id
    JOIN transport_orders o ON o.id=c.order_id
    CROSS JOIN LATERAL (SELECT src.doc->'lines'->l.position AS item) raw_line
    WHERE c.issue IS NULL {target_filter}
      AND src.doc @> jsonb_build_object('advice_number', a.advice_number,
          'supplier_code', a.supplier_code, 'plant_code', a.plant_code)
      AND item @> jsonb_build_object('line_number', l.line_number,
          'part_number', l.part_number, 'unit', l.unit, 'order_reference',
          jsonb_build_object('order_source', l.order_source, 'order_number', l.order_number,
                             'line_number', l.order_line_number))
      AND (item->>'quantity')::numeric=l.quantity
      AND dst.doc @> jsonb_build_object('supplier_code', o.supplier_code, 'plant_code', o.plant_code,
          'lines', jsonb_build_array(jsonb_build_object(
              'line_number', c.target_line_number, 'part_number', l.part_number)))
)
"""

_ELIGIBLE = _ORIGINS + _ELIGIBILITY.format(target_filter="AND c.order_id=:key")

# Retire first so the partial unique index also permits a changed target.
_RETIRE = text(_ELIGIBLE + f"""
UPDATE published_despatch_facts p SET superseded_at=clock_timestamp()
WHERE p.superseded_at IS NULL
  AND (p.order_id=:key OR EXISTS (
      SELECT FROM eligible e WHERE e.asn_id=p.asn_id AND e.asn_line_number=p.asn_line_number
  ))
  AND NOT EXISTS (SELECT FROM eligible e WHERE {_SAME})
""")

_PUBLISH = text(_ELIGIBLE + f"""
, added AS (
    INSERT INTO published_despatch_facts ({_COLUMNS})
    SELECT {_COLUMNS} FROM eligible e
    WHERE NOT EXISTS (SELECT FROM published_despatch_facts p
                      WHERE p.superseded_at IS NULL AND {_SAME})
    ORDER BY asn_id, asn_line_number RETURNING id
)
SELECT count(*) AS published, (SELECT count(*) FROM eligible)-count(*) AS unchanged,
       (SELECT count(*) FROM candidates)-(SELECT count(*) FROM eligible) AS excluded
FROM added
""")


def _params(key: int) -> dict:
    return {"key": key, "version": EXACT_VERSION, "policy": POLICY_VERSION}


def publish_order(engine: Engine, key: int) -> dict | None:
    with engine.begin() as conn:
        lock_matching(conn)
        params = _params(key)
        if conn.scalar(text("SELECT id FROM transport_orders WHERE id=:key FOR SHARE"), params) is None:
            return None
        params["verified"] = _verified_creators(conn, params, publishing=True)
        retired = conn.execute(_RETIRE, params).rowcount
        counts = conn.execute(_PUBLISH, params).mappings().one()
        return dict(counts) | {"superseded": retired}


# Cast before JSON serialization, never before aggregation.
_DISPLAY = ", ".join("quantity::text AS quantity" if k == "quantity" else k for k in _FIELDS)
_DISPLAY += ", id, published_at, superseded_at, actor"

_TRUSTED = f"""
, trusted AS (
    SELECT p.* FROM published_despatch_facts p JOIN eligible e ON {_SAME}
    WHERE p.superseded_at IS NULL
)
"""

_CURRENT = text(_ELIGIBLE + _TRUSTED + f"""
, facts AS (
    SELECT {_DISPLAY} FROM trusted
), totals AS (
    SELECT order_line_number, part_number, unit, sum(quantity)::text AS reported_despatched
    FROM trusted GROUP BY order_line_number, part_number, unit
)
SELECT id AS order_id, {page("facts", "id")},
       {page("totals", "order_line_number, part_number, unit")}
FROM transport_orders WHERE id=:key
""")

_COUNT_TRUSTED = text(_BATCH_ORIGINS + _ELIGIBILITY.format(target_filter="") + _TRUSTED
                      + "SELECT count(*) FROM trusted")


def version_counts(conn: Connection) -> dict:
    """Verify every open version within the caller's read-only snapshot."""
    retired = conn.scalar(text("SELECT count(*) FROM published_despatch_facts WHERE superseded_at IS NOT NULL"))
    open_ids = text("""
        SELECT id FROM published_despatch_facts WHERE superseded_at IS NULL ORDER BY order_id, id
    """).execution_options(yield_per=32)
    trusted = stale = 0
    with conn.execute(open_ids) as rows:
        for ids in rows.scalars().partitions(32):
            params = dict(ids=list(ids), version=EXACT_VERSION, policy=POLICY_VERSION)
            params["verified"] = _verified_creators(conn, params, publishing=False, origins=_BATCH_ORIGINS)
            count = conn.scalar(_COUNT_TRUSTED, params)
            trusted += count
            stale += len(ids) - count
    return dict(current_trusted_facts=trusted, stale_open_versions=stale, superseded_versions=retired)


_HISTORY = text(f"""
WITH origin AS (
    SELECT asn_id, asn_line_number FROM published_despatch_facts WHERE id=:key
), versions AS (
    SELECT {_DISPLAY} FROM published_despatch_facts JOIN origin USING (asn_id, asn_line_number)
), events AS (
    SELECT a.* FROM publication_audit a JOIN versions v ON v.id=a.publication_id
)
SELECT asn_id, asn_line_number, {page("versions", "id")}, {page("events", "id")} FROM origin
""")


def current_facts(engine: Engine, key: int, **paging: int) -> dict | None:
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        params = _params(key) | paging
        params["verified"] = _verified_creators(conn, params, publishing=False)
        row = conn.execute(_CURRENT, params).mappings().one_or_none()
    return dict(row) if row else None


def publication_history(engine: Engine, key: int, **paging: int) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(_HISTORY, {"key": key, **paging}).mappings().one_or_none()
    return dict(row) if row else None
