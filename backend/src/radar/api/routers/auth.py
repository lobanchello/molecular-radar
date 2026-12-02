from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordRequestForm

from radar.dependencies import AuthServiceDep, CurrentUserDep, UserServiceDep
from radar.schemas.auth import RefreshRequest, TokenPair, UserRegister
from radar.schemas.users import UserRead

router = APIRouter(prefix="/auth", tags=["Authentication"])
COOKIE = "radar_refresh"
COOKIE_PATH = "/api/v1/auth"


def set_browser_cookie(response, request, pair):
    response.set_cookie(
        COOKIE, pair.refresh_token.get_secret_value() if hasattr(pair.refresh_token, "get_secret_value") else pair.refresh_token,
        httponly=True, secure=request.url.scheme == "https",
        samesite="strict", path=COOKIE_PATH,
    )



@router.post("/register", response_model=UserRead, status_code=201)
async def register(payload: UserRegister, service: AuthServiceDep) -> UserRead:
    return await service.register(payload)


@router.post("/login", response_model=TokenPair)
async def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    request: Request,
    service: AuthServiceDep,
    response: Response,
) -> TokenPair:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    pair = await service.login(form.username, form.password)
    if request.headers.get('X-Radar-Browser') == '1':
        set_browser_cookie(response, request, pair)
    return pair


@router.post("/refresh", response_model=TokenPair)
async def refresh(
    payload: RefreshRequest, service: AuthServiceDep, response: Response
) -> TokenPair:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return await service.refresh(payload.refresh_token.get_secret_value())


@router.post("/browser-refresh", response_model=TokenPair)
async def browser_refresh(request: Request, service: AuthServiceDep, response: Response) -> TokenPair:
    if request.headers.get("X-Radar-Browser") != "1":
        raise HTTPException(status_code=403)
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(status_code=401)
    pair = await service.refresh(token)
    response.headers["Cache-Control"] = "no-store"
    set_browser_cookie(response, request, pair)
    return pair


@router.post("/logout", status_code=204, response_class=Response)
async def logout(current_user: CurrentUserDep, service: AuthServiceDep) -> Response:
    await service.logout(current_user)
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path=COOKIE_PATH, httponly=True, samesite="strict")
    return response


@router.get("/me", response_model=UserRead)
async def me(current_user: CurrentUserDep, service: UserServiceDep) -> UserRead:
    return await service.me(current_user)
