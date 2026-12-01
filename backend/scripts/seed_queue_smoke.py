"""Seed clearly marked synthetic diseases and a source in a dedicated test DB."""

import asyncio
import sys

from sqlalchemy import select

from radar.db.models import Disease, Source
from radar.db.session import async_session_maker, engine
from scripts.queue_smoke_pipeline import require_test_database


async def main():
    require_test_database()
    async with async_session_maker() as session, session.begin():
        src = await session.scalar(
            select(Source).where(Source.name == "QUEUE_TEST_SOURCE")
        )
        if src is None:
            src = Source(
                name="QUEUE_TEST_SOURCE",
                base_url="https://example.invalid",
                country="US",
                kind="registry",
                access_method="api",
                enabled=True,
            )
            session.add(src)
        await session.flush()
        print("source_id:", src.id)
        for mode in ("OK", "RETRY", "RATE", "PERMANENT", "ALWAYS", "SLOW"):
            name = "QUEUE_TEST_" + mode
            row = await session.scalar(select(Disease).where(Disease.name_en == name))
            if row is None:
                row = Disease(name=name, name_en=name)
                session.add(row)
                await session.flush()
            print(name, row.id)
    await engine.dispose()


if __name__ == "__main__":
    with asyncio.Runner(
        loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None
    ) as runner:
        runner.run(main())
