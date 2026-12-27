import json
import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from api import create_app
from persistence import submit_asn, submit_status, submit_t1
from queries import get_advice, get_event, get_order, get_submission


pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DB_PASSWORD"), reason="isolated PostgreSQL test database required"
)
BACKEND = Path(__file__).resolve().parents[1]
FIXTURES = BACKEND.parent / "data/fixtures"
ASN = FIXTURES / "asn"
ORDER = (FIXTURES / "t1/inputs/valid.json").read_bytes()
POST = "/api/v1/submissions/asn"
JSON = {"Content-Type": "application/json"}


def raw(name="three", **changes):
    data = (ASN / f"inputs/{name}.json").read_bytes()
    return json.dumps(json.loads(data) | changes).encode() if changes else data


def test_sequence(db):
    created = {}
    with TestClient(create_app(db)) as client:
        for index, (name, status, target, *details) in enumerate(json.loads((ASN / "expected.json").read_text())):
            data = raw(name)
            receipt = client.post(POST, content=data, headers=JSON)
            assert receipt.status_code == 201
            assert receipt.json()["status"] == status, name
            record = client.get(receipt.headers["location"]).json()
            assert record["ingestion_type"] == "ASN" and record["status"] == status
            assert record["order_id"] is record["status_event_id"] is None
            assert client.get(f"/api/v1/artifacts/{record['artifact_id']}").content == data
            key = record["asn_id"]
            if status in ("created", "duplicate"):
                advice = client.get(f"/api/v1/despatch-advices/{key}").json()
                assert advice["advice_number"] == target
                if status == "created":
                    created[target] = advice
                    assert advice["submission_id"] == record["id"]
                    assert advice["artifact_id"] == record["artifact_id"]
                    assert [line["quantity"] for line in advice["lines"]] == details[0]
                else:
                    assert advice == created[target]
                    assert (record["logical_message_id"] != advice["logical_message_id"]) == (name == "reordered")
            else:
                assert key is record["logical_message_id"] is record["message_type"] is None
                assert record["issues"][0]["code"] == target
                if details:
                    assert record["issues"][0]["location"] == details[0]
            if index == 2:
                with db.connect() as conn:
                    assert conn.execute(text("""
                        SELECT advice_number, quantity, unit FROM despatch_advices a
                        JOIN despatch_advice_lines l ON l.asn_id=a.id ORDER BY advice_number
                    """)).all() == [("A1", Decimal("3"), "PCE"), ("A2", Decimal("5"), "PCE")]
        many = created["A3"]
        assert [many[k] for k in ("shipment_number", "delivery_number", "delivery_note_number")] == ["SH", "D", "DN"]
        assert [line["unit"] for line in many["lines"]] == ["PCE", "KG", "KG"]
        assert [line["order_reference"] for line in many["lines"]] == [
            {"order_number": "0007", "order_source": "SYN-A", "line_number": "01"},
            {"order_number": "88", "order_source": None, "line_number": None},
            {"order_number": "99", "order_source": None, "line_number": None},
        ]
        assert submit_t1(db, ORDER).status == "created"
        assert client.get(f"/api/v1/despatch-advices/{many['id']}").json() == many
    with db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM despatch_advices")) == 3
        assert conn.scalar(text("SELECT count(*) FROM despatch_advice_lines")) == 5
        value = conn.scalar(text("SELECT quantity FROM despatch_advice_lines WHERE line_number='03'"))
        assert isinstance(value, Decimal) and value == Decimal("999999999999.999999")


def test_concurrency_and_scope(db):
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda name: submit_asn(db, raw(name)).status,
                                ["many", "reordered", "three", "equivalent"]))
    assert sorted(results) == ["created", "created", "duplicate", "duplicate"]
    assert submit_asn(db, raw(source="SYN-X")).status == "created"
    line = json.loads(raw())["lines"][0]
    for change in [{"delivery_number": "D"}, {"lines": [line | {"unit": "KG"}]},
                   {"lines": [line | {"order_reference": {"order_number": "9"}}]}]:
        result = submit_asn(db, raw(message_id="new", **change))
        assert get_submission(db, result.id)["issues"][0]["code"] == "advice_conflict"
    assert submit_asn(db, raw(advice_number="A9")).status == "conflict"
    with db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM logical_messages")) == 4
        assert conn.scalar(text("SELECT count(*) FROM despatch_advices")) == 3


def test_rollback(db):
    with db.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE despatch_advice_lines ADD CHECK (position <> 1)")
    with TestClient(create_app(db)) as client:
        assert client.post(POST, content=raw()).status_code == 415
        assert client.post(POST, headers=JSON, content=b"x" * 262145).status_code == 413
        assert client.get("/api/v1/despatch-advices/1").status_code == 404
        response = client.post(POST, headers=JSON, content=raw("many"))
        assert response.status_code == 503 and response.json() == {"code": "database_unavailable"}
    with db.connect() as conn:
        for table in ("despatch_advices", "despatch_advice_lines", "logical_messages"):
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0
        assert conn.execute(text("SELECT status, ingestion_type FROM submissions")).one() == ("failed", "ASN")
        assert conn.execute(text("SELECT raw FROM source_artifacts")).scalar_one() == raw("many")


def test_database_constraints(db):
    submit_asn(db, raw())
    submit_t1(db, ORDER)
    for assignment in [
        "quantity=0", "quantity=-1", "quantity='NaN'", "quantity='Infinity'",
        "quantity=1000000000000", "quantity=3.0000000", "quantity=3.1",
        "unit='KG', quantity=1.0000001", "unit='LB'", "order_source='SYN-X'",
    ]:
        with pytest.raises(IntegrityError), db.begin() as conn:
            conn.exec_driver_sql(f"UPDATE despatch_advice_lines SET {assignment}")
    for assignment in ["source='other'", "order_id=1", "asn_id=NULL", "message_type='STATUS'"]:
        with pytest.raises(IntegrityError), db.begin() as conn:
            conn.exec_driver_sql(f"UPDATE logical_messages SET {assignment} WHERE message_type='ASN'")
    with pytest.raises(IntegrityError), db.begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO despatch_advice_lines (asn_id, position, line_number, part_number, quantity, unit)
            VALUES (1, 1, '01', 'B', 1, 'KG')
        """)


def test_upgrade_and_downgrade(db):
    config = Config(str(BACKEND / "alembic.ini"))
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.downgrade(config, "0004_ingestion_type")
    order = submit_t1(db, ORDER)
    event = submit_status(db, (FIXTURES / "status/inputs/one.json").read_bytes())
    original = get_order(db, 1), get_event(db, 1)
    assert all(original)
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
    assert original == (get_order(db, 1), get_event(db, 1))
    for attempt in (order, event):
        assert get_submission(db, attempt.id)["asn_id"] is None
    for name in ("malformed", "three"):
        submit_asn(db, raw(name))
        with pytest.raises(DBAPIError, match="ASN history"), db.begin() as conn:
            config.attributes["connection"] = conn
            command.downgrade(config, "0004_ingestion_type")
    assert get_advice(db, 1)["advice_number"] == "A1"
