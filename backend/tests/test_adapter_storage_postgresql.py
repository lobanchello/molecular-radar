"""Opt-in PostgreSQL test; uses a rolled-back transaction in a separate *_test database."""

import asyncio
import os
import sys
from uuid import uuid4

import pytest
from sqlalchemy.engine import make_url


def test_source_import_idempotency():
    url = os.getenv("RADAR_CLINICAL_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Configure a separate *_test database migrated to 0004")
    parsed = make_url(url)
    assert parsed.get_backend_name() == "postgresql" and (
        parsed.database or ""
    ).endswith("_test")
    if parsed.drivername == "postgresql":
        parsed = parsed.set(drivername="postgresql+psycopg")

    async def work():
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from radar.adapters.clinicaltrials import parse_study
        from radar.db.models import Source
        from radar.repositories.source_records import SourceRecordRepository
        from radar.schemas.sources import ImportRecord, ImportRequest
        from radar.services.imports import ImportService

        engine = create_async_engine(parsed, hide_parameters=True)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with sessions() as session:
                tx = await session.begin()
                try:
                    src = Source(
                        name="fixture_" + uuid4().hex,
                        base_url="https://clinicaltrials.gov",
                        kind="registry",
                        access_method="api",
                        enabled=True,
                    )
                    session.add(src)
                    await session.flush()
                    payload = {
                        "protocolSection": {
                            "identificationModule": {
                                "nctId": "NCT00000001",
                                "briefTitle": "Synthetic A",
                            }
                        }
                    }

                    async def ingest(raw):
                        row = ImportRecord.model_validate(
                            parse_study(raw).import_fields()
                        )
                        return await ImportService(session)._import_records_internal(
                            ImportRequest(source_id=src.id, records=[row])
                        )

                    first = await ingest(payload)
                    second = await ingest(payload)
                    assert (
                        first.inserted == 1
                        and second.duplicates == 1
                        and first.record_ids == second.record_ids
                    )
                    payload["protocolSection"]["identificationModule"]["briefTitle"] = (
                        "Synthetic B"
                    )
                    third = await ingest(payload)
                    assert third.inserted == 1 and third.record_ids != first.record_ids
                    rows = await SourceRecordRepository(session).list_versions(
                        src.id, "NCT00000001"
                    )
                    assert len(rows) == 2
                finally:
                    await tx.rollback()
        finally:
            await engine.dispose()

    asyncio.run(
        work(),
        loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None,
    )
