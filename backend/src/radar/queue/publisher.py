import asyncio
import logging
from uuid import UUID

from radar.core.config import settings
from radar.core.logging import event
from radar.db.session import async_session_maker
from radar.repositories.queue import QueueRepository
from radar.worker.metrics import ENQUEUE


async def enqueue(run_id: UUID, trace_id: UUID) -> bool:
    """Reserve publication in a committed transaction; the broker is not the truth.

    False means not due/already reserved, or publish failed. The reconciler will
    retry after the reservation expires. A crash after XADD can cause duplicates.
    """
    try:
        async with asyncio.timeout(settings.redis_command_timeout + 3):
            async with async_session_maker() as session, session.begin():
                reserved = await QueueRepository(session).reserve_enqueue(run_id)
            if not reserved:
                return False
            from radar.worker.tasks import execute_run

            task = await execute_run.kiq(str(run_id), str(trace_id))
        ENQUEUE.labels("published").inc()
        event(
            "job_enqueued",
            run_id=run_id,
            trace_id=trace_id,
            job_id=task.task_id,
            task_name="execute_run",
        )
        return True
    except Exception:
        ENQUEUE.labels("error").inc()
        event("enqueue_failed", level=logging.WARNING, run_id=run_id, trace_id=trace_id)
        return False
