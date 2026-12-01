from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.models import ReviewHistory
from radar.repositories.access_scope import readable_dossier_ids
from radar.repositories.base import BaseRepository


class ReviewRepository(BaseRepository[ReviewHistory]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, ReviewHistory)

    async def list(
        self,
        dossier_id: UUID | None = None,
        entity_type: str | None = None,
        entity_id: UUID | None = None,
        limit: int = 20,
        offset: int = 0,
        *,
        user_id: UUID | None = None,
    ) -> tuple[list[ReviewHistory], int]:
        statement = select(ReviewHistory)
        if user_id is not None:
            statement = statement.where(
                ReviewHistory.dossier_id.in_(readable_dossier_ids(user_id))
            )
        if dossier_id is not None:
            statement = statement.where(ReviewHistory.dossier_id == dossier_id)
        if entity_type is not None:
            statement = statement.where(ReviewHistory.entity_type == entity_type)
        if entity_id is not None:
            statement = statement.where(ReviewHistory.entity_id == entity_id)
        return await self._paginate(
            statement.order_by(ReviewHistory.created_at.desc(), ReviewHistory.id),
            limit,
            offset,
        )

    async def list_by_entity(
        self, entity_type: str, entity_id: UUID
    ) -> list[ReviewHistory]:
        statement = (
            select(ReviewHistory)
            .where(
                ReviewHistory.entity_type == entity_type,
                ReviewHistory.entity_id == entity_id,
            )
            .order_by(ReviewHistory.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def list_by_dossier(self, dossier_id: UUID) -> list[ReviewHistory]:
        statement = (
            select(ReviewHistory)
            .where(ReviewHistory.dossier_id == dossier_id)
            .order_by(ReviewHistory.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())
