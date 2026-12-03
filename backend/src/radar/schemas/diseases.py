from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AnyHttpUrl, ConfigDict, Field, model_validator

from .common import NonEmptyStr, Schema, Version
from .sources import SourceRead
from .validation import validation_rule


class DiseaseTerm(Schema):
    name: NonEmptyStr
    verified: bool = False
    requires_review: bool = True
    source_record_id: UUID | None = None
    source_url: AnyHttpUrl | None = None

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        if self.verified and self.source_record_id is None and self.source_url is None:
            raise validation_rule("DISEASE_TERM_BASIS")
        return self


class DiseaseAlias(DiseaseTerm):
    language: str = Field(pattern=r"^[a-z]{2,3}$")
    kind: Literal["synonym", "abbreviation", "transliteration"] = "synonym"


class DiseaseRelatedTerm(DiseaseTerm):
    kind: Literal["gene", "enzyme", "organ", "molecule", "other"]
    relation: NonEmptyStr
    language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}$")


class DiseaseCreate(Schema):
    name: NonEmptyStr
    name_en: NonEmptyStr
    subtype: NonEmptyStr | None = None
    aliases: list[DiseaseAlias] = Field(default_factory=list)
    related_terms: list[DiseaseRelatedTerm] = Field(default_factory=list)
    search_queries: dict[NonEmptyStr, list[NonEmptyStr]] = Field(default_factory=dict)
    checked_at: datetime | None = None


class DiseaseUpdate(Schema):
    expected_version: Version
    name: NonEmptyStr | None = None
    name_en: NonEmptyStr | None = None
    subtype: NonEmptyStr | None = None
    aliases: list[DiseaseAlias] | None = None
    related_terms: list[DiseaseRelatedTerm] = Field(default_factory=list)
    search_queries: dict[NonEmptyStr, list[NonEmptyStr]] | None = None
    checked_at: datetime | None = None

    @model_validator(mode="after")
    def validate_update(self) -> Self:
        fields = self.model_fields_set - {"expected_version"}
        if not fields:
            raise ValueError("At least one editable field is required")
        for field in fields & {"name", "name_en", "aliases", "search_queries"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class DiseaseRead(DiseaseCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    version: Version
    visibility: Literal["shared", "private"] = "shared"


class DiseasePublish(Schema):
    expected_version: Version


class DiseasePrepare(Schema):
    query: Annotated[str, Field(min_length=2, max_length=500)]
    language: Literal["ru", "en"] = "ru"
    clarification: Annotated[str, Field(min_length=1, max_length=500)] | None = None


class DiseasePreparation(Schema):
    status: Literal["existing", "needs_clarification", "draft", "unavailable"]
    matches: list[DiseaseRead] = Field(default_factory=list)
    alternatives: list[str] = Field(default_factory=list)
    ambiguities: list[str] = Field(default_factory=list)
    profile: DiseaseCreate | None = None
    terminology_source: AnyHttpUrl | None = None
    sources: list[SourceRead] = Field(default_factory=list)
