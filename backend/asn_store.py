"""Canonical ASN writes inside the submission business transaction."""

from sqlalchemy import Connection, text

from asn import DespatchAdvice, DespatchAdviceLine


def _facts(line: DespatchAdviceLine) -> dict:
    ref = line.order_reference
    return {
        "part_number": line.part_number, "quantity": line.quantity, "unit": line.unit,
        "order_number": ref.order_number if ref else None,
        "order_source": ref.order_source if ref else None,
        "order_line_number": ref.line_number if ref else None,
    }


def _insert(conn: Connection, fields: dict, lines: dict[str, dict]) -> int:
    key = conn.execute(text("""
        INSERT INTO despatch_advices
            (source, advice_number, supplier_code, plant_code, dispatch_date,
             shipment_number, delivery_number, delivery_note_number, supplier_duns)
        VALUES (:source, :advice_number, :supplier_code, :plant_code, :dispatch_date,
                :shipment_number, :delivery_number, :delivery_note_number, :supplier_duns)
        RETURNING id
    """), fields).scalar_one()
    conn.execute(text("""
        INSERT INTO despatch_advice_lines
            (asn_id, position, line_number, part_number, quantity, unit,
             order_number, order_source, order_line_number)
        VALUES (:key, :position, :number, :part_number, :quantity, :unit,
                :order_number, :order_source, :order_line_number)
    """), [
        facts | {"key": key, "position": position, "number": number}
        for position, (number, facts) in enumerate(lines.items())
    ])
    return key


def store_advice(conn: Connection, advice: DespatchAdvice) -> tuple[str, int | None]:
    fields = advice.model_dump(exclude={"lines", "type", "message_id"})
    lines = {line.line_number: _facts(line) for line in advice.lines}
    envelope = {"source": advice.source, "message_id": advice.message_id}
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:source))"), envelope)
    message = conn.execute(text("""
        SELECT id, asn_id FROM logical_messages
        WHERE source=:source AND message_type='ASN' AND message_id=:message_id
    """), envelope).one_or_none()
    existing = conn.execute(text("""
        SELECT id, source, advice_number, supplier_code, plant_code, dispatch_date,
               shipment_number, delivery_number, delivery_note_number, supplier_duns
        FROM despatch_advices WHERE source=:source AND advice_number=:advice_number
    """), fields).mappings().one_or_none()
    if message and (not existing or existing["id"] != message.asn_id):
        return "message_conflict", None

    if existing:
        header = dict(existing)
        key = header.pop("id")
        rows = conn.execute(text("""
            SELECT line_number, part_number, quantity, unit, order_number, order_source, order_line_number
            FROM despatch_advice_lines WHERE asn_id=:key
        """), {"key": key}).mappings()
        stored = {}
        for row in rows:
            facts = dict(row)
            number = facts.pop("line_number")
            stored[number] = facts
        if fields != header or lines != stored:
            return ("message_conflict" if message else "advice_conflict"), None
        if message:
            return "duplicate", message.id
    else:
        key = _insert(conn, fields, lines)

    mapping = conn.execute(text("""
        INSERT INTO logical_messages (source, message_type, message_id, asn_id)
        VALUES (:source, 'ASN', :message_id, :key) RETURNING id
    """), envelope | {"key": key}).scalar_one()
    return ("duplicate" if existing else "created"), mapping
