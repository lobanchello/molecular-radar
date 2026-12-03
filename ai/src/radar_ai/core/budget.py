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
        self.blocked_until = {}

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
            if self.blocked_until.get(model, 0) > now:
                raise AIError("LOCAL_RATE_LIMIT", 429, self.blocked_until[model] - now)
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

    async def reserve_any(self, models, estimate):
        errors = []
        for model in dict.fromkeys(m for m in models if m):
            try:
                return model, await self.reserve(model, estimate)
            except AIError as exc:
                if exc.status != 429:
                    raise
                errors.append(exc)
        if errors:
            chosen = min(errors, key=lambda e: e.retry_after or 60)
            delay = await self.next_available_delay(models, estimate)
            raise AIError(chosen.code, 429, delay)
        raise AIError("NO_MODEL_CONFIGURED", 422)

    async def next_available_delay(self, models, estimate):
        """Read-only availability estimate; never reserve or bypass provider cooldown."""
        async with self.lock:
            now = time.monotonic()
            waits = []
            for model in dict.fromkeys(m for m in models if m):
                q = [x for x in self.events[model] if now - x[0] < 86400]
                wait = max(0, self.blocked_until.get(model, 0) - now)
                for window, request_limit, token_limit in (
                    (86400, self.s.ai_rpd, self.s.ai_tpd),
                    (60, self.s.ai_rpm, self.s.ai_tpm),
                ):
                    entries = [x for x in q if now - x[0] < window]
                    total = sum(x[1] for x in entries)
                    count = len(entries)
                    if estimate > token_limit:
                        wait = max(wait, window)
                        continue
                    for timestamp, tokens in entries:
                        if count < request_limit and total + estimate <= token_limit:
                            break
                        wait = max(wait, window - (now - timestamp))
                        count -= 1
                        total -= tokens
                waits.append(wait)
            return max(1, min(waits, default=60))

    async def block(self, model, delay):
        async with self.lock:
            self.blocked_until[model] = max(
                self.blocked_until.get(model, 0), time.monotonic() + max(1, delay)
            )

    async def reserve_search(self):
        # Process-local safety cap, not a persistent monthly provider balance.
        async with self.lock:
            now = time.monotonic()
            q = self.events["tavily-credit"]
            while q and now - q[0][0] >= 86400:
                q.popleft()
            if len(q) >= self.s.ai_tavily_daily_limit:
                raise AIError("SEARCH_DAILY_LIMIT", 422)
            credit = [now, 0]
            q.append(credit)
            return credit

    async def release_search(self, credit):
        """Return a search credit when the search certainly did not run."""
        async with self.lock:
            q = self.events["tavily-credit"]
            for index, entry in enumerate(q):
                if entry is credit:
                    del q[index]
                    break

    async def reconcile(self, reservation, actual):
        async with self.lock:
            reservation[1] = max(0, actual)
