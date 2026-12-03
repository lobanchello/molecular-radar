from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

from radar.pipeline.discovery import local_discovery_queue, finish_local_document


def test_local_discovery_prioritizes_recent_relevant_documents():
    run = SimpleNamespace(period_start=date(2026, 11, 3), period_end=date(2026, 12, 3), as_of=date(2026, 12, 3))
    def row(content, when):
        return SimpleNamespace(id=uuid4(), content=content, published_at=when,
                               updated_at=None, fetched_at=when)
    old = row("Example disease trial", datetime(2026, 1, 1, tzinfo=UTC))
    recent = row("Example disease results", datetime(2026, 11, 25, tzinfo=UTC))
    irrelevant = row("Other condition", datetime(2026, 12, 1, tzinfo=UTC))
    future = row("Example disease results", datetime(2026, 12, 4, tzinfo=UTC))
    ids, total = local_discovery_queue([old, recent, irrelevant, future],
        {"name_en": "Example disease", "aliases": []}, run, limit=1)
    assert ids == [str(recent.id)]
    assert total == 2


def test_local_queue_progress_distinguishes_failure():
    state = {"pending": ["a", "b"], "step": "local_extract"}
    finish_local_document(state)
    assert state["local_checked"] == 1
    finish_local_document(state, failed=True)
    assert state["local_failed"] == 1
    assert state["step"] == "done"


def test_gap_domains_keep_international_and_selected_regions():
    from radar.pipeline.source_policy import gap_domains, domain_matches
    domains = gap_domains(["CN", "JP"])
    assert "clinicaltrials.gov" in domains
    assert "cnki.net" in domains
    assert "pmda.go.jp" in domains
    assert not any(domain_matches(d, "fda.gov") for d in domains)
    assert "zakupki.gov.ru" not in domains
    assert "zakupki.gov.ru" in gap_domains(["CN", "JP"], russian=True)
