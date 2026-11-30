from .base import BusinessValidationError, NotFoundError


class RecommendationNotFoundError(NotFoundError):
    default_code = "RECOMMENDATION_NOT_FOUND"
    default_message = "Recommendation not found."


class ScenarioDossierMismatchError(BusinessValidationError):
    default_code = "SCENARIO_DOSSIER_MISMATCH"
    default_message = "The scenario does not belong to the dossier."
