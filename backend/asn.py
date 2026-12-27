"""One independently designed synthetic despatch advice."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, field_validator

from message_input import VALIDATION_CODES, Identifier, Issue, calendar_date, check_text, parse


IDENTIFIERS = {
    "source", "message_id", "advice_number", "supplier_code", "plant_code",
    "shipment_number", "delivery_number", "delivery_note_number", "supplier_duns",
    "line_number", "part_number", "order_number", "order_source",
}


class AssertedOrder(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    order_number: Identifier
    order_source: Identifier | None = None
    line_number: Identifier | None = None


class DespatchAdviceLine(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    line_number: Identifier
    part_number: Identifier
    unit: Literal["PCE", "KG"]
    quantity: Decimal
    order_reference: AssertedOrder | None = None

    @field_validator("quantity", mode="before")
    @classmethod
    def exact_quantity(cls, value: object, info: ValidationInfo) -> Decimal:
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,6})?", value):
            raise ValueError("Expected decimal string")
        quantity = Decimal(value)
        if quantity <= 0:
            raise ValueError("Expected positive quantity")
        if info.data.get("unit") == "PCE" and quantity != quantity.to_integral_value():
            raise ValueError("Expected whole pieces")
        return quantity


class DuplicateLine(ValueError):
    def __init__(self, index: int):
        self.index = index
        super().__init__("Duplicate line number")


class DespatchAdvice(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    source: Identifier
    message_id: Identifier
    type: Literal["ASN"]
    advice_number: Identifier
    supplier_code: Identifier
    plant_code: Identifier
    dispatch_date: date
    shipment_number: Identifier | None = None
    delivery_number: Identifier | None = None
    delivery_note_number: Identifier | None = None
    supplier_duns: Identifier | None = None
    lines: tuple[DespatchAdviceLine, ...] = Field(min_length=1, max_length=500)

    _date = field_validator("dispatch_date", mode="before")(calendar_date)

    @field_validator("lines", mode="before")
    @classmethod
    def freeze(cls, value: object) -> object:
        return tuple(value) if isinstance(value, list) else value

    @field_validator("lines")
    @classmethod
    def unique(cls, lines: tuple[DespatchAdviceLine, ...]) -> tuple[DespatchAdviceLine, ...]:
        seen = set()
        for index, line in enumerate(lines):
            if line.line_number in seen:
                raise DuplicateLine(index)
            seen.add(line.line_number)
        return lines


@dataclass(frozen=True)
class AsnOutcome:
    status: Literal["parse_error", "validation_error", "valid"]
    advice: DespatchAdvice | None = None
    issues: tuple[Issue, ...] = ()


def process_asn(raw: bytes) -> AsnOutcome:
    value, issue = parse(raw)
    if issue:
        return AsnOutcome("parse_error", issues=(issue,))
    if issue := check_text(value, IDENTIFIERS):
        return AsnOutcome("validation_error", issues=(issue,))
    try:
        advice = DespatchAdvice.model_validate(value)
    except ValidationError as exc:
        issues = []
        for error in exc.errors(include_input=False):
            location = error["loc"]
            kind = error["type"]
            cause = error.get("ctx", {}).get("error")
            code = VALIDATION_CODES.get(kind, "invalid_value")
            if isinstance(cause, DuplicateLine):
                code = "duplicate_line"
                location = ("lines", cause.index, "line_number")
            elif kind in ("too_short", "too_long"):
                code = "too_few_lines" if kind == "too_short" else "too_many_lines"
            elif kind == "value_error" and location == ("dispatch_date",):
                code = "invalid_date"
            elif kind == "value_error" and location[-1:] == ("quantity",):
                code = "invalid_quantity"
            elif kind == "literal_error" and location[-1:] == ("unit",):
                code = "invalid_unit"
            issues.append(Issue(code, location))
        return AsnOutcome("validation_error", issues=tuple(issues))
    return AsnOutcome("valid", advice)
