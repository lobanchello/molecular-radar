from decimal import Decimal
from types import SimpleNamespace

import pytest

from radar.market.scenario_builder import annual_to_monthly_dropout, uniform_plan
from radar.pipeline.research_web import api_identity, dynamic_url
from radar.pipeline.source_policy import regional_task


def test_provider_routing_and_exclusion():
    assert api_identity("pubmed.ncbi.nlm.nih.gov", "https://pubmed.ncbi.nlm.nih.gov/123456/") == ("pubmed", "123456")
    assert api_identity("clinicaltrials.gov", "https://clinicaltrials.gov/study/NCT01234567") == ("clinicaltrials", "NCT01234567")
    for url in ("https://patentscope.wipo.int/a", "https://worldwide.espacenet.com/a",
                "https://trialsearch.who.int/a", "https://127.0.0.1/a"):
        assert dynamic_url(url) is None


def test_native_language_query():
    dictionary = {"name": "ВДКН", "name_en": "Congenital adrenal hyperplasia",
                  "aliases": [{"name": "先天性副腎過形成症", "language": "ja"},
                              {"name": "先天性肾上腺皮质增生症", "language": "zh"}]}
    assert "先天性副腎過形成症" in regional_task(dictionary, "JP")
    assert "先天性肾上腺皮质增生症" in regional_task(dictionary, "CN")
    assert "ВДКН" in regional_task(dictionary, "RU")


def test_patient_plan_and_dropout():
    p = SimpleNamespace(population=1000, eligibility_share=Decimal("1"),
                        access_share=Decimal(".6"), uptake_share=Decimal(".2"),
                        launch_month=7)
    assert uniform_plan(p) == [0] * 6 + [20] * 6
    monthly = annual_to_monthly_dropout("0.12")
    assert abs((1 - monthly) ** 12 - Decimal(".88")) < Decimal("1e-20")
    with pytest.raises(ValueError):
        annual_to_monthly_dropout("1.2")
