"""Typed HTTP projections of advisory Silver evidence."""

from datetime import date
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, computed_field

from ranking import Classification, Outcome

# Publish decimal strings in both OpenAPI and JSON, including nested snapshots.
Identity = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$"), BeforeValidator(str)]


class ObservedOrder(BaseModel):
    plant_code: str
    supplier_code: str | None = None
    line_number: str | None = None
    part_number: str | None = None


class ExactEvidence(BaseModel):
    order_source: str | None
    order_number: str | None
    plant_code: str | None
    order_line_number: str | None = None
    supplier_code: str | None = None
    part_number: str | None = None
    observed: ObservedOrder | None = None
    contradictions: list[str] | None = None


class Source(BaseModel):
    decision_id: Identity
    rule_version: str
    outcome: Literal["unmatched", "pending", "conflict"]
    reason: str
    evidence: ExactEvidence
    conflict_order_id: Identity | None
    issuer: str
    order_source: str | None
    order_number: str | None
    plant_code: str | None
    source_submission_id: Identity
    source_artifact_id: Identity


class AdviceSource(Source):
    kind: Literal["ASN"]
    asn_id: Identity
    asn_line_number: str
    advice_number: str
    position: int
    order_line_number: str | None
    supplier_code: str
    part_number: str
    dispatch_date: date


class StatusSource(Source):
    kind: Literal["STATUS"]
    status_event_id: Identity
    event_id: str
    reference_position: int


class CandidateEvidence(BaseModel):
    feature: str
    classification: Classification
    source_value: str | None
    candidate_value: str | None
    points: int
    reason: str


class CandidateTarget(BaseModel):
    target_order_id: Identity
    target_submission_id: Identity
    target_artifact_id: Identity
    source: str
    order_number: str
    plant_code: str
    supplier_code: str | None
    dispatch_date: date | None
    line_number: str | None
    part_number: str | None


class RankedCandidate(BaseModel):
    evaluation_id: Identity
    kind: Literal["ASN", "STATUS"]
    target_order_id: Identity
    target_line_number: str | None
    target_submission_id: Identity
    target_artifact_id: Identity
    target_snapshot: CandidateTarget
    display_position: int
    semantic_rank: int
    score: int
    evidence: list[CandidateEvidence]


class Advisory(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    advisory_only: Literal[True] = True
    established: Literal[False] = False


class EvaluationHeader(BaseModel):
    id: Identity
    decision_id: Identity
    kind: Literal["ASN", "STATUS"]
    rule_version: str
    policy_version: str
    source_submission_id: Identity
    source_artifact_id: Identity
    source_snapshot: Annotated[AdviceSource | StatusSource, Field(discriminator="kind")]
    retrieval_mode: Literal["skipped", "order", "line"]
    outcome: Outcome
    reason: str
    pool_size: int
    candidate_count: int
    top_score: int | None
    top_tie_count: int
    evaluated_at: AwareDatetime
    actor: Literal["system"]

    @computed_field
    @property
    def pool_size_is_lower_bound(self) -> bool:
        return self.outcome == "overflow"


class CandidateEvaluationSummary(EvaluationHeader, Advisory):
    state: Literal["historical"] = "historical"


class CandidateEvaluationDetail(EvaluationHeader):
    candidates: list[RankedCandidate]


class CurrentCandidateEvaluation(Advisory):
    state: Literal["current"] = "current"
    evaluation: CandidateEvaluationDetail


class HistoricalCandidateEvaluation(Advisory):
    state: Literal["historical"] = "historical"
    evaluation: CandidateEvaluationDetail


class UnavailableCandidateEvaluation(Advisory):
    state: Literal["unavailable"] = "unavailable"
    reason: Literal["not_evaluated", "stale_evaluation", "decision_not_current",
                    "decision_already_matched", "evaluation_inputs_unavailable"]
    evaluation: None = None


CurrentResponse = Annotated[
    CurrentCandidateEvaluation | UnavailableCandidateEvaluation, Field(discriminator="state")
]
