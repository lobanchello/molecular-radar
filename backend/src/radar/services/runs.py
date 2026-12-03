from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update

from radar.core.exceptions.base import ConflictError
from radar.core.exceptions.diseases import DiseaseNotFoundError
from radar.core.exceptions.runs import InvalidRunStateError, RunNotFoundError
from radar.core.exceptions.snapshots import SnapshotMismatchError
from radar.core.security.principal import CurrentUser
from radar.db.models import Dossier, Run, Source, SourceRun
from radar.repositories.diseases import DiseaseRepository
from radar.repositories.runs import RunRepository
from radar.repositories.snapshots import SnapshotRepository
from radar.schemas.diseases import DiseaseRead
from radar.schemas.runs import (
    RunAccepted,
    RunCreate,
    RunDetail,
    RunSummary,
    SourceRunRead,
)

from ._common import evidence_ids, frozen_run, operation, page, require, require_valid
from .access import AccessService, require_researcher
from .snapshots import SnapshotService
from .sources import SourceService


@dataclass(frozen=True)
class RunOutput:
    snapshot_id: UUID
    result: dict[str, Any]
    statistics: dict[str, Any] = field(default_factory=dict)
    errors: list[dict[str, Any]] = field(default_factory=list)
    status: str = "completed"


class PipelineExecutor(Protocol):
    async def execute(self, context: RunDetail) -> RunOutput: ...


class RunService:
    def __init__(
        self,
        session,
        *,
        versions=None,
        executor: PipelineExecutor | None = None,
        attempt_id: UUID | None = None,
    ):
        self.session = session
        self.runs = RunRepository(session)
        self.diseases = DiseaseRepository(session)
        self.snapshots = SnapshotService(session)
        self.sources = SourceService(session)
        self.versions = dict(versions or {"result_schema": "1", "service_rules": "1"})
        self.executor = executor
        self.attempt_id = attempt_id

    def _capture_versions(self, disease):
        return {**self.versions, "disease_dictionary": disease.version}

    async def _validate_parameters(self, payload):
        # Revalidate even DTOs created using model_construct or model_copy.
        return RunCreate.model_validate(payload.model_dump())

    @operation
    async def create(
        self,
        payload: RunCreate,
        *,
        current_user: CurrentUser,
        trace_id: UUID | None = None,
    ):
        require_researcher(current_user)
        payload = await self._validate_parameters(payload)
        disease = require(
            await self.diseases.get_visible(payload.disease_id, current_user.id),
            DiseaseNotFoundError,
        )
        if not payload.source_ids and payload.snapshot_id is None:
            # Working structured APIs are optional tools, not a closed search catalog.
            source_ids = list((await self.session.scalars(
                select(Source.id).where(
                    Source.enabled.is_(True), Source.access_method == "api",
                    Source.country.is_(None) | Source.country.in_(payload.countries),
                )
            )).all())
            payload = payload.model_copy(update={"source_ids": source_ids})
        sources = await self.sources.validate_sources(
            payload.source_ids, reuse=payload.snapshot_id is not None
        )
        if payload.snapshot_id is None:
            # Retry and saved search forms can carry the old, broader source list.
            # Exact Replay keeps the original scope; live collection does not.
            sources = [
                source for source in sources
                if source.country is None or source.country in payload.countries or source.country == "RU"
            ]
            require_valid(bool(sources), "No enabled source matches the selected countries.")
            payload = payload.model_copy(update={"source_ids": [source.id for source in sources]})
        parameters = payload.model_dump(mode="json")
        versions = self._capture_versions(disease)
        parameters["disease_dictionary"] = DiseaseRead.model_validate(
            disease
        ).model_dump(mode="json")
        if payload.snapshot_id is not None:
            original = await self.snapshots.validate_reuse(
                payload.snapshot_id, payload, current_user=current_user
            )
            parameters["disease_dictionary"] = deepcopy(
                original.parameters["disease_dictionary"]
            )
            parameters["replay_of_run_id"] = str(original.id)
            versions = deepcopy(original.versions)
        row = await self.runs.create(
            Run(
                disease_id=payload.disease_id,
                snapshot_id=payload.snapshot_id,
                period_start=payload.period_start,
                period_end=payload.period_end,
                as_of=payload.as_of,
                parameters=parameters,
                versions=versions,
                owner_id=current_user.id,
                trace_id=trace_id or uuid4(),
            )
        )
        if payload.snapshot_id is not None:
            # Include dynamically discovered source runs in exact replay without changing the saved filter.
            source_runs = await self.runs.list_source_runs(original.id)
            sources = await self.sources.validate_sources([sr.source_id for sr in source_runs], reuse=True)
        for source in sources:
            await self.runs.create_source_run(
                SourceRun(
                    run_id=row.id,
                    source_id=source.id,
                    status="pending",
                    method=source.access_method,
                )
            )
        return RunAccepted(id=row.id)

    @operation
    async def _get_by_id_internal(self, run_id):
        row = require(await self.runs.get_by_id(run_id), RunNotFoundError)
        data = RunDetail.model_validate(row)
        return data.model_copy(update={"stage": row.statistics.get("stage")})

    @operation
    async def get_by_id(self, run_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_run_read(run_id, current_user)
        row = require(await self.runs.get_by_id(run_id), RunNotFoundError)
        data = RunDetail.model_validate(row)
        return data.model_copy(update={"stage": row.statistics.get("stage"),
            "statistics": {k:v for k,v in row.statistics.items() if k != "agent_checkpoint_v1"}})

    @operation
    async def control(self, run_id, action, *, current_user):
        row = await AccessService(self.session).require_run_write(run_id, current_user)
        await self.session.refresh(row, with_for_update=True)
        stats = dict(row.statistics)
        active = row.status in {"pending", "running"}
        now = datetime.now(UTC)
        if action in {"archive", "restore"}:
            if active:
                raise ConflictError("Stop the run before archiving.")
            stats["archived"] = action == "archive"
        elif not active:
            raise InvalidRunStateError()
        elif action == "pause":
            if stats.get("control") == "stop_requested":
                raise InvalidRunStateError()
            stats["control"] = "paused" if row.status == "pending" else "pause_requested"
            if row.status == "pending":
                stats["stage"] = "paused"
        elif action == "resume":
            if stats.get("control") not in {"paused", "pause_requested"}:
                raise InvalidRunStateError()
            stats["control"] = "active"
            if row.status == "pending":
                stats["stage"] = "queued_stage"
                row.last_enqueued_at = None
        elif action == "stop":
            stats["control"] = "stop_requested"
            if row.status == "pending" and not stats.get("agent_checkpoint_v1"):
                row.status = "failed"
                row.finished_at = now
                row.next_retry_at = None
                stats["stage"] = "cancelled"
                row.errors = [{"code": "USER_CANCELLED", "message": "Cancelled before collection."}]
                await self.session.execute(update(SourceRun).where(
                    SourceRun.run_id == run_id, SourceRun.status.in_(["pending", "running"])
                ).values(status="failed", finished_at=now, error="USER_CANCELLED"))
            elif row.status == "pending":
                row.next_retry_at = now
                row.last_enqueued_at = None
                stats["stage"] = "queued_stage"
        row.statistics = stats
        await self.session.flush()
        return RunDetail.model_validate(row).model_copy(update={
            "stage": stats.get("stage"),
            "statistics": {k:v for k,v in stats.items() if k != "agent_checkpoint_v1"},
        })

    @operation
    async def repeat(self, run_id, replay, *, current_user, trace_id):
        row = await AccessService(self.session).require_run_write(run_id, current_user)
        if row.status in {"pending", "running"}:
            raise InvalidRunStateError()
        if replay and (row.snapshot_id is None or row.status not in {"completed", "partial"}):
            raise InvalidRunStateError()
        params = {k:v for k,v in row.parameters.items() if k in RunCreate.model_fields}
        params["snapshot_id"] = row.snapshot_id if replay else None
        if not replay:
            params["as_of"] = datetime.now(UTC).date()
        return await self.create(RunCreate.model_validate(params), current_user=current_user, trace_id=trace_id)

    @operation
    async def delete_terminal(self, run_id, *, current_user):
        row = await AccessService(self.session).require_run_write(run_id, current_user)
        await self.session.refresh(row, with_for_update=True)
        if row.status in {"pending", "running"}:
            raise InvalidRunStateError()
        if await self.session.scalar(select(Dossier.id).where(Dossier.run_id == run_id).limit(1)):
            raise ConflictError("Run has dependent dossiers; use archive.", code="RUN_HAS_DOSSIERS")
        if row.snapshot_id and await self.session.scalar(select(Run.id).where(
            Run.snapshot_id == row.snapshot_id, Run.id != run_id).limit(1)):
            raise ConflictError("Snapshot is used by another run; use archive.", code="RUN_HAS_REPLAYS")
        await self.session.execute(delete(SourceRun).where(SourceRun.run_id == run_id))
        await self.session.delete(row)
        await self.session.flush()

    @operation
    async def list(
        self,
        disease_id=None,
        status=None,
        snapshot_id=None,
        archived=False,
        limit=20,
        offset=0,
        *,
        current_user: CurrentUser,
    ):
        rows, total = await self.runs.list(
            disease_id=disease_id,
            status=status,
            snapshot_id=snapshot_id,
            archived=archived,
            limit=limit,
            offset=offset,
            user_id=current_user.id,
        )
        return page(RunSummary, rows, total, limit, offset)

    @operation
    async def get_sources(self, run_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_run_read(run_id, current_user)
        require(await self.runs.get_by_id(run_id), RunNotFoundError)
        return [
            SourceRunRead.model_validate(r)
            for r in await self.runs.list_source_runs(run_id)
        ]

    @operation
    async def get_result(self, run_id, *, current_user: CurrentUser):
        await AccessService(self.session).require_run_read(run_id, current_user)
        return (await frozen_run(self.session, run_id))[1]

    @operation
    async def start(self, run_id):
        row = require(await self.runs.get_by_id(run_id), RunNotFoundError)
        if row.attempt_count != 0 or row.attempt_id is not None:
            raise InvalidRunStateError()
        return RunDetail.model_validate(
            require(
                await self.runs.update_status(run_id, "pending", "running"),
                InvalidRunStateError,
            )
        )

    @operation
    async def update_progress(
        self, run_id, statistics, source_run_id=None, source_values=None
    ):
        row = require(await self.runs.get_by_id(run_id), RunNotFoundError)
        await self.session.refresh(row, with_for_update=True)
        if row.status != "running" or row.attempt_id != self.attempt_id:
            raise InvalidRunStateError()
        updated = require(
            await self.runs.update_statistics(
                run_id, {"statistics": {**row.statistics, **statistics}}
            ),
            InvalidRunStateError,
        )
        if source_run_id is not None:
            require_valid(
                any(
                    x.id == source_run_id
                    for x in await self.runs.list_source_runs(run_id)
                ),
                "Source run does not belong to run.",
            )
            require(
                await self.runs.update_source_run(source_run_id, source_values or {}),
                InvalidRunStateError,
            )
        return RunDetail.model_validate(updated)

    @operation
    async def complete(self, run_id, output: RunOutput):
        row = require(await self.runs.get_by_id(run_id), RunNotFoundError)
        await self.session.refresh(row, with_for_update=True)
        if row.status != "running" or row.attempt_id != self.attempt_id:
            raise InvalidRunStateError()
        snapshot = await self.snapshots._get_by_id_internal(output.snapshot_id)
        if snapshot.as_of != row.as_of or row.snapshot_id not in {
            None,
            output.snapshot_id,
        }:
            raise SnapshotMismatchError()
        require_valid(
            output.status in {"completed", "partial"}, "Invalid successful status."
        )
        require_valid(
            isinstance(output.result, dict)
            and all(
                isinstance(output.result.get(k), list)
                for k in (
                    "candidates",
                    "events",
                    "studies",
                    "cohorts",
                    "study_results",
                    "patents",
                    "alternatives",
                    "record_ids",
                )
            ),
            "Incomplete frozen result contract.",
        )
        await self.snapshots.freeze(output.snapshot_id)
        if row.snapshot_id is None:
            existing_owner = await self.session.scalar(
                select(Run.owner_id)
                .where(
                    Run.snapshot_id == output.snapshot_id, Run.owner_id != row.owner_id
                )
                .limit(1)
            )
            require_valid(
                existing_owner is None, "Snapshot belongs to another report owner."
            )
        repo = SnapshotRepository(self.session)
        for rid in evidence_ids(output.result):
            require_valid(
                await repo.contains_record(output.snapshot_id, rid),
                "Result contains evidence outside snapshot.",
            )
        from .frozen import validate_result

        validate_result(output.result, as_of=row.as_of)
        source_runs = await self.runs.list_source_runs(run_id)
        require_valid(
            all(x.status not in {"pending", "running"} for x in source_runs),
            "Source processing is unfinished.",
        )
        require_valid(
            output.status != "completed"
            or all(x.status == "completed" for x in source_runs),
            "Incomplete source coverage requires partial status.",
        )
        updated = require(
            await self.runs.save_result(
                run_id,
                output.snapshot_id,
                output.result,
                output.statistics,
                output.errors,
                output.status,
            ),
            InvalidRunStateError,
        )
        return RunDetail.model_validate(updated)

    @operation
    async def fail(self, run_id, errors):
        row = require(await self.runs.get_by_id(run_id), RunNotFoundError)
        await self.session.refresh(row, with_for_update=True)
        if (
            row.status not in {"pending", "running"}
            or row.attempt_id != self.attempt_id
        ):
            raise InvalidRunStateError()
        return RunDetail.model_validate(
            require(
                await self.runs.update_status(
                    run_id, row.status, "failed", errors=errors
                ),
                InvalidRunStateError,
            )
        )
