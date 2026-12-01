import asyncio
import logging
import os
import socket
from contextlib import suppress
from uuid import uuid4

from prometheus_client import start_http_server
from taskiq import TaskiqEvents, TaskiqState

from radar.core.config import settings
from radar.core.logging import event
from radar.core.redis import create_redis
from radar.db.session import engine
from radar.queue.broker import broker
from radar.queue.pipeline import load_factory


async def pulse(client, key):
    while True:
        try:
            await client.set(key, "1", ex=settings.heartbeat_expire_seconds)
        except Exception:
            event("worker_pulse_failed", level=logging.WARNING)
        await asyncio.sleep(settings.heartbeat_interval_seconds)


@broker.on_event(TaskiqEvents.WORKER_STARTUP)
async def startup(state: TaskiqState):
    if load_factory() is None:
        raise RuntimeError("Configure PIPELINE_FACTORY before starting a worker")
    state.radar_redis = create_redis()
    state.radar_worker_key = (
        f"{settings.queue_name}:worker:{socket.gethostname()}:{os.getpid()}:{uuid4()}"
    )
    state.radar_pulse = asyncio.create_task(
        pulse(state.radar_redis, state.radar_worker_key)
    )
    if settings.worker_metrics_port:
        state.radar_metrics = start_http_server(
            settings.worker_metrics_port, addr=settings.metrics_host
        )
    event("worker_started", worker_id=state.radar_worker_key)


@broker.on_event(TaskiqEvents.WORKER_SHUTDOWN)
async def shutdown(state: TaskiqState):
    task = getattr(state, "radar_pulse", None)
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
    client = getattr(state, "radar_redis", None)
    if client:
        try:
            await client.delete(state.radar_worker_key)
        except Exception:
            pass  # TTL expires even after network loss.
        finally:
            await client.aclose()
    metrics = getattr(state, "radar_metrics", None)
    if metrics:
        metrics[0].shutdown()
        metrics[0].server_close()
    await engine.dispose()
