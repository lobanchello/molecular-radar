from datetime import UTC, date, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, ConfigDict, Field, JsonValue, model_validator

from .common import Count, Country, NonEmptyStr, ReadSchema, Schema
from .events import EventKind
from .validation import validation_rule

RunStatus = Literal["pending", "running", "completed", "partial", "failed"]


class RunCreate(Schema):
    disease_id: UUID
    period_start: date
    period_end: date
    as_of: date
    source_ids: list[UUID] = Field(default_factory=list)
    countries: list[Country] = Field(min_length=1)
    event_kinds: list[EventKind] = Field(min_length=1)
    snapshot_id: UUID | None = None

    @model_validator(mode="after")
    def validate_run(self) -> Self:
        if self.period_start > self.period_end:
            raise validation_rule("PERIOD_ORDER")
        if self.period_end > self.as_of:
            raise validation_rule("SNAPSHOT_DATE_ORDER")
        if self.as_of > datetime.now(UTC).date():
            raise validation_rule("SNAPSHOT_DATE_FUTURE")
        for values in (self.source_ids, self.countries, self.event_kinds):
            if len(values) != len(set(values)):
                raise ValueError("Duplicate filter values")
        return self


class RunControl(Schema):
    action: Literal["pause", "resume", "stop", "archive", "restore"]


class RunRepeat(Schema):
    replay: bool = False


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
    owner_id: UUID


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


class SearchQueryLog(Schema):
    query: NonEmptyStr
    country: Country | None = None
    status: Literal["found", "no_matches", "unavailable", "not_checked"]
    checked_at: AwareDatetime | None = None
    records_count: Count | None = None
    error: str | None = None

    @model_validator(mode="after")
    def validate_result_count(self) -> Self:
        if self.status == "found":
            if self.records_count is None or self.records_count == 0:
                raise ValueError("Found queries require a positive record count")
        elif self.status == "no_matches":
            if self.records_count != 0:
                raise ValueError("Queries with no matches require a zero record count")
        elif self.records_count is not None:
            raise ValueError(
                "Unavailable or unchecked queries have an unknown record count"
            )
        return self


class SourceRunDetails(Schema):
    model_config = ConfigDict(extra="allow")
    __pydantic_extra__: dict[str, JsonValue] = Field(init=False)

    queries: list[SearchQueryLog] = Field(default_factory=list)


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
    details: SourceRunDetails | None = None
