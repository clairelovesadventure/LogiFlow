import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from api import create_app
from matching_store import backfill
from persistence import submit_asn, submit_status, submit_t1
from queries import get_submission


pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DB_PASSWORD"), reason="isolated PostgreSQL test database required"
)
BACKEND = Path(__file__).resolve().parents[1]
SEQUENCE = BACKEND.parent / "data/fixtures/matching/sequence.json"
URL = "/api/v1/matching-decisions"
FIRST = dict(order_number="007", order_source="O1")
SECOND = dict(order_number="007", order_source="O2")
STATUS = dict(source="C", type="STATUS", event_id="E", message_id="S", trip_reference="TR",
              plant_code="P1", supplier_duns="different", event_type="PICKUP",
              event_time="2026-03-01T10:00:00Z",
              order_references=[FIRST, SECOND, {"order_number": "007"}, FIRST | {"order_number": "7"}])
ORDER = dict(source="O1", type="T1", order_number="007", message_id="T", supplier_code="S1",
             plant_code="P1", dispatch_date="2026-03-01", lines=[dict(line_number="01", part_number="A")])
LINE = dict(line_number="10", part_number="A", quantity="3", unit="PCE",
            order_reference=FIRST | {"line_number": "01"})
ASN = dict(source="D", type="ASN", advice_number="D1", message_id="A", supplier_code="S1",
           supplier_duns="other", plant_code="P1", dispatch_date="2026-03-02",
           lines=[LINE, LINE | {"line_number": "11"}, LINE | dict(line_number="12", order_reference=None),
                  LINE | dict(line_number="13", order_reference=FIRST | {"line_number": "1"})])
MESSAGES = {
    "status": STATUS, "first_order": ORDER, "second_order": ORDER | {"source": "O2"},
    "advice": ASN, "split": ASN | dict(advice_number="D2", message_id="B", lines=[LINE | {"quantity": "5"}]),
}


def send(db, data):
    service = {"T1": submit_t1, "STATUS": submit_status, "ASN": submit_asn}[data["type"]]
    return service(db, json.dumps(data).encode())


def current(db):
    with db.connect() as conn:
        return conn.execute(text("""
            SELECT * FROM current_matching_decisions
            ORDER BY status_event_id, reference_position, asn_id, asn_line_number
        """)).all()


def test_sequence_history_and_http(db):
    receipts = {}
    for name, outcomes in json.loads(SEQUENCE.read_text()):
        receipts[name] = send(db, MESSAGES[name])
        assert [row.outcome for row in current(db)] == outcomes
    rows = current(db)
    assert [row.target_order_id for row in rows] == [1, 2, None, None, 1, 1, None, None, 1]
    assert [row.target_line_number for row in rows[4:]] == ["01", "01", None, None, "01"]
    assert rows[7].reason == "order_line_not_found"
    assert rows[2].reason == "missing_order_source"
    for data in MESSAGES.values():
        assert send(db, data).status == "duplicate"
        assert send(db, data | {"message_id": "new-" + data["message_id"]}).status == "duplicate"
    assert send(db, STATUS | {"plant_code": "other"}).status == "conflict"
    assert send(db, ASN | {"lines": []}).status == "validation_error"
    assert backfill(db) == 0
    assert current(db) == rows
    with db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM matching_decisions")) == 11

    with TestClient(create_app(db)) as client:
        page = client.get(URL).json()
        assert len(page) == 9
        assert client.get(URL + "?limit=2&offset=1").json() == page[1:3]
        assert len(client.get(URL + "?status_event_id=1").json()) == 4
        assert len(client.get(URL + "?asn_id=1").json()) == 4
        assert client.get(URL + "?asn_id=1&status_event_id=1").status_code == 400
        assert client.get(URL + "?limit=201").status_code == 422
        assert client.get(URL + "/999/history").status_code == 404
        history = URL + f"/{rows[0].id}/history"
        old, new = client.get(history).json()
        assert old["outcome"] == "pending" and old["target_order_id"] is None
        assert old["target_submission_id"] is None and old["reason"] == "order_not_found"
        assert new["outcome"] == "matched" and new["target_order_id"] == 1
        assert new["actor"] == "system" and new["rule_version"] == "exact.v1"
        assert new["submission_id"] == receipts["status"].id
        assert new["target_submission_id"] == receipts["first_order"].id
        assert new["artifact_id"] == get_submission(db, receipts["status"].id)["artifact_id"]
        assert client.get(history + "?limit=1&offset=1").json() == [new]
        assert client.get(history + "?offset=-1").status_code == 422


def test_contradictions_and_late_order(db):
    send(db, STATUS | dict(plant_code="X", order_references=[FIRST]))
    send(db, ASN | dict(plant_code="X", supplier_code="Y", lines=[LINE | {"part_number": "Z"}]))
    assert [r.outcome for r in current(db)] == ["pending", "pending"]
    send(db, ORDER)
    event, line = current(db)
    assert event.reason == "plant_mismatch"
    assert set(line.evidence["contradictions"]) == {"supplier_mismatch", "plant_mismatch", "part_mismatch"}
    assert all(r.outcome == "conflict" and r.target_order_id is None for r in (event, line))


def test_concurrent_arrivals(db):
    barrier = Barrier(3)

    def arrive(data):
        barrier.wait(timeout=10)
        return send(db, data).status

    with ThreadPoolExecutor(3) as pool:
        assert list(pool.map(arrive, [ORDER, STATUS, ASN])) == ["created"] * 3
    assert [r.outcome for r in current(db)] == [
        "matched", "pending", "unmatched", "pending", "matched", "matched", "unmatched", "conflict"
    ]
    assert backfill(db) == 0


@pytest.mark.parametrize("data", [ORDER, ASN, STATUS])
def test_decision_failure(db, data):
    if data == ORDER:
        send(db, STATUS)
    else:
        send(db, ORDER)
    before = current(db)
    with db.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE matching_decisions ADD CHECK (outcome <> 'matched')")
    with pytest.raises(IntegrityError):
        send(db, data)
    assert current(db) == before
    with db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM logical_messages")) == 1
        assert conn.scalar(text("SELECT count(*) FROM transport_orders")) == int(data != ORDER)
        assert conn.scalar(text("SELECT count(*) FROM despatch_advices")) == 0
        assert conn.scalar(text("SELECT count(*) FROM transport_status_events")) == int(data == ORDER)
        assert conn.execute(text("""
            SELECT raw FROM submissions JOIN source_artifacts ON artifact_id=source_artifacts.id
            WHERE status='failed'
        """)).scalar_one() == json.dumps(data).encode()


def test_populated_upgrade(db):
    config = Config(str(BACKEND / "alembic.ini"))
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.downgrade(config, "0005_asn")
    for data in (ORDER, STATUS, ASN):
        assert send(db, data).status == "created"
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
    assert current(db) == []
    assert backfill(db) == 8
    assert backfill(db) == 0
    assert len(current(db)) == 8
    send(db, MESSAGES["second_order"])
    assert current(db)[1].target_order_id == 2
    for assignment in ("target_line_number='bad'", "asn_id=NULL", "target_order_id=NULL",
                       "outcome='pending'", "asn_line_number='missing'"):
        with pytest.raises(IntegrityError), db.begin() as conn:
            conn.exec_driver_sql(f"UPDATE matching_decisions SET {assignment} WHERE asn_line_number='10'")


def test_clean_multi_order_and_split_provenance(db):
    first = send(db, ORDER)
    second = send(db, MESSAGES["second_order"])
    event = send(db, STATUS | {"order_references": [SECOND, FIRST]})
    split = send(db, MESSAGES["split"])
    with TestClient(create_app(db)) as client:
        decisions = client.get(URL + "?status_event_id=1").json()
        assert len(decisions) == 2
        by_position = sorted(decisions, key=lambda row: row["reference_position"])
        assert [row["target_submission_id"] for row in by_position] == [second.id, first.id]
        assert all(row["submission_id"] == event.id and row["outcome"] == "matched" for row in decisions)
        line, = client.get(URL + "?asn_id=1").json()
        assert line["submission_id"] == split.id
        assert line["target_artifact_id"] == get_submission(db, first.id)["artifact_id"]
        assert (line["asn_line_number"], line["target_line_number"]) == ("10", "01")
        assert client.get(URL + "?offset=3").json() == []
        assert client.get(URL + f"/{line['id']}/history").json() == [line]


def test_incomplete_assertions_stay_unmatched(db):
    send(db, ASN | {"lines": [
        LINE | {"order_reference": FIRST},
        LINE | {"line_number": "11", "order_reference": {"order_number": "007", "line_number": "01"}},
    ]})
    original = current(db)
    assert [r.reason for r in original] == ["missing_order_line_number", "missing_order_source"]
    send(db, ORDER)
    assert backfill(db) == 0
    assert current(db) == original


def test_exact_targets_are_enforced_by_postgres(db):
    send(db, ORDER | {"lines": ORDER["lines"] + [dict(line_number="02", part_number="A")]})
    send(db, MESSAGES["second_order"])
    send(db, ORDER | dict(order_number="008", message_id="other"))
    send(db, STATUS | {"order_references": [FIRST]})
    send(db, MESSAGES["split"])
    event, line = current(db)
    for row in (event, line):
        for wrong in (2, 3):
            with pytest.raises(IntegrityError), db.begin() as conn:
                conn.execute(text("""
                    UPDATE matching_decisions SET target_order_id=:wrong WHERE id=:id
                """), {"wrong": wrong, "id": row.id})
    with pytest.raises(IntegrityError), db.begin() as conn:
        conn.exec_driver_sql("UPDATE matching_decisions SET target_line_number='02' WHERE kind='ASN'")
    # Even changing the evidence to agree with the wrong order cannot change the assertion.
    with pytest.raises(IntegrityError), db.begin() as conn:
        conn.exec_driver_sql("""
            UPDATE matching_decisions SET target_order_id=2,
                evidence=jsonb_set(evidence, '{order_source}', '"O2"') WHERE kind='STATUS'
        """)
    with pytest.raises(IntegrityError), db.begin() as conn:
        conn.exec_driver_sql("""
            UPDATE matching_decisions SET target_line_number='02',
                evidence=jsonb_set(evidence, '{order_line_number}', '"02"') WHERE kind='ASN'
        """)
    assert current(db) == [event, line]


def test_observation_is_separate_from_established_target(db):
    send(db, STATUS | {"plant_code": "X", "order_references": [FIRST]})
    send(db, ASN)
    creator = send(db, ORDER)
    send(db, ORDER | {"message_id": "replay"})
    send(db, MESSAGES["second_order"])
    with pytest.raises(IntegrityError), db.begin() as conn:
        conn.exec_driver_sql("UPDATE matching_decisions SET conflict_order_id=2 WHERE outcome='conflict'")
    artifact = get_submission(db, creator.id)["artifact_id"]
    assert backfill(db) == 0
    with TestClient(create_app(db)) as client:
        for row in current(db):
            old, *changes = client.get(f"{URL}/{row.id}/history").json()
            assert old["outcome"] in ("pending", "unmatched")
            for key in ("observed_order_id", "observed_submission_id", "observed_artifact_id"):
                assert old[key] is None
            if row.outcome == "unmatched":
                assert changes == []
                continue
            latest, = changes
            assert latest["observed_order_id"] == 1
            assert latest["observed_submission_id"] == creator.id
            assert latest["observed_artifact_id"] == artifact
            assert latest in client.get(URL).json()
            if row.outcome == "conflict":
                assert all(latest[key] is None for key in (
                    "target_order_id", "target_line_number", "target_submission_id", "target_artifact_id"
                ))


def test_backfill_corrects_only_changed_legacy_targets(db):
    config = Config(str(BACKEND / "alembic.ini"))
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.downgrade(config, "0005_asn")
    send(db, ORDER | {"lines": ORDER["lines"] + [dict(line_number="02", part_number="A")]})
    send(db, MESSAGES["second_order"])
    send(db, STATUS | {"order_references": [FIRST]})
    send(db, MESSAGES["split"])
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0006_exact_matching")
        conn.exec_driver_sql("""
            INSERT INTO matching_decisions
                (kind, status_event_id, reference_position, asn_id, asn_line_number,
                 target_order_id, target_line_number, outcome, reason, rule_version, evidence)
            VALUES ('STATUS', 1, 0, NULL, NULL, 2, NULL, 'matched', 'exact_reference', 'exact.v1',
                    '{"order_source":"O1","order_number":"007","plant_code":"P1","observed":{"plant_code":"P1"}}'),
                   ('ASN', NULL, NULL, 1, '10', 1, '02', 'matched', 'exact_reference', 'exact.v1',
                    '{"order_source":"O1","order_number":"007","order_line_number":"01",
                      "plant_code":"P1","supplier_code":"S1","part_number":"A",
                      "observed":{"plant_code":"P1","supplier_code":"S1","line_number":"01","part_number":"A"}}')
        """)
        command.upgrade(config, "head")
    assert backfill(db) == 2
    assert backfill(db) == 0
    with db.connect() as conn:
        assert conn.exec_driver_sql("""
            SELECT target_order_id, target_line_number FROM matching_decisions ORDER BY id
        """).all()[:2] == [(2, None), (1, "02")]
    assert [(r.target_order_id, r.target_line_number) for r in current(db)] == [(1, None), (1, "01")]
