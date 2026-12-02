from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from radar.core.security.usernames import valid_username
from radar.db.models import User
from radar.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    def __init__(self, session):
        super().__init__(session, User)

    async def get_by_username(self, username: str) -> User | None:
        return await self.session.scalar(
            select(User).where(func.lower(User.username) == func.lower(username))
        )

    async def get_for_update(self, user_id: UUID) -> User | None:
        return await self.session.scalar(
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def insert_user(
        self, *, username: str, password_hash: str, role: str
    ) -> User | None:
        if not valid_username(username):
            raise ValueError(
                "Username must contain 3–64 ASCII letters, digits, dots, hyphens, or underscores."
            )
        # Atomic registration including case-insensitive collisions.
        stmt = (
            insert(User)
            .values(
                username=username,
                password_hash=password_hash,
                role=role,
                is_active=True,
            )
            .on_conflict_do_nothing(index_elements=[func.lower(User.username)])
            .returning(User)
        )
        return (await self.session.scalars(stmt)).one_or_none()

    async def list(self, q=None, role=None, is_active=None, limit=20, offset=0):
        stmt = select(User)
        if q:
            stmt = stmt.where(
                func.lower(User.username).contains(q.lower(), autoescape=True)
            )
        if role is not None:
            stmt = stmt.where(User.role == role)
        if is_active is not None:
            stmt = stmt.where(User.is_active == is_active)
        return await self._paginate(
            stmt.order_by(func.lower(User.username), User.id), limit, offset
        )
