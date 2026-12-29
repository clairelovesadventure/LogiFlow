"""Directed-link scoring from independent final-cutoff annotations."""

from collections import Counter
from dataclasses import dataclass

EXPLICIT = {"explicit", "pending_then_explicit"}
INVALID = {"required", "invalid_quantity", "invalid_event_time", "invalid_json"}


@dataclass(frozen=True)
class Case:
    source: tuple
    target: tuple | None
    observable: str
    fault: str = "none"


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def link_metrics(predicted: set, truth: set) -> dict:
    tp = len(predicted & truth)
    fp, fn = len(predicted - truth), len(truth - predicted)
    return dict(tp=tp, fp=fp, fn=fn, precision=ratio(tp, tp+fp), recall=ratio(tp, tp+fn),
                f1=ratio(2*tp, 2*tp+fp+fn))


def measure(cases: list[Case], decisions: list[dict]) -> dict:
    clean = {(c.source, c.target) for c in cases if c.target is not None}
    visible = {(c.source, c.target) for c in cases if c.observable in EXPLICIT and c.target is not None}
    eligible = {c.source for c in cases if c.observable not in INVALID}
    messages = Counter(s[:3] for s in eligible)
    links = [(tuple(d["source"]), tuple(d["target"])) for d in decisions if d["outcome"] == "matched"]
    predicted = set(links)
    linked = {s for s, _ in predicted}
    automatic = Counter(s[:3] for s in eligible & linked)
    observed = {tuple(d["source"]) for d in decisions}
    targets = dict(clean)
    visible_sources = set(dict(visible))
    abstained = eligible - linked
    return dict(
        clean=link_metrics(predicted, clean), observable=link_metrics(predicted, visible),
        eligible_messages=len(messages), linked_messages=len(automatic),
        coverage=ratio(len(automatic), len(messages)),
        partial_messages=sum(count < messages[key] for key, count in automatic.items()),
        eligible_references=len(eligible), linked_references=len(eligible & linked),
        reference_coverage=ratio(len(eligible & linked), len(eligible)),
        unlinked_messages=len(messages)-len(automatic),
        abstentions=len(abstained), abstention_rate=ratio(len(abstained), len(eligible)),
        missing_decisions=len(eligible - observed),
        wrong_targets=sum(s in targets and t != targets[s] for s, t in predicted),
        unsupported_links=sum(s not in visible_sources for s, _ in predicted),
        duplicate_links=len(links)-len(predicted),
        duplicate_decisions=len(decisions)-len(observed),
        outcomes=dict(Counter(d["outcome"] for d in decisions)),
        reasons=dict(Counter(d["reason"] for d in decisions)),
        abstention_categories=dict(Counter(c.observable for c in cases if c.source in abstained)),
    )
