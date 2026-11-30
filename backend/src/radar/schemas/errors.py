from pydantic import BaseModel, JsonValue


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: dict[str, JsonValue] | None = None


class FieldError(BaseModel):
    field: list[str | int]
    code: str
    message: str
