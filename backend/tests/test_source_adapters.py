"""Synthetic HTTP fixtures, no network/Redis/PostgreSQL required."""

import asyncio
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest

from radar.adapters.clinicaltrials import ClinicalTrialsAdapter, parse_study
from radar.adapters.errors import SourceProtocolError, UnsupportedOperation
from radar.adapters.fda import FDAAdapter
from radar.adapters.manual import ManualImportAdapter
from radar.adapters.pubchem import PubChemAdapter
from radar.adapters.pubmed import PubMedAdapter, parse_articles
from radar.adapters.registry import build_registry
from radar.adapters.schemas import (
    AdapterCapabilities,
    SearchPage,
    SearchQuery,
    conservative_date,
)
from radar.core.exceptions.tasks import RateLimitError
from radar.core.http import SourceHTTP
from radar.normalization.biomarkers import convert
from radar.normalization.clinicaltrials import normalize_study
from radar.normalization.identifiers import match_aliases, match_identifier
from radar.normalization.publications import normalize_publication
from radar.normalization.regulatory import normalize_fda
from radar.pipeline.collector import StoredPage, collect_query, observed_at
from radar.pipeline.search_planner import plan_queries

ID = UUID(int=1)
DAY = date(2024, 11, 30)
ROOT = Path(__file__).resolve().parents[1]


def query(key="clinicaltrials", **kwargs):
    fields = dict(
        source_key=key,
        disease_id=ID,
        period_start=DAY,
        period_end=DAY,
        as_of=DAY,
        expression="synthetic condition",
        page_size=2,
    )
    fields.update(kwargs)
    return SearchQuery(**fields)


def study(nct="NCT00000001"):
    return {
        "protocolSection": {
            "identificationModule": {"nctId": nct, "briefTitle": "Synthetic study"},
            "statusModule": {
                "overallStatus": "RECRUITING",
                "studyFirstPostDateStruct": {"date": "2024-01-03"},
                "lastUpdatePostDateStruct": {"date": "2025-01-02"},
            },
            "designModule": {"phases": ["PHASE1", "PHASE2"]},
            "conditionsModule": {"conditions": ["Synthetic condition"]},
            "armsInterventionsModule": {
                "armGroups": [
                    {"label": "Test", "type": "EXPERIMENTAL"},
                    {"label": "Control", "type": "PLACEBO_COMPARATOR"},
                ],
                "interventions": [
                    {
                        "name": "Unknown drug",
                        "type": "DRUG",
                        "armGroupLabels": ["Test"],
                    },
                    {"name": "Placebo", "type": "OTHER", "armGroupLabels": ["Control"]},
                    {
                        "name": "Hydrocortisone",
                        "type": "DRUG",
                        "armGroupLabels": ["Test", "Control"],
                    },
                ],
            },
            "outcomesModule": {
                "primaryOutcomes": [
                    {"measure": "Outcome A", "timeFrame": "24 weeks"},
                    {"measure": "Outcome B"},
                ]
            },
            "contactsLocationsModule": {
                "locations": [
                    {"country": "Japan", "status": "RECRUITING"},
                    {"country": "United States"},
                ]
            },
        }
    }


XML = b"""<?xml version="1.0"?><!DOCTYPE PubmedArticleSet PUBLIC "-//NLM//DTD PubMedArticle" "https://example.invalid/pubmed.dtd"><PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123456</PMID><Article><Journal><JournalIssue><PubDate><Year>2024</Year><Month>Jun</Month></PubDate></JournalIssue></Journal><ArticleTitle>Example <i>study</i></ArticleTitle><Abstract><AbstractText Label="RESULTS">Synthetic abstract NCT00000001.</AbstractText></Abstract></Article></MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.0000/example</ArticleId></ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>"""


def http(handler, **kwargs):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    rates = {
        x: 100000
        for x in (
            "clinicaltrials.gov",
            "eutils.ncbi.nlm.nih.gov",
            "api.fda.gov",
            "pubchem.ncbi.nlm.nih.gov",
        )
    }
    return client, SourceHTTP(client, rates=rates, attempts=1, **kwargs)


def test_clinicaltrials_pagination_and_fetch():
    async def work():
        def handler(req):
            if req.url.path.endswith("NCT00000001"):
                return httpx.Response(200, json=study())
            assert req.url.params["query.cond"] == "synthetic condition"
            assert "filter.advanced" not in req.url.params
            token = req.url.params.get("pageToken")
            return httpx.Response(
                200,
                json={
                    "studies": [study("NCT00000002" if token else "NCT00000001")],
                    "totalCount": 2,
                    **({} if token else {"nextPageToken": "abc"}),
                },
            )

        client, transport = http(handler)
        async with client:
            adapter = ClinicalTrialsAdapter(transport)
            first = await adapter.search(query())
            assert first.next_cursor == "abc"
            second = await adapter.search(query(), first.next_cursor)
            assert second.records[0].external_id == "NCT00000002"
            assert (await adapter.fetch("NCT00000001")).external_id == "NCT00000001"

    asyncio.run(work())


def test_clinical_normalization_preserves_combined_phase_background_and_endpoint_definitions():
    data = study()
    parsed = normalize_study(parse_study(data))
    assert parsed.phase_tags == ("I", "II")
    assert parsed.interventions[0].role == "unknown"
    assert parsed.interventions[1].is_placebo
    assert parsed.interventions[2].role == "unknown"
    assert parsed.results is None and len(parsed.endpoints) == 2
    data["protocolSection"]["outcomesModule"]["primaryOutcomes"].reverse()
    assert {e.key for e in parsed.endpoints} == {
        e.key for e in normalize_study(parse_study(data)).endpoints
    }


def test_pubmed_search_fetch_and_abstract():
    async def work():
        def handler(req):
            if req.url.path.endswith("esearch.fcgi"):
                return httpx.Response(
                    200, json={"esearchresult": {"count": "1", "idlist": ["123456"]}}
                )
            assert req.url.params["id"] == "123456"
            return httpx.Response(200, content=XML)

        client, transport = http(handler)
        async with client:
            a = PubMedAdapter(transport)
            p = await a.search(query("pubmed"))
            assert p.total == 1 and p.next_cursor is None
            record = p.records[0]
            assert record.date_precision["published_at"] == "month"
            assert record.published_at.day == 30
            assert "Example study" in record.content
            assert normalize_publication(record)["trial_ids_mentioned"] == [
                "NCT00000001"
            ]

    asyncio.run(work())


def test_unsafe_xml_rejected():
    with pytest.raises(SourceProtocolError):
        parse_articles(
            b'<!DOCTYPE x [<!ENTITY a "bad">]><PubmedArticleSet>&a;</PubmedArticleSet>'
        )


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"esearchresult": {"count": "1", "idlist": []}},
        {"esearchresult": {"count": "0", "idlist": [], "errorlist": {"phrase": "bad"}}},
    ],
)
def test_pubmed_incomplete_not_no_matches(bad):
    async def work():
        client, h = http(lambda _: httpx.Response(200, json=bad))
        async with client:
            with pytest.raises(SourceProtocolError):
                await PubMedAdapter(h).search(query("pubmed"))

    asyncio.run(work())


def test_fda_enrichment_and_submission_not_approval():
    async def work():
        def handler(req):
            assert "products.active_ingredients.name" in req.url.params["search"]
            return httpx.Response(
                200,
                json={
                    "meta": {"results": {"total": 1}},
                    "results": [
                        {
                            "application_number": "NDA123456",
                            "submissions": [
                                {
                                    "submission_status": "AP",
                                    "submission_status_date": "20241213",
                                }
                            ],
                        }
                    ],
                },
            )

        client, h = http(handler)
        async with client:
            p = await FDAAdapter(h).search(query("fda", molecule_terms=("synthetic",)))
            assert p.records[0].published_at is None
            event = normalize_fda(p.records[0])[0]
            assert event["action_date"] == "2024-12-13" and event["requires_review"]

    asyncio.run(work())


@pytest.mark.parametrize(
    "body,empty",
    [
        ({"error": {"code": "NOT_FOUND", "message": "No matches found!"}}, True),
        ({"error": "wrong route"}, False),
    ],
)
def test_fda_404_distinguishes_empty_from_failure(body, empty):
    async def work():
        client, h = http(lambda _: httpx.Response(404, json=body))
        async with client:
            if empty:
                assert (
                    await FDAAdapter(h).search(
                        query("fda", molecule_terms=("unknown",))
                    )
                ).total == 0
            else:
                with pytest.raises(SourceProtocolError):
                    await FDAAdapter(h).search(
                        query("fda", molecule_terms=("unknown",))
                    )

    asyncio.run(work())


def test_pubchem_ambiguity_preserved():
    async def work():
        client, h = http(
            lambda _: httpx.Response(
                200, json={"PropertyTable": {"Properties": [{"CID": 1}, {"CID": 2}]}}
            )
        )
        async with client:
            p = await PubChemAdapter(h).search(
                query("pubchem", molecule_terms=("synthetic",))
            )
            assert [r.external_id for r in p.records] == ["1", "2"]

    asyncio.run(work())


def test_allowlist_redirect_and_rate_limit():
    async def work():
        client, h = http(lambda _: httpx.Response(429, headers={"Retry-After": "60"}))
        async with client:
            with pytest.raises(SourceProtocolError):
                await h.get("https://localhost/")
            with pytest.raises(RateLimitError) as exc:
                await h.get("https://clinicaltrials.gov/api/v2/studies")
            assert exc.value.retry_after == 60
        client, h = http(
            lambda _: httpx.Response(302, headers={"Location": "http://localhost/"})
        )
        async with client:
            with pytest.raises(SourceProtocolError):
                await h.get("https://clinicaltrials.gov/api/v2/studies")

    asyncio.run(work())


def test_response_size_limit():
    async def work():
        client, h = http(
            lambda _: httpx.Response(200, content=b"a" * 100), max_bytes=50
        )
        async with client:
            with pytest.raises(SourceProtocolError):
                await h.get("https://clinicaltrials.gov/api/v2/studies")

    asyncio.run(work())


def test_date_precision_and_cutoff():
    dt, precision = conservative_date("2024-02")
    assert dt.day == 29 and precision == "month"
    record = parse_study(study())
    assert not observed_at(record, DAY)
    assert conservative_date("invalid") == (None, "unknown")
    assert not observed_at(
        SimpleNamespace(
            fetched_at=datetime(2024, 12, 1, tzinfo=UTC),
            published_at=datetime(2024, 1, 1, tzinfo=UTC),
            updated_at=None,
        ),
        DAY,
    )


def test_manual_does_not_claim_negative_coverage():
    async def work():
        a = ManualImportAdapter("jrct")
        assert a.batch().truncated
        with pytest.raises(UnsupportedOperation):
            await a.search(query("jrct"))

    asyncio.run(work())


@pytest.mark.parametrize(
    "value,target,expected", [("620", "nmol/L", "21.6380"), ("0", "nmol/L", "0")]
)
def test_biomarker_conversion(value, target, expected):
    assert convert("androstenedione", value, "ng/dL", target) == Decimal(expected)


def test_dosage_cannot_be_converted_as_concentration():
    with pytest.raises(ValueError):
        convert("cortisol", "35", "mg/day", "nmol/L")


def test_planner_does_not_depend_on_known_molecules():
    dictionary = {
        "name_en": "CAH",
        "aliases": [],
        "search_queries": {"clinicaltrials": ["broad search"]},
    }
    run = SimpleNamespace(
        parameters={"disease_dictionary": dictionary, "countries": ["US"]},
        disease_id=ID,
        period_start=DAY,
        period_end=DAY,
        as_of=DAY,
    )
    assert plan_queries(run, "clinicaltrials")[0].expression == "broad search"
    assert not plan_queries(run, "fda")
    assert plan_queries(run, "fda", molecule_terms=["x", "x", "y"])[
        1
    ].molecule_terms == ("y",)


@pytest.mark.parametrize(
    "scenario", ["success", "limit", "repeat", "empty", "failure", "historical"]
)
def test_collection_coverage(scenario):
    class Adapter:
        key = "clinicaltrials"
        capabilities = AdapterCapabilities()

        async def search(self, q, cursor=None):
            if scenario == "failure":
                raise RateLimitError(60)
            if scenario == "empty":
                return SearchPage(total=0)
            r = parse_study(study("NCT00000002" if cursor else "NCT00000001"))
            return SearchPage(
                records=(r,),
                total=2,
                next_cursor="abc" if scenario == "repeat" or not cursor else None,
            )

    async def store(records):
        ids = tuple(uuid4() for _ in records)
        return StoredPage(ids, () if scenario == "historical" else ids)

    result = asyncio.run(
        collect_query(Adapter(), query(limit=1 if scenario == "limit" else 5), store)
    )
    assert result.complete == (scenario in {"success", "empty"})
    if scenario == "failure":
        assert (
            result.temporary
            and result.retry_after == 60
            and result.query_log(query())["records_count"] is None
        )
    if scenario == "empty":
        assert result.query_log(query())["status"] == "no_matches"
    if scenario == "historical":
        assert not result.eligible_ids


def test_dictionaries_and_reference_separated():
    dictionaries = ROOT / "data" / "dictionaries"
    molecules = json.loads(
        (dictionaries / "molecules.json").read_text(encoding="utf-8")
    )["molecules"]
    assert match_aliases("CRN04894", molecules) == ["atumelnant"]
    assert match_identifier("UNII", "MFT24BX55I", molecules) == ["crinecerfont"]
    reference = json.loads(
        (ROOT / "tests/fixtures/golden_dataset/team_reference.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(reference["events"]) == 27 and len(reference["studies"]) == 7
    assert {s["nct"] for s in reference["studies"]} >= {"NCT07144163", "NCT07159841"}


def test_registry_catalog_matches():
    registry = build_registry(None)
    rows = json.loads(
        (ROOT / "data/dictionaries/sources.json").read_text(encoding="utf-8")
    )["sources"]
    assert set(registry.keys()) == {r["name"] for r in rows}


def test_clinicaltrials_geography_is_sent_to_api():
    async def check():
        def handler(request):
            assert request.url.params["filter.advanced"] == 'AREA[LocationCountry]"China" OR AREA[LocationCountry]"Japan"'
            return httpx.Response(200, json={"studies": [], "totalCount": 0})
        client, source = http(handler)
        try:
            page = await ClinicalTrialsAdapter(source).search(query(countries=("CN", "JP")))
            assert page.total == 0
        finally:
            await client.aclose()
    asyncio.run(check())
