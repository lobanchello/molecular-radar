from fastapi import APIRouter

from radar.dependencies import CurrentUserDep, ImportServiceDep
from radar.schemas.sources import ImportRequest, ImportResult

router = APIRouter(prefix="/imports", tags=["Imports"])


@router.post("", response_model=ImportResult, status_code=201)
async def import_records(
    payload: ImportRequest, service: ImportServiceDep, *, current_user: CurrentUserDep
) -> ImportResult:
    return await service.import_records(payload, current_user=current_user)
