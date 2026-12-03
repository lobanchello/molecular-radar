from types import SimpleNamespace
from uuid import uuid4

from radar.services.decision_rules import commercial_decision, research_decision
from radar.services.preliminary_decisions import preliminary_commercial, preliminary_research


def fixture():
    d = SimpleNamespace(candidate_id=uuid4(), disease_id=uuid4())
    study, source = uuid4(), uuid4()
    result = {
        "studies": [{"id": str(study), "disease_ids": [str(d.disease_id)],
                     "candidates": [{"candidate_id": str(d.candidate_id), "role": "investigational"}]}],
        "study_results": [{"study_id": str(study), "source_record_id": str(source),
                           "endpoint_type": "primary", "value": "2"}],
        "events": [],
    }
    return d, result, source


def test_preliminary_numeric_results_are_not_proof_of_efficacy():
    d, result, source = fixture()
    decision = preliminary_research(d, result, [source])
    assert decision.action == "continue_research"
    assert decision.evidence_refs == [source]
    assert research_decision([], [], preliminary=decision) == decision
    assert preliminary_research(d, result, []) is None
    result["studies"][0]["candidates"][0]["role"] = "comparator"
    assert preliminary_research(d, result, [source]) is None


def test_negative_signal_and_conflicting_positive_signal():
    d, result, source = fixture()
    event = {"candidate_id": str(d.candidate_id), "disease_id": str(d.disease_id),
             "kind": "final_results", "signal": "negative",
             "evidence": [{"id": str(source)}]}
    result["events"].append(event)
    decision = preliminary_research(d, result, [source])
    assert decision.action == "deprioritize"
    commercial = preliminary_commercial(commercial_decision([], decision, None), decision)
    assert commercial.action == "defer"
    assert "неблагоприятный" in commercial.rationale
    assert commercial.evidence_refs == [source]
    result["events"].append({**event, "signal": "positive"})
    assert preliminary_research(d, result, [source]).action == "monitor"


def test_explicit_expert_conflict_overrides_preliminary():
    d, result, source = fixture()
    auto = preliminary_research(d, result, [source])
    conflict = SimpleNamespace(field_path="clinical_evidence.expert_outcome",
                               status="conflicting", source_record_id=source, excerpt="test")
    assert research_decision([conflict], [], preliminary=auto).action == "insufficient_evidence"

def test_published_results_without_numeric_data_do_not_prove_effect():
    d, result, source = fixture()
    result["study_results"] = []
    result["events"] = [{
        "candidate_id": str(d.candidate_id), "disease_id": str(d.disease_id),
        "kind": "final_results", "signal": "unknown",
        "evidence": [{"id": str(source)}],
    }]
    decision = preliminary_research(d, result, [source])
    assert decision.action == "monitor"
    assert decision.evidence_refs == [source]
