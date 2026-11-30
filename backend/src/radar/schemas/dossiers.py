from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import JsonValue, model_validator

from .common import NonEmptyStr, ReadSchema, Schema, Version
from .recommendations import RecommendationSummary

DossierStatus = Literal["draft", "reviewed", "published"]
ClaimStatus = Literal[
    "unverified", "verified", "not_found", "conflicting", "not_applicable", "assumption"
]


class ActorReason(Schema):
    actor: NonEmptyStr
    reason: NonEmptyStr


class DossierContent(Schema):
    run_id: UUID
    passport: dict[str, JsonValue] | None
    target_cohort: dict[str, JsonValue] | None
    clinical_evidence: dict[str, JsonValue] | None
    comparability: dict[str, JsonValue] | None
    russian_alternatives: dict[str, JsonValue] | None
    patent_assessment: dict[str, JsonValue] | None
    technology: dict[str, JsonValue] | None
    world_context: dict[str, JsonValue] | None
    limitations: list[str]


class DossierCreate(Schema):
    run_id: UUID
    candidate_id: UUID
    disease_id: UUID
    cohort_id: UUID | None = None


class DossierPatch(ActorReason):
    content: DossierContent | None = None
    cohort_id: UUID | None = None
    status: DossierStatus | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        fields = self.model_fields_set - {"actor", "reason"}
        if not fields or any(
            getattr(self, f) is None for f in fields & {"content", "status"}
        ):
            raise ValueError("Provide valid editable fields")
        return self


class DossierRevision(ActorReason):
    pass


class ClaimCreate(ActorReason):
    field_path: NonEmptyStr
    value: JsonValue
    source_record_id: UUID | None = None
    excerpt: NonEmptyStr | None = None
    status: ClaimStatus = "unverified"

    @model_validator(mode="after")
    def validate_verified(self) -> Self:
        if self.status == "verified" and (
            self.value is None
            or self.value == ""
            or self.value == []
            or self.value == {}
            or not self.source_record_id
            or not self.excerpt
        ):
            raise ValueError("Verified claim requires value and evidence")
        return self


class ClaimPatch(ActorReason):
    value: JsonValue = None
    source_record_id: UUID | None = None
    excerpt: NonEmptyStr | None = None
    status: ClaimStatus | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        if not self.model_fields_set - {"actor", "reason"} or (
            "status" in self.model_fields_set and self.status is None
        ):
            raise ValueError("Provide valid editable fields")
        return self


class ClaimRead(ReadSchema):
    id: UUID
    dossier_id: UUID
    field_path: str
    value: JsonValue
    source_record_id: UUID | None = None
    excerpt: str | None = None
    status: ClaimStatus
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    extraction_meta: JsonValue = None


class DossierSummary(ReadSchema):
    id: UUID
    candidate_id: UUID
    disease_id: UUID
    cohort_id: UUID | None = None
    snapshot_id: UUID
    version: Version
    status: DossierStatus
    created_at: datetime
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None


class DossierDetail(DossierSummary):
    content: DossierContent
    claims: list[ClaimRead]
    recommendations: list[RecommendationSummary]


class PatentRead(ReadSchema):
    id: UUID
    number: str
    family: str | None = None
    territory: str
    holder: str | None = None
    status: str | None = None
    filed_on: date | None = None
    expires_on: date | None = None
    checked_at: datetime | None = None
    scope: JsonValue = None
    source_record_id: UUID | None = None
    relevance: JsonValue = None


class AlternativeRead(ReadSchema):
    id: UUID
    cohort_id: UUID
    name: str
    regimen: JsonValue = None
    registration: JsonValue = None
    guideline_status: JsonValue = None
    access: JsonValue = None
    price: Decimal | None = None
    currency: str | None = None
    package: JsonValue = None
    price_date: date | None = None
    source_record_id: UUID | None = None
