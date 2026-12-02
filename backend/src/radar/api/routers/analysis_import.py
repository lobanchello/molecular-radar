from uuid import UUID

from fastapi import APIRouter

from radar.dependencies import CurrentUserDep, DatabaseSession
from radar.schemas.analysis_import import AnalysisImport, AnalysisImportResult
from radar.services.analysis_import import AnalysisImportService

router=APIRouter(tags=["Analysis"])


@router.post("/runs/{run_id}/analysis",response_model=AnalysisImportResult,status_code=201)
async def import_analysis(run_id:UUID,payload:AnalysisImport,session:DatabaseSession,*,current_user:CurrentUserDep):
    return await AnalysisImportService(session).apply(run_id,payload,current_user=current_user)
