"""Explicit test-only executor. No clinical evidence is generated or claimed."""

import asyncio
import os

from sqlalchemy.engine import make_url

from radar.core.config import settings
from radar.core.exceptions.tasks import PermanentError, RateLimitError, TemporaryError
from radar.repositories.runs import RunRepository
from radar.services.runs import RunOutput, RunService
from radar.services.snapshots import SnapshotService


def require_test_database():
    url = os.getenv("RADAR_CLINICAL_TEST_DATABASE_URL")
    if not settings.queue_smoke_enabled or not url:
        raise PermanentError(
            "Smoke executor requires explicit test database configuration"
        )
    a, b = make_url(url), make_url(settings.database_url)
    if a.set(drivername="postgresql+psycopg") != b.set(
        drivername="postgresql+psycopg"
    ) or not (b.database or "").endswith("_test"):
        raise PermanentError(
            "Smoke executor is restricted to the configured *_test database"
        )


class SmokeExecutor:
    def __init__(self, attempt):
        self.attempt = attempt

    async def execute(self, context):
        require_test_database()
        disease = context.parameters.get("disease_dictionary", {})
        mode = disease.get("name_en", "")
        if not mode.startswith("QUEUE_TEST_"):
            raise PermanentError("Only queue test diseases are allowed")
        if mode.startswith("QUEUE_TEST_PERMANENT"):
            raise PermanentError("Synthetic permanent error")
        if mode.startswith("QUEUE_TEST_RETRY") and self.attempt.attempt_count == 1:
            raise TemporaryError("Synthetic temporary error")
        if mode.startswith("QUEUE_TEST_RATE") and self.attempt.attempt_count == 1:
            raise RateLimitError(30)
        if mode.startswith("QUEUE_TEST_ALWAYS"):
            raise TemporaryError("Synthetic exhausted retries")
        if mode.startswith("QUEUE_TEST_SLOW"):
            await asyncio.sleep(45)
        await self.attempt.update_progress({"stage": "test_only"})
        async with self.attempt.transaction() as session:
            service = RunService(session, attempt_id=self.attempt.attempt_id)
            sources = await RunRepository(session).list_source_runs(context.id)
            for source in sources:
                await service.update_progress(
                    context.id,
                    {"stage": "test_only"},
                    source.id,
                    {
                        "status": "unavailable",
                        "error": "TEST_ONLY",
                        "details": {"queries": []},
                    },
                )
            snapshot_id = context.snapshot_id
            if snapshot_id is None:
                snapshot_id = (
                    await SnapshotService(session).create(
                        context.as_of,
                        limitations="TEST ONLY: no clinical sources queried.",
                    )
                ).id
        result = {
            key: []
            for key in (
                "candidates",
                "events",
                "studies",
                "cohorts",
                "study_results",
                "patents",
                "alternatives",
                "record_ids",
            )
        }
        result["limitations"] = ["TEST ONLY: no clinical sources queried."]
        return RunOutput(
            snapshot_id,
            result,
            statistics={"stage": "test_only", "test_only": True},
            errors=[{"code": "TEST_ONLY", "message": "No medical search performed."}],
            status="partial",
        )


def factory(attempt):
    require_test_database()
    return SmokeExecutor(attempt)
