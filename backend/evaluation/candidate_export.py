"""Final-cutoff advisory predictions. Operates only on the isolated runner database."""

from pathlib import Path
from time import perf_counter_ns

from sqlalchemy import Engine, text

import ranking_store
from matching import RULE_VERSION
from ranking import POLICY_VERSION

from .artifacts import require, write


def _prediction(header: dict) -> dict:
    source = header["source_snapshot"]
    status = header["kind"] == "STATUS"
    identity = ([source["event_id"], source["reference_position"]] if status else
                [source["advice_number"], source["asn_line_number"]])
    candidates = []
    for item in header["candidates"]:
        target = item["target_snapshot"]
        key = [target["source"], target["order_number"]]
        if not status:
            key.append(target["line_number"])
        candidates.append(dict(target=key, score=item["score"], semantic_rank=item["semantic_rank"]))
    return dict(source=[header["kind"], source["issuer"], *identity],
                outcome=header["outcome"], reason=header["reason"],
                pool_size=header["pool_size"], pool_size_is_lower_bound=header["outcome"] == "overflow",
                top_tie_count=header["top_tie_count"],
                candidates=sorted(candidates, key=lambda c: (-c["score"], c["target"])))


def export(engine: Engine) -> tuple[dict, dict]:
    start = perf_counter_ns()
    with engine.connect() as conn:
        ids = conn.scalars(text("""
            SELECT id FROM current_matching_decisions WHERE outcome <> 'matched' ORDER BY id
        """)).all()
    rows, samples = [], []
    for decision_id in ids:
        before = perf_counter_ns()
        refreshed = ranking_store.refresh(engine, decision_id)
        current = ranking_store.lookup_current(engine, decision_id)
        require(current["id"] == refreshed["id"] and current["policy_version"] == POLICY_VERSION
                and current["rule_version"] == RULE_VERSION, "candidate snapshot changed")
        rows.append(_prediction(current))
        samples.append(perf_counter_ns() - before)
    rows.sort(key=lambda r: r["source"])
    require(len({tuple(r["source"]) for r in rows}) == len(ids), "duplicate candidate source")
    predictions = dict(schema_version="candidate-predictions.v1", policy_version=POLICY_VERSION,
                       exact_rule_version=RULE_VERSION, evaluations=rows)
    return predictions, dict(samples=len(ids), elapsed_ns=perf_counter_ns()-start, latency_ns=samples)


def freeze(directory: Path, predictions: dict, timing: dict) -> dict:
    return dict(candidate_schema=predictions["schema_version"], candidate_policy=POLICY_VERSION,
                candidate_count=len(predictions["evaluations"]),
                candidate_predictions_sha256=write(directory / "candidate_predictions.json", predictions),
                candidate_timing_sha256=write(directory / "candidate_timing.json", timing))
