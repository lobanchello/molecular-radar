from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import CurrentUserDep, SourceServiceDep
from radar.schemas.common import Page
from radar.schemas.filters import SourceFilters
from radar.schemas.sources import SourceRead

router = APIRouter(prefix="/sources", tags=["Sources"])


@router.get("", response_model=Page[SourceRead], status_code=200)
async def list_sources(
    filters: Annotated[SourceFilters, Query()],
    service: SourceServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[SourceRead]:
    return await service.list(**filters.model_dump(), current_user=current_user)


@router.get("/{source_id}", response_model=SourceRead, status_code=200)
async def get_source(
    source_id: UUID, service: SourceServiceDep, *, current_user: CurrentUserDep
) -> SourceRead:
    return await service.get_by_id(source_id, current_user=current_user)
