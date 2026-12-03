from datetime import UTC, datetime, time

from radar.core.exceptions.snapshots import (
    SnapshotFrozenError,
    SnapshotMismatchError,
    SnapshotNotFoundError,
)
from radar.core.security.principal import CurrentUser
from radar.db.models import Snapshot
from radar.pipeline.logic import REPLAYABLE_PIPELINE_VERSIONS
from radar.repositories.runs import RunRepository
from radar.repositories.snapshots import SnapshotRepository
from radar.repositories.source_records import SourceRecordRepository
from radar.schemas.candidates import CandidateSummary
from radar.schemas.events import EventRead
from radar.schemas.snapshots import EventChange, SnapshotComparison, SnapshotRead
from radar.schemas.sources import SourceRecordSummary

from ._common import (
    check_records,
    frozen_run,
    items,
    operation,
    page,
    require,
    require_valid,
    utcnow,
)
from .access import AccessService


class SnapshotService:
    def __init__(self, session, *, archive_verifier=None):
        # Verifier is a trusted, synchronous local proof checker; no network calls.
        self.archive_verifier = archive_verifier
        self.session = session
        self.snapshots = SnapshotRepository(session)
        self.records = SourceRecordRepository(session)
        self.runs = RunRepository(session)

    async def _read(self, row, *, current_user: CurrentUser | None = None):
        ids = []
        offset = 0
        while True:
            runs, total = await self.runs.list(
                snapshot_id=row.id,
                limit=100,
                offset=offset,
                user_id=current_user.id if current_user is not None else None,
            )
            ids.extend(r.id for r in runs)
            offset += len(runs)
            if offset >= total or not runs:
                break
        return SnapshotRead(
            id=row.id,
            as_of=row.as_of,
            created_at=row.created_at,
            kind=row.kind,
            limitations=[row.limitations] if row.limitations else None,
            frozen_at=row.frozen_at,
            record_count=await self.snapshots.count_records(row.id),
            run_ids=ids,
        )

    @operation
    async def _get_by_id_internal(self, snapshot_id):
        return await self._read(
            require(await self.snapshots.get_by_id(snapshot_id), SnapshotNotFoundError)
        )

    @operation
    async def get_by_id(self, snapshot_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_snapshot_read(
            snapshot_id, current_user
        )
        return await self._read(
            require(await self.snapshots.get_by_id(snapshot_id), SnapshotNotFoundError),
            current_user=current_user,
        )

    @operation
    async def list(
        self,
        as_of=None,
        kind=None,
        disease_id=None,
        limit=20,
        offset=0,
        *,
        current_user: CurrentUser,
    ):
        rows, total = await self.snapshots.list(
            as_of=as_of,
            kind=kind,
            disease_id=disease_id,
            limit=limit,
            offset=offset,
            user_id=current_user.id,
        )
        return page(
            SnapshotRead,
            [await self._read(r, current_user=current_user) for r in rows],
            total,
            limit,
            offset,
        )

    @operation
    async def create(self, as_of, kind="observed", limitations=None):
        require_valid(as_of <= utcnow().date(), "Future snapshot is not allowed.")
        require_valid(kind in {"observed", "reconstructed"}, "Invalid snapshot kind.")
        if isinstance(limitations, list):
            limitations = "\n".join(limitations)
        require_valid(
            kind != "reconstructed" or bool(limitations and limitations.strip()),
            "Reconstruction requires limitations.",
        )
        return await self._read(
            await self.snapshots.add(
                Snapshot(as_of=as_of, kind=kind, limitations=limitations)
            )
        )

    def _validate_record_availability(self, record, snapshot):
        cutoff = datetime.combine(snapshot.as_of, time.max, tzinfo=UTC)
        # Conservative MVP: later fetches need an archival proof validator, not merely an old publication date.
        dates_ok = all(
            v is None or v <= cutoff for v in (record.published_at, record.updated_at)
        )
        observed = record.fetched_at <= cutoff and dates_ok
        archived = (
            snapshot.kind == "reconstructed"
            and dates_ok
            and self.archive_verifier is not None
            and self.archive_verifier(record, snapshot.as_of)
        )
        require_valid(
            observed or archived,
            "Record version is not demonstrably available at the snapshot date.",
        )

    @operation
    async def add_records(self, snapshot_id, record_ids):
        row = require(
            await self.snapshots.get_for_update(snapshot_id), SnapshotNotFoundError
        )
        if row.frozen_at is not None:
            raise SnapshotFrozenError()
        ids = await check_records(self.session, record_ids)
        for record in await self.records.get_by_ids(list(ids)):
            self._validate_record_availability(record, row)
        if not await self.snapshots.add_records(snapshot_id, list(ids)):
            raise SnapshotFrozenError()
        return await self._read(row)

    @operation
    async def list_records(
        self, snapshot_id, limit=20, offset=0, *, current_user: CurrentUser
    ):
        await AccessService(self.session).require_snapshot_read(
            snapshot_id, current_user
        )
        require(await self.snapshots.get_by_id(snapshot_id), SnapshotNotFoundError)
        rows, total = await self.snapshots.list_records(snapshot_id, limit, offset)
        return page(SourceRecordSummary, rows, total, limit, offset)

    @operation
    async def freeze(self, snapshot_id):
        row = require(
            await self.snapshots.get_for_update(snapshot_id), SnapshotNotFoundError
        )
        if row.frozen_at is None:
            row = require(await self.snapshots.freeze(snapshot_id), SnapshotFrozenError)
        return await self._read(row)

    @operation
    async def validate_reuse(self, snapshot_id, payload, *, current_user: CurrentUser):
        await AccessService(self.session).require_snapshot_read(
            snapshot_id, current_user, owned=True
        )
        row = require(
            await self.snapshots.get_by_id(snapshot_id), SnapshotNotFoundError
        )
        if row.frozen_at is None or row.as_of != payload.as_of:
            raise SnapshotMismatchError()
        offset = 0
        while True:
            runs, total = await self.runs.list(
                snapshot_id=snapshot_id,
                disease_id=payload.disease_id,
                limit=100,
                offset=offset,
                owner_id=current_user.id,
            )
            for run in runs:
                p = run.parameters or {}
                if run.statistics.get("pipeline_version") in REPLAYABLE_PIPELINE_VERSIONS:
                    # An exact replay preserves the same gaps and failed sources.
                    # It never uses partial coverage for a different filter set.
                    if run.statistics.get("test_only"):
                        continue
                    if (
                        run.status in {"completed", "partial"}
                        and run.period_start == payload.period_start
                        and run.period_end == payload.period_end
                        and all(
                            set(map(str, getattr(payload, k))) == set(map(str, p.get(k, [])))
                            for k in ("source_ids", "countries", "event_kinds")
                        )
                    ):
                        return run
                    continue
                if (
                    run.status in {"completed", "partial"}
                    and run.period_start <= payload.period_start
                    and (run.period_end >= payload.period_end)
                    and all(
                        set(map(str, getattr(payload, k)))
                        <= set(map(str, p.get(k, [])))
                        for k in ("source_ids", "countries", "event_kinds")
                    )
                ):
                    covered = {
                        x.source_id
                        for x in await self.runs.list_source_runs(run.id)
                        if x.status == "completed"
                    }
                    if set(payload.source_ids) <= covered:
                        return run
            offset += len(runs)
            if offset >= total or not runs:
                break
        raise SnapshotMismatchError("Snapshot does not cover these filters.")

    @operation
    async def compare(self, from_run_id, to_run_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_run_read(from_run_id, current_user)
        await AccessService(self.session).require_run_read(to_run_id, current_user)
        a, ar = await frozen_run(self.session, from_run_id)
        b, br = await frozen_run(self.session, to_run_id)
        if a.disease_id != b.disease_id:
            raise SnapshotMismatchError("Different diseases.")

        def index(r, k):
            return {str(x["id"]): x for x in items(r, k)}

        ae, be = (index(ar, "events"), index(br, "events"))
        ac, bc = (index(ar, "candidates"), index(br, "candidates"))

        def summary(x):
            return CandidateSummary.model_validate(
                {k: v for k, v in x.items() if k in CandidateSummary.model_fields}
            )

        return SnapshotComparison(
            from_run_id=from_run_id,
            to_run_id=to_run_id,
            added_events=[
                EventRead.model_validate(be[k]) for k in sorted(be.keys() - ae.keys())
            ],
            removed_events=[
                EventRead.model_validate(ae[k]) for k in sorted(ae.keys() - be.keys())
            ],
            changed_events=[
                EventChange(
                    before=EventRead.model_validate(ae[k]),
                    after=EventRead.model_validate(be[k]),
                )
                for k in sorted(ae.keys() & be.keys())
                if ae[k] != be[k]
            ],
            added_candidates=[summary(bc[k]) for k in sorted(bc.keys() - ac.keys())],
            removed_candidates=[summary(ac[k]) for k in sorted(ac.keys() - bc.keys())],
            coverage_changes=[
                {"before": ar.get("coverage", []), "after": br.get("coverage", [])}
            ]
            if ar.get("coverage") != br.get("coverage")
            else [],
            limitations=list(
                dict.fromkeys(ar.get("limitations", []) + br.get("limitations", []))
            ),
        )
