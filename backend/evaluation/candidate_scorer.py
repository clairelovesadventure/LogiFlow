"""Score verified development candidate artifacts offline, independently of production."""

import argparse
from pathlib import Path

from .artifacts import (
    RESULTS, ROOT, candidate_inventory, digest, encode, identifier, read_json, regular, require, write,
)
from .candidate_metrics import POLICY, SCHEMA, measure, validate
from .metrics import INVALID
from .scorer import frozen_run, graph, verified_truth


def _frozen(directory: Path, meta: dict) -> tuple[list[dict], dict]:
    require(meta.get("candidate_schema") == SCHEMA and meta.get("candidate_policy") == POLICY
            and type(meta.get("candidate_count")) is int, "missing or invalid candidate metadata")
    artifacts = {}
    for name in ("candidate_predictions", "candidate_timing"):
        path = directory / f"{name}.json"
        raw = regular(path)
        require(not path.stat().st_mode & 0o222 and digest(raw) == meta.get(name + "_sha256"),
                f"{name} not frozen or checksum mismatch")
        artifacts[name] = read_json(raw)
    rows = validate(artifacts["candidate_predictions"])
    timing = artifacts["candidate_timing"]
    require(isinstance(timing, dict) and timing.keys() == {"samples", "latency_ns", "elapsed_ns"}
            and type(timing["samples"]) is int and type(timing["elapsed_ns"]) is int
            and isinstance(timing["latency_ns"], list)
            and timing["samples"] == len(rows) == meta["candidate_count"] == len(timing["latency_ns"])
            and all(type(t) is int and t > 0 for t in timing["latency_ns"])
            and timing["elapsed_ns"] > 0 and sum(timing["latency_ns"]) <= timing["elapsed_ns"],
            "inconsistent candidate count or timing")
    return rows, timing


def score(run_id: str) -> dict:
    directory = RESULTS / identifier(run_id)
    meta, arrivals, baseline, _ = frozen_run(directory)
    rows, timing = _frozen(directory, meta)
    missing, orphans = candidate_inventory(baseline["decisions"], rows)
    inventory = dict(
        missing_evaluations=[list(key) for key in sorted(missing)], missing_count=len(missing),
        orphan_sources=[list(key) for key in sorted(orphans)], orphan_count=len(orphans),
        orphan_recommendations=sum(len(r["candidates"]) for r in rows if tuple(r["source"]) in orphans),
    )
    manifest, labels = verified_truth(ROOT / "data", meta)
    cases, faults = graph(labels, manifest, arrivals)
    instances = labels["instances"].values()

    def metrics(subset, predictions):
        return measure(subset, predictions, orphans=orphans)

    def breakdown(attribute, groups):
        keys = {c.source: getattr(c, attribute) for c in cases}
        if any(tuple(r["source"]) not in keys for r in rows):
            groups.add("unexpected")
        return {key: metrics([c for c in cases if keys[c.source] == key],
                             [r for r in rows if keys.get(tuple(r["source"]), "unexpected") == key])
                for key in sorted(groups)}

    result = dict(
        run_id=run_id, policy_version=POLICY, split="development", profile=manifest["config"]["profile"],
        input_sha256=meta["input_sha256"], predictions_sha256=meta["predictions_sha256"],
        candidate_predictions_sha256=meta["candidate_predictions_sha256"],
        source_sha256=meta["source_sha256"], config_sha256=manifest["config_sha256"],
        labels_sha256=manifest["sha256"]["ground_truth/labels.json"],
        scorer_sha256=digest(encode({name: digest(regular(Path(__file__).with_name(name)))
            for name in ("artifacts.py", "metrics.py", "scorer.py", "candidate_metrics.py", "candidate_scorer.py")})),
        excluded_invalid=sum(i["observable"] in INVALID for i in instances),
        excluded_replays=sum(i["replay_of"] is not None for i in instances),
        inventory=inventory, overall=metrics(cases, rows),
        by_type={kind: metrics([c for c in cases if c.source[0] == kind],
                               [r for r in rows if r["source"][0] == kind]) for kind in ("ASN", "STATUS")},
        by_observation=breakdown("observable", {c.observable for c in cases}),
        by_fault=breakdown("fault", set(faults.values()) | {"none"}),
        performance=dict(samples=timing["samples"], elapsed_ns=timing["elapsed_ns"]),
    )
    write(directory / "candidate_report.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    print(encode(score(parser.parse_args().run_id)["overall"]).decode().strip())
