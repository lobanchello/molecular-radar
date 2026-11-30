from datetime import date
from typing import Literal
from uuid import UUID

from .common import Country, ReadSchema
from .sources import SourceRecordSummary

EventKind = Literal[
    "protocol_published",
    "recruitment_started",
    "first_human_data",
    "target_study_started",
    "interim_results",
    "final_results",
    "suspended",
    "terminated",
    "application_submitted",
    "application_accepted",
    "approved",
    "indication_added",
    "rejected",
    "withdrawn",
    "administrative_update",
]
DatePrecision = Literal["day", "month", "year", "unknown"]
Signal = Literal["positive", "negative", "neutral", "unknown"]


class EventRead(ReadSchema):
    id: UUID
    candidate_id: UUID
    study_id: UUID | None = None
    disease_id: UUID | None = None
    kind: EventKind
    country: Country | None = None
    event_date: date | None = None
    date_precision: DatePrecision
    publication_date: date | None = None
    summary: str | None = None
    signal: Signal
    evidence: list[SourceRecordSummary]
    boundary_uncertain: bool
