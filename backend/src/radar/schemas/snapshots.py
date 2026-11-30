from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import JsonValue

from .candidates import CandidateSummary
from .common import Count, ReadSchema, Schema
from .events import EventRead


class SnapshotRead(ReadSchema):
    id: UUID
    as_of: date
    created_at: datetime
    kind: Literal["observed", "reconstructed"]
    limitations: list[str] | None = None
    frozen_at: datetime | None = None
    record_count: Count
    run_ids: list[UUID]


class EventChange(Schema):
    before: EventRead
    after: EventRead


class SnapshotComparison(Schema):
    from_run_id: UUID
    to_run_id: UUID
    added_events: list[EventRead]
    removed_events: list[EventRead]
    changed_events: list[EventChange]
    added_candidates: list[CandidateSummary]
    removed_candidates: list[CandidateSummary]
    coverage_changes: list[dict[str, JsonValue]]
    limitations: list[str]
