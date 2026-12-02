from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from radar.db.models import Dossier
from radar.repositories.access_scope import readable_run_ids
from radar.repositories.base import BaseRepository


class DossierRepository(BaseRepository[Dossier]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Dossier)

    async def list(
        self,
        candidate_id: UUID | None = None,
        disease_id: UUID | None = None,
        snapshot_id: UUID | None = None,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
        *,
        user_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> tuple[list[Dossier], int]:
        statement = select(Dossier)
        if user_id is not None:
            statement = statement.where(Dossier.run_id.in_(readable_run_ids(user_id)))
        if run_id is not None:
            statement = statement.where(Dossier.run_id == run_id)
        if candidate_id is not None:
            statement = statement.where(Dossier.candidate_id == candidate_id)
        if disease_id is not None:
            statement = statement.where(Dossier.disease_id == disease_id)
        if snapshot_id is not None:
            statement = statement.where(Dossier.snapshot_id == snapshot_id)
        if status is not None:
            statement = statement.where(Dossier.status == status)
        return await self._paginate(
            statement.order_by(Dossier.created_at.desc(), Dossier.id), limit, offset
        )

    async def update(self, entity_id: UUID, values: dict[str, Any]) -> Dossier | None:
        if not values or values.keys() - {
            "content",
            "reviewed_at",
            "status",
            "cohort_id",
            "reviewed_by",
        }:
            raise ValueError("Invalid update fields")
        statement = (
            update(Dossier)
            .where(Dossier.id == entity_id, Dossier.status != "published")
            .values(**values)
            .returning(Dossier)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def get_for_update(self, dossier_id: UUID) -> Dossier | None:
        return (
            await self.session.scalars(
                select(Dossier)
                .where(Dossier.id == dossier_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).one_or_none()

    async def get_with_details(self, dossier_id: UUID) -> Dossier | None:
        stmt = (
            select(Dossier)
            .where(Dossier.id == dossier_id)
            .options(
                selectinload(Dossier.claims),
                selectinload(Dossier.recommendations),
                selectinload(Dossier.market_scenarios),
            )
        )
        return (await self.session.scalars(stmt)).one_or_none()

    async def list_versions(self, run_id: UUID, candidate_id: UUID) -> list[Dossier]:
        stmt = (
            select(Dossier)
            .where(
                Dossier.run_id == run_id,
                Dossier.candidate_id == candidate_id,
            )
            .order_by(Dossier.version.desc())
        )
        return list((await self.session.scalars(stmt)).all())

    async def get_latest_version(
        self, run_id: UUID, candidate_id: UUID
    ) -> Dossier | None:
        stmt = (
            select(Dossier)
            .where(
                Dossier.run_id == run_id,
                Dossier.candidate_id == candidate_id,
            )
            .order_by(Dossier.version.desc())
            .limit(1)
        )
        return (await self.session.scalars(stmt)).one_or_none()
