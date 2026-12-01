"""Transport DTOs; no database, queue, or LLM dependencies."""

from calendar import monthrange
from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    model_validator,
)


class DTO(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class SearchQuery(DTO):
    source_key: str = Field(min_length=1, max_length=80)
    disease_id: UUID
    disease_terms: tuple[str, ...] = ()
    molecule_terms: tuple[str, ...] = ()
    countries: tuple[str, ...] = ()
    period_start: date
    period_end: date
    as_of: date
    expression: str = Field(min_length=1, max_length=4000)
    purpose: Literal["discovery", "enrichment", "agent"] = "discovery"
    page_size: int = Field(default=50, ge=1, le=100)
    limit: int = Field(default=500, ge=1, le=5000)

    @model_validator(mode="after")
    def valid_dates(self):
        if (
            not self.period_start
            <= self.period_end
            <= self.as_of
            <= datetime.now(UTC).date()
        ):
            raise ValueError("Invalid search interval")
        return self


class RawSourceRecord(DTO):
    source_key: str = Field(min_length=1, max_length=80)
    external_id: str = Field(min_length=1, max_length=300)
    url: str = Field(min_length=1, max_length=2048)
    title: str | None = None
    publisher: str | None = None
    published_at: AwareDatetime | None = None
    updated_at: AwareDatetime | None = None
    fetched_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))
    content: str = Field(min_length=1)
    raw_payload: JsonValue = None
    date_precision: dict[str, JsonValue] = Field(default_factory=dict)

    def import_fields(self):
        # ImportService uses the real DB ingestion timestamp (never backdate it).
        return self.model_dump(exclude={"source_key", "fetched_at"})


class SearchPage(DTO):
    records: tuple[RawSourceRecord, ...] = ()
    next_cursor: str | None = None
    total: int | None = Field(default=None, ge=0)
    warnings: tuple[str, ...] = ()
    truncated: bool = False


class AdapterCapabilities(DTO):
    search: bool = True
    fetch: bool = True
    historical_versions: bool = False
    requires_manual_import: bool = False
    purpose: Literal["discovery", "enrichment", "manual"] = "discovery"


def conservative_date(value: str | None) -> tuple[datetime | None, str]:
    """Use upper end of imprecise dates for cutoff checks; preserve raw precision.

    No fabricated exact event dates. Consumers must read the precision marker.
    """
    if not value:
        return None, "unknown"
    try:
        if len(value) == 4 and value.isdigit():
            return datetime(int(value), 12, 31, 23, 59, 59, 999999, tzinfo=UTC), "year"
        if len(value) == 7:
            y, m = map(int, value.split("-"))
            return datetime(
                y, m, monthrange(y, m)[1], 23, 59, 59, 999999, tzinfo=UTC
            ), "month"
        return datetime.combine(
            date.fromisoformat(value), datetime.max.time(), tzinfo=UTC
        ), "day"
    except (ValueError, TypeError, OverflowError):
        return None, "unknown"
