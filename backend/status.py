"""Synthetic trip-level status evidence."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from message_input import VALIDATION_CODES, Identifier, Issue, check_text, parse


IDENTIFIERS = {
    "source", "message_id", "event_id", "trip_reference", "order_number",
    "order_source", "shipment_number", "supplier_duns", "plant_code",
}
INSTANT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


class OrderReference(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    order_number: Identifier
    order_source: Identifier | None = None


class DuplicateReference(ValueError):
    def __init__(self, index: int):
        self.index = index
        super().__init__("Duplicate reference")


class TransportStatusEvent(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    source: Identifier
    message_id: Identifier
    type: Literal["STATUS"]
    event_id: Identifier
    trip_reference: Identifier
    event_type: Literal["PICKUP", "IN_TRANSIT", "ARRIVED"]
    event_time: datetime
    order_references: tuple[OrderReference, ...] = Field(max_length=500)
    shipment_number: Identifier | None = None
    supplier_duns: Identifier | None = None
    plant_code: Identifier | None = None

    @field_validator("event_time", mode="before")
    @classmethod
    def instant(cls, value: object) -> datetime:
        if not isinstance(value, str) or not INSTANT.fullmatch(value):
            raise ValueError("Expected timestamp with offset")
        try:
            return datetime.fromisoformat(value).astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("UTC instant out of range") from exc

    @field_validator("order_references", mode="before")
    @classmethod
    def freeze(cls, value: object) -> object:
        return tuple(value) if isinstance(value, list) else value

    @field_validator("order_references")
    @classmethod
    def unique(cls, refs: tuple[OrderReference, ...]) -> tuple[OrderReference, ...]:
        seen: set[OrderReference] = set()
        for index, ref in enumerate(refs):
            if ref in seen:
                raise DuplicateReference(index)
            seen.add(ref)
        return refs


@dataclass(frozen=True)
class StatusOutcome:
    status: Literal["parse_error", "validation_error", "valid"]
    event: TransportStatusEvent | None = None
    issues: tuple[Issue, ...] = ()


def process_status(raw: bytes) -> StatusOutcome:
    value, issue = parse(raw)
    if issue:
        return StatusOutcome("parse_error", issues=(issue,))
    if issue := check_text(value, IDENTIFIERS):
        return StatusOutcome("validation_error", issues=(issue,))
    try:
        event = TransportStatusEvent.model_validate(value)
    except ValidationError as exc:
        issues = []
        for error in exc.errors(include_input=False):
            location = error["loc"]
            cause = error.get("ctx", {}).get("error")
            code = VALIDATION_CODES.get(error["type"], "invalid_value")
            if error["type"] == "too_long":
                code = "too_many_references"
            elif isinstance(cause, DuplicateReference):
                code = "duplicate_reference"
                location = (*location, cause.index)
            elif location == ("event_time",) and error["type"] == "value_error":
                code = "invalid_event_time"
            issues.append(Issue(code, location))
        return StatusOutcome("validation_error", issues=tuple(issues))
    return StatusOutcome("valid", event)
