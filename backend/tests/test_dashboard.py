"""Independent Bronze expectations. No source parsing or dashboard helpers in fixtures."""

import os
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from api import create_app

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DB_PASSWORD"), reason="requires PostgreSQL")
BASE = "/api/v1/dashboard"
OVERVIEW = BASE + "/bronze"
LIST = BASE + "/submissions"
T1 = "/api/v1/submissions/t1"
ORDER = dict(source="AC%_Me", type="T1", message_id="0002", order_number="007",
             supplier_code="S", plant_code="P", dispatch_date="2026-03-01", lines=[])
MAX = 2**63 - 1
ZERO = dict(total="0", created="0", duplicate="0", conflict="0", parse_error="0",
            validation_error="0", pending="0", failed="0")


@pytest.fixture
def client(db):
    with TestClient(create_app(db)) as http:
        yield http


def seed(db):
    with db.begin() as conn:
        conn.exec_driver_sql("INSERT INTO source_artifacts(raw) VALUES ('x')")
        conn.exec_driver_sql("""
            INSERT INTO submissions(id, artifact_id, created_at, status, completed_at)
            OVERRIDING SYSTEM VALUE VALUES
            (101,1,'2026-03-01 23:59:59.999999Z','pending',NULL),
            (102,1,'2026-03-02 00:00Z','failed','2026-04-01 00:00Z'),
            (103,1,'2026-03-22 23:59:59Z','pending',NULL),
            (104,1,'2026-03-23 01:00+01','parse_error','2026-03-24 00:00Z'),
            (105,1,'2026-03-29 23:59:59.999999Z','validation_error','2026-03-30 01:00Z'),
            (9007199254740993,1,'2026-03-30 00:00Z','pending',NULL),
            (9223372036854775807,1,'2026-03-30 00:00Z','pending',NULL)
        """)


def test_empty(client):
    result = client.get(OVERVIEW, params={"reference_date": "2026-03-29"}).json()
    assert result["totals"] == ZERO
    assert result["timezone"] == "UTC"
    activity = result["activity"]
    assert len(activity["days"]) == 7 and len(activity["weeks"]) == 4
    assert all(bucket["counts"] == ZERO for bucket in activity["days"] + activity["weeks"])
    assert client.get(LIST).json() == dict(total="0", offset="0", limit=50, items=[])


def test_utc_creation_not_completion_and_all_outcomes(db, client):
    seed(db)
    for order in [ORDER, ORDER, ORDER | {"plant_code": "other"}]:
        assert client.post(T1, json=order).status_code == 201
    with db.begin() as conn:
        conn.exec_driver_sql("UPDATE submissions SET created_at='2026-03-24 00:00Z' WHERE ingestion_type='T1'")
        assert conn.exec_driver_sql("SELECT count(*) FROM transport_orders").scalar() == 1
    result = client.get(OVERVIEW + "?reference_date=2026-03-29").json()
    assert result["totals"] == dict(total="10", pending="4", failed="1", created="1",
                                    duplicate="1", conflict="1", parse_error="1", validation_error="1")
    days, weeks = result["activity"]["days"], result["activity"]["weeks"]
    assert days[0] == dict(start_date="2026-03-23", end_date_exclusive="2026-03-24",
                           counts=ZERO | dict(total="1", parse_error="1"))
    assert [day["counts"]["total"] for day in days] == ["1", "3", "0", "0", "0", "0", "1"]
    assert [week["counts"]["total"] for week in weeks] == ["1", "0", "1", "5"]
    assert weeks[0]["counts"]["failed"] == "1"
    assert weeks[-1]["end_date_exclusive"] == "2026-03-30"
    for field in ZERO:
        assert sum(int(day["counts"][field]) for day in days) == int(weeks[-1]["counts"][field])


def test_bigint_unknown_and_ties(db, client):
    seed(db)
    page = client.get(LIST, params=dict(ingestion_type="unknown", outcome="pending", limit=1, offset=1)).json()
    assert page["total"] == "4" and page["offset"] == "1"
    row, = page["items"]
    assert row["id"] == "9007199254740993" and row["artifact_id"] == "1"
    assert row["created_at"] == "2026-03-30T00:00:00Z"
    assert all(row[field] is None for field in ("source", "message_id", "message_type", "ingestion_type"))
    assert client.get(LIST).json()["items"][0]["id"] == str(MAX)
    assert client.get(LIST, params={"submission_id": MAX}).json()["total"] == "1"
    assert client.get(f"{LIST}/{MAX}").json()["id"] == str(MAX)
    assert client.get(LIST, params={"offset": MAX}).json() == dict(total="7", items=[], limit=50, offset=str(MAX))
    assert client.get(f"{LIST}/{MAX+1}").status_code == 404
    assert client.get(f"{LIST}/7").status_code == 404


def test_filters_literal_source_and_route(client):
    for order in (ORDER, ORDER, ORDER | {"source": "ACXXMe"}):
        assert client.post(T1, json=order).status_code == 201
    client.post(T1, content=b"{", headers={"Content-Type": "application/json"})
    for source in ["%", "_", "ac%_m"]:
        assert client.get(LIST, params={"source": source}).json()["total"] == "2"
    filters = dict(source="Me", ingestion_type="T1", outcome="duplicate")
    result = client.get(LIST, params=filters).json()
    assert result["total"] == "1" and result["items"][0]["message_id"] == "0002"
    assert client.get(LIST, params=filters | {"submission_id": 1}).json()["total"] == "0"
    row, = client.get(LIST, params={"outcome": "parse_error"}).json()["items"]
    assert row["ingestion_type"] == "T1" and row["message_type"] is row["source"] is None


def test_batch_lineage_and_legacy(client):
    batch = "/api/v1/batches/t1"
    assert client.post(batch, json=[ORDER]).status_code == 201
    csv = ("source,message_id,order_number,supplier_code,plant_code,dispatch_date,line_number,part_number\n"
           "AC%_Me,0002,007,S,P,2026-03-01,,\n")
    assert client.post(batch + "/csv", content=csv, headers={"Content-Type": "text/csv"}).status_code == 201
    assert client.post(batch, json={}).status_code == 201
    assert client.get(OVERVIEW).json()["totals"] == ZERO | dict(total="2", created="1", duplicate="1")
    for key, fmt in [(1, "json"), (2, "csv")]:
        old = client.get(f"/api/v1/submissions/{key}").json()
        new = client.get(f"{LIST}/{key}").json()
        for field in ["id", "artifact_id", "logical_message_id", "order_id", "batch_id", "batch_artifact_id"]:
            assert isinstance(old[field], int) and new[field] == str(old[field])
        assert new["batch_format"] == fmt and new["adapter_version"] == f"t1.{fmt}.v1"
        assert new["batch_position"] == 0 and new["artifact_id"] != new["batch_artifact_id"]
        assert new["sha256"] == old["sha256"] and new["outcome"] == old["status"]
        assert "outcome" not in old and "raw" not in new


def test_read_only_snapshot(db, client):
    seed(db)
    checks = []

    @event.listens_for(db, "after_cursor_execute")
    def verify(conn, cursor, statement, params, context, many):
        if statement.strip().upper().startswith(("SELECT", "WITH")):
            with conn.connection.cursor() as probe:
                probe.execute("SELECT current_setting('transaction_read_only'), current_setting('transaction_isolation')")
                checks.append(probe.fetchone())

    for path in (OVERVIEW, LIST, LIST + "/101"):
        checks.clear()
        assert client.get(path).status_code == 200
        assert checks and set(checks) == {("on", "repeatable read")}


def test_validation_and_errors(db, client):
    for params in [dict(limit=201), dict(offset=MAX+1), dict(submission_id=0), dict(ingestion_type="bad"),
                   dict(outcome="valid"), dict(source="\x00"), dict(submission_id=MAX+1)]:
        assert client.get(LIST, params=params).status_code == 422
    for value in ("not-a-date", "0001-01-01", "9999-12-31"):
        assert client.get(OVERVIEW, params={"reference_date": value}).status_code == 422

    @event.listens_for(db, "before_cursor_execute")
    def fail(*args):
        raise OperationalError("private query", {}, Exception("private"))

    try:
        response = client.get(LIST)
    finally:
        event.remove(db, "before_cursor_execute", fail)
    assert response.status_code == 503 and response.json() == {"code": "database_unavailable"}


def test_schemas_and_large_counts(client):
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    for model, field in [("BronzeCounts", "total"), ("DashboardSubmission", "id"),
                         ("SubmissionPage", "offset"), ("DashboardDetail", "artifact_id")]:
        assert schemas[model]["properties"][field]["type"] == "string"
    assert set(schemas["BronzeCounts"]["required"]) == set(ZERO)
    from dashboard_api import BronzeCounts
    assert BronzeCounts(**(ZERO | dict(total=MAX, created=MAX))).model_dump()["total"] == str(MAX)


def test_page_consistency_across_concurrent_commit(db, client):
    assert client.post(T1, json=ORDER).status_code == 201
    committed = False

    @event.listens_for(db, "after_cursor_execute")
    def insert_after_count(conn, cursor, statement, params, context, many):
        nonlocal committed
        if not committed and "SELECT count(*) FROM submissions" in statement:
            with db.begin() as writer:
                writer.exec_driver_sql("INSERT INTO submissions(artifact_id, ingestion_type) VALUES (1, 'T1')")
            committed = True

    page = client.get(LIST).json()
    assert committed
    assert page["total"] == "1" and [item["id"] for item in page["items"]] == ["1"]
    assert client.get(LIST).json()["total"] == "2"


def test_rejected_batch_item_is_not_an_attempt(client):
    oversized = "x" * 262145
    assert client.post("/api/v1/batches/t1", json=[ORDER, oversized]).status_code == 201
    assert client.get(OVERVIEW).json()["totals"] == ZERO | dict(total="1", created="1")


def test_business_result_unchanged(client):
    assert client.post(T1, json=ORDER).status_code == 201
    paths = ["/api/v1/submissions/1", "/api/v1/transport-orders/1",
             "/api/v1/transport-orders/1/reconciliation", "/api/v1/transport-orders/1/published-facts"]
    before = [client.get(path) for path in paths]
    assert all(response.status_code == 200 for response in before)
    for path in (OVERVIEW, LIST, LIST + "/1"):
        assert client.get(path).status_code == 200
    assert [client.get(path).json() for path in paths] == [response.json() for response in before]


def test_calendar_input_is_exact(client):
    for value in ("0", "86400", "2026-03-29T00:00:00Z", "2026-03-29 00:00:00",
                  "2026-3-9", "20260329", "2025-02-29", "2026-04-31", "2026-13-01",
                  " 2026-03-29", "2026-03-29\n", "", "0001-01-27"):
        assert client.get(OVERVIEW, params={"reference_date": value}).status_code == 422, value


def test_calendar_window_limits(client):
    for value, start, end in [
        ("0001-01-28", "0001-01-01", "0001-01-29"),
        ("2024-02-29", "2024-02-02", "2024-03-01"),
        ("9999-12-30", "9999-12-03", "9999-12-31"),
    ]:
        result = client.get(OVERVIEW, params={"reference_date": value}).json()
        assert result["reference_date"] == value
        assert result["activity"]["weeks"][0]["start_date"] == start
        assert result["activity"]["days"][-1]["end_date_exclusive"] == end


def test_exact_filtered_offsets(db, client):
    seed(db)
    for value in ("0", "9007199254740991", "9007199254740992", "9007199254740993", "9223372036854775807"):
        response = client.get(LIST, params={"offset": value, "outcome": "pending", "limit": 1})
        assert response.status_code == 200
        page = response.json()
        assert page["offset"] == value and page["total"] == "4"
        assert [row["id"] for row in page["items"]] == ([str(MAX)] if value == "0" else [])


def test_offset_requires_canonical_decimal(client):
    for value in ("01", "00", "-0", "-1", "+1", " 1", "1\n", "", "1.0", "1e3", "1_0",
                  "１", "9223372036854775808", "9999999999999999999", "1" * 20):
        assert client.get(LIST, params={"offset": value}).status_code == 422, value


def test_dashboard_query_schemas(client):
    paths = client.get("/openapi.json").json()["paths"]

    def parameter(path, name):
        return next(p for p in paths[path]["get"]["parameters"] if p["name"] == name)

    offset = parameter(LIST, "offset")
    schema = offset["schema"]
    assert schema["type"] == "string" and schema["default"] == "0"
    assert schema["pattern"] == r"^(0|[1-9][0-9]{0,18})$"
    assert "9223372036854775807" in offset["description"]
    assert parameter(LIST, "limit")["schema"]["type"] == "integer"
    assert parameter("/api/v1/matching-decisions", "offset")["schema"]["type"] == "integer"
    reference = parameter(OVERVIEW, "reference_date")
    date_schema = next(s for s in reference["schema"]["anyOf"] if s["type"] == "string")
    assert date_schema["format"] == "date"
    assert date_schema["pattern"] == r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
    assert "YYYY-MM-DD" in reference["description"]


def test_independent_batch_evidence(db, client):
    # Keep identity namespaces distinct so accidental column swaps cannot pass.
    with db.begin() as conn:
        for table, count in [("submissions", 10), ("batch_imports", 20),
                             ("logical_messages", 30), ("transport_orders", 40)]:
            conn.exec_driver_sql(
                f"SELECT nextval(pg_get_serial_sequence('{table}', 'id')) FROM generate_series(1,{count})"
            )

    original = (b'{"type": "T1", "message_id":"0002","source":"AC%_Me","order_number":"007",'
                b'"supplier_code":"S","plant_code":"P","dispatch_date":"2026-03-01","lines":[]}')
    envelope = b'[ {}, ' + original + b' ]\n'
    csv = (b"source,message_id,order_number,supplier_code,plant_code,dispatch_date,line_number,part_number\r\n"
           b"AC%_Me,0002,007,S,P,2026-03-01,,\r\n")
    derived = (b'{"source":"AC%_Me","message_id":"0002","type":"T1","order_number":"007",'
               b'"supplier_code":"S","plant_code":"P","dispatch_date":"2026-03-01","lines":[]}')
    batch = "/api/v1/batches/t1"
    assert client.post(batch, content=envelope, headers={"Content-Type": "application/json"}).status_code == 201
    assert client.post(batch + "/csv", content=csv, headers={"Content-Type": "text/csv"}).status_code == 201

    for key, parent, position, fmt, file_id, file_bytes, child_id, child_bytes, outcome in [
        ("11", "21", 0, "json", "1", envelope, "2", b"{}", "validation_error"),
        ("12", "21", 1, "json", "1", envelope, "3", original, "created"),
        ("13", "22", 0, "csv", "4", csv, "5", derived, "duplicate"),
    ]:
        row = client.get(f"{LIST}/{key}").json()
        assert (row["id"], row["batch_id"], row["batch_position"]) == (key, parent, position)
        assert (row["batch_format"], row["adapter_version"]) == (fmt, f"t1.{fmt}.v1")
        assert (row["batch_artifact_id"], row["artifact_id"]) == (file_id, child_id)
        assert client.get(f"/api/v1/artifacts/{file_id}").content == file_bytes
        assert client.get(f"/api/v1/artifacts/{child_id}").content == child_bytes
        assert row["sha256"] == sha256(child_bytes).hexdigest()
        assert row["outcome"] == outcome and row["ingestion_type"] == "T1"
        assert row["status_event_id"] is None and row["asn_id"] is None
        identity = (row["source"], row["message_type"], row["message_id"], row["logical_message_id"], row["order_id"])
        if key == "11":
            assert identity == (None, None, None, None, None)
        else:
            assert identity == ("AC%_Me", "T1", "0002", "31", "41")
