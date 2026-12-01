from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update

from radar.db.models import AuthSession, User
from radar.repositories.base import BaseRepository


class AuthSessionRepository(BaseRepository[AuthSession]):
    def __init__(self, session):
        super().__init__(session, AuthSession)

    async def get_for_update(self, session_id: UUID) -> AuthSession | None:
        return await self.session.scalar(
            select(AuthSession)
            .where(AuthSession.id == session_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def get_active_user(
        self, *, user_id: UUID, session_id: UUID, now: datetime
    ) -> User | None:
        stmt = (
            select(User)
            .join(AuthSession, AuthSession.user_id == User.id)
            .where(
                User.id == user_id,
                User.is_active.is_(True),
                AuthSession.id == session_id,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
            .execution_options(populate_existing=True)
        )
        return await self.session.scalar(stmt)

    async def revoke_all(self, user_id: UUID, now: datetime) -> None:
        await self.session.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
