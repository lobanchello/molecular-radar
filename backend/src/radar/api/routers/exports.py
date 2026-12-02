from urllib.parse import quote

from fastapi import APIRouter, Response

from radar.dependencies import CurrentUserDep, ExportServiceDep
from radar.schemas.exports import ComparisonExportRequest, ExportRequest

router = APIRouter(prefix="/exports", tags=["Exports"])


@router.post(
    "",
    response_class=Response,
    responses={
        200: {
            "description": "Exported file",
            "content": {
                "application/json": {"schema": {"type": "object"}},
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
                    "schema": {"type": "string", "format": "binary"}
                },
            },
        }
    },
)
async def export_resource(
    payload: ExportRequest, service: ExportServiceDep, *, current_user: CurrentUserDep
) -> Response:
    file = await service.export(payload, current_user=current_user)
    return _download_response(file)


@router.post("/comparison", response_class=Response)
async def export_comparison(
    payload: ComparisonExportRequest,
    service: ExportServiceDep,
    *,
    current_user: CurrentUserDep,
) -> Response:
    return _download_response(
        await service.export_comparison(payload, current_user=current_user)
    )


def _download_response(file) -> Response:
    return Response(
        content=file.content,
        media_type=file.media_type,
        headers={
            "Content-Disposition": f"""attachment; filename="{quote(file.filename, safe=".-_")}"; filename*=UTF-8''{quote(file.filename, safe="")}"""
        },
    )
