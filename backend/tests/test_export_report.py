from io import BytesIO

from openpyxl import load_workbook

from radar.market.calculator import FORMULA_VERSION
from radar.services.exports import ExportService


def workbook_for(resource, data):
    content = ExportService(None).export_xlsx({"resource_type": resource}, data)
    return load_workbook(BytesIO(content))


def test_dossier_is_readable_without_executing_untrusted_cells():
    excerpt = "=Записанный текст" + "о" * 31000
    workbook = workbook_for(
        "dossier",
        {
            "status": "reviewed",
            "version": 1,
            "content": {"passport": {"name": "=Условный кандидат"}},
            "claims": [
                {"source_record_id": "record", "excerpt": excerpt, "status": "verified"}
            ],
            "evidence_records": [
                {
                    "id": "record",
                    "url": "https://example.invalid/source",
                    "title": "Документ",
                },
                {
                    "id": "other",
                    "url": "file:///etc/passwd",
                    "title": "Недопустимая ссылка",
                },
            ],
        },
    )
    assert workbook.active.title == "Резюме"
    assert workbook["Сохранённые данные"].sheet_state == "hidden"
    assert {
        "Резюме",
        "Паспорт молекулы",
        "Исследования",
        "События",
        "Российский рынок",
        "Патенты и технология",
        "Экономическая модель",
        "Сценарии",
        "Источники",
    } <= set(workbook.sheetnames)
    assert workbook["Исследования"]["A2"].value == "Недостаточно данных"
    assert workbook["Паспорт молекулы"]["B2"].data_type == "s"
    sources = workbook["Источники"]
    assert sources["D2"].hyperlink.target == "https://example.invalid/source"
    assert sources["D4"].hyperlink is None
    assert sources["G2"].data_type == sources["G3"].data_type == "s"
    assert sources["G2"].value + sources["G3"].value == excerpt


def test_economic_dossier_uses_editable_parameters_and_calendar_formulas():
    inputs = {
        "population": 200,
        "eligibility_share": ".4",
        "access_share": ".5",
        "uptake_share": ".4",
        "monthly_dropout_share": ".2",
        "launch_year": 2026,
        "launch_month": 11,
        "daily_dose": 1,
        "package_amount": 30,
        "net_price": 300,
        "dose_unit": "mg",
        "monthly_new_patients": [0] * 10 + [10, 10],
    }
    scenario = {
        "kind": "base",
        "inputs": inputs,
        "formula_version": FORMULA_VERSION,
        "results": {"annual_packs": "24.4666666667", "annual_revenue": "7340.00"},
    }
    workbook = workbook_for("dossier", {"market_scenarios": [scenario]})
    model = workbook["Экономическая модель"]
    assert model["B7"].value == 2026
    assert "MOD($B$7,400)" in model["K17"].value
    assert "SUM(I16:I27)" in model["I28"].value
    assert 'LEN(TRIM($B$30))>0' in model["I28"].value
    assert workbook["Сценарии"]["E2"].value == 7340


def test_comparison_report_preserves_candidate_and_event_differences():
    workbook = workbook_for(
        "comparison",
        {
            "added_candidates": [
                {"name": "=Candidate", "product_type": "drug", "phases": []}
            ],
            "removed_candidates": [],
            "added_events": [],
            "removed_events": [],
            "changed_events": [
                {
                    "before": {"kind": "study", "summary": "Старое заключение"},
                    "after": {"kind": "study", "summary": "Новое заключение"},
                }
            ],
            "coverage_changes": [],
            "limitations": ["Источники доступны частично"],
        },
    )
    assert workbook["Кандидаты"]["B2"].data_type == "s"
    assert workbook["Кандидаты"]["B2"].value == "=Candidate"
    assert workbook["События"]["E2"].value == "Старое заключение"
    assert workbook["События"]["E3"].value == "Новое заключение"
    assert workbook["Резюме"]["B5"].value == "Источники доступны частично"


def test_missing_scenario_has_blank_editable_model_not_zero_forecast():
    workbook = workbook_for("dossier", {})
    model = workbook["Экономическая модель"]
    assert model["B2"].value is None
    assert model["B16"].value is None
    assert model["I28"].value.startswith("=IFERROR(IF(AND(COUNT(")
    assert "LEN(TRIM($B$30))>0" in model["I28"].value
    assert '""' in model["I28"].value
    assert "ЧЕРНОВИК" in model["B29"].value
    assert "Обоснование параметров" in workbook.sheetnames


def test_market_export_contains_all_three_calculations_and_evidence():
    from copy import deepcopy
    from radar.services.exports import economic_source_ids
    from uuid import uuid4

    rid = str(uuid4())
    inputs = {
        "population": 100, "eligibility_share": ".5", "access_share": ".8",
        "uptake_share": ".2", "monthly_dropout_share": "0", "launch_year": 2027,
        "launch_month": 1, "daily_dose": 1, "package_amount": 30, "net_price": 300,
        "monthly_new_patients": [8] + [0] * 11, "dose_unit": "mg",
        "parameter_evidence": {"net_price": {"source_record_id": rid, "unit": "RUB",
                                             "assumption": "Test input", "date": "2026-01-01"}},
    }
    scenarios = [{"kind": kind, "version": 1, "inputs": deepcopy(inputs),
                  "formula_version": FORMULA_VERSION,
                  "results": {"annual_packs": "10", "annual_revenue": "3000"}}
                 for kind in ("low", "base", "high")]
    workbook = workbook_for("dossier", {"market_scenarios": scenarios})
    assert {"Экономическая модель", "Модель — пессимистичная",
            "Модель — оптимистичная", "Обоснование параметров"} <= set(workbook.sheetnames)
    assert workbook["Обоснование параметров"]["H2"].value == rid
    assert set(economic_source_ids(scenarios)) == {rid}


def test_scraped_xml_control_characters_do_not_break_export():
    workbook = workbook_for("dossier", {
        "content": {"passport": {"name": "Source\x00 name"}},
    })
    assert "Source" in workbook["Паспорт молекулы"]["B2"].value
    assert any("\ufffd" in str(cell.value) for row in workbook["Сохранённые данные"] for cell in row)


def test_report_preserves_russian_analyst_claims_and_source_url():
    workbook = workbook_for("dossier", {
        "claims": [{"field_path": "russian_alternatives.ai_analysis.demand.item_1",
                    "value": "Test claim", "excerpt": "Test quote",
                    "status": "unverified", "source_record_id": "record"}],
        "evidence_records": [{"id": "record", "url": "https://example.invalid/source"}],
    })
    sheet = workbook["Аналитические выводы"]
    assert sheet["A2"].value == "Россия"
    assert sheet["C2"].value == "Test claim"
    assert sheet["G2"].hyperlink.target == "https://example.invalid/source"
