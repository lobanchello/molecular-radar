import asyncio
from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

from radar_ai.core.budget import BudgetManager
from radar_ai.schemas.contracts import CandidateSection, Context, Evidence, Request
from radar_ai.services.evidence import filter_grounded


def test_individual_claim_filter_preserves_grounded_item():
    rid = uuid4()
    locator = "content[0:16]"
    req = Request(
        context=Context(run_id=uuid4(), attempt_id=uuid4(), trace_id=uuid4(),
                        disease="TEST", period_start=date(2024, 1, 1),
                        period_end=date(2024, 1, 1), as_of=date(2024, 1, 1)),
        evidence=[Evidence(source_record_id=rid, locator=locator,
                           text="25 participants", fetched_at=datetime(2024, 1, 1, tzinfo=UTC))],
        task="Analyze",
    )
    out = CandidateSection.model_validate({"candidate_name": "TEST", "claims": [
        {"section": "clinical", "statement": "25 participants", "evidence": [
            {"source_record_id": rid, "locator": locator, "quote": "25 participants"}]},
        {"section": "clinical", "statement": "90 participants", "evidence": [
            {"source_record_id": rid, "locator": locator, "quote": "90 participants"}]},
    ]})
    clean, dropped = filter_grounded(out, req)
    assert dropped == 1
    assert len(clean.claims) == 1
    assert len(out.claims) == 2


def test_available_model_does_not_inherit_other_cooldown():
    async def run():
        manager = BudgetManager(SimpleNamespace(ai_tpm=8000, ai_tpd=200000,
                                                ai_rpm=30, ai_rpd=1000))
        await manager.block("a", 431)
        assert await manager.next_available_delay(["a"], 1000) > 400
        assert await manager.next_available_delay(["a", "b"], 1000) == 1
        model, _ = await manager.reserve_any(["a", "b"], 1000)
        assert model == "b"

    asyncio.run(run())
