"""Independent despatch observations and lifecycle expectations."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import DBAPIError

from api import create_app
from matching_store import lock_matching
from persistence import submit_asn, submit_status, submit_t1

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DB_PASSWORD"), reason="PostgreSQL required")
BACKEND = Path(__file__).resolve().parents[1]
EXPECTED = json.loads((BACKEND.parent / "data/fixtures/publication/expected.json").read_text())
POST = "/api/v1/transport-orders/1/publication"
GET = "/api/v1/transport-orders/1/published-facts"
HISTORY = "/api/v1/published-facts/1/history"
HEADER = dict(supplier_code="S", plant_code="P", dispatch_date="2026-03-01")
LINE = dict(part_number="A", quantity="3", unit="PCE",
            order_reference=dict(order_source="T", order_number="O", line_number="01"))


def order(db):
    return submit_t1(db, json.dumps(dict(
        **HEADER, type="T1", source="T", message_id="M", order_number="O",
        lines=[dict(line_number=n, part_number="A") for n in ("01", "02")],
    )).encode())


def advice(db, name="A", *lines):
    return submit_asn(db, json.dumps(dict(
        **HEADER, type="ASN", source="D", message_id=name, advice_number=name,
        lines=[dict(item, line_number=str(i)) for i, item in enumerate(lines or [LINE], 1)],
    )).encode())


@pytest.fixture
def client(db):
    with TestClient(create_app(db)) as http:
        yield http


def execute(db, statement):
    with db.begin() as conn:
        return conn.exec_driver_sql(statement)


def replace_decision(conn):
    conn.exec_driver_sql("""
        INSERT INTO matching_decisions
            (kind,asn_id,asn_line_number,target_order_id,target_line_number,
             outcome,reason,evidence,rule_version)
        SELECT kind,asn_id,asn_line_number,target_order_id,target_line_number,
               outcome,reason,evidence,rule_version FROM current_matching_decisions
        WHERE asn_id=1
    """)


def test_trigger_lineage_and_idempotency(db, client):
    target = order(db)
    source = advice(db)
    assert client.get(GET).json()["totals"]["total"] == 0
    assert client.post(POST).json() == EXPECTED["first"]
    assert advice(db).status == "duplicate"
    assert client.post(POST).json() == EXPECTED["repeat"]
    result = client.get(GET).json()
    fact, = result["facts"]["items"]
    assert fact["source_submission_id"] == source.id and fact["target_submission_id"] == target.id
    assert fact["source_artifact_id"] == 2 and fact["target_artifact_id"] == 1
    assert (fact["asn_id"], fact["asn_line_number"], fact["asn_position"]) == (1, "1", 0)
    assert (fact["order_id"], fact["order_line_number"], fact["part_number"]) == (1, "01", "A")
    assert fact["actor"] == "system" and fact["policy_version"] == "publication.v1"
    assert fact["decision_id"] == 1 and fact["rule_version"] == "exact.v1"
    assert fact["quantity"] == "3" and fact["unit"] == "PCE"
    assert client.get(HISTORY).json()["events"]["total"] == 1
    advice(db, "B", LINE | dict(quantity="5"))
    assert client.get(GET).json()["totals"]["items"][0]["reported_despatched"] == "3"
    assert client.post(POST).json()["published"] == 1
    assert client.get(GET).json()["totals"]["items"][0]["reported_despatched"] == "8"


def test_context_permissions_precision_and_pages(db, client):
    order(db)
    for name in ("X", "Y"):
        submit_status(db, json.dumps(dict(
            source="C", type="STATUS", event_id=name, message_id=name, trip_reference=name,
            event_type="ARRIVED", event_time="2026-03-01T10:00:00Z",
            order_references=[dict(order_source="T", order_number="O")],
        )).encode())
    advice(db, "A", LINE, LINE | dict(order_reference=None), LINE | dict(part_number="B"))
    advice(db, "B", LINE | dict(quantity="5"), LINE | dict(quantity="0.100001", unit="KG"),
           LINE | dict(quantity="0.2", unit="KG"))
    assert client.post(POST).json() == dict(published=4, unchanged=0, superseded=0, excluded=1)
    data = client.get(GET).json()
    assert {g["unit"]: g["reported_despatched"] for g in data["totals"]["items"]} == EXPECTED["totals"]
    assert all(data[k] is None for k in ("planned", "promised", "received"))
    page = client.get(GET+"?facts_limit=1&facts_offset=1&totals_limit=1").json()
    assert page["facts"]["total"] == 4 and page["facts"]["items"] == data["facts"]["items"][1:2]
    assert page["totals"]["total"] == 2 and page["totals"]["items"] == data["totals"]["items"][:1]
    assert client.get(GET+"?facts_limit=201").status_code == 422
    assert client.get(HISTORY+"?events_offset=-1").status_code == 422
    for path in (GET, HISTORY, POST):
        assert client.request("POST" if path == POST else "GET", path.replace("/1/", "/99/")).status_code == 404


@pytest.mark.parametrize("change", [
    "DELETE FROM matching_decisions",
    "UPDATE submissions SET artifact_id=1 WHERE ingestion_type='ASN'",
    "UPDATE source_artifacts SET raw='invalid' WHERE id=1",
    "UPDATE despatch_advice_lines SET position=4",
    "UPDATE despatch_advice_lines SET quantity=7",
    "UPDATE matching_decisions SET evidence=evidence-'observed'",
    "UPDATE submissions SET status='duplicate' WHERE ingestion_type='T1'",
    "UPDATE submissions SET ingestion_type='STATUS' WHERE ingestion_type='ASN'",
    """UPDATE submissions SET issues='[{"code":"unknown_warning"}]' WHERE ingestion_type='T1'""",
    """INSERT INTO submissions(artifact_id, logical_message_id, ingestion_type, status, completed_at)
       SELECT artifact_id, logical_message_id, ingestion_type, status, completed_at
       FROM submissions WHERE ingestion_type='ASN'""",
])
def test_unverified_inputs(db, client, change):
    order(db)
    advice(db)
    execute(db, change)
    assert client.post(POST).json() == EXPECTED["excluded"]
    assert client.get(GET).json()["facts"]["total"] == 0


def test_pending_unmatched_and_conflict(db, client):
    advice(db)
    assert client.post(POST).status_code == 404
    order(db)
    advice(db, "B", LINE | dict(order_reference=dict(order_source="T", order_number="O")))
    advice(db, "C", LINE | dict(part_number="wrong"))
    assert client.post(POST).json()["excluded"] == 2
    execute(db, """
        INSERT INTO matching_decisions(kind,asn_id,asn_line_number,outcome,reason,evidence,rule_version)
        SELECT kind,asn_id,asn_line_number,'pending','order_not_found',evidence-'observed',rule_version
        FROM current_matching_decisions WHERE asn_id=1
    """)
    assert client.get(GET).json()["facts"]["total"] == 0
    assert client.post(POST).json() == dict(published=0, unchanged=0, superseded=1, excluded=3)


def test_stale_replacement_and_atomic_audit_failure(db, client):
    order(db)
    advice(db)
    client.post(POST)
    with db.begin() as conn:
        replace_decision(conn)
    assert client.get(GET).json()["facts"]["total"] == 0
    execute(db, """ALTER TABLE publication_audit ADD CONSTRAINT force_failure
                   CHECK (event_type <> 'published') NOT VALID""")
    failed = client.post(POST)
    assert failed.status_code == 503 and failed.json() == {"code": "database_unavailable"}
    history = client.get(HISTORY).json()
    assert history["versions"]["total"] == history["events"]["total"] == 1
    assert history["versions"]["items"][0]["superseded_at"] is None
    execute(db, "ALTER TABLE publication_audit DROP CONSTRAINT force_failure")
    assert client.post(POST).json() == EXPECTED["replace"]
    history = client.get(HISTORY).json()
    assert [x["event_type"] for x in history["events"]["items"]] == EXPECTED["events"]
    assert [x["decision_id"] for x in history["versions"]["items"]] == [1, 2]
    assert client.get(GET).json()["facts"]["items"][0]["decision_id"] == 2
    assert client.get(HISTORY+"?versions_offset=1&events_limit=1").json()["events"]["total"] == 3


@pytest.mark.parametrize("change", [
    "UPDATE despatch_advice_lines SET quantity=7",
    "UPDATE despatch_advice_lines SET unit='KG'",
    "UPDATE submissions SET status='duplicate' WHERE ingestion_type='ASN'",
    "UPDATE matching_decisions SET evidence=evidence-'observed'",
])
def test_current_rechecks_snapshot(db, client, change):
    order(db)
    advice(db)
    client.post(POST)
    execute(db, change)
    assert client.get(GET).json()["totals"]["total"] == 0
    assert client.get(HISTORY).json()["versions"]["items"][0]["quantity"] == "3"


def test_serialized_publication(db, client):
    order(db)
    advice(db)
    waiting = Event()

    @event.listens_for(db, "before_cursor_execute")
    def observe(conn, cursor, statement, params, context, many):
        if "pg_advisory_xact_lock" in statement:
            waiting.set()

    with ThreadPoolExecutor(max_workers=2) as pool:
        with db.begin() as conn:
            lock_matching(conn)
            waiting.clear()
            first = pool.submit(client.post, POST)
            assert waiting.wait(5) and not first.done()
            replace_decision(conn)
            second = pool.submit(client.post, POST)
        results = [f.result().json() for f in (first, second)]
    assert EXPECTED["first"] in results and EXPECTED["repeat"] in results
    assert client.get(GET).json()["facts"]["items"][0]["decision_id"] == 2
    assert client.get(HISTORY).json()["events"]["total"] == 1


def test_constraints_and_migration(db, client):
    config = Config(str(BACKEND / "alembic.ini"))
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.downgrade(config, "0007_exact_targets")
    order(db)
    advice(db)
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
    assert client.post(POST).json() == EXPECTED["first"]
    for statement in (
        "UPDATE published_despatch_facts SET quantity=7",
        "DELETE FROM published_despatch_facts",
        "DELETE FROM publication_audit",
        "UPDATE publication_audit SET actor='system'",
        "TRUNCATE publication_audit",
    ):
        with pytest.raises(DBAPIError):
            execute(db, statement)
    execute(db, "UPDATE published_despatch_facts SET superseded_at=clock_timestamp()")
    with pytest.raises(DBAPIError):
        execute(db, "UPDATE published_despatch_facts SET superseded_at=NULL")
    with pytest.raises(DBAPIError, match="foreign key"):
        execute(db, """
            INSERT INTO published_despatch_facts
                (asn_id,asn_line_number,asn_position,order_id,order_line_number,part_number,
                 quantity,unit,decision_id,rule_version,policy_version,source_submission_id,
                 target_submission_id,source_artifact_id,target_artifact_id)
            SELECT asn_id,asn_line_number,asn_position,order_id,'02',part_number,quantity,unit,
                   decision_id,rule_version,policy_version,source_submission_id,target_submission_id,
                   source_artifact_id,target_artifact_id FROM published_despatch_facts
        """)
    with pytest.raises(DBAPIError):
        with db.begin() as conn:
            config.attributes["connection"] = conn
            command.downgrade(config, "0007_exact_targets")


def test_normalized_target_and_large_totals(db, client):
    submit_t1(db, json.dumps(dict(
        **HEADER, type="T1", source="SYN-A", message_id="M", order_number=" O ",
        lines=[dict(line_number="01", part_number="A")],
    )).encode())
    line = dict(LINE, quantity="999999999999.999999", unit="KG",
                order_reference=dict(LINE["order_reference"], order_source="SYN-A"))
    advice(db, "A", line)
    advice(db, "B", line)
    assert client.post(POST, json={"actor": "outsider"}).json()["published"] == 2
    data = client.get(GET).json()
    assert data["totals"]["items"][0]["reported_despatched"] == "1999999999999.999998"
    assert all(f["actor"] == "system" for f in data["facts"]["items"])
    assert client.get(HISTORY).json()["events"]["items"][0]["actor"] == "system"


def test_republish_after_creator_issue_clears(db, client):
    order(db)
    advice(db)
    assert client.post(POST).json() == EXPECTED["first"]
    execute(db, """UPDATE submissions SET issues='[{"code":"unknown"}]' WHERE ingestion_type='ASN'""")
    assert client.get(GET).json()["facts"]["total"] == 0
    assert client.post(POST).json()["superseded"] == 1
    assert client.post(POST).json() == EXPECTED["excluded"]
    execute(db, "UPDATE submissions SET issues='[]' WHERE ingestion_type='ASN'")
    assert client.get(GET).json()["facts"]["total"] == 0
    assert client.post(POST).json() == EXPECTED["first"]
    history = client.get(HISTORY.replace("/1/", "/2/")).json()
    assert [v["id"] for v in history["versions"]["items"]] == [1, 2]
    assert [e["event_type"] for e in history["events"]["items"]] == EXPECTED["events"]


def test_replacement_across_targets_preserves_line_history(db, client):
    # Simulate a historical edge from before 0007 enforced scoped targets.
    order(db)
    submit_t1(db, json.dumps(dict(
        **HEADER, type="T1", source="T", message_id="other", order_number="other",
        lines=[dict(line_number="01", part_number="A")],
    )).encode())
    advice(db)
    config = Config(str(BACKEND / "alembic.ini"))
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.downgrade(config, "0006_exact_matching")
        conn.exec_driver_sql("""
            INSERT INTO matching_decisions
                (kind,asn_id,asn_line_number,target_order_id,target_line_number,
                 outcome,reason,evidence,rule_version)
            SELECT kind,asn_id,asn_line_number,2,target_line_number,
                   outcome,reason,evidence,rule_version FROM matching_decisions WHERE id=1
        """)
        command.upgrade(config, "head")
        # Seed an obsolete stored snapshot directly. The public operation
        # must never accept this legacy edge as a verified relationship.
        conn.exec_driver_sql("""
            INSERT INTO published_despatch_facts
                (asn_id,asn_line_number,asn_position,order_id,order_line_number,part_number,
                 quantity,unit,decision_id,rule_version,policy_version,source_submission_id,
                 target_submission_id,source_artifact_id,target_artifact_id)
            VALUES (1,'1',0,2,'01','A',3,'PCE',2,'exact.v1','publication.v1',3,2,3,2)
        """)
        conn.exec_driver_sql("""
            INSERT INTO matching_decisions
                (kind,asn_id,asn_line_number,target_order_id,target_line_number,
                 outcome,reason,evidence,rule_version)
            SELECT kind,asn_id,asn_line_number,target_order_id,target_line_number,
                   outcome,reason,evidence,rule_version FROM matching_decisions WHERE id=1
        """)
    assert client.get(GET.replace("/1/", "/2/")).json()["facts"]["total"] == 0
    assert client.post(POST).json() == EXPECTED["replace"]
    history = client.get(HISTORY).json()
    assert [v["order_id"] for v in history["versions"]["items"]] == [2, 1]
    assert [e["event_type"] for e in history["events"]["items"]] == EXPECTED["events"]


def assert_provenance_blocked(client):
    current = client.get(GET).json()
    assert current["facts"]["total"] == current["totals"]["total"] == 0
    assert client.post(POST).json() == EXPECTED["excluded"] | {"superseded": 1}
    assert client.post(POST).json() == EXPECTED["excluded"]
    assert client.get(HISTORY).json()["versions"]["total"] == 1


@pytest.mark.parametrize("kind", ["T1", "ASN"])
@pytest.mark.parametrize("fault", ["duplicate_key", "missing", "type", "extra", "duplicate_line"])
def test_strict_creator_contract(db, client, kind, fault):
    order(db)
    advice(db)
    assert client.post(POST).json() == EXPECTED["first"]
    with db.begin() as conn:
        key, raw = conn.exec_driver_sql("""
            SELECT a.id, a.raw FROM source_artifacts a JOIN submissions s ON s.artifact_id=a.id
            WHERE s.ingestion_type=%s
        """, (kind,)).one()
        doc = json.loads(raw)
        if fault == "missing":
            del doc["dispatch_date"]
        elif fault == "type":
            doc["dispatch_date"] = 20260301
        elif fault == "extra":
            doc["lines"][0]["unexpected"] = True
        elif fault == "duplicate_line":
            doc["lines"].append(doc["lines"][0])
        raw = json.dumps(doc).encode()
        if fault == "duplicate_key":
            raw = raw.replace(b'"part_number":', b'"part_number":"other","part_number":', 1)
        conn.exec_driver_sql("UPDATE source_artifacts SET raw=%s WHERE id=%s", (raw, key))
    assert_provenance_blocked(client)


@pytest.mark.parametrize("replacement", [" other ", 123, "123", " 123 "],
                         ids=["forged-trim", "numeric-id", "spurious-change", "missing-change"])
def test_recompute_t1_normalization(db, client, replacement):
    doc = dict(**HEADER, type="T1", source="SYN-A", message_id="M", order_number=" 123 ",
               lines=[dict(line_number="01", part_number="A")])
    submit_t1(db, json.dumps(doc).encode())
    advice(db, "A", LINE | dict(order_reference=dict(order_source="SYN-A", order_number="123",
                                                     line_number="01")))
    assert client.post(POST).json() == EXPECTED["first"]
    assert client.get(GET).json()["facts"]["total"] == 1
    with db.begin() as conn:
        doc["order_number"] = replacement
        conn.exec_driver_sql("UPDATE source_artifacts SET raw=%s WHERE id=1", (json.dumps(doc).encode(),))
        if replacement == " other ":
            forged_changes = [{"before": replacement, "after": "123", "location": ["order_number"],
                               "rule_version": "SYN-A.order-trim.v1"}]
            conn.exec_driver_sql("UPDATE submissions SET changes=%s::jsonb WHERE id=1",
                                 (json.dumps(forged_changes),))
        elif replacement == " 123 ":
            conn.exec_driver_sql("UPDATE submissions SET changes='[]' WHERE id=1")
    assert_provenance_blocked(client)


def test_current_read_uses_one_snapshot_across_provenance_and_totals(db, client):
    order(db)
    advice(db)
    assert client.post(POST).json() == EXPECTED["first"]
    changed = False

    @event.listens_for(db, "before_cursor_execute")
    def update_between_reads(conn, cursor, statement, params, context, many):
        nonlocal changed
        if not changed and "trusted AS (" in statement:
            with db.begin() as writer:
                lock_matching(writer)
                replace_decision(writer)
            changed = True

    current = client.get(GET).json()
    assert changed
    assert current["facts"]["items"][0]["decision_id"] == 1
    assert current["totals"]["items"][0]["reported_despatched"] == "3"
    assert client.get(GET).json()["facts"]["total"] == 0
