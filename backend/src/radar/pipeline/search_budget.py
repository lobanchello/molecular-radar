"""Run-scoped circuit breaker and time reservation for optional web search."""

from datetime import UTC, datetime

from radar.core.config import settings

SEARCH_TERMINAL_CODES = frozenset({
    "SEARCH_DAILY_LIMIT", "SEARCH_CREDITS_EXHAUSTED",
    "PROVIDER_AUTH_FAILED", "LIVE_SEARCH_DENIED",
})


def disable_search(state, exc):
    code = getattr(exc, "code", None)
    if code not in SEARCH_TERMINAL_CODES:
        return False
    if not state.get("browser_disabled_reason"):
        state["browser_disabled_reason"] = code
        state.setdefault("notes", []).append(
            f"AI web search disabled for this run: {code}; continuing with saved evidence"
        )
    return True


def search_time_available(run, state, *, ignore_web_stop=False):
    if state.get("browser_disabled_reason") and not ignore_web_stop:
        return False
    elapsed = (datetime.now(UTC) - (getattr(run, "started_at", None) or run.created_at)).total_seconds()
    limit = min(settings.pipeline_live_budget_seconds, settings.job_retry_window_seconds)
    # Reserve the last 40% for analysis, economics, persistence and reports.
    return elapsed + 15 < limit * (0.6 if state.get("jobs") else 0.8)
