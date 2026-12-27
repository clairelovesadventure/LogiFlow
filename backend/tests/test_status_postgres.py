import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from api import create_app
from persistence import submit_status, submit_t1
from queries import get_event, get_order, get_submission


pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DB_PASSWORD"), reason="isolated PostgreSQL test database required"
)
BACKEND = Path(__file__).resolve().parents[1]
FIXTURES = BACKEND.parent / "data/fixtures"
STATUS = FIXTURES / "status"
ORDER = (FIXTURES / "t1/inputs/valid.json").read_bytes()
POST = "/api/v1/submissions/status"
JSON = {"Content-Type": "application/json"}


def raw(name="one", **changes):
    data = (STATUS / f"inputs/{name}.json").read_bytes()
    return json.dumps(json.loads(data) | changes).encode() if changes else data


def test_sequence(db):
    created = {}
    with TestClient(create_app(db)) as client:
        for name, expected, *details in json.loads((STATUS / "expected.json").read_text()):
            data = raw(name)
            receipt = client.post(POST, content=data, headers=JSON)
            assert receipt.status_code == 201
            assert receipt.json()["status"] == expected, name
            record = client.get(receipt.headers["location"]).json()
            assert record["order_id"] is None
            assert record["status"] == expected
            assert client.get(f"/api/v1/artifacts/{record['artifact_id']}").content == data
            key = record["status_event_id"]
            if expected == "created":
                event = client.get(f"/api/v1/transport-status-events/{key}").json()
                created[name] = event
                assert event["event_id"] == details[0]
                assert event["event_time"] == details[1]
                assert event["received_at"] == record["created_at"] != event["event_time"]
                assert event["submission_id"] == record["id"]
                assert event["artifact_id"] == record["artifact_id"]
                assert [[r["order_number"], r["order_source"]] for r in event["order_references"]] == details[2]
            elif expected == "duplicate":
                original = created["many" if name == "reordered" else "one"]
                assert key == original["id"]
                assert (record["logical_message_id"] != original["logical_message_id"]) == (name == "reordered")
            else:
                assert key is record["logical_message_id"] is None
                assert record["issues"][0]["code"] == details[0]
                if len(details) > 1:
                    assert record["issues"][0]["location"] == details[1]
        trip = client.get(f"/api/v1/transport-trips/{created['one']['trip_id']}").json()
        assert trip["source"] == "SYN-C"
        assert [e["event_id"] for e in trip["events"]] == ["E1", "E2", "E3"]
        for summary, event in zip(trip["events"], list(created.values())[:3], strict=True):
            assert summary.items() <= event.items()
        before = created["before"]
        assert before["trip_id"] != trip["id"]
        assert submit_t1(db, json.dumps(json.loads(ORDER) | {
            "source": "SYN-O", "order_number": "003"
        }).encode()).status == "created"
        assert client.get(f"/api/v1/transport-status-events/{before['id']}").json() == before


def test_scope_and_conflicts(db):
    evidence = dict(plant_code="01", supplier_duns="SYN-D", shipment_number="012")
    first = submit_status(db, raw(**evidence))
    key = get_submission(db, first.id)["status_event_id"]
    original = get_event(db, key)
    assert evidence.items() <= original.items()
    for change in ({"plant_code": None}, {"order_references": []}, {"trip_reference": "T9"},
                   {"event_time": "2026-03-01T10:00:01Z"}):
        for message, code in [("M1", "message_conflict"), ("M9", "event_conflict")]:
            result = submit_status(db, raw(message_id=message, **(evidence | change)))
            assert get_submission(db, result.id)["issues"][0]["code"] == code
    assert get_event(db, key) == original
    second = submit_status(db, raw(source="SYN-B"))
    other = get_event(db, get_submission(db, second.id)["status_event_id"])
    assert other["id"] != key and other["trip_id"] != original["trip_id"]
    with db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM transport_trips")) == 2


def test_concurrent(db):
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda name: submit_status(db, raw(name)).status,
                                ["one", "offset", "many", "reordered"]))
    assert sorted(results) == ["created", "created", "duplicate", "duplicate"]
    with db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM transport_trips")) == 1
        assert conn.scalar(text("SELECT count(*) FROM transport_status_events")) == 2
        assert conn.scalar(text("SELECT count(*) FROM status_order_references")) == 4
        assert conn.scalar(text("SELECT count(*) FROM logical_messages")) == 3


def test_http_and_atomic_failure(db):
    with db.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE status_order_references ADD CHECK (position <> 1)")
    with TestClient(create_app(db)) as client:
        assert client.post(POST, content=raw()).status_code == 415
        assert client.post(POST, headers=JSON, content=b"x" * 262145).status_code == 413
        for path in ("transport-trips", "transport-status-events"):
            assert client.get(f"/api/v1/{path}/1").status_code == 404
        response = client.post(POST, content=raw("many"), headers=JSON)
        assert response.status_code == 503
        assert response.json() == {"code": "database_unavailable"}
    with db.connect() as conn:
        for table in ("transport_trips", "transport_status_events", "status_order_references", "logical_messages"):
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0
        assert conn.execute(text("SELECT status FROM submissions")).scalar_one() == "failed"
        assert conn.execute(text("SELECT raw FROM source_artifacts")).scalar_one() == raw("many")


def test_upgrade_preserves_t1_and_enforces_targets(db):
    config = Config(str(BACKEND / "alembic.ini"))
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.downgrade(config, "0002_batches")
        # Seed the historical schema without calling today's submission writer.
        conn.execute(text("INSERT INTO source_artifacts (raw) VALUES (:raw)"), {"raw": ORDER})
        conn.exec_driver_sql("""
            INSERT INTO transport_orders (source, order_number, supplier_code, plant_code, dispatch_date)
            VALUES ('SYN-A', '0007', '003', '001', '2024-02-29')
        """)
        conn.exec_driver_sql("""
            INSERT INTO transport_order_lines (order_id, line_number, part_number)
            VALUES (1, '01', '00-A')
        """)
        conn.exec_driver_sql("""
            INSERT INTO logical_messages (source, message_type, message_id, order_id)
            VALUES ('SYN-A', 'T1', '01', 1)
        """)
        conn.exec_driver_sql("""
            INSERT INTO submissions (artifact_id, logical_message_id, status, completed_at)
            VALUES (1, 1, 'created', now())
        """)
    order = get_order(db, 1)
    assert order["lines"]
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
    assert get_order(db, 1) == order
    assert get_submission(db, 1)["status_event_id"] is None
    assert get_submission(db, 1)["ingestion_type"] == "T1"
    assert submit_t1(db, ORDER).status == "duplicate"
    assert submit_status(db, raw(source="SYN-A", message_id="01")).status == "created"
    for assignment in ("order_id=NULL", "status_event_id=1", "message_type='STATUS', order_id=NULL",
                       "message_type='T1', order_id=NULL, status_event_id=1"):
        with pytest.raises(IntegrityError), db.begin() as conn:
            conn.exec_driver_sql(f"UPDATE logical_messages SET {assignment} WHERE message_type='T1'")


def test_malformed_submission_provenance(db):
    payload = b'{"type":'
    with TestClient(create_app(db)) as client:
        for kind in ("T1", "STATUS"):
            response = client.post(f"/api/v1/submissions/{kind.lower()}", content=payload, headers=JSON)
            assert response.status_code == 201
            detail = client.get(response.headers["location"]).json()
            assert detail["status"] == "parse_error"
            assert detail["ingestion_type"] == kind
            assert detail["message_type"] is detail["logical_message_id"] is None
            assert client.get(f"/api/v1/artifacts/{detail['artifact_id']}").content == payload


def test_historical_ingestion_evidence(db):
    config = Config(str(BACKEND / "alembic.ini"))
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.downgrade(config, "0003_status")
        conn.exec_driver_sql("INSERT INTO source_artifacts (raw) VALUES ('{}'), ('[{}]')")
        conn.exec_driver_sql("""
            INSERT INTO submissions (artifact_id, status, completed_at)
            VALUES (1, 'validation_error', now()), (1, 'validation_error', now())
        """)
        conn.exec_driver_sql("INSERT INTO batch_imports (artifact_id) VALUES (2)")
        conn.exec_driver_sql("INSERT INTO batch_items VALUES (1, 0, 2, NULL)")
        command.upgrade(config, "head")
    assert get_submission(db, 1)["ingestion_type"] is None
    assert get_submission(db, 2)["ingestion_type"] == "T1"
    assert get_submission(db, 2)["message_type"] is None


def test_trip_pagination(db):
    # Reverse lexical order at the same instant to exercise the internal ID tie-break.
    for i in range(51, 0, -1):
        submit_status(db, raw(message_id=f"M{i}", event_id=f"E{i}"))
    submit_status(db, raw(message_id="early", event_id="early", event_time="2026-03-01T09:00:00Z"))
    with TestClient(create_app(db)) as client:
        url = "/api/v1/transport-trips/1"
        first = client.get(url).json()
        assert (first["limit"], first["offset"], first["total"]) == (50, 0, 52)
        assert len(first["events"]) == 50
        assert [e["event_id"] for e in first["events"][:3]] == ["early", "E51", "E50"]
        page = client.get(url + "?limit=2&offset=50").json()
        assert (page["limit"], page["offset"], page["total"]) == (2, 50, 52)
        assert [e["event_id"] for e in page["events"]] == ["E2", "E1"]
        assert client.get(url + "?limit=2&offset=50").json() == page
        assert client.get(url + "?limit=200").json()["events"] == first["events"] + page["events"]
        assert client.get(url + "?offset=52").json()["events"] == []
        for query in ("limit=0", "limit=-1", "limit=201", "offset=-1"):
            assert client.get(url + "?" + query).status_code == 422
