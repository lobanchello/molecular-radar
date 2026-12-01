from urllib.parse import quote

from fastapi import APIRouter, Response

from radar.dependencies import CurrentUserDep, ExportServiceDep
from radar.schemas.exports import ExportRequest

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
    return Response(
        content=file.content,
        media_type=file.media_type,
        headers={
            "Content-Disposition": f"""attachment; filename="{quote(file.filename, safe=".-_")}"; filename*=UTF-8''{quote(file.filename, safe="")}"""
        },
    )
