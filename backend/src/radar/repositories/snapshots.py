from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.models import Run, Snapshot, SnapshotRecord, SourceRecord
from radar.repositories.access_scope import readable_snapshot_ids
from radar.repositories.base import BaseRepository


class SnapshotRepository(BaseRepository[Snapshot]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Snapshot)

    async def list(
        self,
        as_of: date | None = None,
        kind: str | None = None,
        disease_id: UUID | None = None,
        limit: int = 20,
        offset: int = 0,
        *,
        user_id: UUID | None = None,
    ) -> tuple[list[Snapshot], int]:
        statement = select(Snapshot)
        if user_id is not None:
            statement = statement.where(
                Snapshot.id.in_(readable_snapshot_ids(user_id, disease_id=disease_id))
            )
        if as_of is not None:
            statement = statement.where(Snapshot.as_of == as_of)
        if kind is not None:
            statement = statement.where(Snapshot.kind == kind)
        if disease_id is not None:
            statement = statement.where(
                select(Run.id)
                .where(Run.snapshot_id == Snapshot.id, Run.disease_id == disease_id)
                .exists()
            )
        return await self._paginate(
            statement.order_by(Snapshot.as_of.desc(), Snapshot.id), limit, offset
        )

    async def get_for_update(self, snapshot_id: UUID) -> Snapshot | None:
        return (
            await self.session.scalars(
                select(Snapshot)
                .where(Snapshot.id == snapshot_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).one_or_none()

    async def add_records(self, snapshot_id: UUID, record_ids: Sequence[UUID]) -> bool:
        snapshot = await self.get_for_update(snapshot_id)
        if snapshot is None or snapshot.frozen_at is not None:
            return False
        if record_ids:
            await self.session.execute(
                insert(SnapshotRecord)
                .values(
                    [
                        {"snapshot_id": snapshot_id, "source_record_id": rid}
                        for rid in set(record_ids)
                    ]
                )
                .on_conflict_do_nothing()
            )
        return True

    async def freeze(self, snapshot_id: UUID) -> Snapshot | None:
        stmt = (
            update(Snapshot)
            .where(Snapshot.id == snapshot_id, Snapshot.frozen_at.is_(None))
            .values(frozen_at=datetime.now(UTC))
            .returning(Snapshot)
            .execution_options(populate_existing=True)
        )
        return (await self.session.scalars(stmt)).one_or_none()

    async def list_records(
        self, snapshot_id: UUID, limit: int = 20, offset: int = 0
    ) -> tuple[list[SourceRecord], int]:
        stmt = (
            select(SourceRecord)
            .join(SnapshotRecord, SnapshotRecord.source_record_id == SourceRecord.id)
            .where(SnapshotRecord.snapshot_id == snapshot_id)
            .order_by(SourceRecord.id)
        )
        total = await self.session.scalar(
            select(func.count()).select_from(stmt.order_by(None).subquery())
        )
        return list(
            (await self.session.scalars(stmt.limit(limit).offset(offset))).all()
        ), total or 0

    async def record_ids(self, snapshot_id: UUID) -> set[UUID]:
        return set((await self.session.scalars(
            select(SnapshotRecord.source_record_id).where(
                SnapshotRecord.snapshot_id == snapshot_id
            )
        )).all())

    async def contains_record(self, snapshot_id: UUID, record_id: UUID) -> bool:
        return bool(
            await self.session.scalar(
                select(
                    select(SnapshotRecord.snapshot_id)
                    .where(
                        SnapshotRecord.snapshot_id == snapshot_id,
                        SnapshotRecord.source_record_id == record_id,
                    )
                    .exists()
                )
            )
        )

    async def count_records(self, snapshot_id: UUID) -> int:
        return (
            await self.session.scalar(
                select(func.count())
                .select_from(SnapshotRecord)
                .where(SnapshotRecord.snapshot_id == snapshot_id)
            )
            or 0
        )
