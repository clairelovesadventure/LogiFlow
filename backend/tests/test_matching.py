import json
from pathlib import Path

import pytest

from matching import Order, Reference, match


CASES = Path(__file__).resolve().parents[2] / "data/fixtures/matching/expected.json"


@pytest.mark.parametrize("kind,changes,outcome,reason", json.loads(CASES.read_text()))
def test_exact(kind, changes, outcome, reason):
    fields = dict(order_source="O1", order_number="007", plant_code="P1")
    if kind == "ASN":
        fields.update(order_line_number="01", supplier_code="S1", part_number="A")
    decision = match(Reference(kind, **(fields | changes)), Order("O1", "007", "P1", "S1", "01", "A"))
    assert (decision.outcome, decision.reason) == (outcome, reason)


def test_all_contradictions():
    ref = Reference("ASN", "O1", "007", "P2", "01", "S2", "B")
    assert match(ref, None).outcome == "pending"
    result = match(ref, Order("O1", "007", "P1", "S1", "01", "A"))
    assert result.outcome == "conflict"
    assert set(result.evidence["contradictions"]) == {"supplier_mismatch", "plant_mismatch", "part_mismatch"}
