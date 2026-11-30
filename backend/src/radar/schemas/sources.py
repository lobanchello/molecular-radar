from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, JsonValue

from .common import Count, Country, NonEmptyStr, ReadSchema, Schema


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


class SourceRecordDetail(SourceRecordSummary):
    content: str
    raw_payload: JsonValue = None
