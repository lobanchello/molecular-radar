import json
import logging
from datetime import UTC, datetime

logger = logging.getLogger("radar.queue")
# Uvicorn config does not guarantee a root INFO handler. Keep JSON events visible
# even when the host only configures its own access/error loggers.
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO)
logger.propagate = False


def event(name: str, *, level=logging.INFO, **fields):
    # Only callers' explicitly selected safe identifiers/codes; no exception repr,
    # Redis URLs, HTTP response text, tokens, or arbitrary payloads.
    logger.log(
        level,
        json.dumps(
            {"timestamp": datetime.now(UTC).isoformat(), "event": name, **fields},
            default=str,
            ensure_ascii=False,
        ),
    )
