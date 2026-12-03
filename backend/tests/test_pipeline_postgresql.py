"""Opt-in rollback-only integration test against a migrated dedicated *_test DB."""
import asyncio
import os
import sys
from copy import deepcopy
from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def test_release_idempotence_and_snapshot():
    url = os.getenv('RADAR_CLINICAL_TEST_DATABASE_URL')
    if not url:
        pytest.skip('Set RADAR_CLINICAL_TEST_DATABASE_URL to migrated *_test DB')
    db = make_url(url).set(drivername='postgresql+psycopg')
    if not (db.database or '').endswith('_test'):
        pytest.fail('Requires dedicated *_test database')
    asyncio.run(scenario(db), loop_factory=asyncio.SelectorEventLoop if sys.platform == 'win32' else None)


async def scenario(db):
    from test_pipeline_logic import DICT, fixture_record

    from radar.db.models import Disease, Source
    from radar.pipeline.logic import clinical_observations
    from radar.pipeline.persistence import build_release
    from radar.repositories.source_records import SourceRecordRepository
    from radar.schemas.sources import ImportRecord, ImportRequest
    from radar.services.frozen import validate_result
    from radar.services.imports import ImportService
    from radar.services.snapshots import SnapshotService

    engine = create_async_engine(db, hide_parameters=True)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessions() as session:
            tx = await session.begin()
            try:
                tag = uuid4().hex
                disease = Disease(name='Test disease', name_en='test_' + tag)
                source = Source(name='pipeline_' + tag, base_url='https://example.invalid', kind='registry', access_method='api', enabled=True)
                session.add_all([disease, source])
                await session.flush()
                r = fixture_record()
                record = ImportRecord(external_id=r.external_id, url='https://example.invalid/' + r.external_id, content=r.content, raw_payload=r.raw_payload, published_at=r.published_at, updated_at=r.updated_at)
                request = ImportRequest(source_id=source.id, records=[record])
                service = ImportService(session)
                first = await service._import_records_internal(request)
                second = await service._import_records_internal(request)
                assert first.record_ids == second.record_ids
                rows = await SourceRecordRepository(session).get_by_ids(first.record_ids)
                row = rows[0]
                s,e,_ = clinical_observations(row, DICT, [])
                today = datetime.now(UTC).date()

                run = SimpleNamespace(
                        disease_id=disease.id,
                        as_of=today,
                        period_start=date(2024, 1, 1),
                        period_end=today,
                        parameters={
                            "disease_dictionary": DICT,
                            "countries": ["US"],
                            "event_kinds": [
                                    "protocol_published",
                                    "final_results",
                            ],
                        },
                )
                result = await build_release(session,run,rows,s,e,{},[])
                assert len(result['events']) == 2
                assert len(result['candidates']) == 1
                validate_result(result)
                again = await build_release(session,run,rows,s,e,{},[])
                assert result == again
                original = deepcopy(result)
                shorter = SimpleNamespace(**vars(run))
                shorter.period_start = date(2024, 5, 1)
                nested = await build_release(session, shorter, rows, s, e, {}, [])
                assert {x["id"] for x in nested["events"]} < {
                    x["id"] for x in original["events"]
                }
                assert result == original
                snapshots = SnapshotService(session)
                snapshot = await snapshots.create(run.as_of)
                await snapshots.add_records(snapshot.id, first.record_ids)
                frozen = await snapshots.freeze(snapshot.id)
                assert frozen.frozen_at is not None
                assert await snapshots.snapshots.record_ids(snapshot.id) == set(first.record_ids)
            finally:
                await tx.rollback()
    finally:
        await engine.dispose()
