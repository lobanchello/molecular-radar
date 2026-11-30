from fastapi import APIRouter

from radar.dependencies import ImportServiceDep
from radar.schemas.sources import ImportRequest, ImportResult

router = APIRouter(prefix="/imports", tags=["Imports"])


@router.post("", response_model=ImportResult, status_code=201)
async def import_records(
    payload: ImportRequest,
    service: ImportServiceDep,
) -> ImportResult:
    return await service.import_records(payload)
