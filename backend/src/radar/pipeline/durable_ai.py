"""Conservative, fenced per-run ledger. PostgreSQL is the authoritative ledger."""

from radar.clients.ai import AIClient
from radar.core.exceptions.tasks import PermanentError, RateLimitError

KEY = "pipeline_ai_ledger"
ZERO = {"requests": 0, "input_tokens": 0, "output_tokens": 0, "tool_calls": 0}


class BudgetExhausted(PermanentError):
    pass


def reserve_usage(used, reserve, *, max_tokens=40000, max_requests=40, max_tools=8):
    after = {k: int(used.get(k, 0)) + int(reserve.get(k, 0)) for k in ZERO}
    if (
        after["requests"] > max_requests
        or after["input_tokens"] + after["output_tokens"] > max_tokens
        or after["tool_calls"] > max_tools
    ):
        raise BudgetExhausted("Run AI budget exhausted")
    return after


class DurableAIClient(AIClient):
    def __init__(self, attempt, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.attempt = attempt

    async def request(self, path, payload):
        from radar.core.config import settings
        from radar.db.models import Run

        # No network calls under the PostgreSQL row lock. Reserve first, settle only on known response.
        async with self.attempt.transaction() as session:
            row = await session.get(Run, self.attempt.run.id)
            prior = {**ZERO, **row.statistics.get(KEY, {})}
            reserve = {
                **ZERO,
                "requests": 2,
                "input_tokens": 8000,
                "tool_calls": max(0, settings.pipeline_ai_max_tools - prior["tool_calls"])
                if path == "agent/step"
                else 0,
            }
            reserved = reserve_usage(
                prior, reserve,
                max_tokens=settings.pipeline_ai_max_tokens,
                max_requests=settings.pipeline_ai_max_requests,
                max_tools=settings.pipeline_ai_max_tools,
            )
            row.statistics = {**row.statistics, KEY: reserved}
        self.used = prior
        try:
            data = await super().request(path, payload)
        except RateLimitError as exc:
            # A local rejection happened before any provider request; release only that reservation.
            if getattr(exc, "local", False):
                async with self.attempt.transaction() as session:
                    row = await session.get(Run, self.attempt.run.id)
                    if row.statistics.get(KEY) == reserved:
                        row.statistics = {**row.statistics, KEY: prior}
            raise
        actual = self.used.copy()
        async with self.attempt.transaction() as session:
            row = await session.get(Run, self.attempt.run.id)
            if row.statistics.get(KEY) != reserved:
                raise PermanentError("AI reservation was replaced")
            row.statistics = {**row.statistics, KEY: actual}
        return data
