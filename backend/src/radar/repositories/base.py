from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.base import Base


class BaseRepository[Entity: Base]:
    def __init__(self, session: AsyncSession, model: type[Entity]) -> None:
        self.session = session
        self.model = model

    async def get_by_id(self, entity_id: UUID) -> Entity | None:
        return await self.session.get(self.model, entity_id)

    async def add(self, entity: Entity) -> Entity:
        self.session.add(entity)
        await self.session.flush()
        return entity

    async def add_many(self, entities: Sequence[Entity]) -> Sequence[Entity]:
        self.session.add_all(entities)
        await self.session.flush()
        return entities

    async def refresh(self, entity: Entity) -> Entity:
        await self.session.refresh(entity)
        return entity

    async def _paginate(
        self,
        statement: Select[tuple[Entity]],
        limit: int,
        offset: int,
    ) -> tuple[list[Entity], int]:
        count_statement = select(func.count()).select_from(
            statement.order_by(None).subquery()
        )
        total = await self.session.scalar(count_statement)

        result = await self.session.execute(statement.limit(limit).offset(offset))
        entities = list(result.scalars().all())
        return entities, total or 0
