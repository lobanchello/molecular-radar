from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import JsonValue

from .common import Count, ReadSchema
from .events import EventRead
from .sources import SourceRecordSummary


class CandidateAliasRead(ReadSchema):
    alias: str
    kind: Literal["inn", "code", "trade", "synonym", "other"]
    language: str | None = None


class CandidateSummary(ReadSchema):
    id: UUID
    name: str
    product_type: Literal[
        "small_molecule", "biologic", "cell", "gene", "other", "unknown"
    ]
    aliases: list[CandidateAliasRead]
    event_count: Count
    latest_event_date: date | None = None
    phases: list[str]


class CandidateDetail(CandidateSummary):
    targets: list[str] | None = None
    mechanism_of_action: str | None = None
    developers: list[str] | None = None
    technology: dict[str, JsonValue] | None = None
    disease_ids: list[UUID]
    study_ids: list[UUID]
    evidence: list[SourceRecordSummary]
    events: list[EventRead]
