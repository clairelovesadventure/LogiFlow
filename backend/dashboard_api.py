"""Precision-safe Bronze response contracts."""

import re
from datetime import UTC, date
from typing import Annotated, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, BeforeValidator, Field, model_validator

from message_input import Change, Issue

Identity = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$"), BeforeValidator(str)]
Count = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,18})$"), BeforeValidator(str)]
Timestamp = Annotated[AwareDatetime, AfterValidator(lambda value: value.astimezone(UTC))]
Route = Literal["T1", "STATUS", "ASN"]
Outcome = Literal["pending", "created", "duplicate", "conflict", "parse_error", "validation_error", "failed"]


DATE_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"


def parse_reference_date(raw: str) -> date:
    # Check the wire format before Pydantic can interpret a Unix timestamp.
    if not isinstance(raw, str) or not re.fullmatch(DATE_PATTERN, raw):
        raise ValueError("Expected YYYY-MM-DD")
    value = date.fromisoformat(raw)
    if not date(1, 1, 28) <= value < date.max:
        raise ValueError("The complete UTC window must fit within the supported calendar")
    return value


def valid_id(value: str) -> str:
    if int(value) >= 2**63:
        raise ValueError("Submission ID exceeds signed bigint")
    return value


def valid_offset(value: str) -> str:
    if int(value) >= 2**63:
        raise ValueError("Offset exceeds signed bigint")
    return value


ReferenceDate = Annotated[
    date, BeforeValidator(parse_reference_date), Field(json_schema_extra={"pattern": DATE_PATTERN})
]
Offset = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,18})$"), AfterValidator(valid_offset)]
SubmissionId = Annotated[Identity, AfterValidator(valid_id)]


class BronzeCounts(BaseModel, extra="forbid", json_schema_serialization_defaults_required=True):
    """Mutually exclusive persisted submission outcomes, including in-progress attempts."""

    total: Count
    created: Count = "0"
    duplicate: Count = "0"
    conflict: Count = "0"
    parse_error: Count = "0"
    validation_error: Count = "0"
    pending: Count = "0"
    failed: Count = "0"

    @model_validator(mode="after")
    def reconcile(self):
        if int(self.total) != sum(int(value) for value in self.model_dump(exclude={"total"}).values()):
            raise ValueError("Submission counts do not reconcile")
        return self


class ActivityBucket(BaseModel):
    """UTC midnight boundaries for creation time, with outcomes at read time."""

    start_date: date
    end_date_exclusive: date
    counts: BronzeCounts


class Activity(BaseModel):
    days: list[ActivityBucket] = Field(min_length=7, max_length=7)
    weeks: list[ActivityBucket] = Field(min_length=4, max_length=4)


class BronzeOverview(BaseModel):
    reference_date: date
    timezone: Literal["UTC"]
    totals: BronzeCounts
    activity: Activity


class DashboardSubmission(BaseModel):
    id: Identity
    artifact_id: Identity
    ingestion_type: Route | None = Field(description="Requested ingestion route, if recorded")
    outcome: Outcome
    created_at: Timestamp
    completed_at: Timestamp | None
    source: str | None
    message_type: Route | None = Field(description="Validated logical message type, when linked")
    message_id: str | None


class SubmissionPage(BaseModel):
    total: Count
    limit: int = Field(ge=1, le=200)
    offset: Count
    items: list[DashboardSubmission]


class DashboardDetail(DashboardSubmission):
    """For CSV, artifact_id and sha256 describe derived JSON. batch_artifact_id identifies the original file."""

    sha256: str
    logical_message_id: Identity | None
    order_id: Identity | None
    status_event_id: Identity | None
    asn_id: Identity | None
    batch_id: Identity | None
    batch_position: int | None
    batch_artifact_id: Identity | None
    batch_format: Literal["json", "csv"] | None
    adapter_version: str | None
    issues: list[Issue]
    changes: list[Change]
