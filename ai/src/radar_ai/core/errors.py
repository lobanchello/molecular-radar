class AIError(Exception):
    def __init__(self, code: str, status: int = 422, retry_after: float | None = None):
        super().__init__(code)
        self.code, self.status, self.retry_after = code, status, retry_after
