"""ADR-014 exact baseline over canonical observations only."""

from dataclasses import dataclass
from typing import Literal


RULE_VERSION = "exact.v1"


@dataclass(frozen=True)
class Reference:
    kind: Literal["STATUS", "ASN"]
    order_source: str | None
    order_number: str | None
    plant_code: str | None
    order_line_number: str | None = None
    supplier_code: str | None = None
    part_number: str | None = None


@dataclass(frozen=True)
class Order:
    source: str
    order_number: str
    plant_code: str
    supplier_code: str
    # The scoped lookup supplies only the requested line, if present.
    line_number: str | None = None
    part_number: str | None = None


@dataclass(frozen=True)
class Decision:
    outcome: Literal["matched", "pending", "conflict", "unmatched"]
    reason: str
    evidence: dict


def match(reference: Reference, order: Order | None) -> Decision:
    line = reference.kind == "ASN"
    evidence = {
        "order_source": reference.order_source,
        "order_number": reference.order_number,
        "plant_code": reference.plant_code,
    }
    if line:
        evidence.update(order_line_number=reference.order_line_number,
                        supplier_code=reference.supplier_code, part_number=reference.part_number)
    if reference.order_number is None:
        return Decision("unmatched", "missing_order_reference", evidence)
    if reference.order_source is None:
        return Decision("unmatched", "missing_order_source", evidence)
    if line and reference.order_line_number is None:
        return Decision("unmatched", "missing_order_line_number", evidence)
    if order is None or (order.source, order.order_number) != (
        reference.order_source, reference.order_number
    ):
        return Decision("pending", "order_not_found", evidence)

    observed = {"plant_code": order.plant_code}
    evidence["observed"] = observed
    conflicts = []
    if line:
        observed["supplier_code"] = order.supplier_code
        observed["line_number"] = order.line_number
        if reference.order_line_number != order.line_number:
            return Decision("conflict", "order_line_not_found", evidence)
        observed["part_number"] = order.part_number
        if reference.supplier_code != order.supplier_code:
            conflicts.append("supplier_mismatch")
        if reference.part_number != order.part_number:
            conflicts.append("part_mismatch")
    if reference.plant_code is not None and reference.plant_code != order.plant_code:
        conflicts.append("plant_mismatch")
    if conflicts:
        evidence["contradictions"] = conflicts
        return Decision("conflict", conflicts[0], evidence)
    return Decision("matched", "exact_reference", evidence)
