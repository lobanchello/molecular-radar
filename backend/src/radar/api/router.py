from fastapi import APIRouter

from radar.api import health
from radar.api.routers import (
    alternatives,
    analysis_import,
    auth,
    candidates,
    claims,
    cohorts,
    diseases,
    dossiers,
    events,
    exports,
    imports,
    market,
    patents,
    permissions,
    recommendations,
    reviews,
    runs,
    snapshots,
    source_records,
    sources,
    studies,
    study_results,
    users,
)
from radar.schemas.errors import ErrorResponse, ValidationErrorResponse

ERROR_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Authentication required"},
    403: {"model": ErrorResponse, "description": "Access denied"},
    404: {"model": ErrorResponse, "description": "Resource not found"},
    409: {"model": ErrorResponse, "description": "State or version conflict"},
    422: {"model": ValidationErrorResponse, "description": "Validation error"},
    500: {"model": ErrorResponse, "description": "Internal error"},
    503: {"model": ErrorResponse, "description": "Service unavailable"},
}

api_router = APIRouter(responses=ERROR_RESPONSES)
for resource in (
    health,
    diseases,
    sources,
    imports,
    source_records,
    runs,
    snapshots,
    candidates,
    events,
    studies,
    cohorts,
    study_results,
    dossiers,
    claims,
    patents,
    alternatives,
    market,
    recommendations,
    reviews,
    exports,
):
    api_router.include_router(resource.router)

api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(permissions.router)
api_router.include_router(analysis_import.router)
