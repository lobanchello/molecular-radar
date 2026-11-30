"""Single-process MVP run execution. No external pipeline implementation."""

import logging
from uuid import UUID

from radar.core.exceptions.runs import InvalidRunStateError
from radar.db.session import async_session_maker
from radar.services.runs import PipelineExecutor, RunService

logger = logging.getLogger(__name__)


async def execute_run(run_id: UUID, executor: PipelineExecutor) -> None:
    try:
        async with async_session_maker() as session:
            await RunService(session, executor=executor).execute(run_id)
    except InvalidRunStateError:
        # A duplicate execution attempt must not terminate the active worker.
        logger.warning("Invalid execution state for run %s", run_id)
    except Exception:
        # execute() normally marks failures itself. Cover errors before start as well.
        logger.exception("Background run %s failed", run_id)
        try:
            async with async_session_maker() as session:
                service = RunService(session)
                current = await service.get_by_id(run_id)
                if current.status in {"pending", "running"}:
                    await service.fail(
                        run_id,
                        [
                            {
                                "code": "BACKGROUND_FAILED",
                                "message": "Background execution failed.",
                            }
                        ],
                    )
        except Exception:
            logger.exception("Could not mark run %s failed", run_id)
