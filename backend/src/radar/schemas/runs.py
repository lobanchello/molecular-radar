from datetime import UTC, date, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, JsonValue, model_validator

from .common import Count, Country, ReadSchema, Schema
from .events import EventKind

RunStatus = Literal["pending", "running", "completed", "partial", "failed"]


class RunCreate(Schema):
    disease_id: UUID
    period_start: date
    period_end: date
    as_of: date
    source_ids: list[UUID] = Field(min_length=1)
    countries: list[Country] = Field(min_length=1)
    event_kinds: list[EventKind] = Field(min_length=1)
    snapshot_id: UUID | None = None

    @model_validator(mode="after")
    def validate_run(self) -> Self:
        if (
            not self.period_start
            <= self.period_end
            <= self.as_of
            <= datetime.now(UTC).date()
        ):
            raise ValueError("Invalid period or snapshot date")
        for values in (self.source_ids, self.countries, self.event_kinds):
            if len(values) != len(set(values)):
                raise ValueError("Duplicate filter values")
        return self


class RunAccepted(Schema):
    id: UUID
    status: Literal["pending"] = "pending"


class RunSummary(ReadSchema):
    id: UUID
    disease_id: UUID
    snapshot_id: UUID | None = None
    period_start: date
    period_end: date
    as_of: date
    status: RunStatus
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class RunError(Schema):
    source_id: UUID | None = None
    code: str
    message: str


class RunDetail(RunSummary):
    parameters: dict[str, JsonValue]
    versions: dict[str, JsonValue]
    errors: list[RunError]
    statistics: dict[str, JsonValue]
    stage: str | None = None


class SourceRunRead(ReadSchema):
    id: UUID
    run_id: UUID
    source_id: UUID
    status: Literal[
        "pending", "running", "completed", "partial", "failed", "unavailable"
    ]
    method: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
    records_count: Count
    error: str | None = None
    details: dict[str, JsonValue] | None = None
