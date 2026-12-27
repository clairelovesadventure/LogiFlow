"""Bounded JSON decoding and identifier policy for single messages."""

import json
import re
from datetime import date
from dataclasses import dataclass
from typing import Annotated

from pydantic import AfterValidator, Field


Location = tuple[str | int, ...]
MAX_MESSAGE_BYTES = 256 * 1024
MAX_TEXT = 4096
MAX_IDENTIFIER_BYTES = 128


VALIDATION_CODES = {
    "missing": "required",
    "string_type": "string_required",
    "string_too_long": "text_too_long",
    "literal_error": "invalid_type",
    "extra_forbidden": "unexpected_field",
    "tuple_type": "array_required",
    "model_type": "object_required",
    "value_error": "blank",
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


def text_error(value: str, *, identifier: bool = False) -> str | None:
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


def check_text(value: object, identifiers: set[str], path: Location = ()) -> Issue | None:
    if isinstance(value, str):
        code = text_error(value, identifier=bool(path and path[-1] in identifiers))
        return Issue(code, path) if code else None
    if isinstance(value, dict):
        for key, child in value.items():
            if code := text_error(key):
                return Issue(code, path)  # Never echo an unsafe key.
            if issue := check_text(child, identifiers, (*path, key)):
                return issue
    elif isinstance(value, list):
        for index, child in enumerate(value):
            if issue := check_text(child, identifiers, (*path, index)):
                return issue
    return None


def _validate_identifier(value: str) -> str:
    if code := text_error(value, identifier=True):
        raise ValueError(code)
    if not value.strip():
        raise ValueError("Blank identifier")
    return value


Identifier = Annotated[str, Field(max_length=MAX_TEXT), AfterValidator(_validate_identifier)]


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


def calendar_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Expected YYYY-MM-DD")
    return date.fromisoformat(value)
