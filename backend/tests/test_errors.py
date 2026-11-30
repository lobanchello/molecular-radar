from typing import Any

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, field_validator

from radar.api.exception_handlers import register_exception_handlers
from radar.core.exceptions import (
    ApplicationError,
    BusinessValidationError,
    ConflictError,
    DiseaseAlreadyExistsError,
    DiseaseNotFoundError,
    DiseaseVersionConflictError,
    InvalidStateError,
    NotFoundError,
    ServiceUnavailableError,
    VersionConflictError,
)


class Child(BaseModel):
    count: int


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int
    counts: dict[str, int] | None = None
    nested: list[Child] | None = None

    @field_validator("quantity")
    @classmethod
    def require_positive(cls, value: int) -> int:
        if value < 0:
            raise ValueError(f"Sensitive validation message: {value}")
        return value


@pytest.fixture
def client() -> TestClient:
    app = FastAPI(debug=True)
    register_exception_handlers(app)
    app.add_middleware(CORSMiddleware, allow_origins=["https://client.example"])

    @app.get("/domain/{kind}")
    async def application_error(kind: str) -> None:
        exception = {
            "missing": NotFoundError,
            "conflict": ConflictError,
            "state": InvalidStateError,
            "version": VersionConflictError,
            "validation": BusinessValidationError,
            "unavailable": ServiceUnavailableError,
            "unknown": ApplicationError,
        }[kind]
        raise exception("Public message.", code="EXAMPLE_ERROR", details={"version": 2})

    @app.get("/default-domain/{kind}")
    async def default_application_error(kind: str) -> None:
        exception = {
            "missing": DiseaseNotFoundError,
            "duplicate": DiseaseAlreadyExistsError,
            "version": DiseaseVersionConflictError,
        }[kind]
        raise exception()

    @app.get("/query")
    async def by_limit(limit: int) -> int:
        return limit

    @app.post("/validated")
    async def validated(payload: Payload) -> Payload:
        return payload

    @app.get("/authorized")
    async def require_authorization() -> None:
        raise HTTPException(
            401,
            detail="Private description",
            headers={
                "WWW-Authenticate": "Bearer",
                "Content-Type": "text/html",
                "Content-Length": "200",
                "Content-Encoding": "gzip",
                "Transfer-Encoding": "chunked",
            },
        )

    @app.get("/not-modified")
    async def cached_document() -> None:
        raise HTTPException(304, headers={"ETag": '"cached"'})

    @app.get("/unexpected")
    async def unexpected_error() -> None:
        raise RuntimeError("postgresql://user:password@localhost/private")

    return TestClient(app)


@pytest.mark.parametrize(
    ("kind", "status"),
    [
        ("missing", 404),
        ("conflict", 409),
        ("state", 409),
        ("version", 409),
        ("validation", 422),
        ("unavailable", 503),
    ],
)
def test_domain_errors_preserve_their_public_payload(
    client: TestClient, kind: str, status: int
) -> None:
    response = client.get(f"/domain/{kind}")
    assert response.status_code == status
    assert response.json() == {
        "code": "EXAMPLE_ERROR",
        "message": "Public message.",
        "details": {"version": 2},
    }


@pytest.mark.parametrize(
    ("request_kwargs", "expected_field"),
    [
        (
            {"json": {}},
            {
                "field": ["body", "quantity"],
                "code": "REQUIRED",
                "message": "Field is required.",
            },
        ),
        (
            {"json": {"quantity": -8734}},
            {
                "field": ["body", "quantity"],
                "code": "INVALID",
                "message": "Invalid value.",
            },
        ),
        (
            {"content": '{"secret":', "headers": {"content-type": "application/json"}},
            {
                "field": ["body", 10],
                "code": "INVALID_JSON",
                "message": "Malformed JSON.",
            },
        ),
    ],
)
def test_request_validation_only_exposes_safe_field_errors(
    client: TestClient, request_kwargs: dict[str, Any], expected_field: dict[str, Any]
) -> None:
    response = client.post("/validated", **request_kwargs)
    assert response.status_code == 422
    assert response.json() == {
        "code": "VALIDATION_ERROR",
        "message": "Request validation failed.",
        "details": {"fields": [expected_field]},
    }


def test_router_errors_use_the_shared_format_and_preserve_allow(
    client: TestClient,
) -> None:
    missing = client.get("/missing")
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"

    wrong_method = client.get("/validated")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["code"] == "METHOD_NOT_ALLOWED"
    assert wrong_method.headers["allow"] == "POST"


def test_http_errors_preserve_authentication_headers_without_raw_detail(
    client: TestClient,
) -> None:
    response = client.get("/authorized")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["content-type"] == "application/json"
    assert response.headers["content-length"] == str(len(response.content))
    assert "content-encoding" not in response.headers
    assert "transfer-encoding" not in response.headers
    assert response.json() == {
        "code": "UNAUTHORIZED",
        "message": "Unauthorized",
        "details": None,
    }


def test_http_statuses_without_a_body_keep_their_headers(client: TestClient) -> None:
    response = client.get("/not-modified")
    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["etag"] == '"cached"'


@pytest.mark.parametrize("path", ["/unexpected", "/domain/unknown"])
def test_internal_errors_are_sanitized_in_debug_mode_and_keep_cors(
    client: TestClient, path: str
) -> None:
    response = client.get(
        path, headers={"Accept": "text/html", "Origin": "https://client.example"}
    )
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "https://client.example"
    assert response.json() == {
        "code": "INTERNAL_ERROR",
        "message": "Internal server error.",
        "details": None,
    }


@pytest.mark.parametrize(
    ("kind", "status", "code", "message"),
    [
        ("missing", 404, "DISEASE_NOT_FOUND", "Disease not found"),
        ("duplicate", 409, "DISEASE_ALREADY_EXISTS", "Disease already exists."),
        ("version", 409, "DISEASE_VERSION_CONFLICT", "Disease version has changed."),
    ],
)
def test_real_domain_errors_expose_stable_default_codes(
    client: TestClient, kind: str, status: int, code: str, message: str
) -> None:
    response = client.get(f"/default-domain/{kind}")
    assert response.status_code == status
    assert response.json() == {"code": code, "message": message, "details": None}


def test_validation_keeps_declared_paths_and_omits_user_supplied_keys(
    client: TestClient,
) -> None:
    response = client.post(
        "/validated",
        json={
            "quantity": 1,
            "nested": [{"count": "invalid input"}],
            "counts": {"sensitive-dictionary-key": "invalid input"},
            "sensitive-extra-field": True,
        },
    )
    assert response.status_code == 422
    fields = response.json()["details"]["fields"]
    assert [field["field"] for field in fields] == [
        ["body", "counts"],
        ["body", "nested", 0, "count"],
        ["body"],
    ]
    assert "sensitive" not in response.text
    assert "invalid input" not in response.text


def test_validation_keeps_declared_query_parameters(client: TestClient) -> None:
    response = client.get("/query", params={"limit": "bad"})
    assert response.status_code == 422
    assert response.json()["details"]["fields"][0]["field"] == ["query", "limit"]


def test_main_app_uses_the_error_handlers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://radar@localhost/radar")
    from radar.main import app

    response = TestClient(app).get("/missing-route")
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"
