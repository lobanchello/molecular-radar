from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import CurrentUserDep, StudyServiceDep
from radar.schemas.common import Page
from radar.schemas.filters import StudyFilters
from radar.schemas.studies import StudyCreate, StudyRead

router = APIRouter(prefix="/studies", tags=["Studies"])


@router.get("", response_model=Page[StudyRead], status_code=200)
async def list_studies(
    filters: Annotated[StudyFilters, Query()],
    service: StudyServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[StudyRead]:
    return await service.list(**filters.model_dump(), current_user=current_user)


@router.post("", response_model=StudyRead, status_code=201)
async def create_study(
    payload: StudyCreate, service: StudyServiceDep, *, current_user: CurrentUserDep
) -> StudyRead:
    return await service.create(payload, current_user=current_user)


@router.get("/{study_id}", response_model=StudyRead, status_code=200)
async def get_study(
    study_id: UUID,
    run_id: UUID,
    service: StudyServiceDep,
    *,
    current_user: CurrentUserDep,
) -> StudyRead:
    return await service.get_by_id(study_id, run_id, current_user=current_user)
