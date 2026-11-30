from .base import NotFoundError


class CandidateNotFoundError(NotFoundError):
    default_code = "CANDIDATE_NOT_FOUND"
    default_message = "Candidate not found."


class CandidateNotInRunError(CandidateNotFoundError):
    default_code = "CANDIDATE_NOT_IN_RUN"
    default_message = "Candidate not found in the run."
