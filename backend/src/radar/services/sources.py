from radar.core.exceptions.base import BusinessValidationError
from radar.core.exceptions.events import EventNotInRunError
from radar.core.exceptions.snapshots import SnapshotMismatchError, SnapshotNotFoundError
from radar.core.exceptions.sources import (
    SourceDisabledError,
    SourceNotFoundError,
    SourceRecordNotFoundError,
)
from radar.core.security.principal import CurrentUser
from radar.repositories.access_scope import readable_record_ids
from radar.repositories.snapshots import SnapshotRepository
from radar.repositories.source_records import SourceRecordRepository
from radar.repositories.sources import SourceRepository
from radar.schemas.sources import SourceRead, SourceRecordDetail, SourceRecordSummary

from ._common import by_id, evidence_ids, frozen_run, items, operation, page, require
from .access import AccessService


class SourceService:
    def __init__(self, session, adapter_keys=None):
        self.session = session
        self.sources = SourceRepository(session)
        self.records = SourceRecordRepository(session)
        self.snapshots = SnapshotRepository(session)
        self.adapter_keys = adapter_keys or {}

    def _read(self, row):
        return SourceRead(
            **{
                k: getattr(row, k)
                for k in SourceRead.model_fields
                if k not in {"adapter_key", "ru_restriction"}
            },
            adapter_key=self.adapter_keys.get(row.name, row.name),
        )

    @operation
    async def get_by_id(self, source_id, *, current_user: CurrentUser):
        return self._read(
            require(await self.sources.get_by_id(source_id), SourceNotFoundError)
        )

    @operation
    async def list(
        self,
        country=None,
        kind=None,
        enabled=None,
        limit=20,
        offset=0,
        *,
        current_user: CurrentUser,
    ):
        rows, total = await self.sources.list(
            country=country, kind=kind, enabled=enabled, limit=limit, offset=offset
        )
        return page(SourceRead, [self._read(x) for x in rows], total, limit, offset)

    @operation
    async def get_enabled_sources(self):
        result = []
        offset = 0
        while True:
            rows, total = await self.sources.list(
                enabled=True, limit=100, offset=offset
            )
            result.extend(self._read(x) for x in rows)
            offset += len(rows)
            if offset >= total or not rows:
                return result

    @operation
    async def validate_sources(self, source_ids, *, reuse=False):
        rows = await self.sources.get_by_ids(source_ids)
        if {r.id for r in rows} != set(source_ids):
            raise SourceNotFoundError()
        if not reuse and any(not r.enabled for r in rows):
            raise SourceDisabledError()
        return [self._read(r) for r in rows]

    @operation
    async def seed_sources(self, records):
        return [self._read(await self.sources.upsert(dict(data))) for data in records]

    @operation
    async def get_record(self, record_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_record_read(record_id, current_user)
        return SourceRecordDetail.model_validate(
            require(await self.records.get_by_id(record_id), SourceRecordNotFoundError)
        )

    @operation
    async def get_record_versions(
        self, source_id, external_id, *, current_user: CurrentUser
    ):
        require(await self.sources.get_by_id(source_id), SourceNotFoundError)
        records = await self.records.list_versions(source_id, external_id)
        visible = set(
            (await self.session.scalars(readable_record_ids(current_user.id))).all()
        )
        return [
            SourceRecordSummary.model_validate(x) for x in records if x.id in visible
        ]

    @operation
    async def list_records(
        self,
        source_id=None,
        snapshot_id=None,
        event_id=None,
        run_id=None,
        limit=20,
        offset=0,
        *,
        current_user: CurrentUser,
    ):
        access = AccessService(self.session)
        if run_id is not None:
            await access.require_run_read(run_id, current_user)
        if snapshot_id is not None:
            await access.require_snapshot_read(snapshot_id, current_user)
        if event_id is not None and run_id is None:
            raise BusinessValidationError("run_id is required with event_id.")
        record_ids = None
        if run_id is not None:
            run, result = await frozen_run(self.session, run_id)
            if snapshot_id is not None and snapshot_id != run.snapshot_id:
                raise SnapshotMismatchError()
            snapshot_id = run.snapshot_id
            if event_id is not None:
                event = by_id(items(result, "events"), event_id, EventNotInRunError)
                record_ids = list(evidence_ids(event))
                event_id = None
            else:
                record_ids = list(evidence_ids(result))
        if snapshot_id is not None:
            require(await self.snapshots.get_by_id(snapshot_id), SnapshotNotFoundError)
        rows, total = await self.records.list(
            source_id=source_id,
            snapshot_id=snapshot_id,
            event_id=event_id,
            record_ids=record_ids,
            limit=limit,
            offset=offset,
            user_id=current_user.id,
        )
        return page(SourceRecordSummary, rows, total, limit, offset)
