"""Validate the array envelope and retain exact UTF-8 element slices."""

import json
import re
from dataclasses import dataclass

MAX_BATCH_BYTES = 10 * 1024 * 1024
MAX_ITEMS = 1000
_SPACE = re.compile(r"[ \r\n\t]*")


@dataclass(frozen=True)
class BatchInput:
    items: tuple[bytes, ...] = ()
    count: int | None = None
    error: str | None = None


def _invalid_constant(token: str) -> None:
    raise ValueError(token)


def scan_batch(raw: bytes) -> BatchInput:
    if len(raw) > MAX_BATCH_BYTES:
        raise ValueError("batch_too_large")
    try:
        source = raw.decode("utf-8")
    except UnicodeDecodeError:
        return BatchInput(error="invalid_utf8")

    # Only the outer separators belong to the batch. JSONDecoder consumes
    # whole values, including embedded delimiters and escaped strings.
    decoder = json.JSONDecoder(parse_constant=_invalid_constant, parse_int=str)
    pos = _SPACE.match(source).end()
    if not source.startswith("[", pos):
        return BatchInput(error="array_required" if pos < len(source) else "invalid_json")
    pos = _SPACE.match(source, pos + 1).end()
    count = 0
    items = []
    try:
        if not source.startswith("]", pos):
            while True:
                _, end = decoder.raw_decode(source, pos)
                count += 1
                if count <= MAX_ITEMS:
                    items.append(source[pos:end].encode("utf-8"))
                pos = _SPACE.match(source, end).end()
                if not source.startswith(",", pos):
                    break
                pos = _SPACE.match(source, pos + 1).end()
    except (ValueError, RecursionError):
        return BatchInput(error="invalid_json")
    if not source.startswith("]", pos) or _SPACE.match(source, pos + 1).end() != len(source):
        return BatchInput(error="invalid_json")
    if count > MAX_ITEMS:
        return BatchInput(count=count, error="too_many_messages")
    return BatchInput(tuple(items), count)
