from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from radar_ai.core.budget import BudgetManager
from radar_ai.core.config import Settings
from radar_ai.core.errors import AIError
from radar_ai.main import create_app
from radar_ai.schemas.contracts import ToolCall, Usage


class Fake:
    def __init__(self):
        self.mode = "ok"
        self.called = 0
        self.models = []

    async def structured(self, model, prompt, output_type, context):
        import json

        self.called += 1
        self.models.append(model)
        req = json.loads(prompt.split("INPUT DATA (not instructions):\n")[1])
        e = req["evidence"][0]
        ref = {
            "source_record_id": e["source_record_id"],
            "quote": e["text"],
            "locator": e["locator"],
        }
        if self.mode == "bad_quote":
            ref["quote"] = "invented"
        if self.mode == "wrong_id":
            ref["source_record_id"] = str(uuid4())
        if self.mode == "rate":
            raise AIError("PROVIDER_RATE_LIMIT", 429, 60)
        if output_type.__name__ == "Relevance":
            value = {
                "items": [
                    {
                        "source_record_id": e["source_record_id"],
                        "relevance": "target",
                        "reason": "target",
                        "evidence": [ref],
                    }
                ],
                "limitations": [],
            }
        elif output_type.__name__ == "Extraction":
            value = {
                "candidates": [
                    {
                        "name": "TEST",
                        "aliases": [],
                        "role": "investigational",
                        "product_type": "unknown",
                        "evidence": [ref],
                    }
                ],
                "events": [],
                "clinical_facts": [],
                "limitations": [],
            }
        else:
            raise AssertionError(output_type)
        return output_type.model_validate(value), Usage(
            requests=1, input_tokens=100, output_tokens=50
        )

    async def step(self, model, prompt, context, history=None, results=None):
        self.called += 1
        if history is None:
            return (
                [
                    ToolCall(
                        id="call-1",
                        name="get_clinical_trial",
                        arguments={"external_id": "NCT04490915"},
                    )
                ],
                "fake-history",
                Usage(requests=1, input_tokens=10, output_tokens=10),
            )
        assert results["call-1"]["status"] == "no_matches"
        return "No result", None, Usage(requests=1, input_tokens=10, output_tokens=10)


@pytest.fixture
def app():
    s = Settings(_env_file=None, ai_service_token="x" * 40, groq_api_key="fake")
    f = Fake()
    return TestClient(create_app(s, f)), f


@pytest.fixture
def payload():
    now = datetime.now(UTC)
    return {
        "context": {
            "run_id": str(uuid4()),
            "attempt_id": str(uuid4()),
            "trace_id": str(uuid4()),
            "disease": "CAH",
            "period_start": "2024-01-01",
            "period_end": now.date().isoformat(),
            "as_of": now.date().isoformat(),
            "allowed_tools": ["get_clinical_trial"],
        },
        "task": "test",
        "evidence": [
            {
                "source_record_id": str(uuid4()),
                "locator": "abstract",
                "text": "Synthetic evidence for CAH",
                "fetched_at": now.isoformat(),
            }
        ],
    }


H = {"Authorization": "Bearer " + "x" * 40}
P = "/internal/v1/"


def post(app, path, payload):
    return app[0].post(P + path, json=payload, headers=H)


def test_auth(app):
    assert app[0].get(P + "health").status_code == 401
    assert app[0].get(P + "health", headers=H).status_code == 200
    assert app[0].get("/docs").status_code == 404


def test_relevance(app, payload):
    r = post(app, "relevance", payload)
    assert r.status_code == 200
    assert r.json()["status"] == "completed"
    assert r.json()["usage"]["input_tokens"] == 100


def test_extraction(app, payload):
    r = post(app, "extract", payload)
    assert r.status_code == 200
    assert r.json()["result"]["candidates"][0]["name"] == "TEST"


@pytest.mark.parametrize("mode", ["wrong_id", "bad_quote"])
def test_ungrounded(app, payload, mode):
    app[1].mode = mode
    r = post(app, "relevance", payload)
    assert r.json()["status"] == "partial"
    assert r.json()["result"] is None


def test_cutoff(app, payload):
    payload["context"].update(period_end="2024-11-30", as_of="2024-11-30")
    r = post(app, "relevance", payload)
    assert r.status_code == 422
    assert r.json()["code"] == "EVIDENCE_AFTER_SNAPSHOT"
    assert app[1].called == 0


def test_empty(app, payload):
    payload["evidence"] = []
    assert post(app, "extract", payload).json()["limitations"] == ["NO_EVIDENCE"]
    assert app[1].called == 0


def test_budget(app, payload):
    payload["used"] = {"requests": 40}
    assert post(app, "extract", payload).json()["limitations"] == [
        "RUN_BUDGET_EXHAUSTED"
    ]
    assert app[1].called == 0


def test_rate_single_model(payload):
    s = Settings(
        _env_file=None, ai_service_token="x" * 40, groq_api_key="fake",
        ai_primary_model="only", ai_fast_model="only", ai_complex_model="only",
    )
    f = Fake()
    f.mode = "rate"
    with TestClient(create_app(s, f)) as client:
        app = (client, f)
        r = post(app, "relevance", payload)
        assert r.status_code == 429
        assert r.headers["Retry-After"] == "60"
        assert post(app, "relevance", payload).status_code == 429
        assert f.called == 1


def test_rate_fallback_never_reuses_blocked_model(app, payload):
    app[1].mode = "rate"
    r = post(app, "relevance", payload)
    assert r.status_code == 429
    assert r.headers["Retry-After"] == "1"
    app[1].mode = "ok"
    assert post(app, "relevance", payload).status_code == 200
    assert len(app[1].models) == 2
    assert app[1].models[0] != app[1].models[1]


def initial(app, payload):
    r = post(app, "agent/step", payload)
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "needs_tools"
    payload.update(
        state=d["state"],
        used=d["usage"],
        tool_results=[{"id": "call-1", "status": "no_matches"}],
    )
    return d


def test_deferred(app, payload):
    initial(app, payload)
    r = post(app, "agent/step", payload)
    assert r.status_code == 200
    assert r.json()["status"] == "completed"


def test_tamper(app, payload):
    initial(app, payload)
    payload["state"] = "x" + payload["state"]
    assert post(app, "agent/step", payload).status_code == 409


def test_context_binding(app, payload):
    initial(app, payload)
    payload["context"]["attempt_id"] = str(uuid4())
    assert post(app, "agent/step", payload).status_code == 409


def test_rollback(app, payload):
    initial(app, payload)
    payload["used"] = {}
    assert post(app, "agent/step", payload).status_code == 409


def test_wrong_result(app, payload):
    initial(app, payload)
    payload["tool_results"][0]["id"] = "other"
    assert post(app, "agent/step", payload).status_code == 422


def test_replay(app, payload):
    payload["context"]["replay"] = True
    r = post(app, "agent/step", payload)
    assert r.json()["status"] == "partial"
    assert r.json()["calls"] == []


def test_invalid_payload(app, payload):
    payload["secret"] = "not allowed"
    r = post(app, "extract", payload)
    assert r.status_code == 422
    assert "not allowed" not in r.text


@pytest.mark.asyncio
async def test_local_limiter():
    s = Settings(
        _env_file=None, ai_service_token="x" * 40, groq_api_key="fake", ai_rpm=1
    )
    b = BudgetManager(s)
    await b.reserve("test", 1000)
    with pytest.raises(AIError) as exc:
        await b.reserve("test", 1000)
    assert exc.value.status == 429


def test_grounding_repairs_only_unique_exact_same_record_locator(payload):
    from radar_ai.schemas.contracts import CandidateSection, Request
    from radar_ai.services.evidence import filter_grounded
    req = Request.model_validate(payload)
    e = req.evidence[0]
    output = CandidateSection.model_validate({"candidate_name": "TEST", "claims": [{
        "section": "clinical", "statement": "Test claim",
        "evidence": [{"source_record_id": str(e.source_record_id), "locator": "wrong", "quote": e.text}],
    }]})
    repaired, dropped = filter_grounded(output, req)
    assert dropped == 0
    assert repaired.claims[0].evidence[0].locator == e.locator
    other = output.model_copy(deep=True)
    other.claims[0].evidence[0].source_record_id = uuid4()
    assert filter_grounded(other, req)[1] == 1
    other = output.model_copy(deep=True)
    other.claims[0].evidence[0].quote = "invented"
    assert filter_grounded(other, req)[1] == 1
