from fastapi import APIRouter

from radar.api import health
from radar.api.routers import (
    alternatives,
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
    recommendations,
    reviews,
    runs,
    snapshots,
    source_records,
    sources,
    studies,
    study_results,
)
from radar.schemas.errors import ErrorResponse

ERROR_RESPONSES = {
    404: {"model": ErrorResponse, "description": "Resource not found"},
    409: {"model": ErrorResponse, "description": "State or version conflict"},
    422: {"model": ErrorResponse, "description": "Validation error"},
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
