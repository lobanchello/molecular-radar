from typing import Annotated

from fastapi import APIRouter, Query

from radar.dependencies import RecommendationServiceDep
from radar.schemas.common import Page
from radar.schemas.filters import RecommendationFilters
from radar.schemas.recommendations import RecommendationCreate, RecommendationRead

router = APIRouter(prefix="/recommendations", tags=["Recommendations"])


@router.get("", response_model=Page[RecommendationRead], status_code=200)
async def list_recommendations(
    filters: Annotated[RecommendationFilters, Query()],
    service: RecommendationServiceDep,
) -> Page[RecommendationRead]:
    return await service.list(**filters.model_dump())


@router.post("", response_model=RecommendationRead, status_code=201)
async def create_recommendation(
    payload: RecommendationCreate,
    service: RecommendationServiceDep,
) -> RecommendationRead:
    return await service.create(payload)
