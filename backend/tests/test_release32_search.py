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
