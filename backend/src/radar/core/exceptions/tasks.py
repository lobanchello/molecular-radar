"""Classify external failures explicitly; never persist raw exception messages."""


class TemporaryError(Exception):
    """Transient, safe-to-repeat failure."""


class PermanentError(Exception):
    """Non-retryable task failure."""


class RateLimitError(TemporaryError):
    def __init__(self, retry_after: float | None = None):
        super().__init__("External rate limit")
        self.retry_after = retry_after


class LeaseLost(Exception):
    """The attempt no longer owns the run."""
