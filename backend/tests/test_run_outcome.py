from radar.pipeline.outcome import classify_outcome


def outcome(**updates):
    return classify_outcome(**({
        "events": 0, "candidates": 0, "coverage": [{"status": "completed"}],
        "errors": [], "saved": False, "state": {"discovery": {"step": "done"}}, "unstructured_count": 0,
        "ai_state": "no_responses", "analysis_expected": True,
    } | updates))


def test_empty_complete_search_is_not_a_failed_analysis():
    assert outcome()["code"] == "no_matching_events"


def test_empty_quota_limited_search_is_not_a_useful_release():
    value = outcome(coverage=[{"status": "partial"}],
                    state={"browser_disabled_reason": "SEARCH_DAILY_LIMIT"},
                    unstructured_count=100)
    assert value["code"] == "search_incomplete"
    assert "web_search_stopped" in value["reasons"]


def test_structured_facts_do_not_imply_ai_analysis():
    assert outcome(events=2, candidates=1)["code"] == "analysis_not_performed"


def test_useful_result_with_source_gaps():
    state = {"jobs": [{"step": "done", "analysis": {"clinical": [{"statement": "test"}]},
                       "section_status": {"global_clinical": "grounded"}}]}
    assert outcome(events=2, candidates=1, state=state)["code"] == "results_available"
    assert outcome(events=2, candidates=1, state=state, errors=[{}])["code"] == "results_with_limits"
