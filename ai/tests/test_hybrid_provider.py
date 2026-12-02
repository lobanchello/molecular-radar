import json

import httpx
import pytest

from radar_ai.core.config import Settings
from radar_ai.providers.hybrid import HybridProvider
from radar_ai.schemas.contracts import CandidateSection


@pytest.mark.asyncio
async def test_two_providers_and_embedding_contract():
    calls = []

    def respond(request):
        body = json.loads(request.content)
        calls.append(request.url.path)
        if request.url.host == "api.perplexity.ai":
            assert request.headers["Authorization"] == "Bearer perplexity-test"
            if request.url.path == "/search":
                assert body["query"] == "Disease task 2024-01-01 to 2026-01-01 US"
                return httpx.Response(200, json={"results": [
                    {"url": "https://example.org/study"},
                    {"url": "http://example.org/insecure"},
                ]})
            assert body["tools"] == [{"type": "web_search"}]
            return httpx.Response(200, json={"status": "completed", "output": [
                {"type": "search_results", "results": [{"url": "https://example.org/study"}]}
            ], "usage": {"input_tokens": 10, "output_tokens": 5}})
        assert request.headers["Authorization"] == "Bearer qwen-test"
        if request.url.path.endswith("/embeddings"):
            assert body["dimensions"] == 1024
            return httpx.Response(200, json={"data": [
                {"index": 0, "embedding": [0.1] * 1024},
            ], "usage": {"prompt_tokens": 3}})
        assert body["response_format"]["type"] == "json_object"
        assert body["enable_thinking"] is False
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop",
            "message": {"content": json.dumps({"candidate_name": "TEST", "claims": [], "limitations": []})}
        }], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})

    settings = Settings(_env_file=None, ai_service_token="a" * 40,
                        qwen_api_key="qwen-test", perplexity_api_key="perplexity-test")
    provider = HybridProvider(settings, transport=httpx.MockTransport(respond))
    try:
        prompt = "Search\nINPUT DATA:\n" + json.dumps({
            "disease": "Disease", "task": "task", "period_start": "2024-01-01",
            "period_end": "2026-01-01", "countries": ["US"],
        })
        leads, usage = await provider.research("perplexity:search", prompt)
        assert leads == ["https://example.org/study"] and usage.tokens == 0
        leads, usage = await provider.research("perplexity:agent", prompt)
        assert leads and usage.tokens == 15
        vectors, usage = await provider.embeddings(settings.qwen_embedding_model, ["query"])
        assert len(vectors[0]) == 1024 and usage.input_tokens == 3
        result, usage = await provider.structured(settings.ai_primary_model, "test", CandidateSection, {})
        assert result.candidate_name == "TEST" and not result.claims
        assert len(calls) == 4
    finally:
        await provider.close()
