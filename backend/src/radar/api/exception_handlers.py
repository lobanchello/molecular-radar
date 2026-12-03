import logging
from collections.abc import Mapping
from http import HTTPStatus
from types import UnionType
from typing import Annotated, Any, Union, get_args, get_origin

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.utils import is_body_allowed_for_status_code
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from radar.core.exceptions import (
    ApplicationError,
    BusinessValidationError,
    ConflictError,
    NotFoundError,
    ServiceUnavailableError,
)
from radar.core.exceptions.auth import AuthenticationError, ForbiddenError
from radar.schemas.errors import ErrorResponse, FieldError
from radar.schemas.market import MarketInputs
from radar.schemas.validation import RULE_MESSAGES

logger = logging.getLogger(__name__)
_MARKET_FIELDS = frozenset(MarketInputs.model_fields)

_APPLICATION_STATUS = {
    AuthenticationError: 401,
    ForbiddenError: 403,
    NotFoundError: 404,
    ConflictError: 409,
    BusinessValidationError: 422,
    ServiceUnavailableError: 503,
}

_HTTP_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    429: "TOO_MANY_REQUESTS",
    500: "INTERNAL_ERROR",
    503: "SERVICE_UNAVAILABLE",
}

_FIELD_MESSAGES = {
    "missing": ("REQUIRED", "Field is required."),
    "json_invalid": ("INVALID_JSON", "Malformed JSON."),
    "string_too_short": ("MIN_LENGTH", "Value is too short."),
    "string_too_long": ("MAX_LENGTH", "Value is too long."),
    "too_short": ("MIN_LENGTH", "Too few items."),
    "too_long": ("MAX_LENGTH", "Too many items."),
    "greater_than": ("GREATER_THAN", "Value is below the allowed range."),
    "greater_than_equal": ("MIN_VALUE", "Value is below the allowed range."),
    "less_than": ("LESS_THAN", "Value is above the allowed range."),
    "less_than_equal": ("MAX_VALUE", "Value is above the allowed range."),
    "int_parsing": ("INTEGER", "Expected an integer."),
    "int_from_float": ("INTEGER", "Expected an integer."),
    "int_type": ("INTEGER", "Expected an integer."),
    "decimal_parsing": ("NUMBER", "Expected a number."),
    "decimal_type": ("NUMBER", "Expected a number."),
    "finite_number": ("NUMBER", "Expected a finite number."),
    "date_from_datetime_parsing": ("DATE", "Expected a date."),
    "date_parsing": ("DATE", "Expected a date."),
    "date_type": ("DATE", "Expected a date."),
    "string_type": ("TEXT", "Expected text."),
    "literal_error": ("OPTION", "Unsupported option."),
    "uuid_parsing": ("REFERENCE", "Invalid reference."),
    "uuid_type": ("REFERENCE", "Invalid reference."),
    "url_parsing": ("URL", "Invalid link."),
    "url_scheme": ("URL", "Unsupported link scheme."),
    "string_pattern_mismatch": ("FORMAT", "Invalid format."),
    "list_type": ("LIST", "Expected a list."),
    "bool_parsing": ("BOOLEAN", "Expected a boolean."),
    "extra_forbidden": ("UNEXPECTED_FIELD", "Unexpected field."),
}


def _error_response(
    status: int,
    error: ErrorResponse,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    response_headers = {
        name: value
        for name, value in (headers or {}).items()
        if name.lower()
        not in {
            "content-type",
            "content-length",
            "content-encoding",
            "transfer-encoding",
        }
    }
    return JSONResponse(
        error.model_dump(mode="json"), status_code=status, headers=response_headers
    )


def _internal_error_response() -> JSONResponse:
    return _error_response(
        500,
        ErrorResponse(code="INTERNAL_ERROR", message="Internal server error."),
    )


async def application_error_handler(
    request: Request, exc: ApplicationError
) -> Response:
    """Serialize the exception's explicitly public message and details."""
    for cls in type(exc).__mro__:
        status = _APPLICATION_STATUS.get(cls)
        if status is not None:
            return _error_response(
                status,
                ErrorResponse(code=exc.code, message=exc.message, details=exc.details),
                headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"}
                if status == 401
                else None,
            )
    logger.error("Unmapped application exception: %s", type(exc).__name__)
    return _internal_error_response()


def _declared_path(annotation: Any, location: tuple[str | int, ...]) -> list[str | int]:
    """Keep only path components declared by the request model and list offsets."""
    if not location:
        return []

    origin = get_origin(annotation)
    if origin is Annotated:
        return _declared_path(get_args(annotation)[0], location)
    if origin in (Union, UnionType):
        options = [arg for arg in get_args(annotation) if arg is not type(None)]
        if len(options) == 1:
            return _declared_path(options[0], location)

    part, *rest = location
    if origin is dict and part in _MARKET_FIELDS:
        return [part, *_declared_path(get_args(annotation)[1], tuple(rest))]
    if origin is list and type(part) is int:
        return [part, *_declared_path(get_args(annotation)[0], tuple(rest))]
    if (
        isinstance(part, str)
        and isinstance(annotation, type)
        and issubclass(annotation, BaseModel)
    ):
        for name, model_field in annotation.model_fields.items():
            if part in (name, model_field.alias, model_field.validation_alias):
                return [part, *_declared_path(model_field.annotation, tuple(rest))]
    return []


def _validation_path(
    request: Request, location: tuple[str | int, ...], error_type: str
) -> list[str | int]:
    if not location:
        return []

    source, *parts = location
    if source not in ("body", "query", "path", "header", "cookie"):
        return []

    route = request.scope.get("route")
    if not isinstance(route, APIRoute) or not parts:
        return [source]
    if source == "body":
        if error_type == "json_invalid" and type(parts[0]) is int:
            return [source, parts[0]]
        if route.body_field is not None:
            return [
                source,
                *_declared_path(route.body_field.field_info.annotation, tuple(parts)),
            ]
        return [source]

    dependants = [route.dependant]
    while dependants:
        dependant = dependants.pop()
        dependants.extend(dependant.dependencies)
        for parameter in getattr(dependant, f"{source}_params"):
            annotation = parameter.field_info.annotation
            if parts[0] in (
                parameter.name,
                parameter.alias,
                parameter.validation_alias,
            ):
                return [source, parts[0], *_declared_path(annotation, tuple(parts[1:]))]
            nested = _declared_path(annotation, tuple(parts))
            if nested:
                return [source, *nested]
    return [source]


async def request_validation_handler(
    request: Request, exc: RequestValidationError
) -> Response:
    fields = []
    for error in exc.errors():
        code, message = _FIELD_MESSAGES.get(
            error["type"], ("INVALID", "Invalid value.")
        )
        path = _validation_path(request, tuple(error["loc"]), error["type"])
        context = error.get("ctx") or {}
        parameters = {}
        if rule := RULE_MESSAGES.get(error["type"]):
            code = error["type"]
            message, relative_path, numeric_keys = rule
            path.extend(relative_path)
            parameters = {key: context[key] for key in numeric_keys if type(context.get(key)) is int}
        else:
            for key in ("min_length", "max_length", "gt", "ge", "lt", "le"):
                value = context.get(key)
                if type(value) is int or (type(value) is float and abs(value) < 10**16):
                    parameters[key] = value
        field = FieldError(field=path, code=code, message=message, parameters=parameters or None)
        fields.append(field.model_dump(mode="json", exclude_none=True))
    return _error_response(
        422,
        ErrorResponse(
            code="VALIDATION_ERROR",
            message="Request validation failed.",
            details={"fields": fields},
        ),
    )


async def http_exception_handler(request: Request, exc: HTTPException) -> Response:
    status = exc.status_code
    if not is_body_allowed_for_status_code(status):
        return Response(status_code=status, headers=exc.headers)

    try:
        message = HTTPStatus(status).phrase
    except ValueError:
        message = "HTTP error."
    return _error_response(
        status,
        ErrorResponse(code=_HTTP_CODES.get(status, "HTTP_ERROR"), message=message),
        headers=exc.headers,
    )


class UnexpectedErrorMiddleware:
    """Return the public error format before Starlette's debug handler can run."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_response(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_response)
        except Exception:
            if response_started:
                raise
            logger.error("Unhandled application error")
            await _internal_error_response()(scope, receive, send)


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApplicationError, application_error_handler)
    app.add_exception_handler(RequestValidationError, request_validation_handler)
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_middleware(UnexpectedErrorMiddleware)
