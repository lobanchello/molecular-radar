from typing import Annotated

from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer

from radar.core.config import settings
from radar.core.security.principal import CurrentUser
from radar.core.security.tokens import TokenCodec
from radar.db.session import async_session_maker
from radar.services.access import AccessService
from radar.services.auth import AuthService
from radar.services.users import UserService

from .database import DatabaseSession

# OAuth2PasswordBearer sets WWW-Authenticate: Bearer when credentials are missing.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.api_prefix}/auth/login")


async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
) -> CurrentUser:
    # Separate session: never autobegin the application service's transaction.
    async with async_session_maker() as session:
        return await AuthService(session, TokenCodec(settings)).authenticate(token)


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]


async def get_auth_service(session: DatabaseSession) -> AuthService:
    return AuthService(session, TokenCodec(settings))


async def get_user_service(session: DatabaseSession) -> UserService:
    return UserService(session)


async def get_access_service(session: DatabaseSession) -> AccessService:
    return AccessService(session)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
UserServiceDep = Annotated[UserService, Depends(get_user_service)]
AccessServiceDep = Annotated[AccessService, Depends(get_access_service)]
