import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from status import process_status


ONE = json.loads((Path(__file__).resolve().parents[2] / "data/fixtures/status/inputs/one.json").read_bytes())


def process(**changes):
    return process_status(json.dumps(ONE | changes).encode())


def test_immutable_utc():
    event = process(event_time="2026-03-01T00:01:00.123456+01:00").event
    assert event.event_time == datetime(2026, 2, 28, 23, 1, 0, 123456, UTC)
    assert event.event_time.tzinfo is UTC
    with pytest.raises(ValidationError):
        event.event_type = "ARRIVED"
    with pytest.raises(ValidationError):
        event.order_references[0].order_number = "new"


@pytest.mark.parametrize("value", [
    "2026-02-29T10:00:00Z", "2026-01-01T10:00:00+01:60",
    "2026-01-01T10:00:00.0000001Z", "0001-01-01T00:00:00+01:00", 0, None,
])
def test_time(value):
    assert process(event_time=value).issues[0].code == "invalid_event_time"


def test_references():
    refs = [{"order_number": str(i)} for i in range(501)]
    assert process(order_references=[]).event.order_references == ()
    assert len(process(order_references=refs[:500]).event.order_references) == 500
    assert process(order_references=refs).issues[0].code == "too_many_references"
    assert process(order_references=[refs[0], refs[0] | {"order_source": None}]).issues[0].code == "duplicate_reference"
    assert process(order_references=[{"order_number": " 01 "}]).event.order_references[0].order_number == " 01 "


@pytest.mark.parametrize("changes, code", [
    ({"order_references": [{"order_number": "1", "order_source": "é" * 65}]}, "identifier_too_long"),
    ({"plant_code": "\0"}, "nul_character"), ({"source": "\ud800"}, "invalid_unicode"),
    ({"type": "T1"}, "invalid_type"), ({"event_type": "pickup"}, "invalid_type"),
    ({"trip_reference": " "}, "blank"), ({"other": "x"}, "unexpected_field"),
])
def test_validation(changes, code):
    assert process(**changes).issues[0].code == code


def test_json():
    assert process_status(b'{"a":1,"a":2}').issues[0].code == "duplicate_key"
    assert process_status(b'\xff').issues[0].code == "invalid_utf8"
