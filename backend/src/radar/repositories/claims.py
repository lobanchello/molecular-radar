from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.models import Claim, Dossier
from radar.repositories.base import BaseRepository


class ClaimRepository(BaseRepository[Claim]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Claim)

    async def list_by_dossier(
        self,
        dossier_id: UUID | None = None,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Claim], int]:
        statement = select(Claim)
        if dossier_id is not None:
            statement = statement.where(Claim.dossier_id == dossier_id)
        if status is not None:
            statement = statement.where(Claim.status == status)
        return await self._paginate(statement.order_by(Claim.id), limit, offset)

    async def list_by_field_path(
        self, dossier_id: UUID, field_path: str
    ) -> list[Claim]:
        statement = (
            select(Claim)
            .where(Claim.dossier_id == dossier_id, Claim.field_path == field_path)
            .order_by(Claim.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def update(self, entity_id: UUID, values: dict[str, Any]) -> Claim | None:
        if not values or values.keys() - {
            "extraction_meta",
            "value",
            "excerpt",
            "reviewed_at",
            "source_record_id",
            "field_path",
            "status",
            "reviewed_by",
        }:
            raise ValueError("Invalid update fields")
        statement = (
            update(Claim)
            .where(
                Claim.id == entity_id,
                select(Dossier.id)
                .where(Dossier.id == Claim.dossier_id, Dossier.status != "published")
                .exists(),
            )
            .values(**values)
            .returning(Claim)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def get_for_update(self, claim_id: UUID) -> Claim | None:
        return (
            await self.session.scalars(
                select(Claim)
                .where(Claim.id == claim_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).one_or_none()
