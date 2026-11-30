from .base import ConflictError, NotFoundError, VersionConflictError


class DiseaseNotFoundError(NotFoundError):
    default_code = "DISEASE_NOT_FOUND"
    default_message = "Disease not found"


class DiseaseAlreadyExistsError(ConflictError):
    default_code = "DISEASE_ALREADY_EXISTS"
    default_message = "Disease already exists."


class DiseaseVersionConflictError(VersionConflictError):
    default_code = "DISEASE_VERSION_CONFLICT"
    default_message = "Disease version has changed."
