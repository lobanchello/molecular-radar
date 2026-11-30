from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import DiseaseServiceDep
from radar.schemas.common import Page
from radar.schemas.diseases import DiseaseCreate, DiseaseRead, DiseaseUpdate
from radar.schemas.filters import DiseaseFilters

router = APIRouter(prefix="/diseases", tags=["Diseases"])


@router.get("", response_model=Page[DiseaseRead], status_code=200)
async def list_diseases(
    filters: Annotated[DiseaseFilters, Query()],
    service: DiseaseServiceDep,
) -> Page[DiseaseRead]:
    return await service.list(**filters.model_dump())


@router.post("", response_model=DiseaseRead, status_code=201)
async def create_disease(
    payload: DiseaseCreate,
    service: DiseaseServiceDep,
) -> DiseaseRead:
    return await service.create(payload)


@router.get("/{disease_id}", response_model=DiseaseRead, status_code=200)
async def get_disease(
    disease_id: UUID,
    service: DiseaseServiceDep,
) -> DiseaseRead:
    return await service.get_by_id(disease_id)


@router.patch("/{disease_id}", response_model=DiseaseRead, status_code=200)
async def update_disease(
    disease_id: UUID,
    payload: DiseaseUpdate,
    service: DiseaseServiceDep,
) -> DiseaseRead:
    return await service.update(disease_id, payload)
