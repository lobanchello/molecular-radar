from pydantic import BaseModel, ConfigDict, JsonValue


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: dict[str, JsonValue] | None = None


class FieldError(BaseModel):
    field: list[str | int]
    code: str
    message: str | None = None
    parameters: dict[str, int | float] | None = None


class ValidationDetails(BaseModel):
    model_config = ConfigDict(extra="allow")

    fields: list[FieldError] | None = None


class ValidationErrorResponse(BaseModel):
    code: str
    message: str
    details: ValidationDetails | None = None
