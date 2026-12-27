"""Versioned experiment contract and independent deterministic streams."""

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from random import Random

VERSIONS = {
    "config_version": 1, "generator_version": "1.0", "random_version": "py312-mt19937-v1",
    "schemas": {"T1": "1", "STATUS": "1", "ASN": "1"},
}
FAMILIES = {"development": "single-line", "held-out": "mixed-material"}
PROFILES = {"tiny": 30, "demo": 300}
LINE_FAULTS = ("missing_field", "invalid_quantity", "unknown_issuer", "contradiction", "malformed")
FAULTS = (*LINE_FAULTS, "invalid_timestamp", "out_of_order", "duplicate")


def encode(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def stream(config: dict, name: str) -> Random:
    return Random(digest(encode([config["split"], config["seed"], name])))


def unique_fields(pairs: list) -> dict:
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate configuration field")
    return dict(pairs)


def load(path: Path) -> dict:
    config = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    validate(config)
    return config


def validate(c: dict) -> None:
    fields = {"revision", "seed", "split", "profile", "family", "trips", "faults", "count", "clock"}
    if not isinstance(c, dict) or set(c) != fields | VERSIONS.keys():
        raise ValueError("unexpected configuration fields")
    if any(encode(c[k]) != encode(v) for k, v in VERSIONS.items()):
        raise ValueError("unsupported schema or version")
    if not isinstance(c["split"], str) or FAMILIES.get(c["split"]) != c["family"] or not c["family"]:
        raise ValueError("unsupported split or scenario family")
    f = c["faults"]
    if not isinstance(f, dict) or set(f) != set(FAULTS):
        raise ValueError("specify every fault count")
    if any(type(x) is not int or x < 0 for x in [c["revision"], c["seed"], c["count"], c["trips"], *f.values()]):
        raise ValueError("expected nonnegative integer counts, revision and seed")
    if not isinstance(c["profile"], str) or PROFILES.get(c["profile"]) != c["count"]:
        raise ValueError("unexpected profile size")
    n = c["trips"]
    if not c["revision"] or n < 2 or 7 * n + f["duplicate"] != c["count"]:
        raise ValueError("reserve duplicates and allow at least two trips")
    if f["duplicate"] > 2 * n or sum(f[k] for k in LINE_FAULTS) > 2 * (n - 1):
        raise ValueError("insufficient distinct orders or scoped advices")
    if f["invalid_timestamp"] + f["out_of_order"] > n:
        raise ValueError("insufficient distinct status events")
    if not isinstance(c["clock"], str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", c["clock"]):
        raise ValueError("expected UTC clock with second precision")
    if datetime.fromisoformat(c["clock"]).year >= 9999:
        raise ValueError("clock needs room for event offsets")
