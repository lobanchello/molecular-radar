"""Pure filtering over a single frozen release; no live table lookups."""

from calendar import monthrange
from datetime import date
from decimal import Decimal
from typing import Any


def _phase_set(value):
    if not value:
        return set()
    return {value} if isinstance(value, str) else set(value)


def _matches(value, expected):
    return expected is None or (value is not None and str(value) == str(expected))


def _candidate_studies(result, candidate):
    ids = {str(x) for x in candidate.get("study_ids", [])}
    return [
        s
        for s in result.get("studies", [])
        if str(s["id"]) in ids
        or any(
            str(c["candidate_id"]) == str(candidate["id"])
            for c in s.get("candidates", [])
        )
    ]


def _has_overlap(cohort, low, high):
    # A missing bound is unknown, not infinity.
    if low is not None:
        maximum = cohort.get("age_max")
        if maximum is None or Decimal(str(maximum)) < low:
            return False
    if high is not None:
        minimum = cohort.get("age_min")
        if minimum is None or Decimal(str(minimum)) > high:
            return False
    return True


def candidate_matches(
    result: dict[str, Any],
    row: dict[str, Any],
    *,
    phase=None,
    study_status=None,
    has_results=None,
    age_min=None,
    age_max=None,
    verification_status=None,
    action=None,
    patent_status=None,
) -> bool:
    studies = _candidate_studies(result, row)
    phases = set(row.get("phases") or [])
    for s in studies:
        phases.update(s.get("phase_tags") or [])
    if phase and not (_phase_set(phase) & phases):
        return False
    if study_status is not None and not any(
        s.get("status") == study_status for s in studies
    ):
        return False
    study_ids = {str(s["id"]) for s in studies}
    # Optional immutable assessment, produced by a later pipeline. Unknown is never false.
    assessment = next(
        (
            a
            for a in result.get("candidate_assessments", [])
            if str(a.get("candidate_id")) == str(row["id"])
        ),
        {},
    )
    if has_results is not None:
        actual = (
            True
            if any(
                str(x.get("study_id")) in study_ids
                for x in result.get("study_results", [])
            )
            else assessment.get("has_results")
        )
        if actual is not has_results:
            return False
    if age_min is not None or age_max is not None:
        if not any(
            str(c.get("study_id")) in study_ids and _has_overlap(c, age_min, age_max)
            for c in result.get("cohorts", [])
        ):
            return False
    for key, expected in (
        ("verification_status", verification_status),
        ("action", action),
        ("patent_status", patent_status),
    ):
        if expected is not None and assessment.get(key) != expected:
            return False
    return True


def _date_bounds(value, precision):
    if not value or precision not in {"day", "month", "year"}:
        return None
    # Accept dates serialized according to the schema, including partial precision.
    text = str(value)
    d = date.fromisoformat(
        text if len(text) == 10 else text + ("-01" if len(text) == 7 else "-01-01")
    )
    if precision == "day":
        return d, d
    if precision == "month":
        return d.replace(day=1), d.replace(day=monthrange(d.year, d.month)[1])
    return date(d.year, 1, 1), date(d.year, 12, 31)


def event_matches(
    result: dict[str, Any],
    row: dict[str, Any],
    *,
    source_id=None,
    phase=None,
    study_status=None,
    date_from=None,
    date_to=None,
    date_precision=None,
) -> bool:
    if not _matches(row.get("date_precision"), date_precision):
        return False
    if source_id is not None and not any(
        _matches(e.get("source_id"), source_id) for e in row.get("evidence", [])
    ):
        return False
    if phase or study_status is not None:
        study_id = row.get("study_id")
        study = next(
            (
                s
                for s in result.get("studies", [])
                if study_id is not None and str(s["id"]) == str(study_id)
            ),
            None,
        )
        if study is None:
            return False
        if phase and not (_phase_set(phase) & set(study.get("phase_tags") or [])):
            return False
        if not _matches(study.get("status"), study_status):
            return False
    if date_from is not None or date_to is not None:
        bounds = _date_bounds(row.get("event_date"), row.get("date_precision"))
        if bounds is None:
            return False
        start, end = bounds
        if (date_from is not None and end < date_from) or (
            date_to is not None and start > date_to
        ):
            return False
    return True
