"""CSV batch integration, migration compatibility and Gold derivation."""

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
from persistence import submit_asn

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DB_PASSWORD"), reason="PostgreSQL required")
BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent / "data/fixtures"
RAW = (ROOT / "csv/orders.csv").read_bytes()
HEADER, ROW = RAW.splitlines(keepends=True)[:2]
EXPECTED = json.loads((ROOT / "csv/expected.json").read_text())
CHILD = (ROOT / "t1/inputs/valid.json").read_bytes().strip()
BASE = "/api/v1/batches/t1"
CSV = BASE + "/csv"
JSON_HEADERS = {"Content-Type": "application/json"}
CSV_HEADERS = {"Content-Type": 'text/csv; charset="UTF-8"'}
ORDER = "/api/v1/transport-orders/1"


@pytest.fixture
def client(db):
    with TestClient(create_app(db)) as http:
        yield http


def ingest(client, raw):
    response = client.post(CSV, content=raw, headers=CSV_HEADERS)
    assert response.status_code == 201
    url = response.headers["location"]
    detail = response.json()
    assert detail == client.get(url).json()
    assert (detail["format"], detail["adapter_version"]) == ("csv", "t1.csv.v1")
    assert client.get(f"/api/v1/artifacts/{detail['artifact_id']}").content == raw
    return detail, client.get(url + "/items").json()


def test_partial_lineage_and_replay(client):
    data = b"\xef\xbb\xbf" + RAW
    batch, items = ingest(client, data)
    assert batch["status"] == "partial" and batch["item_count"] == 5
    assert [i["status"] for i in items] == EXPECTED["outcomes"]
    assert [i["position"] for i in items] == list(range(5))
    for pos, item in enumerate(items):
        sub = client.get(f"/api/v1/submissions/{item['submission_id']}").json()
        assert (sub["batch_id"], sub["batch_position"]) == (batch["id"], pos)
        assert sub["batch_artifact_id"] == batch["artifact_id"] != sub["artifact_id"]
        child = client.get(f"/api/v1/artifacts/{sub['artifact_id']}").content
        if pos == 0:
            assert child == CHILD
        if pos < 3:
            order = client.get(f"/api/v1/transport-orders/{sub['order_id']}").json()
            assert order["order_number"] == EXPECTED["orders"][pos]
            assert order["plant_code"] == "001" and order["supplier_code"] == "003"
            assert order["lines"] == [
                [{"line_number": "01", "part_number": "00-A"}], [],
                [{"line_number": "02", "part_number": EXPECTED["multiline_part"]}],
            ][pos]
    replay, _ = ingest(client, data)
    assert replay["counts"]["duplicate"] == 3 and replay["artifact_id"] == batch["artifact_id"]
    conflict, _ = ingest(client, HEADER + ROW.replace(b"003", b"004"))
    assert conflict["counts"]["conflict"] == 1


@pytest.mark.parametrize("csv_first", [False, True])
def test_cross_format_identity(db, client, csv_first):
    def send_json():
        response = client.post(BASE, headers=JSON_HEADERS, content=b"[" + CHILD + b"]")
        detail = response.json()
        assert (detail["format"], detail["adapter_version"]) == ("json", "t1.json.v1")
        return detail

    def send_csv():
        return ingest(client, HEADER + ROW)[0]

    first, second = (send_csv, send_json) if csv_first else (send_json, send_csv)
    assert first()["counts"]["created"] == 1
    assert second()["counts"]["duplicate"] == 1
    with db.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM transport_orders").scalar_one() == 1
        assert conn.exec_driver_sql("SELECT count(*) FROM transport_order_lines").scalar_one() == 1
    assert client.get(ORDER).json()["order_number"] == "0007"


def test_invalid_files_and_limits(db, client):
    for data in (HEADER + ROW + b'"broken', HEADER + ROW + b'few,columns',
                 HEADER + ROW + b'\xff', HEADER.upper() + ROW, HEADER + ROW * 1001):
        batch, items = ingest(client, data)
        assert batch["status"] == "failed" and batch["issues"] and not items
    with db.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM submissions").scalar_one() == 0
    for media in ("application/json", "text/csv;charset=latin1"):
        assert client.post(CSV, headers={"Content-Type": media}, content=RAW).status_code == 415
    limit = 10 * 1024 * 1024
    data = HEADER + ROW.rstrip()
    data += b"x" * (limit - len(data))
    assert client.post(CSV, headers=CSV_HEADERS, content=data+b"x").status_code == 413
    detail, items = ingest(client, data)
    assert detail["item_count"] == 1 and items[0]["submission_id"] is None
    padding = b"x" * (256 * 1024 - len(CHILD))
    batch, items = ingest(client, HEADER + ROW.rstrip() + padding + b"\n" +
                          ROW.rstrip() + padding + b"x\n" + ROW)
    assert batch["status"] == "partial"
    assert items[0]["submission_id"] and items[0]["status"] == "validation_error"
    assert items[1]["submission_id"] is None and items[1]["issues"][0]["code"] == "message_too_large"
    assert items[2]["status"] == "created"


@pytest.mark.parametrize("csv_first", [True, False])
def test_shared_lock(db, client, csv_first):
    started, release = Event(), Event()

    @event.listens_for(db, "before_cursor_execute")
    def pause_after_lock(conn, cursor, statement, params, context, many):
        if "INSERT INTO batch_imports" in statement:
            started.set()
            assert release.wait(10)

    inputs = [(CSV, CSV_HEADERS, RAW), (BASE, JSON_HEADERS, b"[]")]
    first, second = inputs if csv_first else reversed(inputs)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(client.post, first[0], headers=first[1], content=first[2])
        try:
            assert started.wait(5)
            busy = client.post(second[0], headers=second[1], content=second[2])
            assert busy.status_code == 409 and busy.json() == {"code": "batch_busy"}
        finally:
            release.set()
        assert future.result().status_code == 201


def test_migration_retains_json_and_protects_csv(db, client):
    config = Config(str(BACKEND / "alembic.ini"))
    with db.begin() as conn:
        config.attributes["connection"] = conn
        command.downgrade(config, "0008_publication")
        conn.exec_driver_sql("INSERT INTO source_artifacts(raw) VALUES ('[]')")
        conn.exec_driver_sql("INSERT INTO batch_imports(artifact_id) VALUES (1)")
        command.upgrade(config, "head")
    original = client.get("/api/v1/batches/1").json()
    assert original["format"] == "json" and original["adapter_version"] == "t1.json.v1"
    assert original["artifact_id"] == 1
    ingest(client, HEADER + ROW)
    for statement in (
        "DELETE FROM batch_items",
        "UPDATE batch_items SET position=7",
        "UPDATE batch_imports SET format='json',adapter_version='t1.json.v1'",
        "TRUNCATE batch_items",
    ):
        with pytest.raises(DBAPIError, match="CSV"):
            with db.begin() as conn:
                conn.exec_driver_sql(statement)
    with pytest.raises(DBAPIError, match="CSV lineage"):
        with db.begin() as conn:
            config.attributes["connection"] = conn
            command.downgrade(config, "0008_publication")


def test_csv_gold_currentness(db, client):
    # A quoted newline before the selected record must not shift its logical index.
    prefix = HEADER + b'C,M2,99,003,001,2024-02-29,01,"x\ny"\n'
    batch, items = ingest(client, prefix + ROW + b"bad,,,,,,,\n")
    assert batch["status"] == "partial" and items[1]["status"] == "created"
    sub = client.get(f"/api/v1/submissions/{items[1]['submission_id']}").json()
    path = f"/api/v1/transport-orders/{sub['order_id']}"
    receipt = submit_asn(db, json.dumps(dict(
        source="D", type="ASN", message_id="M", advice_number="A",
        supplier_code="003", plant_code="001", dispatch_date="2024-03-01",
        lines=[dict(line_number="1", part_number="00-A", unit="PCE", quantity="3",
                    order_reference=dict(order_source="SYN-A", order_number="0007", line_number="01"))],
    )).encode())
    assert receipt.status == "created"
    assert client.post(path+"/publication").json()["published"] == 1
    fact, = client.get(path+"/published-facts").json()["facts"]["items"]
    assert fact["target_artifact_id"] == sub["artifact_id"]
    assert fact["target_submission_id"] == items[1]["submission_id"]
    with db.begin() as conn:
        # Even a change erased by T1 normalization must break byte provenance.
        changed = (prefix + ROW + b"bad,,,,,,,\n").replace(b"0007", b" 0007 ")
        conn.exec_driver_sql("UPDATE source_artifacts SET raw=%s WHERE id=%s",
                             (changed, batch["artifact_id"]))
    assert client.get(path+"/published-facts").json()["facts"]["total"] == 0
    assert client.post(path+"/publication").json() == dict(
        published=0, unchanged=0, superseded=1, excluded=1)
    assert client.post(path+"/publication").json()["excluded"] == 1
