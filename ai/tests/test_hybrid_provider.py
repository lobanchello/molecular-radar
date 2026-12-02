import json

import httpx
import pytest

from radar_ai.core.config import Settings
from radar_ai.providers.hybrid import HybridProvider, strict_schema
from radar_ai.schemas.contracts import CandidateSection


@pytest.mark.asyncio
async def test_two_providers_and_embedding_contract():
    calls = []

    def respond(request):
        body = json.loads(request.content)
        calls.append(request.url.path)
        if request.url.host == "api.tavily.com":
            assert request.headers["Authorization"] == "Bearer tavily-test"
            assert body["search_depth"] == "basic"
            assert body["auto_parameters"] is False
            assert body["include_answer"] is False
            return httpx.Response(200, json={"results": [
                {"url": "https://example.org/study"},
                {"url": "http://example.org/insecure"},
            ]})
        if request.url.host == "embeddings":
            assert "Authorization" not in request.headers
            assert body["model"] == "bge-m3"
            return httpx.Response(200, json={"embeddings": [[0.1] * 1024]})
        assert request.url.host == "api.groq.com"
        assert request.headers["Authorization"] == "Bearer groq-test"
        schema = body["response_format"]["json_schema"]
        assert schema["strict"] is True
        assert "tools" not in body
        value = {"query": "Disease trial US"} if schema["name"] == "SearchPlan" else {
            "candidate_name": "TEST", "claims": [], "limitations": [],
        }
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop",
            "message": {"content": json.dumps(value)}
        }], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})

    settings = Settings(_env_file=None, ai_service_token="a" * 40,
                        groq_api_key="groq-test", tavily_api_key="tavily-test",
                        ai_embeddings_enabled=True)
    provider = HybridProvider(settings, transport=httpx.MockTransport(respond))
    try:
        prompt = "Search\nINPUT DATA:\n" + json.dumps({
            "disease": "Disease", "task": "task", "period_start": "2024-01-01",
            "period_end": "2026-01-01", "countries": ["US"],
        })
        leads, usage = await provider.research("tavily:search", prompt)
        assert leads == ["https://example.org/study"] and usage.tokens == 0
        assert usage.requests == 1 and usage.tool_calls == 1
        leads, usage = await provider.research("tavily:agent", prompt)
        assert leads and usage.tokens == 15
        assert usage.requests == 2 and usage.tool_calls == 1
        vectors, usage = await provider.embeddings(settings.ai_embedding_model, ["query"])
        assert len(vectors[0]) == 1024 and usage.tokens == 0
        result, usage = await provider.structured(settings.ai_primary_model, "test", CandidateSection, {})
        assert result.candidate_name == "TEST" and not result.claims
        assert len(calls) == 5
    finally:
        await provider.close()


def test_strict_schema_requires_all_properties():
    schema = strict_schema(CandidateSection)
    for obj in [schema, *schema.get("$defs", {}).values()]:
        if "properties" in obj:
            assert set(obj["required"]) == set(obj["properties"])
            assert obj["additionalProperties"] is False
            assert all("default" not in v for v in obj["properties"].values())
