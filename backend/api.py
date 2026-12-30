"""Local HTTP boundary for synthetic submissions and batches."""

import re
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import FastAPI, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, field_validator
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

import dashboard_api as dashboard
import dashboard_queries
import ranking_api as candidates
import ranking_store
from asn import AssertedOrder
from batch_input import MAX_BATCH_BYTES
from batches import BatchBusy, get_batch, get_items, submit_batch
from database import database_engine
from dita_store import get_file
from persistence import Submission, submit_asn, submit_status, submit_t1
from publication import current_facts, publication_history, publish_order
from queries import get_advice, get_artifact, get_decisions, get_event, get_order, get_submission, get_trip
from reconciliation import reconcile
from status import OrderReference
from message_input import MAX_MESSAGE_BYTES, Change, Issue


class Receipt(BaseModel):
    id: int
    status: Literal["created", "duplicate", "conflict", "parse_error", "validation_error"]


class SubmissionDetail(BaseModel):
    batch_id: int | None
    batch_position: int | None
    batch_artifact_id: int | None
    id: int
    ingestion_type: Literal["T1", "STATUS", "ASN"] | None
    status: Literal["pending", "created", "duplicate", "conflict", "parse_error", "validation_error", "failed"]
    created_at: datetime
    completed_at: datetime | None
    issues: list[Issue]
    changes: list[Change]
    artifact_id: int
    sha256: str
    logical_message_id: int | None
    source: str | None
    message_type: str | None
    message_id: str | None
    order_id: int | None
    status_event_id: int | None
    asn_id: int | None


class FilePage[T](BaseModel):
    total: int
    limit: int
    offset: int
    items: list[T]


class PublicationOutcome(BaseModel):
    published: int
    unchanged: int
    superseded: int
    excluded: int


class PublishedFact(BaseModel):
    id: int
    asn_id: int
    asn_line_number: str
    asn_position: int
    order_id: int
    order_line_number: str
    part_number: str
    quantity: str
    unit: Literal["PCE", "KG"]
    decision_id: int
    rule_version: str
    policy_version: str
    source_submission_id: int
    source_artifact_id: int
    target_submission_id: int
    target_artifact_id: int
    published_at: datetime
    superseded_at: datetime | None
    actor: Literal["system"]


class PublishedTotal(BaseModel):
    order_line_number: str
    part_number: str
    unit: Literal["PCE", "KG"]
    reported_despatched: str


class PublishedOrder(BaseModel):
    order_id: int
    facts: FilePage[PublishedFact]
    totals: FilePage[PublishedTotal]
    planned: None = None
    promised: None = None
    received: None = None


class PublicationEvent(BaseModel):
    id: int
    publication_id: int
    event_type: Literal["published", "superseded"]
    occurred_at: datetime
    actor: Literal["system"]
    reason: str


class PublicationHistory(BaseModel):
    asn_id: int
    asn_line_number: str
    versions: FilePage[PublishedFact]
    events: FilePage[PublicationEvent]


class QuantityKey(BaseModel):
    order_id: int
    order_line_number: str
    part_number: str
    unit: Literal["PCE", "KG"]


class QuantityGroup(QuantityKey):
    reported_despatched: str
    asn_count: int
    line_count: int


class Contribution(QuantityKey):
    quantity: str
    asn_id: int
    asn_line_number: str
    decision_id: int
    rule_version: str
    submission_id: int
    artifact_id: int


class ReconciliationFinding(BaseModel):
    code: str
    order_id: int | None
    order_line_number: str | None
    asn_id: int | None
    asn_line_number: str | None
    decision_id: int | None
    reason: str | None
    status_event_id: int | None
    reference_position: int | None


class Reconciliation(BaseModel):
    id: int
    scope: Literal["order", "trip"]
    planned: None
    promised: None
    received: None
    outcome: Literal["insufficient_evidence"]
    asn_count: int
    line_count: int
    order_line_count: int
    covered_order_line_count: int
    groups: FilePage[QuantityGroup]
    contributions: FilePage[Contribution]
    findings: FilePage[ReconciliationFinding]


class ReconciliationPages(BaseModel):
    groups_limit: int = Query(50, ge=1, le=200)
    groups_offset: int = Query(0, ge=0, lt=2**63)
    contributions_limit: int = Query(50, ge=1, le=200)
    contributions_offset: int = Query(0, ge=0, lt=2**63)
    findings_limit: int = Query(50, ge=1, le=200)
    findings_offset: int = Query(0, ge=0, lt=2**63)


class FileRecord(BaseModel):
    id: int
    submission_id: int
    artifact_id: int


class FileEvent(FileRecord):
    event_id: str
    event_time: datetime
    event_type: str


class FileOrder(FileRecord):
    source: str
    order_number: str
    covered: bool


class FileAdvice(FileRecord):
    source: str
    advice_number: str


class FileLink(BaseModel):
    status_event_id: int | None
    reference_position: int | None
    asn_id: int | None
    asn_line_number: str | None
    decision_id: int | None
    rule_version: str | None
    outcome: str | None
    reason: str | None
    observed_order_id: int | None
    target_line_number: str | None
    submission_id: int
    artifact_id: int
    observed_submission_id: int | None
    observed_artifact_id: int | None
    finding: str | None


class DigitalTransportFile(BaseModel):
    id: int
    source: str
    trip_reference: str
    complete: bool
    covered_orders: int
    events: FilePage[FileEvent]
    orders: FilePage[FileOrder]
    asns: FilePage[FileAdvice]
    evidence: FilePage[FileLink]
    unresolved: FilePage[FileLink]


class EventSummary(BaseModel):
    id: int
    event_id: str
    event_type: str
    event_time: datetime
    received_at: datetime
    message_id: str
    message_type: str
    logical_message_id: int
    submission_id: int
    artifact_id: int

    @field_validator("event_time")
    @classmethod
    def utc_time(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


class EventDetail(EventSummary):
    source: str
    created_at: datetime
    trip_id: int
    trip_reference: str
    shipment_number: str | None
    supplier_duns: str | None
    plant_code: str | None
    order_references: list[OrderReference]


class TripDetail(BaseModel):
    id: int
    source: str
    trip_reference: str
    created_at: datetime
    limit: int
    offset: int
    total: int
    events: list[EventSummary]


class Line(BaseModel):
    line_number: str
    part_number: str


class OrderDetail(BaseModel):
    id: int
    created_at: datetime
    source: str
    order_number: str
    supplier_code: str
    plant_code: str
    dispatch_date: date
    lines: list[Line]
    submission_id: int
    artifact_id: int
    logical_message_id: int
    message_id: str
    message_type: str


class AdviceLineDetail(Line):
    quantity: str
    unit: Literal["PCE", "KG"]
    order_reference: AssertedOrder | None


class AdviceDetail(BaseModel):
    id: int
    created_at: datetime
    source: str
    advice_number: str
    supplier_code: str
    plant_code: str
    dispatch_date: date
    shipment_number: str | None
    delivery_number: str | None
    delivery_note_number: str | None
    supplier_duns: str | None
    lines: list[AdviceLineDetail]
    submission_id: int
    artifact_id: int
    logical_message_id: int
    message_id: str
    message_type: str


class MatchingDecision(BaseModel):
    id: int
    kind: Literal["STATUS", "ASN"]
    status_event_id: int | None
    reference_position: int | None
    asn_id: int | None
    asn_line_number: str | None
    observed_order_id: int | None
    observed_submission_id: int | None
    observed_artifact_id: int | None
    target_order_id: int | None
    target_line_number: str | None
    outcome: Literal["matched", "pending", "conflict", "unmatched"]
    reason: str
    evidence: dict
    rule_version: str
    decided_at: datetime
    actor: str
    submission_id: int
    artifact_id: int
    target_submission_id: int | None
    target_artifact_id: int | None


class BatchDetail(BaseModel):
    format: Literal["json", "csv"]
    adapter_version: str
    id: int
    artifact_id: int
    sha256: str
    created_at: datetime
    completed_at: datetime | None
    status: Literal["received", "processing", "completed", "partial", "failed"]
    item_count: int | None
    counts: dict[str, int]
    issues: list[Issue]


class BatchItem(BaseModel):
    position: int
    submission_id: int | None
    status: str
    issues: list[Issue]


class Error(BaseModel):
    code: str


class RequestError(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code


def resource_id(value: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,18}", value) or int(value) >= 2**63:
        raise RequestError(404, "not_found")
    return int(value)


def found[T](value: T | None) -> T:
    if value is None:
        raise RequestError(404, "not_found")
    return value


async def raw_message(
    request: Request, limit: int = MAX_MESSAGE_BYTES, *, media_type: str = "application/json",
) -> bytes:
    media = request.headers.getlist("content-type")
    if len(media) != 1 or media[0].partition(";")[0].strip().lower() != media_type:
        raise RequestError(415, "unsupported_media_type")
    if any(v.strip().lower() != "identity" for v in request.headers.getlist("content-encoding")):
        raise RequestError(415, "unsupported_content_encoding")
    if limit == MAX_BATCH_BYTES:
        for param in media[0].split(";")[1:]:
            name, _, value = param.partition("=")
            if name.strip().lower() == "charset" and value.strip().strip('"').lower() != "utf-8":
                raise RequestError(415, "unsupported_charset")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise RequestError(413, "batch_too_large" if limit == MAX_BATCH_BYTES else "message_too_large")
        body.extend(chunk)
    return bytes(body)


def create_app(engine: Engine | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = engine if engine is not None else database_engine()
        app.state.db = db
        try:
            yield
        finally:
            if engine is None:
                await run_in_threadpool(db.dispose)

    app = FastAPI(title="LogiFlow", lifespan=lifespan)

    @app.exception_handler(RequestError)
    async def request_error(request: Request, exc: RequestError):
        return JSONResponse(Error(code=exc.code).model_dump(), status_code=exc.status)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        return JSONResponse(Error(code="database_unavailable").model_dump(), status_code=503)

    errors = {503: {"model": Error}}
    reads = errors | {404: {"model": Error}}

    submission_responses = errors | {
        201: {"headers": {"Location": {"schema": {"type": "string"}}}},
        413: {"model": Error},
        415: {"model": Error},
    }
    raw_body = {"requestBody": {
        "description": "Raw JSON, up to 256 KiB",
        "content": {"application/json": {"schema": {}}},
    }}

    async def accept(
        request: Request, response: Response, service: Callable[[Engine, bytes], Submission],
    ) -> Receipt:
        raw = await raw_message(request)
        result = await run_in_threadpool(service, app.state.db, raw)
        response.headers["Location"] = f"/api/v1/submissions/{result.id}"
        return Receipt(id=result.id, status=result.status)

    @app.post("/api/v1/submissions/t1", status_code=201,
              responses=submission_responses, openapi_extra=raw_body)
    async def submit(request: Request, response: Response) -> Receipt:
        return await accept(request, response, submit_t1)

    @app.post("/api/v1/submissions/status", status_code=201,
              responses=submission_responses, openapi_extra=raw_body)
    async def status_submit(request: Request, response: Response) -> Receipt:
        return await accept(request, response, submit_status)

    @app.post("/api/v1/submissions/asn", status_code=201,
              responses=submission_responses, openapi_extra=raw_body)
    async def asn_submit(request: Request, response: Response) -> Receipt:
        return await accept(request, response, submit_asn)

    @app.get("/api/v1/despatch-advices/{id}", responses=reads)
    def advice(id: str) -> AdviceDetail:
        return AdviceDetail.model_validate(found(get_advice(app.state.db, resource_id(id))))

    @app.get("/api/v1/transport-status-events/{id}", responses=reads)
    def event(id: str) -> EventDetail:
        return EventDetail.model_validate(found(get_event(app.state.db, resource_id(id))))

    @app.get("/api/v1/transport-trips/{id}", responses=reads)
    def trip(
        id: str, limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0, le=2**63 - 1),
    ) -> TripDetail:
        return TripDetail.model_validate(found(get_trip(app.state.db, resource_id(id), limit, offset)))

    @app.post("/api/v1/transport-orders/{id}/publication", responses=reads)
    def publish(id: str) -> PublicationOutcome:
        return PublicationOutcome.model_validate(found(publish_order(app.state.db, resource_id(id))))

    @app.get("/api/v1/transport-orders/{id}/published-facts", responses=reads)
    def published(
        id: str, facts_limit: int = Query(50, ge=1, le=200),
        facts_offset: int = Query(0, ge=0, lt=2**63),
        totals_limit: int = Query(50, ge=1, le=200),
        totals_offset: int = Query(0, ge=0, lt=2**63),
    ) -> PublishedOrder:
        row = current_facts(app.state.db, resource_id(id), facts_limit=facts_limit,
                            facts_offset=facts_offset, totals_limit=totals_limit, totals_offset=totals_offset)
        return PublishedOrder.model_validate(found(row))

    @app.get("/api/v1/published-facts/{id}/history", responses=reads)
    def history(
        id: str, versions_limit: int = Query(50, ge=1, le=200),
        versions_offset: int = Query(0, ge=0, lt=2**63),
        events_limit: int = Query(50, ge=1, le=200),
        events_offset: int = Query(0, ge=0, lt=2**63),
    ) -> PublicationHistory:
        row = publication_history(app.state.db, resource_id(id), versions_limit=versions_limit,
                                  versions_offset=versions_offset, events_limit=events_limit,
                                  events_offset=events_offset)
        return PublicationHistory.model_validate(found(row))

    @app.get("/api/v1/transport-orders/{id}/reconciliation", responses=reads)
    def order_reconciliation(id: str, pages: ReconciliationPages = Query()) -> Reconciliation:
        row = reconcile(app.state.db, "order", resource_id(id), **pages.model_dump())
        return Reconciliation.model_validate(found(row))

    @app.get("/api/v1/transport-trips/{id}/reconciliation", responses=reads)
    def trip_reconciliation(id: str, pages: ReconciliationPages = Query()) -> Reconciliation:
        row = reconcile(app.state.db, "trip", resource_id(id), **pages.model_dump())
        return Reconciliation.model_validate(found(row))

    @app.get("/api/v1/transport-trips/{id}/digital-transport-file", responses=reads)
    def digital_transport_file(
        id: str,
        events_limit: int = Query(50, ge=1, le=200),
        events_offset: int = Query(0, ge=0, lt=2**63),
        orders_limit: int = Query(50, ge=1, le=200),
        orders_offset: int = Query(0, ge=0, lt=2**63),
        asns_limit: int = Query(50, ge=1, le=200),
        asns_offset: int = Query(0, ge=0, lt=2**63),
        evidence_limit: int = Query(50, ge=1, le=200),
        evidence_offset: int = Query(0, ge=0, lt=2**63),
        unresolved_limit: int = Query(50, ge=1, le=200),
        unresolved_offset: int = Query(0, ge=0, lt=2**63),
    ) -> DigitalTransportFile:
        row = get_file(
            app.state.db, resource_id(id),
            events_limit=events_limit, events_offset=events_offset,
            orders_limit=orders_limit, orders_offset=orders_offset,
            asns_limit=asns_limit, asns_offset=asns_offset,
            evidence_limit=evidence_limit, evidence_offset=evidence_offset,
            unresolved_limit=unresolved_limit, unresolved_offset=unresolved_offset,
        )
        return DigitalTransportFile.model_validate(found(row))

    candidate_path = "/api/v1/matching-decisions/{id}/candidate-evaluations"

    @app.exception_handler(ranking_store.UnknownDecision)
    async def unknown_decision(request: Request, exc: ranking_store.UnknownDecision):
        return await request_error(request, RequestError(404, "not_found"))

    @app.post(candidate_path, responses=reads | {409: {"model": Error}})
    def refresh_candidates(id: str) -> candidates.CurrentCandidateEvaluation:
        try:
            row = ranking_store.refresh(app.state.db, resource_id(id))
        except ranking_store.Unavailable as exc:
            raise RequestError(409, exc.reason) from None
        return candidates.CurrentCandidateEvaluation(evaluation=row)

    @app.get(candidate_path + "/current", responses=reads, response_model=candidates.CurrentResponse)
    def current_candidates(id: str) -> candidates.CurrentResponse:
        try:
            row = ranking_store.lookup_current(app.state.db, resource_id(id))
        except ranking_store.Unavailable as exc:
            return candidates.UnavailableCandidateEvaluation(reason=exc.reason)
        return candidates.CurrentCandidateEvaluation(evaluation=row)

    @app.get(candidate_path, responses=reads)
    def candidate_history(
        id: str, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, lt=2**63),
    ) -> list[candidates.CandidateEvaluationSummary]:
        rows = ranking_store.history(app.state.db, resource_id(id), limit, offset)
        return [candidates.CandidateEvaluationSummary.model_validate(row) for row in rows]

    @app.get("/api/v1/candidate-evaluations/{id}", responses=reads)
    def historical_candidates(id: str) -> candidates.HistoricalCandidateEvaluation:
        row = found(ranking_store.historical(app.state.db, resource_id(id)))
        return candidates.HistoricalCandidateEvaluation(evaluation=row)

    @app.get("/api/v1/matching-decisions", responses=errors | {400: {"model": Error}})
    def decisions(
        limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, lt=2**63),
        status_event_id: int | None = Query(None, ge=1, lt=2**63),
        asn_id: int | None = Query(None, ge=1, lt=2**63),
    ) -> list[MatchingDecision]:
        if status_event_id is not None and asn_id is not None:
            raise RequestError(400, "incompatible_filters")
        rows = get_decisions(app.state.db, limit, offset, status_event_id=status_event_id, asn_id=asn_id)
        return [MatchingDecision.model_validate(row) for row in found(rows)]

    @app.get("/api/v1/matching-decisions/{id}/history", responses=reads)
    def history(
        id: str, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, lt=2**63),
    ) -> list[MatchingDecision]:
        rows = found(get_decisions(app.state.db, limit, offset, history_of=resource_id(id)))
        return [MatchingDecision.model_validate(row) for row in rows]

    @app.get("/api/v1/dashboard/evidence", responses=errors)
    def dashboard_evidence() -> dashboard.EvidenceOverview:
        """Current Silver and Gold counts and overlapping exceptions in one read-only snapshot."""
        return dashboard.EvidenceOverview.model_validate(dashboard_queries.evidence(app.state.db))

    @app.get("/api/v1/dashboard/bronze", responses=errors)
    def bronze_overview(
        reference_date: dashboard.ReferenceDate | None = Query(
            None, description="Inclusive last UTC day in YYYY-MM-DD format, 0001-01-28 through "
                              "9999-12-30. Defaults to today in UTC.",
        ),
    ) -> dashboard.BronzeOverview:
        """All persisted attempts and rolling creation windows using current outcomes."""
        reference = reference_date or datetime.now(UTC).date()
        return dashboard.BronzeOverview.model_validate(dashboard_queries.bronze(app.state.db, reference))

    @app.get("/api/v1/dashboard/submissions", responses=errors)
    def dashboard_submissions(
        submission_id: dashboard.SubmissionId | None = None,
        source: str | None = Query(None, min_length=1, max_length=128, pattern=r"^[^\x00]+$",
                                   description="Literal case-insensitive substring of validated source"),
        ingestion_type: Literal["T1", "STATUS", "ASN", "unknown"] | None = None,
        outcome: dashboard.Outcome | None = None,
        limit: int = Query(50, ge=1, le=200),
        offset: Annotated[
            dashboard.Offset,
            Query(description="Decimal string from 0 through 9223372036854775807, without leading zeros."),
        ] = "0",
    ) -> dashboard.SubmissionPage:
        """Filter attempts before pagination, newest creation time and highest ID first."""
        key = int(submission_id) if submission_id is not None else None
        page = dashboard_queries.submissions(app.state.db, limit=limit, offset=int(offset),
                                             submission_id=key, source=source,
                                             ingestion_type=ingestion_type, outcome=outcome)
        return dashboard.SubmissionPage.model_validate(page)

    @app.get("/api/v1/dashboard/submissions/{id}", responses=reads)
    def dashboard_submission(id: str) -> dashboard.DashboardDetail:
        """Inspect stored attempt evidence and batch lineage without reading artifact bytes."""
        evidence = dashboard_queries.detail(app.state.db, resource_id(id))
        return dashboard.DashboardDetail.model_validate(found(evidence))

    @app.get("/api/v1/submissions/{id}", responses=reads)
    def submission(id: str) -> SubmissionDetail:
        return SubmissionDetail.model_validate(found(get_submission(app.state.db, resource_id(id))))

    @app.get("/api/v1/transport-orders/{id}", responses=reads)
    def order(id: str) -> OrderDetail:
        return OrderDetail.model_validate(found(get_order(app.state.db, resource_id(id))))

    @app.get("/api/v1/artifacts/{id}", response_class=Response, responses=reads | {
        200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}
    })
    def artifact(id: str) -> Response:
        raw = found(get_artifact(app.state.db, resource_id(id)))
        return Response(raw, media_type="application/octet-stream")

    @app.post(
        "/api/v1/batches/t1", status_code=201,
        responses=errors | {409: {"model": Error}, 413: {"model": Error}, 415: {"model": Error}},
        openapi_extra={"requestBody": {"content": {"application/json": {
            "schema": {"type": "array", "items": {}, "maxItems": 1000}
        }}}},
    )
    async def batch_submit(request: Request, response: Response) -> BatchDetail:
        return await accept_batch(request, response, csv=False)

    @app.post(
        "/api/v1/batches/t1/csv", status_code=201,
        responses=errors | {409: {"model": Error}, 413: {"model": Error}, 415: {"model": Error}},
        openapi_extra={"requestBody": {"content": {"text/csv": {"schema": {"type": "string"}}}}},
    )
    async def csv_submit(request: Request, response: Response) -> BatchDetail:
        return await accept_batch(request, response, csv=True)

    async def accept_batch(request: Request, response: Response, *, csv: bool) -> BatchDetail:
        media_type = "text/csv" if csv else "application/json"
        raw = await raw_message(request, MAX_BATCH_BYTES, media_type=media_type)
        try:
            result = await run_in_threadpool(submit_batch, app.state.db, raw, csv=csv)
        except BatchBusy:
            raise RequestError(409, "batch_busy") from None
        response.headers["Location"] = f"/api/v1/batches/{result['id']}"
        return BatchDetail.model_validate(result)

    @app.get("/api/v1/batches/{id}", responses=reads)
    def batch_detail(id: str) -> BatchDetail:
        return BatchDetail.model_validate(found(get_batch(app.state.db, resource_id(id))))

    @app.get("/api/v1/batches/{id}/items", responses=reads)
    def batch_items(
        id: str, limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0, le=2**63 - 1),
    ) -> list[BatchItem]:
        rows = found(get_items(app.state.db, resource_id(id), limit, offset))
        return [BatchItem.model_validate(row) for row in rows]

    return app
