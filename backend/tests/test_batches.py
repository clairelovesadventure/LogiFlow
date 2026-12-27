import json
from pathlib import Path

import pytest

from batch_input import scan_batch


ROOT = Path(__file__).resolve().parents[2] / "data/fixtures/batches"
EXPECTED = json.loads((ROOT / "expected.json").read_text())
BOUNDS = json.loads((ROOT / "boundaries.json").read_text())


def test_original_slices():
    raw = (ROOT / "inputs/mixed.json").read_bytes()
    batch = scan_batch(raw)
    assert batch.count == 6 and batch.error is None
    assert batch.items[4] == b'{"source":"SYN-A","source":"SYN-B"}'
    assert batch.items[5] == raw.splitlines()[6].strip()
    literal = '["部,]", {"a": "\\u0030", "b":[null,true]}, -1.2e3]'.encode()
    assert list(scan_batch(literal).items) == [
        '"部,]"'.encode(), b'{"a": "\\u0030", "b":[null,true]}', b'-1.2e3'
    ]


@pytest.mark.parametrize("raw", [b"", b"[,]", b"[1 2]", b"[1,]", b"[NaN]", b"[] []", b"[1"])
def test_malformed(raw):
    result = scan_batch(raw)
    assert result.error == "invalid_json" and not result.items and result.count is None


@pytest.mark.parametrize("count,code", BOUNDS["empty_object_count"])
def test_count_boundary(count, code):
    result = scan_batch(b"[" + b",".join([b"{}"] * count) + b"]")
    assert result.count == count and result.error == code
    assert len(result.items) == (0 if code else count)
