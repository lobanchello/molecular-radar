from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Query

from radar.core.exceptions.base import ServiceUnavailableError
from radar.dependencies import CurrentUserDep, RunServiceDep
from radar.queue.pipeline import load_factory
from radar.queue.publisher import enqueue
from radar.schemas.common import Page
from radar.schemas.filters import RunFilters
from radar.schemas.runs import (
    RunAccepted,
    RunCreate,
    RunControl,
    RunRepeat,
    RunDetail,
    RunSummary,
    SourceRunRead,
)
from radar.services.access import require_researcher

router = APIRouter(prefix="/runs", tags=["Runs"])


@router.post("", response_model=RunAccepted, status_code=202)
async def create_run(
    payload: RunCreate,
    service: RunServiceDep,
    *,
    current_user: CurrentUserDep,
) -> RunAccepted:
    require_researcher(current_user)
    try:
        factory = load_factory()
    except (ImportError, AttributeError, TypeError, ValueError):
        factory = None
    if factory is None:
        raise ServiceUnavailableError(
            "Radar pipeline is not configured.", code="PIPELINE_UNAVAILABLE"
        )
    trace_id = uuid4()
    # The request session is fresh (auth uses a separate session). The operation
    # commits before returning; enqueue opens its own independent transaction.
    accepted = await service.create(
        payload, current_user=current_user, trace_id=trace_id
    )
    await enqueue(accepted.id, trace_id)
    return accepted


@router.get("", response_model=Page[RunSummary])
async def list_runs(
    filters: Annotated[RunFilters, Query()],
    service: RunServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[RunSummary]:
    return await service.list(**filters.model_dump(), current_user=current_user)


@router.get("/{run_id}", response_model=RunDetail)
async def get_run(
    run_id: UUID, service: RunServiceDep, *, current_user: CurrentUserDep
) -> RunDetail:
    return await service.get_by_id(run_id, current_user=current_user)


@router.get("/{run_id}/sources", response_model=list[SourceRunRead])
async def get_run_sources(
    run_id: UUID, service: RunServiceDep, *, current_user: CurrentUserDep
) -> list[SourceRunRead]:
    return await service.get_sources(run_id, current_user=current_user)


@router.post("/{run_id}/control", response_model=RunDetail)
async def control_run(run_id: UUID, payload: RunControl, service: RunServiceDep, *, current_user: CurrentUserDep):
    return await service.control(run_id, payload.action, current_user=current_user)


@router.post("/{run_id}/repeat", response_model=RunAccepted, status_code=202)
async def repeat_run(run_id: UUID, payload: RunRepeat, service: RunServiceDep, *, current_user: CurrentUserDep):
    trace_id = uuid4()
    accepted = await service.repeat(run_id, payload.replay, current_user=current_user, trace_id=trace_id)
    await enqueue(accepted.id, trace_id)
    return accepted


@router.delete("/{run_id}", status_code=204)
async def delete_run(run_id: UUID, service: RunServiceDep, *, current_user: CurrentUserDep):
    await service.delete_terminal(run_id, current_user=current_user)
