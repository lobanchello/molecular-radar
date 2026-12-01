from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from radar.dependencies import CurrentUserDep, UserServiceDep
from radar.schemas.common import Page
from radar.schemas.users import UserFilters, UserPatch, UserRead

router = APIRouter(prefix="/users", tags=["Users (admin only)"])


@router.get("", response_model=Page[UserRead])
async def list_users(
    filters: Annotated[UserFilters, Query()],
    current_user: CurrentUserDep,
    service: UserServiceDep,
):
    return await service.list(current_user, **filters.model_dump())


@router.get("/{user_id}", response_model=UserRead)
async def get_user(
    user_id: UUID, current_user: CurrentUserDep, service: UserServiceDep
):
    return await service.get_by_id(user_id, current_user)


@router.patch("/{user_id}", response_model=UserRead)
async def update_user(
    user_id: UUID,
    payload: UserPatch,
    current_user: CurrentUserDep,
    service: UserServiceDep,
):
    return await service.update(user_id, payload, current_user)
