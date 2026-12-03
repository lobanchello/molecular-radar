from typing import Annotated

from fastapi import APIRouter, Query

from radar.dependencies import CurrentUserDep, RecommendationServiceDep
from radar.schemas.common import Page
from radar.schemas.filters import RecommendationFilters
from radar.schemas.recommendations import (
    DecisionRevisionCreate,
    RecommendationCreate,
    RecommendationRead,
)

router = APIRouter(prefix="/recommendations", tags=["Recommendations"])


@router.get("", response_model=Page[RecommendationRead], status_code=200)
async def list_recommendations(
    filters: Annotated[RecommendationFilters, Query()],
    service: RecommendationServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[RecommendationRead]:
    return await service.list(**filters.model_dump(), current_user=current_user)


@router.post("", response_model=RecommendationRead, status_code=201)
async def create_recommendation(
    payload: RecommendationCreate,
    service: RecommendationServiceDep,
    *,
    current_user: CurrentUserDep,
) -> RecommendationRead:
    return await service.create(payload, current_user=current_user)


@router.post("/revisions", response_model=RecommendationRead, status_code=201)
async def revise_recommendation(
    payload: DecisionRevisionCreate,
    service: RecommendationServiceDep,
    *,
    current_user: CurrentUserDep,
) -> RecommendationRead:
    return await service.revise(payload, current_user=current_user)
