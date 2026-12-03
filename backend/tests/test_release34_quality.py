"""Release 3.4: in-release quality check and the keyless demonstration manifest."""
import json
import sys
from datetime import UTC, date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_pipeline_logic import DICT, fixture_record

from radar.core.config import settings
from radar.pipeline import executor as executor_module
from radar.pipeline.benchmark import (
    evaluate,
    key,
    load_benchmark,
    release_quality,
    run_scope,
)
from radar.pipeline.executor import ROOT, RadarPipelineExecutor, benchmark_quality
from radar.pipeline.logic import KINDS, digest
from radar.pipeline.manifest import check_proof, load_manifest

sys.path.insert(0, str(ROOT))
from scripts.build_demo_manifest import (
    API_METHOD,
    SCRUBBED_METHOD,
    build,
    page_text,
    without_contacts,
)

QUALITY_FIELDS = [
    "benchmark_status", "labeled_records", "tp", "fp", "fn", "precision", "recall", "missing", "unexpected",
    "unlabeled_release_events",
]


def label(candidate, kind, country, day, study=None, expected=True):
    return {"expected": expected, "review_required": True,
            "event": {"candidate": candidate, "kind": kind, "country": country, "day": day, "study": study}}


def release():
    return {
        "candidates": [
            {"id": "c1", "name": "crinecerfont", "aliases": [{"alias": "NBI-74788"}]},
            {"id": "c2", "name": "Test candidate", "aliases": []},
        ],
        "studies": [{"id": "s1", "identifiers": [{"external_id": "NCT00000001"}, {"external_id": "2020-000001-01"}]}],
        "events": [
            {"candidate_id": "c1", "study_id": None, "kind": "approved", "country": "US", "event_date": "2024-12-13"},
            {"candidate_id": "c1", "study_id": None, "kind": "approved", "country": "US", "event_date": "2024-12-13"},
            {"candidate_id": "c2", "study_id": "s1", "kind": "final_results", "country": "US",
             "event_date": "2024-06-02"},
            {"candidate_id": "c2", "study_id": "s1", "kind": "protocol_published", "country": "US",
             "event_date": "2024-01-02"},
            {"candidate_id": "c2", "study_id": "s1", "kind": "recruitment_started", "country": "US",
             "event_date": "2026-12-02"},
        ],
    }


def gold(**overrides):
    return {
        "status": "draft", "reviewer": None, "as_of": "2026-12-01", "disease": DICT["name_en"],
        "records": [
            label("NBI-74788", "approved", "US", "2024-12-13"),
            label("Test candidate", "final_results", "US", "2024-06-02", "NCT00000001", expected=False),
            label("Other", "terminated", "US", "2024-09-10", "NCT00000009"),
            label("Other", "approved", "JP", "2025-08-25"),
        ],
        **overrides,
    }


def scope(**overrides):
    return {"as_of": "2026-12-03", "period_start": "2024-01-01", "period_end": "2026-12-03",
            "countries": {"US"}, "event_kinds": set(KINDS), **overrides}


def test_quality_object_has_expected_fields():
    result = release_quality(release(), gold(), scope())
    assert list(result) == QUALITY_FIELDS
    assert result == {
        "benchmark_status": "draft", "labeled_records": 3, "tp": 1, "fp": 1, "fn": 1,
        "precision": 0.5, "recall": 0.5,
        "missing": [key("Other", "terminated", "US", "2024-09-10", "NCT00000009")],
        "unexpected": [key("Test candidate", "final_results", "US", "2024-06-02", "NCT00000001")],
        # The later event is past the benchmark cutoff and is neither an error nor unlabeled.
        "unlabeled_release_events": 1,
    }
    assert release_quality(release(), gold(status="reviewed", reviewer="эксперт"), scope())["benchmark_status"] == "reviewed"
    assert release_quality(release(), gold(status="reviewed"), scope())["benchmark_status"] == "draft"


def stopped_release(study="NCT00000001", published="2025-07-08"):
    data = release()
    data["events"].append({
        "candidate_id": "c2", "study_id": "s1", "kind": "terminated", "country": "US", "event_date": None,
        "publication_date": published,
    })
    data["studies"][0]["identifiers"] = [{"external_id": study}]
    return data


def test_stop_events_are_compared_without_a_date():
    labels = gold(records=[label("Test candidate", "terminated", "US", "2024-03-13", "NCT00000001")])
    assert key("Test candidate", "terminated", "US", "2024-03-13", "NCT00000001") == (
        "test candidate|terminated|US|?|NCT00000001"
    )
    assert key("x", "suspended", None, "2024-03-13", "N1") == key("x", "suspended", None, None, "N1")
    # Other kinds keep their date in the key.
    assert key("x", "approved", "US", "2024-03-13") != key("x", "approved", "US", "2024-03-14")
    hit = evaluate(stopped_release(), labels, scope())
    assert (hit["tp"], hit["fp"], hit["fn"], hit["unlabeled_release_events"]) == (1, 0, 0, 4)
    # A stop of another study, another candidate or another country is still a miss.
    for other in (
        label("Test candidate", "terminated", "US", "2024-03-13", "NCT00000009"),
        label("Other", "terminated", "US", "2024-03-13", "NCT00000001"),
        label("Test candidate", "terminated", "JP", "2024-03-13", "NCT00000001"),
        label("Test candidate", "suspended", "US", "2024-03-13", "NCT00000001"),
    ):
        miss = evaluate(stopped_release(), gold(records=[other]), scope(countries={"US", "JP"}))
        assert (miss["tp"], miss["fn"]) == (0, 1), other
    assert evaluate(release(), labels, scope())["missing"] == ["test candidate|terminated|US|?|NCT00000001"]


def test_stop_label_scope_and_cutoff_use_the_dates_that_exist():
    labels = gold(records=[label("Test candidate", "terminated", "US", "2023-11-20", "NCT00000001")])
    # The labeled stop predates the run period: not a miss, and a late registry record is unlabeled.
    before = evaluate(stopped_release(), labels, scope())
    assert (before["labeled_records"], before["tp"], before["fn"]) == (0, 0, 0)
    assert before["unlabeled_release_events"] == 5
    # A registry record published after the benchmark cutoff is left out entirely.
    late = evaluate(stopped_release(published="2026-12-02"), gold(records=[
        label("Test candidate", "terminated", "US", "2024-03-13", "NCT00000001", expected=False),
    ]), scope())
    assert (late["tp"], late["fp"], late["unlabeled_release_events"]) == (0, 0, 4)


def test_draft_benchmark_stop_label_stays_a_miss_for_an_active_study():
    data = json.loads((ROOT / "data/pipeline/benchmark.draft.json").read_text(encoding="utf-8"))
    stop = next(r for r in data["records"] if r["event"]["kind"] == "terminated")
    assert key(**stop["event"]) == "bbp-631|terminated|US|?|NCT04783181"
    exported = json.loads((ROOT / "data/demo/manifest.vdkn.json").read_text(encoding="utf-8"))
    study = next(e for e in exported["records"] if e["record"]["external_id"] == "NCT04783181")
    status = study["record"]["raw_payload"]["protocolSection"]["statusModule"]["overallStatus"]
    assert status == "ACTIVE_NOT_RECRUITING"


def test_events_after_benchmark_cutoff_are_not_false_positives():
    late = gold()
    late["records"].append(label("Test candidate", "recruitment_started", "US", "2026-12-02", "NCT00000001", False))
    assert release_quality(release(), late, scope())["fp"] == 1
    late["as_of"] = "2026-12-03"
    measured = release_quality(release(), late, scope())
    assert measured["fp"] == 2 and measured["unlabeled_release_events"] == 1


def test_labels_outside_the_run_window_and_filters_are_not_counted():
    full = evaluate(release(), gold())
    assert full["labeled_records"] == 4 and full["fn"] == 2
    assert evaluate(release(), gold(), scope(countries={"US", "JP"}))["fn"] == 2
    narrow = evaluate(release(), gold(), scope(period_start="2024-10-01"))
    assert narrow["labeled_records"] == 1 and (narrow["tp"], narrow["fp"], narrow["fn"]) == (1, 0, 0)
    kinds = evaluate(release(), gold(), scope(event_kinds={"approved"}))
    assert kinds["labeled_records"] == 1
    with pytest.raises(ValueError):
        evaluate(release(), gold(records=[]))


def test_scope_is_read_from_context_or_exported_run():
    parameters = {"countries": ["US"], "event_kinds": ["approved"]}
    context = SimpleNamespace(as_of=date(2026, 12, 3), period_start=date(2024, 1, 1),
                              period_end=date(2026, 12, 3), parameters=parameters)
    exported = {"as_of": "2026-12-03", "period_start": "2024-01-01", "period_end": "2026-12-03",
                "parameters": parameters}
    assert run_scope(context) == run_scope(exported) == {
        "as_of": "2026-12-03", "period_start": "2024-01-01", "period_end": "2026-12-03",
        "countries": {"US"}, "event_kinds": {"approved"},
    }


def test_release_reports_quality_only_for_the_configured_disease(tmp_path, monkeypatch):
    path = tmp_path / "benchmark.json"
    path.write_text(json.dumps(gold(), ensure_ascii=False), encoding="utf-8")
    context = SimpleNamespace(
        as_of=date(2026, 12, 3), period_start=date(2024, 1, 1), period_end=date(2026, 12, 3),
        parameters={"disease_dictionary": DICT, "countries": ["US"], "event_kinds": sorted(KINDS)},
    )
    notes = []
    monkeypatch.setattr(settings, "pipeline_benchmark", "")
    assert benchmark_quality(context, release(), notes) is None
    monkeypatch.setattr(settings, "pipeline_benchmark", str(path))
    assert benchmark_quality(context, release(), notes) == release_quality(release(), gold(), scope())
    other = SimpleNamespace(**{**vars(context), "parameters": {**context.parameters,
                                                             "disease_dictionary": {"name_en": "Other disease"}}})
    assert benchmark_quality(other, release(), notes) is None and notes == []
    assert load_benchmark(path, "Other disease") is None
    monkeypatch.setattr(settings, "pipeline_benchmark", str(tmp_path / "absent.json"))
    assert benchmark_quality(context, release(), notes) is None
    assert notes == ["Контрольный набор прочитать не удалось, показатели качества не рассчитаны"]
    assert type(settings).model_fields["pipeline_benchmark"].default == ""


def test_draft_benchmark_stays_unsigned_and_inside_the_taxonomy():
    data = json.loads((ROOT / "data/pipeline/benchmark.draft.json").read_text(encoding="utf-8"))
    assert data["status"] == "draft" and data["reviewer"] is None
    assert data["disease"] == "Congenital adrenal hyperplasia"
    keys = set()
    for record in data["records"]:
        event = record["event"]
        assert record["review_required"] is True and isinstance(record["expected"], bool)
        assert event["kind"] in KINDS and event["country"] in {"US", "JP", "CN"}
        assert date.fromisoformat(event["day"]) <= date.fromisoformat(data["as_of"])
        assert event["study"] or "NDA" in record["reference"]["Идентификатор"]
        assert record["reference"]["Заболевание"] == "ВДКН"
        keys.add(key(**event))
    assert len(keys) == len(data["records"])
    assert len(data["unscored_reference_rows"]) == 27


def saved_directory(tmp_path):
    study = fixture_record().raw_payload
    study["protocolSection"]["statusModule"]["lastUpdatePostDateStruct"] = {"date": "2024-06-02"}
    study["protocolSection"]["contactsLocationsModule"] = {
        "centralContacts": [{"name": "Test Contact", "email": "contact@site.example", "phone": "555-0100"}],
        "overallOfficials": [{"name": "Test Official", "affiliation": "Test Hospital", "role": "PRINCIPAL_INVESTIGATOR"}],
        "locations": [{
            "facility": "Test Hospital", "city": "Test City", "country": "United States", "status": "RECRUITING",
            "contacts": [{"name": "Site Person", "email": "site@site.example"}],
        }],
    }
    study["protocolSection"]["sponsorCollaboratorsModule"] = {
        "leadSponsor": {"name": "Test Sponsor"},
        "responsibleParty": {"type": "PRINCIPAL_INVESTIGATOR", "investigatorFullName": "Test Official",
                             "investigatorTitle": "Professor", "investigatorAffiliation": "Test Hospital"},
    }
    study["resultsSection"]["moreInfoModule"] = {
        "pointOfContact": {"title": "Study Director", "email": "results@site.example"},
        "certainAgreement": {"piSponsorEmployee": False},
    }
    (tmp_path / "ctgov").mkdir()
    (tmp_path / "ctgov" / "NCT00000001.json").write_text(json.dumps(study), encoding="utf-8")
    (tmp_path / "fda").mkdir()
    application = {
        "application_number": "NDA218808", "sponsor_name": "TEST",
        "products": [{"brand_name": "CRENESSITY", "active_ingredients": [{"name": "CRINECERFONT"}]}],
        "submissions": [{"submission_type": "ORIG", "submission_number": "1", "submission_status": "AP",
                         "submission_status_date": "20241213"}],
    }
    (tmp_path / "fda" / "found.json").write_text(
        json.dumps({"meta": {"results": {"total": 1}}, "results": [application, application]}), encoding="utf-8"
    )
    (tmp_path / "fda" / "empty.json").write_text(
        json.dumps({"error": {"code": "NOT_FOUND", "message": "No matches found!"}}), encoding="utf-8"
    )
    (tmp_path / "jp").mkdir()
    (tmp_path / "jp" / "page.html").write_text(
        "<html><head><style>p{}</style><script>var x='<b>';</script></head><body><p>jRCT番号 "
        "jRCT0000000001</p><p>初回公表日&nbsp;令和8年6月4日</p><p>Test   candidate</p></body></html>",
        encoding="utf-8",
    )
    manual = {"pages": [{
        "source": "jrct", "file": "jp/page.html", "external_id": "jRCT0000000001",
        "url": "https://jrct.example/latest-detail/jRCT0000000001",
        "published_on": "2026-06-04", "published_raw": "令和8年6月4日",
        "method": "сохранённая страница реестра, ручной ввод",
        "events": [{
            "candidate": "Test candidate", "kind": "protocol_published", "country": "JP",
            "event_date": "2026-06-04", "date_precision": "day", "publication_date": "2026-06-04",
            "study_external_id": "jRCT0000000001", "phase": "PHASE2", "summary": "jRCT0000000001: протокол 04.06.2026.",
            "quote": "初回公表日 令和8年6月4日", "signal": "unknown",
        }],
    }]}
    return manual


def test_manifest_is_built_from_saved_responses_with_honest_archive_fields(tmp_path):
    manual = saved_directory(tmp_path)
    fetched = datetime(2026, 12, 3, 12, 49, 46, tzinfo=UTC)
    manifest, skipped = build(tmp_path, DICT["name_en"], fetched, "проверяющий не назначен", manual)
    assert skipped == ["empty.json"]
    assert [(e["source"], e["record"]["external_id"]) for e in manifest["records"]] == [
        ("clinicaltrials", "NCT00000001"), ("fda", "NDA218808"), ("jrct", "jRCT0000000001"),
    ]
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    loaded = load_manifest(path)
    for entry in loaded["records"]:
        archive = entry["archive"]
        assert archive["available_on"] == archive["checked_on"] == "2026-12-03"
        assert archive["sha256"] == digest(entry["record"]) and archive["archive_url"].startswith("https://")
        assert check_proof(entry, date(2026, 12, 3)) and not check_proof(entry, date(2026, 12, 2))
    trial, application, page = loaded["records"]
    assert application["archive"]["method"] == API_METHOD == "сохранённый ответ API"
    assert trial["archive"]["method"] == SCRUBBED_METHOD == (
        "сохранённый ответ API, контактные данные исследователей удалены"
    )
    assert page["archive"]["method"] == "сохранённая страница реестра, ручной ввод"
    assert trial["record"]["raw_payload"]["protocolSection"]["identificationModule"]["nctId"] == "NCT00000001"
    assert page["record"]["content"] == "jRCT番号 jRCT0000000001 初回公表日 令和8年6月4日 Test candidate"
    assert page_text("<b>a</b><script>x</script>  b") == "a b"
    assert (page["record"]["published_at"], page["record"]["updated_at"]) == ("2026-06-04T12:00:00+00:00", None)
    assert page["record"]["date_precision"] == {"published_at": "day", "published_raw": "令和8年6月4日"}
    manual["pages"][0]["events"][0]["quote"] = "текста нет на странице"
    with pytest.raises(ValueError):
        build(tmp_path, DICT["name_en"], fetched, "проверяющий не назначен", manual)


def test_registry_records_enter_the_manifest_without_contacts_of_people(tmp_path):
    saved_directory(tmp_path)
    original = json.loads((tmp_path / "ctgov" / "NCT00000001.json").read_text(encoding="utf-8"))
    fetched = datetime(2026, 12, 3, 12, 49, 46, tzinfo=UTC)
    manifest, _ = build(tmp_path, DICT["name_en"], fetched, "проверяющий не назначен")
    entry = manifest["records"][0]
    payload, content = entry["record"]["raw_payload"], entry["record"]["content"]
    module = payload["protocolSection"]["contactsLocationsModule"]
    assert "centralContacts" not in module and "overallOfficials" not in module
    # What the pipeline reads about a site is kept.
    assert module["locations"] == [
        {"facility": "Test Hospital", "city": "Test City", "country": "United States", "status": "RECRUITING"}
    ]
    party = payload["protocolSection"]["sponsorCollaboratorsModule"]["responsibleParty"]
    assert party == {"type": "PRINCIPAL_INVESTIGATOR", "investigatorAffiliation": "Test Hospital"}
    assert payload["resultsSection"]["moreInfoModule"] == {"certainAgreement": {"piSponsorEmployee": False}}
    for text in ("@site.example", "Test Contact", "Test Official", "Site Person", "555-0100", "Professor"):
        assert text not in content
    # Text and hash describe the stored record, and the archive block says what was removed.
    assert json.loads(content) == payload == without_contacts(original)
    assert entry["archive"]["sha256"] == digest(entry["record"]) and entry["archive"]["method"] == SCRUBBED_METHOD
    assert check_proof(entry, date(2026, 12, 3))
    assert "centralContacts" in original["protocolSection"]["contactsLocationsModule"]
    kept, _ = build(tmp_path, DICT["name_en"], fetched, "проверяющий не назначен", keep_contacts=True)
    assert kept["records"][0]["record"]["raw_payload"] == original
    assert "contact@site.example" in kept["records"][0]["record"]["content"]
    assert kept["records"][0]["archive"]["method"] == API_METHOD
    assert kept["records"][0]["archive"]["sha256"] != entry["archive"]["sha256"]


def test_registry_page_dates_keep_the_calendar_day_in_every_shown_zone():
    manifest = load_manifest(ROOT / "data/demo/manifest.vdkn.json")
    record = next(e["record"] for e in manifest["records"] if e["source"] == "jrct")
    assert record["date_precision"] == {
        "published_at": "day", "published_raw": "令和8年6月4日", "updated_at": "day", "updated_raw": "令和8年12月1日",
    }
    for field, day in (("published_at", date(2026, 6, 4)), ("updated_at", date(2026, 12, 1))):
        moment = datetime.fromisoformat(record[field])
        assert moment.utcoffset() == timedelta(0)
        for hours in (0, 3, 9):
            assert moment.astimezone(timezone(timedelta(hours=hours))).date() == day
    # The quoted registry text is untouched by the date convention.
    assert "初回公表日 令和8年6月4日" in record["content"]


def rows_from(manifest, sources):
    return [
        SimpleNamespace(
            id=uuid4(), source_id=sources[entry["source"]], external_id=entry["record"]["external_id"],
            raw_payload=entry["record"]["raw_payload"], content=entry["record"]["content"],
            published_at=None, updated_at=None, fetched_at=datetime(2026, 12, 3, tzinfo=UTC), entry=entry,
        )
        for entry in manifest["records"]
    ]


def test_shipped_demo_manifest_normalizes_without_keys_or_network():
    path = ROOT / "data/demo/manifest.vdkn.json"
    manifest = load_manifest(path)
    counts = {}
    for entry in manifest["records"]:
        counts[entry["source"]] = counts.get(entry["source"], 0) + 1
        assert entry["disease"] == "Congenital adrenal hyperplasia"
        assert entry["archive"]["sha256"] == digest(entry["record"])
        assert entry["archive"]["available_on"] == manifest["fetched_at"][:10]
        if entry["source"] == "clinicaltrials":
            module = entry["record"]["raw_payload"]["protocolSection"].get("contactsLocationsModule", {})
            assert not {"centralContacts", "overallOfficials"} & module.keys()
            assert all("contacts" not in site for site in module.get("locations", []))
            assert entry["archive"]["method"] == SCRUBBED_METHOD
            assert json.loads(entry["record"]["content"]) == entry["record"]["raw_payload"]
    assert counts == {"clinicaltrials": 21, "fda": 7, "jrct": 1}
    sources = {name: uuid4() for name in counts}
    pairs = {name: (uuid4(), sid, True, "api") for name, sid in sources.items()}
    rows = rows_from(manifest, sources)
    annotations = {row.id: row.entry for row in rows}
    disease = next(
        d for d in json.loads((ROOT / "data/dictionaries/diseases.json").read_text(encoding="utf-8"))["diseases"]
        if d["name_en"] == "Congenital adrenal hyperplasia"
    )
    molecules = json.loads((ROOT / "data/dictionaries/molecules.json").read_text(encoding="utf-8"))["molecules"]
    executor = RadarPipelineExecutor(None)
    assert executor.background == executor_module.background_therapies() != []
    studies, events, _ = executor.normalize(rows, pairs, annotations, disease, molecules)
    candidates = {e.candidate for e in events}
    assert {"crinecerfont", "tildacerfont", "atumelnant"} <= candidates
    assert not any("hydrocortisone" in c.casefold() or "cortef" in c.casefold() for c in candidates)
    registered = {s.candidate for s in studies}
    assert not registered & {"Subcutaneous hydrocortisone", "Cortef"}
    # A named dual-release product is not on the replacement list and stays in its study.
    assert "Dual release hydrocortisone (plenadren)" in registered
    approved = sorted((e.scope, e.date.isoformat(), e.candidate) for e in events if e.kind == "approved")
    assert approved == [("NDA218808", "2024-12-13", "crinecerfont"), ("NDA218820", "2024-12-13", "crinecerfont")]
    assert all(e.quote and e.quote in next(r.content for r in rows if str(r.id) == e.record_id)
               for e in events if e.kind == "approved")
    started = {(e.study_external_id, e.date.isoformat()) for e in events if e.kind == "recruitment_started"}
    assert ("NCT07536269", "2026-07-01") in started and ("jRCT2031260194", "2026-11-10") in started
    # A planned start stays a plan.
    assert not any(study == "NCT07850739" for study, _ in started)
    assert all(e.summary.startswith(e.study_external_id or "Заявка " + e.scope) for e in events)
    assert "Известное вещество заместительной терапии, кандидатом не выведено: Subcutaneous hydrocortisone (NCT03718234)" in executor.notes
    assert "Известное вещество заместительной терапии, одобрение событием не выведено: ANDA087315" in executor.notes
