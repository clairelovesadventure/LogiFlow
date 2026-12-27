"""Commit raw evidence before applying one synthetic business unit."""

import json
from contextlib import contextmanager
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from typing import Literal

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from asn import AsnOutcome, process_asn
from asn_store import store_advice
from matching_store import evaluate_created, lock_matching
from message_input import MAX_MESSAGE_BYTES, Issue
from status import process_status
from status_store import store_event
from t1 import Outcome, TransportOrder, process_t1


@dataclass(frozen=True)
class Submission:
    id: int
    status: str


def store_artifact(conn: Connection, raw: bytes) -> int:
    artifact = conn.scalar(text("""
        INSERT INTO source_artifacts (raw) VALUES (:raw)
        ON CONFLICT (digest) DO NOTHING RETURNING id
    """), {"raw": raw})
    if artifact is None:
        artifact = conn.execute(text("""
            SELECT id FROM source_artifacts WHERE digest = sha256(:raw) AND raw = :raw
        """), {"raw": raw}).scalar_one()
    return artifact


def _accept(conn: Connection, raw: bytes, ingestion_type: str) -> int:
    artifact = store_artifact(conn, raw)
    return conn.execute(text("""
        INSERT INTO submissions (artifact_id, ingestion_type)
        VALUES (:artifact, :ingestion_type) RETURNING id
    """), {"artifact": artifact, "ingestion_type": ingestion_type}).scalar_one()


def _store_order(conn: Connection, order: TransportOrder) -> tuple[str, int | None]:
    fields = order.model_dump(exclude={"lines"})
    # Serialize decisions across both identity keys within one issuer.
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:source))"), fields)
    message = conn.execute(text("""
        SELECT id, order_id FROM logical_messages
        WHERE source=:source AND message_type=:type AND message_id=:message_id
    """), fields).one_or_none()
    existing = conn.execute(text("""
        SELECT id, supplier_code, plant_code, dispatch_date FROM transport_orders
        WHERE source=:source AND order_number=:order_number
    """), fields).one_or_none()
    if message and (not existing or existing.id != message.order_id):
        return "message_conflict", None

    if existing:
        lines = conn.execute(text("""
            SELECT line_number, part_number FROM transport_order_lines WHERE order_id=:id
        """), {"id": existing.id})
        same = (
            existing.supplier_code == order.supplier_code
            and existing.plant_code == order.plant_code
            and existing.dispatch_date == order.dispatch_date
            and dict(lines.all()) == {line.line_number: line.part_number for line in order.lines}
        )
        if not same:
            return ("message_conflict" if message else "order_conflict"), None
        order_id = existing.id
    else:
        order_id = conn.execute(text("""
            INSERT INTO transport_orders (source, order_number, supplier_code, plant_code, dispatch_date)
            VALUES (:source, :order_number, :supplier_code, :plant_code, :dispatch_date)
            RETURNING id
        """), fields).scalar_one()
        if order.lines:
            conn.execute(text("""
                INSERT INTO transport_order_lines (order_id, line_number, part_number)
                VALUES (:order_id, :line_number, :part_number)
            """), [line.model_dump() | {"order_id": order_id} for line in order.lines])

    if message:
        return "duplicate", message.id
    message_id = conn.execute(text("""
        INSERT INTO logical_messages (source, message_type, message_id, order_id)
        VALUES (:source, :type, :message_id, :order_id) RETURNING id
    """), fields | {"order_id": order_id}).scalar_one()
    return ("duplicate" if existing else "created"), message_id


@contextmanager
def _transaction(db: Engine | Connection) -> Iterator[Connection]:
    if isinstance(db, Connection):
        with db.begin():
            yield db
    else:
        with db.begin() as conn:
            yield conn


def submit_t1(
    engine: Engine | Connection, raw: bytes, *, batch_item: tuple[int, int] | None = None
) -> Submission:
    return _submit(engine, raw, ingestion_type="T1", batch_item=batch_item)


def submit_status(engine: Engine, raw: bytes) -> Submission:
    return _submit(engine, raw, ingestion_type="STATUS")


def submit_asn(engine: Engine, raw: bytes) -> Submission:
    return _submit(engine, raw, ingestion_type="ASN")


def _submit(
    engine: Engine | Connection, raw: bytes, *, ingestion_type: Literal["T1", "STATUS", "ASN"],
    batch_item: tuple[int, int] | None = None,
) -> Submission:
    if len(raw) > MAX_MESSAGE_BYTES:
        raise ValueError("message_too_large")
    with _transaction(engine) as conn:
        attempt = _accept(conn, raw, ingestion_type)
        if batch_item is not None:
            batch_id, position = batch_item
            conn.execute(text("""
                INSERT INTO batch_items (batch_id, position, submission_id)
                VALUES (:batch, :position, :attempt)
            """), {"batch": batch_id, "position": position, "attempt": attempt})

    try:
        if ingestion_type == "ASN":
            outcome = process_asn(raw)
        elif ingestion_type == "STATUS":
            outcome = process_status(raw)
        else:
            outcome = process_t1(raw)
        changes = outcome.changes if isinstance(outcome, Outcome) else ()
        with _transaction(engine) as conn:
            status = outcome.status
            issues = outcome.issues
            message_id = None
            if status == "valid":
                lock_matching(conn)
            if isinstance(outcome, Outcome):
                if outcome.order:
                    status, message_id = _store_order(conn, outcome.order)
            elif isinstance(outcome, AsnOutcome):
                if outcome.advice:
                    status, message_id = store_advice(conn, outcome.advice)
            elif outcome.event:
                status, message_id = store_event(conn, outcome.event)
            if status == "created":
                evaluate_created(conn, message_id)
            if outcome.status == "valid" and message_id is None:
                issues = (Issue(status),)
                status = "conflict"
            conn.execute(text("""
                UPDATE submissions SET status=:status, logical_message_id=:message,
                    issues=CAST(:issues AS jsonb), changes=CAST(:changes AS jsonb),
                    completed_at=now() WHERE id=:id
            """), {
                "id": attempt, "status": status, "message": message_id,
                "issues": json.dumps([asdict(issue) for issue in issues]),
                "changes": json.dumps([asdict(change) for change in changes]),
            })
    except Exception as error:
        # Never persist raw exception text or overwrite a possibly committed result.
        try:
            with _transaction(engine) as conn:
                conn.execute(text("""
                    UPDATE submissions SET status='failed', completed_at=now(),
                        issues='[{"code":"processing_failed","location":[]}]'
                    WHERE id=:id AND status='pending'
                """), {"id": attempt})
        except SQLAlchemyError:
            error.add_note(f"Could not record failure for submission {attempt}")
        raise
    return Submission(attempt, status)
