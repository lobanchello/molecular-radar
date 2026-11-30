from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import DossierServiceDep
from radar.schemas.common import Page
from radar.schemas.dossiers import (
    DossierCreate,
    DossierDetail,
    DossierPatch,
    DossierRevision,
    DossierSummary,
)
from radar.schemas.filters import DossierFilters

router = APIRouter(prefix="/dossiers", tags=["Dossiers"])


@router.get("", response_model=Page[DossierSummary], status_code=200)
async def list_dossiers(
    filters: Annotated[DossierFilters, Query()],
    service: DossierServiceDep,
) -> Page[DossierSummary]:
    return await service.list(**filters.model_dump())


@router.post("", response_model=DossierDetail, status_code=201)
async def create_dossier(
    payload: DossierCreate,
    service: DossierServiceDep,
) -> DossierDetail:
    return await service.create(payload)


@router.get("/{dossier_id}", response_model=DossierDetail, status_code=200)
async def get_dossier(
    dossier_id: UUID,
    service: DossierServiceDep,
) -> DossierDetail:
    return await service.get_by_id(dossier_id)


@router.patch("/{dossier_id}", response_model=DossierDetail, status_code=200)
async def update_dossier(
    dossier_id: UUID,
    payload: DossierPatch,
    service: DossierServiceDep,
) -> DossierDetail:
    return await service.update(dossier_id, payload)


@router.post("/{dossier_id}/revisions", response_model=DossierDetail, status_code=201)
async def create_dossier_revision(
    dossier_id: UUID,
    payload: DossierRevision,
    service: DossierServiceDep,
) -> DossierDetail:
    return await service.create_revision(dossier_id, payload)
