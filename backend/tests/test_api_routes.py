"""HTTP contract tests; use dependency overrides, never a real registry or LLM."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from radar import dependencies as deps
from radar.api import health
from radar.api.exception_handlers import register_exception_handlers
from radar.api.router import api_router
from radar.api.routers import runs
from radar.core.exceptions.diseases import DiseaseNotFoundError
from radar.core.security.principal import CurrentUser
from radar.schemas.diseases import DiseaseRead
from radar.schemas.runs import RunAccepted
from radar.services.exports import ExportFile

ID = UUID(int=1)
OTHER_ID = UUID(int=2)
PREFIX = "/api/v1"
PRINCIPAL = CurrentUser(ID, "test-admin", "admin", OTHER_ID)


@pytest.fixture
def api():
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(api_router, prefix=PREFIX)
    app.dependency_overrides[deps.get_current_user] = lambda: PRINCIPAL
    return app


def override(app, dependency, value):
    async def provide():
        return value

    app.dependency_overrides[dependency] = provide


def test_openapi_contract(api):
    spec = api.openapi()
    methods = {"get", "post", "patch", "put", "delete"}
    operations = {
        (path, method)
        for path, data in spec["paths"].items()
        for method in data
        if method in methods
    }
    assert {
        (PREFIX + "/diseases/prepare", "post"),
        (PREFIX + "/diseases/{disease_id}/publish", "post"),
        (PREFIX + "/dossiers/{dossier_id}/target-cohort", "post"),
        (PREFIX + "/exports/comparison", "post"),
    } <= operations
    assert (PREFIX + "/snapshots/compare", "get") in operations
    assert (PREFIX + "/market/scenarios/{scenario_id}", "patch") in operations
    assert spec["paths"][PREFIX + "/runs"]["post"]["responses"]["202"]
    assert spec["paths"][PREFIX + "/diseases"]["post"]["responses"]["201"]
    assert "ErrorResponse" in spec["components"]["schemas"]


def test_disease_list_and_query_validation(api):
    service = AsyncMock()
    service.list.return_value = {"items": [], "total": 0, "limit": 5, "offset": 2}
    override(api, deps.get_disease_service, service)
    with TestClient(api) as client:
        response = client.get(
            PREFIX + "/diseases", params={"q": "CAH", "limit": 5, "offset": 2}
        )
        assert response.status_code == 200
        assert response.json()["total"] == 0
        service.list.assert_awaited_once_with(
            q="CAH", limit=5, offset=2, current_user=PRINCIPAL
        )
        for query in ({"limit": 101}, {"offset": -1}, {"unexpected": "x"}):
            assert client.get(PREFIX + "/diseases", params=query).status_code == 422
        assert service.list.await_count == 1


def test_disease_create_and_missing(api):
    service = AsyncMock()
    service.create.return_value = DiseaseRead(
        id=ID, name="ВДКН", name_en="CAH", version=1
    )
    service.get_by_id.side_effect = DiseaseNotFoundError()
    override(api, deps.get_disease_service, service)
    with TestClient(api) as client:
        response = client.post(
            PREFIX + "/diseases", json={"name": "ВДКН", "name_en": "CAH"}
        )
        assert response.status_code == 201
        assert response.json()["id"] == str(ID)
        assert service.create.await_args.args[0].name_en == "CAH"
        missing = client.get(f"{PREFIX}/diseases/{ID}")
        assert missing.status_code == 404
        assert missing.json()["code"] == "DISEASE_NOT_FOUND"
        assert client.get(PREFIX + "/diseases/not-a-uuid").status_code == 422


def test_historical_queries_require_run_and_forward_repeated_phases(api):
    service = AsyncMock()
    service.list.return_value = {"items": [], "total": 0, "limit": 20, "offset": 0}
    override(api, deps.get_candidate_service, service)
    with TestClient(api) as client:
        assert client.get(PREFIX + "/candidates").status_code == 422
        assert (
            client.get(
                PREFIX + "/candidates",
                params={"run_id": str(ID), "age_min": 50, "age_max": 10},
            ).status_code
            == 422
        )
        response = client.get(
            PREFIX + "/candidates",
            params=[
                ("run_id", str(ID)),
                ("phase", "I"),
                ("phase", "II"),
                ("has_results", "false"),
            ],
        )
        assert response.status_code == 200
        kwargs = service.list.await_args.kwargs
        assert kwargs["run_id"] == ID
        assert kwargs["phase"] == ["I", "II"]
        assert kwargs["has_results"] is False
        assert service.list.await_count == 1


def test_snapshot_compare_route_precedes_uuid(api):
    service = AsyncMock()
    service.compare.return_value = {
        "from_run_id": ID,
        "to_run_id": OTHER_ID,
        "added_events": [],
        "removed_events": [],
        "changed_events": [],
        "added_candidates": [],
        "removed_candidates": [],
        "coverage_changes": [],
        "limitations": [],
    }
    override(api, deps.get_snapshot_service, service)
    with TestClient(api) as client:
        response = client.get(
            PREFIX + "/snapshots/compare",
            params={"from_run_id": str(ID), "to_run_id": str(OTHER_ID)},
        )
        assert response.status_code == 200
        service.compare.assert_awaited_once_with(ID, OTHER_ID, current_user=PRINCIPAL)
        service.get_by_id.assert_not_awaited()


def run_payload():
    day = datetime.now(UTC).date().isoformat()
    return {
        "disease_id": str(ID),
        "period_start": day,
        "period_end": day,
        "as_of": day,
        "source_ids": [str(OTHER_ID)],
        "countries": ["US"],
        "event_kinds": ["protocol_published"],
    }


def test_run_no_executor_does_not_create_pending(api, monkeypatch):
    service = AsyncMock()
    override(api, deps.get_run_service, service)
    monkeypatch.setattr(runs, "load_factory", lambda: None)
    with TestClient(api) as client:
        response = client.post(PREFIX + "/runs", json=run_payload())
    assert response.status_code == 503
    assert response.json()["code"] == "PIPELINE_UNAVAILABLE"
    service.create.assert_not_awaited()


@pytest.mark.parametrize("published", [True, False])
def test_run_commits_then_enqueues(api, monkeypatch, published):
    service = AsyncMock()
    calls = []

    async def create(*args, **kwargs):
        calls.append("committed")
        return RunAccepted(id=ID)

    async def publish(*args):
        calls.append("enqueue")
        assert args[0] == ID
        assert args[1] == service.create.await_args.kwargs["trace_id"]
        return published

    service.create.side_effect = create
    task = AsyncMock(side_effect=publish)
    monkeypatch.setattr(runs, "load_factory", lambda: object())
    monkeypatch.setattr(runs, "enqueue", task)
    override(api, deps.get_run_service, service)
    with TestClient(api) as client:
        response = client.post(PREFIX + "/runs", json=run_payload())
    assert response.status_code == 202
    assert response.json() == {"id": str(ID), "status": "pending"}
    assert calls == ["committed", "enqueue"]


def test_export_returns_bytes(api):
    service = AsyncMock()
    service.export.return_value = ExportFile(
        "example.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        b"PK-test",
    )
    override(api, deps.get_export_service, service)
    with TestClient(api) as client:
        response = client.post(
            PREFIX + "/exports",
            json={"resource_type": "run", "resource_id": str(ID), "format": "xlsx"},
        )
    assert response.status_code == 200
    assert response.content == b"PK-test"
    assert response.headers["content-disposition"].startswith("attachment;")
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats")


def test_health_reads_database(api, monkeypatch):
    session = AsyncMock()
    redis = AsyncMock()
    monkeypatch.setattr(health, "create_redis", lambda: redis)
    override(api, deps.get_session, session)
    with TestClient(api) as client:
        response = client.get(PREFIX + "/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "database": "ok"}
        assert str(session.execute.await_args.args[0]) == "SELECT 1"
        session.execute.side_effect = OperationalError(
            "SELECT 1", {}, Exception("private")
        )
        response = client.get(PREFIX + "/health")
        assert response.status_code == 503
        assert response.json()["code"] == "DATABASE_UNAVAILABLE"
        assert "private" not in response.text
