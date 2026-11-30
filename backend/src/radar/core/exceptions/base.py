from typing import ClassVar

type JsonValue = (
    str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]
)


class ApplicationError(Exception):
    """A domain or application error with a public message and machine-readable code."""

    default_code: ClassVar[str] = "APPLICATION_ERROR"
    default_message: ClassVar[str] = "Application error."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict[str, JsonValue] | None = None,
    ) -> None:
        """Set the public code, message, and details. Omit secrets and internal diagnostics."""
        self.code = self.default_code if code is None else code
        self.message = self.default_message if message is None else message
        self.details = details
        super().__init__(self.message)


class NotFoundError(ApplicationError):
    default_code = "NOT_FOUND"
    default_message = "Resource not found."


class ConflictError(ApplicationError):
    default_code = "CONFLICT"
    default_message = "Operation conflicts with existing data."


class BusinessValidationError(ApplicationError):
    default_code = "BUSINESS_VALIDATION"
    default_message = "Operation failed business validation."


class InvalidStateError(ConflictError):
    default_code = "INVALID_STATE"
    default_message = "Operation is unavailable in the current state."


class VersionConflictError(ConflictError):
    default_code = "VERSION_CONFLICT"
    default_message = "Resource version conflicts with the expected version."


class ServiceUnavailableError(ApplicationError):
    default_code = "SERVICE_UNAVAILABLE"
    default_message = "Service is unavailable."
