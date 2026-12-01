from typing import Annotated

from fastapi import APIRouter, Query

from radar.dependencies import CurrentUserDep, StudyServiceDep
from radar.schemas.common import Page
from radar.schemas.filters import StudyResultFilters
from radar.schemas.studies import StudyResultRead

router = APIRouter(prefix="/study-results", tags=["Study results"])


@router.get("", response_model=Page[StudyResultRead], status_code=200)
async def list_study_results(
    filters: Annotated[StudyResultFilters, Query()],
    service: StudyServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[StudyResultRead]:
    return await service.list_results(**filters.model_dump(), current_user=current_user)
