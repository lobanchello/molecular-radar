from datetime import date
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, JsonValue, model_validator

from .common import Count, Country, NonEmptyStr, NonNegativeDecimal, ReadSchema, Schema


class StudyIdentifierRead(ReadSchema):
    source_id: UUID
    external_id: NonEmptyStr
    source_record_id: UUID | None = None


class StudyIdentifierCreate(StudyIdentifierRead):
    source_record_id: UUID


class StudyCandidate(ReadSchema):
    candidate_id: UUID
    role: Literal["investigational", "comparator", "background"]


class StudyFields(Schema):
    protocol_number: str | None = None
    sponsor: str | None = None
    phase: str | None = None
    phase_tags: list[Literal["I", "II", "III", "IV", "early_I", "NA"]] | None = None
    design: dict[str, JsonValue] | None = None
    status: str | None = None
    countries: list[Country] | None = None
    start_date: date | None = None
    completion_date: date | None = None
    enrollment: Count | None = None


class StudyCreate(StudyFields):
    identifiers: list[StudyIdentifierCreate] = Field(min_length=1)
    candidates: list[StudyCandidate] = Field(min_length=1)
    disease_ids: list[UUID] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_dates(self) -> Self:
        if (
            self.start_date
            and self.completion_date
            and self.start_date > self.completion_date
        ):
            raise ValueError("Completion precedes start")
        return self


class StudyRead(StudyFields, ReadSchema):
    id: UUID
    identifiers: list[StudyIdentifierRead]
    candidates: list[StudyCandidate]
    disease_ids: list[UUID]


class CohortRead(ReadSchema):
    id: UUID
    disease_id: UUID
    study_id: UUID | None = None
    kind: Literal["study", "russian_target"]
    name: str
    age_min: NonNegativeDecimal | None = None
    age_max: NonNegativeDecimal | None = None
    disease_form: str | None = None
    prior_therapy: JsonValue = None
    biomarkers: JsonValue = None
    criteria: JsonValue = None

    @model_validator(mode="after")
    def validate_cohort(self) -> Self:
        if (self.kind == "study") != (self.study_id is not None):
            raise ValueError("Invalid study_id for cohort kind")
        if (
            self.age_min is not None
            and self.age_max is not None
            and self.age_min > self.age_max
        ):
            raise ValueError("Invalid age range")
        return self


class StudyResultRead(ReadSchema):
    id: UUID
    study_id: UUID
    cohort_id: UUID | None = None
    source_record_id: UUID
    endpoint: str
    endpoint_type: Literal["primary", "secondary", "safety", "other"]
    followup: str | None = None
    arm: str
    sample_size: Count | None = None
    value: Decimal | None = None
    unit: str | None = None
    statistics: dict[str, JsonValue] | None = None

    @model_validator(mode="after")
    def validate_unit(self) -> Self:
        if self.value is not None and not self.unit:
            raise ValueError("Unit required for numeric value")
        return self
