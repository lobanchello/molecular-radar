from .base import InvalidStateError, NotFoundError


class RunNotFoundError(NotFoundError):
    default_code = "RUN_NOT_FOUND"
    default_message = "Run not found."


class RunNotCompletedError(InvalidStateError):
    default_code = "RUN_NOT_COMPLETED"
    default_message = "Run is not complete."


class InvalidRunStateError(InvalidStateError):
    default_code = "INVALID_RUN_STATE"
    default_message = "Operation is unavailable in the current run state."
