from datetime import date
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, ConfigDict, Field, JsonValue, model_validator

from .common import Count, Country, NonEmptyStr, NonNegativeDecimal, ReadSchema, Schema


class StudyIdentifierRead(ReadSchema):
    source_id: UUID
    external_id: NonEmptyStr
    source_record_id: UUID | None = None


class StudyIdentifierCreate(StudyIdentifierRead):
    source_record_id: UUID


StudyRole = Literal["investigational", "comparator", "background", "unknown"]
DateType = Literal["planned", "actual", "unknown"]


class StudyCandidate(ReadSchema):
    candidate_id: UUID
    role: StudyRole


class StudyArm(Schema):
    key: NonEmptyStr
    name: NonEmptyStr
    arm_type: str | None = None
    description: str | None = None
    source_record_id: UUID | None = None


class StudyIntervention(Schema):
    candidate_id: UUID
    product_key: NonEmptyStr | None = None
    name: NonEmptyStr
    therapy_type: Literal["replacement", "gene", "other", "unknown"]
    role: StudyRole
    comparator_type: Literal["active", "placebo", "other", "unknown"] | None = None
    arm_keys: list[NonEmptyStr]
    source_record_id: UUID | None = None
    description: str | None = None

    @model_validator(mode="after")
    def validate_unique_arm_keys(self) -> Self:
        if len(set(self.arm_keys)) != len(self.arm_keys):
            raise ValueError("Intervention arm keys must be unique")
        return self


class StudyEndpoint(Schema):
    key: NonEmptyStr
    name: NonEmptyStr
    type: Literal["primary", "secondary", "exploratory", "other"]
    time_frame: str | None = None
    unit: str | None = None
    tags: list[NonEmptyStr]
    response_criteria: str | None = None
    source_record_id: UUID
    raw_type: str | None = None


class StatusObservation(Schema):
    source_record_id: UUID
    raw_status: str | None = None
    normalized_status: str | None = None
    scope: Literal["study", "site"]
    site_name: str | None = None
    verified_at: date | None = None
    updated_at: AwareDatetime | None = None
    stop_reason: str | None = None
    result_status: Literal["published", "submitted", "not_published", "unknown"]
    results_first_published_at: AwareDatetime | None = None


class StudyDesign(Schema):
    model_config = ConfigDict(extra="allow")
    __pydantic_extra__: dict[str, JsonValue] = Field(init=False)

    study_type: str | None = None
    randomization: str | None = None
    masking: str | None = None
    enrollment_type: DateType | None = None
    completion_date_type: DateType | None = None
    date_precision: dict[str, JsonValue] | None = None
    arms: list[StudyArm] = Field(default_factory=list)
    interventions: list[StudyIntervention] = Field(default_factory=list)
    endpoints: list[StudyEndpoint] = Field(default_factory=list)
    status_observations: list[StatusObservation] = Field(default_factory=list)
    status_conflict: bool | None = None

    @model_validator(mode="after")
    def validate_unique_keys(self) -> Self:
        if len({arm.key for arm in self.arms}) != len(self.arms):
            raise ValueError("Study arm keys must be unique")
        if len({endpoint.key for endpoint in self.endpoints}) != len(self.endpoints):
            raise ValueError("Study endpoint keys must be unique")
        return self


class StudyFields(Schema):
    protocol_number: str | None = None
    sponsor: str | None = None
    phase: str | None = None
    phase_tags: list[Literal["I", "II", "III", "IV", "early_I", "NA"]] | None = None
    design: StudyDesign | None = None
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
    endpoint_type: Literal["primary", "secondary", "safety", "other", "exploratory"]
    endpoint_key: NonEmptyStr | None = None
    published_at: AwareDatetime | None = None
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
