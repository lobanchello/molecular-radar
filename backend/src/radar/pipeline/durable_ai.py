"""Conservative, fenced per-run ledger. PostgreSQL is the authoritative ledger."""

import json

from radar.clients.ai import AIClient, AIResponseError
from radar.core.exceptions.tasks import PermanentError, RateLimitError, TemporaryError

KEY = "pipeline_ai_ledger"
ACCOUNTING_KEY = "pipeline_ai_accounting"


def account(statistics, *, estimate=None, usage=None, failure=None, preflight=False):
    metrics = dict(statistics.get(ACCOUNTING_KEY, {}))
    if estimate is not None:
        metrics["dispatched"] = metrics.get("dispatched", 0) + 1
        counters = metrics.get("reserved", {})
        metrics["reserved"] = {k: counters.get(k, 0) + estimate.get(k, 0) for k in ZERO}
    elif usage is not None:
        metrics["responses"] = metrics.get("responses", 0) + 1
        counters = metrics.get("reported", {})
        metrics["reported"] = {k: counters.get(k, 0) + usage.get(k, 0) for k in ZERO}
    elif failure is not None:
        metrics["failed"] = metrics.get("failed", 0) + 1
        field = "preflight_rejections" if preflight else "unreported_failures"
        metrics[field] = metrics.get(field, 0) + 1
        reasons = metrics.get("failure_codes", {})
        metrics["failure_codes"] = {**reasons, failure: reasons.get(failure, 0) + 1}
    return {**statistics, ACCOUNTING_KEY: metrics}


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


def estimate_reservation(path, payload):
    if path == "embeddings" or (path == "research/search" and payload.get("mode") == "search"):
        return 1
    # Deliberately conservative estimate, including schema/system and completion headroom.
    # Actual usage replaces it on a reported response; failed unknown calls remain charged,
    # while a call refused by a rate limit is released.
    size = len(json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"))
    return max(3000, (size + 2) // 3 + 3500)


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
                "requests": 2 if path == "research/search" and payload.get("mode") != "search" else 1,
                "input_tokens": estimate_reservation(path, payload),
                "tool_calls": (
                    min(2, max(0, settings.pipeline_ai_max_tools - prior["tool_calls"]))
                    if path == "agent/step"
                    else 1
                    if path == "research/search"
                    else 0
                ),
            }
            reserved = reserve_usage(
                prior,
                reserve,
                max_tokens=settings.pipeline_ai_max_tokens,
                max_requests=settings.pipeline_ai_max_requests,
                max_tools=settings.pipeline_ai_max_tools,
            )
            row.statistics = {
                **account(row.statistics, estimate=reserve),
                KEY: reserved,
            }
        self.used = prior
        try:
            data = await super().request(path, payload)
        except (RateLimitError, TemporaryError, PermanentError) as exc:
            code = exc.code if isinstance(exc, AIResponseError) else type(exc).__name__
            preflight = getattr(exc, "local", False) or code in {
                "CONTEXT_TOO_LARGE",
                "CONTEXT_BUDGET_EXCEEDED",
                "RUN_BUDGET_EXHAUSTED",
                "LIVE_SEARCH_DENIED",
                "INVALID_REQUEST",
                "LOCAL_EMBEDDINGS_DISABLED",
                "SEARCH_DAILY_LIMIT",
            }
            # A provider 429 on a single-call request means the call was refused and spent nothing;
            # keeping its reservation would charge the retry twice. A planned search may have paid
            # for its planning step before the search was refused, so that reservation stays.
            preflight = preflight or (isinstance(exc, RateLimitError) and reserve["requests"] == 1)
            async with self.attempt.transaction() as session:
                row = await session.get(Run, self.attempt.run.id)
                if row.statistics.get(KEY) != reserved:
                    raise PermanentError("AI reservation was replaced") from exc
                row.statistics = {
                    **account(row.statistics, failure=code, preflight=preflight),
                    KEY: prior if preflight else reserved,
                }
            raise
        actual = self.used.copy()
        async with self.attempt.transaction() as session:
            row = await session.get(Run, self.attempt.run.id)
            if row.statistics.get(KEY) != reserved:
                raise PermanentError("AI reservation was replaced")
            row.statistics = {
                **account(row.statistics, usage=data["usage"]),
                KEY: actual,
            }
        return data
