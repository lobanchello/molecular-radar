from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import CurrentUserDep, DiseaseServiceDep
from radar.schemas.common import Page
from radar.schemas.diseases import DiseaseCreate, DiseaseRead, DiseaseUpdate
from radar.schemas.filters import DiseaseFilters

router = APIRouter(prefix="/diseases", tags=["Diseases"])


@router.get("", response_model=Page[DiseaseRead], status_code=200)
async def list_diseases(
    filters: Annotated[DiseaseFilters, Query()],
    service: DiseaseServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[DiseaseRead]:
    return await service.list(**filters.model_dump(), current_user=current_user)


@router.post("", response_model=DiseaseRead, status_code=201)
async def create_disease(
    payload: DiseaseCreate, service: DiseaseServiceDep, *, current_user: CurrentUserDep
) -> DiseaseRead:
    return await service.create(payload, current_user=current_user)


@router.get("/{disease_id}", response_model=DiseaseRead, status_code=200)
async def get_disease(
    disease_id: UUID, service: DiseaseServiceDep, *, current_user: CurrentUserDep
) -> DiseaseRead:
    return await service.get_by_id(disease_id, current_user=current_user)


@router.patch("/{disease_id}", response_model=DiseaseRead, status_code=200)
async def update_disease(
    disease_id: UUID,
    payload: DiseaseUpdate,
    service: DiseaseServiceDep,
    *,
    current_user: CurrentUserDep,
) -> DiseaseRead:
    return await service.update(disease_id, payload, current_user=current_user)
