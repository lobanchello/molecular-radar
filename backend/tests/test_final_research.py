import asyncio
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest

from radar.core.exceptions.tasks import StageDeferred
from radar.pipeline import discovery
from radar.pipeline.agent_workflow import (
    merge_analysis,
    rank_candidates,
    supports_numbers,
)
from radar.pipeline.collection_stage import CollectedRun
from radar.pipeline.durable_ai import ACCOUNTING_KEY, account
from radar.pipeline.research_web import approved_url, pinned_url, read_document
from radar.schemas.dossiers import TargetCohortCreate

NOW = datetime.now(UTC)
DICTIONARY = {"name_en": "Synthetic Condition Alpha", "aliases": []}
TEXT = "Synthetic Condition Alpha trial XYZ-2 investigated Mock Compound at recruitment start on 2026-03-05."


def corpus_data():
    row = SimpleNamespace(
        id=UUID(int=2),
        content=TEXT,
        fetched_at=NOW,
        published_at=None,
        updated_at=None,
        external_id="XYZ-2",
    )
    corpus = discovery.extract_corpus(row, DICTIONARY)
    assert corpus
    evidence = [
        {
            "source_record_id": str(row.id),
            "locator": corpus[0]["locator"],
            "quote": TEXT,
        }
    ]
    result = {
        "candidates": [
            {
                "name": "Mock Compound",
                "role": "investigational",
                "aliases": [],
                "product_type": "unknown",
                "evidence": evidence,
            }
        ],
        "events": [
            {
                "candidate_name": "Mock Compound",
                "kind": "recruitment_started",
                "country": None,
                "event_date": "2026-03-05",
                "date_precision": "day",
                "summary": "Recruitment start",
                "signal": "unknown",
                "study_external_id": "XYZ-2",
                "evidence": evidence,
            }
        ],
    }
    return row, corpus, result


def test_discovery_excludes_unquoted_dates_and_comparators():
    row, corpus, result = corpus_data()
    assert len(discovery.grounded_discovery(result, row, corpus)) == 1
    invalid = deepcopy(result)
    invalid["events"][0]["event_date"] = "2026-03-06"
    assert not discovery.grounded_discovery(invalid, row, corpus)
    invalid = deepcopy(result)
    invalid["candidates"][0]["role"] = "comparator"
    assert not discovery.grounded_discovery(invalid, row, corpus)
    invalid = deepcopy(result)
    invalid["events"][0]["study_external_id"] = "UNKNOWN"
    assert not discovery.grounded_discovery(invalid, row, corpus)


def test_empty_primary_search_reaches_checkpointed_grounded_ranking(monkeypatch):
    row, _, result = corpus_data()

    class Attempt:
        run = SimpleNamespace(
            id=uuid4(),
            period_start=date(2026, 1, 1),
            period_end=NOW.date(),
            as_of=NOW.date(),
            created_at=NOW - timedelta(seconds=1),
            parameters={
                "disease_dictionary": DICTIONARY,
                "countries": ["US"],
                "event_kinds": ["recruitment_started"],
            },
        )
        attempt_id, trace_id = uuid4(), uuid4()

        async def update_progress(self, progress, *args):
            self.progress = deepcopy(progress)

    class AI:
        async def request(self, path, payload):
            assert path == "research/search"
            assert payload["context"]["disease"] == DICTIONARY["name_en"]
            return {
                "status": "completed",
                "result": {"urls": ["https://clinicaltrials.gov/study/XYZ"]},
            }

        async def analyze(self, path, context, evidence, task):
            assert path == "extract" and evidence[0]["text"] == TEXT
            return {"status": "completed", "result": result}

    async def retrieve(attempt, pairs, collection, urls, *, registry=None):
        assert urls == ["https://clinicaltrials.gov/study/XYZ"]
        return [str(row.id)], []

    monkeypatch.setattr(discovery, "retrieve", retrieve)

    async def run():
        attempt = Attempt()
        state = {
            "jobs": [],
            "outputs": [],
            "notes": [],
            "discovery": {"step": "search"},
        }
        pairs = {"clinicaltrials": (uuid4(), uuid4(), True, "api")}
        out = CollectedRun()
        for expected, current_rows in [("fetch", []), ("extract", []), ("done", [row])]:
            with pytest.raises(StageDeferred):
                await discovery.discovery_step(
                    attempt, AI(), state, out, pairs, current_rows
                )
            assert state["discovery"]["step"] == expected
        events = discovery.saved_events(state, [row])
        jobs = rank_candidates(attempt.run, [], events, [], 3)
        assert [job["name"] for job in jobs] == ["Mock Compound"]
        assert state["browser_searches"] == 1

    asyncio.run(run())


@pytest.mark.parametrize(
    "bad_address", ["127.0.0.1", "169.254.169.254", "10.1.2.3", "::1", "ff00::1"]
)
def test_resolution_rejects_private_or_nonunicast_even_with_public_address(
    monkeypatch, bad_address
):
    async def run():
        async def resolve(*args, **kwargs):
            return [
                (None, None, None, None, (address, 443))
                for address in ("8.8.8.8", bad_address)
            ]

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
        with pytest.raises(ValueError, match="Non-public"):
            await pinned_url("https://www.pmda.go.jp/public")

    asyncio.run(run())


def test_pinned_document_uses_https_hostname_for_tls_and_no_redirect(monkeypatch):
    calls = []

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"<main>Recorded study.</main><script>ignored</script>"

    async def run():
        async def resolve(*args, **kwargs):
            return [(None, None, None, None, ("8.8.8.8", 443))]

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)

        async def handle(request):
            calls.append(request)
            assert request.url.host == "8.8.8.8" and request.url.scheme == "https"
            assert request.headers["Host"] == "www.pmda.go.jp"
            assert request.extensions["sni_hostname"] == "www.pmda.go.jp"
            if request.url.path == "/redirect":
                return httpx.Response(
                    302, headers={"Location": "https://192.0.2.5/private"}
                )
            return httpx.Response(
                200, headers={"Content-Type": "text/html"}, stream=Stream()
            )

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handle), follow_redirects=False
        ) as http:
            text, sha256 = await read_document(http, "https://www.pmda.go.jp/public")
            assert text == "Recorded study." and len(sha256) == 64
            with pytest.raises(ValueError, match="Unsafe document redirect"):
                await read_document(http, "https://www.pmda.go.jp/redirect")
        assert len(calls) == 2

    asyncio.run(run())


def test_leads_are_restricted_to_enabled_official_hosts():
    pairs = {"pmda": (uuid4(), uuid4(), True, "document")}
    assert approved_url("https://www.pmda.go.jp/path#fragment", pairs) == (
        "pmda",
        "https://www.pmda.go.jp/path",
    )
    for url in [
        "https://www.pmda.go.jp.threat.invalid/path",
        "http://www.pmda.go.jp/path",
        "https://www.pmda.go.jp:900/path",
        "https://secret@www.pmda.go.jp/path",
    ]:
        assert approved_url(url, pairs) is None


def test_ai_accounting_does_not_report_unknown_failed_provider_usage_as_zero():
    stats = account({}, estimate={"requests": 1, "input_tokens": 8000})
    stats = account(stats, failure="TemporaryError")
    stats = account(stats, estimate={"requests": 1, "input_tokens": 8000})
    stats = account(stats, usage={"requests": 1, "input_tokens": 12000})
    metrics = stats[ACCOUNTING_KEY]
    assert metrics["dispatched"] == 2
    assert metrics["reserved"]["input_tokens"] == 16000
    assert metrics["reported"]["input_tokens"] == 12000
    assert metrics["unreported_failures"] == 1


def test_new_assessment_preserves_older_grounded_claims_and_flags_action_conflict():
    old = {
        "clinical": [{"statement": "First claim", "evidence": []}],
        "proposed_action": "monitor",
    }
    new = {
        "clinical": [{"statement": "Second claim", "evidence": []}],
        "proposed_action": "license",
    }
    merged = merge_analysis(old, new)
    assert [claim["statement"] for claim in merged["clinical"]] == [
        "First claim",
        "Second claim",
    ]
    assert merged["proposed_action"] == "monitor"
    assert merged["limitations"]
    assert not supports_numbers(
        {
            "statement": "There were 1000 participants",
            "evidence": [{"quote": "There were 10 participants"}],
        }
    )
    assert supports_numbers(
        {"statement": "There were 12.5 participants", "evidence": [{"quote": "12,5"}]}
    )


def test_target_cohort_requires_source_or_assumption_and_consistent_population_range():
    base = {
        "reason": "Update",
        "expected_cohort_id": None,
        "name": "Target A",
        "assessment_date": date(2026, 1, 1),
    }
    with pytest.raises(ValueError, match="source|Source"):
        TargetCohortCreate(**base)
    estimate = {
        "assumption": "Synthetic expert estimate",
        "population": 10,
        "population_min": 9,
        "population_max": 11,
    }
    assert TargetCohortCreate(**base, **estimate).population == 10
    with pytest.raises(ValueError, match="range"):
        TargetCohortCreate(**base, **{**estimate, "population": 12})
