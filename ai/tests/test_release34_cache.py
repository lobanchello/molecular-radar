import asyncio

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY
from release34_support import Provider, fragment, payload, request, settings

from radar_ai.core.cache import ResponseCache
from radar_ai.core.errors import AIError
from radar_ai.main import create_app
from radar_ai.prompts.manager import VERSION
from radar_ai.schemas.contracts import CandidateSection
from radar_ai.services.engine import Engine

TEXT = "Synthetic trial fragment: the primary endpoint changed by 12 units."


def sample(name, **labels):
    return REGISTRY.get_sample_value(name, labels) or 0


@pytest.mark.asyncio
async def test_identical_request_of_another_run_is_served_at_zero_cost():
    provider = Provider()
    engine = Engine(settings(ai_max_requests_per_run=5), provider)
    evidence = [fragment(TEXT)]
    first = await engine.structured("candidate_section", request(evidence))
    windows = {model: list(q) for model, q in engine.budget.events.items()}
    # The second run has no budget left at all and still gets the stored answer.
    second = await engine.structured("candidate_section", request(evidence, used={"requests": 5}))
    assert provider.calls == 1
    assert (first.cached, first.usage.tokens, first.status) == (False, 240, "completed")
    assert (second.cached, second.usage.model_dump(), second.status) == (
        True, {"requests": 0, "input_tokens": 0, "output_tokens": 0, "tool_calls": 0}, "completed",
    )
    assert (second.result, second.model, second.prompt_version) == (first.result, first.model, VERSION)
    assert {model: list(q) for model, q in engine.budget.events.items()} == windows


@pytest.mark.asyncio
async def test_operation_task_and_evidence_are_part_of_the_key():
    provider = Provider()
    engine = Engine(settings(), provider)
    evidence = [fragment(TEXT)]
    await engine.structured("candidate_section", request(evidence))
    await engine.structured("relevance", request(evidence))
    await engine.structured("candidate_section", request(evidence, task="Candidate: OTHER. Requested sections: clinical."))
    await engine.structured("candidate_section", request([{**evidence[0], "text": TEXT + " Updated."}]))
    assert provider.calls == 4
    assert len(engine.cache) == 4


@pytest.mark.asyncio
async def test_entries_expire_and_the_oldest_is_evicted():
    now = [1000.0]
    provider = Provider()
    engine = Engine(settings(ai_response_cache_size=2, ai_response_cache_ttl_seconds=60), provider)
    engine.cache.clock = lambda: now[0]
    packets = [[fragment(f"{TEXT} Variant {n}.")] for n in range(3)]
    await engine.structured("candidate_section", request(packets[0]))
    now[0] += 59
    assert (await engine.structured("candidate_section", request(packets[0]))).cached
    now[0] += 2
    assert not (await engine.structured("candidate_section", request(packets[0]))).cached
    for packet in packets[1:]:
        await engine.structured("candidate_section", request(packet))
    assert len(engine.cache) == 2
    assert not (await engine.structured("candidate_section", request(packets[0]))).cached
    assert provider.calls == 5


def test_cache_key_separates_parts():
    assert ResponseCache.key("ab", "c") != ResponseCache.key("a", "bc")


@pytest.mark.asyncio
async def test_failures_and_partly_filtered_answers_are_not_stored():
    class Flaky(Provider):
        async def structured(self, model, prompt, output_type, context):
            if not self.prompts:
                self.prompts.append(prompt)
                raise AIError("PROVIDER_UNAVAILABLE", 503)
            return await super().structured(model, prompt, output_type, context)

    flaky = Engine(settings(), Flaky())
    evidence = [fragment(TEXT)]
    with pytest.raises(AIError):
        await flaky.structured("candidate_section", request(evidence))
    assert len(flaky.cache) == 0
    assert not (await flaky.structured("candidate_section", request(evidence))).cached

    # The second claim quotes text absent from its fragment and is dropped.
    provider = Provider(quote=lambda item: item["text"][:30] if item["locator"] == "p1" else "invented")
    engine = Engine(settings(), provider)
    mixed = [fragment(TEXT), fragment(TEXT + " Second.", locator="p2")]
    for _ in range(2):
        reply = await engine.structured("candidate_section", request(mixed))
        assert (reply.cached, reply.limitations) == (False, ["UNGROUNDED_ITEMS_DROPPED:1"])
    assert provider.calls == 2 and len(engine.cache) == 0


@pytest.mark.asyncio
async def test_stored_output_is_verified_against_the_new_request():
    provider = Provider()
    engine = Engine(settings(), provider)
    req = request([fragment(TEXT)])
    await engine.structured("candidate_section", req)
    (key,) = engine.cache.items
    foreign = CandidateSection.model_validate({"candidate_name": "TEST", "claims": [{
        "section": "clinical", "statement": "Foreign", "evidence": [
            {"source_record_id": fragment(TEXT)["source_record_id"], "quote": "Synthetic", "locator": "p1"}],
    }]})
    engine.cache.put(key, (foreign, "other", engine.cache.items[key][1][2]))
    reply = await engine.structured("candidate_section", req)
    assert (reply.cached, provider.calls) == (False, 2)
    assert reply.result["claims"][0]["statement"] == "Synthetic statement"


@pytest.mark.asyncio
async def test_cache_can_be_disabled():
    provider = Provider()
    engine = Engine(settings(ai_response_cache_enabled=False), provider)
    evidence = [fragment(TEXT)]
    replies = [await engine.structured("candidate_section", request(evidence)) for _ in range(2)]
    assert provider.calls == 2 and not any(r.cached for r in replies)


@pytest.mark.asyncio
async def test_parallel_identical_requests_share_one_provider_call():
    gate = asyncio.Event()

    class Slow(Provider):
        async def structured(self, model, prompt, output_type, context):
            await gate.wait()
            return await super().structured(model, prompt, output_type, context)

    provider = Slow()
    engine = Engine(settings(ai_concurrency=3), provider)
    evidence = [fragment(TEXT)]
    tasks = [asyncio.create_task(engine.structured("candidate_section", request(evidence))) for _ in range(3)]
    await asyncio.sleep(0)
    gate.set()
    replies = await asyncio.gather(*tasks)
    assert provider.calls == 1
    assert sorted(r.cached for r in replies) == [False, True, True]
    assert sum(r.usage.requests for r in replies) == 1
    assert engine.inflight == {}


@pytest.mark.asyncio
async def test_waiting_request_takes_over_after_a_failed_leader():
    gate = asyncio.Event()

    class FailsOnce(Provider):
        async def structured(self, model, prompt, output_type, context):
            await gate.wait()
            if not self.prompts:
                self.prompts.append(prompt)
                raise AIError("PROVIDER_UNAVAILABLE", 503)
            return await super().structured(model, prompt, output_type, context)

    provider = FailsOnce()
    engine = Engine(settings(ai_concurrency=2), provider)
    evidence = [fragment(TEXT)]
    tasks = [asyncio.create_task(engine.structured("candidate_section", request(evidence))) for _ in range(2)]
    await asyncio.sleep(0)
    gate.set()
    results = await asyncio.gather(*tasks, return_exceptions=True)
    assert isinstance(results[0], AIError)
    assert (results[1].cached, results[1].status) == (False, "completed")
    assert provider.calls == 2


def test_reply_marks_cache_and_metrics_count_savings():
    provider = Provider()
    token = "f" * 40
    client = TestClient(create_app(settings(), provider))
    headers = {"Authorization": "Bearer " + token}
    before = {
        "hit": sample("radar_ai_response_cache_total", operation="candidate_section", outcome="hit"),
        "miss": sample("radar_ai_response_cache_total", operation="candidate_section", outcome="miss"),
        "requests": sample("radar_ai_saved_requests_total", cache="response"),
        "tokens": sample("radar_ai_saved_tokens_total"),
    }
    evidence = [fragment(TEXT)]
    replies = [
        client.post("/internal/v1/candidate-section", json=payload(evidence), headers=headers).json()
        for _ in range(3)
    ]
    assert [r["cached"] for r in replies] == [False, True, True]
    # The ledger fields read by the worker keep their exact shape.
    assert all(set(r["usage"]) == {"requests", "input_tokens", "output_tokens", "tool_calls"} for r in replies)
    assert sample("radar_ai_response_cache_total", operation="candidate_section", outcome="hit") - before["hit"] == 2
    assert sample("radar_ai_response_cache_total", operation="candidate_section", outcome="miss") - before["miss"] == 1
    assert sample("radar_ai_saved_requests_total", cache="response") - before["requests"] == 2
    assert sample("radar_ai_saved_tokens_total") - before["tokens"] == 480
    exported = client.get("/internal/v1/metrics", headers=headers).text
    for name in ("radar_ai_response_cache_total", "radar_ai_saved_requests_total",
                 "radar_ai_saved_tokens_total", "radar_ai_evidence_compacted_total"):
        assert name in exported
