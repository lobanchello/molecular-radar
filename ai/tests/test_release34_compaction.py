import json
import re

import pytest
from release34_support import SPLIT, Provider, fragment, request, settings

from radar_ai.prompts.manager import SYSTEM, TASKS, VERSION, prompt_for
from radar_ai.schemas.contracts import CandidateSection
from radar_ai.services.compaction import dedupe, fit, shorten
from radar_ai.services.engine import Engine
from radar_ai.services.evidence import filter_grounded

TEXT = "Synthetic trial fragment: the primary endpoint changed by 12 units."
PARAGRAPHS = "\n\n".join(
    f"Paragraph {n}. " + "Клиническое наблюдение с числом 12 и единицами измерения. " * 6 for n in range(60)
)


def sent(provider, index=-1):
    return json.loads(provider.prompts[index].split(SPLIT)[1])["evidence"]


@pytest.mark.asyncio
async def test_repeated_content_is_sent_once_and_every_citation_stays_checkable():
    provider = Provider()
    engine = Engine(settings(), provider)
    first, second = fragment(TEXT), fragment(TEXT)
    window = fragment(TEXT, record=first["source_record_id"], locator="p2")
    req = request([first, second, window, first])
    reply = await engine.structured("candidate_section", req)
    assert [(e["source_record_id"], e["locator"]) for e in sent(provider)] == [(first["source_record_id"], "p1")]
    assert reply.status == "completed" and reply.limitations == []
    # A citation of a fragment that was not sent is still verified against the request.
    for item in (second, window):
        answer = CandidateSection.model_validate({"candidate_name": "TEST", "claims": [{
            "section": "clinical", "statement": "Synthetic statement", "evidence": [
                {"source_record_id": item["source_record_id"], "quote": "primary endpoint", "locator": item["locator"]}],
        }]})
        assert filter_grounded(answer, req)[1] == 0


@pytest.mark.asyncio
async def test_relevance_keeps_one_fragment_of_every_record():
    provider = Provider()
    engine = Engine(settings(), provider)
    first, second = fragment(TEXT), fragment(TEXT)
    window = fragment(TEXT, record=first["source_record_id"], locator="p2")
    reply = await engine.structured("relevance", request([first, second, window]))
    assert [e["source_record_id"] for e in sent(provider)] == [first["source_record_id"], second["source_record_id"]]
    assert reply.status == "completed"
    assert {i["source_record_id"] for i in reply.result["items"]} == {first["source_record_id"], second["source_record_id"]}


def test_different_document_dates_are_not_duplicates():
    req = request([
        fragment(TEXT, published_at="2019-01-01T00:00:00Z"),
        fragment(TEXT, published_at="2019-06-01T00:00:00Z"),
        fragment(TEXT + " More."),
    ])
    assert dedupe(req.evidence) == (list(req.evidence), 0)


@pytest.mark.asyncio
async def test_input_that_fits_is_sent_unchanged():
    provider = Provider()
    engine = Engine(settings(), provider)
    req = request([fragment(TEXT), fragment(PARAGRAPHS[:3000], locator="p2")])
    reply = await engine.structured("candidate_section", req)
    assert provider.prompts == [prompt_for("candidate_section", req)]
    assert reply.limitations == []


@pytest.mark.asyncio
async def test_oversized_fragments_are_cut_at_a_paragraph_instead_of_refusing():
    evidence = [fragment(PARAGRAPHS[:11000]), fragment(PARAGRAPHS[200:11000], locator="p2"), fragment(TEXT, locator="p3")]

    refusing = Provider()
    refused = await Engine(settings(ai_compact_evidence=False), refusing).structured("candidate_section", request(evidence))
    assert (refused.status, refused.result, refused.limitations, refusing.calls) == (
        "partial", None, ["CONTEXT_TOO_LARGE"], 0,
    )

    provider = Provider()
    s = settings()
    engine = Engine(s, provider)
    req = request(evidence)
    reply = await engine.structured("candidate_section", req)
    assert provider.calls == 1
    assert len(provider.prompts[0].encode()) <= s.ai_max_context_bytes
    assert engine.budget.estimate(provider.prompts[0] + SYSTEM, 0) < s.ai_tpm
    assert (reply.status, reply.limitations) == ("partial", ["EVIDENCE_TRUNCATED:2"])
    assert len(reply.result["claims"]) == 3
    long_one, long_two, short = sent(provider)
    assert short["text"] == TEXT
    for original, shown in zip(evidence, (long_one, long_two)):
        head, marker = shown["text"].rsplit("\n", 1)
        omitted = int(re.fullmatch(r"\[\.\.\. (\d+) characters omitted \.\.\.\]", marker).group(1))
        assert original["text"].startswith(head)
        assert len(head) + omitted == len(original["text"])
        # The cut falls on a paragraph boundary of the original text.
        assert original["text"][len(head):].lstrip(" ").startswith("\n\n")
    # Deterministic: the same request yields the same prompt.
    other = Provider()
    await Engine(s, other).structured("candidate_section", req)
    assert other.prompts == provider.prompts


@pytest.mark.asyncio
async def test_quote_across_the_omission_mark_is_rejected():
    provider = Provider(quote=lambda item: item["text"][-60:])
    engine = Engine(settings(), provider)
    reply = await engine.structured("candidate_section", request([fragment(PARAGRAPHS[:11000]), fragment(PARAGRAPHS[100:11000], locator="p2")]))
    assert reply.result["claims"] == []
    assert reply.limitations == ["EVIDENCE_TRUNCATED:2", "UNGROUNDED_ITEMS_DROPPED:2"]
    assert len(engine.cache) == 0


@pytest.mark.asyncio
async def test_refusal_is_kept_when_fragments_would_lose_their_meaning():
    provider = Provider()
    engine = Engine(settings(), provider)
    evidence = [fragment(PARAGRAPHS[n:n + 9000], locator=f"p{n}") for n in range(32)]
    reply = await engine.structured("candidate_section", request(evidence))
    assert (reply.status, reply.result, reply.limitations, provider.calls) == (
        "partial", None, ["CONTEXT_TOO_LARGE"], 0,
    )


def test_shorten_respects_the_byte_cap_and_falls_back_to_a_hard_cut():
    solid = "я" * 5000
    cut = shorten(solid, 1000)
    assert len(json.dumps(cut, ensure_ascii=False).encode()) - 2 <= 1000
    assert cut.endswith(" characters omitted ...]") and solid.startswith(cut.split("\n")[0])
    req = request([fragment(TEXT)])
    assert fit(list(req.evidence), lambda items: prompt_for("extract", req, items), 14000) == (list(req.evidence), 0)


def test_system_prompt_requires_a_source_for_every_conclusion():
    requirement = "Every conclusion must have the source_record_id in its structured evidence reference, never in the human-readable statement."
    assert SYSTEM.count(requirement) == 1
    assert re.fullmatch(r"[0-9a-f]{16}", VERSION)
    sentences = {x.strip().lower() for x in re.split(r"(?<=[.!?])\s+", SYSTEM)}
    for task in TASKS.values():
        assert not sentences & {x.strip().lower() for x in re.split(r"(?<=[.!?])\s+", task)}
