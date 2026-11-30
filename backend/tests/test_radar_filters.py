from datetime import date
from decimal import Decimal
from uuid import UUID

from radar.services.radar_filters import candidate_matches, event_matches


def fixture():
    c = {"id": "c", "study_ids": ["s"], "phases": ["I/II"]}
    e = {
        "id": "e",
        "study_id": "s",
        "date_precision": "month",
        "event_date": "2025-02-01",
        "evidence": [{"source_id": str(UUID(int=1))}],
    }
    r = {
        "studies": [{"id": "s", "phase_tags": ["I", "II"], "status": "recruiting"}],
        "cohorts": [{"study_id": "s", "age_min": "18", "age_max": "65"}],
        "study_results": [{"study_id": "s"}],
    }
    return r, c, e


def test_candidate_filters_use_linked_study():
    r, c, _ = fixture()
    assert candidate_matches(
        r,
        c,
        phase=["II"],
        study_status="recruiting",
        has_results=True,
        age_min=Decimal(60),
    )
    assert not candidate_matches(r, c, phase=["III"])
    assert not candidate_matches(r, c, age_min=Decimal(66))
    assert not candidate_matches(r, c, has_results=False)


def test_unknown_not_false():
    r, c, _ = fixture()
    r["study_results"] = []
    assert not candidate_matches(r, c, has_results=False)
    assert not candidate_matches(r, c, action="monitor")
    r["candidate_assessments"] = [
        {"candidate_id": "c", "has_results": False, "action": "monitor"}
    ]
    assert candidate_matches(r, c, has_results=False, action="monitor")


def test_unknown_age_bound_not_infinite():
    r, c, _ = fixture()
    r["cohorts"][0]["age_max"] = None
    assert not candidate_matches(r, c, age_min=Decimal(20))


def test_event_source_phase_and_partial_dates():
    r, _, e = fixture()
    assert event_matches(
        r,
        e,
        source_id=UUID(int=1),
        phase=["II"],
        study_status="recruiting",
        date_from=date(2025, 2, 20),
    )
    assert not event_matches(r, e, source_id=UUID(int=2))
    assert not event_matches(r, e, date_from=date(2025, 3, 1))
    assert not event_matches(r, e, date_precision="day")
    e["date_precision"] = "unknown"
    assert not event_matches(r, e, date_to=date(2025, 12, 31))
