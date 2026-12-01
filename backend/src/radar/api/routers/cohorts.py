from typing import Annotated

from fastapi import APIRouter, Query

from radar.dependencies import CurrentUserDep, StudyServiceDep
from radar.schemas.common import Page
from radar.schemas.filters import CohortFilters
from radar.schemas.studies import CohortRead

router = APIRouter(prefix="/cohorts", tags=["Cohorts"])


@router.get("", response_model=Page[CohortRead], status_code=200)
async def list_cohorts(
    filters: Annotated[CohortFilters, Query()],
    service: StudyServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[CohortRead]:
    return await service.list_cohorts(**filters.model_dump(), current_user=current_user)
