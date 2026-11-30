from .base import InvalidStateError, NotFoundError, ServiceUnavailableError


class SourceNotFoundError(NotFoundError):
    default_code = "SOURCE_NOT_FOUND"
    default_message = "Source not found."


class SourceDisabledError(InvalidStateError):
    default_code = "SOURCE_DISABLED"
    default_message = "Source is disabled."


class SourceUnavailableError(ServiceUnavailableError):
    default_code = "SOURCE_UNAVAILABLE"
    default_message = "Source is unavailable."


class SourceRecordNotFoundError(NotFoundError):
    default_code = "SOURCE_RECORD_NOT_FOUND"
    default_message = "Source record not found."
