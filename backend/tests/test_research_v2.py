from radar.pipeline.research_web import dynamic_url
from radar.pipeline.agent_workflow import section_assessment
from radar.pipeline.retrieval import key_for, vector_literal


def test_dynamic_url_policy():
    assert dynamic_url("https://new-clinical-domain.org/article#fragment") == (
        "new-clinical-domain.org", "https://new-clinical-domain.org/article"
    )
    for url in [
        "http://example.org", "https://127.0.0.1", "https://db.internal",
        "https://user:pass@example.org", "https://example.org:8080",
        "https://example.org/path?token=secret",
    ]:
        assert dynamic_url(url) is None


def test_partial_section_keeps_only_grounded_claims():
    corpus = [{"source_record_id": "record", "locator": "content[0:30]", "text": "Trial enrolled 25 participants."}]
    citation = {"source_record_id": "record", "locator": "content[0:30]", "quote": "25 participants"}
    result = section_assessment({"result": {"candidate_name": "TEST", "claims": [
        {"section": "clinical", "statement": "25 participants", "evidence": [citation]},
        {"section": "clinical", "statement": "90 participants", "evidence": [citation]},
        {"section": "patents", "statement": "25 participants", "evidence": [citation]},
    ]}}, {"name": "TEST"}, corpus, ("clinical",))
    assert len(result["clinical"]) == 1
    assert not result["patents"]
    assert result["clinical"][0]["requires_review"] is True


def test_vector_and_offsets():
    assert key_for({"source_record_id": "id", "locator": "content[5:25]"}) == ("id", 5, 25)
    assert vector_literal([0.1] * 1024).startswith("[0.1,")
