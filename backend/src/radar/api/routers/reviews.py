from typing import Annotated

from fastapi import APIRouter, Query

from radar.dependencies import CurrentUserDep, ReviewServiceDep
from radar.schemas.common import Page
from radar.schemas.filters import DuplicateFilters, ReviewFilters
from radar.schemas.reviews import DuplicateProposal, DuplicateResolution, ReviewEntry

router = APIRouter(prefix="/reviews", tags=["Reviews"])


@router.get("", response_model=Page[ReviewEntry], status_code=200)
async def list_reviews(
    filters: Annotated[ReviewFilters, Query()],
    service: ReviewServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[ReviewEntry]:
    return await service.list(**filters.model_dump(), current_user=current_user)


@router.get("/duplicates", response_model=Page[DuplicateProposal], status_code=200)
async def list_duplicate_proposals(
    filters: Annotated[DuplicateFilters, Query()],
    service: ReviewServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[DuplicateProposal]:
    return await service.list_duplicate_proposals(
        **filters.model_dump(), current_user=current_user
    )


@router.post("/duplicates/resolve", response_model=ReviewEntry, status_code=200)
async def resolve_duplicate(
    payload: DuplicateResolution,
    service: ReviewServiceDep,
    *,
    current_user: CurrentUserDep,
) -> ReviewEntry:
    return await service.resolve_duplicate(payload, current_user=current_user)
