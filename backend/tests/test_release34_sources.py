"""Release 3.4: access notices for source hosts and reference values on the candidate card."""
import asyncio
import json
import os
import sys
from datetime import UTC, date, datetime
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from radar.normalization import ru_restrictions
from radar.normalization.ru_restrictions import annotate, restriction_for
from radar.pipeline.executor import ROOT
from radar.pipeline.reference_card import reference_card, reference_entry
from radar.schemas.sources import SourceRead, SourceRecordSummary
from radar.services.exports import ExportService

ENTRY = {
    "domains": ["blocked.example", "Sub.Provider.Example."],
    "code": "blocked_in_ru",
    "label": "Ресурс ограничен на территории РФ",
    "basis": "тестовая запись",
    "basis_url": "https://registry.example/decision",
}


@pytest.fixture
def dictionary(tmp_path, monkeypatch):
    def write(data):
        path = tmp_path / f"{uuid4().hex}.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(ru_restrictions, "DICTIONARY", path)
        ru_restrictions.load.cache_clear()
        return path

    yield write
    ru_restrictions.load.cache_clear()


def summary(url):
    return {
        "id": str(uuid4()), "source_id": str(uuid4()), "external_id": "X-1", "url": url,
        "fetched_at": "2026-01-01T00:00:00Z", "content_hash": "0" * 64,
    }


def test_domain_and_subdomain_match_by_suffix_only(dictionary):
    dictionary({"version": 1, "checked_on": "2026-12-03", "entries": [
        ENTRY,
        {"domains": ["provider.example"], "code": "provider_unavailable_from_ru", "label": "Сервис недоступен из РФ",
         "checked_on": "2026-11-01"},
    ]})
    expected = {
        "code": "blocked_in_ru", "label": "Ресурс ограничен на территории РФ", "basis": "тестовая запись",
        "basis_url": "https://registry.example/decision", "checked_on": "2026-12-03",
    }
    assert restriction_for("https://blocked.example/page?x=1") == expected
    assert restriction_for("https://API.Blocked.Example:8443/v2") == expected
    assert restriction_for("https://notblocked.example/") is None
    assert restriction_for("https://blocked.example.org/") is None
    # The most specific listed domain wins; the entry's own date overrides the file date.
    assert restriction_for("https://sub.provider.example/")["code"] == "blocked_in_ru"
    assert restriction_for("https://provider.example/") == {
        "code": "provider_unavailable_from_ru", "label": "Сервис недоступен из РФ", "basis": None,
        "basis_url": None, "checked_on": "2026-11-01",
    }
    for bad in (None, "", "not a url", "https://[broken", 42):
        assert restriction_for(bad) is None


def test_empty_missing_or_malformed_dictionary_restricts_nothing(dictionary, tmp_path):
    for content in ({"version": 1, "entries": []}, {}, "{broken", "[]",
                    {"entries": [{"domains": ["x.example"], "code": "other", "label": "?"}, "text",
                                 {"domains": ["y.example"], "code": "blocked_in_ru", "label": "нет даты"}]}):
        dictionary(content)
        assert restriction_for("https://x.example/") is None
        assert restriction_for("https://y.example/") is None
    assert restriction_for("https://x.example/", tmp_path / "absent.json") is None


def test_dictionary_is_read_once_per_file(dictionary):
    path = dictionary({"checked_on": "2026-12-03", "entries": [ENTRY]})
    assert restriction_for("https://blocked.example/")
    path.write_text(json.dumps({"entries": []}), encoding="utf-8")
    assert restriction_for("https://blocked.example/")
    ru_restrictions.load.cache_clear()
    assert restriction_for("https://blocked.example/") is None


def test_shipped_dictionary_loads_whatever_it_contains():
    data = json.loads((ROOT / "data/dictionaries/ru_restrictions.json").read_text(encoding="utf-8"))
    ru_restrictions.load.cache_clear()
    for entry in data.get("entries", []):
        for domain in entry.get("domains", []):
            found = restriction_for(f"https://www.{domain}/path")
            assert found["code"] == entry["code"] and found["label"] == entry["label"]
    assert restriction_for("https://clinicaltrials.gov/study/NCT00000001") is None


def test_schemas_derive_the_field_and_ignore_supplied_values(dictionary):
    dictionary({"checked_on": "2026-12-03", "entries": [ENTRY]})
    record = SourceRecordSummary.model_validate(summary("https://docs.blocked.example/a"))
    assert record.ru_restriction.code == "blocked_in_ru" and record.ru_restriction.checked_on == date(2026, 12, 3)
    assert record.model_dump(mode="json")["ru_restriction"]["checked_on"] == "2026-12-03"
    stale = {**summary("https://open.example/a"), "ru_restriction": record.model_dump(mode="json")["ru_restriction"]}
    assert SourceRecordSummary.model_validate(stale).ru_restriction is None
    row = SimpleNamespace(
        id=uuid4(), source_id=uuid4(), external_id="X", url="https://blocked.example/x", title=None, publisher=None,
        published_at=None, updated_at=None, fetched_at=datetime(2026, 1, 1, tzinfo=UTC), date_precision=None,
        content_hash="0" * 64,
    )
    assert SourceRecordSummary.model_validate(row).ru_restriction.label == "Ресурс ограничен на территории РФ"
    source = SourceRead(
        id=uuid4(), name="s", base_url="https://blocked.example", kind="registry", access_method="api",
        enabled=True, adapter_key="s",
    )
    assert source.ru_restriction.code == "blocked_in_ru"
    assert "ru_restriction" in SourceRead.model_json_schema()["properties"]
    assert "ru_restriction" not in SourceRead.model_json_schema().get("required", [])


def test_export_payload_and_sheets_carry_the_notice(dictionary):
    dictionary({"checked_on": "2026-12-03", "entries": [ENTRY]})
    blocked, open_ = summary("https://blocked.example/doc"), summary("https://open.example/doc")
    events = [
        {"candidate_id": "c", "event_date": "2026-01-01", "country": "US", "kind": "approved",
         "summary": "Текст", "evidence": [blocked]},
        {"candidate_id": "c", "event_date": "2026-01-02", "country": "US", "kind": "approved",
         "summary": "Текст", "evidence": [open_]},
    ]
    data = annotate({
        "run": {"status": "partial"}, "dossiers": [],
        "result": {"candidates": [{"id": "c", "name": "Кандидат", "evidence": [dict(blocked)]}], "events": events},
        "unrelated": {"url": "https://blocked.example/not-a-record"},
    })
    assert data["result"]["events"][0]["evidence"][0]["ru_restriction"]["code"] == "blocked_in_ru"
    assert data["result"]["events"][1]["evidence"][0]["ru_restriction"] is None
    assert data["result"]["candidates"][0]["evidence"][0]["ru_restriction"]["label"] == ENTRY["label"]
    assert "ru_restriction" not in data["unrelated"]
    exported = json.loads(ExportService(None).export_json({"resource_type": "run"}, data))
    assert exported["data"]["result"]["events"][0]["evidence"][0]["ru_restriction"]["checked_on"] == "2026-12-03"
    book = load_workbook(BytesIO(ExportService(None).export_xlsx({"resource_type": "run"}, data)))
    sheet = book["События"]
    assert [c.value for c in sheet[1]][-2:] == ["Источник", "Ограничение в РФ"]
    assert [sheet["G2"].value, sheet["G3"].value] == [ENTRY["label"], None]
    assert sheet["F2"].hyperlink.target == "https://blocked.example/doc"
    sources = book["Источники"]
    assert sources["D1"].value == "Ограничение в РФ"
    assert {sources["C2"].value: sources["D2"].value, sources["C3"].value: sources["D3"].value} == {
        "https://blocked.example/doc": ENTRY["label"], "https://open.example/doc": None,
    }
    dossier = load_workbook(BytesIO(ExportService(None).export_xlsx({"resource_type": "dossier"}, {
        "evidence_records": [{"id": "r", "url": "https://blocked.example/doc", "title": "Документ"}],
        "events": events, "claims": [{"source_record_id": "r", "excerpt": "цитата", "status": "unverified"}],
    })))
    assert dossier["Источники"]["J1"].value == "Ограничение в РФ"
    assert dossier["Источники"]["J2"].value == ENTRY["label"]
    assert [c.value for c in dossier["События"][1]][-1] == "Ограничение в РФ"
    assert dossier["События"]["H2"].value == ENTRY["label"] and dossier["События"]["H3"].value is None


def molecules():
    data = json.loads((ROOT / "data/dictionaries/molecules.json").read_text(encoding="utf-8"))
    return data["molecules"], data["metadata"]


def test_card_takes_only_rows_marked_found():
    entries, metadata = molecules()
    by_name = {m["name"]: reference_card(m, metadata) for m in entries}
    card = by_name["crinecerfont"]
    assert card["product_type"] == "small_molecule"
    assert card["targets"] == ["селективный антагонист рецептора CRF1"]
    assert card["mechanism_of_action"].startswith("селективный антагонист рецептора CRF1: тормозит секрецию АКТГ")
    # The developer row carries a reservation in its status, so the field stays empty.
    assert "developers" not in card
    assert by_name["atumelnant"]["developers"] == ["Crinetics Pharmaceuticals"]
    assert by_name["tildacerfont"]["targets"] == ["антагонист рецептора CRF1"]
    assert "product_type" not in by_name["palopegteriparatide"]
    for card in by_name.values():
        reference = card["technology"]["reference"]
        assert reference["source"] == "team_reference" and reference["status"] == "requires_review"
        assert reference["verification"] == "team_reference_not_independently_verified"
        assert reference["rows"] and reference["document"] == metadata["document"]


def test_card_needs_an_exact_unambiguous_name():
    entries, _ = molecules()
    assert reference_entry("Crinecerfont", entries)["name"] == "crinecerfont"
    assert reference_entry("CRENESSITY", entries) is None
    assert reference_entry("crinecerfont tablets", entries) is None
    assert reference_entry("crinecerfont", [*entries, {"name": "Crinecerfont", "aliases": []}]) is None
    assert reference_card({"name": "x", "reference": [
        {"Поле": "Тип", "Значение": "малая молекула", "Статус": "Найдено; источник слабый"},
        {"Поле": "Разработчик", "Значение": "—", "Статус": "Найдено"},
        {"Поле": "Мишень и механизм", "Значение": "неизвестно", "Статус": "Не найдено"},
    ]}) == {}


def test_release_card_and_evidence_notice_in_database():
    url = os.getenv("RADAR_CLINICAL_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set RADAR_CLINICAL_TEST_DATABASE_URL to migrated *_test DB")
    db = make_url(url).set(drivername="postgresql+psycopg")
    if not (db.database or "").endswith("_test"):
        pytest.fail("Requires dedicated *_test database")
    asyncio.run(scenario(db), loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None)


async def scenario(db):
    from test_pipeline_logic import DICT, fixture_record

    from radar.db.models import Disease, Source
    from radar.pipeline.logic import clinical_observations
    from radar.pipeline.persistence import build_release
    from radar.repositories.source_records import SourceRecordRepository
    from radar.schemas.sources import ImportRecord, ImportRequest
    from radar.services.frozen import validate_result
    from radar.services.imports import ImportService

    entries, metadata = molecules()
    engine = create_async_engine(db, hide_parameters=True)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            tx = await session.begin()
            try:
                tag = uuid4().hex
                disease = Disease(name="Test disease", name_en="test_" + tag)
                source = Source(name="pipeline_" + tag, base_url="https://example.invalid", kind="registry",
                                access_method="api", enabled=True)
                session.add_all([disease, source])
                await session.flush()
                r = fixture_record()
                r.raw_payload["protocolSection"]["armsInterventionsModule"]["interventions"][0].update(
                    name="Atumelnant", otherNames=["CRN04894"]
                )
                r.raw_payload["protocolSection"]["statusModule"]["startDateStruct"] = {
                    "date": "2024-02-01", "type": "ACTUAL",
                }
                record = ImportRecord(
                    external_id=r.external_id, url="https://example.invalid/" + r.external_id,
                    content=json.dumps(r.raw_payload), raw_payload=r.raw_payload,
                    published_at=r.published_at, updated_at=r.updated_at,
                )
                imported = await ImportService(session)._import_records_internal(
                    ImportRequest(source_id=source.id, records=[record])
                )
                rows = await SourceRecordRepository(session).get_by_ids(imported.record_ids)
                studies, events, _ = clinical_observations(rows[0], DICT, entries)
                today = datetime.now(UTC).date()
                run = SimpleNamespace(
                    disease_id=disease.id, as_of=today, period_start=date(2024, 1, 1), period_end=today,
                    parameters={"disease_dictionary": DICT, "countries": ["US"],
                                "event_kinds": ["protocol_published", "recruitment_started", "final_results"]},
                )
                result = await build_release(
                    session, run, rows, studies, events, {}, [], molecules=entries, reference_meta=metadata
                )
                validate_result(result)
                assert [e["kind"] for e in result["events"]] == [
                    "protocol_published", "recruitment_started", "final_results",
                ]
                candidate = result["candidates"][0]
                assert candidate["name"] == "atumelnant" and candidate["product_type"] == "small_molecule"
                assert candidate["developers"] == ["Crinetics Pharmaceuticals"] and candidate["targets"]
                assert candidate["technology"]["reference"]["status"] == "requires_review"
                assert result["candidate_references"] == [{
                    "candidate_id": candidate["id"], "source": "team_reference", "status": "requires_review",
                    "fields": ["developers", "mechanism_of_action", "product_type", "targets"],
                }]
                assert result["candidate_assessments"][0]["verification_status"] == "unverified"
                assert all("ru_restriction" in e for item in result["events"] for e in item["evidence"])
                plain = await build_release(session, run, rows, studies, events, {}, [])
                assert plain["candidates"][0]["targets"] is None and plain["candidate_references"] == []
            finally:
                await tx.rollback()
    finally:
        await engine.dispose()
