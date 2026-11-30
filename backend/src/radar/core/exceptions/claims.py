from .base import BusinessValidationError, NotFoundError


class ClaimNotFoundError(NotFoundError):
    default_code = "CLAIM_NOT_FOUND"
    default_message = "Claim not found."


class ClaimVerificationError(BusinessValidationError):
    default_code = "CLAIM_VERIFICATION"
    default_message = "Claim does not meet the verification requirements."


class EvidenceNotInSnapshotError(BusinessValidationError):
    default_code = "EVIDENCE_NOT_IN_SNAPSHOT"
    default_message = "Evidence is not part of the snapshot."
