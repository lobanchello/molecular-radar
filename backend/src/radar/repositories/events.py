from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.models import Event, EventRecord, SourceRecord
from radar.repositories.base import BaseRepository


class EventRepository(BaseRepository[Event]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Event)

    async def list(
        self,
        candidate_id: UUID | None = None,
        study_id: UUID | None = None,
        disease_id: UUID | None = None,
        kind: str | None = None,
        country: str | None = None,
        signal: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Event], int]:
        statement = select(Event)
        if candidate_id is not None:
            statement = statement.where(Event.candidate_id == candidate_id)
        if study_id is not None:
            statement = statement.where(Event.study_id == study_id)
        if disease_id is not None:
            statement = statement.where(Event.disease_id == disease_id)
        if kind is not None:
            statement = statement.where(Event.kind == kind)
        if country is not None:
            statement = statement.where(Event.country == country)
        if signal is not None:
            statement = statement.where(Event.signal == signal)
        return await self._paginate(
            statement.order_by(Event.event_date.desc().nulls_last(), Event.id),
            limit,
            offset,
        )

    async def get_by_fingerprint(self, fingerprint: str) -> Event | None:
        statement = select(Event).where(Event.fingerprint == fingerprint)
        result = await self.session.scalars(statement)
        return result.one_or_none()

    async def list_by_candidate(self, candidate_id: UUID) -> list[Event]:
        statement = (
            select(Event).where(Event.candidate_id == candidate_id).order_by(Event.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def update(self, entity_id: UUID, values: dict[str, Any]) -> Event | None:
        if not values or values.keys() - {
            "date_precision",
            "fingerprint",
            "candidate_id",
            "signal",
            "publication_date",
            "summary",
            "country",
            "study_id",
            "kind",
            "event_date",
            "disease_id",
        }:
            raise ValueError("Invalid update fields")
        statement = (
            update(Event)
            .where(Event.id == entity_id)
            .values(**values)
            .returning(Event)
            .execution_options(populate_existing=True)
        )
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def link_record(self, event_id: UUID, source_record_id: UUID) -> None:
        statement = (
            insert(EventRecord)
            .values(event_id=event_id, source_record_id=source_record_id)
            .on_conflict_do_nothing()
        )
        await self.session.execute(statement)

    async def list_evidence(self, event_id: UUID) -> list[SourceRecord]:
        statement = (
            select(SourceRecord)
            .where(
                select(EventRecord.event_id)
                .where(
                    EventRecord.event_id == event_id,
                    EventRecord.source_record_id == SourceRecord.id,
                )
                .exists()
            )
            .order_by(SourceRecord.id)
        )
        result = await self.session.scalars(statement)
        return list(result.all())

    async def link_records(self, event_id: UUID, record_ids: Sequence[UUID]) -> None:
        if record_ids:
            await self.session.execute(
                insert(EventRecord)
                .values(
                    [
                        {"event_id": event_id, "source_record_id": rid}
                        for rid in set(record_ids)
                    ]
                )
                .on_conflict_do_nothing()
            )
