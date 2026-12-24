import json
from datetime import date
from pathlib import Path

import pytest

from t1 import process_t1


ROOT = Path(__file__).resolve().parents[2] / "data/fixtures/t1"
EXPECTED = json.loads((ROOT / "expected.json").read_text())


def raw(name):
    return (ROOT / "inputs" / f"{name}.json").read_bytes()


def message(**fields):
    return json.dumps(json.loads(raw("valid")) | fields).encode()


def check_error(data, code, location=(), status="validation_error"):
    result = process_t1(data)
    assert result.status == status
    assert result.order is None
    assert (code, location) in [(i.code, i.location) for i in result.issues]


@pytest.mark.parametrize("name", EXPECTED)
def test_manual_cases(name):
    status, first, second = EXPECTED[name]
    if status != "valid":
        check_error(raw(name), first, tuple(second), status)
        return
    result = process_t1(raw(name))
    assert result.status == "valid" and not result.issues
    assert (result.order.order_number, result.order.plant_code) == (first, second)


def test_canonical_identity_and_replay():
    assert raw("valid") == raw("replay")
    order = process_t1(raw("valid")).order
    assert order == process_t1(raw("replay")).order
    assert order.dispatch_date == date(2024, 2, 29)
    assert (order.source, order.message_id, order.supplier_code) == ("SYN-A", "01", "003")
    assert (order.lines[0].line_number, order.lines[0].part_number) == ("01", "00-A")
    other = process_t1(raw("conflict")).order
    assert (other.source, other.order_number) == (order.source, order.order_number)
    assert other.message_id != order.message_id and other.plant_code != order.plant_code


def test_normalization_is_scoped_and_audited():
    result = process_t1(raw("trim"))
    assert not result.order.lines
    change, = result.changes
    assert (change.location, change.before, change.after, change.rule_version) == (
        ("order_number",), " 0007 ", "0007", "SYN-A.order-trim.v1"
    )
    assert not process_t1(raw("valid")).changes
    other = process_t1(message(source="SYN-B", order_number=" 00-a "))
    assert other.order.order_number == " 00-a " and not other.changes
    invalid = process_t1(message(order_number=" 0007 ", dispatch_date="bad"))
    assert invalid.order is None and invalid.changes == result.changes


@pytest.mark.parametrize("key", ["source", "message_id", "order_number", "supplier_code", "plant_code"])
def test_strict_ids(key):
    check_error(message(**{key: 1}), "string_required", (key,))
    check_error(message(**{key: " "}), "blank", (key,))


@pytest.mark.parametrize("key", ["line_number", "part_number"])
def test_line_ids(key):
    line = {"line_number": "1", "part_number": "2"}
    check_error(message(lines=[line | {key: 1}]), "string_required", ("lines", 0, key))


@pytest.mark.parametrize("value", ["20240229", "2024-W09-4", "2024-2-29", "2024-02-29T00:00:00", 0, None])
def test_exact_date(value):
    check_error(message(dispatch_date=value), "invalid_date", ("dispatch_date",))


def test_shape():
    check_error(b"[]", "object_required")
    check_error(message(type="T3"), "invalid_type", ("type",))
    check_error(message(extra=True), "unexpected_field", ("extra",))
    check_error(message(lines=None), "array_required", ("lines",))
    check_error(message(lines=[{}]), "required", ("lines", 0, "part_number"))


def test_size_and_depth():
    limit = 256 * 1024
    assert process_t1(raw("valid").ljust(limit)).order
    check_error(raw("valid").ljust(limit + 1), "message_too_large", status="parse_error")
    assert process_t1(b"[" * 20 + b"]" * 20).status == "validation_error"
    check_error(b"[" * 21 + b"]" * 21, "too_deep", status="parse_error")
    check_error(b"\xff", "invalid_utf8", status="parse_error")
    check_error(b'{"x":NaN}', "invalid_json", status="parse_error")
    check_error(b'{"x":1,"x":2}', "duplicate_key", status="parse_error")


def test_field_and_line_limits():
    check_error(message(order_number="[" * 4096), "identifier_too_long", ("order_number",))
    check_error(message(order_number=" " * 4096 + "a"), "text_too_long", ("order_number",))
    lines = [{"line_number": str(i), "part_number": "A"} for i in range(501)]
    assert len(process_t1(message(lines=lines[:500])).order.lines) == 500
    check_error(message(lines=lines), "too_many_lines", ("lines",))


def test_model_enforces_line_invariants():
    from pydantic import ValidationError
    from t1 import TransportOrder

    with pytest.raises(ValidationError):
        TransportOrder.model_validate_json(raw("duplicate"))
    assert isinstance(process_t1(raw("valid")).order.lines, tuple)


@pytest.mark.parametrize("bad,code", [
    ("\x00", "nul_character"), ("\ud800", "invalid_unicode"), ("\udfff", "invalid_unicode")
])
def test_unsafe_text_never_reaches_evidence(bad, code):
    for fields, path in [
        ({"order_number": f" A{bad} "}, ("order_number",)),
        ({bad: "x"}, ()),
        ({"lines": [{bad: "x"}]}, ("lines", 0)),
        ({"lines": [{"part_number": bad}]}, ("lines", 0, "part_number")),
        ({"extra": [bad]}, ("extra", 0)),
    ]:
        data = message(**({"order_number": " A "} | fields))
        check_error(data, code, path)
        result = process_t1(data)
        assert not result.changes
        assert bad not in str(result.issues[0].location)
        json.dumps(result.issues[0].location, ensure_ascii=False).encode()


@pytest.mark.parametrize("value", ["a" * 128, "é" * 64, "🚚" * 32, "部" * 42 + "ß"])
def test_utf8_limit_before_normalization(value):
    assert process_t1(message(order_number=value)).order.order_number == value
    oversized = message(order_number=value + " ")
    check_error(oversized, "identifier_too_long", ("order_number",))
    assert not process_t1(oversized).changes
    line = {"part_number": value + "x", "line_number": "01"}
    check_error(message(lines=[line]), "identifier_too_long", ("lines", 0, "part_number"))


def test_general_text_limit():
    check_error(message(dispatch_date="x" * 4096), "invalid_date", ("dispatch_date",))
    check_error(message(dispatch_date="x" * 4097), "text_too_long", ("dispatch_date",))


def test_order_and_line_are_frozen():
    from pydantic import ValidationError

    order = process_t1(raw("valid")).order
    with pytest.raises(ValidationError, match="frozen_instance"):
        order.order_number = "new"
    with pytest.raises(ValidationError, match="frozen_instance"):
        order.lines[0].part_number = "new"
