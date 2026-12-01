from datetime import datetime
from typing import Self
from uuid import UUID

from pydantic import model_validator

from radar.core.security.principal import Role

from .common import Pagination, ReadSchema, Schema


class UserRead(ReadSchema):
    id: UUID
    username: str
    role: Role
    is_active: bool
    created_at: datetime


class UserPatch(Schema):
    role: Role | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        if not self.model_fields_set or any(
            getattr(self, field) is None for field in self.model_fields_set
        ):
            raise ValueError("Provide non-null role or activity.")
        return self


class UserFilters(Pagination):
    q: str | None = None
    role: Role | None = None
    is_active: bool | None = None
