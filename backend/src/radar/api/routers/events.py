from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import EventServiceDep
from radar.schemas.common import Page
from radar.schemas.events import EventRead
from radar.schemas.filters import EventFilters

router = APIRouter(prefix="/events", tags=["Events"])


@router.get("", response_model=Page[EventRead], status_code=200)
async def list_events(
    filters: Annotated[EventFilters, Query()],
    service: EventServiceDep,
) -> Page[EventRead]:
    return await service.list(**filters.model_dump())


@router.get("/{event_id}", response_model=EventRead, status_code=200)
async def get_event(
    event_id: UUID,
    run_id: UUID,
    service: EventServiceDep,
) -> EventRead:
    return await service.get_by_id(event_id, run_id)
