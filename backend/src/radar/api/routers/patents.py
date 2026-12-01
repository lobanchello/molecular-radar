from typing import Annotated

from fastapi import APIRouter, Query

from radar.dependencies import CurrentUserDep, DossierServiceDep
from radar.schemas.common import Page
from radar.schemas.dossiers import PatentRead
from radar.schemas.filters import PatentFilters

router = APIRouter(prefix="/patents", tags=["Patents"])


@router.get("", response_model=Page[PatentRead], status_code=200)
async def list_patents(
    filters: Annotated[PatentFilters, Query()],
    service: DossierServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[PatentRead]:
    return await service.list_patents(**filters.model_dump(), current_user=current_user)
