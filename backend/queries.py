"""Read persisted evidence without rerunning processing."""

from sqlalchemy import Connection, Engine, text


def get_submission(engine: Engine, key: int) -> dict | None:
    with engine.connect() as conn:
        return submission_evidence(conn, key)


def submission_evidence(conn: Connection, key: int, *, include_adapter: bool = False) -> dict | None:
    adapter = ", b.format AS batch_format, b.adapter_version" if include_adapter else ""
    row = conn.execute(text(f"""
        SELECT s.id, s.status, s.created_at, s.completed_at, s.issues, s.changes,
               s.artifact_id, encode(a.digest, 'hex') AS sha256,
               s.ingestion_type, s.logical_message_id, m.source, m.message_type, m.message_id,
               m.order_id, m.status_event_id, m.asn_id,
               i.batch_id, i.position AS batch_position, b.artifact_id AS batch_artifact_id{adapter}
        FROM submissions s
        JOIN source_artifacts a ON a.id = s.artifact_id
        LEFT JOIN logical_messages m ON m.id = s.logical_message_id
        LEFT JOIN batch_items i ON i.submission_id=s.id
        LEFT JOIN batch_imports b ON b.id=i.batch_id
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


def get_decisions(
    engine: Engine, limit: int, offset: int, *, history_of: int | None = None,
    status_event_id: int | None = None, asn_id: int | None = None,
) -> list[dict] | None:
    with engine.connect() as conn:
        params = {"limit": limit, "offset": offset}
        table = "current_matching_decisions"
        where = ""
        if history_of is not None:
            source = conn.execute(text("""
                SELECT status_event_id, reference_position, asn_id, asn_line_number
                FROM matching_decisions WHERE id=:key
            """), {"key": history_of}).mappings().one_or_none()
            if source is None:
                return None
            table = "matching_decisions"
            params.update(source)
            if source["asn_id"] is not None:
                where = "WHERE d.asn_id=:asn_id AND d.asn_line_number=:asn_line_number"
            else:
                where = "WHERE d.status_event_id=:status_event_id AND d.reference_position=:reference_position"
        elif status_event_id is not None:
            where = "WHERE d.status_event_id=:status_event_id"
            params["status_event_id"] = status_event_id
        elif asn_id is not None:
            where = "WHERE d.asn_id=:asn_id"
            params["asn_id"] = asn_id

        rows = conn.execute(text(f"""
            WITH page AS (
                SELECT d.* FROM {table} d {where}
                ORDER BY d.id LIMIT :limit OFFSET :offset
            ), creators AS (
                SELECT m.status_event_id, m.asn_id, m.order_id, s.id, s.artifact_id
                FROM logical_messages m JOIN submissions s ON s.logical_message_id=m.id
                WHERE s.status='created'
            )
            SELECT p.*, src.id AS submission_id, src.artifact_id,
                   obs.id AS observed_submission_id, obs.artifact_id AS observed_artifact_id,
                   CASE WHEN p.outcome='matched' THEN obs.id END AS target_submission_id,
                   CASE WHEN p.outcome='matched' THEN obs.artifact_id END AS target_artifact_id
            FROM page p
            JOIN creators src ON src.status_event_id=p.status_event_id OR src.asn_id=p.asn_id
            LEFT JOIN creators obs ON obs.order_id=p.observed_order_id
            ORDER BY p.id
        """), params).mappings()
        return [dict(row) for row in rows]
