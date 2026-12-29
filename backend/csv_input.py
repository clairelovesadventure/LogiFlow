"""Synthetic flat T1 CSV contract and deterministic child encoding."""

import csv
import io
import json
import re
from threading import Lock

from batch_input import MAX_BATCH_BYTES, MAX_ITEMS, BatchInput

VERSION = "t1.csv.v1"
HEADER = ("source", "message_id", "order_number", "supplier_code", "plant_code",
          "dispatch_date", "line_number", "part_number")
_FIELD_LIMIT_LOCK = Lock()


def _structure_error(source: str) -> str | None:
    # strict=True still accepts bare quotes inside unquoted fields. Also bound
    # row width before csv.reader can allocate millions of empty fields.
    quoted = False
    start = 0
    columns = 1
    for match in re.finditer('[,"\r\n]', source):
        index = match.start()
        character = match.group()
        if character == '"':
            if not quoted and index != start and source[index - 1] != '"':
                return "invalid_csv"
            # Adjacent double quotes inside a quoted field toggle twice.
            quoted = not quoted
        elif not quoted:
            start = index + 1
            columns = columns + 1 if character == "," else 1
            if columns > 100:
                return "too_many_columns"
    return "invalid_csv" if quoted else None


def _derive(row: list[str]) -> bytes:
    source, message, number, supplier, plant, date, line, part = row
    lines = [{"line_number": line, "part_number": part}] if line or part else []
    child = dict(source=source, message_id=message, type="T1", order_number=number,
                 supplier_code=supplier, plant_code=plant, dispatch_date=date, lines=lines)
    return json.dumps(child, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def scan_csv(raw: bytes) -> BatchInput:
    if len(raw) > MAX_BATCH_BYTES:
        raise ValueError("batch_too_large")
    try:
        source = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return BatchInput(error="invalid_utf8")
    if error := _structure_error(source):
        return BatchInput(error=error)

    # csv's process-wide default is smaller than the child limit. A wide
    # field belongs to item validation, not file syntax. Restore on every exit.
    with _FIELD_LIMIT_LOCK:
        previous = csv.field_size_limit(MAX_BATCH_BYTES)
        try:
            reader = csv.reader(io.StringIO(source, newline=""), strict=True)
            if tuple(next(reader, ())) != HEADER:
                return BatchInput(error="invalid_csv_header")
            records = []
            count = 0
            for count, row in enumerate(reader, 1):
                if len(row) != len(HEADER):
                    return BatchInput(error="invalid_column_count")
                if count <= MAX_ITEMS:
                    records.append(row)
        except csv.Error:
            return BatchInput(error="invalid_csv")
        finally:
            csv.field_size_limit(previous)
    if count > MAX_ITEMS:
        return BatchInput(count=count, error="too_many_messages")
    return BatchInput(tuple(_derive(row) for row in records), count)
