from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.session import async_session_maker
from radar.services.candidates import CandidateService
from radar.services.claims import ClaimService
from radar.services.diseases import DiseaseService
from radar.services.dossiers import DossierService
from radar.services.events import EventService
from radar.services.exports import ExportService
from radar.services.imports import ImportService
from radar.services.market import MarketService
from radar.services.recommendations import RecommendationService
from radar.services.reviews import ReviewService
from radar.services.runs import PipelineExecutor, RunService
from radar.services.snapshots import SnapshotService
from radar.services.sources import SourceService
from radar.services.studies import StudyService


async def get_session() -> AsyncIterator[AsyncSession]:
    """One session per request; transaction ownership stays in services."""
    async with async_session_maker() as session:
        yield session


DatabaseSession = Annotated[AsyncSession, Depends(get_session)]


async def get_pipeline_executor(request: Request) -> PipelineExecutor | None:
    """Optional application-level factory; never capture the request session."""
    factory = getattr(request.app.state, "pipeline_executor_factory", None)
    return factory() if factory is not None else None


PipelineExecutorDep = Annotated[PipelineExecutor | None, Depends(get_pipeline_executor)]


async def get_disease_service(session: DatabaseSession) -> DiseaseService:
    return DiseaseService(session)


DiseaseServiceDep = Annotated[DiseaseService, Depends(get_disease_service)]


async def get_source_service(session: DatabaseSession) -> SourceService:
    return SourceService(session)


SourceServiceDep = Annotated[SourceService, Depends(get_source_service)]


async def get_import_service(session: DatabaseSession) -> ImportService:
    return ImportService(session)


ImportServiceDep = Annotated[ImportService, Depends(get_import_service)]


async def get_snapshot_service(session: DatabaseSession) -> SnapshotService:
    return SnapshotService(session)


SnapshotServiceDep = Annotated[SnapshotService, Depends(get_snapshot_service)]


async def get_run_service(session: DatabaseSession) -> RunService:
    return RunService(session)


RunServiceDep = Annotated[RunService, Depends(get_run_service)]


async def get_candidate_service(session: DatabaseSession) -> CandidateService:
    return CandidateService(session)


CandidateServiceDep = Annotated[CandidateService, Depends(get_candidate_service)]


async def get_study_service(session: DatabaseSession) -> StudyService:
    return StudyService(session)


StudyServiceDep = Annotated[StudyService, Depends(get_study_service)]


async def get_event_service(session: DatabaseSession) -> EventService:
    return EventService(session)


EventServiceDep = Annotated[EventService, Depends(get_event_service)]


async def get_dossier_service(session: DatabaseSession) -> DossierService:
    return DossierService(session)


DossierServiceDep = Annotated[DossierService, Depends(get_dossier_service)]


async def get_claim_service(session: DatabaseSession) -> ClaimService:
    return ClaimService(session)


ClaimServiceDep = Annotated[ClaimService, Depends(get_claim_service)]


async def get_market_service(session: DatabaseSession) -> MarketService:
    return MarketService(session)


MarketServiceDep = Annotated[MarketService, Depends(get_market_service)]


async def get_recommendation_service(session: DatabaseSession) -> RecommendationService:
    return RecommendationService(session)


RecommendationServiceDep = Annotated[
    RecommendationService, Depends(get_recommendation_service)
]


async def get_review_service(session: DatabaseSession) -> ReviewService:
    return ReviewService(session)


ReviewServiceDep = Annotated[ReviewService, Depends(get_review_service)]


async def get_export_service(session: DatabaseSession) -> ExportService:
    return ExportService(session)


ExportServiceDep = Annotated[ExportService, Depends(get_export_service)]
