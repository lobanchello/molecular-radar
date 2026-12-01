from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi.security import OAuth2PasswordRequestForm

from radar.dependencies import AuthServiceDep, CurrentUserDep, UserServiceDep
from radar.schemas.auth import RefreshRequest, TokenPair, UserRegister
from radar.schemas.users import UserRead

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=UserRead, status_code=201)
async def register(payload: UserRegister, service: AuthServiceDep) -> UserRead:
    return await service.register(payload)


@router.post("/login", response_model=TokenPair)
async def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    service: AuthServiceDep,
    response: Response,
) -> TokenPair:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return await service.login(form.username, form.password)


@router.post("/refresh", response_model=TokenPair)
async def refresh(
    payload: RefreshRequest, service: AuthServiceDep, response: Response
) -> TokenPair:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return await service.refresh(payload.refresh_token.get_secret_value())


@router.post("/logout", status_code=204, response_class=Response)
async def logout(current_user: CurrentUserDep, service: AuthServiceDep) -> Response:
    await service.logout(current_user)
    return Response(status_code=204)


@router.get("/me", response_model=UserRead)
async def me(current_user: CurrentUserDep, service: UserServiceDep) -> UserRead:
    return await service.me(current_user)
