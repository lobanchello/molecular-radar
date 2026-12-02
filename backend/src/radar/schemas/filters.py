from datetime import date
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from .common import Country, NonEmptyStr, NonNegativeDecimal, Pagination
from .dossiers import ClaimStatus, DossierStatus
from .events import DatePrecision, EventKind, Signal
from .market import ScenarioKind
from .recommendations import Action
from .runs import RunStatus

SourceKind = Literal[
    "registry", "regulator", "publication", "patent", "market", "company", "other"
]
ProductType = Literal["small_molecule", "biologic", "cell", "gene", "other", "unknown"]
Phase = Literal["I", "II", "III", "IV", "early_I", "NA"]
PatentStatus = Literal["found", "needs_review", "restriction_found"]
EndpointType = Literal["primary", "secondary", "safety", "other", "exploratory"]


class DiseaseFilters(Pagination):
    q: NonEmptyStr | None = None


class SourceFilters(Pagination):
    country: Country | None = None
    kind: SourceKind | None = None
    enabled: bool | None = None


class SourceRecordFilters(Pagination):
    run_id: UUID | None = None
    snapshot_id: UUID | None = None
    event_id: UUID | None = None
    source_id: UUID | None = None


class RunFilters(Pagination):
    archived: bool = False
    disease_id: UUID | None = None
    status: RunStatus | None = None
    snapshot_id: UUID | None = None


class SnapshotFilters(Pagination):
    as_of: date | None = None
    kind: Literal["observed", "reconstructed"] | None = None
    disease_id: UUID | None = None


class CandidateFilters(Pagination):
    run_id: UUID
    q: NonEmptyStr | None = None
    product_type: ProductType | None = None
    phase: list[Phase] = Field(default_factory=list)
    study_status: NonEmptyStr | None = None
    has_results: bool | None = None
    age_min: NonNegativeDecimal | None = None
    age_max: NonNegativeDecimal | None = None
    verification_status: ClaimStatus | None = None
    action: Action | None = None
    patent_status: PatentStatus | None = None

    @model_validator(mode="after")
    def validate_ages(self) -> Self:
        if (
            self.age_min is not None
            and self.age_max is not None
            and self.age_min > self.age_max
        ):
            raise ValueError("Invalid age interval")
        return self


class EventFilters(Pagination):
    run_id: UUID
    candidate_id: UUID | None = None
    study_id: UUID | None = None
    disease_id: UUID | None = None
    kind: EventKind | None = None
    country: Country | None = None
    signal: Signal | None = None
    source_id: UUID | None = None
    phase: list[Phase] = Field(default_factory=list)
    study_status: NonEmptyStr | None = None
    date_from: date | None = None
    date_to: date | None = None
    date_precision: DatePrecision | None = None

    @model_validator(mode="after")
    def validate_dates(self) -> Self:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("Invalid date interval")
        return self


class StudyFilters(Pagination):
    run_id: UUID
    candidate_id: UUID | None = None
    disease_id: UUID | None = None
    phase: NonEmptyStr | None = None
    status: NonEmptyStr | None = None


class CohortFilters(Pagination):
    run_id: UUID
    study_id: UUID | None = None
    disease_id: UUID | None = None
    kind: Literal["study", "russian_target"] | None = None


class StudyResultFilters(Pagination):
    run_id: UUID
    study_id: UUID | None = None
    cohort_id: UUID | None = None
    endpoint_type: EndpointType | None = None


class DossierFilters(Pagination):
    run_id: UUID | None = None
    candidate_id: UUID | None = None
    disease_id: UUID | None = None
    snapshot_id: UUID | None = None
    status: DossierStatus | None = None


class ClaimFilters(Pagination):
    status: ClaimStatus | None = None


class PatentFilters(Pagination):
    candidate_id: UUID
    run_id: UUID


class AlternativeFilters(Pagination):
    dossier_id: UUID


class ScenarioFilters(Pagination):
    dossier_id: UUID
    kind: ScenarioKind | None = None


class RecommendationFilters(Pagination):
    dossier_id: UUID
    action: Action | None = None


class ReviewFilters(Pagination):
    dossier_id: UUID | None = None
    entity_type: NonEmptyStr | None = None
    entity_id: UUID | None = None


class DuplicateFilters(Pagination):
    run_id: UUID
