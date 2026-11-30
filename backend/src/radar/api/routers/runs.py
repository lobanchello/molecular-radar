from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Query, Request

from radar.api.run_tasks import execute_run
from radar.core.exceptions.base import ServiceUnavailableError
from radar.dependencies import PipelineExecutorDep, RunServiceDep
from radar.schemas.common import Page
from radar.schemas.filters import RunFilters
from radar.schemas.runs import (
    RunAccepted,
    RunCreate,
    RunDetail,
    RunSummary,
    SourceRunRead,
)

router = APIRouter(prefix="/runs", tags=["Runs"])


@router.post("", response_model=RunAccepted, status_code=202)
async def create_run(
    payload: RunCreate,
    service: RunServiceDep,
    executor: PipelineExecutorDep,
    background_tasks: BackgroundTasks,
    request: Request,
) -> RunAccepted:
    if executor is None:
        raise ServiceUnavailableError(
            "Radar pipeline is not configured.", code="PIPELINE_UNAVAILABLE"
        )
    if not getattr(request.app.state, "run_recovery_ok", False):
        raise ServiceUnavailableError(
            "Run recovery has not completed.", code="RUN_RECOVERY_UNAVAILABLE"
        )
    accepted = await service.create(payload)
    # The service commits before returning. Pass only the ID and an independent executor.
    background_tasks.add_task(execute_run, accepted.id, executor)
    return accepted


@router.get("", response_model=Page[RunSummary])
async def list_runs(
    filters: Annotated[RunFilters, Query()], service: RunServiceDep
) -> Page[RunSummary]:
    return await service.list(**filters.model_dump())


@router.get("/{run_id}", response_model=RunDetail)
async def get_run(run_id: UUID, service: RunServiceDep) -> RunDetail:
    return await service.get_by_id(run_id)


@router.get("/{run_id}/sources", response_model=list[SourceRunRead])
async def get_run_sources(run_id: UUID, service: RunServiceDep) -> list[SourceRunRead]:
    return await service.get_sources(run_id)
