"""Opt-in real Redis Streams delivery and manual acknowledgement."""

import asyncio
import os
from uuid import uuid4

import pytest


def test_real_stream_delivery():
    url = os.getenv("RADAR_QUEUE_TEST_REDIS_URL")
    if not url:
        pytest.skip(
            "Set RADAR_QUEUE_TEST_REDIS_URL to a dedicated Redis instance/database"
        )
    asyncio.run(scenario(url))


async def scenario(url):
    from redis.asyncio import Redis
    from taskiq_redis import RedisStreamBroker

    name = "radar:test:" + uuid4().hex
    group = "test-group"
    broker = RedisStreamBroker(
        url,
        queue_name=name,
        consumer_group_name=group,
        consumer_id="0",
        xread_count=1,
        xread_block=1000,
        unacknowledged_lock_timeout=5,
    )
    client = Redis.from_url(url, decode_responses=True)
    stream = None
    try:

        @broker.task(task_name="radar.test")
        async def echo(value: str):
            return value

        # Publication before the first consumer group exists must not be skipped.
        task = await echo.kiq("sample")
        await broker.startup()
        stream = broker.listen()
        message = await asyncio.wait_for(anext(stream), 5)
        assert task.task_id.encode() in message.data
        pending = await client.xpending(name, group)
        assert pending["pending"] == 1
        await message.ack()
        assert (await client.xpending(name, group))["pending"] == 0
    finally:
        if stream is not None:
            await stream.aclose()
        await broker.shutdown()
        await client.delete(name, f"autoclaim:{group}:{name}")
        await client.aclose()
