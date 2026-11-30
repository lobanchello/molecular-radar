from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import CandidateServiceDep
from radar.schemas.candidates import CandidateDetail, CandidateSummary
from radar.schemas.common import Page
from radar.schemas.filters import CandidateFilters

router = APIRouter(prefix="/candidates", tags=["Candidates"])


@router.get("", response_model=Page[CandidateSummary], status_code=200)
async def list_candidates(
    filters: Annotated[CandidateFilters, Query()],
    service: CandidateServiceDep,
) -> Page[CandidateSummary]:
    return await service.list(**filters.model_dump())


@router.get("/{candidate_id}", response_model=CandidateDetail, status_code=200)
async def get_candidate(
    candidate_id: UUID,
    run_id: UUID,
    service: CandidateServiceDep,
) -> CandidateDetail:
    return await service.get_by_id(candidate_id, run_id)
