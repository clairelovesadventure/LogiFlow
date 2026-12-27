import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError

from database import database_engine
from persistence import submit_t1


BACKEND = Path(__file__).resolve().parents[1]
INPUTS = BACKEND.parent / "data/fixtures/t1/inputs"
VALID = (INPUTS / "valid.json").read_bytes()
pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DB_PASSWORD"), reason="isolated PostgreSQL test database required"
)


@pytest.fixture
def db():
    engine = database_engine(test=True)
    schema = "test_" + uuid4().hex
    with engine.begin() as conn:
        assert conn.scalar(text("SELECT current_database()")) == "logiflow_test"
        assert conn.dialect.server_version_info[0] == 16
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
    try:
        # Keep every connection, including concurrent submissions, in this schema.

        @event.listens_for(engine, "begin")
        def set_path(conn):
            conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")

        with engine.begin() as conn:
            config = Config(str(BACKEND / "alembic.ini"))
            config.attributes["connection"] = conn
            command.upgrade(config, "head")
        yield engine
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        engine.dispose()


def rows(db, table):
    with db.connect() as conn:
        return conn.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()


def test_order_and_audit(db):
    assert submit_t1(db, VALID).status == "created"
    order, = rows(db, "transport_orders")
    line, = rows(db, "transport_order_lines")
    assert (order.order_number, order.plant_code, str(order.dispatch_date)) == ("0007", "001", "2024-02-29")
    assert (line.order_id, line.line_number, line.part_number) == (order.id, "01", "00-A")
    assert rows(db, "source_artifacts")[0].raw == VALID
    assert submit_t1(db, (INPUTS / "trim.json").read_bytes()).status == "conflict"
    assert rows(db, "submissions")[1].changes == [{
        "before": " 0007 ", "after": "0007", "location": ["order_number"],
        "rule_version": "SYN-A.order-trim.v1",
    }]


@pytest.mark.parametrize("data,status", [
    (b"\xff", "parse_error"), (b"{", "parse_error"),
    (b'{"x":"\\u0000"}', "validation_error"),
    (b'{"\\ud800":1}', "validation_error"),
    ((INPUTS / "missing.json").read_bytes(), "validation_error"),
])
def test_invalid(db, data, status):
    assert submit_t1(db, data).status == status
    assert rows(db, "source_artifacts")[0].raw == data
    assert rows(db, "submissions")[0].issues
    assert not rows(db, "transport_orders") and not rows(db, "logical_messages")


def test_replays_and_conflicts(db):
    data = json.loads(VALID)
    assert submit_t1(db, VALID).status == "created"
    assert submit_t1(db, VALID).status == "duplicate"
    assert submit_t1(db, json.dumps(data).encode()).status == "duplicate"
    assert submit_t1(db, json.dumps(data | {"message_id": "new"}).encode()).status == "duplicate"
    changed = json.dumps(data | {"order_number": "other"}).encode()
    conflict = (INPUTS / "conflict.json").read_bytes()
    for raw in (changed, conflict):
        assert submit_t1(db, raw).status == "conflict"
        assert rows(db, "source_artifacts")[-1].raw == raw
    assert len(rows(db, "submissions")) == 6
    assert len(rows(db, "source_artifacts")) == 5
    assert len(rows(db, "logical_messages")) == 2
    order, = rows(db, "transport_orders")
    assert order.plant_code == "001"
    assert len(rows(db, "transport_order_lines")) == 1


def test_concurrent_replay(db):
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: submit_t1(db, VALID).status, range(2)))
    assert sorted(results) == ["created", "duplicate"]
    assert len(rows(db, "source_artifacts")) == 1
    assert len(rows(db, "submissions")) == 2


def test_constraints(db):
    submit_t1(db, VALID)
    for table, fields in [
        ("logical_messages", "source,message_type,message_id,order_id"),
        ("transport_orders", "source,order_number,supplier_code,plant_code,dispatch_date"),
        ("transport_order_lines", "order_id,line_number,part_number"),
    ]:
        with pytest.raises(IntegrityError) as exc, db.begin() as conn:
            conn.exec_driver_sql(f"INSERT INTO {table} ({fields}) SELECT {fields} FROM {table}")
        assert exc.value.orig.sqlstate == "23505"
    for value in ("é" * 65, "   "):
        with pytest.raises(IntegrityError), db.begin() as conn:
            conn.execute(text("UPDATE transport_orders SET plant_code=:p"), {"p": value})


def test_child_failure(db):
    with db.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE transport_order_lines ADD CONSTRAINT reject_part CHECK (part_number <> '00-A')")
    with pytest.raises(IntegrityError):
        submit_t1(db, VALID)
    for table in ("transport_order_lines", "transport_orders", "logical_messages"):
        assert not rows(db, table)
    assert rows(db, "source_artifacts")[0].raw == VALID
    assert rows(db, "submissions")[0].status == "failed"
    with db.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE transport_order_lines DROP CONSTRAINT reject_part")
    assert submit_t1(db, VALID).status == "created"
    assert len(rows(db, "source_artifacts")) == 1
    assert [row.status for row in rows(db, "submissions")] == ["failed", "created"]


def test_canonical_equality_and_scope(db):
    data = json.loads(VALID)
    data["lines"].append({"line_number": "02", "part_number": "B"})
    assert submit_t1(db, json.dumps(data).encode()).status == "created"
    data["lines"].reverse()
    data["order_number"] = " 0007 "
    assert submit_t1(db, json.dumps(data).encode()).status == "duplicate"
    data["lines"][0]["part_number"] = "C"
    assert submit_t1(db, json.dumps(data).encode()).status == "conflict"
    assert rows(db, "submissions")[-1].issues[0]["code"] == "message_conflict"
    data.update(source="SYN-B", order_number="0007")
    assert submit_t1(db, json.dumps(data).encode()).status == "created"
    assert len(rows(db, "transport_orders")) == 2


def test_oversized_input_not_accepted(db):
    with pytest.raises(ValueError, match="message_too_large"):
        submit_t1(db, b"x" * (256 * 1024 + 1))
    assert not rows(db, "submissions")
    assert not rows(db, "source_artifacts")
