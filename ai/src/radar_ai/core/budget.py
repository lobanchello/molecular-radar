import asyncio
import time
from collections import defaultdict, deque

from radar_ai.core.errors import AIError


class BudgetManager:
    """One-process, per-model rolling reservation; provider quotas remain authoritative."""

    def __init__(self, settings):
        self.s = settings
        self.events = defaultdict(deque)
        self.lock = asyncio.Lock()

    def estimate(self, prompt, overhead=0):
        # Conservative heuristic, NOT a tokenizer. Actual usage reconciled below.
        return (
            (len(prompt.encode("utf-8")) + 2) // 3
            + overhead
            + self.s.ai_max_output_tokens
        )

    def check_run(self, used, estimate, requests=1):
        if (
            used.requests + requests > self.s.ai_max_requests_per_run
            or used.tokens + estimate > self.s.ai_max_tokens_per_run
        ):
            raise AIError("RUN_BUDGET_EXHAUSTED", 409)

    async def reserve(self, model, estimate):
        if estimate > self.s.ai_tpm:
            raise AIError("CONTEXT_BUDGET_EXCEEDED", 422)
        async with self.lock:
            now = time.monotonic()
            q = self.events[model]
            while q and now - q[0][0] >= 86400:
                q.popleft()
            minute = [x for x in q if now - x[0] < 60]
            if (
                len(q) >= self.s.ai_rpd
                or sum(x[1] for x in q) + estimate > self.s.ai_tpd
            ):
                raise AIError(
                    "LOCAL_DAILY_LIMIT",
                    429,
                    max(1, 86400 - (now - q[0][0])) if q else 86400,
                )
            if (
                len(minute) >= self.s.ai_rpm
                or sum(x[1] for x in minute) + estimate > self.s.ai_tpm
            ):
                raise AIError(
                    "LOCAL_RATE_LIMIT",
                    429,
                    max(1, 60 - (now - minute[0][0])) if minute else 60,
                )
            reservation = [now, estimate]
            q.append(reservation)
            return reservation

    async def reserve_search(self):
        # Process-local safety cap, not a persistent monthly provider balance.
        async with self.lock:
            now = time.monotonic()
            q = self.events["tavily-credit"]
            while q and now - q[0][0] >= 86400:
                q.popleft()
            if len(q) >= self.s.ai_tavily_daily_limit:
                raise AIError("SEARCH_DAILY_LIMIT", 422)
            q.append([now, 0])

    async def reconcile(self, reservation, actual):
        async with self.lock:
            reservation[1] = max(0, actual)
