from .base import BusinessValidationError, ConflictError


class InvalidDuplicateResolutionError(BusinessValidationError):
    default_code = "INVALID_DUPLICATE_RESOLUTION"
    default_message = "Duplicate resolution is invalid."


class DuplicateResolutionConflictError(ConflictError):
    default_code = "DUPLICATE_RESOLUTION_CONFLICT"
    default_message = "Duplicate resolution conflicts with existing data."
