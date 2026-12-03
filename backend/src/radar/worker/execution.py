import asyncio
import logging
import os
import socket
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from radar.core.config import settings
from radar.core.exceptions.tasks import (
    LeaseLost,
    PermanentError,
    RateLimitError,
    StageDeferred,
    TemporaryError,
)
from radar.core.logging import event
from radar.db.models import Run
from radar.db.session import async_session_maker
from radar.queue.pipeline import make_executor
from radar.repositories.queue import QueueRepository
from radar.schemas.runs import RunDetail
from radar.services.runs import RunService
from radar.worker.heartbeat import heartbeat_loop, stop_heartbeat
from radar.worker.metrics import DURATION, JOBS


@dataclass(frozen=True)
class AttemptContext:
    run: RunDetail
    attempt_id: UUID
    attempt_count: int
    trace_id: UUID

    @asynccontextmanager
    async def transaction(self):
        """Fence all intermediate writes. Never perform external I/O inside this block."""
        async with async_session_maker() as session, session.begin():
            active = await session.scalar(
                select(Run.id)
                .where(
                    Run.id == self.run.id,
                    Run.status == "running",
                    Run.attempt_id == self.attempt_id,
                )
                .with_for_update()
            )
            if active is None:
                raise LeaseLost()
            yield session

    async def update_progress(self, statistics, source_run_id=None, source_values=None):
        async with async_session_maker() as session:
            return await RunService(
                session, attempt_id=self.attempt_id
            ).update_progress(self.run.id, statistics, source_run_id, source_values)


def classify(exc):
    if isinstance(exc, RateLimitError):
        return "RATE_LIMIT", True, exc.retry_after
    if isinstance(exc, (TemporaryError, TimeoutError)):
        return "TEMPORARY_FAILURE", True, None
    if isinstance(exc, DBAPIError):
        code = getattr(exc.orig, "sqlstate", None) or ""
        if (
            code in {"40001", "40P01", "55P03"}
            or code.startswith("08")
            or exc.connection_invalidated
        ):
            return "DATABASE_TRANSIENT", True, None
    if isinstance(exc, LeaseLost):
        return "LEASE_LOST", False, None
    if isinstance(exc, PermanentError):
        return "PERMANENT_FAILURE", False, None
    return "PIPELINE_FAILED", False, None


async def execute_job(run_id: UUID, *, job_id: str, executor_factory=make_executor):
    # Claim and finish use independent committed transactions. No transaction
    # stays open during network calls. Broker payload is not authorization.
    async with async_session_maker() as session, session.begin():
        claim = await QueueRepository(session).claim(run_id)
    if claim is None:
        JOBS.labels("duplicate").inc()
        return "duplicate"
    attempt = AttemptContext(
        claim.context, claim.attempt_id, claim.attempt_count, claim.trace_id
    )
    fields = dict(
        run_id=run_id,
        job_id=job_id,
        task_name="execute_run",
        trace_id=claim.trace_id,
        attempt=claim.attempt_count,
        attempt_id=claim.attempt_id,
        worker_id=f"{socket.gethostname()}:{os.getpid()}",
    )
    JOBS.labels("started").inc()
    event("job_started", **fields)
    started = time.monotonic()
    owner = asyncio.current_task()
    assert owner is not None
    hb = asyncio.create_task(heartbeat_loop(run_id, claim.attempt_id, owner))
    try:
        remaining = max(
            0,
            settings.job_retry_window_seconds
            - (datetime.now(UTC) - claim.context.created_at).total_seconds(),
        )
        async with asyncio.timeout(min(settings.job_timeout, remaining)):
            executor = executor_factory(attempt)
            output = await executor.execute(attempt.run)
            await stop_heartbeat(hb)
            if getattr(executor, "completes_run", False):
                # Production executor commits identities, snapshot and release in one fenced transaction.
                async with async_session_maker() as session:
                    committed = await session.scalar(
                        select(Run.status).where(
                            Run.id == run_id, Run.snapshot_id == output.snapshot_id
                        )
                    )
                    if committed != output.status:
                        raise PermanentError("Executor did not commit its release")
            else:
                async with async_session_maker() as session:
                    await RunService(session, attempt_id=claim.attempt_id).complete(
                        run_id, output
                    )
        outcome = output.status
    except StageDeferred as exc:
        await stop_heartbeat(hb)
        event("job_deferred", delay_seconds=round(exc.delay, 3), **fields)
        async with async_session_maker() as session, session.begin():
            outcome = await QueueRepository(session).defer_stage(run_id, claim.attempt_id, exc.delay)
    except asyncio.CancelledError:
        # No ACK. Reconciler recovers expired running state. A committed result
        # is already terminal if cancellation arrived immediately after commit.
        event("job_cancelled", level=logging.WARNING, **fields)
        raise
    except Exception as exc:
        await stop_heartbeat(hb)
        code, temporary, retry_after = classify(exc)
        # On DB failure here, let it propagate: no ACK and lease recovery.
        async with async_session_maker() as session, session.begin():
            outcome = await QueueRepository(session).transition_failure(
                run_id,
                claim.attempt_id,
                code=code,
                temporary=temporary,
                retry_after=retry_after,
            )
        event("job_error", level=logging.WARNING, code=code, outcome=outcome, **fields)
    finally:
        await stop_heartbeat(hb)
        DURATION.observe(time.monotonic() - started)
    JOBS.labels(outcome).inc()
    event("job_finished", outcome=outcome, **fields)
    return outcome
