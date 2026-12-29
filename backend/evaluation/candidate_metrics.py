"""Independent advisory retrieval metrics over labelled business references."""

from collections import Counter

from .artifacts import require
from .metrics import Case, ratio

PRIMARY = {"ambiguous", "unknown_scope"}
BROADER = PRIMARY | {"incompatible_order"}
EXPECTED = BROADER | {"unmatched"}
SCHEMA = "candidate-predictions.v1"
POLICY = "rank.v1"
REASONS = {
    "ranked": {"unique_top_score"},
    "ambiguous": {"equal_top_scores"},
    "overflow": {"candidate_pool_overflow"},
    "no_candidates": {"no_compatible_targets"},
    "insufficient_evidence": {"missing_order_number", "missing_asn_observations", "missing_target_observations"},
    "blocked": {"exact_conflict", "pending_explicit_target", "inconsistent_exact_decision",
                "invalid_status_reference", "inconsistent_order_reference", "missing_exact_decision",
                "unsupported_reference", "inconsistent_target_observations"},
}


def _strings(values: list) -> bool:
    return all(isinstance(value, str) and value.strip() for value in values)


def _validate_row(row: dict) -> tuple:
    require(isinstance(row, dict) and row.keys() == {
        "source", "outcome", "reason", "pool_size", "pool_size_is_lower_bound",
        "top_tie_count", "candidates"}, "invalid evaluation fields")
    source = row["source"]
    require(isinstance(source, list) and len(source) == 4 and _strings(source[1:3])
            and ((source[0] == "STATUS" and type(source[3]) is int and source[3] >= 0)
                 or (source[0] == "ASN" and _strings(source[3:]))), "invalid candidate source")
    outcome, candidates = row["outcome"], row["candidates"]
    require(isinstance(outcome, str) and isinstance(row["reason"], str)
            and row["reason"] in REASONS.get(outcome, set()), "invalid candidate outcome or reason")
    require(isinstance(candidates, list) and len(candidates) <= 100
            and bool(candidates) == (outcome in {"ranked", "ambiguous"})
            and type(row["pool_size"]) is int
            and row["pool_size"] == (101 if outcome == "overflow" else len(candidates))
            and row["pool_size_is_lower_bound"] is (outcome == "overflow"), "invalid candidate pool")
    targets = set()
    for c in candidates:
        require(isinstance(c, dict) and c.keys() == {"score", "semantic_rank", "target"}
                and type(c["score"]) is int and 0 <= c["score"] <= 100
                and type(c["semantic_rank"]) is int, "invalid score or candidate fields")
        target = c["target"]
        require(isinstance(target, list) and len(target) == (2 if source[0] == "STATUS" else 3)
                and _strings(target), "invalid candidate target")
        require(tuple(target) not in targets, "duplicate candidate target")
        targets.add(tuple(target))
    scores = [c["score"] for c in candidates]
    for c in candidates:
        require(c["semantic_rank"] == 1 + sum(s > c["score"] for s in scores), "invalid semantic rank")
    ties = scores.count(max(scores)) if scores else 0
    require(type(row["top_tie_count"]) is int and row["top_tie_count"] == ties
            and (outcome == "ambiguous") == (ties > 1), "invalid top ties")
    return tuple(source)


def validate(document: dict) -> list[dict]:
    require(isinstance(document, dict) and document.keys() == {
        "schema_version", "policy_version", "exact_rule_version", "evaluations"}
        and document["schema_version"] == SCHEMA and document["policy_version"] == POLICY
        and document["exact_rule_version"] == "exact.v1" and isinstance(document["evaluations"], list),
        "invalid candidate export or policy")
    seen = set()
    for row in document["evaluations"]:
        key = _validate_row(row)
        require(key not in seen, "duplicate evaluation source")
        seen.add(key)
    return document["evaluations"]


def _recall(population: list[Case], proposals: dict) -> dict:
    n = len(population)
    positions = []
    proposed = 0
    for case in population:
        items = proposals.get(case.source, [])
        proposed += bool(items)
        for item in items:
            if tuple(item["target"]) == case.target:
                scores = [other["score"] for other in items]
                positions.append((1 + sum(s > item["score"] for s in scores),
                                  sum(s >= item["score"] for s in scores)))
                break
    recall = {}
    for k in (1, 3, 5):
        optimistic = sum(best <= k for best, _ in positions)
        guaranteed = sum(worst <= k for _, worst in positions)
        recall[str(k)] = dict(optimistic_hits=optimistic, guaranteed_hits=guaranteed,
                              optimistic=ratio(optimistic, n), guaranteed=ratio(guaranteed, n))
    return dict(denominator=n, proposed=proposed, coverage=ratio(proposed, n),
                retrieved=len(positions), retrieval_recall=ratio(len(positions), n), recall_at=recall)


def measure(cases: list[Case], rows: list[dict], *, orphans: set[tuple] | None = None) -> dict:
    """Rows are validated once before slicing. Only labels determine population membership."""
    primary = [c for c in cases if c.observable in PRIMARY]
    supported = {c.source for c in primary}
    broader = [c for c in cases if c.observable in BROADER]
    expected = {c.source for c in cases if c.observable in EXPECTED}
    negatives = {c.source for c in cases if c.observable == "unmatched"}
    proposals = {tuple(r["source"]): r["candidates"] for r in rows}
    # Keep raw proposals for anomaly diagnostics, but never reward orphan targets.
    eligible = {key: items for key, items in proposals.items() if not orphans or key not in orphans}
    negative_proposals = sum(bool(proposals.get(key)) for key in negatives)
    nonempty = {key for key in expected if proposals.get(key)}
    outcomes = Counter(r["outcome"] for r in rows if tuple(r["source"]) in expected)
    return dict(
        primary=_recall(primary, eligible), broader=_recall(broader, eligible),
        expected_references=len(expected), negative_references=len(negatives),
        negative_proposals=negative_proposals, negative_proposal_rate=ratio(negative_proposals, len(negatives)),
        missing=[list(key) for key in sorted(expected - proposals.keys())],
        unexpected=[list(key) for key in sorted(proposals.keys() - expected)],
        abstentions=len(expected - nonempty), outcomes={name: outcomes[name] for name in sorted(REASONS)},
        ambiguity_rate=ratio(outcomes["ambiguous"], len(nonempty)),
        unsupported_recommendations=sum(len(items) for key, items in proposals.items()
                                        if key not in supported),
        wrong_targets=sum(tuple(item["target"]) != c.target for c in broader
                          for item in proposals.get(c.source, [])),
    )
