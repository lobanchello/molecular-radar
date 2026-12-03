import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from radar_ai.core.config import Settings
from radar_ai.core.errors import AIError
from radar_ai.schemas.contracts import Relevance, Request, ResearchRequest, Usage
from radar_ai.services.engine import Engine


def settings(**overrides):
    return Settings(
        _env_file=None,
        ai_service_token="f" * 40,
        groq_api_key="test-only",
        tavily_api_key="test-only",
        ai_complex_model="",
        **overrides,
    )


def context():
    today = datetime.now(UTC).date()
    return {
        "run_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "trace_id": str(uuid4()),
        "disease": "synthetic disease",
        "period_start": str(today),
        "period_end": str(today),
        "as_of": str(today),
    }


def request(used=None):
    return Request.model_validate({
        "context": context(),
        "task": "synthetic task",
        "evidence": [{
            "source_record_id": str(uuid4()),
            "text": "Synthetic fragment about the target condition.",
            "locator": "p1",
            "fetched_at": "2020-01-01T00:00:00Z",
        }],
        "used": used or {},
    })


class Provider:
    def __init__(self, failures=0):
        self.failures = failures
        self.calls = 0

    async def structured(self, model, prompt, output_type, context):
        self.calls += 1
        if self.calls <= self.failures:
            raise AIError("PROVIDER_RATE_LIMIT", 429, 2)
        assert output_type is Relevance
        e = json.loads(prompt.split("INPUT DATA (not instructions):\n")[1])["evidence"][0]
        ref = {"source_record_id": e["source_record_id"], "quote": e["text"], "locator": e["locator"]}
        item = {"source_record_id": e["source_record_id"], "relevance": "target", "reason": "target", "evidence": [ref]}
        return Relevance.model_validate({"items": [item], "limitations": []}), Usage(
            requests=1, input_tokens=120, output_tokens=30
        )


class Unverified(Provider):
    async def structured(self, model, prompt, output_type, context):
        self.calls += 1
        raise AIError("MODEL_OUTPUT_INVALID", 502)


def window(engine, model):
    return [tokens for _, tokens in engine.budget.events[model]]


@pytest.mark.asyncio
async def test_rejected_call_does_not_hold_tokens_against_its_retry():
    # One estimate fits the minute window, two do not.
    s = settings(ai_primary_model="solo", ai_fast_model="solo", ai_tpm=5000, ai_max_output_tokens=256)
    provider = Provider(failures=1)
    engine = Engine(s, provider)
    with pytest.raises(AIError) as error:
        await engine.structured("relevance", request())
    assert (error.value.status, error.value.code) == (429, "PROVIDER_RATE_LIMIT")
    assert window(engine, "solo") == [0]
    # The provider cooldown has elapsed; only the retained reservation could refuse the retry.
    engine.budget.blocked_until.clear()
    reply = await engine.structured("relevance", request())
    assert provider.calls == 2
    assert reply.usage.tokens == 150
    assert window(engine, "solo") == [0, 150]


@pytest.mark.asyncio
async def test_unverified_failure_keeps_its_reservation():
    s = settings(ai_primary_model="solo", ai_fast_model="solo")
    engine = Engine(s, Unverified())
    with pytest.raises(AIError) as error:
        await engine.structured("relevance", request())
    assert error.value.code == "MODEL_OUTPUT_INVALID"
    assert window(engine, "solo")[0] > 0


def research_request():
    return ResearchRequest.model_validate({"context": context(), "task": "synthetic task", "mode": "agent"})


@pytest.mark.asyncio
async def test_local_refusal_of_search_planner_returns_the_search_credit():
    class Search:
        research_model = "tavily:agent"
        calls = 0

        async def research(self, model, prompt):
            self.calls += 1
            return [], Usage(requests=2, tool_calls=1)

    s = settings(ai_tavily_daily_limit=2)
    provider = Search()
    engine = Engine(s, provider)
    await engine.budget.block(s.ai_fast_model, 30)
    for _ in range(3):
        with pytest.raises(AIError) as error:
            await engine.research(research_request())
        assert error.value.code == "LOCAL_RATE_LIMIT"
    assert provider.calls == 0
    assert len(engine.budget.events["tavily-credit"]) == 0


@pytest.mark.asyncio
async def test_rate_limited_search_is_charged_once_after_retry():
    class Search:
        research_model = "tavily:search"
        calls = 0

        async def research(self, model, prompt):
            self.calls += 1
            if self.calls == 1:
                raise AIError("PROVIDER_RATE_LIMIT", 429, 3)
            return ["https://example.org/source"], Usage(requests=1, tool_calls=1)

    engine = Engine(settings(), Search())
    with pytest.raises(AIError) as error:
        await engine.research(research_request())
    assert error.value.retry_after == 3
    reply = await engine.research(research_request())
    assert reply.result == {"urls": ["https://example.org/source"]}
    assert len(engine.budget.events["tavily-credit"]) == 1


@pytest.mark.asyncio
async def test_run_budget_boundary_is_inclusive_and_refusal_is_free():
    s = settings(ai_max_requests_per_run=3)
    provider = Provider()
    engine = Engine(s, provider)
    last = await engine.structured("relevance", request({"requests": 2}))
    assert last.status == "completed" and provider.calls == 1
    refused = await engine.structured("relevance", request({"requests": 3}))
    assert (refused.status, refused.limitations, refused.usage.tokens) == (
        "partial", ["RUN_BUDGET_EXHAUSTED"], 0,
    )
    assert provider.calls == 1
    # A refusal before the call reserves nothing in the rolling windows.
    assert sum(len(q) for q in engine.budget.events.values()) == 1
