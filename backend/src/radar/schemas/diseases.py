from datetime import datetime
from typing import Self
from uuid import UUID

from pydantic import ConfigDict, Field, model_validator

from .common import NonEmptyStr, Schema, Version


class DiseaseAlias(Schema):
    name: NonEmptyStr
    language: str = Field(pattern=r"^[a-z]{2,3}$")


class DiseaseCreate(Schema):
    name: NonEmptyStr
    name_en: NonEmptyStr
    subtype: NonEmptyStr | None = None
    aliases: list[DiseaseAlias] = Field(default_factory=list)
    search_queries: dict[NonEmptyStr, list[NonEmptyStr]] = Field(default_factory=dict)
    checked_at: datetime | None = None


class DiseaseUpdate(Schema):
    expected_version: Version
    name: NonEmptyStr | None = None
    name_en: NonEmptyStr | None = None
    subtype: NonEmptyStr | None = None
    aliases: list[DiseaseAlias] | None = None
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
