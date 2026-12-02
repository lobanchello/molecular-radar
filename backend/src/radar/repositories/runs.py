from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.models import Run, Snapshot, SourceRun
from radar.repositories.access_scope import readable_run
from radar.repositories.base import BaseRepository


class RunRepository(BaseRepository[Run]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Run)

    async def list(
        self,
        disease_id: UUID | None = None,
        status: str | None = None,
        snapshot_id: UUID | None = None,
        limit: int = 20,
        offset: int = 0,
        *,
        user_id: UUID | None = None,
        owner_id: UUID | None = None,
        archived: bool = False,
    ) -> tuple[list[Run], int]:
        statement = select(Run).where(func.coalesce(Run.statistics["archived"].astext, "false") == ("true" if archived else "false"))
        if user_id is not None:
            statement = statement.where(readable_run(user_id))
        if owner_id is not None:
            statement = statement.where(Run.owner_id == owner_id)
        if disease_id is not None:
            statement = statement.where(Run.disease_id == disease_id)
        if status is not None:
            statement = statement.where(Run.status == status)
        if snapshot_id is not None:
            statement = statement.where(Run.snapshot_id == snapshot_id)
        return await self._paginate(
            statement.order_by(Run.created_at.desc(), Run.id), limit, offset
        )

    async def create(self, entity: Run) -> Run:
        return await self.add(entity)

    async def update_status(
        self, run_id: UUID, expected_status: str, status: str, *, errors: Any = None
    ) -> Run | None:
        transitions = {"pending": {"running", "failed"}, "running": {"failed"}}
        if status not in transitions.get(expected_status, set()):
            raise ValueError(
                "Invalid transition; use save_result for completed/partial"
            )
        values: dict[str, Any] = {"status": status}
        values["started_at" if status == "running" else "finished_at"] = datetime.now(
            UTC
        )
        if status == "failed":
            values.update(attempt_id=None, heartbeat_at=None, next_retry_at=None)
        if errors is not None:
            values["errors"] = errors
        stmt = (
            update(Run)
            .where(Run.id == run_id, Run.status == expected_status)
            .values(**values)
            .returning(Run)
            .execution_options(populate_existing=True)
        )
        return (await self.session.scalars(stmt)).one_or_none()

    async def save_result(
        self,
        run_id: UUID,
        snapshot_id: UUID,
        result: dict[str, Any],
        statistics: dict[str, Any],
        errors: list[Any],
        status: str,
    ) -> Run | None:
        if status not in {"completed", "partial"}:
            raise ValueError("Invalid terminal status")
        frozen = (
            select(Snapshot.id)
            .where(
                Snapshot.id == snapshot_id,
                Snapshot.frozen_at.is_not(None),
                Snapshot.as_of == Run.as_of,
            )
            .exists()
        )
        stmt = (
            update(Run)
            .where(
                Run.id == run_id,
                Run.status == "running",
                Run.result.is_(None),
                or_(Run.snapshot_id.is_(None), Run.snapshot_id == snapshot_id),
                frozen,
            )
            .values(
                snapshot_id=snapshot_id,
                result=result,
                statistics=statistics,
                errors=errors,
                status=status,
                finished_at=datetime.now(UTC),
                attempt_id=None,
                heartbeat_at=None,
                next_retry_at=None,
            )
            .returning(Run)
            .execution_options(populate_existing=True)
        )
        return (await self.session.scalars(stmt)).one_or_none()

    async def get_result(self, run_id: UUID) -> dict[str, Any] | None:
        return await self.session.scalar(
            select(Run.result).where(
                Run.id == run_id, Run.status.in_(["completed", "partial"])
            )
        )

    async def list_unfinished(self) -> list[Run]:
        return list(
            (
                await self.session.scalars(
                    select(Run)
                    .where(Run.status.in_(["pending", "running"]))
                    .order_by(Run.id)
                )
            ).all()
        )

    async def create_source_run(self, entity: SourceRun) -> SourceRun:
        self.session.add(entity)
        await self.session.flush()
        return entity

    async def update_source_run(
        self, source_run_id: UUID, values: dict[str, Any]
    ) -> SourceRun | None:
        if not values or values.keys() - {
            "status",
            "method",
            "started_at",
            "finished_at",
            "records_count",
            "error",
            "details",
        }:
            raise ValueError("Invalid source run fields")
        stmt = (
            update(SourceRun)
            .where(
                SourceRun.id == source_run_id,
                select(Run.id)
                .where(Run.id == SourceRun.run_id, Run.status == "running")
                .exists(),
            )
            .values(**values)
            .returning(SourceRun)
            .execution_options(populate_existing=True)
        )
        return (await self.session.scalars(stmt)).one_or_none()

    async def list_source_runs(self, run_id: UUID) -> list[SourceRun]:
        statement = (
            select(SourceRun).where(SourceRun.run_id == run_id).order_by(SourceRun.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def update_statistics(
        self, entity_id: UUID, values: dict[str, Any]
    ) -> Run | None:
        if not values or values.keys() - {"statistics"}:
            raise ValueError("Invalid update fields")
        statement = (
            update(Run)
            .where(Run.id == entity_id, Run.status == "running")
            .values(**values)
            .returning(Run)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def attach_snapshot(
        self, entity_id: UUID, values: dict[str, Any]
    ) -> Run | None:
        if not values or values.keys() - {"snapshot_id"}:
            raise ValueError("Invalid update fields")
        statement = (
            update(Run)
            .where(
                Run.id == entity_id,
                Run.status.in_(["pending", "running"]),
                Run.snapshot_id.is_(None),
            )
            .values(**values)
            .returning(Run)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(statement)).scalar_one_or_none()
