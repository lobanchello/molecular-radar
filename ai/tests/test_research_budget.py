from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from uuid import uuid4

import httpx
import pytest

from radar_ai.core.config import Settings
from radar_ai.core.errors import AIError
from radar_ai.providers.hybrid import HybridProvider, retry_delay
from radar_ai.schemas.contracts import ResearchRequest, Usage
from radar_ai.services.engine import Engine


def settings():
    return Settings(_env_file=None, ai_service_token="f" * 40, groq_api_key="test-only", tavily_api_key="test-only")


@pytest.mark.parametrize(
    ("status", "headers", "expected_status", "expected_code", "delay"),
    [
        (429, {"Retry-After": "9"}, 429, "PROVIDER_RATE_LIMIT", 9),
        (502, {}, 503, "PROVIDER_UNAVAILABLE", None),
    ],
)
@pytest.mark.asyncio
async def test_remote_failures_distinguish_quota_and_unavailability(
    status, headers, expected_status, expected_code, delay
):
    provider = HybridProvider(settings(), transport=httpx.MockTransport(
        lambda request: httpx.Response(status, headers=headers)
    ))
    try:
        with pytest.raises(AIError) as error:
            await provider.research("tavily:search", "synthetic task")
    finally:
        await provider.close()
    assert (error.value.status, error.value.code, error.value.retry_after) == (
        expected_status,
        expected_code,
        delay,
    )


def test_retry_delay_understands_http_dates_and_rejects_nonfinite_values():
    later = format_datetime(datetime.now(UTC) + timedelta(seconds=12), usegmt=True)
    assert 10 < retry_delay(later) <= 12
    assert retry_delay("NaN") == 60


@pytest.mark.asyncio
async def test_reported_research_overspend_is_retained_and_stops_the_next_call():
    class Provider:
        calls = 0

        async def research(self, model, prompt):
            self.calls += 1
            return ["https://example.org/source"], Usage(
                requests=1, input_tokens=41000, output_tokens=75
            )

    provider = Provider()
    engine = Engine(settings(), provider)
    today = datetime.now(UTC).date()
    request = ResearchRequest.model_validate(
        {
            "context": {
                "run_id": uuid4(),
                "attempt_id": uuid4(),
                "trace_id": uuid4(),
                "disease": "Synthetic condition",
                "period_start": today,
                "period_end": today,
                "as_of": today,
            },
            "task": "Synthetic probe",
            "domains": ["example.org"],
        }
    )
    response = await engine.research(request)
    assert (
        response.status == "partial" and "RUN_BUDGET_EXHAUSTED" in response.limitations
    )
    assert response.usage.input_tokens == 41000
    with pytest.raises(AIError) as error:
        await engine.research(request.model_copy(update={"used": response.usage}))
    assert error.value.code == "RUN_BUDGET_EXHAUSTED"
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_identical_current_search_reuses_only_public_leads_without_credit():
    class Provider:
        research_model = "tavily:agent"
        calls = 0

        async def research(self, model, prompt):
            self.calls += 1
            return ["https://example.org/study"], Usage(requests=1, tool_calls=1)

    provider = Provider()
    engine = Engine(settings().model_copy(update={"ai_tavily_daily_limit": 1}), provider)
    today = datetime.now(UTC).date()
    req = ResearchRequest.model_validate({
        "context": {"run_id": uuid4(), "attempt_id": uuid4(), "trace_id": uuid4(),
                    "disease": "Synthetic condition", "period_start": today,
                    "period_end": today, "as_of": today},
        "task": "Synthetic query", "domains": ["example.org"], "mode": "search",
    })
    first = await engine.research(req)
    second = await engine.research(req)
    assert first.result == second.result
    assert second.usage.requests == second.usage.tool_calls == 0
    assert provider.calls == 1
    with pytest.raises(AIError) as error:
        await engine.research(req.model_copy(update={"task": "Different query"}))
    assert error.value.code == "SEARCH_DAILY_LIMIT"
