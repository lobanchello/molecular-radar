from decimal import Decimal
from typing import Annotated, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

NonEmptyStr = Annotated[str, Field(min_length=1)]
Count = Annotated[int, Field(ge=0)]
Version = Annotated[int, Field(ge=1)]
NonNegativeDecimal = Annotated[Decimal, Field(ge=0)]
PositiveDecimal = Annotated[Decimal, Field(gt=0)]
Share = Annotated[Decimal, Field(ge=0, le=1)]
Country = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]
T = TypeVar("T")


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ReadSchema(Schema):
    model_config = ConfigDict(from_attributes=True)


class Pagination(Schema):
    limit: int = Field(default=20, ge=1, le=100)
    offset: Count = 0


class Page(Pagination, Generic[T]):
    items: list[T]
    total: Count


class Health(Schema):
    status: str
    database: str
