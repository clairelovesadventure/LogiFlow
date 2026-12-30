"""Read-only Silver reconciliation over canonical ASN lines."""

from typing import Literal

from sqlalchemy import Engine, text

from silver_queries import EXACT_VERSION, TRIP, VERIFIED, page


# Order scope needs no STATUS evidence. Retain the asserted order for
# diagnostics even when a legacy decision points to a different target.
_ORDER_SCOPE = """
, orders AS (
    SELECT id FROM transport_orders {order_filter}
), links AS (
    SELECT c.asn_id, c.asn_line_number, c.decision_id, c.rule_version,
           c.target_line_number, c.observed_order_id, c.issue AS finding,
           s.submission_id, s.artifact_id, c.status_event_id, c.reference_position
    FROM checked c JOIN creators s ON s.asn_id=c.asn_id
    {link_filter}
)
"""

_ORDER = VERIFIED + _ORDER_SCOPE.format(
    order_filter="WHERE id=:key", link_filter="WHERE c.order_id=:key OR c.observed_order_id=:key",
)

# Keep NUMERIC until the last projection before JSON encoding. Neither the
# input magnitude bound nor a Python decimal context applies to the sum.
_ELIGIBLE = """
, eligible AS (
    SELECT x.observed_order_id AS order_id, x.target_line_number AS order_line_number,
           l.part_number, l.unit, l.quantity, x.asn_id, x.asn_line_number,
           x.decision_id, x.rule_version, x.submission_id, x.artifact_id
    FROM links x JOIN despatch_advice_lines l
      ON l.asn_id=x.asn_id AND l.line_number=x.asn_line_number
    WHERE x.finding IS NULL
)
"""

_GROUPS = """
, contributions AS (
    SELECT order_id, order_line_number, part_number, unit, quantity::text AS quantity,
           asn_id, asn_line_number, decision_id, rule_version, submission_id, artifact_id
    FROM eligible
), groups AS (
    SELECT order_id, order_line_number, part_number, unit,
           sum(quantity)::text AS reported_despatched,
           count(DISTINCT asn_id) AS asn_count, count(*) AS line_count
    FROM eligible GROUP BY order_id, order_line_number, part_number, unit
)
"""

_COVERAGE = """
, coverage AS (
    SELECT l.order_id, l.line_number AS order_line_number, count(g.unit) AS units
    FROM orders o JOIN transport_order_lines l ON l.order_id=o.id
    LEFT JOIN groups g ON g.order_id=l.order_id AND g.order_line_number=l.line_number
    GROUP BY l.order_id, l.line_number
)
"""

# All orders share the same eligibility and coverage as individual reads.
# Coverage needs only the group keys, without summing quantities.
ORDER_COVERAGE = _ORDER_SCOPE.format(order_filter="", link_filter="") + _ELIGIBLE + """
, groups AS (
    SELECT DISTINCT order_id, order_line_number, part_number, unit FROM eligible
)
""" + _COVERAGE

_TOTALS = _ELIGIBLE + _GROUPS + _COVERAGE + """
, findings AS (
    SELECT 'missing_comparison_evidence'::text AS code, NULL::bigint AS order_id,
           NULL::text AS order_line_number, NULL::bigint AS asn_id,
           NULL::text AS asn_line_number, NULL::bigint AS decision_id,
           NULL::text AS reason, NULL::bigint AS status_event_id, NULL::integer AS reference_position
    UNION ALL
    SELECT CASE WHEN units=0 THEN 'missing_despatch_evidence' ELSE 'unit_conversion_unavailable' END,
           order_id, order_line_number, NULL, NULL, NULL, NULL, NULL, NULL
    FROM coverage WHERE units<>1
    UNION ALL
    SELECT 'missing_despatch_evidence', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL
    WHERE NOT EXISTS (SELECT FROM coverage)
    UNION ALL
    SELECT CASE WHEN asn_id IS NULL THEN 'excluded_status_reference' ELSE 'excluded_contribution' END,
           observed_order_id, target_line_number, asn_id, asn_line_number, decision_id,
           finding, status_event_id, reference_position
    FROM links WHERE finding IS NOT NULL
)
SELECT id, (SELECT count(DISTINCT asn_id) FROM eligible) AS asn_count,
       (SELECT count(*) FROM eligible) AS line_count,
       (SELECT count(*) FROM coverage) AS order_line_count,
       (SELECT count(*) FROM coverage WHERE units>0) AS covered_order_line_count,
       {pages}
FROM {resource} WHERE id=:key
"""

_PAGES = ", ".join((
    page("groups", "order_id, order_line_number, part_number, unit"),
    page("contributions", "asn_id, asn_line_number"),
    page("findings", "code, order_id, order_line_number, asn_id, asn_line_number, status_event_id, reference_position"),
))
_QUERIES = {
    "order": text(_ORDER + _TOTALS.format(resource="transport_orders", pages=_PAGES)),
    "trip": text(TRIP + _TOTALS.format(resource="transport_trips", pages=_PAGES)),
}


def reconcile(engine: Engine, scope: Literal["order", "trip"], key: int, **paging: int) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(_QUERIES[scope], {"key": key, "version": EXACT_VERSION, **paging}).mappings().one_or_none()
    if row is None:
        return None
    # T1 and STATUS supply no comparison quantities. Even full line coverage
    # cannot prove fulfilment or physical receipt.
    return dict(row) | {
        "scope": scope, "planned": None, "promised": None, "received": None,
        "outcome": "insufficient_evidence",
    }
