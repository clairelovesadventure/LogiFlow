"""Explicit order publication and current versus historical Gold projections."""

from sqlalchemy import Engine, text

from matching_store import lock_matching
from silver_queries import EXACT_VERSION, VERIFIED, page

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
_ELIGIBLE = VERIFIED + """
, candidates AS (
    SELECT * FROM checked WHERE asn_id IS NOT NULL AND (order_id=:key OR observed_order_id=:key)
), origins AS (
    SELECT c.*, s.ingestion_type, s.issues, s.completed_at, s.changes,
           m.source, m.message_id, m.message_type,
           count(*) OVER (PARTITION BY c.asn_id, c.order_id) AS creator_count
    FROM creators c JOIN submissions s ON s.id=c.submission_id
    JOIN logical_messages m ON m.id=s.logical_message_id
    WHERE c.order_id=:key OR c.asn_id IN (SELECT asn_id FROM candidates)
), documents AS MATERIALIZED (
    SELECT o.*, publication_document(a.raw) AS doc
    FROM origins o JOIN source_artifacts a ON a.id=o.artifact_id
    WHERE o.creator_count=1 AND o.completed_at IS NOT NULL AND o.issues='[]'::jsonb
      AND o.ingestion_type=o.message_type AND octet_length(a.raw) BETWEEN 1 AND 262144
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
    WHERE c.issue IS NULL AND c.order_id=:key
      AND src.doc @> jsonb_build_object('advice_number', a.advice_number,
          'supplier_code', a.supplier_code, 'plant_code', a.plant_code)
      AND item @> jsonb_build_object('line_number', l.line_number,
          'part_number', l.part_number, 'unit', l.unit, 'order_reference',
          jsonb_build_object('order_source', l.order_source, 'order_number', l.order_number,
                             'line_number', l.order_line_number))
      AND CASE WHEN jsonb_typeof(item->'quantity')='string'
                AND item->>'quantity' ~ '^[0-9]{1,12}([.][0-9]{1,6})?$'
               THEN (item->>'quantity')::numeric=l.quantity ELSE false END
      AND dst.doc @> jsonb_build_object('supplier_code', o.supplier_code, 'plant_code', o.plant_code,
          'lines', jsonb_build_array(jsonb_build_object(
              'line_number', c.target_line_number, 'part_number', l.part_number)))
      -- Preserve the authorized T1 trim by following its recorded before/after values.
      AND (dst.doc->>'order_number'=o.order_number OR (
          o.source='SYN-A' AND dst.changes @> jsonb_build_array(jsonb_build_object(
              'rule_version', 'SYN-A.order-trim.v1', 'before', dst.doc->>'order_number',
              'after', o.order_number, 'location', jsonb_build_array('order_number')))
      ))
)
"""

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
        if conn.scalar(text("SELECT id FROM transport_orders WHERE id=:key"), params) is None:
            return None
        retired = conn.execute(_RETIRE, params).rowcount
        counts = conn.execute(_PUBLISH, params).mappings().one()
        return dict(counts) | {"superseded": retired}


# Cast before JSON serialization, never before aggregation.
_DISPLAY = ", ".join("quantity::text AS quantity" if k == "quantity" else k for k in _FIELDS)
_DISPLAY += ", id, published_at, superseded_at, actor"

_CURRENT = text(_ELIGIBLE + f"""
, trusted AS (
    SELECT p.* FROM published_despatch_facts p JOIN eligible e ON {_SAME}
    WHERE p.superseded_at IS NULL
), facts AS (
    SELECT {_DISPLAY} FROM trusted
), totals AS (
    SELECT order_line_number, part_number, unit, sum(quantity)::text AS reported_despatched
    FROM trusted GROUP BY order_line_number, part_number, unit
)
SELECT id AS order_id, {page("facts", "id")},
       {page("totals", "order_line_number, part_number, unit")}
FROM transport_orders WHERE id=:key
""")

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
    with engine.connect() as conn:
        row = conn.execute(_CURRENT, _params(key) | paging).mappings().one_or_none()
    return dict(row) if row else None


def publication_history(engine: Engine, key: int, **paging: int) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(_HISTORY, {"key": key, **paging}).mappings().one_or_none()
    return dict(row) if row else None
