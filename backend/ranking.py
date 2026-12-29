"""Advisory rank.v1 over one unresolved assertion and a bounded canonical pool."""

from dataclasses import dataclass, field, replace
from datetime import date
from typing import Literal

from matching import Order, Reference, match

POLICY_VERSION = "rank.v1"
MAX_CANDIDATES = 100
_ASN = {
    "order_number": 25, "order_source": 15, "order_line_number": 10,
    "supplier_code": 15, "plant_code": 10, "part_number": 15,
}
_STATUS = {"order_number": 40, "order_source": 30, "plant_code": 30}
_ORDER_FIELDS = {"order_source": "source", "order_line_number": "line_number"}

type Outcome = Literal["ranked", "ambiguous", "no_candidates", "insufficient_evidence", "blocked", "overflow"]
type Classification = Literal["supporting", "missing", "contradictory"]


@dataclass(frozen=True)
class RankingInput:
    reference: Reference
    dispatch_date: date | None
    exact_outcome: str | None
    exact_reason: str | None


@dataclass(frozen=True)
class Candidate:
    order: Order
    dispatch_date: date | None = None


@dataclass(frozen=True)
class Evidence:
    feature: str
    classification: Classification
    source_value: str | None
    candidate_value: str | None
    points: int
    reason: str


@dataclass(frozen=True)
class RankedCandidate:
    candidate: Candidate
    score: int
    rank: int
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True)
class Exclusion:
    candidate: Candidate
    reasons: tuple[str, ...]
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True)
class RankingResult:
    outcome: Outcome
    reason: str
    ranked: tuple[RankedCandidate, ...] = ()
    excluded: tuple[Exclusion, ...] = ()
    policy_version: str = field(default=POLICY_VERSION, init=False)
    established: Literal[False] = field(default=False, init=False)

    @property
    def top_score(self) -> int | None:
        return self.ranked[0].score if self.ranked else None

    @property
    def top_tie_count(self) -> int:
        return sum(item.rank == 1 for item in self.ranked)


def _gate(request: RankingInput) -> RankingResult | None:
    ref = request.reference
    if request.exact_outcome in ("matched", "conflict"):
        return RankingResult("blocked", f"exact_{request.exact_outcome}")
    if not request.exact_outcome or not request.exact_reason:
        return RankingResult("blocked", "missing_exact_decision")
    if ref.kind == "STATUS":
        if not ref.order_number:
            return RankingResult("insufficient_evidence", "missing_order_number")
        if ref.order_line_number is not None:
            return RankingResult("blocked", "invalid_status_reference")
    elif ref.kind == "ASN":
        if not all((ref.plant_code, ref.supplier_code, ref.part_number)):
            return RankingResult("insufficient_evidence", "missing_asn_observations")
        if ref.order_number is None and (ref.order_source is not None or ref.order_line_number is not None):
            return RankingResult("blocked", "inconsistent_order_reference")
    else:
        return RankingResult("blocked", "unsupported_reference")

    # exact.v1 resolves missing assertion fields before looking up an order.
    # A complete key with no target stays pending, even if alternatives exist.
    expected = match(ref, None)
    if (request.exact_outcome, request.exact_reason) != (expected.outcome, expected.reason):
        return RankingResult("blocked", "inconsistent_exact_decision")
    if expected.outcome == "pending":
        return RankingResult("blocked", "pending_explicit_target")
    return None


def _identity(candidate: Candidate, asn: bool) -> tuple[str, str, str]:
    order = candidate.order
    return order.source, order.order_number, (order.line_number or "") if asn else ""


def _compare(name: str, source: str | None, target: str | None) -> Evidence:
    if source is None or target is None:
        return Evidence(name, "missing", source, target, 0, f"{name}_missing")
    if source != target:
        return Evidence(name, "contradictory", source, target, 0, f"{name}_mismatch")
    return Evidence(name, "supporting", source, target, 0, f"{name}_equal")


def _timing(actual: date | None, planned: date | None) -> Evidence:
    source = actual.isoformat() if actual else None
    target = planned.isoformat() if planned else None
    if actual is None or planned is None:
        return Evidence("dispatch_date", "missing", source, target, 0, "dispatch_date_missing")
    days = abs((actual - planned).days)
    # Planned and actual dates may differ. Even a large gap is only a soft discrepancy.
    if days > 3:
        return Evidence("dispatch_date", "contradictory", source, target, 0, "dispatch_date_gap_over_3")
    points, reason = ((10, "same_day"), (6, "one_day"), (3, "two_or_three_days"))[min(days, 2)]
    return Evidence("dispatch_date", "supporting", source, target, points, reason)


def _assess(request: RankingInput, candidate: Candidate) -> Exclusion | tuple[Evidence, ...]:
    ref, order = request.reference, candidate.order
    weights = _ASN if ref.kind == "ASN" else _STATUS
    comparisons = tuple(
        _compare(name, getattr(ref, name), getattr(order, _ORDER_FIELDS.get(name, name)))
        for name in weights
    )
    # Missing assertions are allowed. A target lacking canonical identifiers
    # or required comparison fields cannot provide an eligible order or line.
    contradictions = tuple(e.reason for e in comparisons if e.classification == "contradictory")
    if contradictions:
        return Exclusion(candidate, contradictions, comparisons)
    if any(not e.candidate_value for e in comparisons):
        return Exclusion(candidate, ("missing_target_observations",), comparisons)

    evidence = tuple(
        replace(e, points=weights[e.feature]) if e.classification == "supporting" else e
        for e in comparisons
    )
    if ref.kind == "ASN":
        evidence += (_timing(request.dispatch_date, candidate.dispatch_date),)
    return evidence


def rank(request: RankingInput, candidates: tuple[Candidate, ...]) -> RankingResult:
    """Assign competition ranks. Business keys order presentation within ties only."""
    if stop := _gate(request):
        return stop
    if len(candidates) > MAX_CANDIDATES:
        return RankingResult("overflow", "candidate_pool_overflow")

    unique = {}
    for candidate in candidates:
        key = _identity(candidate, request.reference.kind == "ASN")
        if key in unique and unique[key] != candidate:
            return RankingResult("blocked", "inconsistent_target_observations")
        unique[key] = candidate

    scored = []
    excluded = []
    for key in sorted(unique):
        candidate = unique[key]
        evidence = _assess(request, candidate)
        if isinstance(evidence, Exclusion):
            excluded.append(evidence)
        else:
            scored.append((sum(e.points for e in evidence), candidate, evidence))

    if not scored:
        if excluded and all(e.reasons == ("missing_target_observations",) for e in excluded):
            return RankingResult("insufficient_evidence", "missing_target_observations", excluded=tuple(excluded))
        return RankingResult("no_candidates", "no_compatible_targets", excluded=tuple(excluded))

    ranked = []
    for position, (score, candidate, evidence) in enumerate(sorted(scored, key=lambda x: -x[0]), 1):
        place = ranked[-1].rank if ranked and ranked[-1].score == score else position
        ranked.append(RankedCandidate(candidate, score, place, evidence))
    if len(ranked) > 1 and ranked[1].rank == 1:
        return RankingResult("ambiguous", "equal_top_scores", tuple(ranked), tuple(excluded))
    return RankingResult("ranked", "unique_top_score", tuple(ranked), tuple(excluded))
