import json
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from api import create_app
from persistence import submit_asn, submit_status, submit_t1

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DB_PASSWORD"), reason="PostgreSQL required")


def order(db, number):
    return submit_t1(db, json.dumps(dict(
        source="O", type="T1", order_number=number, message_id=number,
        supplier_code="S", plant_code="P", dispatch_date="2026-03-01",
        lines=[dict(line_number="1", part_number="A")],
    )).encode())


def status(db, name, *numbers, trip="TR"):
    return submit_status(db, json.dumps(dict(
        source="C", type="STATUS", event_id=name, message_id=name, trip_reference=trip,
        event_type="PICKUP", event_time="2026-03-01T10:00:00Z",
        order_references=[dict(order_source="O", order_number=n) for n in numbers],
    )).encode())


def advice(db, name, *numbers, part="A"):
    return submit_asn(db, json.dumps(dict(
        source="D", type="ASN", advice_number=name, message_id=name,
        supplier_code="S", plant_code="P", dispatch_date="2026-03-02",
        lines=[dict(line_number=str(i), part_number=part, quantity="3", unit="PCE",
                    order_reference=dict(order_source="O", order_number=n, line_number="1")
                    if n else None) for i, n in enumerate(numbers, 1)],
    )).encode())


URL = "/api/v1/transport-trips/1/digital-transport-file"


@pytest.fixture
def client(db):
    with TestClient(create_app(db)) as http:
        yield http


def test_late_arrival_replay_lineage_and_pages(db, client):
    first = status(db, "E", "1", "2")
    status(db, "F", "1")
    one = order(db, "1")
    advice(db, "A", "1", "1")
    advice(db, "B", "2")
    advice(db, "unrelated", "9", None)
    before = client.get(URL).json()
    assert not before["complete"]
    old = before["unresolved"]["items"][0]["decision_id"]
    order(db, "2")
    assert status(db, "E", "1", "2").status == "duplicate"
    assert advice(db, "B", "2").status == "duplicate"
    queries = []

    @event.listens_for(db, "before_cursor_execute")
    def capture(conn, cursor, statement, params, context, many):
        if not statement.startswith("SET LOCAL"):
            queries.append(statement)

    data = client.get(URL).json()
    assert len(queries) == 1
    assert data["complete"] and data["covered_orders"] == 2
    assert data["unresolved"]["total"] == 0
    links = data["evidence"]["items"]
    assert len(links) == 6 and old not in {x["decision_id"] for x in links}
    assert all(x["rule_version"] == "exact.v1" for x in links)
    assert links[0]["submission_id"] == first.id
    assert links[0]["observed_submission_id"] == one.id
    assert links[0]["observed_artifact_id"] == data["orders"]["items"][0]["artifact_id"]
    assert links[0]["artifact_id"] == data["events"]["items"][0]["artifact_id"]
    for key in ("events", "orders", "asns", "evidence"):
        page = client.get(URL, params={key+"_limit": 1, key+"_offset": 1}).json()
        assert page[key]["items"] == data[key]["items"][1:2]
        assert page[key]["total"] == (6 if key == "evidence" else 2)
        assert page["complete"]
    assert client.get(URL+"?orders_offset=99").json()["complete"]
    assert client.get(URL+"?orders_limit=201").status_code == 422
    assert client.get(URL+"?asns_offset=-1").status_code == 422
    assert client.get(URL.replace("/1/", "/99/")).status_code == 404


def test_global_conflict_and_superseded_match(db, client):
    order(db, "1")
    status(db, "E", "1")
    advice(db, "A", "1")
    assert client.get(URL).json()["complete"]
    status(db, "F", "1", trip="OTHER")
    for path in (URL, URL.replace("/1/", "/2/")):
        data = client.get(path).json()
        assert not data["complete"]
        assert all(data[k]["total"] == 0 for k in ("orders", "asns", "evidence"))
        assert {x["finding"] for x in data["unresolved"]["items"]} == {"multiple_trips"}
    # A later withdrawal must remove the global conflict without deleting history.
    with db.begin() as conn:
        conn.execute(text("""
            INSERT INTO matching_decisions
                (kind,status_event_id,reference_position,outcome,reason,evidence,rule_version)
            SELECT kind,status_event_id,reference_position,'pending','order_not_found',
                   evidence - 'observed',rule_version
            FROM current_matching_decisions WHERE status_event_id=2
        """))
    assert client.get(URL).json()["complete"]
    assert client.get(URL.replace("/1/", "/2/")).json()["orders"]["total"] == 0


def test_partial_split_conflicting_and_unrelated_advice(db, client):
    for number in ("1", "2", "3"):
        order(db, number)
    status(db, "E", "1")
    status(db, "F", "2", trip="OTHER")
    advice(db, "clean", "1")
    advice(db, "unrelated", "2", None)
    assert client.get(URL).json()["complete"]
    advice(db, "partial", "1", None)
    advice(db, "split", "1", "2")
    advice(db, "standalone", "1", "3")
    advice(db, "conflict", "1", part="wrong")
    data = client.get(URL).json()
    assert not data["complete"] and data["covered_orders"] == 1
    assert [a["advice_number"] for a in data["asns"]["items"]] == ["clean"]
    assert data["evidence"]["total"] == 2
    findings = data["unresolved"]["items"]
    assert [x["finding"] for x in findings] == [
        "incomplete_asn", "missing_order_reference", "incomplete_asn", "different_trip",
        "incomplete_asn", "ungrouped_order", "part_mismatch",
    ]
    page = client.get(URL+"?unresolved_limit=1&unresolved_offset=6").json()
    assert page["unresolved"]["items"] == findings[-1:]
    assert page["unresolved"]["total"] == 7 and not page["complete"]


def test_missing_and_inconsistent_decisions(db, client):
    status(db, "empty")
    assert client.get(URL).json()["events"]["total"] == 1
    status(db, "E", "1")
    order(db, "1")
    assert not client.get(URL).json()["complete"]
    advice(db, "A", "1", "1")
    # Simulate an assertion awaiting backfill in this isolated test schema.
    with db.begin() as conn:
        conn.execute(text("""
            INSERT INTO status_order_references(status_event_id, position, order_source, order_number)
            VALUES (1, 0, 'O', '1')
        """))
        conn.execute(text("""
            INSERT INTO matching_decisions
                (kind,asn_id,asn_line_number,target_order_id,target_line_number,
                 outcome,reason,evidence,rule_version)
            SELECT kind,asn_id,asn_line_number,target_order_id,target_line_number,
                   outcome,reason,evidence - 'observed',rule_version
            FROM current_matching_decisions WHERE asn_line_number='2'
        """))
    data = client.get(URL).json()
    assert not data["complete"] and data["asns"]["total"] == 0
    assert not data["orders"]["items"][0]["covered"]
    assert [x["finding"] for x in data["unresolved"]["items"]] == [
        "missing_decision", "incomplete_asn", "inconsistent_decision",
    ]


def test_one_advice_covers_two_orders_only_with_all_line_decisions(db, client):
    status(db, "E", "1", "2")
    order(db, "1")
    order(db, "2")
    receipt = advice(db, "both", "1", "2")
    data = client.get(URL).json()
    assert data["complete"] and data["covered_orders"] == 2
    assert data["asns"]["total"] == 1
    assert data["asns"]["items"][0]["submission_id"] == receipt.id
    # Model legacy data where one canonical line has never been evaluated.
    with db.begin() as conn:
        conn.execute(text("""
            INSERT INTO despatch_advice_lines
                (asn_id, position, line_number, part_number, quantity, unit,
                 order_number, order_source, order_line_number)
            VALUES (1, 2, '3', 'A', 1, 'PCE', '1', 'O', '1')
        """))
    data = client.get(URL).json()
    assert not data["complete"] and data["covered_orders"] == 0
    assert data["asns"]["total"] == 0
    assert data["orders"]["total"] == 2
    missing = data["unresolved"]["items"][-1]
    assert missing["finding"] == "missing_decision" and missing["decision_id"] is None
