from uuid import UUID

from fastapi import APIRouter, Response

from radar.dependencies import AccessServiceDep, CurrentUserDep
from radar.schemas.permissions import PermissionCreate, PermissionRead

router = APIRouter(prefix="/runs", tags=["Report permissions"])


@router.get("/{run_id}/permissions", response_model=list[PermissionRead])
async def list_permissions(
    run_id: UUID, current_user: CurrentUserDep, service: AccessServiceDep
):
    return await service.list_permissions(run_id, current_user)


@router.post("/{run_id}/permissions", response_model=PermissionRead, status_code=201)
async def grant_permission(
    run_id: UUID,
    payload: PermissionCreate,
    current_user: CurrentUserDep,
    service: AccessServiceDep,
):
    return await service.grant(run_id, payload.username, current_user)


@router.delete(
    "/{run_id}/permissions/{user_id}", status_code=204, response_class=Response
)
async def revoke_permission(
    run_id: UUID, user_id: UUID, current_user: CurrentUserDep, service: AccessServiceDep
):
    await service.revoke(run_id, user_id, current_user)
    return Response(status_code=204)
