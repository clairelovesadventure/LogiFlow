"""Verify frozen runs before loading development truth. No production imports."""

import argparse
import re
from collections import Counter
from math import ceil
from pathlib import Path

from .artifacts import (
    RESULTS, ROOT, ROUTES, checksums, digest, encode, identifier, inputs, read_json,
    regular, require, write,
)
from .metrics import Case, EXPLICIT, INVALID, measure


def frozen_run(directory: Path) -> tuple[dict, list, dict, dict]:
    require(not directory.is_symlink(), "invalid run directory")
    marker = directory / "frozen.json"
    meta = read_json(regular(marker))
    require(not marker.stat().st_mode & 0o222, "run is not frozen")
    require(re.fullmatch("[a-f0-9]{32}", directory.name) and meta["run_id"] == directory.name
            and meta["schema"] == f"evaluation_{directory.name}" and meta["postgres"][0] == 16
            and meta["rule_version"] == "exact.v1" and re.fullmatch("[a-f0-9]{64}", meta["source_sha256"]),
            "invalid run identity")
    arrivals, files = inputs(directory / "input")
    hashes = checksums(files)
    require(hashes == meta["inputs"] and digest(encode(hashes)) == meta["input_sha256"],
            "staged input checksum mismatch")
    artifacts = {}
    for name in ("predictions", "timing"):
        path = directory / f"{name}.json"
        raw = regular(path)
        require(not path.stat().st_mode & 0o222 and digest(raw) == meta[name + "_sha256"],
                f"{name} not frozen or checksum mismatch")
        artifacts[name] = read_json(raw)
    predictions, timing = artifacts["predictions"], artifacts["timing"]
    samples = sorted(timing["latency_ns"])
    n = len(arrivals)
    require(timing["samples"] == len(samples) == n
            and all(type(value) is int and value > 0 for value in samples)
            and timing["elapsed_ns"] >= sum(samples)
            and timing.get("per_second") == n * 1e9 / timing["elapsed_ns"]
            and timing.get("p50_ms") == samples[ceil(n * .5)-1] / 1e6
            and timing.get("p95_ms") == samples[ceil(n * .95)-1] / 1e6,
            "incomplete or inconsistent timing data")
    require(predictions["rule_version"] == meta["rule_version"], "policy mismatch")
    receipts = predictions["submissions"]
    require(len(receipts) == len(arrivals), "incomplete submissions")
    for entry, receipt in zip(arrivals, receipts, strict=True):
        require((receipt["instance"], receipt["kind"]) == (entry["instance"], ROUTES[entry["route"]])
                and receipt["status"] in {"created", "duplicate", "parse_error", "validation_error", "conflict"}
                and isinstance(receipt["issues"], list), "submission mismatch")
    require(isinstance(predictions.get("decisions"), list), "invalid decision inventory")
    for d in predictions["decisions"]:
        require(isinstance(d, dict) and isinstance(d.get("source"), list)
                and len(d["source"]) == 4, "invalid decision source")
        kind, issuer, number, slot = d["source"]
        require(d["rule_version"] == meta["rule_version"] and isinstance(d["reason"], str)
                and d["reason"] and d["outcome"] in {"matched", "conflict", "pending", "unmatched"}
                and all(isinstance(s, str) and s for s in (issuer, number))
                and ((kind == "STATUS" and type(slot) is int and slot >= 0)
                     or (kind == "ASN" and isinstance(slot, str) and slot)), "invalid decision")
        target = d["target"]
        if d["outcome"] == "matched":
            require(isinstance(target, list) and len(target) == (2 if kind == "STATUS" else 3)
                    and all(isinstance(x, str) and x for x in target), "invalid target")
        else:
            require(target is None, "unexpected target")
    return meta, arrivals, predictions, timing


def verified_truth(root: Path, meta: dict) -> tuple[dict, dict]:
    dataset = identifier(meta["dataset"])
    manifest = read_json(regular(root / "private" / dataset / "manifest.json"))
    config = manifest["config"]
    require(config["split"] == "development" and config["profile"] in {"tiny", "demo"}
            and digest(encode(config)) == manifest["config_sha256"], "expected development manifest")
    _, originals = inputs(root / "generated" / dataset)
    hashes = checksums(originals)
    require(hashes == meta["inputs"], "original input checksum mismatch")
    raw = regular(root / "ground_truth" / dataset / "labels.json")
    expected = {"generated/" + name: value for name, value in hashes.items()}
    expected["ground_truth/labels.json"] = digest(raw)
    require(manifest["sha256"] == expected, "private manifest checksum mismatch")
    return manifest, read_json(raw)


def graph(labels: dict, manifest: dict, arrivals: list[dict]) -> tuple[list[Case], dict]:
    """Recover business identities from independent clean graph and instance annotations."""
    instances = labels["instances"]
    kinds = {e["instance"]: ROUTES[e["route"]] for e in arrivals}
    counts = manifest["counts"]
    require(instances.keys() == kinds.keys() and len(kinds) == counts["total"] == manifest["config"]["count"]
            and all(counts[k] == n for k, n in Counter(kinds.values()).items()), "instance inventory mismatch")
    ledger = manifest["fault_ledger"]
    faults = {f["instance"]: f["fault"] for f in ledger}
    require(len(ledger) == len(faults) and Counter(faults.values()) == Counter(manifest["config"]["faults"])
            and all(instances[f["instance"]]["observable"] == f["expected"] for f in ledger),
            "fault ledger mismatch")
    events, lines = labels["events"], labels["advice_lines"]
    orders = {o for event in events.values() for o in event["orders"]}
    require(all(event["orders"] for event in events.values()), "missing event references")
    expected = {**dict.fromkeys(orders, "T1"), **dict.fromkeys(events, "STATUS"),
                **dict.fromkeys(lines, "ASN")}
    require(len(expected) == counts["clean"] == len(orders)+len(events)+len(lines), "clean inventory mismatch")
    cases, seen = [], {}
    for key, kind in kinds.items():
        item = instances[key]
        canonical, category = item["canonical"], item["observable"]
        fault = faults.get(key, "none")
        require(expected.get(canonical) == kind, "unknown canonical identity")
        if fault == "none":
            require(category in {"valid", "explicit", "ambiguous", "unmatched"}, "missing fault annotation")
        if item["replay_of"] is not None:
            require(category == "duplicate" and fault == "duplicate"
                    and seen.get(canonical) == item["replay_of"]
                    and item["message_id"] == instances[item["replay_of"]]["message_id"], "invalid replay")
            continue
        require(canonical not in seen and category != "duplicate", "duplicate canonical identity")
        seen[canonical] = key
        if kind == "T1":
            require(category == "valid", "unexpected order annotation")
            continue
        if kind == "STATUS":
            require(category in EXPLICIT | {"invalid_event_time"}, "unknown event annotation")
            event = events[canonical]
            edges = [Case((kind, event["carrier"], canonical, pos), (event["issuer"], order),
                          category, fault) for pos, order in enumerate(event["orders"])]
        else:
            line = lines[canonical]
            require(category in INVALID | {"explicit", "ambiguous", "unmatched",
                                          "unknown_scope", "incompatible_order"}, "unknown line annotation")
            target = None
            if line["order"] is not None:
                target = (line["issuer"], line["order"], line["order_line"])
                require(line["order"] in orders and all(target), "unknown clean target")
            require((target is None) == (category == "unmatched"), "inconsistent negative")
            edges = [Case((kind, line["supplier"], canonical, line["line"]), target, category, fault)]
        cases.extend(edges)
    require(seen.keys() == expected.keys(), "missing clean instances")
    return cases, faults


def report(labels: dict, manifest: dict, arrivals: list, predictions: dict) -> dict:
    cases, faults = graph(labels, manifest, arrivals)
    receipts, decisions = predictions["submissions"], predictions["decisions"]
    # A missing decision or an invented source is a model error. Group each
    # prediction once without using submission success to define eligibility.
    sources = {c.source: c for c in cases}

    def breakdown(attribute: str, categories: set[str]) -> dict:
        groups = {key: [] for key in categories}
        for decision in decisions:
            case = sources.get(tuple(decision["source"]))
            key = getattr(case, attribute) if case else "unexpected"
            groups.setdefault(key, []).append(decision)
        return {key: measure([c for c in cases if getattr(c, attribute) == key], rows)
                for key, rows in sorted(groups.items())}

    instances = labels["instances"]
    actual = Counter(r["status"] for r in receipts)
    mismatches = []
    for r in receipts:
        category = instances[r["instance"]]["observable"]
        if category == "duplicate":
            expected = "duplicate"
        elif category in INVALID:
            expected = "parse_error" if category == "invalid_json" else "validation_error"
        else:
            expected = "created"
        if r["status"] != expected:
            mismatches.append(dict(instance=r["instance"], expected=expected, actual=r["status"]))
    invalid = sum(i["observable"] in INVALID for i in instances.values())
    replays = sum(i["replay_of"] is not None for i in instances.values())
    by_fault = {}
    for fault, metrics in breakdown("fault", set(faults.values()) | {"none"}).items():
        rows = [r for r in receipts if faults.get(r["instance"], "none") == fault]
        by_fault[fault] = dict(submissions=dict(Counter(r["status"] for r in rows)), metrics=metrics)
    return dict(
        submissions=dict(actual), excluded_invalid=invalid, excluded_replays=replays,
        submission_mismatches=mismatches,
        overall=measure(cases, decisions),
        by_fault=by_fault,
        by_type={kind: measure([c for c in cases if c.source[0] == kind],
                               [d for d in decisions if d["source"][0] == kind])
                 for kind in ("ASN", "STATUS")},
        by_observation=breakdown("observable", {c.observable for c in cases}),
    )


def score(run_id: str) -> dict:
    directory = RESULTS / identifier(run_id)
    meta, arrivals, predictions, timing = frozen_run(directory)
    manifest, labels = verified_truth(ROOT / "data", meta)
    result = report(labels, manifest, arrivals, predictions)
    result.update(run_id=run_id, scorer_sha256=digest(encode({
        name: digest(regular(Path(__file__).with_name(name)))
        for name in ("artifacts.py", "metrics.py", "scorer.py")
    })), profile=manifest["config"]["profile"], split="development",
                  predictions_sha256=meta["predictions_sha256"], input_sha256=meta["input_sha256"],
                  config_sha256=manifest["config_sha256"],
                  labels_sha256=manifest["sha256"]["ground_truth/labels.json"],
                  performance={k: v for k, v in timing.items() if k != "latency_ns"})
    write(directory / "report.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    result = score(parser.parse_args().run_id)
    print(encode(result["overall"]).decode().strip())
