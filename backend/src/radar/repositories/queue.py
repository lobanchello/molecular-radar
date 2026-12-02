"""Durable queue state. Each method runs inside a caller-owned short transaction."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select, update

from radar.core.config import settings
from radar.db.models import Run, SourceRun
from radar.queue.retry import retry_delay
from radar.schemas.runs import RunDetail


@dataclass(frozen=True)
class Claim:
    context: RunDetail
    attempt_id: UUID
    attempt_count: int
    trace_id: UUID


class QueueRepository:
    def __init__(self, session):
        self.session = session

    @staticmethod
    def due(now):
        return and_(
            Run.status == "pending",
            func.coalesce(Run.statistics["control"].astext, "") != "paused",
            or_(Run.next_retry_at.is_(None), Run.next_retry_at <= now),
            or_(
                Run.last_enqueued_at.is_(None),
                Run.last_enqueued_at
                <= now - timedelta(seconds=settings.pending_requeue_seconds),
            ),
        )

    async def reserve_enqueue(self, run_id):
        now = datetime.now(UTC)
        return (
            await self.session.scalar(
                update(Run)
                .where(Run.id == run_id, self.due(now))
                .values(last_enqueued_at=now)
                .returning(Run.id)
            )
        ) is not None

    async def due_runs(self, limit=100):
        now = datetime.now(UTC)
        return list(
            (
                await self.session.execute(
                    select(Run.id, Run.trace_id)
                    .where(self.due(now))
                    .order_by(Run.created_at, Run.id)
                    .limit(limit)
                )
            ).all()
        )

    async def claim(self, run_id):
        now = datetime.now(UTC)
        token = uuid4()
        row = (
            await self.session.scalars(
                update(Run)
                .where(
                    Run.id == run_id,
                    Run.status == "pending",
                    func.coalesce(Run.statistics["control"].astext, "") != "paused",
                    Run.attempt_count < settings.job_max_tries,
                    Run.created_at
                    > now - timedelta(seconds=settings.job_retry_window_seconds),
                    or_(Run.next_retry_at.is_(None), Run.next_retry_at <= now),
                )
                .values(
                    status="running",
                    started_at=func.coalesce(Run.started_at, now),
                    finished_at=None,
                    heartbeat_at=now,
                    attempt_id=token,
                    attempt_count=Run.attempt_count + 1,
                    next_retry_at=None,
                    statistics=Run.statistics.op("||")({"stage": "running"}),
                    errors=[],
                )
                .returning(Run)
            )
        ).one_or_none()
        if row is None:
            return None
        # Agent stages reuse only an explicitly committed collection checkpoint.
        if not row.statistics.get("agent_checkpoint_v1"):
            await self.session.execute(
            update(SourceRun)
            .where(SourceRun.run_id == run_id)
            .values(
                status="pending",
                started_at=None,
                finished_at=None,
                records_count=0,
                error=None,
                details={},
            )
        )
        return Claim(
            RunDetail.model_validate(row), token, row.attempt_count, row.trace_id
        )

    async def defer_stage(self, run_id, attempt_id, delay):
        row = (await self.session.scalars(select(Run).where(
            Run.id == run_id, Run.status == "running", Run.attempt_id == attempt_id,
        ).with_for_update())).one_or_none()
        if row is None:
            return "stale"
        if not row.statistics.get("agent_checkpoint_v1"):
            return await self._failure(row, "MISSING_CHECKPOINT", False)
        now = datetime.now(UTC)
        row.status = "pending"
        row.attempt_id = None
        row.heartbeat_at = None
        row.last_enqueued_at = None
        row.next_retry_at = now + timedelta(seconds=delay)
        # Planned successful stages are not failure retries.
        row.attempt_count = max(0, row.attempt_count - 1)
        paused = row.statistics.get("control") in {"pause_requested", "paused"}
        stopped = row.statistics.get("control") == "stop_requested"
        row.statistics = {**row.statistics,
            "stage": "paused" if paused else "retry_wait" if delay and not stopped else "queued_stage",
            "control": "paused" if paused else row.statistics.get("control", "active"),
        }
        if stopped:
            row.next_retry_at = now
        await self.session.flush()
        return "paused" if paused else "deferred"

    async def heartbeat(self, run_id, attempt_id):
        return (
            await self.session.scalar(
                update(Run)
                .where(
                    Run.id == run_id,
                    Run.status == "running",
                    Run.attempt_id == attempt_id,
                )
                .values(heartbeat_at=datetime.now(UTC))
                .returning(Run.id)
            )
        ) is not None

    async def transition_failure(
        self, run_id, attempt_id, *, code, temporary, retry_after=None
    ):
        row = (
            await self.session.scalars(
                select(Run)
                .where(
                    Run.id == run_id,
                    Run.status == "running",
                    Run.attempt_id == attempt_id,
                )
                .with_for_update()
            )
        ).one_or_none()
        if row is None:
            return "stale"
        return await self._failure(row, code, temporary, retry_after)

    async def _failure(self, row, code, temporary, retry_after=None):
        now = datetime.now(UTC)
        # Bound total elapsed retry lifetime; don't shorten Retry-After to force retry.
        delay = (
            retry_delay(
                max(1, row.attempt_count),
                settings.retry_base_seconds,
                settings.retry_cap_seconds,
                retry_after,
            )
            if temporary
            else 0
        )
        remaining = max(
            0.0,
            (
                row.created_at
                + timedelta(seconds=settings.job_retry_window_seconds)
                - now
            ).total_seconds(),
        )
        retry = (
            temporary
            and row.attempt_count < settings.job_max_tries
            and delay < remaining
        )
        row.status = "pending" if retry else "failed"
        row.attempt_id = None
        row.heartbeat_at = None
        row.next_retry_at = now + timedelta(seconds=delay) if retry else None
        row.last_enqueued_at = None
        row.finished_at = None if retry else now
        row.errors = [
            *row.errors,
            {"code": code, "message": "Attempt interrupted or failed."},
        ]
        row.statistics = {
            **row.statistics,
            "stage": "retry_wait" if retry else "failed",
        }
        if not retry:
            await self.session.execute(
                update(SourceRun)
                .where(
                    SourceRun.run_id == row.id,
                    SourceRun.status.in_(["pending", "running"]),
                )
                .values(status="failed", finished_at=now, error=code)
            )
        await self.session.flush()
        return "retry" if retry else "failed"

    async def recover_expired(self, limit=100):
        now = datetime.now(UTC)
        cutoff = now - timedelta(seconds=settings.heartbeat_expire_seconds)
        rows = list(
            (
                await self.session.scalars(
                    select(Run)
                    .where(
                        Run.status == "running",
                        func.coalesce(Run.heartbeat_at, Run.started_at, Run.created_at)
                        <= cutoff,
                    )
                    .order_by(Run.id)
                    .limit(limit)
                    .with_for_update(skip_locked=True)
                )
            ).all()
        )
        recovered = []
        for row in rows:
            # Legacy running rows had no attempt count. Treat them as interrupted once.
            row.attempt_count = max(1, row.attempt_count)
            result = await self._failure(row, "WORKER_INTERRUPTED", True)
            recovered.append((row.id, row.trace_id, result))
        return recovered

    async def expire_pending(self, limit=100):
        """A durable terminal outcome if the system never gets an available worker."""
        now = datetime.now(UTC)
        cutoff = now - timedelta(seconds=settings.job_retry_window_seconds)
        rows = list(
            (
                await self.session.scalars(
                    select(Run)
                    .where(
                        Run.status == "pending",
                        or_(
                            Run.created_at <= cutoff,
                            Run.attempt_count >= settings.job_max_tries,
                        ),
                    )
                    .order_by(Run.id)
                    .limit(limit)
                    .with_for_update(skip_locked=True)
                )
            ).all()
        )
        for row in rows:
            await self._failure(row, "QUEUE_DEADLINE_EXCEEDED", False)
        return len(rows)

    async def counts(self):
        now = datetime.now(UTC)
        pending, oldest = (
            await self.session.execute(
                select(func.count(), func.min(Run.created_at)).where(
                    Run.status == "pending"
                )
            )
        ).one()
        running = await self.session.scalar(
            select(func.count()).select_from(Run).where(Run.status == "running")
        )
        return pending, max(0, (now - oldest).total_seconds()) if oldest else 0, running
