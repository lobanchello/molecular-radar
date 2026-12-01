from radar.core.exceptions.tasks import PermanentError, TemporaryError


class SourceUnavailable(TemporaryError):
    pass


class SourceProtocolError(PermanentError):
    pass


class RecordNotFound(PermanentError):
    def __init__(self, message, *, confirmed_empty=False):
        super().__init__(message)
        self.confirmed_empty = confirmed_empty


class UnsupportedOperation(PermanentError):
    pass
