import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import SQLAlchemyError

from radar.api.exception_handlers import register_exception_handlers
from radar.api.router import api_router
from radar.core.config import settings
from radar.db.session import async_session_maker, engine
from radar.services.runs import RunService

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    app.state.run_recovery_ok = False
    try:
        try:
            async with asyncio.timeout(5):
                async with async_session_maker() as session:
                    await RunService(session).recover_interrupted()
            app.state.run_recovery_ok = True
        except (SQLAlchemyError, OSError, TimeoutError):
            # Keep diagnostics and health available, but refuse new jobs until restart/recovery.
            logger.error("Interrupted run recovery failed")
        yield
    finally:
        await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    description=settings.app_description,
    version=settings.app_version,
    debug=settings.debug,
    lifespan=lifespan,
    docs_url="/docs" if settings.docs_enabled else None,
    redoc_url="/redoc" if settings.docs_enabled else None,
    openapi_url="/openapi.json" if settings.docs_enabled else None,
)
register_exception_handlers(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)
app.include_router(api_router, prefix=settings.api_prefix)
