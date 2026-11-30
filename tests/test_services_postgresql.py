"""Opt-in integration smoke test against a separate migrated PostgreSQL database."""
import asyncio
import os
import sys
from datetime import datetime, UTC
from uuid import uuid4
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def test_services_transactional_smoke():
    url=os.getenv('RADAR_CLINICAL_TEST_DATABASE_URL')
    if not url: pytest.skip('Configure a separate test database migrated to 0002.')
    asyncio.run(_smoke(url),loop_factory=asyncio.SelectorEventLoop if sys.platform=='win32' else None)


async def _smoke(url):
    from radar.services.diseases import DiseaseService
    from radar.services.sources import SourceService
    from radar.services.imports import ImportService
    from radar.services.snapshots import SnapshotService
    from radar.services.runs import RunService, RunOutput
    from radar.schemas.diseases import DiseaseCreate, DiseaseUpdate
    from radar.schemas.sources import ImportRequest, ImportRecord
    from radar.schemas.runs import RunCreate
    from radar.core.exceptions.diseases import DiseaseVersionConflictError
    from radar.core.exceptions.snapshots import SnapshotFrozenError
    from radar.services.candidates import CandidateService
    from radar.services.events import EventService
    from radar.services.studies import StudyService
    from radar.services.dossiers import DossierService
    from radar.services.claims import ClaimService
    from radar.services.market import MarketService
    from radar.services.recommendations import RecommendationService
    from radar.services.reviews import ReviewService
    from radar.services.exports import ExportService
    engine=create_async_engine(url)
    sessions=async_sessionmaker(engine,expire_on_commit=False)
    try:
        async with sessions() as session:
            # Explicit outer transaction guarantees no fixture data persists.
            async with session.begin():
                unique=uuid4().hex; today=datetime.now(UTC).date()
                for cls in (CandidateService,EventService,StudyService,DossierService,ClaimService,MarketService,RecommendationService,ReviewService,ExportService): cls(session)
                diseases=DiseaseService(session)
                d=await diseases.create(DiseaseCreate(name=unique,name_en=unique,aliases=[{'name':'alias','language':'en'}]))
                same=await diseases.update(d.id,DiseaseUpdate(expected_version=d.version,aliases=[{'name':'alias','language':'en'}]))
                assert same.version==d.version
                changed=await diseases.update(d.id,DiseaseUpdate(expected_version=d.version,name='changed '+unique))
                assert changed.version==d.version+1
                with pytest.raises(DiseaseVersionConflictError): await diseases.update(d.id,DiseaseUpdate(expected_version=d.version,name='stale'))
                source=(await SourceService(session).seed_sources([dict(name=unique,base_url='https://example.test',kind='registry',access_method='import')]))[0]
                imports=ImportService(session)
                payload=ImportRequest(source_id=source.id,records=[ImportRecord(external_id=unique,url='https://example.test/record',content='clinical fixture',raw_payload={'status':'Recruiting'})])
                a=await imports.import_records(payload); b=await imports.import_records(payload)
                assert a.inserted==1 and b.duplicates==1 and a.record_ids==b.record_ids
                modified=payload.model_copy(update={'records':[payload.records[0].model_copy(update={'raw_payload':{'status':'Completed'}})]})
                c=await imports.import_records(modified); assert c.inserted==1 and c.record_ids!=a.record_ids
                snapshots=SnapshotService(session); snap=await snapshots.create(today)
                await snapshots.add_records(snap.id,a.record_ids)
                runs=RunService(session)
                accepted=await runs.create(RunCreate(disease_id=d.id,period_start=today,period_end=today,as_of=today,source_ids=[source.id],countries=['US'],event_kinds=['protocol_published']))
                await runs.start(accepted.id)
                source_run=(await runs.get_sources(accepted.id))[0]
                await runs.update_progress(accepted.id,{'stage':'done'},source_run.id,{'status':'completed','records_count':1})
                result={key:[] for key in ('candidates','events','studies','cohorts','study_results','patents','alternatives')}; result['record_ids']=[str(a.record_ids[0])]
                completed=await runs.complete(accepted.id,RunOutput(snap.id,result))
                assert completed.status=='completed'
                assert (await runs.get_result(accepted.id))==result
                with pytest.raises(SnapshotFrozenError): await snapshots.add_records(snap.id,c.record_ids)
                assert (await SourceService(session).list_records(run_id=accepted.id)).total==1
                await session.rollback()
    finally:
        await engine.dispose()
