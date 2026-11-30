from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import ClaimServiceDep
from radar.schemas.common import Page, Pagination
from radar.schemas.dossiers import ClaimCreate, ClaimPatch, ClaimRead
from radar.schemas.filters import ClaimFilters
from radar.schemas.reviews import ReviewEntry

router = APIRouter(prefix="", tags=["Claims"])


@router.get(
    "/dossiers/{dossier_id}/claims", response_model=Page[ClaimRead], status_code=200
)
async def list_claims(
    filters: Annotated[ClaimFilters, Query()],
    dossier_id: UUID,
    service: ClaimServiceDep,
) -> Page[ClaimRead]:
    return await service.list_by_dossier(dossier_id, **filters.model_dump())


@router.post("/dossiers/{dossier_id}/claims", response_model=ClaimRead, status_code=201)
async def create_claim(
    dossier_id: UUID,
    payload: ClaimCreate,
    service: ClaimServiceDep,
) -> ClaimRead:
    return await service.create(dossier_id, payload)


@router.patch("/claims/{claim_id}", response_model=ClaimRead, status_code=200)
async def update_claim(
    claim_id: UUID,
    payload: ClaimPatch,
    service: ClaimServiceDep,
) -> ClaimRead:
    return await service.update(claim_id, payload)


@router.get(
    "/claims/{claim_id}/history", response_model=Page[ReviewEntry], status_code=200
)
async def list_claim_history(
    filters: Annotated[Pagination, Query()],
    claim_id: UUID,
    service: ClaimServiceDep,
) -> Page[ReviewEntry]:
    return await service.list_history(claim_id, **filters.model_dump())
