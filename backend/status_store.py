"""Canonical STATUS writes inside the submission business transaction."""

from sqlalchemy import Connection, text

from status import TransportStatusEvent


def _insert_event(conn: Connection, event: TransportStatusEvent, fields: dict) -> int:
    trip = conn.scalar(text("""
        INSERT INTO transport_trips (source, trip_reference)
        VALUES (:source, :trip_reference)
        ON CONFLICT (source, trip_reference) DO NOTHING RETURNING id
    """), fields)
    if trip is None:
        trip = conn.execute(text("""
            SELECT id FROM transport_trips WHERE source=:source AND trip_reference=:trip_reference
        """), fields).scalar_one()
    key = conn.execute(text("""
        INSERT INTO transport_status_events
            (source, trip_id, event_id, event_type, event_time, shipment_number, supplier_duns, plant_code)
        VALUES (:source, :trip, :event_id, :event_type, :event_time, :shipment_number, :supplier_duns, :plant_code)
        RETURNING id
    """), fields | {"trip": trip}).scalar_one()
    if event.order_references:
        conn.execute(text("""
            INSERT INTO status_order_references (status_event_id, position, order_number, order_source)
            VALUES (:key, :position, :order_number, :order_source)
        """), [
            ref.model_dump() | {"key": key, "position": index}
            for index, ref in enumerate(event.order_references)
        ])
    return key


def store_event(conn: Connection, event: TransportStatusEvent) -> tuple[str, int | None]:
    fields = event.model_dump(exclude={"order_references", "message_id", "type"})
    envelope = {"source": event.source, "message_id": event.message_id}
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:source))"), envelope)
    message = conn.execute(text("""
        SELECT id, status_event_id FROM logical_messages
        WHERE source=:source AND message_type='STATUS' AND message_id=:message_id
    """), envelope).one_or_none()
    existing = conn.execute(text("""
        SELECT e.id, e.source, e.event_id, t.trip_reference, e.event_type, e.event_time,
               e.shipment_number, e.supplier_duns, e.plant_code
        FROM transport_status_events e JOIN transport_trips t ON e.trip_id=t.id
        WHERE e.source=:source AND e.event_id=:event_id
    """), fields).mappings().one_or_none()
    if message and (not existing or existing["id"] != message.status_event_id):
        return "message_conflict", None

    if existing:
        facts = dict(existing)
        key = facts.pop("id")
        refs = conn.execute(text("""
            SELECT order_number, order_source FROM status_order_references WHERE status_event_id=:key
        """), {"key": key})
        asserted = {(ref.order_number, ref.order_source) for ref in event.order_references}
        if fields != facts or asserted != set(refs):
            return ("message_conflict" if message else "event_conflict"), None
        if message:
            return "duplicate", message.id
    else:
        key = _insert_event(conn, event, fields)

    mapping = conn.execute(text("""
        INSERT INTO logical_messages (source, message_type, message_id, status_event_id)
        VALUES (:source, 'STATUS', :message_id, :key) RETURNING id
    """), envelope | {"key": key}).scalar_one()
    return ("duplicate" if existing else "created"), mapping
