# Radar 3.1 verification

This release changes live evidence selection, bounded quota waits, per-item grounding,
shared Russian disease research, economic drafts, source coverage, and progress.
No new database migration, credentials or paid service is required.

Defaults: RADAR_PIPELINE_LIVE_BUDGET_SECONDS=300,
RADAR_PIPELINE_MAX_QUOTA_WAIT_SECONDS=65. The live budget is a soft stop between
stages; source/network calls and finalization can extend elapsed time. Provider
cooldowns are respected in full. Additional gap search defaults to disabled.

Economic values are proposals only. No population, market price, uptake or Russian
eligibility is inferred from foreign trial eligibility. Review the cohort and
required inputs before saving scenarios.

From the repository root:

    uv run --project backend --locked pytest backend/tests/test_release31.py
    uv run --project ai --locked pytest ai/tests/test_release31.py
    docker compose config --quiet
    docker compose up -d --build
    docker compose ps -a
    docker compose exec ai python -m scripts.smoke_hybrid --agent

Run a new live investigation, then compare elapsed seconds, source coverage,
section completeness, per-item validation, token accounting and economics.
For an older saved date use snapshot replay, not an unrestricted new live query.
A replay is not a benchmark of current discovery.

Acceptance requires actual outputs, not HTTP 200 counts. Verify a Russian
disease observation has an original quotation and a defined denominator,
clinical figures match the source, missing parameters stay missing, and long
provider waits do not hold the whole investigation indefinitely.
