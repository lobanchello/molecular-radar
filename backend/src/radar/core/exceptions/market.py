from .base import BusinessValidationError, NotFoundError, VersionConflictError


class ScenarioNotFoundError(NotFoundError):
    default_code = "SCENARIO_NOT_FOUND"
    default_message = "Market scenario not found."


class ScenarioVersionConflictError(VersionConflictError):
    default_code = "SCENARIO_VERSION_CONFLICT"
    default_message = "Market scenario version has changed."


class InvalidMarketInputsError(BusinessValidationError):
    default_code = "INVALID_MARKET_INPUTS"
    default_message = "Market inputs are invalid."
