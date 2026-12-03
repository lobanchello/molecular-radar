"""Release 3.4: a call refused by a provider rate limit is not charged to the run twice."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from radar.core.exceptions.tasks import RateLimitError, TemporaryError
from radar.pipeline.durable_ai import ACCOUNTING_KEY, KEY, ZERO, DurableAIClient

USAGE = {"requests": 1, "input_tokens": 700, "output_tokens": 90, "tool_calls": 0}
OK = httpx.Response(200, json={"status": "completed", "usage": USAGE, "result": {}})


def limited(code):
    return httpx.Response(429, json={"code": code, "message": code}, headers={"Retry-After": "7"})


class Attempt:
    """In-memory stand-in for the fenced run row; no database or network."""

    def __init__(self):
        self.run = SimpleNamespace(id=uuid4())
        self.row = SimpleNamespace(statistics={})

    @asynccontextmanager
    async def transaction(self):
        async def get(model, key):
            return self.row

        yield SimpleNamespace(get=get)


def calls(responses, requests):
    attempt = Attempt()
    queue = list(responses)

    async def scenario():
        transport = httpx.MockTransport(lambda request: queue.pop(0))
        async with DurableAIClient(attempt, "http://ai.invalid", "t" * 40, transport=transport) as client:
            outcomes = []
            for path, payload in requests:
                try:
                    await client.request(path, payload)
                    outcomes.append("ok")
                except (RateLimitError, TemporaryError) as exc:
                    outcomes.append(type(exc).__name__)
                outcomes.append(dict(attempt.row.statistics[KEY]))
            return outcomes

    return asyncio.run(scenario()), attempt.row.statistics


def test_provider_rate_limit_releases_the_reservation_before_the_retry():
    extract = ("extract", {"task": "x"})
    outcomes, statistics = calls([limited("PROVIDER_RATE_LIMIT"), OK], [extract, extract])
    # The refused call spent nothing, so the ledger returns to its prior state...
    assert outcomes[:2] == ["RateLimitError", ZERO]
    # ...and the retry is charged once, by reported usage, not on top of a stale reservation.
    assert outcomes[2:] == ["ok", USAGE]
    metrics = statistics[ACCOUNTING_KEY]
    assert metrics["dispatched"] == 2 and metrics["responses"] == 1 and metrics["failed"] == 1
    assert metrics["preflight_rejections"] == 1 and "unreported_failures" not in metrics
    assert metrics["failure_codes"] == {"RateLimitError": 1}


def test_repeated_rate_limits_do_not_exhaust_the_run_budget():
    extract = ("extract", {"task": "x"})
    outcomes, _ = calls([limited("PROVIDER_RATE_LIMIT")] * 20, [extract] * 20)
    assert outcomes == ["RateLimitError", ZERO] * 20


def test_local_rate_limit_is_still_released():
    outcomes, _ = calls([limited("LOCAL_RATE_LIMIT")], [("extract", {"task": "x"})])
    assert outcomes == ["RateLimitError", ZERO]


def test_calls_that_may_have_spent_tokens_stay_charged():
    # A planned search runs a model step before the search itself; a refusal of the search
    # does not prove that nothing was spent.
    outcomes, statistics = calls([limited("PROVIDER_RATE_LIMIT")], [("research/search", {"mode": "agent"})])
    assert outcomes[0] == "RateLimitError"
    assert outcomes[1]["requests"] == 2 and outcomes[1]["input_tokens"] >= 3000 and outcomes[1]["tool_calls"] == 1
    assert statistics[ACCOUNTING_KEY]["unreported_failures"] == 1
    # An unavailable service gives no evidence either way.
    outcomes, statistics = calls([httpx.Response(503)], [("extract", {"task": "x"})])
    assert outcomes[0] == "TemporaryError"
    assert outcomes[1]["requests"] == 1 and outcomes[1]["input_tokens"] >= 3000
    assert statistics[ACCOUNTING_KEY]["unreported_failures"] == 1


def test_single_search_refused_by_the_provider_is_released():
    outcomes, _ = calls([limited("PROVIDER_RATE_LIMIT")], [("research/search", {"mode": "search"})])
    assert outcomes == ["RateLimitError", ZERO]


@pytest.mark.parametrize("code", ["PROVIDER_RATE_LIMIT", "LOCAL_RATE_LIMIT"])
def test_retry_delay_is_preserved(code):
    attempt = Attempt()

    async def scenario():
        transport = httpx.MockTransport(lambda request: limited(code))
        async with DurableAIClient(attempt, "http://ai.invalid", "t" * 40, transport=transport) as client:
            with pytest.raises(RateLimitError) as caught:
                await client.request("extract", {"task": "x"})
            return caught.value.retry_after

    assert asyncio.run(scenario()) == 7
