"""Pure retry policy, usable without a broker or database."""

import math
import random
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    if not value:
        return None
    try:
        delay = float(value)
    except ValueError:
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=UTC)
            delay = (date - (now or datetime.now(UTC))).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
    return max(0.0, delay) if math.isfinite(delay) else None


def retry_delay(
    attempt: int, base: float, cap: float, retry_after=None, *, rng=None
) -> float:
    if attempt < 1 or base <= 0 or cap < base:
        raise ValueError("Invalid retry policy")
    upper = min(cap, base * 2 ** min(attempt - 1, 60))
    delay = (rng or random.uniform)(0, upper)
    if retry_after is not None and math.isfinite(retry_after):
        delay = max(delay, retry_after)
    return delay
