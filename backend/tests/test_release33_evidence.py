import json
from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from radar.adapters.dailymed import parse_label
from radar.adapters.errors import SourceProtocolError
from radar.market.parameter_resolver import cohort_proposal, parameter_drafts
from radar.pipeline.logic import canonical_candidate, clinical_observations
from radar.pipeline.numeric_evidence import quoted_scalar, supports_numbers
from radar.pipeline.research_web import normalize_document
from radar.pipeline.retrieval import lexical_shortlist
from radar.pipeline.structured_facts import label_facts, registry_safety
from test_pipeline_logic import DICT, fixture_record


def test_crossover_accepts_the_experimental_drug_and_rejects_ambiguous_combination():
    row = fixture_record()
    interventions = row.raw_payload["protocolSection"]["armsInterventionsModule"]
    interventions["armGroups"][0]["label"] = "Example agonist treatment"
    interventions["interventions"] = [
        {
            "name": "Example agonist/Placebo",
            "type": "DRUG",
            "otherNames": ["EXM001"],
            "armGroupLabels": ["Example agonist treatment", "C"],
        }
    ]
    dictionary = [{"name": "Example agonist", "aliases": ["EXM001"]}]
    studies, events, _ = clinical_observations(row, DICT, dictionary)
    assert [s.candidate for s in studies] == ["Example agonist"]
    assert studies[0].design["registry_intervention"]["experimental_arm_labels"] == [
        "Example agonist treatment"
    ]
    assert {e.candidate for e in events} == {"Example agonist"}
    interventions["interventions"].append(
        {
            "name": "Second drug",
            "type": "DRUG",
            "armGroupLabels": ["Example agonist treatment"],
        }
    )
    assert clinical_observations(row, DICT, dictionary)[0] == []
    assert canonical_candidate("EXM-001", [], dictionary) == "Example agonist"


def test_retrieval_keeps_registered_alias_boundary():
    def row(content):
        return SimpleNamespace(
            id=uuid4(),
            url="https://example.org/report",
            content=content,
            fetched_at=datetime.now(UTC),
            published_at=None,
            updated_at=None,
        )

    wanted = row("EXM-001 price 1000 rubles per package.")
    other_drug = row("EXM-0012 price 2000 rubles per package.")
    corpus = lexical_shortlist(
        {"name": "Example agonist", "aliases": ["EXM001"]},
        [wanted, other_drug],
        [],
        ("market_economics",),
    )
    assert {ref["source_record_id"] for ref in corpus} == {str(wanted.id)}


@pytest.mark.parametrize(
    ("statement", "quote", "expected"),
    [
        ("1 234,56 мг/сут", "1,234.56 mg/day", True),
        ("−42,5 нг/дл", "-42.5 ng/dL", True),
        ("фаза 2", "phase II", True),
        ("7 – 10%", "7–10 percent", True),
        ("30.01.2026", "2026-01-30", True),
        ("NCT01234567", "NCT01234568", False),
        ("7–10%", "7% and 10%", False),
        ("12%", "12 patients", False),
        ("12 мг", "12 g", False),
        ("12", "112", False),
        ("1234", "1,234", False),
        ("42", "−42", False),
    ],
)
def test_numeric_claims_preserve_literal_meaning(statement, quote, expected):
    assert (
        supports_numbers({"statement": statement, "evidence": [{"quote": quote}]})
        is expected
    )


def test_observation_cannot_extract_a_number_from_identifier_range_or_date():
    assert not quoted_scalar("42", ["10–42%"])
    assert not quoted_scalar("31", ["2026-01-31"])
    assert not quoted_scalar("12345678", ["NCT12345678"])
    assert quoted_scalar("1200.5", ["1 200,50 пациентов"])


def test_document_tables_and_structured_formats():
    assert "Доза | 50 мг" in normalize_document(
        "<table><tr><th>Доза</th><td>50 <b>мг</b></td></tr></table><script>drop</script>",
        "text/html",
    )
    assert '"result": 12' in normalize_document('{"result":12}', "application/json")
    assert "<table>12</table>" in normalize_document(
        "<table>12</table>", "application/xml"
    )
    with pytest.raises(ValueError, match="declarations"):
        normalize_document(
            '<!DOCTYPE sku [<!ENTITY x "123">]><sku>&x;</sku>', "application/xml"
        )


SET_ID = UUID("5d5a4f05-755c-464d-b080-ef311ef01b14")
SPL = f'''<document xmlns="urn:hl7-org:v3">
  <title>Experimental test label</title><setId root="{SET_ID}"/><effectiveTime value="20240130"/>
  <manufacturedProduct><manufacturedProduct><name>Test product</name><formCode displayName="CAPSULE"/>
    <ingredient classCode="ACTIB"><quantity><numerator unit="mg" value="10"/><denominator unit="1" value="1"/></quantity>
      <ingredientSubstance><name>Example agonist</name></ingredientSubstance></ingredient>
    <asContent><quantity><numerator unit="1" value="30"/><denominator value="1"/></quantity>
      <containerPackagedProduct><code code="0000-0001-01"/></containerPackagedProduct></asContent>
    <asContent><quantity><numerator unit="mL" value="20"/><denominator value="1"/></quantity>
      <containerPackagedProduct><code code="invalid-dimension"/></containerPackagedProduct></asContent>
  </manufacturedProduct></manufacturedProduct>
  <section><code code="34068-7"/><text><paragraph>The recommended dosage for adults is 10 mg orally, twice daily.</paragraph></text></section>
</document>'''.encode()


def test_daily_med_pack_and_dose_are_derived_only_from_attributable_label():
    label = parse_label(SPL, SET_ID)
    row = SimpleNamespace(id=uuid4(), **label.model_dump())
    assert len(label.raw_payload["products"][0]["packages"]) == 1
    assert label_facts(row, {"different drug"}, date(2026, 12, 3)) == []
    assert label_facts(row, {"example agonist"}, date(2024, 1, 29)) == []
    facts = label_facts(row, {"example agonist"}, date(2026, 12, 3))[0]
    drafts = parameter_drafts(facts["observations"])
    assert drafts["daily_dose"]["value"] == "20"
    assert drafts["package_amount"]["value"] == "300"
    assert drafts["daily_dose"]["origin"] == "derived"
    assert drafts["package_amount"]["country"] == "US"
    assert drafts["package_amount"]["date"] == "2024-01-30"
    with pytest.raises(SourceProtocolError):
        parse_label(b"<!DOCTYPE document>" + SPL, SET_ID)


def test_only_explicit_national_counts_are_proposed_from_disease_observations():
    observation = {
        "key": "population",
        "unit": "пациентов",
        "value": "1 200",
        "scope": "Регистр, полный охват",
        "country": "RU",
        "observation_scope": "disease",
        "evidence": [
            {
                "source_record_id": "registry",
                "quote": "В России зарегистрировано 1 200 пациентов.",
            }
        ],
    }
    assert parameter_drafts([observation])["population"]["value"] == "1200"
    assert not parameter_drafts([{**observation, "scope": "Среди новорождённых"}])
    assert not parameter_drafts([{**observation, "country": "US"}])
    assert not parameter_drafts([{**observation, "observation_scope": "candidate"}])
    assert not parameter_drafts(
        [{**observation, "key": "net_price", "unit": "USD/pack"}]
    )


def test_cohort_has_age_condition_and_criteria_but_never_enrollment_as_population():
    result = {
        "studies": [
            {
                "id": "test",
                "enrollment": 28,
                "design": {"registry_conditions": ["Disease subtype"]},
            }
        ],
        "cohorts": [
            {
                "study_id": "test",
                "kind": "study",
                "name": "NCT00000001",
                "criteria": {
                    "source_record_id": "record",
                    "eligibility": {
                        "minimumAge": "18 Years",
                        "maximumAge": "60 Years",
                        "eligibilityCriteria": "Inclusion Criteria: Adults\nExclusion Criteria: Conditions",
                    },
                },
            }
        ],
    }
    draft = cohort_proposal({"name": "Example", "study_ids": ["test"]}, result)
    assert draft["inclusion_text"] == "Adults"
    assert draft["exclusion_text"] == "Conditions"
    assert draft["age_min"] == "18"
    assert draft["condition"] == "Disease subtype"
    assert "population" not in draft


def test_structured_safety_keeps_group_denominators_and_cutoff():
    row = fixture_record()
    row.url = "https://clinicaltrials.gov/study/NCT00000001"
    row.raw_payload["resultsSection"]["adverseEventsModule"] = {
        "eventGroups": [
            {
                "title": "Arm A",
                "seriousNumAffected": 0,
                "seriousNumAtRisk": 20,
                "otherNumAffected": 2,
                "otherNumAtRisk": 19,
                "deathsNumAffected": 2,
                "deathsNumAtRisk": 1,
            }
        ],
    }
    assert registry_safety(row, uuid4(), date(2024, 6, 1)) == []
    groups = registry_safety(row, uuid4(), date(2024, 6, 2))
    assert [(g["affected"], g["at_risk"]) for g in groups] == [(0, 20), (2, 19)]


def test_collection_deadline_keeps_already_stored_pages():
    import asyncio

    from radar.adapters.schemas import (
        AdapterCapabilities,
        RawSourceRecord,
        SearchPage,
        SearchQuery,
    )
    from radar.pipeline.collector import StoredPage, collect_query

    record_id = uuid4()

    class Adapter:
        key = "test"
        capabilities = AdapterCapabilities()

        async def search(self, query, cursor=None):
            if cursor:
                await asyncio.Future()
            record = RawSourceRecord(
                source_key=self.key,
                external_id="first",
                url="https://example.org/study/first",
                content="Evidence from the first page",
            )
            return SearchPage(records=(record,), total=2, next_cursor="2")

    async def store(records):
        assert [r.external_id for r in records] == ["first"]
        return StoredPage((record_id,), (record_id,))

    async def check():
        today = datetime.now(UTC).date()
        query = SearchQuery(
            source_key="test",
            expression="Disease",
            disease_id=uuid4(),
            period_start=today,
            period_end=today,
            as_of=today,
        )
        result = await collect_query(
            Adapter(), query, store, deadline=asyncio.get_running_loop().time() + 0.05
        )
        assert not result.complete
        assert result.error == "COLLECTION_TIME_BUDGET"
        assert result.eligible_ids == {record_id}

    asyncio.run(check())


def test_joint_retrieval_reserves_published_safety_and_clinical_outcomes():
    measures = [
        {"type": "PRIMARY", "title": f"Primary endpoint {i}", "classes": [{"measurements": [{"value": str(i)}]}]}
        for i in range(1, 5)
    ]
    adverse = {"eventGroups": [{"title": "Arm A", "seriousNumAffected": 1, "seriousNumAtRisk": 20}]}
    payload = {
        "protocolSection": {"identificationModule": {"briefTitle": "Example agonist trial"}},
        "resultsSection": {
            "outcomeMeasuresModule": {"outcomeMeasures": measures},
            "adverseEventsModule": adverse,
        },
    }
    row = SimpleNamespace(
        id=uuid4(), url="https://clinicaltrials.gov/study/NCT00000001",
        raw_payload=payload, content=json.dumps(payload, ensure_ascii=False, sort_keys=True),
        fetched_at=datetime.now(UTC), published_at=None, updated_at=None,
    )
    job = {"name": "Example agonist", "records": [str(row.id)]}
    fragments = lexical_shortlist(job, [row], [], ("clinical", "safety"), limit=3)
    assert '"measurements"' in fragments[0]["text"]
    assert '"seriousNumAffected"' in fragments[1]["text"]
    assert len(fragments) <= 3
    for fragment in fragments:
        start, end = map(int, fragment["locator"].removeprefix("content[").removesuffix("]").split(":"))
        assert row.content[start:end] == fragment["text"]


def test_registry_json_quote_supports_exact_measurement_and_unit():
    from radar.pipeline.numeric_evidence import registry_numeric_facts
    payload = {"title": "Outcome", "unitOfMeasure": "mg/dL",
               "groups": [{"id": "OG000", "title": "Treatment"}],
               "classes": [{"categories": [{"measurements": [{"groupId": "OG000", "value": "12.5"}]}]}]}
    quote = json.dumps(payload, sort_keys=True)
    evidence = [{"quote": quote}]
    assert supports_numbers({"statement": "Значение 12,5 мг/дл", "evidence": evidence})
    assert not supports_numbers({"statement": "Значение 12,5 г/дл", "evidence": evidence})
    assert not supports_numbers({"statement": "Значение 125 мг/дл", "evidence": evidence})
    assert not registry_numeric_facts(quote[1:])
    payload["classes"][0]["categories"][0]["measurements"][0]["groupId"] = "OG999"
    assert not registry_numeric_facts(json.dumps(payload))


def test_source_uuid_is_not_a_medical_numeric_fact():
    rid = str(uuid4())
    evidence = [{"source_record_id": rid, "quote": "12 mg"}]
    assert supports_numbers({"statement": f"12 мг (источник {rid})", "evidence": evidence})
    assert not supports_numbers({"statement": f"13 мг (источник {rid})", "evidence": evidence})


def test_malformed_registry_quote_does_not_break_validation():
    from radar.pipeline.numeric_evidence import registry_numeric_facts
    for invalid in [
        {"title": "Outcome", "unitOfMeasure": "mg", "groups": None},
        {"title": "Outcome", "unitOfMeasure": "mg", "classes": 3},
        {"title": "Outcome", "unitOfMeasure": "mg",
         "classes": [{"categories": [{"measurements": [{"groupId": []}]}]}]},
    ]:
        assert not registry_numeric_facts(json.dumps(invalid))
