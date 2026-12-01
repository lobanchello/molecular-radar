from typing import Annotated

from fastapi import APIRouter, Query

from radar.dependencies import CurrentUserDep, DossierServiceDep
from radar.schemas.common import Page
from radar.schemas.dossiers import AlternativeRead
from radar.schemas.filters import AlternativeFilters

router = APIRouter(prefix="/alternatives", tags=["Alternatives"])


@router.get("", response_model=Page[AlternativeRead], status_code=200)
async def list_alternatives(
    filters: Annotated[AlternativeFilters, Query()],
    service: DossierServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[AlternativeRead]:
    return await service.list_alternatives(
        **filters.model_dump(), current_user=current_user
    )
