from datetime import UTC, datetime
from types import SimpleNamespace

from radar.pipeline.agent_workflow import advance_section
from radar.pipeline.search_budget import disable_search, search_time_available


def test_search_circuit_breaker_is_run_scoped():
    state = {"notes": []}
    exc = SimpleNamespace(code="SEARCH_DAILY_LIMIT")
    assert disable_search(state, exc)
    assert disable_search(state, exc)
    assert len(state["notes"]) == 1
    assert not search_time_available(SimpleNamespace(created_at=datetime.now(UTC)), state)
    assert search_time_available(SimpleNamespace(created_at=datetime.now(UTC)), {})
    assert not disable_search({}, SimpleNamespace(code="MODEL_OUTPUT_INVALID"))


def test_baseline_precedes_optional_regional_search():
    job = {"baseline_first": True, "section_cursor": 0}
    advance_section(job, "partial")
    assert job["step"] == "rag"
    advance_section(job, "grounded")
    assert job["step"] == "research"
    assert job["section_cursor"] == 2
    job["research_complete"] = True
    advance_section(job, "no_evidence")
    assert job["step"] == "rag"


def test_economic_shortlist_rejects_unrelated_search_leads():
    from uuid import uuid4
    from radar.pipeline.retrieval import lexical_shortlist
    def record(text):
        return SimpleNamespace(id=uuid4(), url="https://example.org/doc", content=text,
                               fetched_at=datetime.now(UTC), published_at=None, updated_at=None)
    other = record("Other drug: price 1000 rubles and procurement")
    wanted = record("SPR-001: package price 500 rubles")
    trial = record("tildacerfont randomized placebo trial 30 patients")
    job = {"name": "tildacerfont", "records": [], "extra": [str(other.id)]}
    molecules = [{"name": "tildacerfont", "aliases": ["SPR001"]}]
    result = lexical_shortlist(job, [other, wanted, trial], molecules, ("market_economics",))
    assert {r["source_record_id"] for r in result} == {str(wanted.id)}


def test_economics_precedes_legal_and_skips_are_explicit():
    from radar.pipeline.agent_workflow import finish_incomplete
    job = {"baseline_first": True, "research_complete": True, "section_cursor": 3}
    advance_section(job, "no_evidence")
    assert job["step"] == "market"
    assert job["section_cursor"] == 4
    finish_incomplete(job, "time_budget")
    assert job["section_status"]["global_legal"] == "not_evaluated"
    assert job["finish_reason"] == "time_budget"
    assert job["step"] == "done"


def test_new_regional_evidence_revisits_regulatory_once():
    from radar.pipeline.agent_workflow import finish_regional_search
    job = {"baseline_first": True, "section_cursor": 2, "regional_records_added": True}
    finish_regional_search(job)
    assert job["section_cursor"] == 1
    assert job["research_complete"]
    advance_section(job, "grounded")
    assert job["section_cursor"] == 2
    assert job["step"] == "rag"
