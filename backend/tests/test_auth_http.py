"""Real FastAPI contracts; database services mocked only for transport tests."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from radar import dependencies as deps
from radar.api.exception_handlers import register_exception_handlers
from radar.api.router import api_router
from radar.core.exceptions.auth import AuthenticationError, ForbiddenError
from radar.core.security.principal import CurrentUser

PREFIX = "/api/v1"
ID = uuid4()
PASSWORD = "Test secret password 123!"


def make_app():
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(api_router, prefix=PREFIX)
    return app


def override(app, dep, value):
    app.dependency_overrides[dep] = lambda: value


def test_all_protected_routes_have_oauth2():
    spec = make_app().openapi()
    open_routes = {
        ("/health", "get"),
        ("/auth/login", "post"),
        ("/auth/register", "post"),
        ("/auth/refresh", "post"),
        ("/auth/browser-refresh", "post"),
    }
    seen = 0
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            if method not in {"get", "post", "patch", "delete", "put"}:
                continue
            seen += 1
            relative = path.removeprefix(PREFIX)
            assert bool(operation.get("security")) == (
                (relative, method) not in open_routes
            ), (relative, method)
    assert seen >= 61
    flows = spec["components"]["securitySchemes"]["OAuth2PasswordBearer"]["flows"]
    assert flows["password"]["tokenUrl"] == PREFIX + "/auth/login"


def test_registration_validation_does_not_expose_password():
    app = make_app()
    svc = AsyncMock()
    svc.register.return_value = {
        "id": str(ID),
        "username": "Researcher",
        "role": "researcher",
        "is_active": True,
        "created_at": datetime.now(UTC).isoformat(),
        "password_hash": "not allowed",
    }
    # Return DTO rather than raw ORM/dict with unexpected keys (ReadSchema extra=forbid).
    svc.register.return_value.pop("password_hash")
    override(app, deps.get_auth_service, svc)
    with TestClient(app) as c:
        response = c.post(
            PREFIX + "/auth/register",
            json={"username": "Researcher", "password": PASSWORD, "role": "researcher"},
        )
        assert (
            response.status_code == 201
            and "password" not in response.json()
            and "password_hash" not in response.json()
        )
        for bad in (
            {"role": "admin"},
            {"role": "viewer", "is_active": False},
            {"role": "viewer", "password": PASSWORD * 10},
            *(
                {"role": "viewer", "username": text}
                for text in ("xy", "x" * 65, "x" * 1000, "bad name", "имя", "name@site")
            ),
        ):
            data = {"username": "Researcher", "password": PASSWORD}
            data.update(bad)
            response = c.post(PREFIX + "/auth/register", json=data)
            assert response.status_code == 422 and PASSWORD not in response.text
        assert svc.register.await_count == 1
        for username in ("A-1", "A_" + "z" * 62):
            response = c.post(
                PREFIX + "/auth/register",
                json={"username": username, "password": PASSWORD, "role": "researcher"},
            )
            assert response.status_code == 201
        assert svc.register.await_count == 3


def test_oauth_form_and_same_401():
    app = make_app()
    svc = AsyncMock()
    svc.login.side_effect = AuthenticationError()
    override(app, deps.get_auth_service, svc)
    with TestClient(app) as c:
        responses = [
            c.post(
                PREFIX + "/auth/login", data={"username": name, "password": PASSWORD}
            )
            for name in ("missing", "existing", "disabled")
        ]
        assert all(
            r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
            for r in responses
        )
        assert (
            len({r.text for r in responses}) == 1 and PASSWORD not in responses[0].text
        )
        assert svc.login.await_count == 3


def test_missing_bearer_and_forbidden():
    app = make_app()
    svc = AsyncMock()
    override(app, deps.get_run_service, svc)
    with TestClient(app) as c:
        assert c.get(PREFIX + "/runs").status_code == 401
    svc.list.side_effect = ForbiddenError()
    override(app, deps.get_current_user, CurrentUser(ID, "viewer-a", "viewer", uuid4()))
    with TestClient(app) as c:
        r = c.get(PREFIX + "/runs")
        assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN"


def test_viewer_cannot_start_even_without_executor():
    app = make_app()
    svc = AsyncMock()
    override(app, deps.get_run_service, svc)
    override(app, deps.get_current_user, CurrentUser(ID, "viewer-a", "viewer", uuid4()))
    day = datetime.now(UTC).date().isoformat()
    data = {
        "disease_id": str(ID),
        "period_start": day,
        "period_end": day,
        "as_of": day,
        "source_ids": [str(ID)],
        "countries": ["US"],
        "event_kinds": ["protocol_published"],
    }
    with TestClient(app) as c:
        assert c.post(PREFIX + "/runs", json=data).status_code == 403
    svc.create.assert_not_awaited()
