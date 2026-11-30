from datetime import date
from typing import Literal, Self
from uuid import UUID

from pydantic import AnyHttpUrl, Field, JsonValue, model_validator

from .common import Count, NonEmptyStr, ReadSchema, Schema
from .events import EventRead
from .sources import SourceRecordSummary


class CandidateAliasRead(ReadSchema):
    alias: str
    kind: Literal[
        "inn", "code", "trade", "synonym", "other", "local_name", "transliteration"
    ]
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


class CandidateEvidence(Schema):
    verified: bool = False
    source_record_id: UUID | None = None
    source_url: AnyHttpUrl | None = None

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        if self.verified and self.source_record_id is None and self.source_url is None:
            raise ValueError(
                "A verified candidate identifier requires an evidence source"
            )
        return self


class DrugProduct(CandidateEvidence):
    key: NonEmptyStr
    name: NonEmptyStr
    dosage_form: str | None = None
    release_type: str | None = None
    route: str | None = None
    aliases: list[NonEmptyStr] = Field(default_factory=list)


class DrugClassificationCode(CandidateEvidence):
    system: NonEmptyStr
    code: NonEmptyStr
    jurisdiction: NonEmptyStr | None = None
    product_key: NonEmptyStr | None = None


class CandidateDetail(CandidateSummary):
    targets: list[str] | None = None
    mechanism_of_action: str | None = None
    developers: list[str] | None = None
    technology: dict[str, JsonValue] | None = None
    products: list[DrugProduct] = Field(default_factory=list)
    classification_codes: list[DrugClassificationCode] = Field(default_factory=list)
    disease_ids: list[UUID]
    study_ids: list[UUID]
    evidence: list[SourceRecordSummary]
    events: list[EventRead]

    @model_validator(mode="after")
    def validate_unique_identifiers(self) -> Self:
        product_keys = {product.key for product in self.products}
        if len(product_keys) != len(self.products):
            raise ValueError("Product keys must be unique")

        codes = {
            (item.system, item.code, item.jurisdiction, item.product_key)
            for item in self.classification_codes
        }
        if len(codes) != len(self.classification_codes):
            raise ValueError("Classification codes must be unique")
        return self
