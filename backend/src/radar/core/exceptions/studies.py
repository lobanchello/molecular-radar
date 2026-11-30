from .base import BusinessValidationError, ConflictError, NotFoundError


class StudyNotFoundError(NotFoundError):
    default_code = "STUDY_NOT_FOUND"
    default_message = "Study not found."


class StudyAlreadyExistsError(ConflictError):
    default_code = "STUDY_ALREADY_EXISTS"
    default_message = "Study already exists."


class CohortNotFoundError(NotFoundError):
    default_code = "COHORT_NOT_FOUND"
    default_message = "Cohort not found."


class CohortMismatchError(BusinessValidationError):
    default_code = "COHORT_MISMATCH"
    default_message = "The cohort does not match the requested study or indication."
