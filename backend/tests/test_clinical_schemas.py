from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from radar.schemas.candidates import CandidateDetail
from radar.schemas.diseases import (
    DiseaseAlias,
    DiseaseRead,
    DiseaseRelatedTerm,
    DiseaseUpdate,
)
from radar.schemas.runs import SourceRunRead
from radar.schemas.studies import StudyDesign, StudyRead, StudyResultRead

FIXTURE_ID = UUID(int=1)


def test_old_disease_alias_and_patch_keep_additive_defaults() -> None:
    disease = DiseaseRead(
        id=FIXTURE_ID,
        version=1,
        name="Condition A",
        name_en="Condition A",
        aliases=[{"name": "Term A", "language": "en"}],
    )
    assert disease.aliases[0].kind == "synonym"
    assert disease.aliases[0].verified is False
    assert disease.aliases[0].requires_review is True
    assert disease.related_terms == []
    assert "related_terms" not in DiseaseUpdate(
        expected_version=1, name="Renamed"
    ).model_dump(exclude_unset=True)
    clear = DiseaseUpdate(expected_version=1, related_terms=[])
    assert clear.model_dump(exclude_unset=True)["related_terms"] == []

    with pytest.raises(ValidationError, match="related_terms"):
        DiseaseUpdate(expected_version=1, related_terms=None)


def test_verified_terms_require_evidence_but_can_still_require_review() -> None:
    with pytest.raises(ValidationError, match="requires an evidence source"):
        DiseaseAlias(name="Term A", language="en", verified=True)
    term = DiseaseRelatedTerm(
        name="Term A",
        kind="other",
        relation="related_term",
        verified=True,
        source_record_id=FIXTURE_ID,
    )
    assert term.requires_review is True
    assert term.model_dump(mode="json")["source_record_id"] == str(FIXTURE_ID)

    with pytest.raises(ValidationError, match="relation"):
        DiseaseRelatedTerm(name="Term A", kind="other", relation="  ")
    with pytest.raises(ValidationError, match="source_url"):
        DiseaseAlias(name="Term A", language="en", source_url="invalid")


def candidate_data() -> dict[str, Any]:
    return {
        "id": FIXTURE_ID,
        "name": "Candidate A",
        "product_type": "other",
        "aliases": [{"alias": "Local term", "kind": "local_name"}],
        "event_count": 0,
        "phases": [],
        "disease_ids": [],
        "study_ids": [],
        "evidence": [],
        "events": [],
    }


def test_candidates_keep_distinct_products_and_classification_codes() -> None:
    candidate = CandidateDetail.model_validate(candidate_data())
    assert candidate.products == candidate.classification_codes == []

    candidate = CandidateDetail.model_validate(
        {
            **candidate_data(),
            "products": [
                {"key": "form-a", "name": "Form A"},
                {
                    "key": "form-b",
                    "name": "Form B",
                    "verified": True,
                    "source_url": "https://example.test/record",
                },
            ],
            "classification_codes": [
                {"system": "example", "code": "001", "product_key": key}
                for key in ("form-a", "form-b")
            ],
        }
    )
    assert [product.key for product in candidate.products] == ["form-a", "form-b"]
    assert candidate.model_dump(mode="json")["products"][1]["source_url"] == (
        "https://example.test/record"
    )


@pytest.mark.parametrize(
    ("field", "values", "error"),
    [
        (
            "products",
            [{"key": "same", "name": "A"}, {"key": "same", "name": "B"}],
            "Product keys must be unique",
        ),
        (
            "classification_codes",
            [{"system": "example", "code": "001"}] * 2,
            "Classification codes must be unique",
        ),
        (
            "products",
            [{"key": "form", "name": "Form", "verified": True}],
            "requires an evidence source",
        ),
        (
            "products",
            [{"key": "form", "name": "Form", "unexpected": True}],
            "Extra inputs are not permitted",
        ),
    ],
)
def test_candidate_rejects_invalid_elements(
    field: str, values: list[dict[str, Any]], error: str
) -> None:
    with pytest.raises(ValidationError, match=error):
        CandidateDetail.model_validate({**candidate_data(), field: values})


def test_study_reads_old_design_without_marking_interventions_for_replacement() -> None:
    legacy = {
        "date_precision": {"start_date": "month"},
        "registry_detail": {"old": True},
    }
    study = StudyRead.model_validate(
        {
            "id": FIXTURE_ID,
            "design": legacy,
            "identifiers": [],
            "candidates": [{"candidate_id": FIXTURE_ID, "role": "unknown"}],
            "disease_ids": [],
        }
    )
    assert study.design is not None
    assert study.design.interventions == []
    assert study.design.model_dump(mode="json", exclude_unset=True) == legacy
    assert StudyDesign(interventions=[]).model_dump(exclude_unset=True) == {
        "interventions": []
    }


def test_study_accepts_typed_design_without_results() -> None:
    design = StudyDesign.model_validate(
        {
            "arms": [{"key": "group-a", "name": "Group A"}],
            "interventions": [
                {
                    "candidate_id": FIXTURE_ID,
                    "name": "Intervention A",
                    "therapy_type": "other",
                    "role": "unknown",
                    "arm_keys": ["group-a"],
                }
            ],
            "endpoints": [
                {
                    "key": "endpoint-a",
                    "name": "Synthetic endpoint",
                    "type": "exploratory",
                    "tags": [],
                    "source_record_id": FIXTURE_ID,
                }
            ],
            "status_observations": [
                {
                    "source_record_id": FIXTURE_ID,
                    "scope": "study",
                    "result_status": "not_published",
                    "verified_at": "2026-01-01",
                }
            ],
        }
    )
    serialized = design.model_dump(mode="json")
    assert serialized["endpoints"][0]["source_record_id"] == str(FIXTURE_ID)
    assert serialized["status_observations"][0]["verified_at"] == "2026-01-01"


@pytest.mark.parametrize(
    ("payload", "error"),
    [
        (
            {"arms": [{"key": "a", "name": "A"}, {"key": "a", "name": "B"}]},
            "Study arm keys must be unique",
        ),
        (
            {
                "endpoints": [
                    {
                        "key": "reused",
                        "name": "Endpoint",
                        "type": "primary",
                        "source_record_id": FIXTURE_ID,
                        "tags": [],
                    }
                ]
                * 2
            },
            "Study endpoint keys must be unique",
        ),
        ({"enrollment_type": "estimated"}, "enrollment_type"),
        (
            {"arms": [{"key": "a", "name": "A", "unknown": True}]},
            "Extra inputs are not permitted",
        ),
    ],
)
def test_study_design_rejects_invalid_new_fields(
    payload: dict[str, Any], error: str
) -> None:
    with pytest.raises(ValidationError, match=error):
        StudyDesign.model_validate(payload)


def test_read_result_keeps_legacy_enum_and_accepts_publication_fields() -> None:
    old = {
        "id": FIXTURE_ID,
        "study_id": FIXTURE_ID,
        "source_record_id": FIXTURE_ID,
        "endpoint": "Endpoint A",
        "endpoint_type": "safety",
        "arm": "Group A",
    }
    assert StudyResultRead.model_validate(old).published_at is None
    assert StudyResultRead.model_validate(old).endpoint_key is None
    read = StudyResultRead.model_validate(
        {
            **old,
            "endpoint_type": "exploratory",
            "endpoint_key": "endpoint-a",
            "published_at": "2026-01-01T08:00:00Z",
        }
    )
    assert read.model_dump(mode="json")["published_at"] == "2026-01-01T08:00:00Z"
    with pytest.raises(ValidationError, match="Unit required for numeric value"):
        StudyResultRead.model_validate({**old, "value": 0})


def source_run_data() -> dict[str, Any]:
    return {
        "id": FIXTURE_ID,
        "run_id": FIXTURE_ID,
        "source_id": FIXTURE_ID,
        "status": "completed",
        "method": "api",
        "records_count": 2,
    }


def test_source_run_keeps_existing_details_and_distinguishes_search_outcomes() -> None:
    read = SourceRunRead.model_validate(
        {
            **source_run_data(),
            "details": {
                "legacy_counter": 2,
                "queries": [
                    {"query": "Query A", "status": "found", "records_count": 2},
                    {"query": "Query B", "status": "no_matches", "records_count": 0},
                    {
                        "query": "Query C",
                        "status": "unavailable",
                        "records_count": None,
                    },
                    {"query": "Query D", "status": "not_checked"},
                ],
            },
        }
    )
    details = read.model_dump(mode="json")["details"]
    assert details["legacy_counter"] == 2
    assert [entry["records_count"] for entry in details["queries"]] == [
        2,
        0,
        None,
        None,
    ]
    assert SourceRunRead.model_validate(source_run_data()).details is None


@pytest.mark.parametrize(
    ("status", "records_count"),
    [("found", 0), ("no_matches", None), ("unavailable", 0), ("not_checked", 1)],
)
def test_search_query_status_requires_consistent_counts(
    status: str, records_count: int | None
) -> None:
    with pytest.raises(ValidationError, match="records? count"):
        SourceRunRead.model_validate(
            {
                **source_run_data(),
                "details": {
                    "queries": [
                        {
                            "query": "Query A",
                            "status": status,
                            "records_count": records_count,
                        }
                    ]
                },
            }
        )
