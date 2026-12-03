from datetime import date, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, JsonValue, model_validator

from radar.normalization.ru_restrictions import restriction_for

from .common import Count, Country, NonEmptyStr, ReadSchema, Schema


class RuRestriction(Schema):
    code: Literal["blocked_in_ru", "provider_unavailable_from_ru"]
    label: str
    basis: str | None = None
    basis_url: str | None = None
    checked_on: date


class SourceRead(ReadSchema):
    id: UUID
    name: str
    base_url: str
    country: Country | None = None
    kind: Literal[
        "registry", "regulator", "publication", "patent", "market", "company", "other"
    ]
    access_method: Literal["api", "import", "web", "document"]
    enabled: bool
    adapter_key: str
    ru_restriction: RuRestriction | None = None

    @model_validator(mode="after")
    def derive_restriction(self) -> Self:
        # Always recomputed from the host; a stored or supplied value is not trusted.
        found = restriction_for(self.base_url)
        self.ru_restriction = RuRestriction.model_validate(found) if found else None
        return self


class ImportRecord(Schema):
    external_id: NonEmptyStr
    url: NonEmptyStr
    content: NonEmptyStr
    title: str | None = None
    publisher: str | None = None
    published_at: datetime | None = None
    updated_at: datetime | None = None
    date_precision: dict[str, JsonValue] | None = None
    raw_payload: JsonValue = None


class ImportRequest(Schema):
    source_id: UUID
    records: list[ImportRecord] = Field(min_length=1, max_length=1000)


class ImportResult(Schema):
    source_id: UUID
    inserted: Count
    duplicates: Count
    record_ids: list[UUID]


class SourceRecordSummary(ReadSchema):
    id: UUID
    source_id: UUID
    external_id: str
    url: str
    title: str | None = None
    publisher: str | None = None
    published_at: datetime | None = None
    updated_at: datetime | None = None
    fetched_at: datetime
    date_precision: dict[str, JsonValue] | None = None
    content_hash: str
    ru_restriction: RuRestriction | None = None

    @model_validator(mode="after")
    def derive_restriction(self) -> Self:
        # Always recomputed from the host; a frozen payload may predate the dictionary.
        found = restriction_for(self.url)
        self.ru_restriction = RuRestriction.model_validate(found) if found else None
        return self


class SourceRecordDetail(SourceRecordSummary):
    content: str
    raw_payload: JsonValue = None
