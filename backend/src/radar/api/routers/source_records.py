from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import SourceServiceDep
from radar.schemas.common import Page
from radar.schemas.filters import SourceRecordFilters
from radar.schemas.sources import SourceRecordDetail, SourceRecordSummary

router = APIRouter(prefix="/source-records", tags=["Source records"])


@router.get("", response_model=Page[SourceRecordSummary], status_code=200)
async def list_source_records(
    filters: Annotated[SourceRecordFilters, Query()],
    service: SourceServiceDep,
) -> Page[SourceRecordSummary]:
    return await service.list_records(**filters.model_dump())


@router.get("/{record_id}", response_model=SourceRecordDetail, status_code=200)
async def get_source_record(
    record_id: UUID,
    service: SourceServiceDep,
) -> SourceRecordDetail:
    return await service.get_record(record_id)
