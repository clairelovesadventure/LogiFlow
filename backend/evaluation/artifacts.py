"""Input-only staging and deterministic artifact encoding shared by both CLIs."""

import hashlib
import json
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
RESULTS = ROOT / "benchmarks/results"
ROUTES = {f"/api/v1/submissions/{k.lower()}": k for k in ("T1", "STATUS", "ASN")}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def encode(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def read_json(raw: bytes):
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), "duplicate JSON key")
        return dict(pairs)

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def identifier(name: str) -> str:
    require(bool(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name)), "unsafe identifier")
    return name


def regular(path: Path) -> bytes:
    require(not path.is_symlink() and path.is_file(), f"expected regular file: {path.name}")
    return path.read_bytes()


def write(path: Path, value: object) -> str:
    raw = encode(value)
    with path.open("xb") as output:
        output.write(raw)
    path.chmod(0o400)
    return digest(raw)


def inputs(folder: Path) -> tuple[list[dict], dict[str, bytes]]:
    """Allow only the v1 arrival file and its exact message inventory."""
    messages = folder / "messages"
    for directory in (folder.parent, folder, messages):
        require(not directory.is_symlink() and directory.is_dir(), "invalid input directory")
    require({p.name for p in folder.iterdir()} == {"arrival.json", "messages"}, "unexpected input file")
    files = {"arrival.json": regular(folder / "arrival.json")}
    arrivals = read_json(files["arrival.json"])
    require(isinstance(arrivals, list) and bool(arrivals), "empty arrival list")
    for pos, entry in enumerate(arrivals, 1):
        require(set(entry) == {"arrival", "path", "instance", "route"}, "invalid arrival fields")
        key = entry["instance"]
        require(bool(re.fullmatch("[a-f0-9]{32}", key)), "invalid instance")
        name = f"messages/{key}.json"
        require(entry["arrival"] == pos and type(entry["arrival"]) is int and
                entry["route"] in ROUTES and entry["path"] == name and name not in files,
                "invalid arrival order, route or path")
        files[name] = regular(folder / name)
    require({p.name for p in messages.iterdir()} == {Path(k).name for k in files if k != "arrival.json"},
            "unexpected message inventory")
    return arrivals, files


def checksums(files: dict[str, bytes]) -> dict[str, str]:
    return {name: digest(raw) for name, raw in files.items()}


def stage(source: Path, destination: Path) -> None:
    _, files = inputs(source)
    destination.mkdir()
    (destination / "messages").mkdir()
    for name, raw in files.items():
        path = destination / name
        with path.open("xb") as output:
            output.write(raw)
        path.chmod(0o400)
    for folder in (destination / "messages", destination):
        folder.chmod(0o500)


def candidate_inventory(decisions: list[dict], rows: list[dict]) -> tuple[set[tuple], set[tuple]]:
    """Compare final business keys without labels. Return missing and orphan sources."""
    exact = {tuple(d["source"]): d["outcome"] for d in decisions}
    exported = {tuple(row["source"]) for row in rows}
    require(len(exact) == len(decisions), "duplicate final exact inventory source")
    require(len(exported) == len(rows), "duplicate candidate inventory source")
    matched = {key for key, outcome in exact.items() if outcome == "matched"}
    require(matched.isdisjoint(exported), "candidate evaluation for already matched exact decision")
    return exact.keys() - matched - exported, exported - exact.keys()
