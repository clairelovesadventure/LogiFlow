import asyncio
import json
import os
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from api import create_app

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DB_PASSWORD"), reason="requires PostgreSQL")
ROOT = Path(__file__).resolve().parents[2] / "data/fixtures"
INPUTS = ROOT / "batches/inputs"
EXPECTED = json.loads((ROOT / "batches/expected.json").read_text())
BOUNDS = json.loads((ROOT / "batches/boundaries.json").read_text())
VALID = (ROOT / "t1/inputs/valid.json").read_bytes().strip()
MIXED = (INPUTS / "mixed.json").read_bytes()
POST = "/api/v1/batches/t1"
JSON = {"Content-Type": "application/json"}


@pytest.fixture
def client(db):
    with TestClient(create_app(db)) as client:
        yield client


def post(client, raw):
    response = client.post(POST, content=raw, headers=JSON)
    assert response.status_code == 201
    url = response.headers["location"]
    batch = client.get(url).json()
    assert batch == response.json() and batch["completed_at"]
    assert client.get(f"/api/v1/artifacts/{batch['artifact_id']}").content == raw
    return url, batch


def test_partial_replay(client, db):
    for case in ("mixed", "replay"):
        url, batch = post(client, MIXED)
        assert batch["status"] == "partial" and batch["item_count"] == 6
        items = client.get(url + "/items").json()
        assert [i["position"] for i in items] == list(range(6))
        assert [i["status"] for i in items] == EXPECTED[case]
        assert batch["counts"] == {s: EXPECTED[case].count(s) for s in (
            "created", "duplicate", "validation_error", "conflict", "parse_error",
            "failed", "pending", "unattempted"
        )}
        for item, line in zip(items, MIXED.splitlines()[1:-1], strict=True):
            sub = client.get(f"/api/v1/submissions/{item['submission_id']}").json()
            assert sub["status"] == item["status"]
            assert client.get(f"/api/v1/artifacts/{sub['artifact_id']}").content == line.strip().rstrip(b",")
        assert client.get(url + "/items?offset=2&limit=2").json() == items[2:4]
        if case == "mixed":
            first = batch
        else:
            assert first["id"] != batch["id"] and first["artifact_id"] == batch["artifact_id"]
    with db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM transport_orders")) == 2


def test_file_errors(client, db):
    for name, code in EXPECTED["files"].items():
        url, batch = post(client, (INPUTS / name).read_bytes())
        assert batch["status"] == "failed" and batch["issues"][0]["code"] == code
        assert batch["item_count"] is None and client.get(url + "/items").json() == []
    _, batch = post(client, b"[" + b",".join([b"{}"] * 1001) + b"]")
    assert batch["item_count"] == batch["counts"]["unattempted"] == 1001
    assert batch["issues"][0]["code"] == "too_many_messages"
    with db.connect() as conn:
        for table in ("submissions", "transport_orders", "batch_items"):
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_sizes_and_paging(client):
    for size, expected in BOUNDS["array_padding_bytes"]:
        response = client.post(POST, content=iter([b"[]", b" " * (size - 2)]), headers=JSON)
        assert response.status_code == expected
    exact, excess = BOUNDS["first_object_bytes"]
    def padded(n):
        return VALID[:-1].ljust(n - 1) + b"}"
    url, batch = post(client, b"[" + padded(excess) + b"," + VALID + b"]")
    items = client.get(url + "/items").json()
    assert [i["status"] for i in items] == EXPECTED["oversized_then_valid"]
    assert items[0]["submission_id"] is None and items[0]["issues"][0]["location"] == [0]
    assert batch["status"] == "partial"
    assert post(client, b"[" + padded(exact) + b"]")[1]["status"] == "completed"
    url, batch = post(client, b"[" + b",".join([b"{}"] * 1000) + b"]")
    assert batch["counts"]["validation_error"] == 1000
    assert batch["status"] == "failed"
    assert len(client.get(url + "/items").json()) == 50
    assert len(client.get(url + "/items?limit=200").json()) == 200
    assert client.get(url + "/items?limit=201").status_code == 422


def test_http_errors(client):
    for headers in ({}, {"Content-Type": "application/json;charset=latin1"}, JSON | {"Content-Encoding":"gzip"}):
        assert client.post(POST, headers=headers, content=b"[]").status_code == 415
    for end in ("", "/items"):
        assert client.get("/api/v1/batches/42" + end).status_code == 404


def test_lock(client, db):
    from batches import batch_lock
    with batch_lock(db):
        assert client.post(POST, headers=JSON, content=MIXED).status_code == 409
        with db.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM batch_imports")) == 0
    assert post(client, (INPUTS / "empty.json").read_bytes())[1]["status"] == EXPECTED["empty"]


def test_interrupted(client, db):
    with db.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE transport_order_lines ADD CHECK (part_number <> '部-A')")
    raw = MIXED[:-2] + b"," + VALID + b"]"
    response = client.post(POST, headers=JSON, content=raw)
    assert response.status_code == 503 and response.json() == {"code":"database_unavailable"}
    with db.connect() as conn:
        key = conn.scalar(text("SELECT id FROM batch_imports"))
        assert conn.scalar(text("SELECT count(*) FROM transport_orders")) == 1
        assert conn.scalar(text("SELECT count(*) FROM transport_order_lines")) == 0
    batch = client.get(f"/api/v1/batches/{key}").json()
    assert batch["status"] == "failed"
    assert batch["counts"]["failed"] == batch["counts"]["unattempted"] == 1
    assert batch["counts"]["created"] == 1
    assert client.get(f"/api/v1/artifacts/{batch['artifact_id']}").content == raw
    assert post(client, b"[]")[1]["status"] == "completed"


def test_atomic_link_failure(client, db):
    with db.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE batch_items ADD CHECK (position <> 0)")
    response = client.post(POST, content=MIXED, headers=JSON)
    assert response.status_code == 503
    with db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM submissions")) == 0
        assert conn.scalar(text("SELECT count(*) FROM source_artifacts")) == 1
        key = conn.scalar(text("SELECT id FROM batch_imports"))
    result = client.get(f"/api/v1/batches/{key}").json()
    assert result["status"] == "failed" and result["counts"]["unattempted"] == 6


def test_stream_limit(client, db):
    async def stream():
        yield b" " * (10 * 1024 * 1024)
        yield b"x"
        pytest.fail("Read past batch budget")

    async def send():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as session:
            return await session.post(POST, headers=JSON | {"Content-Length": "1"}, content=stream())

    assert asyncio.run(send()).status_code == 413
    with db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM source_artifacts")) == 0


def test_completed_replay(client):
    raw = b"[" + VALID + b"]"
    _, first = post(client, raw)
    _, replay = post(client, raw)
    assert first["status"] == replay["status"] == "completed"
    assert first["counts"]["created"] == replay["counts"]["duplicate"] == 1
