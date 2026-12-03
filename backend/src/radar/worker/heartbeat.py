import asyncio
from contextlib import suppress

from sqlalchemy import select
from radar.db.models import Run

from radar.core.config import settings
from radar.db.session import async_session_maker
from radar.repositories.queue import QueueRepository


async def heartbeat_loop(run_id, attempt_id, owner: asyncio.Task):
    while True:
        await asyncio.sleep(settings.heartbeat_interval_seconds)
        try:
            async with asyncio.timeout(settings.heartbeat_interval_seconds):
                async with async_session_maker() as session, session.begin():
                    alive = await QueueRepository(session).heartbeat(run_id, attempt_id)
                    if not alive:
                        status = await session.scalar(select(Run.status).where(Run.id == run_id))
                        # The executor atomically commits a terminal release and clears its lease.
                        # A read-only post-commit verification must not be cancelled as lease loss.
                        if status in {"completed", "partial"}:
                            return
            if not alive:
                owner.cancel("lease lost")
                return
        except Exception:
            # Fail closed: no further work if lease cannot be renewed.
            owner.cancel("lease renewal failed")
            return


async def stop_heartbeat(task):
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
