from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.models import MarketScenario
from radar.repositories.base import BaseRepository


class MarketScenarioRepository(BaseRepository[MarketScenario]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, MarketScenario)

    async def list_by_dossier(
        self,
        dossier_id: UUID | None = None,
        kind: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[MarketScenario], int]:
        statement = select(MarketScenario)
        if dossier_id is not None:
            statement = statement.where(MarketScenario.dossier_id == dossier_id)
        if kind is not None:
            statement = statement.where(MarketScenario.kind == kind)
        return await self._paginate(
            statement.order_by(MarketScenario.version.desc(), MarketScenario.id),
            limit,
            offset,
        )

    async def get_latest_version(
        self, dossier_id: UUID, kind: str
    ) -> MarketScenario | None:
        stmt = (
            select(MarketScenario)
            .where(MarketScenario.dossier_id == dossier_id, MarketScenario.kind == kind)
            .order_by(MarketScenario.version.desc())
            .limit(1)
        )
        return (await self.session.scalars(stmt)).one_or_none()

    async def latest_by_kind(self, dossier_id: UUID) -> dict[str, MarketScenario]:
        stmt = (
            select(MarketScenario)
            .where(MarketScenario.dossier_id == dossier_id)
            .distinct(MarketScenario.kind)
            .order_by(MarketScenario.kind, MarketScenario.version.desc())
        )
        return {row.kind: row for row in await self.session.scalars(stmt)}

    async def list_versions(self, dossier_id: UUID, kind: str) -> list[MarketScenario]:
        stmt = (
            select(MarketScenario)
            .where(MarketScenario.dossier_id == dossier_id, MarketScenario.kind == kind)
            .order_by(MarketScenario.version.desc())
        )
        return list((await self.session.scalars(stmt)).all())
