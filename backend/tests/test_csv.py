"""Manual flat CSV examples and file versus child boundaries."""

import json
from pathlib import Path

import pytest

from csv_input import scan_csv
from message_input import MAX_MESSAGE_BYTES

FIXTURES = Path(__file__).resolve().parents[2] / "data/fixtures"
RAW = (FIXTURES / "csv/orders.csv").read_bytes()
EXPECTED = json.loads((FIXTURES / "csv/expected.json").read_text())
HEADER, ROW = RAW.splitlines(keepends=True)[:2]


@pytest.mark.parametrize("ending", [b"\r", b"\n", b"\r\n"])
def test_csv_contract(ending):
    batch = scan_csv(b"\xef\xbb\xbf" + RAW.replace(b"\n", ending))
    assert batch.count == 5 and not batch.error
    assert batch.items[0] == (FIXTURES / "t1/inputs/valid.json").read_bytes().strip()
    assert json.loads(batch.items[1])["lines"] == []
    assert json.loads(batch.items[2])["lines"][0]["part_number"] == EXPECTED["multiline_part"].replace(
        "\n", ending.decode())
    assert json.loads(batch.items[3])["lines"] == [{"line_number": "", "part_number": "incomplete"}]


@pytest.mark.parametrize("bad", [
    b"wrong\n", HEADER.upper(), HEADER + ROW + b"\xff", HEADER + ROW + b"\n",
    HEADER + ROW + b'"unfinished', HEADER + ROW + b'"abc"x,1,2,3,4,5,6,7',
    HEADER + ROW + b'a"b,1,2,3,4,5,6,7', HEADER + ROW + b"1,2",
    HEADER + ROW + b"," * 100,
])
def test_bad_structure_has_no_children(bad):
    result = scan_csv(bad)
    assert result.error and not result.items


def test_record_and_message_boundaries():
    assert scan_csv(HEADER).count == 0
    assert len(scan_csv(HEADER + ROW * 1000).items) == 1000
    overflow = scan_csv(HEADER + ROW * 1001)
    assert overflow.count == 1001 and overflow.error == "too_many_messages" and not overflow.items
    for extra in (0, 1):
        padding = MAX_MESSAGE_BYTES - len(scan_csv(HEADER + ROW).items[0]) + extra
        result = scan_csv(HEADER + ROW.rstrip() + b"x" * padding)
        assert len(result.items[0]) == MAX_MESSAGE_BYTES + extra


def test_no_derivation_before_structural_acceptance(monkeypatch):
    def unexpected(row):
        pytest.fail("Serialized a child before validating the complete CSV")

    monkeypatch.setattr("csv_input._derive", unexpected)
    assert scan_csv(HEADER + ROW + b"bad,width").error == "invalid_column_count"
    assert scan_csv(HEADER + ROW * 1001).error == "too_many_messages"
