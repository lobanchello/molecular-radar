from copy import deepcopy
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from radar.market.calculator import calculate
from radar.pipeline.analysis_rules import comparability, demo_arithmetic, recommend
from radar.pipeline.durable_ai import ZERO, BudgetExhausted, reserve_usage
from radar.pipeline.logic import (
    bounds,
    canonical_candidate,
    clinical_observations,
    digest,
    disease_match,
    event_key,
    in_window,
    manual_event,
    parse_date,
    phases,
    quality,
    stable_id,
)
from radar.pipeline.manifest import check_proof
from radar.schemas.market import MarketInputs

DICT = {
    "name_en": "Congenital adrenal hyperplasia",
    "aliases": [{"name": "CAH"}, {"name": "21-hydroxylase deficiency"}],
}


def fixture_record():
    # Synthetic test only; never loaded by runtime or passed to the agent.
    raw = {
        "protocolSection": {
            "identificationModule": {"nctId": "NCT00000001"},
            "conditionsModule": {"conditions": ["Congenital adrenal hyperplasia"]},
            "designModule": {
                "studyType": "INTERVENTIONAL",
                "phases": ["PHASE1", "PHASE2"],
                "enrollmentInfo": {"count": 10},
            },
            "armsInterventionsModule": {
                "armGroups": [
                    {"label": "E", "type": "EXPERIMENTAL"},
                    {"label": "C", "type": "PLACEBO_COMPARATOR"},
                ],
                "interventions": [
                    {"name": "Test candidate", "type": "DRUG", "armGroupLabels": ["E"]},
                    {"name": "Placebo", "type": "DRUG", "armGroupLabels": ["C"]},
                ],
            },
            "statusModule": {
                "overallStatus": "COMPLETED",
                "studyFirstPostDateStruct": {"date": "2024-01-02"},
                "resultsFirstPostDateStruct": {"date": "2024-06-02"},
            },
            "contactsLocationsModule": {"locations": [{"country": "United States"}]},
        },
        "resultsSection": {"outcomeMeasuresModule": {"outcomeMeasures": []}},
    }
    return SimpleNamespace(
        id=uuid4(),
        source_id=uuid4(),
        external_id="NCT00000001",
        raw_payload=raw,
        content="Test candidate NCT00000001 actual source excerpt",
        published_at=datetime(2024, 1, 2, tzinfo=UTC),
        updated_at=datetime(2024, 6, 2, tzinfo=UTC),
        fetched_at=datetime(2024, 6, 2, tzinfo=UTC),
    )


def test_exact_disease_not_incidental():
    assert disease_match(["Congenital adrenal hyperplasia"], DICT)
    assert not disease_match(["Polycystic ovary syndrome"], DICT)
    assert not disease_match(["SCaH123"], DICT)


def test_combined_phase():
    assert phases(["PHASE1", "PHASE2"]) == ("PHASE1/PHASE2", ["I", "II"])
    assert phases("Phase 2/Phase 3") == ("Phase 2/Phase 3", ["II", "III"])
    assert phases("Phase 2b")[1] == ["II"]


def test_imprecise_dates():
    assert bounds(*parse_date("2024-02")) == (date(2024, 2, 1), date(2024, 2, 29))
    assert in_window(
        date(2024, 2, 1),
        "month",
        date(2024, 2, 20),
        date(2024, 2, 15),
        date(2024, 2, 20),
        date(2024, 2, 20),
    ) == (True, True)


def test_future_publication_excluded():
    assert in_window(
        date(2024, 1, 1),
        "day",
        date(2025, 1, 1),
        date(2024, 1, 1),
        date(2024, 11, 30),
        date(2024, 11, 30),
    ) == (False, False)


def test_unknown_not_fabricated():
    assert parse_date("unknown") == (None, "unknown")
    assert in_window(
        None, "unknown", None, date(2024, 1, 1), date(2024, 11, 30), date(2024, 11, 30)
    ) == (False, True)


def test_canonical_candidate_aliases():
    dictionary = [
        {
            "name": "atumelnant",
            "aliases": ["CRN04894", "CRN-04894"],
        },
        {
            "name": "tildacerfont",
            "aliases": ["SPR001", "LY2371712"],
        },
    ]

    assert canonical_candidate("CRN04894", [], dictionary) == "atumelnant"

    assert canonical_candidate("atumelnant (CRN04894)", [], dictionary) == "atumelnant"

    assert canonical_candidate("SPR001", [], dictionary) == "tildacerfont"

    assert canonical_candidate("NBIP-01435", [], dictionary) == "NBIP-01435"

    assert (
        canonical_candidate("atumelnant (SPR001)", [], dictionary)
        == "atumelnant (SPR001)"
    )

    assert canonical_candidate("CRN04894", ["SPR001"], dictionary) == "CRN04894"


def test_ambiguous_dictionary_alias():
    dictionary = [
        {"name": "candidate-a", "aliases": ["CODE-001"]},
        {"name": "candidate-b", "aliases": ["CODE-001"]},
    ]

    assert canonical_candidate("CODE-001", [], dictionary) == "CODE-001"


def test_stable_ids_and_separate_studies():
    assert stable_id("study", "NCT00000001") == stable_id("study", "NCT00000001")
    assert stable_id("study", "NCT00000001") != stable_id("study", "NCT00000002")


def test_ct_rules_and_roles():
    s, e, n = clinical_observations(fixture_record(), DICT, [])
    assert len(s) == 1 and len(e) == 2
    assert {x.kind for x in e} == {"protocol_published", "final_results"}
    assert all(x.signal == "unknown" for x in e)
    assert s[0].candidate == "Test candidate"


def test_background_not_candidate():
    r = fixture_record()
    r.raw_payload["protocolSection"]["armsInterventionsModule"]["interventions"].append(
        {"name": "Background drug", "type": "DRUG", "armGroupLabels": ["E", "C"]}
    )
    s, e, n = clinical_observations(r, DICT, [])
    assert not s and not e and n


def test_phase3_dossier_only():
    r = fixture_record()
    r.raw_payload["protocolSection"]["designModule"]["phases"] = ["PHASE3"]
    s, e, _ = clinical_observations(r, DICT, [])
    assert s and not e


def test_negative_manual_evidence():
    r = fixture_record()
    data = {
        "candidate": "Test candidate",
        "study_external_id": "NCT00000001",
        "kind": "final_results",
        "country": "US",
        "event_date": "2024-06-02",
        "publication_date": "2024-06-02",
        "summary": "Negative result (synthetic)",
        "signal": "negative",
        "quote": "actual source excerpt",
    }
    e = manual_event(r, data)
    assert e.signal == "negative" and e.review
    assert event_key(e, "a", "b", "c") == event_key(e, "a", "b", "c")
    with pytest.raises(ValueError):
        manual_event(r, {**data, "quote": "fabricated"})
    with pytest.raises(ValueError):
        manual_event(r, {**data, "study_external_id": "NCT99999999"})


def test_archival_proof_requires_exact_hash_and_cutoff():
    r = {
        "external_id": "x",
        "url": "https://example.invalid/x",
        "content": "Synthetic archived text",
        "published_at": "2024-01-01T00:00:00Z",
    }
    e = {
        "record": r,
        "archive": {
            "available_on": "2024-01-02",
            "checked_on": "2024-11-30",
            "reviewer": "fixture",
            "archive_url": "https://example.invalid/archive",
            "method": "synthetic proof fixture",
            "sha256": digest(r),
        },
    }
    assert check_proof(e, date(2024, 11, 30))
    assert not check_proof(e, date(2024, 1, 1))
    bad = deepcopy(e)
    bad["record"]["content"] = "Modified"
    assert not check_proof(bad, date(2024, 11, 30))
    assert not check_proof({"record": r}, date(2024, 11, 30))


def test_budget_preserved_and_exhaustion():
    prior = reserve_usage(ZERO, {"requests": 1, "input_tokens": 32000})
    after = reserve_usage(prior, {"requests": 1, "input_tokens": 8000})
    assert after["input_tokens"] == 40000
    with pytest.raises(BudgetExhausted):
        reserve_usage(after, {"requests": 1, "input_tokens": 1})


def test_legal_unknown_and_negative():
    assert (
        recommend(
            clinical="positive_confirmed",
            rights="unknown",
            technology="feasible",
            demand="supported",
        )[0]
        == "monitor"
    )
    assert (
        recommend(
            clinical="negative",
            rights="manufacturing_possible",
            technology="feasible",
            demand="supported",
        )[0]
        == "deprioritize"
    )
    assert (
        recommend(
            clinical="positive_confirmed",
            rights="manufacturing_possible",
            technology="feasible",
            demand="supported",
        )[0]
        == "manufacture"
    )


def test_comparability_not_proof():
    result = comparability(
        [
            {"id": "a", "identifiers": [], "design": None},
            {"id": "b", "identifiers": [], "design": None},
        ]
    )
    assert result["pairs"][0]["fields"]["population"] == "missing"
    assert result["pairs"][0]["direct_comparison"] == "not_established"


def test_quality_metrics():
    assert quality({"a", "b"}, {"a", "c"})["precision"] == 0.5
    assert quality({"a", "b"}, {"a", "c"})["recall"] == 0.5
    assert quality([], [])["precision"] is None


def inputs(**kw):
    data = {
        "population": 1000,
        "eligibility_share": "0.60",
        "access_share": "1",
        "uptake_share": "0.20",
        "monthly_dropout_share": "0",
        "launch_year": 2025,
        "launch_month": 1,
        "daily_dose": "6",
        "package_amount": "365",
        "dose_unit": "synthetic unit",
        "net_price": "40000",
        "currency": "RUB",
        "monthly_new_patients": [120] + [0] * 11,
        "parameter_evidence": {},
    }
    data.update(kw)
    return MarketInputs.model_validate(data)


def test_slide_and_actual_calculator():
    assert demo_arithmetic() == {"patients": 120, "packs": 720, "revenue": 28800000}
    m = calculate(inputs()).results
    assert m.unique_patients == 120 and abs(m.annual_packs - Decimal(720)) < Decimal(
        "0.00001"
    )
    assert abs(m.annual_revenue - Decimal(28800000)) <= Decimal("0.05")


def test_price_launch_population():
    a = calculate(inputs()).results
    b = calculate(inputs(net_price="20000")).results
    assert b.annual_revenue < a.annual_revenue and b.annual_packs == a.annual_packs
    c = calculate(inputs(launch_month=7, monthly_new_patients=[120] * 12)).results
    assert c.annual_revenue < a.annual_revenue and c.unique_patients <= c.accessible
    assert all(x.patient_days == 0 for x in c.months[:6])


def test_extract_unlimited_and_partial_results(monkeypatch):
    import asyncio
    from radar.pipeline import extraction

    class Attempt:
        run = SimpleNamespace(
            id=uuid4(), period_start=date(2024, 1, 1),
            period_end=date(2024, 12, 31), as_of=date(2024, 12, 31),
            parameters={"disease_dictionary": DICT, "countries": ["US"]},
        )
        attempt_id = uuid4()
        trace_id = uuid4()

        async def update_progress(self, progress):
            pass

    class AI:
        async def analyze(self, path, context, evidence, task):
            return {
                "status": "partial",
                "result": {"candidates": [], "events": []},
                "limitations": ["Incomplete evidence"],
                "usage": {"requests": 1, "input_tokens": 10, "output_tokens": 5, "tool_calls": 0},
            }

    rows = [fixture_record() for _ in range(3)]
    for row in rows:
        row.content += " Congenital adrenal hyperplasia"
    # Isolate scheduling; real citation validation has its own tests.
    monkeypatch.setattr(extraction, "ai_events", lambda result, row, corpus: [row.id])
    events, outputs, notes = asyncio.run(
        extraction.extract_rows(Attempt(), AI(), rows, None, None, limit=-1)
    )
    assert len(outputs) == len(events) == 3
    assert "Incomplete evidence" in notes
    events, outputs, notes = asyncio.run(
        extraction.extract_rows(Attempt(), AI(), rows, None, None, limit=1)
    )
    assert len(outputs) == len(events) == 1
    assert "AI document limit: 1/3" in notes
    events, outputs, _ = asyncio.run(
        extraction.extract_rows(Attempt(), AI(), rows, None, None, limit=0)
    )
    assert not events and not outputs


def test_extract_continues_after_document_502(monkeypatch):
    import asyncio
    from radar.clients.ai import AIResponseError
    from radar.pipeline import extraction

    class Attempt:
        run = SimpleNamespace(
            id=uuid4(), period_start=date(2024, 1, 1),
            period_end=date(2024, 12, 31), as_of=date(2024, 12, 31),
            parameters={"disease_dictionary": DICT, "countries": ["US"]},
        )
        attempt_id = uuid4()
        trace_id = uuid4()

        async def update_progress(self, progress):
            pass

    class AI:
        def __init__(self, always_fail=False):
            self.calls = 0
            self.always_fail = always_fail

        async def analyze(self, path, context, evidence, task):
            self.calls += 1
            if self.calls == 1 or self.always_fail:
                raise AIResponseError(502, "PROVIDER_REJECTED")
            return {"status": "partial", "result": {"events": []}, "limitations": ["Incomplete evidence"]}

    rows = [fixture_record() for _ in range(7)]
    for row in rows:
        row.content += " Congenital adrenal hyperplasia"
    monkeypatch.setattr(extraction, "ai_events", lambda result, row, corpus: [])
    ai = AI()
    _, outputs, notes = asyncio.run(
        extraction.extract_rows(Attempt(), ai, rows, None, None, limit=-1)
    )
    assert ai.calls == 7
    assert len(outputs) == 6
    assert any("PROVIDER_REJECTED" in n for n in notes)
    ai = AI(always_fail=True)
    _, outputs, notes = asyncio.run(
        extraction.extract_rows(Attempt(), ai, rows, None, None, limit=-1)
    )
    assert ai.calls == 5
    assert not outputs
    assert any("circuit breaker" in n for n in notes)
