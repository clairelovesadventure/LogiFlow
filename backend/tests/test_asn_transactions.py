"""Observe the acceptance boundary and races on each independent identity."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from sqlalchemy import text

import persistence
from queries import get_submission


pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DB_PASSWORD"), reason="isolated PostgreSQL test database required"
)
INPUTS = Path(__file__).resolve().parents[2] / "data/fixtures/asn/inputs"


def test_acceptance_visible_before_decoding(db, monkeypatch):
    raw = (INPUTS / "malformed.json").read_bytes()
    decode = persistence.process_asn

    def observe(payload):
        with db.connect() as conn:
            row = conn.execute(text("""
                SELECT ingestion_type, status, logical_message_id, raw
                FROM submissions JOIN source_artifacts ON artifact_id = source_artifacts.id
            """)).one()
            assert row == ("ASN", "pending", None, raw)
        return decode(payload)

    monkeypatch.setattr(persistence, "process_asn", observe)
    assert persistence.submit_asn(db, raw).status == "parse_error"


@pytest.mark.parametrize(("competitor", "issue"), [
    ("retargeted", "message_conflict"),
    ("changed", "advice_conflict"),
])
def test_competing_facts_preserve_winner(db, competitor, issue):
    barrier = Barrier(2)

    def send(name):
        raw = (INPUTS / f"{name}.json").read_bytes()
        barrier.wait(timeout=10)
        return persistence.submit_asn(db, raw)

    with ThreadPoolExecutor(2) as pool:
        attempts = list(pool.map(send, ["three", competitor]))
    assert sorted(a.status for a in attempts) == ["conflict", "created"]
    loser = next(a for a in attempts if a.status == "conflict")
    detail = get_submission(db, loser.id)
    assert detail["issues"] == [{"code": issue, "location": []}]
    assert detail["asn_id"] is detail["logical_message_id"] is None
    with db.connect() as conn:
        for table in ("despatch_advices", "despatch_advice_lines", "logical_messages"):
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 1
    winner = "three" if attempts[0].status == "created" else competitor
    assert persistence.submit_asn(db, (INPUTS / f"{winner}.json").read_bytes()).status == "duplicate"
