from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import CurrentUserDep, DossierServiceDep
from radar.schemas.common import Page
from radar.schemas.dossiers import (
    DossierCreate,
    DossierDetail,
    DossierPatch,
    DossierRevision,
    DossierSummary,
    TargetCohortCreate,
)
from radar.schemas.filters import DossierFilters

router = APIRouter(prefix="/dossiers", tags=["Dossiers"])


@router.get("", response_model=Page[DossierSummary], status_code=200)
async def list_dossiers(
    filters: Annotated[DossierFilters, Query()],
    service: DossierServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[DossierSummary]:
    return await service.list(**filters.model_dump(), current_user=current_user)


@router.post("", response_model=DossierDetail, status_code=201)
async def create_dossier(
    payload: DossierCreate, service: DossierServiceDep, *, current_user: CurrentUserDep
) -> DossierDetail:
    return await service.create(payload, current_user=current_user)


@router.get("/{dossier_id}", response_model=DossierDetail, status_code=200)
async def get_dossier(
    dossier_id: UUID, service: DossierServiceDep, *, current_user: CurrentUserDep
) -> DossierDetail:
    return await service.get_by_id(dossier_id, current_user=current_user)


@router.patch("/{dossier_id}", response_model=DossierDetail, status_code=200)
async def update_dossier(
    dossier_id: UUID,
    payload: DossierPatch,
    service: DossierServiceDep,
    *,
    current_user: CurrentUserDep,
) -> DossierDetail:
    return await service.update(dossier_id, payload, current_user=current_user)


@router.post("/{dossier_id}/revisions", response_model=DossierDetail, status_code=201)
async def create_dossier_revision(
    dossier_id: UUID,
    payload: DossierRevision,
    service: DossierServiceDep,
    *,
    current_user: CurrentUserDep,
) -> DossierDetail:
    return await service.create_revision(dossier_id, payload, current_user=current_user)


@router.post(
    "/{dossier_id}/target-cohort", response_model=DossierDetail, status_code=201
)
async def create_target_cohort(
    dossier_id: UUID,
    payload: TargetCohortCreate,
    service: DossierServiceDep,
    *,
    current_user: CurrentUserDep,
) -> DossierDetail:
    return await service.create_target_cohort(
        dossier_id, payload, current_user=current_user
    )
