"""Single-message synthetic Transport Order processing."""

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, field_validator


Location = tuple[str | int, ...]
MAX_MESSAGE_BYTES = 256 * 1024
MAX_TEXT = 4096
MAX_IDENTIFIER_BYTES = 128
_IDENTIFIER_FIELDS = {
    "source", "message_id", "order_number", "supplier_code", "plant_code",
    "line_number", "part_number",
}


@dataclass(frozen=True)
class Issue:
    code: str
    location: Location = ()


@dataclass(frozen=True)
class Change:
    location: Location
    before: str
    after: str
    rule_version: str


def _text_error(value: str, *, identifier: bool = False) -> str | None:
    if "\x00" in value:
        return "nul_character"
    if len(value) > MAX_TEXT:
        return "text_too_long"
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError:
        # JSON escapes can introduce unpaired surrogates after UTF-8 decoding.
        return "invalid_unicode"
    if identifier and len(encoded) > MAX_IDENTIFIER_BYTES:
        return "identifier_too_long"
    return None


def _check_text(value: object, path: Location = ()) -> Issue | None:
    if isinstance(value, str):
        code = _text_error(value, identifier=bool(path and path[-1] in _IDENTIFIER_FIELDS))
        return Issue(code, path) if code else None
    if isinstance(value, dict):
        for key, child in value.items():
            if code := _text_error(key):
                return Issue(code, path)  # Never echo an unsafe key.
            if issue := _check_text(child, (*path, key)):
                return issue
    elif isinstance(value, list):
        for index, child in enumerate(value):
            if issue := _check_text(child, (*path, index)):
                return issue
    return None


def _validate_identifier(value: str) -> str:
    if code := _text_error(value, identifier=True):
        raise ValueError(code)
    if not value.strip():
        raise ValueError("Blank identifier")
    return value


Identifier = Annotated[str, Field(max_length=MAX_TEXT), AfterValidator(_validate_identifier)]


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


class _DuplicateKey(ValueError):
    pass


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise _DuplicateKey
    return result


def _reject_constant(token: str) -> None:
    raise ValueError(token)


def _depth_exceeded(value: object, depth: int = 1) -> bool:
    if not isinstance(value, (dict, list)):
        return False
    children = value.values() if isinstance(value, dict) else value
    return depth > 20 or any(_depth_exceeded(child, depth + 1) for child in children)


def parse(raw: bytes) -> tuple[object, Issue | None]:
    if len(raw) > MAX_MESSAGE_BYTES:
        return None, Issue("message_too_large")
    try:
        value = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique_keys, parse_constant=_reject_constant
        )
    except UnicodeDecodeError:
        return None, Issue("invalid_utf8")
    except _DuplicateKey:
        return None, Issue("duplicate_key")
    except RecursionError:
        return None, Issue("too_deep")
    except ValueError:
        return None, Issue("invalid_json")
    if _depth_exceeded(value):
        return None, Issue("too_deep")
    return value, None


def normalize(data: dict) -> tuple[dict, tuple[Change, ...]]:
    number = data.get("order_number")
    # Guard direct calls as well as the normal processing path.
    if data.get("source") == "SYN-A" and isinstance(number, str) and not _text_error(number, identifier=True):
        trimmed = number.strip()
        if trimmed != number:
            change = Change(("order_number",), number, trimmed, "SYN-A.order-trim.v1")
            return data | {"order_number": trimmed}, (change,)
    return data, ()


_CODES = {
    "missing": "required",
    "string_type": "string_required",
    "string_too_long": "text_too_long",
    "literal_error": "invalid_type",
    "extra_forbidden": "unexpected_field",
    "tuple_type": "array_required",
    "model_type": "object_required",
    "too_long": "too_many_lines",
    "value_error": "blank",
}


def validate(data: dict, changes: tuple[Change, ...]) -> Outcome:
    try:
        order = TransportOrder.model_validate(data)
    except ValidationError as exc:
        issues = []
        for error in exc.errors(include_input=False):
            location = error["loc"]
            code = _CODES.get(error["type"], "invalid_value")
            cause = error.get("ctx", {}).get("error")
            if isinstance(cause, _DuplicateLine):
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
    if issue := _check_text(value):
        return Outcome("validation_error", issues=(issue,))
    if not isinstance(value, dict):
        return Outcome("validation_error", issues=(Issue("object_required"),))
    normalized, changes = normalize(value)
    return validate(normalized, changes)
