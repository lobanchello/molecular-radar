from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.models import Recommendation
from radar.repositories.base import BaseRepository


class RecommendationRepository(BaseRepository[Recommendation]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Recommendation)

    async def list_by_dossier(
        self,
        dossier_id: UUID | None = None,
        action: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Recommendation], int]:
        statement = select(Recommendation)
        if dossier_id is not None:
            statement = statement.where(Recommendation.dossier_id == dossier_id)
        if action is not None:
            statement = statement.where(Recommendation.action == action)
        return await self._paginate(
            statement.order_by(Recommendation.created_at.desc(), Recommendation.id),
            limit,
            offset,
        )

    async def list_by_scenario(self, scenario_id: UUID) -> list[Recommendation]:
        statement = (
            select(Recommendation)
            .where(Recommendation.market_scenario_id == scenario_id)
            .order_by(Recommendation.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())
