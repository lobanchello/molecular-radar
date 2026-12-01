from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import CurrentUserDep, SnapshotServiceDep
from radar.schemas.common import Page, Pagination
from radar.schemas.filters import SnapshotFilters
from radar.schemas.snapshots import SnapshotComparison, SnapshotRead
from radar.schemas.sources import SourceRecordSummary

router = APIRouter(prefix="/snapshots", tags=["Snapshots"])


@router.get("", response_model=Page[SnapshotRead], status_code=200)
async def list_snapshots(
    filters: Annotated[SnapshotFilters, Query()],
    service: SnapshotServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[SnapshotRead]:
    return await service.list(**filters.model_dump(), current_user=current_user)


@router.get("/compare", response_model=SnapshotComparison, status_code=200)
async def compare_snapshots(
    from_run_id: UUID,
    to_run_id: UUID,
    service: SnapshotServiceDep,
    *,
    current_user: CurrentUserDep,
) -> SnapshotComparison:
    return await service.compare(from_run_id, to_run_id, current_user=current_user)


@router.get("/{snapshot_id}", response_model=SnapshotRead, status_code=200)
async def get_snapshot(
    snapshot_id: UUID, service: SnapshotServiceDep, *, current_user: CurrentUserDep
) -> SnapshotRead:
    return await service.get_by_id(snapshot_id, current_user=current_user)


@router.get(
    "/{snapshot_id}/records", response_model=Page[SourceRecordSummary], status_code=200
)
async def list_snapshot_records(
    filters: Annotated[Pagination, Query()],
    snapshot_id: UUID,
    service: SnapshotServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Page[SourceRecordSummary]:
    return await service.list_records(
        snapshot_id, **filters.model_dump(), current_user=current_user
    )
