import json
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from asn import process_asn


INPUTS = Path(__file__).resolve().parents[2] / "data/fixtures/asn/inputs"


def process(count=1, **fields):
    data = json.loads((INPUTS / "three.json").read_bytes())
    line = data["lines"][0] | fields
    data["lines"] = [line | {"line_number": str(i)} for i in range(count)]
    return process_asn(json.dumps(data).encode())


@pytest.mark.parametrize("quantity", [
    3, 3.5, True, None, "0", "0.000", "-3", "+3", " 3", "3\n", "3e1", "NaN",
    "Infinity", ".1", "1.", "１２", "1000000000000", "1.0000000", "0.0000001",
])
def test_quantity(quantity):
    result = process(quantity=quantity, unit="KG")
    assert result.advice is None
    assert result.issues[0].code == "invalid_quantity"


def test_unit_and_precision():
    assert process(quantity="3.5").advice is None
    for value, unit in [("3.000", "PCE"), ("0.000001", "KG"), ("999999999999.999999", "KG")]:
        line = process(quantity=value, unit=unit).advice.lines[0]
        assert isinstance(line.quantity, Decimal)
        assert str(line.quantity) == value
        assert line.unit == unit


def test_cardinality_and_immutability():
    assert process(0).issues[0].code == "too_few_lines"
    assert process(501).issues[0].code == "too_many_lines"
    advice = process(500).advice
    assert isinstance(advice.lines, tuple) and len(advice.lines) == 500
    with pytest.raises(ValidationError):
        advice.source = "other"
    with pytest.raises(ValidationError):
        advice.lines[0].quantity = Decimal("1")


@pytest.mark.parametrize("ref", [
    {}, [], [{"order_number": "1"}], {"order_number": "x", "order_source": " "},
    {"order_number": "x", "line_number": "é" * 65}, {"order_number": "x", "order_id": 1},
])
def test_reference_shape(ref):
    assert process(order_reference=ref).status == "validation_error"


def test_bounds():
    assert process(part_number="x\0").issues[0].code == "nul_character"
    assert process_asn(b'{"type":"ASN","type":"ASN"}').issues[0].code == "duplicate_key"
    assert process_asn(b"[" * 21 + b"]" * 21).issues[0].code == "too_deep"
    assert process_asn(b" " * 262145).issues[0].code == "message_too_large"
