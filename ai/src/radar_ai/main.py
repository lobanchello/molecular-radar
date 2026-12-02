import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi import Request as HTTPRequest
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import create_model

from radar_ai.core.config import Settings
from radar_ai.core.errors import AIError
from radar_ai.providers.hybrid import HybridProvider
from radar_ai.schemas.contracts import (
    OUTPUTS,
    EmbeddingRequest,
    Reply,
    Request,
    ResearchRequest,
    StepRequest,
)
from radar_ai.services.disease_planner import PlannerRequest, plan_disease
from radar_ai.services.engine import Engine


class OfflineProvider:
    research_model = "offline"

    async def unavailable(self, *args, **kwargs):
        raise AIError("OFFLINE_MODE", 422)

    structured = research = embeddings = step = unavailable


def create_app(settings=None, provider=None):
    s = settings or Settings()
    if provider is None and s.ai_provider == "offline":
        provider = OfflineProvider()
    if provider is None:
        if s.ai_provider != "groq-tavily":
            raise ValueError("Unsupported AI provider")
        if not all(key and key.get_secret_value().strip() for key in (s.groq_api_key, s.tavily_api_key)):
            raise ValueError("Groq and Tavily API keys are required")
    active_provider = provider or HybridProvider(s)
    engine = Engine(s, active_provider)

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            close = getattr(active_provider, "close", None)
            if close is not None:
                await close()

    app = FastAPI(
        lifespan=lifespan,
        title=s.ai_app_name,
        version="1.0",
        docs_url="/docs" if s.ai_docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if s.ai_docs_enabled else None,
    )

    async def authorize(request: HTTPRequest):
        value = request.headers.get("authorization", "")
        if not hmac.compare_digest(
            value.encode(), ("Bearer " + s.ai_service_token.get_secret_value()).encode()
        ):
            raise AIError("UNAUTHORIZED", 401)

    @app.exception_handler(AIError)
    async def ai_error(request, exc):
        logging.getLogger("radar_ai").warning(
            "ai_request_failed path=%s status=%s code=%s retry_after=%s",
            request.url.path, exc.status, exc.code, exc.retry_after,
        )
        headers = {}
        if exc.status == 401:
            headers["WWW-Authenticate"] = "Bearer"
        if exc.retry_after is not None:
            headers["Retry-After"] = str(max(1, int(exc.retry_after + 0.999)))
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "message": exc.code},
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse(
            status_code=422,
            content={"code": "INVALID_REQUEST", "message": "Request validation failed"},
        )

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        return JSONResponse(
            status_code=500,
            content={"code": "INTERNAL_ERROR", "message": "Internal error"},
        )

    # Bound request body before JSON parsing, including chunked transfer.
    @app.middleware("http")
    async def bound_body(request, call_next):
        if request.method == "POST":
            try:
                if int(request.headers.get("content-length", "0")) > 600000:
                    return JSONResponse(
                        status_code=413, content={"code": "REQUEST_TOO_LARGE"}
                    )
            except ValueError:
                return JSONResponse(status_code=400, content={"code": "INVALID_LENGTH"})
            # Internal trusted caller only; enforce actual body size too.
            body = await request.body()
            if len(body) > 600000:
                return JSONResponse(
                    status_code=413, content={"code": "REQUEST_TOO_LARGE"}
                )
        return await call_next(request)

    auth = [Depends(authorize)]

    @app.get("/internal/v1/health", dependencies=auth)
    async def health():
        return {
            "status": "ok",
            "provider": s.ai_provider,
            "contract_version": "1",
            "models": list(dict.fromkeys(m for m in [s.ai_primary_model, s.ai_fast_model, s.ai_complex_model] if m)),
            "researcher": getattr(active_provider, "research_model", "injected"),
        }

    @app.get("/internal/v1/metrics", dependencies=auth, include_in_schema=False)
    async def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    def endpoint(op):
        async def handler(payload: Request):
            return (await engine.structured(op, payload)).model_dump(mode="json")

        handler.__name__ = op
        return handler

    for path, op in [
        ("candidate-analysis", "candidate_analysis"),
        ("candidate-section", "candidate_section"),
        ("market-evidence", "market_evidence"),
        ("relevance", "relevance"),
        ("extract", "extract"),
        ("resolve", "resolve"),
        ("analyze", "analyze"),
        ("verify", "verify"),
        ("dossiers/generate", "dossier"),
        ("recommendations/generate", "recommendations"),
    ]:
        schema = create_model(
            OUTPUTS[op].__name__ + "Reply",
            __base__=Reply,
            result=(OUTPUTS[op] | None, None),
        )
        app.add_api_route(
            "/internal/v1/" + path,
            endpoint(op),
            methods=["POST"],
            response_model=schema,
            dependencies=auth,
        )

    @app.post("/internal/v1/research/search", response_model=Reply, dependencies=auth)
    async def research(payload: ResearchRequest):
        return await engine.research(payload)

    @app.post("/internal/v1/embeddings", response_model=Reply, dependencies=auth)
    async def embeddings(payload: EmbeddingRequest):
        return await engine.embeddings(payload)

    @app.post("/internal/v1/agent/step", response_model=Reply, dependencies=auth)
    async def step(payload: StepRequest):
        return await engine.step(payload)

    @app.post("/internal/v1/diseases/prepare", response_model=Reply, dependencies=auth)
    async def disease_prepare(payload: PlannerRequest):
        return await plan_disease(engine, payload)

    return app
