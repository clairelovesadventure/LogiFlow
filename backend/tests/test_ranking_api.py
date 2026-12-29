"""HTTP expectations over independent canonical inputs."""

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import SQLAlchemyError

from api import create_app
from test_ranking_postgres import advice, order, scalar, status

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DB_PASSWORD"), reason="PostgreSQL required")
BASE = "/api/v1/matching-decisions/{}/candidate-evaluations"
POST = BASE.format(1)
CURRENT = POST + "/current"
DETAIL = "/api/v1/candidate-evaluations/"
MAX = 2**63 - 1


@pytest.fixture
def client(db):
    with TestClient(create_app(db)) as http:
        yield http


def test_refresh_late_arrival_and_history(db, client):
    order(db)
    advice(db)
    assert client.get(POST).json() == []
    assert client.get(CURRENT).json()["reason"] == "not_evaluated"
    assert scalar(db, "SELECT count(*) FROM candidate_evaluations") == 0
    first = client.post(POST).json()
    assert first["state"] == "current" and first["advisory_only"] and not first["established"]
    assert client.post(POST).json() == first == client.get(CURRENT).json()
    row = first["evaluation"]
    assert row["policy_version"] == "rank.v1" and row["rule_version"] == "exact.v1"
    item, = row["candidates"]
    assert item["score"] == 50 and item["semantic_rank"] == 1
    assert item["evidence"][-1]["points"] == 10
    order(db, "B")
    assert client.get(CURRENT).json() == dict(state="unavailable", reason="stale_evaluation",
        evaluation=None, advisory_only=True, established=False)
    assert client.get(DETAIL + "1").json() == dict(first, state="historical")
    assert scalar(db, "SELECT count(*) FROM candidate_evaluations") == 1
    second = client.post(POST).json()["evaluation"]
    assert second["outcome"] == "ambiguous"
    assert [r["semantic_rank"] for r in second["candidates"]] == [1, 1]
    assert [r["id"] for r in client.get(POST).json()] == ["2", "1"]
    page, = client.get(POST + "?limit=1&offset=1").json()
    assert page["id"] == "1" and page["state"] == "historical" and "candidates" not in page
    assert client.get(POST + f"?limit=200&offset={MAX}").json() == []
    for query in ["limit=0", "limit=201", "offset=-1", f"offset={MAX+1}"]:
        assert client.get(POST + "?" + query).status_code == 422


def test_bigint_contract(db, client):
    large = 2**53 + 1
    with db.begin() as conn:
        for table in ("matching_decisions", "candidate_evaluations", "transport_orders",
                      "despatch_advices", "source_artifacts", "submissions"):
            start = MAX if table in ("matching_decisions", "candidate_evaluations") else large
            conn.exec_driver_sql(f"ALTER TABLE {table} ALTER COLUMN id RESTART WITH {start}")
    order(db)
    advice(db)
    path = BASE.format(MAX)
    body = client.post(path).json()
    row = body["evaluation"]
    assert row["id"] == row["decision_id"] == str(MAX)
    source = row["source_snapshot"]
    assert source["asn_id"] == str(large)
    assert source["source_submission_id"] == source["source_artifact_id"] == str(large+1)
    target = row["candidates"][0]["target_snapshot"]
    assert target["target_order_id"] == target["target_artifact_id"] == str(large)
    assert client.get(path + "/current").json() == body
    assert client.get(DETAIL + str(MAX)).json()["evaluation"] == row

    def check(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if (key == "id" or key.endswith("_id")) and child is not None:
                    assert isinstance(child, str)
                check(child)
        if isinstance(value, list):
            for child in value:
                check(child)
    check([body, client.get(path).json()])


def test_status_transition_and_known_rejections(db, client):
    status(db, "T")
    row = client.post(POST).json()["evaluation"]
    assert row["outcome"] == "blocked" and row["source_snapshot"]["status_event_id"] == "1"
    order(db)
    for decision, code in [(1, "decision_not_current"), (2, "decision_already_matched")]:
        path = BASE.format(decision)
        response = client.post(path)
        assert response.status_code == 409 and response.json() == {"code": code}
        assert client.get(path + "/current").json()["reason"] == code
    assert client.get(BASE.format(2)).json()[0]["decision_id"] == "1"


def test_overflow_and_provenance(db, client):
    order(db, count=101)
    advice(db)
    row = client.post(POST).json()["evaluation"]
    assert row["outcome"] == "overflow" and row["pool_size_is_lower_bound"]
    assert row["pool_size"] == 101 and row["candidates"] == []
    with db.begin() as conn:
        conn.exec_driver_sql("UPDATE submissions SET status='duplicate' WHERE id=1")
    assert client.get(CURRENT).json()["reason"] == "evaluation_inputs_unavailable"
    assert client.post(POST).status_code == 409


def test_invalid_unknown_and_database_errors(db, client):
    def requests(key):
        path = BASE.format(key)
        return [client.post(path), client.get(path), client.get(path + "/current"), client.get(DETAIL + key)]
    for key in ["0", "-1", "01", "abc", str(MAX+1), str(MAX)]:
        for response in requests(key):
            assert response.status_code == 404 and response.json() == {"code": "not_found"}

    @event.listens_for(db, "before_cursor_execute")
    def fail(conn, cursor, statement, params, context, many):
        if statement.strip().upper().startswith("SELECT"):
            raise SQLAlchemyError("private connection details")
    try:
        for response in requests("1"):
            assert response.status_code == 503 and response.json() == {"code": "database_unavailable"}
    finally:
        event.remove(db, "before_cursor_execute", fail)


def test_discriminators_and_read_only(db, client):
    schema = client.get("/openapi.json").json()
    route = schema["paths"][BASE.format("{id}") + "/current"]["get"]
    result = route["responses"]["200"]["content"]["application/json"]["schema"]
    assert result["discriminator"]["propertyName"] == "state"
    assert set(result["discriminator"]["mapping"]) == {"current", "unavailable"}
    models = schema["components"]["schemas"]
    for name in ("CurrentCandidateEvaluation", "UnavailableCandidateEvaluation",
                 "HistoricalCandidateEvaluation", "CandidateEvaluationSummary"):
        assert {"state", "established", "advisory_only"} <= set(models[name]["required"])
    fields = models["CandidateEvaluationDetail"]["properties"]
    assert fields["id"]["type"] == "string"
    assert fields["source_snapshot"]["discriminator"]["propertyName"] == "kind"
    order(db)
    status(db)
    row = client.post(POST).json()["evaluation"]
    assert row["candidates"][0]["target_line_number"] is None
    statements = []

    @event.listens_for(db, "before_cursor_execute")
    def record(conn, cursor, statement, params, context, many):
        statements.append(statement.strip().split()[0].upper())
    try:
        for path in [POST, CURRENT, DETAIL + "1"]:
            assert client.get(path).status_code == 200
    finally:
        event.remove(db, "before_cursor_execute", record)
    assert set(statements) <= {"SET", "SELECT", "WITH"}


def test_current_read_uses_one_snapshot(db, client):
    order(db)
    advice(db)
    initial = client.post(POST).json()
    arrived = False

    @event.listens_for(db, "after_cursor_execute")
    def late_order(conn, cursor, statement, params, context, many):
        nonlocal arrived
        if not arrived and "FROM current_matching_decisions d" in statement:
            arrived = True
            order(db, "LATE")

    try:
        assert client.get(CURRENT).json() == initial
    finally:
        event.remove(db, "after_cursor_execute", late_order)
    assert arrived
    assert client.get(CURRENT).json()["reason"] == "stale_evaluation"


def test_empty_and_conflicting_evaluations(db, client):
    advice(db)
    assert client.post(POST).json()["evaluation"]["outcome"] == "no_candidates"
    order(db, part="X")
    advice(db, dict(order_number="O", order_source="T", line_number="1"), name="C")
    path = BASE.format(2)
    result = client.post(path).json()
    row = result["evaluation"]
    assert row["outcome"] == "blocked" and row["candidates"] == []
    assert row["source_snapshot"]["conflict_order_id"] == "1"
    assert client.get(path + "/current").json() == result
