import json
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

from radar.market.parameter_resolver import cohort_proposal, proposed_dose_inputs
from radar.pipeline.agent_workflow import supports_numbers
from radar.pipeline.durable_ai import estimate_reservation
from radar.pipeline.retrieval import lexical_shortlist
from radar.pipeline.research_web import dynamic_url


def record(payload, url):
    return SimpleNamespace(
        id=uuid4(), raw_payload=payload, url=url,
        content=json.dumps(payload, ensure_ascii=False, sort_keys=True),
        fetched_at=datetime(2024, 1, 1, tzinfo=UTC),
        published_at=None, updated_at=None,
    )


def test_results_precede_protocol():
    trial = record({
        "protocolSection": {"descriptionModule": {"briefSummary": "TEST randomized trial"}},
        "resultsSection": {"outcomeMeasuresModule": {"outcomeMeasures": [{
            "type": "PRIMARY", "title": "Change in biomarker",
            "classes": [{"categories": [{"measurements": [{"value": "-42"}]}]}],
        }]}},
    }, "https://clinicaltrials.gov/study/NCT00000001")
    other = record({"text": "TEST randomized placebo endpoint efficacy"},
                   "https://example.org/article")
    packet = lexical_shortlist({"name": "TEST", "records": [str(trial.id)]},
                               [other, trial], [], ("clinical",), limit=1)
    assert packet[0]["source_record_id"] == str(trial.id)
    assert '"value": "-42"' in packet[0]["text"]


def test_number_sign_not_discarded():
    assert not supports_numbers({"statement": "42", "evidence": [{"quote": "-42"}]})
    assert supports_numbers({"statement": "-42", "evidence": [{"quote": "-42"}]})


def test_dynamic_reservation():
    assert estimate_reservation("embeddings", {}) == 1
    assert estimate_reservation("candidate-section", {"task": "x"}) < estimate_reservation(
        "candidate-section", {"task": "x" * 3000})


def test_market_draft_never_invents_population():
    result = {
        "studies": [{"id": "s1", "phase_tags": ["III"]}],
        "study_results": [{"study_id": "s1"}],
        "cohorts": [{"study_id": "s1", "kind": "study", "name": "Trial",
                     "criteria": {"source_record_id": "r1", "eligibility": {
                         "eligibilityCriteria": "Adults with disease",
                         "minimumAge": "18 Years"}}}],
    }
    draft = cohort_proposal({"name": "TEST", "study_ids": ["s1"]}, result)
    assert draft["status"] == "unverified"
    assert draft["age_min"] == "18"
    assert "population" not in draft
    assert cohort_proposal({"name": "OTHER", "study_ids": []}, result) is None


def test_dose_conflicts_and_disease_price_are_not_prefilled():
    observation = {"key": "daily_dose", "value": "50", "unit": "mg/day",
                   "scope": "Trial regimen", "observation_scope": "candidate",
                   "evidence": [{"source_record_id": "r1", "quote": "50 mg/day"}]}
    assert proposed_dose_inputs([observation])["daily_dose"]["value"] == "50"
    assert proposed_dose_inputs([observation, {**observation, "value": "100"}]) == {}
    assert proposed_dose_inputs([{**observation, "observation_scope": "disease"}]) == {}
    assert proposed_dose_inputs([{**observation, "key": "net_price"}]) == {}


def test_secondary_aggregators_excluded():
    assert dynamic_url("https://www.scribd.com/document/1") is None
    assert dynamic_url("https://www.withpower.com/trial/1") is None
