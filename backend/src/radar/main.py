import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import start_http_server

from radar.api.exception_handlers import register_exception_handlers
from radar.api.router import api_router
from radar.core.config import settings
from radar.core.redis import create_redis
from radar.db.session import engine
from radar.queue.broker import broker

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    app.state.redis = create_redis()
    metrics = None
    try:
        if settings.api_metrics_port:
            metrics = start_http_server(
                settings.api_metrics_port, addr=settings.metrics_host
            )
        try:
            async with asyncio.timeout(settings.redis_connect_timeout + 2):
                await broker.startup()
        except Exception:
            # Keep login/read APIs available and let reconciler restore jobs.
            logger.warning("Redis broker startup unavailable")
        yield
    finally:
        try:
            await broker.shutdown()
        finally:
            try:
                await app.state.redis.aclose()
            finally:
                await engine.dispose()
                if metrics:
                    metrics[0].shutdown()
                    metrics[0].server_close()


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
