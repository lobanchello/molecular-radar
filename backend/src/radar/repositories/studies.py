from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from radar.db.models import (
    Cohort,
    Study,
    StudyCandidate,
    StudyDisease,
    StudyIdentifier,
    StudyResult,
)
from radar.repositories.base import BaseRepository


class StudyRepository(BaseRepository[Study]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Study)

    async def list(
        self,
        phase: str | None = None,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Study], int]:
        statement = select(Study)
        if phase is not None:
            statement = statement.where(Study.phase == phase)
        if status is not None:
            statement = statement.where(Study.status == status)
        return await self._paginate(statement.order_by(Study.id), limit, offset)

    async def get_by_identifier(
        self, source_id: UUID, external_id: str
    ) -> Study | None:
        statement = select(Study).where(
            select(StudyIdentifier.id)
            .where(
                StudyIdentifier.study_id == Study.id,
                StudyIdentifier.source_id == source_id,
                StudyIdentifier.external_id == external_id,
            )
            .exists()
        )
        result = await self.session.scalars(statement)
        return result.one_or_none()

    async def find_by_protocol(self, protocol_number: str, sponsor: str) -> list[Study]:
        statement = (
            select(Study)
            .where(Study.protocol_number == protocol_number, Study.sponsor == sponsor)
            .order_by(Study.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def list_by_candidate(self, candidate_id: UUID) -> list[Study]:
        statement = (
            select(Study)
            .where(
                select(StudyCandidate.study_id)
                .where(
                    StudyCandidate.study_id == Study.id,
                    StudyCandidate.candidate_id == candidate_id,
                )
                .exists()
            )
            .order_by(Study.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def update(self, entity_id: UUID, values: dict[str, Any]) -> Study | None:
        if not values or values.keys() - {
            "phase",
            "protocol_number",
            "enrollment",
            "start_date",
            "countries",
            "completion_date",
            "status",
            "phase_tags",
            "design",
            "sponsor",
        }:
            raise ValueError("Invalid update fields")
        statement = (
            update(Study)
            .where(Study.id == entity_id)
            .values(**values)
            .returning(Study)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def get_for_update(self, study_id: UUID) -> Study | None:
        statement = (
            select(Study)
            .where(Study.id == study_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.session.scalars(statement)).one_or_none()

    async def list_candidate_links(self, study_id: UUID) -> list[StudyCandidate]:
        statement = (
            select(StudyCandidate)
            .where(StudyCandidate.study_id == study_id)
            .order_by(StudyCandidate.candidate_id, StudyCandidate.role)
        )
        return list((await self.session.scalars(statement)).all())

    async def link_candidate(
        self, study_id: UUID, candidate_id: UUID, role: str
    ) -> None:
        statement = (
            insert(StudyCandidate)
            .values(study_id=study_id, candidate_id=candidate_id, role=role)
            .on_conflict_do_nothing()
        )
        await self.session.execute(statement)

    async def link_disease(self, study_id: UUID, disease_id: UUID) -> None:
        statement = (
            insert(StudyDisease)
            .values(study_id=study_id, disease_id=disease_id)
            .on_conflict_do_nothing()
        )
        await self.session.execute(statement)

    async def unlink_candidate(
        self, study_id: UUID, candidate_id: UUID, role: str
    ) -> bool:
        statement = (
            delete(StudyCandidate)
            .where(
                StudyCandidate.study_id == study_id,
                StudyCandidate.candidate_id == candidate_id,
                StudyCandidate.role == role,
            )
            .returning(StudyCandidate.study_id)
        )
        result = await self.session.execute(statement)
        return result.scalar_one_or_none() is not None

    async def get_with_details(self, study_id: UUID) -> Study | None:
        stmt = (
            select(Study)
            .where(Study.id == study_id)
            .options(
                selectinload(Study.identifiers),
                selectinload(Study.candidate_links),
                selectinload(Study.disease_links),
                selectinload(Study.cohorts),
                selectinload(Study.results),
            )
        )
        return (await self.session.scalars(stmt)).one_or_none()

    async def add_identifier(self, entity: StudyIdentifier) -> StudyIdentifier:
        self.session.add(entity)
        await self.session.flush()
        return entity

    async def get_cohort(self, cohort_id: UUID) -> Cohort | None:
        return await self.session.get(Cohort, cohort_id)

    async def get_result(self, result_id: UUID) -> StudyResult | None:
        return await self.session.get(StudyResult, result_id)

    async def create_cohort(self, entity: Cohort) -> Cohort:
        self.session.add(entity)
        await self.session.flush()
        return entity

    async def add_result(self, entity: StudyResult) -> StudyResult:
        self.session.add(entity)
        await self.session.flush()
        return entity

    async def add_results(
        self, entities: Sequence[StudyResult]
    ) -> Sequence[StudyResult]:
        self.session.add_all(entities)
        await self.session.flush()
        return entities

    async def update_cohort(
        self, entity_id: UUID, values: dict[str, Any]
    ) -> Cohort | None:
        if not values or values.keys() - {
            "name",
            "age_min",
            "disease_form",
            "biomarkers",
            "criteria",
            "age_max",
            "prior_therapy",
        }:
            raise ValueError("Invalid update fields")
        statement = (
            update(Cohort)
            .where(Cohort.id == entity_id)
            .values(**values)
            .returning(Cohort)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def list_cohorts(self, study_id: UUID) -> list[Cohort]:
        statement = (
            select(Cohort).where(Cohort.study_id == study_id).order_by(Cohort.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def list_results(self, study_id: UUID) -> list[StudyResult]:
        statement = (
            select(StudyResult)
            .where(StudyResult.study_id == study_id)
            .order_by(StudyResult.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())
