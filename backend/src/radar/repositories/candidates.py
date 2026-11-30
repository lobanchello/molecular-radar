from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from radar.db.models import Candidate, CandidateAlias, CandidateDisease
from radar.repositories.base import BaseRepository


class CandidateRepository(BaseRepository[Candidate]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Candidate)

    async def list(
        self, product_type: str | None = None, limit: int = 20, offset: int = 0
    ) -> tuple[list[Candidate], int]:
        statement = select(Candidate)
        if product_type is not None:
            statement = statement.where(Candidate.product_type == product_type)
        return await self._paginate(
            statement.order_by(Candidate.name, Candidate.id), limit, offset
        )

    async def get_by_ids(self, ids: Sequence[UUID]) -> list[Candidate]:
        statement = (
            select(Candidate).where(Candidate.id.in_(ids)).order_by(Candidate.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def find_by_alias(self, normalized_alias: str) -> list[Candidate]:
        statement = (
            select(Candidate)
            .where(
                select(CandidateAlias.id)
                .where(
                    CandidateAlias.candidate_id == Candidate.id,
                    CandidateAlias.normalized_alias == normalized_alias,
                )
                .exists()
            )
            .order_by(Candidate.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def list_by_disease(self, disease_id: UUID) -> list[Candidate]:
        statement = (
            select(Candidate)
            .where(
                select(CandidateDisease.candidate_id)
                .where(
                    CandidateDisease.candidate_id == Candidate.id,
                    CandidateDisease.disease_id == disease_id,
                )
                .exists()
            )
            .order_by(Candidate.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def list_aliases(self, candidate_id: UUID) -> list[CandidateAlias]:
        statement = (
            select(CandidateAlias)
            .where(CandidateAlias.candidate_id == candidate_id)
            .order_by(CandidateAlias.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def update(self, entity_id: UUID, values: dict[str, Any]) -> Candidate | None:
        if not values or values.keys() - {
            "name",
            "product_type",
            "technology",
            "developers",
            "mechanism_of_action",
            "targets",
            "products",
            "classification_codes",
        }:
            raise ValueError("Invalid update fields")
        statement = (
            update(Candidate)
            .where(Candidate.id == entity_id)
            .values(**values)
            .returning(Candidate)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def get_for_update(self, candidate_id: UUID) -> Candidate | None:
        statement = (
            select(Candidate)
            .where(Candidate.id == candidate_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.session.scalars(statement)).one_or_none()

    async def link_disease(
        self, candidate_id: UUID, disease_id: UUID, source_record_id: UUID | None = None
    ) -> None:
        statement = (
            insert(CandidateDisease)
            .values(
                candidate_id=candidate_id,
                disease_id=disease_id,
                source_record_id=source_record_id,
            )
            .on_conflict_do_nothing()
        )
        await self.session.execute(statement)

    async def add_alias(self, entity: CandidateAlias) -> CandidateAlias:
        self.session.add(entity)
        await self.session.flush()
        return entity

    async def get_with_details(self, candidate_id: UUID) -> Candidate | None:
        stmt = (
            select(Candidate)
            .where(Candidate.id == candidate_id)
            .options(
                selectinload(Candidate.aliases),
                selectinload(Candidate.disease_links),
                selectinload(Candidate.study_links),
                selectinload(Candidate.patent_links),
                selectinload(Candidate.events),
            )
        )
        return (await self.session.scalars(stmt)).one_or_none()
