"""Opt-in concurrent, committed integration tests; dedicated migrated *_test DB only."""

import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from radar.core.config import settings
from radar.core.exceptions.runs import InvalidRunStateError
from radar.db.models import Disease, Run, Source, SourceRun, User
from radar.repositories.queue import QueueRepository
from radar.services.runs import RunService


def test_durable_queue_transitions(monkeypatch):
    url = os.getenv("RADAR_CLINICAL_TEST_DATABASE_URL")
    if not url:
        pytest.skip(
            "Set RADAR_CLINICAL_TEST_DATABASE_URL to a migrated *_test database"
        )
    db = make_url(url).set(drivername="postgresql+psycopg")
    if not (db.database or "").endswith("_test"):
        pytest.fail("Queue tests require a database name ending in _test")
    monkeypatch.setattr(settings, "job_max_tries", 3)
    asyncio.run(
        scenario(db),
        loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None,
    )


async def scenario(url):
    engine = create_async_engine(url, hide_parameters=True)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    ids = []
    owner_id = disease_id = source_id = None
    try:
        async with sessions() as session, session.begin():
            tag = uuid4().hex
            owner = User(
                username="queue_" + tag, role="researcher", password_hash="fixture"
            )
            disease = Disease(name="Queue test", name_en="QUEUE_TEST_" + tag)
            source = Source(
                name="queue_" + tag,
                base_url="https://example.invalid",
                kind="registry",
                access_method="api",
                enabled=True,
            )
            session.add_all([owner, disease, source])
            await session.flush()
            owner_id, disease_id, source_id = owner.id, disease.id, source.id
            day = datetime.now(UTC).date()
            for _ in range(3):
                row = Run(
                    owner_id=owner.id,
                    disease_id=disease.id,
                    period_start=day,
                    period_end=day,
                    as_of=day,
                )
                session.add(row)
                await session.flush()
                ids.append(row.id)
                session.add(
                    SourceRun(
                        run_id=row.id,
                        source_id=source.id,
                        status="pending",
                        method="api",
                    )
                )

        async def call(method, *args, **kwargs):
            async with sessions() as session, session.begin():
                return await getattr(QueueRepository(session), method)(*args, **kwargs)

        async def read(rid):
            async with sessions() as session:
                return await session.get(Run, rid)

        # Two publishers and two workers cannot both acquire a reservation/lease.
        assert sorted(
            await asyncio.gather(
                call("reserve_enqueue", ids[0]), call("reserve_enqueue", ids[0])
            )
        ) == [False, True]
        results = await asyncio.gather(call("claim", ids[0]), call("claim", ids[0]))
        assert sum(x is not None for x in results) == 1
        first = next(x for x in results if x is not None)
        assert first.attempt_count == 1
        assert await call("heartbeat", ids[0], first.attempt_id)
        assert not await call("heartbeat", ids[0], uuid4())
        # Rate limit is respected by the DB gate, not just by the producer.
        assert (
            await call(
                "transition_failure",
                ids[0],
                first.attempt_id,
                code="RATE_LIMIT",
                temporary=True,
                retry_after=60,
            )
            == "retry"
        )
        assert (await read(ids[0])).next_retry_at >= datetime.now(UTC) + timedelta(
            seconds=55
        )
        assert await call("claim", ids[0]) is None
        async with sessions() as session, session.begin():
            await session.execute(
                update(Run)
                .where(Run.id == ids[0])
                .values(next_retry_at=datetime.now(UTC) - timedelta(seconds=1))
            )
        second = await call("claim", ids[0])
        assert second.attempt_count == 2 and second.attempt_id != first.attempt_id
        async with sessions() as session:
            with pytest.raises(InvalidRunStateError):
                await RunService(session, attempt_id=first.attempt_id).update_progress(
                    ids[0], {"stage": "stale"}
                )
        assert (
            await call(
                "transition_failure",
                ids[0],
                first.attempt_id,
                code="STALE",
                temporary=False,
            )
            == "stale"
        )
        assert (await read(ids[0])).status == "running"
        # Simulate killed worker, old heartbeat; recovery must not kill healthy jobs.
        active = await call("claim", ids[1])
        async with sessions() as session, session.begin():
            await session.execute(
                update(Run)
                .where(Run.id == ids[0])
                .values(
                    heartbeat_at=datetime.now(UTC)
                    - timedelta(seconds=settings.heartbeat_expire_seconds + 5)
                )
            )
        recovered = await call("recover_expired")
        assert any(
            rid == ids[0] and outcome == "retry" for rid, _, outcome in recovered
        )
        assert (await read(ids[1])).status == "running"
        assert await call("heartbeat", ids[1], active.attempt_id)
        async with sessions() as session, session.begin():
            await session.execute(
                update(Run)
                .where(Run.id == ids[0])
                .values(next_retry_at=datetime.now(UTC) - timedelta(seconds=1))
            )
        third = await call("claim", ids[0])
        assert third.attempt_count == 3
        assert (
            await call(
                "transition_failure",
                ids[0],
                third.attempt_id,
                code="TEMP",
                temporary=True,
            )
            == "failed"
        )
        assert await call("claim", ids[0]) is None
        assert (await read(ids[0])).attempt_id is None
        assert (
            await call(
                "transition_failure",
                ids[1],
                active.attempt_id,
                code="PERMANENT",
                temporary=False,
            )
            == "failed"
        )
        # A pending record exists even though no broker message was published.
        assert any(rid == ids[2] for rid, _ in await call("due_runs", 1000))
        assert await call("reserve_enqueue", ids[2])
        assert not await call("reserve_enqueue", ids[2])
        async with sessions() as session, session.begin():
            await session.execute(
                update(Run)
                .where(Run.id == ids[2])
                .values(
                    last_enqueued_at=datetime.now(UTC)
                    - timedelta(seconds=settings.pending_requeue_seconds + 5)
                )
            )
        assert await call("reserve_enqueue", ids[2])
    finally:
        async with sessions() as session, session.begin():
            if ids:
                await session.execute(
                    delete(SourceRun).where(SourceRun.run_id.in_(ids))
                )
                await session.execute(delete(Run).where(Run.id.in_(ids)))
            if source_id:
                await session.execute(delete(Source).where(Source.id == source_id))
            if disease_id:
                await session.execute(delete(Disease).where(Disease.id == disease_id))
            if owner_id:
                await session.execute(delete(User).where(User.id == owner_id))
        await engine.dispose()
