"""Independent periodic process; works even while Redis is unavailable."""

import asyncio
import logging
import sys

from prometheus_client import start_http_server

from radar.core.config import settings
from radar.core.logging import event
from radar.core.redis import create_redis
from radar.db.session import async_session_maker, engine
from radar.queue.broker import broker
from radar.queue.publisher import enqueue
from radar.repositories.queue import QueueRepository
from radar.worker import metrics as m


async def scan(client):
    async with async_session_maker() as session, session.begin():
        repo = QueueRepository(session)
        recovered = await repo.recover_expired()
        expired = await repo.expire_pending()
        due = await repo.due_runs(limit=settings.reconcile_batch_size)
        pending, oldest, running = await repo.counts()
    for rid, trace, outcome in recovered:
        m.RECOVERED.labels(outcome).inc()
        event("job_recovered", run_id=rid, trace_id=trace, outcome=outcome)
    if expired:
        event("pending_expired", count=expired)
    m.PENDING.set(pending)
    m.OLDEST.set(oldest)
    m.RUNNING.set(running)
    try:
        # A Redis outage must not postpone DB lease recovery by one timeout per job.
        await client.ping()
        m.REDIS_OK.set(1)
        try:
            async with asyncio.timeout(settings.reconcile_interval_seconds):
                # Bounded concurrent publishing, independent short DB transactions.
                for i in range(0, len(due), 5):
                    await asyncio.gather(
                        *(enqueue(rid, trace) for rid, trace in due[i : i + 5])
                    )
        except TimeoutError:
            event("reconcile_publish_budget_exhausted", level=logging.WARNING)
        workers = [
            key
            async for key in client.scan_iter(match=f"{settings.queue_name}:worker:*")
        ]
        m.WORKERS.set(len(set(workers)))
        try:
            groups = await client.xinfo_groups(settings.queue_name)
            group = next((x for x in groups if x["name"] == settings.queue_group), None)
            m.LAG.set(group["lag"] if group and group.get("lag") is not None else -1)
            m.UNACKED.set(group["pending"] if group else -1)
        except Exception:
            m.LAG.set(-1)
            m.UNACKED.set(-1)
    except Exception:
        m.REDIS_OK.set(0)
        m.WORKERS.set(-1)
        m.LAG.set(-1)
        m.UNACKED.set(-1)
    m.RECONCILE_OK.set(1)


async def main():
    client = create_redis()
    server = (
        start_http_server(settings.reconciler_metrics_port, addr=settings.metrics_host)
        if settings.reconciler_metrics_port
        else None
    )
    try:
        # Publisher XADD is valid before group creation (worker starts at 0).
        while True:
            try:
                await scan(client)
            except Exception:
                m.RECONCILE_OK.set(0)
                event("reconcile_failed", level=logging.ERROR)
            await asyncio.sleep(settings.reconcile_interval_seconds)
    finally:
        await client.aclose()
        await broker.shutdown()
        await engine.dispose()
        if server:
            server[0].shutdown()
            server[0].server_close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        with asyncio.Runner(
            loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None
        ) as runner:
            runner.run(main())
    except KeyboardInterrupt:
        pass
