import pytest
from fastapi.testclient import TestClient

from radar_ai.core.config import Settings
from radar_ai.main import create_app
from radar_ai.schemas.contracts import Usage


class PlannerProvider:
    def __init__(self):
        self.calls = 0

    async def structured(self, model, prompt, output_type, context):
        self.calls += 1
        assert "INPUT DATA:" in prompt
        assert "Never guess" in prompt
        if "ambiguous query" in prompt:
            result = {
                "alternatives": ["Test variant A", "Test variant B"],
                "ambiguities": ["Which variant?"],
            }
        else:
            result = {
                "profile": {
                    "name": "Тестовое заболевание",
                    "name_en": "Test diagnosis",
                    "subtype": None,
                    "aliases": [
                        {"name": "TD", "language": "en", "kind": "abbreviation"}
                    ],
                }
            }
        return output_type.model_validate(result), Usage(
            requests=1, input_tokens=100, output_tokens=50
        )


@pytest.mark.parametrize(
    ("query", "status"),
    [("single query", "completed"), ("ambiguous query", "partial")],
)
def test_disease_prepare_returns_structured_draft_or_clarification(query, status):
    settings = Settings(_env_file=None, ai_service_token="x" * 40, groq_api_key="fake")
    provider = PlannerProvider()
    with TestClient(create_app(settings, provider)) as client:
        path = "/internal/v1/diseases/prepare"
        body = {"query": query, "language": "en"}
        assert client.post(path, json=body).status_code == 401
        result = client.post(
            path, json=body, headers={"Authorization": "Bearer " + "x" * 40}
        )
    assert result.status_code == 200
    data = result.json()
    assert data["status"] == status
    assert data["usage"]["requests"] == provider.calls == 1
    if status == "partial":
        assert data["result"]["profile"] is None
        assert len(data["result"]["alternatives"]) == 2
    else:
        assert data["result"]["profile"]["name_en"] == "Test diagnosis"
