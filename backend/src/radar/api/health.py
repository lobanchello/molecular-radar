import asyncio

from fastapi import APIRouter, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from radar.core.exceptions.base import ServiceUnavailableError
from radar.core.redis import create_redis
from radar.dependencies import DatabaseSession
from radar.schemas.common import Health

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("", response_model=Health)
@router.get("/", response_model=Health, include_in_schema=False)
async def health_check(session: DatabaseSession, request: Request) -> Health:
    try:
        async with asyncio.timeout(3):
            await session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        raise ServiceUnavailableError(
            "Database is unavailable.", code="DATABASE_UNAVAILABLE"
        ) from exc
    client = getattr(request.app.state, "redis", None)
    owns_client = client is None
    if owns_client:
        client = create_redis()
    try:
        async with asyncio.timeout(3):
            await client.ping()
    except Exception:
        raise ServiceUnavailableError(
            "Redis is unavailable.", code="REDIS_UNAVAILABLE"
        ) from None
    finally:
        if owns_client:
            await client.aclose()
    return Health(status="ok", database="ok")
