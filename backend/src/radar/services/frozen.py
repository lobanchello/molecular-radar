"""Frozen payload format, shared by future pipeline and historical reads."""

from radar.schemas.candidates import CandidateDetail
from radar.schemas.dossiers import AlternativeRead, PatentRead
from radar.schemas.events import EventRead
from radar.schemas.studies import CohortRead, StudyRead, StudyResultRead

from ._common import items, require_valid

SCHEMAS = {
    "candidates": CandidateDetail,
    "events": EventRead,
    "studies": StudyRead,
    "cohorts": CohortRead,
    "study_results": StudyResultRead,
    "patents": PatentRead,
    "alternatives": AlternativeRead,
}


def validate_result(result, *, as_of=None):
    for key, schema in SCHEMAS.items():
        rows = items(result, key)
        ids = set()
        for row in rows:
            # Patents may have additional candidate_ids and alternatives may have dossier linkage.
            clean = {k: v for k, v in row.items() if k in schema.model_fields}
            parsed = schema.model_validate(clean)
            require_valid(parsed.id not in ids, f"Duplicate ID in {key}.")
            ids.add(parsed.id)
            if as_of is not None:
                publication = getattr(parsed, "publication_date", None)
                timestamp = getattr(parsed, "published_at", None)
                if timestamp is not None:
                    publication = timestamp.date()
                require_valid(
                    publication is None or publication <= as_of,
                    "Publication is later than snapshot date.",
                )


def project(schema, row):
    return {k: v for k, v in row.items() if k in schema.model_fields}
