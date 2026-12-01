from uuid import UUID

from taskiq import Context, TaskiqDepends

from radar.core.config import settings
from radar.core.logging import event
from radar.queue.broker import broker

# Import lifecycle hooks in every worker; client hooks are not registered.
from radar.worker import lifecycle as _lifecycle  # noqa: F401
from radar.worker.execution import execute_job


@broker.task(
    task_name="radar.execute_run", ack_type="manual", timeout=settings.job_timeout + 30
)
async def execute_run(
    run_id: str, trace_id: str, context: Context = TaskiqDepends()
) -> None:
    try:
        rid = UUID(run_id)
        UUID(trace_id)
    except (ValueError, TypeError, AttributeError):
        # Invalid messages are poison messages, not valid runs.
        await context.ack()
        return
    try:
        await execute_job(rid, job_id=str(context.message.task_id))
    except Exception:
        event("durable_transition_failed", run_id=rid)
        raise RuntimeError("Could not durably process task") from None
    # Only after committed terminal/retry state or a confirmed no-op duplicate.
    await context.ack()
