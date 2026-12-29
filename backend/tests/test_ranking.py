"""Hand-authored observations and expectations for rank.v1."""

from dataclasses import FrozenInstanceError, replace
from datetime import date, timedelta
from itertools import permutations

import pytest

from matching import Order, Reference
from ranking import Candidate, RankingInput, rank

DAY = date(2026, 3, 5)
ASN = RankingInput(Reference("ASN", None, None, "P", None, "S", "A"),
                   DAY, "unmatched", "missing_order_reference")
UNKNOWN = RankingInput(Reference("ASN", None, "007", "P", "01", "S", "A"),
                       DAY, "unmatched", "missing_order_source")
SCOPED = RankingInput(Reference("ASN", "O", "007", "P", None, "S", "A"),
                      DAY, "unmatched", "missing_order_line_number")
STATUS = RankingInput(Reference("STATUS", None, "007", "P"),
                      None, "unmatched", "missing_order_source")
LINE = Candidate(Order("O", "007", "P", "S", "01", "A"), DAY)
HEADER = Candidate(Order("O", "007", "P", "S"), DAY)


def alternative(**fields):
    return replace(LINE, order=replace(LINE.order, **fields))


def test_equal_scores_are_ambiguous_in_every_input_order():
    candidates = (alternative(order_number="008"), LINE, replace(LINE,
                  order=replace(LINE.order, order_number="009"), dispatch_date=DAY - timedelta(days=1)))
    result = rank(ASN, candidates)
    assert result.outcome == "ambiguous" and result.top_tie_count == 2
    assert result.top_score == 50 and result.policy_version == "rank.v1"
    assert [(r.candidate.order.order_number, r.score, r.rank) for r in result.ranked] == [
        ("007", 50, 1), ("008", 50, 1), ("009", 46, 3),
    ]
    assert not result.established
    for pool in permutations(candidates):
        assert rank(ASN, pool) == result


@pytest.mark.parametrize("days, score", [(0, 50), (-1, 46), (1, 46), (-2, 43), (3, 43), (4, 40)])
def test_date_distance_is_not_a_hard_conflict(days, score):
    result = rank(ASN, (replace(LINE, dispatch_date=DAY + timedelta(days=days)),))
    assert result.outcome == "ranked" and result.top_score == score
    assert not result.established


@pytest.mark.parametrize("request_data, candidate, expected", [
    (ASN, LINE, {"supplier_code": 15, "plant_code": 10, "part_number": 15, "dispatch_date": 10}),
    (UNKNOWN, LINE, {"order_number": 25, "order_line_number": 10, "supplier_code": 15,
                     "plant_code": 10, "part_number": 15, "dispatch_date": 10}),
    (SCOPED, LINE, {"order_number": 25, "order_source": 15, "supplier_code": 15,
                    "plant_code": 10, "part_number": 15, "dispatch_date": 10}),
    (STATUS, HEADER, {"order_number": 40, "plant_code": 30}),
])
def test_points_and_missing_assertions(request_data, candidate, expected):
    result = rank(request_data, (candidate,))
    item, = result.ranked
    assert {e.feature: e.points for e in item.evidence if e.classification == "supporting"} == expected
    assert item.score == sum(expected.values())
    missing = [e for e in item.evidence if e.feature not in expected]
    assert missing and all(e.classification == "missing" and e.points == 0 for e in missing)
    assert all(e.reason for e in item.evidence)


def test_unknown_issuer_keeps_scopes_distinct_and_never_defaults():
    result = rank(UNKNOWN, (LINE, alternative(source="X")))
    assert result.outcome == "ambiguous" and result.top_score == 85
    assert [r.candidate.order.source for r in result.ranked] == ["O", "X"]
    assert all(r.rank == 1 for r in result.ranked)


def test_status_missing_plant_and_no_date_inference():
    request_data = replace(STATUS, reference=replace(STATUS.reference, plant_code=None))
    result = rank(request_data, (HEADER, replace(HEADER, order=Order("X", "007", "Q", "Z"))))
    assert result.outcome == "ambiguous" and result.top_score == 40
    assert all(e.feature != "dispatch_date" for r in result.ranked for e in r.evidence)


@pytest.mark.parametrize("request_data, candidate, reason", [
    (SCOPED, alternative(source="other"), "order_source_mismatch"),
    (UNKNOWN, alternative(order_number="7"), "order_number_mismatch"),
    (UNKNOWN, alternative(line_number="1"), "order_line_number_mismatch"),
    (UNKNOWN, alternative(supplier_code="wrong"), "supplier_code_mismatch"),
    (UNKNOWN, alternative(plant_code="wrong"), "plant_code_mismatch"),
    (UNKNOWN, alternative(part_number="wrong"), "part_number_mismatch"),
    (STATUS, replace(HEADER, order=Order("O", "007", "Q", "S")), "plant_code_mismatch"),
])
def test_hard_contradiction_prevents_any_score(request_data, candidate, reason):
    result = rank(request_data, (candidate,))
    assert result.outcome == "no_candidates" and result.top_score is None
    assert not result.ranked and not result.established
    exclusion, = result.excluded
    assert exclusion.reasons == (reason,)
    assert all(e.points == 0 for e in exclusion.evidence)
    assert [e.reason for e in exclusion.evidence if e.classification == "contradictory"] == [reason]


def test_genuine_negative_and_multiple_contradictions():
    result = rank(ASN, (alternative(supplier_code="unrelated", plant_code="other", part_number="B"),))
    assert result.outcome == "no_candidates"
    assert set(result.excluded[0].reasons) == {
        "supplier_code_mismatch", "plant_code_mismatch", "part_number_mismatch",
    }
    assert rank(ASN, ()).outcome == "no_candidates"


def test_rejected_candidate_does_not_change_compatible_rank():
    result = rank(ASN, (alternative(order_number="008", supplier_code="other"), LINE))
    assert len(result.excluded) == len(result.ranked) == 1
    assert result.ranked[0].rank == 1 and result.outcome == "ranked"
    assert not result.established


@pytest.mark.parametrize("outcome, reason", [
    ("matched", "exact_reference"), ("pending", "order_not_found"),
    ("conflict", "part_mismatch"), ("conflict", "order_line_not_found"),
    (None, None), ("unmatched", "missing_order_source"),
])
def test_exact_context_cannot_be_overridden(outcome, reason):
    ref = replace(UNKNOWN.reference, order_source="O")
    result = rank(RankingInput(ref, DAY, outcome, reason), (alternative(source="other"),))
    assert result.outcome == "blocked" and result.reason
    assert not result.ranked and not result.established


def test_missing_required_observations_do_not_imply_a_match():
    request_data = replace(ASN, reference=replace(ASN.reference, supplier_code=None))
    assert rank(request_data, (LINE,)).outcome == "insufficient_evidence"
    assert rank(ASN, (HEADER,)).outcome == "insufficient_evidence"
    assert rank(replace(STATUS, reference=replace(STATUS.reference, order_number=None)),
                (HEADER,)).outcome == "insufficient_evidence"
    result = rank(ASN, (replace(LINE, dispatch_date=None),))
    assert result.top_score == 40
    date_evidence, = [e for e in result.ranked[0].evidence if e.feature == "dispatch_date"]
    assert date_evidence.classification == "missing" and date_evidence.points == 0


def test_bounded_pool_and_duplicate_target_identity():
    pool = tuple(alternative(order_number=str(n)) for n in range(101))
    assert rank(ASN, pool[:100]).top_tie_count == 100
    overflow = rank(ASN, pool)
    assert overflow.outcome == "overflow" and not overflow.ranked
    assert rank(ASN, (LINE, LINE)).top_tie_count == 1
    assert rank(ASN, (LINE, alternative(part_number="B"))).outcome == "blocked"


def test_models_are_immutable():
    result = rank(ASN, (LINE,))
    assert isinstance(result.ranked, tuple) and isinstance(result.ranked[0].evidence, tuple)
    for model, field in ((ASN, "exact_reason"), (LINE, "dispatch_date"), (result, "established"),
                         (result.ranked[0], "score"), (result.ranked[0].evidence[0], "points")):
        with pytest.raises(FrozenInstanceError):
            setattr(model, field, None)


def test_scoped_status_pending_never_falls_back_to_another_issuer():
    scoped = RankingInput(replace(STATUS.reference, order_source="other"),
                          None, "pending", "order_not_found")
    result = rank(scoped, (HEADER,))
    assert result.outcome == "blocked" and result.reason == "pending_explicit_target"
    assert result.ranked == () and not result.established


def test_lower_tie_shares_rank_without_changing_unique_leader():
    earlier = DAY - timedelta(days=1)
    pool = (replace(alternative(order_number="003"), dispatch_date=earlier),
            replace(alternative(order_number="002"), dispatch_date=earlier), LINE)
    result = rank(ASN, pool)
    assert result.outcome == "ranked" and result.top_tie_count == 1
    assert [(r.score, r.rank) for r in result.ranked] == [(50, 1), (46, 2), (46, 2)]


def test_missing_source_date_and_incomplete_assertion():
    result = rank(replace(ASN, dispatch_date=None), (LINE,))
    date_item = result.ranked[0].evidence[-1]
    assert date_item.source_value is None and date_item.classification == "missing"
    assert date_item.points == 0 and result.top_score == 40
    incomplete = replace(ASN, reference=replace(ASN.reference, order_line_number="01"))
    assert rank(incomplete, (LINE,)).reason == "inconsistent_order_reference"
