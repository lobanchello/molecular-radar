from .base import InvalidStateError, NotFoundError, VersionConflictError


class DossierNotFoundError(NotFoundError):
    default_code = "DOSSIER_NOT_FOUND"
    default_message = "Dossier not found."


class DossierPublishedError(InvalidStateError):
    default_code = "DOSSIER_PUBLISHED"
    default_message = "The dossier is already published."


class DossierVersionConflictError(VersionConflictError):
    default_code = "DOSSIER_VERSION_CONFLICT"
    default_message = "Dossier version has changed."


class InvalidDossierStateError(InvalidStateError):
    default_code = "INVALID_DOSSIER_STATE"
    default_message = "Operation is unavailable in the current dossier state."
