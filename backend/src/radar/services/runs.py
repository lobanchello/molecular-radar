from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select

from radar.core.exceptions.base import ServiceUnavailableError
from radar.core.exceptions.diseases import DiseaseNotFoundError
from radar.core.exceptions.runs import InvalidRunStateError, RunNotFoundError
from radar.core.exceptions.snapshots import SnapshotMismatchError
from radar.core.security.principal import CurrentUser
from radar.db.models import Run, SourceRun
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
        self, session, *, versions=None, executor: PipelineExecutor | None = None
    ):
        self.session = session
        self.runs = RunRepository(session)
        self.diseases = DiseaseRepository(session)
        self.snapshots = SnapshotService(session)
        self.sources = SourceService(session)
        self.versions = dict(versions or {"result_schema": "1", "service_rules": "1"})
        self.executor = executor

    def _capture_versions(self, disease):
        return {**self.versions, "disease_dictionary": disease.version}

    async def _validate_parameters(self, payload):
        # Revalidate even DTOs created using model_construct or model_copy.
        return RunCreate.model_validate(payload.model_dump())

    @operation
    async def create(self, payload: RunCreate, *, current_user: CurrentUser):
        require_researcher(current_user)
        payload = await self._validate_parameters(payload)
        disease = require(
            await self.diseases.get_by_id(payload.disease_id), DiseaseNotFoundError
        )
        sources = await self.sources.validate_sources(
            payload.source_ids, reuse=payload.snapshot_id is not None
        )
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
            )
        )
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
        return data.model_copy(update={"stage": row.statistics.get("stage")})

    @operation
    async def list(
        self,
        disease_id=None,
        status=None,
        snapshot_id=None,
        limit=20,
        offset=0,
        *,
        current_user: CurrentUser,
    ):
        rows, total = await self.runs.list(
            disease_id=disease_id,
            status=status,
            snapshot_id=snapshot_id,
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
        require(await self.runs.get_by_id(run_id), RunNotFoundError)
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
        if row.status != "running":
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
        if row.status != "running":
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
        if row.status not in {"pending", "running"}:
            raise InvalidRunStateError()
        return RunDetail.model_validate(
            require(
                await self.runs.update_status(
                    run_id, row.status, "failed", errors=errors
                ),
                InvalidRunStateError,
            )
        )

    @operation
    async def recover_interrupted(self):
        recovered = []
        for row in await self.runs.list_unfinished():
            changed = await self.runs.update_status(
                row.id,
                row.status,
                "failed",
                errors=[{"code": "interrupted", "message": "Process interrupted."}],
            )
            if changed is not None:
                recovered.append(row.id)
        return recovered

    async def execute(self, run_id):
        # Caller must provide a dedicated, transaction-free session; no DB transaction during external work.
        if self.executor is None:
            raise ServiceUnavailableError("Radar pipeline is not configured.")
        if self.session.in_transaction():
            raise InvalidRunStateError("Executor needs its own session.")
        context = await self.start(run_id)
        try:
            output = await self.executor.execute(context)
            return await self.complete(run_id, output)
        except Exception:
            # Preserve the original exception if a concurrent worker already finished.
            try:
                await self.fail(
                    run_id,
                    [
                        {
                            "code": "pipeline_failed",
                            "message": "Radar processing failed.",
                        }
                    ],
                )
            except InvalidRunStateError:
                pass
            raise
