from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.models import CandidatePatent, Patent
from radar.repositories.base import BaseRepository


class PatentRepository(BaseRepository[Patent]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Patent)

    async def get_by_number_and_territory(
        self, number: str, territory: str
    ) -> Patent | None:
        statement = select(Patent).where(
            Patent.number == number, Patent.territory == territory
        )
        result = await self.session.scalars(statement)
        return result.one_or_none()

    async def list_by_candidate(self, candidate_id: UUID) -> list[Patent]:
        statement = (
            select(Patent)
            .where(
                select(CandidatePatent.patent_id)
                .where(
                    CandidatePatent.patent_id == Patent.id,
                    CandidatePatent.candidate_id == candidate_id,
                )
                .exists()
            )
            .order_by(Patent.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def update(self, entity_id: UUID, values: dict[str, Any]) -> Patent | None:
        if not values or values.keys() - {
            "holder",
            "family",
            "checked_at",
            "filed_on",
            "scope",
            "source_record_id",
            "status",
            "expires_on",
        }:
            raise ValueError("Invalid update fields")
        statement = (
            update(Patent)
            .where(Patent.id == entity_id)
            .values(**values)
            .returning(Patent)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def link_candidate(
        self, candidate_id: UUID, patent_id: UUID, relevance: str | None = None
    ) -> None:
        statement = (
            insert(CandidatePatent)
            .values(candidate_id=candidate_id, patent_id=patent_id, relevance=relevance)
            .on_conflict_do_nothing()
        )
        await self.session.execute(statement)
