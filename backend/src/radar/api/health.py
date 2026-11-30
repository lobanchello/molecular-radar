from fastapi import APIRouter, status

router = APIRouter(
    prefix="/health",
    tags=["Health"],
    responses={status.HTTP_404_NOT_FOUND: {"description": "Not found"}},
)


@router.get("/", status_code=status.HTTP_200_OK)
async def health_check():
    """
    Health check endpoint to verify the service is running.
    """
    return {"status": "ok"}
