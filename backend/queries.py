"""Read persisted evidence without rerunning processing."""

from sqlalchemy import Engine, text


def get_submission(engine: Engine, key: int) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT s.id, s.status, s.created_at, s.completed_at, s.issues, s.changes,
                   s.artifact_id, encode(a.digest, 'hex') AS sha256,
                   s.ingestion_type, s.logical_message_id, m.source, m.message_type, m.message_id,
                   m.order_id, m.status_event_id, m.asn_id
            FROM submissions s
            JOIN source_artifacts a ON a.id = s.artifact_id
            LEFT JOIN logical_messages m ON m.id = s.logical_message_id
            WHERE s.id = :key
        """), {"key": key}).mappings().one_or_none()
        return dict(row) if row else None


def get_order(engine: Engine, key: int) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT o.id, o.source, o.order_number, o.supplier_code, o.plant_code,
                   o.dispatch_date, o.created_at, m.message_id, m.message_type,
                   s.logical_message_id, s.id AS submission_id, s.artifact_id
            FROM transport_orders o
            JOIN logical_messages m ON m.order_id = o.id
            JOIN submissions s ON s.logical_message_id = m.id AND s.status = 'created'
            WHERE o.id = :key
        """), {"key": key}).mappings().one_or_none()
        if row is None:
            return None
        lines = conn.execute(text("""
            SELECT line_number, part_number FROM transport_order_lines
            WHERE order_id = :key ORDER BY id
        """), {"key": key}).mappings()
        return dict(row) | {"lines": [dict(line) for line in lines]}


def get_artifact(engine: Engine, key: int) -> bytes | None:
    with engine.connect() as conn:
        return conn.scalar(text("SELECT raw FROM source_artifacts WHERE id = :key"), {"key": key})


_EVENT_SELECT = """
    SELECT e.id, e.event_id, e.event_type, e.event_time, e.created_at, e.source,
           e.trip_id, t.trip_reference, e.shipment_number, e.supplier_duns, e.plant_code,
           m.message_id, m.message_type, m.id AS logical_message_id,
           s.id AS submission_id, s.created_at AS received_at, s.artifact_id
    FROM transport_status_events e
    JOIN transport_trips t ON e.trip_id = t.id
    JOIN logical_messages m ON m.status_event_id = e.id
    JOIN submissions s ON s.logical_message_id = m.id AND s.status = 'created'
"""


def get_event(engine: Engine, key: int) -> dict | None:
    with engine.connect() as conn:
        event = conn.execute(text(_EVENT_SELECT + " WHERE e.id=:key"), {"key": key}).mappings().one_or_none()
        if event is None:
            return None
        refs = conn.execute(text("""
            SELECT order_number, order_source FROM status_order_references
            WHERE status_event_id=:key ORDER BY position
        """), {"key": key}).mappings()
        return dict(event) | {"order_references": [dict(ref) for ref in refs]}


def get_trip(engine: Engine, key: int, limit: int = 50, offset: int = 0) -> dict | None:
    with engine.connect() as conn:
        trip = conn.execute(text("""
            SELECT id, source, trip_reference, created_at,
                   (SELECT count(*) FROM transport_status_events WHERE trip_id=:key) AS total
            FROM transport_trips WHERE id=:key
        """), {"key": key}).mappings().one_or_none()
        if trip is None:
            return None
        events = conn.execute(text(_EVENT_SELECT + """
            WHERE e.trip_id=:key ORDER BY e.event_time, e.id
            LIMIT :limit OFFSET :offset
        """), {"key": key, "limit": limit, "offset": offset}).mappings()
        return dict(trip) | {"limit": limit, "offset": offset, "events": [dict(event) for event in events]}


def get_advice(engine: Engine, key: int) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT a.id, a.created_at, a.source, a.advice_number, a.supplier_code, a.plant_code,
                   a.dispatch_date, a.shipment_number, a.delivery_number, a.delivery_note_number,
                   a.supplier_duns, m.message_id, m.message_type, m.id AS logical_message_id,
                   s.id AS submission_id, s.artifact_id
            FROM despatch_advices a
            JOIN logical_messages m ON m.asn_id = a.id
            JOIN submissions s ON s.logical_message_id = m.id AND s.status = 'created'
            WHERE a.id=:key
        """), {"key": key}).mappings().one_or_none()
        if row is None:
            return None
        lines = conn.execute(text("""
            SELECT line_number, part_number, CAST(quantity AS text) AS quantity, unit,
                   CASE WHEN order_number IS NOT NULL THEN json_build_object(
                       'order_number', order_number, 'order_source', order_source,
                       'line_number', order_line_number
                   ) END AS order_reference
            FROM despatch_advice_lines WHERE asn_id=:key ORDER BY position
        """), {"key": key}).mappings()
        return dict(row) | {"lines": [dict(line) for line in lines]}
