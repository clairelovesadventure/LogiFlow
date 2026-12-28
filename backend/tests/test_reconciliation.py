"""Hand-authored observations and expected Silver quantities."""

import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from api import create_app
from persistence import submit_asn, submit_status, submit_t1

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DB_PASSWORD"), reason="PostgreSQL required")
EXPECTED = json.loads((Path(__file__).resolve().parents[2] /
                       "data/fixtures/reconciliation/expected.json").read_text())
ORDER = "/api/v1/transport-orders/1/reconciliation"
TRIP = "/api/v1/transport-trips/1/reconciliation"
HEADER = dict(supplier_code="S", plant_code="P", dispatch_date="2026-03-01")


def order(db, number="O", lines=("1",)):
    return submit_t1(db, json.dumps(dict(
        **HEADER, source="T", type="T1", order_number=number, message_id=number,
        lines=[dict(line_number=n, part_number="A") for n in lines],
    )).encode())


def status(db, name="E", trip="TR", numbers=("O",)):
    return submit_status(db, json.dumps(dict(
        type="STATUS", source="C", event_id=name, message_id=name, trip_reference=trip,
        event_type="ARRIVED", event_time="2026-03-01T10:00:00Z",
        order_references=[dict(order_source="T", order_number=n) for n in numbers],
    )).encode())


def line(q="3", unit="PCE", target="1", number="O"):
    return dict(quantity=q, unit=unit, part_number="A", order_reference=(
        dict(order_source="T", order_number=number, line_number=target) if number else None
    ))


def advice(db, name, *lines, indent=None):
    data = dict(**HEADER, source="D", type="ASN", message_id=name, advice_number=name,
                lines=[dict(item, line_number=str(i)) for i, item in enumerate(lines, 1)])
    return submit_asn(db, json.dumps(data, indent=indent).encode())


@pytest.fixture
def client(db):
    with TestClient(create_app(db)) as http:
        yield http


def read(client, path=ORDER, **params):
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    result = response.json()
    assert {k: result[k] for k in EXPECTED["comparisons"]} == EXPECTED["comparisons"]
    return result


def codes(data):
    return sorted(item["code"] for item in data["findings"]["items"])


def quantity(data):
    return data["groups"]["items"][0]["reported_despatched"] if data["groups"]["total"] else None


def test_replay_revisions_and_distinct_despatches(db, client):
    order(db)
    status(db)
    status(db, "E2")
    first = advice(db, "A", line())
    advice(db, "B", line("5"))
    assert advice(db, "A", line()).status == "duplicate"
    assert advice(db, "A", line("3.000"), indent=2).status == "duplicate"
    assert advice(db, "A", line("9")).status == "conflict"
    assert advice(db, "invalid", line("0")).status == "validation_error"
    for case in ("split_3_5_replay_3", "distinct_3_5_3"):
        expected = EXPECTED[case]
        for path in (ORDER, TRIP):
            result = read(client, path)
            assert quantity(result) == expected["quantity"]
            assert result["asn_count"] == expected["headers"]
            assert result["line_count"] == expected["lines"]
            assert codes(result) == ["missing_comparison_evidence"]
            item = result["contributions"]["items"][0]
            with db.connect() as conn:
                decision, artifact = conn.execute(text("""
                    SELECT d.id, s.artifact_id FROM current_matching_decisions d
                    JOIN submissions s ON s.id=:id WHERE d.asn_id=1
                """), {"id": first.id}).one()
            assert item == dict(order_id=1, order_line_number="1", part_number="A", unit="PCE",
                                quantity="3", asn_id=1, asn_line_number="1", decision_id=decision,
                                rule_version="exact.v1", submission_id=first.id, artifact_id=artifact)
        if case == "split_3_5_replay_3":
            advice(db, "C", line())


def test_exact_groups_coverage_pagination_and_read_only(db, client, request):
    order(db, lines=("1", "2"))
    status(db)
    big = line("999999999999.999999", "KG", "2")
    advice(db, "A", line("0.100001", "KG"), line(), big)
    advice(db, "B", line("0.2", "KG"), big)
    @event.listens_for(db, "begin")
    def enforce_read_only(conn):
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")

    request.addfinalizer(lambda: event.remove(db, "begin", enforce_read_only))
    statements = []

    @event.listens_for(db, "before_cursor_execute")
    def capture(conn, cursor, statement, params, context, many):
        if not statement.startswith("SET "):
            statements.append(statement)

    for path in (ORDER, TRIP):
        statements.clear()
        data = read(client, path)
        assert len(statements) == 1 and statements[0].strip().startswith("WITH")
        assert not {"INSERT", "UPDATE", "DELETE", "MERGE"} & set(statements[0].upper().split())
        assert data["order_line_count"] == data["covered_order_line_count"] == 2
        assert data["asn_count"] == 2 and data["line_count"] == 5
        assert codes(data) == sorted(EXPECTED["mixed_units"])
        assert [(g["order_line_number"], g["unit"], g["reported_despatched"])
                for g in data["groups"]["items"]] == [
            ("1", "KG", EXPECTED["kg_0.100001_plus_0.2"]), ("1", "PCE", "3"),
            ("2", "KG", EXPECTED["two_maximum_kg"]),
        ]
        for key in ("groups", "contributions", "findings"):
            page = read(client, path, **{key+"_limit": 1, key+"_offset": 1})
            assert page[key]["items"] == data[key]["items"][1:2]
            assert page[key]["total"] == data[key]["total"]
            assert page | {key: data[key]} == data
            assert client.get(path, params={key+"_limit": 201}).status_code == 422
            assert client.get(path, params={key+"_offset": -1}).status_code == 422
        assert read(client, path, groups_offset=999)["line_count"] == 5
        assert client.get(path.replace("/1/", "/99/")).status_code == 404


def test_arrival_status_is_no_receipt_and_late_order_resolves_pending(db, client):
    status(db, numbers=("O", "late"))
    order(db)
    for path in (ORDER, TRIP):
        data = read(client, path)
        assert quantity(data) is None and data["covered_order_line_count"] == 0
        assert set(EXPECTED["no_despatch"]) <= set(codes(data))
    advice(db, "A", line(number="late"))
    with db.connect() as conn:
        old = conn.scalar(text("SELECT id FROM current_matching_decisions WHERE asn_id=1"))
    assert quantity(read(client, TRIP)) is None
    order(db, "late")
    data = read(client, TRIP)
    assert quantity(data) == "3" and data["covered_order_line_count"] == 1
    assert data["order_line_count"] == 2
    assert data["contributions"]["items"][0]["decision_id"] != old
    assert "missing_despatch_evidence" in codes(data)
    assert quantity(read(client)) is None


def test_partial_conflicting_and_unmatched_lines(db, client):
    order(db)
    status(db)
    advice(db, "A", line(), line(number=None), line() | {"part_number": "wrong"},
           line(target=None))
    for scope, path in (("order", ORDER), ("trip", TRIP)):
        result = read(client, path)
        assert quantity(result) == EXPECTED["partial_advice"][scope]
        reasons = {x["reason"] for x in result["findings"]["items"]}
        assert {"part_mismatch", "missing_order_line_number"} <= reasons
        if scope == "trip":
            assert {"incomplete_asn", "missing_order_reference"} <= reasons
            assert result["contributions"]["total"] == 0


def test_disputes_and_spanning_advice(db, client):
    order(db)
    order(db, "other")
    status(db)
    advice(db, "A", line())
    assert quantity(read(client, TRIP)) == "3"
    status(db, "E2", "second", ("other",))
    advice(db, "B", line("5"), line(number="other"))
    second = TRIP.replace("/1/", "/2/")
    assert quantity(read(client, TRIP)) == "3"
    assert quantity(read(client, second)) is None
    assert quantity(read(client)) == "8"
    status(db, "E3", "second")
    expected = EXPECTED["disputed_order"]
    for path in (TRIP, second):
        result = read(client, path)
        assert quantity(result) == expected["trip"]
        assert result["contributions"]["total"] == 0
        assert "multiple_trips" in {x["reason"] for x in result["findings"]["items"]}

    result = read(client)
    assert result["asn_count"] == expected["headers"]
    assert result["line_count"] == result["contributions"]["total"] == expected["lines"]
    assert result["groups"]["items"] == [dict(
        order_id=1, order_line_number="1", part_number="A", unit="PCE",
        reported_despatched=expected["order"], asn_count=expected["headers"], line_count=expected["lines"],
    )]
    assert [(item["asn_id"], item["asn_line_number"], item["quantity"])
            for item in result["contributions"]["items"]] == [(1, "1", "3"), (2, "1", "5")]


def test_superseded_match_and_inconsistent_current_evidence(db, client):
    order(db)
    status(db)
    advice(db, "A", line(), line())
    assert quantity(read(client)) == "6"
    with db.begin() as conn:
        conn.execute(text("""
            INSERT INTO matching_decisions
                (kind,asn_id,asn_line_number,outcome,reason,evidence,rule_version)
            SELECT kind,asn_id,asn_line_number,'pending','order_not_found',
                   evidence - 'observed',rule_version
            FROM current_matching_decisions WHERE asn_line_number='1'
        """))
        conn.execute(text("""
            INSERT INTO matching_decisions
                (kind,asn_id,asn_line_number,target_order_id,target_line_number,
                 outcome,reason,evidence,rule_version)
            SELECT kind,asn_id,asn_line_number,target_order_id,target_line_number,
                   outcome,reason,evidence - 'observed',rule_version
            FROM current_matching_decisions WHERE asn_line_number='2'
        """))
    for path in (ORDER, TRIP):
        data = read(client, path)
        assert quantity(data) is None
        assert data["asn_count"] == data["line_count"] == 0
        assert {x["reason"] for x in data["findings"]["items"] if x["asn_id"]} == {
            "order_not_found", "inconsistent_decision",
        }


def test_legacy_target_before_backfill(db, client):
    from alembic import command
    from alembic.config import Config

    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    order(db, lines=("1", "2"))
    status(db)
    advice(db, "A", line())
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.downgrade(config, "0006_exact_matching")
        conn.exec_driver_sql("UPDATE matching_decisions SET target_line_number='2' WHERE asn_id=1")
        command.upgrade(config, "head")
    for path in (ORDER, TRIP):
        data = read(client, path)
        assert quantity(data) is None
        assert "inconsistent_decision" in {x["reason"] for x in data["findings"]["items"]}
