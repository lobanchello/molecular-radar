from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.models import Alternative
from radar.repositories.base import BaseRepository


class AlternativeRepository(BaseRepository[Alternative]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Alternative)

    async def list_by_cohort(self, cohort_id: UUID) -> list[Alternative]:
        statement = (
            select(Alternative)
            .where(Alternative.cohort_id == cohort_id)
            .order_by(Alternative.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def update(
        self, entity_id: UUID, values: dict[str, Any]
    ) -> Alternative | None:
        if not values or values.keys() - {
            "guideline_status",
            "name",
            "package",
            "access",
            "price_date",
            "currency",
            "regimen",
            "price",
            "source_record_id",
            "registration",
        }:
            raise ValueError("Invalid update fields")
        statement = (
            update(Alternative)
            .where(Alternative.id == entity_id)
            .values(**values)
            .returning(Alternative)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(statement)).scalar_one_or_none()
