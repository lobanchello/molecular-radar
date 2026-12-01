from datetime import UTC, datetime

from radar.core.exceptions.auth import ForbiddenError
from radar.core.exceptions.base import NotFoundError
from radar.core.security.principal import CurrentUser
from radar.repositories.auth_sessions import AuthSessionRepository
from radar.repositories.users import UserRepository
from radar.schemas.users import UserPatch, UserRead

from ._common import operation, page
from .access import require_admin


class UserService:
    def __init__(self, session):
        self.session = session
        self.users = UserRepository(session)
        self.sessions = AuthSessionRepository(session)

    @operation
    async def me(self, current_user: CurrentUser) -> UserRead:
        user = await self.users.get_by_id(current_user.id)
        if user is None or not user.is_active:
            from radar.core.exceptions.auth import AuthenticationError

            raise AuthenticationError()
        return UserRead.model_validate(user)

    @operation
    async def list(self, current_user: CurrentUser, **filters):
        require_admin(current_user)
        rows, total = await self.users.list(**filters)
        return page(
            UserRead, rows, total, filters.get("limit", 20), filters.get("offset", 0)
        )

    @operation
    async def get_by_id(self, user_id, current_user: CurrentUser):
        require_admin(current_user)
        row = await self.users.get_by_id(user_id)
        if row is None:
            raise NotFoundError()
        return UserRead.model_validate(row)

    @operation
    async def update(self, user_id, payload: UserPatch, current_user: CurrentUser):
        require_admin(current_user)
        # No self-lockout through the user-management API.
        if user_id == current_user.id and (
            payload.is_active is False or payload.role not in (None, "admin")
        ):
            raise ForbiddenError()
        user = await self.users.get_for_update(user_id)
        if user is None:
            raise NotFoundError()
        for name, value in payload.model_dump(exclude_unset=True).items():
            setattr(user, name, value)
        if not user.is_active:
            await self.sessions.revoke_all(user_id, datetime.now(UTC))
        await self.session.flush()
        return UserRead.model_validate(user)
