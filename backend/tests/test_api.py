import asyncio
import os
from hashlib import sha256
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError

from api import create_app

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DB_PASSWORD"), reason="isolated PostgreSQL test database required"
)
INPUTS = Path(__file__).resolve().parents[2] / "data/fixtures/t1/inputs"
VALID = (INPUTS / "valid.json").read_bytes()
POST = "/api/v1/submissions/t1"
JSON = {"Content-Type": "application/json; charset=utf-8"}


@pytest.fixture
def client(db):
    with TestClient(create_app(db)) as client:
        yield client


def submit(client, raw, status):
    response = client.post(POST, content=raw, headers=JSON)
    assert response.status_code == 201
    receipt = response.json()
    assert receipt["status"] == status
    location = response.headers["location"]
    assert location == f"/api/v1/submissions/{receipt['id']}"
    record = client.get(location).json()
    assert record["id"] == receipt["id"] and record["status"] == status
    assert record["created_at"] and record["completed_at"]
    assert record["sha256"] == sha256(raw).hexdigest()
    artifact = client.get(f"/api/v1/artifacts/{record['artifact_id']}")
    assert artifact.headers["content-type"] == "application/octet-stream"
    assert artifact.content == raw
    return record


def test_order_and_replays(client):
    first = submit(client, VALID, "created")
    replay = submit(client, VALID, "duplicate")
    assert replay["id"] != first["id"]
    for key in ("order_id", "logical_message_id", "artifact_id"):
        assert replay[key] == first[key] is not None
    conflict = submit(client, (INPUTS / "conflict.json").read_bytes(), "conflict")
    assert conflict["issues"][0]["code"] == "order_conflict"
    assert conflict["order_id"] is None
    order = client.get(f"/api/v1/transport-orders/{first['order_id']}").json()
    assert order["order_number"] == "0007" and order["plant_code"] == "001"
    assert order["dispatch_date"] == "2024-02-29"
    assert order["lines"] == [{"line_number": "01", "part_number": "00-A"}]
    assert order["submission_id"] == first["id"]
    assert order["logical_message_id"] == first["logical_message_id"]
    assert order["message_id"] == "01" and order["source"] == "SYN-A"


def test_changes(client):
    record = submit(client, (INPUTS / "trim.json").read_bytes(), "created")
    assert record["changes"] == [{
        "before": " 0007 ", "after": "0007", "location": ["order_number"],
        "rule_version": "SYN-A.order-trim.v1",
    }]


@pytest.mark.parametrize("raw,status,code,location", [
    (b"{", "parse_error", "invalid_json", []),
    (b"\xff", "parse_error", "invalid_utf8", []),
    ((INPUTS / "missing.json").read_bytes(), "validation_error", "required", ["plant_code"]),
])
def test_invalid(client, raw, status, code, location):
    record = submit(client, raw, status)
    assert record["issues"] == [{"code": code, "location": location}]
    assert record["source"] is record["order_id"] is record["logical_message_id"] is None


def test_unknown(client):
    for resource in ("submissions", "transport-orders", "artifacts"):
        for key in ("42", "0", "-1", "abc", str(2**63), "9" * 5000):
            response = client.get(f"/api/v1/{resource}/{key}")
            assert response.status_code == 404
            assert response.json() == {"code": "not_found"}


def test_limits(client, db):
    limit = VALID.ljust(256 * 1024)
    for extra, expected in [(b"", 201), (b"x", 413)]:
        request = client.build_request("POST", POST, headers=JSON, content=iter([limit, extra]))
        assert "content-length" not in request.headers
        assert client.send(request).status_code == expected
    assert client.post(POST, content=limit + b"x", headers=JSON).status_code == 413
    for headers in [{}, {"Content-Type": "text/plain"}, JSON | {"Content-Encoding": "gzip"}]:
        assert client.post(POST, content=VALID, headers=headers).status_code == 415
    with db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM submissions")) == 1
        assert conn.scalar(text("SELECT count(*) FROM source_artifacts")) == 1


def test_database_unavailable(client, db):
    @event.listens_for(db, "checkout")
    def unavailable(*args):
        raise OperationalError("SELECT secret", {}, Exception("password"))

    try:
        for response in (client.get("/api/v1/submissions/1"), client.post(POST, content=VALID, headers=JSON)):
            assert response.status_code == 503
            assert response.json() == {"code": "database_unavailable"}
    finally:
        event.remove(db, "checkout", unavailable)


def test_stream_stops_at_first_excess_byte(client, db):
    async def chunks():
        yield b" " * (256 * 1024)
        yield b"x"
        pytest.fail("Read past the first oversized chunk")

    async def send():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as session:
            return await session.post(POST, content=chunks(), headers=JSON | {"Content-Length": "1"})

    response = asyncio.run(send())
    assert response.status_code == 413
    assert response.json() == {"code": "message_too_large"}
    with db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM submissions")) == 0
