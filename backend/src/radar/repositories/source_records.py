from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.models import EventRecord, SnapshotRecord, SourceRecord
from radar.repositories.access_scope import readable_record_ids
from radar.repositories.base import BaseRepository


class SourceRecordRepository(BaseRepository[SourceRecord]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, SourceRecord)

    async def get_by_ids(self, ids: Sequence[UUID]) -> list[SourceRecord]:
        return list(
            (
                await self.session.scalars(
                    select(SourceRecord).where(SourceRecord.id.in_(ids))
                )
            ).all()
        )

    async def get_by_fingerprint(
        self, source_id: UUID, external_id: str, content_hash: str
    ) -> SourceRecord | None:
        return (
            await self.session.scalars(
                select(SourceRecord).where(
                    SourceRecord.source_id == source_id,
                    SourceRecord.external_id == external_id,
                    SourceRecord.content_hash == content_hash,
                )
            )
        ).one_or_none()

    async def insert_if_absent(self, data: dict[str, Any]) -> tuple[SourceRecord, bool]:
        stmt = (
            insert(SourceRecord)
            .values(**data)
            .on_conflict_do_nothing(
                index_elements=[
                    SourceRecord.source_id,
                    SourceRecord.external_id,
                    SourceRecord.content_hash,
                ]
            )
            .returning(SourceRecord)
        )
        record = (await self.session.scalars(stmt)).one_or_none()
        if record is not None:
            return record, True
        existing = await self.get_by_fingerprint(
            data["source_id"], data["external_id"], data["content_hash"]
        )
        if existing is None:
            raise RuntimeError(
                "Conflicting source record not visible; retry transaction"
            )
        return existing, False

    async def bulk_insert(
        self, records: Sequence[dict[str, Any]]
    ) -> list[tuple[SourceRecord, bool]]:
        return [await self.insert_if_absent(record) for record in records]

    async def list(
        self,
        source_id: UUID | None = None,
        snapshot_id: UUID | None = None,
        event_id: UUID | None = None,
        record_ids: Sequence[UUID] | None = None,
        limit: int = 20,
        offset: int = 0,
        *,
        user_id: UUID | None = None,
    ) -> tuple[list[SourceRecord], int]:
        stmt = select(SourceRecord)
        if user_id is not None:
            stmt = stmt.where(SourceRecord.id.in_(readable_record_ids(user_id)))
        if source_id is not None:
            stmt = stmt.where(SourceRecord.source_id == source_id)
        if snapshot_id is not None:
            stmt = stmt.where(
                select(SnapshotRecord.source_record_id)
                .where(
                    SnapshotRecord.snapshot_id == snapshot_id,
                    SnapshotRecord.source_record_id == SourceRecord.id,
                )
                .exists()
            )
        if event_id is not None:
            stmt = stmt.where(
                select(EventRecord.source_record_id)
                .where(
                    EventRecord.event_id == event_id,
                    EventRecord.source_record_id == SourceRecord.id,
                )
                .exists()
            )
        if record_ids is not None:
            stmt = stmt.where(SourceRecord.id.in_(record_ids))
        return await self._paginate(
            stmt.order_by(SourceRecord.fetched_at.desc(), SourceRecord.id),
            limit,
            offset,
        )

    async def list_versions(
        self, source_id: UUID, external_id: str
    ) -> list[SourceRecord]:
        stmt = (
            select(SourceRecord)
            .where(
                SourceRecord.source_id == source_id,
                SourceRecord.external_id == external_id,
            )
            .order_by(SourceRecord.fetched_at, SourceRecord.id)
        )
        return list((await self.session.scalars(stmt)).all())

    async def list_as_of(
        self, cutoff: datetime, source_ids: Sequence[UUID]
    ) -> list[SourceRecord]:
        # Conservative observed-only selection. Reconstructed records require separate evidence validation.
        stmt = (
            select(SourceRecord)
            .where(
                SourceRecord.source_id.in_(source_ids),
                SourceRecord.fetched_at <= cutoff,
                or_(
                    SourceRecord.published_at.is_(None),
                    SourceRecord.published_at <= cutoff,
                ),
                or_(
                    SourceRecord.updated_at.is_(None), SourceRecord.updated_at <= cutoff
                ),
            )
            .order_by(SourceRecord.id)
        )
        return list((await self.session.scalars(stmt)).all())
