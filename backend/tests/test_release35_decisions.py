from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from radar.schemas.dossiers import ClaimCreate, TargetCohortCreate
from radar.services.decision_rules import (
    COMMERCIAL_BASIS,
    COMMERCIAL_FACTORS,
    RESEARCH_CONTEXT,
    RESEARCH_DIMENSIONS,
    RESEARCH_OUTCOME,
    commercial_decision,
    commercial_stale,
    research_decision,
)


def claim(path, value, status="verified"):
    return SimpleNamespace(
        field_path=path,
        value=value,
        status=status,
        source_record_id=uuid4(),
        excerpt="Synthetic record for tests",
    )


def context():
    return claim(
        RESEARCH_CONTEXT,
        {
            key: f"Синтетическое основание: {label}."
            for key, label in RESEARCH_DIMENSIONS.items()
        },
    )


def test_research_requires_scoped_evidence_and_context():
    outcome = claim(RESEARCH_OUTCOME, "supportive")
    basis = context()
    assert research_decision([outcome], []).action == "insufficient_evidence"
    assert research_decision([outcome, basis], []).action == "continue_research"
    assert (
        research_decision([outcome, basis], [], prioritize=True).action
        == "prioritize_research"
    )
    conflict = claim(RESEARCH_OUTCOME, "negative", "conflicting")
    assert (
        research_decision([outcome, basis, conflict], []).action
        == "insufficient_evidence"
    )
    negative = claim(RESEARCH_OUTCOME, "negative")
    assert research_decision([negative, basis], []).action == "deprioritize"
    registry = uuid4()
    active = research_decision([], [registry])
    assert active.action == "monitor"
    assert active.evidence_refs == [registry]


def test_commercial_option_requires_scenario_verified_factors_and_matching_basis():
    claims = [
        claim(RESEARCH_OUTCOME, "supportive"),
        context(),
        *(claim(path, "Проверенное основание.") for path in COMMERCIAL_FACTORS),
        claim(COMMERCIAL_BASIS, "consider_licensing"),
    ]
    research = research_decision(claims, [])
    scenario = SimpleNamespace(inputs={"mode": "forecast"})
    assert (
        commercial_decision(claims, research, None, "consider_licensing").action
        == "insufficient_data"
    )
    assert commercial_decision(claims, research, scenario).action == "defer"
    assert (
        commercial_decision(claims, research, scenario, "consider_manufacturing").action
        == "defer"
    )
    licensed = commercial_decision(claims, research, scenario, "consider_licensing")
    assert licensed.action == "consider_licensing"
    assert len(licensed.evidence_refs) == 5
    assert "прогнозных допущениях" in licensed.limitations[-1]


def test_staleness_uses_cohort_and_specific_scenario_identity():
    cohort, version, newer = uuid4(), uuid4(), uuid4()
    assessment = SimpleNamespace(cohort_id=cohort, scenario_kind="base")
    assert not commercial_stale(None, version, cohort, {"base": newer})
    assert not commercial_stale(
        assessment, version, cohort, {"base": version, "low": newer}
    )
    assert commercial_stale(assessment, version, cohort, {"base": newer})
    assert commercial_stale(assessment, version, uuid4(), {"base": version})
    assert commercial_stale(assessment, None, cohort, {"base": version})


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"population_min": 8000, "population_max": 12000}, "POPULATION_MIN_ORDER"),
        ({"population_max": 900}, "POPULATION_MAX_ORDER"),
        ({"age_min": 18, "age_max": 10}, "AGE_ORDER"),
    ],
)
def test_cohort_errors_share_structured_codes(changes, code):
    payload = {
        "name": "Тест",
        "reason": "Тест",
        "assessment_date": "2026-01-01",
        "assumption": "Тест",
        "population_assumption": "Тест",
        "expected_cohort_id": None,
        "population": 1000,
        "population_min": 800,
        "population_max": 1200,
    }
    with pytest.raises(ValidationError) as error:
        TargetCohortCreate.model_validate(payload | changes)
    assert error.value.errors()[0]["type"] == code


def test_claim_requires_quote_without_treating_false_as_missing():
    base = {
        "field_path": "comparability.control_group",
        "value": False,
        "source_record_id": uuid4(),
        "status": "verified",
        "reason": "Тест",
    }
    with pytest.raises(ValidationError) as error:
        ClaimCreate.model_validate(base)
    assert error.value.errors()[0]["type"] == "CLAIM_QUOTE"
    assert (
        ClaimCreate.model_validate(base | {"excerpt": "Точная цитата."}).value is False
    )


@pytest.mark.parametrize(
    ("plan", "code", "index"),
    [
        ([1, 0, *[0] * 10], "BEFORE_LAUNCH", 0),
        ([0, 13, *[0] * 10], "PLAN_LIMIT", 1),
    ],
)
def test_manual_plan_refuses_invalid_months_without_touching_calculator(
    plan, code, index
):
    from decimal import Decimal

    from radar.core.exceptions.market import InvalidMarketInputsError
    from radar.services.market import validate_manual_plan

    inputs = SimpleNamespace(
        population=1000,
        eligibility_share=Decimal("0.1"),
        access_share=Decimal("0.6"),
        uptake_share=Decimal("0.2"),
        launch_month=2,
        monthly_new_patients=plan,
    )
    with pytest.raises(InvalidMarketInputsError) as error:
        validate_manual_plan(inputs)
    field = error.value.details["fields"][0]
    assert field["field"] == ["body", "inputs", "monthly_new_patients", index]
    assert field["code"] == code
    if code == "PLAN_LIMIT":
        assert field["parameters"] == {"limit": 12}


def test_api_keeps_nested_paths_and_limits_but_omits_raw_values():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from radar.api.exception_handlers import register_exception_handlers
    from radar.schemas.market import CalculateRequest

    app = FastAPI()
    register_exception_handlers(app)

    @app.post("/market")
    def endpoint(payload: CalculateRequest):
        return payload

    response = TestClient(app).post(
        "/market",
        json={
            "dossier_id": str(uuid4()),
            "kind": "base",
            "inputs": {
                "population": 1000,
                "eligibility_share": 1.3,
                "access_share": 1,
                "uptake_share": 0.2,
                "monthly_dropout_share": 0,
                "launch_year": 2028,
                "launch_month": 2,
                "daily_dose": 0,
                "package_amount": 60,
                "dose_unit": "mg",
                "net_price": -1,
                "currency": "RUB",
                "monthly_new_patients": [0] * 12,
                "parameter_evidence": {
                    "net_price": {
                        "responsible": "SECRET-FIXTURE",
                        "unit": "RUB",
                        "date": "2026-01-01",
                        "range": "1000",
                    }
                },
            },
        },
    )
    assert response.status_code == 422
    assert "SECRET-FIXTURE" not in response.text
    fields = {
        tuple(item["field"]): item["code"]
        for item in response.json()["details"]["fields"]
    }
    assert fields["body", "inputs", "eligibility_share"] == "MAX_VALUE"
    assert fields["body", "inputs", "daily_dose"] == "GREATER_THAN"
    assert fields["body", "inputs", "net_price"] == "MIN_VALUE"
    assert (
        fields["body", "inputs", "parameter_evidence", "net_price", "assumption"]
        == "PARAMETER_BASIS"
    )


def test_xlsx_preserves_both_levels_and_the_frozen_source_link():
    from openpyxl import Workbook

    from radar.services.export_report import decision_report

    source = uuid4()
    record = claim(RESEARCH_OUTCOME, "active")
    record.source_record_id = source
    research = research_decision([record], [])
    commercial = commercial_decision([], research, None)
    book = Workbook()
    decision_report(
        book,
        [
            {
                "content": {"passport": {"name": "Учебная молекула"}},
                "evidence_records": [
                    {
                        "id": str(source),
                        "title": "Учебный источник",
                        "url": "https://example.test/record",
                    }
                ],
                "recommendations": [
                    {
                        "commercial_stale": True,
                        "created_at": "2026-01-01T00:00:00Z",
                        "author": "fixture",
                        "assessment": {
                            "version": 1,
                            "review_status": "preliminary",
                            "rules_version": "3.5.0",
                            "research": research.model_dump(mode="json"),
                            "commercial": commercial.model_dump(mode="json"),
                            "reason": "Синтетическая выгрузка",
                        },
                    }
                ],
            }
        ],
    )
    sheet = book["Оценки исследований и рынка"]
    assert sheet["E2"].value == "Научная"
    assert sheet["P2"].hyperlink.target == "https://example.test/record"
    assert sheet["E3"].value == "Коммерческая"
    assert sheet["H3"].value == "Требует пересмотра"
