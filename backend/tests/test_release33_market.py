import asyncio
import os
import shutil
import subprocess
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from radar.core.exceptions.market import InvalidMarketInputsError
from radar.market.calculator import calculate
from radar.market.scenario_builder import (
    build_scenarios,
    sensitivity,
    with_uniform_plan,
)
from radar.schemas.market import ParameterEvidence
from radar.services.exports import ExportService
from radar.services.market import MarketService
from test_market_calculator import inputs


def documented_inputs(**updates):
    raw = inputs()
    evidence = {
        key: ParameterEvidence(
            date=date(2025, 1, 1),
            unit="mg" if key in {"daily_dose", "package_amount"} else "unit",
            assumption="Test fixture",
            responsible="test",
            range="fixed",
            denominator="defined population" if key.endswith("_share") else None,
            geography="RU",
            origin="user_verified",
            confirmed=True,
        )
        for key in type(raw).model_fields.keys()
        - {"mode", "currency", "parameter_evidence"}
    }
    return inputs(parameter_evidence=evidence, **updates)


def validate(model):
    service = MarketService(None)
    service.snapshots = SimpleNamespace(contains_record=AsyncMock(return_value=True))
    cohort_id, disease_id = uuid4(), uuid4()
    dossier = SimpleNamespace(
        cohort_id=cohort_id,
        disease_id=disease_id,
        snapshot_id=uuid4(),
        content={
            "target_cohort": {
                "kind": "russian_target",
                "id": cohort_id,
                "disease_id": disease_id,
            }
        },
    )
    asyncio.run(service._validate_inputs(dossier, model))


def test_evidence_mode_requires_review_and_russian_price():
    model = documented_inputs(mode="evidence")
    validate(model)
    model.parameter_evidence["net_price"].geography = "US"
    with pytest.raises(InvalidMarketInputsError, match="net_price"):
        validate(model)
    model.parameter_evidence["net_price"].geography = "RU"
    model.parameter_evidence["net_price"].origin = "price_reference"
    with pytest.raises(InvalidMarketInputsError, match="net_price"):
        validate(model)


def test_ai_assumption_requires_confirmation_even_in_forecast_mode():
    model = documented_inputs()
    model.parameter_evidence["uptake_share"].origin = "ai"
    model.parameter_evidence["uptake_share"].confirmed = False
    with pytest.raises(InvalidMarketInputsError, match="AI assumption"):
        validate(model)
    model.parameter_evidence["uptake_share"].confirmed = True
    validate(model)


def test_three_scenarios_keep_base_and_apply_explicit_assumptions():
    model = documented_inputs()
    model.parameter_evidence["net_price"].range = {"min": "50", "max": "200"}
    model.parameter_evidence["monthly_dropout_share"].range = ["0.1", "0.5"]
    variants = build_scenarios(model)
    assert [variants[k].net_price for k in variants] == [50, 100, 200]
    assert [variants[k].monthly_dropout_share for k in variants] == [
        Decimal(".5"),
        Decimal(".25"),
        Decimal(".1"),
    ]
    assert len({v.daily_dose for v in variants.values()}) == 1
    assert all(v.monthly_new_patients[0] == 0 for v in variants.values())
    impacts = sensitivity(variants["base"])
    assert {row["parameter"] for row in impacts} == {
        "population",
        "net_price",
        "access_share",
        "uptake_share",
        "daily_dose",
        "monthly_dropout_share",
        "launch_month",
    }
    assert [abs(Decimal(row["delta"])) for row in impacts] == sorted(
        (abs(Decimal(row["delta"])) for row in impacts),
        reverse=True,
    )


@pytest.mark.parametrize(("year", "auto"), [(1900, False), (2000, True), (2028, True)])
def test_xlsx_recalculation_matches_backend(tmp_path, year, auto):
    soffice = shutil.which("soffice")
    if not soffice:
        pytest.skip("Install LibreOffice Calc to check recalculated XLSX values")
    model = documented_inputs(
        launch_year=year, eligibility_share="0.58", net_price="120.23"
    )
    if auto:
        model = with_uniform_plan(model)
    calculation = calculate(model)
    saved = {
        "inputs": model.model_dump(mode="json"),
        "kind": "base",
        "version": 1,
        **calculation.model_dump(mode="json"),
    }
    source = tmp_path / "report.xlsx"
    source.write_bytes(
        ExportService(None).export_xlsx({"resource_type": "market_scenario"}, saved)
    )
    directory = tmp_path / "recalculated"
    directory.mkdir()
    subprocess.run(
        [
            soffice,
            f"-env:UserInstallation={(tmp_path / 'profile').as_uri()}",
            "--headless",
            "--convert-to",
            "xlsx:Calc MS Excel 2007 XML",
            "--outdir",
            str(directory),
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=60,
        env={
            **os.environ,
            "XDG_CACHE_HOME": os.environ.get("XDG_CACHE_HOME", str(tmp_path / "cache")),
        },
    )
    sheet = load_workbook(directory / source.name, data_only=True).active
    assert sheet["B12"].value == calculation.results.eligible
    assert sheet["B13"].value == calculation.results.accessible
    for month in calculation.results.months:
        row = 15 + month.month
        assert sheet[f"D{row}"].value == month.new
        assert sheet[f"G{row}"].value == month.patient_days
        assert sheet[f"H{row}"].value == pytest.approx(float(month.packs))
        assert Decimal(str(sheet[f"I{row}"].value)) == month.revenue
    assert sheet["J28"].value == calculation.results.unique_patients
    assert Decimal(str(sheet["I28"].value)) == calculation.results.annual_revenue
