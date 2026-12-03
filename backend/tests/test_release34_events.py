"""Release 3.4: actual recruitment start, FDA approvals, replacement therapies, Russian event texts."""
import json
import re
from copy import deepcopy
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

from test_pipeline_logic import DICT, fixture_record

from radar.pipeline.executor import (
    NEGATIVE_SIGNAL_RULE_VERSIONS,
    ROOT,
    RadarPipelineExecutor,
    background_therapies,
)
from radar.pipeline.logic import (
    KINDS,
    REPLAYABLE_PIPELINE_VERSIONS,
    VERSION,
    background_therapy,
    canonical_candidate,
    clinical_observations,
    display_date,
    event_key,
    fda_approval_observations,
    molecule_index,
)
from radar.pipeline.persistence import duplicate_proposals

MOLECULES = [{"name": "crinecerfont", "aliases": ["CRENESSITY", "NBI-74788"]}]
BACKGROUND = [
    {"name": "hydrocortisone", "aliases": ["cortisol", "Cortef"]},
    {"name": "prednisone", "aliases": []},
]


def started(kind="ACTUAL", day="2024-03-05", **status):
    row = fixture_record()
    module = row.raw_payload["protocolSection"]["statusModule"]
    module["startDateStruct"] = {"date": day, **({"type": kind} if kind else {})}
    module["lastUpdatePostDateStruct"] = {"date": "2024-06-02"}
    module.update(status)
    return row


def kinds(events):
    return sorted(e.kind for e in events)


def application(number="NDA218808", ingredient="CRINECERFONT", brand="CRENESSITY", submissions=None):
    # Shape of one openFDA drugsfda result; values are test data.
    data = {
        "application_number": number,
        "sponsor_name": "TEST SPONSOR",
        "products": [
            {
                "brand_name": brand,
                "active_ingredients": [{"name": ingredient, "strength": "50MG"}],
                "dosage_form": "CAPSULE",
                "route": "ORAL",
            }
        ],
        "submissions": submissions
        if submissions is not None
        else [
            {"submission_type": "SUPPL", "submission_number": "2", "submission_status": "AP",
             "submission_status_date": "20250301"},
            {"submission_type": "ORIG", "submission_number": "1", "submission_status": "AP",
             "submission_status_date": "20241213", "review_priority": "PRIORITY"},
        ],
    }
    return SimpleNamespace(
        id=uuid4(), source_id=uuid4(), external_id=number, raw_payload=data,
        content=json.dumps(data, sort_keys=True, ensure_ascii=False),
    )


def test_version_is_raised_and_old_releases_stay_replayable():
    assert VERSION == "radar-release-3.6"
    assert "radar-release-3.4" in REPLAYABLE_PIPELINE_VERSIONS
    assert {"radar-release-1", "radar-release-3.2", "radar-release-3.3", VERSION} <= REPLAYABLE_PIPELINE_VERSIONS
    # Drafts of a replayed 3.3 release keep the rule they were first written with.
    assert NEGATIVE_SIGNAL_RULE_VERSIONS == {"radar-release-3.3", VERSION}


def test_actual_start_date_becomes_recruitment_event():
    row = started()
    _, events, _ = clinical_observations(row, DICT, [])
    assert kinds(events) == ["final_results", "protocol_published", "recruitment_started"]
    event = next(e for e in events if e.kind == "recruitment_started")
    assert (event.date, event.precision, event.country) == (date(2024, 3, 5), "day", "US")
    assert event.study_external_id == "NCT00000001" and event.scope == "registry" and event.review
    # The fact is cited from the record version that states it.
    assert event.publication == date(2024, 6, 2)
    assert event.summary == "NCT00000001: набор начат 05.03.2024 (фактическая дата по реестру)."


def test_planned_or_untyped_start_is_not_an_event():
    for kind in ("ESTIMATED", "ANTICIPATED", None):
        _, events, _ = clinical_observations(started(kind), DICT, [])
        assert "recruitment_started" not in kinds(events)
    # Recruiting status alone never implies a start.
    row = fixture_record()
    row.raw_payload["protocolSection"]["statusModule"]["overallStatus"] = "RECRUITING"
    assert "recruitment_started" not in kinds(clinical_observations(row, DICT, [])[1])


def test_recruitment_follows_phase_and_country_rules():
    late = started()
    late.raw_payload["protocolSection"]["designModule"]["phases"] = ["PHASE3"]
    assert clinical_observations(late, DICT, [])[1] == []
    abroad = started()
    abroad.raw_payload["protocolSection"]["contactsLocationsModule"]["locations"] = [{"country": "Germany"}]
    assert clinical_observations(abroad, DICT, [])[1] == []
    mixed = started()
    mixed.raw_payload["protocolSection"]["contactsLocationsModule"]["locations"] = [
        {"country": "United States"}, {"country": "Germany"},
    ]
    assert {e.country for e in clinical_observations(mixed, DICT, [])[1]} == {None}


def test_month_precision_start_is_not_padded_to_a_day():
    event = next(
        e for e in clinical_observations(started(day="2024-03"), DICT, [])[1] if e.kind == "recruitment_started"
    )
    assert (event.date, event.precision) == (date(2024, 3, 1), "month")
    assert "набор начат 03.2024" in event.summary
    assert display_date(date(2024, 1, 1), "year") == "2024 г."


def test_registry_event_texts_are_russian_with_identifier_and_date():
    _, events, _ = clinical_observations(started(), DICT, [])
    by_kind = {e.kind: e.summary for e in events}
    assert by_kind["final_results"] == (
        "NCT00000001: результаты опубликованы в реестре 02.06.2024; "
        "публикация в реестре не подтверждает клинический успех."
    )
    assert by_kind["protocol_published"] == "NCT00000001: протокол зарегистрирован в реестре 02.01.2024."
    for text in by_kind.values():
        assert text.startswith("NCT00000001: ") and re.search(r"\d{2}\.\d{2}\.\d{4}", text)
        assert not re.search(r"registry|DateStruct|evidence", text)


def test_stopped_study_text_keeps_reason_and_unknown_stop_date():
    reason = "Sponsor decision after interim review"
    row = started(overallStatus="TERMINATED", whyStopped=reason)
    row.content += " " + reason
    event = next(e for e in clinical_observations(row, DICT, [])[1] if e.kind == "terminated")
    assert event.summary == (
        "NCT00000001: исследование прекращено по записи реестра (запись обновлена 02.06.2024); "
        f"причина: {reason}; фактическая дата остановки неизвестна."
    )
    assert event.date is None and event.precision == "unknown" and event.quote == reason
    silent = started(overallStatus="SUSPENDED")
    event = next(e for e in clinical_observations(silent, DICT, [])[1] if e.kind == "suspended")
    assert "исследование приостановлено по записи реестра" in event.summary
    assert "причина в записи не указана" in event.summary and event.quote is None


def test_event_identity_ignores_wording():
    event = next(e for e in clinical_observations(started(), DICT, [])[1] if e.kind == "final_results")
    old = deepcopy(event)
    old.summary = "NCT00000001: resultsFirstPostDateStruct=2024-06-02; registry publication, not evidence of clinical success."
    ids = (uuid4(), uuid4(), uuid4())
    assert event_key(event, *ids) == event_key(old, *ids)


def test_original_fda_approval_of_dictionary_molecule():
    row = application()
    events, notes = fda_approval_observations(row, MOLECULES)
    assert notes == [] and len(events) == 1
    event = events[0]
    assert (event.kind, event.country, event.date, event.precision) == ("approved", "US", date(2024, 12, 13), "day")
    assert event.candidate == "crinecerfont" and event.scope == "NDA218808" and event.study_external_id is None
    assert event.summary == "Заявка NDA218808: одобрение FDA 13.12.2024 (первичная заявка)."
    assert event.quote and event.quote in row.content and "20241213" in event.quote
    assert event.kind in KINDS and event.review and event.signal == "unknown"


def test_supplements_tentative_and_undated_approvals_are_not_events():
    only_supplement = application(submissions=[
        {"submission_type": "SUPPL", "submission_status": "AP", "submission_status_date": "20250301"},
        {"submission_type": "ORIG", "submission_status": "TA", "submission_status_date": "20240101"},
    ])
    assert fda_approval_observations(only_supplement, MOLECULES) == ([], [])
    undated = application(submissions=[
        {"submission_type": "ORIG", "submission_status": "AP", "submission_status_date": "2024-12"},
    ])
    events, notes = fda_approval_observations(undated, MOLECULES)
    assert events == [] and notes == ["Одобрение FDA без разборчивой даты, событием не выведено: NDA218808"]


def test_unmatched_combination_and_generic_applications_are_reported_not_released():
    unknown = application("NDA000001", "UNLISTED SUBSTANCE", "BRANDX")
    assert fda_approval_observations(unknown, MOLECULES) == (
        [], ["Заявка FDA не сопоставлена однозначно с кандидатом, событием не выведена: NDA000001"],
    )
    combination = application()
    combination.raw_payload["products"][0]["active_ingredients"].append({"name": "UNLISTED SUBSTANCE"})
    events, notes = fda_approval_observations(combination, MOLECULES)
    assert events == [] and "не сопоставлена однозначно" in notes[0]
    generic = application("ANDA200001")
    events, notes = fda_approval_observations(generic, MOLECULES)
    assert events == [] and notes == [
        "Заявка FDA на воспроизведённый препарат, событием не выведена: ANDA200001 (crinecerfont)"
    ]


def test_old_hydrocortisone_approval_never_becomes_candidate_event():
    row = application("ANDA087315", "HYDROCORTISONE", "HYDROCORTISONE", submissions=[
        {"submission_type": "ORIG", "submission_number": "1", "submission_status": "AP",
         "submission_status_date": "19820607"},
    ])
    known = {"hydrocortisone": {"hydrocortisone"}}
    for seen in ({}, known):
        events, notes = fda_approval_observations(row, MOLECULES, seen, BACKGROUND)
        assert events == []
        assert notes == ["Известное вещество заместительной терапии, одобрение событием не выведено: ANDA087315"]


def test_approval_attaches_to_candidate_already_found_in_studies():
    row = application("BLA761000", "TESTUMAB", "TESTBRAND")
    assert fda_approval_observations(row, MOLECULES)[0] == []
    events, notes = fda_approval_observations(row, MOLECULES, {"testumab": {"Testumab"}})
    assert notes == [] and events[0].candidate == "Testumab" and events[0].product_type == "biologic"
    ambiguous = {"testumab": {"Testumab", "Testumab biosimilar"}}
    assert fda_approval_observations(row, MOLECULES, ambiguous)[0] == []


def replacement_record(name, other=None):
    row = fixture_record()
    intervention = row.raw_payload["protocolSection"]["armsInterventionsModule"]["interventions"][0]
    intervention["name"] = name
    if other:
        intervention["otherNames"] = other
    return row


def test_replacement_therapy_is_reported_and_not_a_candidate():
    for name in ("Subcutaneous hydrocortisone", "Hydrocortisone granules", "Cortef", "Hydrocortisone 10 mg tablets"):
        studies, events, notes = clinical_observations(replacement_record(name), DICT, [], BACKGROUND)
        assert studies == [] and events == []
        assert notes == [f"Известное вещество заместительной терапии, кандидатом не выведено: {name} (NCT00000001)"]
    # Without the team list nothing is excluded.
    studies, events, _ = clinical_observations(replacement_record("Subcutaneous hydrocortisone"), DICT, [])
    assert studies and events


def test_named_new_forms_and_other_substances_stay_candidates():
    assert background_therapy("Chronocort", BACKGROUND) is None
    assert background_therapy("Hydrocortisone modified-release", BACKGROUND) is None
    assert background_therapy("Dual release hydrocortisone (plenadren)", BACKGROUND) is None
    assert background_therapy("Hydrocortisonex", BACKGROUND) is None
    assert background_therapy("Subcutaneous hydrocortisone", BACKGROUND) == "hydrocortisone"
    studies, events, notes = clinical_observations(
        replacement_record("Hydrocortisone modified-release"), DICT, [], BACKGROUND
    )
    assert studies and events and notes == []
    named = [{"name": "Testcort", "aliases": ["Hydrocortisone granules"]}]
    studies, events, notes = clinical_observations(
        replacement_record("Hydrocortisone granules"), DICT, named, BACKGROUND
    )
    assert [s.candidate for s in studies] == ["Testcort"] and events and notes == []


def test_replacement_therapy_in_the_same_arm_keeps_the_investigational_role():
    row = fixture_record()
    module = row.raw_payload["protocolSection"]["armsInterventionsModule"]
    module["interventions"].append({"name": "Hydrocortisone", "type": "DRUG", "armGroupLabels": ["E", "C"]})
    studies, events, notes = clinical_observations(row, DICT, [], BACKGROUND)
    assert [s.candidate for s in studies] == ["Test candidate"] and events
    assert studies[0].design["registry_background_therapies"] == ["Hydrocortisone"]
    assert notes == ["Известное вещество заместительной терапии, кандидатом не выведено: Hydrocortisone (NCT00000001)"]
    # Unchanged rule without the list: a second drug in the arm makes the role ambiguous.
    studies, _, notes = clinical_observations(row, DICT, [])
    assert studies == [] and all(n.startswith("Intervention role requires review") for n in notes)


def test_team_dictionary_is_well_formed():
    data = json.loads((ROOT / "data/dictionaries/background_therapies.json").read_text(encoding="utf-8"))
    names = {x["name"] for x in data["substances"]}
    assert {"hydrocortisone", "cortisone", "prednisone", "prednisolone", "methylprednisolone",
            "dexamethasone", "fludrocortisone"} <= names
    assert all(x["basis"] == "заместительная терапия при ВДКН, перечень утверждает команда" for x in data["substances"])
    assert background_therapies() == data["substances"]
    molecules = json.loads((ROOT / "data/dictionaries/molecules.json").read_text(encoding="utf-8"))["molecules"]
    listed = {m["name"] for m in molecules}
    for molecule in molecules:
        for value in [molecule["name"], *molecule.get("aliases", [])]:
            assert background_therapy(value, data["substances"]) is None, value
    assert canonical_candidate("CRENESSITY", [], molecules) in listed


def test_normalize_routes_fda_and_replacement_records():
    executor = RadarPipelineExecutor(None)
    executor.background = BACKGROUND
    trials, fda = uuid4(), uuid4()
    pairs = {"clinicaltrials": (uuid4(), trials, True, "api"), "fda": (uuid4(), fda, True, "api")}
    study = fixture_record()
    study.raw_payload["protocolSection"]["armsInterventionsModule"]["interventions"][0].update(
        name="Crinecerfont", otherNames=["NBI-74788"]
    )
    study.source_id = trials
    replacement = replacement_record("Subcutaneous hydrocortisone")
    replacement.external_id = "NCT00000002"
    replacement.raw_payload["protocolSection"]["identificationModule"]["nctId"] = "NCT00000002"
    replacement.source_id = trials
    approved = application()
    old = application("ANDA087315", "HYDROCORTISONE", "HYDROCORTISONE", submissions=[
        {"submission_type": "ORIG", "submission_status": "AP", "submission_status_date": "19820607"},
    ])
    approved.source_id = old.source_id = fda
    studies, events, unstructured = executor.normalize(
        [study, replacement, approved, old], pairs, {}, DICT, MOLECULES
    )
    assert {s.candidate for s in studies} == {"crinecerfont"}
    assert {e.candidate for e in events} == {"crinecerfont"}
    assert [(e.scope, e.date) for e in events if e.kind == "approved"] == [("NDA218808", date(2024, 12, 13))]
    # FDA records may still be read by the model; a replacement-only study is not offered to it.
    assert {r.external_id for r in unstructured} == {"NDA218808", "ANDA087315"}
    assert "Известное вещество заместительной терапии, кандидатом не выведено: Subcutaneous hydrocortisone (NCT00000002)" in executor.notes
    assert "Известное вещество заместительной терапии, одобрение событием не выведено: ANDA087315" in executor.notes
    assert any(n.startswith("Одобрения FDA взяты из Drugs@FDA") for n in executor.notes)


def test_extracted_events_for_replacement_therapy_are_dropped_with_a_note():
    executor = RadarPipelineExecutor(None)
    executor.background = BACKGROUND
    events = clinical_observations(started(), DICT, [])[1]
    noise = deepcopy(events[0])
    noise.candidate, noise.aliases = "Hydrocortisone tablets", []
    kept = executor.without_background([*events, noise], MOLECULES)
    assert kept == events
    assert executor.notes == [
        "Известное вещество заместительной терапии, кандидатом не выведено: Hydrocortisone tablets (NCT00000001)"
    ]


def test_prebuilt_index_and_precomputed_proposals_change_nothing():
    molecules = [
        {"name": "crinecerfont", "aliases": ["CRENESSITY", "NBI-74788"]},
        {"name": "tildacerfont", "aliases": ["SPR001"]},
    ]
    index = molecule_index(molecules)
    for name, aliases in [("NBI 74788", []), ("SPR-001", ["tildacerfont"]), ("Unknown", ["SPR001"]),
                          ("XYZ-123", ["crinecerfont"]), ("crinecerfont (CRENESSITY)", []), ("SPR001", ["crinecerfont"])]:
        assert canonical_candidate(name, aliases, molecules, index) == canonical_candidate(name, aliases, molecules)
    candidates = [
        {"id": "b", "name": "Crenessity", "aliases": [{"alias": "Crenessity"}]},
        {"id": "a", "name": "crinecerfont", "aliases": [{"alias": "crinecerfont"}]},
        {"id": "c", "name": "Other", "aliases": [{"alias": "crinecerfont"}]},
        {"id": "d", "name": "Unrelated", "aliases": [{"alias": "Unrelated"}]},
    ]
    proposals = duplicate_proposals(candidates, [], molecules)
    assert {(p["left_id"], p["right_id"]) for p in proposals} == {("a", "b"), ("a", "c")}
