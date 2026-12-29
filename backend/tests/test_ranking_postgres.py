"""Independent canonical examples for advisory evaluation history."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from api import create_app
from persistence import submit_asn, submit_status, submit_t1
from ranking_store import current, historical, history, refresh

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DB_PASSWORD"), reason="PostgreSQL required")
HEADER = dict(supplier_code="S", plant_code="P", dispatch_date="2026-03-01")


def order(db, number="O", count=1, part="A", **changes):
    data = dict(HEADER, type="T1", source="T", order_number=number, message_id=number,
                lines=[dict(line_number=str(i+1), part_number=part) for i in range(count)])
    submit_t1(db, json.dumps(data | changes).encode())


def advice(db, ref=None, name="D"):
    data = dict(HEADER, type="ASN", source="D", message_id=name, advice_number=name,
                lines=[dict(line_number="L", part_number="A", quantity="3", unit="PCE",
                            order_reference=ref)])
    submit_asn(db, json.dumps(data).encode())


def status(db, issuer=None):
    data = dict(type="STATUS", source="C", event_id="E", message_id="E", trip_reference="TR",
                event_type="ARRIVED", event_time="2026-03-01T10:00:00Z", plant_code="P",
                order_references=[dict(order_source=issuer, order_number="O")])
    submit_status(db, json.dumps(data).encode())


def scalar(db, sql):
    with db.begin() as conn:
        return conn.scalar(text(sql))


def test_concurrent_refresh_and_atomic_failure(db):
    order(db, count=2)
    advice(db)
    with db.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE match_candidates ADD CONSTRAINT fail CHECK (target_line_number <> '2')")
    with pytest.raises(DBAPIError):
        refresh(db, 1)
    assert scalar(db, "SELECT count(*) FROM candidate_evaluations") == 0
    assert scalar(db, "SELECT count(*) FROM match_candidates") == 0
    with db.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE match_candidates DROP CONSTRAINT fail")
    with ThreadPoolExecutor(4) as workers:
        results = list(workers.map(lambda _: refresh(db, 1), range(4)))
    assert len({r["id"] for r in results}) == 1
    assert scalar(db, "SELECT count(*) FROM candidate_evaluations") == 1
    assert scalar(db, "SELECT count(*) FROM match_candidates") == 2


def test_late_order_and_history(db):
    order(db)
    advice(db)
    first = refresh(db, 1)
    assert first == current(db, 1) == refresh(db, 1)
    assert first["policy_version"] == "rank.v1"
    assert first["outcome"] == "ranked"
    assert first["source_submission_id"] == first["source_artifact_id"] == 2
    item, = first["candidates"]
    assert item["target_submission_id"] == item["target_artifact_id"] == 1
    assert item["score"] == 50 and item["evidence"][-1]["points"] == 10
    order(db, "B")
    assert current(db, 1) is None
    tied = refresh(db, 1)
    assert tied["outcome"] == "ambiguous"
    assert [(r["target_order_id"], r["semantic_rank"]) for r in tied["candidates"]] == [(2, 1), (1, 1)]
    with db.begin() as conn:
        conn.exec_driver_sql("UPDATE transport_orders SET dispatch_date='2026-03-02' WHERE id=2")
    assert current(db, 1) is None
    latest = refresh(db, 1)
    assert [r["score"] for r in latest["candidates"]] == [50, 46]
    with db.begin() as conn:
        conn.exec_driver_sql("UPDATE despatch_advices SET dispatch_date='2026-03-03'")
    assert current(db, 1) is None
    assert historical(db, first["id"]) == first
    assert [r["id"] for r in history(db, 1)] == [latest["id"], tied["id"], first["id"]]


def test_filter_before_limit_and_overflow(db):
    order(db, "A", 101, "X")
    order(db, "B", 100)
    advice(db)
    assert len(refresh(db, 1)["candidates"]) == 100
    order(db, "C")
    assert current(db, 1) is None
    result = refresh(db, 1)
    assert result["outcome"] == "overflow" and result["candidates"] == []
    assert result["pool_size"] == 101


def test_status_scope_and_asn_assertions(db):
    order(db, "X")
    order(db, "O", 2)
    order(db, "O", source="U", plant_code="Q")
    status(db)
    advice(db, dict(order_number="O", line_number="2"))
    for decision, line in [(1, None), (2, "2")]:
        row, = refresh(db, decision)["candidates"]
        assert (row["target_order_id"], row["target_line_number"]) == (2, line)


def test_current_exact_decision_required(db):
    status(db, "T")
    first = refresh(db, 1)
    assert first["outcome"] == "blocked"
    order(db)
    assert current(db, 1) is None
    for decision in (1, 2):
        with pytest.raises(ValueError):
            refresh(db, decision)
    assert history(db, 2)[0]["id"] == first["id"]


def test_advisory_only(db):
    order(db)
    status(db, "T")
    advice(db, dict(order_source="T", order_number="O", line_number="1"))
    advice(db, name="X")
    with TestClient(create_app(db)) as client:
        base = "/api/v1/transport-orders/1/"
        assert client.post(base + "publication").is_success

        def snapshot():
            responses = [client.get(path) for path in [
                base + "published-facts", base + "reconciliation",
                "/api/v1/transport-trips/1/digital-transport-file"]]
            assert all(r.is_success for r in responses)
            return [r.json() for r in responses], scalar(db, "SELECT jsonb_agg(d ORDER BY id) FROM matching_decisions d")

        before = snapshot()
        assert refresh(db, 3)["outcome"] == "ranked"
        assert snapshot() == before


def migrate(db, operation, revision):
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    with db.begin() as conn:
        config.attributes["connection"] = conn
        operation(config, revision)


def test_migration_and_integrity(db):
    migrate(db, command.downgrade, "0009_batch_format")
    order(db)
    advice(db)
    status(db)
    migrate(db, command.upgrade, "head")
    first = refresh(db, 1)
    refresh(db, 2)
    order(db, "B")
    for sql in [
        "UPDATE candidate_evaluations SET reason='changed'",
        "DELETE FROM candidate_evaluations", "DELETE FROM match_candidates",
        "UPDATE match_candidates SET score=1", "TRUNCATE match_candidates",
    ]:
        with pytest.raises(DBAPIError, match="Immutable candidate history"), db.begin() as conn:
            conn.exec_driver_sql(sql)
    with pytest.raises(DBAPIError, match="foreign key"), db.begin() as conn:
        conn.exec_driver_sql("""INSERT INTO candidate_evaluations OVERRIDING SYSTEM VALUE
           SELECT (jsonb_populate_record(NULL::candidate_evaluations,
             to_jsonb(e) || '{"id":99,"decision_id":2}')).*
           FROM candidate_evaluations e WHERE id=1""")
    # Use an unused display position so the primary key cannot mask another failure.
    extra = dict(target_order_id=2, target_submission_id=4, target_artifact_id=4)
    for change, error in [
        (dict(target_line_number="missing"), "foreign key"),
        (dict(target_line_number=None), "check constraint"),
        (dict(evaluation_id=2), "foreign key"),
        (dict(target_submission_id=2), "Invalid ranking creator"),
        (extra, "Incomplete or extended ranking"),
    ]:
        with pytest.raises(DBAPIError, match=error), db.begin() as conn:
            conn.execute(text("""INSERT INTO match_candidates
                SELECT (jsonb_populate_record(NULL::match_candidates,
                    to_jsonb(c) || CAST(:change AS jsonb))).*
                FROM match_candidates c WHERE evaluation_id=1"""),
                {"change": json.dumps(dict(change, display_position=2))})
    with pytest.raises(DBAPIError, match="candidate history"):
        migrate(db, command.downgrade, "0009_batch_format")
    assert historical(db, 1) == first


def test_empty_pool_and_missing_creator(db):
    advice(db)
    empty = refresh(db, 1)
    assert empty["outcome"] == "no_candidates"
    order(db)
    assert current(db, 1) is None
    ranked = refresh(db, 1)
    assert ranked["outcome"] == "ranked"
    with db.begin() as conn:
        conn.exec_driver_sql("UPDATE submissions SET status='duplicate' WHERE id=2")
    assert current(db, 1) is None
    with pytest.raises(ValueError):
        refresh(db, 1)
    assert historical(db, ranked["id"]) == ranked
