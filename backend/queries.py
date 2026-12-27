"""Read persisted T1 evidence without rerunning processing."""

from sqlalchemy import Engine, text


def get_submission(engine: Engine, key: int) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT s.id, s.status, s.created_at, s.completed_at, s.issues, s.changes,
                   s.artifact_id, encode(a.digest, 'hex') AS sha256,
                   s.logical_message_id, m.source, m.message_type, m.message_id, m.order_id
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
