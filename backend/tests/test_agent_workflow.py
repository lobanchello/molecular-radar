"""Synthetic regressions; no live provider calls."""
from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

from radar.pipeline.agent_workflow import (
    corpus_for,
    pack_collection,
    rank_candidates,
    unpack_collection,
    validate_analysis,
)
from radar.pipeline.collection_stage import CollectedRun
from radar.pipeline.logic import EventObservation
from radar.pipeline.research_web import PageText, approved_url, domains_for


def test_research_url_requires_selected_enabled_exact_host():
    pairs = {"pmda": (uuid4(), uuid4(), True, "manual"),
             "nmpa": (uuid4(), uuid4(), False, "manual")}
    assert domains_for(pairs) == ["www.pmda.go.jp"]
    assert approved_url("https://www.pmda.go.jp/a#fragment", pairs) == (
        "pmda", "https://www.pmda.go.jp/a")
    for url in (
        "http://www.pmda.go.jp/a", "https://www.pmda.go.jp.evil.example/a",
        "https://www.pmda.go.jp@127.0.0.1/a", "https://www.pmda.go.jp:444/a",
        "https://www.nmpa.gov.cn/a", "https://169.254.169.254/a",
    ):
        assert approved_url(url, pairs) is None


def test_html_extracts_document_not_script():
    parser = PageText()
    parser.feed("<article>Primary document<script>irrelevant</script><p>Result &amp; safety</p></article>")
    assert parser.text() == "Primary document\nResult & safety"


def test_checkpoint_roundtrip():
    rid = uuid4()
    c = CollectedRun(eligible_record_ids={rid}, all_record_ids={rid},
                     coverage=[{"status": "partial"}], limitations=["bounded"])
    restored = unpack_collection(pack_collection(c))
    assert restored.eligible_record_ids == c.eligible_record_ids
    assert restored.all_record_ids == c.all_record_ids
    assert restored.coverage == c.coverage
    assert restored.limitations == c.limitations


def test_ranking_only_eligible_events():
    ctx = SimpleNamespace(period_start=date(2024, 1, 1), period_end=date(2024, 12, 31),
                          as_of=date(2024, 12, 31),
                          parameters={"countries": ["US"], "event_kinds": ["final_results", "protocol_published"]})
    def event(name, kind, day, country="US"):
        return EventObservation(str(uuid4()), name, kind, country, day, "day", day, "fixture")
    events = [
        event("A", "protocol_published", date(2024, 1, 1)),
        event("B", "final_results", date(2024, 2, 1)),
        event("C", "final_results", date(2025, 1, 1)),
        event("D", "final_results", date(2024, 2, 1), "JP"),
    ]
    assert [j["name"] for j in rank_candidates(ctx, [], events, [], 3)] == ["B", "A"]


def test_analyst_rejects_wrong_candidate_and_invented_citation():
    rid = uuid4()
    row = SimpleNamespace(id=rid, content="Molecule A: trial results reported.",
                          fetched_at=datetime.now(UTC), published_at=None, updated_at=None)
    job = {"name": "Molecule A", "records": [str(rid)], "extra": []}
    corpus = corpus_for(job, [row], [])
    ref = {"source_record_id": str(rid), "locator": corpus[0]["locator"],
           "quote": "trial results reported"}
    claim = {"statement": "Results reported", "evidence": [ref]}
    answer = {"result": {"candidate_name": "Molecule A", "clinical": [claim]}}
    assert validate_analysis(answer, job, corpus)["clinical"] == [claim]
    answer["result"]["candidate_name"] = "Molecule B"
    assert validate_analysis(answer, job, corpus) is None
    answer["result"]["candidate_name"] = "Molecule A"
    ref["quote"] = "invented efficacy"
    assert validate_analysis(answer, job, corpus) is None
