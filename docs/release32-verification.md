# Radar 3.2 verification

The primary deliverables are reproducible source search, explicit economic scenarios
and XLSX reports. Missing evidence is unknown, never zero or an invented market value.

## Offline regression gate

Use Python 3.12, uv and Node 24 / pnpm 11.25.0. From the repository root:

    uv run --project backend --locked pytest backend/tests/test_market_calculator.py backend/tests/test_export_report.py backend/tests/test_release31.py backend/tests/test_release32_search.py backend/tests/test_research_v2.py backend/tests/test_agent_workflow.py backend/tests/test_final_research.py
    uv run --project ai --locked pytest ai/tests
    docker compose config --quiet
    docker compose build frontend backend ai

Backend unit tests need DATABASE_URL and JWT_SECRET_KEY configured. For isolated tests,
use a dedicated dummy PostgreSQL URL and non-production JWT key; do not use live secrets
in CI. Database integration tests require a separately migrated *_test DB.

## Live acceptance

1. Preserve database volumes. Switch to the release branch; rebuild services.
2. Start a new current-date run, not Exact Replay. Compare source coverage and actual
   evidence, not HTTP 200 counts. Search quota exhaustion must end further search calls
   for that run; saved data remains usable.
3. Review a dossier and save its Russian target cohort. If market sources do not contain
   sufficient inputs, explicitly enter expert scenario assumptions. Never transfer a
   foreign price into Russian net price automatically.
4. Calculate and save low/base/high scenarios. Verify unique patients, monthly patient
   days, packs and annual revenue; inspect sensitivities and saved input evidence.
5. Export the dossier and a standalone market scenario. Open in Excel and compare
   formula results against visible saved server results. Without a saved scenario,
   the blank editable workbook must show no forecast until valid inputs are supplied.
6. Verify Exact Replay of older saved snapshots with no live search.

Search quota is provider-controlled; the local daily cap must not be bypassed.
Successful identical Tavily search leads may be reused for 30 minutes on the same UTC
date; primary documents are retrieved and validated independently for each new run.
