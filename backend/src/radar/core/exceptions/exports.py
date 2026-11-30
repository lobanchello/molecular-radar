from .base import BusinessValidationError


class UnsupportedExportError(BusinessValidationError):
    default_code = "UNSUPPORTED_EXPORT"
    default_message = "Export format is unsupported."
