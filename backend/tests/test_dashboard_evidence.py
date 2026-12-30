"""Hand-authored assertions and expectations for the evidence dashboard."""

import json
import os
from contextlib import ExitStack, contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event

import dashboard_queries
import publication
import ranking_store
from api import create_app
from database import database_engine
from persistence import submit_asn, submit_status, submit_t1
from ranking_store import current, refresh
from publication import publish_order

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DB_PASSWORD"), reason="requires PostgreSQL")
URL = "/api/v1/dashboard/evidence"
ORDER = "/api/v1/transport-orders/1"
HEADER = dict(supplier_code="S", plant_code="P", dispatch_date="2026-03-01")


@pytest.fixture
def client(db):
    with TestClient(create_app(db)) as http:
        yield http


def order(db, number="O", lines=1):
    raw = json.dumps(dict(HEADER, type="T1", source="SYN-A", message_id=number,
                          order_number=number, lines=[dict(line_number=str(i), part_number="A")
                                                      for i in range(1, lines+1)])).encode()
    assert submit_t1(db, raw).status == "created"


def advice(db, name="D", line="1", unit="PCE", number="O", issuer="SYN-A"):
    ref = dict(order_source=issuer, order_number=number, line_number=line) if line else None
    raw = json.dumps(dict(HEADER, type="ASN", source="D", message_id=name, advice_number=name,
                          lines=[dict(line_number="L", part_number="A", quantity="3",
                                      unit=unit, order_reference=ref)])).encode()
    assert submit_asn(db, raw).status == "created"
    return raw


def arrived(db, name, trip):
    raw = json.dumps(dict(type="STATUS", source="C", event_id=name, message_id=name,
                          trip_reference=trip, event_type="ARRIVED", event_time="2026-03-02T10:00:00Z",
                          plant_code="P", order_references=[dict(order_source="SYN-A", order_number="O")])).encode()
    assert submit_status(db, raw).status == "created"


def read(client):
    response = client.get(URL)
    assert response.status_code == 200
    return response.json()


def sql(db, query, args=()):
    with db.begin() as conn:
        return conn.exec_driver_sql(query, args)


def check_gold(client, trusted, stale, retired):
    assert read(client)["gold"] == dict(current_trusted_facts=str(trusted), stale_open_versions=str(stale),
                                        superseded_versions=str(retired))
    assert client.get(ORDER + "/published-facts").json()["facts"]["total"] == trusted


def test_empty_and_schema(client):
    result = read(client)
    assert result == {
        "silver": dict(verified_status_references="0", verified_asn_lines="0", verified_relationships="0",
                       unresolved_references="0", current_candidate_evaluations="0",
                       ambiguous_candidate_evaluations="0"),
        "gold": dict(current_trusted_facts="0", superseded_versions="0", stale_open_versions="0"),
        "exceptions": dict(unresolved_references="0", ambiguous_candidate_evaluations="0",
                           orders_missing_despatch_evidence="0", cross_trip_conflict_orders="0"),
    }
    spec = client.get("/openapi.json").json()
    schemas = spec["components"]["schemas"]
    ref = spec["paths"][URL]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    for section, counts in result.items():
        model = schemas[ref.split("/")[-1]]["properties"][section]["$ref"]
        schema = schemas[model.split("/")[-1]]
        assert set(schema["required"]) == set(counts)
        assert all(field["type"] == "string" for field in schema["properties"].values())


def test_canonical_population_and_ownership(db, client):
    order(db)
    arrived(db, "E1", "T")
    arrived(db, "E2", "T")
    raw = advice(db)
    assert submit_asn(db, raw).status == "duplicate"
    assert read(client)["exceptions"]["cross_trip_conflict_orders"] == "0"
    arrived(db, "E3", "U")
    arrived(db, "E4", "V")
    data = read(client)
    assert data["silver"]["verified_relationships"] == "5"
    assert data["exceptions"]["cross_trip_conflict_orders"] == "1"
    sql(db, "DELETE FROM matching_decisions WHERE status_event_id=1")
    sql(db, "UPDATE matching_decisions SET evidence=evidence-'observed' WHERE asn_id=1")
    data = read(client)
    assert data["silver"]["verified_status_references"] == "3"
    assert data["silver"]["verified_asn_lines"] == "0"
    assert data["silver"]["unresolved_references"] == data["exceptions"]["unresolved_references"] == "2"
    assert data["exceptions"]["orders_missing_despatch_evidence"] == "1"


def test_order_coverage_once_per_order(db, client):
    order(db, lines=2)
    order(db, "EMPTY", 0)
    assert read(client)["exceptions"]["orders_missing_despatch_evidence"] == "2"
    advice(db)
    advice(db, "B", unit="KG")
    assert read(client)["exceptions"]["orders_missing_despatch_evidence"] == "2"
    advice(db, "C", "2")
    assert read(client)["exceptions"]["orders_missing_despatch_evidence"] == "1"
    for key, missing in [(1, False), (2, True)]:
        summary = client.get(f"/api/v1/transport-orders/{key}/reconciliation").json()
        assert summary["received"] is None and summary["outcome"] == "insufficient_evidence"
        assert ("missing_despatch_evidence" in {r["code"] for r in summary["findings"]["items"]}) is missing


def test_only_current_advisory_evaluations(db, client):
    advice(db, line=None)
    assert refresh(db, 1)["outcome"] == "no_candidates"
    assert read(client)["silver"]["current_candidate_evaluations"] == "1"
    order(db)
    assert current(db, 1) is None
    assert read(client)["silver"]["current_candidate_evaluations"] == "0"
    assert refresh(db, 1)["outcome"] == "ranked"
    order(db, "LATE")
    assert read(client)["silver"]["current_candidate_evaluations"] == "0"
    assert refresh(db, 1)["outcome"] == "ambiguous"
    result = read(client)
    assert result["silver"]["current_candidate_evaluations"] == "1"
    assert result["silver"]["ambiguous_candidate_evaluations"] == result["exceptions"]["ambiguous_candidate_evaluations"] == "1"
    assert result["silver"]["verified_relationships"] == "0"
    assert result["silver"]["unresolved_references"] == "1"
    order(db, "MORE", 101)
    assert read(client)["exceptions"]["ambiguous_candidate_evaluations"] == "0"
    assert refresh(db, 1)["outcome"] == "overflow"
    assert read(client)["silver"]["current_candidate_evaluations"] == "1"


def test_late_exact_match_removes_blocked_evaluation(db, client):
    advice(db)
    assert refresh(db, 1)["outcome"] == "blocked"
    assert read(client)["silver"]["current_candidate_evaluations"] == "1"
    order(db)
    assert current(db, 1) is None
    result = read(client)["silver"]
    assert result["current_candidate_evaluations"] == result["unresolved_references"] == "0"
    assert result["verified_asn_lines"] == "1"


def test_publication_lifecycle(db, client):
    order(db)
    advice(db)
    check_gold(client, 0, 0, 0)
    assert client.post(ORDER + "/publication").json()["published"] == 1
    check_gold(client, 1, 0, 0)
    sql(db, """INSERT INTO matching_decisions(kind,asn_id,asn_line_number,target_order_id,target_line_number,
               outcome,reason,evidence,rule_version)
               SELECT kind,asn_id,asn_line_number,target_order_id,target_line_number,outcome,reason,evidence,
               rule_version FROM current_matching_decisions""")
    check_gold(client, 0, 1, 0)
    assert client.post(ORDER + "/publication").json()["published"] == 1
    check_gold(client, 1, 0, 1)
    assert sql(db, "SELECT count(*) FROM publication_audit").scalar() == 3


@pytest.mark.parametrize("damage", ["duplicate_key", "normalization", "csv_parent", "quantity"])
def test_gold_revalidates_inputs(db, client, damage):
    csv = (b"source,message_id,order_number,supplier_code,plant_code,dispatch_date,line_number,part_number\n"
           b"SYN-A,M, O ,S,P,2026-03-01,1,A\n")
    assert client.post("/api/v1/batches/t1/csv", content=csv, headers={"Content-Type": "text/csv"}).status_code == 201
    raw = advice(db)
    assert client.post(ORDER + "/publication").json()["published"] == 1
    check_gold(client, 1, 0, 0)
    if damage == "duplicate_key":
        sql(db, "UPDATE source_artifacts SET raw=%s WHERE id=3", (b'{"type":"ASN",' + raw[1:],))
    elif damage == "normalization":
        sql(db, "UPDATE submissions SET changes='[]' WHERE ingestion_type='T1'")
    elif damage == "csv_parent":
        sql(db, "UPDATE source_artifacts SET raw=%s WHERE id=1", (csv.replace(b" O ", b"O"),))
    else:
        sql(db, "UPDATE despatch_advice_lines SET quantity=7")
    check_gold(client, 0, 1, 0)


@contextmanager
def observe_dashboard(on_first_read=None):
    """Observe every SQLAlchemy engine during one request, except the tagged fixture writer."""
    connections, transactions, reads = [], [], []

    def connected(conn):
        if not conn.get_execution_options().get("fixture_writer"):
            connections.append(conn)

    def begun(conn):
        if not conn.get_execution_options().get("fixture_writer"):
            transactions.append(conn)

    def observe(conn, cursor, statement, params, context, many):
        if conn.get_execution_options().get("fixture_writer"):
            return
        # The fixture sets the search path before the application sets READ ONLY.
        # Probing earlier would acquire a snapshot during transaction setup.
        if statement.strip().upper().startswith(("SET LOCAL SEARCH_PATH", "SET TRANSACTION")):
            return
        with conn.connection.cursor() as probe:
            probe.execute("""
                SELECT current_setting('transaction_read_only'), current_setting('transaction_isolation'),
                       pg_backend_pid(), pg_current_snapshot()::text
            """)
            reads.append((conn, conn.get_transaction(), *probe.fetchone()))
        if len(reads) == 1 and on_first_read:
            on_first_read()

    with ExitStack() as listeners:
        for name, listener in (("engine_connect", connected), ("begin", begun), ("after_cursor_execute", observe)):
            event.listen(Engine, name, listener)
            listeners.callback(event.remove, Engine, name, listener)
        yield

    assert len(reads) >= 2
    assert all(row[2:4] == ("on", "repeatable read") for row in reads), "unsafe transaction mode"
    assert connections == [reads[0][0]], "independent connection"
    assert transactions == connections, "independent transaction"
    assert reads[0][1] is not None and len(set(reads)) == 1, "snapshot changed"


def test_one_snapshot_including_concurrent_publication(db, client):
    order(db)
    advice(db)
    advice(db, "unresolved", None)
    refresh(db, 2)
    writer = db.execution_options(fixture_writer=True)

    def concurrent_commit():
        order(writer, "LATE")
        assert publish_order(writer, 1)["published"] == 1

    with observe_dashboard(concurrent_commit):
        before = read(client)
    assert before["gold"]["current_trusted_facts"] == "0"
    assert before["silver"]["current_candidate_evaluations"] == "1"
    assert before["exceptions"]["orders_missing_despatch_evidence"] == "0"
    with observe_dashboard():
        after = read(client)
    assert after["gold"]["current_trusted_facts"] == "1"
    assert after["silver"]["current_candidate_evaluations"] == "0"
    assert after["exceptions"]["orders_missing_despatch_evidence"] == "1"


@pytest.mark.parametrize("readonly, expected", [
    (False, "unsafe transaction mode"),
    (True, "independent connection"),
])
def test_detect_other_engine(client, monkeypatch, readonly, expected):
    original = dashboard_queries.current_counts
    other = database_engine(test=True)

    def extra_read(conn):
        with other.connect().execution_options(isolation_level="REPEATABLE READ") as rogue:
            if readonly:
                rogue.exec_driver_sql("SET TRANSACTION READ ONLY")
            rogue.exec_driver_sql("SELECT 1")
        return original(conn)

    try:
        monkeypatch.setattr(dashboard_queries, "current_counts", extra_read)
        with pytest.raises(AssertionError, match=expected), observe_dashboard():
            read(client)
    finally:
        other.dispose()


def test_detect_new_transaction_on_same_connection(client, monkeypatch):
    @contextmanager
    def split_snapshot(engine):
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                conn.exec_driver_sql("SELECT 1")
            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                yield conn

    monkeypatch.setattr(dashboard_queries, "_snapshot", split_snapshot)
    with pytest.raises(AssertionError, match="independent transaction"), observe_dashboard():
        read(client)


def test_full_traversal(db, client):
    order(db)
    for i in range(35):
        advice(db, f"exact{i}")
        advice(db, f"unknown{i}", None)
        refresh(db, 2*i+2)
    assert client.post(ORDER + "/publication").json()["published"] == 35
    result = read(client)
    assert result["silver"]["current_candidate_evaluations"] == "35"
    assert result["silver"]["verified_asn_lines"] == "35"
    assert result["gold"]["current_trusted_facts"] == "35"


def test_mixed_versions_and_resource_parity(db, client):
    order(db)
    order(db, "B")
    advice(db)
    advice(db, "B", number="B")
    arrived(db, "E1", "T")
    advice(db, "unscoped", None)
    refresh(db, 4)
    other = "/api/v1/transport-orders/2"
    for path in (ORDER, other):
        assert client.post(path + "/publication").json()["published"] == 1
    sql(db, "UPDATE submissions SET issues='[{\"code\":\"unknown\"}]' WHERE id=2")
    paths = [ORDER + "/published-facts", other + "/published-facts", ORDER + "/reconciliation",
             "/api/v1/transport-trips/1/digital-transport-file",
             "/api/v1/matching-decisions/4/candidate-evaluations/current"]
    before = [client.get(path).json() for path in paths]
    assert [resource["facts"]["total"] for resource in before[:2]] == [1, 0]
    assert before[-1]["evaluation"]["outcome"] == "ambiguous"
    result = read(client)
    assert result["gold"] == dict(current_trusted_facts="1", stale_open_versions="1", superseded_versions="0")
    assert result["exceptions"] == dict(unresolved_references="1", ambiguous_candidate_evaluations="1",
                                        orders_missing_despatch_evidence="0", cross_trip_conflict_orders="0")
    assert before == [client.get(path).json() for path in paths]
    assert sql(db, "SELECT count(*) FROM publication_audit").scalar() == 2


def test_precision():
    from dashboard_api import GoldSummary

    summary = GoldSummary(current_trusted_facts=9007199254740993, superseded_versions=2**63-1,
                          stale_open_versions=0)
    assert summary.model_dump() == dict(current_trusted_facts="9007199254740993",
                                        superseded_versions="9223372036854775807", stale_open_versions="0")


def test_mixed_candidate_batches(db, client, monkeypatch):
    order(db)
    order(db, "B")
    for key in range(1, 67):
        if key in (15, 34, 65):
            # An asserted number without its issuer supports only one candidate.
            advice(db, f"number-{key}", issuer=None)
            assert refresh(db, key)["outcome"] == "ranked"
        else:
            advice(db, f"unscoped-{key}", None)
            assert refresh(db, key)["outcome"] == "ambiguous"

    # A late observation breaks the ties. Four sources retain an older matching
    # fingerprint behind a stale latest evaluation after their dates revert.
    sql(db, "UPDATE transport_orders SET dispatch_date='2026-03-03' WHERE id=2")
    for key in (31, 33, 64, 66):
        assert refresh(db, key)["outcome"] == "ranked"
    sql(db, "UPDATE transport_orders SET dispatch_date='2026-03-01' WHERE id=2")
    # Change four more sources without refreshing. Their latest tied evaluations
    # are stale even though the two target orders still have identical dates.
    sql(db, "UPDATE despatch_advices SET dispatch_date='2026-03-02' WHERE id IN (2, 16, 48, 62)")
    assert sql(db, "SELECT count(*) FROM candidate_evaluations").scalar() == 70

    # SQL does not promise candidate source order. Force both directions in
    # the test only and verify the exact identities processed, including tails.
    direction = "ASC"
    visited = []
    original = ranking_store._source_inputs

    def trace(conn, row):
        visited.append(row["decision_id"])
        return original(conn, row)

    def ordered(conn, cursor, statement, params, context, many):
        if "AS stored_fingerprint" in statement:
            statement += " ORDER BY src.decision_id " + direction
        return statement, params

    monkeypatch.setattr(ranking_store, "_source_inputs", trace)
    event.listen(db, "before_cursor_execute", ordered, retval=True)
    try:
        for direction in ("ASC", "DESC"):
            visited.clear()
            result = read(client)
            assert visited == list(range(1, 67) if direction == "ASC" else range(66, 0, -1))
            assert result["silver"] == dict(
                verified_status_references="0", verified_asn_lines="0", verified_relationships="0",
                unresolved_references="66", current_candidate_evaluations="58",
                ambiguous_candidate_evaluations="55",
            )
            assert result["exceptions"]["ambiguous_candidate_evaluations"] == "55"
    finally:
        event.remove(db, "before_cursor_execute", ordered)


def test_mixed_publication_batches(db, client, monkeypatch):
    order(db)
    order(db, "B")
    # Create one historical version for each target before the 66 open versions.
    advice(db, "first")
    advice(db, "second", number="B")
    for target in (1, 2):
        assert publish_order(db, target)["published"] == 1
    replace = """
        INSERT INTO matching_decisions(kind,asn_id,asn_line_number,target_order_id,target_line_number,
               outcome,reason,evidence,rule_version)
        SELECT kind,asn_id,asn_line_number,target_order_id,target_line_number,outcome,reason,evidence,
               rule_version FROM current_matching_decisions
    """
    sql(db, replace)
    for i in range(32):
        advice(db, f"O-{i}")
        advice(db, f"B-{i}", number="B")
    for target in (1, 2):
        result = publish_order(db, target)
        assert (result["published"], result["superseded"]) == (33, 1)

    # Open IDs 3..68 follow (order_id, id). Invalidate positions 15/17,
    # 31/33 and 63/65 while keeping positions 16, 32, 64 and 66 trusted.
    sql(db, replace + " WHERE asn_id IN (SELECT asn_id FROM published_despatch_facts WHERE id IN (17, 33))")
    sql(db, """UPDATE submissions SET issues='[{"code":"unknown"}]'
               WHERE id IN (SELECT source_submission_id FROM published_despatch_facts WHERE id IN (19, 65))""")
    sql(db, """UPDATE source_artifacts SET raw=raw || 'invalid'::bytea
               WHERE id IN (SELECT source_artifact_id FROM published_despatch_facts WHERE id IN (35, 67))""")
    assert sql(db, "SELECT count(*) FROM published_despatch_facts").scalar() == 68
    assert sql(db, "SELECT count(*) FROM publication_audit").scalar() == 70

    batches = []
    original = publication._verified_creators

    def trace(conn, params, **kwargs):
        batches.append(params["ids"].copy())
        return original(conn, params, **kwargs)

    monkeypatch.setattr(publication, "_verified_creators", trace)
    for _ in range(2):
        batches.clear()
        with observe_dashboard():
            result = read(client)
        assert batches == [list(range(3, 35)), list(range(35, 67)), [67, 68]]
        assert result["gold"] == dict(current_trusted_facts="60", stale_open_versions="6",
                                     superseded_versions="2")
        assert result["silver"]["verified_asn_lines"] == "66"
    assert sql(db, "SELECT count(*) FROM publication_audit").scalar() == 70
