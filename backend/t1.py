"""Single-message synthetic Transport Order processing."""

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from message_input import (
    Change, Identifier, Issue, VALIDATION_CODES, check_text, parse, text_error,
)


T1_FIELDS = {
    "source", "message_id", "order_number", "supplier_code", "plant_code",
    "line_number", "part_number",
}


class OrderLine(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    line_number: Identifier
    part_number: Identifier


class _DuplicateLine(ValueError):
    def __init__(self, index: int):
        self.index = index
        super().__init__("Duplicate line number")


class TransportOrder(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    source: Identifier
    message_id: Identifier
    type: Literal["T1"]
    order_number: Identifier
    supplier_code: Identifier
    plant_code: Identifier
    dispatch_date: date
    lines: tuple[OrderLine, ...] = Field(default=(), max_length=500)

    @field_validator("lines", mode="before")
    @classmethod
    def freeze_lines(cls, value: object) -> object:
        return tuple(value) if isinstance(value, list) else value

    @field_validator("lines")
    @classmethod
    def unique_lines(cls, lines: tuple[OrderLine, ...]) -> tuple[OrderLine, ...]:
        seen: set[str] = set()
        for index, line in enumerate(lines):
            if line.line_number in seen:
                raise _DuplicateLine(index)
            seen.add(line.line_number)
        return lines

    @field_validator("dispatch_date", mode="before")
    @classmethod
    def calendar_date(cls, value: object) -> date:
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("Expected YYYY-MM-DD")
        return date.fromisoformat(value)


@dataclass(frozen=True)
class Outcome:
    status: Literal["parse_error", "validation_error", "valid"]
    order: TransportOrder | None = None
    issues: tuple[Issue, ...] = ()
    changes: tuple[Change, ...] = ()


def normalize(data: dict) -> tuple[dict, tuple[Change, ...]]:
    number = data.get("order_number")
    # Guard direct calls as well as the normal processing path.
    if data.get("source") == "SYN-A" and isinstance(number, str) and not text_error(number, identifier=True):
        trimmed = number.strip()
        if trimmed != number:
            change = Change(("order_number",), number, trimmed, "SYN-A.order-trim.v1")
            return data | {"order_number": trimmed}, (change,)
    return data, ()


def validate(data: dict, changes: tuple[Change, ...]) -> Outcome:
    try:
        order = TransportOrder.model_validate(data)
    except ValidationError as exc:
        issues = []
        for error in exc.errors(include_input=False):
            location = error["loc"]
            code = VALIDATION_CODES.get(error["type"], "invalid_value")
            cause = error.get("ctx", {}).get("error")
            if error["type"] == "too_long":
                code = "too_many_lines"
            elif isinstance(cause, _DuplicateLine):
                code = "duplicate_line"
                location = ("lines", cause.index, "line_number")
            elif location == ("dispatch_date",) and error["type"] == "value_error":
                code = "invalid_date"
            issues.append(Issue(code, location))
        return Outcome("validation_error", issues=tuple(issues), changes=changes)

    return Outcome("valid", order, changes=changes)


def process_t1(raw: bytes) -> Outcome:
    value, issue = parse(raw)
    if issue:
        return Outcome("parse_error", issues=(issue,))
    if issue := check_text(value, T1_FIELDS):
        return Outcome("validation_error", issues=(issue,))
    if not isinstance(value, dict):
        return Outcome("validation_error", issues=(Issue("object_required"),))
    normalized, changes = normalize(value)
    return validate(normalized, changes)
