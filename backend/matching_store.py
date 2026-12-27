"""Transactional matching over stored canonical references."""

import json

from sqlalchemy import Connection, Engine, text

from matching import RULE_VERSION, Order, Reference, match


def lock_matching(conn: Connection) -> None:
    # Two-int namespace, distinct from batch (6006, 1) and bigint issuer locks.
    conn.execute(text("SELECT pg_advisory_xact_lock(6010, 1)"))


_OBSERVATIONS = """
    WITH refs AS (
        SELECT 'STATUS' AS kind, r.status_event_id, r.position AS reference_position,
               NULL::bigint AS asn_id, NULL::text AS asn_line_number,
               r.order_source, r.order_number, NULL::text AS order_line_number,
               e.plant_code, NULL::text AS supplier_code, NULL::text AS part_number
        FROM status_order_references r
        JOIN transport_status_events e ON e.id=r.status_event_id
        UNION ALL
        SELECT 'ASN', NULL, NULL, l.asn_id, l.line_number,
               l.order_source, l.order_number, l.order_line_number,
               a.plant_code, a.supplier_code, l.part_number
        FROM despatch_advice_lines l
        JOIN despatch_advices a ON a.id=l.asn_id
    )
    SELECT r.*, o.id AS order_id, o.source, o.order_number AS number,
           o.plant_code AS plant, o.supplier_code AS supplier,
           t.line_number, t.part_number AS part,
           d.outcome, d.reason, d.evidence, d.rule_version,
           d.target_order_id, d.target_line_number, d.conflict_order_id
    FROM refs r
    LEFT JOIN transport_orders o ON o.source=r.order_source AND o.order_number=r.order_number
    LEFT JOIN transport_order_lines t ON t.order_id=o.id AND t.line_number=r.order_line_number
    LEFT JOIN current_matching_decisions d ON d.kind=r.kind
        AND coalesce(d.status_event_id, d.asn_id)=coalesce(r.status_event_id, r.asn_id)
        AND coalesce(CAST(d.reference_position AS text), d.asn_line_number)
            =coalesce(CAST(r.reference_position AS text), r.asn_line_number)
"""


def _evaluate(conn: Connection, condition: str, params: dict) -> int:
    rows = conn.execute(text(_OBSERVATIONS + condition), params).mappings()
    writes = []
    for row in rows:
        ref = Reference(row.kind, row.order_source, row.order_number, row.plant_code,
                        row.order_line_number, row.supplier_code, row.part_number)
        order = None
        if row.order_id is not None:
            order = Order(row.source, row.number, row.plant, row.supplier, row.line_number, row.part)
        decision = match(ref, order)
        established = decision.outcome == "matched"
        facts = {
            "outcome": decision.outcome, "reason": decision.reason,
            "evidence": decision.evidence, "rule_version": RULE_VERSION,
            "target_order_id": row.order_id if established else None,
            "target_line_number": row.line_number if established else None,
            "conflict_order_id": row.order_id if decision.outcome == "conflict" else None,
        }
        if all(row[key] == value for key, value in facts.items()):
            continue
        writes.append({
            "kind": ref.kind, "event": row.status_event_id, "position": row.reference_position,
            "asn": row.asn_id, "line": row.asn_line_number,
            **facts, "evidence": json.dumps(decision.evidence),
        })
    if writes:
        conn.execute(text("""
            INSERT INTO matching_decisions
                (kind, status_event_id, reference_position, asn_id, asn_line_number,
                 target_order_id, target_line_number, conflict_order_id, outcome, reason, evidence, rule_version)
            VALUES (:kind, :event, :position, :asn, :line, :target_order_id, :target_line_number,
                    :conflict_order_id, :outcome, :reason, CAST(:evidence AS jsonb), :rule_version)
        """), writes)
    return len(writes)


def evaluate_created(conn: Connection, message_id: int) -> None:
    # Historical databases can still accept submissions before the additive migration.
    if conn.scalar(text("SELECT version_num FROM alembic_version")) in (
        "0004_ingestion_type", "0005_asn"
    ):
        return
    message = conn.execute(text("""
        SELECT order_id, status_event_id, asn_id FROM logical_messages WHERE id=:id
    """), {"id": message_id}).one()
    if message.order_id is not None:
        _evaluate(conn, " WHERE o.id=:id AND (d.outcome IS NULL OR d.outcome='pending')",
                  {"id": message.order_id})
    elif message.status_event_id is not None:
        _evaluate(conn, " WHERE r.status_event_id=:id", {"id": message.status_event_id})
    else:
        _evaluate(conn, " WHERE r.asn_id=:id", {"id": message.asn_id})


def backfill(engine: Engine) -> int:
    with engine.begin() as conn:
        lock_matching(conn)
        return _evaluate(conn, "", {})


if __name__ == "__main__":
    from database import database_engine

    print(f"Decisions added: {backfill(database_engine())}")
